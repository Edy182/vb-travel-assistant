import os
import json
from psycopg2 import pool
from werkzeug.security import generate_password_hash, check_password_hash

_pool = None


def init_db():
    global _pool
    url = os.getenv("DATABASE_URL") or os.getenv("DATABASE_PUBLIC_URL")
    if not url:
        raise RuntimeError("DATABASE_URL or DATABASE_PUBLIC_URL is required")
    url = url.replace("postgres://", "postgresql://", 1)
    _pool = pool.SimpleConnectionPool(1, 5, url)
    conn = _pool.getconn()
    try:
        with conn.cursor() as cur:
            # Tenants table
            cur.execute("""
                CREATE TABLE IF NOT EXISTS tenants (
                    id              SERIAL PRIMARY KEY,
                    slug            TEXT UNIQUE NOT NULL,
                    name            TEXT NOT NULL,
                    email           TEXT UNIQUE NOT NULL,
                    password_hash   TEXT NOT NULL,
                    twilio_account_sid  TEXT DEFAULT '',
                    twilio_auth_token   TEXT DEFAULT '',
                    twilio_phone        TEXT DEFAULT '',
                    travelinn_user      TEXT DEFAULT '',
                    travelinn_pass      TEXT DEFAULT '',
                    notify_numbers      TEXT DEFAULT '',
                    stripe_customer_id  TEXT DEFAULT '',
                    stripe_subscription_id TEXT DEFAULT '',
                    subscription_status TEXT DEFAULT 'inactive',
                    subscription_plan   TEXT DEFAULT '',
                    is_admin        BOOLEAN DEFAULT FALSE,
                    active          BOOLEAN DEFAULT TRUE,
                    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
                )
            """)
            # Conversations table
            cur.execute("""
                CREATE TABLE IF NOT EXISTS conversations (
                    session_id  TEXT PRIMARY KEY,
                    data        JSONB NOT NULL DEFAULT '{}',
                    tenant_id   INTEGER,
                    created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    updated_at  TIMESTAMPTZ NOT NULL DEFAULT NOW()
                )
            """)
            # Migration: add tenant_id column if missing
            cur.execute("""
                DO $$ BEGIN
                    ALTER TABLE conversations ADD COLUMN tenant_id INTEGER;
                EXCEPTION WHEN duplicate_column THEN NULL;
                END $$
            """)
            cur.execute("""
                CREATE INDEX IF NOT EXISTS idx_conversations_tenant
                ON conversations(tenant_id)
            """)
            # Migration: add stripe columns to tenants if missing
            for col, default in [
                ("stripe_customer_id", "''"),
                ("stripe_subscription_id", "''"),
                ("subscription_status", "'inactive'"),
                ("subscription_plan", "''"),
            ]:
                cur.execute(f"""
                    DO $$ BEGIN
                        ALTER TABLE tenants ADD COLUMN {col} TEXT DEFAULT {default};
                    EXCEPTION WHEN duplicate_column THEN NULL;
                    END $$
                """)
            # Migration: add auto_scrape_enabled flag for the supplier
            # browser-agent integration. Default false so the scraper
            # only runs for tenants that explicitly opt in via SQL or
            # the admin UI.
            cur.execute("""
                DO $$ BEGIN
                    ALTER TABLE tenants ADD COLUMN auto_scrape_enabled BOOLEAN DEFAULT FALSE;
                EXCEPTION WHEN duplicate_column THEN NULL;
                END $$
            """)
            # Migration: add tenant_id to error_log if missing
            cur.execute("""
                DO $$ BEGIN
                    ALTER TABLE error_log ADD COLUMN tenant_id INTEGER;
                EXCEPTION WHEN duplicate_column THEN NULL;
                END $$
            """)
            # Error log
            cur.execute("""
                CREATE TABLE IF NOT EXISTS error_log (
                    id          SERIAL PRIMARY KEY,
                    session_id  TEXT,
                    tenant_id   INTEGER REFERENCES tenants(id),
                    error_type  TEXT NOT NULL,
                    error_msg   TEXT,
                    context     JSONB DEFAULT '{}',
                    created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW()
                )
            """)
            # Seed admin tenant from env vars if no tenants exist
            cur.execute("SELECT COUNT(*) FROM tenants")
            if cur.fetchone()[0] == 0:
                admin_hash = generate_password_hash(
                    os.getenv("AGENT_PASSWORD", "admin123")
                )
                cur.execute("""
                    INSERT INTO tenants (slug, name, email, password_hash,
                        twilio_account_sid, twilio_auth_token, twilio_phone,
                        travelinn_user, travelinn_pass, is_admin)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, TRUE)
                """, (
                    "admin",
                    os.getenv("TENANT_NAME", "Admin"),
                    os.getenv("ADMIN_EMAIL", "admin@polaris.ai"),
                    admin_hash,
                    os.getenv("TWILIO_ACCOUNT_SID", ""),
                    os.getenv("TWILIO_AUTH_TOKEN", ""),
                    os.getenv("TWILIO_WHATSAPP_NUMBER", ""),
                    os.getenv("TRAVELINN_USER", ""),
                    os.getenv("TRAVELINN_PASS", ""),
                ))
                print("Seeded admin tenant from env vars")
            # Note: env vars are bootstrap-only. Once the admin tenant
            # exists, manage it through the admin UI. Re-syncing on every
            # boot would silently overwrite UI edits on each redeploy.
        conn.commit()
        print("Database: PostgreSQL (multi-tenant)")
    finally:
        _pool.putconn(conn)


