"""Auto-bootstrap HotelDO auth context on a schedule.

DORMANT by default — this script is a no-op until the operator flips
STEEL_AUTO_BOOTSTRAP=1 on Railway AND upgrades Steel to a tier that
includes solveCaptcha (Developer, $99/mo, or higher).

Why this exists:
  HotelDO's auth cookies have a ~24h server-side TTL, and sessions can
  be invalidated mid-day by DataDome. Manual re-bootstrap every morning
  is fine for a 1-2 tenant pilot; it doesn't scale past that. This
  script captures a fresh auth context automatically so HotelDO never
  goes dark overnight.

How it works:
  1. Decode the current HOTELDO_STEEL_CONTEXT_B64 from Railway env.
  2. Find the earliest cookie expiry. If > 4h remaining, exit (still
     fresh, nothing to do).
  3. Mint a Steel session with useProxy (BYOP / IPRoyal MX) and
     solveCaptcha=true (requires Developer tier; we bail if Steel 400s).
  4. Connect to the session via Playwright CDP.
  5. Navigate to HotelDO login, type credentials from HOTELDO_USER /
     HOTELDO_PASS, submit. Steel auto-solves any reCAPTCHA/DataDome
     challenge server-side.
  6. Wait for the dashboard URL to stabilize.
  7. storage_state() → sanitize partitionKey → base64 → push to Railway
     via variableUpsert + trigger redeploy.
  8. Release the Steel session.

Deploy as a Railway cron:
  Command: python scripts/auto_bootstrap_daemon.py
  Schedule: 0 */6 * * *   (every 6 hours — covers worst-case TTL)

Env prerequisites:
  STEEL_AUTO_BOOTSTRAP=1      # master on/off
  STEEL_API_KEY               # required
  STEEL_PROXY_URL             # required (same BYOP proxy as runtime)
  HOTELDO_USER                # agent email
  HOTELDO_PASS                # agent password
  RAILWAY_API_TOKEN + PROJECT/ENV/SERVICE IDs  (to upsert the blob)
"""

from __future__ import annotations

import base64
import json
import os
import sys
import time
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

try:
    from dotenv import load_dotenv
    load_dotenv(PROJECT_ROOT / ".env", override=True)
except ImportError:
    pass

import requests  # noqa: E402

HOTELDO_LOGIN_URL = "https://ag00098279-hoteldo.e-agencias.com/login/signin"
HOTELDO_DASH_URL = "https://ag00098279-hoteldo.e-agencias.com/"
REFRESH_THRESHOLD_HOURS = 4  # only re-bootstrap if < this much time remains


def _dormant_check() -> bool:
    """Return True if the daemon should run, False if it should exit
    quietly. Keeps the script a no-op until explicitly opted in."""
    if os.getenv("STEEL_AUTO_BOOTSTRAP", "").strip().lower() not in ("1", "true", "yes"):
        print("[auto-bootstrap] STEEL_AUTO_BOOTSTRAP not set — daemon dormant. Exiting.")
        return False
    for var in ("STEEL_API_KEY", "STEEL_PROXY_URL", "HOTELDO_USER", "HOTELDO_PASS"):
        if not os.getenv(var, "").strip():
            print(f"[auto-bootstrap] Missing {var} — cannot run. Exiting.")
            return False
    return True


def _hours_until_expiry() -> float:
    """Earliest cookie expiry (hours from now) across the current
    Railway-stored HOTELDO_STEEL_CONTEXT_B64. Negative if already
    expired. Returns -1 if there's no blob yet (treat as expired so
    we bootstrap fresh)."""
    blob = (os.getenv("HOTELDO_STEEL_CONTEXT_B64") or "").strip()
    if not blob:
        return -1
    try:
        data = json.loads(base64.b64decode(blob).decode("utf-8"))
    except Exception as e:
        print(f"[auto-bootstrap] Could not decode current blob: {e}")
        return -1
    now = time.time()
    earliest = None
    for c in data.get("cookies", []):
        # Only care about cookies bound to HotelDO (the auth-bearing ones).
        domain = (c.get("domain") or "").lstrip(".")
        if "e-agencias.com" not in domain:
            continue
        exp = c.get("expires")
        if not exp or exp <= 0:
            continue  # session cookie — ignore
        delta = (exp - now) / 3600
        if earliest is None or delta < earliest:
            earliest = delta
    return earliest if earliest is not None else -1


def _mint_session(api_key: str, proxy_url: str) -> dict:
    """POST /v1/sessions with BYOP + auto-CAPTCHA. Raises on 400
    (indicating Developer tier not active)."""
    body = {
        "timeout": 900000,  # 15 min
        "useProxy": {"server": proxy_url},
        "solveCaptcha": True,
    }
    resp = requests.post(
        "https://api.steel.dev/v1/sessions",
        headers={"Content-Type": "application/json", "steel-api-key": api_key},
        json=body,
        timeout=30,
    )
    if resp.status_code not in (200, 201):
        raise RuntimeError(
            f"Steel /sessions returned {resp.status_code}: {resp.text[:200]}"
        )
    return resp.json()


def _release(api_key: str, sid: str) -> None:
    try:
        requests.post(
            f"https://api.steel.dev/v1/sessions/{sid}/release",
            headers={"steel-api-key": api_key},
            timeout=10,
        )
    except Exception:
        pass


