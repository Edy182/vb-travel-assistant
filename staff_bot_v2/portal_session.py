# -*- coding: utf-8 -*-
"""The person's signed-in session of the portal, kept on the server ONLY ENCRYPTED, so that a browser in a server can run a search in it (Edgar, 2026-10-31: the browser the portal already knows lets them in, and
the session is handed to the server from there; whether the portal accepts it from another network is what the first test measures).

A session cookie is as good as the password: it is encrypted with a key that lives in the environment (`PORTAL_SESSION_KEY`, a Fernet key the owner generates and sets himself), never written to a log or to the
jobs table (the job's result keeps only how many cookies were saved), and never read back to the chat. Without the key nothing is stored."""
from __future__ import annotations

import json
import os
import re
from datetime import datetime, timedelta, timezone

from psycopg.types.json import Jsonb  # noqa: F401  (kept for symmetry with the other modules)

KEY_ENV = "PORTAL_SESSION_KEY"
MAX_COOKIES = 80
SAME_SITE = ("Strict", "Lax", "None", "no_restriction", "lax", "strict", "unspecified")


class SessionKeyMissing(RuntimeError):
    """`PORTAL_SESSION_KEY` is not set (or is not a Fernet key): nothing is stored."""


def _fernet():
    from cryptography.fernet import Fernet
    key = os.environ.get(KEY_ENV, "")
    try:
        return Fernet(key.encode())
    except Exception as error:   # noqa: BLE001
        raise SessionKeyMissing(f"{KEY_ENV} is missing or is not a Fernet key") from error


def clean_probe(raw) -> dict | None:
    """The report of what a browser's cookie API gave the extension (names and flags, NEVER values), bounded and text only: Orion's hand-over came with 3 cookies and none of the sign-in (2026-11-01), and this
    is how the cause is read. `None` when the extension sent none."""
    if not isinstance(raw, dict):
        return None
    cookies = []
    for c in (raw.get("cookies") if isinstance(raw.get("cookies"), list) else [])[:200]:
        if isinstance(c, dict) and isinstance(c.get("n"), str):
            cookies.append({"how": str(c.get("how"))[:12], "n": c["n"][:64], "d": str(c.get("d") or "")[:80], "h": c.get("h") is True, "s": c.get("s") is True})
    return {"ua": str(raw.get("ua") or "")[:160], "stores": raw.get("stores") if isinstance(raw.get("stores"), int) and not isinstance(raw.get("stores"), bool) else None, "cookies": cookies}


def clean_cookies(raw) -> list[dict]:
    """The cookies the browser sent, rebuilt field by field: only what a browser needs to replay them, bounded, text only."""
    if not isinstance(raw, list) or not 1 <= len(raw) <= MAX_COOKIES:
        raise ValueError("cookies")
    out = []
    for c in raw:
        if not isinstance(c, dict):
            raise ValueError("cookie")
        name, value, domain, path = c.get("name"), c.get("value"), c.get("domain"), c.get("path", "/")
        if not (isinstance(name, str) and 1 <= len(name) <= 128 and isinstance(value, str) and len(value) <= 4096 and isinstance(domain, str) and re.fullmatch(r"\.?[a-z0-9.-]{3,120}", domain)
                and domain.rstrip(".").endswith("e-agencias.com") and isinstance(path, str) and 1 <= len(path) <= 200):
            raise ValueError("cookie")
        cookie = {"name": name, "value": value, "domain": domain, "path": path, "secure": c.get("secure") is True, "httpOnly": c.get("httpOnly") is True}
        expires = c.get("expirationDate", c.get("expires"))
        if isinstance(expires, (int, float)) and not isinstance(expires, bool) and expires > 0:
            cookie["expires"] = float(expires)
        same = c.get("sameSite")
        if same in SAME_SITE:
            cookie["sameSite"] = {"no_restriction": "None", "lax": "Lax", "strict": "Strict", "unspecified": "Lax"}.get(same, same)
        out.append(cookie)
    return out


def store(cur, tenant_id: int, person_id: int, host: str, cookies: list[dict], *, now: datetime | None = None) -> int:
    """Encrypts and keeps the session (one per person and portal; a new one replaces it). Returns how many cookies. Raises `SessionKeyMissing` without a key."""
    blob = _fernet().encrypt(json.dumps(cookies, separators=(",", ":")).encode()).decode()
    now = now or datetime.now(timezone.utc)
    cur.execute("""INSERT INTO portal_sessions (tenant_id, vendedor_id, portal_host, blob, created_at, expires_at) VALUES (%s, %s, %s, %s, %s, %s)
                   ON CONFLICT (tenant_id, vendedor_id, portal_host) DO UPDATE SET blob = EXCLUDED.blob, created_at = EXCLUDED.created_at, expires_at = EXCLUDED.expires_at""",
                (tenant_id, person_id, host, blob, now, now + timedelta(days=3)))
    return len(cookies)


def load(cur, tenant_id: int, person_id: int, host: str, *, now: datetime | None = None) -> list[dict] | None:
    """The person's saved session decrypted, or None when there is none or it is older than three days. For the server's own browser: never sent to the chat."""
    cur.execute("SELECT blob, expires_at FROM portal_sessions WHERE tenant_id = %s AND vendedor_id = %s AND portal_host = %s", (tenant_id, person_id, host))
    row = cur.fetchone()
    if row is None or row[1] <= (now or datetime.now(timezone.utc)):
        return None
    return json.loads(_fernet().decrypt(row[0].encode()).decode())


def fragment(job_id: int, token: str, base_url: str, *, now: datetime | None = None, ttl: timedelta = timedelta(hours=6), searching: bool = False) -> str:
    """The payload the link carries (after `#v=`): who may post it, where, and until when. The extension recognises it by `mode: session`. `search`: a search is waiting for this session, so the page says it is searching."""
    import base64
    payload = {"mode": "session", "job": job_id, "token": token, "exp": int(((now or datetime.now(timezone.utc)) + ttl).timestamp()), "callback": f"{base_url.rstrip('/')}/api/portal-quotes/{job_id}/results"}
    if searching:
        payload["search"] = True
    return base64.urlsafe_b64encode(json.dumps(payload, separators=(",", ":")).encode()).decode().rstrip("=")
