# -*- coding: utf-8 -*-
"""Quote searches run in the person's own signed-in portal (document 55): the request, the link, the token, the result and the message, and the web route the browser extension posts to. Against a real Postgres."""
import base64
import itertools
import json
import os
from datetime import date, datetime, timedelta, timezone

import pytest

from staff_bot_v2 import download_links, portal_quotes
from staff_bot_v2.portal_quotes import PortalQuoteError
from staff_bot_v2.storage import LocalDiskStorage
from staff_bot_v2.tests._factories import make_salesperson, make_tenant
from staff_bot_v2.webhook import create_app

DSN = os.environ.get("STAFF_BOT_DEV_DATABASE_URL")
TODAY = date(2026, 10, 28)
BASE = "https://bot.example.test"
_numbers = itertools.count(1)
HOST = "ag00098279-hoteldo.e-agencias.com"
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
    number = f"521551234{next(_numbers):04d}"
    return tenant, make_salesperson(conn, tenant, whatsapp=number), number


def hotel(name="Hotel Uno", price=11905.0, **extra):
    return {"hotel_name": name, "stars": 4, "board": "Todo Incluido", "price_client": price, "price_base": 10000.0, "commission_amount": 1905.0, "price_currency": "MXN",
            "price_basis": "stay_total", "taxes_included": True, "free_cancellation": True, "sponsored": False, **extra}


def outbox(conn, tenant, person):
    with conn.cursor() as cur:
        cur.execute("SELECT destination, type, body, idempotency_key FROM outbox WHERE tenant_id = %s AND vendedor_id = %s ORDER BY id", (tenant, person))
        return cur.fetchall()


def set_link(conn, tenant, name, url):
    with conn.cursor() as cur:
        cur.execute("INSERT INTO portal_links (tenant_id, name, url) VALUES (%s, %s, %s)", (tenant, name, url))
    conn.commit()


def job_status(conn, job_id):
    with conn.cursor() as cur:
        cur.execute("SELECT status, result IS NOT NULL FROM portal_quote_jobs WHERE id = %s", (job_id,))
        return cur.fetchone()


# --- the request ---

def test_a_complete_request_is_rebuilt_in_the_shape_the_extension_reads():
    request = portal_quotes.clean_request(ASK, today=TODAY)
    assert request == {"mode": "hotels", "destination": "Cancún", "origin": "", "checkIn": "2026-11-12", "checkOut": "2026-11-17", "adults": 2, "childAges": [], "portal_query": {"sorting": ["total_price_ascending"]}}


@pytest.mark.parametrize("change, fragment", [
    ({"mode": "other"}, "solo vuelo o paquete"),
    ({"destination": " "}, "destino"),
    ({"mode": "packages", "origin": None}, "salida del vuelo"),
    ({"check_in": "12/11/2026"}, "fechas"),
    ({"check_in": "2026-10-01", "check_out": "2026-10-05"}, "ya pasó"),
    ({"check_out": "2026-11-12"}, "después de la entrada"),
    ({"check_out": "2027-06-01"}, "a lo más 60 noches"),
    ({"adults": 0}, "adultos"),
    ({"adults": "2"}, "adultos"),
    ({"adults": True}, "adultos"),
    ({"child_ages": [30]}, "edades"),
    ({"child_ages": [1, 2, 3, 4, 5, 6, 7]}, "edades"),
])
def test_a_request_that_is_not_sound_says_what_to_fix(change, fragment):
    with pytest.raises(PortalQuoteError, match=fragment):
        portal_quotes.clean_request({**ASK, **change}, today=TODAY)


def test_markup_in_the_destination_is_stripped():
    assert portal_quotes.clean_request({**ASK, "destination": "Can<script>cun"}, today=TODAY)["destination"] == "Canscriptcun"


# --- the franchise's own HotelDO address ---

def test_the_generic_default_is_not_the_agencys_portal_and_the_real_address_is(conn, who):
    tenant, _, _ = who
    set_link(conn, tenant, "HOTEL DO", "https://es-hoteldo.e-agencias.com/")
    assert portal_quotes.hotel_portal_host(conn, tenant) is None          # the generic page every franchise is born with
    set_link(conn, tenant, "HotelDO agencia", f"https://{HOST}/")
    assert portal_quotes.hotel_portal_host(conn, tenant) == HOST


