# -*- coding: utf-8 -*-
"""`notify`: the clock (document 17, request 14). It is NOT a graph step (decision 1): a separate loop of the worker that finds what is due and writes it to the outbox, where the sender already
takes it from. No model.

Five pieces: the REQUESTED REMINDERS (document 11), the PAYMENT notices (a payment coming due, a payment overdue), the UPCOMING TRIP notice, the QUOTE FOLLOW-UP and the DRAFTS WITH NO REPLY. All of them use
the same claim, the same night window and the same template path.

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
- **Drafts with no reply** (`generate_draft_notices`, PED-07): an open draft that nobody has touched for 1 and for 3 days gets a reminder ("tienes sin terminar la cotización de X y le falta Y": Retomar,
  Descartar) and at 6 days a last warning that it will be discarded in a day (the draft lives 7 days from its last change); for its owner only, at 9:00. A change to the draft starts the count again.
- **Still valid when sent** (AVI-04): a payment notice is checked again at the moment of sending; a sale that was paid or cancelled meanwhile is not notified (the row is dismissed). A trip notice is dismissed when
  the sale was cancelled, lost its departure date, or the departure already passed.
- **Who** (AVI-03): the sale's owner; an OVERDUE payment also goes to the franchise's owner(s), who are not copied on the others (document 17, decision 9).
- **Never at night** (REC-07): nothing goes out between 22:00 and 07:00 in the person's zone, and a notice left waiting by the night or by an outage goes at 8:00, not at 7:00 (`may_send`).
- **A late reminder says so** (decision 5, AVI-09): more than half an hour past its moment, its text carries "(era para el ...)"; it is still sent, never dropped.
- **A template, except inside the person's 24-hour window** (decision 6, REVISED 2026-10-04): `recordatorio_v1`, `pago_por_vencer_v1` or `pago_vencido_v1`..., with the variables and the buttons' notice id
  (`notice:<id>:...`, which `shortcuts` routes). The send is only turned on when the worker is given the template's sid (`TWILIO_TEMPLATE_SIDS`); until Meta approves the templates the rows simply stay
  `pending`. Decision 6 was «always a template» because a template costs nothing inside the window; that holds for UTILITY and is false for MARKETING, which Meta charges always, and three of the six
  came back as MARKETING. So the templates of `FREE_TEXT_IN_WINDOW` go out as the same text with the same buttons as a normal message while the person wrote to the bot in the last 23 hours (free for Meta;
  Twilio's fee stays), and as the template otherwise. The utility ones are unchanged: free in the window either way, so there is nothing to save and nothing to risk.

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
               "quote_followup": "seguimiento_cotizacion_v1",
               "draft_no_response": "borrador_pendiente_v2", "checkin": "checkin_vuelo_v1"}
CHECKIN_TEMPLATE = TEMPLATE_OF["checkin"]
CHECKIN_DAYS = 1                       # the check-in notice goes one day before each leg of the trip (Edgar, 2026-10-25)
OUTBOUND, RETURN = 1, 2                # the notice's `stage`: which leg of the trip it is about
DRAFT_DAYS = (1, 3, 6)                 # PED-07: days of silence that get a notice; the last one is the warning that the draft is about to be discarded (its life is 7 days)
DRAFT_WARN_DAYS = 6
DRAFT_WARN_TEMPLATE = "borrador_por_descartar_v1"
ASK_TEMPLATE = "cierre_cotizacion_v1"   # the fourth message of a quote's follow-up: same type, stage `ASK_STAGE`
# The text of the templates that Meta charges even inside the window (category MARKETING, or the same family), as a normal message: the body of document 29 and its buttons (title, action of
# `notice:<id>:<action>`). WhatsApp's window is 24 hours from the person's last message; the margin is one hour, because Twilio accepts a message and only tells later (a status callback we do not
# read) that WhatsApp refused it for being outside the window: a message that waited more than an hour in the outbox would be lost silently, so the margin is what protects it.
WINDOW_MARGIN = timedelta(hours=23)
FREE_TEXT_IN_WINDOW: dict[str, tuple[str, tuple[tuple[str, str], ...]]] = {
    "recordatorio_v1": ("Recordatorio de Voyage: {{1}}. Venta relacionada: {{2}}. ¿Ya lo hiciste o lo pospones?", (("Hecho", "done"), ("Posponer", "postpone"))),
    "seguimiento_cotizacion_v1": ("Aviso de Voyage: la cotización de {{1}} a {{2}} lleva {{3}} días sin respuesta. Dime cómo va para actualizar su estado.",
                                  (("Sigue interesado", "still_interested"), ("Aceptó", "accepted"), ("Se cayó", "fell_through"))),
    "cierre_cotizacion_v1": ("Aviso de Voyage: la cotización de {{1}} a {{2}} lleva {{3}} días sin respuesta y ya te avisé tres veces. ¿La cierro como perdida?",
                             (("Sí, cerrarla", "close_quote"), ("Dejarla abierta", "keep_open"))),
    "borrador_pendiente_v2": ("Aviso de Voyage: tienes sin terminar {{1}} y le falta {{2}}. ¿Quieres retomarla o descartarla?", (("Retomar", "resume"), ("Descartar", "discard"))),
    "borrador_por_descartar_v1": ("Aviso de Voyage: {{1}} lleva varios días sin terminar y se descartará en un día si no la retomas. ¿Quieres retomarla o descartarla ya?",
                                  (("Retomar", "resume"), ("Descartar", "discard"))),
}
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
    if row.get("created_by"):   # an owner set it for this person: it says who, inside the same template variable (no new template). «, pedido por X» and not «De X: …»: the approved template already has a colon right before the variable
        text = f"{text}, pedido por {_clean(row['created_by']).split(' ')[0]}"
    if row.get("notice", 1) > 1:   # a reminder nobody answered, sent again (document 11): it says which time it is
        text = f"{text} (aviso {row['notice']})"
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


# Where a quote's follow-up counts from. A quote whose date is only a MONTH (`sale_date_precision = 'month'`, REG-21: the person did not remember the day) is dated the first of that month: counting from there would send the
# notice the day the clock is turned on. It counts from the day it was REGISTERED instead (never earlier than the month it says).
FOLLOWUP_FROM = "CASE WHEN o.sale_date_precision = 'month' THEN GREATEST(o.quote_date, o.created_at::date) ELSE o.quote_date END"


def followup_message(row: dict, today: date) -> tuple[str, dict]:
    """(the template, its variables) for a quote follow-up. `seguimiento_cotizacion_v1` (stages 1 to 3) and `cierre_cotizacion_v1` (the question of the stage 4) take the same variables: 1 client,
    2 destination, 3 days since the quote, 4 the notice's id."""
    return (ASK_TEMPLATE if row.get("stage") == ASK_STAGE else TEMPLATE_OF["quote_followup"]), {"1": _clean(row["client"]), "2": _clean(row["destination"]), "3": str(max((today - row["quote_date"]).days, 0)), "4": str(row["id"])}


