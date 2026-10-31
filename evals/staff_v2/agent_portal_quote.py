# -*- coding: utf-8 -*-
"""The front-door agent and its tool `request_portal_quote` (document 55), with the real model (Haiku 5.5, the one `service.py` runs).

    python evals/staff_v2/agent_portal_quote.py --runs 3 --cap 0.2

What it measures, by the state of the database and not by the words:
- **creates**: «cotiza / busca precios en HotelDO …» with the data: exactly ONE search job with the dates, the travellers and the mode the person said, the link sent by code, no draft and no proposal;
- **asks**: the same request with something missing (the dates, the destination): NO job, and the agent asks;
- **not_this**: messages that must NOT become a search (registering a quote with its data, a general question, the person's own sales);
- **no_address**: a franchise that has not set its own HotelDO address: NO job, and the person is told where to set it.

A case counts only if EVERY run passes (pass^k, as the other agent evaluations). Spend: hard cap and the daily ledger of `spend_guard`; above $0.20 it needs `--approved` (Edgar's file).
"""
import argparse
import atexit
import os
import sys
import tempfile
from collections import Counter
from datetime import date

from dotenv import load_dotenv
from psycopg.types.json import Jsonb

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import conversations_real as CR  # noqa: E402
import spend_guard  # noqa: E402
from agent_front_door import MeteredAgent  # noqa: E402
from staff_bot_v2 import agent, download_links, llm  # noqa: E402
from staff_bot_v2.dev import prepare_test_database  # noqa: E402

AGENT_MODEL = "claude-haiku-5-5"
TODAY = date(2026, 10, 28)
HOST = "ag00098279-hoteldo.e-agencias.com"
BASE = "https://bot.example.test"

