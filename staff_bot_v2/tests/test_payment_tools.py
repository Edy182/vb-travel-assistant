# -*- coding: utf-8 -*-
"""Payments, the database half (document 10; rules PAG-01 to PAG-09) against a real Postgres: the balance, idempotency, correction with a new row, permissions, concurrency."""
import os
import threading
from datetime import date
from decimal import Decimal

import psycopg
import pytest

from staff_bot_v2.nodes.payment_tools import (PaymentConflict, active_payments, correct_payment, find_identical_payment, find_operations, load_sale, recent_sales,
                                              record_payment)
from staff_bot_v2.tests._factories import make_salesperson, make_tenant
from staff_bot_v2.tests.test_convert_quote import quote
from staff_bot_v2.tests.test_register_flow import conn  # noqa: F401

DSN = os.environ.get("STAFF_BOT_DEV_DATABASE_URL")
DAY = date(2026, 9, 20)


@pytest.fixture()
def who(conn):
    tenant = make_tenant(conn)
    return tenant, make_salesperson(conn, tenant), make_salesperson(conn, tenant)


def sale(conn, tenant, person, client="Norma Beltrán Ríos", destination="Los Cabos", **kw):
    return quote(conn, tenant, person, client, destination, kind="sale", price=kw.pop("price", "50000"), **kw)


def pay(conn, tenant, person, operation_id, amount="10000", key="k1", **kw):
    return record_payment(conn, tenant, person, operation_id=operation_id, amount=Decimal(amount), pay_date=kw.pop("pay_date", DAY), idempotency_key=key, **kw)


def rows(conn, operation_id):
    with conn.cursor() as cur:
        cur.execute("SELECT id, amount, currency, status, corrects_payment_id, original_amount, original_currency FROM payments WHERE operation_id = %s ORDER BY id", (operation_id,))
        return cur.fetchall()


# ---- the balance is computed from current payments (PAG-09) ----

def test_a_payment_is_recorded_in_the_sales_currency_and_the_balance_is_what_is_left(conn, who):
    tenant, me, _ = who
    a = sale(conn, tenant, me)
    written = pay(conn, tenant, me, a, "10000")
    assert (written.balance, written.already, written.client, written.destination, written.currency) == (Decimal("40000"), False, "Norma Beltrán Ríos", "Los Cabos", "MXN")
    assert [(r[1], r[2], r[3]) for r in rows(conn, a)] == [(Decimal("10000.00"), "MXN", "active")]
    assert pay(conn, tenant, me, a, "5000", "k2").balance == Decimal("35000")
    assert load_sale(conn, tenant, a).balance == Decimal("35000")


def test_a_payment_larger_than_the_balance_leaves_a_credit_and_is_not_blocked(conn, who):
    tenant, me, _ = who
    a = sale(conn, tenant, me, price="1000")
    assert pay(conn, tenant, me, a, "1500").balance == Decimal("-500")                     # PAG-06: negative balance = credit in favour of the client


def test_a_payment_writes_a_history_row(conn, who):
    tenant, me, _ = who
    a = sale(conn, tenant, me)
    written = pay(conn, tenant, me, a)
    with conn.cursor() as cur:
        cur.execute("SELECT entity, entity_id, action, field, after FROM history WHERE entity = 'payment' AND entity_id = %s", (written.payment_id,))
        assert cur.fetchall() == [("payment", written.payment_id, "created", "amount", "10000.00")]


def test_a_payment_in_another_currency_keeps_the_original_and_the_equivalent(conn, who):
    tenant, me, _ = who
    a = sale(conn, tenant, me)
    pay(conn, tenant, me, a, "5500", original_amount=Decimal("300"), original_currency="USD")      # 300 USD worth 5,500 MXN, as the person said
    assert rows(conn, a)[0][1:3] == (Decimal("5500.00"), "MXN") and rows(conn, a)[0][5:7] == (Decimal("300.00"), "USD")
    assert load_sale(conn, tenant, a).balance == Decimal("44500")


@pytest.mark.parametrize("amount", ["0", "-5", "100000001"])
def test_an_amount_that_is_not_positive_or_absurd_is_refused_and_nothing_is_written(conn, who, amount):
    tenant, me, _ = who
    a = sale(conn, tenant, me)
    with pytest.raises(PaymentConflict):
        pay(conn, tenant, me, a, amount)
    assert rows(conn, a) == []


# ---- idempotency (document 10, decision 4) ----

def test_the_same_key_twice_is_one_payment_and_the_second_returns_the_first(conn, who):
    tenant, me, _ = who
    a = sale(conn, tenant, me)
    first = pay(conn, tenant, me, a, "10000", "proposal:1")
    second = pay(conn, tenant, me, a, "10000", "proposal:1")
    assert second.payment_id == first.payment_id and second.already is True and len(rows(conn, a)) == 1 and second.balance == Decimal("40000")


