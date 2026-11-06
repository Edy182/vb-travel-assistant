# -*- coding: utf-8 -*-
"""The filters of a portal search (document 55): which the person can ask for, how code applies them to the cards the browser read, how the message says them, re-filtering the latest result without searching, and the two agent
tools that carry them. Against a real Postgres where the database matters."""
import base64
import itertools
import json
import os
import re
from datetime import date, datetime, timedelta, timezone

import pytest
from psycopg.types.json import Jsonb

from staff_bot_v2 import download_links, portal_format, portal_packages, portal_prefetch, portal_quotes
from staff_bot_v2.portal_quotes import PortalQuoteError
from staff_bot_v2.tests._factories import make_salesperson, make_tenant
from staff_bot_v2.tests.test_turn import scene  # noqa: F401

DSN = os.environ.get("STAFF_BOT_DEV_DATABASE_URL")
TODAY = date(2026, 10, 28)
BASE = "https://bot.example.test"
HOST = "ag00098279-hoteldo.e-agencias.com"
_numbers = itertools.count(1)
ASK = {"mode": "hotels", "destination": "Cancún", "origin": None, "check_in": "2026-11-12", "check_out": "2026-11-17", "adults": 2, "child_ages": []}


def payload_of(conn, text):
    """The long link's payload that the short link in `text` opens (the server builds it from the job)."""
    code = re.search(r"/q/(\S+)", text).group(1)
    found, reason = portal_quotes.open_payload(conn, code, BASE)
    assert reason is None, reason
    return json.loads(base64.urlsafe_b64decode((lambda e: e + "=" * (-len(e) % 4))(found[1])))


@pytest.fixture(scope="module")
def conn():
    if not DSN:
        pytest.skip("STAFF_BOT_DEV_DATABASE_URL not configured")
    from staff_bot_v2.dev import prepare_test_database
    return prepare_test_database(DSN)


@pytest.fixture(autouse=True)
def link_secret(monkeypatch):
    monkeypatch.setenv(download_links.SECRET_ENV, "s" * 32)


@pytest.fixture()
def who(conn):
    tenant = make_tenant(conn)
    return tenant, make_salesperson(conn, tenant, whatsapp=f"521551234{next(_numbers):04d}"), None


def card(name, stars=4, board="Todo Incluido", price=10000.0, zone="", rating=8.0, cancel=True, basis="stay_total"):
    return {"hotel_name": name, "stars": stars, "board": board, "price_client": price, "price_base": 0, "commission_amount": 0, "price_currency": "MXN", "price_basis": basis,
            "taxes_included": True, "free_cancellation": cancel, "sponsored": False, "zone": zone, "rating": str(rating)}


def result_of(*cards):
    return portal_quotes.clean_result({"ok": True, "hotels": list(cards), "flight": []})


def request_for(**change):
    return portal_quotes.clean_request({**ASK, **change}, today=TODAY)


def outbox(conn, tenant, person):
    with conn.cursor() as cur:
        cur.execute("SELECT body FROM outbox WHERE tenant_id = %s AND vendedor_id = %s ORDER BY id", (tenant, person))
        return [row[0]["body"] for row in cur.fetchall()]


def set_link(conn, tenant, name, url):
    with conn.cursor() as cur:
        cur.execute("INSERT INTO portal_links (tenant_id, name, url) VALUES (%s, %s, %s)", (tenant, name, url))
    conn.commit()


# --- the filters themselves ---

def test_filters_are_rebuilt_only_the_known_ones_and_only_those_that_narrow():
    assert portal_quotes.clean_filters({"min_stars": 5, "all_inclusive": True, "beachfront": True, "free_cancellation": None, "max_total": 40000, "airport": "AICM"}) == {"min_stars": 5, "all_inclusive": True, "max_total": 40000.0}
    assert portal_quotes.clean_filters(None) == {} and portal_quotes.clean_filters({}) == {}


@pytest.mark.parametrize("bad", [{"min_stars": 0}, {"min_stars": 6}, {"min_stars": "5"}, {"min_stars": True}, {"max_total": -1}, {"max_total": "mucho"}, {"min_rating": 11}, "5 estrellas", ["x"]])
def test_a_filter_that_is_not_sound_is_refused(bad):
    with pytest.raises(PortalQuoteError):
        portal_quotes.clean_filters(bad)


def test_the_filters_are_said_in_the_persons_words():
    said = portal_quotes.describe_filters({"min_stars": 5, "all_inclusive": True, "max_total": 40000.0, "min_rating": 8.5, "free_cancellation": True})
    assert said == "5 estrellas, todo incluido, hasta $40,000 en total, calificación de 8.5 o más, cancelación gratis"
    assert portal_quotes.describe_filters({"min_stars": 4}) == "4 estrellas o más"


def test_being_on_the_beach_is_not_a_filter_until_the_browser_reads_the_portals_own_data():
    """The card's text misses most beachfront hotels (the portal marks them with a code in its data, not on the card), so a keyword rule would promise wrongly: the key is not accepted and nothing is filtered by it."""
    assert "beachfront" not in portal_quotes.FILTER_KEYS and portal_quotes.clean_filters({"beachfront": True}) == {}
    hotels = result_of(card("Secrets Playa Blanca", zone="Cancún, Costa Mujeres. A 16.47 km del centro"))["hotels"]
    assert "zone" not in hotels[0]


def test_a_meal_plan_is_asked_of_the_portal_and_checked_on_the_card():
    """The portal's «Alimentación» filter has five options; a hotel with no meal plan shows nothing on its card."""
    assert portal_quotes.clean_filters({"meal_plan": "breakfast"}) == {"meal_plan": "breakfast"}
    for bad in ({"meal_plan": "buffet"}, {"meal_plan": "breakfast", "all_inclusive": True}):
        with pytest.raises(PortalQuoteError):
            portal_quotes.clean_filters(bad)
    for plan, code in (("breakfast", "B"), ("half_board", "M"), ("room_only", "H")):
        assert portal_quotes.portal_query({"meal_plan": plan})["meal_plans"] == [code] and portal_quotes.portal_query({"meal_plan": plan}, "packages")["meal_plans"] == [code]
    assert "meal_plans" not in portal_quotes.portal_query({"meal_plan": "full_board"}) and portal_quotes.portal_query({"all_inclusive": True})["meal_plans"] == ["A"]
    hotels = result_of(card("Desayuno", board="Desayuno"), card("Todo", board="Todo Incluido"), card("Nada", board=""), card("Media", board="Media Pension"), card("Completa", board="Pension Completa"))["hotels"]
    names = lambda plan: [h["hotel_name"] for h in portal_quotes.apply_filters(hotels, {"meal_plan": plan}, adults=2, minors=0)[0]]   # noqa: E731
    assert names("breakfast") == ["Desayuno"] and names("room_only") == ["Nada"] and names("half_board") == ["Media"] and names("full_board") == ["Completa"]
    assert portal_quotes.describe_filters({"meal_plan": "room_only"}) == "sin alimentos (solo hospedaje)" and portal_quotes.describe_filters({"meal_plan": "breakfast"}) == "solo desayuno"


def test_every_filter_must_hold_and_all_inclusive_does_not_include_the_optional_upgrade():
    hotels = result_of(card("Cinco AI", stars=5), card("Cuatro AI", stars=4), card("Cinco opcional", stars=5, board="Todo Incluido (opcional)"), card("Cinco desayuno", stars=5, board="Desayuno"))["hotels"]
    kept, _ = portal_quotes.apply_filters(hotels, {"min_stars": 5, "all_inclusive": True}, adults=2, minors=0)
    assert [h["hotel_name"] for h in kept] == ["Cinco AI"]


def test_the_budget_is_for_the_whole_party_and_a_package_price_is_per_person_of_everybody_who_travels():
    stay = result_of(card("Hotel", price=30000.0))["hotels"]
    package = result_of(card("Paquete", price=17000.0, basis="per_person"))["hotels"]
    assert portal_quotes.apply_filters(stay, {"max_total": 30000}, adults=2, minors=0)[0]
    assert not portal_quotes.apply_filters(stay, {"max_total": 29999}, adults=2, minors=0)[0]
    assert portal_quotes.apply_filters(package, {"max_total": 34000}, adults=2, minors=0)[0]         # 17,000 x 2 adults
    assert not portal_quotes.apply_filters(package, {"max_total": 33999}, adults=2, minors=0)[0]
    assert portal_quotes.apply_filters(package, {"max_total": 51000}, adults=2, minors=1)[0]          # 17,000 x 3 travellers: with a minor the portal's price per person is the party's average (checked 2026-10-29)
    assert not portal_quotes.apply_filters(package, {"max_total": 50999}, adults=2, minors=1)[0]


def test_rating_and_free_cancellation():
    hotels = result_of(card("Alta", rating=9.0), card("Baja", rating=7.0), card("Sin dato", rating="n/a"), card("No cancela", rating=9.5, cancel=False))["hotels"]
    assert [h["hotel_name"] for h in portal_quotes.apply_filters(hotels, {"min_rating": 8}, adults=2, minors=0)[0]] == ["Alta", "No cancela"]
    assert [h["hotel_name"] for h in portal_quotes.apply_filters(hotels, {"free_cancellation": True}, adults=2, minors=0)[0]] == ["Alta", "Baja", "Sin dato"]


def test_the_cards_rating_is_kept_and_an_absurd_one_is_dropped():
    clean = result_of(card("A", rating=8.6), card("B", rating=99))["hotels"]
    assert clean[0]["rating"] == 8.6 and clean[1]["rating"] is None


# --- the message ---

def test_the_message_says_the_filters_and_how_many_options_meet_them():
    request = request_for(filters={"min_stars": 5, "all_inclusive": True})
    text = portal_quotes.render_result(request, result_of(card("Cinco AI", stars=5, price=20000.0), card("Cuatro AI", stars=4, price=9000.0), card("Cinco desayuno", stars=5, board="Desayuno", price=8000.0)))
    assert "Filtros: 5 estrellas, todo incluido. De 3 opciones, 1 cumplen." in text and "Cinco AI" in text and "Cuatro AI" not in text and "Cinco desayuno" not in text
    none = portal_quotes.render_result(request_for(filters={"min_stars": 5, "min_rating": 9}), result_of(card("Sin nota", stars=5, rating=7.0)))
    assert "De 1 opciones, 0 cumplen." in none and "Ninguna cumple esos filtros. Dime si quito alguno" in none and "Sin nota" not in none


def test_filters_stay_out_of_the_link_and_are_applied_when_the_result_arrives(conn, who):
    tenant, person, _ = who
    request = request_for(filters={"min_stars": 5})
    job_id, token = portal_quotes.create_job(conn, tenant, person, request)
    encoded = portal_quotes.build_link(HOST, job_id, token, request, BASE).split("#v=")[1]
    assert "filters" not in json.loads(base64.urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4)))
    portal_quotes.receive_result(conn, job_id, token, {"ok": True, "hotels": [card("Cinco", stars=5), card("Tres", stars=3)], "flight": []})
    text = outbox(conn, tenant, person)[0]
    assert "Filtros: 5 estrellas" in text and "Cinco" in text and "Tres" not in text


# --- filtering the latest result again ---

def test_the_latest_result_can_be_filtered_again_without_searching(conn, who):
    tenant, person, _ = who
    assert portal_quotes.refine_latest(conn, tenant, person, {"min_stars": 5}) == (None, None)                  # nothing received yet
    job_id, token = portal_quotes.create_job(conn, tenant, person, request_for())
    portal_quotes.receive_result(conn, job_id, token, {"ok": True, "hotels": [card("Cinco", stars=5, price=9000.0), card("Tres", stars=3, price=5000.0)], "flight": []})
    text, _ = portal_quotes.refine_latest(conn, tenant, person, {"min_stars": 5})
    assert "Cinco" in text and "Tres" not in text.replace("Tres estrellas", "") and "De 2 opciones, 1 cumplen" in text
    both, _ = portal_quotes.refine_latest(conn, tenant, person, {})                                             # the filters REPLACE the earlier ones: none shows everything
    assert "*1. Tres*" in both and "Filtros" not in both                                                           # no commission anywhere and one hotel is both the cheapest and the best: only it is shown
    assert portal_quotes.refine_latest(conn, tenant, person, {}, now=datetime.now(timezone.utc) + timedelta(hours=7)) == (None, None)   # too old: the prices have moved


def test_refining_never_uses_another_persons_search(conn, who):
    tenant, person, _ = who
    other = make_salesperson(conn, tenant)
    job_id, token = portal_quotes.create_job(conn, tenant, other, request_for())
    portal_quotes.receive_result(conn, job_id, token, {"ok": True, "hotels": [card("Ajeno")], "flight": []})
    assert portal_quotes.refine_latest(conn, tenant, person, {}) == (None, None)


# --- the filters in the portal's address ---

def test_the_filters_become_the_portals_own_parameters_and_the_rest_stays_in_code():
    assert portal_quotes.portal_query({"min_stars": 5, "all_inclusive": True, "min_rating": 9}) == {"stars": ["5"], "meal_plans": ["A"], "rate_score": ["9"], "sorting": ["total_price_ascending"]}
    assert portal_quotes.portal_query({"min_stars": 4})["stars"] == ["4", "5"]                                  # several values repeat the parameter: &stars=4&stars=5
    assert portal_quotes.portal_query({"min_stars": 2})["stars"] == ["2", "3", "4", "5"]
    assert portal_quotes.portal_query({"min_rating": 8.5})["rate_score"] == ["8"]                               # the portal's bound is «8 o más»; the exact 8.5 is applied by code
    assert "rate_score" not in portal_quotes.portal_query({"min_rating": 5})                                    # below the portal's lowest option
    assert portal_quotes.portal_query({"min_stars": 1, "max_total": 30000, "free_cancellation": True}) == {"total_price_range": ["0-30000"], "roompack_tags": ["free_cancellation"], "sorting": ["total_price_ascending"]}   # hotel-only: the budget and the cancellation go to the portal
    assert portal_quotes.portal_query({"max_total": 30000, "free_cancellation": True}, "packages") == {"roompack_tags": ["free_cancellation"], "sorting": ["total_price_ascending"]}   # packages: free cancellation checked on the live portal; the budget stays in code
    assert portal_quotes.portal_query(None) == {"sorting": ["total_price_ascending"]}


def test_the_link_carries_the_portals_query_and_not_the_filters(conn, who):
    tenant, person, _ = who
    request = request_for(filters={"min_stars": 5, "all_inclusive": True, "max_total": 40000})
    job_id, token = portal_quotes.create_job(conn, tenant, person, request)
    encoded = portal_quotes.build_link(HOST, job_id, token, request, BASE).split("#v=")[1]
    payload = json.loads(base64.urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4)))
    assert payload["query"] == {"total_price_range": ["0-40000"], "stars": ["5"], "meal_plans": ["A"], "sorting": ["total_price_ascending"]} and "filters" not in payload and "portal_query" not in payload


def test_a_narrower_refinement_uses_the_stored_result_and_a_wider_one_needs_a_new_search(conn, who):
    tenant, person, _ = who
    job_id, token = portal_quotes.create_job(conn, tenant, person, request_for(filters={"min_stars": 4}))   # the portal was asked for 4 and 5 stars
    portal_quotes.receive_result(conn, job_id, token, {"ok": True, "hotels": [card("Cinco", stars=5), card("Cuatro", stars=4)], "flight": []})
    narrower, again = portal_quotes.refine_latest(conn, tenant, person, {"min_stars": 5})
    assert again is None and "Cinco" in narrower and "Cuatro" not in narrower
    wider, previous = portal_quotes.refine_latest(conn, tenant, person, {"min_stars": 3})                  # 3 stars were never asked of the portal
    assert wider is None and previous["destination"] == "Cancún" and previous["checkIn"] == "2026-11-12"
    nothing, previous = portal_quotes.refine_latest(conn, tenant, person, {})                                # no stars filter at all is wider too
    assert nothing is None and previous is not None


def test_when_the_portal_already_applied_the_filters_the_message_does_not_count_options(conn, who):
    tenant, person, _ = who
    request = request_for(filters={"min_stars": 5})
    text = portal_quotes.render_result(request, result_of(card("Cinco uno", stars=5), card("Cinco dos", stars=5, price=12000.0)))
    assert "Filtros: 5 estrellas." in text and "cumplen" not in text and "Cinco uno" in text and "Cinco dos" in text


# --- the agent's tools ---

def tools_for(conn, who):
    from staff_bot_v2 import permissions
    from staff_bot_v2.agent_tools import AgentTools
    tenant, person, _ = who
    with conn.cursor() as cur:
        granted = permissions.load(cur, tenant, person)
    conn.commit()
    user = {"tenant_id": tenant, "salesperson_id": person, "name": "x", "role": "salesperson", "timezone": "America/Mexico_City", "permissions": granted}
    return AgentTools(conn, user, today=TODAY, turn_key="PQ", base_url=BASE)


def test_the_request_tool_keeps_the_filters_and_says_what_it_cannot_filter(conn, who, monkeypatch):
    monkeypatch.setenv("STEEL_API_KEY", "x")   # no saved session: the one link there is saves it, and the search waits inside that job (`pending`)
    tenant, _, _ = who
    set_link(conn, tenant, "HOTEL DO", f"https://{HOST}/")
    tools = tools_for(conn, who)
    out = tools.request_portal_quote("hotels", "Cancún", "2026-11-12", "2026-11-17", 2, filters={"min_stars": 5, "all_inclusive": True, "airport": "AICM", "beachfront": True})
    assert out["sent_to_the_person"]
    with conn.cursor() as cur:
        cur.execute("SELECT request FROM portal_quote_jobs WHERE tenant_id = %s", (tenant,))
        saved = cur.fetchone()[0]
        assert saved["mode"] == "session" and saved["pending"]["filters"] == {"min_stars": 5, "all_inclusive": True}
    said = " ".join(m["body"] for m in tools.verbatim)
    assert "/q/" in said and "Filtros que aplicaré: 5 estrellas, todo incluido." in said and "No puedo filtrar por el aeropuerto de salida ni estar frente al mar: revísalo en el portal." in said


def test_the_refine_tool_filters_the_latest_result_and_refuses_what_is_not_sound(conn, who):
    tenant, person, _ = who
    tools = tools_for(conn, who)
    assert "error" in tools.refine_portal_quote({"min_stars": 5})                                       # no search with results yet
    job_id, token = portal_quotes.create_job(conn, tenant, person, request_for())
    portal_quotes.receive_result(conn, job_id, token, {"ok": True, "hotels": [card("Cinco", stars=5), card("Tres", stars=3)], "flight": []})
    out = tools.refine_portal_quote({"min_stars": 5, "airline": "Volaris"})
    assert out["sent_to_the_person"]
    said = " ".join(m["body"] for m in tools.verbatim)
    assert "Cinco" in said and "Tres" not in said and "No puedo filtrar por la aerolínea: revísalo en el portal." in said
    assert "error" in tools_for(conn, who).refine_portal_quote({"min_stars": 9})


def test_a_refinement_wider_than_the_search_sends_a_new_link_for_the_same_trip(conn, who, monkeypatch):
    monkeypatch.setenv("STEEL_API_KEY", "x")
    tenant, person, _ = who
    set_link(conn, tenant, "HOTEL DO", f"https://{HOST}/")
    job_id, token = portal_quotes.create_job(conn, tenant, person, request_for(filters={"min_stars": 5}))
    portal_quotes.receive_result(conn, job_id, token, {"ok": True, "hotels": [card("Cinco", stars=5)], "flight": []})
    tools = tools_for(conn, who)
    out = tools.refine_portal_quote({"min_stars": 4})                                              # 4 stars were never asked of the portal
    assert out["sent_to_the_person"]
    said = [m["body"] for m in tools.verbatim]
    assert "búsqueda nueva" in said[0] and "/q/" in said[1]
    with conn.cursor() as cur:
        cur.execute("SELECT request FROM portal_quote_jobs WHERE tenant_id = %s ORDER BY id", (tenant,))
        jobs = [row[0] for row in cur.fetchall()]
    assert len(jobs) == 2 and jobs[1]["mode"] == "session"                                          # no saved session: the search waits inside the job that saves it
    assert jobs[1]["pending"]["destination"] == "Cancún" and jobs[1]["pending"]["checkIn"] == "2026-11-12" and jobs[1]["pending"]["portal_query"]["stars"] == ["4", "5"]



def test_a_second_call_in_the_same_message_sends_no_second_link(conn, who, monkeypatch):
    monkeypatch.setenv("STEEL_API_KEY", "x")
    tenant, _, _ = who
    set_link(conn, tenant, "HOTEL DO", f"https://{HOST}/")
    tools = tools_for(conn, who)
    assert tools.request_portal_quote("hotels", "Cancún", "2026-11-12", "2026-11-17", 2)["sent_to_the_person"]
    again = tools.request_portal_quote("hotels", "Cancún", "2026-11-12", "2026-11-17", 2, filters={"min_stars": 5})
    assert "error" in again and "already sent" in again["error"]
    with conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM portal_quote_jobs WHERE tenant_id = %s", (tenant,))
        assert cur.fetchone()[0] == 1
    assert len(tools.verbatim) == 1


def test_what_the_bot_cannot_filter_is_said_in_fixed_words_whatever_the_model_called_it():
    from staff_bot_v2.agent_tools import cannot_filter_by
    assert cannot_filter_by(["airport"]) == "No puedo filtrar por el aeropuerto de salida: revísalo en el portal."
    assert cannot_filter_by(["airline", "stops"]) == "No puedo filtrar por la aerolínea ni las escalas: revísalo en el portal."
    assert cannot_filter_by(["airport", "airline", "stops"]) == "No puedo filtrar por el aeropuerto de salida, la aerolínea ni las escalas: revísalo en el portal."
    assert cannot_filter_by(["near_the_metro"]) == "No puedo filtrar por near the metro: revísalo en el portal."   # an unknown key is still said, as it came


