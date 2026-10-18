# -*- coding: utf-8 -*-
"""Tests for nodes/write_operation.py against a real Postgres (rules REG-01/02/07, and the isolation between franchises)."""
import os
import threading
from datetime import date
from decimal import Decimal

import psycopg
import pytest

from staff_bot_v2.nodes.write_operation import NotReadyError, find_or_create_client, find_repeat, write_operation
from staff_bot_v2.operation_data import Kind, OperationData
from staff_bot_v2.tests._factories import make_salesperson, make_tenant

DSN = os.environ.get("STAFF_BOT_DEV_DATABASE_URL")
TODAY = date(2026, 9, 29)
DEP, RET = date(2026, 12, 20), date(2026, 12, 27)


@pytest.fixture(scope="module")
def conn():
    if not DSN:
        pytest.skip("STAFF_BOT_DEV_DATABASE_URL not configured")
    from staff_bot_v2.dev import prepare_test_database
    return prepare_test_database(DSN)


SUPPLIER_OF: dict = {}  # the supplier the `quote()` helper uses: the one of the franchise of the current test


@pytest.fixture()
def who(conn):
    tenant = make_tenant(conn)
    SUPPLIER_OF["id"] = _supplier(conn, tenant)
    return tenant, make_salesperson(conn, tenant)


def quote(**kw):
    base = dict(kind=Kind.QUOTE, primary_passenger="Julián Rivas", destination="Japón", departure_date=DEP,
                return_date=RET, price=Decimal("48000"), commission=Decimal("3000"), adults=2, supplier_id=SUPPLIER_OF["id"])   # 2026-10-18: a quote needs its commission too
    return OperationData(**{**base, **kw})


def _supplier(conn, tenant, name="Mayoreo Sol"):
    with conn.cursor() as cur:
        cur.execute("INSERT INTO suppliers (tenant_id, name, normalized_name) VALUES (%s, %s, lower(%s)) RETURNING id",
                    (tenant, name, name))
        supplier_id = cur.fetchone()[0]
    conn.commit()
    return supplier_id


def sale(conn, tenant, **kw):
    base = dict(kind=Kind.SALE, primary_passenger="Marisol Ruiz", destination="Cancún", departure_date=DEP, return_date=RET,
                price=Decimal("30000"), currency="USD", commission=Decimal("3000"), commission_currency="USD", supplier_id=SUPPLIER_OF["id"],
                supplier_name="Mayoreo Sol", payment_due_date=date(2026, 11, 30))
    return OperationData(**{**base, **kw})


def _row(conn, sql, params=()):
    with conn.cursor() as cur:
        cur.execute(sql, params)
        return cur.fetchall()


# --- writing ---

def test_a_quote_is_written_with_its_client_passenger_folio_and_history(conn, who):
    tenant, person = who
    written = write_operation(conn, tenant, person, quote(client_phone="+5215511110001"), today=TODAY)
    assert (written.folio_number, written.created_client) == (1, True)
    [row] = _row(conn, "SELECT type, status, vendedor_id, destination, quoted_price, sale_price, commission, quote_date, sale_date, "
                       "currency, adults, version FROM operations WHERE id = %s", (written.operation_id,))
    assert row == ("quote", "active", person, "Japón", Decimal("48000.00"), None, Decimal("3000.00"), TODAY, None, "MXN", 2, 1)   # the commission the quote now needs (2026-10-18)
    assert _row(conn, "SELECT name, phone_e164 FROM clients WHERE id = %s", (written.client_id,)) == [("Julián Rivas", "+5215511110001")]
    assert _row(conn, "SELECT name, type, is_primary FROM passengers WHERE operation_id = %s", (written.operation_id,)) == [("Julián Rivas", "adult", True)]
    assert _row(conn, "SELECT entity, action, vendedor_id, status FROM history WHERE entity_id = %s AND entity = 'operation'",
                (written.operation_id,)) == [("operation", "created", person, "ok")]


