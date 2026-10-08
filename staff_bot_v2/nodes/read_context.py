# -*- coding: utf-8 -*-
"""`read_context`, the first step of `understand` (document 13): gathers what the
router has to see besides the message. Retrieval only: no model, and it writes
nothing.

What it reads, always within the salesperson's own franchise:
- The pending question: the most recent OPEN question that hasn't expired. A question
  that was put on hold (`waiting`) never captures a reply: the person has to bring it
  back ("sigue lo de Javier"). Its text is rendered again from what was saved
  (kind, subject, options) with the same builder that asked it, so the router sees
  exactly what the person saw. How many questions are open is kept too: with several,
  the reply is read against the last and, if it could be another's, the router says "unsure".
- The bot's last message, only if it is recent (`LAST_BOT_MAX_AGE_MINUTES`, a proposal:
  the "immediate context" of document 04 lasts minutes). It comes from the outbox itself
  (document 17). If that message IS the pending question (its buttons carry the
  question's id) it is not shown a second time.
- The open drafts, up to 5, as one-line summaries.

`[NEEDS CLARIFICATION]` the draft summary. A draft keeps what was understood in `payload`,
whose shape the register subgraph hasn't defined yet, so the default summary only uses the
draft's goal and, if they are there, a client name and a destination. It is a replaceable
function (`summarize_draft`) and must be revisited when that subgraph exists.

The latest operations (document 20, sheet 1: "the last 5 operations (client, destination)") are shown since 2026-10-04, with what was PAID, plus the ones the message NAMES (any age): the
router mistook «lo de Javier fue en pesos, 280,000» for a change of the sale because it did not see that the sale was already paid. They travel in the user prompt, with their sentence, and only
when there are operations (document 13, «The router sees the operations»).

Nothing in this file imports `langgraph` or `langchain`.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime

from staff_bot_v2 import permissions
from staff_bot_v2.confirm import open_proposal
from staff_bot_v2.nodes.ask_for_data import CAPTURE_WINDOW_HOURS, ONE_SHOT_CAPTURE_MINUTES, SHORT_CAPTURE_HOURS, Option, QuestionKind, build_question
from staff_bot_v2.nodes.classify_request import MAX_DRAFTS_SHOWN, MAX_RECENT_OPERATIONS, RouterContext
from staff_bot_v2.nodes.find_operation import named_operations

LAST_BOT_MAX_AGE_MINUTES = 30  # a proposal
MAX_LAST_BOT_CHARS = 500
MAX_PREVIOUS_USER = 2   # how many of the person's earlier messages the router sees. Measured (document 06): 1 missed the case where an "ok" came in between, 2 passed all 8; more is not tried: the studies say more context can hurt
MAX_PREVIOUS_USER_CHARS = 300
MAX_EARLIER_BOT_LINES = 3  # with the last one: the "last four lines" of document 20, sheet 1
MAX_EARLIER_BOT_CHARS = 300

GOAL_LABEL = {"quote": "Cotización", "sale": "Venta", "conversion": "Conversión a venta"}


@dataclass(frozen=True)
class PendingQuestionInfo:
    id: int
    kind: QuestionKind
    subject: dict
    options: tuple[Option, ...]
    attempts: int
    draft_id: int | None
    operation_id: int | None
    text: str  # what the person was shown, rendered again
    created_at: datetime | None = None


@dataclass(frozen=True)
class DraftRef:
    """An open draft, as data: what `shortcuts` needs to tell which one "sigue lo de Julián" means."""
    id: int
    goal: str
    client: str | None
    destination: str | None


@dataclass(frozen=True)
class UnderstandContext:
    router: RouterContext
    pending: PendingQuestionInfo | None
    open_questions: int
    open_proposal: int | None = None   # the id of the person's pending proposal: a typed "sí" may be their answer to it
    drafts: tuple[DraftRef, ...] = ()  # the open drafts (up to MAX_DRAFTS_SHOWN, most recently touched first)

# The kinds of question that belong to a registration: the ones with a way back (resuming the draft), so the ones whose capture of typed replies is bounded.
CAPTURE_BOUNDED_KINDS = (QuestionKind.COMPLETE_DRAFT.value, QuestionKind.WHICH_CURRENCY.value, QuestionKind.FIX_WHAT.value, QuestionKind.WHICH_DRAFT.value,
                         QuestionKind.DISCARD_DRAFT.value, QuestionKind.WAS_SETTLED.value)
# The questions that clarify ONE action (a change, a payment, the reason of a cancellation): bounded to `ONE_SHOT_CAPTURE_MINUTES` (see there).
ONE_SHOT_CAPTURE_KINDS = (QuestionKind.PAYMENT_DATA.value, QuestionKind.CHANGE_DATA.value, QuestionKind.CLOSURE_REASON.value, QuestionKind.AMOUNT_SCOPE.value, QuestionKind.WHICH_PAYMENT.value,
                          QuestionKind.WHICH_FOR_TOTAL.value, QuestionKind.WHICH_SCOPE.value)
# The questions of reminders and suppliers: bounded to `SHORT_CAPTURE_HOURS` (see there).
SHORT_CAPTURE_KINDS = (QuestionKind.REMINDER_DATA.value, QuestionKind.WHICH_WHEN.value, QuestionKind.WHICH_REMINDER.value, QuestionKind.POSTPONE_WHEN.value, QuestionKind.REMINDER_FIELD.value,
                       QuestionKind.SUPPLIER_DATA.value, QuestionKind.SUPPLIER_CHOICE.value, QuestionKind.WHICH_SUPPLIER.value, QuestionKind.WHICH_CONTACT.value)


def default_draft_summary(goal: str, payload: dict) -> str:
    """One line for the router. Uses only what is certain: the goal, and a client and a
    destination if the payload has them under these names."""
    label = GOAL_LABEL.get(goal, "Borrador")
    who = payload.get("primary_passenger") or payload.get("client_name") or payload.get("client")
    where = payload.get("destination")
    details = ", ".join(str(x) for x in (who, where) if x)
    return f"{label} en curso" + (f": {details}" if details else "")


def pending_questions(conn, tenant_id: int, salesperson_id: int) -> list[PendingQuestionInfo]:
    """Every OPEN, unexpired question of the person, newest first (one on hold never appears). Newest by `id`, the insertion order:
    `created_at` is the START of the transaction, which a long one can put out of order."""
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT id, draft_id, operation_id, data, options, attempts, created_at FROM pending_questions
            WHERE tenant_id = %s AND vendedor_id = %s AND status = 'open'
              AND (expires_at IS NULL OR expires_at > now())
              AND (created_at > now() - make_interval(hours => %s) OR NOT (data ->> 'kind' = ANY(%s)))
              AND (created_at > now() - make_interval(hours => %s) OR NOT (data ->> 'kind' = ANY(%s)))
              AND (created_at > now() - make_interval(mins => %s) OR NOT (data ->> 'kind' = ANY(%s)))
            ORDER BY id DESC
            """,
            (tenant_id, salesperson_id, CAPTURE_WINDOW_HOURS, list(CAPTURE_BOUNDED_KINDS), SHORT_CAPTURE_HOURS, list(SHORT_CAPTURE_KINDS), ONE_SHOT_CAPTURE_MINUTES, list(ONE_SHOT_CAPTURE_KINDS)),
        )
        rows = cur.fetchall()
    found = []
    for question_id, draft_id, operation_id, data, options, attempts, created_at in rows:
        kind = QuestionKind(data["kind"])
        opts = tuple(Option(**o) for o in (options or []))
        text = build_question(kind, data.get("subject", {}), list(opts), question_id=question_id, attempt=0)[0].body
        found.append(PendingQuestionInfo(question_id, kind, data.get("subject", {}), opts, attempts,
                                         draft_id, operation_id, text, created_at))
    return found


