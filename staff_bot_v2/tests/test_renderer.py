# -*- coding: utf-8 -*-
"""The page reader service (`renderer/app.py`, document 35): its own rules for what it opens, and a REAL Chromium reading a page that only exists after its JavaScript runs, one that redirects away, and one that never answers."""
import http.server
import json
import socket
import threading
import time

import pytest

from renderer import app as renderer
from staff_bot_v2 import links


@pytest.fixture(autouse=True)
def default_list(monkeypatch):
    monkeypatch.delenv("LINK_ALLOWED_HOSTS", raising=False)


# --- the rules of the service are the rules of the bot's client ---

CASES = ["https://ag1-hoteldo.e-agencias.com/q/1", "https://portal.azabache.travel/c", "https://e-agencias.com/q", "https://evil-e-agencias.com/q", "http://ag1-hoteldo.e-agencias.com/q",
         "https://u:p@ag1-hoteldo.e-agencias.com/q", "https://ag1-hoteldo.e-agencias.com:8443/q", "https://ag1-hoteldo.e-agencias.com@evil.example/q", "https://127.0.0.1/", "https://x.euromundo.com.mx/a"]


@pytest.mark.parametrize("url", CASES)
def test_the_service_and_the_bot_agree_on_every_link(url):
    assert renderer.acceptable_url(url) == (links.clean_url(url) is not None)


def test_the_two_lists_are_the_same_list():
    assert renderer.DEFAULT_ALLOWED_HOSTS == links.DEFAULT_ALLOWED_HOSTS


def test_a_name_is_opened_only_when_every_address_it_resolves_to_is_public(monkeypatch):
    def resolves(*addresses):
        monkeypatch.setattr(renderer.socket, "getaddrinfo", lambda host, port: [(2, 1, 6, "", (a, 0)) for a in addresses])
        return renderer.resolves_to_public_only("x.example")

    assert resolves("93.184.216.34")
    for private in ("10.0.0.5", "127.0.0.1", "169.254.169.254", "192.168.1.1", "172.16.0.9", "0.0.0.0", "::1", "fd12::1", "fe80::1%eth0", "224.0.0.1"):
        assert not resolves(private), private
    assert not resolves("93.184.216.34", "10.0.0.5")                       # ONE private address among public ones is enough to refuse
    assert not resolves()

    def fails(host, port):
        raise socket.gaierror("no such host")
    monkeypatch.setattr(renderer.socket, "getaddrinfo", fails)
    assert not renderer.resolves_to_public_only("nope.example")


# --- the endpoint ---

@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("RENDERER_SECRET", "s3cret")
    return renderer.app.test_client()


GOOD = {"X-Renderer-Secret": "s3cret"}


def test_without_the_secret_or_with_another_nothing_happens(client, monkeypatch):
    monkeypatch.setattr(renderer, "render", lambda url: pytest.fail("must not render"))
    body = {"url": "https://ag1-hoteldo.e-agencias.com/q/1"}
    assert client.post("/render", json=body).status_code == 403
    assert client.post("/render", json=body, headers={"X-Renderer-Secret": "other"}).status_code == 403
    monkeypatch.delenv("RENDERER_SECRET")
    assert client.post("/render", json=body, headers={"X-Renderer-Secret": ""}).status_code == 403          # a service with no secret configured refuses everyone


@pytest.mark.parametrize("body", [{"url": "https://evil.example/x"}, {"url": "http://ag1-hoteldo.e-agencias.com/q"}, {"url": 5}, {}, None])
def test_a_link_that_is_not_acceptable_is_refused_before_any_browser_opens(client, monkeypatch, body):
    monkeypatch.setattr(renderer, "render", lambda url: pytest.fail("must not render"))
    answer = client.post("/render", json=body, headers=GOOD)
    assert (answer.status_code, answer.get_json()) == (400, {"error": "not_allowed"})


def test_an_allowed_name_that_resolves_to_a_private_address_is_refused(client, monkeypatch):
    monkeypatch.setattr(renderer, "resolves_to_public_only", lambda host: False)
    monkeypatch.setattr(renderer, "render", lambda url: pytest.fail("must not render"))
    assert client.post("/render", json={"url": "https://ag1-hoteldo.e-agencias.com/q"}, headers=GOOD).get_json() == {"error": "not_allowed"}


