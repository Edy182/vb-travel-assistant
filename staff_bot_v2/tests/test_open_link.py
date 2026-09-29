# -*- coding: utf-8 -*-
"""Tests for nodes/open_link.py (rule DOC-07). No external network needed: a
local HTTP server plays the website, a fake resolver says where names "live",
and a fake `connect` sends every connection to that local server while
RECORDING which address it was asked to connect to. That record is what proves
the connection goes to the validated address and not to the name again."""
import ipaddress
import itertools
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from staff_bot_v2.nodes.open_link import (
    MAX_BYTES, LinkRefusal, extract_text, is_public_address, open_link,
)

PUBLIC = "93.184.216.34"
LONG_TEXT = "Itinerario Japón día a día. " * 20  # well over the "says something" threshold


# --- a local website ---

class _Handler(BaseHTTPRequestHandler):
    routes: dict = {}
    seen_hosts: list = []

    def do_GET(self):
        _Handler.seen_hosts.append(self.headers.get("Host"))
        status, headers, body = _Handler.routes.get(self.path, (404, {}, b"not found"))
        if callable(body):
            body = body()
        self.send_response(status)
        for name, value in headers.items():
            self.send_header(name, value)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        try:
            self.wfile.write(body)
        except OSError:
            pass  # the client gave up (timeout tests)

    def log_message(self, *args):
        pass


@pytest.fixture(scope="module")
def site():
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server.server_address[1]
    server.shutdown()


@pytest.fixture()
def web(site):
    """Routes for this test, a fake `connect` and a recorder of what it was asked."""
    _Handler.routes, _Handler.seen_hosts = {}, []
    asked = []

    def connect(address, timeout):
        asked.append(address)
        return socket.create_connection(("127.0.0.1", site), timeout)

    class Web:
        routes = _Handler.routes
        connect_asked = asked
        connect_fn = staticmethod(connect)
        hosts_seen = _Handler.seen_hosts

    return Web


def resolver_for(mapping):
    def resolve(host, port, type=0):
        if host not in mapping:
            raise socket.gaierror(f"no such name: {host}")
        return [(socket.AF_INET6 if ":" in ip else socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, port))
                for ip in mapping[host]]
    return resolve


def _open(web, url, mapping=None, **kw):
    return open_link(url, resolver=resolver_for(mapping or {"example.test": [PUBLIC]}),
                     connect=web.connect_fn, **kw)


def _html(body, headers=None):
    return (200, {"Content-Type": "text/html; charset=utf-8", **(headers or {})}, body.encode())


# --- which addresses count as public ---

@pytest.mark.parametrize("address", ["8.8.8.8", PUBLIC, "2606:4700::1111", "::ffff:8.8.8.8"])
def test_public_addresses_are_accepted(address):
    assert is_public_address(ipaddress.ip_address(address)) is True


@pytest.mark.parametrize("address", [
    "127.0.0.1", "10.1.2.3", "172.16.0.1", "192.168.1.1", "169.254.169.254",  # loopback, private, cloud metadata
    "100.64.0.1", "0.0.0.0", "255.255.255.255", "192.0.2.1", "198.18.0.1",
    "::1", "fe80::1", "fc00::1", "::", "2001:db8::1",
    "::ffff:127.0.0.1",                    # IPv4-mapped loopback
    "2002:7f00:0001::",                    # 6to4 of 127.0.0.1
    "224.0.0.1", "ff02::1",                # multicast: is_global says True for the IPv4 one
    "64:ff9b::7f00:1", "64:ff9b::a00:1",   # NAT64 of 127.0.0.1 and of 10.0.0.1: is_global says True
])
def test_internal_and_special_addresses_are_refused(address):
    assert is_public_address(ipaddress.ip_address(address)) is False


def test_the_traps_that_is_global_alone_would_let_through_are_really_traps():
    # If Python ever fixes these, the explicit rules become redundant but harmless;
    # today they are what keeps these two out.
    assert ipaddress.ip_address("224.0.0.1").is_global is True
    assert ipaddress.ip_address("64:ff9b::7f00:1").is_global is True


# --- the address itself is refused before any lookup ---

