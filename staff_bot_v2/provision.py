# -*- coding: utf-8 -*-
"""Gives a NEW, EMPTY Postgres the staff bot's schema, and one franchise to test with (document 33).

Why it exists: the old bot and the panel keep using the production tables until the webhook switch (document 19), so
the first deployed `staff_bot_v2` service must run against its OWN Postgres, not the production one. Nothing
in the code created that database's tables except the test helper, which DROPS the schema. This is the safe version:

- `initialize_empty_database` REFUSES any database that already has a table. It never drops or alters anything that
  exists, so pointing it at production by mistake does nothing (it raises).
- `seed_franchise` only INSERTS (a franchise and its owner), and a second call with the same name or number fails on the
  database's own unique keys instead of overwriting.

The schema is built exactly as `dev.prepare_test_database` builds it (the old bot's `init_db()` for `tenants` and `vendedores`,
then the old bot's superseded tables dropped, then `schema.migrate`); both call `build_schema`. `init_db` also seeds an
`admin` tenant from the old bot's environment variables when no tenant exists; that is old-bot behaviour and harmless here.
"""
from __future__ import annotations

import os
import re

import psycopg

import db
from staff_bot_v2 import schema

# Tables of the old bot that `db.init_db()` creates and the new schema supersedes (document 19, "What it costs to change").
OLD_BOT_TABLES = (
    "ventas", "clientes", "pagos", "documentos", "extracciones",
    "cambios_venta", "mensajes_entrantes", "cache_extraccion",
)


class ProvisionError(RuntimeError):
    pass


def build_schema(dsn: str) -> None:
    """Old bot's `init_db()` (tenants, vendedores), its superseded tables dropped, then the new schema. Assumes an empty
    `public` schema: callers check that (`initialize_empty_database`) or made it so (`dev.prepare_test_database`)."""
    os.environ["DATABASE_URL"] = dsn
    if db._pool is not None:
        db._pool.closeall()
        db._pool = None
    db.init_db()
    db._pool.closeall()
    db._pool = None
    with psycopg.connect(dsn) as conn:
        with conn.cursor() as cur:
            for table in OLD_BOT_TABLES:
                cur.execute(f"DROP TABLE IF EXISTS {table} CASCADE")
        conn.commit()
        schema.migrate(conn)
        conn.commit()


def initialize_empty_database(dsn: str) -> None:
    with psycopg.connect(dsn) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT count(*) FROM information_schema.tables WHERE table_schema = 'public'")
            (tables,) = cur.fetchone()
    if tables:
        raise ProvisionError(
            f"this database already has {tables} table(s); refusing to touch it. "
            "init-db only runs against a database that is completely empty")
    build_schema(dsn)


def seed_franchise(conn, *, franchise: str, salesperson: str, whatsapp: str) -> tuple[int, int]:
    """One franchise and its owner, to test with. Returns (tenant_id, salesperson_id). The franchise can't log into the
    panel (its password hash is not a valid hash). Only inserts."""
    slug = re.sub(r"[^a-z0-9]+", "-", franchise.lower()).strip("-") or "franchise"
    digits = re.sub(r"\D", "", whatsapp)
    number = "+" + digits
    if len(digits) < 11:  # a country code plus a 10-digit number at the least
        raise ProvisionError(f"{whatsapp!r} doesn't look like a phone number with its country code")
    with conn.cursor() as cur:
        cur.execute(
            "INSERT INTO tenants (slug, name, email, password_hash) VALUES (%s, %s, %s, '!') RETURNING id",
            (slug, franchise, f"{slug}@staff-bot.invalid"))
        (tenant_id,) = cur.fetchone()
        cur.execute(
            "INSERT INTO vendedores (tenant_id, nombre, whatsapp, es_dueno) VALUES (%s, %s, %s, TRUE) RETURNING id",
            (tenant_id, salesperson, number))
        (salesperson_id,) = cur.fetchone()
    conn.commit()
    return tenant_id, salesperson_id


SAMPLE_OPERATIONS = (("Julián Rivas Carmona", "Japón"), ("Marisol Ruiz", "Cancún"), ("Fernando Zapata Burgos", "Punta Cana"))


def seed_sample_operations(conn, tenant_id: int, salesperson_id: int) -> list[int]:
    """Three quotes with invented clients, so documents can be tried before registering exists. They are plain quotes,
    not marked as samples, so a real franchise must never get them: only the command's explicit flag adds them."""
    ids = []
    with conn.cursor() as cur:
        for client, destination in SAMPLE_OPERATIONS:
            cur.execute("INSERT INTO clients (tenant_id, name) VALUES (%s, %s) RETURNING id", (tenant_id, client))
            (client_id,) = cur.fetchone()
            cur.execute(
                "INSERT INTO operations (tenant_id, type, status, client_id, vendedor_id, destination) "
                "VALUES (%s, 'quote', 'active', %s, %s, %s) RETURNING id",
                (tenant_id, client_id, salesperson_id, destination))
            ids.append(cur.fetchone()[0])
    conn.commit()
    return ids
