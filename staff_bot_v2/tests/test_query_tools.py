# -*- coding: utf-8 -*-
"""The read-only tools of the query subgraph (document 07; rules CST-01, CST-04, CST-05) against a real Postgres: permissions, the franchise wall, the read-only role, figures."""
import os
from datetime import date
from decimal import Decimal

import psycopg
import pytest

from staff_bot_v2.nodes import query_tools as tools
from staff_bot_v2.nodes.query_tools import aggregate_summary, look_up_supplier, operation_detail, search_operations
from staff_bot_v2.schema import READER_ROLE
from staff_bot_v2.tests._factories import make_salesperson, make_tenant
from staff_bot_v2.tests.test_convert_quote import quote
from staff_bot_v2.tests.test_register_flow import conn  # noqa: F401

TODAY = date(2026, 9, 29)


def user_of(tenant, person, *, owner=False, **granted):
    return {"tenant_id": tenant, "salesperson_id": person, "name": "x", "role": "owner" if owner else "salesperson", "timezone": "America/Mexico_City", "permissions": granted}


@pytest.fixture()
def who(conn):
    tenant = make_tenant(conn)
    return tenant, make_salesperson(conn, tenant), make_salesperson(conn, tenant)


def pay(conn, tenant, operation_id, amount, *, status="active"):
    with conn.cursor() as cur:
        cur.execute("INSERT INTO payments (tenant_id, operation_id, amount, date, status) VALUES (%s, %s, %s, '2026-09-20', %s)", (tenant, operation_id, amount, status))
    conn.commit()


def set_dates(conn, operation_id, **columns):
    with conn.cursor() as cur:  # one statement: the table checks the return date against the departure date on every row it writes
        cur.execute(f"UPDATE operations SET {', '.join(f'{column} = %s' for column in columns)} WHERE id = %s", (*columns.values(), operation_id))
    conn.commit()


# ---- search_operations ----

def test_a_client_name_finds_the_operation_with_every_word_and_says_how_many_there_were(conn, who):
    tenant, me, _ = who
    julian = quote(conn, tenant, me, "Julián Rivas Carmona", "Cancún", kind="sale", price="48000")
    quote(conn, tenant, me, "Julián Soto Vega", "Mérida")
    found = search_operations(conn, user_of(tenant, me), client="Julián Rivas")
    assert found["total"] == 1 and found["ids"] == [julian] and found["operations"][0]["client"] == "Julián Rivas Carmona"
    assert search_operations(conn, user_of(tenant, me), client="Julián")["total"] == 2
    assert search_operations(conn, user_of(tenant, me), client="Julián Ortega")["total"] == 0      # every word has to match


def test_a_list_shows_at_most_five_and_says_the_total(conn, who):
    tenant, me, _ = who
    for index in range(7):
        quote(conn, tenant, me, f"Cliente Número{index} Prueba", "Cancún")
    found = search_operations(conn, user_of(tenant, me), destination="Cancún")
    assert (found["total"], found["shown"], len(found["operations"])) == (7, 5, 5)


def test_whoever_may_see_all_sees_every_sale_of_the_franchise_but_a_commission_only_to_its_owner_and_the_franchise_owner(conn, who):
    tenant, me, colleague = who
    mine = quote(conn, tenant, me, "Norma Beltrán Ríos", "Los Cabos", kind="sale", commission="3000")
    theirs = quote(conn, tenant, colleague, "Pedro Luna Soto", "Oaxaca", kind="sale", commission="4500")
    as_me = {op["client"]: op for op in search_operations(conn, user_of(tenant, me, see_all=True))["operations"]}
    assert as_me["Norma Beltrán Ríos"]["commission"] == "3000.00"
    assert as_me["Pedro Luna Soto"]["commission"].startswith("(") and "4500" not in as_me["Pedro Luna Soto"]["commission"]
    assert as_me["Pedro Luna Soto"]["destination"] == "Oaxaca"                                    # the sale itself is visible to everyone
    as_owner = {op["client"]: op for op in search_operations(conn, user_of(tenant, make_salesperson(conn, tenant, owner=True), owner=True))["operations"]}
    assert as_owner["Pedro Luna Soto"]["commission"] == "4500.00" and mine and theirs