# ═══════════════════════════════════
# TENANT OPERATIONS
# ═══════════════════════════════════

def create_tenant(slug, name, email, password, **kwargs):
    phone = kwargs.get("twilio_phone", "")
    if phone:
        existing = get_tenant_by_twilio_phone(phone)
        if existing:
            raise ValueError(f"Phone number {phone} is already used by tenant '{existing['name']}'")
    conn = _pool.getconn()
    try:
        with conn.cursor() as cur:
            cur.execute("""
                INSERT INTO tenants (slug, name, email, password_hash,
                    twilio_account_sid, twilio_auth_token, twilio_phone,
                    travelinn_user, travelinn_pass, notify_numbers, is_admin)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                RETURNING id
            """, (
                slug, name, email, generate_password_hash(password),
                kwargs.get("twilio_account_sid", ""),
                kwargs.get("twilio_auth_token", ""),
                kwargs.get("twilio_phone", ""),
                kwargs.get("travelinn_user", ""),
                kwargs.get("travelinn_pass", ""),
                kwargs.get("notify_numbers", ""),
                kwargs.get("is_admin", False),
            ))
            tenant_id = cur.fetchone()[0]
        conn.commit()
        return tenant_id
    finally:
        _pool.putconn(conn)


def get_tenant(tenant_id):
    conn = _pool.getconn()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM tenants WHERE id = %s AND active = TRUE", (tenant_id,))
            row = cur.fetchone()
            if not row:
                return None
            cols = [d[0] for d in cur.description]
            return dict(zip(cols, row))
    finally:
        _pool.putconn(conn)


def get_tenant_by_email(email):
    conn = _pool.getconn()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM tenants WHERE email = %s AND active = TRUE", (email,))
            row = cur.fetchone()
            if not row:
                return None
            cols = [d[0] for d in cur.description]
            return dict(zip(cols, row))
    finally:
        _pool.putconn(conn)


def get_tenant_by_twilio_phone(phone):
    conn = _pool.getconn()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM tenants WHERE twilio_phone = %s AND active = TRUE", (phone,))
            row = cur.fetchone()
            if not row:
                return None
            cols = [d[0] for d in cur.description]
            return dict(zip(cols, row))
    finally:
        _pool.putconn(conn)


def get_tenant_by_slug(slug):
    conn = _pool.getconn()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM tenants WHERE slug = %s AND active = TRUE", (slug,))
            row = cur.fetchone()
            if not row:
                return None
            cols = [d[0] for d in cur.description]
            return dict(zip(cols, row))
    finally:
        _pool.putconn(conn)


def list_tenants():
    conn = _pool.getconn()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT id, slug, name, email, is_admin, active, auto_scrape_enabled, created_at FROM tenants ORDER BY id")
            cols = [d[0] for d in cur.description]
            return [dict(zip(cols, row)) for row in cur.fetchall()]
    finally:
        _pool.putconn(conn)