def test_what_the_model_lists_as_not_filterable_and_any_stray_key_are_both_said():
    from staff_bot_v2.agent_tools import unfilterable
    assert unfilterable({"min_stars": 5, "not_filterable": ["aeropuerto de salida", "frente al mar"]}) == ["aeropuerto de salida", "frente al mar"]
    assert unfilterable({"min_stars": 5, "airline": "Volaris", "not_filterable": ["escalas"]}) == ["escalas", "airline"]
    assert unfilterable({"min_stars": 5}) == [] and unfilterable(None) == [] and unfilterable({"not_filterable": "no es lista"}) == []
    assert len(unfilterable({"not_filterable": ["a", "b", "c", "d", "e", "f", "g"]})) == 5      # bounded


def test_a_budget_at_or_under_the_stored_one_is_narrower_and_a_higher_or_missing_one_is_wider():
    stored = {"total_price_range": ["0-40000"], "sorting": ["total_price_ascending"]}
    assert portal_quotes.query_covers(stored, {"total_price_range": ["0-40000"]}) and portal_quotes.query_covers(stored, {"total_price_range": ["0-30000"]})
    assert not portal_quotes.query_covers(stored, {"total_price_range": ["0-50000"]}) and not portal_quotes.query_covers(stored, {})
    assert portal_quotes.query_covers({"roompack_tags": ["free_cancellation"]}, {"roompack_tags": ["free_cancellation"]}) and not portal_quotes.query_covers({"roompack_tags": ["free_cancellation"]}, {})


def test_a_hotel_request_carries_the_budget_and_the_cancellation_to_the_portal_but_a_package_does_not():
    filters = {"max_total": 40000, "free_cancellation": True}
    hotel = request_for(filters=filters)
    assert hotel["portal_query"]["total_price_range"] == ["0-40000"] and hotel["portal_query"]["roompack_tags"] == ["free_cancellation"]
    package = request_for(mode="packages", origin="Ciudad de Mexico", filters=filters)
    assert "total_price_range" not in package["portal_query"] and package["portal_query"]["roompack_tags"] == ["free_cancellation"]


def test_paying_in_instalments_is_a_hotel_only_parameter_that_changes_the_prices():
    assert portal_quotes.clean_filters({"pay_in_installments": True}) == {"pay_in_installments": True} and portal_quotes.clean_filters({"pay_in_installments": False}) == {}
    assert portal_quotes.portal_query({"pay_in_installments": True})["payment_type"] == ["prepaid_installments"]
    assert "payment_type" not in portal_quotes.portal_query({"pay_in_installments": True}, "packages")           # never tried on the package pages
    assert "pagando a meses" in portal_quotes.describe_filters({"pay_in_installments": True})
    stored = {"stars": ["5"], "sorting": ["total_price_ascending"]}
    assert not portal_quotes.query_covers(stored, {"stars": ["5"], "payment_type": ["prepaid_installments"]})   # a stored cash-price result cannot answer «a meses»: the prices differ
    assert not portal_quotes.query_covers({**stored, "payment_type": ["prepaid_installments"]}, {"stars": ["5"]})   # and the other way round
    assert portal_quotes.query_covers({**stored, "payment_type": ["prepaid_installments"]}, {"stars": ["5"], "payment_type": ["prepaid_installments"]})
    assert "pay_in_installments" in portal_quotes.FILTER_KEYS and request_for(filters={"pay_in_installments": True})["portal_query"]["payment_type"] == ["prepaid_installments"]


def test_refining_with_instalments_needs_a_new_search_in_a_hotel_and_is_only_said_in_a_package(conn, who):
    tenant, person, _ = who
    job_id, token = portal_quotes.create_job(conn, tenant, person, request_for())
    portal_quotes.receive_result(conn, job_id, token, {"ok": True, "hotels": [card("Cinco", stars=5)], "flight": []})
    text, previous = portal_quotes.refine_latest(conn, tenant, person, {"pay_in_installments": True})
    assert text is None and previous["mode"] == "hotels"                                                        # the stored prices are the cash ones: a new search
    package_id, package_token = portal_quotes.create_job(conn, tenant, person, request_for(mode="packages", origin="Ciudad de Mexico"))
    portal_quotes.receive_result(conn, package_id, package_token, {"ok": True, "hotels": [card("Cinco", stars=5)], "flight": []})
    text, previous = portal_quotes.refine_latest(conn, tenant, person, {"pay_in_installments": True})
    assert previous is None and portal_quotes.NO_INSTALLMENTS_IN_PACKAGES in text and "pagando a meses" not in text   # never applied there, so never claimed


# --- a flight-only search ---

def flight_option(price=6687.0, airline="Aeroméxico", stops="Directo"):
    leg = lambda a, b, dep, arr, st: {"airline": airline, "from": a, "to": b, "depart": dep, "arrive": arr, "stops": st, "days_later": 0, "baggage": ["Mochila"]}
    return {"price_total": price, "currency": "MXN", "legs": [leg("MEX", "CUN", "20:05", "23:38", stops), leg("CUN", "MEX", "10:34", "11:56", "Directo")]}


def test_a_flight_search_needs_the_departure_city_and_carries_no_hotel_filters():
    request = request_for(mode="flights", origin="Ciudad de Mexico", filters={"min_stars": 5, "pay_in_installments": True})
    assert request["mode"] == "flights" and request["origin"] == "Ciudad de Mexico" and "filters" not in request and request["portal_query"] == {}
    with pytest.raises(portal_quotes.PortalQuoteError):
        request_for(mode="flights", origin="")


def test_a_flight_result_is_rebuilt_and_written_cheapest_first_with_the_price_of_the_whole_party(conn, who):
    tenant, person, _ = who
    clean = portal_quotes.clean_result({"ok": True, "hotels": [], "flights": [flight_option(9000.0, "Viva"), flight_option()]}, "flights")
    assert clean["hotels"] == [] and len(clean["flights"]) == 2
    for bad in ({"ok": True, "flights": []}, {"ok": True, "flights": [{"price_total": 0, "currency": "MXN", "legs": []}]}, {"ok": True, "flights": [{**flight_option(), "currency": "EUR"}]}):
        with pytest.raises(portal_quotes.PortalQuoteError):
            portal_quotes.clean_result(bad, "flights")
    job_id, token = portal_quotes.create_job(conn, tenant, person, request_for(mode="flights", origin="Ciudad de Mexico"))
    portal_quotes.receive_result(conn, job_id, token, {"ok": True, "hotels": [], "flight": [], "flights": [flight_option(9000.0, "Viva"), flight_option()]})
    text = outbox(conn, tenant, person)[0]
    assert "opciones de vuelo de Ciudad de Mexico a Cancún" in text and text.index("Aeroméxico") < text.index("Viva")
    assert "*1. La más barata y la más cómoda y la mejor opción*" in text and "*2. Otra opción*\n\n💰 *$9,000 MXN* en total\n\n✈️ *Viva*, vuelo directo" in text                 # one flight wins all three labels: the next cheapest completes the message
    assert "💰 *$6,687 MXN* en total\n\n✈️ *Aeroméxico*, vuelo directo\n> Ida jue 12: de 8:05 pm a 11:38 pm\n> Vuelta mar 17:" in text and "🎒 Solo mochila" in text
    assert "→" not in text and "·" not in text and "Los boletos de avión no son reembolsables." in text                  # phrases, not arrows or dots


FLIGHT_ASK = {"max_stops": 0, "airlines": ["Aeroméxico"], "airports": ["mex"], "baggage": "checked"}


def test_the_flight_filters_are_rebuilt_and_become_the_checkboxes_the_extension_ticks():
    clean = portal_quotes.clean_filters(FLIGHT_ASK)
    assert clean == {"max_stops": 0, "airlines": ["Aeroméxico"], "airports": ["MEX"], "baggage": "checked"}
    assert portal_quotes.portal_query(clean, "flights") == {"stops": ["NONE"], "airlines": ["Aeroméxico"], "outboundAirports": ["MEX"], "baggage": ["checked"]}
    assert portal_quotes.portal_query({"max_stops": 1}, "flights") == {"stops": ["NONE", "ONE"]}
    for bad in ({"max_stops": 2}, {"max_stops": True}, {"airports": ["AICM"]}, {"airlines": ["<b>x</b>"]}, {"airlines": ["a1", "b1", "c1", "d1", "e1"]}, {"baggage": "big"}):
        with pytest.raises(portal_quotes.PortalQuoteError):
            portal_quotes.clean_filters(bad)
    flight = request_for(mode="flights", origin="Ciudad de Mexico", filters={**FLIGHT_ASK, "min_stars": 5})
    assert flight["filters"] == clean and flight["portal_query"]["stops"] == ["NONE"]              # the hotel filter is dropped from a flight search
    hotel = request_for(filters={**FLIGHT_ASK, "min_stars": 5})
    assert hotel["filters"] == {"min_stars": 5} and "stops" not in hotel["portal_query"]            # and the flight ones from a hotel search


def test_the_code_checks_again_the_stops_the_airline_and_the_airport_of_what_arrived():
    direct, one_stop, viva = flight_option(5000.0), flight_option(4000.0, stops="1 Escala"), flight_option(3000.0, "Viva Aerobus")
    options = [direct, one_stop, viva]
    assert portal_quotes.apply_flight_filters(options, {"max_stops": 0}) == [direct, viva]
    assert portal_quotes.apply_flight_filters(options, {"max_stops": 1}) == options
    assert portal_quotes.apply_flight_filters(options, {"airlines": ["viva"]}) == [viva]                  # by name, without caring for case or accents
    assert portal_quotes.apply_flight_filters(options, {"airlines": ["Aeroméxico"], "max_stops": 0}) == [direct]
    assert portal_quotes.apply_flight_filters(options, {"airports": ["MEX"]}) == options and portal_quotes.apply_flight_filters(options, {"airports": ["NLU"]}) == []
    assert portal_quotes.apply_flight_filters(options, {"baggage": "checked"}) == []                      # these legs say they have only the backpack: they fail a luggage filter (a leg that does not say passes: next test)


def test_the_message_of_a_filtered_flight_search_says_the_filters_and_the_counts(conn, who):
    tenant, person, _ = who
    job_id, token = portal_quotes.create_job(conn, tenant, person, request_for(mode="flights", origin="Ciudad de Mexico", filters={"max_stops": 0}))
    portal_quotes.receive_result(conn, job_id, token, {"ok": True, "hotels": [], "flight": [], "flights": [flight_option(5000.0), flight_option(4000.0, "Viva", "1 Escala")]})
    text = outbox(conn, tenant, person)[0]
    assert "Filtros: directo. De 2 opciones, 1 cumplen." in text and "Aeroméxico" in text and "Viva" not in text


def test_refining_a_flight_result_narrows_in_code_and_asks_the_portal_for_what_it_cannot_check(conn, who):
    tenant, person, _ = who
    job_id, token = portal_quotes.create_job(conn, tenant, person, request_for(mode="flights", origin="Ciudad de Mexico", filters={"max_stops": 1}))
    portal_quotes.receive_result(conn, job_id, token, {"ok": True, "hotels": [], "flight": [], "flights": [flight_option(5000.0), flight_option(4000.0, "Viva", "1 Escala")]})
    text, previous = portal_quotes.refine_latest(conn, tenant, person, {"max_stops": 0})                  # narrower than the search: code
    assert previous is None and "Filtros: directo." in text and "Viva" not in text
    text, previous = portal_quotes.refine_latest(conn, tenant, person, {"max_stops": 1, "airlines": ["Viva"]})
    assert previous is None and "Viva" in text and "Aeroméxico" not in text
    assert portal_quotes.refine_latest(conn, tenant, person, {})[0] is None                              # wider (the search asked the portal for at most one stop): a new search
    assert portal_quotes.refine_latest(conn, tenant, person, {"max_stops": 1, "baggage": "checked"})[1]["mode"] == "flights"   # code cannot check luggage: the portal must
    text, _ = portal_quotes.refine_latest(conn, tenant, person, {"max_stops": 1, "min_stars": 5})
    assert portal_quotes.FILTERS_NOT_FOR_FLIGHTS in text                                                 # a hotel filter over a flight: said, not applied


def test_a_full_first_page_cannot_answer_a_narrower_filter_but_a_small_result_can(conn, who):
    """The extension reads the cards the portal renders on load (about 20, the cheapest): 5-star hotels are not among them, so «solo 5 estrellas» over that list would say there are none. A new search asks the portal."""
    tenant, person, _ = who
    job_id, token = portal_quotes.create_job(conn, tenant, person, package_request())
    full_page = [card(f"Hotel {i}", stars=3, price=1000.0 + i, basis="per_person") for i in range(portal_quotes.HOTEL_PAGE - 1)] + [card("Cinco", stars=5, price=9000.0, basis="per_person")]
    portal_quotes.receive_result(conn, job_id, token, {"ok": True, "hotels": full_page, "flight": []})
    text, previous = portal_quotes.refine_latest(conn, tenant, person, {"min_stars": 5})
    assert text is None and previous["mode"] == "packages"                                              # a new search, with the stars asked of the portal
    assert portal_quotes.refine_latest(conn, tenant, person, {})[0] is not None                           # the very same constraints are answered from it
    small_id, small_token = portal_quotes.create_job(conn, tenant, person, package_request())
    portal_quotes.receive_result(conn, small_id, small_token, {"ok": True, "hotels": [card("Tres", stars=3, basis="per_person"), card("Cinco", stars=5, price=9000.0, basis="per_person")], "flight": []})
    text, previous = portal_quotes.refine_latest(conn, tenant, person, {"min_stars": 5})
    assert previous is None and "Cinco" in text and "Tres" not in text                                    # fewer cards than a page: that is all the portal has, code answers


def test_flight_filters_over_a_hotel_result_are_said_not_applied(conn, who):
    tenant, person, _ = who
    job_id, token = portal_quotes.create_job(conn, tenant, person, request_for())
    portal_quotes.receive_result(conn, job_id, token, {"ok": True, "hotels": [card("Cinco", stars=5)], "flight": []})
    text, previous = portal_quotes.refine_latest(conn, tenant, person, {"max_stops": 0})
    assert previous is None and "Cinco" in text and portal_quotes.FLIGHT_FILTERS_NOT_HERE in text


# --- the alternative flights of a package ---

def package_request(**change):
    return request_for(mode="packages", origin="Ciudad de Mexico", **change)


def test_a_package_carries_its_flight_filters_apart_from_the_hotel_ones():
    request = package_request(filters={"min_stars": 5, **FLIGHT_ASK})
    assert request["filters"]["min_stars"] == 5 and request["filters"]["max_stops"] == 0
    assert request["flight_query"] == {"stops": ["NONE"], "airlines": ["Aeroméxico"], "outboundAirports": ["MEX"], "baggage": ["checked"]}
    assert request["portal_query"] == {"stars": ["5"], "sorting": ["total_price_ascending"]}          # the hotel part of the address has none of the flight ones
    payload = json.loads(base64.urlsafe_b64decode((lambda e: e + "=" * (-len(e) % 4))(portal_quotes.build_link(HOST, 1, "t" * 24, request, BASE).split("#v=")[1])))
    assert payload["flightQuery"] == request["flight_query"] and "flight_query" not in payload and payload["query"]["stars"] == ["5"]
    assert "flight_query" not in package_request(filters={"min_stars": 5})


def test_the_flight_options_of_a_package_are_rebuilt_with_the_hotel_they_were_priced_with():
    raw = {"ok": True, "hotels": [card("Cinco", stars=5)], "flight": [], "flight_options": [flight_option(36693.0), flight_option(38167.0, "Viva")], "base_hotel": "Riu Ventura"}
    clean = portal_quotes.clean_result(raw)
    assert [o["price_total"] for o in clean["flight_options"]] == [36693.0, 38167.0] and clean["base_hotel"] == "Riu Ventura"
    assert "flight_options" not in portal_quotes.clean_result({"ok": True, "hotels": [card("Cinco")], "flight": []})      # a result without them is as it was
    with pytest.raises(portal_quotes.PortalQuoteError):
        portal_quotes.clean_result({**raw, "flight_options": [{"price_total": 0, "currency": "MXN", "legs": []}]})


def test_the_message_of_a_package_tells_the_other_flights_as_a_difference_against_the_one_the_prices_include(conn, who):
    tenant, person, _ = who
    job_id, token = portal_quotes.create_job(conn, tenant, person, package_request(filters={"max_stops": 0}))
    reference = [reference_leg(), reference_leg("CUN", "MEX", "08:30", "10:04")]
    viva = [reference_leg(airline="Viva", depart="19:50", arrive="23:00"), reference_leg("CUN", "MEX", "10:34", "11:56", "Viva")]
    one_stop = [{**reference_leg(airline="Volaris", depart="06:00", arrive="12:30"), "stops": "1 Escala"}, reference_leg("CUN", "MEX", "09:00", "11:00", "Volaris")]
    portal_quotes.receive_result(conn, job_id, token, {"ok": True, "hotels": [card("Cinco", stars=5)], "flight": reference,
                                                       "flight_options": [option_of(36693.0, *reference), option_of(37000.0, *one_stop), option_of(38167.0, *viva)], "base_hotel": "Riu Ventura"})
    text = outbox(conn, tenant, person)[0]
    assert "Cinco" in text and "Filtros: ." not in text                                                          # the flight filter is not a hotel filter
    assert "✈️ *Vuelo incluido en esos precios*\nAeroméxico, vuelo directo" in text
    assert "✈️ *Otros vuelos*\nFiltros: directo.\nSi el cliente prefiere otro, súmale esto al total de cualquier hotel:" in text
    assert "*Vuelo 1: Viva, vuelo directo*\n+$1,474" in text and "$37,000" not in text and "Volaris" not in text and "Vuelo 2" not in text   # 38,167 - 36,693; the one-stop flight is out
    cheaper = option_of(36000.0, *viva)
    assert "−$693 (más barato)" in portal_quotes.render_result(package_request(), portal_quotes.clean_result({"ok": True, "hotels": [card("Cinco")], "flight": reference, "flight_options": [option_of(36693.0, *reference), cheaper]}))


def test_a_package_without_alternatives_or_with_none_that_meet_the_filters_says_so(conn, who):
    tenant, person, _ = who
    job_id, token = portal_quotes.create_job(conn, tenant, person, package_request())
    portal_quotes.receive_result(conn, job_id, token, {"ok": True, "hotels": [card("Cinco")], "flight": []})
    assert "Otros vuelos" not in outbox(conn, tenant, person)[0]
    job_id, token = portal_quotes.create_job(conn, tenant, person, package_request(filters={"airports": ["NLU"]}))
    portal_quotes.receive_result(conn, job_id, token, {"ok": True, "hotels": [card("Cinco")], "flight": flight_option()["legs"], "flight_options": [flight_option()], "base_hotel": "Riu"})
    assert "Ninguna opción de vuelo cumple esos filtros." in outbox(conn, tenant, person)[-1]
    job_id, token = portal_quotes.create_job(conn, tenant, person, package_request())
    portal_quotes.receive_result(conn, job_id, token, {"ok": True, "hotels": [card("Cinco")], "flight": [], "flight_options": [flight_option()], "base_hotel": "Riu"})
    assert "No pude medir cuánto cambia el precio con cada vuelo" in outbox(conn, tenant, person)[-1]       # without the reference flight among the options there is nothing to measure against


def test_refining_a_package_by_flight_filters_uses_the_stored_alternatives_when_it_can(conn, who):
    tenant, person, _ = who
    job_id, token = portal_quotes.create_job(conn, tenant, person, package_request(filters={"max_stops": 1}))
    options = [flight_option(36693.0), flight_option(37000.0, "Viva", "1 Escala")]
    portal_quotes.receive_result(conn, job_id, token, {"ok": True, "hotels": [card("Cinco")], "flight": [], "flight_options": options, "base_hotel": "Riu"})
    text, previous = portal_quotes.refine_latest(conn, tenant, person, {"max_stops": 0})                          # narrower: in code
    assert previous is None and "Cinco" in text and "Filtros: directo." in text and "Paquete $37,000" not in text
    assert portal_quotes.refine_latest(conn, tenant, person, {})[1]["mode"] == "packages"                         # wider than the picker was asked for: a new search
    assert portal_quotes.refine_latest(conn, tenant, person, {"max_stops": 1, "baggage": "checked"})[1]["mode"] == "packages"


def test_asking_flight_filters_of_a_package_whose_picker_could_not_be_read_needs_a_new_search(conn, who):
    tenant, person, _ = who
    job_id, token = portal_quotes.create_job(conn, tenant, person, package_request())
    portal_quotes.receive_result(conn, job_id, token, {"ok": True, "hotels": [card("Cinco")], "flight": []})
    assert portal_quotes.refine_latest(conn, tenant, person, {"max_stops": 0})[1]["mode"] == "packages"


# --- the fares of one flight ---

def fares_payload(extra_light=0.0):
    return {"base_total": 6687.0, "currency": "MXN", "items": [
        {"name": "Light", "cabin": "Económica", "extra": extra_light, "baggage": ["Mochila"], "selected": True},
        {"name": "Basic", "cabin": "Económica", "extra": 725.0, "baggage": ["Mochila", "Equipaje de mano"], "selected": False},
        {"name": "Am Plus Basic", "cabin": "Premium Economy", "extra": 1068.0, "baggage": [], "selected": False},
    ]}


