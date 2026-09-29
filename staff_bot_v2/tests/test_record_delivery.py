# -*- coding: utf-8 -*-
"""Tests for nodes/record_delivery.py (rule DOC-15) against a real Postgres."""
import os

import pytest

from staff_bot_v2.nodes.record_delivery import record_delivery
from staff_bot_v2.tests._factories import make_document, make_operation, make_salesperson, make_tenant

DSN = os.environ.get("STAFF_BOT_DEV_DATABASE_URL")


@pytest.fixture(scope="module")
def conn():
    if not DSN:
        pytest.skip("STAFF_BOT_DEV_DATABASE_URL not configured")
    from staff_bot_v2.dev import prepare_test_database
    return prepare_test_database(DSN)


def test_a_delivery_leaves_who_and_when(conn):
    tenant = make_tenant(conn)
    asker = make_salesperson(conn, tenant)
    doc = make_document(conn, tenant, make_operation(conn, tenant, "Julián Rivas", "Japón"), "itinerary")
    history_id = record_delivery(conn, tenant, asker, doc)
    with conn.cursor() as cur:
        cur.execute("SELECT tenant_id, vendedor_id, entity, entity_id, action, status, "
                    "created_at IS NOT NULL FROM history WHERE id=%s", (history_id,))
        assert cur.fetchone() == (tenant, asker, "document", doc, "delivered", "ok", True)


def test_two_deliveries_of_the_same_document_leave_two_records(conn):
    # Each handover counts: asking again later is a new event, not a duplicate.
    tenant = make_tenant(conn)
    asker = make_salesperson(conn, tenant)
    doc = make_document(conn, tenant, make_operation(conn, tenant, "Julián Rivas", "Japón"), "voucher")
    assert record_delivery(conn, tenant, asker, doc) != record_delivery(conn, tenant, asker, doc)


def test_a_document_of_another_tenant_is_refused_and_nothing_is_written(conn):
    mine, theirs = make_tenant(conn), make_tenant(conn)
    asker = make_salesperson(conn, mine)
    their_doc = make_document(conn, theirs, make_operation(conn, theirs, "Julián Rivas", "Japón"), "itinerary")
    with pytest.raises(ValueError):
        record_delivery(conn, mine, asker, their_doc)
    with conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM history WHERE entity='document' AND entity_id=%s", (their_doc,))
        assert cur.fetchone()[0] == 0
