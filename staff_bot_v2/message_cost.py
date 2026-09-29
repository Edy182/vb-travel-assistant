# -*- coding: utf-8 -*-
"""Message count and Twilio cost per tenant (document 21, slice 0, task 10).
Together with `spend.py` (task 6): the two answer "how much does it cost to
run this tenant" -- one for the model, this one for the channel.

Twilio charges $0.005 USD per WhatsApp message, INBOUND OR OUTBOUND, on top
of Meta's own fees, even inside the 24h window -- official source
(`twilio.com/en-us/whatsapp/pricing`), already verified and cited in document
22. No cost column is added per row: unlike `llm_spend` (a model's cost
varies by tokens), Twilio's charge is the SAME fixed figure per message --
counting rows and multiplying on read is enough, there is nothing to lose by
not storing it.

`inbox` is counted in full: idempotency by `sid` already guarantees there are
no extra rows. `outbox` only counts what was actually sent (`status =
'sent'`, dated by `sent_at`) -- a message that stayed 'pending' or ended up
'failed' never cost Twilio anything.

Nothing in this file imports `langgraph` or `langchain`.
"""
from __future__ import annotations

from staff_bot_v2 import spend

TWILIO_USD_PRICE_PER_MESSAGE = 0.005  # verified 2026-09-28, document 22


def messages_today(conn, tenant_id: int) -> tuple[int, int]:
    """(inbound, outbound) for the TENANT's calendar day -- same timezone
    criterion as `spend.py` (document 30)."""
    with conn.cursor() as cur:
        cur.execute("""
            SELECT
                (SELECT count(*) FROM inbox ib JOIN tenants te ON te.id = ib.tenant_id
                 WHERE ib.tenant_id = %s
                   AND (ib.created_at AT TIME ZONE te.zona_horaria)::date
                     = (now() AT TIME ZONE te.zona_horaria)::date),
                (SELECT count(*) FROM outbox ob JOIN tenants te ON te.id = ob.tenant_id
                 WHERE ob.tenant_id = %s AND ob.status = 'sent'
                   AND (ob.sent_at AT TIME ZONE te.zona_horaria)::date
                     = (now() AT TIME ZONE te.zona_horaria)::date)
        """, (tenant_id, tenant_id))
        return cur.fetchone()


def messages_this_month(conn, tenant_id: int) -> tuple[int, int]:
    with conn.cursor() as cur:
        cur.execute("""
            SELECT
                (SELECT count(*) FROM inbox ib JOIN tenants te ON te.id = ib.tenant_id
                 WHERE ib.tenant_id = %s
                   AND date_trunc('month', ib.created_at AT TIME ZONE te.zona_horaria)
                     = date_trunc('month', now() AT TIME ZONE te.zona_horaria)),
                (SELECT count(*) FROM outbox ob JOIN tenants te ON te.id = ob.tenant_id
                 WHERE ob.tenant_id = %s AND ob.status = 'sent'
                   AND date_trunc('month', ob.sent_at AT TIME ZONE te.zona_horaria)
                     = date_trunc('month', now() AT TIME ZONE te.zona_horaria))
        """, (tenant_id, tenant_id))
        return cur.fetchone()


def twilio_cost_today(conn, tenant_id: int) -> float:
    inbound, outbound = messages_today(conn, tenant_id)
    return (inbound + outbound) * TWILIO_USD_PRICE_PER_MESSAGE


def twilio_cost_this_month(conn, tenant_id: int) -> float:
    inbound, outbound = messages_this_month(conn, tenant_id)
    return (inbound + outbound) * TWILIO_USD_PRICE_PER_MESSAGE


def spend_summary_today(conn, tenant_id: int) -> dict:
    """Joins model spend (document 30) and Twilio cost in one place --
    "count messages... together with llm_spend" (document 21, task 10). Not a
    new table: computed on read, from the same sources."""
    inbound, outbound = messages_today(conn, tenant_id)
    twilio_cost = (inbound + outbound) * TWILIO_USD_PRICE_PER_MESSAGE
    llm_cost = spend.spend_today(conn, tenant_id)
    return {
        "inbound_messages": inbound,
        "outbound_messages": outbound,
        "twilio_cost_usd": twilio_cost,
        "llm_cost_usd": llm_cost,
        "total_cost_usd": twilio_cost + llm_cost,
    }


def spend_summary_this_month(conn, tenant_id: int) -> dict:
    inbound, outbound = messages_this_month(conn, tenant_id)
    twilio_cost = (inbound + outbound) * TWILIO_USD_PRICE_PER_MESSAGE
    llm_cost = spend.spend_this_month(conn, tenant_id)
    return {
        "inbound_messages": inbound,
        "outbound_messages": outbound,
        "twilio_cost_usd": twilio_cost,
        "llm_cost_usd": llm_cost,
        "total_cost_usd": twilio_cost + llm_cost,
    }
