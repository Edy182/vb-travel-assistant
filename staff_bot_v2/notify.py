# -*- coding: utf-8 -*-
"""`notify`: the clock (document 17, request 14). It is NOT a graph step (decision 1): a separate loop of the worker that finds what is due and writes it to the outbox, where the sender already
takes it from. No model.

Four pieces so far: the REQUESTED REMINDERS (document 11), the PAYMENT notices (a payment coming due, a payment overdue), the UPCOMING TRIP notice and the QUOTE FOLLOW-UP. The last automatic notice
(drafts with no reply) will use the same claim, the same night window and the same template path.

- **One transaction per tick** (the transactional outbox): the due rows are claimed with `FOR UPDATE SKIP LOCKED`, each one is written to the outbox and marked `sent`, and everything commits together. A
  crash before the commit leaves the rows `pending` and nothing in the outbox; after it the sender retries what it could not deliver. So no "claimed" row can be left hanging and no rescuer is needed
  (document 11, decision 3, asked for one because the claim and the sending were separate steps).
- **The payment notices are rows too** (`generate_payment_notices`): each tick creates, for every active sale with a balance, the row of TODAY's stage (7, 3 or 1 days before the due date; 1, 2 or 3
  days after it), at 9:00 in the franchise's zone (AVI-02, AVI-07). Only today's stage (AVI-09): after an outage the missed days are not made up. The key carries the due date, so a due date that was
  changed gets its own notices. The same row then goes through the same sending as a reminder.
- **The trip notice** (`generate_trip_notices`): three days before a sale's departure date, at 9:00, to the sale's owner only (AVI-02, AVI-03). Same shape as the payment ones: today's stage only, the key carries the
  departure date (a moved departure gets its own notice), checked again when sent.
- **The quote follow-up** (`generate_followups`, CNV-04): an ACTIVE QUOTE with nobody's answer gets a notice `dias_seguimiento_cotizacion` days (the franchise's setting, 3 by default) after its quote date,
  at 9:00, for its owner only; at most three in all. The next one is that many days after the last notice or after the person's reply ("still interested", kept in the dated history, CNV-05),
  whichever is later. After the third one comes a FOURTH message, the question "do I close it?" (`cierre_cotizacion_v1`, CNV-04: "at most three notices; then it asks whether to close it"), on the same
  schedule; nothing follows it. A quote that fell due while the clock was off is caught up only within one interval: an old forgotten quote never floods the person the day the clock is turned on.
- **Still valid when sent** (AVI-04): a payment notice is checked again at the moment of sending; a sale that was paid or cancelled meanwhile is not notified (the row is dismissed). A trip notice is dismissed when
  the sale was cancelled, lost its departure date, or the departure already passed.
- **Who** (AVI-03): the sale's owner; an OVERDUE payment also goes to the franchise's owner(s), who are not copied on the others (document 17, decision 9).
- **Never at night** (REC-07): nothing goes out between 22:00 and 07:00 in the person's zone, and a notice left waiting by the night or by an outage goes at 8:00, not at 7:00 (`may_send`).
- **A late reminder says so** (decision 5, AVI-09): more than half an hour past its moment, its text carries "(era para el ...)"; it is still sent, never dropped.
- **Always a template** (decision 6): `recordatorio_v1`, `pago_por_vencer_v1` or `pago_vencido_v1`, with the variables and the buttons' notice id (`notice:<id>:...`, which `shortcuts` routes). The send is only
  turned on when the worker is given the template's sid (`TWILIO_TEMPLATE_SIDS`); until Meta approves the templates the rows simply stay `pending`.

Nothing in this file imports `langgraph` or `langchain`.
"""
from __future__ import annotations

import logging
import re
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo

from staff_bot_v2 import outbound
from staff_bot_v2.nodes.reminder_tools import to_utc
from staff_bot_v2.summaries import format_date, format_money, format_moment

log = logging.getLogger(__name__)
TEMPLATE_OF = {"requested_reminder": "recordatorio_v1", "payment_due_soon": "pago_por_vencer_v1", "payment_overdue": "pago_vencido_v1", "upcoming_trip": "viaje_proximo_v1",
               "quote_followup": "seguimiento_cotizacion_v1"}
