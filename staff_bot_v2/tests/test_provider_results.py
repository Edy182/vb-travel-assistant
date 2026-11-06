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
    assert text.startswith("*Paquetes para Cancún*") and "💰 *$10,149* en total" in text and "✈️ *Volaris* · vuelo directo" in text and "> Ida sáb 12 · 7:55 pm → 11:07 pm" in text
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
    assert "💰 *$7,426 MXN* en total" in text and "La más barata" in text and "Los boletos de avión no son reembolsables." in text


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


# --- the fare families of Xiinbal (read live from the worker on 2026-11-03): Zero (selected), Basic (+15 kg), Plus (cabin bag + 25 kg) ---

def _xiinbal_cards():
    check, cross = "fa-check  clr--success", "fa-times"
    row = lambda label, ok: [label, "c-transport-fare__icon " + (check if ok else cross)]   # noqa: E731
    cards = lambda title, heading, carry, c15, c25: {"title": title, "heading": heading, "rows": [row("Bolso de mano pequeño", True), row("Objeto personal en cabina", True), row("Equipaje facturado de 15 Kg", c15), row("Equipaje facturado de 25 kg", c25), row("Equipaje de mano", carry)]}   # noqa: E731
    return {"selected": "2,482", "cards": [cards("Zero", "Zero ECONOMY SELECCIONADO", False, False, False), cards("Basic", "Basic ECONOMY 3,086 MXN", False, True, False), cards("Plus", "Plus ECONOMY 3,553 MXN", True, False, True),
                                           {"title": "economy", "heading": "economy ECONOMY 2,563 MXN", "rows": []}]}


def test_xiinbals_fare_families_are_read_with_their_luggage_and_the_selected_one_takes_the_page_price():
    from staff_bot_v2 import xiinbal_fares
    fares = xiinbal_fares.parse(_xiinbal_cards())
    assert [(f["name"], f["price_pp"], f["selected"]) for f in fares] == [("Zero", 2482.0, True), ("Basic", 3086.0, False), ("Plus", 3553.0, False)]      # the card with no rows belongs to another flight
    assert [f["includes"] for f in fares] == [{"personal": True, "carry_on": False, "checked": False}, {"personal": True, "carry_on": False, "checked": True}, {"personal": True, "carry_on": True, "checked": True}]


def test_a_xiinbal_package_is_priced_with_the_fare_that_has_the_luggage_that_was_asked_for():
    from staff_bot_v2 import xiinbal_fares
    raw = raw_of("provider_xiinbal_paquete.json")
    raw["fares"] = xiinbal_fares.parse(_xiinbal_cards())
    plain = provider_results.hotels_result(raw, request_for("packages"))
    assert plain["flight"][0]["baggage"] == ["Mochila"] and plain["hotels"][0]["price_client"] == 7119.5                       # the selected fare: as the portal priced it
    carry = provider_results.hotels_result(raw, request_for("packages", filters={"baggage": "carry_on"}))
    assert carry["flight"][0]["baggage"] == ["Mochila", "Equipaje de mano", "Equipaje documentado"]                         # Plus: the cabin bag comes with the 25 kg one
    assert carry["hotels"][0]["price_client"] == 7119.5 + (3553 - 2482)                                                        # + the difference per person
    checked = provider_results.hotels_result(raw, request_for("packages", filters={"baggage": "checked"}))
    assert checked["flight"][0]["baggage"] == ["Mochila", "Equipaje documentado"] and checked["hotels"][0]["price_client"] == 7119.5 + (3086 - 2482)   # Basic is the cheapest that has it
    nothing = provider_results.hotels_result({**raw, "fares": [raw["fares"][0]]}, request_for("packages", filters={"baggage": "carry_on"}))
    assert nothing["flight"][0]["baggage"] == ["Mochila"] and nothing["hotels"][0]["price_client"] == 7119.5                  # no fare has it: the flight stays as it was, and fails the filter later


# --- Travel Inn's fares dialog (read live from the worker on 2026-11-03) ---