def _recent_bot_lines(conn, tenant_id: int, salesperson_id: int, pending: PendingQuestionInfo | None) -> tuple[str | None, tuple[str, ...]]:
    """(the bot's last message, the ones before it up to `MAX_EARLIER_BOT_LINES`), newest first, all within `LAST_BOT_MAX_AGE_MINUTES`. Read from the outbox itself (document 20,
    section 1: the last lines are not stored in the state)."""
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT type, body FROM outbox
            WHERE tenant_id = %s AND vendedor_id = %s AND created_at > now() - make_interval(mins => %s)
            ORDER BY id DESC LIMIT 12
            """,
            (tenant_id, salesperson_id, LAST_BOT_MAX_AGE_MINUTES),
        )
        rows = cur.fetchall()
    lines = [(body, " ".join(body["body"].split())) for message_type, body in rows
             if message_type in ("text", "buttons", "list") and (body or {}).get("body")]  # an attachment says nothing the router can use
    if not lines:
        return None, ()
    newest_body, newest = lines[0]
    earlier = tuple(text[:MAX_EARLIER_BOT_CHARS] for _, text in lines[1:1 + MAX_EARLIER_BOT_LINES])
    if pending is not None and f":{pending.id}:" in json.dumps(newest_body):
        return None, ()  # the last thing said IS the pending question: don't show it twice
    return newest[:MAX_LAST_BOT_CHARS], earlier


def _previous_user_messages(conn, tenant_id: int, salesperson_id: int, *, limit: int = MAX_PREVIOUS_USER) -> tuple[str, ...]:
    """What the person said BEFORE the message being read, newest first, from the inbox: only messages whose turn ended (`processed_at`; the current burst is not processed yet), with
    text (a button tap has none), within the same window as the bot's last line. The message is shown as data (`json.dumps` in the prompt), cut to a fixed size."""
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT text FROM inbox
            WHERE tenant_id = %s AND vendedor_id = %s AND processed_at IS NOT NULL AND failed_at IS NULL AND COALESCE(text, '') <> ''
              AND created_at > now() - make_interval(mins => %s)
            ORDER BY id DESC LIMIT %s
            """,
            (tenant_id, salesperson_id, LAST_BOT_MAX_AGE_MINUTES, limit))
        rows = cur.fetchall()
    conn.commit()
    return tuple(" ".join(text.split())[:MAX_PREVIOUS_USER_CHARS] for (text,) in rows)


def _last_bot_text(conn, tenant_id: int, salesperson_id: int, pending: PendingQuestionInfo | None) -> str | None:
    return _recent_bot_lines(conn, tenant_id, salesperson_id, pending)[0]


def _open_drafts(conn, tenant_id: int, salesperson_id: int, summarize) -> tuple[str, ...]:
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT goal, payload FROM drafts
            WHERE tenant_id = %s AND vendedor_id = %s AND status = 'open'
              AND (expires_at IS NULL OR expires_at > now())
            ORDER BY updated_at DESC, id DESC LIMIT %s
            """,
            (tenant_id, salesperson_id, MAX_DRAFTS_SHOWN),
        )
        return tuple(summarize(goal, payload or {}) for goal, payload in cur.fetchall())