def update_tenant(tenant_id, **fields):
    if "password" in fields:
        fields["password_hash"] = generate_password_hash(fields.pop("password"))
    # Enforce phone uniqueness: if changing twilio_phone, make sure no
    # other active tenant already has it.
    new_phone = fields.get("twilio_phone")
    if new_phone:
        existing = get_tenant_by_twilio_phone(new_phone)
        if existing and existing["id"] != tenant_id:
            raise ValueError(f"Phone number {new_phone} is already used by tenant '{existing['name']}'")
    allowed = ["name", "email", "password_hash", "twilio_account_sid", "twilio_auth_token",
               "twilio_phone", "travelinn_user", "travelinn_pass", "notify_numbers",
               "stripe_customer_id", "stripe_subscription_id", "subscription_status",
               "subscription_plan", "is_admin", "active", "slug", "auto_scrape_enabled"]
    updates = {k: v for k, v in fields.items() if k in allowed}
    if not updates:
        return
    conn = _pool.getconn()
    try:
        with conn.cursor() as cur:
            sets = ", ".join(f"{k} = %s" for k in updates)
            vals = list(updates.values()) + [tenant_id]
            cur.execute(f"UPDATE tenants SET {sets} WHERE id = %s", vals)
        conn.commit()
    finally:
        _pool.putconn(conn)


# ═══════════════════════════════════
# CONVERSATION OPERATIONS
# ═══════════════════════════════════

def load_conversation(session_id):
    conn = _pool.getconn()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT data FROM conversations WHERE session_id = %s", (session_id,))
            row = cur.fetchone()
            return row[0] if row else None
    finally:
        _pool.putconn(conn)


def save_conversation(session_id, convo, tenant_id=None):
    conn = _pool.getconn()
    try:
        with conn.cursor() as cur:
            if tenant_id is not None:
                cur.execute("""
                    INSERT INTO conversations (session_id, data, tenant_id)
                    VALUES (%s, %s, %s)
                    ON CONFLICT (session_id)
                    DO UPDATE SET data = EXCLUDED.data, updated_at = NOW()
                """, (session_id, json.dumps(convo), tenant_id))
            else:
                cur.execute("""
                    INSERT INTO conversations (session_id, data)
                    VALUES (%s, %s)
                    ON CONFLICT (session_id)
                    DO UPDATE SET data = EXCLUDED.data, updated_at = NOW()
                """, (session_id, json.dumps(convo)))
        conn.commit()
    finally:
        _pool.putconn(conn)


def load_all_conversations(tenant_id=None):
    conn = _pool.getconn()
    try:
        with conn.cursor() as cur:
            if tenant_id is not None:
                cur.execute("SELECT session_id, data FROM conversations WHERE tenant_id = %s", (tenant_id,))
            else:
                cur.execute("SELECT session_id, data FROM conversations")
            return {row[0]: row[1] for row in cur.fetchall()}
    finally:
        _pool.putconn(conn)


def get_conversation_tenant_id(session_id):
    """Get the tenant_id for a conversation."""
    conn = _pool.getconn()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT tenant_id FROM conversations WHERE session_id = %s", (session_id,))
            row = cur.fetchone()
            return row[0] if row else None
    finally:
        _pool.putconn(conn)


# ═══════════════════════════════════
# ERROR LOG
# ═══════════════════════════════════

def log_error(session_id, error_type, error_msg, context=None, tenant_id=None):
    conn = _pool.getconn()
    try:
        with conn.cursor() as cur:
            cur.execute("""
                INSERT INTO error_log (session_id, tenant_id, error_type, error_msg, context)
                VALUES (%s, %s, %s, %s, %s)
            """, (session_id, tenant_id, error_type, str(error_msg), json.dumps(context or {})))
        conn.commit()
    finally:
        _pool.putconn(conn)


def load_errors(limit=50, tenant_id=None):
    conn = _pool.getconn()
    try:
        with conn.cursor() as cur:
            if tenant_id is not None:
                cur.execute("""
                    SELECT id, session_id, error_type, error_msg, context, created_at
                    FROM error_log WHERE tenant_id = %s
                    ORDER BY created_at DESC LIMIT %s
                """, (tenant_id, limit))
            else:
                cur.execute("""
                    SELECT id, session_id, error_type, error_msg, context, created_at
                    FROM error_log ORDER BY created_at DESC LIMIT %s
                """, (limit,))
            return [{"id": r[0], "session_id": r[1], "error_type": r[2],
                     "error_msg": r[3], "context": r[4],
                     "created_at": r[5].isoformat() if r[5] else None}
                    for r in cur.fetchall()]
    finally:
        _pool.putconn(conn)


def delete_conversation(session_id):
    conn = _pool.getconn()
    try:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM conversations WHERE session_id = %s", (session_id,))
        conn.commit()
    finally:
        _pool.putconn(conn)
