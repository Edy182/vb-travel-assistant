# -*- coding: utf-8 -*-
"""Changing and cancelling, the database half (document 08; rules CMB-01 to CMB-10, CAN-01 to CAN-07) against a real Postgres."""
import os
import threading
from datetime import date
from decimal import Decimal

import psycopg
import pytest

from staff_bot_v2.contracts import ClosureReason
from staff_bot_v2.nodes.change_tools import (Change, ChangeConflict, apply_changes, cancel_operation, is_risky, load_operation, parse_value, payments_of, record_intent, refusal)
from staff_bot_v2.tests._factories import make_salesperson, make_tenant
from staff_bot_v2.tests.test_convert_quote import quote
from staff_bot_v2.tests.test_register_flow import conn  # noqa: F401

DSN = os.environ.get("STAFF_BOT_DEV_DATABASE_URL")


@pytest.fixture()
def who(conn):
    tenant = make_tenant(conn)
    return tenant, make_salesperson(conn, tenant), make_salesperson(conn, tenant)


def sale(conn, tenant, person, client="Norma Beltrán Ríos", destination="Los Cabos", **kw):
    return quote(conn, tenant, person, client, destination, kind="sale", price=kw.pop("price", "50000"), commission=kw.pop("commission", "3000"), **kw)


def change(conn, tenant, person, operation_id, *pairs, owner=False, scope=None, version=None, key="x"):
    changes = [Change(field, parse_value(field, raw)) for field, raw in pairs]
    return apply_changes(conn, tenant, person, owner, operation_id=operation_id, changes=changes, scope=scope, version_read=version, proposal_id=None)


def row(conn, operation_id, *columns):
    with conn.cursor() as cur:
        cur.execute(f"SELECT {', '.join(columns)} FROM operations WHERE id = %s", (operation_id,))
        return cur.fetchone()


def history(conn, operation_id):
    with conn.cursor() as cur:
        cur.execute("SELECT action, field, before, after, status FROM history WHERE entity = 'operation' AND entity_id = %s ORDER BY id", (operation_id,))
        return cur.fetchall()


# ---- parsing ----

@pytest.mark.parametrize("field,raw,want", [
    ("price", "50,000", Decimal("50000.00")), ("price", "48000.5", Decimal("48000.50")), ("commission", "0", Decimal("0.00")), ("departure_date", "2026-12-24", date(2026, 12, 24)),
    ("currency", "usd", "USD"), ("adults", "3", 3), ("destination", "  Punta   Cana ", "Punta Cana"), ("client_phone", "55 1234 5678", "+525512345678"),
    ("client_phone", "+52 1 55 1234 5678", "+5215512345678"), ("closure_reason", "Desistió", "Desistió"), ("notes", "   ", None), ("hotel", None, None)])
def test_values_are_parsed_by_the_code(field, raw, want):
    assert parse_value(field, raw) == want


@pytest.mark.parametrize("field,raw", [("price", "0"), ("price", "-5"), ("price", "abc"), ("commission", "-1"), ("price", "999999999999"), ("departure_date", "pronto"), ("currency", "XXX"),
                                       ("adults", "-2"), ("adults", "muchos"), ("client_phone", "123"), ("client_name", "Julián"), ("closure_reason", "porque sí")])
def test_a_value_that_is_not_valid_for_its_field_is_refused(field, raw):
    with pytest.raises(ValueError):
        parse_value(field, raw)


# ---- what asks for confirmation (CMB-01, CMB-10) ----

def test_money_and_deadlines_ask_for_confirmation_and_the_rest_does_not(conn, who):
    tenant, me, _ = who
    operation = load_operation(conn, tenant, sale(conn, tenant, me))
    for field, raw in (("price", "1"), ("commission", "1"), ("currency", "USD"), ("departure_date", "2026-12-24"), ("payment_due_date", "2026-11-01")):
        assert is_risky(operation, [Change(field, parse_value(field, raw))]), field
    for field, raw in (("destination", "Cancún"), ("hotel", "Riu"), ("notes", "nota"), ("booking_number", "ABC"), ("adults", "2"), ("client_name", "Ana Pérez Ruiz"), ("return_date", "2027-01-02")):
        assert not is_risky(operation, [Change(field, parse_value(field, raw))]), field


