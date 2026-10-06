# -*- coding: utf-8 -*-
"""Tests for the schema against a real database. NOT free in the sense of "no
model calls" (nothing here calls a model), but they DO need a real Postgres
running, unlike test_contracts.py. They skip themselves if no test database
is configured, so `pytest` without Docker up doesn't fail.

To run them:
    docker run -d --name pg-staff-bot-dev -e POSTGRES_PASSWORD=dev -p 55433:5432 postgres:16
    STAFF_BOT_DEV_DATABASE_URL=postgresql://postgres:dev@localhost:55433/postgres pytest staff_bot_v2/tests/test_schema.py
"""

import os

import psycopg
import pytest

DSN = os.environ.get("STAFF_BOT_DEV_DATABASE_URL")
pytestmark = pytest.mark.skipif(not DSN, reason="STAFF_BOT_DEV_DATABASE_URL not configured")


@pytest.fixture(scope="module")
def conn():
    from staff_bot_v2.dev import prepare_test_database
    c = prepare_test_database(DSN)
    yield c
    c.rollback()


@pytest.fixture(scope="module")
def tenant_and_salesperson(conn):
    # Once for the whole file, not once per test: the first version used
    # os.getpid() as "unique", but the PID is the same for the whole pytest
    # run, so the second test collided with the whatsapp UNIQUE constraint,
    # and that failure poisoned the (module-scoped, shared) connection for the
    # rest of the tests.
    with conn.cursor() as cur:
        cur.execute("SELECT id FROM tenants ORDER BY id LIMIT 1")
        tenant_id = cur.fetchone()[0]
        cur.execute(
            "INSERT INTO vendedores (tenant_id, nombre, whatsapp) VALUES (%s, 'Test salesperson', '5215599999999') RETURNING id",
            (tenant_id,),
        )
        salesperson_id = cur.fetchone()[0]
    conn.commit()
    return tenant_id, salesperson_id


def _create_client(conn, tenant_id, phone):
    with conn.cursor() as cur:
        cur.execute(
            "INSERT INTO clients (tenant_id, name, phone_e164) VALUES (%s, 'Test client', %s) RETURNING id",
            (tenant_id, phone),
        )
        return cur.fetchone()[0]


def test_a_sale_without_commission_cannot_be_saved(conn, tenant_and_salesperson):
    # Rule REG-02 (evals/staff_v2/rules.json): a sale requires commission, a
    # supplier and a payment due date. This tests that the DATABASE enforces
    # it, not just the subgraph's code.
    tenant_id, salesperson_id = tenant_and_salesperson
    client_id = _create_client(conn, tenant_id, "5215500000001")
    with conn.cursor() as cur:
        with pytest.raises(psycopg.errors.CheckViolation):
            cur.execute(
                "INSERT INTO operations (tenant_id, type, client_id, vendedor_id, destination) "
                "VALUES (%s, 'sale', %s, %s, 'Cancún')",
                (tenant_id, client_id, salesperson_id),
            )
    conn.rollback()


def test_a_sale_lacking_commission_supplier_or_due_date_can_only_be_saved_when_it_is_marked_settled(conn, tenant_and_salesperson):
    """2026-10-05: a sale registered as already settled (a past trip, paid) may lack them; every other sale still needs all three, in the table."""
    tenant_id, salesperson_id = tenant_and_salesperson
    client_id = _create_client(conn, tenant_id, "5215500000021")
    with conn.cursor() as cur:
        cur.execute("INSERT INTO suppliers (tenant_id, name, normalized_name) VALUES (%s, 'Mayoreo Sol', 'mayoreo sol sin fecha') RETURNING id", (tenant_id,))
        supplier_id = cur.fetchone()[0]
        cur.execute("SAVEPOINT unmarked")
        with pytest.raises(psycopg.errors.CheckViolation):                      # not marked: the due date is required too
            cur.execute("INSERT INTO operations (tenant_id, type, client_id, vendedor_id, destination, sale_price, commission, supplier_id) VALUES (%s, 'sale', %s, %s, 'Cancún', 1000, 100, %s)",
                        (tenant_id, client_id, salesperson_id, supplier_id))
        cur.execute("ROLLBACK TO SAVEPOINT unmarked")
        cur.execute("INSERT INTO operations (tenant_id, type, client_id, vendedor_id, destination, sale_price, settled_on_registration) VALUES (%s, 'sale', %s, %s, 'Cancún', 1000, TRUE) RETURNING id",
                    (tenant_id, client_id, salesperson_id))     # marked: none of the three
        assert cur.fetchone()[0]
    conn.rollback()


