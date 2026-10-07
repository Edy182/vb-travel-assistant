# -*- coding: utf-8 -*-
"""`read_document`, the fourth tool of the query subgraph (document 07, document 20 section 4): the text of a document stored for an operation, so that a question about what the document SAYS can be answered.

It follows the proposal Edgar approved (2026-10-07), checked against the practice (document 40, «Read documents»):

- **Read when asked, once.** The text is not extracted when a file is saved (that would send every file, also the ones nobody will ask about, to the model provider: data minimisation). The first question
  about a file reads it and stores the text in `documents.text`; the next questions use the stored text and cost nothing to read.
- **Never an identity document.** `id_document` and `passport` are never read, whoever asks (document 07, decision 2); the SELECT leaves them out. The type is decided from the message and the file name, not from
  the content, so a picture of an ID filed as `other` could still reach the model: `transcribe_document` then answers `sensitive`, nothing of it is stored, and the person is told (the residual risk the design
  already names, document 20 sheet 5).
- **The text layer first.** A PDF with text is read locally (`prepare_material`, free); only an image or a scan goes to the model (`register_flow._read_with_vision`, the same path that reads a kept
  itinerary). The stored text is cut at `MAX_TEXT_CHARS`; `text_cut` says so and the answer says «leí la primera parte».
- **Read-only for the query path.** `documents_of` only selects. The one write (the text) is `store_text`, called by the flow after a successful read, never by the model.

Nothing in this file imports `langgraph` or `langchain`.
"""
from __future__ import annotations

import os
import tempfile
from dataclasses import dataclass

from staff_bot_v2.contracts import DocumentType, User
from staff_bot_v2.nodes.prepare_material import prepare_material

MAX_TEXT_CHARS = 30_000          # what is stored of one file; the same cap `transcribe_document` has
MAX_DOCUMENTS_LISTED = 6
SENSITIVE = tuple(kind.value for kind in DocumentType if kind.sensitive)


@dataclass(frozen=True)
class StoredDocument:
    id: int
    type: DocumentType
    file_name: str
    mime: str | None
    storage_key: str | None   # None: a web link whose page text was stored when it was saved
    text: str | None          # None: not read yet; a string (even empty): read
    text_cut: bool
    created: str | None


def documents_of(conn, user: User, operation_id: int, document_type: DocumentType | None = None) -> list[StoredDocument]:
    """The readable files of one operation of the franchise, newest first: stored files only (a link is not a file), never an identity document, optionally of one kind."""
    kind_filter, params = "", [user["tenant_id"], operation_id, list(SENSITIVE)]
    if document_type is not None:
        kind_filter = " AND type = %s"
        params.append(document_type.value)
    with conn.cursor() as cur:
        cur.execute(f"""
            SELECT id, type, file_name, mime, storage_key, text, text_cut, created_at::date::text
            FROM documents
            WHERE tenant_id = %s AND operation_id = %s AND status = 'attached' AND (storage_key IS NOT NULL OR text IS NOT NULL) AND NOT (type = ANY(%s)){kind_filter}
            ORDER BY created_at DESC, id DESC LIMIT {MAX_DOCUMENTS_LISTED}
        """, params)
        rows = cur.fetchall()
    conn.commit()
    return [StoredDocument(r[0], DocumentType(r[1]), r[2], r[3], r[4], r[5], bool(r[6]), r[7]) for r in rows]


def store_text(conn, tenant_id: int, document_id: int, text: str, cut: bool) -> None:
    with conn.cursor() as cur:
        cur.execute("UPDATE documents SET text = %s, text_cut = %s WHERE id = %s AND tenant_id = %s", (text, cut, document_id, tenant_id))
    conn.commit()


@dataclass(frozen=True)
class Reading:
    """What reading a file gave: its text, or the reason there is none (said to the person as it is)."""
    text: str = ""
    cut: bool = False
    problem: str | None = None


def read_stored_file(conn, adapter, storage, user: User, document: StoredDocument) -> Reading:
    """The text of a stored file: from the column if it was read before, else read now (local text layer, then the model for an image or a scan) and stored. Never raises for an unreadable file."""
    if document.text is not None:   # a stored text can be longer than what one answer reads (a saved page keeps up to 200,000 characters): the model gets the first part and is told so
        return Reading(document.text[:MAX_TEXT_CHARS], document.text_cut or len(document.text) > MAX_TEXT_CHARS)
    if document.storage_key is None:
        return Reading(problem=f"No tengo el texto de «{document.file_name}».")
    from staff_bot_v2 import llm, register_flow   # late: `register_flow` is heavy and already imports this package's nodes
    content = storage.get(user["tenant_id"], document.storage_key)
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "stored")
        with open(path, "wb") as handle:
            handle.write(content)
        prepared = prepare_material("", [{"name": document.file_name, "mime": document.mime, "path": path, "size_bytes": len(content)}])
        seen, notes = "", []
        if prepared.for_model:
            try:
                seen, notes, _ = register_flow._read_with_vision(conn, adapter, user, prepared.for_model)
            except llm.InvalidOutputError:
                return Reading(problem=f"No pude leer «{document.file_name}».")
    text = "\n\n".join(part for part in (prepared.text, seen) if part and part.strip()).strip()
    if not text:
        reason = (notes or list(prepared.notes) or [f"No pude leer «{document.file_name}»."])[0]
        return Reading(problem=reason)
    cut = len(text) > MAX_TEXT_CHARS
    text = text[:MAX_TEXT_CHARS]
    store_text(conn, user["tenant_id"], document.id, text, cut)
    return Reading(text, cut)


__all__ = ["MAX_TEXT_CHARS", "Reading", "StoredDocument", "documents_of", "read_stored_file", "store_text"]
