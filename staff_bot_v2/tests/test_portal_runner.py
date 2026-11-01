# -*- coding: utf-8 -*-
"""The server-browser runner (`portal_runner`) against a fake portal in a local Chromium: the same fake pages the extension's flow tests use, so what the runner returns can be compared with what the extension posts.
No Steel, no network, no real HotelDO."""
import glob
import json
import os
import pathlib
import sys

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import sync_playwright   # noqa: E402

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2] / "browser_assistant" / "test"))
import test_link_flow as fake   # noqa: E402  (the fake portal's pages)

from staff_bot_v2 import portal_quotes   # noqa: E402
from staff_bot_v2.portal_runner import Runner   # noqa: E402

HOST = fake.HOST
FLAGS = {"quote": False}   # while a quotation is walked the hotel list is the one its walk needs (the same fake pages the extension's flow test uses)


def _chromium():
    local = os.environ.get("LOCALAPPDATA", "")
    found = sorted(glob.glob(os.path.join(local, "ms-playwright", "chromium-*", "chrome-win64", "chrome.exe")))
    return found[-1] if found else None


@pytest.fixture()
def page():
    FLAGS["quote"] = False
    path = _chromium()
    if not path:
        pytest.skip("no Chromium available")
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=path, headless=True)
        context = browser.new_context()

        def serve(route):
            url = route.request.url
            where = url[len(HOST):].split("?")[0]
            if "/suggestions" in url:
                return route.fulfill(status=200, content_type="application/json", body=json.dumps(fake.SUGGESTIONS))
            if where.startswith("/trip/start/"):
                return route.fulfill(status=200, content_type="text/html; charset=utf-8", body=fake.PACKAGE_RESULTS.replace("<html><body>", "<html><body><script>history.replaceState(null, '', '/trip/accommodations/results/PRTEST1?searchParams=abc&tripItem=H1&searchId=s1&stepNum=0&abcv=zz&currency=MXN&flow=FH&pageviewId=old')</script>", 1))
            if where.startswith("/trip/flight/"):
                return route.fulfill(status=200, content_type="text/html; charset=utf-8", body=fake.PICKER)
            if where.startswith("/accommodations/results/"):
                return route.fulfill(status=200, content_type="text/html; charset=utf-8", body=fake.HOTEL_ONLY_FLOW["/accommodations/results/"] if FLAGS["quote"] else fake.RESULTS)
            key = next((k for k in fake.HOTEL_ONLY_FLOW if where.startswith(k)), None)
            route.fulfill(status=200, content_type="text/html; charset=utf-8", body=fake.HOTEL_ONLY_FLOW[key] if key else "<html><body>inicio</body></html>")

        context.route(f"{HOST}/**", serve)
        yield context.new_page()
        browser.close()


def _request(**change):
    return {"mode": "hotels", "destination": "Cancun", "origin": "Ciudad de Mexico", "checkIn": "2026-11-12", "checkOut": "2026-11-17", "adults": 2, "childAges": [], **change}


def test_a_hotel_search_gives_the_payload_the_extension_would_post_and_the_server_accepts_it(page):
    payload = Runner(page, HOST).search(_request())
    assert payload["ok"] is True and [h["hotel_name"] for h in payload["hotels"]] == ["Hotel Prueba"] and payload["hotels"][0]["price_client"] == 11905.0
    assert portal_quotes.clean_result(payload, "hotels")["hotels"][0]["hotel_name"] == "Hotel Prueba"      # the server's own cleaning takes it as it takes the extension's


def test_a_package_search_reads_the_hotels_the_flight_of_the_package_and_the_picker_alternatives(page):
    payload = Runner(page, HOST).search(_request(mode="packages"))
    assert payload["ok"] is True and [h["hotel_name"] for h in payload["hotels"]] == ["Riu Prueba"]
    assert [(leg["from"], leg["to"]) for leg in payload["flight"]] == [("MEX", "CUN"), ("CUN", "NLU")]
    assert len(payload["flight_options"]) == 2 and payload["base_hotel"] == "Riu Prueba"
    assert portal_quotes.clean_result(payload, "packages")["flight_options"]


def test_a_page_without_cards_is_no_results(page):
    empty = Runner(page, HOST)
    page.context.route(f"{HOST}/accommodations/results/**", lambda route: route.fulfill(status=200, content_type="text/html", body="<html><body>Sin resultados</body></html>"))
    out = empty.search(_request())
    assert out["ok"] is False and out["reason"] == "no_results"


def test_a_hotel_only_quotation_is_walked_to_its_public_address_with_the_total_the_portal_showed(page):
    quote = {**fake.HOTEL_ONLY_QUOTE}
    FLAGS["quote"] = True
    payload = Runner(page, HOST).quote(_request(mode="quote", origin="", portal_query={}, quote=quote))
    assert payload["ok"] is True, payload
    assert payload["quote_url"] == f"{HOST}/quotations/{fake.QUOTATION_ID}" and payload["total"] == 4602
    assert portal_quotes.clean_result({"ok": True, "quote_url": payload["quote_url"], "total": payload["total"]}, "quote")["quote"]["url"] == payload["quote_url"]


def test_a_package_quotation_waits_for_the_list_behind_the_loading_page_before_it_walks(page):
    """Edgar's first server search (2026-11-01): the search address shows `/trip/start/` for seconds and every quotation answered wrong_page in 3 s."""
    FLAGS["quote"] = False
    page.context.unroute(f"{HOST}/**")

    def serve(route):
        where = route.request.url[len(HOST):].split("?")[0]
        if "/suggestions" in route.request.url:
            return route.fulfill(status=200, content_type="application/json", body=json.dumps(fake.SUGGESTIONS))
        key = next((k for k in fake.QUOTE_FLOW if where.startswith(k)), None)
        route.fulfill(status=200, content_type="text/html; charset=utf-8", body=fake.QUOTE_FLOW[key] if key else "<html><body>inicio</body></html>")

    page.context.route(f"{HOST}/**", serve)
    payload = Runner(page, HOST).quote(_request(mode="quote", quote={**fake.QUOTE_PACKAGE}))
    assert payload.get("reason") != "wrong_page", payload          # it got past the loading page: whatever the fake flow does next, the walk started on the list