def received_flight_search(conn, who, filters=None):
    tenant, person, _ = who
    job_id, token = portal_quotes.create_job(conn, tenant, person, request_for(mode="flights", origin="Ciudad de Mexico", filters=filters or {}))
    portal_quotes.receive_result(conn, job_id, token, {"ok": True, "hotels": [], "flight": [], "flights": [flight_option(9000.0, "Viva"), flight_option(5000.0), flight_option(4000.0, stops="1 Escala")]})
    return job_id


def test_the_fares_request_names_the_option_by_the_number_it_had_in_the_message(conn, who):
    tenant, person, _ = who
    assert portal_quotes.fares_request(conn, tenant, person, 1) == (None, "no_search")
    received_flight_search(conn, who, {"max_stops": 1})
    request, problem = portal_quotes.fares_request(conn, tenant, person, 2)                       # cheapest first: 4,000 (one stop), 5,000, 9,000
    assert problem is None and request["faresFor"]["price_total"] == 5000.0 and request["faresFor"]["legs"][0]["airline"] == "Aeroméxico"
    assert "filters" not in request and request["portal_query"] == {"stops": ["NONE", "ONE"]} and request["mode"] == "flights"   # same trip, the filters ticked again
    assert portal_quotes.fares_request(conn, tenant, person, 4) == (None, "bad_option") and portal_quotes.fares_request(conn, tenant, person, 0) == (None, "bad_option")
    narrowed = received_flight_search(conn, who, {"max_stops": 0})                                   # the numbers follow the message: with the filter, the one-stop option is gone
    request, _ = portal_quotes.fares_request(conn, tenant, person, 1)
    assert request["faresFor"]["price_total"] == 5000.0 and narrowed


def test_the_fares_of_a_flight_are_rebuilt_and_written_with_the_total_of_each_fare(conn, who):
    tenant, person, _ = who
    received_flight_search(conn, who)
    request, _ = portal_quotes.fares_request(conn, tenant, person, 2)
    job_id, token = portal_quotes.create_job(conn, tenant, person, request)
    portal_quotes.receive_result(conn, job_id, token, {"ok": True, "hotels": [], "flight": [], "fares": fares_payload()})
    text = outbox(conn, tenant, person)[-1]
    assert "*Tarifas del vuelo de Aeroméxico*\n12 al 17 de noviembre de 2026 (2 adultos)\nIda jue 12: de 8:05 pm a 11:38 pm" in text
    assert "*1. Light, Económica*" in text and "💰 $6,687 MXN en total (la tarifa del precio de la lista)" in text
    assert "💰 $8,137 MXN en total (+$725 MXN por persona)" in text                                     # 6,687 + 725 x 2 adults: the dialog's own total on the live portal
    assert "💰 $8,823 MXN en total (+$1,068 MXN por persona)" in text and "🧳 Mochila y equipaje de mano" in text and text.count("🎒 Solo mochila") == 2   # the fare that lists nothing includes only what fits under the seat
    with pytest.raises(portal_quotes.PortalQuoteError):
        portal_quotes.clean_result({"ok": True, "fares": {"base_total": 0, "currency": "MXN", "items": []}}, "flights")


def test_a_fares_job_is_never_the_latest_search_and_a_missing_flight_says_so(conn, who):
    tenant, person, _ = who
    received_flight_search(conn, who)
    request, _ = portal_quotes.fares_request(conn, tenant, person, 1)
    job_id, token = portal_quotes.create_job(conn, tenant, person, request)
    portal_quotes.receive_result(conn, job_id, token, {"ok": False, "reason": "fare_option_not_found"})
    assert "No encontré ese vuelo en el portal" in outbox(conn, tenant, person)[-1]
    fares_id, fares_token = portal_quotes.create_job(conn, tenant, person, request)
    portal_quotes.receive_result(conn, fares_id, fares_token, {"ok": True, "hotels": [], "flight": [], "fares": fares_payload()})
    assert portal_quotes.fares_request(conn, tenant, person, 2)[0]["faresFor"]["price_total"] == 5000.0   # the search, not the fares job, is what the numbers refer to
    text, previous = portal_quotes.refine_latest(conn, tenant, person, {"max_stops": 0})
    assert previous is None and "Filtros: directo." in text                                           # and what refining filters


def test_with_minors_the_fares_say_the_extra_per_person_and_not_a_total(conn, who):
    tenant, person, _ = who
    job_id, token = portal_quotes.create_job(conn, tenant, person, {**request_for(mode="flights", origin="Ciudad de Mexico", child_ages=[6]), "faresFor": {"price_total": 5000.0, "currency": "MXN", "legs": [{"airline": "Aeroméxico", "from": "MEX", "to": "CUN", "depart": "20:05", "arrive": "23:38"}]}})
    portal_quotes.receive_result(conn, job_id, token, {"ok": True, "hotels": [], "flight": [], "fares": fares_payload()})
    text = outbox(conn, tenant, person)[-1]
    assert "+$725 MXN por persona sobre el precio del vuelo" in text and "Total $8,137" not in text and "El total con menores se confirma al reservar" in text


def test_the_fares_tool_sends_a_link_by_code_and_refuses_what_it_cannot_find(conn, who):
    tenant, _, _ = who
    set_link(conn, tenant, "HOTEL DO", f"https://{HOST}/")
    tools = tools_for(conn, who)
    assert "error" in tools.request_flight_fares(1)                                                  # nothing received yet
    received_flight_search(conn, who)
    assert "error" in tools.request_flight_fares(9)                                                  # not one of the options
    out = tools.request_flight_fares(2)
    assert out["sent_to_the_person"]
    said = " ".join(m["body"] for m in tools.verbatim)
    assert "/q/" in said and "tarifas de ese vuelo" in said
    payload = payload_of(conn, said)
    assert payload["mode"] == "flights" and payload["faresFor"]["price_total"] == 5000.0 and "filters" not in payload
    assert "error" in tools.request_flight_fares(1)                                                  # one link per message


def test_the_link_message_also_says_the_flight_filters_it_will_apply(conn, who, monkeypatch):
    monkeypatch.setenv("STEEL_API_KEY", "x")
    tenant, _, _ = who
    set_link(conn, tenant, "HOTEL DO", f"https://{HOST}/")
    tools = tools_for(conn, who)
    out = tools.request_portal_quote("packages", "Cancún", "2026-11-12", "2026-11-17", 2, origin="Ciudad de México", filters={"min_stars": 4, "max_stops": 0, "airlines": ["Aeroméxico"], "airports": ["MEX"]})
    assert out["sent_to_the_person"]
    said = " ".join(m["body"] for m in tools.verbatim)
    assert "Filtros que aplicaré: 4 estrellas o más, vuelo: directo, aerolínea: Aeroméxico, saliendo de MEX." in said


def test_the_airports_are_asked_before_a_flight_search_from_a_city_with_two_and_only_the_named_ones_are_searched(conn, who, monkeypatch):
    monkeypatch.setenv("STEEL_API_KEY", "x")
    tenant, person, _ = who
    set_link(conn, tenant, "HOTEL DO", f"https://{HOST}/")
    tools = tools_for(conn, who)
    asked = tools.request_portal_quote("packages", "Cancún", "2026-11-12", "2026-11-17", 2, origin="Ciudad de México")
    assert "error" in asked and "AICM (MEX)" in asked["error"] and "AIFA (NLU)" in asked["error"] and "ONE short question" in asked["error"]
    assert tools.verbatim == []                                                                                   # nothing was sent and nothing was written
    with conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM portal_quote_jobs WHERE tenant_id = %s", (tenant,))
        assert cur.fetchone()[0] == 0
    flights = tools_for(conn, who).request_portal_quote("flights", "Cancún", "2026-11-12", "2026-11-17", 2, origin="CDMX")
    assert "error" in flights and "AICM (MEX)" in flights["error"]                                                # a flight-only search too, and the city's aliases
    named = tools_for(conn, who).request_portal_quote("packages", "Cancún", "2026-11-12", "2026-11-17", 2, origin="Ciudad de México", filters={"airports": ["NLU"]})
    assert named["sent_to_the_person"]                                                                            # they said AIFA: it searches
    one_airport = tools_for(conn, who).request_portal_quote("packages", "Cancún", "2026-11-12", "2026-11-17", 2, origin="Guadalajara")
    assert one_airport.get("sent_to_the_person")                                                                  # a city with one airport: nothing to ask
    hotels = tools_for(conn, who).request_portal_quote("hotels", "Cancún", "2026-11-12", "2026-11-17", 2)
    assert hotels.get("sent_to_the_person")                                                                       # no flight, no airports


def test_a_refinement_that_searches_again_keeps_the_airports_the_person_chose(conn, who, monkeypatch):
    monkeypatch.setenv("STEEL_API_KEY", "x")
    tenant, person, _ = who
    set_link(conn, tenant, "HOTEL DO", f"https://{HOST}/")
    job_id, token = portal_quotes.create_job(conn, tenant, person, package_request(filters={"min_stars": 5, "airports": ["MEX"]}))
    portal_quotes.receive_result(conn, job_id, token, package_payload())
    tools = tools_for(conn, who)
    out = tools.refine_portal_quote({"min_stars": 4})                                                            # 4 stars were never asked of the portal: the same trip is searched again
    assert out.get("sent_to_the_person") and "error" not in out
    with conn.cursor() as cur:
        cur.execute("SELECT request FROM portal_quote_jobs WHERE tenant_id = %s AND request->>'mode' = 'session' ORDER BY id DESC LIMIT 1", (tenant,))
        waiting = cur.fetchone()[0]["pending"]
    assert waiting["filters"]["airports"] == ["MEX"] and waiting["filters"]["min_stars"] == 4                    # without the carry-over the bot would have asked for the airport again


# --- the combination of a hotel and a flight of a package ---

def reference_leg(frm="NLU", to="CUN", depart="13:30", arrive="16:56", airline="Aeroméxico"):
    return {"airline": airline, "from": frm, "to": to, "depart": depart, "arrive": arrive, "stops": "Directo", "days_later": 0, "baggage": ["Mochila"]}


def option_of(total, *legs):
    return {"price_total": total, "currency": "MXN", "legs": list(legs) or [reference_leg(), reference_leg("CUN", "MEX", "08:30", "10:04")]}


def package_payload(with_reference=True):
    hotels = [{**card("Barato", stars=2, price=4959.0, basis="per_person", cancel=False, board=""), "commission_amount": 403.0}, {**card("Medio", stars=3, price=5112.0, basis="per_person"), "commission_amount": 452.0},
              {**card("Caro", stars=4, price=6000.0, basis="per_person"), "commission_amount": 700.0}]
    reference = [reference_leg(), reference_leg("CUN", "MEX", "08:30", "10:04")]
    cheaper = option_of(38621.0)                                                                  # the selected one: the package total with the hotel the portal had selected
    viva = option_of(39259.0, reference_leg(airline="Viva", depart="19:50", arrive="23:00"), reference_leg("CUN", "NLU", "10:34", "11:56", "Viva"))
    return {"ok": True, "hotels": hotels, "flight": reference if with_reference else [], "flight_options": [cheaper, viva], "base_hotel": "Barato"}


def received_package(conn, who, *, child_ages=None, filters=None, with_reference=True):
    tenant, person, _ = who
    job_id, token = portal_quotes.create_job(conn, tenant, person, package_request(child_ages=child_ages or [], filters=filters or {}))
    portal_quotes.receive_result(conn, job_id, token, package_payload(with_reference))
    return job_id


def test_a_package_search_is_answered_with_three_finished_packages_in_one_message(conn, who):
    tenant, person, _ = who
    received_package(conn, who)
    messages = outbox(conn, tenant, person)
    assert len(messages) == 1 and messages[0].startswith("*Paquetes para Cancún*\n12 al 17 de noviembre de 2026 · 5 noches · 2 adultos")
    text = messages[0]
    # Barato + the reference flight: 9,918. Medio + Viva: 5,112 x 2 + 638 = 10,862 and the lowest once the discomforts are priced (the reference flight comes back to another airport, arrives late and the cheapest hotel has no free
    # cancellation). Caro leaves the most commission (700 x 2) with the better of its two flights.
    assert "*1. Barato*\n_La más barata_\n\n💰 *$9,918* en total\n🏨 2★ · Calificación 8.0\n\n✈️ *Aeroméxico* · vuelo directo\n> Ida jue 12 · 1:30 pm → 4:56 pm\n> Vuelta mar 17 · 8:30 am → 10:04 am" in text
    assert "Ojo: sale de AIFA, Ciudad de México y regresa a Ciudad de México" in text
    assert "*2. Medio*\n_La mejor opción_\n\n💰 *$10,862* en total\n🏨 3★ · todo incluido · Calificación 8.0 · Cancelación gratis" in text and "✈️ *Viva* · vuelo directo" in text
    assert "_La que más te deja_\n\n💰 *$12,638* en total" in text and "🧾 Comisión *$1,400*" in text and "🧾 Comisión *$806*" in text
    assert text.rstrip().endswith("Precios vigentes hoy; se confirman al reservar.")   # (the agent's message uses dots and arrows since 2026-11-03: Edgar asked for it to be read in seconds; the one forwarded to the client keeps phrases)


def test_a_package_that_wins_several_labels_is_shown_once_and_filters_apply_to_both_hotels_and_flights():
    request = package_request()
    one = portal_quotes.clean_result({"ok": True, "hotels": [{**card("Unico", basis="per_person"), "commission_amount": 500.0}], "flight": [reference_leg(), reference_leg("CUN", "NLU", "14:00", "15:20")]})
    picks = portal_packages.curate(request, one)
    assert len(picks) == 1 and picks[0]["labels"] == ["cheapest", "best", "commission"]
    assert "*1. Unico*\n_La más barata · La mejor opción · La que más te deja_" in portal_quotes.render_messages(request, one)[0]
    narrowed = portal_packages.curate(package_request(filters={"min_stars": 3, "max_stops": 0}), portal_quotes.clean_result(package_payload()))
    assert {p["hotel"]["hotel_name"] for p in narrowed} == {"Medio", "Caro"}                          # Barato (2 stars) is out; both flights are direct
    relaxed = portal_packages.curate(package_request(filters={"airlines": ["Iberia"]}), portal_quotes.clean_result(package_payload()))
    assert relaxed and all(p["relaxed"] for p in relaxed)                                        # no flight meets it: the three packages anyway, with the flights that exist, and the message says so
    text = portal_quotes.render_messages(package_request(filters={"airlines": ["Iberia"]}), portal_quotes.clean_result(package_payload()))
    assert len(text) == 1 and "⚠️ Ningún vuelo del portal cumple lo que pediste (aerolínea: Iberia): estos paquetes usan los vuelos que sí hay." in text[0] and "_La más barata" in text[0]


def test_a_package_priced_in_dollars_or_not_per_person_is_not_curated():
    request = package_request()
    stay = portal_quotes.clean_result({"ok": True, "hotels": [card("Estancia")], "flight": []})
    assert portal_packages.curate(request, stay) is None and portal_packages.curate(request_for(), stay) is None


def test_the_text_for_the_client_has_no_commission_and_carries_what_the_contract_obliges(conn, who):
    tenant, person, _ = who
    assert portal_packages.package_for_client(conn, tenant, person, 1) == (None, "no_search")
    received_package(conn, who)
    text, problem = portal_packages.package_for_client(conn, tenant, person, 2)
    assert problem is None and text.startswith("Hola, esta es la opción de paquete de vuelo y hotel para Cancún\n12 al 17 de noviembre de 2026 (5 noches, 2 adultos)\n\n🏨 Medio, 3 estrellas, todo incluido")
    assert "💰 $10,862 en total para 2 adultos" in text and "comisión" not in text.lower() and "Te deja" not in text
    assert "Precio vigente hoy; se confirma al reservar. La parte aérea no es reembolsable ni transferible, y las tarifas pueden cambiar sin previo aviso." in text and "sin cancelación gratis" not in text
    assert "Esta tarifa de hotel no tiene cancelación gratis." in portal_packages.package_for_client(conn, tenant, person, 1)[0]      # Barato has none
    assert portal_packages.package_for_client(conn, tenant, person, 4) == (None, "bad_package") and portal_packages.package_for_client(conn, tenant, person, 0) == (None, "bad_package")


def test_the_full_list_is_one_message_with_numbers_and_commissions(conn, who):
    tenant, person, _ = who
    assert portal_packages.full_results(conn, tenant, person) == (None, "no_search")
    received_package(conn, who)
    text, _ = portal_packages.full_results(conn, tenant, person)
    assert "*1. Barato*" in text and "💰 $9,918 en total, 2 personas" in text and "🧾 Comisión $806" in text and "Tu comisión" not in text
    assert "✈️ *Vuelo incluido en esos precios*\nAeroméxico, vuelo directo" in text and "*Vuelo 1: Viva, vuelo directo*\n+$638\nIda jue 12: de 7:50 pm a 11:00 pm" in text and "Vuelo 2" not in text
    assert 'Dime "el hotel 2 con el vuelo 1" y te doy el total ya sumado.' in text and "Paquete $" not in text


# --- the combination of a hotel and a flight of the full list ---

def test_a_combination_is_the_hotels_price_plus_the_difference_of_the_chosen_flight(conn, who):
    tenant, person, _ = who
    received_package(conn, who)
    (text,), problem = portal_packages.package_combo(conn, tenant, person, hotel=2, flight=1)
    # Medio: 5,112 x 2 adults = 10,224; Viva's package total is 638 more than the reference flight's (39,259 - 38,621): 10,862
    assert problem is None and "💰 $10,862 en total para 2 adultos" in text and "🏨 Medio" in text and "✈️ Viva, vuelo directo" in text and "comisión" not in text.lower() and text.startswith("Hola, esta es la opción")


def test_without_a_flight_number_the_reference_flight_is_used_and_the_numbers_follow_the_list(conn, who):
    tenant, person, _ = who
    received_package(conn, who)
    (text,), _ = portal_packages.package_combo(conn, tenant, person, hotel=1)
    assert "💰 $9,918 en total" in text and "Aeroméxico" in text
    assert portal_packages.package_combo(conn, tenant, person, hotel=4) == (None, "bad_hotel") and portal_packages.package_combo(conn, tenant, person, hotel=1, flight=2) == (None, "bad_flight")   # «Otros vuelos» has one: Viva
    assert "$10,556 en total" in portal_packages.package_combo(conn, tenant, person, hotel=1, flight=1)[0][0]      # Barato 9,918 + Viva's 638; the flight the prices include is not numbered


def test_with_a_minor_the_party_total_is_the_price_per_person_times_everybody(conn, who):
    tenant, person, _ = who
    assert portal_packages.package_combo(conn, tenant, person, hotel=1) == (None, "no_search")
    received_package(conn, who, child_ages=[6])
    (text,), _ = portal_packages.package_combo(conn, tenant, person, hotel=2, flight=1)           # 5,112 x 3 travellers + 638, as measured on the live portal (20 of 20 hotels)
    assert "💰 $15,974 en total para 2 adultos y 1 menor" in text


def test_when_the_reference_flight_is_not_among_the_options_a_flight_difference_cannot_be_measured(conn, who):
    tenant, person, _ = who
    received_package(conn, who, with_reference=False)
    assert portal_packages.package_combo(conn, tenant, person, hotel=1, flight=1) == (None, "no_reference")


def test_the_three_package_tools_send_one_message_each_by_code_and_explain_what_they_cannot_do(conn, who):
    tools = tools_for(conn, who)
    tools.base_url = BASE
    assert "error" in tools.package_text_for_client(1) and "error" in tools.show_all_options() and "error" in tools.choose_package_combo(1)      # nothing received yet
    received_package(conn, who)
    assert "error" in tools.package_text_for_client(9) and "error" in tools.choose_package_combo(9)
    said = lambda since: " ".join(m["body"] for m in tools.verbatim[since:])   # noqa: E731  (a long text may travel as several messages)
    assert tools.package_text_for_client(2)["sent_to_the_person"] and "🏨 Medio" in said(0) and "Tu comisión" not in said(0)
    seen = len(tools.verbatim)
    tools.base_url = BASE
    assert tools.show_all_options()["sent_to_the_person"] and f"{BASE}/opciones/" in said(seen) and "Barato" not in said(seen)   # a link to the page, not the list as a text (Edgar, 2026-11-03)
    tools = tools_for(conn, who)   # a pick closes the turn's link: the next pick is another turn
    seen = len(tools.verbatim)
    assert tools.choose_package_combo(2, 1)["sent_to_the_person"] and "$10,862 en total" in said(seen) and len(tools.verbatim) == seen + 1


