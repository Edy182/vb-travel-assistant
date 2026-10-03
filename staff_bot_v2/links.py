# -*- coding: utf-8 -*-
"""Reading the link of a wholesaler's quote (document 35): a salesperson pastes the public link a portal gives them to share with their client, and the page becomes material for the registration like any text.

**Who opens it: a separate service, never this one.** Many portals build the quote in the browser (HotelDO's are public but arrive as empty templates without JavaScript), so a real browser is needed. It runs in its own Railway service
(`renderer/`), not inside the bot: a browser that eats memory or crashes must not take down the process that answers every franchise's WhatsApp, and the service can be given nothing else to reach. This module is only the CLIENT and the
rules about WHICH links are opened.

**Which links: an allowlist, never "any URL".** The URL comes from a message, so it is untrusted input; OWASP's SSRF guidance is to match the host against an allowlist and not to accept arbitrary URLs
([cheat sheet](https://cheatsheetseries.owasp.org/cheatsheets/Server_Side_Request_Forgery_Prevention_Cheat_Sheet.html)). Only `https`, only a host of `ALLOWED_HOSTS` (an entry starting with a dot also allows its subdomains: the agencies of HotelDO
each have their own, `ag00098279-hoteldo.e-agencias.com`), no credentials in the address, no odd port. The renderer applies the SAME rules again, resolves the name and refuses private addresses, and refuses a redirect to a host that is not allowed:
a defence in two places, because this one can be bypassed by a bug and that one by a misconfiguration. Only a link the SALESPERSON wrote in their own message is opened (document 24): one found inside a forwarded chat is plain text.

**Being on the list means the bot MAY open the portal, not that it can read the quote**: a link that asks for a login shows the login screen (the old bot's comment, `crm/extraction.py`). Each portal is confirmed with a real link; until then its entry says so (document 35).

Nothing in this file imports `langgraph` or `langchain`.
"""
from __future__ import annotations

import base64
import logging
import os
import re
from dataclasses import dataclass
from urllib.parse import urlsplit

import requests

log = logging.getLogger(__name__)

# The portals of the wholesalers the franchises use. A leading dot allows the subdomains too. HotelDO, Azabache (Travel Inn) and Xiinbal are the ones already in this repo's providers; the Euromundo and Expedia TAAP
# entries are their public portals found on the web (2026-10-03): the exact shape of the link each one shares with a client is NOT confirmed (document 35). `LINK_ALLOWED_HOSTS` (comma separated) replaces the list.
DEFAULT_ALLOWED_HOSTS = (".e-agencias.com", "portal.azabache.travel", "xiinbal.paquetedinamico.com", ".euromundo.com.mx", ".expediataap.com")
MAX_LINKS = 2                         # per message
MAX_URL_CHARS = 600
CALL_TIMEOUT_SECONDS = 60             # the renderer waits up to ~30 s for a free browser and ~25 s to load a page
_URL = re.compile(r"https?://[^\s<>\"'«»]+", re.IGNORECASE)


class LinkError(Exception):
    """A link could not be read. `str(error)` is a phrase that finishes "No pude abrir el enlace de <host>: ..." """


def allowed_hosts() -> tuple[str, ...]:
    raw = os.environ.get("LINK_ALLOWED_HOSTS")
    if raw is None:
        return DEFAULT_ALLOWED_HOSTS
    return tuple(h.strip().lower() for h in raw.split(",") if h.strip())


def host_allowed(host: str, allowed: tuple[str, ...] | None = None) -> bool:
    host = (host or "").lower().rstrip(".")
    for entry in (allowed if allowed is not None else allowed_hosts()):
        if entry.startswith("."):
            if host.endswith(entry) and len(host) > len(entry):
                return True
        elif host == entry:
            return True
    return False


def clean_url(url: str) -> str | None:
    """The URL as it can be opened: `https`, an allowed host, no credentials, the default port, a sensible length. None when it cannot."""
    url = url.rstrip(".,;:!?)]}")
    if len(url) > MAX_URL_CHARS:
        return None
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        return None
    if parts.scheme != "https" or not parts.hostname or parts.username or parts.password or port not in (None, 443):
        return None
    return url if host_allowed(parts.hostname) else None


