# -*- coding: utf-8 -*-
"""The composite foreign keys that make the DATABASE refuse a row pointing at another franchise (document 42, section 4).

Three things have to hold: the list the migration works from is complete (a new reference between franchise tables fails here until it is listed), the database really refuses
the crossing, and a boot over old rows that already cross never stops the service (the key then stays NOT VALIDATED and the check command lists the rows)."""
import os
from datetime import date

import pytest
import psycopg

from staff_bot_v2 import schema
from staff_bot_v2.schema import TENANT_REFERENCES
from staff_bot_v2.tests._factories import make_document, make_salesperson, make_tenant
from staff_bot_v2.tests.test_convert_quote import quote

DSN = os.environ.get("STAFF_BOT_DEV_DATABASE_URL")


@pytest.fixture(scope="module")
def conn():
    if not DSN:
        pytest.skip("STAFF_BOT_DEV_DATABASE_URL not configured")
    from staff_bot_v2.dev import prepare_test_database
    return prepare_test_database(DSN)


def _plain_references(conn) -> set[tuple[str, str, str]]:
    """The single-column foreign keys between two tables that both have `tenant_id`, as the database declares them."""
    with conn.cursor() as cur:
        cur.execute("""
            SELECT c.conrelid::regclass::text, a.attname, c.confrelid::regclass::text
            FROM pg_constraint c JOIN pg_attribute a ON a.attrelid = c.conrelid AND a.attnum = c.conkey[1]
            WHERE c.contype = 'f' AND array_length(c.conkey, 1) = 1
              AND EXISTS (SELECT 1 FROM pg_attribute x WHERE x.attrelid = c.conrelid AND x.attname = 'tenant_id' AND NOT x.attisdropped)
              AND EXISTS (SELECT 1 FROM pg_attribute y WHERE y.attrelid = c.confrelid AND y.attname = 'tenant_id' AND NOT y.attisdropped)""")
        found = set(cur.fetchall())
    conn.rollback()
    return found


def test_the_list_covers_every_reference_between_franchise_tables(conn):
    declared = set(TENANT_REFERENCES)
    assert _plain_references(conn) <= declared, f"references without a composite key (add them to TENANT_REFERENCES): {sorted(_plain_references(conn) - declared)}"
    assert declared - _plain_references(conn) == {("outbox", "operation_id", "operations")}      # the one pointer that had no foreign key at all


def test_every_composite_key_exists_and_is_validated(conn):
    with conn.cursor() as cur:
        cur.execute("SELECT conname, convalidated FROM pg_constraint WHERE conname LIKE 'fk_tenant_%'")
        keys = dict(cur.fetchall())
    conn.rollback()
    assert len(keys) == len(TENANT_REFERENCES) and all(keys.values()), {name: ok for name, ok in keys.items() if not ok}


def test_migrating_again_changes_nothing_and_says_nothing(conn):
    schema.migrate(conn)
    conn.commit()
    with conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM pg_constraint WHERE conname LIKE 'fk_tenant_%'")
        assert cur.fetchone()[0] == len(TENANT_REFERENCES)
    conn.rollback()


def _two_franchises(conn):
    a, b = make_tenant(conn, "A"), make_tenant(conn, "B")
    pa, pb = make_salesperson(conn, a), make_salesperson(conn, b)
    return a, b, pa, pb, quote(conn, a, pa, "Cliente A", "Cancún", kind="sale"), quote(conn, b, pb, "Cliente B", "Mérida", kind="sale")


