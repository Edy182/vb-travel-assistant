# -*- coding: utf-8 -*-
"""Converting a quote into a sale (request 3; CNV-01 to CNV-03, REG-02, document 14 decision 5). The data half against a real Postgres, then whole conversations through the
parent graph with a fake model."""
import os
import threading
from datetime import date
from decimal import Decimal

import pytest

from staff_bot_v2.tests._factories import grant_permissions
from staff_bot_v2.contracts import AnswersPending as AP
from staff_bot_v2.nodes.classify_request import ClassifyRequestOutput
from staff_bot_v2.nodes.convert_operation import (ConversionConflict, can_convert, convert_quote, find_convertible_quotes, load_quote)
from staff_bot_v2.nodes.write_operation import NotReadyError
from staff_bot_v2.operation_data import Field, Kind, OperationData, missing
from staff_bot_v2.tests._factories import make_salesperson, make_tenant
from staff_bot_v2.tests.test_register_flow import bodies, conn, got, link_secret, proposal_button, reading, scene, supplier  # noqa: F401
from staff_bot_v2.tests.test_turn import route

DSN = os.environ.get("STAFF_BOT_DEV_DATABASE_URL")
TODAY = date(2026, 9, 29)
_folio = iter(range(1, 10_000))


def quote(conn, tenant, owner, client="Julián Rivas Carmona", destination="Cancún", *, status="active", price="48000", commission=None, due=None,
          supplier_name="Mayoreo Sol", supplier_id=None, kind="quote", phone=None):
    """A quote (or a sale, or a lost quote) as registration leaves it. A sale needs what the table's CHECK demands: a directory supplier, a commission, a deadline."""
    with conn.cursor() as cur:
        if kind == "sale":
            cur.execute("INSERT INTO suppliers (tenant_id, name, normalized_name) VALUES (%s, %s, %s) ON CONFLICT DO NOTHING", (tenant, supplier_name, supplier_name.lower()))
            cur.execute("SELECT id FROM suppliers WHERE tenant_id = %s AND normalized_name = %s", (tenant, supplier_name.lower()))
            supplier_id, commission, due = cur.fetchone()[0], commission or "1", due or date(2026, 11, 1)
        cur.execute("INSERT INTO clients (tenant_id, name, phone_e164) VALUES (%s, %s, %s) RETURNING id", (tenant, client, phone))
        client_id = cur.fetchone()[0]
        cur.execute(
            "INSERT INTO operations (tenant_id, folio_number, type, status, client_id, vendedor_id, destination, quote_date, departure_date, return_date, quoted_price, "
            "commission, payment_due_date, supplier_id, supplier_name, adults, sale_price, sale_date, currency, closure_reason) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, '2026-09-01', '2026-12-20', '2026-12-27', %s, %s, %s, %s, %s, 2, %s, %s, 'MXN', %s) RETURNING id",
            (tenant, next(_folio), kind, status, client_id, owner, destination, price, commission, due, supplier_id, supplier_name,
             price if kind == "sale" else None, "2026-09-10" if kind == "sale" else None, "Desistió" if status == "lost" else None))
        operation_id = cur.fetchone()[0]
    conn.commit()
    return operation_id


def row(conn, operation_id):
    with conn.cursor() as cur:
        cur.execute("SELECT type, status, quoted_price, sale_price, quote_date, sale_date, commission, currency, supplier_id, supplier_name, payment_due_date, version, "
                    "folio_number, client_id FROM operations WHERE id = %s", (operation_id,))
        found = cur.fetchone()
    conn.commit()
    return found


@pytest.fixture()
def who(conn):
    tenant = make_tenant(conn)
    return tenant, make_salesperson(conn, tenant)


def sale_data(loaded, **kw):
    return loaded.data.with_(**{"currency": "MXN", "commission": Decimal("3000"), "payment_due_date": date(2026, 11, 30), **kw})


# --- finding the quote ---

def test_only_open_quotes_of_the_franchise_whose_client_or_destination_looks_like_the_reference_are_offered(conn, who):
    tenant, person = who
    julian = quote(conn, tenant, person)
    quote(conn, tenant, person, "Ana Duarte Ruiz", "Oaxaca")
    quote(conn, tenant, person, "Julián Pérez Roa", "Japón", kind="sale")            # already a sale
    quote(conn, tenant, person, "Julián Soto Vega", "Mérida", status="lost")         # lost
    other = make_tenant(conn)
    quote(conn, other, make_salesperson(conn, other), "Julián Otro Otro", "Cancún")   # another franchise
    assert [q.id for q in find_convertible_quotes(conn, tenant, "Julián")] == [julian]
    assert [q.id for q in find_convertible_quotes(conn, tenant, "la de Cancún")] == [julian]
    assert find_convertible_quotes(conn, tenant, "Marisol") == []                      # nobody is filled in: the person must name one


