"""HotelDO Steel auth refresh — UI-callable version.

Same semantics as scripts/bootstrap_hoteldo_steel_auth.py, split into
two functions so a Flask endpoint (and a one-click frontend button) can
drive it without a terminal:

    start_session() -> dict
        Mints a Steel session and returns its id + viewer URL. The
        caller opens viewer URL, the human logs into HotelDO inside
        Steel's cloud Chrome, then triggers finish_session().

    finish_session(session_id, expires_at) -> dict
        Connects to the still-live Steel session over CDP, captures
        cookies + localStorage + sessionStorage via Playwright, and
        pushes context + session_id + expires_at to Railway. Triggers
        a redeploy so runtime scrapes pick up the fresh auth.

Both raise on hard errors so the endpoint can return a useful 4xx/5xx.
"""
import base64
import json
import os
import time
from urllib.parse import urlparse

import requests

HOTELDO_LOGIN_URL = "https://ag00098279-hoteldo.e-agencias.com/login/signin"

# Hobby plan caps timeout at 15 min; Developers caps at 6h. Override
# via STEEL_SESSION_TTL_MS if you upgrade.
DEFAULT_SESSION_TTL_MS = int(os.getenv("STEEL_SESSION_TTL_MS", str(15 * 60 * 1000)))


class AuthRefreshError(Exception):
    """Wraps any failure with a human-readable message for the API caller."""


def start_session(ttl_ms: int | None = None) -> dict:
    """Mint a Steel session for HotelDO auth capture.

    Returns: {session_id, viewer_url, expires_at, login_url}
    """
    api_key = (os.getenv("STEEL_API_KEY") or "").strip()
    if not api_key:
        raise AuthRefreshError("STEEL_API_KEY not set")

    ttl = int(ttl_ms or DEFAULT_SESSION_TTL_MS)
    body: dict = {"timeout": ttl}
    proxy_url = (os.getenv("STEEL_PROXY_URL") or "").strip()
    if proxy_url:
        body["useProxy"] = {"server": proxy_url}
    if os.getenv("STEEL_SOLVE_CAPTCHA", "").strip().lower() in ("1", "true", "yes"):
        body["solveCaptcha"] = True

    created_at = time.time()
    resp = requests.post(
        "https://api.steel.dev/v1/sessions",
        headers={"Content-Type": "application/json", "steel-api-key": api_key},
        json=body,
        timeout=30,
    )
    if resp.status_code not in (200, 201):
        raise AuthRefreshError(f"Steel /sessions returned {resp.status_code}: {resp.text[:300]}")

    sess = resp.json()
    sid = sess["id"]
    viewer_url = sess.get("sessionViewerUrl") or sess.get("debugUrl")
    expires_at = created_at + (ttl / 1000.0)

    return {
        "session_id": sid,
        "viewer_url": viewer_url,
        "expires_at": int(expires_at),
        "login_url": HOTELDO_LOGIN_URL,
        "ttl_seconds": int(ttl / 1000),
    }


def finish_session(session_id: str, expires_at: int) -> dict:
    """Capture auth context from a logged-in Steel session and push to Railway.

    Returns: {cookies_captured, blob_chars, railway_pushed, redeployed}
    """
    api_key = (os.getenv("STEEL_API_KEY") or "").strip()
    if not api_key:
        raise AuthRefreshError("STEEL_API_KEY not set")
    if not session_id:
        raise AuthRefreshError("session_id required")

    try:
        from playwright.sync_api import sync_playwright
    except ImportError as e:
        raise AuthRefreshError(f"playwright not installed in this environment: {e}")

    ws_url = f"wss://connect.steel.dev?apiKey={api_key}&sessionId={session_id}"
    context: dict = {}
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.connect_over_cdp(ws_url)
            if not browser.contexts:
                raise AuthRefreshError("Steel session has no browser contexts — was the window closed?")
            bctx = browser.contexts[0]
            state = bctx.storage_state()
            cookies = state.get("cookies", []) or []
            origins = state.get("origins", []) or []

            session_storage: dict = {}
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
                        origin = f"{urlparse(url).scheme}://{urlparse(url).netloc}"
                        session_storage.setdefault(origin, {}).update(ss)
                except Exception:
                    pass

            sanitized = []
            for c in cookies:
                pk = c.get("partitionKey", None)
                if pk is not None and not isinstance(pk, dict):
                    c = {k: v for k, v in c.items() if k != "partitionKey"}
                sanitized.append(c)
            context = {
                "cookies": sanitized,
                "origins": origins,
                "_sessionStorage": session_storage,
            }
            browser.close()
    except AuthRefreshError:
        raise
    except Exception as e:
        raise AuthRefreshError(f"CDP capture failed: {e}")

    n_cookies = len(context.get("cookies", []))
    if n_cookies == 0:
        raise AuthRefreshError(
            "0 cookies captured — login didn't persist. Make sure you're on the HotelDO "
            "dashboard (not the login page) before clicking 'I'm logged in'."
        )

    blob = base64.b64encode(json.dumps(context).encode("utf-8")).decode("ascii")

    rail_token = os.getenv("RAILWAY_API_TOKEN")
    rail_project = os.getenv("RAILWAY_PROJECT_ID")
    rail_env = os.getenv("RAILWAY_ENVIRONMENT_ID")
    rail_service = os.getenv("RAILWAY_SERVICE_ID")
    railway_pushed = False
    redeployed = False
    railway_error = None

    if all([rail_token, rail_project, rail_env, rail_service]):
        mutation = "mutation variableUpsert($input: VariableUpsertInput!) { variableUpsert(input: $input) }"
        env_pushes = [
            ("HOTELDO_STEEL_CONTEXT_B64", blob),
            ("HOTELDO_STEEL_SESSION_ID", session_id),
            ("HOTELDO_STEEL_SESSION_EXPIRES_AT", f"{int(expires_at)}"),
        ]
        try:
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
                    raise AuthRefreshError(f"Railway upsert of {name} failed: {r.status_code} {r.text[:200]}")
            railway_pushed = True

            rd = "mutation serviceInstanceRedeploy($serviceId: String!, $environmentId: String!) { serviceInstanceRedeploy(serviceId: $serviceId, environmentId: $environmentId) }"
            requests.post(
                "https://backboard.railway.app/graphql/v2",
                headers={"Authorization": f"Bearer {rail_token}", "Content-Type": "application/json"},
                json={"query": rd, "variables": {"serviceId": rail_service, "environmentId": rail_env}},
                timeout=30,
            )
            redeployed = True
        except AuthRefreshError as e:
            railway_error = str(e)
        except Exception as e:
            railway_error = f"Railway request failed: {e}"
    else:
        railway_error = "Railway env vars (RAILWAY_API_TOKEN/PROJECT_ID/ENVIRONMENT_ID/SERVICE_ID) missing"

    return {
        "cookies_captured": n_cookies,
        "blob_chars": len(blob),
        "session_id": session_id,
        "expires_at": int(expires_at),
        "railway_pushed": railway_pushed,
        "redeployed": redeployed,
        "railway_error": railway_error,
    }
