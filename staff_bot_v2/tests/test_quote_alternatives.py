# -*- coding: utf-8 -*-
"""Quotes that are options of the same trip (document 06, «Alternatives of one trip», 2026-10-12). All of it is deterministic code (no model decides anything), so these tests prove the behaviour itself: what is
detected, what is asked, what the answer writes, what a conversion closes and what the reports count. The real model only reads the message that starts the registration, as always."""
import itertools
from datetime import date
from decimal import Decimal

import pytest

from staff_bot_v2 import alternatives, confirm, summaries
from staff_bot_v2.contracts import ALTERNATIVE_CHOSEN_REASON
from staff_bot_v2.nodes.convert_operation import load_quote
from staff_bot_v2.nodes.query_tools import aggregate_summary
from staff_bot_v2.nodes.write_operation import NotReadyError, write_operation
from staff_bot_v2.operation_data import Kind, OperationData
from staff_bot_v2.registration import propose_conversion, registration_executor
from staff_bot_v2.tests._factories import make_salesperson, make_tenant
from staff_bot_v2.tests.test_convert_quote import quote
from staff_bot_v2.tests.test_panel_api import panel  # noqa: F401
from staff_bot_v2.tests.test_query_tools import user_of
from staff_bot_v2.tests.test_register_flow import FULL, MESSAGE, conn, link_secret, operations, proposal_button, reading, scene  # noqa: F401
from staff_bot_v2.tests.test_turn import bodies, route

CLIENT = "Julián Rivas Carmona"
_FOLIOS = itertools.count(700000)   # apart from the factory's own folios: a folio is unique per franchise
TODAY = date(2026, 10, 12)


@pytest.fixture()
def on(monkeypatch):
    monkeypatch.setenv(alternatives.ENV_FLAG, "1")


def option_button(sent, label):
    for _, body in sent:
        for button in body.get("buttons", []):
            if button["label"].startswith(label):
                return button["id"]
    raise AssertionError(f"no button {label!r} in {sent}")


def another_option_for_the_same_client(conn, tenant, owner, client_id, *, destination="Cancún", supplier="Otro Mayorista", price="52000", departure=date(2026, 12, 20), status="active", alternative_of=None, reason=None):
    """A quote hung from an EXISTING client (the factory makes a new client every time)."""
    with conn.cursor() as cur:
        cur.execute("INSERT INTO operations (tenant_id, folio_number, type, status, client_id, vendedor_id, destination, quote_date, departure_date, return_date, quoted_price, supplier_name, adults, currency, alternative_of, closure_reason) "
                    "VALUES (%s, %s, 'quote', %s, %s, %s, %s, '2026-09-02', %s, %s, %s, %s, 2, 'MXN', %s, %s) RETURNING id",
                    (tenant, next(_FOLIOS), status, client_id, owner, destination, departure, date(2026, 12, 27), price, supplier, alternative_of, reason))
        (operation_id,) = cur.fetchone()
    conn.commit()
    return operation_id


def ids(scene):
    return [row[0] for row in scene.rows("SELECT id FROM operations WHERE tenant_id = %s ORDER BY id")]


def client_of(conn, operation_id):
    with conn.cursor() as cur:
        cur.execute("SELECT client_id FROM operations WHERE id = %s", (operation_id,))
        return cur.fetchone()[0]


def facts(conn, operation_id):
    with conn.cursor() as cur:
        cur.execute("SELECT type, status, closure_reason, closure_detail, alternative_of FROM operations WHERE id = %s", (operation_id,))
        return cur.fetchone()


def history(conn, operation_id, action):
    with conn.cursor() as cur:
        cur.execute("SELECT field, before, after FROM history WHERE entity = 'operation' AND entity_id = %s AND action = %s ORDER BY id", (operation_id, action))
        return cur.fetchall()


def data_for(destination="Cancún", supplier="Mayoreo Sol", price="48000", departure=date(2026, 12, 20), **more):
    return OperationData(kind=Kind.QUOTE, primary_passenger=CLIENT, destination=destination, departure_date=departure, return_date=date(2026, 12, 27), price=Decimal(price), currency="MXN",
                         supplier_name=supplier, adults=2, operation_date=date(2026, 9, 10), **more)


# ---------------- detection ----------------

