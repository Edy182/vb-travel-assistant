# -*- coding: utf-8 -*-
"""Drafts: what the bot is building while it still lacks something (rules REG-03 and REG-04; documents 05, 06 and 19).

A DRAFT is not a half-written operation: a real operation never has missing data (the table's constraints require it). It lives in `drafts`, in the database, not in the graph
state: a paused graph is abandoned when a new message arrives, and the person may take days to answer (document 05, section 15). It holds the typed data (`OperationData`, as JSON),
the fields the reader was unsure of (`doubts`), and where it came from (`material`).

- One person may have several open drafts (REG-04); each one is found by its id, which the pending question carries.
- A draft lives `DRAFT_LIFETIME_DAYS` days (7, the same as a pending question) since its last change; every change renews it (sliding expiry, as Shopify's 1 year of
  inactivity for draft orders; carts elsewhere expire in absolute terms, 7 days by default).
- All reads and writes are scoped to the franchise AND the salesperson: another person's draft is simply not found.
- **The source files of a registration (document 34 D10)** are kept as PENDING documents while the draft is open, their ids in `material["files"]` (document 19: `material` holds "files, original text, source"). They become the
  new operation's documents in the SAME transaction that writes it (`attach_files`, the pattern payments use for a proof, PAG-04); a discarded or expired draft deletes them (`release_files`). An exported chat is never kept.
- **The original text (`material`) lives only as long as the draft is open.** It can be a whole pasted chat, someone else's conversation, and nothing reads it after the draft is written, so closing the draft
  (confirmed, discarded or expired) empties it, and the daily job (`maintenance.expire_drafts`) closes the drafts whose life ran out. Data minimization (document 34, D10): keep what the registration needed, no longer.
- `merge_reading` adds what a new reading found to the data the draft already has. By default it only FILLS EMPTY fields: an answer to "¿cuál es el precio?" must never
  overwrite the client's name it read a moment ago. A CORRECTION ("Corregir") may overwrite: it says so.
"""
from __future__ import annotations

from dataclasses import dataclass, fields, replace

from psycopg.types.json import Jsonb

import logging

import psycopg

from staff_bot_v2.nodes.ask_for_data import QUESTION_LIFETIME_DAYS
from staff_bot_v2.operation_data import Kind, OperationData

# The SAME as a pending question's (7 days, rule PED-07; also the default cart retention of e-commerce platforms such as Optimizely). It must never be shorter: a question
# about a draft that is answered on day 5 would find the draft already expired (found by reviewing the numbers against documentation, 2026-09-29).
DRAFT_LIFETIME_DAYS = QUESTION_LIFETIME_DAYS
log = logging.getLogger(__name__)
_EMPTY = (None, ())
_NOT_MERGED = {"kind", "operation_date_precision"}   # the precision travels WITH its date (below), never alone


@dataclass(frozen=True)
class Draft:
    id: int
    goal: str
    data: OperationData
    doubts: dict


def merge_reading(current: OperationData, found: OperationData, *, overwrite: bool = False) -> OperationData:
    """`current` plus what `found` has. Without `overwrite` only the fields that are still empty in `current` are taken."""
    changes = {}
    for f in fields(OperationData):
        if f.name in _NOT_MERGED:
            continue
        new, old = getattr(found, f.name), getattr(current, f.name)
        if new in _EMPTY:
            continue
        if old in _EMPTY or overwrite:
            changes[f.name] = new
    if "operation_date" in changes or (found.operation_date_precision == "unknown" and current.operation_date is None):
        changes["operation_date_precision"] = found.operation_date_precision   # a new date brings its own precision (a day resets it); «no me acuerdo» only counts while there is no date
    return replace(current, **changes)


def _row_to_draft(row) -> Draft:
    draft_id, goal, payload, doubts = row
    return Draft(draft_id, goal, OperationData.from_dict(payload), doubts or {})