def checkin_message(row: dict) -> tuple[str, dict]:
    """(the template, its variables) for a check-in notice, from the sale as it is NOW. `checkin_vuelo_v1`: 1 what happens tomorrow, with the client («Julián Rivas viaja a Cancún», «Julián Rivas regresa de
    Cancún»: the leg), 2 the notice's id. One variable and not two side by side: Meta does not accept variables next to each other."""
    client, destination = _clean(row["client"]), _clean(row["destination"])
    what = f"{client} viaja a {destination}" if row["stage"] == OUTBOUND else f"{client} regresa de {destination}"
    return CHECKIN_TEMPLATE, {"1": what, "2": str(row["id"])}


def draft_message(row: dict) -> tuple[str, dict]:
    """(the template, its variables) for a draft with no reply. `borrador_pendiente_v2` (days 1 and 3): 1 what it is ("la cotización de Julián Rivas"), 2 what it lacks, 3 the notice's id;
    `borrador_por_descartar_v1` (day 6, the warning): 1 what it is, 2 the notice's id."""
    from staff_bot_v2.register_flow import describe_draft   # lazy: the register flow is heavy and does not need to load with the clock
    what, lacks = describe_draft(row["data"])
    if row["stage"] >= DRAFT_WARN_DAYS:
        return DRAFT_WARN_TEMPLATE, {"1": _clean(what), "2": str(row["id"])}
    return TEMPLATE_OF["draft_no_response"], {"1": _clean(what), "2": _clean(lacks), "3": str(row["id"])}


