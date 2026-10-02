# -*- coding: utf-8 -*-
"""Retrieval of operations for the documents subgraph (document 09): who gets
shown to the model, and how one operation is fetched afterwards. No model.

`list_candidate_operations` answers a question no document had answered: the
model nodes (`classify_file`, `interpret_document_request`) see "up to 10 open
operations", but a franchise can have hundreds. Which 10? Chosen here, by code:

1. First, the operations whose client name or destination WORDS look like a
   word of the message (`pg_trgm`'s `word_similarity`, accents and case
   ignored, words of 3+ letters), best match first. "Julián" finds Julián Rivas
   Carmona even though the message never says his surname.
2. Then, to fill up to the limit, the most recent ones.

Measured 2026-09-28 on invented names: an exact word scores 1.00, and the
false positives ("Cancún" against "Punta Cana": 0.60; "ana" against "cana":
0.50) fall under 0.7, so `MATCH_THRESHOLD` is 0.7. `[NEEDS CLARIFICATION]` that
number was never tried on real client names, only on invented ones.

Cancelled and lost operations are included by default: their documents are
kept (document 02, request 6), so someone can still ask for them.

`find_operation` is tenant-scoped: an id that belongs to another franchise
returns None, even though the ids we use come from our own list.

Nothing in this file imports `langgraph` or `langchain`.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

from staff_bot_v2.nodes.common import MAX_OPERATIONS, OpenOperation

MATCH_THRESHOLD = 0.7

# Words that name no one: what is left of "la venta de Marisol" once the person's own name for the thing is taken out. The router sometimes returns the reference with them ("la venta de
# Norma", 1 time in 3 in a probe of 2026-10-02) and the lookups that need EVERY word to match found nothing: "No encontré esa venta". That intermittent NOT_FOUND was the unexplained
# "cancela la venta de marisol" of the first real chat of change and cancel.
FILLER_WORDS = frozenset({"el", "la", "los", "las", "un", "una", "unos", "unas", "de", "del", "al", "para", "por", "con", "que", "venta", "ventas", "cotizacion", "cotizaciones", "cliente", "clienta",
                          "viaje", "folio", "operacion"})


def significant_words(reference: str | None) -> str:
    """The words of a reference that can name a client or a destination (no accents, lower case), or "" if there are none."""
    plain = unicodedata.normalize("NFKD", reference or "").encode("ascii", "ignore").decode("ascii").lower()
    return " ".join(word for word in re.findall(r"[a-z0-9]+", plain) if word not in FILLER_WORDS)


@dataclass(frozen=True)
class OperationRecord:
    """One operation as later nodes need it: who owns it (for permissions)
    and enough to name it in a reply."""
    id: int
    salesperson_id: int | None  # `vendedor_id` in the database: the owner
    client: str
    destination: str
    status: str  # active, cancelled or lost


def list_candidate_operations(
    conn, tenant_id: int, message_text: str, *,
    limit: int = MAX_OPERATIONS, only_active: bool = False,
) -> list[OpenOperation]:
    """Up to `limit` operations of the tenant, ordered as described in the
    module docstring. The message is only compared, never executed: it goes to
    the database as a query parameter."""
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT o.id, c.name, o.destination
            FROM operations o
            JOIN clients c ON c.id = o.client_id
            CROSS JOIN LATERAL (
                SELECT COALESCE(max(word_similarity(w, unaccent(lower(%(message)s)))), 0) AS score
                FROM unnest(regexp_split_to_array(unaccent(lower(c.name || ' ' || o.destination)), '\\s+')) AS w
                WHERE length(w) >= 3
            ) m
            WHERE o.tenant_id = %(tenant_id)s
              AND (NOT %(only_active)s OR o.status = 'active')
            ORDER BY (m.score >= %(threshold)s) DESC,
                     CASE WHEN m.score >= %(threshold)s THEN m.score END DESC NULLS LAST,
                     (o.status = 'active') DESC,
                     o.updated_at DESC, o.id DESC
            LIMIT %(limit)s
            """,
            {"message": message_text, "tenant_id": tenant_id, "only_active": only_active,
             "threshold": MATCH_THRESHOLD, "limit": limit},
        )
        return [OpenOperation(id=row[0], client=row[1], destination=row[2]) for row in cur.fetchall()]


def find_operation(conn, tenant_id: int, operation_id: int) -> OperationRecord | None:
    """The operation, or None if it doesn't exist or belongs to another tenant."""
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT o.id, o.vendedor_id, c.name, o.destination, o.status
            FROM operations o
            JOIN clients c ON c.id = o.client_id
            WHERE o.id = %s AND o.tenant_id = %s
            """,
            (operation_id, tenant_id),
        )
        row = cur.fetchone()
    if row is None:
        return None
    return OperationRecord(id=row[0], salesperson_id=row[1], client=row[2], destination=row[3], status=row[4])