def test_flights_are_written_as_phrases_with_am_pm_and_only_say_an_airport_when_it_is_news():
    assert portal_format.clock("20:05") == "8:05 pm" and portal_format.clock("00:32") == "12:32 am" and portal_format.clock("12:00") == "12:00 pm" and portal_format.day_label("2026-12-12") == "sáb 12"
    two_way = [reference_leg("MEX", "CUN"), reference_leg("CUN", "MEX", "07:56", "09:30")]
    assert portal_format.flight_lines(two_way, "2026-12-12", "2026-12-17", origin="MEX") == ["Ida sáb 12: de 1:30 pm a 4:56 pm", "Vuelta jue 17: de 7:56 am a 9:30 am", "🎒 Solo mochila"]
    assert portal_format.airport_notes(two_way, "NLU") == ["Sale de Ciudad de México"]                                  # not the airport most options use
    assert portal_format.airport_notes([reference_leg("NLU", "CUN"), reference_leg("CUN", "TLC")]) == ["Ojo: sale de AIFA, Ciudad de México y regresa a Toluca"]
    assert portal_format.stops_summary([{"stops": "Directo"}, {"stops": "1 Escala"}]) == "ida directa, vuelta con 1 escala" and portal_format.stops_summary([{"stops": "2 Escalas"}] * 2) == "2 escalas"
    assert portal_format.baggage_line(["Mochila", "Equipaje de mano"]) == "🧳 Mochila y equipaje de mano" and portal_format.baggage_line(["Mochila", "Equipaje de mano", "Equipaje documentado"]) == "🧳 Mochila, equipaje de mano y maleta documentada" and portal_format.baggage_line(["No incluye equipaje de mano"]) == "🎒 Sin equipaje incluido" and portal_format.baggage_line([]) == ""


# --- the airports of the city the person asked for (the old scraper's policy: MEX and AIFA yes, Toluca no) ---

def test_the_airports_of_the_asked_city_are_a_table_and_an_unknown_city_restricts_nothing():
    assert portal_format.allowed_airports("Ciudad de México") == {"MEX", "NLU"} and portal_format.allowed_airports("CDMX") == {"MEX", "NLU"}
    assert portal_format.allowed_airports("Toluca") == {"TLC"} and portal_format.allowed_airports("Narnia") is None and portal_format.allowed_airports(None) is None


def _all_day(monkeypatch):
    from staff_bot_v2 import flight_hours
    monkeypatch.setattr(flight_hours, "OUTBOUND", ("00:00", "23:59"))
    monkeypatch.setattr(flight_hours, "INBOUND", ("00:00", "23:59"))


def test_the_hours_of_a_round_trip_are_judged_by_the_departure_of_each_direction():
    from staff_bot_v2 import flight_hours
    trip = lambda out, back: [reference_leg("MEX", "CUN", out, "23:00"), reference_leg("CUN", "MEX", back, "23:30")]   # noqa: E731
    assert flight_hours.humane(trip("06:00", "08:00")) and flight_hours.humane(trip("20:00", "21:00")) and flight_hours.humane(trip("13:30", "15:00"))
    assert not flight_hours.humane(trip("05:35", "15:00")) and not flight_hours.humane(trip("20:01", "15:00"))      # the flight going leaves too early / too late
    assert not flight_hours.humane(trip("13:30", "01:25")) and not flight_hours.humane(trip("13:30", "07:56")) and not flight_hours.humane(trip("13:30", "21:01"))   # the one coming back, in the night / too early / too late
    assert flight_hours.humane([reference_leg()]) and flight_hours.humane([])                                      # not a round trip: not judged


def test_the_three_packages_never_use_a_flight_outside_the_hours_while_the_portal_has_another_and_say_so_when_it_has_none(conn, who):
    night = option_of(38621.0, reference_leg("MEX", "CUN", "19:55", "23:07"), reference_leg("CUN", "MEX", "01:25", "02:50"))     # the reference: cheap, and it comes back at 01:25
    day = option_of(39259.0, reference_leg("MEX", "CUN", "09:05", "12:10"), reference_leg("CUN", "MEX", "15:10", "16:40"))
    payload = {**package_payload(), "flight": night["legs"], "flight_options": [night, day]}
    picks = portal_packages.curate(package_request(), portal_quotes.clean_result(payload))
    assert picks and all(p["legs"][1]["depart"] == "15:10" for p in picks)                                       # the night flight is not offered even though it is the portal's own reference
    only_night = {**package_payload(), "flight": night["legs"], "flight_options": [night]}
    relaxed = portal_packages.curate(package_request(), portal_quotes.clean_result(only_night))
    assert relaxed and relaxed[0]["legs"][1]["depart"] == "01:25"                                                 # nothing else exists: the package is still the answer (the message says no flight met what they asked)


def test_a_package_flight_that_comes_back_to_toluca_is_not_offered_when_they_asked_for_mexico_city(monkeypatch):
    _all_day(monkeypatch)   # this test is about airports / luggage fares, not about hours
    """The portal pairs an outbound from AIFA with a return to Toluca and proposes it: the hotel prices are with THAT flight, so they are shifted to the cheapest flight that does leave from and return to the city."""
    toluca = [reference_leg("NLU", "CUN", "20:50", "23:59", "Viva"), reference_leg("CUN", "TLC", "18:36", "20:00", "Volaris")]
    cheap = [reference_leg("MEX", "CUN", "18:55", "22:31"), reference_leg("CUN", "MEX", "06:01", "07:35")]
    dear = [reference_leg("NLU", "CUN", "13:30", "16:56"), reference_leg("CUN", "NLU", "10:34", "11:56")]
    hotels = [{**card("Uno", stars=4, price=5000.0, basis="per_person"), "commission_amount": 300.0}]
    request = package_request()
    result = portal_quotes.clean_result({"ok": True, "hotels": hotels, "flight": toluca, "flight_options": [option_of(10000.0, *toluca), option_of(10300.0, *cheap), option_of(10900.0, *dear)], "base_hotel": "Uno"})
    text = portal_quotes.render_result(request, result)
    assert "💰 $10,300 en total, 2 personas" in text and "Ida jue 12: de 6:55 pm a 10:31 pm" in text           # 5,000 x 2 + (10,300 - 10,000)
    assert "*Vuelo 1: Aeroméxico, vuelo directo*\n+$600" in text and "Vuelo 2" not in text and "Toluca" not in text and "Volaris" not in text
    plan = portal_packages.flight_plan(request, result)
    assert plan["shift"] == 300.0 and [round(d) for _, d in plan["others"]] == [600]
    assert [pick["total"] for pick in portal_packages.curate(request, result)] == [10300.0]                    # the three packages only use flights of the city
    nothing = portal_quotes.clean_result({"ok": True, "hotels": hotels, "flight": toluca, "flight_options": [option_of(10000.0, *toluca)], "base_hotel": "Uno"})
    assert all(p["relaxed"] for p in portal_packages.curate(request, nothing)) and "⚠️ Ningún vuelo del portal sale de Ciudad de Mexico y regresa a Ciudad de Mexico" in portal_quotes.render_result(request, nothing)
    assert "⚠️ Ningún vuelo del portal cumple lo que pediste (salir de Ciudad de Mexico y regresar a esa ciudad)" in portal_quotes.render_messages(request, nothing)[0]


def test_a_flight_only_search_for_mexico_city_hides_the_flights_of_toluca_and_says_when_only_those_exist():
    request = request_for(mode="flights", origin="Ciudad de Mexico")
    toluca = [reference_leg("TLC", "CUN", "06:30", "09:47", "Volaris"), reference_leg("CUN", "TLC", "18:36", "20:00", "Volaris")]
    text = portal_quotes.render_result(request, portal_quotes.clean_result({"ok": True, "hotels": [], "flight": [], "flights": [option_of(5000.0, *toluca), flight_option(6687.0)]}, "flights"))
    assert "*1. Aeroméxico, vuelo directo*" in text and "Volaris" not in text and "Toluca" not in text
    only = portal_quotes.render_result(request, portal_quotes.clean_result({"ok": True, "hotels": [], "flight": [], "flights": [option_of(5000.0, *toluca)]}, "flights"))
    assert "Ninguno de los vuelos del portal sale de Ciudad de Mexico y regresa a Ciudad de Mexico" in only


def test_the_airports_they_name_win_over_the_citys_both_ways(monkeypatch):
    _all_day(monkeypatch)   # this test is about airports / luggage fares, not about hours
    """«Solo MEX» is MEX at both ends (AIFA out, even coming back); «también Toluca» adds it. The portal's own flight, which the prices include, is held to the same rule."""
    aifa_both = [reference_leg("NLU", "CUN", "13:30", "16:56"), reference_leg("CUN", "NLU", "10:34", "11:56")]
    mex_back_aifa = [reference_leg("MEX", "CUN", "13:30", "16:56"), reference_leg("CUN", "NLU", "10:34", "11:56")]
    mex_both = [reference_leg("MEX", "CUN", "18:55", "22:31"), reference_leg("CUN", "MEX", "06:01", "07:35")]
    hotels = [{**card("Uno", stars=4, price=5000.0, basis="per_person"), "commission_amount": 300.0}]
    only_mex = package_request(filters={"airports": ["MEX"]})
    result = portal_quotes.clean_result({"ok": True, "hotels": hotels, "flight": aifa_both, "flight_options": [option_of(10000.0, *aifa_both), option_of(10100.0, *mex_back_aifa), option_of(10300.0, *mex_both)], "base_hotel": "Uno"})
    plan = portal_packages.flight_plan(only_mex, result)
    assert plan["shift"] == 300.0 and plan["legs"] == portal_quotes.clean_result({"ok": True, "hotels": hotels, "flight": mex_both})["flight"] and plan["others"] == []   # only the MEX-MEX flight passes
    assert "💰 $10,300 en total, 2 personas" in portal_quotes.render_result(only_mex, result)
    toluca = [reference_leg("NLU", "CUN", "20:50", "23:59"), reference_leg("CUN", "TLC", "18:36", "20:00")]
    with_toluca = portal_quotes.clean_result({"ok": True, "hotels": hotels, "flight": toluca, "flight_options": [option_of(10000.0, *toluca)], "base_hotel": "Uno"})
    asked = package_request(filters={"airports": ["NLU", "TLC"]})
    assert portal_packages.flight_plan(asked, with_toluca)["shift"] == 0.0 and "regresa a Toluca" in portal_quotes.render_result(asked, with_toluca)       # they named Toluca: it is theirs to accept
    assert portal_packages.flight_plan(package_request(), with_toluca)["warning"].startswith("⚠️ Ningún vuelo del portal sale de Ciudad de Mexico")             # without naming it, Toluca is out


# --- the flight the prices include must meet the luggage (and every other filter) too ---

def test_a_luggage_filter_holds_the_flight_the_prices_include_to_it_and_the_prices_move_to_a_flight_that_has_it(monkeypatch):
    _all_day(monkeypatch)   # this test is about airports / luggage fares, not about hours
    """Live portal, 2026-10-29: ticking «Equipaje de mano» in a package's picker leaves the portal's own flight pinned on top with the backpack only; every other option has the hand luggage, with its real total."""
    backpack = [reference_leg(), reference_leg("CUN", "MEX", "08:30", "10:04")]
    with_hand = lambda legs: [{**leg, "baggage": ["Mochila", "Equipaje de mano"]} for leg in legs]   # noqa: E731
    cheap = with_hand([reference_leg("MEX", "CUN", "18:55", "22:31"), reference_leg("CUN", "MEX", "06:01", "07:35")])
    dear = with_hand([reference_leg("NLU", "CUN", "13:30", "16:56", "Viva"), reference_leg("CUN", "NLU", "10:34", "11:56", "Viva")])
    hotels = [{**card("Uno", stars=4, price=5000.0, basis="per_person"), "commission_amount": 300.0}]
    result = portal_quotes.clean_result({"ok": True, "hotels": hotels, "flight": backpack, "flight_options": [option_of(10000.0, *backpack), option_of(11080.0, *cheap), option_of(11300.0, *dear)], "base_hotel": "Uno"})
    request = package_request(filters={"baggage": "carry_on"})
    plan = portal_packages.flight_plan(request, result)
    assert plan["shift"] == 1080.0 and plan["legs"][0]["depart"] == "18:55" and [round(d) for _, d in plan["others"]] == [220]
    text = portal_quotes.render_result(request, result)
    assert "💰 $11,080 en total, 2 personas" in text and "✈️ *Vuelo incluido en esos precios*\nAeroméxico, vuelo directo\nIda jue 12: de 6:55 pm a 10:31 pm" in text and "🧳 Mochila y equipaje de mano" in text
    picks = portal_packages.curate(request, result)
    assert [p["total"] for p in picks] == [11080.0] and all("Equipaje de mano" in p["legs"][0]["baggage"] for p in picks)             # no package uses the backpack-only flight
    assert portal_packages.flight_plan(package_request(), result)["shift"] == 0.0                                                      # without the filter the portal's flight stays


def test_the_luggage_a_leg_says_it_lacks_fails_the_filter_and_a_leg_that_does_not_say_passes():
    said_no = {"price_total": 1.0, "currency": "MXN", "legs": [reference_leg()]}
    unknown = {"price_total": 2.0, "currency": "MXN", "legs": [{**reference_leg(), "baggage": []}]}
    has = {"price_total": 3.0, "currency": "MXN", "legs": [{**reference_leg(), "baggage": ["Mochila", "Equipaje de mano"]}]}
    assert portal_quotes.apply_flight_filters([said_no, unknown, has], {"baggage": "carry_on"}) == [unknown, has]
    assert portal_quotes.apply_flight_filters([said_no, unknown, has], {"baggage": "checked"}) == [unknown]
    assert portal_format.baggage_kinds([]) is None and portal_format.baggage_kinds(["Incluye una mochila o bolsa", "No incluye equipaje de mano"]) == {"backpack"}


# --- one message, always; the text for the client of ONE hotel when they pick it ---

def received_hotels(conn, who):
    tenant, person, _ = who
    job_id, token = portal_quotes.create_job(conn, tenant, person, request_for())
    portal_quotes.receive_result(conn, job_id, token, {"ok": True, "hotels": [{**card("Caro", stars=5, price=20000.0), "commission_amount": 3200.0}, {**card("Barato", stars=3, price=5000.0, cancel=False, board="Desayuno"), "commission_amount": 800.0}], "flight": []})


def test_a_hotel_search_is_answered_with_one_message_and_the_text_for_the_client_comes_for_the_hotel_they_pick(conn, who):
    tenant, person, _ = who
    assert portal_packages.hotel_for_client(conn, tenant, person, 1) == (None, "no_search")
    received_hotels(conn, who)
    assert len(outbox(conn, tenant, person)) == 1 and "Tu comisión" in outbox(conn, tenant, person)[0]
    text, problem = portal_packages.hotel_for_client(conn, tenant, person, 2)                 # cheapest first: 1 Barato, 2 Caro
    assert problem is None and text.startswith("Hola, esta es la opción de hotel para Cancún\n12 al 17 de noviembre de 2026 (5 noches, 2 adultos)\n\n🏨 Caro, 5 estrellas, todo incluido")
    assert "💰 $20,000 MXN en total (impuestos incluidos)" in text and "comisión" not in text.lower() and "Tu comisión" not in text and "sin cancelación" not in text
    assert "Esta tarifa de hotel no tiene cancelación gratis." in portal_packages.hotel_for_client(conn, tenant, person, 1)[0]
    assert portal_packages.hotel_for_client(conn, tenant, person, 3) == (None, "bad_hotel") and portal_packages.hotel_for_client(conn, tenant, person, 0) == (None, "bad_hotel")


def test_the_hotel_text_tool_sends_one_message_by_code(conn, who):
    tools = tools_for(conn, who)
    assert "error" in tools.hotel_text_for_client(1)                                           # nothing received yet
    received_hotels(conn, who)
    assert "error" in tools.hotel_text_for_client(9)
    assert tools.hotel_text_for_client(2)["sent_to_the_person"] and len(tools.verbatim) == 1 and "🏨 Caro" in tools.verbatim[0]["body"]


# --- flight-only: the cheapest, the most comfortable and the best, in one message ---

def test_a_flight_search_is_answered_with_the_cheapest_the_most_comfortable_and_the_best_and_the_fares_follow_its_numbers(conn, who):
    tenant, person, _ = who
    one_stop = option_of(4000.0, {**reference_leg("MEX", "CUN", "19:50", "23:23"), "stops": "1 Escala"}, reference_leg("CUN", "MEX", "10:34", "11:56"))
    late_direct = option_of(5000.0, reference_leg("MEX", "CUN", "19:50", "23:23"), reference_leg("CUN", "MEX", "10:34", "11:56"))
    good_hours = option_of(9000.0, reference_leg("MEX", "CUN", "08:00", "10:30", "Viva"), reference_leg("CUN", "MEX", "14:00", "15:20", "Viva"))
    job_id, token = portal_quotes.create_job(conn, tenant, person, request_for(mode="flights", origin="Ciudad de Mexico"))
    portal_quotes.receive_result(conn, job_id, token, {"ok": True, "hotels": [], "flight": [], "flights": [good_hours, one_stop, late_direct]})
    messages = outbox(conn, tenant, person)
    assert len(messages) == 1
    text = messages[0]
    # penalties per person: the stop 750 + 400 of schedule, the late direct 400, the one with good hours 0. Adjusted for 2 adults: 6,300 / 5,800 / 9,000: the best is the late direct one.
    assert "*1. La más barata*\n_Es el menor precio._\n\n💰 *$4,000 MXN* en total\n\n✈️ *Aeroméxico*, 1 escala" in text or "*1. La más barata*\n_Es el menor precio._\n\n💰 *$4,000 MXN* en total\n\n✈️ *Aeroméxico*, ida con 1 escala, vuelta directa" in text
    assert "*2. La más cómoda*\n_La de menos molestias: vuelo directo, llegas temprano, regresas a buena hora y sale y regresa al mismo aeropuerto._\n\n💰 *$9,000 MXN* en total\n\n✈️ *Viva*, vuelo directo" in text
    assert "*3. La mejor opción*\n_El mejor equilibrio entre precio y comodidad: vuelo directo y sale y regresa al mismo aeropuerto._\n\n💰 *$5,000 MXN* en total" in text
    assert "·" not in text and "→" not in text and text.rstrip().endswith("Los boletos de avión no son reembolsables.") and "Dime el número" not in text
    prices = [portal_quotes.fares_request(conn, tenant, person, n)[0]["faresFor"]["price_total"] for n in (1, 2, 3)]
    assert prices == [4000.0, 9000.0, 5000.0] and portal_quotes.fares_request(conn, tenant, person, 4) == (None, "bad_option")   # the numbers of THAT message


# --- HotelDO's own quotation of one package (document 55) ---

QUOTE_URL = f"https://{HOST}/quotations/PRb77237f1bbd242f2b2ca1c753aa72cec29888675"


def test_the_quotation_of_a_package_names_the_hotel_the_flight_the_rate_and_the_total_that_were_said(conn, who):
    tenant, person, _ = who
    assert portal_packages.quote_request(conn, tenant, person, 1) == (None, "no_search")
    received_package(conn, who)
    request, problem = portal_packages.quote_request(conn, tenant, person, 2)                 # «la mejor opción»: Medio with the Viva flight, $10,862
    assert problem is None and request["mode"] == "quote" and request["destination"] == "Cancún" and request["origin"] == "Ciudad de Mexico"
    assert request["quote"]["hotel"] == "Medio" and request["quote"]["freeCancellation"] is True and request["quote"]["total"] == 10862.0 and request["quote"]["currency"] == "MXN"
    assert [(leg["from"], leg["to"], leg["depart"], leg["arrive"], leg["airline"]) for leg in request["quote"]["legs"]] == [("NLU", "CUN", "19:50", "23:00", "Viva"), ("CUN", "NLU", "10:34", "11:56", "Viva")]
    assert portal_packages.quote_request(conn, tenant, person, 9) == (None, "bad_package") and portal_packages.quote_request(conn, tenant, person, 0) == (None, "bad_package")
    assert portal_packages.quote_request(conn, tenant, person, True) == (None, "bad_package")


def test_a_quotation_job_never_stands_in_for_the_search_it_came_from(conn, who):
    tenant, person, _ = who
    received_package(conn, who)
    request, _ = portal_packages.quote_request(conn, tenant, person, 1)
    job_id, token = portal_quotes.create_job(conn, tenant, person, {**request, "portal_host": HOST})
    portal_quotes.receive_result(conn, job_id, token, {"ok": True, "quote_url": QUOTE_URL, "total": 9918})
    assert portal_packages.package_for_client(conn, tenant, person, 1)[1] is None            # the three packages are still the latest search
    assert portal_packages.quote_request(conn, tenant, person, 2)[1] is None


def test_the_quotation_tool_sends_one_link_that_carries_the_package_and_only_the_agencys_own_address_may_answer(conn, who):
    tenant, person, _ = who
    tools = tools_for(conn, who)
    assert "error" in tools.hoteldo_quote_link(1)                                              # no package search yet
    received_package(conn, who)
    assert "error" in tools_for(conn, who).hoteldo_quote_link(1)                               # the franchise has no HotelDO address in its panel
    set_link(conn, tenant, "HOTEL DO", f"https://{HOST}/")
    tools = tools_for(conn, who)
    out = tools.hoteldo_quote_link(2)
    assert out["sent_to_the_person"] and "error" in tools.hoteldo_quote_link(3)                # one link per message
    said = tools.verbatim[0]["body"]
    assert f"{BASE}/q/" in said and said.startswith("Sigue el enlace") and "Firefox" not in said and "no compra nada" not in said
    payload = payload_of(conn, said)
    assert payload["mode"] == "quote" and payload["quote"]["hotel"] == "Medio" and payload["quote"]["total"] == 10862.0 and "portal_host" not in payload and payload["callback"].endswith("/results")
    with conn.cursor() as cur:
        cur.execute("SELECT request FROM portal_quote_jobs WHERE tenant_id = %s AND request->>'mode' = 'quote'", (tenant,))
        assert cur.fetchone()[0]["portal_host"] == HOST


def quotation_job(conn, who, package=2):
    tenant, person, _ = who
    received_package(conn, who)
    request, _ = portal_packages.quote_request(conn, tenant, person, package)
    return portal_quotes.create_job(conn, tenant, person, {**request, "portal_host": HOST})