def test_every_word_of_the_reference_must_match_so_a_first_name_alone_does_not_pick_another_client(conn, who):
    tenant, person = who
    marisol = quote(conn, tenant, person, "Marisol Ruiz Vela", "Cancún")
    assert find_convertible_quotes(conn, tenant, "Marisol Ortega") == []               # found in the first real-model run: it offered Marisol Ruiz's quote
    assert [q.id for q in find_convertible_quotes(conn, tenant, "Marisol Ruiz")] == [marisol]
    assert [q.id for q in find_convertible_quotes(conn, tenant, "Marisol Cancún")] == [marisol]   # client word + destination word still names it
    assert find_convertible_quotes(conn, tenant, "Marisol Oaxaca") == []


def test_a_quote_of_someone_else_is_found_and_reported_with_its_owner(conn, who):
    tenant, person = who
    colleague = make_salesperson(conn, tenant)
    assert find_convertible_quotes(conn, tenant, "Julián") == []
    quote(conn, tenant, colleague)
    [match] = find_convertible_quotes(conn, tenant, "Julián")
    assert match.owner_id == colleague and match.owner_name
    assert can_convert(match.owner_id, salesperson_id=person, is_owner=False) is False
    assert can_convert(match.owner_id, salesperson_id=person, is_owner=True) and can_convert(match.owner_id, salesperson_id=colleague, is_owner=False)


# --- the quote as the data of a sale (CNV-02: only what is missing is asked) ---

def test_the_quote_becomes_the_data_of_a_sale_and_only_what_a_sale_lacks_is_missing(conn, who):
    tenant, person = who
    loaded = load_quote(conn, tenant, quote(conn, tenant, person))
    assert loaded.data.kind is Kind.SALE and loaded.data.price == Decimal("48000.00") and loaded.data.supplier_name == "Mayoreo Sol"
    assert loaded.data.currency is None  # asked: the stored MXN cannot be told from the column's default
    assert missing(loaded.data) == [Field.CURRENCY, Field.COMMISSION, Field.PAYMENT_DUE_DATE]
    complete = load_quote(conn, tenant, quote(conn, tenant, person, "Ana Duarte Ruiz", "Oaxaca", commission="2500", due=date(2026, 11, 20)))
    assert missing(complete.data) == [Field.CURRENCY]  # a quote that already told its commission and deadline is not asked again


@pytest.mark.parametrize("kind, status", [("sale", "active"), ("quote", "lost")])
def test_a_sale_or_a_lost_quote_cannot_be_loaded_to_convert(conn, who, kind, status):
    tenant, person = who
    assert load_quote(conn, tenant, quote(conn, tenant, person, kind=kind, status=status)) is None


def test_another_franchises_quote_is_never_loaded(conn, who):
    other = make_tenant(conn)
    foreign = quote(conn, other, make_salesperson(conn, other))
    assert load_quote(conn, who[0], foreign) is None


# --- the write (CNV-01, CNV-03) ---

def test_the_same_row_becomes_a_sale_keeping_folio_client_quote_date_and_quoted_price(conn, who):
    tenant, person = who
    operation_id = quote(conn, tenant, person)
    before = row(conn, operation_id)
    loaded = load_quote(conn, tenant, operation_id)
    done = convert_quote(conn, tenant, person, False, sale_data(loaded, price=Decimal("45000")), operation_id=operation_id, version_read=loaded.version, today=TODAY)
    after = row(conn, operation_id)
    assert (done.operation_id, done.folio_number, done.client, done.destination) == (operation_id, before[12], "Julián Rivas Carmona", "Cancún")
    assert after[0] == "sale" and after[1] == "active"
    assert after[2] == before[2] == Decimal("48000.00")          # quoted_price kept: what was quoted is not lost
    assert after[3] == Decimal("45000.00")                        # sale_price: what it was sold at
    assert after[4] == date(2026, 9, 1) and after[5] == TODAY     # CNV-03: when it was a quote and when it became a sale
    assert (after[6], after[7], after[10]) == (Decimal("3000.00"), "MXN", date(2026, 11, 30))
    assert after[11] == before[11] + 1 and after[12] == before[12] and after[13] == before[13]  # version up; folio and client untouched
    with conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM operations WHERE tenant_id = %s", (tenant,))
        assert cur.fetchone()[0] == 1  # CNV-01: no duplicate