@pytest.mark.parametrize("url, refusal", [
    ("file:///etc/passwd", LinkRefusal.NOT_HTTP), ("ftp://example.test/x", LinkRefusal.NOT_HTTP),
    ("gopher://example.test/", LinkRefusal.NOT_HTTP), ("javascript:alert(1)", LinkRefusal.NOT_HTTP),
    ("data:text/html,x", LinkRefusal.NOT_HTTP),
    ("http://user:pw@example.test/", LinkRefusal.HAS_CREDENTIALS), ("http://user@example.test/", LinkRefusal.HAS_CREDENTIALS),
    ("http://example.test:22/", LinkRefusal.BAD_PORT), ("http://example.test:8080/", LinkRefusal.BAD_PORT),
    ("http://example.test:6379/", LinkRefusal.BAD_PORT),
    ("http:///path", LinkRefusal.BAD_URL), ("", LinkRefusal.BAD_URL), ("http://exa mple.test/", LinkRefusal.BAD_URL),
    ("http://example.test\\@evil.test/", LinkRefusal.BAD_URL), ("http://[::1", LinkRefusal.BAD_URL),
    ("http://example.test/\x00", LinkRefusal.BAD_URL), ("http://example.test:notaport/", LinkRefusal.BAD_URL),
])
def test_a_bad_address_is_refused_without_any_lookup_or_connection(web, url, refusal):
    def must_not_resolve(*a, **k):
        raise AssertionError("the name must not be resolved for a refused address")
    result = open_link(url, resolver=must_not_resolve, connect=web.connect_fn)
    assert result.refusal == refusal and web.connect_asked == []


# --- the name resolves somewhere it shouldn't ---

@pytest.mark.parametrize("ips", [
    ["127.0.0.1"], ["10.0.0.5"], ["169.254.169.254"], ["::1"], ["64:ff9b::7f00:1"], ["::ffff:127.0.0.1"], ["224.0.0.1"],
    [PUBLIC, "127.0.0.1"],           # one public and one private answer: still refused (DNS rebinding style)
    ["10.0.0.5", PUBLIC],
    # The private one must be able to come AFTER the public one in whatever order the addresses are
    # examined ("1.1.1.1" sorts before "192.168.1.1"): a check of only the first answer would pass these.
    ["1.1.1.1", "192.168.1.1"], ["8.8.8.8", "172.16.0.1", "1.1.1.1"], ["1.1.1.1", "169.254.169.254"],
    ["2606:4700::1111", "fe80::1"], ["2001:4860::8888", "64:ff9b::7f00:1"],
])
def test_a_name_that_resolves_to_a_non_public_address_is_refused_and_never_connected(web, ips):
    result = _open(web, "http://example.test/page", {"example.test": ips})
    assert result.refusal == LinkRefusal.NOT_PUBLIC and web.connect_asked == []


@pytest.mark.parametrize("spelling", ["2130706433", "127.1", "0x7f.0.0.1", "017700000001", "localhost"])
def test_every_spelling_of_loopback_ends_up_refused_because_the_resolved_address_is_what_counts(web, spelling):
    # Linux resolves these to 127.0.0.1 (Windows doesn't); a resolver that does so stands in for it.
    result = _open(web, f"http://{spelling}/", {spelling: ["127.0.0.1"]})
    assert result.refusal == LinkRefusal.NOT_PUBLIC and web.connect_asked == []


def test_an_unresolvable_name_is_dns_failed(web):
    assert _open(web, "http://nowhere.test/", {}).refusal == LinkRefusal.DNS_FAILED


# --- the connection is pinned ---

def test_the_connection_goes_to_the_validated_address_and_the_server_sees_the_name(web):
    web.routes["/x"] = _html("<p>" + LONG_TEXT + "</p>")
    result = _open(web, "http://example.test/x")
    assert result.refusal is None
    assert web.connect_asked == [(PUBLIC, 80)]          # the address we validated, not "example.test"
    assert web.hosts_seen == ["example.test"]            # and the site still gets its own name


def test_when_a_name_has_several_public_addresses_the_first_one_is_used_ipv4_first(web):
    web.routes["/"] = _html("<p>" + LONG_TEXT + "</p>")
    _open(web, "http://example.test/", {"example.test": ["2606:4700::1111", PUBLIC]})
    assert web.connect_asked == [(PUBLIC, 80)]