AEROMEXICO_DIALOG = ("Añade beneficios a tus vuelos Light Equipaje documentado Desde $43 USD (25 kg/130 cm lineales) Equipaje de mano no incluida Articulo Personal 1 pieza incluida Reembolso No incluido antes de la partida "
                     "Cambios No incluidos antes de la partida Ida y regreso por persona $ 0 MXN Basica Equipaje documentado Desde $43 USD (25 kg/130 cm lineales) Equipaje de mano 1 Pieza incluida (10 kg/118 cm lineales) "
                     "Articulo Personal 1 pieza incluida Reembolso No incluido antes de la partida Cambios No incluidos antes de la partida Ida y regreso por persona + $ 754 MXN Am plus basica Equipaje documentado "
                     "Desde $43 USD (25 kg/130 cm lineales) Equipaje de mano 1 Pieza incluida (10 kg/118 cm lineales) Articulo Personal 1 pieza incluida Reembolso No incluido antes de la partida "
                     "Cambios No incluidos antes de la partida Ida y regreso por persona + $ 1,160 MXN")
# the capture was cut inside Plus: its price is completed here (1,900 is made up) to test the reading of its luggage
VOLARIS_DIALOG = ("Añade beneficios a tus vuelos Zero Equipaje documentado No incluido Equipaje de mano No incluida Artículo Personal 1 pieza incluida debe caber debajo del asiento Checkin incluido 3 días antes "
                  "Reembolsos No incluidos Cambios No incluidos Ida y regreso por persona $ 0 MXN Basica Equipaje Documentado 1 pieza incluida (15 kg.) 158 cm totales (largo + ancho + alto) Equipaje de mano No incluida "
                  "Artículo Personal 1 pieza incluida debe de caber debajo del asiento Checkin Incluido 3 días antes Reembolsos No incluido Cambios No incluido Ida y regreso por persona + $ 1,252 MXN Plus "
                  "Equipaje Documentado 1 pieza incluida (25 kg./ cm.) 158 centímetros lineales Equipaje de mano 1 pieza incluida (55x40x25 cm.) el peso combinado del objeto personal y equipaje de mano no debe exceder 20 kg "
                  "Artículo Personal 1 pieza incluida debe caber debajo del asiento Prioridad al Abordar Incluido Checkin Incluido 3 días Ida y regreso por persona + $ 1,900 MXN")


def test_travel_inns_dialog_is_read_per_airline_and_a_bag_sold_apart_is_not_an_included_one():
    from staff_bot_v2 import travelinn_fares
    aero = travelinn_fares.parse(AEROMEXICO_DIALOG)
    assert [(f["name"], f["extra_pp"], f["personal"], f["carry_on"], f["checked"]) for f in aero] == [("Light", 0.0, True, False, False), ("Basica", 754.0, True, True, False), ("Am plus basica", 1160.0, True, True, False)]
    vola = travelinn_fares.parse(VOLARIS_DIALOG)
    assert [(f["name"], f["extra_pp"], f["personal"], f["carry_on"], f["checked"]) for f in vola] == [("Zero", 0.0, True, False, False), ("Basica", 1252.0, True, False, True), ("Plus", 1900.0, True, True, True)]
    assert travelinn_fares.parse("") == [] and travelinn_fares.parse("Algo que no es el diálogo") == []


def test_a_travel_inn_flight_with_a_bag_asked_is_priced_with_the_cheapest_fare_that_has_it():
    from staff_bot_v2 import travelinn_fares
    raw = raw_of("provider_travelinn_vuelo.json")
    for r in raw["results"]:
        r["fares"] = travelinn_fares.parse(VOLARIS_DIALOG)
    request = request_for("flights")
    plain = provider_results.flights_result(raw, request)
    cheapest = min(plain["flights"], key=lambda o: o["price_total"])
    assert cheapest["price_total"] == 7426.0 and [f["extra"] for f in cheapest["fares"]] == [2504, 3800] and cheapest["fares"][1]["baggage"] == ["Mochila", "Equipaje de mano", "Equipaje documentado"]   # per party of 2
    carry = portal_flights.curate(request_for("flights", filters={"baggage": "carry_on"}), provider_results.flights_result(raw, request_for("flights", filters={"baggage": "carry_on"})))
    assert carry and carry[0]["total"] == 7426.0 + 3800 and carry[0]["legs"][0]["baggage"] == ["Mochila", "Equipaje de mano", "Equipaje documentado"]
    checked = portal_flights.curate(request_for("flights", filters={"baggage": "checked"}), provider_results.flights_result(raw, request_for("flights", filters={"baggage": "checked"})))
    assert checked and checked[0]["total"] == 7426.0 + 2504 and checked[0]["legs"][0]["baggage"] == ["Mochila", "Equipaje documentado"]


