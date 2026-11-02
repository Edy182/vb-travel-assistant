# -*- coding: utf-8 -*-
"""Travel Inn and Xiinbal as extra platforms of a search (`portal_platforms`), with FAKE scrapers that return the real answers read on 2026-10-30 (the fixtures of `test_provider_results`). Nothing here opens a browser."""
import json
import pathlib
import time

import pytest

from staff_bot_v2 import portal_packages, portal_platforms, portal_quotes
from staff_bot_v2.tests.test_provider_results import raw_of, request_for

FIXTURES = pathlib.Path(__file__).parent / "fixtures"


def test_a_platform_takes_part_only_when_its_login_is_in_the_environment(monkeypatch):
    for key in ("TRAVELINN_USER", "TRAVELINN_PASS", "TRAVELINN_COOKIES_B64", "XIINBAL_USER", "XIINBAL_PASS"):
        monkeypatch.delenv(key, raising=False)
    assert portal_platforms.available() == []
    monkeypatch.setenv("XIINBAL_USER", "u")
    assert portal_platforms.available() == []                                                  # a login is a pair
    monkeypatch.setenv("XIINBAL_PASS", "p")
    assert portal_platforms.available() == ["Xiinbal"]
    monkeypatch.setenv("TRAVELINN_USER", "u")
    monkeypatch.setenv("TRAVELINN_PASS", "p")
    assert portal_platforms.available() == ["Xiinbal"]                                         # Travel Inn needs a signed-in session too: its login asks a code from the owner's e-mail
    monkeypatch.setenv("TRAVELINN_COOKIES_B64", "c")
    assert portal_platforms.available() == ["Travel Inn", "Xiinbal"]


def test_the_search_is_written_the_way_the_legacy_scrapers_read_it():
    request = request_for("packages", child_ages=[7], filters={"min_stars": 4, "all_inclusive": True})
    legacy = portal_platforms.legacy_request(request)
    assert legacy["destino"] == "Cancún" and legacy["fecha_ida"] == "2026-12-12" and legacy["fecha_vuelta"] == "2026-12-17" and legacy["adultos"] == 2 and legacy["ninos"] == 1 and legacy["edades_ninos"] == [7]
    assert legacy["tipo"] == "todo incluido + vuelo" and legacy["ciudad_salida"] == "Ciudad de Mexico" and legacy["categoria_hotel"] == "4 estrellas"
    assert portal_platforms.legacy_request(request_for("hotels"))["tipo"] == "hotel" and "categoria_hotel" not in portal_platforms.legacy_request(request_for("hotels"))


def test_a_platforms_answer_comes_in_the_bots_shape_and_a_failure_or_a_late_scraper_leaves_it_out():
    request = request_for("packages")
    got = portal_platforms.search("Xiinbal", request, scraper=lambda legacy: raw_of("provider_xiinbal_paquete.json"))
    assert got["ok"] and got["hotels"] and got["flight"] and got["hotels"][0]["price_basis"] == "per_person"
    def broken(legacy):
        raise RuntimeError("the portal changed its page")
    assert portal_platforms.search("Xiinbal", request, scraper=broken) is None                  # never raises
    def late(legacy):
        time.sleep(1.5)
        return raw_of("provider_xiinbal_paquete.json")
    assert portal_platforms.search("Xiinbal", request, scraper=late, seconds=0.2) is None        # left out, the answer goes on
    assert portal_platforms.search("Xiinbal", request, scraper=lambda legacy: {"results": []}) is None
    assert portal_platforms.search("Xiinbal", request_for("flights"), scraper=lambda legacy: raw_of("provider_xiinbal_paquete.json")) is None   # only hotels and packages


def test_the_answers_of_the_platforms_travel_inside_the_result_and_are_ranked_with_hoteldos():
    request = request_for("packages")
    others = portal_platforms.search_others(request, names=["Travel Inn", "Xiinbal"], scraper_for=lambda name: (lambda legacy: raw_of("provider_travelinn_paquete.json" if name == "Travel Inn" else "provider_xiinbal_paquete.json")))
    assert set(others) == {"Travel Inn", "Xiinbal"}
    hoteldo = portal_quotes.clean_result({"ok": True, "hotels": [{"hotel_name": "Hotel Solo HotelDO", "stars": 4, "rating": "8.5", "board": "Todo Incluido", "price_client": 9000.0, "price_base": 7500.0, "commission_amount": 1500.0, "price_currency": "MXN",
                                                                  "price_basis": "per_person", "taxes_included": True, "free_cancellation": True, "sponsored": False, "photos": []}], "flight": [], "others": others}, "packages")
    assert set(hoteldo["others"]) == {"Travel Inn", "Xiinbal"}
    picks = portal_packages.curate(request, hoteldo)
    assert picks and {p["source"] for p in picks} <= {"HotelDO", "Travel Inn", "Xiinbal"} and len(picks) >= 3 and all(p["multi"] for p in picks)
