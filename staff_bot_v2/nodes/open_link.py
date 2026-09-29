# -*- coding: utf-8 -*-
"""`open_link` for the documents subgraph (rule DOC-07, document 09): opens a
web link the salesperson sent and returns the page's text, so the link can be
saved with what it says. No model.

THE DANGER (SSRF, server-side request forgery): the address is chosen by
someone else and OUR server opens it. Pointed at an internal address, it would
read things only our infrastructure can reach (a cloud metadata service, the
database's private network). Only the salesperson's own message triggers this
(document 24), but a mistaken or forwarded link must not become a hole.

Defences, following OWASP's SSRF Prevention Cheat Sheet
(cheatsheetseries.owasp.org, read 2026-09-28):
- Only `http` and `https`; only ports 80 and 443; no `user:password@` in the address.
- The name is resolved here and EVERY address it resolves to (IPv4 and IPv6)
  must be publicly routable. One private address in the answer refuses the link.
  The check is a positive rule (globally routable), not a list of bad ranges,
  because lists are bypassed. `ipaddress.is_global` alone is NOT enough, measured
  2026-09-28: it calls multicast (224.0.0.1) global, and calls NAT64 addresses
  such as 64:ff9b::7f00:1 (which reaches 127.0.0.1 on a NAT64 network) global.
  Both are refused explicitly, and addresses that embed an IPv4 (mapped, 6to4,
  Teredo) are checked through it.
- The check runs on the RESOLVED address, never on the text of the link, so the
  many spellings of 127.0.0.1 (`2130706433`, `127.1`, `0x7f.1`; Linux resolves them,
  Windows doesn't) all end up refused the same way.
- DNS rebinding: after validating, the connection goes to the address that was
  validated, not to the name again (so the name can't answer differently the
  second time). For https the certificate is still checked against the name.
- Redirects: OWASP suggests turning them off. Wholesalers' short links and portals
  redirect constantly, so up to 3 are followed, and EVERY hop goes through all the
  checks above again (deviation, declared).
- Limits: 8 s per operation and 15 s in total, at most 2 MB read, and only text pages
  are read (HTML or plain text). Compressed responses aren't accepted (we ask for none).

What comes back is data, never an instruction: the page text is stored as plain
text and the model that later reads it treats it as third-party content (document 24).

The link is still worth saving when the page can't be read or says nothing (a
JavaScript-built portal opens but brings no data: an old real problem), so failures
are RETURNED as a refusal, not raised.

Nothing in this file imports `langgraph` or `langchain`.
"""
from __future__ import annotations

import http.client
import ipaddress
import re
import socket
import ssl
import time
from dataclasses import dataclass
from enum import StrEnum
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit

ALLOWED_PORTS = (80, 443)
MAX_REDIRECTS = 3
MAX_BYTES = 2 * 1024 * 1024
MAX_TEXT_CHARS = 200_000
MIN_USEFUL_TEXT_CHARS = 200  # a proposal: below this a page "says nothing" (JavaScript-built portals)
TIMEOUT_SECONDS = 8.0
TOTAL_SECONDS = 15.0
USER_AGENT = "VoyageBot/1.0 (+link preview)"

_NAT64 = (ipaddress.ip_network("64:ff9b::/96"), ipaddress.ip_network("64:ff9b:1::/48"))


class LinkRefusal(StrEnum):
    BAD_URL = "bad_url"
    NOT_HTTP = "not_http"
    HAS_CREDENTIALS = "has_credentials"
    BAD_PORT = "bad_port"
    DNS_FAILED = "dns_failed"
    NOT_PUBLIC = "not_public"
    TOO_MANY_REDIRECTS = "too_many_redirects"
    TIMEOUT = "timeout"
    CONNECTION_FAILED = "connection_failed"
    HTTP_ERROR = "http_error"
    NOT_TEXT = "not_text"


@dataclass(frozen=True)
class OpenedLink:
    """`refusal` None means the page was opened and read. `useful_text` False
    means it opened but says (almost) nothing: save the link and say so."""
    final_url: str
    refusal: LinkRefusal | None = None
    status: int | None = None
    title: str = ""
    text: str = ""
    useful_text: bool = False
    truncated: bool = False