def urls_in(text: str) -> list[str]:
    """Every distinct address in the text, in order, as written (not yet checked)."""
    seen: list[str] = []
    for found in _URL.findall(text or ""):
        found = found.rstrip(".,;:!?)]}")
        if found not in seen:
            seen.append(found)
    return seen


def without_urls(text: str) -> str:
    """The text with its addresses taken out: what the person wrote besides the link."""
    return " ".join(_URL.sub(" ", text or "").split())


def host_of(url: str) -> str:
    try:
        return urlsplit(url).hostname or "ese sitio"
    except ValueError:
        return "ese sitio"


@dataclass(frozen=True)
class Page:
    host: str
    text: str
    picture: bytes | None = None      # the top of the page as a PNG: where the logo of the wholesaler is (`read_page_brand`)


def read_link(url: str, *, session=None) -> Page:
    """The text of the page as a browser shows it, from the renderer service. Raises `LinkError`."""
    base, secret = os.environ.get("RENDERER_URL", "").rstrip("/"), os.environ.get("RENDERER_SECRET", "")
    if not base or not secret:
        raise LinkError("todavía no puedo abrir enlaces")
    try:
        response = (session or requests).post(f"{base}/render", json={"url": url}, headers={"X-Renderer-Secret": secret}, timeout=CALL_TIMEOUT_SECONDS)
    except requests.RequestException:
        log.warning("the renderer did not answer", exc_info=True)
        raise LinkError("el lector de páginas no respondió; inténtalo en un momento") from None
    if response.status_code == 200:
        data = response.json()
        text = (data.get("text") or "").strip()
        if not text:
            raise LinkError("la página cargó vacía")
        return Page(host_of(url), text, _picture(data.get("picture")))
    reason = ""
    try:
        reason = (response.json() or {}).get("error", "")
    except ValueError:
        pass
    raise LinkError(REASONS.get(reason, "no pude leer la página"))


PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
MAX_PICTURE_BYTES = 3_000_000


def _picture(encoded) -> bytes | None:
    """The picture the renderer sent, only if it really is a PNG of a sensible size: it goes to the model as an image, and what is not one is dropped (the text is still read)."""
    try:
        data = base64.b64decode(encoded, validate=True) if isinstance(encoded, str) and encoded else None
    except ValueError:
        return None
    return data if data and data.startswith(PNG_SIGNATURE) and len(data) <= MAX_PICTURE_BYTES else None


def as_material(page: Page, brand: str | None = None) -> str:
    """The page as the text `read_material` reads: its host, the brand its logo shows (when it could be read) and its text."""
    return "\n".join(part for part in (f"[Enlace: {page.host}]", f"Mayorista (logo de la página): {brand}" if brand else "", page.text) if part)


REASONS = {
    "not_allowed": "ese portal no está en la lista de los que abro",
    "busy": "el lector de páginas está ocupado; inténtalo en un momento",
    "empty": "la página cargó vacía",
    "unreachable": "la página no abrió",
    "redirected": "la página me mandó a otro sitio",
}


def open_links(text: str, *, reader=None) -> tuple[list[Page], list[str]]:
    """(the pages of the allowed links of `text`; a note for each link that could not be read). Only the first `MAX_LINKS` addresses are looked at. A link to a site that is not on the list is said, never opened."""
    reader = reader or read_link
    pages, notes = [], []
    for address in urls_in(text)[:MAX_LINKS]:
        host = host_of(address)
        cleaned = clean_url(address)
        if cleaned is None:
            notes.append(f"No abro el enlace de {host}: solo abro los de los portales de mayoristas autorizados.")
            continue
        try:
            page = reader(cleaned)
        except LinkError as error:
            notes.append(f"No pude abrir el enlace de {host}: {error}.")
            continue
        pages.append(page)
    return pages, notes


__all__ = ["DEFAULT_ALLOWED_HOSTS", "LinkError", "MAX_LINKS", "Page", "allowed_hosts", "as_material", "clean_url", "host_allowed", "open_links", "read_link", "urls_in", "without_urls"]