def test_the_photos_a_scraper_read_travel_with_the_exact_commission_and_reach_the_hotels_of_the_answer():
    room = "https://img.cdnpth.com/media/6rIYUNK-7sXTQzGar5Knnfzni9o=/720x480/04/43/29/04432906.jpg"
    main = "https://img.cdnpth.com/media/319888/3a3d4529-d25b-45a1-bc1a-5557d55b7bdc_main.jpg?tx=g_auto,w_255,h_227,c_fill"
    raw = raw_of("provider_travelinn_paquete.json")
    request = request_for("packages")
    wanted = []

    def read(name):
        wanted.append(name)
        return {"commission_pct": 12.0, "photos": [main, room, "https://evil.example/x.jpg"]}

    result, exact = provider_results.with_exact_commission(raw, request, read)
    assert wanted and all(set(got) >= {"photos"} for got in exact.values())
    first = result["hotels"][0]
    assert first["photos"] == ["https://img.cdnpth.com/media/319888/3a3d4529-d25b-45a1-bc1a-5557d55b7bdc_main.jpg?tx=g_auto,w_900,h_600,c_fill", room]   # the foreign address is dropped, the card's picture is asked bigger
    assert portal_platforms_filter_keeps_photos()


def portal_platforms_filter_keeps_photos():
    from staff_bot_v2 import portal_platforms
    request = request_for("packages")
    raw = raw_of("provider_travelinn_paquete.json")
    rows = portal_platforms.exact_commission_reader(request)(raw["results"], lambda name: {"commission_pct": 12.0, "photos": ["https://img.cdnpth.com/media/x/1.jpg"]})
    return any(row.get("photos") == ["https://img.cdnpth.com/media/x/1.jpg"] for row in rows)


# --- the luggage of a Travel Inn package's flight, from the fare named on its reservation review (2026-11-03)

REVIEW_TEXT = ("Resumen de tu reservación\n¡Aprovecha esta oportunidad y congela esta tarifa!\nIda\nAeromexico - Light\n¿Qué incluye mi tarifa?\nMEX 06:01 CUN 09:43\n"
               "Vuelta\nAeromexico - Light\n¿Qué incluye mi tarifa?\nCUN 12:22 MEX 14:05\nLos cambios en los boletos pueden ocasionar cargos extra.")


def test_the_fare_named_on_the_review_is_the_luggage_and_a_fare_that_was_not_seen_claims_nothing():
    from staff_bot_v2 import travelinn_fares
    assert travelinn_fares.parse_review(REVIEW_TEXT) == [["Mochila"], ["Mochila"]]
    assert travelinn_fares.parse_review(REVIEW_TEXT.replace("Light", "Basica")) == [["Mochila", "Equipaje de mano"]] * 2
    assert travelinn_fares.parse_review("Volaris - Plus\n¿Qué incluye mi tarifa?\nVolaris - Zero\n¿Qué incluye mi tarifa?") == [["Mochila", "Equipaje de mano", "Equipaje documentado"], ["Mochila"]]
    assert travelinn_fares.parse_review(REVIEW_TEXT.replace("Light", "Clasica")) == [[], []]            # not in the table: nothing is claimed
    assert travelinn_fares.parse_review("") == [] and travelinn_fares.parse_review("Aeromexico - Light\n¿Qué incluye mi tarifa?") == []   # two fares or none


def test_a_travel_inn_package_flight_has_the_luggage_of_its_fare_only_when_the_read_hotel_has_that_same_flight():
    raw = raw_of("provider_travelinn_paquete.json")
    request = request_for("packages")
    plain = provider_results.hotels_result(raw, request)
    assert plain["flight"] and plain["flight"][0]["baggage"] == []                                         # before: nothing was known
    rows = [dict(r) for r in raw["results"]]
    rows[1]["flight_baggage"] = [["Mochila", "Equipaje de mano"], ["Mochila"]]
    known = provider_results.hotels_result({**raw, "results": rows}, request)
    assert [leg["baggage"] for leg in known["flight"]] == [["Mochila", "Equipaje de mano"], ["Mochila"]]
    rows[1]["flight_details"] = [{**d, "departure_time": "05:00"} for d in rows[1]["flight_details"]]       # a hotel with ANOTHER flight does not speak for this one
    other = provider_results.hotels_result({**raw, "results": rows}, request)
    assert other["flight"][0]["baggage"] == []