def test_another_franchise_is_never_seen_even_by_folio_or_by_id(conn, who):
    tenant, me, _ = who
    other = make_tenant(conn)
    foreign = quote(conn, other, make_salesperson(conn, other), "Julián Otro Otro", "Cancún", kind="sale")
    assert search_operations(conn, user_of(tenant, me), client="Julián Otro")["total"] == 0
    assert search_operations(conn, user_of(tenant, me), operation_id=foreign)["total"] == 0
    assert operation_detail(conn, user_of(tenant, me), foreign) is None


def test_the_balance_of_a_sale_is_computed_from_active_payments_only(conn, who):
    tenant, me, _ = who
    sale = quote(conn, tenant, me, "Norma Beltrán Ríos", "Los Cabos", kind="sale", price="50000")
    pay(conn, tenant, sale, "10000")
    pay(conn, tenant, sale, "5000", status="corrected")                                           # a corrected payment does not count
    [op] = search_operations(conn, user_of(tenant, me), client="Norma")["operations"]
    assert (op["paid"], op["balance"]) == ("10000.00", "40000.00")


def test_a_quote_has_no_balance_and_a_sale_keeps_what_it_was_quoted_at(conn, who):
    tenant, me, _ = who
    quote(conn, tenant, me, "Luis Duarte Paz", "Japón")
    [op] = search_operations(conn, user_of(tenant, me), client="Luis Duarte")["operations"]
    assert op["type"] == "quote" and "balance" not in op and op["price"] == "48000.00" and op["quoted_on"] == "2026-09-01"


def test_filters_by_type_status_folio_and_the_date_of_the_trip(conn, who):
    tenant, me, _ = who
    sale = quote(conn, tenant, me, "Norma Beltrán Ríos", "Los Cabos", kind="sale")
    lost = quote(conn, tenant, me, "Ana Duarte Ruiz", "Oaxaca", status="lost")
    set_dates(conn, sale, departure_date=date(2026, 12, 20), return_date=date(2026, 12, 27))
    set_dates(conn, lost, departure_date=date(2027, 5, 1), return_date=date(2027, 5, 8))
    mine = user_of(tenant, me)
    assert search_operations(conn, mine, type="sale")["ids"] == [sale]
    assert search_operations(conn, mine, status="lost")["ids"] == [lost]
    with conn.cursor() as cur:
        cur.execute("SELECT folio_number FROM operations WHERE id = %s", (sale,))
        folio = cur.fetchone()[0]
    assert search_operations(conn, mine, folio_number=folio)["ids"] == [sale]
    assert search_operations(conn, mine, date_field="departure", date_from=date(2026, 12, 1), date_to=date(2026, 12, 31))["ids"] == [sale]
    assert search_operations(conn, mine, date_field="departure", date_from=date(2028, 1, 1))["total"] == 0


def test_a_hostile_text_is_only_ever_a_parameter(conn, who):
    tenant, me, _ = who
    quote(conn, tenant, me, "Julián Rivas Carmona", "Cancún")
    assert search_operations(conn, user_of(tenant, me), client="x'); DROP TABLE operations; --")["total"] == 0
    assert search_operations(conn, user_of(tenant, me), client="Julián")["total"] == 1


def test_the_detail_of_an_operation_brings_its_flights_in_the_franchise_zone_and_its_passengers(conn, who):
    tenant, me, _ = who
    sale = quote(conn, tenant, me, "Javier Mora Díaz", "Cancún", kind="sale")
    with conn.cursor() as cur:
        cur.execute("INSERT INTO flights (tenant_id, operation_id, leg, airline, number, origin, destination, departs_at, arrives_at) "
                    "VALUES (%s, %s, 'outbound', 'Volaris', 'Y4 123', 'MEX', 'CUN', '2026-12-20 14:30+00', '2026-12-20 17:10+00')", (tenant, sale))
        cur.execute("INSERT INTO passengers (tenant_id, operation_id, name, is_primary) VALUES (%s, %s, 'Javier Mora Díaz', TRUE)", (tenant, sale))
    conn.commit()
    [op] = operation_detail(conn, user_of(tenant, me), sale)["operations"]
    assert op["flights"] == [{"leg": "outbound", "airline": "Volaris", "number": "Y4 123", "from": "MEX", "to": "CUN", "departs": "2026-12-20 08:30", "arrives": "2026-12-20 11:10"}]
    assert op["passengers"][0]["name"] == "Javier Mora Díaz"


