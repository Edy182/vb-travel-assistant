"""One-time bootstrap: capture a Steel.dev auth context for HotelDO.

Why this script exists:
  HotelDO's DataDome binds cookies to the browser fingerprint + IP that
  issued them. Cookies captured in your local Chrome don't work when
  replayed from a Steel cloud browser. Solution: log into HotelDO once
  INSIDE a Steel session, capture that session's auth context, and
  replay it on every subsequent scrape — context stays bound to Steel.

What this script does:
  1. Creates a Steel session and opens its Session Viewer URL in your
     default browser — you see Steel's cloud Chrome live.
  2. You log into HotelDO manually in that window (solve any CAPTCHA).
  3. Once you hit the HotelDO dashboard, press Enter in the terminal.
  4. The script calls client.sessions.context(session.id), captures the
     cookies + localStorage blob Steel just built up, base64-encodes it,
     and pushes it to Railway as HOTELDO_STEEL_CONTEXT_B64.
  5. From that point every scrape starts already authenticated — no
     login, no CAPTCHA, no cookie refresh ceremony.

Run once, re-run only when HotelDO invalidates the session (likely
weeks apart, not daily).

    python scripts/bootstrap_hoteldo_steel_auth.py

Requires STEEL_API_KEY + RAILWAY_* env vars in .env.
"""

import base64
import json
import os
import sys
import time
import webbrowser
from pathlib import Path

import requests

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

try:
    from dotenv import load_dotenv
    load_dotenv(PROJECT_ROOT / ".env", override=True)
except ImportError:
    pass

HOTELDO_LOGIN_URL = "https://ag00098279-hoteldo.e-agencias.com/login/signin"