def test_the_documents_of_the_quote_stay_with_it(conn, who):
    tenant, person = who
    operation_id = quote(conn, tenant, person)
    with conn.cursor() as cur:
        cur.execute("INSERT INTO documents (tenant_id, operation_id, status, type, file_name, mime, size_bytes, storage_key) "
                    "VALUES (%s, %s, 'attached', 'quote', 'cotizacion.pdf', 'application/pdf', 10, 'k/1') RETURNING id", (tenant, operation_id))
        document_id = cur.fetchone()[0]
    conn.commit()
    loaded = load_quote(conn, tenant, operation_id)
    convert_quote(conn, tenant, person, False, sale_data(loaded), operation_id=operation_id, version_read=loaded.version, today=TODAY)
    with conn.cursor() as cur:
        cur.execute("SELECT operation_id, status FROM documents WHERE id = %s", (document_id,))
        assert cur.fetchone() == (operation_id, "attached")


def test_the_history_records_what_changed_and_who(conn, who):
    tenant, person = who
    operation_id = quote(conn, tenant, person)
    loaded = load_quote(conn, tenant, operation_id)
    convert_quote(conn, tenant, person, False, sale_data(loaded), operation_id=operation_id, version_read=loaded.version, today=TODAY)
    with conn.cursor() as cur:
        cur.execute("SELECT vendedor_id, action, field, before, after FROM history WHERE tenant_id = %s AND entity = 'operation' AND entity_id = %s ORDER BY id", (tenant, operation_id))
        assert cur.fetchall() == [(person, "converted", "type", "quote", "sale"), (person, "converted", "sale_price", "48000.00", "48000.00")]


def test_a_quote_with_only_a_supplier_name_gets_its_directory_entry_in_the_same_transaction(conn, who):
    tenant, person = who
    operation_id = quote(conn, tenant, person, supplier_name="Mundo Maya")
    loaded = load_quote(conn, tenant, operation_id)
    convert_quote(conn, tenant, person, False, sale_data(loaded), operation_id=operation_id, version_read=loaded.version, today=TODAY)
    with conn.cursor() as cur:
        cur.execute("SELECT s.name FROM operations o JOIN suppliers s ON s.id = o.supplier_id WHERE o.id = %s", (operation_id,))
        assert cur.fetchone() == ("Mundo Maya",)


def test_a_failure_after_the_supplier_was_created_leaves_nothing_behind(conn, who, monkeypatch):
    tenant, person = who
    operation_id = quote(conn, tenant, person, supplier_name="Mundo Maya")
    loaded = load_quote(conn, tenant, operation_id)
    import staff_bot_v2.nodes.convert_operation as module
    real = module.find_or_create_supplier

    def create_then_fail(*args, **kwargs):
        real(*args, **kwargs)
        raise RuntimeError("boom")

    monkeypatch.setattr(module, "find_or_create_supplier", create_then_fail)
    with pytest.raises(RuntimeError):
        convert_quote(conn, tenant, person, False, sale_data(loaded), operation_id=operation_id, version_read=loaded.version, today=TODAY)
    assert row(conn, operation_id)[0] == "quote"
    with conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM suppliers WHERE tenant_id = %s", (tenant,))
        assert cur.fetchone()[0] == 0


def test_a_quote_that_changed_since_the_summary_is_refused_and_nothing_is_written(conn, who):
    tenant, person = who
    operation_id = quote(conn, tenant, person)
    loaded = load_quote(conn, tenant, operation_id)
    with conn.cursor() as cur:
        cur.execute("UPDATE operations SET version = version + 1 WHERE id = %s", (operation_id,))  # someone changed it in between
    conn.commit()
    with pytest.raises(ConversionConflict, match="cambió"):
        convert_quote(conn, tenant, person, False, sale_data(loaded), operation_id=operation_id, version_read=loaded.version, today=TODAY)
    assert row(conn, operation_id)[0] == "quote"


def become_a_sale(conn, tenant, operation_id):
    """Someone else converted it meanwhile."""
    with conn.cursor() as cur:
        cur.execute("INSERT INTO suppliers (tenant_id, name, normalized_name) VALUES (%s, 'Otro Mayorista', 'otro mayorista') RETURNING id", (tenant,))
        (supplier_id,) = cur.fetchone()
        cur.execute("UPDATE operations SET type = 'sale', commission = 1, payment_due_date = '2026-11-01', supplier_id = %s WHERE id = %s", (supplier_id, operation_id))
    conn.commit()


def become_lost(conn, tenant, operation_id):
    """The quote was closed as lost meanwhile."""
    with conn.cursor() as cur:
        cur.execute("UPDATE operations SET status = 'lost', closure_reason = 'Desistió' WHERE id = %s", (operation_id,))
    conn.commit()