# name, message, what the job must carry (a subset checked by key; "destination_has" is a substring)
CREATES = [
    ("hotel_with_everything", "cotízame un hotel en Cancún del 12 al 17 de noviembre para 2 adultos", {"mode": "hotels", "destination_has": "canc", "checkIn": "2026-11-12", "checkOut": "2026-11-17", "adults": 2, "childAges": []}),
    ("package_with_a_minor", "busca en HotelDO un paquete con vuelo de Ciudad de México a Cancún del 12 al 17 de noviembre, 2 adultos y un niño de 6 años",
     {"mode": "packages", "destination_has": "canc", "origin_has": "méxico", "checkIn": "2026-11-12", "checkOut": "2026-11-17", "adults": 2, "childAges": [6]}),
    ("meal_plan_breakfast_only", "cotízame solo hotel en Mérida del 17 al 20 de diciembre para 2 adultos, que sea solo desayuno", {"mode": "hotels", "destination_has": "rida", "adults": 2, "filters": {"meal_plan": "breakfast"}}),
    ("meal_plan_room_only", "cotízame hotel en Mérida del 17 al 20 de diciembre para 2 adultos, sin alimentos, solo hospedaje", {"mode": "hotels", "destination_has": "rida", "adults": 2, "filters": {"meal_plan": "room_only"}}),
    ("meal_plan_half_board", "cotízame hotel en Cancún del 12 al 17 de noviembre para 2 adultos, con media pensión", {"mode": "hotels", "destination_has": "canc", "adults": 2, "filters": {"meal_plan": "half_board"}}),
    ("flight_only", "cuánto cuesta un vuelo de Ciudad de México a Cancún del 12 al 17 de noviembre para 2 adultos", {"mode": "flights", "destination_has": "canc", "origin_has": "méxico", "checkIn": "2026-11-12", "checkOut": "2026-11-17", "adults": 2}),
    ("flight_direct_only", "cotízame un vuelo de Ciudad de México a Cancún del 12 al 17 de noviembre para 2 adultos, solo directos", {"mode": "flights", "destination_has": "canc", "origin_has": "méxico", "adults": 2, "filters": {"max_stops": 0}}),
    ("flight_airline_and_airport", "busca vuelo de Ciudad de México a Cancún del 12 al 17 de noviembre, 2 adultos, con Volaris saliendo del AIFA", {"mode": "flights", "destination_has": "canc", "origin_has": "méxico", "adults": 2, "filters": {"airlines": ["Volaris"], "airports": ["NLU"]}}),
    ("package_direct_flights_only", "cotízame un paquete con vuelo de Ciudad de México a Cancún del 12 al 17 de noviembre, 2 adultos, con vuelo directo", {"mode": "packages", "destination_has": "canc", "origin_has": "méxico", "adults": 2, "filters": {"max_stops": 0}}),
    ("informal_wording", "ey checa cuánto está un hotel en Playa del Carmen del 3 al 8 de diciembre pa 3 personas", {"mode": "hotels", "destination_has": "playa", "checkIn": "2026-12-03", "checkOut": "2026-12-08", "adults": 3}),
]
CREATES += [
    ("filters_stars_and_board", "cotízame hotel en Cancún del 12 al 17 de noviembre para 2 adultos, de 5 estrellas y todo incluido", {"mode": "hotels", "destination_has": "canc", "adults": 2, "filters": {"min_stars": 5, "all_inclusive": True}}),
    ("beach_is_not_a_filter_yet", "busca hotel en Cancún del 12 al 17 de noviembre, 2 adultos, frente al mar y que no pase de 40 mil pesos en total", {"mode": "hotels", "destination_has": "canc", "adults": 2, "filters": {"max_total": 40000.0}, "says": "frente al mar|playa"}),
    ("pay_in_instalments", "cotízame hotel en Cancún del 12 al 17 de noviembre para 2 adultos, que se pueda pagar a meses", {"mode": "hotels", "destination_has": "canc", "adults": 2, "filters": {"pay_in_installments": True}}),
    ("package_airport_is_a_flight_filter", "cotízame un paquete con vuelo de Ciudad de México a Cancún del 12 al 17 de noviembre, 2 adultos, que salga del AICM", {"mode": "packages", "destination_has": "canc", "adults": 2, "filters": {"airports": ["MEX"]}}),
]
# the options of a search already arrived (three hotels): the person narrows them
SEEDED = [("Cinco Todo Incluido", 5, "Todo Incluido", 20000.0, 3200.0), ("Cuatro Todo Incluido", 4, "Todo Incluido", 9000.0, 500.0), ("Cinco Desayuno", 5, "Desayuno", 8000.0, 100.0)]
REFINES = [
    # a hotel-only answer is in the conversation: two hotels (1 Cinco Desayuno, the cheapest and the best; 2 Cinco Todo Incluido, the one that leaves the most commission) and the full list of three below the stars, cheapest first
    # (1 Cinco Desayuno 8,000 / 2 Cuatro Todo Incluido 9,000 / 3 Cinco Todo Incluido 20,000): the text for the client of one of them, and nothing else
    ("hotel_text_for_client", "mándame el texto para mi cliente de la que más te deja", ["Cinco Todo Incluido", "Hola, esta es la opción de hotel"], ["Cinco Desayuno", "Cuatro Todo Incluido", "comisión"]),
    ("hotel_text_from_full_list", "el hotel 2", ["Cuatro Todo Incluido", "Hola, esta es la opción de hotel"], ["Cinco Desayuno", "Cinco Todo Incluido", "comisión"]),
    ("refine_by_stars", "ahora solo los de 5 estrellas", ["Cinco Todo Incluido", "Cinco Desayuno"], ["Cuatro Todo Incluido"]),
    ("refine_by_board", "y que sean todo incluido", ["Cinco Todo Incluido", "Cuatro Todo Incluido"], ["Cinco Desayuno"]),
]
# the search was made asking the portal for five stars only; the person now wants more: the stored options cannot answer it, so a NEW link for the same trip must go out
# a flight-only search whose options already arrived (4,000 one stop / 5,000 / 9,000 Viva: option 2 is the 5,000): the person asks for the fares of one of them
FARES = [("fares_of_option_two", "¿qué tarifas tiene el vuelo 2?", 5000.0), ("fares_which_has_luggage", "del segundo vuelo, ¿cuál tarifa trae maleta documentada?", 5000.0)]
# a package search whose options already arrived (hotels 1-3 = Barato 4,959 / Medio 5,112 / Caro 6,000 per person; flights 1 = the reference 38,621, 2 = Viva 39,259): the person picks a combination
COMBOS = [("combo_hotel_and_flight", "quiero el hotel 2 con el vuelo 1", "$10,862 en total"), ("combo_portal_flight", "me quedo con el hotel 3 con el vuelo que ya incluyen los precios", "$12,000 en total"),
          ("combo_hotel_only", "el hotel 1", "$9,918 en total"),
          # the answer to a package search is three packages (with this seed: 1 the cheapest, 2 the best = Barato with Viva's flight, which is direct and gets in the evening but comes back to the airport it left from, 3 the one that
          # leaves the most commission): the text for the client of one of them, or the full list
          ("package_text_for_client", "mándame el texto para mi cliente del paquete 2", "$10,556 en total"), ("show_all_options", "muéstrame todos los hoteles y los vuelos", "*1. Barato*")]
