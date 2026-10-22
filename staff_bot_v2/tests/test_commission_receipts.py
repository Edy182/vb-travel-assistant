# -*- coding: utf-8 -*-
"""The commission a wholesaler paid, per sale (document 52; `nodes/commission_tools.py`, `panel_commission.py`). The write rules (who, which sale, how much, which day, a retry) straight on the function; the
panel's routes through Flask's test client (what the form adds: values parsed, who may even look, the totals the screens read)."""
from datetime import date
from decimal import Decimal

import pytest

from staff_bot_v2.nodes.commission_tools import CommissionConflict, receipts_of, record_receipt, void_receipt
from staff_bot_v2.tests._factories import make_salesperson, make_tenant
from staff_bot_v2.tests.test_convert_quote import quote
from staff_bot_v2.tests.test_panel_api import Panel
from staff_bot_v2.tests.test_panel_create import as_person
from staff_bot_v2.tests.test_webhook import conn, link_secret  # noqa: F401

TODAY = date(2026, 10, 21)


@pytest.fixture()
def world(conn):
    tenant = make_tenant(conn)
    owner = make_salesperson(conn, tenant, owner=True)
    seller = make_salesperson(conn, tenant)
    other = make_salesperson(conn, tenant)
    return conn, tenant, owner, seller, other


def a_sale(conn, tenant, person, commission="3000", price="50000"):
    return quote(conn, tenant, person, "Norma Beltrán Ríos", "Los Cabos", kind="sale", price=price, commission=commission)


def receive(conn, tenant, person, operation, amount, *, owner=False, **kw):
    return record_receipt(conn, tenant, person, owner, operation_id=operation, amount=Decimal(amount), received_on=kw.pop("received_on", TODAY), today=TODAY, **kw)


def test_a_receipt_is_recorded_summed_and_left_in_the_history(world):
    conn, tenant, owner, seller, _ = world
    sale = a_sale(conn, tenant, seller)
    first = receive(conn, tenant, seller, sale, "1000")
    second = receive(conn, tenant, seller, sale, "500.50")
    assert (first.received, second.received, second.expected) == (Decimal("1000.00"), Decimal("1500.50"), Decimal("3000"))
    assert [r["monto"] for r in receipts_of(conn, tenant, sale)] == [1000.0, 500.5]
    assert conn.execute("SELECT count(*) FROM history WHERE entity = 'operation' AND entity_id = %s AND action = 'commission_received'", (sale,)).fetchone()[0] == 2


def test_the_received_total_never_goes_over_the_commission(world):
    conn, tenant, _, seller, _ = world
    sale = a_sale(conn, tenant, seller)
    receive(conn, tenant, seller, sale, "2500")
    with pytest.raises(CommissionConflict, match="faltan por cobrar 500.00 de 3000.00"):
        receive(conn, tenant, seller, sale, "600")
    receive(conn, tenant, seller, sale, "500")                                                      # the exact rest is fine
    assert [r["monto"] for r in receipts_of(conn, tenant, sale)] == [2500.0, 500.0]


@pytest.mark.parametrize("kw, match", [({"amount": "0"}, "no es válido"), ({"amount": "-5"}, "no es válido"), ({"amount": "100", "received_on": date(2026, 10, 22)}, "futura")])
def test_a_wrong_amount_or_a_future_day_writes_nothing(world, kw, match):
    conn, tenant, _, seller, _ = world
    sale = a_sale(conn, tenant, seller)
    with pytest.raises(CommissionConflict, match=match):
        receive(conn, tenant, seller, sale, kw.pop("amount"), **kw)
    assert receipts_of(conn, tenant, sale) == []


def test_only_an_open_sale_with_a_commission_has_something_to_collect(world):
    conn, tenant, owner, seller, _ = world
    open_quote = quote(conn, tenant, seller, "Cotiza Solo", "Cancún", kind="quote")
    with pytest.raises(CommissionConflict, match="solo una venta abierta"):
        receive(conn, tenant, seller, open_quote, "100")
    cancelled = a_sale(conn, tenant, seller)
    conn.execute("UPDATE operations SET status = 'cancelled', closure_reason = 'Desistió' WHERE id = %s", (cancelled,))
    conn.commit()
    with pytest.raises(CommissionConflict, match="solo una venta abierta"):
        receive(conn, tenant, seller, cancelled, "100")
    no_commission = a_sale(conn, tenant, seller)
    conn.execute("UPDATE operations SET commission = NULL, settled_on_registration = TRUE WHERE id = %s", (no_commission,))
    conn.commit()
    with pytest.raises(CommissionConflict, match="no tiene comisión"):
        receive(conn, tenant, seller, no_commission, "100")