def test_the_detail_of_an_operation_lists_its_active_payments_and_never_a_corrected_one(conn, who):
    from staff_bot_v2.nodes.payment_tools import correct_payment
    from staff_bot_v2.tests.test_payment_tools import pay
    tenant, me, _ = who
    sale = quote(conn, tenant, me, "Julian Rivas", "Cancún", kind="sale")
    pay(conn, tenant, me, sale, "23000", "k1", pay_date=date(2026, 9, 30))
    second = pay(conn, tenant, me, sale, "25000", "k2", pay_date=date(2026, 9, 29))
    correct_payment(conn, tenant, me, payment_id=second.payment_id, amount=Decimal("15000"), original_amount=None, original_currency=None, pay_date=date(2026, 9, 29),
                    idempotency_key="k3", version_read=None, proposal_id=None, commit=True)
    [op] = operation_detail(conn, user_of(tenant, me), sale)["operations"]
    assert [(p["amount"], p["date"]) for p in op["payments"]] == [("15000.00", "2026-09-29"), ("23000.00", "2026-09-30")]


def test_a_look_up_with_no_name_lists_the_directory_at_most_five_and_says_how_many_there_are(conn, who):
    from staff_bot_v2.nodes.supplier_tools import create_supplier
    tenant, me, _ = who
    for name in ("Alfa", "Beta", "Gama", "Delta", "Epsilon", "Zeta"):
        create_supplier(conn, tenant, me, f"Mayorista {name}", [])
    found = look_up_supplier(conn, user_of(tenant, me))
    assert found["total"] == 6 and found["shown"] == 5 and [s["supplier"] for s in found["suppliers"]][0] == "Mayorista Alfa"


# ---- the walls ----

def test_the_reads_run_as_the_reader_role_inside_a_read_only_transaction(conn, who):
    tenant, me, _ = who
    with tools.as_reader(conn, tenant) as reader, reader.cursor() as cur:
        cur.execute("SELECT current_user, current_setting('transaction_read_only'), current_setting('app.tenant_id')")
        assert cur.fetchone() == (READER_ROLE, "on", str(tenant))
        with pytest.raises(psycopg.errors.ReadOnlySqlTransaction):
            cur.execute("UPDATE operations SET notes = 'x' WHERE tenant_id = %s", (tenant,))
    conn.rollback()
    with conn.cursor() as cur:
        cur.execute("SELECT current_user, current_setting('transaction_read_only')")
        assert cur.fetchone()[1] == "off"                                                        # nothing of the reader leaks into the next statement


def test_row_security_alone_keeps_the_reader_inside_its_franchise_even_without_the_code_filter(conn, who):
    tenant, me, _ = who
    other = make_tenant(conn)
    quote(conn, other, make_salesperson(conn, other), "Cliente Ajeno Uno", "Cancún")
    quote(conn, tenant, me, "Cliente Propio Uno", "Cancún")
    with tools.as_reader(conn, tenant) as reader, reader.cursor() as cur:
        cur.execute("SELECT DISTINCT tenant_id FROM operations")                                 # no WHERE tenant_id: the policy does it
        assert cur.fetchall() == [(tenant,)]
        cur.execute("SELECT DISTINCT tenant_id FROM active_payments")
        assert all(row == (tenant,) for row in cur.fetchall())
    conn.rollback()