# --- what is read from a page ---

def test_title_and_visible_text_come_out_and_scripts_and_styles_do_not(web):
    web.routes["/"] = _html(
        "<html><head><title> Japón &amp; más </title><style>.x{}</style></head><body>"
        "<script>var secret = 'nope';</script><h1>Itinerario</h1><p>Día 1:   llegada</p>"
        "<noscript>enable js</noscript><p>Día&nbsp;2: Kioto</p></body></html>")
    result = _open(web, "http://example.test/")
    assert result.title == "Japón & más"
    assert result.text == "Itinerario\nDía 1: llegada\nDía 2: Kioto"
    assert "secret" not in result.text and "enable js" not in result.text


def test_a_page_with_enough_text_is_useful(web):
    web.routes["/"] = _html("<body><p>" + LONG_TEXT + "</p></body>")
    assert _open(web, "http://example.test/").useful_text is True


def test_a_javascript_built_portal_opens_but_says_nothing(web):
    web.routes["/"] = _html('<html><body><div id="root"></div><script src="/app.js"></script></body></html>')
    result = _open(web, "http://example.test/")
    assert result.refusal is None and result.status == 200
    assert result.useful_text is False and result.text == ""


def test_the_declared_charset_is_respected(web):
    web.routes["/"] = (200, {"Content-Type": "text/html; charset=iso-8859-1"},
                       ("<p>" + "Cancún, Yucatán. " * 20 + "</p>").encode("latin-1"))
    assert "Cancún, Yucatán." in _open(web, "http://example.test/").text


def test_plain_text_is_returned_as_it_is(web):
    web.routes["/"] = (200, {"Content-Type": "text/plain; charset=utf-8"}, LONG_TEXT.encode())
    result = _open(web, "http://example.test/")
    assert result.text == LONG_TEXT.strip() and result.title == ""


def test_a_huge_page_is_cut_at_the_size_limit(web):
    web.routes["/"] = _html("<p>" + "palabra " * 600_000 + "</p>")  # ~4.8 MB
    result = _open(web, "http://example.test/")
    assert result.truncated is True and result.refusal is None and len(result.text) > 1000


def test_extract_text_handles_broken_html_without_raising():
    title, text = extract_text("<p>unclosed <b>bold <div>x</p></span><script>")
    assert "unclosed" in text and title == ""


# --- what is not read ---

@pytest.mark.parametrize("content_type", ["application/pdf", "image/png", "application/json", "application/octet-stream"])
def test_pages_that_are_not_text_are_opened_but_not_read(web, content_type):
    web.routes["/"] = (200, {"Content-Type": content_type}, b"%PDF-1.4 whatever")
    result = _open(web, "http://example.test/")
    assert result.refusal == LinkRefusal.NOT_TEXT and result.text == ""


def test_a_compressed_response_is_not_read(web):
    web.routes["/"] = (200, {"Content-Type": "text/html", "Content-Encoding": "gzip"}, b"\x1f\x8b\x08\x00")
    assert _open(web, "http://example.test/").refusal == LinkRefusal.NOT_TEXT


@pytest.mark.parametrize("status", [401, 403, 404, 410, 500, 503])
def test_an_error_status_is_reported(web, status):
    web.routes["/"] = (status, {"Content-Type": "text/html"}, b"<p>nope</p>")
    result = _open(web, "http://example.test/")
    assert (result.refusal, result.status) == (LinkRefusal.HTTP_ERROR, status)


# --- redirects: followed, but every hop goes through all the checks ---

def test_a_redirect_to_a_public_page_is_followed_including_a_relative_one(web):
    web.routes["/short"] = (302, {"Location": "/long/itinerary"}, b"")
    web.routes["/long/itinerary"] = _html("<p>" + LONG_TEXT + "</p>")
    result = _open(web, "http://example.test/short")
    assert result.refusal is None and result.final_url == "http://example.test/long/itinerary"


