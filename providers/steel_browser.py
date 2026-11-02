"""Steel.dev cloud-browser integration.

Steel.dev is a managed anti-detect cloud browser purpose-built for
AI agents and scrapers. Cheaper than Surfsky at our scale ($99/mo
covers ~1200 browser-hours vs Surfsky's $199+), with lower stealth
benchmarks against DataDome but good enough for 85-90% of our traffic.
Failures fall through to the AI-agent tier.

Architecture identical to surfsky_browser.py — mint a session via REST,
return a WebSocket URL the scraper connects to with CDP. Zero change
to the scraper body downstream.

Env vars:
    STEEL_API_KEY       required
    STEEL_USE_PROXY     optional, "1" to enable Steel's residential proxy
    STEEL_SOLVE_CAPTCHA optional, "1" to auto-solve CAPTCHAs

If STEEL_API_KEY is not set, helpers raise SteelUnavailable so callers
can fall back to a local browser mode. Never take the scraper down on
a vendor outage.
"""

from __future__ import annotations

import os
import time
from typing import Optional

import requests

_SESSIONS_URL = "https://api.steel.dev/v1/sessions"
_CONNECT_URL = "wss://connect.steel.dev"


class SteelUnavailable(RuntimeError):
    """Raised when Steel credentials are missing or the session API fails."""


def _create_session(
    api_key: str,
    use_proxy: bool = False,
    solve_captcha: bool = False,
    session_context: Optional[dict] = None,
    proxy_url: Optional[str] = None,
    timeout: int = 30,
    session_timeout_ms: int = 900_000,  # 15 min — the Steel Hobby plan
                                         # ceiling. Longer sessions require
                                         # Developer/Pro. The heartbeat daemon
                                         # (scripts/hoteldo_session_heartbeat.py)
                                         # works AROUND the 15-min cap by
                                         # capturing a fresh session context
                                         # every ~10 min and pushing it to
                                         # Railway, so the next mint replays
                                         # cookies that still have valid
                                         # __cf_bm and chktkn — no captcha
                                         # re-prompt as long as the daemon is
                                         # running.
) -> dict:
    """Mint a one-time Steel session. Returns the full session dict so
    callers can extract whichever fields they need.

    `session_context` (optional): a dict previously captured from
    steel.sessions.context(id) — cookies + localStorage bound to Steel's
    fingerprint. Passing it makes the new session boot already
    authenticated against the target portal.

    `proxy_url` (optional, BYOP): a full `http://user:pass@host:port`
    URL Steel will route the session through. Used to pin a Mexican
    residential IP for HotelDO-style portals without paying for Steel's
    managed proxy tier. Takes precedence over `use_proxy`."""
    headers = {
        "Content-Type": "application/json",
        "steel-api-key": api_key,
    }
    # Pin session dimensions to match what agent clients declare to
    # Claude's Computer Use tool (display_width_px/display_height_px).
    # Mismatched viewports cause Claude's click coordinates to land
    # outside the real elements and the agent flails.
    vw = int(os.getenv("STEEL_VIEWPORT_WIDTH") or 1280)
    vh = int(os.getenv("STEEL_VIEWPORT_HEIGHT") or 768)
    body: dict = {
        "timeout": session_timeout_ms,
        "dimensions": {"width": vw, "height": vh},
    }
    if proxy_url:
        # Steel's BYOP schema: useProxy is an OBJECT with a `server` key
        # holding the full http[s]://user:pass@host:port URL. Not a
        # top-level proxyUrl string (that field doesn't exist and
        # silently fell through to Steel's managed proxy attempt,
        # which Free-tier rejects with ERR_TUNNEL_CONNECTION_FAILED).
        body["useProxy"] = {"server": proxy_url}
    elif use_proxy:
        body["useProxy"] = True
    if solve_captcha:
        body["solveCaptcha"] = True
    if session_context:
        body["sessionContext"] = session_context
    for attempt in range(3):
        try:
            resp = requests.post(_SESSIONS_URL, headers=headers, json=body, timeout=timeout)
            if resp.status_code in (200, 201):
                return resp.json()
            if 400 <= resp.status_code < 500:
                raise SteelUnavailable(
                    f"Steel /sessions returned {resp.status_code}: {resp.text[:200]}"
                )
        except requests.RequestException as e:
            if attempt == 2:
                raise SteelUnavailable(f"Steel API unreachable: {e}") from e
            time.sleep(1.5 * (attempt + 1))
            continue
        # 5xx — retry
        time.sleep(1.5 * (attempt + 1))
    raise SteelUnavailable("Steel /sessions failed after 3 attempts")


def _release_session(api_key: str, session_id: str) -> None:
    """Best-effort session release. Steel charges for browser-hours, so
    releasing promptly matters. Silent failure — if the release call
    doesn't land, Steel will garbage-collect after its idle timeout."""
    try:
        requests.post(
            f"{_SESSIONS_URL}/{session_id}/release",
            headers={"steel-api-key": api_key},
            timeout=10,
        )
    except requests.RequestException:
        pass