def test_each_person_records_their_own_sales_and_the_franchise_owner_any(world):
    conn, tenant, owner, seller, other = world
    sale = a_sale(conn, tenant, seller)
    with pytest.raises(CommissionConflict, match="quien la registró o el dueño"):
        receive(conn, tenant, other, sale, "100")
    receive(conn, tenant, owner, sale, "100", owner=True)
    assert [r["monto"] for r in receipts_of(conn, tenant, sale)] == [100.0]


def test_a_retry_with_the_same_key_is_the_same_receipt_and_a_moved_version_is_refused(world):
    conn, tenant, _, seller, _ = world
    sale = a_sale(conn, tenant, seller)
    first = receive(conn, tenant, seller, sale, "1000", idempotency_key="msg-1")
    again = receive(conn, tenant, seller, sale, "1000", idempotency_key="msg-1")
    assert again.already and again.receipt_id == first.receipt_id and again.received == Decimal("1000.00") and len(receipts_of(conn, tenant, sale)) == 1
    with pytest.raises(CommissionConflict, match="cambió mientras"):
        receive(conn, tenant, seller, sale, "10", version_read=99)


def test_a_mistaken_receipt_is_voided_out_of_every_sum_and_the_right_one_recorded(world):
    conn, tenant, owner, seller, other = world
    sale = a_sale(conn, tenant, seller)
    wrong = receive(conn, tenant, seller, sale, "3000")
    with pytest.raises(CommissionConflict, match="quien la registró o el dueño"):
        void_receipt(conn, tenant, other, False, receipt_id=wrong.receipt_id)
    voided = void_receipt(conn, tenant, seller, False, receipt_id=wrong.receipt_id)
    assert voided.received == Decimal(0) and receipts_of(conn, tenant, sale) == []
    with pytest.raises(CommissionConflict, match="ya estaba anulado"):
        void_receipt(conn, tenant, seller, False, receipt_id=wrong.receipt_id)
    assert receive(conn, tenant, seller, sale, "2000").received == Decimal("2000.00")                # the right amount, after the void
    assert conn.execute("SELECT count(*) FROM history WHERE entity_id = %s AND action = 'commission_receipt_voided'", (sale,)).fetchone()[0] == 1


def test_a_sale_cancelled_after_the_wholesaler_paid_can_still_have_its_mistaken_receipt_voided(world):
    conn, tenant, _, seller, _ = world
    sale = a_sale(conn, tenant, seller)
    written = receive(conn, tenant, seller, sale, "1000")
    conn.execute("UPDATE operations SET status = 'cancelled', closure_reason = 'Desistió' WHERE id = %s", (sale,))
    conn.commit()
    assert void_receipt(conn, tenant, seller, False, receipt_id=written.receipt_id).received == Decimal(0)


def test_a_receipt_of_another_franchise_is_not_reachable(world):
    conn, tenant, _, seller, _ = world
    sale = a_sale(conn, tenant, seller)
    stranger_tenant = make_tenant(conn)
    stranger = make_salesperson(conn, stranger_tenant, owner=True)
    with pytest.raises(CommissionConflict, match="ya no existe"):
        receive(conn, stranger_tenant, stranger, sale, "100", owner=True)
    written = receive(conn, tenant, seller, sale, "100")
    with pytest.raises(CommissionConflict, match="ya no existe"):
        void_receipt(conn, stranger_tenant, stranger, True, receipt_id=written.receipt_id)


# ---- the panel

@pytest.fixture()
def panel(conn, tmp_path):
    return Panel(conn, tmp_path)