def test_a_hoteldo_link_that_is_not_on_the_portals_domain_is_never_used(conn, who):
    tenant, _, _ = who
    set_link(conn, tenant, "HotelDO", "https://evil.example/e-agencias.com")
    set_link(conn, tenant, "Otro HotelDO", "https://ag1-hoteldo.e-agencias.com.evil.example/")
    assert portal_quotes.hotel_portal_host(conn, tenant) is None


# --- the job, its token and the link ---

def test_the_token_is_returned_once_and_only_its_hash_is_kept(conn, who):
    tenant, person, _ = who
    job_id, token = portal_quotes.create_job(conn, tenant, person, portal_quotes.clean_request(ASK, today=TODAY))
    with conn.cursor() as cur:
        cur.execute("SELECT token_hash, status FROM portal_quote_jobs WHERE id = %s", (job_id,))
        stored, status = cur.fetchone()
    assert token not in stored and len(stored) == 64 and status == "link_sent"


def test_a_person_cannot_have_more_than_five_open_searches(conn, who):
    tenant, person, _ = who
    request = portal_quotes.clean_request(ASK, today=TODAY)
    for _ in range(portal_quotes.MAX_OPEN_JOBS):
        portal_quotes.create_job(conn, tenant, person, request)
    with pytest.raises(PortalQuoteError) as error:
        portal_quotes.create_job(conn, tenant, person, request)
    assert error.value.status == 429


def test_the_link_carries_the_search_the_job_and_where_to_answer_in_its_fragment(conn, who):
    tenant, person, _ = who
    request = portal_quotes.clean_request(ASK, today=TODAY)
    job_id, token = portal_quotes.create_job(conn, tenant, person, request)
    link = portal_quotes.build_link(HOST, job_id, token, request, BASE + "/")
    assert link.startswith(f"https://{HOST}/#v=")
    encoded = link.split("#v=")[1]
    payload = json.loads(base64.urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4)))
    shown = {k: v for k, v in request.items() if k != "portal_query"}   # what the browser needs: the search, and the portal's own parameters under `query`
    assert payload == {**shown, "query": {"sorting": ["total_price_ascending"]}, "job": job_id, "token": token, "callback": f"{BASE}/api/portal-quotes/{job_id}/results", "exp": payload["exp"]}
    assert payload["exp"] > 1_700_000_000                                                       # the moment it stops working (checked against the clock in its own test)


# --- the result ---

def test_a_result_is_stored_once_and_written_to_the_persons_whatsapp(conn, who):
    tenant, person, number = who
    request = portal_quotes.clean_request(ASK, today=TODAY)
    job_id, token = portal_quotes.create_job(conn, tenant, person, request)
    assert portal_quotes.receive_result(conn, job_id, token, {"ok": True, "hotels": [hotel("Caro", 30000), hotel("Barato", 5000)], "flight": []}) == {"status": "received"}
    rows = outbox(conn, tenant, person)
    assert len(rows) == 1 and rows[0][0] == number and rows[0][1] == "text" and [r[3] for r in rows] == [f"portal_quote:{job_id}:0"]       # ONE message: the text for the client comes when they pick a hotel
    text = rows[0][2]["body"]
    assert "*1. La más barata y la mejor opción y la que más te deja*" in text and "💰 $5,000 MXN en total (impuestos incluidos)" in text and "12 al 17 de noviembre de 2026" in text
    assert "*2. Otra buena opción*" in text and "Caro" in text                                        # one hotel wins all three labels (same commission): it is shown once, and the other hotel fills in the second place
    assert "🧾 Tu comisión $1,905 MXN (38 %)" in text and "Dime cuál hotel y te mando el texto para tu cliente." in text and "Abajo va la copia" not in text
    assert job_status(conn, job_id) == ("received", True)
    with pytest.raises(PortalQuoteError) as again:                    # the same token cannot post twice
        portal_quotes.receive_result(conn, job_id, token, {"ok": True, "hotels": [hotel()], "flight": []})
    assert again.value.status == 409 and len(outbox(conn, tenant, person)) == 1