def test_a_closure_reason_asks_only_when_it_goes_to_or_from_data_entry_error(conn, who):
    tenant, me, _ = who
    a = quote(conn, tenant, me, status="lost")
    operation = load_operation(conn, tenant, a)                                                   # lost with "Desistió"
    assert not is_risky(operation, [Change("closure_reason", "Sin respuesta")])
    assert is_risky(operation, [Change("closure_reason", "Error de captura")])                   # to it
    with conn.cursor() as cur:
        cur.execute("UPDATE operations SET closure_reason = 'Error de captura' WHERE id = %s", (a,))
    conn.commit()
    assert is_risky(load_operation(conn, tenant, a), [Change("closure_reason", "Desistió")])      # from it


# ---- applying (CMB-03, CMB-04) ----

def test_a_change_is_written_with_its_history_and_the_version_moves(conn, who):
    tenant, me, _ = who
    a = sale(conn, tenant, me)
    done = change(conn, tenant, me, a, ("price", "52000"), ("hotel", "Riu Palace"))
    assert [(x.field, x.before, x.after) for x in done.applied] == [("price", Decimal("50000.00"), Decimal("52000.00")), ("hotel", None, "Riu Palace")]
    assert row(conn, a, "sale_price", "hotel", "version") == (Decimal("52000.00"), "Riu Palace", 2) and done.version == 2
    assert history(conn, a) == [("changed", "price", "50000.00", "52000.00", "ok"), ("changed", "hotel", None, "Riu Palace", "ok")]


def test_a_quote_changes_its_quoted_price_and_its_quote_date(conn, who):
    tenant, me, _ = who
    a = quote(conn, tenant, me)
    change(conn, tenant, me, a, ("price", "45000"), ("operation_date", "2026-09-02"))
    assert row(conn, a, "quoted_price", "quote_date", "sale_price", "sale_date") == (Decimal("45000.00"), date(2026, 9, 2), None, None)


def test_the_sale_date_changes_but_the_folio_and_the_stage_are_not_on_the_list():
    from staff_bot_v2.nodes.change_tools import FIELDS
    assert "operation_date" in FIELDS and not {"folio", "folio_number", "type", "status", "stage"} & set(FIELDS)


def test_changing_the_supplier_of_a_sale_uses_or_creates_its_directory_entry(conn, who):
    tenant, me, _ = who
    a = sale(conn, tenant, me)
    change(conn, tenant, me, a, ("supplier", "Mayorista Nuevo"))
    name, supplier_id = row(conn, a, "supplier_name", "supplier_id")
    assert name == "Mayorista Nuevo" and supplier_id is not None
    with conn.cursor() as cur:
        cur.execute("SELECT name FROM suppliers WHERE id = %s", (supplier_id,))
        assert cur.fetchone() == ("Mayorista Nuevo",)


def test_clearing_an_optional_field_empties_it_and_a_cleared_count_is_zero(conn, who):
    tenant, me, _ = who
    a = sale(conn, tenant, me)
    change(conn, tenant, me, a, ("hotel", "Riu"), ("notes", "algo"))
    change(conn, tenant, me, a, ("hotel", None), ("notes", None))
    assert row(conn, a, "hotel", "notes") == ("", "")


# ---- refusals (CMB-02, CMB-05, CMB-06) ----