def test_the_same_client_and_destination_is_found_whatever_the_date_and_a_plain_repeat_is_not(conn):
    tenant = make_tenant(conn)
    person = make_salesperson(conn, tenant)
    first = quote(conn, tenant, person, CLIENT, "Cancún", supplier_name="Otro Mayorista", price="52000")
    found = alternatives.find_alternatives(conn, tenant, data_for(departure=date(2027, 2, 14)))
    assert [(a.operation_id, a.group_id) for a in found] == [(first, first)]                          # the dates changed: still found
    assert [a.operation_id for a in alternatives.find_alternatives(conn, tenant, data_for(destination="CANCUN"))] == [first]   # accents and case do not matter
    assert alternatives.find_alternatives(conn, tenant, data_for(destination="Tulum")) == []
    assert alternatives.find_alternatives(conn, tenant, data_for(destination="Playa del Carmen")) == []                 # another place
    assert [a.operation_id for a in alternatives.find_alternatives(conn, tenant, data_for(destination="Cancún, Quintana Roo"))] == [first]   # the supplier writes the place more fully: still the same trip
    repeat = quote(conn, tenant, person, CLIENT, "Playa del Carmen", supplier_name="Mayoreo Sol", price="48000")
    assert alternatives.find_alternatives(conn, tenant, data_for(destination="Playa del Carmen")) == [] and repeat   # same date, supplier and price: a repeat (REG-07 warns), not an option


def test_what_is_not_an_open_quote_of_that_client_is_not_found_and_a_restricted_person_sees_only_their_own(conn):
    tenant = make_tenant(conn)
    me, colleague = make_salesperson(conn, tenant), make_salesperson(conn, tenant)
    quote(conn, tenant, me, CLIENT, "Cancún", kind="sale")                                            # a sale
    quote(conn, tenant, me, CLIENT, "Cancún", status="lost")                                          # a closed quote
    quote(conn, tenant, me, "Otra Persona Distinta", "Cancún")                                        # another client
    assert alternatives.find_alternatives(conn, tenant, data_for()) == []
    theirs = quote(conn, tenant, colleague, CLIENT, "Cancún", supplier_name="Otro Mayorista")
    assert [a.operation_id for a in alternatives.find_alternatives(conn, tenant, data_for())] == [theirs]
    assert alternatives.find_alternatives(conn, tenant, data_for(), only_person=me) == []              # a person who sees only their own is not offered a colleague's quote (document 44)
    other = make_tenant(conn)
    assert alternatives.find_alternatives(conn, other, data_for()) == []                               # another franchise never


# ---------------- the question at registration ----------------

def a_registration_with_an_existing_quote(scene, **existing):
    first = quote(scene.conn, scene.tenant, scene.person, CLIENT, "Cancún", supplier_name="Otro Mayorista", price="52000", **existing)
    scene.model.will(route(1), reading(**FULL))
    return first, scene.say(MESSAGE)


def test_off_by_default_nothing_is_asked_and_the_repeat_warning_is_the_old_one(scene):
    first, proposed = a_registration_with_an_existing_quote(scene)
    assert not alternatives.enabled() and "otra opción" not in bodies(proposed)[0] and "Ojo: ya hay una cotización" in bodies(proposed)[0]


def test_a_new_quote_for_the_same_client_and_destination_is_asked_about_and_the_answer_links_it(on, scene):
    first, asked = a_registration_with_an_existing_quote(scene)
    body = bodies(asked)[0]
    assert "para ese mismo viaje, como otra opción más, o es otro viaje distinto" in body and f"(referencia" in body and "20 dic 2026" in body
    assert [b["label"] for _, m in asked for b in m.get("buttons", [])] == ["Sí, mismo viaje", "No, otro viaje"]
    assert len(operations(scene)) == 1                                                                # nothing was written
    proposed = scene.say(button=option_button(asked, "Sí, mismo viaje"))
    assert "Se guarda como otra opción del mismo viaje" in bodies(proposed)[0] and "Ojo: ya hay" not in bodies(proposed)[0]
    scene.say(button=proposal_button(proposed, "ok"))
    new = ids(scene)[-1]
    assert facts(scene.conn, new)[4] == first and facts(scene.conn, first)[4] is None                 # the new one points to the root
    assert history(scene.conn, new, "alternative_answer") == [("alternative_of", None, "alternative")]