def test_a_redirect_to_another_public_host_is_followed_and_pinned_to_its_own_address(web):
    web.routes["/go"] = (301, {"Location": "http://other.test/page"}, b"")
    web.routes["/page"] = _html("<p>" + LONG_TEXT + "</p>")
    result = _open(web, "http://example.test/go", {"example.test": [PUBLIC], "other.test": ["8.8.8.8"]})
    assert result.refusal is None
    assert web.connect_asked == [(PUBLIC, 80), ("8.8.8.8", 80)]


@pytest.mark.parametrize("location", [
    "http://internal.test/admin", "http://169.254.169.254/latest/meta-data/", "http://localhost/", "http://[::1]/",
])
def test_a_redirect_into_the_internal_network_is_refused_at_that_hop(web, location):
    web.routes["/go"] = (302, {"Location": location}, b"")
    mapping = {"example.test": [PUBLIC], "internal.test": ["10.0.0.9"], "169.254.169.254": ["169.254.169.254"],
               "localhost": ["127.0.0.1"], "::1": ["::1"]}
    result = _open(web, "http://example.test/go", mapping)
    assert result.refusal == LinkRefusal.NOT_PUBLIC
    assert web.connect_asked == [(PUBLIC, 80)]  # only the first hop was ever connected


@pytest.mark.parametrize("location, refusal", [
    ("file:///etc/passwd", LinkRefusal.NOT_HTTP), ("ftp://example.test/", LinkRefusal.NOT_HTTP),
    ("http://user:pw@example.test/", LinkRefusal.HAS_CREDENTIALS), ("http://example.test:22/", LinkRefusal.BAD_PORT),
])
def test_a_redirect_to_a_forbidden_scheme_or_port_is_refused(web, location, refusal):
    web.routes["/go"] = (302, {"Location": location}, b"")
    assert _open(web, "http://example.test/go").refusal == refusal


def test_a_redirect_loop_stops_after_three_redirects(web):
    web.routes["/a"] = (302, {"Location": "/b"}, b"")
    web.routes["/b"] = (302, {"Location": "/c"}, b"")
    web.routes["/c"] = (302, {"Location": "/d"}, b"")
    web.routes["/d"] = (302, {"Location": "/e"}, b"")
    web.routes["/e"] = _html("<p>" + LONG_TEXT + "</p>")
    assert _open(web, "http://example.test/a").refusal == LinkRefusal.TOO_MANY_REDIRECTS
    web.routes["/d"] = _html("<p>" + LONG_TEXT + "</p>")  # exactly three redirects (a>b>c>d) is fine
    assert _open(web, "http://example.test/a").refusal is None


def test_a_redirect_with_no_location_is_an_http_error(web):
    web.routes["/"] = (302, {}, b"")
    assert _open(web, "http://example.test/").refusal == LinkRefusal.HTTP_ERROR


# --- time and failures ---

def test_a_slow_site_times_out(web):
    web.routes["/"] = (200, {"Content-Type": "text/html"}, lambda: (time.sleep(2), b"<p>late</p>")[1])
    started = time.perf_counter()
    result = _open(web, "http://example.test/", timeout=0.4)
    assert result.refusal == LinkRefusal.TIMEOUT and time.perf_counter() - started < 1.5


def test_the_total_time_limit_stops_a_site_that_trickles_data(web):
    web.routes["/"] = _html("<p>" + "x" * 300_000 + "</p>")
    ticks = itertools.count(0, 10)  # every reading of the clock is 10 s later
    result = _open(web, "http://example.test/", total_seconds=15, clock=lambda: next(ticks))
    assert result.refusal == LinkRefusal.TIMEOUT


def test_a_refused_connection_is_reported_not_raised(web):
    def refuse(address, timeout):
        raise ConnectionRefusedError()
    result = open_link("http://example.test/", resolver=resolver_for({"example.test": [PUBLIC]}), connect=refuse)
    assert result.refusal == LinkRefusal.CONNECTION_FAILED


# --- the real internet, once: real DNS and real TLS through the pinned connection ---

@pytest.mark.slow
def test_a_real_https_page_opens_through_the_pinned_connection():
    try:
        socket.getaddrinfo("example.com", 443)
    except OSError:
        pytest.skip("no network")
    result = open_link("https://example.com/")
    assert result.refusal is None and result.status == 200
    assert "Example Domain" in result.title and "documentation examples" in result.text
