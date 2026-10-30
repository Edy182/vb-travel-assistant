# -*- coding: utf-8 -*-
"""The answers of the legacy scrapers (Travel Inn, Xiinbal) turned into the shape of HotelDO's, and then through the code that already writes the three options. The fixtures are real answers of the two scrapers
read on 2026-10-30 (Cancún, 12-17 Dec 2026, 2 adults, from Ciudad de México). No database, no browser."""
import json
import pathlib
from datetime import date

from staff_bot_v2 import portal_flights, portal_packages, portal_quotes, provider_results

FIXTURES = pathlib.Path(__file__).parent / "fixtures"
TODAY = date(2026, 10, 28)


def raw_of(name):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def request_for(mode, **change):
    ask = {"mode": mode, "destination": "Cancún", "origin": "Ciudad de Mexico" if mode != "hotels" else None, "check_in": "2026-12-12", "check_out": "2026-12-17", "adults": 2, "child_ages": []}
    return portal_quotes.clean_request({**ask, **change}, today=TODAY)


def test_a_xiinbal_package_keeps_its_total_as_the_price_per_person_times_the_party_and_its_flight_and_has_no_estimated_commission():
    request = request_for("packages")
    result = provider_results.hotels_result(raw_of("provider_xiinbal_paquete.json"), request)
    assert result["ok"] and len(result["hotels"]) == 5
    first = result["hotels"][0]
    assert first["hotel_name"] == "Wyndham Garden Cancun Downtown" and first["price_basis"] == "per_person" and first["price_client"] == 7119.5   # 14,239 for the two adults
    assert first["commission_amount"] == 0 and first["taxes_included"] is True and first["board"] == "Desayuno" and first["stars"] == 4
    assert [(leg["airline"], leg["from"], leg["to"], leg["depart"], leg["arrive"], leg["stops"]) for leg in result["flight"]] == [("Volaris", "MEX", "CUN", "19:55", "23:07", "Directo"), ("Volaris", "CUN", "MEX", "10:25", "11:50", "Directo")]


def test_a_xiinbal_package_goes_through_the_code_that_writes_the_three_packages():
    request = request_for("packages")
    result = provider_results.hotels_result(raw_of("provider_xiinbal_paquete.json"), request)
    picks = portal_packages.curate(request, result)
    assert picks and picks[0]["labels"][0] == "cheapest" and picks[0]["total"] == 10149      # Hotel Santa Maria, the cheapest of the five
    text = portal_quotes.render_messages(request, result)[0]
    assert text.startswith("*Paquetes para Cancún*") and "💰 $10,149 en total" in text and "✈️ Volaris, vuelo directo" in text and "Ida sáb 12: de 7:55 pm a 11:07 pm" in text
    assert "🧾 Comisión" not in text                                                            # the commission of a Xiinbal package is not known until its summary is read


def test_a_travelinn_package_takes_the_total_of_the_party_and_the_commission_of_its_tier():
    request = request_for("packages")
    raw = raw_of("provider_travelinn_paquete.json")
    raw["results"][0]["commission_pct"] = 17            # All Ritmo carries «+2 % extra de comisión»
    result = provider_results.hotels_result(raw, request)
    hotel = next(h for h in result["hotels"] if h["hotel_name"].startswith("All Ritmo"))
    assert hotel["price_client"] == 6877.5 and abs(hotel["commission_amount"] - 13755 * 0.17 / 2) <= 0.01      # per person, like HotelDO's package cards (a cent of rounding)
    plain = next(h for h in result["hotels"] if h["hotel_name"].startswith("Riu Dunamar"))
    assert abs(plain["commission_amount"] - plain["price_client"] * 0.15) <= 0.01               # no label: the base 15 %
    text = portal_quotes.render_messages(request, result)[0]
    assert "*3. La que más te deja*" in text or "La que más te deja" in text and "🧾 Comisión" in text


def test_a_hotel_only_answer_has_the_stays_total_and_a_commission_that_is_the_tier_of_the_hotel():
    request = request_for("hotels")
    raw = {"results": [{"supplier": "Travel Inn", "hotel_name": "All Ritmo", "stars": 4, "board": "Todo Incluido", "price_total": 7051.0, "price_currency": "MXN", "refundable": True, "commission_pct": 17},
                       {"supplier": "Travel Inn", "hotel_name": "Plain", "stars": 3, "board": "", "price_total": 5000.0, "price_currency": "MXN", "refundable": False},
                       {"supplier": "Xiinbal", "hotel_name": "Jardín Cancún", "stars": 2, "board": "", "price_total": 3450.0, "price_currency": "MXN", "free_cancellation": True},
                       {"supplier": "Xiinbal", "hotel_name": "Sin precio", "stars": 2, "price_total": 0}]}
    result = provider_results.hotels_result(raw, request)
    by_name = {h["hotel_name"]: h for h in result["hotels"]}
    assert set(by_name) == {"All Ritmo", "Plain", "Jardín Cancún"}                         # the one with no price is dropped
    assert by_name["All Ritmo"]["price_basis"] == "stay_total" and by_name["All Ritmo"]["price_client"] == 7051.0
    assert by_name["All Ritmo"]["commission_amount"] == 1198.67 and by_name["Plain"]["commission_amount"] == 750.0 and by_name["Jardín Cancún"]["commission_amount"] == 517.5   # 17 %, 15 %, Xiinbal hotel-only 15 %
    assert by_name["All Ritmo"]["free_cancellation"] is True and by_name["Plain"]["free_cancellation"] is False
    picks = portal_packages.curate_hotels(request, result)
    assert [p["hotel"]["hotel_name"] for p in picks][0] == "Jardín Cancún"                  # the cheapest
    assert "*Hoteles en Cancún*" in portal_quotes.render_messages(request, result)[0]