def test_migrating_a_database_with_an_older_constraint_replaces_it_marks_the_rows_and_runs_once(conn, tenant_and_salesperson):
    """A database created before 2026-10-05 requires the due date, and the one relaxed that day requires only commission and supplier: `migrate` replaces either with the constraint that excuses a MARKED sale, marks the sales that
    lack one of the three (they could only be paid ones) and a second run leaves it alone."""
    from staff_bot_v2.schema import migrate

    def definition():
        with conn.cursor() as cur:
            cur.execute("SELECT pg_get_constraintdef(oid) FROM pg_constraint WHERE conname = 'operations_sale_required_fields' AND conrelid = 'operations'::regclass")
            return cur.fetchone()[0]

    tenant_id, salesperson_id = tenant_and_salesperson
    client_id = _create_client(conn, tenant_id, "5215500000041")
    with conn.cursor() as cur:   # the constraint relaxed on 2026-10-05 (commission and supplier only), with a paid sale that has no due date
        cur.execute("ALTER TABLE operations DROP CONSTRAINT operations_sale_required_fields")
        cur.execute("ALTER TABLE operations ADD CONSTRAINT operations_sale_required_fields CHECK (type = 'quote' OR (commission IS NOT NULL AND supplier_id IS NOT NULL))")
        cur.execute("INSERT INTO suppliers (tenant_id, name, normalized_name) VALUES (%s, 'Mayoreo Sol', 'mayoreo sol migracion') RETURNING id", (tenant_id,))
        supplier_id = cur.fetchone()[0]
        cur.execute("INSERT INTO operations (tenant_id, type, client_id, vendedor_id, destination, sale_price, commission, supplier_id) VALUES (%s, 'sale', %s, %s, 'Cancún', 1000, 100, %s) RETURNING id",
                    (tenant_id, client_id, salesperson_id, supplier_id))
        lacking = cur.fetchone()[0]
    conn.commit()
    assert "settled_on_registration" not in definition()
    migrate(conn)
    conn.commit()
    marked = definition()
    assert "settled_on_registration" in marked and "payment_due_date" in marked
    with conn.cursor() as cur:
        cur.execute("SELECT settled_on_registration FROM operations WHERE id = %s", (lacking,))
        assert cur.fetchone()[0] is True                                           # the sale that lacked a due date is marked, so the new constraint holds
    migrate(conn)
    conn.commit()
    assert definition() == marked


def test_a_quote_without_commission_can_be_saved(conn, tenant_and_salesperson):
    tenant_id, salesperson_id = tenant_and_salesperson
    client_id = _create_client(conn, tenant_id, "5215500000002")
    with conn.cursor() as cur:
        cur.execute(
            "INSERT INTO operations (tenant_id, type, client_id, vendedor_id, destination) "
            "VALUES (%s, 'quote', %s, %s, 'Cancún') RETURNING id",
            (tenant_id, client_id, salesperson_id),
        )
        assert cur.fetchone()[0] is not None
    conn.commit()


def test_a_quote_cannot_end_up_cancelled_nor_a_sale_lost(conn, tenant_and_salesperson):
    # "lost" only for a quote, "cancelled" only for a sale (document 19).
    tenant_id, salesperson_id = tenant_and_salesperson
    client_id = _create_client(conn, tenant_id, "5215500000003")
    with conn.cursor() as cur:
        with pytest.raises(psycopg.errors.CheckViolation):
            cur.execute(
                "INSERT INTO operations (tenant_id, type, status, client_id, vendedor_id, destination) "
                "VALUES (%s, 'quote', 'cancelled', %s, %s, 'Cancún')",
                (tenant_id, client_id, salesperson_id),
            )
    conn.rollback()


def test_the_return_cannot_be_before_the_departure(conn, tenant_and_salesperson):
    tenant_id, salesperson_id = tenant_and_salesperson
    client_id = _create_client(conn, tenant_id, "5215500000004")
    with conn.cursor() as cur:
        with pytest.raises(psycopg.errors.CheckViolation):
            cur.execute(
                "INSERT INTO operations (tenant_id, type, client_id, vendedor_id, destination, departure_date, return_date) "
                "VALUES (%s, 'quote', %s, %s, 'Cancún', '2026-10-10', '2026-10-05')",
                (tenant_id, client_id, salesperson_id),
            )
    conn.rollback()


