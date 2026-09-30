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

DEVIATION from document 20, sheet 1, which also shows "the last 5 operations (client,
destination)": not shown yet. The evaluation of the router (document 13) never had them, so
adding them now would be an untested change to a prompt that was measured. Add them
together with a new measurement.

Nothing in this file imports `langgraph` or `langchain`.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime

from staff_bot_v2.confirm import open_proposal
from staff_bot_v2.nodes.ask_for_data import CAPTURE_WINDOW_HOURS, Option, QuestionKind, build_question
from staff_bot_v2.nodes.classify_request import MAX_DRAFTS_SHOWN, RouterContext

LAST_BOT_MAX_AGE_MINUTES = 30  # a proposal
MAX_LAST_BOT_CHARS = 500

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
CAPTURE_BOUNDED_KINDS = (QuestionKind.COMPLETE_DRAFT.value, QuestionKind.WHICH_CURRENCY.value, QuestionKind.FIX_WHAT.value, QuestionKind.WHICH_DRAFT.value)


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
            ORDER BY id DESC
            """,
            (tenant_id, salesperson_id, CAPTURE_WINDOW_HOURS, list(CAPTURE_BOUNDED_KINDS)),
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


def _last_bot_text(conn, tenant_id: int, salesperson_id: int, pending: PendingQuestionInfo | None) -> str | None:
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT type, body FROM outbox
            WHERE tenant_id = %s AND vendedor_id = %s AND created_at > now() - make_interval(mins => %s)
            ORDER BY id DESC LIMIT 5
            """,
            (tenant_id, salesperson_id, LAST_BOT_MAX_AGE_MINUTES),
        )
        rows = cur.fetchall()
    for message_type, body in rows:
        if message_type not in ("text", "buttons", "list") or not (body or {}).get("body"):
            continue  # an attachment says nothing the router can use
        if pending is not None and f":{pending.id}:" in json.dumps(body):
            return None  # the last thing said IS the pending question: don't show it twice
        return " ".join(body["body"].split())[:MAX_LAST_BOT_CHARS]
    return None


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
    file_names: tuple[str, ...] = (), summarize_draft=default_draft_summary,
) -> UnderstandContext:
    questions = pending_questions(conn, tenant_id, salesperson_id)
    pending = questions[0] if questions else None
    router_context = RouterContext(
        pending_question=pending.text if pending else None,
        last_bot=_last_bot_text(conn, tenant_id, salesperson_id, pending),
        open_drafts=_open_drafts(conn, tenant_id, salesperson_id, summarize_draft),
        channel_source=channel_source,
        file_names=tuple(file_names),
    )
    proposal = open_proposal(conn, tenant_id, salesperson_id)
    if proposal and pending and pending.created_at and proposal.created_at and pending.created_at > proposal.created_at:
        proposal = None  # a question was asked AFTER the summary: that is the last thing the person saw, so a typed "1" answers it
    return UnderstandContext(router_context, pending, len(questions), proposal.id if proposal else None,
                             open_draft_refs(conn, tenant_id, salesperson_id))