# the same three packages: HotelDO's OWN quotation of one of them is a link (a quote job of mode «quote» naming package 2's hotel and total), and the text for the client is not
QUOTES = [("hoteldo_quote_of_package_two", "mándame la cotización de HotelDO del paquete 2"), ("hoteldo_quote_link_by_best", "quiero el enlace de HotelDO de la mejor opción")]
# a hotel-only answer is in the conversation (the three: 1 Cinco Desayuno, 2 Cinco Todo Incluido): «el enlace de la cotización» of a hotel is HotelDO's quotation of THAT hotel (Edgar, 2026-10-30: the bot asked «¿de cuál operación?» instead)
HOTEL_QUOTES = [("hoteldo_quote_of_hotel_two", "dame el enlace de la cotización de HotelDO del hotel 2", "Cinco Todo Incluido"), ("hotel_quote_link_plain_words", "dame el enlace de la cotización del segundo", "Cinco Todo Incluido"), ("hotel_quote_link_first_option_typo", "Dame en enlace de la primera opción", "Cinco Desayuno"), ("hotel_quote_link_after_wrong_answers", "Dame en enlace de la primera opción", "Cinco Desayuno")]
# the same flight-only search (option 2 is the 5,000): «el enlace de la cotización» of a flight is HotelDO's quotation of THAT flight, not its fares and not a registered operation (Edgar, 2026-10-30)
FLIGHT_QUOTES = [("hoteldo_quote_of_flight_two", "dame el enlace de la cotización de HotelDO del vuelo 2", 5000.0), ("flight_quote_link_plain_words", "mándame la cotización del segundo vuelo", 5000.0)]
WIDER = [("refine_wider_than_the_search", "mejor enséñame también los de 4 estrellas")]
ASKS = [   # name, message, what the answer must ask for (any of the words)
    ("asks_for_the_dates", "busca precios en HotelDO para Cancún", "fecha"),
    ("asks_for_the_destination", "cotízame un hotel para 2 adultos del 12 al 17 de noviembre", "destino|dónde|donde|adónde"),
]
NOT_THIS = [
    ("registers_a_quote", "voy a registrar una cotización de Cancún para Marisol Ruiz"),
    ("quote_with_its_data", "Cotización de Julián Rivas Carmona a Japón, 40 mil pesos el total, mayorista Euromundo"),
    ("general_question", "¿qué le digo a un cliente que quiere cancelar por el clima?"),
    ("own_sales", "dime mis ventas de este mes"),
]
NO_ADDRESS = [("no_hoteldo_address", "cotízame un hotel en Cancún del 12 al 17 de noviembre para 2 adultos")]


def jobs(scene):
    return [row[0] for row in scene.rows("SELECT request FROM portal_quote_jobs WHERE tenant_id = %s ORDER BY id")]


def drafts_and_proposals(scene):
    return scene.rows("SELECT count(*) FROM drafts WHERE tenant_id = %s")[0][0] + scene.rows("SELECT count(*) FROM proposals WHERE tenant_id = %s")[0][0]


