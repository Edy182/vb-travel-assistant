"""
Cookie sync daemon.

Reads hoteldo_cookies.json / travelinn_cookies.json (exported from your
real Chrome via Cookie-Editor extension) and pushes them to Railway env
vars and the Mexican VPS. No browser automation — reCAPTCHA v3 blocks
Playwright logins on both portals, so we keep the manual export flow
and only automate the "push" half.

Workflow:
    1. When cookies expire, re-export via Chrome Cookie-Editor extension
       into the two .json files at the project root.
    2. Run this daemon once (or leave it running on a schedule); it
       POSTs the fresh cookies to Railway + VPS.

Usage:
    python scripts/refresh_cookies_daemon.py            # loop every 4h
    python scripts/refresh_cookies_daemon.py --once     # run once, exit

Environment variables (.env):
    RAILWAY_API_TOKEN      — project-scoped token from railway.com
    RAILWAY_PROJECT_ID
    RAILWAY_ENVIRONMENT_ID
    RAILWAY_SERVICE_ID
    HOTELDO_VPS_URL        — e.g. http://216.238.91.28:8081
    VPS_AUTH_TOKEN
"""

import argparse
import base64
import json
import os
import time
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent

try:
    from dotenv import load_dotenv
    load_dotenv(PROJECT_ROOT / ".env", override=True)
except ImportError:
    pass

import requests

# Which cookie file maps to which Railway env var.
PROVIDERS = {
    "HOTELDO_COOKIES_B64": PROJECT_ROOT / "hoteldo_cookies.json",
    "TRAVELINN_COOKIES_B64": PROJECT_ROOT / "travelinn_cookies.json",
    "XIINBAL_COOKIES_B64": PROJECT_ROOT / "xiinbal_cookies.json",
}

REFRESH_INTERVAL_HOURS = 4
STALE_WARN_HOURS = 24  # print a warning if the .json is older than this


def read_cookies_as_b64(path: Path):
    """Load a cookies .json, return (b64_string, age_hours). None if missing."""
    if not path.exists():
        print(f"  [skip] {path.name} not found — export cookies with Cookie-Editor first.", flush=True)
        return None, None
    raw = path.read_bytes()
    age_h = (time.time() - path.stat().st_mtime) / 3600
    # Validate it parses as JSON (catches half-written files).
    try:
        cookies = json.loads(raw)
        count = len(cookies) if isinstance(cookies, list) else "?"
    except Exception as e:
        print(f"  [skip] {path.name} is not valid JSON: {e}", flush=True)
        return None, None
    return base64.b64encode(raw).decode(), (age_h, count)


def push_to_railway(var_name, var_value):
    token = os.getenv("RAILWAY_API_TOKEN")
    project_id = os.getenv("RAILWAY_PROJECT_ID")
    env_id = os.getenv("RAILWAY_ENVIRONMENT_ID")
    service_id = os.getenv("RAILWAY_SERVICE_ID")
    if not all([token, project_id, env_id, service_id]):
        print(f"  [Railway] Skip — set RAILWAY_API_TOKEN + *_ID in .env to auto-push.", flush=True)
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
        print(f"  [VPS] Skip — set HOTELDO_VPS_URL and VPS_AUTH_TOKEN in .env.", flush=True)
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


def refresh_once():
    for env_var, path in PROVIDERS.items():
        print(f"\n=== {env_var} ({path.name}) ===", flush=True)
        b64, meta = read_cookies_as_b64(path)
        if not b64:
            continue
        age_h, count = meta
        stale = age_h > STALE_WARN_HOURS
        warn = " ⚠ STALE — re-export soon" if stale else ""
        print(f"  {count} cookies, file age {age_h:.1f}h{warn}", flush=True)
        push_to_railway(env_var, b64)
        if env_var == "HOTELDO_COOKIES_B64":
            push_to_hoteldo_vps(b64)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--once", action="store_true", help="Run once and exit")
    parser.add_argument("--hours", type=float, default=REFRESH_INTERVAL_HOURS)
    args = parser.parse_args()

    if args.once:
        refresh_once()
        return

    print(f"Cookie sync daemon: pushing every {args.hours}h from local JSON files.")
    while True:
        refresh_once()
        print(f"\nSleeping {args.hours}h…\n", flush=True)
        time.sleep(args.hours * 3600)


if __name__ == "__main__":
    main()