def main():
    api_key = (os.getenv("STEEL_API_KEY") or "").strip()
    if not api_key:
        print("ERROR: STEEL_API_KEY not set in .env")
        sys.exit(1)

    # Session-reuse mode: create a 2-hour session and KEEP IT ALIVE after
    # capture. Runtime scrapes connect to THIS session id (consistent
    # browser fingerprint), instead of minting fresh sessions whose
    # different fingerprints DataDome rejects. Tradeoff: pre-pay for the
    # full 2 hours up front (~$2-4) but per-scrape cost drops to $0 and
    # auth bounces stop. After 2h the session naturally expires and the
    # human re-runs this script.
    SESSION_TTL_MS = int(os.getenv("STEEL_SESSION_TTL_MS", str(2 * 60 * 60 * 1000)))
    body: dict = {"timeout": SESSION_TTL_MS}
    proxy_url = (os.getenv("STEEL_PROXY_URL") or "").strip()
    if proxy_url:
        body["useProxy"] = {"server": proxy_url}
        print(f"Using BYOP proxy (len={len(proxy_url)} chars)")
    if os.getenv("STEEL_SOLVE_CAPTCHA", "").strip().lower() in ("1", "true", "yes"):
        body["solveCaptcha"] = True
        print("Auto-CAPTCHA enabled")

    print(f"Creating Steel session ({SESSION_TTL_MS // 60000}-min timeout)...")
    import time as _time
    session_created_at = _time.time()
    resp = requests.post(
        "https://api.steel.dev/v1/sessions",
        headers={"Content-Type": "application/json", "steel-api-key": api_key},
        json=body,
        timeout=30,
    )
    if resp.status_code not in (200, 201):
        print(f"ERROR: Steel /sessions returned {resp.status_code}: {resp.text}")
        sys.exit(1)
    session = resp.json()
    sid = session["id"]
    viewer_url = session.get("sessionViewerUrl") or session.get("debugUrl")
    # Compute absolute epoch when the session expires (Steel kills it then).
    session_expires_at = session_created_at + (SESSION_TTL_MS / 1000.0)

    print(f"\n  Session ID: {sid}")
    print(f"  Viewer URL: {viewer_url}\n")
    print("Opening Steel's Session Viewer in your default browser.")
    print("In that window:")
    print(f"  1. Navigate to {HOTELDO_LOGIN_URL}")
    print("  2. Log in with your HotelDO credentials")
    print("  3. Solve any CAPTCHA / DataDome challenge")
    print("  4. Wait until you land on the HotelDO dashboard (URL loses '/login')")
    print()
    if viewer_url:
        webbrowser.open(viewer_url)

    input("When you're on the HotelDO dashboard inside Steel, press Enter to capture the auth context... ")

    # Steel's native GET /sessions/{id}/context endpoint was returning
    # empty {} for manual-login flows — cookies weren't synced back to
    # the API by the time we queried. Instead, connect directly to the
    # still-live Steel session over CDP and use Playwright's
    # storage_state() — battle-tested cookie + localStorage extraction
    # that always reads what the browser actually has.
    print("\nCapturing session state via Playwright CDP...")
    # Always build the CDP URL with apiKey — Steel's returned
    # websocketUrl omits it and Playwright's connect_over_cdp then
    # fails with 502 Bad Gateway because Steel's CDP proxy rejects
    # anonymous connections.
    ws_url = f"wss://connect.steel.dev?apiKey={api_key}&sessionId={sid}"
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print("ERROR: playwright not installed in this venv")
        _release(api_key, sid)
        sys.exit(1)

    context: dict = {}
    with sync_playwright() as pw:
        browser = pw.chromium.connect_over_cdp(ws_url)
        if not browser.contexts:
            print("ERROR: Steel session has no browser contexts — did you close the window?")
            _release(api_key, sid)
            sys.exit(1)
        bctx = browser.contexts[0]
        state = bctx.storage_state()
        cookies = state.get("cookies", []) or []
        origins = state.get("origins", []) or []

        # storage_state() covers cookies + localStorage but NOT
        # sessionStorage (per-tab, not persisted) or IndexedDB. HotelDO
        # has been session-stuck even with valid cookies, so capture
        # sessionStorage explicitly from every open page and merge it
        # into the context under a custom key the replay side knows
        # about. Cheap; nothing breaks if sessionStorage is empty.
        session_storage = {}
        for pg in bctx.pages:
            try:
                url = pg.url
                if not url or url.startswith("about:"):
                    continue
                ss = pg.evaluate(
                    "() => { const o = {}; for (let i = 0; i < sessionStorage.length; i++) "
                    "{ const k = sessionStorage.key(i); o[k] = sessionStorage.getItem(k); } return o; }"
                )
                if ss:
                    # Key by origin so the replay side can restore per-origin.
                    from urllib.parse import urlparse
                    origin = f"{urlparse(url).scheme}://{urlparse(url).netloc}"
                    session_storage.setdefault(origin, {}).update(ss)
            except Exception as e:
                print(f"  sessionStorage capture on {pg.url}: {e}")

        # Steel's session_context schema matches Playwright's storage_state
        # 1:1 (cookies + origins containing localStorage), with ONE gotcha:
        # Playwright emits `partitionKey` as a string on some CHIPS cookies,
        # but Steel's validator requires an object. Drop the field when
        # it's not a dict — simpler than mapping to {} and never broken a
        # real cookie in practice.
        sanitized = []
        for c in cookies:
            pk = c.get("partitionKey", None)
            if pk is not None and not isinstance(pk, dict):
                c = {k: v for k, v in c.items() if k != "partitionKey"}
            sanitized.append(c)
        context = {
            "cookies": sanitized,
            "origins": origins,
            # Custom key — Steel's validator ignores unknown top-level
            # keys, so this rides along safely. Replay-side code reads
            # it and restores via add_init_script.
            "_sessionStorage": session_storage,
        }
        browser.close()

    n_cookies = len(context.get("cookies", []))
    n_origins = len(context.get("origins", []))
    ss = context.get("_sessionStorage", {}) or {}
    n_ss_origins = len(ss)
    n_ss_keys = sum(len(v) for v in ss.values())
    print(f"  Captured: {n_cookies} cookies across {n_origins} origins "
          f"({len(json.dumps(context))} bytes)")
    print(f"  sessionStorage: {n_ss_keys} keys across {n_ss_origins} origins")
    if n_ss_origins:
        for origin, kvs in ss.items():
            print(f"    {origin}: {list(kvs.keys())}")
    if n_cookies == 0:
        print("WARNING: 0 cookies captured — login didn't persist. Re-run and make sure")
        print("         you're on the HotelDO dashboard (NOT the login page) before pressing Enter.")
        _release(api_key, sid)
        sys.exit(1)

    # Base64-encode for Railway env var transport.
    blob = base64.b64encode(json.dumps(context).encode("utf-8")).decode("ascii")

    # Push to Railway.
    rail_token = os.getenv("RAILWAY_API_TOKEN")
    rail_project = os.getenv("RAILWAY_PROJECT_ID")
    rail_env = os.getenv("RAILWAY_ENVIRONMENT_ID")
    rail_service = os.getenv("RAILWAY_SERVICE_ID")
    if all([rail_token, rail_project, rail_env, rail_service]):
        print("\nPushing HOTELDO_STEEL_CONTEXT_B64 + session-reuse vars to Railway...")
        mutation = "mutation variableUpsert($input: VariableUpsertInput!) { variableUpsert(input: $input) }"
        # Three vars to upsert: the auth context, the session id (so
        # runtime can reuse it), and the absolute epoch expiry (so runtime
        # knows when to fall back to a fresh mint).
        env_pushes = [
            ("HOTELDO_STEEL_CONTEXT_B64", blob),
            ("HOTELDO_STEEL_SESSION_ID", sid),
            ("HOTELDO_STEEL_SESSION_EXPIRES_AT", f"{session_expires_at:.0f}"),
        ]
        push_ok = True
        for name, value in env_pushes:
            r = requests.post(
                "https://backboard.railway.app/graphql/v2",
                headers={"Authorization": f"Bearer {rail_token}", "Content-Type": "application/json"},
                json={
                    "query": mutation,
                    "variables": {
                        "input": {
                            "projectId": rail_project,
                            "environmentId": rail_env,
                            "serviceId": rail_service,
                            "name": name,
                            "value": value,
                        }
                    },
                },
                timeout=30,
            )
            if r.status_code != 200 or "errors" in r.json():
                push_ok = False
                print(f"  Railway push of {name} failed: {r.status_code} {r.text[:200]}")
                break
            print(f"  Pushed {name} ({len(value)} chars)")
        if push_ok:
            print("  Railway env updated. Triggering redeploy...")
            rd = "mutation serviceInstanceRedeploy($serviceId: String!, $environmentId: String!) { serviceInstanceRedeploy(serviceId: $serviceId, environmentId: $environmentId) }"
            requests.post(
                "https://backboard.railway.app/graphql/v2",
                headers={"Authorization": f"Bearer {rail_token}", "Content-Type": "application/json"},
                json={"query": rd, "variables": {"serviceId": rail_service, "environmentId": rail_env}},
                timeout=30,
            )
            ttl_min = int((session_expires_at - _time.time()) / 60)
            print(
                f"  Redeploy triggered. Runtime scrapes will REUSE Steel session\n"
                f"    {sid}\n"
                f"  for the next ~{ttl_min} minutes. After that, re-run this\n"
                f"  bootstrap to refresh."
            )
        else:
            print("\n  Manual fallback — copy these values into Railway:")
            print(f"    HOTELDO_STEEL_CONTEXT_B64 = {blob[:40]}...")
            print(f"    HOTELDO_STEEL_SESSION_ID = {sid}")
            print(f"    HOTELDO_STEEL_SESSION_EXPIRES_AT = {session_expires_at:.0f}")
    else:
        print("\nRailway creds missing in .env — manual step:")
        print("  Add these values to Railway, then redeploy:")
        print(f"    HOTELDO_STEEL_CONTEXT_B64 = {blob[:40]}... ({len(blob)} chars)")
        print(f"    HOTELDO_STEEL_SESSION_ID = {sid}")
        print(f"    HOTELDO_STEEL_SESSION_EXPIRES_AT = {session_expires_at:.0f}")

    # Session-reuse mode: do NOT call _release here. The session must stay
    # alive for runtime scrapes to attach to it. It will expire naturally
    # after the configured timeout. If you want to abort early, call
    # _release(api_key, sid) manually or use the Steel dashboard.
    print("\nDone. Session left ALIVE for reuse.")


def _release(api_key: str, sid: str) -> None:
    try:
        requests.post(
            f"https://api.steel.dev/v1/sessions/{sid}/release",
            headers={"steel-api-key": api_key},
            timeout=10,
        )
    except Exception:
        pass


if __name__ == "__main__":
    main()
