# -*- coding: utf-8 -*-
"""A search made by the SERVER'S browser (Edgar, 2026-11-01: «Wow sí»; and the same night: «no quiero respaldo»): the bot answers «estoy buscando», the worker runs the search in the background and the answer reaches the
person on WhatsApp exactly as when their own browser did it (the options with their photos, the buttons, the quotations made ahead). There is NO search link any more: without a saved session, or when the portal no
longer accepts it, the person gets ONE link, the one that saves their session again, and the search they asked for is waiting inside that session job (`pending`): when the session arrives, `launch_pending` starts it
by itself. When the server's browser fails for any other reason the person is told to ask again in a few minutes.

The runner (`portal_runner`) returns the SAME payload the extension posts, and `portal_quotes.receive_result` receives it as the extension's: only the version it is told is `server` (which skips the old-extension notes). The
quotations made ahead (`followups`) are made here too, in the same browser session, one after the other. Nothing is bought: the closed list of buttons is the extension's."""
from __future__ import annotations

import base64
import json
import logging
import os
import threading

import psycopg
from psycopg.types.json import Jsonb

from staff_bot_v2 import outbound, person_numbers, portal_platforms, portal_quotes, portal_runner, portal_session

log = logging.getLogger(__name__)
_SLOTS = threading.Semaphore(1)   # HEURISTIC: one server run at a time (Steel's Hobby plan; the worker answers the other people meanwhile); what would replace it: the plan's measured concurrency
MAX_QUOTATIONS = 6


class Fallback(Exception):
    """The server could not do it. `session`: the cause is the person's session (not saved, or the portal does not accept it any more): they are asked to save it again; otherwise they are told to try later."""
    def __init__(self, why: str = "", *, session: bool = False):
        super().__init__(why)
        self.session = session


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


ASK_FOR_SESSION = "Para buscar abre este enlace:"
NOT_NOW = "No pude buscar en HotelDO ahora. Pídemelo otra vez en unos minutos."
PENDING_KEYS_OUT = ("portal_host",)   # the host travels beside the pending search, not inside it


def ask_for_session(conn, tenant_id: int, person_id: int, host: str, base_url: str, pending: dict) -> str:
    """The link that saves the person's session, with the search they asked for waiting inside the job: `launch_pending` starts it when the session arrives. Returns the short link."""
    waiting = {k: v for k, v in pending.items() if k not in PENDING_KEYS_OUT}
    job_id, token = portal_quotes.create_job(conn, tenant_id, person_id, {"mode": "session", "portal_host": host, "pending": waiting})
    return portal_quotes.build_open_link(host, job_id, token, {}, base_url)


def _number_of(conn, tenant_id: int, person_id: int):
    with conn.cursor() as cur:
        number = person_numbers.reply_number(cur, tenant_id, person_id)
        if not number:
            cur.execute("SELECT whatsapp FROM vendedores WHERE id = %s AND tenant_id = %s", (person_id, tenant_id))
            found = cur.fetchone()
            number = found[0] if found else None
    return number


def _give_up(conn, tenant_id: int, person_id: int, job_id: int, request: dict, host: str, base_url: str, why: Fallback) -> None:
    """The search could not be made: the job is closed (it must not stay open), and the person gets the link that saves the session again (their session is the cause) or is told to try later. Never a search link."""
    with conn.cursor() as cur:
        cur.execute("UPDATE portal_quote_jobs SET status = 'failed' WHERE id = %s AND tenant_id = %s AND status = 'link_sent'", (job_id, tenant_id))
    conn.commit()
    number = _number_of(conn, tenant_id, person_id)
    if not number:
        return
    if why.session:
        link = ask_for_session(conn, tenant_id, person_id, host, base_url, request)
        body = f"{ASK_FOR_SESSION}\n{link}"
    else:
        body = NOT_NOW
    outbound.enqueue_message(conn, tenant_id, person_id, number, "text", {"body": body}, sort_order=0, idempotency_key=f"portal_server_fallback:{job_id}")


def launch_pending(conn, base_url: str, *, starter=None) -> int:
    """Starts the searches that were waiting for a session: a session job that was received, carries `pending` and was not launched yet (and is not older than half an hour: the person asked a while ago).
    Marks it before it starts, so two ticks (or two workers) never run it twice. Returns how many were started."""
    starter = starter or start
    with conn.cursor() as cur:
        cur.execute("""SELECT id, tenant_id, vendedor_id, request FROM portal_quote_jobs
                       WHERE request->>'mode' = 'session' AND status = 'received' AND request ? 'pending' AND NOT (request ? 'launched') AND received_at > now() - interval '30 minutes'
                       ORDER BY id FOR UPDATE SKIP LOCKED""")
        rows = cur.fetchall()
        for job_id, tenant_of_job, _person, _request in rows:
            cur.execute("UPDATE portal_quote_jobs SET request = request || %s WHERE id = %s AND tenant_id = %s", (Jsonb({"launched": True}), job_id, tenant_of_job))
    conn.commit()
    started = 0
    for _job, tenant_id, person_id, request in rows:
        host = request.get("portal_host")
        if not (isinstance(host, str) and can_run(conn, tenant_id, person_id, host)):
            continue
        search = {**request["pending"], "portal_host": host}
        try:
            job_id, token = portal_quotes.create_job(conn, tenant_id, person_id, search)
        except portal_quotes.PortalQuoteError:
            continue
        starter(job_id, token, search, tenant_id, person_id, host, base_url)
        started += 1
    return started


def launch_forever(connect, base_url: str, stop, every: float = 5.0) -> None:
    """The worker's loop for `launch_pending`: a failed tick is logged and tried again; it never stops the worker."""
    while not stop.wait(every):
        try:
            with connect() as conn:
                launch_pending(conn, base_url)
        except Exception:   # noqa: BLE001
            log.exception("portal_server_run: the tick that starts the waiting searches failed")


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
                raise Fallback("no session", session=True)
            others_run = portal_platforms.start_others(request, context={"tenant_id": tenant_id, "person_id": person_id, "number": _number_of(conn, tenant_id, person_id)})   # Travel Inn and Xiinbal, when set up, search AT THE SAME TIME
            conn.commit()   # no transaction stays open while the browsers work (it was open for 12 minutes on 2026-11-02)
            with pages(cookies) as page:
                runner = runner_factory(page, f"https://{host}")
                payload = runner.search(request)
                if not payload.get("ok") and runner.on_login_page():
                    with conn.cursor() as cur:   # the portal sent the server's browser to its sign-in page: the saved session is no good any more
                        cur.execute("DELETE FROM portal_sessions WHERE tenant_id = %s AND vendedor_id = %s AND portal_host = %s", (tenant_id, person_id, host))
                    conn.commit()
                    raise Fallback("session refused", session=True)
                if payload.get("ok") and others_run is not None:
                    others = others_run.result()   # waits for the others (each has its own limit; Travel Inn waits for the person's code)
                    payload = {**payload, "multi": True, **({"others": others} if others else {}), **({"missing": others_run.missing()} if others_run.missing() else {})}   # a search made in several platforms is a multi-platform answer even if only HotelDO's came back: no pictures, no HotelDO links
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
            _give_up(conn, tenant_id, person_id, job_id, request, host, base_url, why)
        except Exception as error:   # noqa: BLE001  never lose the person's request: the extension's link is the way out
            log.exception("the server-browser run of job %s failed", job_id)
            try:
                conn.rollback()
            except Exception:   # noqa: BLE001
                pass
            if not received:
                _give_up(conn, tenant_id, person_id, job_id, request, host, base_url, Fallback("browser failed"))