def _money(amount, currency: str) -> str:
    text = f"{amount:,.2f}"
    return f"{text[:-3] if text.endswith('.00') else text} {currency}"


def _recent_operations(conn, tenant_id: int, message_text: str = "", only_person: int | None = None) -> tuple[str, ...]:
    """The franchise's latest active sales and quotes, one line each: «Javier Duarte Carmona, Japón: venta 15,988 USD, pagado 15,988 USD». What was PAID is what tells «lo de Javier fue en pesos»
    (a payment) from «cámbiale la moneda» (a change of the sale). Read-only; scoped to the franchise like every other search, and to `only_person` when the person may not see the franchise's (document 44:
    what the router is shown is what the person may see)."""
    named = named_operations(conn, tenant_id, message_text, only_person=only_person)
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT o.id, c.name, o.destination, o.type, COALESCE(o.sale_price, o.quoted_price), o.currency,
                   COALESCE((SELECT sum(p.amount) FROM active_payments p WHERE p.operation_id = o.id AND p.tenant_id = o.tenant_id), 0)
            FROM operations o JOIN clients c ON c.id = o.client_id AND c.tenant_id = o.tenant_id
            WHERE o.tenant_id = %s AND o.status = 'active' AND (%s::int IS NULL OR o.vendedor_id = %s) AND (o.id = ANY(%s) OR o.id IN (
                SELECT x.id FROM operations x WHERE x.tenant_id = %s AND x.status = 'active' AND (%s::int IS NULL OR x.vendedor_id = %s) ORDER BY x.updated_at DESC, x.id DESC LIMIT %s))
            """, (tenant_id, only_person, only_person, named, tenant_id, only_person, only_person, MAX_RECENT_OPERATIONS))
        rows = {row[0]: row[1:] for row in cur.fetchall()}
    conn.commit()
    lines = []
    for op_id in [*named, *sorted((i for i in rows if i not in named), reverse=True)]:   # the ones the message names first, then the latest (the newest id stands for the newest)
        name, destination, kind, price, currency, paid = rows[op_id]
        what = f"venta {_money(price, currency)}, pagado {_money(paid, currency)}" if kind == "sale" else f"cotización {_money(price, currency)}" if price is not None else "cotización"
        lines.append(f"{name}, {destination}: {what}")
    return tuple(lines)


def open_draft_refs(conn, tenant_id: int, salesperson_id: int) -> tuple[DraftRef, ...]:
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT id, goal, payload FROM drafts
            WHERE tenant_id = %s AND vendedor_id = %s AND status = 'open'
              AND (expires_at IS NULL OR expires_at > now())
            ORDER BY updated_at DESC, id DESC LIMIT %s
            """,
            (tenant_id, salesperson_id, MAX_DRAFTS_SHOWN))
        rows = cur.fetchall()
    conn.commit()
    return tuple(DraftRef(draft_id, goal, (payload or {}).get("primary_passenger"), (payload or {}).get("destination")) for draft_id, goal, payload in rows)