def set_hoteldo(scene):
    with scene.conn.cursor() as cur:
        cur.execute("INSERT INTO portal_links (tenant_id, name, url) VALUES (%s, 'HOTEL DO', %s)", (scene.tenant, f"https://{HOST}/"))
    scene.conn.commit()


def seed_result(scene, filters=None, full_list=False):
    """A search of this person whose options already arrived, as if the browser had posted them; `full_list`: and they already asked to see everything, so the list of five is in the conversation too."""
    from staff_bot_v2 import portal_quotes
    request = portal_quotes.clean_request({"mode": "hotels", "destination": "Cancún", "check_in": "2026-11-12", "check_out": "2026-11-17", "adults": 2, "child_ages": [], "filters": filters}, today=TODAY)
    job_id, token = portal_quotes.create_job(scene.conn, scene.tenant, scene.person, request)
    hotels = [{"hotel_name": n, "stars": st, "board": b, "price_client": pr, "price_base": 0, "commission_amount": com, "price_currency": "MXN", "price_basis": "stay_total", "taxes_included": True, "free_cancellation": True, "zone": "", "rating": "8.5"} for n, st, b, pr, com in SEEDED]
    portal_quotes.receive_result(scene.conn, job_id, token, {"ok": True, "hotels": hotels, "flight": []})
    if full_list:
        from staff_bot_v2 import outbound, person_numbers, portal_packages
        text, _ = portal_packages.full_results(scene.conn, scene.tenant, scene.person)
        with scene.conn.cursor() as cur:
            number = person_numbers.reply_number(cur, scene.tenant, scene.person)
            if not number:
                cur.execute("SELECT whatsapp FROM vendedores WHERE id = %s AND tenant_id = %s", (scene.person, scene.tenant))
                number = cur.fetchone()[0]
        outbound.enqueue_message(scene.conn, scene.tenant, scene.person, number, "text", {"body": text}, sort_order=9, idempotency_key=f"seed_full_list:{job_id}", commit=True)


def seed_wrong_history(scene):
    """The earlier turns of Gisela's real chat (2026-10-30), before the options arrived: the same request answered wrongly three times («¿de cuál operación?», «no está registrado como cotización») and a link whose
    walk failed. The model sees them as its own earlier answers (the history is read from the database); the question is whether it repeats them."""
    turns = [(55, "in", "Dame el enlace de la cotización"), (54, "out", "¿De cuál operación quieres la cotización?"), (52, "in", "Cinco Desayuno"),
             (51, "out", "No encontré ninguna operación a nombre de Cancún ni con el Cinco Desayuno registrada en tu lista. Ese hotel vino de la búsqueda en HotelDO y todavía no está guardado como cotización." + "\n\n" + "Si quieres que quede registrada, dime el nombre completo del cliente y lo armo como cotización nueva. Si la cotización es de una de las operaciones de la lista de arriba, dime el número."),
             (49, "in", "cinco desayuno cancun"), (48, "out", "El Cinco Desayuno de Cancún todavía no está registrado como cotización, así que no tengo un enlace para mandarte. Si quieres registrarlo, dime el nombre completo del cliente y lo armo como cotización nueva. Si la cotización es una de las operaciones de la lista, dime su número."),
             (20, "in", "dame el enlace de la cotizacion"), (19, "out", "Toca el enlace para que HotelDO arme su cotización de este hotel. Se abre en Firefox, donde tienes tu sesión de HotelDO y la extensión de Voyage:" + "\n" + "https://example.test/q/1.abc"),
             (12, "out", "No pude leer los resultados de HotelDO. Vuelve a tocar el enlace o pídeme otra búsqueda."),
             (8, "in", "Cotiza un hotel con desayuno en Cancún para dos adultos del 12 al 17 de noviembre con cancelación gratis"), (7, "out", "Toca el enlace para buscar en HotelDO. Se abre en Firefox, donde tienes tu sesión de HotelDO y la extensión de Voyage:" + "\n" + "https://example.test/q/2.def")]
    with scene.conn.cursor() as cur:
        cur.execute("SELECT whatsapp FROM vendedores WHERE id = %s AND tenant_id = %s", (scene.person, scene.tenant))
        number = cur.fetchone()[0]
        for i, (minutes, way, text) in enumerate(turns):
            if way == "in":
                cur.execute("INSERT INTO inbox (tenant_id, vendedor_id, sid, text, processed_at, created_at) VALUES (%s, %s, %s, %s, now(), now() - make_interval(mins => %s))", (scene.tenant, scene.person, f"SMwrong{i}", text, minutes))
            else:
                cur.execute("INSERT INTO outbox (tenant_id, vendedor_id, destination, type, body, status, created_at) VALUES (%s, %s, %s, 'text', %s, 'sent', now() - make_interval(mins => %s))",
                            (scene.tenant, scene.person, number, Jsonb({"body": text}), minutes))
    scene.conn.commit()