def test_a_required_field_is_never_emptied_only_changed(conn, who):
    tenant, me, _ = who
    a = sale(conn, tenant, me)
    operation = load_operation(conn, tenant, a)
    for field in ("destination", "price", "departure_date", "supplier", "commission", "currency"):
        assert "obligatorio" in refusal(operation, [Change(field, None)], salesperson_id=me, is_owner=False), field
    assert refusal(operation, [Change("hotel", None)], salesperson_id=me, is_owner=False) is None            # an optional one can be emptied
    q = load_operation(conn, tenant, quote(conn, tenant, me))
    assert "obligatorio" in refusal(q, [Change("commission", None)], salesperson_id=me, is_owner=False)    # a quote needs its commission too (Edgar, 2026-10-18)
    assert refusal(q, [Change("payment_due_date", None)], salesperson_id=me, is_owner=False) is None         # the rest of what a sale needs, a quote does not


def test_each_person_changes_their_own_and_the_franchise_owner_anyones(conn, who):
    tenant, me, colleague = who
    a = sale(conn, tenant, me)
    with pytest.raises(ChangeConflict, match="solo quien registró"):
        change(conn, tenant, colleague, a, ("hotel", "Riu"))
    assert row(conn, a, "hotel") == ("",)
    assert change(conn, tenant, colleague, a, ("hotel", "Riu"), owner=True).applied[0].after == "Riu"


def test_another_franchises_operation_does_not_exist_here(conn, who):
    tenant, me, _ = who
    other = make_tenant(conn)
    foreign = sale(conn, other, make_salesperson(conn, other))
    with pytest.raises(ChangeConflict):
        change(conn, tenant, me, foreign, ("hotel", "Riu"), owner=True)
    assert load_operation(conn, tenant, foreign) is None


def test_a_cancelled_operation_is_not_edited_except_its_closure_reason(conn, who):
    tenant, me, _ = who
    a = sale(conn, tenant, me)
    cancel_operation(conn, tenant, me, False, operation_id=a, reason="Desistió")
    with pytest.raises(ChangeConflict, match="cancelada y ya no se edita"):
        change(conn, tenant, me, a, ("price", "1000"))
    done = change(conn, tenant, me, a, ("closure_reason", "Falta de pago"))
    assert row(conn, a, "closure_reason", "status") == ("Falta de pago", "cancelled") and done.applied[0].before == "Desistió"
    with pytest.raises(ChangeConflict, match="obligatorio"):
        change(conn, tenant, me, a, ("closure_reason", None))
    with pytest.raises(ChangeConflict, match="sigue abierta"):
        change(conn, tenant, me, sale(conn, tenant, me, "Pedro Luna Soto", "Oaxaca"), ("closure_reason", "Otro"))


def test_a_change_that_makes_the_data_incoherent_is_refused_but_an_old_problem_does_not_block_another_change(conn, who):
    tenant, me, _ = who
    a = sale(conn, tenant, me, price="10000", commission="3000")
    with pytest.raises(ChangeConflict, match="comisión tiene que ser menor"):
        change(conn, tenant, me, a, ("commission", "10000"))
    with pytest.raises(ChangeConflict, match="regreso quedaría antes"):
        change(conn, tenant, me, a, ("return_date", "2026-12-01"))                                    # the fixture departs 2026-12-20
    with conn.cursor() as cur:                                                                         # an operation that already has a problem (legacy data)
        cur.execute("UPDATE operations SET commission = 20000, sale_price = 10000 WHERE id = %s", (a,))
    conn.commit()
    assert change(conn, tenant, me, a, ("hotel", "Riu")).applied[0].after == "Riu"                    # unrelated: not blocked
    assert row(conn, a, "hotel") == ("Riu",)


def test_nothing_to_change_is_said_and_writes_nothing(conn, who):
    tenant, me, _ = who
    a = sale(conn, tenant, me)
    change(conn, tenant, me, a, ("hotel", "Riu"))
    version = row(conn, a, "version")[0]
    with pytest.raises(ChangeConflict, match="ya está así"):
        change(conn, tenant, me, a, ("hotel", "Riu"))
    assert row(conn, a, "version")[0] == version


# ---- the client's data (CMB-07) ----