def read_context(
    conn, tenant_id: int, salesperson_id: int, *, channel_source: str = "text",
    file_names: tuple[str, ...] = (), summarize_draft=default_draft_summary, message_text: str = "",
) -> UnderstandContext:
    questions = pending_questions(conn, tenant_id, salesperson_id)
    pending = questions[0] if questions else None
    last_bot, earlier_bot = _recent_bot_lines(conn, tenant_id, salesperson_id, pending)
    with conn.cursor() as cur:
        only_person = permissions.visible_scope(cur, tenant_id, salesperson_id)
    router_context = RouterContext(
        pending_question=pending.text if pending else None,
        last_bot=last_bot,
        earlier_bot=earlier_bot,
        previous_user=_previous_user_messages(conn, tenant_id, salesperson_id) if last_bot or pending else (),   # only inside a conversation: with nothing recent said, nothing is "previous"
        open_drafts=_open_drafts(conn, tenant_id, salesperson_id, summarize_draft),
        recent_operations=_recent_operations(conn, tenant_id, message_text, only_person),
        channel_source=channel_source,
        file_names=tuple(file_names),
    )
    proposal = open_proposal(conn, tenant_id, salesperson_id)
    if proposal and pending and pending.created_at and proposal.created_at and pending.created_at > proposal.created_at:
        proposal = None  # a question was asked AFTER the summary: that is the last thing the person saw, so a typed "1" answers it
    return UnderstandContext(router_context, pending, len(questions), proposal.id if proposal else None,
                             open_draft_refs(conn, tenant_id, salesperson_id))