def test_the_balance_is_computed_from_active_payments_and_excludes_corrections(conn, tenant_and_salesperson):
    # PAG-09 (evals/staff_v2/rules.json): the balance is computed from active
    # payments. This is exactly the regression point document 19 flagged:
    # summing `payments` plainly would count a corrected payment together with
    # its replacement.
    tenant_id, salesperson_id = tenant_and_salesperson
    client_id = _create_client(conn, tenant_id, "5215500000005")
    with conn.cursor() as cur:
        cur.execute(
            "INSERT INTO suppliers (tenant_id, name, normalized_name) VALUES (%s, 'Mayoreo Sol', 'mayoreo sol') RETURNING id",
            (tenant_id,),
        )
        supplier_id = cur.fetchone()[0]
        cur.execute(
            "INSERT INTO operations (tenant_id, type, client_id, vendedor_id, destination, sale_price, "
            "commission, supplier_id, payment_due_date) "
            "VALUES (%s, 'sale', %s, %s, 'Cancún', 20000.00, 2000.00, %s, '2026-11-01') RETURNING id",
            (tenant_id, client_id, salesperson_id, supplier_id),
        )
        operation_id = cur.fetchone()[0]

        cur.execute(
            "INSERT INTO payments (tenant_id, operation_id, amount, date, status) VALUES (%s, %s, 4000.00, '2026-10-01', 'active') RETURNING id",
            (tenant_id, operation_id),
        )
        original_payment_id = cur.fetchone()[0]

        # Corrected: the original becomes 'corrected' and a new active one is added.
        cur.execute("UPDATE payments SET status = 'corrected' WHERE id = %s", (original_payment_id,))
        cur.execute(
            "INSERT INTO payments (tenant_id, operation_id, amount, date, status, corrects_payment_id) VALUES (%s, %s, 5000.00, '2026-10-01', 'active', %s)",
            (tenant_id, operation_id, original_payment_id),
        )

        cur.execute("SELECT COALESCE(SUM(amount), 0) FROM active_payments WHERE operation_id = %s", (operation_id,))
        active_sum = cur.fetchone()[0]
        cur.execute("SELECT COALESCE(SUM(amount), 0) FROM payments WHERE operation_id = %s", (operation_id,))
        total_sum = cur.fetchone()[0]

    assert active_sum == 5000.00  # only the corrected payment, not the original
    assert total_sum == 9000.00  # 4000 + 5000: what would happen if someone summed `payments` plainly
    conn.rollback()


def test_a_document_without_an_operation_is_only_allowed_pending(conn, tenant_and_salesperson):
    tenant_id, _ = tenant_and_salesperson
    with conn.cursor() as cur:
        with pytest.raises(psycopg.errors.CheckViolation):
            cur.execute(
                "INSERT INTO documents (tenant_id, status, file_name, storage_key) VALUES (%s, 'attached', 'x.pdf', 'k')",
                (tenant_id,),
            )
    conn.rollback()

    with conn.cursor() as cur:
        cur.execute(
            "INSERT INTO documents (tenant_id, status, file_name, type, storage_key) "
            "VALUES (%s, 'pending', 'x.pdf', 'id_document', 'k') RETURNING sensitive",
            (tenant_id,),
        )
        assert cur.fetchone()[0] is True  # the generated column, not something the code wrote
    conn.commit()


def test_a_document_has_exactly_one_location(conn, tenant_and_salesperson):
    # Rule: a document is a stored file (storage_key) OR a link to another site
    # (url), never neither and never both.
    tenant_id, _ = tenant_and_salesperson
    insert = ("INSERT INTO documents (tenant_id, status, file_name, url, storage_key) "
              "VALUES (%s, 'pending', 'x', %s, %s)")
    for url, key in [(None, None), ("https://example.test/x", "1/2026-09/abcdef123456-x.pdf")]:
        with conn.cursor() as cur:
            with pytest.raises(psycopg.errors.CheckViolation):
                cur.execute(insert, (tenant_id, url, key))
        conn.rollback()
    for url, key in [("https://example.test/x", None), (None, "1/2026-09/abcdef123456-x.pdf")]:
        with conn.cursor() as cur:
            cur.execute(insert, (tenant_id, url, key))
        conn.commit()