def test_a_trip_of_its_own_is_registered_alone_and_the_answer_is_kept(on, scene):
    first, asked = a_registration_with_an_existing_quote(scene)
    proposed = scene.say(button=option_button(asked, "No, otro viaje"))
    assert "Se guarda como otra opción" not in bodies(proposed)[0] and "Ojo: ya hay una cotización" in bodies(proposed)[0]   # same date: the repeat warning is still there
    scene.say(button=proposal_button(proposed, "ok"))
    new = ids(scene)[-1]
    assert facts(scene.conn, new)[4] is None and history(scene.conn, new, "alternative_answer") == [("alternative_of", None, "separate")]


def test_the_dates_changed_is_still_asked_and_says_the_date_of_the_old_quote(on, scene):
    first = quote(scene.conn, scene.tenant, scene.person, CLIENT, "Cancún", supplier_name="Otro Mayorista", price="52000")
    with scene.conn.cursor() as cur:
        cur.execute("UPDATE operations SET departure_date = '2027-01-10', return_date = '2027-01-17' WHERE id = %s", (first,))
    scene.conn.commit()
    scene.model.will(route(1), reading(**FULL))
    asked = scene.say(MESSAGE)
    assert "ese mismo viaje" in bodies(asked)[0] and "10 ene 2027" in bodies(asked)[0]


def test_a_plain_repeat_gets_the_repeat_warning_and_not_the_question(on, scene):
    first = quote(scene.conn, scene.tenant, scene.person, CLIENT, "Cancún", supplier_name="Mayoreo Sol", price="48000")
    scene.model.will(route(1), reading(**FULL))
    proposed = scene.say(MESSAGE)
    assert "otra opción" not in bodies(proposed)[0] and "Ojo: ya hay una cotización" in bodies(proposed)[0]


def test_a_sale_is_never_asked_about_and_no_open_quote_means_no_question(on, scene):
    quote(scene.conn, scene.tenant, scene.person, CLIENT, "Cancún", kind="sale", supplier_name="Otro Mayorista", price="52000")
    scene.model.will(route(1), reading(**FULL))
    proposed = scene.say(MESSAGE)
    assert "otra opción" not in bodies(proposed)[0]


def test_the_write_refuses_an_option_of_another_franchises_operation(conn):
    tenant, other = make_tenant(conn), make_tenant(conn)
    person = make_salesperson(conn, tenant)
    foreign = quote(conn, other, make_salesperson(conn, other), CLIENT, "Cancún")
    with pytest.raises(NotReadyError, match="not an operation of this franchise"):
        write_operation(conn, tenant, person, data_for(alternative_of=foreign, commission=Decimal("3000")), today=TODAY)      # complete, so the refusal is the foreign operation and not the missing commission


# ---------------- the conversion closes the other options ----------------

def a_trip_with_two_options(conn, tenant, owner, *, second_owner=None):
    root = quote(conn, tenant, owner, CLIENT, "Cancún", supplier_name="Mayoreo Sol", price="48000")
    option = another_option_for_the_same_client(conn, tenant, second_owner or owner, client_of(conn, root), alternative_of=root)
    return root, option


def conversion_data(conn, tenant, operation_id):
    loaded = load_quote(conn, tenant, operation_id)
    return loaded, loaded.data.with_(currency="MXN", commission=Decimal("4000"), commission_currency="MXN", payment_due_date=date(2026, 11, 20), operation_date=TODAY, supplier_name="Mayoreo Sol")


def convert(conn, tenant, person, operation_id, *, is_owner=False):
    loaded, data = conversion_data(conn, tenant, operation_id)
    proposal, messages = propose_conversion(conn, tenant, person, data, quote=loaded, today=TODAY, is_owner=is_owner)
    summary = messages[0].body
    result = confirm.confirm(conn, tenant, person, proposal.id, registration_executor(tenant, person, today=TODAY, is_owner=is_owner))
    return summary, result.result


def test_off_by_default_converting_one_option_closes_nothing(conn):
    tenant = make_tenant(conn)
    person = make_salesperson(conn, tenant)
    root, option = a_trip_with_two_options(conn, tenant, person)
    summary, result = convert(conn, tenant, person, option)
    assert "otras opciones" not in summary and not result["closed_options"] and facts(conn, root)[:2] == ("quote", "active")