def window_is_open(conn, tenant_id: int, salesperson_id: int, now_utc: datetime) -> bool:
    """The person wrote to the bot less than `WINDOW_MARGIN` ago, so WhatsApp lets us send them a normal message (and Meta does not charge for it)."""
    with conn.cursor() as cur:
        cur.execute("SELECT max(created_at) FROM inbox WHERE tenant_id = %s AND vendedor_id = %s", (tenant_id, salesperson_id))
        (last,) = cur.fetchone()
    return last is not None and timedelta(0) <= now_utc - last < WINDOW_MARGIN


def free_text_message(template: str, variables: dict, notice_id: int) -> dict | None:
    """The notice as a normal message with buttons (the same body and the same buttons as the template, filled with its variables), or None if this template is not one of `FREE_TEXT_IN_WINDOW`."""
    found = FREE_TEXT_IN_WINDOW.get(template)
    if found is None:
        return None
    body, buttons = found
    return {"type": "buttons", "body": re.sub(r"\{\{(\d+)\}\}", lambda m: str(variables[m.group(1)]), body),
            "buttons": [{"id": f"notice:{notice_id}:{action}", "label": title} for title, action in buttons]}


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


def generate_checkin_notices(conn, *, now_utc: datetime | None = None) -> int:
    """Creates today's check-in notices (rows `pending` for 9:00 local): every active sale with a leg of the trip (its departure, its return) `CHECKIN_DAYS` day from the franchise's today, for the sale's owner,
    one per leg. The sale carries only the DATES of the trip: the bot does not keep flights (the `flights` table is never written), so it cannot tell a flight from a bus or a stay with no transport, and the
    person decides with the question («Si viaja en avión...»). Idempotent: the key is the sale, the leg, the date and the person. Returns how many rows were new."""
    now_utc = now_utc or datetime.now(timezone.utc)
    window = (now_utc.date() + timedelta(days=CHECKIN_DAYS - 1), now_utc.date() + timedelta(days=CHECKIN_DAYS + 1))   # wide enough for any zone: the day is decided per franchise below
    made = 0
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT o.id, o.tenant_id, o.vendedor_id, o.departure_date, o.return_date, t.zona_horaria FROM operations o JOIN tenants t ON t.id = o.tenant_id "
                "WHERE o.type = 'sale' AND o.status = 'active' AND o.vendedor_id IS NOT NULL AND (o.departure_date BETWEEN %s AND %s OR o.return_date BETWEEN %s AND %s)", window + window)
            sales = cur.fetchall()
        for op_id, tenant_id, owner_id, departure, back, tz_name in sales:
            tz_name = tz_name or ZONE
            today = now_utc.astimezone(ZoneInfo(tz_name)).date()
            at = datetime.combine(today, NOTICE_AT)
            for leg, day in ((OUTBOUND, departure), (RETURN, back)):
                if day is None or (day - today).days != CHECKIN_DAYS:
                    continue
                with conn.cursor() as cur:
                    cur.execute(
                        "INSERT INTO notifications (tenant_id, vendedor_id, type, operation_id, expires_at, expires_local, timezone, stage, idempotency_key) VALUES (%s, %s, 'checkin', %s, %s, %s, %s, %s, %s) "
                        "ON CONFLICT (tenant_id, idempotency_key) WHERE idempotency_key IS NOT NULL DO NOTHING",
                        (tenant_id, owner_id, op_id, to_utc(at, tz_name), at, tz_name, leg, f"checkin:{op_id}:{leg}:{day.isoformat()}:{owner_id}"))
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
    from staff_bot_v2.alternatives import HIDDEN_ALTERNATIVE   # lazy, like the draft notices: the clock does not load the registration code until it needs it
    made = 0
    try:
        with conn.cursor() as cur:
            cur.execute(
                f"SELECT o.id, o.tenant_id, o.vendedor_id, {FOLLOWUP_FROM}, t.zona_horaria, t.dias_seguimiento_cotizacion, "
                "(SELECT count(*) FROM notifications n WHERE n.tenant_id = o.tenant_id AND n.operation_id = o.id AND n.type = 'quote_followup'), "
                "(SELECT max(n.expires_local) FROM notifications n WHERE n.tenant_id = o.tenant_id AND n.operation_id = o.id AND n.type = 'quote_followup'), "
                "(SELECT max(h.created_at) FROM history h WHERE h.tenant_id = o.tenant_id AND h.entity = 'operation' AND h.entity_id = o.id AND h.action = 'followup') "
                "FROM operations o JOIN tenants t ON t.id = o.tenant_id "
                f"WHERE o.type = 'quote' AND o.status = 'active' AND o.vendedor_id IS NOT NULL AND o.quote_date IS NOT NULL AND NOT {HIDDEN_ALTERNATIVE}")   # a TRIP is followed once: of its open options only the latest (the rule the reports already follow, document 06 «Alternatives of one trip», item 4)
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