@pytest.mark.parametrize("changed", [become_a_sale, become_lost])
def test_a_quote_that_is_no_longer_open_is_refused(conn, who, changed):
    tenant, person = who
    operation_id = quote(conn, tenant, person)
    loaded = load_quote(conn, tenant, operation_id)
    changed(conn, tenant, operation_id)
    before = row(conn, operation_id)
    with pytest.raises(ConversionConflict, match="ya no está abierta"):
        convert_quote(conn, tenant, person, False, sale_data(loaded), operation_id=operation_id, version_read=loaded.version, today=TODAY)
    assert row(conn, operation_id) == before


def test_converting_twice_converts_once_the_second_finds_a_sale(conn, who):
    tenant, person = who
    operation_id = quote(conn, tenant, person)
    loaded = load_quote(conn, tenant, operation_id)
    convert_quote(conn, tenant, person, False, sale_data(loaded), operation_id=operation_id, version_read=loaded.version, today=TODAY)
    with pytest.raises(ConversionConflict, match="ya no está abierta"):
        convert_quote(conn, tenant, person, False, sale_data(loaded), operation_id=operation_id, version_read=loaded.version, today=TODAY)
    assert row(conn, operation_id)[11] == loaded.version + 1  # one conversion, one version bump


def test_only_the_owner_of_the_quote_or_the_franchise_owner_converts_it(conn, who):
    tenant, person = who
    colleague = make_salesperson(conn, tenant)
    operation_id = quote(conn, tenant, colleague)
    loaded = load_quote(conn, tenant, operation_id)
    with pytest.raises(NotReadyError):
        convert_quote(conn, tenant, person, False, sale_data(loaded), operation_id=operation_id, version_read=loaded.version, today=TODAY)
    assert row(conn, operation_id)[0] == "quote"
    convert_quote(conn, tenant, person, True, sale_data(loaded), operation_id=operation_id, version_read=loaded.version, today=TODAY)  # the franchise owner
    assert row(conn, operation_id)[0] == "sale"


def test_data_that_is_not_ready_is_refused_and_nothing_is_written(conn, who):
    tenant, person = who
    operation_id = quote(conn, tenant, person)
    loaded = load_quote(conn, tenant, operation_id)
    for bad in (loaded.data, sale_data(loaded, commission=None), sale_data(loaded, currency=None), sale_data(loaded, kind=Kind.QUOTE)):
        with pytest.raises(NotReadyError):
            convert_quote(conn, tenant, person, False, bad, operation_id=operation_id, version_read=loaded.version, today=TODAY)
    assert row(conn, operation_id)[0] == "quote"


def test_a_supplier_deleted_meanwhile_is_a_conflict(conn, who):
    tenant, person = who
    with conn.cursor() as cur:
        cur.execute("INSERT INTO suppliers (tenant_id, name, normalized_name) VALUES (%s, 'Mayoreo Sol', 'mayoreo sol') RETURNING id", (tenant,))
        supplier_id = cur.fetchone()[0]
    conn.commit()
    operation_id = quote(conn, tenant, person, supplier_id=supplier_id)
    loaded = load_quote(conn, tenant, operation_id)
    with conn.cursor() as cur:
        cur.execute("UPDATE suppliers SET deleted_at = now() WHERE id = %s", (supplier_id,))
    conn.commit()
    with pytest.raises(ConversionConflict, match="proveedor"):
        convert_quote(conn, tenant, person, False, sale_data(loaded), operation_id=operation_id, version_read=loaded.version, today=TODAY)


def test_two_conversions_at_the_same_instant_convert_once(conn, who):
    """The row lock serialises them and the version check refuses the second: one sale, one refusal (PostgreSQL FOR UPDATE; Fowler's Optimistic Offline Lock)."""
    import psycopg
    tenant, person = who
    operation_id = quote(conn, tenant, person)
    loaded = load_quote(conn, tenant, operation_id)
    results, barrier = [], threading.Barrier(2)

    def attempt():
        own = psycopg.connect(DSN)
        try:
            barrier.wait()
            convert_quote(own, tenant, person, False, sale_data(loaded), operation_id=operation_id, version_read=loaded.version, today=TODAY)
            results.append("converted")
        except ConversionConflict:
            results.append("refused")
        finally:
            own.close()

    threads = [threading.Thread(target=attempt) for _ in range(2)]
    [t.start() for t in threads]
    [t.join(timeout=30) for t in threads]
    assert sorted(results) == ["converted", "refused"] and row(conn, operation_id)[11] == loaded.version + 1


# --- whole conversations ---

def accepted(reference):
    return ClassifyRequestOutput(answers_pending=AP.NOT_APPLICABLE, requests=[3], special=None, operation_reference=reference)


def owned_quote(scene, *args, **kw):
    return quote(scene.conn, scene.tenant, scene.person, *args, **kw)


def operation(scene, operation_id):
    return row(scene.conn, operation_id)