def test_a_sale_keeps_the_price_as_a_sale_price_with_its_commission_supplier_and_booking_date(conn, who):
    tenant, person = who
    data = sale(conn, tenant, operation_date=date(2026, 9, 25), extra_passengers=("Luis Ruiz",), notes="con transfer")
    written = write_operation(conn, tenant, person, data, today=TODAY)
    [row] = _row(conn, "SELECT type, quoted_price, sale_price, commission, currency, supplier_name, payment_due_date, sale_date, "
                       "quote_date, notes FROM operations WHERE id = %s", (written.operation_id,))
    assert row == ("sale", None, Decimal("30000.00"), Decimal("3000.00"), "USD", "Mayoreo Sol", date(2026, 11, 30),
                   date(2026, 9, 25), None, "con transfer")
    assert _row(conn, "SELECT name, is_primary FROM passengers WHERE operation_id = %s ORDER BY id", (written.operation_id,)) == [
        ("Marisol Ruiz", True), ("Luis Ruiz", False)]


def test_the_date_defaults_to_today_in_the_franchises_calendar_when_none_is_given(conn, who):
    tenant, person = who
    written = write_operation(conn, tenant, person, quote(), today=TODAY)
    assert _row(conn, "SELECT quote_date FROM operations WHERE id = %s", (written.operation_id,)) == [(TODAY,)]


@pytest.mark.parametrize("change", [dict(primary_passenger="Julián"), dict(price=None), dict(destination=""),
                                    dict(return_date=date(2026, 12, 1)), dict(supplier_id=None)])
def test_incomplete_or_wrong_data_is_refused_and_writes_nothing(conn, who, change):
    tenant, person = who
    with pytest.raises(NotReadyError):
        write_operation(conn, tenant, person, quote(**change), today=TODAY)
    assert _row(conn, "SELECT count(*) FROM operations WHERE tenant_id = %s", (tenant,)) == [(0,)]
    assert _row(conn, "SELECT count(*) FROM clients WHERE tenant_id = %s", (tenant,)) == [(0,)]


def test_a_failure_halfway_leaves_no_client_no_operation_and_no_folio_used(conn, who, monkeypatch):
    tenant, person = who
    import staff_bot_v2.nodes.write_operation as module
    real = module.clean_name

    def boom(name):
        if name == "EXPLODE":
            raise RuntimeError("boom")
        return real(name)

    monkeypatch.setattr(module, "clean_name", boom)
    with pytest.raises(RuntimeError):
        write_operation(conn, tenant, person, quote(extra_passengers=("EXPLODE",)), today=TODAY)
    assert _row(conn, "SELECT count(*) FROM operations WHERE tenant_id = %s", (tenant,)) == [(0,)]
    assert _row(conn, "SELECT count(*) FROM clients WHERE tenant_id = %s", (tenant,)) == [(0,)]
    monkeypatch.undo()
    assert write_operation(conn, tenant, person, quote(), today=TODAY).folio_number == 1


# --- a supplier that is only a name (Edgar, 2026-09-29: the directory is not required yet) ---

def _suppliers(conn, tenant):
    return _row(conn, "SELECT name, normalized_name FROM suppliers WHERE tenant_id = %s ORDER BY id", (tenant,))


def test_a_quote_with_a_supplier_name_keeps_it_as_text_and_adds_nothing_to_the_directory(conn, who):
    tenant, person = who
    before = _suppliers(conn, tenant)
    written = write_operation(conn, tenant, person, quote(supplier_id=None, supplier_name="Mundo Maya"), today=TODAY)
    assert _row(conn, "SELECT supplier_id, supplier_name FROM operations WHERE id = %s", (written.operation_id,)) == [(None, "Mundo Maya")]
    assert _suppliers(conn, tenant) == before


