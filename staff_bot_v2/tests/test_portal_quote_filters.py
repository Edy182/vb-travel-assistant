# -*- coding: utf-8 -*-
"""The filters of a portal search (document 55): which the person can ask for, how code applies them to the cards the browser read, how the message says them, re-filtering the latest result without searching, and the two agent
tools that carry them. Against a real Postgres where the database matters."""
import base64
import itertools
import json
import os
from datetime import date, datetime, timedelta, timezone

import pytest

from staff_bot_v2 import download_links, portal_quotes
from staff_bot_v2.portal_quotes import PortalQuoteError
from staff_bot_v2.tests._factories import make_salesperson, make_tenant

DSN = os.environ.get("STAFF_BOT_DEV_DATABASE_URL")
TODAY = date(2026, 10, 28)
BASE = "https://bot.example.test"
HOST = "ag00098279-hoteldo.e-agencias.com"
_numbers = itertools.count(1)
ASK = {"mode": "hotels", "destination": "Cancún", "origin": None, "check_in": "2026-11-12", "check_out": "2026-11-17", "adults": 2, "child_ages": []}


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
    assert portal_quotes.clean_filters({"min_stars": 5, "all_inclusive": True, "beachfront": False, "free_cancellation": None, "max_total": 40000, "airport": "AICM"}) == {"min_stars": 5, "all_inclusive": True, "max_total": 40000.0}
    assert portal_quotes.clean_filters(None) == {} and portal_quotes.clean_filters({}) == {}


@pytest.mark.parametrize("bad", [{"min_stars": 0}, {"min_stars": 6}, {"min_stars": "5"}, {"min_stars": True}, {"max_total": -1}, {"max_total": "mucho"}, {"min_rating": 11}, "5 estrellas", ["x"]])
def test_a_filter_that_is_not_sound_is_refused(bad):
    with pytest.raises(PortalQuoteError):
        portal_quotes.clean_filters(bad)


def test_the_filters_are_said_in_the_persons_words():
    said = portal_quotes.describe_filters({"min_stars": 5, "all_inclusive": True, "beachfront": True, "max_total": 40000.0, "min_rating": 8.5, "free_cancellation": True})
    assert said == "5 estrellas, todo incluido, frente al mar, hasta $40,000 en total, calificación de 8.5 o más, cancelación gratis"
    assert portal_quotes.describe_filters({"min_stars": 4}) == "4 estrellas o más"


@pytest.mark.parametrize("zone, beachfront", [
    ("Frente al mar, cerca de restaurantes. Cancún", True), ("Junto a la playa. Cancún", True), ("Frente al mar y cercano al ferry. Cancún", True), ("Frente a la playa", True),
    ("Cercano a la playa y restaurantes. Cancún", False), ("Cercano a Playa Delfines. Cancún", False), ("Frente a Centro Comercial La Isla. Cancún", False), ("Cancún, Plaza. A 11.43 km del centro", False), ("", False)])
def test_beachfront_is_told_from_the_cards_own_words_not_from_a_walk_away(zone, beachfront):
    kept, _ = portal_quotes.apply_filters(result_of(card("H", zone=zone))["hotels"], {"beachfront": True}, adults=2, minors=0)
    assert bool(kept) is beachfront


def test_every_filter_must_hold_and_all_inclusive_does_not_include_the_optional_upgrade():
    hotels = result_of(card("Cinco AI", stars=5), card("Cuatro AI", stars=4), card("Cinco opcional", stars=5, board="Todo Incluido (opcional)"), card("Cinco desayuno", stars=5, board="Desayuno"))["hotels"]
    kept, _ = portal_quotes.apply_filters(hotels, {"min_stars": 5, "all_inclusive": True}, adults=2, minors=0)
    assert [h["hotel_name"] for h in kept] == ["Cinco AI"]


def test_the_budget_is_for_the_whole_party_a_package_price_is_per_person_and_minors_skip_that_filter():
    stay = result_of(card("Hotel", price=30000.0))["hotels"]
    package = result_of(card("Paquete", price=17000.0, basis="per_person"))["hotels"]
    assert portal_quotes.apply_filters(stay, {"max_total": 30000}, adults=2, minors=0)[0]
    assert not portal_quotes.apply_filters(stay, {"max_total": 29999}, adults=2, minors=0)[0]
    assert portal_quotes.apply_filters(package, {"max_total": 34000}, adults=2, minors=0)[0]         # 17,000 x 2 adults
    assert not portal_quotes.apply_filters(package, {"max_total": 33999}, adults=2, minors=0)[0]
    kept, notes = portal_quotes.apply_filters(package, {"max_total": 1000}, adults=2, minors=1)
    assert kept and "menores" in notes[0]                                                             # not applied, and said