def _load_context_from_env(env_var: str) -> Optional[dict]:
    """Decode a base64'd JSON session_context blob from an env var.
    Returns None if unset / malformed. Used by scrapers to restore a
    previously-captured Steel authentication context.

    Also strips any already-expired cookies before returning — notably
    __cf_bm (Cloudflare's ~30-min Bot Management token), which issues
    challenges if replayed after expiry instead of letting the browser
    get a fresh one. Expired cookies in a session_context cause more
    problems than they solve."""
    import base64, json, time
    raw = (os.getenv(env_var) or "").strip()
    if not raw:
        return None
    try:
        data = json.loads(base64.b64decode(raw).decode("utf-8"))
    except Exception as e:
        print(f"[Steel] Failed to decode {env_var}: {e}", flush=True)
        return None
    cookies = data.get("cookies") or []
    now = time.time()
    kept, dropped = [], []
    for c in cookies:
        exp = c.get("expires")
        if exp and exp > 0 and exp < now:
            dropped.append(c.get("name"))
            continue
        kept.append(c)
    if dropped:
        print(f"[Steel] Dropped {len(dropped)} expired cookie(s) from context: {dropped}", flush=True)
    data["cookies"] = kept
    return data


def restore_session_storage(page, context_blob: dict) -> int:
    """Replay per-origin sessionStorage from a captured context. Called
    by agent/scraper code AFTER connecting to the Steel session but
    BEFORE navigating to the target URL — we register an init-script
    so that as soon as the matching origin loads, the script seeds
    sessionStorage with the captured values.

    Returns the number of keys restored (telemetry; 0 is fine if the
    site doesn't use sessionStorage).

    The `_sessionStorage` key in the context is a custom extension we
    add during bootstrap (see scripts/bootstrap_hoteldo_steel_auth.py).
    Steel's validator ignores unknown top-level keys, so the blob rides
    through their API unchanged.
    """
    ss_map = (context_blob or {}).get("_sessionStorage") or {}
    if not ss_map:
        return 0
    total = 0
    for origin, kv in ss_map.items():
        if not kv:
            continue
        # Use a tiny init-script that only fires on the matching origin.
        # Playwright pages have add_init_script on the context; for a
        # single-page session it's simpler to apply directly.
        js_kv = repr(kv)  # Python dict literal; JS can eval with JSON.parse safely below.
        script = (
            "(() => {"
            f" if (location.origin === {origin!r}) {{"
            f"   const kv = {json_lib_dumps(kv)};"
            "    for (const [k, v] of Object.entries(kv)) {"
            "      try { sessionStorage.setItem(k, v); } catch (e) {}"
            "    }"
            "  }"
            "})();"
        )
        try:
            page.add_init_script(script)
            total += len(kv)
        except Exception as e:
            print(f"[Steel] sessionStorage restore error on {origin}: {e}", flush=True)
    if total:
        print(f"[Steel] Staged {total} sessionStorage key(s) for restore on navigation", flush=True)
    return total


# Lazy import alias so the JS-escaping dict->JSON call doesn't need a
# global json import (the rest of the module uses json inside functions).
def json_lib_dumps(obj):
    import json as _json
    return _json.dumps(obj)