def test_a_wrong_token_or_a_missing_job_is_the_same_404_and_changes_nothing(conn, who):
    tenant, person, _ = who
    job_id, token = portal_quotes.create_job(conn, tenant, person, portal_quotes.clean_request(ASK, today=TODAY))
    for job, secret in ((job_id, "not-the-token"), (job_id, ""), (job_id + 9999, token)):
        with pytest.raises(PortalQuoteError) as error:
            portal_quotes.receive_result(conn, job, secret, {"ok": True, "hotels": [hotel()], "flight": []})
        assert error.value.status == 404
    assert job_status(conn, job_id) == ("link_sent", False) and outbox(conn, tenant, person) == []


def test_a_search_past_its_six_hours_is_refused_and_marked_expired_but_one_of_five_hours_is_answered(conn, who):
    tenant, person, _ = who
    recent_id, recent_token = portal_quotes.create_job(conn, tenant, person, portal_quotes.clean_request(ASK, today=TODAY), now=datetime.now(timezone.utc) - timedelta(hours=5))
    assert portal_quotes.receive_result(conn, recent_id, recent_token, {"ok": True, "hotels": [hotel()], "flight": []}) == {"status": "received"}
    job_id, token = portal_quotes.create_job(conn, tenant, person, portal_quotes.clean_request(ASK, today=TODAY), now=datetime.now(timezone.utc) - timedelta(hours=7))
    with pytest.raises(PortalQuoteError) as error:
        portal_quotes.receive_result(conn, job_id, token, {"ok": True, "hotels": [hotel()], "flight": []})
    assert error.value.status == 410 and job_status(conn, job_id) == ("expired", False) and len(outbox(conn, tenant, person)) == 1   # only the five-hour one was answered


def test_the_link_carries_the_moment_it_stops_working():
    import base64
    import json
    request = portal_quotes.clean_request(ASK, today=TODAY)
    now = datetime(2026, 10, 30, 12, 0, tzinfo=timezone.utc)
    encoded = portal_quotes.build_link("ag.e-agencias.com", 7, "t" * 30, request, "https://bot.example.test", now=now).split("#v=")[1]
    payload = json.loads(base64.urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4)))
    assert payload["exp"] == int((now + timedelta(hours=6)).timestamp()) and payload["job"] == 7


def test_a_failure_reported_by_the_browser_is_told_to_the_person_in_words(conn, who):
    tenant, person, _ = who
    job_id, token = portal_quotes.create_job(conn, tenant, person, portal_quotes.clean_request(ASK, today=TODAY))
    portal_quotes.receive_result(conn, job_id, token, {"ok": False, "reason": "challenge"})
    assert job_status(conn, job_id) == ("failed", True)
    assert "verificación" in outbox(conn, tenant, person)[0][2]["body"]


@pytest.mark.parametrize("bad", [
    {"ok": True, "hotels": []},
    {"ok": True, "hotels": [hotel(price=-1)]},
    {"ok": True, "hotels": [hotel(price_currency="EUR")]},
    {"ok": True, "hotels": [hotel(price_basis="x")]},
    {"ok": True, "hotels": [hotel("")]},
    {"ok": True, "hotels": ["not a hotel"]},
    {"ok": True, "hotels": [hotel(stars=9)]},
    {"ok": True, "hotels": [hotel() for _ in range(portal_quotes.MAX_HOTELS + 1)]},
    {"ok": True, "hotels": [hotel()], "flight": [{"from": "MEX", "to": "CUN", "depart": "9pm", "arrive": "00:32"}]},
    "a string",
])
def test_a_result_that_is_not_sound_is_refused_and_leaves_the_job_open(conn, who, bad):
    tenant, person, _ = who
    job_id, token = portal_quotes.create_job(conn, tenant, person, portal_quotes.clean_request(ASK, today=TODAY))
    with pytest.raises(PortalQuoteError):
        portal_quotes.receive_result(conn, job_id, token, bad)
    assert job_status(conn, job_id) == ("link_sent", False) and outbox(conn, tenant, person) == []


def test_the_portals_text_is_cleaned_and_unknown_fields_are_not_kept():
    clean = portal_quotes.clean_result({"ok": True, "hotels": [hotel("Hotel <b>Uno</b>\x07", surprise="x")], "flight": [], "extra": 1})
    assert clean["hotels"][0]["hotel_name"] == "Hotel bUno/b" and "surprise" not in clean["hotels"][0] and "extra" not in clean