def test_a_clients_name_applies_to_the_whole_client_or_to_this_operation_only(conn, who):
    tenant, me, _ = who
    first = sale(conn, tenant, me)
    with conn.cursor() as cur:                                                                         # a second operation of the SAME client
        cur.execute("SELECT client_id FROM operations WHERE id = %s", (first,))
        (client_id,) = cur.fetchone()
        cur.execute("INSERT INTO operations (tenant_id, folio_number, type, client_id, vendedor_id, destination, quoted_price, supplier_name, adults, quote_date) "
                    "VALUES (%s, 999, 'quote', %s, %s, 'Oaxaca', 1000, 'X', 2, '2026-09-01') RETURNING id", (tenant, client_id, me))
        (second,) = cur.fetchone()
    conn.commit()
    assert load_operation(conn, tenant, first).other_operations == 1
    change(conn, tenant, me, first, ("client_name", "Norma Salgado Pérez"), scope="operation")
    names = {op: row_name(conn, op) for op in (first, second)}
    assert names == {first: "Norma Salgado Pérez", second: "Norma Beltrán Ríos"}                       # only this one
    change(conn, tenant, me, second, ("client_name", "Norma B. Ríos"), scope="client")
    assert row_name(conn, second) == "Norma B. Ríos" and row_name(conn, first) == "Norma Salgado Pérez"


def row_name(conn, operation_id):
    with conn.cursor() as cur:
        cur.execute("SELECT c.name FROM operations o JOIN clients c ON c.id = o.client_id WHERE o.id = %s", (operation_id,))
        return cur.fetchone()[0]


def test_a_phone_belongs_to_the_client_and_one_already_taken_is_refused(conn, who):
    tenant, me, _ = who
    a = sale(conn, tenant, me, phone="+525511111111")
    sale(conn, tenant, me, "Pedro Luna Soto", "Oaxaca", phone="+525522222222")
    change(conn, tenant, me, a, ("client_phone", "55 3333 3333"))
    with conn.cursor() as cur:
        cur.execute("SELECT c.phone_e164 FROM operations o JOIN clients c ON c.id = o.client_id WHERE o.id = %s", (a,))
        assert cur.fetchone() == ("+525533333333",)
    with pytest.raises(ChangeConflict, match="ya es de otro cliente"):
        change(conn, tenant, me, a, ("client_phone", "+525522222222"))


# ---- the version (CMB-09) and the history of intent (document 08, decision 3) ----

def test_an_operation_that_changed_since_the_summary_refuses_the_write_and_nothing_is_written(conn, who):
    tenant, me, _ = who
    a = sale(conn, tenant, me)
    seen = load_operation(conn, tenant, a).version
    with conn.cursor() as cur:
        cur.execute("UPDATE operations SET version = version + 1 WHERE id = %s", (a,))
    conn.commit()
    with pytest.raises(ChangeConflict, match="cambió mientras confirmabas"):
        change(conn, tenant, me, a, ("price", "1000"), version=seen)
    assert row(conn, a, "sale_price") == (Decimal("50000.00"),) and not [h for h in history(conn, a) if h[0] == "changed"]


def test_two_changes_at_the_same_instant_apply_once_the_second_is_refused(conn, who):
    tenant, me, _ = who
    a = sale(conn, tenant, me)
    seen = load_operation(conn, tenant, a).version
    outcomes = []

    def attempt(value):
        own = psycopg.connect(DSN)
        try:
            apply_changes(own, tenant, me, False, operation_id=a, changes=[Change("price", Decimal(value))], version_read=seen)
            outcomes.append("applied")
        except ChangeConflict:
            outcomes.append("refused")
        finally:
            own.close()

    threads = [threading.Thread(target=attempt, args=(v,)) for v in ("51000", "52000")]
    [t.start() for t in threads]
    [t.join(timeout=30) for t in threads]
    assert sorted(outcomes) == ["applied", "refused"] and row(conn, a, "version") == (seen + 1,)