def test_the_reader_cannot_read_what_the_tools_do_not_need(conn, who):
    tenant, _, _ = who
    with tools.as_reader(conn, tenant) as reader, reader.cursor() as cur:
        for sql in ("SELECT email FROM vendedores", "SELECT * FROM drafts", "SELECT * FROM outbox", "SELECT text FROM documents", "SELECT * FROM proposals"):
            cur.execute("SAVEPOINT s")
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                cur.execute(sql)
            cur.execute("ROLLBACK TO SAVEPOINT s")
    conn.rollback()


def test_without_the_reader_role_the_code_filter_and_the_read_only_transaction_still_hold(conn, who, monkeypatch):
    """The fallback of a database that would not let the migration create the role: the tools must not depend on it alone (document 07: two walls, each enough for the other to fail)."""
    tenant, me, _ = who
    other = make_tenant(conn)
    quote(conn, other, make_salesperson(conn, other), "Cliente Ajeno Dos", "Cancún", kind="sale")
    quote(conn, tenant, me, "Cliente Propio Tres", "Cancún", kind="sale")
    monkeypatch.setattr(tools, "READER_ROLE", "role_that_does_not_exist")
    found = search_operations(conn, user_of(tenant, me), destination="Cancún")
    assert [op["client"] for op in found["operations"]] == ["Cliente Propio Tres"]
    assert aggregate_summary(conn, user_of(tenant, me), "sales_by_period", date_from=date(2026, 1, 1), date_to=date(2026, 12, 31), today=TODAY)["sales"][0]["count"] == 1
    with tools.as_reader(conn, tenant) as reader, reader.cursor() as cur:
        cur.execute("SELECT current_setting('transaction_read_only')")
        assert cur.fetchone()[0] == "on"
    conn.rollback()


def test_without_the_franchise_set_the_reader_sees_nothing(conn, who):
    tenant, me, _ = who
    quote(conn, tenant, me, "Cliente Propio Dos", "Cancún")
    conn.commit()
    with conn.cursor() as cur:
        cur.execute(f"SET LOCAL ROLE {READER_ROLE}")
        cur.execute("SELECT count(*) FROM operations")
        assert cur.fetchone()[0] == 0                                                            # fail closed: an unset variable matches no row
    conn.rollback()


# ---- aggregate_summary ----

def test_sales_by_period_groups_by_currency_and_counts_cancelled_apart(conn, who):
    tenant, me, _ = who
    a = quote(conn, tenant, me, "Norma Beltrán Ríos", "Los Cabos", kind="sale", price="50000")
    b = quote(conn, tenant, me, "Pedro Luna Soto", "Oaxaca", kind="sale", price="20000")
    c = quote(conn, tenant, me, "Ana Duarte Ruiz", "Roma", kind="sale", price="1000")
    d = quote(conn, tenant, me, "Luis Duarte Paz", "Japón", kind="sale", price="9999")
    with conn.cursor() as cur:
        cur.execute("UPDATE operations SET currency = 'USD' WHERE id = %s", (c,))
        cur.execute("UPDATE operations SET status = 'cancelled', closure_reason = 'Otro' WHERE id = %s", (d,))
        cur.execute("UPDATE operations SET sale_date = '2026-09-10' WHERE id = ANY(%s)", ([a, b, c, d],))
    conn.commit()
    out = aggregate_summary(conn, user_of(tenant, me), "sales_by_period", date_from=None, date_to=None, today=TODAY)
    assert out["period"] == {"from": "2026-09-01", "to": "2026-09-30"}
    assert out["sales"] == [{"currency": "MXN", "total": "70000.00", "count": 2}, {"currency": "USD", "total": "1000.00", "count": 1}]
    assert out["cancelled_sales"] == 1
    assert aggregate_summary(conn, user_of(tenant, me), "sales_by_period", date_from=date(2026, 10, 1), date_to=date(2026, 10, 31), today=TODAY)["sales"] == []


