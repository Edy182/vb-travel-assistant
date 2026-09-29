# -*- coding: utf-8 -*-
"""`record_delivery` for the documents subgraph (rule DOC-15, document 09):
every document handed over leaves a record of who asked and when, in
`history` (document 19). The "when" is the row's `created_at`; the "who" is
`vendedor_id`. Delivering is a read, so it asks for no confirmation, but it is
never silent.

It refuses a document that doesn't belong to the tenant: recording a delivery
of someone else's document would be a wrong record, and a bug worth failing on.

Nothing in this file imports `langgraph` or `langchain`.
"""
from __future__ import annotations


def record_delivery(conn, tenant_id: int, salesperson_id: int, document_id: int) -> int:
    """Writes the history row and returns its id. Commits, like the other
    modules that write (`inbound`, `outbound`)."""
    with conn.cursor() as cur:
        cur.execute("SELECT 1 FROM documents WHERE id = %s AND tenant_id = %s", (document_id, tenant_id))
        if cur.fetchone() is None:
            raise ValueError(f"document {document_id} does not belong to tenant {tenant_id}")
        cur.execute(
            """
            INSERT INTO history (tenant_id, vendedor_id, entity, entity_id, action, status)
            VALUES (%s, %s, 'document', %s, 'delivered', 'ok')
            RETURNING id
            """,
            (tenant_id, salesperson_id, document_id),
        )
        history_id = cur.fetchone()[0]
    conn.commit()
    return history_id