def test_the_intent_is_recorded_before_and_the_result_after(conn, who):
    tenant, me, _ = who
    a = sale(conn, tenant, me)
    record_intent(conn, tenant, me, a, [Change("price", Decimal("52000"))])
    assert history(conn, a) == [("change_intent", "price", None, "52000", "intent")]
    change(conn, tenant, me, a, ("price", "52000"))
    assert [h[0] for h in history(conn, a)] == ["change_intent", "changed"]


def test_a_failure_after_part_of_the_write_leaves_nothing(conn, who, monkeypatch):
    tenant, me, _ = who
    a = sale(conn, tenant, me)
    from staff_bot_v2.nodes import change_tools
    monkeypatch.setattr(change_tools, "text_of", lambda *args: (_ for _ in ()).throw(RuntimeError("boom")))
    with pytest.raises(RuntimeError):
        change(conn, tenant, me, a, ("price", "52000"), ("hotel", "Riu"))
    assert row(conn, a, "sale_price", "hotel", "version") == (Decimal("50000.00"), "", 1)


# ---- cancelling (CAN-01 to CAN-07) ----

def test_a_sale_becomes_cancelled_and_a_quote_lost_with_the_reason_and_nothing_is_deleted(conn, who):
    tenant, me, _ = who
    s, q = sale(conn, tenant, me), quote(conn, tenant, me, "Pedro Luna Soto", "Oaxaca")
    done_sale = cancel_operation(conn, tenant, me, False, operation_id=s, reason="Mejor precio afuera", detail="otra agencia")
    done_quote = cancel_operation(conn, tenant, me, False, operation_id=q, reason="Sin respuesta")
    assert (done_sale.new_status, done_quote.new_status) == ("cancelled", "lost")
    assert row(conn, s, "status", "closure_reason", "closure_detail", "version") == ("cancelled", "Mejor precio afuera", "otra agencia", 2)
    assert row(conn, q, "status", "closure_reason") == ("lost", "Sin respuesta")
    assert [(h[1], h[2], h[3]) for h in history(conn, s) if h[0] == "cancelled"] == [("status", "active", "cancelled"), ("closure_reason", None, "Mejor precio afuera")]


@pytest.mark.parametrize("reason", [r.value for r in ClosureReason])
def test_every_reason_of_the_list_is_accepted_including_data_entry_error_which_stays_visible(conn, who, reason):
    tenant, me, _ = who
    a = sale(conn, tenant, me)
    cancel_operation(conn, tenant, me, False, operation_id=a, reason=reason)
    assert row(conn, a, "closure_reason") == (reason,) and load_operation(conn, tenant, a) is not None   # CAN-07: still there to be listed


def test_a_reason_outside_the_list_is_refused(conn, who):
    tenant, me, _ = who
    a = sale(conn, tenant, me)
    with pytest.raises(ChangeConflict, match="no es uno de la lista"):
        cancel_operation(conn, tenant, me, False, operation_id=a, reason="porque sí")
    assert row(conn, a, "status") == ("active",)


def test_cancelling_twice_or_by_someone_else_or_with_a_stale_version_is_refused(conn, who):
    tenant, me, colleague = who
    a = sale(conn, tenant, me)
    with pytest.raises(ChangeConflict, match="solo quien registró"):
        cancel_operation(conn, tenant, colleague, False, operation_id=a, reason="Otro")
    with pytest.raises(ChangeConflict, match="cambió mientras confirmabas"):
        cancel_operation(conn, tenant, me, False, operation_id=a, reason="Otro", version_read=99)
    cancel_operation(conn, tenant, colleague, True, operation_id=a, reason="Otro")                         # the franchise owner may
    with pytest.raises(ChangeConflict, match="ya está cancelada"):
        cancel_operation(conn, tenant, me, False, operation_id=a, reason="Otro")