def test_a_sale_with_a_supplier_name_creates_the_directory_entry_in_the_same_transaction_and_records_it(conn, who):
    tenant, person = who
    written = write_operation(conn, tenant, person, sale(conn, tenant, supplier_id=None, supplier_name="Mundo  Maya."), today=TODAY, proposal_id=None)
    [(supplier_id, name)] = _row(conn, "SELECT supplier_id, supplier_name FROM operations WHERE id = %s", (written.operation_id,))
    assert name == "Mundo Maya." and supplier_id is not None   # the operation keeps the DIRECTORY's name, not the raw text (2026-10-17)
    assert _row(conn, "SELECT name, normalized_name FROM suppliers WHERE id = %s", (supplier_id,)) == [("Mundo Maya.", "mundo maya")]
    assert _row(conn, "SELECT count(*) FROM history WHERE tenant_id = %s AND entity = 'supplier' AND entity_id = %s AND action = 'created'",
                (tenant, supplier_id)) == [(1,)]


def test_a_second_sale_with_the_same_name_written_differently_reuses_the_entry(conn, who):
    tenant, person = who
    first = write_operation(conn, tenant, person, sale(conn, tenant, supplier_id=None, supplier_name="Mundo Maya"), today=TODAY)
    second = write_operation(conn, tenant, person, sale(conn, tenant, supplier_id=None, supplier_name="MUNDO  maya!"), today=TODAY)
    ids = {row[0] for row in _row(conn, "SELECT supplier_id FROM operations WHERE id IN (%s, %s)", (first.operation_id, second.operation_id))}
    assert len(ids) == 1
    assert _row(conn, "SELECT count(*) FROM suppliers WHERE tenant_id = %s AND normalized_name = 'mundo maya'", (tenant,)) == [(1,)]


def test_a_supplier_name_with_no_letters_cannot_become_an_entry_and_nothing_is_written(conn, who):
    tenant, person = who
    with pytest.raises(NotReadyError):
        write_operation(conn, tenant, person, sale(conn, tenant, supplier_id=None, supplier_name="!!!"), today=TODAY)
    assert _row(conn, "SELECT count(*) FROM operations WHERE tenant_id = %s", (tenant,)) == [(0,)]
    assert len(_suppliers(conn, tenant)) == 1  # only the one the fixture made


def test_a_failure_after_the_supplier_was_created_leaves_no_supplier_behind(conn, who, monkeypatch):
    tenant, person = who
    import staff_bot_v2.nodes.write_operation as module
    real = module.clean_name

    def boom(name):
        if name == "EXPLODE":
            raise RuntimeError("boom")
        return real(name)

    monkeypatch.setattr(module, "clean_name", boom)
    with pytest.raises(RuntimeError):
        write_operation(conn, tenant, person, sale(conn, tenant, supplier_id=None, supplier_name="Mundo Maya", extra_passengers=("EXPLODE",)), today=TODAY)
    assert _row(conn, "SELECT count(*) FROM suppliers WHERE tenant_id = %s AND normalized_name = 'mundo maya'", (tenant,)) == [(0,)]


# --- folio ---

def test_folios_are_sequential_per_franchise_and_independent_between_franchises(conn, who):
    tenant, person = who
    other = make_tenant(conn)
    other_person = make_salesperson(conn, other)
    other_supplier = _supplier(conn, other)
    folios = [write_operation(conn, tenant, person, quote(primary_passenger=f"Cliente Numero{i}"), today=TODAY).folio_number for i in range(3)]
    assert folios == [1, 2, 3]
    assert write_operation(conn, other, other_person, quote(supplier_id=other_supplier), today=TODAY).folio_number == 1


def test_two_registrations_at_the_same_time_get_different_folios(conn, who):
    tenant, person = who
    barrier, folios, errors = threading.Barrier(2), [], []

    def register(name):
        c = psycopg.connect(DSN)
        try:
            barrier.wait(timeout=5)
            folios.append(write_operation(c, tenant, person, quote(primary_passenger=name), today=TODAY).folio_number)
        except Exception as e:  # noqa: BLE001
            errors.append(e)
        finally:
            c.close()

    threads = [threading.Thread(target=register, args=(n,)) for n in ("Ana Uno", "Beto Dos")]
    [t.start() for t in threads]
    [t.join(timeout=15) for t in threads]
    assert not errors and sorted(folios) == [1, 2]


# --- clients ---

def _client(conn, tenant, name, phone=None):
    with conn.cursor() as cur:
        result = find_or_create_client(cur, tenant, name, phone)
    conn.commit()
    return result


