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


def make_salesperson(conn, tenant_id: int, *, owner: bool = False) -> int:
    with conn.cursor() as cur:
        cur.execute(
            "INSERT INTO vendedores (tenant_id, nombre, es_dueno) VALUES (%s, 'Test person', %s) RETURNING id",
            (tenant_id, owner),
        )
        salesperson_id = cur.fetchone()[0]
    conn.commit()
    return salesperson_id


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
                  created_at: str | None = None) -> int:
    n = next(_counter)
    with conn.cursor() as cur:
        cur.execute(
            "INSERT INTO documents (tenant_id, operation_id, status, type, file_name, created_at) "
            "VALUES (%s, %s, %s, %s, %s, COALESCE(%s::timestamptz, now())) RETURNING id",
            (tenant_id, operation_id, status, doc_type, file_name or f"{doc_type}-{n}.pdf", created_at),
        )
        document_id = cur.fetchone()[0]
    conn.commit()
    return document_id
