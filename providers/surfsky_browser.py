"""Surfsky cloud browser integration.

Surfsky is a managed anti-detect browser service (docs.surfsky.io).
We create a one-time profile via their REST API, then connect
Playwright to the returned WebSocket URL the same way we connect to
a local CDP Chrome. From the scraper's perspective nothing changes
downstream — it gets a Playwright `context` / `page` like before.

Env vars (see README for details):
    SURFSKY_API_TOKEN   required
    SURFSKY_PROXY       optional proxy string to pin on the Surfsky session

Typical usage inside a scraper:

    with surfsky_session() as ctx:
        context, page = ctx
        page.goto("https://...")
        ...

If SURFSKY_API_TOKEN is not set, `surfsky_session()` raises
`SurfskyUnavailable` so callers can fall back to the legacy CDP path.
"""

from __future__ import annotations

import contextlib
import os
import time
from typing import Iterator, Tuple

import requests

_API_URL = "https://api-public.surfsky.io/profiles/one_time"


class SurfskyUnavailable(RuntimeError):
    """Raised when Surfsky credentials are missing or the session API fails.

    Caller is expected to fall back to the legacy browser path so a
    misconfiguration doesn't take the whole scraper down.
    """


def _create_profile(token: str, proxy: str | None = None, timeout: int = 30) -> dict:
    headers = {
        "Content-Type": "application/json",
        "X-Cloud-Api-Token": token,
    }
    data: dict = {}
    if proxy:
        data["proxy"] = proxy
    for attempt in range(3):
        try:
            resp = requests.post(_API_URL, headers=headers, json=data, timeout=timeout)
            if resp.status_code == 200:
                return resp.json()
            # 4xx: don't retry, user problem
            if 400 <= resp.status_code < 500:
                raise SurfskyUnavailable(
                    f"Surfsky profile create returned {resp.status_code}: {resp.text[:200]}"
                )
        except requests.RequestException as e:
            last = e
            if attempt == 2:
                raise SurfskyUnavailable(f"Surfsky API unreachable: {e}") from e
            time.sleep(1.5 * (attempt + 1))
            continue
        # 5xx: retry a couple times
        time.sleep(1.5 * (attempt + 1))
    raise SurfskyUnavailable("Surfsky profile create failed after 3 attempts")


@contextlib.contextmanager
def surfsky_session(proxy: str | None = None) -> Iterator[Tuple[object, object]]:
    """Open a Playwright CDP session against a fresh Surfsky profile.

    Yields (context, page). The browser is closed automatically on exit.
    Raises SurfskyUnavailable if not configured or the API is down — the
    caller should catch and fall back to a local browser.
    """
    token = (os.getenv("SURFSKY_API_TOKEN") or "").strip()
    if not token:
        raise SurfskyUnavailable("SURFSKY_API_TOKEN not set")
    proxy = proxy or (os.getenv("SURFSKY_PROXY") or "").strip() or None

    # Import here so the rest of the codebase doesn't pay the Playwright
    # import cost on every process boot. Scrapers already have it loaded.
    from playwright.sync_api import sync_playwright

    profile = _create_profile(token, proxy=proxy)
    ws_url = profile.get("ws_url") or profile.get("wsUrl")
    if not ws_url:
        raise SurfskyUnavailable(f"Surfsky response missing ws_url: {profile}")

    print(f"[Surfsky] Connected to fresh cloud profile", flush=True)

    # We own the sync_playwright lifecycle so the caller only manages the
    # browser context. Nesting sync_playwright across scrapers would blow
    # up with "sync_api inside event loop" errors.
    pw = sync_playwright().start()
    try:
        browser = pw.chromium.connect_over_cdp(ws_url)
        context = browser.contexts[0] if browser.contexts else browser.new_context()
        page = context.new_page() if not context.pages else context.pages[0]
        try:
            yield context, page
        finally:
            try:
                browser.close()
            except Exception:
                pass
    finally:
        try:
            pw.stop()
        except Exception:
            pass
