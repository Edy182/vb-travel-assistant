# -*- coding: utf-8 -*-
"""Travel Inn's list as its own service gives it (`providers/travelinn_api.py`). The JSON is synthetic, shaped like the fields captured live on 2026-11-03."""
from providers import travelinn_api as api

LIST_URL = "https://hotel-api.web-travel.com/filter/v2/list?page=1&pageSize=20&checkIn=2026-12-10&pax=2&filters=%5B4%5D&orderBy=price"


def hotel(name, price, code="I", **extra):
    return {"name": name, "price": price, "stars": 4.5, "hotelId": 7, "uri": name.lower().replace(" ", "-"), "hasFreeCancellation": True,
            "surveyAverage": {"averageValue": 4.4}, "mainPhoto": {"cloudUri": "https://img/x.jpg"}, "locationInfo": {"city": "Cancún"},
            "rates": [{"mealPlanCode": "E", "totalRoomRate": 9000}, {"mealPlanCode": code, "totalRoomRate": 8000}], **extra}


FLIGHT = [{"direction": "ida", "departure_time": "08:00", "arrival_time": "11:00"}, {"direction": "vuelta", "departure_time": "14:00", "arrival_time": "17:00"}]


def test_page_url_keeps_the_filters_and_changes_the_paging():
    url = api.page_url(LIST_URL, 3, 50)
    assert "page=3" in url and "pageSize=50" in url and "filters=%5B4%5D" in url and "checkIn=2026-12-10" in url


def test_pages_needed():
    assert api.pages_needed(27) == 1 and api.pages_needed(51) == 2 and api.pages_needed(0) == 1 and api.pages_needed(None) == 1


def test_board_comes_from_the_cheapest_rate():
    assert api.board_of(hotel("A", 1, "I")) == "Todo Incluido"
    assert api.board_of(hotel("A", 1, "L")) == "Desayuno"
    assert api.board_of({"rates": []}) == ""
    assert api.board_of(hotel("A", 1, "Z")) == ""   # a code the portal does not filter by: unknown, not guessed


def test_rating_is_out_of_ten():
    assert api.rating_of(hotel("A", 1)) == 8.8
    assert api.rating_of({"surveyAverage": {"averageValue": 0}}) is None
    assert api.rating_of({}) is None


def test_merge_fills_what_the_card_lacked_and_adds_what_it_did_not_reach():
    read = [{"hotel_name": "Hotel Uno", "board": "", "rating": None, "price_total": 20000, "flight_details": FLIGHT}]
    rows, added = api.merge(read, [hotel("Hotel Uno", 10000), hotel("Hotel Dos", 12000, "L")], party=2, nights=5)
    assert added == 1 and len(rows) == 2
    one, two = rows
    assert one["board"] == "Todo Incluido" and one["rating"] == 8.8 and one["price_total"] == 20000   # what the card read is kept
    assert two["hotel_name"] == "Hotel Dos" and two["price_total"] == 24000 and two["price_per_night"] == 12000 and two["board"] == "Desayuno"
    assert two["flight_details"] == FLIGHT and two["from_api"] and two["commission_pct"] == 15.0 and two["supplier"] == "Travel Inn"


def test_merge_never_overwrites_a_board_the_card_wrote():
    read = [{"hotel_name": "Hotel Uno", "board": "Desayuno", "rating": 9.0, "flight_details": FLIGHT}]
    rows, added = api.merge(read, [hotel("Hotel Uno", 10000, "I")], party=2, nights=5)
    assert added == 0 and rows[0]["board"] == "Desayuno" and rows[0]["rating"] == 9.0


def test_same_hotel_by_name_without_punctuation():
    read = [{"hotel_name": "Grand Oasis Cancún", "board": "", "flight_details": FLIGHT}]
    rows, added = api.merge(read, [hotel("Grand Oasis Cancun", 1000)], party=2, nights=5)   # accents are folded: the same hotel written with and without one is not added twice
    assert added == 0
    read = [{"hotel_name": "Riu Palace & Spa", "board": "", "flight_details": FLIGHT}]
    rows, added = api.merge(read, [hotel("Riu Palace &amp; Spa", 1000)], party=2, nights=5)
    assert added == 0 and rows[0]["board"] == "Todo Incluido"


def test_no_flight_no_added_rows():
    rows, added = api.merge([{"hotel_name": "Hotel Uno", "board": "", "flight_details": []}], [hotel("Hotel Dos", 1000)], party=2, nights=5)
    assert added == 0 and len(rows) == 1   # a package row without its flight would be priced as a hotel


def test_hotels_without_price_are_skipped():
    rows, added = api.merge([{"hotel_name": "Hotel Uno", "flight_details": FLIGHT}], [hotel("Hotel Dos", 0), {"name": "Hotel Tres"}], party=2, nights=5)
    assert added == 0