def create_draft(conn, tenant_id: int, salesperson_id: int, data: OperationData, *, doubts: dict | None = None, material: str = "",
                 model: str = "", turn_key: str | None = None, operation_id: int | None = None) -> Draft:
    """`turn_key` (the turn's first message sid) makes this idempotent BY CONSTRUCTION: the database allows one draft per turn, so a turn that runs again
    gets the draft the first run made (constitution 4; LangGraph's durable execution re-runs a node, so its effects must tolerate it)."""
    goal = "conversion" if operation_id is not None else "sale" if data.kind == Kind.SALE else "quote"  # a conversion is tied to the quote it converts
    with conn.cursor() as cur:
        cur.execute(
            "INSERT INTO drafts (tenant_id, vendedor_id, goal, payload, doubts, material, model, expires_at, source_turn, operation_id) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, now() + make_interval(days => %s), %s, %s) "
            "ON CONFLICT (tenant_id, vendedor_id, source_turn) WHERE source_turn IS NOT NULL DO NOTHING RETURNING id",
            (tenant_id, salesperson_id, goal, Jsonb(data.to_dict()), Jsonb(doubts or {}), Jsonb({"text": material[-20000:]}), model, DRAFT_LIFETIME_DAYS, turn_key,
             operation_id))
        row = cur.fetchone()
    conn.commit()
    if row is None:  # the same turn already made it
        again = find_by_turn(conn, tenant_id, salesperson_id, turn_key)
        return again[0]
    return Draft(row[0], goal, data, doubts or {})


def find_open_conversion(conn, tenant_id: int, salesperson_id: int, operation_id: int) -> Draft | None:
    """The person's open, unexpired conversion draft of that quote, if any: "Julián aceptó" said twice is one conversion, not two."""
    with conn.cursor() as cur:
        cur.execute(
            "SELECT id, goal, payload, doubts FROM drafts WHERE tenant_id = %s AND vendedor_id = %s AND operation_id = %s AND goal = 'conversion' "
            "AND status = 'open' AND (expires_at IS NULL OR expires_at > now()) ORDER BY id DESC LIMIT 1", (tenant_id, salesperson_id, operation_id))
        row = cur.fetchone()
    conn.commit()
    return _row_to_draft(row) if row else None


def draft_operation_id(conn, tenant_id: int, salesperson_id: int, draft_id: int) -> int | None:
    """The quote a draft converts (None for an ordinary registration)."""
    with conn.cursor() as cur:
        cur.execute("SELECT operation_id FROM drafts WHERE id = %s AND tenant_id = %s AND vendedor_id = %s AND goal = 'conversion'", (draft_id, tenant_id, salesperson_id))
        row = cur.fetchone()
    conn.commit()
    return row[0] if row else None


def find_by_turn(conn, tenant_id: int, salesperson_id: int, turn_key: str | None) -> tuple[Draft, str] | None:
    """The draft this turn already created, with its status (any), or None. A turn with no key never finds one."""
    if not turn_key:
        return None
    with conn.cursor() as cur:
        cur.execute("SELECT id, goal, payload, doubts, status FROM drafts WHERE tenant_id = %s AND vendedor_id = %s AND source_turn = %s",
                    (tenant_id, salesperson_id, turn_key))
        row = cur.fetchone()
    conn.commit()
    return None if row is None else (_row_to_draft(row[:4]), row[4])


def load_draft(conn, tenant_id: int, salesperson_id: int, draft_id: int) -> Draft | None:
    """An OPEN, unexpired draft of this person, or None (closed, expired, someone else's, another franchise's)."""
    with conn.cursor() as cur:
        cur.execute(
            "SELECT id, goal, payload, doubts FROM drafts WHERE id = %s AND tenant_id = %s AND vendedor_id = %s "
            "AND status = 'open' AND (expires_at IS NULL OR expires_at > now())", (draft_id, tenant_id, salesperson_id))
        row = cur.fetchone()
    conn.commit()
    return _row_to_draft(row) if row else None


def update_draft(conn, tenant_id: int, salesperson_id: int, draft_id: int, data: OperationData, doubts: dict) -> bool:
    """Saves the new data and renews the draft. False if it isn't an open draft of this person (nothing is changed)."""
    with conn.cursor() as cur:
        cur.execute(
            "UPDATE drafts SET payload = %s, doubts = %s, updated_at = now(), expires_at = now() + make_interval(days => %s) "
            "WHERE id = %s AND tenant_id = %s AND vendedor_id = %s AND status = 'open' AND (expires_at IS NULL OR expires_at > now())",
            (Jsonb(data.to_dict()), Jsonb(doubts), DRAFT_LIFETIME_DAYS, draft_id, tenant_id, salesperson_id))
        done = cur.rowcount == 1
    conn.commit()
    return done


