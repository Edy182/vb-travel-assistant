# -*- coding: utf-8 -*-
"""The page reader (document 35): opens ONE public link of a wholesaler's portal in a real browser and returns the text a person would see.

A separate service on purpose: Chromium takes ~300 MB while it lives and a page can hang it; the process that answers every franchise's WhatsApp must not share that. This service holds NO secret except the one that lets the bot call it, has no
database and no bucket, and takes nothing from the bot but a URL. Its rules are the same as `staff_bot_v2/links.py` (https, a host of the allowlist, no credentials, port 443) applied again here, plus the two a client cannot check: the name must
resolve to PUBLIC addresses only, and a redirect (or any navigation of the page) may only go to an allowed host. OWASP SSRF cheat sheet: allowlist first, then validate what the name resolves to; do not follow redirects blindly.
The sub-requests of the page (scripts, data) may go to any public host: the portals load their code from CDNs.

Known residual risk, declared: the name is resolved by us and again by the browser (DNS rebinding between the two). What limits it is that this service has nothing worth reaching: put it on a Railway service WITHOUT private-network access to the
others when the platform allows it, and keep its variables to `RENDERER_SECRET` and `LINK_ALLOWED_HOSTS`.
"""
from __future__ import annotations

import base64
import hmac
import ipaddress
import logging
import os
import socket
import threading
from dataclasses import dataclass
from urllib.parse import urlsplit

from flask import Flask, jsonify, request

log = logging.getLogger("renderer")

DEFAULT_ALLOWED_HOSTS = (".e-agencias.com", "portal.azabache.travel", "xiinbal.paquetedinamico.com", ".euromundo.com.mx", ".expediataap.com")
LOAD_TIMEOUT_MS = int(os.environ.get("RENDERER_TIMEOUT_MS", "25000"))
MAX_CHARS = 20_000
MAX_URL_CHARS = 600
WAIT_FOR_A_BROWSER_SECONDS = 30
ALLOWED_SCHEMES = ("https",)                         # constants, so a test can point the service at a local page; production never changes them
ALLOWED_PORTS = (None, 443)
SKIPPED_RESOURCES = {"media", "font"}               # images DO load: the logo of the wholesaler is one (document 35)
REDIRECTS = (301, 302, 303, 307, 308)
MAX_PICTURE_BYTES = 3_000_000                      # the model takes 5 MB per image; a larger capture is dropped, not shrunk

_one_browser = threading.Semaphore(1)
app = Flask(__name__)


def allowed_hosts() -> tuple[str, ...]:
    raw = os.environ.get("LINK_ALLOWED_HOSTS")
    return DEFAULT_ALLOWED_HOSTS if raw is None else tuple(h.strip().lower() for h in raw.split(",") if h.strip())


def host_allowed(host: str) -> bool:
    host = (host or "").lower().rstrip(".")
    for entry in allowed_hosts():
        if entry.startswith("."):
            if host.endswith(entry) and len(host) > len(entry):
                return True
        elif host == entry:
            return True
    return False


def acceptable_url(url: str) -> bool:
    """https, an allowed host, no credentials, port 443, not absurdly long."""
    if not isinstance(url, str) or len(url) > MAX_URL_CHARS:
        return False
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        return False
    return parts.scheme in ALLOWED_SCHEMES and bool(parts.hostname) and not parts.username and not parts.password and port in ALLOWED_PORTS and host_allowed(parts.hostname)


def resolves_to_public_only(host: str) -> bool:
    """Every address the name resolves to is a public one. A name that does not resolve is not."""
    try:
        found = socket.getaddrinfo(host, None)
    except (socket.gaierror, UnicodeError):
        return False
    if not found:
        return False
    for *_, address in found:
        ip = ipaddress.ip_address(address[0].split("%")[0])
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast or ip.is_unspecified:
            return False
    return True


@dataclass(frozen=True)
class Rendered:
    text: str
    picture: bytes | None       # the top of the page as a PNG, or None when it could not be taken