def test_commissions_are_only_yours_unless_you_are_the_owner(conn, who):
    tenant, me, colleague = who
    a = quote(conn, tenant, me, "Norma Beltrán Ríos", "Los Cabos", kind="sale", commission="3000")
    b = quote(conn, tenant, colleague, "Pedro Luna Soto", "Oaxaca", kind="sale", commission="4500")
    with conn.cursor() as cur:
        cur.execute("UPDATE operations SET sale_date = '2026-09-10' WHERE id = ANY(%s)", ([a, b],))
    conn.commit()
    mine = aggregate_summary(conn, user_of(tenant, me), "commissions", date_from=None, date_to=None, today=TODAY)
    assert mine["yours"] == [{"currency": "MXN", "total": "3000.00", "count": 1}] and "franchise" not in mine and "by_salesperson" not in mine
    owner = make_salesperson(conn, tenant, owner=True)
    every = aggregate_summary(conn, user_of(tenant, owner, owner=True), "commissions", date_from=None, date_to=None, today=TODAY)
    assert every["franchise"] == [{"currency": "MXN", "total": "7500.00", "count": 2}] and len(every["by_salesperson"]) == 2
    assert every["yours"] == []                                                       # the owner sold nothing here: "mine" is NOT the franchise's total
    assert [row["you"] for row in every["by_salesperson"]] == [False, False]
    with conn.cursor() as cur:
        cur.execute("UPDATE operations SET vendedor_id = %s WHERE id = %s", (owner, a))
    conn.commit()
    mixed = aggregate_summary(conn, user_of(tenant, owner, owner=True), "commissions", date_from=None, date_to=None, today=TODAY)
    assert mixed["yours"] == [{"currency": "MXN", "total": "3000.00", "count": 1}] and mixed["franchise"][0]["total"] == "7500.00"
    assert [r["you"] for r in mixed["by_salesperson"]].count(True) == 1
    with conn.cursor() as cur:
        cur.execute("UPDATE operations SET vendedor_id = %s WHERE id = ANY(%s)", (owner, [a, b]))
    conn.commit()
    alone = aggregate_summary(conn, user_of(tenant, owner, owner=True), "commissions", date_from=None, date_to=None, today=TODAY)
    assert alone["yours"] == [{"currency": "MXN", "total": "7500.00", "count": 2}] and "franchise" not in alone and "by_salesperson" not in alone   # same as yours: nothing to add
    asked = aggregate_summary(conn, user_of(tenant, owner, owner=True), "commissions", date_from=None, date_to=None, today=TODAY, whose="franchise")
    assert asked["franchise"] == [{"currency": "MXN", "total": "7500.00", "count": 2}] and asked["by_salesperson"]                        # asked about the franchise: said
    salesperson = aggregate_summary(conn, user_of(tenant, me), "commissions", date_from=None, date_to=None, today=TODAY, whose="franchise")
    assert "franchise" not in salesperson and "by_salesperson" not in salesperson                                                        # a salesperson can ask, and gets no franchise total


def test_payments_due_lists_what_is_owed_and_marks_what_is_overdue(conn, who):
    tenant, me, _ = who
    late = quote(conn, tenant, me, "Norma Beltrán Ríos", "Los Cabos", kind="sale", price="50000", due=date(2026, 9, 1))
    soon = quote(conn, tenant, me, "Pedro Luna Soto", "Oaxaca", kind="sale", price="20000", due=date(2026, 10, 5))
    far = quote(conn, tenant, me, "Ana Duarte Ruiz", "Roma", kind="sale", price="9000", due=date(2027, 3, 1))
    paid = quote(conn, tenant, me, "Luis Duarte Paz", "Japón", kind="sale", price="7000", due=date(2026, 9, 5))
    pay(conn, tenant, late, "10000")
    pay(conn, tenant, paid, "7000")
    out = aggregate_summary(conn, user_of(tenant, me), "payments_due", date_from=None, date_to=None, today=TODAY)
    # no period: EVERYTHING still owed, overdue first
    assert [(o["client"], o["balance"], o["overdue"]) for o in out["operations"]] == [("Norma Beltrán Ríos", "40000.00", True), ("Pedro Luna Soto", "20000.00", False),
                                                                                       ("Ana Duarte Ruiz", "9000.00", False)]
    assert out["owed"] == [{"currency": "MXN", "total": "69000.00", "count": 3}] and out["total"] == 3 and out["period"] == {"from": None, "to": None}
    narrowed = aggregate_summary(conn, user_of(tenant, me), "payments_due", date_from=None, date_to=date(2026, 10, 31), today=TODAY)   # a period narrows it
    assert [o["client"] for o in narrowed["operations"]] == ["Norma Beltrán Ríos", "Pedro Luna Soto"] and narrowed["owed"][0]["total"] == "60000.00" and soon and far