def test_the_same_phone_is_the_same_client_even_with_another_spelling_of_the_name(conn, who):
    tenant, _ = who
    first, created = _client(conn, tenant, "Julián Rivas", "+5215511110001")
    again, created_again = _client(conn, tenant, "Julian R.", "+5215511110001")
    assert (created, created_again, again) == (True, False, first)


def test_without_a_phone_the_same_exact_name_ignoring_accents_and_case_is_the_same_client(conn, who):
    tenant, _ = who
    first, _ = _client(conn, tenant, "Julián Rivas")
    assert _client(conn, tenant, "JULIAN RIVAS") == (first, False)


def test_two_clients_with_the_same_name_are_never_merged_on_a_guess(conn, who):
    tenant, _ = who
    a, _ = _client(conn, tenant, "Ana Duarte", "+5215511110002")
    b, _ = _client(conn, tenant, "Ana Duarte", "+5215511110003")
    assert a != b
    third, created = _client(conn, tenant, "Ana Duarte")  # two exist with that name: ambiguous, so a new one
    assert created and third not in (a, b)


def test_a_different_phone_with_the_same_name_is_a_different_client(conn, who):
    tenant, _ = who
    a, _ = _client(conn, tenant, "Luis Ruiz", "+5215511110004")
    b, created = _client(conn, tenant, "Luis Ruiz", "+5215511110005")
    assert created and a != b


def test_a_client_of_another_franchise_is_never_reused(conn, who):
    tenant, _ = who
    other = make_tenant(conn)
    mine, _ = _client(conn, tenant, "Julián Rivas", "+5215511110006")
    theirs, created = _client(conn, other, "Julián Rivas", "+5215511110006")
    assert created and mine != theirs


# --- REG-07: the repeat notice ---

def _repeat(conn, tenant, **kw):
    args = dict(client_name="Julián Rivas", client_phone=None, destination="Japón", departure_date=DEP)
    return find_repeat(conn, tenant, **{**args, **kw})


def test_the_same_client_destination_and_date_is_reported_as_a_repeat(conn, who):
    tenant, person = who
    written = write_operation(conn, tenant, person, quote(), today=TODAY)
    found = _repeat(conn, tenant)
    assert (found.operation_id, found.folio_number, found.client, found.kind) == (written.operation_id, 1, "Julián Rivas", "quote")
    assert _repeat(conn, tenant, client_name="JULIAN RIVAS", destination="japon") is not None  # accents and case


def test_the_client_can_be_recognised_by_phone_when_the_name_is_written_differently(conn, who):
    tenant, person = who
    write_operation(conn, tenant, person, quote(client_phone="+5215511110007"), today=TODAY)
    assert _repeat(conn, tenant, client_name="Julián R.", client_phone="+5215511110007") is not None


@pytest.mark.parametrize("change", [dict(destination="Cancún"), dict(departure_date=date(2026, 12, 21)),
                                    dict(client_name="Marisol Ruiz"), dict(destination=None), dict(departure_date=None)])
def test_anything_different_or_missing_is_not_a_repeat(conn, who, change):
    tenant, person = who
    write_operation(conn, tenant, person, quote(), today=TODAY)
    assert _repeat(conn, tenant, **change) is None


def test_a_cancelled_or_lost_operation_is_not_a_repeat(conn, who):
    tenant, person = who
    written = write_operation(conn, tenant, person, quote(), today=TODAY)
    with conn.cursor() as cur:
        cur.execute("UPDATE operations SET status = 'lost' WHERE id = %s", (written.operation_id,))
    conn.commit()
    assert _repeat(conn, tenant) is None


def test_another_franchises_operation_is_never_a_repeat(conn, who):
    tenant, person = who
    other = make_tenant(conn)
    write_operation(conn, other, make_salesperson(conn, other), quote(supplier_id=_supplier(conn, other)), today=TODAY)
    assert _repeat(conn, tenant) is None


# --- nothing said is thrown away, nothing unsaid is invented ---

