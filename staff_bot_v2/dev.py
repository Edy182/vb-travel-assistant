# -*- coding: utf-8 -*-
"""Only for disposable local test databases. NEVER against production: that's
what `scripts/reiniciar_base_v2.py` is for, with a backup and confirmation.

`prepare_test_database(dsn)` always leaves a truly EMPTY database, every time
it's called: it drops the entire `public` schema (so it's safe to call twice
in a row) and rebuilds from scratch.

staff_bot_v2 does not share a pool or a driver with the old bot (2026-09-28:
"I don't care about the old bot, act like it doesn't exist" -- from here on
its code isn't justified by staying compatible with `db.py`). The ONLY call
still made to `db.py` is `init_db()`, and it's not an exception to that rule:
it creates `tenants`/`vendedores` (salespeople), which is not old-bot logic,
it's franchise identity and billing (document 19, scope) -- a table the new
bot also needs and that already exists. It's used once, with its own psycopg2
pool, which is closed right away: staff_bot_v2 does not keep it. Everything
else (dropping old tables, `schema.migrate()`, and the connection that's
returned for use) is its OWN connection on `psycopg` v3.
"""
import os

import psycopg

import db
from staff_bot_v2 import schema

# Same list as document 19, "What it costs to change": the old bot's tables
# that collide with the new schema or became superseded (`clientes` changed
# columns, `documentos`/`pagos`/`extracciones`/etc. changed shape). Dropped
# after `db.init_db()` creates them, before `schema.migrate()`.
#
# These are literal table names from the OLD bot's own database (created by
# `db.py::init_db()`) -- kept in Spanish on purpose, because they name real
# existing tables, not something of ours to rename.
OLD_BOT_TABLES = (
    "ventas", "clientes", "pagos", "documentos", "extracciones",
    "cambios_venta", "mensajes_entrantes", "cache_extraccion",
)


def prepare_test_database(dsn: str) -> psycopg.Connection:
    os.environ["DATABASE_URL"] = dsn

    temp_conn = psycopg.connect(dsn, autocommit=True)
    # Close every OTHER session on this database first. `DROP SCHEMA ... CASCADE`
    # needs an exclusive lock on every table, and a connection left inside an
    # open transaction (typically a previous test module whose test FAILED: the
    # traceback keeps its connection alive) would make this wait forever, so a
    # failing test hung the whole run instead of failing cleanly. Safe because
    # this only ever runs against a disposable local database (see the docstring).
    temp_conn.execute(
        "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
        "WHERE datname = current_database() AND pid <> pg_backend_pid()"
    )
    temp_conn.execute("DROP SCHEMA IF EXISTS public CASCADE")
    temp_conn.execute("CREATE SCHEMA public")
    temp_conn.close()

    # Only call to `db.py` (see module docstring). Its pool is closed as soon
    # as it's done: staff_bot_v2 does not reuse it for anything else.
    if db._pool is not None:
        db._pool.closeall()
        db._pool = None
    db.init_db()
    db._pool.closeall()
    db._pool = None

    conn = psycopg.connect(dsn)
    with conn.cursor() as cur:
        for table in OLD_BOT_TABLES:
            cur.execute(f"DROP TABLE IF EXISTS {table} CASCADE")
    conn.commit()
    schema.migrate(conn)
    conn.commit()
    return conn