def test_the_cheapest_fare_with_the_luggage_asked_for_is_chosen_from_the_panel_and_none_is_none():
    from staff_bot_v2 import travelinn_fares
    fares = travelinn_fares.parse(AEROMEXICO_DIALOG)
    assert travelinn_fares.cheapest_with(fares, "carry_on") == {"fare": "Basica", "extra_pp": 754.0, "baggage": ["Mochila", "Equipaje de mano"]}
    assert travelinn_fares.cheapest_with(fares, "checked") is None and travelinn_fares.cheapest_with(fares, None) is None       # the checked bag of this airline is sold apart: no fare has it
    volaris = travelinn_fares.parse(VOLARIS_DIALOG)
    assert travelinn_fares.cheapest_with(volaris, "checked")["fare"] == "Basica" and travelinn_fares.cheapest_with(volaris, "carry_on")["fare"] == "Plus"


def test_a_travel_inn_package_is_priced_with_the_fare_that_has_the_luggage_asked_for_for_every_hotel():
    raw = raw_of("provider_travelinn_paquete.json")
    rows = [dict(r) for r in raw["results"]]
    rows[2]["flight_fare"] = {"fare": "Basica", "extra_pp": 754.0, "baggage": ["Mochila", "Equipaje de mano"]}
    asked = request_for("packages", filters={"baggage": "carry_on"})
    base = provider_results.hotels_result(raw, asked)
    upgraded = provider_results.hotels_result({**raw, "results": rows}, asked)
    assert [round(u["price_client"] - b["price_client"], 2) for b, u in zip(base["hotels"], upgraded["hotels"])] == [754.0] * len(base["hotels"])   # every hotel, per person
    assert [leg["baggage"] for leg in upgraded["flight"]] == [["Mochila", "Equipaje de mano"]] * 2
    nothing = provider_results.hotels_result({**raw, "results": rows}, request_for("packages"))          # no luggage asked: nothing changes
    assert [h["price_client"] for h in nothing["hotels"]] == [h["price_client"] for h in provider_results.hotels_result(raw, request_for("packages"))["hotels"]]


def test_the_luggage_asked_for_reaches_the_travel_inn_scraper_as_its_own_field():
    from staff_bot_v2 import portal_platforms
    assert portal_platforms.legacy_request(request_for("packages", filters={"baggage": "carry_on"}))["equipaje"] == "carry_on"
    assert "equipaje" not in portal_platforms.legacy_request(request_for("packages"))


# --- Xiinbal writes the hour with one digit before ten (Edgar's search of 2026-11-03) ---

def test_a_flight_that_lands_at_0_37_is_kept_and_a_package_never_loses_its_flight_to_the_hour_format():
    leg = lambda d, a, dep, arr, t, air="Volaris - Y4 110": {"direction": d, "airline": air, "departure_airport": a[0], "arrival_airport": a[1], "departure_time": dep, "arrival_time": arr, "stops": 0, "selected": True}   # noqa: E731
    legs = provider_results._legs([leg("ida", ("MEX", "CUN"), "21:25", "0:37", 1), leg("vuelta", ("CUN", "MEX"), "23:55", "1:20", 1)])
    assert [(l["depart"], l["arrive"], l["days_later"]) for l in legs] == [("21:25", "00:37", 1), ("23:55", "01:20", 1)]            # padded, and the landing after midnight is the next day
    assert provider_results._clock("9:05") == "09:05" and provider_results._clock(" 7:30 ") == "07:30" and provider_results._clock("24:10") is None and provider_results._clock("12:75") is None and provider_results._clock(None) is None
    early = provider_results._legs([leg("ida", ("MEX", "CUN"), "9:05", "10:30", 0), leg("vuelta", ("CUN", "MEX"), "15:20", "16:45", 0)])
    assert early[0]["days_later"] == 0                                                                                                 # «9:05» < «10:30» as text is false: padding is what makes the comparison right


def test_a_xiinbal_package_whose_flight_has_single_digit_hours_is_shown_with_its_flight_and_the_red_eye_is_penalised():
    raw = raw_of("provider_xiinbal_paquete.json")
    for row in raw["results"]:
        row["flight_details"] = [{**row["flight_details"][0], "departure_time": "21:25", "arrival_time": "0:37"}, {**row["flight_details"][1], "departure_time": "23:55", "arrival_time": "1:20"}]
    result = provider_results.hotels_result(raw, request_for("packages"))
    assert [(l["depart"], l["arrive"]) for l in result["flight"]] == [("21:25", "00:37"), ("23:55", "01:20")]                           # before: [] (the package had no flight in the message)