def test_an_amount_the_scraper_read_wins_over_the_estimate_and_a_hotel_without_flight_legs_is_not_a_package_flight():
    request = request_for("packages")
    raw = {"results": [{"supplier": "Xiinbal", "hotel_name": "Con comisión leída", "stars": 3, "price_total": 20000.0, "commission_amount": 1700.0, "flight_details": []}]}
    result = provider_results.hotels_result(raw, request)
    assert result["hotels"][0]["commission_amount"] == 850.0 and result["flight"] == []     # 1,700 for the two adults, 850 per person


def test_an_empty_answer_is_a_failure_the_bot_already_knows():
    for mode in ("hotels", "packages", "flights"):
        request = request_for(mode)
        build = provider_results.flights_result if mode == "flights" else provider_results.hotels_result
        assert build({"results": [], "errors": ["x"]}, request) == {"ok": False, "reason": "no_results"} or build({"results": []}, request)["ok"] is False


def test_the_round_trips_of_a_flight_search_keep_the_ones_that_can_win_and_go_through_the_three_flights_writer():
    request = request_for("flights")
    result = provider_results.flights_result(raw_of("provider_travelinn_vuelo.json"), request)
    assert result["ok"] and 3 <= len(result["flights"]) <= portal_quotes.MAX_FLIGHTS
    cheapest = min(result["flights"], key=lambda o: o["price_total"])
    assert cheapest["price_total"] == 7426.0 and cheapest["legs"][0]["airline"] == "Volaris" and cheapest["legs"][0]["baggage"] == ["Mochila"]
    assert [leg["from"] + leg["to"] for leg in cheapest["legs"]] == ["MEXCUN", "CUNMEX"]
    picks = portal_flights.curate(request, result)
    assert picks and picks[0]["total"] == 7426.0
    text = portal_quotes.render_messages(request, result)[0]
    assert "💰 $7,426 MXN en total" in text and "La más barata" in text and "Los boletos de avión no son reembolsables." in text


# --- the exact commission of the hotels that came out ---

def test_the_exact_commission_of_the_three_decides_again_and_a_hotel_that_could_not_be_read_keeps_its_estimate():
    request = request_for("packages")
    raw = raw_of("provider_travelinn_paquete.json")
    estimated = portal_packages.curate(request, provider_results.hotels_result(raw, request))
    top = next(p for p in estimated if "commission" in p["labels"])["hotel"]["hotel_name"]
    asked = []

    def read(name):
        asked.append(name)
        if name.startswith("Riu Latino"):
            return {"commission_pct": 40}                       # a hotel that was not among the three pays much more than its estimate: it enters on the second round
        if name == top:
            return {"commission_pct": 15}
        return None                                              # unreadable: the estimate stays

    result, exact = provider_results.with_exact_commission(raw, request, read)
    assert len(asked) == len(set(asked)) and top in asked                                   # nobody is asked twice
    # the list is read only for the hotels that came out; 40 % on Riu Latino only matters if it entered the three
    picks = portal_packages.curate(request, result)
    assert picks and all(p["hotel"]["hotel_name"] in exact for p in picks)                  # every hotel shown has been asked
    nobody = provider_results.with_exact_commission(raw, request, lambda name: None)[1]
    assert nobody and all(v == {} for v in nobody.values())                                   # nothing could be read: every estimate stays and the run ends


def test_a_read_percentage_or_amount_replaces_the_estimate_in_the_answer():
    request = request_for("hotels")
    raw = {"results": [{"supplier": "Travel Inn", "hotel_name": "Uno", "stars": 4, "price_total": 10000.0, "price_currency": "MXN"}, {"supplier": "Xiinbal", "hotel_name": "Dos", "stars": 3, "price_total": 8000.0, "price_currency": "MXN"}]}
    read = {"Uno": {"commission_pct": 18}, "Dos": {"commission_amount": 1234.5}}
    result, exact = provider_results.with_exact_commission(raw, request, lambda name: read[name])
    by_name = {h["hotel_name"]: h for h in result["hotels"]}
    assert by_name["Uno"]["commission_amount"] == 1800.0 and by_name["Dos"]["commission_amount"] == 1234.5 and set(exact) == {"Uno", "Dos"}