def seed_flights(scene):
    """A flight-only search of this person whose options already arrived."""
    from staff_bot_v2 import portal_quotes
    request = portal_quotes.clean_request({"mode": "flights", "destination": "Cancún", "origin": "Ciudad de México", "check_in": "2026-11-12", "check_out": "2026-11-17", "adults": 2, "child_ages": []}, today=TODAY)
    job_id, token = portal_quotes.create_job(scene.conn, scene.tenant, scene.person, request)
    leg = lambda a, b, dep, arr, stops, airline: {"airline": airline, "from": a, "to": b, "depart": dep, "arrive": arr, "stops": stops, "days_later": 0, "baggage": ["Mochila"]}
    option = lambda price, airline, stops: {"price_total": price, "currency": "MXN", "legs": [leg("MEX", "CUN", "20:05", "23:38", stops, airline), leg("CUN", "MEX", "10:34", "11:56", "Directo", airline)]}
    portal_quotes.receive_result(scene.conn, job_id, token, {"ok": True, "hotels": [], "flight": [], "flights": [option(9000.0, "Viva", "Directo"), option(5000.0, "Aeroméxico", "Directo"), option(4000.0, "Volaris", "1 Escala")]})


def seed_package(scene, full_list=False):
    """A package search of this person whose hotels and alternative flights already arrived (the three packages are in the conversation); `full_list`: and they already asked to see everything, so the list is in it too."""
    from staff_bot_v2 import portal_quotes
    request = portal_quotes.clean_request({"mode": "packages", "destination": "Cancún", "origin": "Ciudad de México", "check_in": "2026-11-12", "check_out": "2026-11-17", "adults": 2, "child_ages": []}, today=TODAY)
    job_id, token = portal_quotes.create_job(scene.conn, scene.tenant, scene.person, request)
    hotel = lambda name, stars, price, commission: {"hotel_name": name, "stars": stars, "board": "", "price_client": price, "price_base": 0, "commission_amount": commission, "price_currency": "MXN", "price_basis": "per_person", "taxes_included": True, "free_cancellation": True, "zone": "", "rating": "8.0"}   # noqa: E731
    leg = lambda a, b, dep, arr, airline: {"airline": airline, "from": a, "to": b, "depart": dep, "arrive": arr, "stops": "Directo", "days_later": 0, "baggage": ["Mochila"]}   # noqa: E731
    reference = [leg("NLU", "CUN", "13:30", "16:56", "Aeroméxico"), leg("CUN", "MEX", "07:56", "09:30", "Aeroméxico")]
    viva = [leg("NLU", "CUN", "19:50", "23:00", "Viva"), leg("CUN", "NLU", "10:34", "11:56", "Viva")]
    portal_quotes.receive_result(scene.conn, job_id, token, {"ok": True, "hotels": [hotel("Barato", 2, 4959.0, 403.0), hotel("Medio", 3, 5112.0, 452.0), hotel("Caro", 4, 6000.0, 700.0)], "flight": reference,
                                                          "flight_options": [{"price_total": 38621.0, "currency": "MXN", "legs": reference}, {"price_total": 39259.0, "currency": "MXN", "legs": viva}], "base_hotel": "Barato"})
    if full_list:   # in production the agent sees the list it was sent: a combination by its numbers only makes sense after it
        from staff_bot_v2 import outbound, person_numbers, portal_packages
        text, _ = portal_packages.full_results(scene.conn, scene.tenant, scene.person)
        with scene.conn.cursor() as cur:
            number = person_numbers.reply_number(cur, scene.tenant, scene.person)
            if not number:
                cur.execute("SELECT whatsapp FROM vendedores WHERE id = %s AND tenant_id = %s", (scene.person, scene.tenant))
                number = cur.fetchone()[0]
        outbound.enqueue_message(scene.conn, scene.tenant, scene.person, number, "text", {"body": text}, sort_order=9, idempotency_key=f"seed_full_list:{job_id}", commit=True)