def render(url: str) -> Rendered:
    """The visible text of the page and a picture of its top. Raises `Refused(code)`."""
    from playwright.sync_api import Error as PlaywrightError
    from playwright.sync_api import sync_playwright

    if not _one_browser.acquire(timeout=WAIT_FOR_A_BROWSER_SECONDS):
        raise Refused("busy")
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(args=["--no-sandbox", "--disable-dev-shm-usage"])
            try:
                context = browser.new_context(viewport={"width": 1280, "height": 1600}, locale="es-MX", accept_downloads=False, service_workers="block")
                redirected = []

                def gate(route):
                    req = route.request
                    host = urlsplit(req.url).hostname or ""
                    if req.resource_type in SKIPPED_RESOURCES:
                        return route.abort()
                    if urlsplit(req.url).scheme not in ALLOWED_SCHEMES or not resolves_to_public_only(host):
                        return route.abort()
                    is_the_page = req.is_navigation_request() and req.frame == page.main_frame
                    if is_the_page and not acceptable_url(req.url):
                        redirected.append(req.url)       # the page tried to go somewhere that is not on the list
                        return route.abort()
                    # EVERY request is made here, by the service, with redirects OFF: Playwright does not route the hops of a redirect the browser follows by itself, so the browser would reach a host nobody checked (found by a
                    # mutation of the test, 2026-10-03). A redirect is refused: for the page it is "redirected"; a sub-resource that redirects is dropped. OWASP: do not follow redirects blindly.
                    try:
                        response = route.fetch(max_redirects=0, timeout=LOAD_TIMEOUT_MS)
                    except PlaywrightError:
                        return route.abort()
                    if response.status in REDIRECTS:
                        if is_the_page:
                            redirected.append(response.headers.get("location", ""))
                        return route.abort()
                    return route.fulfill(response=response)

                page = context.new_page()
                page.route("**/*", gate)
                page.set_default_timeout(LOAD_TIMEOUT_MS)
                try:
                    page.goto(url, wait_until="domcontentloaded", timeout=LOAD_TIMEOUT_MS)
                except PlaywrightError:
                    raise Refused("redirected" if redirected else "unreachable") from None
                try:  # what the page builds with JavaScript: wait for it to go quiet; one that never does is read as it is
                    page.wait_for_load_state("networkidle", timeout=LOAD_TIMEOUT_MS)
                except PlaywrightError:
                    pass
                if not acceptable_url(page.url):
                    raise Refused("redirected")
                text = page.inner_text("body")
                try:  # the top of the page, where the brand of the wholesaler is: a logo is a picture with no text, `inner_text` never sees it (the old bot's lesson, `crm/navegador.py`)
                    picture = page.screenshot(type="png", clip={"x": 0, "y": 0, "width": 1280, "height": 900})
                except PlaywrightError:
                    picture = None
                return Rendered(text, picture)
            finally:
                browser.close()
    finally:
        _one_browser.release()


class Refused(Exception):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


STATUS = {"not_allowed": 400, "busy": 503, "empty": 422, "unreachable": 502, "redirected": 502}


@app.get("/health")
def health():
    return {"ok": True}


@app.post("/render")
def render_endpoint():
    secret = os.environ.get("RENDERER_SECRET", "")
    given = request.headers.get("X-Renderer-Secret", "")
    if not secret or not hmac.compare_digest(secret.encode(), given.encode()):
        return jsonify(error="forbidden"), 403
    url = (request.get_json(silent=True) or {}).get("url")
    try:
        if not acceptable_url(url) or not resolves_to_public_only(urlsplit(url).hostname):
            raise Refused("not_allowed")
        rendered = render(url)
        text = (rendered.text or "").strip()
        if not text:
            raise Refused("empty")
    except Refused as refused:
        return jsonify(error=refused.code), STATUS[refused.code]
    except Exception:
        log.exception("render failed")
        return jsonify(error="unreachable"), 502
    picture = rendered.picture if rendered.picture and len(rendered.picture) <= MAX_PICTURE_BYTES else None
    return jsonify(text=text[:MAX_CHARS], picture=base64.b64encode(picture).decode("ascii") if picture else None)
