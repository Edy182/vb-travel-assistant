# -*- coding: utf-8 -*-
"""Confirm before writing (document 14, rules TRA-04 and TRA-05): the piece that shows what was understood and writes it only
when the salesperson says yes. No model; the summary is made by code (`summaries.py`).

    create_proposal -> (the person sees it: Confirmar / Corregir / Descartar) -> confirm | discard | a correction

A PROPOSAL lives in the `proposals` table, not in the graph (a paused graph is abandoned when a new message arrives; the row is
not: same reason as the questions, document 33). What it holds is exactly what would be written.

- **Executed once.** `confirm` locks the proposal's row (`FOR UPDATE`), and inside that lock runs the writer, and marks the proposal
  executed, in ONE transaction. A second tap, or a retry after a crash, finds it executed and gets the FIRST result back; two taps at
  the same instant serialise on the lock (tested with threads). A crash before the commit leaves nothing written and the proposal
  still pending: it can simply be confirmed again.
- **Fails toward the safe side.** An expired, discarded or superseded proposal is never executed. Expiry is decided by the SERVER's
  clock (a WhatsApp button stays tappable forever): 24 hours, `PROPOSAL_LIFETIME_HOURS` (our own judgement, document 14 decision 4).
- **One open proposal per person.** A new one discards the older pending ones, so an old button can't execute stale data. Asking for the
  same thing again returns the same proposal (a node that re-runs doesn't pile them up).
- **Only a button or a clear yes confirms** (`read_reply`): a short list, whole message only; "ok" and "no" are NOT in it (they are ambiguous:
  "no, está mal" wants a correction, not a discard) and go on as ordinary messages. The typed digits 1, 2 and 3 are the buttons' text
  version (`outbound.text_for_channel` numbers them).
- The writer and the re-check are given by the caller (`execute`, and it raises `ConflictError` when the world changed, e.g. the
  supplier was deleted meanwhile): this piece knows nothing about quotes; `registration.py` is the one that does.

Nothing here imports `langgraph` or `langchain`.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Callable

from psycopg.types.json import Jsonb

from staff_bot_v2.contracts import ButtonsMessage, MessageButton
from staff_bot_v2.nodes.ask_for_data import normalize

PROPOSAL_LIFETIME_HOURS = 24


class ConflictError(Exception):
    """Raised by a writer when what the proposal says can no longer be written as it is. The message is the reason (for the logs); `say`, if given, is what the person is told."""

    def __init__(self, message: str, say: str | None = None):
        super().__init__(message)
        self.say = say


class Reply(StrEnum):
    YES = "yes"
    FIX = "fix"
    DISCARD = "discard"
    OTHER = "other"


_YES = frozenset({"si", "dale", "confirmo", "confirmar", "correcto", "registrala", "registralo", "si registrala", "si registralo",
                  "si confirmo", "si dale", "adelante", "va", "si esta bien", "esta bien", "asi es", "de acuerdo", "1"})
_FIX = frozenset({"corregir", "corregirla", "corregirlo", "quiero corregir", "2"})
_DISCARD = frozenset({"descartar", "descartala", "descartalo", "cancelar", "ya no", "no la registres", "no lo registres", "3"})


def read_reply(text: str) -> Reply:
    """What a typed message means to an open proposal. Anything not whole-message in these short lists is OTHER."""
    typed = normalize(text)
    if typed in _YES:
        return Reply.YES
    if typed in _FIX:
        return Reply.FIX
    if typed in _DISCARD:
        return Reply.DISCARD
    return Reply.OTHER


class Outcome(StrEnum):
    EXECUTED = "executed"
    ALREADY_EXECUTED = "already_executed"
    EXPIRED = "expired"
    DISCARDED = "discarded"
    NOT_FOUND = "not_found"
    CONFLICT = "conflict"


@dataclass(frozen=True)
class Proposal:
    id: int
    action: str
    data: dict
    status: str
    result: dict | None = None
    draft_id: int | None = None   # the draft it came from: confirming closes it, correcting reopens it
    created_at: datetime | None = None   # when it was shown: a typed "1" answers the NEWEST thing the bot said, proposal or question
    before: dict | None = None           # what the action will change, as it is now (a conversion: the quote's values)
    version_read: int | None = None      # the version of the record the summary was built on: refused at the write if it moved (document 14, decision 5)


@dataclass(frozen=True)
class ConfirmResult:
    outcome: Outcome
    result: dict | None = None
    reason: str | None = None
    say: str | None = None   # for a CONFLICT: the reason in the person's words, when the writer gave one


def _fingerprint(person: int, action: str, data: dict, version_read: int | None, draft_id: int | None) -> str:
    canonical = json.dumps({"p": person, "a": action, "d": data, "v": version_read, "dr": draft_id}, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(canonical.encode()).hexdigest()


def create_proposal(conn, tenant_id: int, salesperson_id: int, action: str, data: dict, *, version_read: int | None = None,
                    before: dict | None = None, draft_id: int | None = None) -> Proposal:
    fingerprint = _fingerprint(salesperson_id, action, data, version_read, draft_id)
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id, action, data, status, result, draft_id, created_at, before, version_read FROM proposals WHERE tenant_id = %s AND vendedor_id = %s "
                "AND fingerprint = %s AND status = 'pending' AND expires_at > now()",
                (tenant_id, salesperson_id, fingerprint))
            same = cur.fetchone()
            if same:
                conn.commit()
                return Proposal(*same)
            cur.execute("UPDATE proposals SET status = 'discarded' WHERE tenant_id = %s AND vendedor_id = %s AND status = 'pending'",
                        (tenant_id, salesperson_id))
            cur.execute(
                "INSERT INTO proposals (tenant_id, vendedor_id, action, data, before, version_read, fingerprint, draft_id, expires_at) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, now() + make_interval(hours => %s)) RETURNING id",
                (tenant_id, salesperson_id, action, Jsonb(data), Jsonb(before) if before is not None else None, version_read,
                 fingerprint, draft_id, PROPOSAL_LIFETIME_HOURS))
            (proposal_id,) = cur.fetchone()
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return Proposal(proposal_id, action, data, "pending", None, draft_id, None, before, version_read)


def open_proposal(conn, tenant_id: int, salesperson_id: int) -> Proposal | None:
    """The person's pending, unexpired proposal, if any (what `understand` reads to know a reply may be a yes)."""
    with conn.cursor() as cur:
        cur.execute(
            "SELECT id, action, data, status, result, draft_id, created_at, before, version_read FROM proposals WHERE tenant_id = %s AND vendedor_id = %s "
            "AND status = 'pending' AND expires_at > now() ORDER BY id DESC LIMIT 1", (tenant_id, salesperson_id))
        row = cur.fetchone()
    conn.commit()
    return Proposal(*row) if row else None