def test_similar_suppliers_by_trigram(conn, tenant_and_salesperson):
    # Decision from document 12: pg_trgm for "find_similar".
    tenant_id, _ = tenant_and_salesperson
    with conn.cursor() as cur:
        cur.execute(
            "INSERT INTO suppliers (tenant_id, name, normalized_name) VALUES (%s, 'Viajes del Bosque', 'viajes del bosque')",
            (tenant_id,),
        )
        cur.execute(
            "SELECT name, similarity(normalized_name, %s) AS s FROM suppliers "
            "WHERE tenant_id = %s AND normalized_name %% %s ORDER BY s DESC",
            ("viajes del vosque", tenant_id, "viajes del vosque"),  # with "v" instead of "b"
        )
        similar = cur.fetchall()
    assert any(name == "Viajes del Bosque" for name, _ in similar)
    conn.rollback()


def test_the_sale_date_precision_defaults_to_a_day_and_only_accepts_day_or_month(conn, tenant_and_salesperson):
    tenant_id, salesperson_id = tenant_and_salesperson
    client_id = _create_client(conn, tenant_id, "5215500000031")
    with conn.cursor() as cur:
        cur.execute("INSERT INTO operations (tenant_id, type, client_id, vendedor_id, destination) VALUES (%s, 'quote', %s, %s, 'Cancún') RETURNING sale_date_precision", (tenant_id, client_id, salesperson_id))
        assert cur.fetchone()[0] == "day"
        with pytest.raises(psycopg.errors.CheckViolation):
            cur.execute("INSERT INTO operations (tenant_id, type, client_id, vendedor_id, destination, sale_date_precision) VALUES (%s, 'quote', %s, %s, 'Cancún', 'year')", (tenant_id, client_id, salesperson_id))
    conn.rollback()


def test_the_closure_reason_list_of_an_older_database_gets_the_new_reason_once_and_still_refuses_others(conn, tenant_and_salesperson):
    from staff_bot_v2.schema import migrate
    tenant_id, salesperson_id = tenant_and_salesperson
    client_id = _create_client(conn, tenant_id, "5215500000051")

    def definition():
        with conn.cursor() as cur:
            cur.execute("SELECT pg_get_constraintdef(oid) FROM pg_constraint WHERE conname = 'operations_closure_reason_check' AND conrelid = 'operations'::regclass")
            return cur.fetchone()[0]

    with conn.cursor() as cur:   # the list as it was before 2026-10-06
        cur.execute("ALTER TABLE operations DROP CONSTRAINT operations_closure_reason_check")
        cur.execute("ALTER TABLE operations ADD CONSTRAINT operations_closure_reason_check CHECK (closure_reason IN ('Desistió', 'Sin respuesta', 'Sin disponibilidad', 'Falta de pago', "
                    "'Mejor precio afuera', 'Pospuesto', 'Error de captura', 'Otro'))")
    conn.commit()
    assert "Compró por su cuenta" not in definition()
    migrate(conn)
    conn.commit()
    migrated = definition()
    assert "Compró por su cuenta" in migrated and "Mejor precio afuera" in migrated
    migrate(conn)
    conn.commit()
    assert definition() == migrated
    with conn.cursor() as cur:
        cur.execute("INSERT INTO operations (tenant_id, type, status, client_id, vendedor_id, destination, closure_reason) VALUES (%s, 'quote', 'lost', %s, %s, 'Cancún', 'Compró por su cuenta') RETURNING id",
                    (tenant_id, client_id, salesperson_id))
        assert cur.fetchone()[0]
        cur.execute("SAVEPOINT unknown_reason")
        with pytest.raises(psycopg.errors.CheckViolation):
            cur.execute("INSERT INTO operations (tenant_id, type, status, client_id, vendedor_id, destination, closure_reason) VALUES (%s, 'quote', 'lost', %s, %s, 'Cancún', 'Se fue a la playa')",
                        (tenant_id, client_id, salesperson_id))
        cur.execute("ROLLBACK TO SAVEPOINT unknown_reason")
    conn.rollback()
