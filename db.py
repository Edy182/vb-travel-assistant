import os
import json
from psycopg2 import pool

_pool = None
_in_memory = {}


def init_db():
    global _pool
    url = os.getenv("DATABASE_URL")
    if not url:
        print("WARNING: DATABASE_URL not set, using in-memory storage")
        return
    url = url.replace("postgres://", "postgresql://", 1)
    _pool = pool.SimpleConnectionPool(1, 5, url)
    conn = _pool.getconn()
    try:
        with conn.cursor() as cur:
            cur.execute("""
                CREATE TABLE IF NOT EXISTS conversations (
                    session_id  TEXT PRIMARY KEY,
                    data        JSONB NOT NULL DEFAULT '{}',
                    created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    updated_at  TIMESTAMPTZ NOT NULL DEFAULT NOW()
                )
            """)
        conn.commit()
    finally:
        _pool.putconn(conn)


def load_conversation(session_id):
    if _pool is None:
        return _in_memory.get(session_id)
    conn = _pool.getconn()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT data FROM conversations WHERE session_id = %s", (session_id,))
            row = cur.fetchone()
            return row[0] if row else None
    finally:
        _pool.putconn(conn)


def save_conversation(session_id, convo):
    if _pool is None:
        _in_memory[session_id] = convo
        return
    conn = _pool.getconn()
    try:
        with conn.cursor() as cur:
            cur.execute("""
                INSERT INTO conversations (session_id, data)
                VALUES (%s, %s)
                ON CONFLICT (session_id)
                DO UPDATE SET data = EXCLUDED.data, updated_at = NOW()
            """, (session_id, json.dumps(convo)))
        conn.commit()
    finally:
        _pool.putconn(conn)


def load_all_conversations():
    if _pool is None:
        return dict(_in_memory)
    conn = _pool.getconn()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT session_id, data FROM conversations")
            return {row[0]: row[1] for row in cur.fetchall()}
    finally:
        _pool.putconn(conn)