def test_the_quotation_reaches_the_person_with_its_address_and_the_total_of_the_portal(conn, who):
    tenant, person, _ = who
    job_id, token = quotation_job(conn, who)
    before = len(outbox(conn, tenant, person))
    assert portal_quotes.receive_result(conn, job_id, token, {"ok": True, "quote_url": QUOTE_URL, "total": 10862})["status"] == "received"
    messages = outbox(conn, tenant, person)[before:]
    assert len(messages) == 1
    assert messages[0].startswith("Hola, esta es la opción de paquete de vuelo y hotel para ") and f"\n\n{QUOTE_URL}\n\n" in messages[0]      # ONE message for the client to forward: the link carries the details, so they are not repeated
    assert "Precio vigente hoy" in messages[0] and "Tu comisión" not in messages[0] and "Total en el portal" not in messages[0]
    with pytest.raises(PortalQuoteError) as again:
        portal_quotes.receive_result(conn, job_id, token, {"ok": True, "quote_url": QUOTE_URL, "total": 10862})
    assert again.value.status == 409


def test_a_total_that_differs_from_the_one_said_is_said_not_hidden(conn, who):
    tenant, person, _ = who
    job_id, token = quotation_job(conn, who)
    before = len(outbox(conn, tenant, person))
    portal_quotes.receive_result(conn, job_id, token, {"ok": True, "quote_url": QUOTE_URL, "total": 11500})
    sent = outbox(conn, tenant, person)[before:]
    assert len(sent) == 2 and QUOTE_URL in sent[0] and "⚠️" not in sent[0]                       # the client's message stays clean
    assert "⚠️ El total en HotelDO es $11,500" in sent[1] and "$10,862" in sent[1]               # the warning is the agent's own, apart
    assert portal_quotes.totals_agree(10900, 10862) and portal_quotes.totals_agree(10862.4, 10862) and not portal_quotes.totals_agree(11500, 10862) and not portal_quotes.totals_agree(None, 10862)


def test_only_a_quotation_of_the_agencys_own_portal_is_ever_forwarded(conn, who):
    tenant, person, _ = who
    job_id, token = quotation_job(conn, who)
    for bad in ("https://evil.example.test/quotations/PRb77237f1bbd242f2b2ca1c753aa72cec29888675", f"https://{HOST}/other/PRb77237f1bbd242f2b2ca1c753aa72cec29888675", "https://other-agency.e-agencias.com/quotations/PRb77237f1bbd242f2b2ca1c753aa72cec29888675",
                f"http://{HOST}/quotations/PRb77237f1bbd242f2b2ca1c753aa72cec29888675", f"{QUOTE_URL}?x=https://evil.example.test", None, 7):
        with pytest.raises(PortalQuoteError) as refused:
            portal_quotes.receive_result(conn, job_id, token, {"ok": True, "quote_url": bad, "total": 10862})
        assert refused.value.status == 400
    assert len(outbox(conn, tenant, person)) == 1                                              # only the three packages: nothing was forwarded, and the job is still open
    assert portal_quotes.receive_result(conn, job_id, token, {"ok": True, "quote_url": QUOTE_URL})["status"] == "received"


def test_where_the_walk_stopped_is_told_in_the_persons_words(conn, who):
    tenant, person, _ = who
    for reason, said in (("quote_hotel_not_found", "No encontré ese hotel"), ("quote_flight_not_found", "No encontré ese vuelo"), ("quote_form_empty", "no trae tus datos de agente"), ("quote_stuck", "No se compró nada")):
        job_id, token = quotation_job(conn, who)
        before = len(outbox(conn, tenant, person))
        assert portal_quotes.receive_result(conn, job_id, token, {"ok": False, "reason": reason})["status"] == "failed"
        assert said in outbox(conn, tenant, person)[before]


# --- hotel-only: the cheapest, the best and the one that leaves the most commission (Edgar, 2026-10-29) ---

def test_the_text_for_the_client_follows_the_numbers_of_the_message_the_person_got_the_three_or_the_full_list(conn, who):
    tenant, person, _ = who
    job_id, token = portal_quotes.create_job(conn, tenant, person, request_for())
    hotels = [{**card("Barato", stars=3, price=8800.0, cancel=False), "commission_amount": 800.0}, {**card("Medio", stars=4, price=9000.0), "commission_amount": 1500.0},
              {**card("Caro", stars=5, price=20000.0), "commission_amount": 3200.0}, {**card("Otro", stars=4, price=12000.0), "commission_amount": 1000.0}]
    portal_quotes.receive_result(conn, job_id, token, {"ok": True, "hotels": hotels, "flight": []})
    picks = portal_packages.curate_hotels(request_for(), result_of(*hotels))
    assert [(p["hotel"]["hotel_name"], p["labels"]) for p in picks] == [("Barato", ["cheapest"]), ("Medio", ["best"]), ("Caro", ["commission"]), ("Otro", ["also"])]
    assert "🏨 Medio" in portal_packages.hotel_for_client(conn, tenant, person, 2)[0]                                   # in the message: 2 is the best
    assert "🏨 Otro" in portal_packages.hotel_for_client(conn, tenant, person, 4)[0] and portal_packages.hotel_for_client(conn, tenant, person, 5) == (None, "bad_hotel")   # there are only four in that message
    assert "🏨 Medio" in portal_packages.hotel_for_client(conn, tenant, person, 2, from_full_list=True)[0]            # the full list is cheapest first: 1 Barato, 2 Medio, 3 Otro, 4 Caro
    assert "🏨 Caro" in portal_packages.hotel_for_client(conn, tenant, person, 4, from_full_list=True)[0] and "🏨 Otro" in portal_packages.hotel_for_client(conn, tenant, person, 3, from_full_list=True)[0]
    full = portal_packages.full_results(conn, tenant, person)[0]
    assert full.startswith("*Opciones de hotel en Cancún*") and "Dime el número del hotel de esta lista y te mando el texto para tu cliente." in full       # the full list says that its numbers are its own
    tools = tools_for(conn, who)
    assert tools.hotel_text_for_client(4, from_full_list=True)["sent_to_the_person"] and "🏨 Caro" in tools.verbatim[0]["body"]
    assert "error" in tools_for(conn, who).hotel_text_for_client(5)


def test_a_hotel_search_with_no_hotel_that_meets_the_filters_is_not_curated():
    request = request_for(filters={"min_stars": 5})
    assert portal_packages.curate_hotels(request, result_of(card("Cuatro"))) is None and portal_packages.curate_hotels(package_request(), result_of(card("Cuatro"))) is None


# --- whoever picks a package also gets HotelDO's own quotation link (Edgar, 2026-10-30) ---

def test_picking_a_package_gives_the_text_for_the_client_and_then_the_link_of_hoteldos_quotation(conn, who):
    tenant, person, _ = who
    received_package(conn, who)
    set_link(conn, tenant, "HOTEL DO", f"https://{HOST}/")
    tools = tools_for(conn, who)
    out = tools.package_text_for_client(2)
    assert out["sent_to_the_person"]
    bodies = [m["body"] for m in tools.verbatim]
    assert len(bodies) == 1 and f"{BASE}/q/" in bodies[0] and "Firefox" not in bodies[0]      # the pick is the link of the quotation, in ONE message (the long text is only the fallback)
    with conn.cursor() as cur:
        cur.execute("SELECT request->'quote'->>'hotel' FROM portal_quote_jobs WHERE tenant_id = %s AND request->>'mode' = 'quote'", (tenant,))
        assert cur.fetchone()[0] == "Medio"                                                          # the package they picked


def test_a_franchise_without_its_hoteldo_address_still_gets_the_text_and_is_not_bothered_with_the_missing_link(conn, who):
    received_package(conn, who)
    tools = tools_for(conn, who)
    out = tools.package_text_for_client(2)
    assert out["sent_to_the_person"] and "and then the link" not in out["note"] and len(tools.verbatim) == 1


def test_asking_for_the_quotation_by_name_after_the_text_does_not_send_a_second_link_in_the_same_turn(conn, who):
    tenant, _, _ = who
    received_package(conn, who)
    set_link(conn, tenant, "HOTEL DO", f"https://{HOST}/")
    tools = tools_for(conn, who)
    tools.package_text_for_client(1)
    assert "error" in tools.hoteldo_quote_link(1) and len(tools.verbatim) == 1


def test_a_hotel_and_flight_combination_of_the_full_list_also_brings_the_link_of_that_exact_combination(conn, who):
    tenant, person, _ = who
    received_package(conn, who)
    set_link(conn, tenant, "HOTEL DO", f"https://{HOST}/")
    tools = tools_for(conn, who)
    out = tools.choose_package_combo(2, 1)                                                           # the hotel 2 with the Viva flight, the way the full list numbers them
    assert out["sent_to_the_person"]
    bodies = [m["body"] for m in tools.verbatim]
    assert len(bodies) == 1 and "/q/" in bodies[0]
    with conn.cursor() as cur:
        cur.execute("SELECT request->'quote' FROM portal_quote_jobs WHERE tenant_id = %s AND request->>'mode' = 'quote'", (tenant,))
        quote = cur.fetchone()[0]
    assert quote["hotel"] == "Medio" and quote["total"] == 10862.0 and quote["legs"][0]["airline"] == "Viva"          # the total and the flight said in the text


# --- HotelDO's own quotation of a HOTEL-ONLY pick, and the agent's own data in the job (Edgar, 2026-10-30) ---

def _whatsapp_of(conn, tenant, person):
    with conn.cursor() as cur:
        cur.execute("SELECT whatsapp FROM vendedores WHERE id = %s AND tenant_id = %s", (person, tenant))
        return cur.fetchone()[0]


def _hotel_only_received(conn, who):
    tenant, person, _ = who
    job_id, token = portal_quotes.create_job(conn, tenant, person, request_for())
    hotels = [{**card("Barato", stars=3, price=8800.0, cancel=False), "commission_amount": 800.0}, {**card("Medio", stars=4, price=9000.0), "commission_amount": 1500.0}, {**card("Caro", stars=5, price=20000.0), "commission_amount": 3200.0}]
    portal_quotes.receive_result(conn, job_id, token, {"ok": True, "hotels": hotels, "flight": []})


def test_the_quotation_job_of_a_hotel_names_the_hotel_has_no_flight_and_says_it_is_hotel_only(conn, who):
    tenant, person, _ = who
    _hotel_only_received(conn, who)
    request, problem = portal_packages.hotel_quote_request(conn, tenant, person, 2)                 # the three: 1 Barato (cheapest), 2 Medio (best), 3 Caro (commission)
    assert problem is None and request["mode"] == "quote" and request["origin"] == ""
    assert request["quote"] == {"hotel": "Medio", "legs": [], "hotelOnly": True, "freeCancellation": True, "total": 9000.0, "currency": "MXN"}
    assert portal_packages.hotel_quote_request(conn, tenant, person, 4) == (None, "bad_hotel") and portal_packages.hotel_quote_request(conn, tenant, person, 0) == (None, "bad_hotel")
    full, _ = portal_packages.hotel_quote_request(conn, tenant, person, 2, from_full_list=True)       # the full list is cheapest first: 1 Barato, 2 Medio, 3 Caro
    assert full["quote"]["hotel"] == "Medio"
    assert portal_packages.hotel_quote_request(conn, tenant, person, 3, from_full_list=True)[0]["quote"]["hotel"] == "Caro"


def test_picking_a_hotel_gives_the_text_and_then_the_link_of_its_quotation_and_the_job_carries_the_agents_own_data(conn, who):
    tenant, person, _ = who
    number = _whatsapp_of(conn, tenant, person)
    _hotel_only_received(conn, who)
    with conn.cursor() as cur:
        cur.execute("UPDATE vendedores SET nombre = %s, email = %s WHERE id = %s AND tenant_id = %s", ("Edgar Duarte", "edgar@example.test", person, tenant))
    conn.commit()
    set_link(conn, tenant, "HOTEL DO", f"https://{HOST}/")
    tools = tools_for(conn, who)
    out = tools.hotel_text_for_client(2)
    assert out["sent_to_the_person"]
    bodies = [m["body"] for m in tools.verbatim]
    assert len(bodies) == 1 and f"{BASE}/q/" in bodies[0]
    with conn.cursor() as cur:
        cur.execute("SELECT request->'quote' FROM portal_quote_jobs WHERE tenant_id = %s AND request->>'mode' = 'quote'", (tenant,))
        quote = cur.fetchone()[0]
    assert quote["hotel"] == "Medio" and quote["hotelOnly"] is True and quote["agent"] == {"name": "Edgar Duarte", "phone": number[-10:], "email": "edgar@example.test"}


def test_the_quotation_tool_takes_a_hotel_or_a_package_and_says_which_when_neither_is_given(conn, who):
    tenant, _, _ = who
    _hotel_only_received(conn, who)
    set_link(conn, tenant, "HOTEL DO", f"https://{HOST}/")
    tools = tools_for(conn, who)
    assert "error" in tools.hoteldo_quote_link() and tools.verbatim == []
    assert tools.hoteldo_quote_link(hotel=3)["sent_to_the_person"] and "este hotel" in tools.verbatim[0]["body"]
    assert "error" in tools_for(conn, who).hoteldo_quote_link(hotel=9)


def test_a_package_job_also_carries_the_agents_own_data(conn, who):
    tenant, person, _ = who
    number = _whatsapp_of(conn, tenant, person)
    received_package(conn, who)
    set_link(conn, tenant, "HOTEL DO", f"https://{HOST}/")
    tools_for(conn, who).hoteldo_quote_link(package=2)
    with conn.cursor() as cur:
        cur.execute("SELECT request->'quote'->'agent' FROM portal_quote_jobs WHERE tenant_id = %s AND request->>'mode' = 'quote'", (tenant,))
        agent = cur.fetchone()[0]
    assert agent["phone"] == number[-10:] and agent.get("name")                                    # the same final step for both: the dialog is filled with the agent's own data


def test_the_quote_of_a_flight_is_the_same_trip_with_its_legs_and_the_total_that_was_said(conn, who):
    tenant, person, _ = who
    assert portal_quotes.flight_quote_request(conn, tenant, person, 1) == (None, "no_search")
    received_flight_search(conn, who, {"max_stops": 1})
    request, problem = portal_quotes.flight_quote_request(conn, tenant, person, 2)                # the same number the fares request uses: 4,000 (one stop), 5,000, 9,000
    assert problem is None and request["mode"] == "quote" and request["portal_query"] == {"stops": ["NONE", "ONE"]}   # the flight filters are ticked again, so the option is on the page
    quote = request["quote"]
    assert quote["flightOnly"] is True and quote["total"] == 5000.0 and quote["currency"] == "MXN" and quote["legs"][0]["airline"] == "Aeroméxico" and "faresFor" not in request
    assert portal_quotes.flight_quote_request(conn, tenant, person, 4) == (None, "bad_option")
    assert portal_quotes.fares_request(conn, tenant, person, 2)[0]["faresFor"]["price_total"] == quote["total"]   # the refactor kept the fares request as it was


def test_a_quote_job_of_a_flight_is_never_the_latest_search(conn, who):
    tenant, person, _ = who
    received_flight_search(conn, who)
    request, _ = portal_quotes.flight_quote_request(conn, tenant, person, 1)
    job_id, token = portal_quotes.create_job(conn, tenant, person, {**request, "portal_host": "ag00000001-hoteldo.e-agencias.com"})
    assert job_id and token
    assert portal_quotes.flight_quote_request(conn, tenant, person, 1)[0]["quote"]["total"] == request["quote"]["total"]   # still the search, not the quote job


# --- the short link (`/q/<job>.<token>`)

def short_job(conn, who, **extra):
    tenant, person, _ = who
    request = {**request_for(mode="hotels"), "portal_host": HOST, **extra}
    job_id, token = portal_quotes.create_job(conn, tenant, person, request)
    return job_id, token, request


def test_a_short_link_opens_the_same_payload_the_long_link_carried(conn, who):
    job_id, token, request = short_job(conn, who)
    found, reason = portal_quotes.open_payload(conn, f"{job_id}.{token}", BASE)
    assert reason is None and found[0] == HOST
    with conn.cursor() as cur:
        cur.execute("SELECT created_at FROM portal_quote_jobs WHERE id = %s", (job_id,))
        made = cur.fetchone()[0]
    decode = lambda e: json.loads(base64.urlsafe_b64decode(e + "=" * (-len(e) % 4)))   # noqa: E731  (the database keeps the keys in its own order)
    assert decode(found[1]) == decode(portal_quotes.build_link(HOST, job_id, token, request, BASE, now=made).split("#v=")[1])   # `exp` counted from when the job was made
    assert len(portal_quotes.build_open_link(HOST, job_id, token, request, BASE)) < 120


def test_a_short_link_that_is_not_ours_a_wrong_or_used_or_expired_one_and_one_without_a_host_open_nothing(conn, who):
    tenant, person, _ = who
    job_id, token, _ = short_job(conn, who)
    assert portal_quotes.open_payload(conn, "nonsense", BASE) == (None, "bad") and portal_quotes.open_payload(conn, f"{job_id}.short", BASE) == (None, "bad")
    assert portal_quotes.open_payload(conn, f"{job_id}.{'x' * 43}", BASE) == (None, "gone")                           # a wrong token
    assert portal_quotes.open_payload(conn, f"{job_id}.{token}", BASE, now=datetime.now(timezone.utc) + timedelta(hours=7)) == (None, "gone")   # past its six hours
    portal_quotes.receive_result(conn, job_id, token, {"ok": False, "reason": "error"})
    assert portal_quotes.open_payload(conn, f"{job_id}.{token}", BASE) == (None, "gone")                              # already used
    no_host_id, no_host_token = portal_quotes.create_job(conn, tenant, person, request_for(mode="hotels"))            # made before the host was kept
    assert portal_quotes.open_payload(conn, f"{no_host_id}.{no_host_token}", BASE) == (None, "gone")


def test_the_short_route_serves_the_page_with_the_payload_and_says_the_link_is_gone_otherwise(conn, who):
    from staff_bot_v2.storage import LocalDiskStorage
    import tempfile
    from staff_bot_v2.webhook import create_app
    client = create_app(get_conn=lambda: conn, storage=LocalDiskStorage(tempfile.mkdtemp()), auth_token="twilio-test-auth-token", public_base_url=BASE).test_client()
    job_id, token, _ = short_job(conn, who)
    reply = client.get(f"/q/{job_id}.{token}")
    body = reply.get_data(as_text=True)
    assert reply.status_code == 200 and f'var host = "{HOST}";' in body and "var payload = \"" in body and "no-store" in reply.headers["Cache-Control"]
    assert client.get("/q/garbage").status_code == 404
    gone = client.get(f"/q/{job_id}.{'y' * 43}")
    assert gone.status_code == 410 and "ya no sirve" in gone.get_data(as_text=True)


# --- the quotations of the top three options, made ahead and kept for a while (Edgar, 2026-10-30)

QUOTATION = f"https://{HOST}/quotations/PR555b90a0da1b4cf2af901768aef4458529797889"


def _hotel_search_with_followups(conn, who):
    tenant, person, _ = who
    set_link(conn, tenant, "HOTEL DO", f"https://{HOST}/")
    request = {**request_for(), "portal_host": HOST}
    job_id, token = portal_quotes.create_job(conn, tenant, person, request)
    hotels = [{**card("Barato", stars=3, price=8800.0, cancel=False), "commission_amount": 800.0}, {**card("Medio", stars=4, price=9000.0), "commission_amount": 1500.0}, {**card("Caro", stars=5, price=20000.0), "commission_amount": 3200.0}]
    return portal_quotes.receive_result(conn, job_id, token, {"ok": True, "hotels": hotels, "flight": []}, base_url=BASE, extension_version="0.9.14")


def _decode_fragment(fragment):
    return json.loads(base64.urlsafe_b64decode(fragment + "=" * (-len(fragment) % 4)))


def test_a_search_result_answers_with_the_one_tap_payloads_of_the_quotations_of_its_three_options(conn, who):
    tenant, person, _ = who
    reply = _hotel_search_with_followups(conn, who)
    assert reply["status"] == "received" and len(reply["followups"]) == 3
    jobs = [_decode_fragment(f) for f in reply["followups"]]
    assert [j["quote"]["hotel"] for j in jobs] == ["Barato", "Medio", "Caro"] and all(j["mode"] == "quote" and j["quote"]["hotelOnly"] and j["token"] and j["callback"].endswith("/results") for j in jobs)
    assert all("prefetch" not in j and "portal_host" not in j for j in jobs)   # what the server keeps for itself does not travel
    with conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM portal_quote_jobs WHERE tenant_id = %s AND vendedor_id = %s AND request->'prefetch' IS NOT NULL AND status = 'link_sent'", (tenant, person))
        assert cur.fetchone()[0] == 3
    for _ in range(portal_quotes.MAX_OPEN_JOBS):   # the quotations made ahead are not links sent to the person: they never use up the person's open links
        portal_quotes.create_job(conn, tenant, person, request_for())