def test_every_optional_field_that_was_given_is_stored(conn, who):
    tenant, person = who
    data = quote(hotel="Hotel Sakura", hotel_category="5 estrellas", departure_city="CDMX", booking_number="RES-77",
                 children=2, children_ages=(4, 9), adults=2, notes="pide vista al mar")
    written = write_operation(conn, tenant, person, data, today=TODAY)
    assert _row(conn, "SELECT hotel, hotel_category, departure_city, booking_number, adults, children, children_ages, notes "
                      "FROM operations WHERE id = %s", (written.operation_id,)) == [
        ("Hotel Sakura", "5 estrellas", "CDMX", "RES-77", 2, 2, [4, 9], "pide vista al mar")]


def test_what_was_not_said_stays_empty_and_is_not_made_up(conn, who):
    tenant, person = who
    written = write_operation(conn, tenant, person, quote(adults=None), today=TODAY)
    assert _row(conn, "SELECT hotel, departure_city, booking_number, notes, adults, children, commission, payment_due_date "
                      "FROM operations WHERE id = %s", (written.operation_id,)) == [("", "", "", "", 0, 0, Decimal("3000.00"), None)]   # what was not said stays empty; the commission was said (a quote needs it since 2026-10-18)


def test_a_quote_keeps_a_commission_supplier_and_due_date_it_was_told(conn, who):
    tenant, person = who
    data = quote(commission=Decimal("2400"), supplier_name="Mayoreo Sol", payment_due_date=date(2026, 11, 30))
    written = write_operation(conn, tenant, person, data, today=TODAY)
    assert _row(conn, "SELECT commission, supplier_name, payment_due_date, type FROM operations WHERE id = %s", (written.operation_id,)) == [
        (Decimal("2400.00"), "Mayoreo Sol", date(2026, 11, 30), "quote")]


# --- the supplier belongs to the franchise (Edgar: a quote needs one too) ---

def test_a_supplier_of_another_franchise_is_refused_and_nothing_is_written(conn, who):
    tenant, person = who
    stranger = make_tenant(conn)
    foreign = _supplier(conn, stranger, "Otro Mayorista")
    with pytest.raises(NotReadyError, match="not an active supplier"):
        write_operation(conn, tenant, person, quote(supplier_id=foreign), today=TODAY)
    assert _row(conn, "SELECT count(*) FROM operations WHERE tenant_id = %s", (tenant,)) == [(0,)]
    assert _row(conn, "SELECT count(*) FROM clients WHERE tenant_id = %s", (tenant,)) == [(0,)]


def test_a_deleted_supplier_is_refused(conn, who):
    tenant, person = who
    with conn.cursor() as cur:
        cur.execute("UPDATE suppliers SET deleted_at = now() WHERE id = %s", (SUPPLIER_OF["id"],))
    conn.commit()
    with pytest.raises(NotReadyError, match="not an active supplier"):
        write_operation(conn, tenant, person, quote(), today=TODAY)


# --- the folio comes from a counter row ---

def _counter(conn, tenant):
    return _row(conn, "SELECT last_number FROM folio_counters WHERE tenant_id = %s", (tenant,))


def test_a_rolled_back_registration_does_not_burn_a_folio(conn, who):
    tenant, person = who
    write_operation(conn, tenant, person, quote(), today=TODAY, commit=False)
    conn.rollback()
    assert _counter(conn, tenant) == []
    assert write_operation(conn, tenant, person, quote(), today=TODAY).folio_number == 1
    assert _counter(conn, tenant) == [(1,)]


def test_a_deleted_operation_never_gives_its_folio_to_the_next_one(conn, who):
    """The bug of `max(folio) + 1`: delete the last operation and its number comes back."""
    tenant, person = who
    first = write_operation(conn, tenant, person, quote(primary_passenger="Ana Duarte"), today=TODAY)
    second = write_operation(conn, tenant, person, quote(primary_passenger="Luis Duarte"), today=TODAY)
    with conn.cursor() as cur:
        cur.execute("DELETE FROM passengers WHERE operation_id = %s", (second.operation_id,))
        cur.execute("DELETE FROM history WHERE entity = 'operation' AND entity_id = %s", (second.operation_id,))
        cur.execute("DELETE FROM operations WHERE id = %s", (second.operation_id,))
    conn.commit()
    assert (first.folio_number, second.folio_number) == (1, 2)
    assert write_operation(conn, tenant, person, quote(primary_passenger="Marta Duarte"), today=TODAY).folio_number == 3


