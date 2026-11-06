# -*- coding: utf-8 -*-
"""HotelDO's flight options from its own service (`hoteldo_flights`). The JSON is synthetic, shaped like the fields read live on 2026-11-05 (Edgar's Las Vegas package search, 2 adults, MEX to LAS, 21 to 24 January 2027)."""
from types import SimpleNamespace

from staff_bot_v2 import hoteldo_flights as hf, portal_format as fmt, portal_quotes as pq
from staff_bot_v2.portal_runner import Runner


def route(origin, target, depart, arrive, code, *, stops=0, baggage=None, days=0):
    return {"segments": [{"airlineCode": code}], "airlines": [code], "stopsCount": stops, "daysDifference": days,
            "departure": {"airportCode": origin, "date": f"2027-01-21T{depart}:00-06:00"}, "arrival": {"airportCode": target, "date": f"2027-01-21T{arrive}:00-08:00"},
            "baggageInfo": baggage or {"quantity": 0, "baggageInfoType": "NOT_INCLUDED_WITH_UPSELLING", "backpackType": "INCLUDED", "carryonType": "NOT_INCLUDED"}}


CHECKED = {"quantity": 1, "baggageInfoType": "INCLUDED_WEIGHT", "backpackType": "INCLUDED", "carryonType": "NOT_INCLUDED"}


def entry(out, back, total):
    return {"item": {"routeChoices": [{"type": "OUTBOUND", "routes": [out], "selectedRouteIndex": 1}, {"type": "INBOUND", "routes": [back], "selectedRouteIndex": 1}], "priceDetail": {"totalFare": {"amount": total}}}}


REFERENCE = entry(route("MEX", "LAS", "12:05", "13:58", "Y4"), route("LAS", "MEX", "14:20", "20:05", "VB"), 19294)
CHECKED_OPTION = entry(route("MEX", "LAS", "11:00", "12:50", "VB", baggage=CHECKED), route("LAS", "MEX", "14:20", "20:05", "VB", baggage=CHECKED), 21642)
WITH_STOP = entry(route("MEX", "LAS", "17:00", "22:29", "AA", stops=1, baggage=CHECKED), route("LAS", "MEX", "06:05", "19:40", "AA", stops=1, baggage=CHECKED, days=0), 25000)


def test_a_service_item_is_an_option_with_its_legs_baggage_and_final_price():
    option = hf.option_of(REFERENCE)
    assert option["price_total"] == 19294.0
    out, back = option["legs"]
    assert (out["from"], out["to"], out["depart"], out["arrive"], out["airline"], out["stops"]) == ("MEX", "LAS", "12:05", "13:58", "Volaris", "Directo")
    assert back["airline"] == "Viva" and back["depart"] == "14:20"
    assert fmt.baggage_kinds(out["baggage"]) == {"backpack"}   # the backpack only: no carry-on, no checked bag
    assert fmt.baggage_kinds(hf.option_of(CHECKED_OPTION)["legs"][0]["baggage"]) == {"backpack", "checked"}
    assert hf.option_of(WITH_STOP)["legs"][0]["stops"] == "1 Escala"


def test_options_are_distinct_cheapest_first_and_the_options_pass_the_bots_own_validators():
    unfiltered, filtered = {"items": [REFERENCE, CHECKED_OPTION]}, {"items": [CHECKED_OPTION, WITH_STOP]}
    options = hf.options_of([unfiltered, filtered])
    assert [o["price_total"] for o in options] == [19294.0, 21642.0, 25000.0]
    checked = pq.apply_flight_filters(options, {"baggage": "checked"})
    assert [o["price_total"] for o in checked] == [21642.0, 25000.0]   # the luggage Edgar asked for is now decidable; before, there was one flight and it had none
    assert all(pq._flight_option(o) for o in options)