def _login_and_capture(ws_url: str) -> dict:
    """Drive the HotelDO login flow inside the Steel session and return
    a sanitized storage_state payload ready for Steel's sessionContext."""
    from playwright.sync_api import sync_playwright

    user = os.environ["HOTELDO_USER"]
    pwd = os.environ["HOTELDO_PASS"]

    with sync_playwright() as pw:
        browser = pw.chromium.connect_over_cdp(ws_url)
        ctx = browser.contexts[0] if browser.contexts else browser.new_context()
        page = ctx.pages[0] if ctx.pages else ctx.new_page()

        page.goto(HOTELDO_LOGIN_URL, wait_until="commit", timeout=90000)
        time.sleep(8)  # CAPTCHA solve + render

        # Try the direct email form. Selectors kept broad because
        # HotelDO redesigns the login page occasionally — we grab the
        # first visible email-type input and password-type input.
        email_sel = 'input[type="email"], input[name="email"], input[autocomplete="username"]'
        pwd_sel = 'input[type="password"], input[name="password"], input[autocomplete="current-password"]'
        page.wait_for_selector(email_sel, timeout=60000)
        page.fill(email_sel, user)
        # Some portals split email and password across two steps —
        # click any "Siguiente/Continue" first, then wait for password.
        try:
            page.get_by_role("button", name=["Siguiente", "Continuar", "Next"]).first.click(timeout=5000)
            time.sleep(3)
        except Exception:
            pass
        page.wait_for_selector(pwd_sel, timeout=60000)
        page.fill(pwd_sel, pwd)
        try:
            page.get_by_role("button", name=["Ingresar", "Acceder", "Login", "Siguiente"]).first.click(timeout=5000)
        except Exception:
            page.keyboard.press("Enter")
        # Wait until URL no longer contains "/login"
        for _ in range(60):
            time.sleep(2)
            if "login" not in page.url.lower():
                break
        else:
            raise RuntimeError(f"Login did not land on dashboard; URL still {page.url}")

        time.sleep(5)  # final JS settle
        state = ctx.storage_state()
        cookies = state.get("cookies", []) or []
        origins = state.get("origins", []) or []

        # Sanitize — Steel rejects non-dict partitionKey.
        sanitized = []
        for c in cookies:
            pk = c.get("partitionKey")
            if pk is not None and not isinstance(pk, dict):
                c = {k: v for k, v in c.items() if k != "partitionKey"}
            sanitized.append(c)
        browser.close()
        return {"cookies": sanitized, "origins": origins}


def _push_to_railway(context: dict) -> bool:
    blob = base64.b64encode(json.dumps(context).encode("utf-8")).decode("ascii")
    t = os.getenv("RAILWAY_API_TOKEN")
    p = os.getenv("RAILWAY_PROJECT_ID")
    e = os.getenv("RAILWAY_ENVIRONMENT_ID")
    s = os.getenv("RAILWAY_SERVICE_ID")
    if not all([t, p, e, s]):
        print("[auto-bootstrap] Railway creds missing — cannot push. Exiting.")
        return False
    mutation = "mutation variableUpsert($input: VariableUpsertInput!) { variableUpsert(input: $input) }"
    r = requests.post(
        "https://backboard.railway.app/graphql/v2",
        headers={"Authorization": f"Bearer {t}", "Content-Type": "application/json"},
        json={
            "query": mutation,
            "variables": {
                "input": {
                    "projectId": p,
                    "environmentId": e,
                    "serviceId": s,
                    "name": "HOTELDO_STEEL_CONTEXT_B64",
                    "value": blob,
                }
            },
        },
        timeout=30,
    )
    if r.status_code != 200 or "errors" in r.json():
        print(f"[auto-bootstrap] Railway upsert failed: {r.status_code} {r.text[:200]}")
        return False
    # Redeploy so the running worker picks up the new env var.
    rd = "mutation serviceInstanceRedeploy($serviceId: String!, $environmentId: String!) { serviceInstanceRedeploy(serviceId: $serviceId, environmentId: $environmentId) }"
    requests.post(
        "https://backboard.railway.app/graphql/v2",
        headers={"Authorization": f"Bearer {t}", "Content-Type": "application/json"},
        json={"query": rd, "variables": {"serviceId": s, "environmentId": e}},
        timeout=30,
    )
    print(f"[auto-bootstrap] Pushed new context ({len(blob)} b64 chars) and redeployed.")
    return True


def main():
    if not _dormant_check():
        return

    hrs = _hours_until_expiry()
    print(f"[auto-bootstrap] Current context expires in {hrs:.1f}h (threshold {REFRESH_THRESHOLD_HOURS}h).")
    if hrs > REFRESH_THRESHOLD_HOURS:
        print("[auto-bootstrap] Still fresh — nothing to do.")
        return

    api_key = os.environ["STEEL_API_KEY"]
    proxy_url = os.environ["STEEL_PROXY_URL"]

    print("[auto-bootstrap] Minting Steel session with auto-CAPTCHA + BYOP...")
    try:
        session = _mint_session(api_key, proxy_url)
    except RuntimeError as e:
        msg = str(e)
        if "400" in msg and ("captcha" in msg.lower() or "not available" in msg.lower()):
            print(
                "[auto-bootstrap] Steel plan does not include solveCaptcha — "
                "upgrade to Developer tier to activate the daemon. Exiting."
            )
            return
        print(f"[auto-bootstrap] Steel mint failed: {e}")
        return

    sid = session["id"]
    ws_url = f"wss://connect.steel.dev?apiKey={api_key}&sessionId={sid}"
    print(f"[auto-bootstrap] Session {sid[:8]}... — logging into HotelDO.")
    try:
        ctx = _login_and_capture(ws_url)
        n_cookies = len(ctx.get("cookies", []))
        print(f"[auto-bootstrap] Captured {n_cookies} cookies.")
        if n_cookies == 0:
            print("[auto-bootstrap] 0 cookies captured — login must have failed silently.")
            return
        _push_to_railway(ctx)
    except Exception as e:
        print(f"[auto-bootstrap] Login/capture failed: {type(e).__name__}: {e}")
    finally:
        _release(api_key, sid)


if __name__ == "__main__":
    main()