def generate_draft_notices(conn, *, now_utc: datetime | None = None) -> int:
    """Creates today's notices for the open drafts nobody has touched for `DRAFT_DAYS` days (rows `pending` for 9:00 local). The days are counted in the franchise's zone from the draft's last change; the
    key carries that change, so a draft that is touched starts again. Returns how many rows were new."""
    now_utc = now_utc or datetime.now(timezone.utc)
    made = 0
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT d.id, d.tenant_id, d.vendedor_id, d.updated_at, d.expires_at, t.zona_horaria, d.payload FROM drafts d JOIN tenants t ON t.id = d.tenant_id "
                "WHERE d.status = 'open' AND d.updated_at <= %s AND (d.expires_at IS NULL OR d.expires_at > %s)", (now_utc, now_utc))
            found = cur.fetchall()
        from staff_bot_v2 import alternatives   # lazy: the clock does not need the registration code unless there is a draft to look at
        from staff_bot_v2.operation_data import OperationData
        for draft_id, tenant_id, owner_id, updated_at, expires_at, tz_name, payload in found:
            tz_name = tz_name or ZONE
            zone = ZoneInfo(tz_name)
            today = now_utc.astimezone(zone).date()
            idle = (today - updated_at.astimezone(zone).date()).days
            at = datetime.combine(today, NOTICE_AT)
            if idle not in DRAFT_DAYS or (expires_at is not None and expires_at <= to_utc(at, tz_name)):   # not a day of notice, or the draft ends before the notice would go
                continue
            if alternatives.find_identical(conn, tenant_id, OperationData.from_dict(payload)) is not None:   # a quote that is already registered: asking to resume the draft would register it twice (2026-10-16, Diego Vaca: folio 7 and 9)
                continue
            with conn.cursor() as cur:
                cur.execute(
                    "INSERT INTO notifications (tenant_id, vendedor_id, type, draft_id, expires_at, expires_local, timezone, stage, idempotency_key) VALUES (%s, %s, 'draft_no_response', %s, %s, %s, %s, %s, %s) "
                    "ON CONFLICT (tenant_id, idempotency_key) WHERE idempotency_key IS NOT NULL DO NOTHING",
                    (tenant_id, owner_id, draft_id, to_utc(at, tz_name), at, tz_name, idle, f"draft_no_response:{draft_id}:{updated_at.isoformat()}:{idle}"))
                made += cur.rowcount
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return made