# --- the message ---

def request_for(**change):
    return portal_quotes.clean_request({**ASK, **change}, today=TODAY)


PACKAGE = {"ok": True, "hotels": [hotel("Riu", 17389, price_basis="per_person")], "flight": [
    {"airline": "Aeroméxico", "from": "MEX", "to": "CUN", "depart": "21:00", "arrive": "00:32", "stops": "Directo", "days_later": 1, "baggage": ["Incluye una mochila o bolsa", "No incluye equipaje de mano"]},
    {"airline": "Aeroméxico", "from": "CUN", "to": "NLU", "depart": "10:34", "arrive": "11:56", "stops": "", "days_later": 0, "baggage": ["Incluye una mochila o bolsa", "No incluye equipaje de mano"]}]}


def test_the_full_list_of_a_package_prices_the_party_and_shows_the_flight_as_phrases():
    text = portal_quotes.render_result(request_for(mode="packages", origin="Ciudad de Mexico"), portal_quotes.clean_result(PACKAGE))
    assert "paquete de vuelo y hotel" in text and "💰 $34,778 en total, 2 personas" in text and "🧾 Comisión $3,810" in text
    assert "✈️ *Vuelo incluido en esos precios*\nAeroméxico\nIda jue 12: de 9:00 pm a 12:32 am (+1 día)\nVuelta mar 17: de 10:34 am a 11:56 am" in text
    assert "Ojo: sale de Ciudad de México y regresa a AIFA, Ciudad de México" in text and "🎒 Solo mochila" in text and text.rstrip().endswith("Precio vigente hoy; se confirma al reservar.")
    with_minor = portal_quotes.render_result(request_for(mode="packages", origin="Ciudad de Mexico", child_ages=[5]), portal_quotes.clean_result(PACKAGE))
    assert "💰 $52,167 en total, 3 personas" in with_minor      # the portal's price per person is the party's average: times everybody it is the total


def test_only_the_five_cheapest_are_shown_and_a_hotel_search_has_no_flight_block():
    result = portal_quotes.clean_result({"ok": True, "hotels": [hotel(f"H{i}", 1000 + i) for i in range(8)], "flight": []})
    text = portal_quotes.render_result(request_for(), result)
    assert "*5. H4*" in text and "H5" not in text and "Vuelo" not in text


# --- the web route ---

class Site:
    def __init__(self, conn):
        self.conn = conn
        self.client = create_app(get_conn=lambda: conn, storage=LocalDiskStorage(__import__("tempfile").mkdtemp()), auth_token="twilio-test-auth-token", public_base_url=BASE).test_client()

    def post(self, job_id, token, body, **headers):
        return self.client.post(f"/api/portal-quotes/{job_id}/results", json=body, headers={"Authorization": f"Bearer {token}", **headers})


def test_the_route_takes_the_bearer_token_and_answers_without_cors_headers(conn, who):
    tenant, person, _ = who
    job_id, token = portal_quotes.create_job(conn, tenant, person, portal_quotes.clean_request(ASK, today=TODAY))
    site = Site(conn)
    assert site.post(job_id, "wrong", {"ok": True, "hotels": [hotel()]}).status_code == 404
    reply = site.post(job_id, token, {"ok": True, "hotels": [hotel()], "flight": []})
    assert reply.status_code == 200 and reply.get_json()["status"] == "received" and "Access-Control-Allow-Origin" not in reply.headers
    assert site.post(job_id, token, {"ok": True, "hotels": [hotel()]}).status_code == 409
    assert len(outbox(conn, tenant, person)) == 2                                   # the options, and (the extension did not say its version) the note to update it
    assert "desactualizada" in outbox(conn, tenant, person)[1][2]["body"]


def test_the_route_refuses_a_body_that_is_not_json_or_too_large(conn, who):
    tenant, person, _ = who
    job_id, token = portal_quotes.create_job(conn, tenant, person, portal_quotes.clean_request(ASK, today=TODAY))
    site = Site(conn)
    assert site.client.post(f"/api/portal-quotes/{job_id}/results", data="not json", headers={"Authorization": f"Bearer {token}", "Content-Type": "text/plain"}).status_code == 400
    huge = {"ok": True, "hotels": [hotel()], "pad": "x" * (portal_quotes.MAX_RESULT_BYTES + 10)}
    assert site.post(job_id, token, huge).status_code == 413
    assert job_status(conn, job_id) == ("link_sent", False)