def test_payments_due_lists_a_sale_without_a_due_date_last_and_never_overdue(conn, who):
    """A sale registered as paid has no due date; if its payment is later corrected away it is owed with no deadline: it shows up, last, and the answer does not break."""
    from staff_bot_v2.nodes.compose_answer import render
    tenant, me, _ = who
    dated = quote(conn, tenant, me, "Norma Beltrán Ríos", "Los Cabos", kind="sale", price="50000", due=date(2026, 9, 1))
    open_ended = quote(conn, tenant, me, "Pedro Luna Soto", "Oaxaca", kind="sale", price="20000")
    with conn.cursor() as cur:
        cur.execute("UPDATE operations SET payment_due_date = NULL, settled_on_registration = TRUE WHERE id = %s", (open_ended,))   # only a sale marked settled may lack it
    conn.commit()
    out = aggregate_summary(conn, user_of(tenant, me), "payments_due", date_from=None, date_to=None, today=TODAY)
    assert [(o["client"], o["payment_due_date"], o["overdue"]) for o in out["operations"]] == [("Norma Beltrán Ríos", "2026-09-01", True), ("Pedro Luna Soto", None, False)] and dated
    said = render(out)
    assert "Pedro Luna Soto a Oaxaca" in said and "sin fecha límite" in said and "vence" in said and "(vencido)" in said


def test_upcoming_trips_are_the_active_sales_departing_in_the_window(conn, who):
    tenant, me, _ = who
    near = quote(conn, tenant, me, "Norma Beltrán Ríos", "Los Cabos", kind="sale")
    far = quote(conn, tenant, me, "Pedro Luna Soto", "Oaxaca", kind="sale")
    quote_only = quote(conn, tenant, me, "Ana Duarte Ruiz", "Roma")
    set_dates(conn, near, departure_date=date(2026, 10, 10), return_date=date(2026, 10, 15))
    set_dates(conn, far, departure_date=date(2027, 2, 10), return_date=date(2027, 2, 15))
    set_dates(conn, quote_only, departure_date=date(2026, 10, 11), return_date=date(2026, 10, 12))
    out = aggregate_summary(conn, user_of(tenant, me), "upcoming_trips", date_from=None, date_to=None, today=TODAY)
    assert [o["client"] for o in out["operations"]] == ["Norma Beltrán Ríos"] and out["total"] == 1 and out["period"]["to"] == "2026-10-29"


def test_conversion_is_of_the_closed_ones_and_the_open_quotes_stay_out_until_they_close(conn, who):
    tenant, me, _ = who
    quote(conn, tenant, me, "Norma Beltrán Ríos", "Los Cabos", kind="sale")       # was quoted 2026-09-01 by the fixture, now a sale
    quote(conn, tenant, me, "Pedro Luna Soto", "Oaxaca")
    quote(conn, tenant, me, "Ana Duarte Ruiz", "Roma", status="lost")
    quote(conn, tenant, me, "Luis Duarte Paz", "Japón")
    out = aggregate_summary(conn, user_of(tenant, me), "conversion", date_from=None, date_to=None, today=TODAY)
    assert (out["quotes_made"], out["converted"], out["still_open"], out["lost"], out["rate_percent"]) == (4, 1, 2, 1, 50)                 # 1 sale of 2 closed (1 sale + 1 lost); the 2 open ones are left out
    lonely = make_tenant(conn)                                                        # a franchise with a single OPEN quote: nothing closed yet, so no rate (and no division by zero)
    lonely_person = make_salesperson(conn, lonely)
    quote(conn, lonely, lonely_person, "Ana Soto Ruiz", "Roma")
    only_open = aggregate_summary(conn, user_of(lonely, lonely_person), "conversion", date_from=None, date_to=None, today=TODAY)
    assert (only_open["quotes_made"], only_open["still_open"], only_open["rate_percent"]) == (1, 1, None)
    empty = aggregate_summary(conn, user_of(tenant, me), "conversion", date_from=date(2025, 1, 1), date_to=date(2025, 1, 31), today=TODAY)
    assert empty["quotes_made"] == 0 and empty["rate_percent"] is None                # no division by zero, no invented rate