def test_two_taps_at_the_same_instant_write_one_payment(conn, who):
    tenant, me, _ = who
    a = sale(conn, tenant, me)
    results, errors = [], []

    def tap():
        connection = psycopg.connect(DSN)
        try:
            results.append(pay(connection, tenant, me, a, "10000", "proposal:race"))
        except Exception as error:  # noqa: BLE001
            errors.append(error)
        finally:
            connection.close()

    threads = [threading.Thread(target=tap) for _ in range(2)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert not errors and len(rows(conn, a)) == 1 and sorted(r.already for r in results) == [False, True]


# ---- only a sale, only its owner or the franchise owner (PAG-05) ----

@pytest.mark.parametrize("kind,status", [("quote", "active"), ("quote", "lost"), ("sale", "cancelled")])
def test_a_quote_a_lost_quote_and_a_cancelled_sale_accept_no_payments(conn, who, kind, status):
    tenant, me, _ = who
    a = quote(conn, tenant, me, "Norma Beltrán Ríos", "Los Cabos", kind=kind, status=status if kind == "quote" else "active")
    if kind == "sale":
        with conn.cursor() as cur:
            cur.execute("UPDATE operations SET status = 'cancelled', closure_reason = 'Otro' WHERE id = %s", (a,))
        conn.commit()
    with pytest.raises(PaymentConflict):
        pay(conn, tenant, me, a)
    assert rows(conn, a) == []


def test_anyone_of_the_franchise_logs_a_payment_on_any_of_its_sales(conn, who):
    """Decided by Edgar (2026-09-30): every salesperson registers payments, not only the sale's owner."""
    tenant, me, colleague = who
    a = sale(conn, tenant, me)
    assert pay(conn, tenant, colleague, a, "1000", "k-colleague").balance == Decimal("49000")
    assert pay(conn, tenant, me, a, "1000", "k-mine").balance == Decimal("48000")


def test_another_franchises_sale_is_never_written_to(conn, who):
    tenant, me, _ = who
    other = make_tenant(conn)
    foreign = sale(conn, other, make_salesperson(conn, other))
    with pytest.raises(PaymentConflict):
        pay(conn, tenant, me, foreign)
    assert rows(conn, foreign) == [] and load_sale(conn, tenant, foreign) is None


def test_a_sale_that_changed_since_the_summary_refuses_the_write(conn, who):
    tenant, me, _ = who
    a = sale(conn, tenant, me)
    version = load_sale(conn, tenant, a).version
    with conn.cursor() as cur:
        cur.execute("UPDATE operations SET version = version + 1 WHERE id = %s", (a,))
    conn.commit()
    with pytest.raises(PaymentConflict):
        pay(conn, tenant, me, a, version_read=version)
    assert rows(conn, a) == []


# ---- correcting: a new row, the original marked, history (PAG-08) ----

def test_a_correction_marks_the_original_adds_a_new_row_pointing_at_it_and_the_balance_follows(conn, who):
    tenant, me, _ = who
    a = sale(conn, tenant, me)
    first = pay(conn, tenant, me, a, "10000", "p1")
    fixed = correct_payment(conn, tenant, me, payment_id=first.payment_id, amount=Decimal("4000"), pay_date=DAY, idempotency_key="p2")
    assert fixed.balance == Decimal("46000") and fixed.before_amount == Decimal("10000.00") and fixed.already is False
    old, new = rows(conn, a)
    assert (old[3], new[3], new[4], new[1]) == ("corrected", "active", old[0], Decimal("4000.00"))
    assert [p.amount for p in active_payments(conn, tenant, a)] == [Decimal("4000.00")]
    with conn.cursor() as cur:
        cur.execute("SELECT field, before, after FROM history WHERE entity = 'payment' AND action = 'corrected' AND entity_id = %s", (fixed.payment_id,))
        assert cur.fetchall() == [("amount", "10000.00", "4000.00")]


def test_correcting_the_date_only_records_the_date_change(conn, who):
    tenant, me, _ = who
    a = sale(conn, tenant, me)
    first = pay(conn, tenant, me, a, "10000", "p1")
    fixed = correct_payment(conn, tenant, me, payment_id=first.payment_id, amount=Decimal("10000"), pay_date=date(2026, 9, 18), idempotency_key="p2")
    with conn.cursor() as cur:
        cur.execute("SELECT field, before, after FROM history WHERE entity = 'payment' AND action = 'corrected' AND entity_id = %s", (fixed.payment_id,))
        assert cur.fetchall() == [("date", "2026-09-20", "2026-09-18")]


def test_a_payment_that_was_already_corrected_cannot_be_corrected_again_and_a_retry_returns_the_first_result(conn, who):
    tenant, me, _ = who
    a = sale(conn, tenant, me)
    first = pay(conn, tenant, me, a, "10000", "p1")
    done = correct_payment(conn, tenant, me, payment_id=first.payment_id, amount=Decimal("4000"), pay_date=DAY, idempotency_key="p2")
    with pytest.raises(PaymentConflict):
        correct_payment(conn, tenant, me, payment_id=first.payment_id, amount=Decimal("3000"), pay_date=DAY, idempotency_key="p3")
    again = correct_payment(conn, tenant, me, payment_id=first.payment_id, amount=Decimal("4000"), pay_date=DAY, idempotency_key="p2")
    assert again.already is True and again.payment_id == done.payment_id and len(rows(conn, a)) == 2


def test_two_payments_and_a_correction_give_the_right_balance(conn, who):
    """The slice's done criterion (document 21, slice 5)."""
    tenant, me, _ = who
    a = sale(conn, tenant, me, price="50000")
    one = pay(conn, tenant, me, a, "10000", "p1")
    pay(conn, tenant, me, a, "5000", "p2")
    correct_payment(conn, tenant, me, payment_id=one.payment_id, amount=Decimal("12000"), pay_date=DAY, idempotency_key="p3")
    assert load_sale(conn, tenant, a).balance == Decimal("33000")


def test_a_colleague_may_correct_a_payment_but_another_franchises_payment_does_not_exist(conn, who):
    tenant, me, colleague = who
    a = sale(conn, tenant, me)
    first = pay(conn, tenant, me, a)
    other = make_tenant(conn)
    with pytest.raises(PaymentConflict):
        correct_payment(conn, other, make_salesperson(conn, other), payment_id=first.payment_id, amount=Decimal("1"), pay_date=DAY, idempotency_key="y")
    fixed = correct_payment(conn, tenant, colleague, payment_id=first.payment_id, amount=Decimal("4000"), pay_date=DAY, idempotency_key="z")
    assert fixed.balance == Decimal("46000") and len(rows(conn, a)) == 2


def test_a_failure_halfway_leaves_nothing(conn, who, monkeypatch):
    tenant, me, _ = who
    a = sale(conn, tenant, me)
    first = pay(conn, tenant, me, a)
    from staff_bot_v2.nodes import payment_tools
    monkeypatch.setattr(payment_tools, "_balance", lambda *args: (_ for _ in ()).throw(RuntimeError("boom")))
    with pytest.raises(RuntimeError):
        correct_payment(conn, tenant, me, payment_id=first.payment_id, amount=Decimal("4000"), pay_date=DAY, idempotency_key="p2")
    assert [(r[3], r[1]) for r in rows(conn, a)] == [("active", Decimal("10000.00"))]    # the original is still the current one


# ---- finding things ----

def test_a_payment_identical_in_amount_date_and_sale_is_found(conn, who):
    tenant, me, _ = who
    a = sale(conn, tenant, me)
    pay(conn, tenant, me, a, "10000")
    assert find_identical_payment(conn, tenant, a, Decimal("10000"), DAY) is not None
    assert find_identical_payment(conn, tenant, a, Decimal("10000"), date(2026, 9, 21)) is None
    assert find_identical_payment(conn, tenant, a, Decimal("9999"), DAY) is None


def test_the_finder_needs_every_word_finds_quotes_too_and_puts_active_sales_first(conn, who):
    tenant, me, _ = who
    quote(conn, tenant, me, "Julián Rivas Carmona", "Cancún")                                 # a quote of the same client
    sold = sale(conn, tenant, me, "Julián Rivas Carmona", "Japón")
    sale(conn, tenant, me, "Julián Soto Vega", "Mérida")
    found = find_operations(conn, tenant, "Julián Rivas")
    assert [m.type for m in found] == ["sale", "quote"] and found[0].id == sold
    assert find_operations(conn, tenant, "Julián Ortega") == []
    assert {m.client for m in find_operations(conn, tenant, "Julián")} == {"Julián Rivas Carmona", "Julián Soto Vega"}


def test_the_latest_sales_are_active_sales_only_and_of_this_franchise(conn, who):
    tenant, me, _ = who
    a = sale(conn, tenant, me)
    quote(conn, tenant, me, "Pedro Luna Soto", "Oaxaca")
    other = make_tenant(conn)
    sale(conn, other, make_salesperson(conn, other), "Ajeno Ajeno", "Roma")
    assert [m.id for m in recent_sales(conn, tenant)] == [a]


def test_the_words_the_router_adds_around_a_name_do_not_stop_the_lookup_and_a_reference_of_only_those_finds_nothing(conn):
    from staff_bot_v2.nodes.find_operation import significant_words
    tenant = make_tenant(conn)
    me = make_salesperson(conn, tenant)
    marisol = quote(conn, tenant, me, "Marisol Ruiz", "Cancún", kind="sale")
    assert [m.id for m in find_operations(conn, tenant, "la venta de marisol")] == [marisol]          # the first real chat of change and cancel: "cancela la venta de marisol"
    assert [m.id for m in find_operations(conn, tenant, "la cotización de Marisol Ruiz")] == [marisol]
    assert find_operations(conn, tenant, "la venta") == [] and find_operations(conn, tenant, "") == []
    assert significant_words("La Venta de Julián") == "julian" and significant_words("del Valle") == "valle" and significant_words(None) == ""