class _Stop(Exception):
    def __init__(self, refusal: LinkRefusal, status: int | None = None):
        self.refusal, self.status = refusal, status


def is_public_address(address: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    """A positive rule: globally routable, and not one of the cases `is_global`
    wrongly lets through (see the module docstring)."""
    if address.is_multicast:
        return False
    if isinstance(address, ipaddress.IPv6Address):
        if any(address in net for net in _NAT64):
            return False
        embedded = [address.ipv4_mapped, address.sixtofour, *(address.teredo or ())]
        if any(v4 is not None and not is_public_address(v4) for v4 in embedded):
            return False
    return address.is_global


def _check_url(url: str) -> tuple[str, str, int, str]:
    """(scheme, host, port, path and query) or a `_Stop`."""
    if not url or re.search(r"[\s\\\x00-\x1f]", url):
        raise _Stop(LinkRefusal.BAD_URL)
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        raise _Stop(LinkRefusal.BAD_URL) from None
    scheme = parts.scheme.lower()
    if scheme not in ("http", "https"):
        raise _Stop(LinkRefusal.NOT_HTTP)
    if parts.username is not None or parts.password is not None:
        raise _Stop(LinkRefusal.HAS_CREDENTIALS)
    host = (parts.hostname or "").rstrip(".").lower()
    if not host:
        raise _Stop(LinkRefusal.BAD_URL)
    port = port or (443 if scheme == "https" else 80)
    if port not in ALLOWED_PORTS:
        raise _Stop(LinkRefusal.BAD_PORT)
    target = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
    return scheme, host, port, target


def _resolve_public(host: str, port: int, resolver) -> list[str]:
    """Every address the name resolves to, all of them public, or a `_Stop`."""
    try:
        infos = resolver(host, port, type=socket.SOCK_STREAM)
    except (socket.gaierror, UnicodeError, OSError):
        raise _Stop(LinkRefusal.DNS_FAILED) from None
    found = sorted({info[4][0].split("%")[0] for info in infos})
    if not found:
        raise _Stop(LinkRefusal.DNS_FAILED)
    addresses = [ipaddress.ip_address(a) for a in found]
    if not all(is_public_address(a) for a in addresses):
        raise _Stop(LinkRefusal.NOT_PUBLIC)  # ONE private address in the answer is enough to refuse
    return [str(a) for a in sorted(addresses, key=lambda a: (a.version, a.packed))]  # IPv4 first


class _PinnedHTTPConnection(http.client.HTTPConnection):
    """Connects to the address we validated, not to the name again."""

    def __init__(self, host, port, *, ip, timeout, connect):
        super().__init__(host, port, timeout=timeout)
        self._ip, self._connect = ip, connect

    def connect(self):
        self.sock = self._connect((self._ip, self.port), self.timeout)


class _PinnedHTTPSConnection(http.client.HTTPSConnection):
    """Same, and the certificate is still checked against the NAME (SNI too)."""

    def __init__(self, host, port, *, ip, timeout, connect):
        super().__init__(host, port, timeout=timeout, context=ssl.create_default_context())
        self._ip, self._connect = ip, connect

    def connect(self):
        raw = self._connect((self._ip, self.port), self.timeout)
        self.sock = self._context.wrap_socket(raw, server_hostname=self.host)


class _TextExtractor(HTMLParser):
    """The visible text of a page: no scripts, styles or hidden containers."""
    _SKIP = {"script", "style", "noscript", "template", "svg", "head", "iframe", "object"}
    _BREAK = {"p", "div", "br", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "section", "article", "table", "ul", "ol"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self._skip = 0
        self._in_title = False
        self.title_parts: list[str] = []
        self.parts: list[str] = []

    def handle_starttag(self, tag, attrs):
        if tag == "title":
            self._in_title = True
        if tag in self._SKIP:
            self._skip += 1
        if tag in self._BREAK:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag == "title":
            self._in_title = False
        if tag in self._SKIP and self._skip:
            self._skip -= 1
        if tag in self._BREAK:
            self.parts.append("\n")

    def handle_data(self, data):
        if self._in_title:
            self.title_parts.append(data)
        elif not self._skip:
            self.parts.append(data)


def extract_text(html: str) -> tuple[str, str]:
    """(title, visible text), whitespace collapsed."""
    parser = _TextExtractor()
    parser.feed(html)
    parser.close()
    lines = (re.sub(r"[ \t\r\f\v ]+", " ", line).strip() for line in "".join(parser.parts).split("\n"))
    text = "\n".join(line for line in lines if line)
    return re.sub(r"\s+", " ", "".join(parser.title_parts)).strip(), text


def _decode(body: bytes, content_type: str) -> str:
    match = re.search(r"charset=([\w.-]+)", content_type, re.I) or re.search(rb"<meta[^>]+charset=[\"']?([\w.-]+)", body[:2048], re.I)
    charset = match.group(1) if match else "utf-8"
    if isinstance(charset, bytes):
        charset = charset.decode("ascii", "ignore")
    try:
        return body.decode(charset, errors="replace")
    except LookupError:
        return body.decode("utf-8", errors="replace")


def open_link(
    url: str, *, resolver=socket.getaddrinfo, connect=socket.create_connection,
    timeout: float = TIMEOUT_SECONDS, total_seconds: float = TOTAL_SECONDS, clock=time.monotonic,
) -> OpenedLink:
    deadline = clock() + total_seconds
    current = url
    try:
        for hop in range(MAX_REDIRECTS + 1):
            scheme, host, port, target = _check_url(current)
            ips = _resolve_public(host, port, resolver)
            connection_class = _PinnedHTTPSConnection if scheme == "https" else _PinnedHTTPConnection
            conn = connection_class(host, port, ip=ips[0], timeout=timeout, connect=connect)
            try:
                conn.request("GET", target, headers={
                    "Host": host if port in (80, 443) else f"{host}:{port}", "User-Agent": USER_AGENT,
                    "Accept": "text/html,text/plain;q=0.9", "Accept-Encoding": "identity", "Connection": "close"})
                response = conn.getresponse()
                status = response.status
                if status in (301, 302, 303, 307, 308):
                    location = response.getheader("Location")
                    if not location:
                        raise _Stop(LinkRefusal.HTTP_ERROR, status)
                    if hop == MAX_REDIRECTS:
                        raise _Stop(LinkRefusal.TOO_MANY_REDIRECTS, status)
                    current = urljoin(current, location)
                    continue
                if not 200 <= status < 300:
                    raise _Stop(LinkRefusal.HTTP_ERROR, status)
                content_type = response.getheader("Content-Type", "")
                if response.getheader("Content-Encoding", "identity").lower() != "identity" or \
                        not re.match(r"(text/html|text/plain|application/xhtml\+xml)\b", content_type, re.I):
                    return OpenedLink(current, LinkRefusal.NOT_TEXT, status)
                body, truncated = b"", False
                while True:
                    if clock() > deadline:
                        raise _Stop(LinkRefusal.TIMEOUT, status)
                    chunk = response.read(65536)
                    if not chunk:
                        break
                    body += chunk
                    if len(body) >= MAX_BYTES:
                        body, truncated = body[:MAX_BYTES], True
                        break
            finally:
                conn.close()
            decoded = _decode(body, content_type)
            title, text = extract_text(decoded) if "html" in content_type.lower() else ("", decoded.strip())
            text = text[:MAX_TEXT_CHARS]
            return OpenedLink(current, None, status, title, text, len(text) >= MIN_USEFUL_TEXT_CHARS, truncated)
    except _Stop as stop:
        return OpenedLink(current, stop.refusal, stop.status)
    except (TimeoutError, socket.timeout):
        return OpenedLink(current, LinkRefusal.TIMEOUT)
    except (OSError, http.client.HTTPException, ssl.SSLError):
        return OpenedLink(current, LinkRefusal.CONNECTION_FAILED)
    return OpenedLink(current, LinkRefusal.TOO_MANY_REDIRECTS)