def test_an_unknown_metric_is_refused(conn, who):
    tenant, me, _ = who
    with pytest.raises(ValueError):
        aggregate_summary(conn, user_of(tenant, me), "revenue_forecast", date_from=None, date_to=None, today=TODAY)


# ---- look_up_supplier ----

def test_a_supplier_is_found_by_name_or_by_a_contact_and_a_deleted_one_is_not(conn, who):
    tenant, me, _ = who
    with conn.cursor() as cur:
        cur.execute("INSERT INTO suppliers (tenant_id, name, normalized_name) VALUES (%s, 'Mayoreo Sol', 'mayoreo sol') RETURNING id", (tenant,))
        sol = cur.fetchone()[0]
        cur.execute("INSERT INTO suppliers (tenant_id, name, normalized_name, deleted_at) VALUES (%s, 'Viejo Mayorista', 'viejo mayorista', now())", (tenant,))
        cur.execute("INSERT INTO supplier_contacts (tenant_id, supplier_id, name, phone_e164) VALUES (%s, %s, 'Rosa Medina', '+525512345678')", (tenant, sol))
    conn.commit()
    by_name = look_up_supplier(conn, user_of(tenant, me), supplier="Mayoreo")
    assert by_name["suppliers"] == [{"supplier": "Mayoreo Sol", "contacts": [{"name": "Rosa Medina", "phone": "+525512345678", "email": None}]}]
    assert look_up_supplier(conn, user_of(tenant, me), person="Rosa")["total"] == 1
    assert look_up_supplier(conn, user_of(tenant, me), supplier="Viejo")["total"] == 0


def test_another_franchises_supplier_is_not_visible(conn, who):
    tenant, me, _ = who
    other = make_tenant(conn)
    with conn.cursor() as cur:
        cur.execute("INSERT INTO suppliers (tenant_id, name, normalized_name) VALUES (%s, 'Mayorista Ajeno', 'mayorista ajeno')", (other,))
    conn.commit()
    assert look_up_supplier(conn, user_of(tenant, me), supplier="Mayorista Ajeno")["total"] == 0


def test_the_month_bounds_handle_december_and_february():
    assert tools.month_bounds(date(2026, 12, 15)) == (date(2026, 12, 1), date(2026, 12, 31))
    assert tools.month_bounds(date(2028, 2, 10)) == (date(2028, 2, 1), date(2028, 2, 29))
    assert Decimal("1")


# ---- a figure that comes from ONE operation names it (the focus for "de qué vendedor es"); from several or none, it names nothing ----