def test_a_quotation_made_ahead_writes_nothing_to_the_person_and_is_sent_at_once_when_they_ask_for_that_option(conn, who):
    tenant, person, _ = who
    reply = _hotel_search_with_followups(conn, who)
    medio = next(j for j in map(_decode_fragment, reply["followups"]) if j["quote"]["hotel"] == "Medio")
    with conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM outbox WHERE tenant_id = %s AND vendedor_id = %s", (tenant, person))
        before = cur.fetchone()[0]
    assert portal_quotes.receive_result(conn, medio["job"], medio["token"], {"ok": True, "quote_url": QUOTATION, "total": 9000})["status"] == "received"
    with conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM outbox WHERE tenant_id = %s AND vendedor_id = %s", (tenant, person))
        assert cur.fetchone()[0] == before                                                    # nothing was written to the person
        cur.execute("SELECT count(*) FROM portal_quote_jobs WHERE tenant_id = %s AND vendedor_id = %s", (tenant, person))
        jobs_before = cur.fetchone()[0]
    tools = tools_for(conn, who)
    assert tools.hoteldo_quote_link(hotel=2)["sent_to_the_person"] is True
    said = tools.verbatim[0]["body"]
    assert said.startswith("Hola, esta es la opción de hotel") and QUOTATION in said and "/q/" not in said
    with conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM portal_quote_jobs WHERE tenant_id = %s AND vendedor_id = %s", (tenant, person))
        assert cur.fetchone()[0] == jobs_before                                                # no new job: the quotation was already there
    other = tools_for(conn, who)
    assert other.hoteldo_quote_link(hotel=3)["sent_to_the_person"] is True                    # the third is still being prepared: no link to tap, it will arrive by itself
    assert "preparando" in other.verbatim[0]["body"] and "/q/" not in other.verbatim[0]["body"]


def test_the_quotation_made_ahead_is_found_by_what_the_option_is_not_by_its_number(conn, who):
    tenant, person, _ = who
    reply = _hotel_search_with_followups(conn, who)
    jobs = list(map(_decode_fragment, reply["followups"]))
    for job in jobs:
        portal_quotes.receive_result(conn, job["job"], job["token"], {"ok": True, "quote_url": QUOTATION, "total": job["quote"]["total"]})
    barato, _ = portal_packages.hotel_quote_request(conn, tenant, person, 1)
    assert QUOTATION in portal_prefetch.ready(conn, tenant, person, barato)
    assert portal_prefetch.ready(conn, tenant, person, {**barato, "adults": 3}) is None                                   # another trip
    assert portal_prefetch.ready(conn, tenant, person, {**barato, "quote": {**barato["quote"], "total": 1.0}}) is None   # another price: another quotation
    assert portal_prefetch.ready(conn, tenant, person + 999, barato) is None                                              # another person's is never used


def test_a_quotation_still_being_prepared_is_promised_and_written_to_the_person_when_it_arrives(conn, who):
    tenant, person, _ = who
    reply = _hotel_search_with_followups(conn, who)
    caro = next(j for j in map(_decode_fragment, reply["followups"]) if j["quote"]["hotel"] == "Caro")
    with conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM portal_quote_jobs WHERE tenant_id = %s AND vendedor_id = %s", (tenant, person))
        jobs = cur.fetchone()[0]
    tools = tools_for(conn, who)
    assert tools.hoteldo_quote_link(hotel=3)["sent_to_the_person"] is True
    assert "Ya estoy preparando la cotización de HotelDO de este hotel" in tools.verbatim[0]["body"] and "/q/" not in tools.verbatim[0]["body"]
    with conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM portal_quote_jobs WHERE tenant_id = %s AND vendedor_id = %s", (tenant, person))
        assert cur.fetchone()[0] == jobs                                                      # no new job: nothing for the person to tap
        cur.execute("SELECT count(*) FROM outbox WHERE tenant_id = %s AND vendedor_id = %s AND idempotency_key = %s", (tenant, person, f"portal_quote:{caro['job']}:0"))
        assert cur.fetchone()[0] == 0
    portal_quotes.receive_result(conn, caro["job"], caro["token"], {"ok": True, "quote_url": QUOTATION, "total": 20000})
    with conn.cursor() as cur:
        cur.execute("SELECT body FROM outbox WHERE tenant_id = %s AND vendedor_id = %s AND idempotency_key = %s", (tenant, person, f"portal_quote:{caro['job']}:0"))
        sent = cur.fetchone()
    assert sent and sent[0]["body"].startswith("Hola, esta es la opción de hotel") and QUOTATION in sent[0]["body"]   # written to them as it arrived


def test_a_quotation_made_ahead_that_fails_is_tried_once_more_by_the_same_browser_and_the_person_is_told_only_when_it_gave_up(conn, who):
    tenant, person, _ = who
    reply = _hotel_search_with_followups(conn, who)
    caro = next(j for j in map(_decode_fragment, reply["followups"]) if j["quote"]["hotel"] == "Caro")
    tools = tools_for(conn, who)
    assert tools.hoteldo_quote_link(hotel=3)["sent_to_the_person"] is True and "preparando" in tools.verbatim[0]["body"]     # asked while it is being made: promised (the job is marked)
    with conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM outbox WHERE tenant_id = %s AND vendedor_id = %s", (tenant, person))
        before = cur.fetchone()[0]
    first = portal_quotes.receive_result(conn, caro["job"], caro["token"], {"ok": False, "reason": "quote_hotel_not_found", "detail": "vi 3 tarjetas"}, base_url=BASE)
    assert len(first["followups"]) == 1 and _decode_fragment(first["followups"][0])["quote"]["hotel"] == "Caro"             # the next try goes to the browser in the answer
    with conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM outbox WHERE tenant_id = %s AND vendedor_id = %s", (tenant, person))
        assert cur.fetchone()[0] == before                                                                                  # nobody was told: it is being tried again
    again = _decode_fragment(first["followups"][0])
    second = portal_quotes.receive_result(conn, again["job"], again["token"], {"ok": False, "reason": "quote_hotel_not_found", "detail": "vi 3 tarjetas"}, base_url=BASE)
    assert "followups" not in second                                                                                        # two tries: no more
    with conn.cursor() as cur:
        cur.execute("SELECT body->>'body' FROM outbox WHERE tenant_id = %s AND vendedor_id = %s ORDER BY id DESC LIMIT 1", (tenant, person))
        told = cur.fetchone()[0]
    assert "No encontré ese hotel" in told and "vi 3 tarjetas" in told                                                      # it had been asked for: now it is told what happened
    other = tools_for(conn, who)
    assert other.hoteldo_quote_link(hotel=3)["sent_to_the_person"] is True
    assert "No pude armar la cotización de HotelDO de este hotel" in other.verbatim[0]["body"] and "vi 3 tarjetas" in other.verbatim[0]["body"] and "/q/" not in other.verbatim[0]["body"]   # asked again: the same, never a link


def test_an_option_that_was_never_made_ahead_gets_the_one_tap_link(conn, who):
    tenant, person, _ = who
    _hotel_search_with_followups(conn, who)
    tools = tools_for(conn, who)
    assert tools.hoteldo_quote_link(hotel=2, from_full_list=True)["sent_to_the_person"] is True                              # the full list has options that are not the top three (here: Medio, 2nd cheapest) ...
    assert "/q/" in tools.verbatim[0]["body"] or "Cotización de HotelDO lista" in tools.verbatim[0]["body"] or "preparando" in tools.verbatim[0]["body"]
    later = _search_with_version(conn, who, "0.9.6")                                                                         # an old extension: no quotations were asked for, so the one-tap link is the way
    assert later["status"] == "received" and "followups" not in later


# --- the buttons «Cotización N» under the options, answered by code (Edgar, 2026-10-30)

def _last_buttons(conn, tenant, person):
    with conn.cursor() as cur:
        cur.execute("SELECT body FROM outbox WHERE tenant_id = %s AND vendedor_id = %s AND type = 'buttons' AND idempotency_key NOT LIKE 'portal_quote_buttons_late:%%' ORDER BY id DESC LIMIT 1", (tenant, person))
        row = cur.fetchone()
    return row[0] if row else None


def test_the_buttons_of_the_quotations_come_only_when_every_one_of_them_has_settled_and_only_for_those_that_were_made(conn, who):
    """Edgar, 2026-10-31: the options go out at once; the buttons wait until the three quotations made ahead are done, so a tap is always answered at once (never «la estoy preparando»)."""
    tenant, person, _ = who
    reply = _hotel_search_with_followups(conn, who)
    jobs = {j["quote"]["hotel"]: j for j in map(_decode_fragment, reply["followups"])}
    assert len(jobs) == 3 and _last_buttons(conn, tenant, person) is None                       # right after the search: no buttons yet
    portal_quotes.receive_result(conn, jobs["Barato"]["job"], jobs["Barato"]["token"], {"ok": True, "quote_url": QUOTATION, "total": 8800}, base_url=BASE)
    portal_quotes.receive_result(conn, jobs["Medio"]["job"], jobs["Medio"]["token"], {"ok": True, "quote_url": QUOTATION, "total": 9000}, base_url=BASE)
    assert _last_buttons(conn, tenant, person) is None                                          # two of three: still waiting
    first = portal_quotes.receive_result(conn, jobs["Caro"]["job"], jobs["Caro"]["token"], {"ok": False, "reason": "quote_stuck"}, base_url=BASE)
    assert first["followups"] and _last_buttons(conn, tenant, person) is None                   # failed once: a second try is pending, so not yet
    again = _decode_fragment(first["followups"][0])
    portal_quotes.receive_result(conn, again["job"], again["token"], {"ok": False, "reason": "quote_stuck"}, base_url=BASE)
    body = _last_buttons(conn, tenant, person)                                                  # it gave up: every one settled; the buttons are for the two that were made
    assert [b["id"] for b in body["buttons"]] == ["hq:hotel:1", "hq:hotel:2"] and [b["label"] for b in body["buttons"]] == ["Cotización 1", "Cotización 2"]
    assert len(body["body"]) <= 1024 and all(len(b["label"]) <= 20 for b in body["buttons"])


def test_all_three_quotations_made_give_all_three_buttons_once(conn, who):
    tenant, person, _ = who
    reply = _hotel_search_with_followups(conn, who)
    for job in map(_decode_fragment, reply["followups"]):
        portal_quotes.receive_result(conn, job["job"], job["token"], {"ok": True, "quote_url": QUOTATION, "total": job["quote"]["total"]}, base_url=BASE)
    assert [b["id"] for b in _last_buttons(conn, tenant, person)["buttons"]] == ["hq:hotel:1", "hq:hotel:2", "hq:hotel:3"]
    with conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM outbox WHERE tenant_id = %s AND vendedor_id = %s AND type = 'buttons'", (tenant, person))
        assert cur.fetchone()[0] == 1


def test_a_tap_on_the_button_is_a_shortcut_that_names_the_kind_and_the_number_and_any_other_id_of_the_family_is_stale():
    from staff_bot_v2.nodes.shortcuts import Shortcut, resolve_shortcut
    tap = lambda button: resolve_shortcut(text="", button_id=button, pending=None, queue=[], has_files=False)   # noqa: E731
    assert tap("hq:hotel:2") == Shortcut("quote_link", {"kind": "hotel", "number": 2}) and tap("hq:flight:1") == Shortcut("quote_link", {"kind": "flight", "number": 1}) and tap("hq:package:3").data["number"] == 3
    assert tap("hq:hotel:4").route == "stale_button" and tap("hq:car:1").route == "stale_button" and tap("hq:hotel:0").route == "stale_button"


def test_what_a_tap_answers_is_the_quotation_when_ready_the_promise_while_it_is_made_the_link_when_it_failed_and_a_plain_line_when_there_is_nothing(conn, who):
    tenant, person, _ = who
    assert portal_prefetch.button_reply(conn, tenant, person, "hotel", 1, BASE) == [portal_prefetch.STALE_BUTTON]                # no search at all
    reply = _hotel_search_with_followups(conn, who)
    jobs = {j["quote"]["hotel"]: j for j in map(_decode_fragment, reply["followups"])}
    portal_quotes.receive_result(conn, jobs["Barato"]["job"], jobs["Barato"]["token"], {"ok": True, "quote_url": QUOTATION, "total": 8800})
    made = portal_prefetch.button_reply(conn, tenant, person, "hotel", 1, BASE)
    assert len(made) == 1 and made[0].startswith("Hola, esta es la opción de hotel") and QUOTATION in made[0]   # the quotation, as ONE message for the client (made: at once)
    assert "Ya estoy preparando" in portal_prefetch.button_reply(conn, tenant, person, "hotel", 2, BASE)[-1]                      # being made: promised
    first = portal_quotes.receive_result(conn, jobs["Caro"]["job"], jobs["Caro"]["token"], {"ok": False, "reason": "quote_stuck"}, base_url=BASE)
    assert first["followups"] and "Ya estoy preparando" in portal_prefetch.button_reply(conn, tenant, person, "hotel", 3, BASE)[-1]   # failed once: it is being tried again, still a promise
    again = _decode_fragment(first["followups"][0])
    portal_quotes.receive_result(conn, again["job"], again["token"], {"ok": False, "reason": "quote_stuck"}, base_url=BASE)
    assert "No pude armar la cotización" in portal_prefetch.button_reply(conn, tenant, person, "hotel", 3, BASE)[-1] and "/q/" not in portal_prefetch.button_reply(conn, tenant, person, "hotel", 3, BASE)[-1]   # gave up: said, never a link
    assert portal_prefetch.button_reply(conn, tenant, person, "flight", 1, BASE) == [portal_prefetch.STALE_BUTTON]                # no flight search


def test_a_tap_goes_through_the_whole_turn_with_no_model_and_the_answer_is_the_quotation_or_a_plain_line(scene, conn):   # noqa: F811
    from staff_bot_v2.tests.test_turn import bodies
    stale = bodies(scene.say(button="hq:hotel:1"))
    assert stale and portal_prefetch.STALE_BUTTON in stale[0] and scene.model.calls == 0                                   # nothing searched: the plain line
    reply = _hotel_search_with_followups(conn, (scene.tenant, scene.person, None))
    barato = next(j for j in map(_decode_fragment, reply["followups"]) if j["quote"]["hotel"] == "Barato")
    portal_quotes.receive_result(conn, barato["job"], barato["token"], {"ok": True, "quote_url": QUOTATION, "total": 8800})
    answer = bodies(scene.say(button="hq:hotel:1"))
    assert len(answer) == 1 and answer[0].startswith("Hola, esta es la opción de hotel") and QUOTATION in answer[0] and scene.model.calls == 0   # the quotation, as ONE message


# --- the extension's version and the luggage of the outbound leg (2026-10-31)

def _search_with_version(conn, who, version):
    tenant, person, _ = who
    if portal_quotes.hotel_portal_host(conn, tenant) is None:
        set_link(conn, tenant, "HOTEL DO", f"https://{HOST}/")
    job_id, token = portal_quotes.create_job(conn, tenant, person, {**request_for(), "portal_host": HOST})
    hotels = [{**card("Barato", stars=3, price=8800.0, cancel=False), "commission_amount": 800.0}, {**card("Medio", stars=4, price=9000.0), "commission_amount": 1500.0}]
    return portal_quotes.receive_result(conn, job_id, token, {"ok": True, "hotels": hotels, "flight": []}, base_url=BASE, extension_version=version)


def test_an_extension_that_does_not_say_its_version_or_is_older_makes_no_quotations_and_no_buttons_and_is_told_once_to_update(conn, who):
    tenant, person, _ = who
    for version in (None, "", "0.9.6", "0.9.12", "garbage"):
        reply = _search_with_version(conn, who, version)
        assert reply["status"] == "received" and "followups" not in reply                                      # nothing was promised to it
    with conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM outbox WHERE tenant_id = %s AND vendedor_id = %s AND type = 'buttons'", (tenant, person))
        assert cur.fetchone()[0] == 0
        cur.execute("SELECT count(*) FROM portal_quote_jobs WHERE tenant_id = %s AND vendedor_id = %s AND request->'prefetch' IS NOT NULL", (tenant, person))
        assert cur.fetchone()[0] == 0
        cur.execute("SELECT body->>'body' FROM outbox WHERE tenant_id = %s AND vendedor_id = %s AND body->>'body' LIKE %s", (tenant, person, portal_prefetch.UPDATE_NOTE_START + "%"))
        notes = cur.fetchall()
    assert len(notes) == 1 and "/extension/voyage-assistant-" in notes[0][0] and ".xpi" in notes[0][0]   # once, not on every search, with the address of the newest signed version
    assert _search_with_version(conn, who, "0.9.13")["followups"] and _search_with_version(conn, who, "0.9.14")["followups"]   # a version that can do it gets them


def _carry_on_flights():
    leg = lambda airline, bag: {"airline": airline, "from": "MEX", "to": "CUN", "depart": "20:50", "arrive": "23:59", "stops": "Directo", "days_later": 0, "baggage": bag}   # noqa: E731
    both = {"price_total": 50000.0, "currency": "MXN", "legs": [leg("Viva", ["Mochila", "Equipaje de mano"]), leg("Viva", ["Mochila", "Equipaje de mano"])]}
    fares = [{"extra": 0, "baggage": ["Mochila"]}, {"extra": 2757, "baggage": ["Mochila", "Equipaje documentado"]}, {"extra": 7002, "baggage": ["Mochila", "Equipaje de mano", "Equipaje documentado"]}]
    mixed = {"price_total": 49665.0, "currency": "MXN", "legs": [leg("Viva", ["Mochila", "Equipaje de mano"]), leg("Aeroméxico", ["Mochila"])], "fares": fares}
    plain = {"price_total": 48897.0, "currency": "MXN", "legs": [leg("Viva", ["Mochila"]), leg("Aeroméxico", ["Mochila"])]}
    return both, mixed, plain


def test_the_luggage_is_asked_on_every_leg_and_a_flight_without_it_is_priced_with_the_cheapest_fare_that_has_it():
    both, mixed, plain = _carry_on_flights()
    offered = portal_quotes.apply_flight_filters([plain, mixed, both], {"baggage": "carry_on"})
    assert [o["price_total"] for o in offered] == [49665.0 + 7002.0, 50000.0]                                   # the flight with it both ways as listed, and the mixed one with its better fare; the plain one (no fares read) is out
    upgraded = offered[0]
    assert upgraded["legs"][0]["fare_extra"] == 7002 and all("Equipaje de mano" in leg["baggage"] for leg in upgraded["legs"]) and "fare_extra" not in offered[1]["legs"][0]
    assert portal_quotes.apply_flight_filters([mixed], {"baggage": "checked"})[0]["price_total"] == 49665.0 + 2757   # the cheapest fare that has THAT luggage
    assert portal_quotes.apply_flight_filters([{**mixed, "fares": []}], {"baggage": "carry_on"}) == []            # an extension that read no fares: nothing is guessed


def test_the_fares_read_for_a_flight_are_rebuilt_and_a_malformed_list_is_refused():
    both, mixed, _ = _carry_on_flights()
    clean = portal_quotes.clean_result({"ok": True, "hotels": [], "flight": [], "flights": [mixed, both]}, "flights")
    assert [f["extra"] for f in clean["flights"][0]["fares"]] == [0.0, 2757.0, 7002.0] and "fares" not in clean["flights"][1]
    with pytest.raises(PortalQuoteError):
        portal_quotes.clean_result({"ok": True, "hotels": [], "flight": [], "flights": [{**mixed, "fares": "nope"}]}, "flights")
    with pytest.raises(PortalQuoteError):
        portal_quotes.clean_result({"ok": True, "hotels": [], "flight": [], "flights": [{**mixed, "fares": [{"extra": 1}] * 9}]}, "flights")


def test_edgars_search_of_2026_10_31_gets_its_packages_priced_with_the_fare_that_has_the_luggage_both_ways(monkeypatch):
    _all_day(monkeypatch)   # this test is about airports / luggage fares, not about hours
    data = json.loads((__import__("pathlib").Path(__file__).parent / "fixtures" / "package_search_carry_on_2026_10_31.json").read_text(encoding="utf-8"))
    request, result = data["request"], data["result"]
    assert "Ningún vuelo del portal cumple" in portal_quotes.render_messages(request, result)[0]                # an extension that did not read the fares: said, as before
    fares = [{"extra": 0, "baggage": ["Mochila"]}, {"extra": 2757, "baggage": ["Mochila", "Equipaje documentado"]}, {"extra": 7002, "baggage": ["Mochila", "Equipaje de mano", "Equipaje documentado"]}]
    for option in result["flight_options"][:6]:
        option["fares"] = fares
    plan = portal_packages.flight_plan(request, result)
    assert plan["offered"] == 6 and plan["warning"] == "" and plan["shift"] == 7002.0                          # every hotel moves by the extra of the fare
    message = portal_quotes.render_messages(request, result)[0]
    assert "Ningún vuelo" not in message and "Con cambio de tarifa para llevar ese equipaje: +$7,002 en el total." in message and "Vuelta: solo mochila" not in message


def test_a_failure_carries_what_the_page_showed_and_the_message_says_it():
    clean = portal_quotes.clean_result({"ok": False, "reason": "quote_hotel_not_found", "detail": "vi 3 tarjetas, 2 con nombre: A / B <script>"})
    assert clean == {"ok": False, "reason": "quote_hotel_not_found", "detail": "vi 3 tarjetas, 2 con nombre: A / B  script"}              # text only: markup characters are dropped
    assert "detail" not in portal_quotes.clean_result({"ok": False, "reason": "quote_hotel_not_found"}) and "detail" not in portal_quotes.clean_result({"ok": False, "reason": "x", "detail": ""})
    message = portal_quotes.render_result({"mode": "hotels"}, clean)
    assert message.startswith(portal_quotes.FAILURES["quote_hotel_not_found"]) and "(Lo que vi: vi 3 tarjetas, 2 con nombre: A / B  script)" in message