def test_rating_and_free_cancellation():
    hotels = result_of(card("Alta", rating=9.0), card("Baja", rating=7.0), card("Sin dato", rating="n/a"), card("No cancela", rating=9.5, cancel=False))["hotels"]
    assert [h["hotel_name"] for h in portal_quotes.apply_filters(hotels, {"min_rating": 8}, adults=2, minors=0)[0]] == ["Alta", "No cancela"]
    assert [h["hotel_name"] for h in portal_quotes.apply_filters(hotels, {"free_cancellation": True}, adults=2, minors=0)[0]] == ["Alta", "Baja", "Sin dato"]


def test_the_cards_rating_and_zone_are_kept_and_an_absurd_rating_is_dropped():
    clean = result_of(card("A", rating=8.6, zone="Junto a la playa <b>"), card("B", rating=99))["hotels"]
    assert clean[0]["rating"] == 8.6 and clean[0]["zone"] == "Junto a la playa b" and clean[1]["rating"] is None


# --- the message ---

def test_the_message_says_the_filters_and_how_many_options_meet_them():
    request = request_for(filters={"min_stars": 5, "all_inclusive": True})
    text = portal_quotes.render_result(request, result_of(card("Cinco AI", stars=5, price=20000.0), card("Cuatro AI", stars=4, price=9000.0), card("Cinco desayuno", stars=5, board="Desayuno", price=8000.0)))
    assert "Filtros: 5 estrellas, todo incluido. De 3 opciones, 1 cumplen." in text and "Cinco AI" in text and "Cuatro AI" not in text and "Cinco desayuno" not in text
    none = portal_quotes.render_result(request_for(filters={"min_stars": 5, "beachfront": True}), result_of(card("Sin playa", stars=5, zone="Cercano a la playa")))
    assert "De 1 opciones, 0 cumplen." in none and "Ninguna cumple esos filtros. Dime si quito alguno" in none and "Sin playa" not in none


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
    assert portal_quotes.refine_latest(conn, tenant, person, {"min_stars": 5}) is None                          # nothing received yet
    job_id, token = portal_quotes.create_job(conn, tenant, person, request_for())
    portal_quotes.receive_result(conn, job_id, token, {"ok": True, "hotels": [card("Cinco", stars=5, price=9000.0), card("Tres", stars=3, price=5000.0)], "flight": []})
    text = portal_quotes.refine_latest(conn, tenant, person, {"min_stars": 5})
    assert "Cinco" in text and "Tres" not in text and "De 2 opciones, 1 cumplen" in text
    both = portal_quotes.refine_latest(conn, tenant, person, {})                                                # the filters REPLACE the earlier ones: none shows everything
    assert "Cinco" in both and "Tres" in both and "Filtros" not in both
    assert portal_quotes.refine_latest(conn, tenant, person, {}, now=datetime.now(timezone.utc) + timedelta(hours=7)) is None   # too old: the prices have moved


def test_refining_never_uses_another_persons_search(conn, who):
    tenant, person, _ = who
    other = make_salesperson(conn, tenant)
    job_id, token = portal_quotes.create_job(conn, tenant, other, request_for())
    portal_quotes.receive_result(conn, job_id, token, {"ok": True, "hotels": [card("Ajeno")], "flight": []})
    assert portal_quotes.refine_latest(conn, tenant, person, {}) is None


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


def test_the_request_tool_keeps_the_filters_and_says_what_it_cannot_filter(conn, who):
    tenant, _, _ = who
    set_link(conn, tenant, "HOTEL DO", f"https://{HOST}/")
    tools = tools_for(conn, who)
    out = tools.request_portal_quote("hotels", "Cancún", "2026-11-12", "2026-11-17", 2, filters={"min_stars": 5, "all_inclusive": True, "airport": "AICM"})
    assert out["sent_to_the_person"] and out["not_applied"] == ["airport"]
    with conn.cursor() as cur:
        cur.execute("SELECT request FROM portal_quote_jobs WHERE tenant_id = %s", (tenant,))
        assert cur.fetchone()[0]["filters"] == {"min_stars": 5, "all_inclusive": True}
    said = " ".join(m["body"] for m in tools.verbatim)
    assert "#v=" in said and "Filtros que aplicaré a lo que llegue: 5 estrellas, todo incluido." in said


def test_the_refine_tool_filters_the_latest_result_and_refuses_what_is_not_sound(conn, who):
    tenant, person, _ = who
    tools = tools_for(conn, who)
    assert "error" in tools.refine_portal_quote({"min_stars": 5})                                       # no search with results yet
    job_id, token = portal_quotes.create_job(conn, tenant, person, request_for())
    portal_quotes.receive_result(conn, job_id, token, {"ok": True, "hotels": [card("Cinco", stars=5), card("Tres", stars=3)], "flight": []})
    out = tools.refine_portal_quote({"min_stars": 5, "airline": "Volaris"})
    assert out["sent_to_the_person"] and out["not_applied"] == ["airline"]
    said = " ".join(m["body"] for m in tools.verbatim)
    assert "Cinco" in said and "Tres" not in said
    assert "error" in tools_for(conn, who).refine_portal_quote({"min_stars": 9})


def test_a_second_call_in_the_same_message_sends_no_second_link(conn, who):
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