ASK_TEMPLATE = "cierre_cotizacion_v1"   # the fourth message of a quote's follow-up: same type, stage `ASK_STAGE`
NIGHT_FROM, NIGHT_TO, MORNING = time(22, 0), time(7, 0), time(8, 0)
NOTICE_AT = time(9, 0)                 # AVI-07: the automatic notices go at nine in the morning
LATE_AFTER = timedelta(minutes=30)
MAX_PER_TICK = 20
DUE_SOON_DAYS = (7, 3, 1)              # AVI-02: days BEFORE the due date (numbers proposed in document 02)
OVERDUE_DAYS = (1, 2, 3)               # AVI-08: every day for three days after it
FOLLOWUP_MAX = 3                       # CNV-04: at most three follow-up notices per quote...
ASK_STAGE = FOLLOWUP_MAX + 1           # ...and then one more message that asks whether to close it (`cierre_cotizacion_v1`); nothing follows it
TRIP_DAYS = 3                          # AVI-02: the trip notice goes three days before the departure (a number proposed in document 02)
ZONE = "America/Mexico_City"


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


def payment_message(row: dict, today: date) -> tuple[str, dict]:
    """(the template, its variables) for a payment notice, from the sale as it is NOW (so the amount is what is still owed today). `pago_por_vencer_v1`: 1 client, 2 destination, 3 amount due, 4 due
    date, 5 the notice's id; `pago_vencido_v1`: 1 client, 2 destination, 3 days overdue, 4 the notice's id."""
    client, destination = _clean(row["client"]), _clean(row["destination"])
    if row["type"] == "payment_overdue":
        return TEMPLATE_OF["payment_overdue"], {"1": client, "2": destination, "3": str((today - row["due"]).days), "4": str(row["id"])}
    return TEMPLATE_OF["payment_due_soon"], {"1": client, "2": destination, "3": format_money(row["balance"], row["currency"]), "4": format_date(row["due"]), "5": str(row["id"])}


def trip_message(row: dict) -> tuple[str, dict]:
    """(the template, its variables) for an upcoming trip, from the sale as it is NOW. `viaje_proximo_v1`: 1 client, 2 destination, 3 departure date, 4 the notice's id."""
    return TEMPLATE_OF["upcoming_trip"], {"1": _clean(row["client"]), "2": _clean(row["destination"]), "3": format_date(row["departure"]), "4": str(row["id"])}


def followup_message(row: dict, today: date) -> tuple[str, dict]:
    """(the template, its variables) for a quote follow-up. `seguimiento_cotizacion_v1` (stages 1 to 3) and `cierre_cotizacion_v1` (the question of the stage 4) take the same variables: 1 client,
    2 destination, 3 days since the quote, 4 the notice's id."""
    return (ASK_TEMPLATE if row.get("stage") == ASK_STAGE else TEMPLATE_OF["quote_followup"]), {"1": _clean(row["client"]), "2": _clean(row["destination"]), "3": str(max((today - row["quote_date"]).days, 0)), "4": str(row["id"])}


def stage_of(due: date, today: date) -> tuple[str, int] | None:
    """(the notice type, its stage) for TODAY, or None when today is not one of its days (AVI-02, AVI-08, AVI-09: only today's stage)."""
    days = (due - today).days
    if days in DUE_SOON_DAYS:
        return "payment_due_soon", days
    if -days in OVERDUE_DAYS:
        return "payment_overdue", -days
    return None


def generate_payment_notices(conn, *, now_utc: datetime | None = None) -> int:
    """Creates today's payment notices (rows `pending` for 9:00 local). Idempotent: the key is the sale, its due date and the stage, plus the recipient. Returns how many rows were new."""
    now_utc = now_utc or datetime.now(timezone.utc)
    window = (now_utc.date() - timedelta(days=4), now_utc.date() + timedelta(days=8))   # wide enough for any zone: the stage is decided per franchise below
    made = 0
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT o.id, o.tenant_id, o.vendedor_id, o.payment_due_date, t.zona_horaria, o.sale_price, "
                "COALESCE((SELECT sum(p.amount) FROM active_payments p WHERE p.operation_id = o.id AND p.tenant_id = o.tenant_id), 0), "
                "COALESCE((SELECT array_agg(v.id) FROM vendedores v WHERE v.tenant_id = o.tenant_id AND v.es_dueno), '{}') "
                "FROM operations o JOIN tenants t ON t.id = o.tenant_id "
                "WHERE o.type = 'sale' AND o.status = 'active' AND o.payment_due_date BETWEEN %s AND %s", window)
            sales = cur.fetchall()
        for op_id, tenant_id, owner_id, due, tz_name, price, paid, owners in sales:
            if Decimal(price or 0) - Decimal(paid) <= 0:   # AVI-04: already paid
                continue
            tz_name = tz_name or ZONE
            today = now_utc.astimezone(ZoneInfo(tz_name)).date()
            found = stage_of(due, today)
            if found is None:
                continue
            kind, stage = found
            recipients = [owner_id] + ([o for o in owners if o != owner_id] if kind == "payment_overdue" else [])   # AVI-03: an overdue payment also goes to the franchise's owner(s)
            at = datetime.combine(today, NOTICE_AT)
            with conn.cursor() as cur:
                for person in recipients:
                    cur.execute(
                        "INSERT INTO notifications (tenant_id, vendedor_id, type, operation_id, expires_at, expires_local, timezone, stage, idempotency_key) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s) "
                        "ON CONFLICT (tenant_id, idempotency_key) WHERE idempotency_key IS NOT NULL DO NOTHING",
                        (tenant_id, person, kind, op_id, to_utc(at, tz_name), at, tz_name, stage, f"{kind}:{op_id}:{due.isoformat()}:{stage}:{person}"))
                    made += cur.rowcount
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return made


