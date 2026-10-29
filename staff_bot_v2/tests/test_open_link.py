# -*- coding: utf-8 -*-
"""The page that takes the one-tap search link to Firefox (document 55): the link the bot sends, the route and what it refuses. The page's own script is checked in a real browser by hand (it cannot run here)."""
import base64
import json
import tempfile

import pytest

from staff_bot_v2 import download_links, open_link, portal_quotes
from staff_bot_v2.storage import LocalDiskStorage
from staff_bot_v2.webhook import create_app

BASE = "https://bot.example.test"
HOST = "ag00098279-hoteldo.e-agencias.com"


@pytest.fixture(autouse=True)
def link_secret(monkeypatch):
    monkeypatch.setenv(download_links.SECRET_ENV, "s" * 32)


def site():
    return create_app(get_conn=lambda: None, storage=LocalDiskStorage(tempfile.mkdtemp()), auth_token="twilio-test-auth-token", public_base_url=BASE).test_client()


def test_the_link_the_bot_sends_goes_through_the_page_and_keeps_the_payload_in_the_fragment():
    request = portal_quotes.clean_request({"mode": "hotels", "destination": "Cancún", "origin": None, "check_in": "2026-11-12", "check_out": "2026-11-17", "adults": 2, "child_ages": []}, today=__import__("datetime").date(2026, 10, 28))
    plain = portal_quotes.build_link(HOST, 7, "t" * 24, request, BASE)
    opened = portal_quotes.build_open_link(HOST, 7, "t" * 24, request, BASE)
    assert opened == f"{BASE}/abrir/{HOST}#v=" + plain.split("#v=")[1] and plain.startswith(f"https://{HOST}/#v=")
    payload = json.loads(base64.urlsafe_b64decode((lambda e: e + "=" * (-len(e) % 4))(opened.split("#v=")[1])))
    assert payload["job"] == 7 and payload["token"] == "t" * 24 and "?" not in opened          # nothing in the query string: a server would see it


def test_the_route_serves_the_page_for_an_agencys_host_and_refuses_any_other():
    client = site()
    reply = client.get(f"/abrir/{HOST}")
    body = reply.get_data(as_text=True)
    assert reply.status_code == 200 and reply.mimetype == "text/html" and f'var host = "{HOST}";' in body and "intent://" in body and "org.mozilla.firefox" in body and "orion://open-url?url=" in body
    assert "no-store" in reply.headers["Cache-Control"] and reply.headers["Referrer-Policy"] == "no-referrer" and "frame-ancestors 'none'" in reply.headers["Content-Security-Policy"]
    for bad in ("evil.com", f"{HOST}.evil.com", "a.e-agencias.com.evil.com", "-x.e-agencias.com", "x.e-agencias.com%22;alert(1)//", "UPPER.e-agencias.com"):
        assert client.get(f"/abrir/{bad}").status_code == 404, bad
    assert open_link.page("evil.com") is None and open_link.valid_host("es-hoteldo.e-agencias.com")
