"""
Local cookie refresh daemon.

Keeps all scraper cookies fresh by periodically opening browsers with a
PERSISTENT Chrome profile (you log in ONCE manually, it stays logged in
thereafter), capturing cookies, and pushing them to Railway as env vars.

Usage:
    # First time: log in manually when prompted (saves to ./chrome_profile/)
    python scripts/refresh_cookies_daemon.py --init

    # Then run as a background daemon (refreshes every 4 hours):
    python scripts/refresh_cookies_daemon.py

Environment variables needed (in .env):
    RAILWAY_API_TOKEN      — from Railway account settings
    RAILWAY_PROJECT_ID     — from your project URL
    RAILWAY_ENVIRONMENT_ID — usually "production"
    RAILWAY_SERVICE_ID     — from your service URL

Requires `requests` and `playwright` (both already in venv).
"""

import argparse
import base64
import json
import os
import sys
import time
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
PROFILE_DIR = PROJECT_ROOT / "chrome_profile"

try:
    from dotenv import load_dotenv
    load_dotenv(PROJECT_ROOT / ".env", override=True)
except ImportError:
    pass

from playwright.sync_api import sync_playwright
import requests

# Providers to refresh
PROVIDERS = {
    "HOTELDO_COOKIES_B64": {
        "url": "https://ag00098279-hoteldo.e-agencias.com",
        "cookie_file": PROJECT_ROOT / "hoteldo_cookies.json",
        "check_logged_in": lambda url: "login" not in url.lower(),
    },
    "TRAVELINN_COOKIES_B64": {
        "url": "https://res.priceagencies.com.mx/",
        "cookie_file": PROJECT_ROOT / "travelinn_cookies.json",
        "check_logged_in": lambda url: "login" not in url.lower(),
    },
}

REFRESH_INTERVAL_HOURS = 4


def capture_cookies_for_provider(env_var, config, init_mode=False):
    """Open persistent Chrome, navigate to provider, wait for login, save cookies."""
    print(f"\n=== {env_var} ===", flush=True)
    PROFILE_DIR.mkdir(exist_ok=True)
    provider_profile = PROFILE_DIR / env_var.replace("_COOKIES_B64", "").lower()
    provider_profile.mkdir(exist_ok=True)

    with sync_playwright() as p:
        ctx = p.chromium.launch_persistent_context(
            user_data_dir=str(provider_profile),
            headless=not init_mode,
            viewport={"width": 1280, "height": 900},
            locale="es-MX",
        )
        page = ctx.pages[0] if ctx.pages else ctx.new_page()

        try:
            page.goto(config["url"], wait_until="domcontentloaded", timeout=60000)
            time.sleep(3)

            if init_mode:
                print(f"  [INIT] Chrome opened at {page.url}")
                print(f"  [INIT] Log in manually, then press Enter here to save cookies.")
                input("  Press Enter after logging in... ")
            else:
                # In daemon mode, just check if we're logged in
                if not config["check_logged_in"](page.url):
                    print(f"  NOT LOGGED IN (url={page.url}) — skipping. Re-run --init.", flush=True)
                    ctx.close()
                    return None

            cookies = ctx.cookies()
            with open(config["cookie_file"], "w") as f:
                json.dump(cookies, f, indent=2)
            print(f"  Saved {len(cookies)} cookies to {config['cookie_file']}", flush=True)

            b64 = base64.b64encode(json.dumps(cookies).encode()).decode()
            return b64
        finally:
            try:
                ctx.close()
            except Exception:
                pass


def push_to_railway(var_name, var_value):
    """Update a Railway env var via GraphQL API."""
    token = os.getenv("RAILWAY_API_TOKEN")
    project_id = os.getenv("RAILWAY_PROJECT_ID")
    env_id = os.getenv("RAILWAY_ENVIRONMENT_ID")
    service_id = os.getenv("RAILWAY_SERVICE_ID")
    if not all([token, project_id, env_id, service_id]):
        print(f"  [Railway] Missing API credentials — can't push {var_name}", flush=True)
        print(f"  Set RAILWAY_API_TOKEN, RAILWAY_PROJECT_ID, RAILWAY_ENVIRONMENT_ID, RAILWAY_SERVICE_ID in .env", flush=True)
        return False

    mutation = """
        mutation variableUpsert($input: VariableUpsertInput!) {
            variableUpsert(input: $input)
        }
    """
    resp = requests.post(
        "https://backboard.railway.app/graphql/v2",
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
        json={
            "query": mutation,
            "variables": {
                "input": {
                    "projectId": project_id,
                    "environmentId": env_id,
                    "serviceId": service_id,
                    "name": var_name,
                    "value": var_value,
                }
            },
        },
        timeout=30,
    )
    if resp.status_code == 200 and "errors" not in resp.json():
        print(f"  [Railway] Updated {var_name} ({len(var_value)} chars)", flush=True)
        return True
    print(f"  [Railway] Failed: {resp.status_code} {resp.text[:200]}", flush=True)
    return False


def push_to_hoteldo_vps(b64):
    """Push fresh cookies to the Mexican VPS that proxies HotelDO."""
    vps_url = os.getenv("HOTELDO_VPS_URL", "").rstrip("/")
    vps_token = os.getenv("VPS_AUTH_TOKEN", "")
    if not vps_url or not vps_token:
        print(f"  [VPS] Skip — set HOTELDO_VPS_URL and VPS_AUTH_TOKEN in .env to auto-push.", flush=True)
        return False
    try:
        r = requests.post(
            f"{vps_url}/cookies",
            headers={"Authorization": f"Bearer {vps_token}"},
            json={"cookies_b64": b64},
            timeout=30,
        )
        if r.status_code == 200:
            print(f"  [VPS] Updated HotelDO cookies ({len(b64)} chars)", flush=True)
            return True
        print(f"  [VPS] Failed: {r.status_code} {r.text[:200]}", flush=True)
    except Exception as e:
        print(f"  [VPS] Error: {e}", flush=True)
    return False


def refresh_once(init_mode=False):
    for env_var, config in PROVIDERS.items():
        try:
            b64 = capture_cookies_for_provider(env_var, config, init_mode=init_mode)
            if b64:
                push_to_railway(env_var, b64)
                # HotelDO cookies also need to land on the Mexican VPS that
                # actually runs the scraper (Railway's IP gets rejected).
                if env_var == "HOTELDO_COOKIES_B64":
                    push_to_hoteldo_vps(b64)
        except Exception as e:
            print(f"  ERROR: {e}", flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--init", action="store_true", help="First-time setup (opens visible Chrome for manual login)")
    parser.add_argument("--once", action="store_true", help="Run once and exit")
    parser.add_argument("--hours", type=float, default=REFRESH_INTERVAL_HOURS)
    args = parser.parse_args()

    if args.init:
        print("INIT MODE: log into each provider when Chrome opens, then press Enter.")
        refresh_once(init_mode=True)
        print("\nDone. From now on, run without --init to refresh in headless mode.")
        return

    if args.once:
        refresh_once()
        return

    print(f"Cookie refresh daemon: refreshing every {args.hours}h")
    while True:
        refresh_once()
        print(f"\nSleeping {args.hours}h until next refresh...\n", flush=True)
        time.sleep(args.hours * 3600)


if __name__ == "__main__":
    main()