def test_a_figure_that_comes_from_one_operation_hands_over_its_id_and_from_two_or_none_does_not(conn, who):
    tenant, me, colleague = who
    a = quote(conn, tenant, me, "Norma Beltrán Ríos", "Los Cabos", kind="sale", price="50000", commission="3000", due=date(2026, 10, 5))
    with conn.cursor() as cur:
        cur.execute("UPDATE operations SET sale_date = '2026-09-10', departure_date = '2026-10-10', return_date = '2026-10-15' WHERE id = %s", (a,))
    conn.commit()
    mine = user_of(tenant, me, see_all=True)
    for metric in ("commissions", "sales_by_period", "payments_due", "upcoming_trips"):
        assert aggregate_summary(conn, mine, metric, date_from=None, date_to=None, today=TODAY)["focus_id"] == a, metric
    b = quote(conn, tenant, colleague, "Pedro Luna Soto", "Oaxaca", kind="sale", price="20000", commission="4500", due=date(2026, 10, 6))
    with conn.cursor() as cur:
        cur.execute("UPDATE operations SET sale_date = '2026-09-11', departure_date = '2026-10-11', return_date = '2026-10-12' WHERE id = %s", (b,))
    conn.commit()
    assert aggregate_summary(conn, mine, "commissions", date_from=None, date_to=None, today=TODAY)["focus_id"] == a        # yours: still only Norma's
    for metric in ("sales_by_period", "payments_due", "upcoming_trips"):
        assert aggregate_summary(conn, mine, metric, date_from=None, date_to=None, today=TODAY)["focus_id"] is None, metric   # two operations: no single referent
    owner = make_salesperson(conn, tenant, owner=True)
    asked = aggregate_summary(conn, user_of(tenant, owner, owner=True), "commissions", date_from=None, date_to=None, today=TODAY, whose="franchise")
    assert asked["focus_id"] is None                                                                                        # the franchise's commission is two sales
    assert aggregate_summary(conn, mine, "commissions", date_from=date(2020, 1, 1), date_to=date(2020, 1, 31), today=TODAY)["focus_id"] is None


def test_the_detail_of_a_sale_dated_by_its_month_says_the_month_and_not_a_day(conn, who):
    from staff_bot_v2.nodes.compose_answer import render_detail
    tenant, me, _ = who
    sale = quote(conn, tenant, me, "Javier Zaragoza Burgos", "Punta Cana", kind="sale")
    with conn.cursor() as cur:
        cur.execute("UPDATE operations SET sale_date = '2026-08-01', sale_date_precision = 'month' WHERE id = %s", (sale,))
    conn.commit()
    [op] = operation_detail(conn, user_of(tenant, me), sale)["operations"]
    assert op["booked_on_is_month"] is True
    text = render_detail(op)
    assert "Fecha de venta: ago 2026" in text and "1 ago" not in text


# ---- «todo el tiempo» (2026-10-08): the whole history, not this month ----

def test_all_time_adds_every_sale_of_the_history_and_says_so_while_no_period_means_this_month(conn):
    from datetime import date
    from staff_bot_v2.tests._factories import make_salesperson, make_tenant
    from staff_bot_v2.tests.test_convert_quote import quote
    tenant = make_tenant(conn)
    person = make_salesperson(conn, tenant, owner=True)
    user = {"tenant_id": tenant, "salesperson_id": person, "role": "owner", "name": "x", "timezone": "America/Mexico_City"}
    old = quote(conn, tenant, person, "Cliente Antiguo", "Roma", kind="sale", price="40000", commission="2000")
    recent = quote(conn, tenant, person, "Cliente Reciente", "Cancún", kind="sale", price="50000", commission="3000")
    set_dates(conn, old, sale_date=date(2024, 3, 1))
    set_dates(conn, recent, sale_date=date(2026, 9, 10))
    today = date(2026, 9, 29)
    mine = lambda result: {row["currency"]: row["total"] for row in result["yours"]}
    assert mine(aggregate_summary(conn, user, "commissions", date_from=None, date_to=None, today=today, all_time=True)) == {"MXN": "5000.00"}
    this_month = aggregate_summary(conn, user, "commissions", date_from=None, date_to=None, today=today)
    assert mine(this_month) == {"MXN": "3000.00"} and this_month["period"]["from"] == "2026-09-01"
    all_time = aggregate_summary(conn, user, "commissions", date_from=None, date_to=None, today=today, all_time=True)
    assert all_time["period"] == {"all_time": True}
    assert aggregate_summary(conn, user, "sales_by_period", date_from=None, date_to=None, today=today, all_time=True)["sales"][0]["total"] == "90000.00"
    named = aggregate_summary(conn, user, "commissions", date_from=date(2026, 1, 1), date_to=date(2026, 12, 31), today=today, all_time=True)
    assert mine(named) == {"MXN": "3000.00"} and named["period"] != {"all_time": True}              # a period that was said wins
    assert aggregate_summary(conn, user, "payments_due", date_from=None, date_to=None, today=today, all_time=True)["period"] != {"all_time": True}   # what is owed is already everything