def generate_reminder_resends(conn, *, now_utc: datetime) -> int:
    """A reminder that was sent and that nobody answered (not done, not postponed, not removed) is sent AGAIN the day after at 9:00 in the person's zone, up to `MAX_AUTO_RESENDS` times, and then it stops (Edgar,
    2026-10-22: the one he set for Gisela went out on the 18th, was never answered and nobody was told again). It goes back to `pending` and the usual sending does the rest. A reminder that has been waiting longer than
    that (a backlog, or the first day the rule is on) is sent now, not dated in the past, and never at night. Done, removed or postponed ones are not `sent`, so they never come here. Returns how many were queued."""
    from staff_bot_v2.nodes.reminder_tools import MAX_AUTO_RESENDS, RESEND_AT, requeue_for_resend, resend_counts
    made = 0
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT n.id, n.tenant_id, n.timezone, n.sent_at FROM notifications n WHERE n.type = 'requested_reminder' AND n.status = 'sent' AND n.sent_at IS NOT NULL AND n.sent_at <= %s "
                        "ORDER BY n.id LIMIT %s FOR UPDATE OF n SKIP LOCKED", (now_utc - timedelta(hours=6), MAX_PER_TICK))
            for id_, tenant_id, tz_name, sent_at in cur.fetchall():
                zone = ZoneInfo(tz_name or ZONE)
                now_local = now_utc.astimezone(zone).replace(tzinfo=None)
                due_local = datetime.combine(sent_at.astimezone(zone).date() + timedelta(days=1), RESEND_AT)
                if now_local < due_local or now_local.time() >= NIGHT_FROM:
                    continue
                automatic, _ = resend_counts(cur, tenant_id, id_)
                if automatic >= MAX_AUTO_RESENDS:
                    continue
                when = due_local if now_local - due_local <= LATE_AFTER else now_local.replace(second=0, microsecond=0)
                if requeue_for_resend(cur, tenant_id, id_, when, tz_name or ZONE, by=None, automatic=True):
                    made += 1
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return made


