# -*- coding: utf-8 -*-
"""`notify`: the clock (document 17, request 14). It is NOT a graph step (decision 1): a separate loop of the worker that finds what is due and writes it to the outbox, where the sender already
takes it from. No model.

This first piece sends the REQUESTED REMINDERS (document 11). The automatic notices (payments, trips, quote follow-up, drafts with no reply) are the next pieces: they will use the same claim, the same
night window and the same template path.

- **One transaction per tick** (the transactional outbox): the due rows are claimed with `FOR UPDATE SKIP LOCKED`, each one is written to the outbox and marked `sent`, and everything commits together. A
  crash before the commit leaves the rows `pending` and nothing in the outbox; after it the sender retries what it could not deliver. So no "claimed" row can be left hanging and no rescuer is needed
  (document 11, decision 3, asked for one because the claim and the sending were separate steps).
- **Idempotent by the notice and its moment** (`notice:<id>:<when>`): two ticks, or two workers, never queue the same notice twice; a postponed reminder has a new moment, so it can be sent again.
- **Never at night** (REC-07): nothing goes out between 22:00 and 07:00 in the person's zone, and a notice that was left waiting by the night or by an outage goes at 8:00, not at 7:00 (`may_send`).
- **A late notice says so** (decision 4, AVI-09): a reminder more than half an hour past its moment carries "(era para el ...)" in its text; it is still sent, never dropped.
- **Always a template** (decision 6): the message that reaches the person is the approved template `recordatorio_v1` with its variables and its buttons (`notice:<id>:done|postpone`, which `shortcuts` already routes).
  The send is only turned on when the worker is given the template's sid (`TWILIO_TEMPLATE_SIDS`); until Meta approves the templates the rows simply stay `pending`.

Nothing in this file imports `langgraph` or `langchain`.
"""
from __future__ import annotations

import logging
import re
from datetime import datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from staff_bot_v2 import outbound
from staff_bot_v2.summaries import format_moment

log = logging.getLogger(__name__)
TEMPLATE_OF = {"requested_reminder": "recordatorio_v1"}
NIGHT_FROM, NIGHT_TO, MORNING = time(22, 0), time(7, 0), time(8, 0)
LATE_AFTER = timedelta(minutes=30)
MAX_PER_TICK = 20


def may_send(now_local: datetime, scheduled_local: datetime) -> bool:
    """REC-07 and AVI-09. Not between 22:00 and 07:00. Between 07:00 and 08:00 only a notice that was SET for that early hour of today (a moment the person asked for, 07:30 is allowed); a notice
    that was left waiting by the night or by an outage goes at 8:00."""
    at = now_local.time()
    if at >= NIGHT_FROM or at < NIGHT_TO:
        return False
    if at < MORNING:
        return scheduled_local.date() == now_local.date() and NIGHT_TO <= scheduled_local.time() < MORNING
    return True


def _clean(text: str) -> str:
    """A variable of a template cannot hold line breaks or tabs: one line."""
    return re.sub(r"\s+", " ", text or "").strip()


def reminder_message(row: dict, now_utc: datetime) -> tuple[str, dict]:
    """(the template, its variables) for one due reminder: `{{1}}` what to remind, `{{2}}` the sale, `{{3}}` the notice's id (the buttons carry it)."""
    text = _clean(row["text"]) or "tu recordatorio"
    if now_utc - row["expires_at"] > LATE_AFTER:
        text = f"{text} (era para el {format_moment(row['expires_local'])})"
    sale = f"{row['client']} a {row['destination']}".strip() if row.get("client") else "ninguna"
    return TEMPLATE_OF["requested_reminder"], {"1": text, "2": sale, "3": str(row["id"])}


def tick(conn, *, now_utc: datetime | None = None, limit: int = MAX_PER_TICK) -> int:
    """Sends what is due now. Returns how many reminders were queued. One transaction: claim, write to the outbox, mark sent, commit."""
    now_utc = now_utc or datetime.now(timezone.utc)
    sent = 0
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT n.id, n.tenant_id, n.vendedor_id, n.text, n.expires_at, n.expires_local, n.timezone, v.whatsapp, c.name, o.destination "
                "FROM notifications n JOIN vendedores v ON v.id = n.vendedor_id AND v.tenant_id = n.tenant_id "
                "LEFT JOIN operations o ON o.id = n.operation_id LEFT JOIN clients c ON c.id = o.client_id "
                "WHERE n.type = 'requested_reminder' AND n.status = 'pending' AND n.expires_at <= %s ORDER BY n.expires_at, n.id LIMIT %s FOR UPDATE OF n SKIP LOCKED",
                (now_utc, limit))
            due = cur.fetchall()
        for id_, tenant_id, person, text, expires_at, expires_local, tz_name, number, client, destination in due:
            if not number:
                log.warning("reminder %s cannot be sent: the person has no WhatsApp number", id_)
                continue
            if not may_send(now_utc.astimezone(ZoneInfo(tz_name or "America/Mexico_City")).replace(tzinfo=None), expires_local):
                continue
            template, variables = reminder_message({"id": id_, "text": text, "expires_at": expires_at, "expires_local": expires_local, "client": client, "destination": destination}, now_utc)
            outbound.enqueue_message(conn, tenant_id, person, number, "template", {"template": template}, template=template, variables=variables,
                                     idempotency_key=f"notice:{id_}:{expires_local.isoformat(timespec='minutes')}", commit=False)
            with conn.cursor() as cur:
                cur.execute("UPDATE notifications SET status = 'sent', sent_at = %s, attempts = attempts + 1 WHERE id = %s AND tenant_id = %s", (now_utc, id_, tenant_id))
            sent += 1
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return sent


__all__ = ["TEMPLATE_OF", "may_send", "reminder_message", "tick"]
