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


def test_the_link_the_bot_sends_is_short_and_carries_only_the_job_and_its_token():
    request = portal_quotes.clean_request({"mode": "hotels", "destination": "Cancún", "origin": None, "check_in": "2026-11-12", "check_out": "2026-11-17", "adults": 2, "child_ages": []}, today=__import__("datetime").date(2026, 10, 28))
    opened = portal_quotes.build_open_link(HOST, 7, "t" * 43, request, BASE)
    assert opened == f"{BASE}/q/7." + "t" * 43 and len(opened) < 120 and "#" not in opened and "?" not in opened


def test_the_route_serves_the_page_for_an_agencys_host_and_refuses_any_other():
    client = site()
    reply = client.get(f"/abrir/{HOST}")
    body = reply.get_data(as_text=True)
    assert reply.status_code == 200 and reply.mimetype == "text/html" and f'var host = "{HOST}";' in body and "intent://" in body and "org.mozilla.firefox" in body and "orion://open-url?url=" in body
    assert "no-store" in reply.headers["Cache-Control"] and reply.headers["Referrer-Policy"] == "no-referrer" and "frame-ancestors 'none'" in reply.headers["Content-Security-Policy"]
    for bad in ("evil.com", f"{HOST}.evil.com", "a.e-agencias.com.evil.com", "-x.e-agencias.com", "x.e-agencias.com%22;alert(1)//", "UPPER.e-agencias.com"):
        assert client.get(f"/abrir/{bad}").status_code == 404, bad
    assert open_link.page("evil.com") is None and open_link.valid_host("es-hoteldo.e-agencias.com")


def test_a_page_given_a_payload_writes_it_as_json_and_refuses_one_that_is_not_base64url():
    body = open_link.page(HOST, "abc_DEF-" * 4)
    assert 'var payload = "abc_DEF-abc_DEF-abc_DEF-abc_DEF-";' in body and "location.hash" in body       # a long link without payload still reads the fragment
    assert 'var payload = null;' in open_link.page(HOST)
    for bad in ('x";alert(1)//' * 3, "short", "a" * 6001, "with space " * 5):
        assert open_link.page(HOST, bad) is None, bad
