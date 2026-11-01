# -*- coding: utf-8 -*-
"""A search made by the SERVER'S browser when the person has a saved portal session (Edgar, 2026-11-01: «Wow sí»): the bot answers «estoy buscando», the worker runs the search in the background and the answer reaches the
person on WhatsApp exactly as when their own browser did it (the options with their photos, the buttons, the quotations made ahead). Without a session, without the keys, or when anything fails, the person gets the link of
the extension as before: this path is an addition, never a replacement.

The runner (`portal_runner`) returns the SAME payload the extension posts, and `portal_quotes.receive_result` receives it as the extension's: only the version it is told is `server` (which skips the old-extension notes). The
quotations made ahead (`followups`) are made here too, in the same browser session, one after the other. Nothing is bought: the closed list of buttons is the extension's."""
from __future__ import annotations

import base64
import json
import logging
import os
import threading

import psycopg

from staff_bot_v2 import outbound, person_numbers, portal_quotes, portal_runner, portal_session

log = logging.getLogger(__name__)
_SLOTS = threading.Semaphore(1)   # HEURISTIC: one server run at a time (Steel's Hobby plan; the worker answers the other people meanwhile); what would replace it: the plan's measured concurrency
MAX_QUOTATIONS = 6


class Fallback(Exception):
    """The server could not do it: the person is given the extension's link instead (the text says why)."""


def can_run(conn, tenant_id: int, person_id: int, host: str) -> bool:
    """A saved, readable session and the browser's key: the only case in which the bot searches by itself. Never raises: any doubt is «no»."""
    if not os.environ.get("STEEL_API_KEY"):
        return False
    try:
        with conn.cursor() as cur:
            return portal_session.load(cur, tenant_id, person_id, host) is not None
    except Exception:   # noqa: BLE001  no key, a damaged blob, a table that is not there yet
        conn.rollback()
        return False


def start(job_id: int, token: str, request: dict, tenant_id: int, person_id: int, host: str, base_url: str) -> threading.Thread:
    """Runs the search in the background and returns at once (the turn that asked answers «estoy buscando» without waiting)."""
    thread = threading.Thread(target=run, args=(job_id, token, request, tenant_id, person_id, host, base_url), daemon=True, name=f"portal-server-run-{job_id}")
    thread.start()
    return thread


def _decode(fragment: str) -> dict | None:
    try:
        return json.loads(base64.urlsafe_b64decode(fragment + "=" * (-len(fragment) % 4)))
    except Exception:   # noqa: BLE001
        return None


def _fallback(conn, tenant_id: int, person_id: int, job_id: int, token: str, request: dict, host: str, base_url: str, why: str) -> None:
    """The person is told the server could not and gets the link of the extension for the SAME job (still open)."""
    with conn.cursor() as cur:
        number = person_numbers.reply_number(cur, tenant_id, person_id)
        if not number:
            cur.execute("SELECT whatsapp FROM vendedores WHERE id = %s AND tenant_id = %s", (person_id, tenant_id))
            found = cur.fetchone()
            number = found[0] if found else None
    if not number:
        return
    link = portal_quotes.build_open_link(host, job_id, token, request, base_url)
    outbound.enqueue_message(conn, tenant_id, person_id, number, "text", {"body": f"No pude hacer la búsqueda desde el servidor ({why}). Sigue el enlace para buscar en HotelDO:\n{link}"}, sort_order=0, idempotency_key=f"portal_server_fallback:{job_id}")


def run(job_id: int, token: str, request: dict, tenant_id: int, person_id: int, host: str, base_url: str, *, connect=None, pages=None, runner_factory=None) -> None:
    """The background run. `connect`, `pages` (a context manager giving the browser page) and `runner_factory` are injected by the tests; production uses the database, Steel and the real runner."""
    connect = connect or (lambda: psycopg.connect(os.environ.get("DATABASE_URL") or os.environ["DATABASE_PUBLIC_URL"]))
    pages = pages or portal_runner.steel_page
    runner_factory = runner_factory or (lambda page, origin: portal_runner.Runner(page, origin))
    with _SLOTS, connect() as conn:
        received = False   # once the search itself was received, the person has its answer: a later failure is the quotations' own
        try:
            with conn.cursor() as cur:
                cookies = portal_session.load(cur, tenant_id, person_id, host)
            if not cookies:
                raise Fallback("tu sesión de HotelDO venció o no está guardada")
            with pages(cookies) as page:
                runner = runner_factory(page, f"https://{host}")
                payload = runner.search(request)
                if not payload.get("ok") and runner.on_login_page():
                    with conn.cursor() as cur:   # the portal sent the server's browser to its sign-in page: the saved session is no good any more
                        cur.execute("DELETE FROM portal_sessions WHERE tenant_id = %s AND vendedor_id = %s AND portal_host = %s", (tenant_id, person_id, host))
                    conn.commit()
                    raise Fallback("tu sesión de HotelDO venció")
                reply = portal_quotes.receive_result(conn, job_id, token, payload, base_url=base_url, extension_version="server")
                received = True
                queue = list(reply.get("followups") or [])
                made = 0
                while queue and made < MAX_QUOTATIONS:
                    made += 1
                    quote = _decode(queue.pop(0))
                    if not quote or quote.get("mode") != "quote":
                        continue
                    result = runner.quote({**quote, "portal_query": quote.get("query") or {}, "flight_query": request.get("flight_query") or {}})
                    again = portal_quotes.receive_result(conn, quote["job"], quote["token"], result, base_url=base_url, extension_version="server")
                    queue += list(again.get("followups") or [])   # a try again the server asks for after a failure
        except Fallback as why:
            conn.rollback()
            _fallback(conn, tenant_id, person_id, job_id, token, request, host, base_url, str(why))
        except Exception as error:   # noqa: BLE001  never lose the person's request: the extension's link is the way out
            log.exception("the server-browser run of job %s failed", job_id)
            try:
                conn.rollback()
            except Exception:   # noqa: BLE001
                pass
            if not received:
                _fallback(conn, tenant_id, person_id, job_id, token, request, host, base_url, "el navegador del servidor falló")