def test_the_text_is_cut_at_the_limit_and_an_empty_page_is_said(client, monkeypatch):
    monkeypatch.setattr(renderer, "resolves_to_public_only", lambda host: True)
    monkeypatch.setattr(renderer, "render", lambda url: renderer.Rendered("x" * (renderer.MAX_CHARS + 500), None))
    assert len(client.post("/render", json={"url": "https://ag1-hoteldo.e-agencias.com/q"}, headers=GOOD).get_json()["text"]) == renderer.MAX_CHARS
    monkeypatch.setattr(renderer, "render", lambda url: renderer.Rendered("  \n ", None))
    assert client.post("/render", json={"url": "https://ag1-hoteldo.e-agencias.com/q"}, headers=GOOD).get_json() == {"error": "empty"}


def test_a_crash_inside_the_browser_is_a_502_not_a_traceback(client, monkeypatch):
    monkeypatch.setattr(renderer, "resolves_to_public_only", lambda host: True)

    def boom(url):
        raise RuntimeError("chromium died")
    monkeypatch.setattr(renderer, "render", boom)
    answer = client.post("/render", json={"url": "https://ag1-hoteldo.e-agencias.com/q"}, headers=GOOD)
    assert (answer.status_code, answer.get_json()) == (502, {"error": "unreachable"})


# --- a real browser ---

QUOTE = b"""<html><body><div id="q"></div><script>
setTimeout(function () { fetch('/data.json').then(function (r) { return r.json(); }).then(function (d) {
  document.getElementById('q').innerText = d.hotel + ' ' + d.price; }); }, 300);
</script></body></html>"""


def _logo():
    import io
    from PIL import Image
    buffer = io.BytesIO()
    Image.new("RGB", (200, 60), "navy").save(buffer, "PNG")
    return buffer.getvalue()


LOGO = _logo()


class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        self.server.hosts.append(self.headers.get("Host", ""))
        if self.path == "/quote":
            return self.reply(200, "text/html", QUOTE)
        if self.path == "/withlogo":
            return self.reply(200, "text/html", b'<html><body><img src="/logo.png" width="200" height="60"><p>Cotizacion 1</p></body></html>')
        if self.path == "/withbadimage":
            return self.reply(200, "text/html", b'<html><body><img src="/imgaway"><p>Cotizacion 2</p></body></html>')
        if self.path == "/jsaway":
            page = f"<html><body><p>Cotizacion 3</p><script>setTimeout(function () {{ location.href = 'http://localhost:{self.server.server_port}/quote'; }}, 200);</script></body></html>"
            return self.reply(200, "text/html", page.encode())
        if self.path == "/imgaway":
            self.send_response(302)
            self.send_header("Location", f"http://localhost:{self.server.server_port}/logo.png")
            self.end_headers()
            return
        if self.path == "/logo.png":
            self.server.hits.append(self.path)
            return self.reply(200, "image/png", LOGO)
        if self.path == "/data.json":
            return self.reply(200, "application/json", json.dumps({"hotel": "Hotel Sol Cancún", "price": "$48,000 MXN"}).encode())
        if self.path == "/away":
            self.send_response(302)
            self.send_header("Location", f"http://localhost:{self.server.server_port}/quote")     # another HOST, not allowed
            self.end_headers()
            return
        if self.path == "/empty":
            return self.reply(200, "text/html", b"<html><body></body></html>")
        if self.path == "/slow":
            time.sleep(5)
            return self.reply(200, "text/html", b"<html><body>late</body></html>")
        self.reply(404, "text/plain", b"no")

    def reply(self, status, kind, body):
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


@pytest.fixture(scope="module")
def local_page():
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.hits, server.hosts = [], []
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}", server.server_port, server
    server.shutdown()


@pytest.fixture
def real_browser(monkeypatch, local_page):
    pytest.importorskip("playwright")
    base, port, _ = local_page
    monkeypatch.setenv("LINK_ALLOWED_HOSTS", "127.0.0.1")
    monkeypatch.setattr(renderer, "ALLOWED_SCHEMES", ("http",))
    monkeypatch.setattr(renderer, "ALLOWED_PORTS", (None, port))
    monkeypatch.setattr(renderer, "resolves_to_public_only", lambda host: host in ("127.0.0.1", "localhost") and True)
    return base