def test_choosing_one_option_closes_the_others_as_not_chosen_and_says_so_before_and_after(on, conn):
    tenant = make_tenant(conn)
    person = make_salesperson(conn, tenant)
    root, option = a_trip_with_two_options(conn, tenant, person)
    with conn.cursor() as cur:
        cur.execute("SELECT folio_number FROM operations WHERE id = %s", (root,))
        root_folio = cur.fetchone()[0]
    summary, result = convert(conn, tenant, person, option)
    assert f"Al convertirla se cierran las otras opciones del viaje (referencia {root_folio})" in summary
    assert result["closed_options"] == [root_folio] and result["kept_options"] == []
    assert facts(conn, option)[:2] == ("sale", "active")
    kind, status, reason, detail, _ = facts(conn, root)
    assert (kind, status, reason) == ("quote", "lost", ALTERNATIVE_CHOSEN_REASON) and "referencia" in detail
    assert history(conn, root, "closed_option") == [("status", "active", "lost"), ("closure_reason", None, ALTERNATIVE_CHOSEN_REASON)]


def test_an_option_of_someone_else_stays_open_unless_the_franchise_owner_converts(on, conn):
    tenant = make_tenant(conn)
    me, colleague = make_salesperson(conn, tenant), make_salesperson(conn, tenant)
    root, option = a_trip_with_two_options(conn, tenant, colleague, second_owner=me)               # the root is the colleague's, the option is mine
    summary, result = convert(conn, tenant, me, option)
    assert "Quedan abiertas referencia" in summary and result["closed_options"] == [] and len(result["kept_options"]) == 1
    assert facts(conn, root)[:2] == ("quote", "active")
    root2, option2 = a_trip_with_two_options(conn, tenant, colleague, second_owner=me)
    _, result2 = convert(conn, tenant, me, option2, is_owner=True)                                 # the franchise owner may close anyone's
    assert len(result2["closed_options"]) == 1 and facts(conn, root2)[1] == "lost"


def test_a_quote_with_no_options_converts_as_always(on, conn):
    tenant = make_tenant(conn)
    person = make_salesperson(conn, tenant)
    alone = quote(conn, tenant, person, "Sin Opciones Mas", "Tulum")
    summary, result = convert(conn, tenant, person, alone)
    assert "otras opciones" not in summary and result["closed_options"] == [] and facts(conn, alone)[0] == "sale"


# ---------------- the reports count a trip once ----------------

def test_the_report_counts_a_trip_with_two_open_options_once_and_leaves_out_the_option_not_chosen(panel):
    root, option = a_trip_with_two_options(panel.conn, panel.tenant, panel.person)                  # two open options of one trip
    chosen = quote(panel.conn, panel.tenant, panel.person, "Otra Persona Aparte", "Roma", kind="sale")
    not_chosen = another_option_for_the_same_client(panel.conn, panel.tenant, panel.person, client_of(panel.conn, chosen), destination="Roma", status="lost", reason=ALTERNATIVE_CHOSEN_REASON)
    real_lost = quote(panel.conn, panel.tenant, panel.person, "Perdida De Verdad", "Oaxaca", status="lost")
    data = panel.login().get("/api/crm/reportes").json
    assert {r["estatus"]: r["n"] for r in data["por_estatus"]} == {"vendida": 1, "cotizada": 1, "perdida": 1}   # the trip counts once; the option that was not chosen is not a lost sale
    assert all(row["motivo"] != ALTERNATIVE_CHOSEN_REASON for row in data["motivos"])
    assert option and real_lost and not_chosen


def test_the_trips_list_marks_the_options_the_reports_hide(panel):
    root, option = a_trip_with_two_options(panel.conn, panel.tenant, panel.person)
    rows = {r["id"]: r for r in panel.login().get("/api/crm/ventas").json["ventas"]}
    assert rows[root]["opcion_oculta"] is True and rows[option]["opcion_oculta"] is False             # the latest option is the one that counts
    alone = quote(panel.conn, panel.tenant, panel.person, "Sin Opciones Hoy", "Tulum")
    rows = {r["id"]: r for r in panel.login().get("/api/crm/ventas").json["ventas"]}
    assert rows[root]["grupo_viaje"] == rows[option]["grupo_viaje"] == root and rows[alone]["grupo_viaje"] == alone   # the options share the trip; a quote alone is its own


def test_the_conversion_rate_counts_a_trip_once(on, conn):
    tenant = make_tenant(conn)
    person = make_salesperson(conn, tenant)
    root, option = a_trip_with_two_options(conn, tenant, person)
    convert(conn, tenant, person, option)                                                           # the trip was won: 1 sale; the other option is closed as not chosen
    out = aggregate_summary(conn, user_of(tenant, person), "conversion", date_from=date(2026, 9, 1), date_to=date(2026, 9, 30), today=TODAY)   # the quotes were made in September
    assert (out["quotes_made"], out["converted"], out["lost"], out["rate_percent"]) == (1, 1, 0, 100)