def generate_trip_notices(conn, *, now_utc: datetime | None = None) -> int:
    """Creates today's upcoming-trip notices (rows `pending` for 9:00 local): every active sale whose departure is `TRIP_DAYS` days from the franchise's today, for the sale's owner. Idempotent: the key is
    the sale, its departure date and the person. Returns how many rows were new."""
    now_utc = now_utc or datetime.now(timezone.utc)
    window = (now_utc.date() + timedelta(days=TRIP_DAYS - 1), now_utc.date() + timedelta(days=TRIP_DAYS + 1))   # wide enough for any zone: the day is decided per franchise below
    made = 0
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT o.id, o.tenant_id, o.vendedor_id, o.departure_date, t.zona_horaria FROM operations o JOIN tenants t ON t.id = o.tenant_id "
                "WHERE o.type = 'sale' AND o.status = 'active' AND o.vendedor_id IS NOT NULL AND o.departure_date BETWEEN %s AND %s", window)
            sales = cur.fetchall()
        for op_id, tenant_id, owner_id, departure, tz_name in sales:
            tz_name = tz_name or ZONE
            today = now_utc.astimezone(ZoneInfo(tz_name)).date()
            if (departure - today).days != TRIP_DAYS:
                continue
            at = datetime.combine(today, NOTICE_AT)
            with conn.cursor() as cur:
                cur.execute(
                    "INSERT INTO notifications (tenant_id, vendedor_id, type, operation_id, expires_at, expires_local, timezone, stage, idempotency_key) VALUES (%s, %s, 'upcoming_trip', %s, %s, %s, %s, %s, %s) "
                    "ON CONFLICT (tenant_id, idempotency_key) WHERE idempotency_key IS NOT NULL DO NOTHING",
                    (tenant_id, owner_id, op_id, to_utc(at, tz_name), at, tz_name, TRIP_DAYS, f"upcoming_trip:{op_id}:{departure.isoformat()}:{owner_id}"))
                made += cur.rowcount
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return made


def generate_followups(conn, *, now_utc: datetime | None = None) -> int:
    """Creates today's quote follow-up notices (rows `pending` for 9:00 local). Returns how many rows were new. Every active quote with a quote date and an owner is looked at: how many notices it has had
    (any status: a dismissed one still counts toward the maximum), the day of the last one and the day of the person's last reply (history `followup`)."""
    now_utc = now_utc or datetime.now(timezone.utc)
    made = 0
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT o.id, o.tenant_id, o.vendedor_id, o.quote_date, t.zona_horaria, t.dias_seguimiento_cotizacion, "
                "(SELECT count(*) FROM notifications n WHERE n.tenant_id = o.tenant_id AND n.operation_id = o.id AND n.type = 'quote_followup'), "
                "(SELECT max(n.expires_local) FROM notifications n WHERE n.tenant_id = o.tenant_id AND n.operation_id = o.id AND n.type = 'quote_followup'), "
                "(SELECT max(h.created_at) FROM history h WHERE h.tenant_id = o.tenant_id AND h.entity = 'operation' AND h.entity_id = o.id AND h.action = 'followup') "
                "FROM operations o JOIN tenants t ON t.id = o.tenant_id "
                "WHERE o.type = 'quote' AND o.status = 'active' AND o.vendedor_id IS NOT NULL AND o.quote_date IS NOT NULL")
            quotes = cur.fetchall()
        for op_id, tenant_id, owner_id, quote_date, tz_name, every, notices, last_notice, last_reply in quotes:
            if notices >= ASK_STAGE:
                continue
            tz_name = tz_name or ZONE
            zone = ZoneInfo(tz_name)
            today = now_utc.astimezone(zone).date()
            every = max(int(every or 3), 1)
            base = max([d for d in (quote_date, last_notice.date() if last_notice else None, last_reply.astimezone(zone).date() if last_reply else None) if d])
            due = base + timedelta(days=every)
            if not due <= today < due + timedelta(days=every):   # not yet, or too late to catch up (an old quote does not flood the person the day the clock is turned on)
                continue
            at = datetime.combine(today, NOTICE_AT)
            with conn.cursor() as cur:
                cur.execute(
                    "INSERT INTO notifications (tenant_id, vendedor_id, type, operation_id, expires_at, expires_local, timezone, stage, idempotency_key) VALUES (%s, %s, 'quote_followup', %s, %s, %s, %s, %s, %s) "
                    "ON CONFLICT (tenant_id, idempotency_key) WHERE idempotency_key IS NOT NULL DO NOTHING",
                    (tenant_id, owner_id, op_id, to_utc(at, tz_name), at, tz_name, notices + 1, f"quote_followup:{op_id}:{notices + 1}:{owner_id}"))
                made += cur.rowcount
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return made


