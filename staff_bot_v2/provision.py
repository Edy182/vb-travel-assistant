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
from staff_bot_v2.panel_links import seed_default_links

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


def _check_new_email_and_number(cur, email: str, number: str | None, *, but_person: int | None = None) -> None:
    """The email names exactly one door and the number exactly one person, across ALL franchises (the bot ignores a number that matches two people)."""
    cur.execute("SELECT 1 FROM tenants WHERE lower(email) = %s UNION ALL SELECT 1 FROM vendedores WHERE lower(email) = %s AND id IS DISTINCT FROM %s", (email, email, but_person))
    if cur.fetchone():
        raise ProvisionError(f"the email {email} is already in use")
    if number:
        from staff_bot_v2 import person_numbers
        if person_numbers.owner_of(cur, number, but_person=but_person) is not None:   # primary or extra number of any active person (document 48)
            raise ProvisionError(f"the number {number} already belongs to another person")


# A franchise is born with a ceiling on its AI spend (2026-10-08, document 42): a NULL budget means no cap, so a franchise of a third party (or a loop) could spend without limit and, once Anthropic's own cap
# is reached, stop the bot for everyone. Measured cost is about $13-20 a month per franchise (document 40): these leave room (about 5x a normal day, 2-3x a normal month). Proposed by Claude, to be
# confirmed by Edgar; a franchise that needs more is raised in `tenants.presupuesto_*_usd`. When one is reached the bot answers «no disponible» to that franchise only, and the administrator is alerted (document 43).
DEFAULT_DAILY_BUDGET_USD = 3
DEFAULT_MONTHLY_BUDGET_USD = 40


def create_franchise(conn, *, franchise: str, email: str, password: str, owner: str, whatsapp: str, slug: str | None = None) -> tuple[int, int]:
    """A franchise and its owner (2026-10-06: the old app is retired, so this is how a franchise is born). The FRANCHISE has no login (it is a container of data: its email is a placeholder and its password cannot match anything);
    the OWNER is a person with that WhatsApp, `es_dueno`, and `email` + `password` to enter the panel. Returns (tenant_id, owner_id). Only inserts; a repeated slug, email or number is refused."""
    from werkzeug.security import generate_password_hash

    from staff_bot_v2.panel_auth import MIN_PASSWORD, normalize_whatsapp
    name = " ".join(franchise.split())
    owner_name = " ".join(owner.split())
    email = email.strip().lower()
    slug = slug or re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    number = normalize_whatsapp(whatsapp)
    if len(name) < 2 or len(owner_name) < 2 or not slug:
        raise ProvisionError("the franchise and the owner need a name")
    if "@" not in email:
        raise ProvisionError(f"{email!r} is not an email")
    if len(password) < MIN_PASSWORD:
        raise ProvisionError(f"the password needs at least {MIN_PASSWORD} characters")
    if number is None:
        raise ProvisionError(f"{whatsapp!r} doesn't look like a phone number with its country code")
    with conn.cursor() as cur:
        cur.execute("SELECT 1 FROM tenants WHERE slug = %s", (slug,))
        if cur.fetchone():
            raise ProvisionError(f"the slug {slug!r} is already in use: pass another with --slug")
        _check_new_email_and_number(cur, email, number)
        cur.execute("INSERT INTO tenants (slug, name, email, password_hash, presupuesto_diario_usd, presupuesto_mensual_usd) VALUES (%s, %s, %s, '!', %s, %s) RETURNING id",
                    (slug, name, f"{slug}@franquicia.invalid", DEFAULT_DAILY_BUDGET_USD, DEFAULT_MONTHLY_BUDGET_USD))
        (tenant_id,) = cur.fetchone()
        cur.execute("INSERT INTO vendedores (tenant_id, nombre, whatsapp, email, password_hash, es_dueno) VALUES (%s, %s, %s, %s, %s, TRUE) RETURNING id",
                    (tenant_id, owner_name, number, email, generate_password_hash(password)))
        (owner_id,) = cur.fetchone()
        seed_default_links(cur, tenant_id)   # the portal buttons every franchise starts with (panel_links.DEFAULT_LINKS)
    conn.commit()
    return tenant_id, owner_id


def set_panel_access(conn, *, whatsapp: str, email: str, password: str, platform: bool = False) -> int:
    """Gives a person of the team (found by the last ten digits of their WhatsApp, exactly one) their own panel login, and the platform administrator's flag if `platform`. The person logins of the old database were NOT copied
    (`COPIED_SALESPERSON_COLUMNS`), so this is how they come back. Returns the person's id."""
    from werkzeug.security import generate_password_hash

    from staff_bot_v2.panel_auth import MIN_PASSWORD
    email = email.strip().lower()
    if "@" not in email:
        raise ProvisionError(f"{email!r} is not an email")
    if len(password) < MIN_PASSWORD:
        raise ProvisionError(f"the password needs at least {MIN_PASSWORD} characters")
    tail = re.sub(r"\D", "", whatsapp)[-10:]
    with conn.cursor() as cur:
        cur.execute("SELECT id FROM vendedores WHERE right(regexp_replace(whatsapp, '\\D', '', 'g'), 10) = %s AND activo", (tail,))
        found = cur.fetchall()
        if len(found) != 1:
            raise ProvisionError(f"the number {whatsapp} matched {len(found)} active people; expected exactly 1")
        (person_id,) = found[0]
        _check_new_email_and_number(cur, email, None, but_person=person_id)
        cur.execute("UPDATE vendedores SET email = %s, password_hash = %s, es_plataforma = es_plataforma OR %s WHERE id = %s", (email, generate_password_hash(password), platform, person_id))
    conn.commit()
    return person_id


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