# --- the messages: one for the person (with the commission), one to forward to the client (without it) ---

def test_the_persons_message_shows_the_commission_and_it_is_the_only_message():
    result = portal_quotes.clean_result({"ok": True, "hotels": [hotel("Uno", 20000.0, commission_amount=1000.0, stars=5, free_cancellation=False), hotel("Dos", 20300.0, commission_amount=0.0, rating="9.0"),
                                                               hotel("Tres", 30000.0, commission_amount=5000.0, board="", free_cancellation=False)], "flight": []})
    (agent,) = portal_quotes.render_messages(request_for(), result)
    assert agent.startswith("*Hoteles en Cancún*\n12 al 17 de noviembre de 2026 (5 noches, 2 adultos)")
    assert "*1. La más barata*\nEs la de menor precio.\n💰 $20,000 MXN en total (impuestos incluidos)\n🏨 Uno, 5 estrellas, todo incluido\n🧾 Tu comisión $1,000 MXN (5 %)" in agent
    assert "*2. La mejor opción*\nEl mejor equilibrio entre precio y calidad: cancelación gratis y calificación 9.0.\n💰 $20,300 MXN en total (impuestos incluidos)\n🏨 Dos, 4 estrellas, todo incluido\nCalificación 9.0 y cancelación gratis" in agent
    assert "*3. La que más te deja*\nEs la que deja más comisión.\n💰 $30,000 MXN en total (impuestos incluidos)\n🏨 Tres, 4 estrellas\n🧾 Tu comisión $5,000 MXN (17 %)" in agent
    assert agent.count("Tu comisión") == 2                                                          # no commission line when the portal gave none (Dos)
    assert "★" not in agent and "·" not in agent and agent.rstrip().endswith("Precio vigente hoy; se confirma al reservar.") and "Abajo va la copia" not in agent


def test_a_package_commission_is_per_person_like_its_price_and_a_search_with_no_match_has_nothing_to_forward():
    package = portal_quotes.clean_result({"ok": True, "hotels": [hotel("Riu", 17389.0, price_basis="per_person", commission_amount=4080.0)], "flight": []})
    (agent,) = portal_quotes.render_messages(request_for(mode="packages", origin="Ciudad de Mexico"), package)      # a package search is ONE message: the text for the client comes when they pick one
    assert "💰 $34,778 en total" in agent and "🧾 Comisión $8,160" in agent                                          # 4,080 per person x 2 adults
    none = portal_quotes.render_messages(request_for(filters={"min_stars": 5}), portal_quotes.clean_result({"ok": True, "hotels": [hotel("Cuatro")], "flight": []}))
    assert len(none) == 1 and "Filtros: 5 estrellas." in none[0] and "Ninguna cumple esos filtros" in none[0]


def test_dates_are_written_as_one_range_when_the_month_is_the_same():
    assert portal_quotes._date_range("2026-12-12", "2026-12-17") == "12 al 17 de diciembre de 2026"
    assert portal_quotes._date_range("2026-11-28", "2026-12-03") == "28 de noviembre al 3 de diciembre de 2026"
    assert portal_quotes._date_range("2026-12-28", "2027-01-03") == "28 de diciembre de 2026 al 3 de enero de 2027"


def test_refining_gives_one_message_and_the_note_goes_at_its_end(conn, who):
    tenant, person, _ = who
    job_id, token = portal_quotes.create_job(conn, tenant, person, portal_quotes.clean_request(ASK, today=TODAY))
    portal_quotes.receive_result(conn, job_id, token, {"ok": True, "hotels": [hotel("Cinco", 9000.0, stars=5), hotel("Tres", 5000.0, stars=3)], "flight": []})
    text, _ = portal_quotes.refine_latest(conn, tenant, person, {"min_stars": 5})
    assert portal_quotes.MESSAGE_BREAK not in text and "Tu comisión" in text and "Cinco" in text and "Tres" not in text