def test_a_malformed_item_is_left_out_and_nothing_raises():
    bad = {"item": {"routeChoices": [{"type": "OUTBOUND", "routes": []}], "priceDetail": {}}}
    assert hf.options_of([{"items": [bad, None, {"item": "x"}, REFERENCE]}]) == [hf.option_of(REFERENCE)]
    assert hf.options_of([{}, None]) == []


def test_the_other_pages_of_the_call_are_asked_for_with_a_bound():
    url = "https://ag.example/shop/flights-busquets/api/v1/web/search-trips?baggage=checked&limit=10&offset=0&outboundAirports=MEX"
    assert hf.offsets_missing({"pagination": {"itemsCount": 82, "itemsPerPage": 10}}) == [10, 20, 30]   # bounded: 9 pages exist, 4 are read
    assert hf.offsets_missing({"pagination": {"itemsCount": 8, "itemsPerPage": 10}}) == []
    assert hf.offsets_missing({}) == [] and hf.offsets_missing({"pagination": "odd"}) == []
    changed = hf.page_url(url, 20)
    assert "offset=20" in changed and "offset=0" not in changed and "baggage=checked" in changed and "outboundAirports=MEX" in changed


class FakePage:
    def __init__(self, pages):
        self.pages, self.asked = pages, []

    def evaluate(self, _script, url):
        self.asked.append(url)
        return self.pages.pop(0) if self.pages else None


def test_the_runner_builds_the_options_from_what_the_picker_asked_and_the_next_pages():
    runner = Runner.__new__(Runner)
    url = "https://ag.example/shop/flights-busquets/api/v1/web/search-trips?baggage=checked&limit=10&offset=0"
    runner._trips = [(url + "&x=1", {"items": [REFERENCE]}), (url, {"items": [CHECKED_OPTION], "pagination": {"itemsCount": 20, "itemsPerPage": 10}})]
    runner.page = FakePage([{"items": [WITH_STOP]}])
    reference = hf.option_of(REFERENCE)["legs"]
    options = runner._flight_options_from_service(reference, {"filters": {}})
    assert [o["price_total"] for o in options] == [19294.0, 21642.0] and "offset=10" in runner.page.asked[0]   # the 25,000 one lands at 22:29 and returns at 6:05 am: outside the hours rule
    runner._trips = []
    assert runner._flight_options_from_service(reference, {"filters": {}}) == []


def test_the_answer_never_carries_more_options_than_the_server_accepts_and_keeps_the_reference():
    """2026-11-06: 40 options went to the server, which accepts 10 and refused the whole search («resultado inválido»); the person got «No pude buscar en HotelDO»."""
    runner = Runner.__new__(Runner)
    many = [entry(route("MEX", "LAS", f"{6 + i // 4:02d}:{(i % 4) * 15:02d}", "13:00", "VB", baggage=CHECKED), route("LAS", "MEX", "14:20", "20:05", "VB", baggage=CHECKED), 20000 + 100 * i) for i in range(40)]
    runner._trips = [("https://ag.example/search-trips?baggage=checked", {"items": many + [REFERENCE]})]
    runner.page = FakePage([])
    reference = hf.option_of(REFERENCE)["legs"]
    request = {"filters": {"baggage": "checked", "airports": ["MEX"]}}
    options = runner._flight_options_from_service(reference, request)
    assert 0 < len(options) <= pq.MAX_FLIGHTS
    assert any([(l["from"], l["depart"]) for l in o["legs"]] == [(l["from"], l["depart"]) for l in reference] for o in options)   # the flight every difference is measured against stays
    payload = {"ok": True, "hotels": [{"hotel_name": "A", "stars": 3, "board": "Desayuno", "price_client": 9000, "price_base": 0, "commission_amount": 0, "price_currency": "MXN", "price_basis": "per_person", "taxes_included": True,
                                       "free_cancellation": True}], "flight": reference, "flight_options": options, "base_hotel": "A"}
    assert pq.clean_result(payload, "packages")["flight_options"]   # the server's own validation accepts it