def tick(conn, *, now_utc: datetime | None = None, limit: int = MAX_PER_TICK) -> int:
    """Creates today's payment and trip notices and sends what is due now. Returns how many notices were queued. The sending is one transaction: claim, write to the outbox, mark sent, commit."""
    now_utc = now_utc or datetime.now(timezone.utc)
    generate_payment_notices(conn, now_utc=now_utc)
    generate_trip_notices(conn, now_utc=now_utc)
    generate_followups(conn, now_utc=now_utc)
    sent = 0
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT n.id, n.tenant_id, n.vendedor_id, n.type, n.text, n.expires_at, n.expires_local, n.timezone, n.stage, v.whatsapp, c.name, o.destination, o.currency, o.type, o.status, "
                "o.payment_due_date, o.departure_date, o.quote_date, COALESCE(o.sale_price, 0) - COALESCE((SELECT sum(p.amount) FROM active_payments p WHERE p.operation_id = o.id AND p.tenant_id = o.tenant_id), 0) "
                "FROM notifications n JOIN vendedores v ON v.id = n.vendedor_id AND v.tenant_id = n.tenant_id "
                "LEFT JOIN operations o ON o.id = n.operation_id LEFT JOIN clients c ON c.id = o.client_id "
                "WHERE n.type = ANY(%s) AND n.status = 'pending' AND n.expires_at <= %s ORDER BY n.expires_at, n.id LIMIT %s FOR UPDATE OF n SKIP LOCKED",
                (list(TEMPLATE_OF), now_utc, limit))
            due = cur.fetchall()
        for id_, tenant_id, person, kind, text, expires_at, expires_local, tz_name, stage, number, client, destination, currency, op_type, op_status, due_date, departure, quote_date, balance in due:
            if not number:
                log.warning("notice %s cannot be sent: the person has no WhatsApp number", id_)
                continue
            zone = ZoneInfo(tz_name or ZONE)
            now_local = now_utc.astimezone(zone).replace(tzinfo=None)
            if not may_send(now_local, expires_local):
                continue
            if kind == "requested_reminder":
                template, variables = reminder_message({"id": id_, "text": text, "expires_at": expires_at, "expires_local": expires_local, "client": client, "destination": destination}, now_utc)
            elif kind == "upcoming_trip":
                if not (op_type == "sale" and op_status == "active" and departure is not None and departure >= now_local.date()):   # cancelled, lost, no date or already gone: not notified
                    with conn.cursor() as cur:
                        cur.execute("UPDATE notifications SET status = 'dismissed' WHERE id = %s AND tenant_id = %s", (id_, tenant_id))
                    continue
                template, variables = trip_message({"id": id_, "client": client, "destination": destination, "departure": departure})
            elif kind == "quote_followup":
                if not (op_type == "quote" and op_status == "active" and quote_date is not None):   # converted, lost or cancelled since: not notified
                    with conn.cursor() as cur:
                        cur.execute("UPDATE notifications SET status = 'dismissed' WHERE id = %s AND tenant_id = %s", (id_, tenant_id))
                    continue
                template, variables = followup_message({"id": id_, "stage": stage, "client": client, "destination": destination, "quote_date": quote_date}, now_local.date())
            else:
                if not (op_type == "sale" and op_status == "active" and balance > 0 and due_date is not None):   # AVI-04: paid or cancelled since it was made: not notified
                    with conn.cursor() as cur:
                        cur.execute("UPDATE notifications SET status = 'dismissed' WHERE id = %s AND tenant_id = %s", (id_, tenant_id))
                    continue
                template, variables = payment_message({"id": id_, "type": kind, "client": client, "destination": destination, "currency": currency, "balance": Decimal(balance), "due": due_date},
                                                      now_local.date())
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


__all__ = ["ASK_STAGE", "ASK_TEMPLATE", "TEMPLATE_OF", "followup_message", "generate_followups", "generate_payment_notices", "generate_trip_notices", "may_send", "payment_message", "reminder_message", "stage_of", "tick", "trip_message"]
