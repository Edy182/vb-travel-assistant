# -*- coding: utf-8 -*-
"""`save_document` and `attach_pending_document` for the documents subgraph
(rules DOC-01 to DOC-08, document 09). No model. Saves a file (into the bucket,
`storage.py`) or a web link, and records it in `documents`.

Order of work, chosen so nothing is left behind if something fails:
1. Validate everything cheap first (what was sent, the operation, the file).
2. `check_duplicate`: if we already have it, say so and store NOTHING.
3. Put the file in the bucket.
4. Insert the row with `ON CONFLICT DO NOTHING`: the unique index
   (`operation_id`, `fingerprint`) settles two identical messages arriving at
   once. The loser deletes the object it just uploaded, so no unreferenced
   file piles up.
5. Any failure after step 3 deletes the uploaded object before re-raising.

A file waiting for its owner is saved with `operation_id = None` and
`status = 'pending'` (document 09, decision 2); `attach_pending_document` is
what the short reply ("Duarte") ends up calling.

Defence in depth, not trust: `validate_file` runs AGAIN here even though an
earlier node already ran it, so a bug upstream can't store a bad file. An ID
document or a passport is stored but its TEXT never is (document 09, decision
5): passing text for one is an error, not something quietly dropped.

Saving leaves a row in `history` (guardrail 8, document 04: every change leaves
a record).

Nothing in this file imports `langgraph` or `langchain`.
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass
from urllib.parse import urlsplit, urlunsplit

from staff_bot_v2.contracts import DocumentType
from staff_bot_v2.documents import compute_fingerprint, validate_file
from staff_bot_v2.nodes.check_duplicate import check_duplicate
from staff_bot_v2.nodes.find_operation import find_operation
from staff_bot_v2.storage import Storage, make_key

MAX_TEXT_CHARS = 200_000  # the old bot's cap on the text kept from a document


@dataclass(frozen=True)
class SavedDocument:
    id: int
    already_had_it: bool
    status: str  # 'attached' or 'pending'


def normalize_link(url: str) -> str:
    """Same page, same link: scheme and host in lower case, no fragment, no
    surrounding spaces. Only http and https are accepted. This does NOT make a
    link safe to open; that is `open_link`'s job."""
    parts = urlsplit((url or "").strip())
    if parts.scheme.lower() not in ("http", "https") or not parts.netloc:
        raise ValueError("a web link must be http or https")
    return urlunsplit((parts.scheme.lower(), parts.netloc.lower(), parts.path, parts.query, ""))


def _status_of(conn, tenant_id: int, document_id: int) -> str:
    with conn.cursor() as cur:
        cur.execute("SELECT status FROM documents WHERE id = %s AND tenant_id = %s", (document_id, tenant_id))
        return cur.fetchone()[0]


def _record(cur, tenant_id, salesperson_id, document_id, action, field=None, before=None, after=None):
    cur.execute(
        "INSERT INTO history (tenant_id, vendedor_id, entity, entity_id, action, field, before, after, status) "
        "VALUES (%s, %s, 'document', %s, %s, %s, %s, %s, 'ok')",
        (tenant_id, salesperson_id, document_id, action, field, before, after),
    )


