"""
HotelDO Steel-session heartbeat daemon.

Why this exists:
    DataDome's `__cf_bm` cookie has a ~30-minute TTL. When the cookie
    expires Cloudflare bot-manages our scraper into a captcha prompt
    that requires manual solving. The cookie rotates AUTOMATICALLY as
    long as the browser keeps making requests. So the cure for "captcha
    every 30 min" is not a smarter unlock but keeping the Steel session
    warm — periodic visits to a HotelDO page so `__cf_bm` refreshes
    inside the same session before it expires.

What this script does:
    Every HEARTBEAT_SECONDS (default 600 = 10 min) connect to the live
    Steel session via CDP, navigate to the HotelDO home, wait a few
    seconds for Cloudflare to issue/refresh `__cf_bm`, capture the
    fresh session context, push the updated context blob to Railway,
    and disconnect (without closing the session). Repeat.

Costs:
    Zero incremental. The Steel session is already minted with a 6-hour
    lifetime (providers/steel_browser.py); a 5-second heartbeat every
    10 minutes is well within the Developer plan's session-hour budget.

Failure modes:
    - Steel session expired or killed -> we re-mint via
      reuse_or_mint_cdp_url. The new session boots from the
      previously-captured HOTELDO_STEEL_CONTEXT_B64 so HotelDO sees a
      logged-in browser.
    - HotelDO home redirects to /login -> auth context stale. The
      daemon logs a clear message; the operator runs the manual
      refresh-cookies flow in the dashboard.
    - DataDome serves an interstitial challenge -> caught by URL/title
      check; logged. If it keeps happening on every heartbeat,
      automation alone can't keep up and we fall back to CapSolver or
      Computer Use (paid).

Usage:
    python scripts/hoteldo_session_heartbeat.py              # loop forever
    python scripts/hoteldo_session_heartbeat.py --once       # one tick + exit
    python scripts/hoteldo_session_heartbeat.py --interval 300

Deployment:
    Run as a long-lived Railway service. Same env it already has —
    STEEL_API_KEY, HOTELDO_STEEL_SESSION_ID, HOTELDO_STEEL_CONTEXT_B64,
    RAILWAY_API_TOKEN + ids for the context push-back.
"""

from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

try:
    from dotenv import load_dotenv
    load_dotenv(PROJECT_ROOT / ".env", override=True)
except ImportError:
    pass

import requests
from playwright.sync_api import sync_playwright

HOTELDO_URL = "https://ag00098279-hoteldo.e-agencias.com/"
DEFAULT_INTERVAL = 600  # 10 minutes — half of __cf_bm's 30-min TTL.


def log(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] heartbeat: {msg}", flush=True)


def _push_context_to_railway(blob_b64: str) -> bool:
    """Sync the freshly-captured Steel context back to Railway so the
    scraper picks it up on its next mint. No-op when Railway env vars
    are missing (e.g. running locally for testing)."""
    tok = os.getenv("RAILWAY_API_TOKEN")
    pid = os.getenv("RAILWAY_PROJECT_ID")
    eid = os.getenv("RAILWAY_ENVIRONMENT_ID")
    # Heartbeat may run on a different service (the worker) than the
    # service that consumes the context (the web service running the
    # scraper). Override with HOTELDO_CONTEXT_TARGET_SERVICE_ID when
    # cross-service write is needed; fall back to RAILWAY_SERVICE_ID
    # for the standalone / web-side case.
    sid = (os.getenv("HOTELDO_CONTEXT_TARGET_SERVICE_ID")
           or os.getenv("RAILWAY_SERVICE_ID"))
    if not all([tok, pid, eid, sid]):
        log("Railway env vars incomplete — skipping context push.")
        return False
    mutation = (
        "mutation variableUpsert($input: VariableUpsertInput!) "
        "{ variableUpsert(input: $input) }"
    )
    try:
        resp = requests.post(
            "https://backboard.railway.app/graphql/v2",
            headers={
                "Authorization": f"Bearer {tok}",
                "Content-Type": "application/json",
            },
            json={
                "query": mutation,
                "variables": {
                    "input": {
                        "projectId": pid,
                        "environmentId": eid,
                        "serviceId": sid,
                        "name": "HOTELDO_STEEL_CONTEXT_B64",
                        "value": blob_b64,
                    }
                },
            },
            timeout=60,
        )
        if resp.status_code == 200 and "errors" not in resp.json():
            log(f"Railway: HOTELDO_STEEL_CONTEXT_B64 updated ({len(blob_b64)} chars)")
            return True
        log(f"Railway push failed: {resp.status_code} {resp.text[:200]}")
    except Exception as e:
        log(f"Railway push exception: {type(e).__name__}: {e}")
    return False