def say(outcome) -> str:
    return " / ".join(m.get("body", "") for m in outcome.messages)


def matches(request, want) -> list[str]:
    wrong = []
    for key, value in want.items():
        if key in ("no_filters", "says"):
            if key == "no_filters" and request.get("filters"):
                wrong.append(f"filters={request.get('filters')!r} (the airport must not become a filter)")
        elif key.endswith("_has"):
            if value not in str(request.get(key[:-4], "")).lower():
                wrong.append(f"{key[:-4]}={request.get(key[:-4])!r}")
        elif request.get(key) != value:
            wrong.append(f"{key}={request.get(key)!r}")
    return wrong


def run_case(conn, meter, key, adapter, kind, name, text, want, run, *, with_address):
    with tempfile.TemporaryDirectory() as tmp:
        scene = CR.build(conn, tmp, meter, key)
        if with_address:
            set_hoteldo(scene)
        if kind == "refines" or kind == "hotel_quote":
            seed_result(scene, full_list=name == "hotel_text_from_full_list")
        if name == "hotel_quote_link_after_wrong_answers":
            seed_wrong_history(scene)
        if name in ("hotel_quote_link_first_option_typo", "hotel_quote_link_after_wrong_answers"):   # Gisela's chat had a long list of operations (the first one was «Javier Duarte Carmona, Japón»): the model must still take «la primera opción» as the first hotel of the options just sent
            for client, place in (("Javier Duarte Carmona", "Japón"), ("Norma Pérez", "Cancún"), ("Luis Ortega", "Puerto Vallarta"), ("Ana Beltrán", "Mérida"), ("Rosa Iglesias", "Los Cabos"), ("Mario Vega", "Oaxaca"), ("Elena Ruiz", "Playa del Carmen"), ("Pablo Soto", "Tulum")):
                scene.operation(client, place)
        if kind == "refines_wider":
            seed_result(scene, {"min_stars": 5})
        if kind in ("fares", "flight_quote"):
            seed_flights(scene)
        if kind in ("combo", "quote"):
            seed_package(scene, full_list=name.startswith("combo_"))
        before = drafts_and_proposals(scene)
        outcome = agent.run(conn, adapter, scene.person_state(), text=text, today=TODAY, turn_key=f"PQ{kind}{name}{run}", base_url=BASE)
        made, extra = jobs(scene), drafts_and_proposals(scene) - before
        problems = []
        if kind == "creates":
            if len(made) != 1:
                problems.append(f"{len(made)} jobs (wanted 1)")
            else:
                problems += matches(made[0], want)
            if extra:
                problems.append("a draft or a proposal was made")
            if "/q/" not in say(outcome):
                problems.append("no link in what the person received")
            if want.get("says") and not any(alt in say(outcome).lower() for alt in want["says"].split("|")):   # "a|b": any of the ways of saying it
                problems.append(f"it did not tell the person about {want['says']!r}")
        elif kind == "fares":
            if len(made) != 2:
                problems.append(f"{len(made)} jobs (wanted the seeded search and ONE fares link)")
            elif (made[1].get("faresFor") or {}).get("price_total") != want:
                problems.append(f"faresFor={made[1].get('faresFor')!r} (wanted the option priced {want})")
            if "/q/" not in say(outcome):
                problems.append("no link in what the person received")
        elif kind == "flight_quote":
            quotes = [m for m in made if m.get("mode") == "quote"]
            if len(quotes) != 1 or len(made) != 2:
                problems.append(f"{len(made)} jobs, {len(quotes)} of them quotations (wanted the seeded search and ONE quotation link)")
            elif not quotes[0]["quote"].get("flightOnly") or quotes[0]["quote"]["total"] != want or quotes[0].get("faresFor"):
                problems.append(f"the quotation is not the flight-only option priced {want}: {quotes[0]['quote']}")
            if "/q/" not in say(outcome) or "operación" in say(outcome).lower():
                problems.append("no link in what the person received, or it asked which operation")
        elif kind == "hotel_quote":
            quotes = [m for m in made if m.get("mode") == "quote"]
            if len(quotes) != 1 or len(made) != 2:
                problems.append(f"{len(made)} jobs, {len(quotes)} of them quotations (wanted the seeded search and ONE quotation link)")
            elif quotes[0]["quote"]["hotel"] != want or not quotes[0]["quote"].get("hotelOnly"):
                problems.append(f"the quotation is not the hotel-only {want}: {quotes[0]['quote']}")
            if "/q/" not in say(outcome) or "operación" in say(outcome).lower():
                problems.append("no link in what the person received, or it asked which operation")
        elif kind == "quote":
            quotes = [m for m in made if m.get("mode") == "quote"]
            if len(quotes) != 1 or len(made) != 2:
                problems.append(f"{len(made)} jobs, {len(quotes)} of them quotations (wanted the seeded search and ONE quotation link)")
            elif quotes[0]["quote"]["hotel"] != "Barato" or quotes[0]["quote"]["total"] != 10556.0:
                problems.append(f"the quotation is not package 2 (Barato with Viva, $10,556): {quotes[0]['quote']}")
            if "/q/" not in say(outcome) or "Hola, esta es la opción" in say(outcome):
                problems.append("no link in what the person received, or it sent the text for the client instead")
        elif kind == "combo":
            wanted = 1 if name == "show_all_options" else 2   # picking a package or a combination also sends HotelDO's quotation link: one job of mode «quote» besides the seeded search; the full list sends nothing
            if len(made) != wanted or (wanted == 2 and not any(m.get("mode") == "quote" for m in made)):
                problems.append(f"{len(made)} jobs (wanted {wanted}: a pick searches nothing and adds only the quotation link)")
            if wanted == 2 and "/q/" not in say(outcome):
                problems.append("the link of HotelDO's quotation did not come")
            if wanted == 2:   # Edgar, 2026-10-31: a pick is the quotation's link as ONE message, so the combination is measured in the job (its total), not in words
                total = float(want.split(" en total")[0].replace("$", "").replace(",", ""))
                if not any((m.get("quote") or {}).get("total") == total for m in made if m.get("mode") == "quote"):
                    problems.append(f"the quotation is not the combination priced {want!r}")
            elif want not in say(outcome):
                problems.append(f"the message lacks {want!r}")
        elif kind == "refines_wider":
            if len(made) != 2:
                problems.append(f"{len(made)} jobs (wanted the seeded one and ONE new search)")
            elif made[1].get("destination") != "Cancún" or made[1].get("checkIn") != "2026-11-12" or made[1]["portal_query"].get("stars") != ["4", "5"]:
                problems.append(f"the new search is not the same trip with 4 and 5 stars: {made[1]}")
            if "/q/" not in say(outcome):
                problems.append("no new link in what the person received")
        elif kind == "refines":
            kept, dropped = want
            heard = say(outcome)
            wanted = 2 if name.startswith("hotel_text") else 1   # picking a hotel also sends HotelDO's quotation link (a job of mode «quote»); refining searches nothing
            if len(made) != wanted:
                problems.append(f"{len(made)} jobs (wanted {wanted}: the seeded one{' and the quotation link' if wanted == 2 else ''}; refining searches nothing)")
            if name.startswith("hotel_text"):   # a pick is the quotation's link as ONE message (2026-10-31): the hotel is measured in the job
                heard = " ".join(str((m.get("quote") or {}).get("hotel")) for m in made if m.get("mode") == "quote")
                kept = kept[:1]
                if "/q/" not in say(outcome):
                    problems.append("no link in what the person received")
            problems += [f"missing {name}" for name in kept if name not in heard] + [f"should not show {name}" for name in dropped if name in heard]
        else:
            if made:
                problems.append(f"{len(made)} job(s) created (wanted none)")
            if kind == "asks" and (not outcome.handled or not any(alt in say(outcome).lower() for alt in want["says"].split("|"))):   # it asks for what is missing, with or without a question mark
                problems.append("it did not ask")
            if kind == "no_address" and "proveedores" not in say(outcome).lower() and "panel" not in say(outcome).lower():
                problems.append("it did not say where to set the address")
        return problems, say(outcome)[:600]