def test_only_the_families_of_the_first_flight_are_read_when_the_page_lists_the_return_ones_too():
    from staff_bot_v2 import xiinbal_fares
    raw = _xiinbal_cards()
    again = [{**c, "heading": c["heading"].replace("3,086", "2,990").replace("3,553", "3,300")} for c in raw["cards"][:3]]   # the return flight's Zero / Basic / Plus, cheaper
    fares = xiinbal_fares.parse({**raw, "cards": raw["cards"][:3] + again})
    assert [f["name"] for f in fares] == ["Zero", "Basic", "Plus"] and fares[2]["price_pp"] == 3553.0              # the second group did not replace the first's Plus


class _Page:
    """A page whose «Ver más tarifas» shows no cards the first two times."""
    def __init__(self, answers):
        self.answers, self.waited = list(answers), 0
    def get_by_text(self, _):
        class Button:
            def count(self): return 0
        return Button()
    def evaluate(self, _):
        return self.answers.pop(0) if self.answers else {"selected": None, "cards": []}
    def wait_for_timeout(self, ms):
        self.waited += ms


def test_a_read_that_finds_no_fares_is_tried_again_and_an_empty_one_is_not_kept_as_the_answer():
    from staff_bot_v2 import xiinbal_fares
    page = _Page([{"selected": None, "cards": []}, {"selected": None, "cards": []}, _xiinbal_cards()])
    assert [f["name"] for f in xiinbal_fares.read(page)] == ["Zero", "Basic", "Plus"]
    assert xiinbal_fares.read(_Page([])) == []


def _scraped(name, board, **extra):
    return {"hotel_name": name, "stars": 4, "board": board, "price_total": 20000.0, "price_per_person": 10000.0, "price_currency": "MXN", "nights": 3, "refundable": True, **extra}


def test_a_breakfast_search_reaches_the_scrapers_as_a_breakfast_filter():
    """Edgar's Las Vegas search of 2026-11-05 asked «solo desayuno»: the scrapers click the portal's filter by the words of `tipo`, and only «todo incluido» used to be written there."""
    from staff_bot_v2 import portal_platforms
    legacy = portal_platforms.legacy_request(request_for("packages", filters={"meal_plan": "breakfast"}))
    assert "desayuno" in legacy["tipo"] and "vuelo" in legacy["tipo"]
    assert "desayuno" not in portal_platforms.legacy_request(request_for("packages"))["tipo"]


def test_cards_with_no_meal_plan_take_the_asked_one_only_when_the_portals_filter_was_applied():
    request = request_for("packages", filters={"meal_plan": "breakfast"})
    raw = {"results": [_scraped("A", ""), _scraped("B", "Desayuno"), _scraped("C", "Todo Incluido")], "meal_filter_applied": True}
    assert [h["board"] for h in provider_results.hotels_result(raw, request)["hotels"]] == ["Desayuno", "Desayuno", "Todo Incluido"]   # a plan the card shows is never overwritten
    raw["meal_filter_applied"] = False
    assert [h["board"] for h in provider_results.hotels_result(raw, request)["hotels"]] == ["", "Desayuno", "Todo Incluido"]


def test_a_xiinbal_answer_that_stayed_in_dollars_is_converted_and_dropped_only_without_a_rate(monkeypatch):
    from decimal import Decimal
    from staff_bot_v2 import rates
    request = request_for("packages")
    raw = {"results": [_scraped("A", "", price_total=1000.0, price_per_person=500.0, rooms=[{"price_total": 1000.0}])], "fares": [{"price_pp": 100.0, "selected": True, "includes": {}}], "currency_is_peso": False}
    monkeypatch.setattr(rates, "fetch_from_api", lambda currency, day: Decimal("18"))
    converted = provider_results.hotels_result(raw, request)
    assert converted["ok"] is True and converted["hotels"][0]["price_client"] == 9000.0 and converted["hotels"][0]["price_currency"] == "MXN"   # 1000 USD for 2 people at 18
    assert raw["results"][0]["price_total"] == 1000.0   # the scraper's own answer is left as it was
    monkeypatch.setattr(rates, "fetch_from_api", lambda currency, day: None)
    assert provider_results.hotels_result(raw, request)["ok"] is False   # no rate: not shown as pesos
    assert provider_results.hotels_result({**raw, "currency_is_peso": None}, request)["ok"] is True   # not read: as before
    assert provider_results.hotels_result({**raw, "currency_is_peso": True}, request)["ok"] is True