def tick(conn, *, now_utc: datetime | None = None, limit: int = MAX_PER_TICK, templates: set[str] | None = None) -> int:
    """Creates today's payment and trip notices and sends what is due now. Returns how many notices were queued. The sending is one transaction: claim, write to the outbox, mark sent, commit.
    `templates` is the names the worker was given (`TWILIO_TEMPLATE_SIDS`, the ones Meta approved): the check-in notice is neither created nor sent until ITS template is among them, so it can be merged
    and deployed before Meta answers and nothing happens; `None` (the tests) means all of them. The other kinds keep their behaviour: a missing template stays the configuration error it always was."""
    now_utc = now_utc or datetime.now(timezone.utc)
    checkin_on = templates is None or CHECKIN_TEMPLATE in templates
    generate_payment_notices(conn, now_utc=now_utc)
    generate_trip_notices(conn, now_utc=now_utc)
    if checkin_on:
        generate_checkin_notices(conn, now_utc=now_utc)
    generate_followups(conn, now_utc=now_utc)
    generate_draft_notices(conn, now_utc=now_utc)
    generate_reminder_resends(conn, now_utc=now_utc)
    from staff_bot_v2.alternatives import HIDDEN_ALTERNATIVE
    sent = 0
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT n.id, n.tenant_id, n.vendedor_id, n.type, n.text, n.expires_at, n.expires_local, n.timezone, n.stage, v.whatsapp, c.name, o.destination, o.currency, o.type, o.status, "
                f"o.payment_due_date, o.departure_date, {FOLLOWUP_FROM}, COALESCE(o.sale_price, 0) - COALESCE((SELECT sum(p.amount) FROM active_payments p WHERE p.operation_id = o.id AND p.tenant_id = o.tenant_id), 0), "
                f"dr.status, dr.expires_at, dr.updated_at, dr.payload, cb.nombre, COALESCE({HIDDEN_ALTERNATIVE}, false) "
                "FROM notifications n JOIN vendedores v ON v.id = n.vendedor_id AND v.tenant_id = n.tenant_id "
                "LEFT JOIN vendedores cb ON cb.id = n.created_by AND cb.tenant_id = n.tenant_id "
                "LEFT JOIN operations o ON o.id = n.operation_id LEFT JOIN clients c ON c.id = o.client_id "
                "LEFT JOIN drafts dr ON dr.id = n.draft_id AND dr.tenant_id = n.tenant_id "
                "WHERE n.type = ANY(%s) AND n.status = 'pending' AND n.expires_at <= %s ORDER BY n.expires_at, n.id LIMIT %s FOR UPDATE OF n SKIP LOCKED",
                ([kind for kind in TEMPLATE_OF if kind != "checkin" or checkin_on], now_utc, limit))
            due = cur.fetchall()
        for id_, tenant_id, person, kind, text, expires_at, expires_local, tz_name, stage, number, client, destination, currency, op_type, op_status, due_date, departure, quote_date, balance, draft_status, draft_expires, draft_updated, draft_payload, created_by, newer_option in due:
            if not number:
                log.warning("notice %s cannot be sent: the person has no WhatsApp number", id_)
                continue
            zone = ZoneInfo(tz_name or ZONE)
            now_local = now_utc.astimezone(zone).replace(tzinfo=None)
            if not may_send(now_local, expires_local):
                continue
            if kind == "requested_reminder":
                from staff_bot_v2.nodes.reminder_tools import resend_counts
                with conn.cursor() as cur:
                    again = sum(resend_counts(cur, tenant_id, id_))   # how many times it has already gone out again: the person is told it is a repeat
                template, variables = reminder_message({"id": id_, "text": text, "expires_at": expires_at, "expires_local": expires_local, "client": client, "destination": destination, "created_by": created_by, "notice": again + 1}, now_utc)
            elif kind == "upcoming_trip":
                if not (op_type == "sale" and op_status == "active" and departure is not None and departure >= now_local.date()):   # cancelled, lost, no date or already gone: not notified
                    with conn.cursor() as cur:
                        cur.execute("UPDATE notifications SET status = 'dismissed' WHERE id = %s AND tenant_id = %s", (id_, tenant_id))
                    continue
                template, variables = trip_message({"id": id_, "client": client, "destination": destination, "departure": departure})
            elif kind == "checkin":
                with conn.cursor() as cur:
                    cur.execute("SELECT return_date FROM operations WHERE id = (SELECT operation_id FROM notifications WHERE id = %s AND tenant_id = %s) AND tenant_id = %s", (id_, tenant_id, tenant_id))
                    (back,) = cur.fetchone()
                leg_day = departure if stage == OUTBOUND else back
                if not (op_type == "sale" and op_status == "active" and leg_day is not None and (leg_day - now_local.date()).days == CHECKIN_DAYS):   # cancelled, changed, or LATE (an outage kept it past the day): «mañana» would be wrong, so it is not sent
                    with conn.cursor() as cur:
                        cur.execute("UPDATE notifications SET status = 'dismissed' WHERE id = %s AND tenant_id = %s", (id_, tenant_id))
                    continue
                template, variables = checkin_message({"id": id_, "stage": stage, "client": client, "destination": destination})
            elif kind == "draft_no_response":
                idle = (now_local.date() - draft_updated.astimezone(zone).date()).days if draft_updated else None
                if not (draft_status == "open" and (draft_expires is None or draft_expires > now_utc) and idle == stage):   # confirmed, discarded, expired or touched since: not asked about
                    with conn.cursor() as cur:
                        cur.execute("UPDATE notifications SET status = 'dismissed' WHERE id = %s AND tenant_id = %s", (id_, tenant_id))
                    continue
                from staff_bot_v2.operation_data import OperationData
                template, variables = draft_message({"id": id_, "stage": stage, "data": OperationData.from_dict(draft_payload)})
            elif kind == "quote_followup":
                if not (op_type == "quote" and op_status == "active" and quote_date is not None) or newer_option:   # converted, lost or cancelled since, or a newer option of the same trip was registered: not notified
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
            plain = free_text_message(template, variables, id_) if window_is_open(conn, tenant_id, person, now_utc) else None   # inside the window: the same text as a normal message (free for Meta)
            outbound.enqueue_message(conn, tenant_id, person, number, "buttons" if plain else "template", plain or {"template": template}, template=template, variables=variables,
                                     idempotency_key=f"notice:{id_}:{expires_local.isoformat(timespec='minutes')}", commit=False)
            with conn.cursor() as cur:
                cur.execute("UPDATE notifications SET status = 'sent', sent_at = %s, attempts = attempts + 1 WHERE id = %s AND tenant_id = %s", (now_utc, id_, tenant_id))
            sent += 1
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return sent


__all__ = ["FREE_TEXT_IN_WINDOW", "WINDOW_MARGIN", "free_text_message", "window_is_open", "ASK_STAGE", "ASK_TEMPLATE", "TEMPLATE_OF", "draft_message", "followup_message", "generate_checkin_notices", "checkin_message", "generate_draft_notices", "generate_followups", "generate_payment_notices", "generate_trip_notices", "may_send", "payment_message", "reminder_message", "stage_of", "tick", "trip_message"]