# What is copied from the old database. An allowlist, on purpose: the old scraper credentials (`travelinn_*`) and the
# per-tenant Twilio account credentials aren't needed (this service reads its Twilio credentials from its own environment)
# and there is no reason to spread secrets into a second database.
COPIED_TENANT_COLUMNS = (
    "id", "slug", "name", "email", "password_hash", "twilio_phone", "notify_numbers", "stripe_customer_id",
    "stripe_subscription_id", "subscription_status", "subscription_plan", "is_admin", "active", "created_at",
)
COPIED_SALESPERSON_COLUMNS = ("id", "tenant_id", "nombre", "email", "whatsapp", "activo", "created_at")


def _columns(conn, table: str) -> set[str]:
    with conn.cursor() as cur:
        cur.execute("SELECT column_name FROM information_schema.columns WHERE table_schema = 'public' AND table_name = %s",
                    (table,))
        return {r[0] for r in cur.fetchall()}


def _copy_rows(source, target_cur, table: str, wanted: tuple[str, ...], target_columns: set[str]) -> int:
    with source.cursor() as cur:
        columns = [c for c in wanted if c in _columns(source, table) and c in target_columns]
        cur.execute(f"SELECT {', '.join(columns)} FROM {table} ORDER BY id")
        rows = cur.fetchall()
    placeholders = ", ".join(["%s"] * len(columns))
    for row in rows:
        target_cur.execute(f"INSERT INTO {table} ({', '.join(columns)}) VALUES ({placeholders})", row)
    return len(rows)


def copy_franchises(source_dsn: str, target_conn, *, owner_whatsapps: tuple[str, ...] = ()) -> dict:
    """Copies the franchises (`tenants`) and their salespeople (`vendedores`) from an existing database into a freshly
    initialized one, keeping their ids. The SOURCE is only read (a read-only connection): nothing in it changes, which is
    what makes switching to the new service reversible. The target must hold no franchise yet (the `admin` tenant that
    `init_db` seeds doesn't count, and is replaced by the source's). `owner_whatsapps` are marked as owners of their
    franchise (`es_dueno`), because the old database didn't have that column; a number that matches nobody is an error."""
    with target_conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM vendedores")
        (people,) = cur.fetchone()
        cur.execute("SELECT count(*) FROM tenants WHERE slug <> 'admin'")
        (franchises,) = cur.fetchone()
    if people or franchises:
        raise ProvisionError("the target already has franchises or salespeople; refusing to copy into it")

    tenant_columns, person_columns = _columns(target_conn, "tenants"), _columns(target_conn, "vendedores")
    with psycopg.connect(source_dsn) as source:
        source.read_only = True
        with target_conn.cursor() as cur:
            cur.execute("DELETE FROM tenants WHERE slug = 'admin'")  # the seeded one; the source has its own
            tenants = _copy_rows(source, cur, "tenants", COPIED_TENANT_COLUMNS, tenant_columns)
            people = _copy_rows(source, cur, "vendedores", COPIED_SALESPERSON_COLUMNS, person_columns)
            for table in ("tenants", "vendedores"):
                cur.execute(f"SELECT setval(pg_get_serial_sequence('{table}', 'id'), GREATEST((SELECT max(id) FROM {table}), 1))")
            for number in owner_whatsapps:
                tail = re.sub(r"\D", "", number)[-10:]
                cur.execute(
                    "UPDATE vendedores SET es_dueno = TRUE WHERE right(regexp_replace(whatsapp, '\\D', '', 'g'), 10) = %s",
                    (tail,))
                if cur.rowcount != 1:
                    target_conn.rollback()
                    raise ProvisionError(f"the owner number {number} matched {cur.rowcount} salespeople; expected exactly 1")
            cur.execute("SELECT count(*) FROM vendedores WHERE whatsapp IS NULL OR whatsapp = ''")
            (without_number,) = cur.fetchone()
            cur.execute("SELECT count(*) FROM vendedores WHERE NOT activo")
            (inactive,) = cur.fetchone()
    target_conn.commit()
    return {"tenants": tenants, "salespeople": people, "without_whatsapp": without_number, "inactive": inactive}


def seed_sample_operations_for(conn, whatsapp: str) -> list[int]:
    """The three sample quotes for the franchise of an EXISTING salesperson (found by phone), owned by that person.
    Refuses if the franchise already has any operation, so running it twice can't duplicate them and it can never be
    added on top of real data."""
    tail = re.sub(r"\D", "", whatsapp)[-10:]
    with conn.cursor() as cur:
        cur.execute("SELECT tenant_id, id FROM vendedores WHERE right(regexp_replace(whatsapp, '\\D', '', 'g'), 10) = %s", (tail,))
        rows = cur.fetchall()
        if len(rows) != 1:
            raise ProvisionError(f"the number {whatsapp} matched {len(rows)} salespeople; expected exactly 1")
        tenant_id, salesperson_id = rows[0]
        cur.execute("SELECT count(*) FROM operations WHERE tenant_id = %s", (tenant_id,))
        (existing,) = cur.fetchone()
    if existing:
        raise ProvisionError(f"franchise {tenant_id} already has {existing} operation(s); refusing to add samples")
    return seed_sample_operations(conn, tenant_id, salesperson_id)