def test_two_cancellations_at_the_same_instant_cancel_once(conn, who):
    tenant, me, _ = who
    a = sale(conn, tenant, me)
    seen = load_operation(conn, tenant, a).version
    outcomes = []

    def attempt():
        own = psycopg.connect(DSN)
        try:
            cancel_operation(own, tenant, me, False, operation_id=a, reason="Otro", version_read=seen)
            outcomes.append("cancelled")
        except ChangeConflict:
            outcomes.append("refused")
        finally:
            own.close()

    threads = [threading.Thread(target=attempt) for _ in range(2)]
    [t.start() for t in threads]
    [t.join(timeout=30) for t in threads]
    assert sorted(outcomes) == ["cancelled", "refused"] and len([h for h in history(conn, a) if h[1] == "status"]) == 1


def test_cancelling_turns_off_the_reminders_and_keeps_the_documents_and_the_payments(conn, who):
    tenant, me, _ = who
    a = sale(conn, tenant, me)
    with conn.cursor() as cur:
        cur.execute("INSERT INTO notifications (tenant_id, vendedor_id, type, operation_id, expires_at, status) VALUES (%s, %s, 'payment_due_soon', %s, now() + interval '1 day', 'pending')", (tenant, me, a))
        cur.execute("INSERT INTO notifications (tenant_id, vendedor_id, type, operation_id, expires_at, status) VALUES (%s, %s, 'upcoming_trip', %s, now(), 'sent')", (tenant, me, a))
        cur.execute("INSERT INTO payments (tenant_id, operation_id, amount, date) VALUES (%s, %s, 10000, '2026-09-20')", (tenant, a))
        cur.execute("INSERT INTO documents (tenant_id, operation_id, type, file_name, storage_key) VALUES (%s, %s, 'voucher', 'v.pdf', 'k/v.pdf')", (tenant, a))
    conn.commit()
    done = cancel_operation(conn, tenant, me, False, operation_id=a, reason="Desistió")
    assert done.notifications_dismissed == 1 and done.payments == payments_of(conn, tenant, a) and done.payments.total == Decimal("10000.00") and done.payments.count == 1
    with conn.cursor() as cur:
        cur.execute("SELECT status FROM notifications WHERE operation_id = %s ORDER BY id", (a,))
        assert cur.fetchall() == [("dismissed",), ("sent",)]                                           # only the ones still waiting
        cur.execute("SELECT count(*) FROM documents WHERE operation_id = %s", (a,))
        assert cur.fetchone() == (1,)
        cur.execute("SELECT count(*) FROM payments WHERE operation_id = %s", (a,))
        assert cur.fetchone() == (1,)                                                                  # recorded, never touched: no refunds are computed


# ---- reactivating (CAN-05, decided by Edgar 2026-10-01): the franchise owner only ----

def test_the_franchise_owner_brings_a_cancelled_sale_and_a_lost_quote_back_with_the_history(conn, who):
    from staff_bot_v2.nodes.change_tools import reactivate_operation
    tenant, me, _ = who
    s, q = sale(conn, tenant, me), quote(conn, tenant, me, "Pedro Luna Soto", "Oaxaca")
    cancel_operation(conn, tenant, me, False, operation_id=s, reason="Mejor precio afuera", detail="otra agencia")
    cancel_operation(conn, tenant, me, False, operation_id=q, reason="Sin respuesta")
    back_sale = reactivate_operation(conn, tenant, me, True, operation_id=s)
    back_quote = reactivate_operation(conn, tenant, me, True, operation_id=q)
    assert (back_sale.previous_status, back_sale.previous_reason, back_quote.previous_status) == ("cancelled", "Mejor precio afuera", "lost")
    assert row(conn, s, "status", "closure_reason", "closure_detail", "version") == ("active", None, "", 3)
    assert row(conn, q, "status", "closure_reason") == ("active", None)
    assert [(h[1], h[2], h[3]) for h in history(conn, s) if h[0] == "reactivated"] == [("status", "cancelled", "active"), ("closure_reason", "Mejor precio afuera", None)]