def says_the_day(scene, asked, said="hoy"):
    """REG-21 (Edgar, 2026-10-06): the day the client said yes is asked on every conversion when it was not said; the answer is read like any other. Returns what the bot says next (the summary)."""
    assert "¿Qué día aceptó el cliente?" in bodies(asked)[0] and "Si no te acuerdas del día, dime al menos el mes." in bodies(asked)[0]
    scene.model.will(route(answers=AP.YES), reading(operation_date=got("2026-09-29", said)))
    return scene.say(said)


def test_julian_accepted_asks_only_the_currency_then_what_a_sale_lacks_and_converts_the_same_record(scene):
    operation_id = owned_quote(scene)
    scene.model.will(accepted("Julián"))
    asked = scene.say("Julián aceptó")
    text = bodies(asked)[0]
    assert "Convierto la cotización de Julián Rivas Carmona a Cancún en venta." in text and "¿En qué moneda es?" in text
    assert asked[0][0] == "buttons" and len(asked[0][1]["buttons"]) == 3
    assert operation(scene, operation_id)[0] == "quote"  # nothing is written before the yes

    usd = next(b["id"] for b in asked[0][1]["buttons"] if b["label"].startswith("Dólares"))
    calls = scene.model.calls
    asked = scene.say(button=usd)
    assert scene.model.calls == calls and "Me falta tu comisión (el monto) y la fecha límite de pago." in bodies(asked)[0] and "Si ya está liquidada, dímelo" in bodies(asked)[0]

    scene.model.will(route(answers=AP.YES), reading(commission=got("3000", "3 mil"), payment_due_date=got("2026-11-30", "30 de noviembre")))
    asked = scene.say("3 mil, 30 de noviembre")
    assert "moneda es tu comisión" in bodies(asked)[0]                                   # a sale in dollars: the commission may be in pesos, so it is asked
    proposed = says_the_day(scene, scene.say(button=next(b["id"] for b in asked[0][1]["buttons"] if b["label"].startswith("Dólares"))))
    body = proposed[0][1]["body"]
    assert body.startswith("Esto entendí: convertir la cotización (folio ") and "Precio: $48,000 USD" in body and "Comisión: $3,000 USD" in body
    assert "¿La convierto así?" in body and "Cotizado" not in body
    assert operation(scene, operation_id)[0] == "quote"

    done = scene.say(button=proposal_button(proposed, "ok"))
    assert bodies(done)[0].startswith("Listo, la cotización de Julián Rivas Carmona a Cancún ya es una venta, folio ")
    after = operation(scene, operation_id)
    assert (after[0], after[1], after[2], after[3], after[7]) == ("sale", "active", Decimal("48000.00"), Decimal("48000.00"), "USD")
    assert after[4] == date(2026, 9, 1) and after[5] == date(2026, 9, 29)  # when it was a quote, and when it became a sale
    assert scene.rows("SELECT status FROM drafts WHERE tenant_id = %s") == [("confirmed",)]
    assert scene.rows("SELECT count(*) FROM operations WHERE tenant_id = %s") == [(1,)]


def test_a_conversion_said_to_be_paid_needs_no_due_date_saves_the_sale_without_one_and_its_payment(scene):
    """Gisela's real chat of 2026-10-05, on the way a quote becomes a sale: «ya está liquidada» answers the due-date question, the sale is saved without one and the payment of the whole price is proposed (same rule as a registration)."""
    operation_id = owned_quote(scene)
    scene.model.will(accepted("Julián"))
    asked = scene.say("Julián aceptó")
    asked = scene.say(button=next(b["id"] for b in asked[0][1]["buttons"] if b["label"].startswith("Pesos")))
    scene.model.will(route(answers=AP.YES), reading(commission=got("3000", "3 mil")))
    asked = scene.say("3 mil")
    assert "fecha límite" in bodies(asked)[0] and "Si ya está liquidada, dímelo" in bodies(asked)[0]
    scene.model.will(route(answers=AP.YES), reading(paid_in_full=got("true", "ya está liquidada")))
    proposed = says_the_day(scene, scene.say("Ya está liquidada"))
    assert "Pago: Liquidado" in proposed[0][1]["body"] and proposed[0][1]["body"].startswith("Esto entendí: convertir la cotización")
    done = scene.say(button=proposal_button(proposed, "ok"))
    assert bodies(done)[0].startswith("Listo, la cotización de Julián Rivas Carmona a Cancún ya es una venta") and "Registré también su pago de $48,000 MXN: queda liquidada." in bodies(done)[0]
    assert operation(scene, operation_id)[0] == "sale" and operation(scene, operation_id)[10] is None   # no due date
    assert scene.rows("SELECT amount FROM payments WHERE tenant_id = %s") == [(Decimal("48000.00"),)]    # the payment is written with the sale


