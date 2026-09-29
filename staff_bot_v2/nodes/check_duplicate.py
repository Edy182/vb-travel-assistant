# -*- coding: utf-8 -*-
"""`check_duplicate` for the documents subgraph (rule DOC-08, document 09): has
this exact file already been saved? Then the bot says "already had it" and
nothing is stored twice. No model.

The fingerprint (`documents.compute_fingerprint`, SHA-256 of the bytes) is what
identifies a file, so a renamed copy is still the same file and the same bytes
sent by someone else too.

Where it looks:
- With an operation: among that operation's documents. The same file may
  legitimately sit in two different operations, so it is per operation. The
  database backs this with a unique index (`operation_id`, `fingerprint`), which
  is what settles a race between two simultaneous messages.
- Without an operation (the file waits, `status = 'pending'`): among the
  tenant's pending documents, so sending the same file again while it still
  waits for its owner doesn't pile up copies. No index backs this one, so two
  simultaneous sends could both wait; harmless, and the short reply resolves both.

Nothing in this file imports `langgraph` or `langchain`.
"""
from __future__ import annotations


def check_duplicate(conn, tenant_id: int, operation_id: int | None, fingerprint: str) -> int | None:
    """The id of the document we already have, or None."""
    with conn.cursor() as cur:
        if operation_id is None:
            cur.execute(
                "SELECT id FROM documents WHERE tenant_id = %s AND status = 'pending' AND fingerprint = %s "
                "ORDER BY id LIMIT 1",
                (tenant_id, fingerprint),
            )
        else:
            cur.execute(
                "SELECT id FROM documents WHERE tenant_id = %s AND operation_id = %s AND fingerprint = %s "
                "ORDER BY id LIMIT 1",
                (tenant_id, operation_id, fingerprint),
            )
        row = cur.fetchone()
    return row[0] if row else None