def proposal_messages(proposal_id: int, summary: str) -> list[ButtonsMessage]:
    """The summary with its three buttons. The ids carry the proposal and the decision (`c:<id>:ok|fix|no`), which is what
    `shortcuts` routes without a model."""
    return [ButtonsMessage(body=summary, buttons=[
        MessageButton(id=f"c:{proposal_id}:ok", label="Confirmar"),
        MessageButton(id=f"c:{proposal_id}:fix", label="Corregir"),
        MessageButton(id=f"c:{proposal_id}:no", label="Descartar")])]


def _load(cur, tenant_id: int, salesperson_id: int, proposal_id: int):
    cur.execute(
        "SELECT id, action, data, status, result, expires_at <= now(), draft_id, created_at, before, version_read FROM proposals "
        "WHERE id = %s AND tenant_id = %s AND vendedor_id = %s FOR UPDATE", (proposal_id, tenant_id, salesperson_id))
    return cur.fetchone()


def confirm(conn, tenant_id: int, salesperson_id: int, proposal_id: int,
            execute: Callable[[object, Proposal], dict]) -> ConfirmResult:
    """Executes the proposal ONCE. `execute(conn, proposal)` must write with the connection it is given WITHOUT committing and
    return a JSON-safe result; it may raise `ConflictError`. Tenant AND salesperson scoped: another person's proposal is NOT_FOUND."""
    try:
        with conn.cursor() as cur:
            row = _load(cur, tenant_id, salesperson_id, proposal_id)
            if row is None:
                conn.rollback()
                return ConfirmResult(Outcome.NOT_FOUND)
            pid, action, data, status, result, expired, draft_id, created_at, before, version_read = row
            if status == "executed":
                conn.rollback()
                return ConfirmResult(Outcome.ALREADY_EXECUTED, result)
            if status == "discarded":
                conn.rollback()
                return ConfirmResult(Outcome.DISCARDED, reason=(result or {}).get("conflict"))
            if status == "expired" or expired:
                cur.execute("UPDATE proposals SET status = 'expired' WHERE id = %s AND tenant_id = %s", (pid, tenant_id))
                conn.commit()
                return ConfirmResult(Outcome.EXPIRED)
            try:
                written = execute(conn, Proposal(pid, action, data, status, None, draft_id, created_at, before, version_read))
            except ConflictError as conflict:
                conn.rollback()
                with conn.cursor() as fresh:
                    fresh.execute("UPDATE proposals SET status = 'discarded', result = %s WHERE id = %s AND tenant_id = %s",
                                  (Jsonb({"conflict": str(conflict)}), pid, tenant_id))
                conn.commit()
                return ConfirmResult(Outcome.CONFLICT, reason=str(conflict), say=conflict.say)
            cur.execute("UPDATE proposals SET status = 'executed', result = %s, executed_at = now() WHERE id = %s AND tenant_id = %s",
                        (Jsonb(written), pid, tenant_id))
        conn.commit()
        return ConfirmResult(Outcome.EXECUTED, written)
    except Exception:
        conn.rollback()
        raise


def discard(conn, tenant_id: int, salesperson_id: int, proposal_id: int) -> ConfirmResult:
    """"Descartar": nothing is written. An already executed proposal can't be discarded (that would be cancelling, another request)."""
    try:
        with conn.cursor() as cur:
            row = _load(cur, tenant_id, salesperson_id, proposal_id)
            if row is None:
                conn.rollback()
                return ConfirmResult(Outcome.NOT_FOUND)
            pid, _, _, status, result, expired, *_ = row
            if status == "executed":
                conn.rollback()
                return ConfirmResult(Outcome.ALREADY_EXECUTED, result)
            if status == "pending" and not expired:
                cur.execute("UPDATE proposals SET status = 'discarded' WHERE id = %s AND tenant_id = %s", (pid, tenant_id))
                conn.commit()
                return ConfirmResult(Outcome.DISCARDED)
            if status == "pending":  # expired: say so instead of pretending it was live
                cur.execute("UPDATE proposals SET status = 'expired' WHERE id = %s AND tenant_id = %s", (pid, tenant_id))
                conn.commit()
                return ConfirmResult(Outcome.EXPIRED)
            conn.rollback()
            return ConfirmResult(Outcome.EXPIRED if status == "expired" else Outcome.DISCARDED)
    except Exception:
        conn.rollback()
        raise