def test_a_quote_that_already_told_its_commission_and_deadline_is_asked_nothing_else_than_the_currency(scene):
    operation_id = owned_quote(scene, commission="2500", due=date(2026, 11, 20))
    scene.model.will(accepted("Julián"))
    asked = scene.say("Julián aceptó")
    mxn = next(b["id"] for b in asked[0][1]["buttons"] if b["label"].startswith("Pesos"))
    proposed = says_the_day(scene, scene.say(button=mxn))
    assert proposed[0][0] == "buttons" and "Comisión: $2,500 MXN" in proposed[0][1]["body"] and "Pago límite: 20 nov 2026" in proposed[0][1]["body"]
    scene.say(button=proposal_button(proposed, "ok"))
    assert operation(scene, operation_id)[0] == "sale"


def test_the_message_can_carry_what_the_sale_lacks_and_it_is_read_on_top_of_the_quote(scene):
    operation_id = owned_quote(scene)
    scene.model.will(accepted("Julián"), reading(price=got("45000", "45 mil en total"), price_basis="total", currency=got("MXN", "pesos"),
                                                  commission=got("3000", "comisión de 3 mil"), payment_due_date=got("2026-11-30", "30 de noviembre"),
                                                  client_name=got("Julián", "Julián"), operation_date=got("2026-09-29", "aceptó hoy")))  # the reading also sees "Julián": it must not rename the client
    proposed = scene.say("Julián aceptó hoy en 45 mil en total pesos, comisión de 3 mil, paga antes del 30 de noviembre")
    body = proposed[0][1]["body"]
    assert proposed[0][0] == "buttons" and "Precio: $45,000 MXN" in body and "Cotizado: $48,000 MXN" in body and "Cliente: Julián Rivas Carmona" in body
    scene.say(button=proposal_button(proposed, "ok"))
    assert operation(scene, operation_id)[3] == Decimal("45000.00") and operation(scene, operation_id)[2] == Decimal("48000.00")


def test_a_price_the_message_does_not_say_is_the_total_is_asked_not_guessed(scene):
    owned_quote(scene)
    scene.model.will(accepted("Julián"), reading(price=got("45000", "45 mil"), price_basis="unknown"))
    asked = scene.say("Julián aceptó en 45 mil")
    assert "El precio que leí no dice si es el total del viaje o por persona." in bodies(asked)[0]
    assert scene.rows("SELECT payload->>'price' FROM drafts WHERE tenant_id = %s") == [(None,)]


def test_several_quotes_that_could_be_it_are_asked_about_and_the_choice_converts_that_one(scene):
    first = owned_quote(scene, "Ana Duarte Ruiz", "Oaxaca")
    second = owned_quote(scene, "Luis Duarte Soto", "Los Cabos")
    scene.model.will(accepted("Duarte"))
    asked = scene.say("Duarte aceptó")
    assert "Tengo varias cotizaciones abiertas que podrían ser. ¿Cuál convierto?" in bodies(asked)[0]
    luis = next(b["id"] for b in asked[0][1]["buttons"] if b["label"].startswith("Luis"))
    resumed = scene.say(button=luis)
    assert "Convierto la cotización de Luis Duarte Soto a Los Cabos en venta." in bodies(resumed)[0]
    assert operation(scene, first)[0] == "quote" and operation(scene, second)[0] == "quote"


def test_nothing_named_nothing_converted(scene):
    owned_quote(scene)
    scene.model.will(accepted("Marisol"))
    said = scene.say("Marisol aceptó")
    assert "no encontré una cotización abierta de eso" in bodies(said)[0]
    assert scene.rows("SELECT count(*) FROM drafts WHERE tenant_id = %s") == [(0,)]


def test_a_sale_or_a_lost_quote_is_not_offered(scene):
    owned_quote(scene, kind="sale")
    owned_quote(scene, "Julián Soto Vega", "Mérida", status="lost")
    scene.model.will(accepted("Julián"))
    assert "no encontré una cotización abierta de eso" in bodies(scene.say("Julián aceptó"))[0]


def test_someone_elses_quote_is_said_apart_and_the_franchise_owner_may_convert_it(scene):
    colleague = make_salesperson(scene.conn, scene.tenant)
    operation_id = quote(scene.conn, scene.tenant, colleague)
    grant_permissions(scene.conn, scene.person, see_all=True)         # without it the colleague's quote is not even found (document 44)
    scene.model.will(accepted("Julián"))
    said = scene.say("Julián aceptó")
    assert "Eso solo lo puede hacer" in bodies(said)[0] and "dueño de la franquicia" in bodies(said)[0]
    assert scene.rows("SELECT count(*) FROM drafts WHERE tenant_id = %s") == [(0,)]
    scene.model.will(accepted("Julián"))
    asked = scene.say("Julián aceptó", role="owner")
    assert "¿En qué moneda es?" in bodies(asked)[0] and operation(scene, operation_id)[0] == "quote"