def test_a_page_that_builds_its_text_with_javascript_is_read_as_a_person_sees_it(real_browser):
    try:
        text = renderer.render(real_browser + "/quote").text
    except Exception as error:                                   # no browser installed on this machine
        if "Executable doesn't exist" in str(error):
            pytest.skip("Chromium is not installed")
        raise
    assert "Hotel Sol Cancún $48,000 MXN" in text


def test_a_redirect_to_a_host_that_is_not_allowed_is_refused_and_never_followed(real_browser, local_page):
    local_page[2].hosts.clear()
    with pytest.raises(renderer.Refused) as refused:
        renderer.render(real_browser + "/away")
    assert refused.value.code == "redirected"
    assert not any(host.startswith("localhost") for host in local_page[2].hosts)           # the other host never received the request: refused BEFORE it was sent, not noticed after


def test_a_page_that_never_loads_in_time_is_unreachable(real_browser, monkeypatch):
    monkeypatch.setattr(renderer, "LOAD_TIMEOUT_MS", 800)
    with pytest.raises(renderer.Refused) as refused:
        renderer.render(real_browser + "/slow")
    assert refused.value.code == "unreachable"


def test_an_empty_page_through_the_endpoint_is_said_empty(real_browser, client):
    answer = client.post("/render", json={"url": real_browser + "/empty"}, headers=GOOD)
    assert (answer.status_code, answer.get_json()) == (422, {"error": "empty"})


def test_a_second_request_while_the_browser_is_busy_says_busy_and_does_not_queue_forever(real_browser, monkeypatch):
    monkeypatch.setattr(renderer, "WAIT_FOR_A_BROWSER_SECONDS", 0.2)
    assert renderer._one_browser.acquire(timeout=1)
    try:
        with pytest.raises(renderer.Refused) as refused:
            renderer.render(real_browser + "/quote")
        assert refused.value.code == "busy"
    finally:
        renderer._one_browser.release()


def test_the_images_of_the_page_load_and_the_top_of_it_comes_back_as_a_png_picture(real_browser, local_page):
    rendered = renderer.render(real_browser + "/withlogo")
    assert "Cotizacion 1" in rendered.text and "/logo.png" in local_page[2].hits           # the logo was fetched: it is a picture, the text never says it
    assert rendered.picture.startswith(b"\x89PNG\r\n\x1a\n")


def test_the_endpoint_returns_the_picture_as_base64_and_drops_one_over_the_limit(client, monkeypatch):
    import base64
    monkeypatch.setattr(renderer, "resolves_to_public_only", lambda host: True)
    png = b"\x89PNG\r\n\x1a\n" + b"0" * 100
    monkeypatch.setattr(renderer, "render", lambda url: renderer.Rendered("Hotel Sol", png))
    body = client.post("/render", json={"url": "https://ag1-hoteldo.e-agencias.com/q"}, headers=GOOD).get_json()
    assert base64.b64decode(body["picture"]) == png and body["text"] == "Hotel Sol"
    monkeypatch.setattr(renderer, "MAX_PICTURE_BYTES", 50)
    assert client.post("/render", json={"url": "https://ag1-hoteldo.e-agencias.com/q"}, headers=GOOD).get_json() == {"picture": None, "text": "Hotel Sol"}


def test_a_sub_resource_that_redirects_to_another_host_is_dropped_and_the_page_is_still_read(real_browser, local_page):
    local_page[2].hosts.clear()
    rendered = renderer.render(real_browser + "/withbadimage")
    assert "Cotizacion 2" in rendered.text
    assert not any(host.startswith("localhost") for host in local_page[2].hosts)           # the browser never reached the host a sub-resource redirected to


def test_a_page_that_sends_the_browser_to_another_host_with_javascript_is_refused_and_the_host_is_never_reached(real_browser, local_page):
    local_page[2].hosts.clear()
    with pytest.raises(renderer.Refused) as refused:
        renderer.render(real_browser + "/jsaway")
    assert refused.value.code == "redirected"
    assert not any(host.startswith("localhost") for host in local_page[2].hosts)
