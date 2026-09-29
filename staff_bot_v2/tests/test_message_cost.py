# -*- coding: utf-8 -*-
"""Tests for message_cost.py. Like test_spend.py, they need a real Postgres
and skip themselves without STAFF_BOT_DEV_DATABASE_URL. $0: they call neither
Twilio nor any model, they only insert rows the way inbound.py and outbound.py
really would."""
import os

import pytest
from pydantic import BaseModel

from staff_bot_v2 import message_cost, outbound, spend, llm, inbound

DSN = os.environ.get("STAFF_BOT_DEV_DATABASE_URL")
pytestmark = pytest.mark.skipif(not DSN, reason="STAFF_BOT_DEV_DATABASE_URL not configured")


class _TestResponse(BaseModel):
    number: int


class _FakeAdapter:
    provider = "fake"
    model = "fake-1"

    def call(self, *, system, user, schema, temperature=0.0, max_tokens=1024):
        return llm.CallResult(
            output=_TestResponse(number=1), provider=self.provider, model=self.model,
            input_tokens=10, output_tokens=5, cost_usd=0.03, latency_seconds=0.01, attempts=1,
        )


@pytest.fixture(scope="module")
def conn():
    from staff_bot_v2.dev import prepare_test_database
    c = prepare_test_database(DSN)
    yield c


@pytest.fixture(scope="module")
def tenant_id(conn):
    with conn.cursor() as cur:
        cur.execute("SELECT id FROM tenants ORDER BY id LIMIT 1")
        return cur.fetchone()[0]


def _new_salesperson(conn, tenant_id, whatsapp) -> int:
    with conn.cursor() as cur:
        cur.execute(
            "INSERT INTO vendedores (tenant_id, nombre, whatsapp) VALUES (%s, 'Test salesperson', %s) RETURNING id",
            (tenant_id, whatsapp),
        )
        salesperson_id = cur.fetchone()[0]
    conn.commit()
    return salesperson_id


def test_messages_today_counts_inbound_and_only_what_was_actually_sent(conn, tenant_id):
    salesperson_id = _new_salesperson(conn, tenant_id, "5213000001")

    before = message_cost.messages_today(conn, tenant_id)

    inbound.receive_message(conn, tenant_id, salesperson_id, sid="CM1", text="hi")
    inbound.receive_message(conn, tenant_id, salesperson_id, sid="CM2", text="hi again")

    r1 = outbound.enqueue_message(conn, tenant_id, salesperson_id, "+5215500000000", "text", {"text": "a"}, idempotency_key="CS1")
    outbound.mark_sent(conn, r1["id"], "SID-A")  # WAS sent: counts
    r2 = outbound.enqueue_message(conn, tenant_id, salesperson_id, "+5215500000000", "text", {"text": "b"}, idempotency_key="CS2")
    # r2 stays 'pending' on purpose: mark_sent is never called on it

    after = message_cost.messages_today(conn, tenant_id)
    assert after[0] == before[0] + 2  # the 2 inbound
    assert after[1] == before[1] + 1  # only the one actually marked sent


def test_twilio_cost_today_is_the_count_times_the_fixed_price(conn, tenant_id):
    inbound_count, outbound_count = message_cost.messages_today(conn, tenant_id)
    cost = message_cost.twilio_cost_today(conn, tenant_id)
    assert cost == pytest.approx((inbound_count + outbound_count) * 0.005)


def test_spend_summary_today_joins_llm_and_twilio(conn, tenant_id):
    spend.log_call(conn, tenant_id, "test_node",
                    llm.call_model(_FakeAdapter(), system="s", user="u", schema=_TestResponse))
    summary = message_cost.spend_summary_today(conn, tenant_id)
    assert summary["total_cost_usd"] == pytest.approx(summary["twilio_cost_usd"] + summary["llm_cost_usd"])
    assert summary["llm_cost_usd"] >= 0.03  # at least the one just logged here