# ---------------- the database ----------------

def test_the_new_reason_is_accepted_and_an_invented_one_is_still_refused(conn):
    tenant = make_tenant(conn)
    person = make_salesperson(conn, tenant)
    lost = quote(conn, tenant, person, "Cierre Uno", "Tulum", status="lost")
    with conn.cursor() as cur:
        cur.execute("UPDATE operations SET closure_reason = %s WHERE id = %s", (ALTERNATIVE_CHOSEN_REASON, lost))
        with pytest.raises(Exception):
            cur.execute("UPDATE operations SET closure_reason = 'Se fue a la playa' WHERE id = %s", (lost,))
    conn.rollback()


def test_the_new_reason_is_not_one_the_person_or_the_model_can_choose():
    from staff_bot_v2.contracts import ClosureReason
    assert ALTERNATIVE_CHOSEN_REASON not in {r.value for r in ClosureReason}


# ---------------- the wording ----------------

def test_the_summary_says_it_is_another_option_and_what_a_conversion_closes():
    text = summaries.operation_summary(data_for(), today=TODAY, alternative={"folio_number": 7})
    assert "Se guarda como otra opción del mismo viaje de la referencia 7." in text
    converting = summaries.operation_summary(data_for().with_(kind=Kind.SALE, commission=Decimal("1"), payment_due_date=date(2026, 11, 20)), today=TODAY,
                                             conversion={"folio_number": 9, "quoted_price": None, "closing": [7, 8], "staying": [10]})
    assert "se cierran las otras opciones del viaje (referencias 7 y 8)" in converting and "Quedan abiertas referencia 10: son de otra persona." in converting


def test_the_question_which_quote_to_convert_tells_two_options_of_one_trip_apart_by_folio_and_supplier(conn):
    from staff_bot_v2.nodes.convert_operation import find_convertible_quotes
    from staff_bot_v2.register_flow import ask_which_quote
    tenant = make_tenant(conn)
    person = make_salesperson(conn, tenant)
    root, option = a_trip_with_two_options(conn, tenant, person)
    found = find_convertible_quotes(conn, tenant, "Julián Rivas")
    assert {q.id for q in found} == {root, option} and all(q.folio_number for q in found)
    user = {"tenant_id": tenant, "salesperson_id": person, "name": "x", "role": "salesperson", "timezone": "America/Mexico_City", "permissions": {}}
    sent = ask_which_quote(conn, user, found, "Julián aceptó")["output"]
    shown = str(sent)
    assert "referencia" in shown and "Mayoreo Sol" in shown and "Otro Mayorista" in shown            # the two rows are not identical any more


# ---------------- a price that was read but not as a total (2026-10-12, Edgar's chat) ----------------

def per_person_reading():
    return reading(**{**FULL, "price_basis": "per_person"})


def test_a_price_read_per_person_is_asked_with_its_amount_and_two_buttons_and_nothing_is_written(scene):
    scene.model.will(route(1), per_person_reading())
    asked = scene.say(MESSAGE)
    body = bodies(asked)[0]
    assert "Leí $48,000" in body and "¿Es el total del viaje, o es por persona?" in body
    assert [b["label"] for _, m in asked for b in m.get("buttons", [])] == ["Es el total", "Es por persona"]
    assert len(operations(scene)) == 0


def test_the_tap_on_it_is_the_total_proposes_with_that_price(scene):
    scene.model.will(route(1), per_person_reading())
    asked = scene.say(MESSAGE)
    proposed = scene.say(button=option_button(asked, "Es el total"))
    assert "Precio: $48,000" in bodies(proposed)[0] and "¿La registro así?" in bodies(proposed)[0]


def test_the_tap_on_per_person_asks_the_total_saying_so(scene):
    scene.model.will(route(1), per_person_reading())
    asked = scene.say(MESSAGE)
    again = scene.say(button=option_button(asked, "Es por persona"))
    assert "Ese precio es por persona ($48,000 MXN). Dime el total del viaje, para todos los pasajeros." in bodies(again)[0]
    assert len(operations(scene)) == 0


