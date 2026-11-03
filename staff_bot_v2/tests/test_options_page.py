"""The page of all the options (`options_page`): the unified list of the platforms, the signed address, the route and what the page says."""
import json
import re

import pytest

from staff_bot_v2 import options_page, portal_packages, portal_quotes
from staff_bot_v2.tests.test_portal_quote_filters import BASE, card, package_request, request_for, option_of, reference_leg, conn, who  # noqa: F401


def _result(extra_others=None):
    ref = [reference_leg(), reference_leg("CUN", "MEX", "15:20", "16:45")]
    hotels = [{**card("Barato", stars=5, price=5000.0, basis="per_person"), "commission_amount": 300.0, "photos": ["e81ca247-946d-48da-aa49-7f2973ddbf35"]},
              {**card("Caro Resort by Hyatt, An Autograph Collection", stars=5, price=9000.0, basis="per_person"), "commission_amount": 900.0}]
    payload = {"ok": True, "hotels": hotels, "flight": ref, "flight_options": [option_of(10000.0, *ref)], "base_hotel": "Barato", "multi": True}
    if extra_others:
        payload["others"] = extra_others
    return portal_quotes.clean_result(payload, "packages")


def test_the_list_is_every_hotel_of_every_platform_by_price_with_the_cheaper_of_a_repeated_hotel_and_its_other_price():
    request = package_request()
    other = {"ok": True, "hotels": [{**card("BARATO", stars=5, price=4800.0, basis="per_person"), "commission_amount": 200.0}, {**card("Solo Xiinbal", stars=4, price=6000.0, basis="per_person"), "commission_amount": 0}],
             "flight": [reference_leg(), reference_leg("CUN", "MEX", "15:20", "16:45")], "flight_options": [], "base_hotel": "BARATO"}
    data = options_page.build(request, _result({"Xiinbal": other}))
    names = [(o["short"], o["platform"], o["total"]) for o in data["options"]]
    assert names[0][:2] == ("BARATO", "Xiinbal") and [n[0] for n in names] == ["BARATO", "Solo Xiinbal", "Caro Resort"] and names[0][2] < 10000   # the repeated hotel is one row, the cheaper
    assert data["options"][0]["also"] == [["HotelDO", 10000]] and data["platforms"] == ["HotelDO", "Xiinbal"] and data["searched"] == "Busqué en HotelDO (2) y Xiinbal (2)."
    assert all(o["commission"] >= 0 for o in data["options"]) and data["options"][2]["short"] == "Caro Resort"        # the chain and the collection are not in the title


def test_the_text_for_the_client_has_no_commission_and_numbers_the_options_in_the_order_they_are_ticked():
    data = options_page.build(package_request(), _result())
    block = "\n".join(data["options"][0]["block"])
    assert block.startswith("*{n}. Barato*") and "💰 *$10,000* en total" in block and "Comisión" not in block and "🧾" not in block and "✈️ *" in block
    assert data["head"][0].startswith("Hola, estas son las opciones de paquete de vuelo y hotel para Cancún") and "no es reembolsable" in data["foot"]


def test_the_page_is_rendered_with_its_data_safely_escaped_and_the_signed_address_works(conn, who, monkeypatch):
    monkeypatch.setenv("DOWNLOAD_LINK_SECRET", "a-long-enough-test-secret")
    data = options_page.build(package_request(), _result())
    data["options"][0]["name"] = "</script><script>alert(1)</script>"
    html = options_page.render(data)
    assert "</script><script>alert(1)" not in html and "\u003c/script\u003e" in html and html.count("<script>") == 1
    url = options_page.page_url("https://bot.example.com/", 7, 123)
    assert url.startswith("https://bot.example.com/opciones/") and options_page.read_token(url.rsplit("/", 1)[1]) == (7, 123)
    assert options_page.read_token("garbage") is None
    monkeypatch.setattr(options_page, "VALID_SECONDS", -1)
    assert options_page.read_token(url.rsplit("/", 1)[1]) is None


def test_the_route_serves_the_page_to_a_valid_token_and_410_to_anything_else(conn, who, monkeypatch):
    from staff_bot_v2.storage import LocalDiskStorage
    import tempfile
    from staff_bot_v2.tests.test_portal_quote_filters import received_package
    from staff_bot_v2.webhook import create_app
    monkeypatch.setenv("DOWNLOAD_LINK_SECRET", "a-long-enough-test-secret")
    tenant, person, _ = who
    job_id = received_package(conn, who)
    client = create_app(get_conn=lambda: conn, storage=LocalDiskStorage(tempfile.mkdtemp()), auth_token="twilio-test-auth-token", public_base_url=BASE).test_client()
    path = options_page.page_url(BASE, tenant, job_id).replace(BASE, "")
    reply = client.get(path)
    body = reply.get_data(as_text=True)
    assert reply.status_code == 200 and "no-store" in reply.headers["Cache-Control"] and "Barato" in body and "Copiar para WhatsApp" in body
    assert client.get("/opciones/garbage").status_code == 410
    other = options_page.page_url(BASE, tenant + 1, job_id).replace(BASE, "")
    assert client.get(other).status_code == 410                                                  # the token of another franchise does not reach this search