def test_a_quote_that_changed_between_the_summary_and_the_tap_is_not_converted_and_the_person_is_told_why(scene):
    operation_id = owned_quote(scene, commission="2500", due=date(2026, 11, 20))
    scene.model.will(accepted("Julián"))
    asked = scene.say("Julián aceptó")
    proposed = says_the_day(scene, scene.say(button=next(b["id"] for b in asked[0][1]["buttons"] if b["label"].startswith("Pesos"))))
    with scene.conn.cursor() as cur:
        cur.execute("UPDATE operations SET version = version + 1 WHERE id = %s", (operation_id,))
    scene.conn.commit()
    said = scene.say(button=proposal_button(proposed, "ok"))
    assert "esa cotización cambió mientras confirmabas" in bodies(said)[0]
    assert operation(scene, operation_id)[0] == "quote" and scene.rows("SELECT status FROM proposals WHERE tenant_id = %s") == [("discarded",)]


def test_the_second_tap_says_it_was_already_a_sale_and_converts_nothing_more(scene):
    operation_id = owned_quote(scene, commission="2500", due=date(2026, 11, 20))
    scene.model.will(accepted("Julián"))
    asked = scene.say("Julián aceptó")
    proposed = says_the_day(scene, scene.say(button=next(b["id"] for b in asked[0][1]["buttons"] if b["label"].startswith("Pesos"))))
    scene.say(button=proposal_button(proposed, "ok"))
    version = operation(scene, operation_id)[11]
    again = scene.say(button=proposal_button(proposed, "ok"))
    assert "ya era venta" in bodies(again)[0] and operation(scene, operation_id)[11] == version


def test_discarding_leaves_the_quote_a_quote_and_closes_the_draft(scene):
    operation_id = owned_quote(scene, commission="2500", due=date(2026, 11, 20))
    scene.model.will(accepted("Julián"))
    asked = scene.say("Julián aceptó")
    proposed = says_the_day(scene, scene.say(button=next(b["id"] for b in asked[0][1]["buttons"] if b["label"].startswith("Pesos"))))
    scene.say(button=proposal_button(proposed, "no"))
    assert operation(scene, operation_id)[0] == "quote" and scene.rows("SELECT status FROM drafts WHERE tenant_id = %s") == [("discarded",)]


def test_correcting_changes_the_sales_own_fields_but_never_whose_trip_it_is(scene):
    operation_id = owned_quote(scene, commission="2500", due=date(2026, 11, 20))
    scene.model.will(accepted("Julián"))
    asked = scene.say("Julián aceptó")
    proposed = says_the_day(scene, scene.say(button=next(b["id"] for b in asked[0][1]["buttons"] if b["label"].startswith("Pesos"))))
    scene.say(button=proposal_button(proposed, "fix"))
    scene.model.will(route(answers=AP.YES), reading(commission=got("3500", "3,500"), destination=got("Tulum", "Tulum")))
    corrected = scene.say("la comisión es 3,500 y el destino Tulum")
    text = bodies(corrected)[0]
    assert "Al convertir no cambio el cliente, el destino ni las fechas" in text
    body = corrected[-1][1]["body"]
    assert "Comisión: $3,500 MXN" in body and "Destino: Cancún" in body and "Tulum" not in body
    scene.say(button=proposal_button(corrected, "ok"))
    after = scene.rows("SELECT destination, commission, type FROM operations WHERE tenant_id = %s AND id = " + str(operation_id))
    assert after == [("Cancún", Decimal("3500.00"), "sale")]


def test_saying_accepted_twice_continues_the_same_conversion_instead_of_making_a_second(scene):
    owned_quote(scene)
    scene.model.will(accepted("Julián"), accepted("Julián"))
    scene.say("Julián aceptó")
    scene.say("Julián aceptó")
    assert scene.rows("SELECT count(*) FROM drafts WHERE tenant_id = %s AND goal = 'conversion'") == [(1,)]
    assert scene.rows("SELECT count(*) FROM pending_questions WHERE tenant_id = %s AND status = 'open'") == [(1,)]


def test_a_conversion_turn_that_runs_again_leaves_one_draft_and_one_question(scene):
    owned_quote(scene)
    scene.model.will(accepted("Julián"), accepted("Julián"))
    state = {"user": scene.person_state(), "input": {"sid": "SM-CONV", "text": "Julián aceptó", "channel_source": "text", "received_at": "2026-09-29T12:00:00Z"},
             "control": {"trace_id": "t", "errors": [], "retries": 0}}
    scene.graph.invoke(state)
    scene.graph.invoke(state)
    assert scene.rows("SELECT count(*) FROM drafts WHERE tenant_id = %s") == [(1,)]
    assert scene.rows("SELECT count(*) FROM pending_questions WHERE tenant_id = %s AND status = 'open'") == [(1,)]