def test_the_database_refuses_a_row_that_points_at_another_franchise_and_accepts_its_own(conn):
    a, b, pa, pb, op_a, op_b = _two_franchises(conn)
    with conn.cursor() as cur:        # its own: accepted
        cur.execute("INSERT INTO payments (tenant_id, operation_id, amount, currency, date, recorded_by) VALUES (%s, %s, 100, 'MXN', %s, %s)", (a, op_a, date(2026, 9, 1), pa))
    conn.commit()
    attempts = [
        ("INSERT INTO payments (tenant_id, operation_id, amount, currency, date, recorded_by) VALUES (%s, %s, 100, 'MXN', %s, %s)", (a, op_b, date(2026, 9, 1), pa)),
        ("INSERT INTO notifications (tenant_id, vendedor_id, type, text, operation_id, expires_at, expires_local, timezone) VALUES (%s, %s, 'requested_reminder', 'x', %s, now(), now(), 'America/Mexico_City')", (a, pa, op_b)),
        ("INSERT INTO documents (tenant_id, operation_id, status, type, file_name, storage_key) VALUES (%s, %s, 'attached', 'voucher', 'x.pdf', %s)", (a, op_b, f"{a}/2026-10/aaaaaaaaaaaa-x.pdf")),
        ("INSERT INTO pending_questions (tenant_id, vendedor_id, operation_id, data, status) VALUES (%s, %s, %s, '{}', 'open')", (a, pa, op_b)),
        ("UPDATE operations SET vendedor_id = %s WHERE id = %s AND tenant_id = %s", (pb, op_a, a)),               # another franchise's salesperson on my operation
        ("UPDATE operations SET supplier_id = (SELECT supplier_id FROM operations WHERE id = %s) WHERE id = %s", (op_b, op_a)),   # another franchise's supplier
        ("INSERT INTO notifications (tenant_id, vendedor_id, type, text, expires_at, expires_local, timezone, created_by) VALUES (%s, %s, 'requested_reminder', 'x', now(), now(), 'America/Mexico_City', %s)", (a, pa, pb)),   # a reminder «set by» an owner of another franchise
        ("UPDATE operations SET alternative_of = %s WHERE id = %s AND tenant_id = %s", (op_b, op_a, a)),           # a quote that is an alternative of another franchise's quote
    ]
    for sql, args in attempts:
        with pytest.raises(psycopg.errors.ForeignKeyViolation):
            with conn.cursor() as cur:
                cur.execute(sql, args)
        conn.rollback()
    document_b = make_document(conn, b, op_b, "voucher")
    with pytest.raises(psycopg.errors.ForeignKeyViolation):          # a payment of mine cannot hold a document of theirs
        with conn.cursor() as cur:
            cur.execute("UPDATE documents SET payment_id = (SELECT id FROM payments WHERE operation_id = %s AND tenant_id = %s LIMIT 1) WHERE id = %s", (op_a, a, document_b))
    conn.rollback()


def test_a_boot_over_old_rows_that_already_cross_does_not_stop_and_the_check_lists_them(conn):
    a, b, pa, pb, op_a, op_b = _two_franchises(conn)
    with conn.cursor() as cur:
        cur.execute("ALTER TABLE payments DROP CONSTRAINT fk_tenant_payments_operation_id")      # how production looks before the migration: no composite key
        cur.execute("INSERT INTO payments (tenant_id, operation_id, amount, currency, date, recorded_by) VALUES (%s, %s, 100, 'MXN', %s, %s) RETURNING id", (a, op_b, date(2026, 9, 1), pa))
        bad = cur.fetchone()[0]
    conn.commit()
    try:
        schema.migrate(conn)                                           # must not raise
        conn.commit()
        with conn.cursor() as cur:
            cur.execute("SELECT convalidated FROM pg_constraint WHERE conname = 'fk_tenant_payments_operation_id'")
            assert cur.fetchone() == (False,)                          # it exists (it protects new rows) but could not be validated
        assert ("payments", "operation_id", 1) in schema.tenant_reference_violations(conn)
        with pytest.raises(psycopg.errors.ForeignKeyViolation):        # and a NEW crossing is already refused
            with conn.cursor() as cur:
                cur.execute("INSERT INTO payments (tenant_id, operation_id, amount, currency, date, recorded_by) VALUES (%s, %s, 5, 'MXN', %s, %s)", (a, op_b, date(2026, 9, 2), pa))
        conn.rollback()
    finally:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM payments WHERE id = %s", (bad,))
        conn.commit()
    schema.migrate(conn)                                               # with the bad row fixed, the next boot validates it
    conn.commit()
    with conn.cursor() as cur:
        cur.execute("SELECT convalidated FROM pg_constraint WHERE conname = 'fk_tenant_payments_operation_id'")
        assert cur.fetchone() == (True,)
    assert schema.tenant_reference_violations(conn) == []