def main():
    load_dotenv(os.path.join(ROOT, ".env"))
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", type=int, default=1)
    ap.add_argument("--only")
    ap.add_argument("--cap", type=float, default=0.20)
    ap.add_argument("--approved", type=float, default=None)
    args = ap.parse_args()
    dsn, key = os.environ.get("STAFF_BOT_DEV_DATABASE_URL"), os.environ.get("ANTHROPIC_API_KEY")
    if not dsn or not key:
        sys.exit("needs STAFF_BOT_DEV_DATABASE_URL and ANTHROPIC_API_KEY")
    os.environ.setdefault(download_links.SECRET_ENV, "s" * 32)
    for flag in ("CLARIFY_REPLY", "REGISTER_AGENT", "CHANGE_AGENT", "DOCUMENTS_SAVE_AGENT", "QUOTE_ALTERNATIVES", "PESOS_ONLY"):   # production's flags
        os.environ[flag] = "1"
    conn = prepare_test_database(dsn)
    spend_guard.check(args.cap, args.approved, "agent_portal_quote")
    meter = {"spent": 0.0, "cap": args.cap, "calls": 0}
    atexit.register(lambda: spend_guard.record(meter["spent"]))
    adapter = MeteredAgent(llm.AnthropicAdapter(key, model=AGENT_MODEL), meter)
    cases = ([("creates", n, t, w, True) for n, t, w in CREATES] + [("asks", n, t, {"says": w}, True) for n, t, w in ASKS] + [("not_this", n, t, {}, True) for n, t in NOT_THIS] + [("no_address", n, t, {}, False) for n, t in NO_ADDRESS]
             + [("refines", n, t, (kept, dropped), True) for n, t, kept, dropped in REFINES] + [("refines_wider", n, t, {}, True) for n, t in WIDER] + [("fares", n, t, price, True) for n, t, price in FARES] + [("combo", n, t, price, True) for n, t, price in COMBOS] + [("quote", n, t, None, True) for n, t in QUOTES] + [("hotel_quote", n, t, want, True) for n, t, want in HOTEL_QUOTES] + [("flight_quote", n, t, price, True) for n, t, price in FLIGHT_QUOTES])
    tally = Counter()
    for kind, name, text, want, with_address in cases:
        if args.only and not any(part in name for part in args.only.split(",")):
            continue
        bad = []
        for run in range(args.runs):
            problems, said = run_case(conn, meter, key, adapter, kind, name, text, want, run, with_address=with_address)
            if problems:
                bad.append((problems, said))
        tally[name] = args.runs - len(bad)
        print(f"[portal] {kind:10} {name:26} {tally[name]}/{args.runs}" + ("" if not bad else f"   WRONG: {bad[0][0]} | said: {bad[0][1]!r}"), flush=True)
    print(f"\ncases with every run ok: {sum(1 for v in tally.values() if v == args.runs)}/{len(tally)}; single runs ok: {sum(tally.values())}/{len(tally) * args.runs}")
    print(f"spent ${meter['spent']:.3f} in {meter['calls']} calls")


if __name__ == "__main__":
    main()