def test_only_the_franchise_owner_reactivates_and_only_what_is_closed_and_with_the_version_it_was_seen(conn, who):
    from staff_bot_v2.nodes.change_tools import reactivate_operation
    tenant, me, _ = who
    a = sale(conn, tenant, me)
    with pytest.raises(ChangeConflict, match="ya está activa"):
        reactivate_operation(conn, tenant, me, True, operation_id=a)
    cancel_operation(conn, tenant, me, False, operation_id=a, reason="Desistió")
    with pytest.raises(ChangeConflict, match="dueño de la franquicia"):
        reactivate_operation(conn, tenant, me, False, operation_id=a)                                # not even the person who registered it
    with pytest.raises(ChangeConflict, match="cambió mientras confirmabas"):
        reactivate_operation(conn, tenant, me, True, operation_id=a, version_read=1)
    assert row(conn, a, "status") == ("cancelled",)
    other = make_tenant(conn)
    with pytest.raises(ChangeConflict):
        reactivate_operation(conn, other, make_salesperson(conn, other), True, operation_id=a)       # another franchise's: it does not exist there


def test_two_reactivations_at_the_same_instant_reactivate_once(conn, who):
    from staff_bot_v2.nodes.change_tools import reactivate_operation
    tenant, me, _ = who
    a = sale(conn, tenant, me)
    cancel_operation(conn, tenant, me, False, operation_id=a, reason="Desistió")
    seen = load_operation(conn, tenant, a).version
    outcomes = []

    def attempt():
        own = psycopg.connect(DSN)
        try:
            reactivate_operation(own, tenant, me, True, operation_id=a, version_read=seen)
            outcomes.append("reactivated")
        except ChangeConflict:
            outcomes.append("refused")
        finally:
            own.close()

    threads = [threading.Thread(target=attempt) for _ in range(2)]
    [t.start() for t in threads]
    [t.join(timeout=30) for t in threads]
    assert sorted(outcomes) == ["reactivated", "refused"]


def test_what_cancelling_turned_off_is_not_turned_back_on(conn, who):
    from staff_bot_v2.nodes.change_tools import reactivate_operation
    tenant, me, _ = who
    a = sale(conn, tenant, me)
    with conn.cursor() as cur:
        cur.execute("INSERT INTO notifications (tenant_id, vendedor_id, type, operation_id, expires_at, status) VALUES (%s, %s, 'payment_due_soon', %s, now() + interval '1 day', 'pending')", (tenant, me, a))
    conn.commit()
    cancel_operation(conn, tenant, me, False, operation_id=a, reason="Desistió")
    reactivate_operation(conn, tenant, me, True, operation_id=a)
    with conn.cursor() as cur:
        cur.execute("SELECT status FROM notifications WHERE operation_id = %s", (a,))
        assert cur.fetchall() == [("dismissed",)]                                                      # said in the summary: the reminders subgraph will create new ones


def test_a_date_typed_in_a_change_makes_a_month_dated_sale_a_day_dated_one(conn, who):
    tenant, me, _ = who
    a = sale(conn, tenant, me)
    with conn.cursor() as cur:
        cur.execute("UPDATE operations SET sale_date = '2026-08-01', sale_date_precision = 'month' WHERE id = %s", (a,))
    conn.commit()
    change(conn, tenant, me, a, ("price", "51000"))
    assert row(conn, a, "sale_date", "sale_date_precision") == (date(2026, 8, 1), "month")      # another change leaves it a month
    change(conn, tenant, me, a, ("operation_date", "2026-08-17"))
    assert row(conn, a, "sale_date", "sale_date_precision") == (date(2026, 8, 17), "day")


def test_with_pesos_only_a_change_to_another_currency_is_refused_and_one_to_pesos_is_not(conn, who, monkeypatch):
    from staff_bot_v2.nodes.change_tools import Change, load_operation, refusal
    tenant, me, _ = who
    a = sale(conn, tenant, me)
    monkeypatch.setenv("PESOS_ONLY", "1")
    operation = load_operation(conn, tenant, a)
    assert "solo manejo pesos" in refusal(operation, [Change("currency", "USD")], salesperson_id=me, is_owner=False)
    assert refusal(operation, [Change("currency", "MXN")], salesperson_id=me, is_owner=False) is None
