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

from staff_bot_v2.provision import build_schema  # the construction, shared with the service's `init-db`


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

    build_schema(dsn)  # the same construction the service's `init-db` uses, on an empty database

    conn = psycopg.connect(dsn)
    return conn