def test_a_franchise_that_had_operations_before_the_counter_keeps_counting_from_its_highest_folio(conn, who):
    tenant, person = who
    with conn.cursor() as cur:
        cur.execute("INSERT INTO clients (tenant_id, name) VALUES (%s, 'Antiguo Cliente') RETURNING id", (tenant,))
        (client_id,) = cur.fetchone()
        cur.execute("INSERT INTO operations (tenant_id, folio_number, type, client_id, vendedor_id, destination) VALUES (%s, 41, 'quote', %s, %s, 'X')",
                    (tenant, client_id, person))
    conn.commit()
    assert _counter(conn, tenant) == []          # no counter row yet: it is created on first use
    assert write_operation(conn, tenant, person, quote(), today=TODAY).folio_number == 42
    assert _counter(conn, tenant) == [(42,)]


def test_the_counter_of_one_franchise_never_moves_another(conn, who):
    tenant, person = who
    other = make_tenant(conn)
    other_person = make_salesperson(conn, other)
    write_operation(conn, tenant, person, quote(), today=TODAY)
    write_operation(conn, tenant, person, quote(primary_passenger="Luis Duarte"), today=TODAY)
    write_operation(conn, other, other_person, quote(supplier_id=_supplier(conn, other)), today=TODAY)
    assert (_counter(conn, tenant), _counter(conn, other)) == ([(2,)], [(1,)])


# --- commit=False: the confirmation owns the transaction ---

def test_without_commit_nothing_is_visible_to_others_until_the_caller_commits(conn, who):
    tenant, person = who
    written = write_operation(conn, tenant, person, quote(), today=TODAY, commit=False)
    other = psycopg.connect(DSN)
    try:
        assert other.execute("SELECT count(*) FROM operations WHERE tenant_id = %s", (tenant,)).fetchone() == (0,)
    finally:
        other.close()
    conn.commit()
    assert _row(conn, "SELECT count(*) FROM operations WHERE id = %s", (written.operation_id,)) == [(1,)]


def test_without_commit_a_rollback_by_the_caller_removes_everything(conn, who):
    tenant, person = who
    write_operation(conn, tenant, person, quote(), today=TODAY, commit=False)
    conn.rollback()
    assert _row(conn, "SELECT count(*) FROM operations WHERE tenant_id = %s", (tenant,)) == [(0,)]
    assert _row(conn, "SELECT count(*) FROM clients WHERE tenant_id = %s", (tenant,)) == [(0,)]
    assert _row(conn, "SELECT count(*) FROM passengers WHERE tenant_id = %s", (tenant,)) == [(0,)]


def test_two_registrations_of_the_same_new_client_at_once_create_one_client(conn, who):
    """The reason the counter is taken FIRST: without it both threads look for the client, find nothing and create it."""
    tenant, person = who
    barrier, errors = threading.Barrier(2), []

    def register(destination):
        c = psycopg.connect(DSN)
        try:
            barrier.wait(timeout=5)
            write_operation(c, tenant, person, quote(primary_passenger="Cliente Nuevo Repetido", destination=destination), today=TODAY)
        except Exception as e:  # noqa: BLE001
            errors.append(e)
        finally:
            c.close()

    threads = [threading.Thread(target=register, args=(d,)) for d in ("Cancún", "Oaxaca")]
    [t.start() for t in threads]
    [t.join(timeout=15) for t in threads]
    assert not errors
    assert _row(conn, "SELECT count(*) FROM clients WHERE tenant_id = %s", (tenant,)) == [(1,)]
    assert _row(conn, "SELECT count(*) FROM operations WHERE tenant_id = %s", (tenant,)) == [(2,)]