def test_words_instead_of_a_tap_are_the_answer_about_the_price_and_are_read_like_any_other(scene):
    from staff_bot_v2.contracts import AnswersPending as AP
    from staff_bot_v2.tests.test_register_flow import got
    from staff_bot_v2.nodes.choose_option import OptionChoice
    scene.model.will(route(1), per_person_reading())
    scene.say(MESSAGE)
    # The generic option reader runs first on a typed reply no option matches (always on since 2026-10-18); it declines a reply that gives a figure of its own (rule 5 of its prompt, 4/4 with the real model), and the
    # price reader takes it. Before that rule it picked «Es el total» and the price read from the page replaced the one typed.
    scene.model.will(route(answers=AP.YES), OptionChoice(option_number=None, decisive_words=None), reading(price=got("96000", "96 mil en total"), price_basis="total"))
    proposed = scene.say("96 mil en total")
    assert "Precio: $96,000" in bodies(proposed)[0] and "¿La registro así?" in bodies(proposed)[0]


# ---------------- an identical quote is never excused by «another option» (2026-10-16, Diego Vaca) ----------------

def test_a_quote_identical_to_one_of_the_trip_is_warned_about_even_when_it_is_linked_as_another_option(on, scene):
    """The real case: the trip had folio 7 and folio 8 (a different option). The new quote was exactly folio 7. The bot asked «same trip?» about the newest (referencia 8), the person said yes, and the repeat warning, skipped
    for an option, never showed: it was confirmed as folio 9."""
    twin = quote(scene.conn, scene.tenant, scene.person, CLIENT, "Cancún", supplier_name="Mayoreo Sol", price="48000")           # exactly what the message says
    quote(scene.conn, scene.tenant, scene.person, CLIENT, "Cancún", supplier_name="Otro Mayorista", price="52000")              # the newest: another option
    scene.model.will(route(1), reading(**FULL))
    asked = scene.say(MESSAGE)
    assert "otra opción más" in bodies(asked)[0]
    proposed = scene.say(button=option_button(asked, "Sí, mismo viaje"))
    body = bodies(proposed)[0]
    assert "Se guarda como otra opción del mismo viaje" in body and "Ojo: ya tienes esta misma cotización" in body and f"(referencia {facts_folio(scene.conn, twin)})" in body


def facts_folio(conn, operation_id):
    with conn.cursor() as cur:
        cur.execute("SELECT folio_number FROM operations WHERE id = %s", (operation_id,))
        return cur.fetchone()[0]


def test_an_option_that_is_not_identical_to_any_is_not_warned_about(on, scene):
    first, asked = a_registration_with_an_existing_quote(scene)
    proposed = scene.say(button=option_button(asked, "Sí, mismo viaje"))
    assert "Ojo: ya tienes" not in bodies(proposed)[0] and "Ojo: ya hay" not in bodies(proposed)[0]


def test_find_identical_needs_the_same_supplier_price_and_departure(conn):
    tenant = make_tenant(conn)
    owner = make_salesperson(conn, tenant)
    quote(conn, tenant, owner, CLIENT, "Cancún", supplier_name="Mayoreo Sol", price="48000")
    assert alternatives.find_identical(conn, tenant, data_for()) is not None
    assert alternatives.find_identical(conn, tenant, data_for(price="49000")) is None
    assert alternatives.find_identical(conn, tenant, data_for(supplier="Otro Mayorista")) is None
    assert alternatives.find_identical(conn, tenant, data_for(departure=date(2026, 12, 21))) is None


def test_the_summary_of_a_conversion_says_how_old_the_stored_quote_is(conn):
    tenant = make_tenant(conn)
    person = make_salesperson(conn, tenant, owner=True)
    old = quote(conn, tenant, person, CLIENT, "Cancún", supplier_name="Mayoreo Sol", price="48000")           # the factory's quote date is 2026-09-01
    summary, _ = convert(conn, tenant, person, old, is_owner=True)
    assert "Cotizada hace 41 días: confirma con el proveedor que el precio sigue igual." in summary
    conn.execute("UPDATE operations SET quote_date = %s WHERE id = %s", (TODAY, old))                      # a quote made today: nothing to say
    conn.commit()
    fresh = quote(conn, tenant, person, "Marisol Ruiz Torres", "Cancún", supplier_name="Mayoreo Sol", price="30000")
    conn.execute("UPDATE operations SET quote_date = %s WHERE id = %s", (TODAY, fresh))
    conn.commit()
    summary_fresh, _ = convert(conn, tenant, person, fresh, is_owner=True)
    assert "Cotizada hace" not in summary_fresh