def _capture_context_blob(session_id: str) -> str | None:
    """Pull the session's current cookies + storage from Steel as a base64
    JSON blob — same shape the scraper consumes via
    HOTELDO_STEEL_CONTEXT_B64. Returns None on failure."""
    key = os.getenv("STEEL_API_KEY", "").strip()
    if not key:
        return None
    try:
        r = requests.get(
            f"https://api.steel.dev/v1/sessions/{session_id}/context",
            headers={"steel-api-key": key},
            timeout=30,
        )
        if r.status_code != 200:
            log(f"Context fetch HTTP {r.status_code}: {r.text[:200]}")
            return None
        import base64 as _b64
        return _b64.b64encode(r.text.encode("utf-8")).decode("ascii")
    except Exception as e:
        log(f"Context fetch exception: {type(e).__name__}: {e}")
        return None


def tick() -> bool:
    """One heartbeat. Returns True on success, False on any failure."""
    from providers.steel_browser import reuse_or_mint_cdp_url, SteelUnavailable

    try:
        ws_url, session_id = reuse_or_mint_cdp_url(
            context_env_var="HOTELDO_STEEL_CONTEXT_B64"
        )
    except SteelUnavailable as e:
        log(f"Steel unavailable: {e}")
        return False
    log(f"connected to session {session_id[:8]}...")

    try:
        with sync_playwright() as pw:
            browser = pw.chromium.connect_over_cdp(ws_url)
            ctx = browser.contexts[0] if browser.contexts else browser.new_context()
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            try:
                page.goto(HOTELDO_URL, wait_until="domcontentloaded", timeout=60000)
                time.sleep(5)  # let Cloudflare re-issue __cf_bm
                url = page.url
                title = page.title()
            except Exception as e:
                log(f"goto failed: {e}")
                browser.close()
                return False
            browser.close()
    except Exception as e:
        log(f"playwright connect failed: {type(e).__name__}: {e}")
        return False

    if "login" in url.lower():
        log(f"AUTH STALE — HotelDO redirected to {url[:140]}. "
            "Run the dashboard refresh flow.")
        return False
    if "challenge" in url.lower() or "datadome" in title.lower():
        log(f"BOT CHALLENGE detected at {url[:140]} — Cloudflare/DataDome "
            "is escalating. Heartbeat alone cannot recover.")
        return False
    log(f"ok ({title!r} @ {url[:80]}...)")

    blob = _capture_context_blob(session_id)
    if blob:
        _push_context_to_railway(blob)
    else:
        log("context capture skipped (no blob returned)")
    return True


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--once", action="store_true",
                    help="Run a single heartbeat tick and exit.")
    ap.add_argument("--interval", type=int, default=DEFAULT_INTERVAL,
                    help=f"Seconds between ticks (default {DEFAULT_INTERVAL}).")
    args = ap.parse_args()

    if args.once:
        ok = tick()
        return 0 if ok else 1

    log(f"daemon starting; interval={args.interval}s")
    consecutive_failures = 0
    while True:
        try:
            ok = tick()
        except KeyboardInterrupt:
            log("interrupted; exiting")
            return 0
        except Exception as e:
            log(f"tick crashed: {type(e).__name__}: {e}")
            ok = False
        if ok:
            consecutive_failures = 0
        else:
            consecutive_failures += 1
            if consecutive_failures >= 3:
                log(f"⚠️  {consecutive_failures} consecutive failures — "
                    "session likely needs manual refresh in the dashboard")
        time.sleep(args.interval)


if __name__ == "__main__":
    sys.exit(main())