def reuse_or_mint_cdp_url(
    use_proxy: Optional[bool] = None,
    solve_captcha: Optional[bool] = None,
    session_context: Optional[dict] = None,
    context_env_var: Optional[str] = None,
    proxy_url: Optional[str] = None,
    session_id_env: str = "HOTELDO_STEEL_SESSION_ID",
    session_expires_env: str = "HOTELDO_STEEL_SESSION_EXPIRES_AT",
) -> tuple[str, str]:
    """Connect to an existing Steel session if one is set + still alive,
    else mint a fresh one (delegates to mint_cdp_url with its full args).

    Why session reuse: DataDome (HotelDO's bot-protection vendor) fingerprints
    the *browser* — TLS, canvas, WebGL — not just IP+cookies. When bootstrap
    runs in Steel session A and runtime mints fresh sessions B, C, D each
    with different fingerprints, DataDome sees 'same cookies but different
    browser' and challenges /trip/* paths even though the homepage loads fine.

    Reusing the same session for both bootstrap-time and runtime
    (same fingerprint A1 throughout) keeps DataDome consistent.

    Tradeoffs:
      - Higher per-bootstrap cost (paying for the long-lived session up
        front: ~$2-4 for a 2-4 hour session) but $0 per scrape afterward.
      - Effectively serializes scrapes — concurrent connects to the same
        Steel browser cause contention. Acceptable at Voyage's current
        traffic; revisit at 50+ franchisees.
      - Session expires (timeout reached or Steel kills it). Caller is
        expected to detect the auth bounce and fall back to a fresh
        bootstrap (manual). Not autonomous yet.

    Args mirror mint_cdp_url; the two extra ones name the env vars used
    to look up the live session ID and its absolute epoch expiry.
    """
    api_key = (os.getenv("STEEL_API_KEY") or "").strip()
    if not api_key:
        raise SteelUnavailable("STEEL_API_KEY not set")

    sid = (os.getenv(session_id_env) or "").strip()
    try:
        expires_at = float(os.getenv(session_expires_env) or 0)
    except ValueError:
        expires_at = 0.0
    now = time.time()
    # 60s safety margin so we don't reuse a session that's about to die mid-scrape.
    if sid and expires_at > now + 60:
        try:
            r = requests.get(
                f"{_SESSIONS_URL}/{sid}",
                headers={"Steel-API-Key": api_key},
                timeout=10,
            )
            if r.status_code == 200:
                status = (r.json() or {}).get("status", "")
                if status == "live":
                    ws_url = f"{_CONNECT_URL}?apiKey={api_key}&sessionId={sid}"
                    secs_left = int(expires_at - now)
                    print(
                        f"[Steel] Reusing existing session {sid[:8]} "
                        f"(expires in {secs_left}s)",
                        flush=True,
                    )
                    return ws_url, sid
                print(
                    f"[Steel] Existing session {sid[:8]} status={status!r} "
                    f"— minting fresh",
                    flush=True,
                )
            else:
                print(
                    f"[Steel] Existing session {sid[:8]} lookup HTTP "
                    f"{r.status_code} — minting fresh",
                    flush=True,
                )
        except Exception as e:
            print(f"[Steel] session-reuse check failed ({e}); minting fresh",
                  flush=True)
    elif sid:
        print(
            f"[Steel] Existing session {sid[:8]} expired or no expiry "
            f"recorded (now={int(now)}, expires={int(expires_at)}) "
            f"— minting fresh",
            flush=True,
        )

    return mint_cdp_url(
        use_proxy=use_proxy,
        solve_captcha=solve_captcha,
        session_context=session_context,
        context_env_var=context_env_var,
        proxy_url=proxy_url,
    )


class _SteelBrowser:
    """A Playwright browser connected to a Steel session. Closing it also releases the session (Steel charges by the browser-hour). Everything else is the browser's own."""

    def __init__(self, browser, api_key: str, session_id: str):
        self._browser, self._api_key, self._session_id = browser, api_key, session_id

    def __getattr__(self, name):
        return getattr(self._browser, name)

    def close(self):
        try:
            self._browser.close()
        finally:
            _release_session(self._api_key, self._session_id)


def launch_browser(p):
    """What the legacy scrapers call instead of `p.chromium.launch(headless=True)`. Unchanged by default; with `SCRAPER_BROWSER=steel` (the staff bot's worker has no Chromium installed) it opens a Steel session
    and connects to it, so the scraper's body runs as it always did."""
    if os.getenv("SCRAPER_BROWSER", "").strip().lower() != "steel":
        return p.chromium.launch(headless=True)
    ws_url, session_id = mint_cdp_url()
    return _SteelBrowser(p.chromium.connect_over_cdp(ws_url), (os.getenv("STEEL_API_KEY") or "").strip(), session_id)


def mint_cdp_url(use_proxy: Optional[bool] = None,
                 solve_captcha: Optional[bool] = None,
                 session_context: Optional[dict] = None,
                 context_env_var: Optional[str] = None,
                 proxy_url: Optional[str] = None) -> tuple[str, str]:
    """Return (ws_url, session_id) for a fresh Steel session.

    Callers pass ws_url to p.chromium.connect_over_cdp(...) exactly as
    they would a local CDP URL. Call `_release_session(key, session_id)`
    when done to stop the meter.

    `session_context`: if passed, the session boots already authenticated
    (skips the portal's login flow). Typically loaded from a provider-
    specific env var like HOTELDO_STEEL_CONTEXT_B64 — pass `context_env_var`
    to have this function do the decode itself.
    """
    api_key = (os.getenv("STEEL_API_KEY") or "").strip()
    if not api_key:
        raise SteelUnavailable("STEEL_API_KEY not set")
    if use_proxy is None:
        use_proxy = os.getenv("STEEL_USE_PROXY", "").strip().lower() in ("1", "true", "yes")
    if solve_captcha is None:
        solve_captcha = os.getenv("STEEL_SOLVE_CAPTCHA", "").strip().lower() in ("1", "true", "yes")
    if proxy_url is None:
        proxy_url = (os.getenv("STEEL_PROXY_URL") or "").strip() or None
    if session_context is None and context_env_var:
        session_context = _load_context_from_env(context_env_var)
    session = _create_session(
        api_key,
        use_proxy=use_proxy,
        solve_captcha=solve_captcha,
        session_context=session_context,
        proxy_url=proxy_url,
    )
    sid = session.get("id") or session.get("sessionId")
    if not sid:
        raise SteelUnavailable(f"Steel session response missing id: {session}")
    ws_url = f"{_CONNECT_URL}?apiKey={api_key}&sessionId={sid}"
    return ws_url, sid