def keep_files(conn, tenant_id: int, salesperson_id: int, draft_id: int, document_ids: list[int]) -> bool:
    """Records the pending documents that hold the draft's source files (document 34 D10). False if it is not an open draft of this person."""
    with conn.cursor() as cur:
        cur.execute("UPDATE drafts SET material = jsonb_set(COALESCE(material, '{}'::jsonb), '{files}', %s) WHERE id = %s AND tenant_id = %s AND vendedor_id = %s AND status = 'open'",
                    (Jsonb([int(i) for i in document_ids]), draft_id, tenant_id, salesperson_id))
        done = cur.rowcount == 1
    conn.commit()
    return done


def _file_ids(material) -> list[int]:
    return [int(i) for i in ((material or {}).get("files") or [])]


def file_ids(conn, tenant_id: int, draft_id: int) -> list[int]:
    with conn.cursor() as cur:
        cur.execute("SELECT material FROM drafts WHERE id = %s AND tenant_id = %s", (draft_id, tenant_id))
        row = cur.fetchone()
    conn.commit()
    return _file_ids(row[0]) if row else []


def attach_files(cur, tenant_id: int, salesperson_id: int, draft_id: int, operation_id: int) -> int:
    """In the caller's transaction (the confirmation's): the draft's pending files become documents of the new operation. Returns how many. Never fails the registration because of a file: one the operation
    already has (not reachable for a NEW operation, kept as a guard) stays pending and is logged. Identical files are one pending document (the franchise keeps no duplicates), so a file sent twice is attached once."""
    cur.execute("SELECT material FROM drafts WHERE id = %s AND tenant_id = %s", (draft_id, tenant_id))
    row = cur.fetchone()
    attached = 0
    for document_id in (_file_ids(row[0]) if row else []):
        cur.execute("SAVEPOINT draft_file")
        try:
            cur.execute("UPDATE documents SET operation_id = %s, status = 'attached' WHERE id = %s AND tenant_id = %s AND status = 'pending' AND operation_id IS NULL", (operation_id, document_id, tenant_id))
            if cur.rowcount == 1:
                cur.execute("INSERT INTO history (tenant_id, vendedor_id, entity, entity_id, action, field, after, status) VALUES (%s, %s, 'document', %s, 'attached', 'operation_id', %s, 'ok')",
                            (tenant_id, salesperson_id, document_id, str(operation_id)))
                attached += 1
            cur.execute("RELEASE SAVEPOINT draft_file")
        except psycopg.errors.UniqueViolation:
            cur.execute("ROLLBACK TO SAVEPOINT draft_file")
            log.warning("the file %s of draft %s was already in operation %s", document_id, draft_id, operation_id)
    return attached


def drop_pending(conn, storage, tenant_id: int, document_ids: list[int]) -> int:
    """Deletes pending documents that belong to nobody, with their objects, in one transaction per file (the row, then the object; if the object cannot be deleted the row stays). Returns how many."""
    removed = 0
    for document_id in document_ids:
        try:
            with conn.cursor() as cur:
                cur.execute("DELETE FROM documents WHERE id = %s AND tenant_id = %s AND status = 'pending' AND operation_id IS NULL RETURNING storage_key", (document_id, tenant_id))
                row = cur.fetchone()
                if row is not None and row[0] and storage is not None:
                    storage.delete(tenant_id, row[0])
            conn.commit()
            removed += row is not None
        except Exception:  # noqa: BLE001 - one file must not stop the rest
            conn.rollback()
            log.exception("could not delete the pending file %s of a draft", document_id)
    return removed


def release_files(conn, storage, tenant_id: int, draft_id: int) -> int:
    """A draft that is discarded does not leave its source files behind."""
    return drop_pending(conn, storage, tenant_id, file_ids(conn, tenant_id, draft_id))


def close_draft(conn, tenant_id: int, salesperson_id: int, draft_id: int, status: str, *, operation_id: int | None = None,
                commit: bool = True) -> bool:
    """`commit=False` for the confirmation, which closes the draft in the SAME transaction that writes the operation."""
    if status not in ("confirmed", "discarded", "expired"):
        raise ValueError(f"a draft is closed as confirmed, discarded or expired, not {status!r}")
    with conn.cursor() as cur:
        cur.execute(
            "UPDATE drafts SET status = %s, resulting_operation_id = %s, confirmed_at = CASE WHEN %s = 'confirmed' THEN now() END, updated_at = now(), material = '{}'::jsonb "
            "WHERE id = %s AND tenant_id = %s AND vendedor_id = %s AND status = 'open'",
            (status, operation_id, status, draft_id, tenant_id, salesperson_id))
        done = cur.rowcount == 1
    if commit:
        conn.commit()
    return done
