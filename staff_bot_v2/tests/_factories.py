# -*- coding: utf-8 -*-
"""Helpers that create rows for tests, shared by the tests of the documents
nodes. They insert through plain SQL against the test database and commit, so
each test builds exactly the data it needs. Every helper takes a fresh name or
slug so tests in the same module never collide."""
import itertools

_counter = itertools.count(1)


def make_tenant(conn, name: str = "Other franchise") -> int:
    n = next(_counter)
    with conn.cursor() as cur:
        cur.execute(
            "INSERT INTO tenants (slug, name, email, password_hash) VALUES (%s, %s, %s, 'x') RETURNING id",
            (f"factory-{n}", name, f"factory-{n}@example.test"),
        )
        tenant_id = cur.fetchone()[0]
    conn.commit()
    return tenant_id


def make_salesperson(conn, tenant_id: int, *, owner: bool = False, whatsapp: str | None = None) -> int:
    """A salesperson with a WhatsApp number of their own (pass `whatsapp=""` for none)."""
    number = f"52155{next(_counter):07d}" if whatsapp is None else whatsapp
    with conn.cursor() as cur:
        cur.execute(
            "INSERT INTO vendedores (tenant_id, nombre, es_dueno, whatsapp) VALUES (%s, 'Test person', %s, %s) RETURNING id",
            (tenant_id, owner, number or None),
        )
        salesperson_id = cur.fetchone()[0]
    conn.commit()
    return salesperson_id


def grant_permissions(conn, salesperson_id: int, **switches) -> None:
    """Turn on (or off) what a person may see: `see_all`, `see_commissions`, `see_sensitive_documents` (staff_bot_v2/permissions.py, document 44)."""
    columns = {"see_all": "can_see_all", "see_commissions": "can_see_commissions", "see_sensitive_documents": "can_see_sensitive_documents"}
    with conn.cursor() as cur:
        for name, value in switches.items():
            cur.execute(f"UPDATE vendedores SET {columns[name]} = %s WHERE id = %s", (value, salesperson_id))
    conn.commit()


def make_operation(conn, tenant_id: int, client: str, destination: str, *,
                   salesperson_id: int | None = None, status: str = "active") -> int:
    """A quote (a sale would need commission, supplier and due date). Quotes
    can be 'active' or 'lost'; 'cancelled' exists only for sales."""
    with conn.cursor() as cur:
        cur.execute("INSERT INTO clients (tenant_id, name) VALUES (%s, %s) RETURNING id", (tenant_id, client))
        client_id = cur.fetchone()[0]
        cur.execute(
            "INSERT INTO operations (tenant_id, type, status, client_id, vendedor_id, destination) "
            "VALUES (%s, 'quote', %s, %s, %s, %s) RETURNING id",
            (tenant_id, status, client_id, salesperson_id, destination),
        )
        operation_id = cur.fetchone()[0]
    conn.commit()
    return operation_id


def make_document(conn, tenant_id: int, operation_id: int | None, doc_type: str, *,
                  file_name: str | None = None, status: str = "attached",
                  created_at: str | None = None, web_link: str | None = None) -> int:
    """A document row. It points at a stored file by default (a made-up key: the
    bytes are not stored, these tests only look at the row) or, with `web_link`,
    at another site."""
    n = next(_counter)
    storage_key = None if web_link else f"{tenant_id}/2026-09/{n:012x}-{doc_type}.pdf"
    with conn.cursor() as cur:
        cur.execute(
            "INSERT INTO documents (tenant_id, operation_id, status, type, file_name, url, storage_key, created_at) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, COALESCE(%s::timestamptz, now())) RETURNING id",
            (tenant_id, operation_id, status, doc_type, file_name or f"{doc_type}-{n}.pdf",
             web_link, storage_key, created_at),
        )
        document_id = cur.fetchone()[0]
    conn.commit()
    return document_id