def test_a_version_older_than_the_newest_signed_one_is_told_in_the_answer_and_by_whatsapp_once_and_the_newest_is_not_told_anything(conn, who):
    from staff_bot_v2 import extension_updates
    tenant, person, _ = who
    (major, minor, patch), name = extension_updates.latest_version()
    newest = f"{major}.{minor}.{patch}"
    older = _search_with_version(conn, who, "0.9.13")                                                       # old, but able to make the quotations ahead: it gets them AND the notice
    assert older["followups"] and older["update"] == {"version": newest, "url": f"{BASE}/extension/{name}"}
    same = _search_with_version(conn, who, newest)
    assert "update" not in same and same["followups"]                                                       # the newest: nothing to tell
    ahead = _search_with_version(conn, who, f"{major}.{minor}.{patch + 1}")
    assert "update" not in ahead                                                                           # newer than the newest signed one (a build not published yet): nothing to tell
    with conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM outbox WHERE tenant_id = %s AND vendedor_id = %s AND body->>'body' LIKE %s", (tenant, person, portal_prefetch.UPDATE_NOTE_START + "%"))
        assert cur.fetchone()[0] == 1                                                                       # once, however many searches (the 12-hour rule)


def test_a_pick_whose_flight_was_priced_with_a_better_fare_carries_that_fares_extra_to_the_walk():
    hotel = {"hotel_name": "Medio", "free_cancellation": True, "price_currency": "MXN"}
    leg = lambda extra: {"from": "MEX", "to": "CUN", "depart": "13:30", "arrive": "16:56", "airline": "Viva", **({"fare_extra": extra} if extra else {})}   # noqa: E731
    request = {"destination": "Cancún", "origin": "Ciudad de México", "checkIn": "2026-12-12", "checkOut": "2026-12-17", "adults": 2, "childAges": [5]}
    with_fare = portal_packages._quote_job(request, {"hotel": hotel, "legs": [leg(2367.0)], "total": 38397})
    assert with_fare["quote"]["fareExtra"] == 2367.0
    assert "fareExtra" not in portal_packages._quote_job(request, {"hotel": hotel, "legs": [leg(None)], "total": 36032})["quote"]      # the listed fare already has what was asked: nothing to choose


def test_the_version_of_the_extension_that_answered_is_kept_with_the_result(conn, who):
    tenant, person, _ = who
    job_id, token = quotation_job(conn, who)
    portal_quotes.receive_result(conn, job_id, token, {"ok": True, "quote_url": QUOTE_URL, "total": 10862}, base_url=BASE, extension_version="0.9.28")
    with conn.cursor() as cur:
        cur.execute("SELECT result->>'extension' FROM portal_quote_jobs WHERE id = %s", (job_id,))
        assert cur.fetchone()[0] == "0.9.28"


def test_the_server_publishes_the_selector_config_and_it_ships_empty():
    from staff_bot_v2 import extension_updates
    content, mime = extension_updates.read("config.json")
    assert mime == "application/json" and json.loads(content) == {"selectors": {}}      # empty: every copy uses its built-in selectors until one is published here


PHOTO_IDS = ["e81ca247-946d-48da-aa49-7f2973ddbf35", "54672821-babb-4c92-8e02-e21107b3bc3b", "f5189ed3-413a-4df9-b192-63a21dcfe556", "0f24101d-d3e2-4629-a7e6-137fc9a913c9", "7503b6ac-409e-43f3-b747-64f31ce74959", "3ad97b54-604d-42f0-bd8f-c97dd036ea33"]


def test_only_the_ids_of_hoteldos_own_photos_are_kept_at_most_five_and_never_an_address():
    dirty = {**card("Uno", price=9000.0), "photos": PHOTO_IDS + ["https://evil.example/x.jpg", 5, "not-an-id"]}
    kept = result_of(dirty)["hotels"][0]["photos"]
    assert kept == PHOTO_IDS[:5]
    assert result_of(card("Dos", price=9000.0))["hotels"][0]["photos"] == []                  # a card without photos (an older extension)


def _received_with_photos(conn, who):
    tenant, person, _ = who
    job_id, token = portal_quotes.create_job(conn, tenant, person, request_for())
    hotels = [{**card("Barato", stars=3, price=8800.0, cancel=False), "commission_amount": 800.0, "photos": PHOTO_IDS[:2]}, {**card("Medio", stars=4, price=9000.0), "commission_amount": 1500.0, "photos": PHOTO_IDS[:5]},
              {**card("Caro", stars=5, price=20000.0), "commission_amount": 3200.0, "photos": PHOTO_IDS[1:4]}]
    portal_quotes.receive_result(conn, job_id, token, {"ok": True, "hotels": hotels, "flight": []})
    return job_id


def test_the_answer_is_the_text_and_a_button_for_the_photos_and_no_picture_is_sent_until_it_is_tapped(conn, who):
    """Edgar, 2026-11-03: «Ver fotos» and one collage per option instead of up to five loose photos each (they filled the phone's gallery)."""
    tenant, person, _ = who
    job_id = _received_with_photos(conn, who)
    with conn.cursor() as cur:
        cur.execute("SELECT type, body, sort_order FROM outbox WHERE tenant_id = %s AND vendedor_id = %s ORDER BY sort_order, id", (tenant, person))
        rows = cur.fetchall()
    assert [r[0] for r in rows] == ["text", "buttons"]
    assert rows[1][1]["buttons"] == [{"id": f"ph:{job_id}", "label": "📷 Ver fotos"}] and rows[0][1]["body"].startswith("*Hoteles en ")


def test_a_tap_on_ver_fotos_sends_one_signed_collage_per_option_with_its_number_and_hotel_and_the_route_reads_the_photos_back_from_the_stored_result(conn, who, monkeypatch):
    from staff_bot_v2 import photo_collage
    monkeypatch.setenv("DOWNLOAD_LINK_SECRET", "a-long-enough-test-secret")
    tenant, person, _ = who
    job_id = _received_with_photos(conn, who)
    sent, without = portal_quotes.photos_reply(conn, tenant, person, job_id, BASE)
    assert without == []
    assert [s["caption"] for s in sent] == ["1. Barato", "2. Medio", "3. Caro"] and all(s["url"].startswith(f"{BASE}/foto/") and s["url"].endswith(".jpg") for s in sent)
    token = sent[1]["url"].rsplit("/", 1)[1][:-4]
    assert photo_collage.read_photo_token(token) == (tenant, job_id, 2)
    seen = {}
    monkeypatch.setattr(photo_collage, "compose", lambda refs, **kw: seen.setdefault("refs", refs) and b"JPEG")
    assert portal_quotes.collage_for(conn, tenant, job_id, 2) == b"JPEG" and seen["refs"] == PHOTO_IDS[:5]           # the second option's photos, from the stored result
    assert portal_quotes.collage_for(conn, tenant + 1, job_id, 2) is None                                           # another franchise's token does not reach it
    assert portal_quotes.collage_for(conn, tenant, job_id, 9) is None
    assert portal_quotes.photos_reply(conn, tenant, person + 1000, job_id, BASE) is None                            # not that person's search
    from datetime import datetime, timedelta, timezone
    assert portal_quotes.photos_reply(conn, tenant, person, job_id, BASE, now=datetime.now(timezone.utc) + timedelta(hours=7)) is None   # older than six hours


def test_the_collage_route_serves_the_picture_and_says_404_for_a_bad_token(conn, who, monkeypatch):
    from staff_bot_v2 import photo_collage
    from staff_bot_v2.storage import LocalDiskStorage
    import tempfile
    from staff_bot_v2.webhook import create_app
    monkeypatch.setenv("DOWNLOAD_LINK_SECRET", "a-long-enough-test-secret")
    monkeypatch.setattr(photo_collage, "compose", lambda refs, **kw: b"\xff\xd8JPEG")
    tenant, person, _ = who
    job_id = _received_with_photos(conn, who)
    client = create_app(get_conn=lambda: conn, storage=LocalDiskStorage(tempfile.mkdtemp()), auth_token="twilio-test-auth-token", public_base_url=BASE).test_client()
    path = portal_quotes.photos_reply(conn, tenant, person, job_id, BASE)[0][0]["url"].replace(BASE, "")
    reply = client.get(path)
    assert reply.status_code == 200 and reply.mimetype == "image/jpeg" and reply.get_data() == b"\xff\xd8JPEG" and "private" in reply.headers["Cache-Control"]
    assert client.get("/foto/garbage.jpg").status_code == 404 and client.get(path.replace("/foto/", "/foto/x")).status_code == 404
    monkeypatch.setattr(photo_collage, "compose", lambda refs, **kw: None)
    assert client.get(path).status_code == 404                                                                       # no photo could be read


def test_an_answer_whose_cards_carried_no_photos_is_the_one_text_as_before(conn, who):
    tenant, person, _ = who
    _hotel_only_received(conn, who)
    with conn.cursor() as cur:
        cur.execute("SELECT type FROM outbox WHERE tenant_id = %s AND vendedor_id = %s ORDER BY sort_order, id", (tenant, person))
        assert [r[0] for r in cur.fetchall()] == ["text"]


def test_when_the_portal_showed_no_flight_at_all_the_note_says_the_flights_could_not_be_read_not_that_none_meets_what_was_asked(conn, who):
    """Edgar's package of 2026-10-31: the flight picker came up empty on the portal, and the answer said "Ningún vuelo del portal cumple lo que pediste", which was not true."""
    request = package_request(filters={"baggage": "carry_on"})
    result = portal_quotes.clean_result({"ok": True, "hotels": [{**card("Uno", stars=5, price=5000.0, basis="per_person"), "commission_amount": 300.0}], "flight": [], "flight_options": [], "base_hotel": "Uno"})
    text = portal_quotes.render_messages(request, result)[0]   # the answer the person gets (the three packages)
    assert "No pude leer los vuelos de HotelDO esta vez" in text and "Ningún vuelo del portal cumple" not in text


def _late_buttons(conn, tenant, person):
    with conn.cursor() as cur:
        cur.execute("SELECT status, body, available_at > now() FROM outbox WHERE tenant_id = %s AND vendedor_id = %s AND idempotency_key LIKE 'portal_quote_buttons_late:%%'", (tenant, person))
        return cur.fetchone()


def test_if_the_quotations_never_settle_the_buttons_go_out_after_a_while_for_every_option(conn, who):
    """Edgar, 2026-10-31: the walk of the quotations did not run and no button ever came. A late set (all the options) waits in the outbox and goes out five minutes after the options."""
    tenant, person, _ = who
    reply = _hotel_search_with_followups(conn, who)
    assert len(reply["followups"]) == 3 and _last_buttons(conn, tenant, person) is None
    status, body, in_the_future = _late_buttons(conn, tenant, person)
    assert status == "pending" and in_the_future is True and [b["id"] for b in body["buttons"]] == ["hq:hotel:1", "hq:hotel:2", "hq:hotel:3"]


def test_when_the_quotations_settle_in_time_the_late_buttons_are_cancelled_and_never_doubled(conn, who):
    tenant, person, _ = who
    reply = _hotel_search_with_followups(conn, who)
    for job in map(_decode_fragment, reply["followups"]):
        portal_quotes.receive_result(conn, job["job"], job["token"], {"ok": True, "quote_url": QUOTATION, "total": job["quote"]["total"]}, base_url=BASE)
    assert _late_buttons(conn, tenant, person) is None                                          # cancelled
    with conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM outbox WHERE tenant_id = %s AND vendedor_id = %s AND type = 'buttons'", (tenant, person))
        assert cur.fetchone()[0] == 1


def test_asking_for_carry_on_and_getting_a_fare_that_also_has_the_checked_bag_is_said(conn, who):
    """Edgar's package of 2026-10-31: «solo equipaje de mano» and the flight shown had the checked bag too (its cheapest fare with the carry-on does): the answer says so."""
    request = package_request(filters={"baggage": "carry_on"})
    legs = [{**reference_leg("MEX", "CUN"), "baggage": ["Mochila", "Equipaje de mano", "Equipaje documentado"], "fare_extra": 8175.0}, {**reference_leg("CUN", "MEX", "08:30", "10:04"), "baggage": ["Mochila", "Equipaje de mano", "Equipaje documentado"]}]
    assert portal_packages._luggage_note(request, legs) == ["ℹ️ La tarifa más barata con equipaje de mano ya incluye la maleta documentada."]
    assert portal_packages._luggage_note(package_request(filters={"baggage": "checked"}), legs) == [] and portal_packages._luggage_note(request, [{**legs[0], "fare_extra": 0}]) == []


def test_a_package_option_whose_portal_showed_no_flight_still_gets_its_quotation_job(conn, who):
    """Edgar's package of 2026-10-31 20:35: HotelDO showed no flight, the answer had its three options and NO buttons, because building the quotation job read legs[0] of an empty list."""
    hotel = {"hotel_name": "Medio", "free_cancellation": True, "price_currency": "MXN"}
    request = {"destination": "Cancún", "origin": "Ciudad de México", "checkIn": "2026-12-12", "checkOut": "2026-12-17", "adults": 2, "childAges": []}
    job = portal_packages._quote_job(request, {"hotel": hotel, "legs": [], "total": 10000})
    assert job["quote"]["hotel"] == "Medio" and job["quote"]["legs"] == [] and "fareExtra" not in job["quote"]


def _session_job(conn, who):
    tenant, person, _ = who
    job_id, token = portal_quotes.create_job(conn, tenant, person, {"mode": "session", "portal_host": HOST})
    return tenant, person, job_id, token


COOKIES = [{"name": "sid", "value": "abc123", "domain": HOST, "path": "/", "secure": True, "httpOnly": True, "sameSite": "lax", "expirationDate": 1893456000.5},
           {"name": "pref", "value": "x", "domain": ".e-agencias.com", "path": "/", "secure": False, "httpOnly": False}]


def test_the_session_is_kept_encrypted_never_in_the_job_and_can_be_read_back_by_the_server(conn, who, monkeypatch):
    from cryptography.fernet import Fernet
    from staff_bot_v2 import portal_session
    monkeypatch.setenv(portal_session.KEY_ENV, Fernet.generate_key().decode())
    tenant, person, job_id, token = _session_job(conn, who)
    before = len(outbox(conn, tenant, person))
    assert portal_quotes.receive_result(conn, job_id, token, {"ok": True, "cookies": COOKIES})["status"] == "received"
    with conn.cursor() as cur:
        cur.execute("SELECT blob FROM portal_sessions WHERE tenant_id = %s AND vendedor_id = %s", (tenant, person))
        blob = cur.fetchone()[0]
        cur.execute("SELECT result::text FROM portal_quote_jobs WHERE id = %s", (job_id,))
        job_text = cur.fetchone()[0]
        loaded = portal_session.load(cur, tenant, person, HOST)
    assert "abc123" not in blob and "abc123" not in job_text and '"saved": 2' in job_text          # encrypted at rest; the job keeps only how many
    assert [c["name"] for c in loaded] == ["sid", "pref"] and loaded[0]["value"] == "abc123" and loaded[0]["sameSite"] == "Lax" and loaded[0]["expires"] == 1893456000.5
    assert outbox(conn, tenant, person)[before] == "Listo."


def test_the_probe_of_the_browsers_cookie_api_is_kept_as_names_and_flags_never_values(conn, who, monkeypatch):
    from cryptography.fernet import Fernet
    from staff_bot_v2 import portal_session
    monkeypatch.setenv(portal_session.KEY_ENV, Fernet.generate_key().decode())
    tenant, person, job_id, token = _session_job(conn, who)
    probe = {"ua": "Mozilla/5.0 (iPhone) Orion", "stores": 1, "cookies": [{"how": "domain", "n": "wl_dvc_id", "d": ".e-agencias.com", "h": False, "s": True, "value": "SECRET"}, {"how": "page", "n": "trackeame_cookie"}, "junk", {"n": 5}]}
    portal_quotes.receive_result(conn, job_id, token, {"ok": True, "cookies": COOKIES, "probe": probe})
    with conn.cursor() as cur:
        cur.execute("SELECT result FROM portal_quote_jobs WHERE id = %s", (job_id,))
        result = cur.fetchone()[0]
    assert result["probe"]["ua"].endswith("Orion") and result["probe"]["stores"] == 1
    assert [(c["how"], c["n"], c["h"]) for c in result["probe"]["cookies"]] == [("domain", "wl_dvc_id", False), ("page", "trackeame_cookie", False)]
    assert "SECRET" not in str(result) and "abc123" not in str(result)


def test_without_the_key_nothing_is_stored_and_the_job_stays_open(conn, who, monkeypatch):
    from staff_bot_v2 import portal_session
    monkeypatch.delenv(portal_session.KEY_ENV, raising=False)
    tenant, person, job_id, token = _session_job(conn, who)
    with pytest.raises(PortalQuoteError) as refused:
        portal_quotes.receive_result(conn, job_id, token, {"ok": True, "cookies": COOKIES})
    assert refused.value.status == 503
    with conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM portal_sessions WHERE tenant_id = %s AND vendedor_id = %s", (tenant, person))
        assert cur.fetchone()[0] == 0
        cur.execute("SELECT status FROM portal_quote_jobs WHERE id = %s", (job_id,))
        assert cur.fetchone()[0] == "link_sent"


def test_cookies_of_another_site_or_malformed_are_refused():
    from staff_bot_v2 import portal_session
    for bad in ([], "x", [{"name": "a", "value": "b", "domain": "evil.example", "path": "/"}], [{"name": "", "value": "b", "domain": HOST, "path": "/"}], [{"name": "a", "value": "b" * 5000, "domain": HOST, "path": "/"}], [COOKIES[0]] * 81):
        with pytest.raises(ValueError):
            portal_session.clean_cookies(bad)


def test_the_short_link_of_a_session_job_opens_the_session_payload_the_extension_recognises(conn, who):
    tenant, person, job_id, token = _session_job(conn, who)
    found, reason = portal_quotes.open_payload(conn, f"{job_id}.{token}", BASE)
    assert reason is None and found[0] == HOST
    import base64
    raw = json.loads(base64.urlsafe_b64decode(found[1] + "=" * (-len(found[1]) % 4)))
    assert raw["mode"] == "session" and raw["job"] == job_id and raw["callback"] == f"{BASE}/api/portal-quotes/{job_id}/results"


def test_two_options_that_are_the_same_hotel_get_its_collage_once(conn, who):
    """Edgar's package of 2026-11-01: options 1 and 2 were The Grand Oasis with other flights and its photos came twice."""
    request = package_request()
    cards = [{**card("Uno", stars=5, price=5000.0, basis="per_person"), "commission_amount": 300.0, "photos": PHOTO_IDS[:3]}]
    result = portal_quotes.clean_result({"ok": True, "hotels": cards, "flight": [], "flight_options": [], "base_hotel": "Uno"})
    picks = portal_packages.curate(request, result)
    doubled = [picks[0], {**picks[0]}]                                                           # the same hotel twice: another option with another flight
    from unittest import mock
    with mock.patch.object(portal_packages, "curate", return_value=doubled):
        sets = portal_quotes.photo_sets(request, result)
    assert [(s["number"], s["name"], len(s["refs"])) for s in sets] == [(1, "Uno", 3)]


def test_the_photos_of_the_other_portals_are_kept_only_when_they_match_their_hosts_and_are_sized_for_the_collage():
    xiinbal = "https://cdn.travelconline.com/images/fit-in/2000x0/filters:quality(75):strip_metadata():format(webp)/https%3A%2F%2Fstatic-images.webbeds.com%2F0%2Fimage%2F71880b0f-73c8-427f-9723-2d9ccc510d7e.jpg"
    tinn_main = "https://img.cdnpth.com/media/319888/3a3d4529-d25b-45a1-bc1a-5557d55b7bdc_main.jpg?tx=g_auto,w_255,h_227,c_fill"
    tinn_room = "https://img.cdnpth.com/media/6rIYUNK-7sXTQzGar5Knnfzni9o=/720x480/04/43/29/04432906.jpg"
    dirty = [xiinbal, tinn_main, tinn_room, "https://evil.example/x.jpg", "http://img.cdnpth.com/media/x.jpg", "https://img.cdnpth.com.evil.example/media/x.jpg", PHOTO_IDS[0],
             "https://cdn.travelconline.com/images/fit-in/2000x0/filters:quality(75):strip_metadata():format(webp)/https%3A%2F%2Fevil.example%2Fx.jpg"]
    kept = result_of({**card("Uno", price=9000.0), "photos": dirty})["hotels"][0]["photos"]
    assert kept == [xiinbal.replace("2000x0", "900x0"), tinn_main.split("?")[0] + "?tx=g_auto,w_900,h_600,c_fill", tinn_room, PHOTO_IDS[0]]


def test_the_three_packages_are_three_different_hotels_even_when_one_hotel_wins_two_labels_with_other_flights():
    """Edgar, 2026-11-01: the cheapest and the best were the same hotel with other flights. The cheaper flight has a stop (penalised), the other is direct."""
    one_stop = {**reference_leg(), "stops": "1 Escala"}
    cheap_flight = [one_stop, reference_leg("CUN", "NLU", "08:30", "10:04")]
    direct_flight = [reference_leg(airline="Viva"), reference_leg("CUN", "NLU", "10:34", "11:56", "Viva")]
    hotels = [{**card("H1", stars=4, price=5000.0, basis="per_person"), "commission_amount": 100.0}, {**card("H2", stars=4, price=5100.0, basis="per_person"), "commission_amount": 200.0},
              {**card("H3", stars=4, price=5200.0, basis="per_person"), "commission_amount": 300.0}]
    result = portal_quotes.clean_result({"ok": True, "hotels": hotels, "flight": cheap_flight, "flight_options": [option_of(38621.0, *cheap_flight), option_of(39259.0, *direct_flight)], "base_hotel": "H1"})
    picks = portal_packages.curate(package_request(), result)
    assert [p["hotel"]["hotel_name"] for p in picks] == ["H1", "H2", "H3"] and [p["labels"] for p in picks] == [["cheapest"], ["best"], ["commission"]]