def test_the_panel_records_lists_and_voids_and_the_sales_and_totals_carry_what_was_received(panel, conn):
    as_person(panel)
    sale = a_sale(conn, panel.tenant, panel.person)
    answer = panel.client.post(f"/api/crm/ventas/{sale}/comisiones-cobradas", json={"monto": "1,200", "fecha": "2026-10-01", "nota": "Mayoreo Sol, transferencia"})
    assert answer.status_code == 201 and answer.get_json()["cobro"] | {"id": 0} == {"id": 0, "cobrado": 1200.0, "comision": 3000.0, "por_cobrar": 1800.0}
    listed = panel.client.get(f"/api/crm/ventas/{sale}/comisiones-cobradas").get_json()["cobros"]
    assert [(c["monto"], c["fecha"], c["nota"]) for c in listed] == [(1200.0, "2026-10-01", "Mayoreo Sol, transferencia")]
    row = next(r for r in panel.client.get("/api/crm/ventas").get_json()["ventas"] if r["id"] == sale)
    assert row["comision"] == 3000 and row["comision_cobrada"] == 1200
    month = panel.client.get("/api/crm/comisiones").get_json()["comisiones"]
    assert sum(r["comision"] for r in month) == 3000 and sum(r["cobrada"] for r in month) == 1200
    assert panel.client.delete(f"/api/crm/comisiones-cobradas/{listed[0]['id']}").get_json()["cobro"]["por_cobrar"] == 3000.0


def test_the_panel_says_what_is_wrong_in_words_and_refuses_a_stranger(panel, conn):
    as_person(panel)
    sale = a_sale(conn, panel.tenant, panel.person)
    url = f"/api/crm/ventas/{sale}/comisiones-cobradas"
    assert panel.client.post(url, json={}).status_code == 422
    assert panel.client.post(url, json={"monto": "abc"}).status_code == 422
    assert panel.client.post(url, json={"monto": "9000"}).status_code == 409                       # more than the commission
    colleague = make_salesperson(conn, panel.tenant)
    as_person(panel, colleague, owner=False)
    assert panel.client.post(url, json={"monto": "100"}).status_code == 409                        # not theirs
    assert panel.client.get(url).status_code == 404                                                # and they cannot even look: it is not their sale and they have no commissions switch


def test_a_person_without_the_commissions_switch_sees_no_received_total_of_the_others(panel, conn):
    as_person(panel)
    sale = a_sale(conn, panel.tenant, panel.person)
    panel.client.post(f"/api/crm/ventas/{sale}/comisiones-cobradas", json={"monto": "500"})
    colleague = make_salesperson(conn, panel.tenant)
    as_person(panel, colleague, owner=False)
    mine = a_sale(conn, panel.tenant, colleague)
    rows = {r["id"]: r for r in panel.client.get("/api/crm/ventas").get_json()["ventas"]}
    assert sale not in rows or rows[sale].get("comision_cobrada") in (None, 0)
    assert mine in rows


# ---- a receipt whose day nobody remembers (2026-10-22, Edgar: «¿y si no recuerdo la fecha?»): it is kept with no day, never with an invented one

def test_the_day_of_a_receipt_may_be_empty_in_the_database(conn):
    assert conn.execute("SELECT is_nullable FROM information_schema.columns WHERE table_name = 'commission_receipts' AND column_name = 'received_on'").fetchone()[0] == "YES"


def test_a_receipt_with_no_day_is_kept_with_no_day_and_listed_after_the_ones_that_have_one(world):
    conn, tenant, _, seller, _ = world
    sale = a_sale(conn, tenant, seller)
    receive(conn, tenant, seller, sale, "500", received_on=None)
    receive(conn, tenant, seller, sale, "700", received_on=date(2026, 10, 1))
    assert [(r["monto"], r["fecha"]) for r in receipts_of(conn, tenant, sale)] == [(700.0, "2026-10-01"), (500.0, None)]
    assert receive(conn, tenant, seller, sale, "100", received_on=None).received == Decimal("1300.00")      # it counts in the total like any other


def test_the_panel_keeps_an_empty_day_empty_and_does_not_fill_it_with_today(panel, conn):
    as_person(panel)
    sale = a_sale(conn, panel.tenant, panel.person)
    url = f"/api/crm/ventas/{sale}/comisiones-cobradas"
    assert panel.client.post(url, json={"monto": "300", "fecha": ""}).status_code == 201                  # the form sends it empty when the person says «no recuerdo la fecha»
    assert panel.client.post(url, json={"monto": "200"}).status_code == 201                                # and a client that sends no day at all is the same
    assert [c["fecha"] for c in panel.client.get(url).get_json()["cobros"]] == [None, None]
    assert panel.client.post(url, json={"monto": "100", "fecha": "2999-01-01"}).status_code == 409         # a day in the future is still refused: only «no day» is new