def save_document(
    conn, storage: Storage, tenant_id: int, *,
    operation_id: int | None, doc_type: DocumentType, file_name: str, uploaded_by: int | None,
    content: bytes | None = None, mime: str | None = None,
    web_link: str | None = None, text: str | None = None,
) -> SavedDocument:
    # 1. what was sent
    if (content is None) == (web_link is None):
        raise ValueError("send exactly one of: content (a file) or web_link")
    if text is not None and doc_type.sensitive:
        raise ValueError("the text of an ID document or a passport is never stored")
    if text is not None:
        text = text[:MAX_TEXT_CHARS]
    if operation_id is not None and find_operation(conn, tenant_id, operation_id) is None:
        raise ValueError(f"operation {operation_id} does not belong to tenant {tenant_id}")

    if content is not None:
        check = validate_file(mime or "", content)
        if not check.ok:
            raise ValueError(f"file refused: {check.rejection}")
        mime, fingerprint, size = check.mime, compute_fingerprint(content), len(content)
        link = None
    else:
        link = web_link.strip()
        fingerprint = hashlib.sha256(normalize_link(link).encode()).hexdigest()
        mime, size = None, None

    # 2. already have it? then store nothing
    existing = check_duplicate(conn, tenant_id, operation_id, fingerprint)
    if existing is not None:
        return SavedDocument(existing, True, _status_of(conn, tenant_id, existing))

    # 3. the file goes to the bucket
    key = make_key(tenant_id, file_name) if content is not None else None
    if key is not None:
        storage.put(tenant_id, key, content, content_type=mime)

    # 4-5. the row; anything that goes wrong from here removes the uploaded object
    try:
        status = "attached" if operation_id is not None else "pending"
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO documents (tenant_id, operation_id, status, type, file_name, url, storage_key,
                                       mime, size_bytes, fingerprint, text, uploaded_by)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT DO NOTHING RETURNING id
                """,
                (tenant_id, operation_id, status, doc_type.value, file_name, link, key,
                 mime, size, fingerprint, text, uploaded_by),
            )
            row = cur.fetchone()
            if row is not None:
                _record(cur, tenant_id, uploaded_by, row[0], "saved")
        if row is None:  # lost the race against an identical message
            conn.rollback()
            if key is not None:
                storage.delete(tenant_id, key)
            existing = check_duplicate(conn, tenant_id, operation_id, fingerprint)
            if existing is None:  # a conflict that isn't "same file": don't pretend it is
                raise RuntimeError("insert conflicted but no duplicate document was found")
            return SavedDocument(existing, True, _status_of(conn, tenant_id, existing))
        conn.commit()
    except Exception:
        conn.rollback()
        if key is not None:
            try:
                storage.delete(tenant_id, key)
            except Exception:
                pass  # the original error is the one worth raising
        raise
    return SavedDocument(row[0], False, status)


def attach_pending_document(
    conn, storage: Storage, tenant_id: int, document_id: int, operation_id: int, *, attached_by: int | None,
) -> SavedDocument:
    """A file that was waiting for its owner gets one (rule DOC-04: "a short
    reply resolves it"). If that operation already has the same file, the waiting
    copy is discarded instead (and its object removed): still "already had it"."""
    if find_operation(conn, tenant_id, operation_id) is None:
        raise ValueError(f"operation {operation_id} does not belong to tenant {tenant_id}")
    with conn.cursor() as cur:
        cur.execute(
            "SELECT fingerprint, storage_key FROM documents WHERE id = %s AND tenant_id = %s AND status = 'pending'",
            (document_id, tenant_id),
        )
        row = cur.fetchone()
    if row is None:
        raise ValueError(f"document {document_id} is not a pending document of tenant {tenant_id}")
    fingerprint, key = row

    def discard_and_report(existing_id: int) -> SavedDocument:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM documents WHERE id = %s AND tenant_id = %s", (document_id, tenant_id))
        conn.commit()
        if key is not None:
            storage.delete(tenant_id, key)
        return SavedDocument(existing_id, True, "attached")

    existing = check_duplicate(conn, tenant_id, operation_id, fingerprint)
    if existing is not None:
        return discard_and_report(existing)

    import psycopg
    try:
        with conn.cursor() as cur:
            cur.execute(
                "UPDATE documents SET operation_id = %s, status = 'attached' "
                "WHERE id = %s AND tenant_id = %s AND status = 'pending'",
                (operation_id, document_id, tenant_id),
            )
            _record(cur, tenant_id, attached_by, document_id, "attached", "operation_id", None, str(operation_id))
        conn.commit()
    except psycopg.errors.UniqueViolation:  # the same file arrived in that operation meanwhile
        conn.rollback()
        return discard_and_report(check_duplicate(conn, tenant_id, operation_id, fingerprint))
    except Exception:
        conn.rollback()
        raise
    return SavedDocument(document_id, False, "attached")


def set_pending_document_type(conn, tenant_id: int, document_id: int, doc_type: DocumentType, *,
                              changed_by: int | None) -> None:
    """A file that waits for its owner and whose type was unclear gets the type the person said.
    Only a PENDING document of the tenant can change; anything else is an error, never a quiet no-op."""
    with conn.cursor() as cur:
        cur.execute("SELECT type FROM documents WHERE id = %s AND tenant_id = %s AND status = 'pending'",
                    (document_id, tenant_id))
        row = cur.fetchone()
        if row is None:
            conn.rollback()
            raise ValueError(f"document {document_id} is not a pending document of tenant {tenant_id}")
        cur.execute("UPDATE documents SET type = %s WHERE id = %s AND tenant_id = %s",
                    (doc_type.value, document_id, tenant_id))
        _record(cur, tenant_id, changed_by, document_id, "changed", "type", row[0], doc_type.value)
    conn.commit()
