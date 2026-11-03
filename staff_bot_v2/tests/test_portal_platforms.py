# -*- coding: utf-8 -*-
"""Travel Inn and Xiinbal as extra platforms of a search (`portal_platforms`), with FAKE scrapers that return the real answers read on 2026-10-30 (the fixtures of `test_provider_results`). Nothing here opens a browser."""
import json
import pathlib
import time

import pytest

from staff_bot_v2 import portal_flights, portal_packages, portal_platforms, portal_quotes
from staff_bot_v2.tests.test_provider_results import raw_of, request_for

FIXTURES = pathlib.Path(__file__).parent / "fixtures"


def test_a_platform_takes_part_only_when_its_login_is_in_the_environment(monkeypatch):
    for key in ("TRAVELINN_USER", "TRAVELINN_PASS", "XIINBAL_USER", "XIINBAL_PASS"):
        monkeypatch.delenv(key, raising=False)
    assert portal_platforms.available() == []
    monkeypatch.setenv("XIINBAL_USER", "u")
    assert portal_platforms.available() == []                                                  # a login is a pair
    monkeypatch.setenv("XIINBAL_PASS", "p")
    assert portal_platforms.available() == ["Xiinbal"]
    monkeypatch.setenv("TRAVELINN_USER", "u")
    monkeypatch.setenv("TRAVELINN_PASS", "p")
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


def test_the_platforms_search_at_the_same_time_and_the_run_waits_for_all_of_them():
    request = request_for("packages")

    def slow(name):
        def scrape(legacy):
            time.sleep(0.7)
            return raw_of("provider_travelinn_paquete.json" if name == "Travel Inn" else "provider_xiinbal_paquete.json")
        return scrape
    started = time.time()
    run = portal_platforms.start_others(request, names=["Travel Inn", "Xiinbal"], scraper_for=slow)
    got = run.result()
    took = time.time() - started
    assert list(got) == ["Travel Inn", "Xiinbal"] and took < 1.3                                  # two scrapers of 0.7 s each, together: not one after the other (1.4 s)
    assert portal_platforms.start_others(request_for("flights"), names=["Xiinbal"]) is None       # only hotel and package searches
    assert portal_platforms.start_others(request, names=[]) is None


def test_xiinbal_gets_a_second_try_when_its_page_reloads_in_the_middle_of_the_search():
    calls = []

    def flaky(legacy):
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("Execution context was destroyed, most likely because of a navigation")
        return raw_of("provider_xiinbal_paquete.json")
    assert portal_platforms.search("Xiinbal", request_for("packages"), scraper=flaky, seconds=60)["ok"] and len(calls) == 2
    calls.clear()
    assert portal_platforms.search("Travel Inn", request_for("packages"), scraper=flaky, seconds=60) is None and len(calls) == 1      # no second try for the others


def test_a_search_made_in_several_platforms_has_no_pictures_and_no_hoteldo_links_even_when_only_hoteldos_answer_came_back():
    request = request_for("packages")
    payload = {"ok": True, "hotels": [{"hotel_name": "Solo HotelDO", "stars": 4, "rating": "8.5", "board": "Todo Incluido", "price_client": 9000.0, "price_base": 7500.0, "commission_amount": 1500.0, "price_currency": "MXN",
                                       "price_basis": "per_person", "taxes_included": True, "free_cancellation": True, "sponsored": False, "photos": ["e81ca247-946d-48da-aa49-7f2973ddbf35"]}], "flight": []}
    alone = portal_quotes.clean_result(payload, "packages")
    assert portal_quotes.answer_with_photos(request, alone) is not None or portal_packages.curate(request, alone) is None      # (a single platform keeps its pictures when there is a flight to price)
    multi = portal_quotes.clean_result({**payload, "multi": True}, "packages")
    assert multi["multi"] is True and portal_packages.is_multi(multi) and "others" not in multi
    assert portal_quotes.answer_with_photos(request, multi) is None


def test_a_platform_that_fails_fast_is_searched_again_and_one_that_never_answers_is_named_as_missing():
    request = request_for("packages")
    calls = {"Travel Inn": 0, "Xiinbal": 0}

    def scraper_for(name):
        def scrape(legacy):
            calls[name] += 1
            if name == "Travel Inn" and calls[name] < 3:
                raise RuntimeError("the login hiccuped")                                          # fails fast twice, answers the third time
            if name == "Xiinbal":
                raise RuntimeError("down")                                                        # never answers
            return raw_of("provider_travelinn_paquete.json")
        return scrape
    run = portal_platforms.start_others(request, names=["Travel Inn", "Xiinbal"], scraper_for=scraper_for, seconds=30)
    got = run.result()
    assert list(got) == ["Travel Inn"] and calls["Travel Inn"] == 3                                # tried again until it answered
    assert run.missing() == ["Xiinbal"] and calls["Xiinbal"] == portal_platforms.ROUNDS * portal_platforms.TRIES["Xiinbal"]   # never answered: tried every round, then named