def _six_hotels(**change):
    """Six hotels where the cheapest also has the most commission: it wins all three labels, so without filling the answer would be ONE package."""
    return [{**card(f"H{i}", stars=4, price=5000.0 + 100 * i, basis="per_person"), "commission_amount": 600.0 - 50 * i, **change} for i in range(6)]


def test_an_answer_is_never_just_one_or_two_packages_when_there_are_more_hotels_and_has_five_at_most(conn, who):
    ref = [reference_leg(), reference_leg("CUN", "NLU", "14:00", "15:20")]
    result = portal_quotes.clean_result({"ok": True, "hotels": _six_hotels(), "flight": ref, "flight_options": [option_of(38621.0, *ref)], "base_hotel": "H0"})
    picks = portal_packages.curate(package_request(), result)
    assert len(picks) == portal_packages.PACKAGES_SHOWN == 5 and len({p["hotel"]["hotel_name"] for p in picks}) == 5        # five different hotels
    assert picks[0]["labels"] == ["cheapest", "best", "commission"] and all(p["labels"] == ["also"] for p in picks[1:])    # the first wins everything; the others fill in, best first
    assert [p["hotel"]["hotel_name"] for p in picks[1:]] == ["H1", "H2", "H3", "H4"]
    assert "*2. H1*" in portal_quotes.render_messages(package_request(), result)[0]
    two = portal_quotes.clean_result({"ok": True, "hotels": _six_hotels()[:2], "flight": ref, "flight_options": [option_of(38621.0, *ref)], "base_hotel": "H0"})
    assert len(portal_packages.curate(package_request(), two)) == 2                                                      # only two hotels exist: two packages, not invented ones


def test_what_a_bad_schedule_is_worth_grows_with_the_price_of_the_trip(conn, who):
    """Edgar, 2026-11-02: a fixed 200 pesos weighed nothing next to the price difference between two flights. At 40,000 pesos a flight that is 1,700 dearer but arrives early and comes back in the afternoon beats the one
    that arrives at 4:56 pm and leaves at 8:30 am (10% of the total), which the fixed pesos (800 for two people) would have chosen."""
    bad = [reference_leg(), reference_leg("CUN", "NLU", "08:30", "10:04")]
    good = [reference_leg("NLU", "CUN", "07:00", "09:50"), reference_leg("CUN", "NLU", "14:00", "15:20")]
    hotels = [{**card("H1", stars=4, price=20000.0, basis="per_person"), "commission_amount": 10.0}, {**card("H2", stars=4, price=20100.0, basis="per_person"), "commission_amount": 20.0},
              {**card("H3", stars=4, price=20200.0, basis="per_person"), "commission_amount": 30.0}]
    result = portal_quotes.clean_result({"ok": True, "hotels": hotels, "flight": bad, "flight_options": [option_of(38621.0, *bad), option_of(40321.0, *good)], "base_hotel": "H1"})
    picks = portal_packages.curate(package_request(), result)
    best = next(p for p in picks if "best" in p["labels"])
    assert best["legs"][1]["depart"] == "14:00" and best["legs"][0]["depart"] == "07:00"                                  # the comfortable flight, although it costs 1,700 more
    assert next(p for p in picks if "cheapest" in p["labels"])["legs"][1]["depart"] == "08:30"                            # the cheapest one is still the cheapest


def test_a_hotel_only_answer_and_a_flight_only_answer_also_have_up_to_five_options():
    hotels = [{**card(f"H{i}", stars=4, price=8000.0 + 100 * i), "commission_amount": 900.0 - 50 * i} for i in range(7)]
    picks = portal_packages.curate_hotels(request_for(), result_of(*hotels))
    assert len(picks) == 5 and picks[0]["labels"] == ["cheapest", "best", "commission"] and [p["labels"] for p in picks[1:]] == [["also"]] * 4          # the first wins everything; four more fill in
    assert len(portal_packages.curate_hotels(request_for(), result_of(*hotels[:2]))) == 2                                                          # only two exist: two
    from staff_bot_v2 import portal_flights
    flights = [option_of(4000.0 + 300 * i, reference_leg("MEX", "CUN", f"{8 + i:02d}:00", "12:30"), reference_leg("CUN", "MEX", f"{14 + (i % 4):02d}:00", "17:30")) for i in range(8)]
    request = request_for(mode="flights", origin="Ciudad de Mexico")
    shown = portal_flights.curate(request, portal_quotes.clean_result({"ok": True, "hotels": [], "flight": [], "flights": flights}, "flights"))
    assert len(shown) == portal_flights.FLIGHTS_SHOWN == 5 and len({p["key"] for p in shown}) == 5
    night = [option_of(3000.0, reference_leg("MEX", "CUN", "19:55", "23:07"), reference_leg("CUN", "MEX", "01:25", "02:50")), flights[0]]
    only_day = portal_flights.curate(request, portal_quotes.clean_result({"ok": True, "hotels": [], "flight": [], "flights": night}, "flights"))
    assert [p["total"] for p in only_day] == [4000.0]                                                                                               # the flight that returns at 01:25 is not offered while another exists


# --- a search made in more than one platform (Edgar, 2026-11-02): one ranking, the platform on each option, no photos and no HotelDO link ---

def _xiinbal_payload():
    """Xiinbal's answer in the shape of a package search: the cheapest hotel of all (Barato, also in HotelDO) and one only it has."""
    ref = [reference_leg("MEX", "CUN", "09:05", "12:10", "Viva"), reference_leg("CUN", "MEX", "15:10", "16:40", "Viva")]
    hotels = [{**card("Barato", stars=2, price=4500.0, basis="per_person", cancel=False, board=""), "commission_amount": 300.0}, {**card("Solo Xiinbal", stars=4, price=5300.0, basis="per_person"), "commission_amount": 650.0}]
    return {"ok": True, "hotels": hotels, "flight": ref}


def test_a_result_keeps_the_other_platforms_that_can_be_read_and_drops_the_ones_that_cannot():
    raw = {**package_payload(), "others": {"Xiinbal": _xiinbal_payload(), "Travel Inn": {"ok": False, "reason": "error"}, "Otro Portal": _xiinbal_payload(), "Xiinbal2": "junk"}}
    clean = portal_quotes.clean_result(raw, "packages")
    assert list(clean["others"]) == ["Xiinbal"] and clean["others"]["Xiinbal"]["hotels"]                          # only known platforms, and only the ones that gave hotels
    assert "others" not in portal_quotes.clean_result(package_payload(), "packages")


def test_the_packages_of_several_platforms_are_ranked_together_with_the_platform_on_each(conn, who):
    result = portal_quotes.clean_result({**package_payload(), "others": {"Xiinbal": _xiinbal_payload()}}, "packages")
    picks = portal_packages.curate(package_request(), result)
    cheapest = next(p for p in picks if "cheapest" in p["labels"])
    assert cheapest["hotel"]["hotel_name"] == "Barato" and cheapest["source"] == "Xiinbal" and cheapest["total"] < 9918             # the same hotel is cheaper in Xiinbal: that one is offered
    assert cheapest["also_in"] and cheapest["also_in"][0][0] == "HotelDO"                                                      # and it says it is also in HotelDO
    assert len({portal_packages.hid(p) for p in picks}) == len(picks)                                                          # a hotel never appears twice
    text = portal_packages.render_curated(package_request(), result, picks)
    assert "📍 Xiinbal" in text and "También en HotelDO por $9,918" in text and "📍 HotelDO" in text
    single = portal_packages.render_curated(package_request(), portal_quotes.clean_result(package_payload(), "packages"), portal_packages.curate(package_request(), portal_quotes.clean_result(package_payload(), "packages")))
    assert "📍" not in single                                                                                                   # one platform: no platform line


def test_a_multi_platform_answer_has_no_photos_and_no_hoteldo_quotation_but_still_gives_the_text_for_the_client(conn, who):
    tenant, person, _ = who
    set_link(conn, tenant, "HOTEL DO", f"https://{HOST}/")
    payload = {**package_payload(), "others": {"Xiinbal": _xiinbal_payload()}}
    for hotel in payload["hotels"]:
        hotel["photos"] = ["e81ca247-946d-48da-aa49-7f2973ddbf35"]
    job_id, token = portal_quotes.create_job(conn, tenant, person, package_request())
    portal_quotes.receive_result(conn, job_id, token, payload)
    assert [m for m in outbox(conn, tenant, person) if not isinstance(m, str)] == []                                         # no attachments: the answer is text only
    assert portal_packages.quote_request(conn, tenant, person, 1) == (None, "multi")                                         # nothing to quote ahead and no buttons
    tools = tools_for(conn, who)
    assert "error" in tools.hoteldo_quote_link(1) and tools.verbatim == []                                                  # the model is told there is no HotelDO link
    out = tools.package_text_for_client(1)
    assert out["sent_to_the_person"] and "/q/" not in tools.verbatim[0]["body"] and "Hola, esta es la opción de paquete" in tools.verbatim[0]["body"]


def test_hotel_only_answers_of_several_platforms_are_ranked_together_too():
    hotels = [{**card("Uno", stars=4, price=9000.0), "commission_amount": 900.0}, {**card("Dos", stars=4, price=9500.0), "commission_amount": 800.0}]
    other = {"ok": True, "hotels": [{**card("UNO", stars=4, price=8200.0), "commission_amount": 700.0}, {**card("Tres", stars=4, price=8800.0), "commission_amount": 600.0}], "flight": []}
    result = portal_quotes.clean_result({"ok": True, "hotels": hotels, "flight": [], "others": {"Travel Inn": other}}, "hotels")
    picks = portal_packages.curate_hotels(request_for(), result)
    assert [p["hotel"]["hotel_name"] for p in picks][:1] == ["UNO"] and picks[0]["source"] == "Travel Inn" and picks[0]["also_in"][0][0] == "HotelDO"   # «Uno» and «UNO» are the same hotel
    assert len({portal_packages.hid(p) for p in picks}) == len(picks) == 3
    assert "📍 Travel Inn" in portal_packages.render_curated_hotels(request_for(), result, picks)


# --- «📷 Ver fotos» (Edgar, 2026-11-03)

def test_the_photos_button_is_a_shortcut_with_the_search_it_belongs_to():
    from staff_bot_v2.nodes.shortcuts import Shortcut, resolve_shortcut
    tap = lambda button: resolve_shortcut(text="", button_id=button, pending=None, queue=[], has_files=False)   # noqa: E731
    assert tap("ph:42") == Shortcut("photos", {"job": 42}) and tap("ph:x").route == "stale_button" and tap("ph:").route == "stale_button"


def test_a_tap_on_ver_fotos_goes_through_the_whole_turn_with_no_model_and_sends_the_collages_then_a_line(scene, conn, monkeypatch):   # noqa: F811
    from staff_bot_v2.tests.test_turn import bodies
    monkeypatch.setenv("DOWNLOAD_LINK_SECRET", "a-long-enough-test-secret")
    stale = bodies(scene.say(button="ph:999999"))
    assert stale and portal_prefetch.STALE_BUTTON in stale[0] and scene.model.calls == 0                                   # no such search
    job_id = _received_with_photos(conn, (scene.tenant, scene.person, None))
    answer = bodies(scene.say(button=f"ph:{job_id}"))
    assert answer[-1] == "Esas son las fotos de las opciones." and answer[:-1] == ["", "", ""] and scene.model.calls == 0   # three pictures (no text of their own), then the line
    with conn.cursor() as cur:
        cur.execute("SELECT body FROM outbox WHERE tenant_id = %s AND vendedor_id = %s AND type = 'attachment' ORDER BY sort_order, id", (scene.tenant, scene.person))
        pictures = [r[0] for r in cur.fetchall()]
    assert [p["caption"] for p in pictures] == ["1. Barato", "2. Medio", "3. Caro"] and all("/foto/" in p["url"] for p in pictures)


def test_an_option_without_photos_is_named_when_the_button_is_tapped_and_the_others_still_get_theirs(conn, who, monkeypatch):
    monkeypatch.setenv("DOWNLOAD_LINK_SECRET", "a-long-enough-test-secret")
    tenant, person, _ = who
    job_id, token = portal_quotes.create_job(conn, tenant, person, request_for())
    hotels = [{**card("Barato", stars=3, price=8800.0, cancel=False), "commission_amount": 800.0, "photos": PHOTO_IDS[:2]}, {**card("Medio", stars=4, price=9000.0), "commission_amount": 1500.0},
              {**card("Caro", stars=5, price=20000.0), "commission_amount": 3200.0, "photos": PHOTO_IDS[1:4]}]
    portal_quotes.receive_result(conn, job_id, token, {"ok": True, "hotels": hotels, "flight": []})
    sent, without = portal_quotes.photos_reply(conn, tenant, person, job_id, BASE)
    assert [s["caption"] for s in sent] == ["1. Barato", "3. Caro"] and without == [2]


def test_the_note_that_no_flight_meets_it_is_for_the_options_of_the_platform_that_could_not_confirm_one_not_for_all(monkeypatch):
    """Edgar, 2026-11-03: Travel Inn's flight could not be confirmed, and the header said no flight had carry-on although most options showed it."""
    request = package_request(filters={"baggage": "carry_on"})
    result = portal_quotes.clean_result({"ok": True, "hotels": [{**card("Uno", stars=5, price=5000.0, basis="per_person"), "commission_amount": 300.0}], "flight": [], "flight_options": [], "base_hotel": "Uno"})
    ok = {"hotel": result["hotels"][0], "legs": [], "total": 10000, "adjusted": 10000, "commission": 600, "source": "HotelDO", "labels": ["cheapest"], "reasons": ["x"], "relaxed": False, "multi": True, "also_in": []}
    unsure = {**ok, "source": "Travel Inn", "labels": ["also"], "relaxed": True}
    head, blocks, _ = portal_packages.curated_parts(request, result, [ok, unsure])
    assert not any("Ningún vuelo" in line for line in head) and any("No pude confirmar que este vuelo cumpla" in line for line in blocks[1]) and not any("No pude confirmar" in line for line in blocks[0])
    head_all, blocks_all, _ = portal_packages.curated_parts(request, result, [{**ok, "relaxed": True}, unsure])
    assert any(line.startswith("⚠️") for line in head_all) and not any("No pude confirmar" in line for line in blocks_all[0] + blocks_all[1])   # when it is every option, it is said once at the top (here this result has no flight at all, so the portal's own wording)


def test_a_search_in_several_platforms_says_where_it_looked():
    request = package_request()
    result = portal_quotes.clean_result({"ok": True, "hotels": [card("Uno", stars=5, price=5000.0, basis="per_person")], "flight": [], "flight_options": [], "base_hotel": "Uno", "multi": True})
    assert portal_packages.searched_line(result) is None                                                       # only HotelDO answered: nothing to list
    result["others"] = {"Xiinbal": {"hotels": [1] * 15}, "Travel Inn": {"hotels": [1] * 12}}
    assert portal_packages.searched_line(result) == "Busqué en HotelDO (1 hoteles), Xiinbal (15) y Travel Inn (12)."


# --- the compact layout of the agent's message (Edgar, 2026-11-03)

def test_a_hotels_title_is_its_name_without_the_chain_the_collection_or_the_plan_and_never_longer_than_forty_six_characters():
    from staff_bot_v2 import portal_format as fmt
    assert fmt.short_name("Planet Hollywood Cancun Adult Scene by Royalton, An Autograph Collection All-Inclusive Resort - Adults Only") == "Planet Hollywood Cancun Adult Scene"
    assert fmt.short_name("Emporio Cancún - with Optional All Inclusive") == "Emporio Cancún"
    assert fmt.short_name("InterContinental Presidente Cancun Resort by IHG") == "InterContinental Presidente Cancun Resort"
    assert fmt.short_name("Catalonia Grand Costa Mujeres All Inclusive") == "Catalonia Grand Costa Mujeres"
    assert fmt.short_name("Riu Palace Costa Mujeres") == "Riu Palace Costa Mujeres" and fmt.short_name("Hotel X, Cancún") == "Hotel X, Cancún"      # a cut that would leave less than a name stays whole
    assert len(fmt.short_name("Gran Hotel Extraordinariamente Largo Y Descriptivo De Cancún Zona Hotelera")) <= 47 and fmt.short_name("") == ""


def test_an_option_is_four_groups_with_a_blank_line_between_them_and_the_flight_is_quoted():
    request = package_request()
    result = portal_quotes.clean_result({"ok": True, "hotels": [{**card("Uno", stars=5, price=5000.0, basis="per_person"), "commission_amount": 300.0}], "flight": [], "flight_options": [], "base_hotel": "Uno"})
    legs = [{"airline": "Volaris", "from": "MEX", "to": "CUN", "depart": "10:45", "arrive": "13:57", "stops": "Directo", "days_later": 0, "baggage": ["Mochila"]},
            {"airline": "Volaris", "from": "CUN", "to": "MEX", "depart": "15:20", "arrive": "16:45", "stops": "Directo", "days_later": 0, "baggage": ["Mochila"]}]
    pick = {"hotel": result["hotels"][0], "legs": legs, "total": 10600, "adjusted": 10600, "commission": 600, "source": "Xiinbal", "labels": ["cheapest", "best"], "reasons": ["x"], "relaxed": False, "multi": True, "also_in": [("Travel Inn", 11000)]}
    head, blocks, foot = portal_packages.curated_parts(request, result, [pick])
    assert "\n".join(blocks[0]) == ("*1. Uno*\n_La más barata · La mejor opción_\n\n💰 *$10,600* en total\n🏨 5★ · todo incluido · Calificación 8.0 · Cancelación gratis\n\n"
                                    "✈️ *Volaris* · vuelo directo\n> Ida jue 12 · 10:45 am → 1:57 pm\n> Vuelta mar 17 · 3:20 pm → 4:45 pm\n🎒 Solo mochila\n\n📍 Xiinbal · 🧾 Comisión *$600*\nTambién en Travel Inn por $11,000")


# --- dates the platforms do not publish yet (Edgar's search of 2026-11-03: Dec 2027) ---

def test_a_search_further_ahead_than_the_platforms_publish_is_not_made_and_the_person_is_asked_if_they_meant_the_year_before():
    today = date(2026, 11, 3)
    with pytest.raises(portal_quotes.PortalQuoteError) as error:
        portal_quotes.clean_request({**ASK, "check_in": "2027-12-15", "check_out": "2027-12-20"}, today=today)
    text = str(error.value)
    assert "las plataformas solo publican hasta cierta fecha" in text and "¿Quisiste decir del 15 al 20 de diciembre de 2026?" in text and "2027" in text.split("¿Quisiste")[0]
    with pytest.raises(portal_quotes.PortalQuoteError) as later:   # a year earlier is already past: no guess, only «another date»
        portal_quotes.clean_request({**ASK, "check_in": "2027-10-20", "check_out": "2027-10-25"}, today=date(2026, 11, 3) + timedelta(days=0))
    assert "Dime otra fecha y la busco" in str(later.value) and "¿Quisiste decir" not in str(later.value)   # 20 Oct 2026 is already past (today is 3 Nov 2026): there is no earlier date to offer
    assert portal_quotes.clean_request({**ASK, "check_in": "2027-07-11", "check_out": "2027-07-16"}, today=today)["checkIn"] == "2027-07-11"   # 250 days ahead answered on the portal: allowed


def test_a_search_that_ended_on_the_portals_alternatives_page_is_no_availability_and_says_so_with_the_year_before():
    from staff_bot_v2.portal_runner import Runner
    assert Runner._why({"ok": False, "reason": "wrong_page", "url": "/trip/start/alternatives"}) == "no_availability"
    assert Runner._why({"ok": False, "reason": "wrong_page", "url": "/login"}) == "wrong_page" and Runner._why({"ok": False, "reason": "boom"}) == "error"
    request = request_for(mode="packages", origin="Ciudad de Mexico")
    soon = portal_quotes.clean_result({"ok": False, "reason": "no_availability"}, "packages")
    assert soon["ok"] is False and soon["reason"] == "no_availability" and "no mostró disponibilidad" in portal_quotes.render_result(request, soon)


def test_one_hotel_with_two_spellings_across_platforms_is_one_hotel():
    """Edgar's searches of 2026-11-05: the same hotel was two hotels to the ranking and could fill two of the three options."""
    same = [("Ritz Acapulco All Inclusive", "Ritz Acapulco Hotel All Inclusive"), ("Rio Hotel & Casino", "Rio Hotel & Casino, a Destination by Hyatt Hotel"), ("The Royal Sands Resort & Spa", "Royal Sands Resort y Spa"), ("Grand Oasis Cancún", "Grand Oasis Cancun")]
    for a, b in same:
        assert portal_packages.hid({"hotel": {"hotel_name": a}}) == portal_packages.hid({"hotel": {"hotel_name": b}}), (a, b)
    different = [("Palacio Mundo Imperial Riviera Diamante Acapulco", "Palacio Mundo Imperial All Inclusive Resort"), ("Pierre Mundo Imperial Riviera Diamante Acapulco", "Princess Mundo Imperial Riviera Diamante Acapulco"), ("Rio Hotel & Casino", "Masquerade Tower at Rio Hotel & Casino")]
    for a, b in different:
        assert portal_packages.hid({"hotel": {"hotel_name": a}}) != portal_packages.hid({"hotel": {"hotel_name": b}}), (a, b)