def test_a_conversion_draft_is_brought_back_by_name_like_any_other(scene):
    owned_quote(scene)
    scene.model.will(accepted("Julián"))
    scene.say("Julián aceptó")
    with scene.conn.cursor() as cur:
        cur.execute("UPDATE pending_questions SET created_at = created_at - interval '2 days' WHERE tenant_id = %s", (scene.tenant,))
    scene.conn.commit()
    resumed = scene.say("sigue lo de Julián")
    assert "Convierto la cotización de Julián Rivas Carmona a Cancún en venta." in bodies(resumed)[0] and "¿En qué moneda es?" in bodies(resumed)[0]


def test_a_spend_limit_while_reading_the_message_is_said_and_nothing_is_created(scene):
    from staff_bot_v2 import spend
    owned_quote(scene)
    scene.model.will(accepted("Julián"), spend.BudgetExceeded("daily cap"))
    said = scene.say("Julián aceptó en 45 mil")
    assert "Algo falló de mi lado" in bodies(said)[0]
    assert scene.rows("SELECT count(*) FROM drafts WHERE tenant_id = %s") == [(0,)]


def test_a_quote_picked_from_a_list_is_checked_again_for_permission_at_the_moment_of_the_choice(scene):
    """The options were stored when the question was asked; who may convert is decided AGAIN when the choice arrives."""
    from staff_bot_v2.nodes import ask_for_data as afd
    from staff_bot_v2.nodes.ask_for_data import Option, QuestionKind
    colleague = make_salesperson(scene.conn, scene.tenant)
    theirs = quote(scene.conn, scene.tenant, colleague, "Ana Duarte Ruiz", "Oaxaca")
    mine = owned_quote(scene, "Luis Duarte Soto", "Los Cabos")
    afd.open_question(scene.conn, scene.tenant, scene.person, QuestionKind.WHICH_OPERATION, {"flow": "register", "purpose": "convert", "text": ""},
                      [Option(str(mine), "Luis Duarte Soto", "Los Cabos"), Option(str(theirs), "Ana Duarte Ruiz", "Oaxaca")])
    said = scene.say("2")  # the colleague's
    assert "Eso solo lo puede hacer" in bodies(said)[0]
    assert scene.rows("SELECT count(*) FROM drafts WHERE tenant_id = %s") == [(0,)] and operation(scene, theirs)[0] == "quote"


def test_correcting_after_the_draft_expired_rebuilds_a_CONVERSION_not_a_registration(scene):
    operation_id = owned_quote(scene, commission="2500", due=date(2026, 11, 20))
    scene.model.will(accepted("Julián"))
    asked = scene.say("Julián aceptó")
    proposed = says_the_day(scene, scene.say(button=next(b["id"] for b in asked[0][1]["buttons"] if b["label"].startswith("Pesos"))))
    with scene.conn.cursor() as cur:
        cur.execute("UPDATE drafts SET status = 'expired' WHERE tenant_id = %s", (scene.tenant,))  # the draft lapsed while the summary waited
    scene.conn.commit()
    scene.say(button=proposal_button(proposed, "fix"))
    assert scene.rows("SELECT goal, operation_id FROM drafts WHERE tenant_id = %s AND status = 'open'") == [("conversion", operation_id)]


def test_a_conversion_turn_that_runs_again_does_not_read_the_model_a_second_time(scene):
    owned_quote(scene)
    scene.model.will(accepted("Julián"), reading(price=got("45000", "45 mil en total"), price_basis="total"), accepted("Julián"))  # one reading only
    state = {"user": scene.person_state(), "input": {"sid": "SM-CONV2", "text": "Julián aceptó en 45 mil en total", "channel_source": "text",
                                                      "received_at": "2026-09-29T12:00:00Z"}, "control": {"trace_id": "t", "errors": [], "retries": 0}}
    scene.graph.invoke(state)
    scene.graph.invoke(state)
    assert scene.model.calls == 3 and scene.rows("SELECT count(*) FROM drafts WHERE tenant_id = %s") == [(1,)]


def test_words_that_name_no_one_in_the_reference_do_not_have_to_match_and_a_reference_of_only_those_finds_nothing(conn, who):
    tenant, person = who
    julian = quote(conn, tenant, person)
    assert [q.id for q in find_convertible_quotes(conn, tenant, "la cotización de Julián")] == [julian]
    assert find_convertible_quotes(conn, tenant, "la cotización de la venta") == []