def test_an_answer_without_one_of_the_platforms_says_so_in_its_first_lines():
    request = request_for("packages")
    payload = {"ok": True, "hotels": [{"hotel_name": "Solo HotelDO", "stars": 4, "rating": "8.5", "board": "Todo Incluido", "price_client": 9000.0, "price_base": 7500.0, "commission_amount": 1500.0, "price_currency": "MXN",
                                       "price_basis": "per_person", "taxes_included": True, "free_cancellation": True, "sponsored": False}], "flight": [{"airline": "Viva", "from": "MEX", "to": "CUN", "depart": "09:05", "arrive": "12:10", "stops": "Directo", "days_later": 0, "baggage": []},
                                                                                                                                                         {"airline": "Viva", "from": "CUN", "to": "MEX", "depart": "15:10", "arrive": "16:40", "stops": "Directo", "days_later": 0, "baggage": []}],
               "multi": True, "missing": ["Xiinbal", "Otro Portal"]}
    result = portal_quotes.clean_result(payload, "packages")
    assert result["missing"] == ["Xiinbal"]                                                        # only the platforms it knows
    picks = portal_packages.curate(request, result)
    text = portal_packages.render_curated(request, result, picks)
    assert "⚠️ No pude leer Xiinbal después de intentarlo varias veces" in text and "no la incluyen" in text


def test_the_exact_commission_is_read_only_for_the_hotels_that_make_the_answer_and_goes_into_their_rows():
    request = request_for("packages")
    raw = raw_of("provider_xiinbal_paquete.json")
    asked = []

    def read_one(name):
        asked.append(name)
        return {"commission_amount": 1100.0}                                                          # what Xiinbal's summary shows for the whole stay and party
    rows = portal_platforms.exact_commission_reader(request)(raw["results"], read_one)
    assert asked and len(asked) < len(raw["results"]) + 1 and len(set(asked)) == len(asked)         # each finalist once, not every hotel of the list
    assert all(("commission_amount" in row) == (row["hotel_name"] in asked) for row in rows)           # what was read is in its row, the others keep their estimate
    result = portal_platforms.provider_results.hotels_result({"results": rows}, request)
    read = [h for h in result["hotels"] if h["hotel_name"] in asked]
    assert read and all(abs(h["commission_amount"] * 2 - 1100.0) < 0.01 for h in read)                                   # Xiinbal's package commission is no longer 0 for them


def test_a_flight_only_search_also_goes_to_travel_inn_but_not_to_xiinbal_and_the_flights_are_ranked_together(monkeypatch):
    for key in ("TRAVELINN_USER", "TRAVELINN_PASS", "XIINBAL_USER", "XIINBAL_PASS"):
        monkeypatch.setenv(key, "x")
    assert portal_platforms.available("flights") == ["Travel Inn"] and portal_platforms.available("packages") == ["Travel Inn", "Xiinbal"]
    request = request_for("flights")
    assert portal_platforms.legacy_request(request)["tipo"] == "solo vuelo"
    got = portal_platforms.search("Travel Inn", request, scraper=lambda legacy: raw_of("provider_travelinn_vuelo.json"))
    assert got["ok"] and got["flights"] and portal_platforms.start_others(request, names=["Xiinbal"]) is None             # Xiinbal has no flight-only search
    hoteldo = [{"price_total": 9999.0, "currency": "MXN", "legs": [{"airline": "Viva", "from": "MEX", "to": "CUN", "depart": "09:05", "arrive": "12:10", "stops": "Directo", "days_later": 0, "baggage": []},
                                                                  {"airline": "Viva", "from": "CUN", "to": "MEX", "depart": "15:10", "arrive": "16:40", "stops": "Directo", "days_later": 0, "baggage": []}]}]
    result = portal_quotes.clean_result({"ok": True, "flights": hoteldo, "multi": True, "others": {"Travel Inn": got}}, "flights")
    assert result["multi"] and "Travel Inn" in result["others"]
    picks = portal_flights.curate(request, result)
    assert picks and {p["source"] for p in picks} <= {"HotelDO", "Travel Inn"} and all(p["multi"] for p in picks)
    cheapest = min(picks, key=lambda p: p["total"])
    assert cheapest["total"] < 9999.0 and cheapest["source"] == "Travel Inn"                                           # Travel Inn's real answer has cheaper flights than the HotelDO one made up here
    text = portal_quotes.render_messages(request, result)[0]
    assert "📍 Travel Inn" in text and text.count("📍") == len(picks)                                                    # every option says where it is from
