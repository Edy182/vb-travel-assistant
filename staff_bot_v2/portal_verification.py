# -*- coding: utf-8 -*-
"""The verification code a portal e-mails to the owner when it sees a login from a new place (Travel Inn, 2026-11-03: «Verification code required»), collected from the person on WhatsApp (Edgar: «ese código lo iba a
recoger Voyage desde WhatsApp pidiéndoselo al usuario»).

`ask` is called by the scraper's thread while the server's browser waits on the portal's code page: it writes a row, sends the person ONE message and polls for the answer. `receive` is called by the inbound
message handler (`understand.shortcuts_node`) BEFORE any model: a message that is only 4 to 8 digits, from a person with a code waiting, is the code. The model never sees the code and the code never goes to a log.
HEURISTIC (named): the wait (`WAIT_SECONDS`, 600) is a guess at how long a person takes to read their e-mail (Edgar took 6 minutes on 2026-11-02, with 2.5 allowed: «que sí se espere al código»); past it the search goes on without that platform."""
from __future__ import annotations

import re
import time
from datetime import datetime, timedelta, timezone

from staff_bot_v2 import outbound

CODE = re.compile(r"^\s*(\d{4,8})\s*$")
WAIT_SECONDS = 600
POLL_SECONDS = 3.0


def receive(conn, tenant_id: int, person_id: int, text: str | None) -> bool:
    """True when `text` is the code a portal was waiting for from this person (and keeps it for the waiting thread). Any other message, or no code waiting, is False and touches nothing."""
    if not CODE.match(text or ""):
        return False
    code = CODE.match(text).group(1)
    try:
        with conn.cursor() as cur:
            cur.execute("""UPDATE portal_verifications SET code = %s, status = 'received'
                           WHERE id = (SELECT id FROM portal_verifications WHERE tenant_id = %s AND vendedor_id = %s AND status = 'waiting' AND expires_at > now() ORDER BY id DESC LIMIT 1)
                           RETURNING id""", (code, tenant_id, person_id))
            found = cur.fetchone()
        conn.commit()
        return found is not None
    except Exception:   # noqa: BLE001  a message must never fail because of this check
        conn.rollback()
        return False


def ask(connect, tenant_id: int, person_id: int, portal: str, *, number: str | None, seconds: float = WAIT_SECONDS, poll: float = POLL_SECONDS, sleep=time.sleep, clock=time.monotonic) -> str | None:
    """Asks the person for the code and waits for it: the code, or None when nobody answered in `seconds` (or there is no number to ask). `connect` gives a fresh connection (the caller is a worker thread)."""
    if not number:
        return None
    with connect() as conn:
        with conn.cursor() as cur:
            cur.execute("INSERT INTO portal_verifications (tenant_id, vendedor_id, portal, expires_at) VALUES (%s, %s, %s, %s) RETURNING id",
                        (tenant_id, person_id, portal, datetime.now(timezone.utc) + timedelta(seconds=seconds + 30)))
            row_id = cur.fetchone()[0]
        conn.commit()
        outbound.enqueue_message(conn, tenant_id, person_id, number, "text", {"body": f"{portal} te mandó un código por correo. Escríbelo aquí para seguir con tu búsqueda."}, sort_order=0, idempotency_key=f"verification:{row_id}")
        deadline = clock() + seconds
        code = None
        while True:
            with conn.cursor() as cur:
                cur.execute("SELECT status, code FROM portal_verifications WHERE id = %s AND tenant_id = %s", (row_id, tenant_id))
                status, found = cur.fetchone()
            conn.commit()
            if status == "received" and found:
                code = found
                break
            if clock() >= deadline:
                break
            sleep(poll)
        with conn.cursor() as cur:   # the code is not kept: used, or expired
            cur.execute("UPDATE portal_verifications SET code = NULL, status = CASE WHEN %s THEN status ELSE 'expired' END WHERE id = %s AND tenant_id = %s", (code is not None, row_id, tenant_id))
        conn.commit()
    return code
