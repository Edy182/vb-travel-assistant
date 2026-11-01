# -*- coding: utf-8 -*-
"""HotelDO's quotation of the three options of every search, made ahead and kept for a while (document 55; Edgar, 2026-10-30).

When the browser posts the result of a search (hotels, packages or flights), the server answers with the one-tap links of the quotations of its three options (`followups`). The extension walks them one after the
other in the same tab, after the options were already sent, and posts each quotation's address to its own job: those jobs are TEMPORARY (the same six hours as a result), they send the person nothing, and they do not
count against the person's open links. When the person later asks for the link of one of the three, the quotation is already there and is sent at once (`ready`); for any other option, or when the quotation did not
finish, the one-tap link is sent as before. Saving the quotation the person chooses in the CRM is a later step and not built here.

It is best effort: anything that fails here is logged and the search result is received all the same.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

from staff_bot_v2 import portal_flights, portal_packages, portal_quotes  # noqa: F401  (portal_flights: the flight picks `flight_quote_request` reads)

log = logging.getLogger(__name__)

TOP = 3   # the options of every answer (cheapest, best, most commission): the ones the person receives first
PENDING_WAIT = timedelta(minutes=10)   # HEURISTIC, not measured: a quotation made ahead is «being prepared» for this long after its job was made (the three walks are estimated at 2 to 3 minutes); after it the browser is taken as not having done it and the one-tap link is sent
_SAME_TRIP = ("destination", "origin", "checkIn", "checkOut", "adults", "childAges")


def _picks(mode: str):
    if mode == "hotels":
        return lambda conn, tenant, person, n, now: portal_packages.hotel_quote_request(conn, tenant, person, n, now=now)
    if mode == "packages":
        return lambda conn, tenant, person, n, now: portal_packages.quote_request(conn, tenant, person, n, now=now)
    if mode == "flights":
        return lambda conn, tenant, person, n, now: portal_quotes.flight_quote_request(conn, tenant, person, n, now=now)
    return None


def followups(conn, tenant_id: int, person_id: int, search: dict, base_url: str, *, search_job: int, now: datetime | None = None) -> list[str]:
    """The long-link payloads (the fragment after `#v=`) of the quotation jobs of the search's top options, made now; `[]` when there is nothing to quote or anything fails."""
    try:
        pick = _picks(search.get("mode"))
        host = search.get("portal_host") or portal_quotes.hotel_portal_host(conn, tenant_id)
        if pick is None or not host:
            return []
        now = now or datetime.now(timezone.utc)
        agent = portal_quotes.agent_data(conn, tenant_id, person_id)
        out = []
        for number in range(1, TOP + 1):
            request, problem = pick(conn, tenant_id, person_id, number, now)
            if request is None:
                break   # the answer had fewer options than three, or none to quote
            request["portal_host"] = host
            request["quote"]["agent"] = agent
            request["prefetch"] = {"search": search_job, "number": number}   # not a link the person was sent: it is not counted as one and its result is not written to them
            job_id, token = portal_quotes.create_job(conn, tenant_id, person_id, request, now=now)
            out.append(portal_quotes.build_link(host, job_id, token, request, base_url, now=now).split("#v=", 1)[1])
        return out
    except Exception:   # noqa: BLE001  best effort: the person already has the options
        log.exception("could not prepare the quotations of the top options")
        try:
            conn.rollback()
        except Exception:   # noqa: BLE001
            pass
        return []


def _same(made: dict, wanted: dict) -> bool:
    """The quotation `made` is the one `wanted` asks for: the same trip and the same option (hotel, flights, price), whatever the agent's data."""
    if any(made.get(key) != wanted.get(key) for key in _SAME_TRIP):
        return False
    strip = lambda q: {k: v for k, v in (q or {}).items() if k != "agent"}   # noqa: E731
    return strip(made.get("quote")) == strip(wanted.get("quote"))


def ready(conn, tenant_id: int, person_id: int, wanted: dict, *, now: datetime | None = None) -> str | None:
    """The message with the quotation that is already made for `wanted` (a quote request of one option), or None. Looking at what the option IS, not at its number, so a list narrowed by filters
    (which renumbers the options) never gets another option's quotation."""
    now = now or datetime.now(timezone.utc)
    with conn.cursor() as cur:
        cur.execute("SELECT request, result FROM portal_quote_jobs WHERE tenant_id = %s AND vendedor_id = %s AND status = 'received' AND received_at > %s AND request->>'mode' = 'quote' AND request->'prefetch' IS NOT NULL "
                    "ORDER BY received_at DESC, id DESC LIMIT 12", (tenant_id, person_id, now - portal_quotes.RESULT_FRESH))
        rows = cur.fetchall()
    for request, result in rows:
        if result.get("ok") and result.get("quote") and _same(request, wanted):
            return portal_quotes.MESSAGE_BREAK.join(portal_quotes.render_quote(request, result))
    return None


MAX_ATTEMPTS = 2   # a quotation made ahead that fails is made once more by the same browser before giving up (named: unmeasured, two tries)


def option_state(conn, tenant_id: int, person_id: int, wanted: dict, *, now: datetime | None = None) -> tuple[str, str | None]:
    """What the quotation of `wanted` (one option) is: `("ready", message)`, `("pending", None)` (its job is open and recent: the person is told it will arrive by itself, and the job is marked so that its result is
    written to them when it comes), `("failed", detail)` (it was tried and could not be made, or it never started: a link to tap is NOT the answer, the extension of the person is the one that makes it) or
    `("none", None)` (no quotation was ever asked for that option: it is not one of the top options, or the extension is old). Edgar, 2026-10-31: for the top options the person gets the quotation or a promise, never a link."""
    now = now or datetime.now(timezone.utc)
    made = ready(conn, tenant_id, person_id, wanted, now=now)
    if made:
        return "ready", made
    with conn.cursor() as cur:
        cur.execute("SELECT id, request, status, result, created_at, expires_at FROM portal_quote_jobs WHERE tenant_id = %s AND vendedor_id = %s AND request->>'mode' = 'quote' AND request->'prefetch' IS NOT NULL "
                    "AND created_at > %s ORDER BY id DESC LIMIT 12", (tenant_id, person_id, now - portal_quotes.RESULT_FRESH))
        rows = [row for row in cur.fetchall() if _same(row[1], wanted)]
        if not rows:
            conn.commit()
            return "none", None
        job_id, request, status, result, created_at, expires_at = rows[0]   # the newest try of that option
        if status == "link_sent" and expires_at > now and created_at > now - PENDING_WAIT:
            cur.execute("UPDATE portal_quote_jobs SET request = request || '{\"notify\": true}'::jsonb WHERE id = %s AND tenant_id = %s AND status = 'link_sent'", (job_id, tenant_id))
            marked = cur.rowcount == 1   # false: its result came between the look and the mark, and the caller looks again
            conn.commit()
            return ("pending", None) if marked else option_state(conn, tenant_id, person_id, wanted, now=now)
        conn.commit()
        return "failed", (result or {}).get("detail") or None


def retry(conn, tenant_id: int, person_id: int, request: dict, base_url: str | None, *, now: datetime | None = None) -> str | None:
    """A quotation made ahead failed: the payload of its next try (same option, `notify` kept), for the browser that is making them to do next, or None when it has already been tried `MAX_ATTEMPTS` times."""
    attempt = (request.get("prefetch") or {}).get("attempt", 1)
    host = request.get("portal_host")
    if not base_url or not host or attempt >= MAX_ATTEMPTS:
        return None
    again = {**request, "prefetch": {**request["prefetch"], "attempt": attempt + 1}}
    try:
        job_id, token = portal_quotes.create_job(conn, tenant_id, person_id, again, now=now)
    except portal_quotes.PortalQuoteError:
        return None
    return portal_quotes.build_link(host, job_id, token, again, base_url, now=now).split("#v=", 1)[1]


class Said(str):
    """A message of `quote_message` that knows whether it says the quotation could not be made (then the person is also given the text for their client, so they are never left with nothing to forward)."""
    failed = False


def failure_text(wanted: dict, detail: str | None) -> "Said":
    what = "del vuelo" if wanted["quote"].get("flightOnly") else "de este hotel" if wanted["quote"].get("hotelOnly") else "de este paquete"
    said = Said(f"No pude armar la cotización de HotelDO {what}." + (f" Lo que vi: {detail}." if detail else "") + " Pídeme la búsqueda otra vez.")
    said.failed = True
    return said


def quote_message(conn, tenant_id: int, person_id: int, find, base_url: str) -> tuple[str | None, tuple[str, str] | None]:
    """The message that answers «the link of this option»: the quotation made ahead when it is ready, «being prepared» when it is (it arrives by itself), else the one-tap link that makes HotelDO create it (document 55).
    `find()` gives the option's quote request, or `(None, reason)`. `(text, None)` or `(None, (code, detail))` with code `no_pick` (detail: the reason of `find`), `no_host` or `refused` (detail: what to tell). The code,
    not the model, decides which of the three: the typed ask and the tap of a button both come here."""
    request, problem = find()
    if request is None:
        return None, ("no_pick", problem)
    state, info = option_state(conn, tenant_id, person_id, request)
    if state == "ready":
        return info, None   # one of the top options whose quotation was made ahead: it is sent at once, no link to tap
    if state == "pending":
        kind = "del vuelo" if request["quote"].get("flightOnly") else "de este hotel" if request["quote"].get("hotelOnly") else "de este paquete"
        return f"Ya estoy preparando la cotización de HotelDO {kind}. Te la mando por aquí en cuanto esté lista.", None   # no link to tap meanwhile: it would take the browser away from the quotations it is making
    if state == "failed":
        return failure_text(request, info), None   # tried and could not be made: said, never a link (it is the person's extension that makes them)
    host = portal_quotes.hotel_portal_host(conn, tenant_id)
    if host is None:
        return None, ("no_host", "")
    request["portal_host"] = host   # the only address the quotation may come back from
    request["quote"]["agent"] = portal_quotes.agent_data(conn, tenant_id, person_id)   # HotelDO's «Generar cotización» asks for a name, a phone and an e-mail: the agent's own, typed by the extension (Edgar, 2026-10-30: option A)
    try:
        job_id, token = portal_quotes.create_job(conn, tenant_id, person_id, request)
    except portal_quotes.PortalQuoteError as error:
        return None, ("refused", str(error))
    link = portal_quotes.build_open_link(host, job_id, token, request, base_url)
    what = "este vuelo" if request["quote"].get("flightOnly") else "este hotel" if request["quote"].get("hotelOnly") else "este paquete"
    return f"Sigue el enlace para la cotización de HotelDO de {what}:\n" + link, None   # no explanation of how it works (Edgar, 2026-10-31): the link is all that is asked of the person


BUTTON_KIND = {"hotels": "hotel", "packages": "package", "flights": "flight"}   # the kind in a button's id (`hq:<kind>:<n>`) for each kind of search


def _finder(conn, tenant_id: int, person_id: int, kind: str, number: int):
    if kind == "hotel":
        return lambda: portal_packages.hotel_quote_request(conn, tenant_id, person_id, number)
    if kind == "package":
        return lambda: portal_packages.quote_request(conn, tenant_id, person_id, number)
    return lambda: portal_quotes.flight_quote_request(conn, tenant_id, person_id, number)


STALE_BUTTON = "Esa opción ya no está vigente (pasaron más de 6 horas o hiciste otra búsqueda). Pídeme la búsqueda otra vez."


def client_copy(conn, tenant_id: int, person_id: int, kind: str, number: int) -> str | None:
    """The long text for the client of an option (the hotel, the flights, the price), now only the fallback for when HotelDO's quotation cannot be made: the person is never left with nothing to forward."""
    if kind == "hotel":
        return portal_packages.hotel_for_client(conn, tenant_id, person_id, number)[0]
    if kind == "package":
        return portal_packages.package_for_client(conn, tenant_id, person_id, number)[0]
    return None


def button_reply(conn, tenant_id: int, person_id: int, kind: str, number: int, base_url: str) -> list[str]:
    """What a tap on «Cotización N» answers, with no model, as the messages to send in order: HotelDO's quotation as ONE message to forward (or «being prepared», or the one-tap link), and, only when it cannot be
    made, the text for the client first and then what happened; or a plain Spanish line when there is nothing to quote any more."""
    text, error = quote_message(conn, tenant_id, person_id, _finder(conn, tenant_id, person_id, kind, number), base_url)
    if not text:
        if error and error[0] == "no_host":
            return [t for t in (client_copy(conn, tenant_id, person_id, kind, number),) if t] + ["Tu franquicia todavía no tiene la dirección de su HotelDO en el panel (Proveedores, el enlace «HOTEL DO»): sin ella no puedo armar el enlace."]
        return [error[1]] if error and error[0] == "refused" else [STALE_BUTTON]
    parts = text.split(portal_quotes.MESSAGE_BREAK)
    if getattr(text, "failed", False):
        return [t for t in (client_copy(conn, tenant_id, person_id, kind, number),) if t] + parts
    return parts


UPDATE_NOTE_START = "ℹ️ Tu extensión de Voyage está desactualizada"


def enqueue_update_note(conn, tenant_id: int, person_id: int, number: str, base_url: str, version: str | None) -> None:
    """The person's extension does not make the quotations ahead (it is older than `MIN_PREFETCH_VERSION`, or it does not say its version): the options reach them as always, and they are told once every twelve hours
    to update it, with the address of the newest signed version. Auto-update is the browser's own schedule and cannot be forced from here."""
    from staff_bot_v2 import extension_updates, outbound
    with conn.cursor() as cur:
        cur.execute("SELECT 1 FROM outbox WHERE tenant_id = %s AND vendedor_id = %s AND created_at > now() - interval '12 hours' AND body->>'body' LIKE %s LIMIT 1", (tenant_id, person_id, UPDATE_NOTE_START + "%"))
        if cur.fetchone():
            return
    latest = extension_updates.latest_xpi()
    shown = f" (versión {version})" if version else ""
    text = (f"{UPDATE_NOTE_START}{shown}." + (f" Firefox (Android): toca aquí para actualizarla: {base_url.rstrip('/')}/extension/{latest}" if latest and base_url else "")
            + " Orion (iPhone): ve a Extensiones y toca Actualizar.")   # the browsers cannot be made to update by themselves from here: the person's one tap is the mechanism (Edgar, 2026-10-31)
    outbound.enqueue_message(conn, tenant_id, person_id, number, "text", {"body": text}, sort_order=60, idempotency_key=f"extension_update_note:{person_id}:{int(datetime.now(timezone.utc).timestamp() // 43200)}", commit=True)


def warn_if_behind(conn, tenant_id: int, person_id: int, base_url: str) -> None:
    """BEFORE the quotation (Edgar, 2026-10-31): when the version of the extension that answered this person's last job is older than the newest signed one, the note to update goes out along with the link (the same
    note and the same once-every-twelve-hours rule as the one after a result). Nothing is said to a person whose version is not known yet (the note after their first result covers them)."""
    from staff_bot_v2 import extension_updates, person_numbers, portal_quotes
    newest = extension_updates.latest_version()
    if newest is None or not base_url:
        return
    with conn.cursor() as cur:
        cur.execute("""SELECT result->>'extension' FROM portal_quote_jobs WHERE tenant_id = %s AND vendedor_id = %s AND coalesce(result->>'extension', '') <> '' AND received_at IS NOT NULL
                       ORDER BY received_at DESC LIMIT 1""", (tenant_id, person_id))
        row = cur.fetchone()
        number = person_numbers.reply_number(cur, tenant_id, person_id) if row else None
        if row and not number:   # as `receive_result`: the number they last wrote from, else their primary one
            cur.execute("SELECT whatsapp FROM vendedores WHERE id = %s AND tenant_id = %s", (person_id, tenant_id))
            found = cur.fetchone()
            number = found[0] if found else None
    parsed = portal_quotes._version_tuple(row[0]) if row else None
    if parsed is not None and parsed < newest[0] and number:
        enqueue_update_note(conn, tenant_id, person_id, number, base_url, row[0])


NUDGE_AFTER = timedelta(minutes=2)   # HEURISTIC: a search takes about 25 to 60 s when the browser works; what would replace it: the measured p95 of a search
NUDGE_TEXT = "Si todavía no te llegan las opciones, abre el navegador donde tocaste el enlace: la búsqueda se hace ahí y a veces se detiene cuando sales de él."


def nudge_if_nothing_arrives(conn, tenant_id: int, person_id: int, search_job: int) -> None:
    """Sent with the search link, to go out `NUDGE_AFTER` later and cancelled when the result arrives (`receive_result`): the search runs in the person's own browser, which can stop when they leave it (Edgar,
    2026-10-31: the answer came 36 minutes late, when he opened Firefox again). Best effort: it never stops the link."""
    try:
        from staff_bot_v2 import outbound, person_numbers
        with conn.cursor() as cur:
            number = person_numbers.reply_number(cur, tenant_id, person_id)
            if not number:
                cur.execute("SELECT whatsapp FROM vendedores WHERE id = %s AND tenant_id = %s", (person_id, tenant_id))
                found = cur.fetchone()
                number = found[0] if found else None
        if not number:
            return
        queued = outbound.enqueue_message(conn, tenant_id, person_id, number, "text", {"body": NUDGE_TEXT}, sort_order=70, idempotency_key=f"portal_nudge:{search_job}", commit=False)
        if queued.get("id"):
            with conn.cursor() as cur:
                cur.execute("UPDATE outbox SET available_at = now() + %s WHERE id = %s", (NUDGE_AFTER, queued["id"]))
        conn.commit()
    except Exception:   # noqa: BLE001  best effort
        log.exception("could not queue the nudge")
        try:
            conn.rollback()
        except Exception:   # noqa: BLE001
            pass


LATE_BUTTONS_AFTER = timedelta(minutes=5)   # HEURISTIC: the three quotations took up to about five minutes on 2026-10-31; what would replace it: the measured p95 of the walk of the three


def enqueue_late_buttons(conn, tenant_id: int, person_id: int, number: str, mode: str, count: int, search_job: int) -> None:
    """The buttons of a search that go out after `LATE_BUTTONS_AFTER` if the quotations have not all settled by then (the tab was closed, or the browser stopped): without this the person would never get a button
    (Edgar, 2026-10-31: «no trae los botones»). A tap on one whose quotation is not ready gets the promise or the one-tap link. `buttons_when_ready` cancels this one when it sends the ones for the quotations made."""
    kind = BUTTON_KIND.get(mode)
    if not kind or not 1 <= count <= TOP:
        return
    from staff_bot_v2 import outbound
    body = {"body": "¿Quieres la cotización de HotelDO de alguna? Toca el botón.", "buttons": [{"id": f"hq:{kind}:{i}", "label": f"Cotización {i}"} for i in range(1, count + 1)]}
    queued = outbound.enqueue_message(conn, tenant_id, person_id, number, "buttons", body, sort_order=50, idempotency_key=_late_key(search_job), commit=False)
    if queued.get("id"):
        with conn.cursor() as cur:
            cur.execute("UPDATE outbox SET available_at = now() + %s WHERE id = %s", (LATE_BUTTONS_AFTER, queued["id"]))
    conn.commit()


def _late_key(search_job: int) -> str:
    return f"portal_quote_buttons_late:{search_job}"


def buttons_when_ready(conn, tenant_id: int, person_id: int, number: str, search_job: int) -> None:
    """The buttons «Cotización 1/2/3» go out only when every quotation made ahead for that search has settled (Edgar, 2026-10-31): the options were already sent at once, and a tap on a button is then answered at
    once, never with «la estoy preparando». Called after each quotation made ahead is received. A button is only for an option whose quotation was made; one that failed has none (it can still be asked for by
    typing, and gets the one-tap link). Sent once per search (the key). If the browser stops mid-way (the tab is closed), the buttons never come: asking by typing still works."""
    with conn.cursor() as cur:
        cur.execute("""SELECT request->'prefetch'->>'number', status, coalesce((result->>'ok')::boolean, false), expires_at FROM portal_quote_jobs
                       WHERE tenant_id = %s AND vendedor_id = %s AND request->'prefetch'->>'search' = %s""", (tenant_id, person_id, str(search_job)))
        rows = cur.fetchall()
        cur.execute("SELECT request->>'mode' FROM portal_quote_jobs WHERE id = %s AND tenant_id = %s", (search_job, tenant_id))
        mode = (cur.fetchone() or [None])[0]
    now = datetime.now(timezone.utc)
    if not rows or any(status == "link_sent" and expires > now for _n, status, _ok, expires in rows):
        return   # some quotation is still being made (or about to be tried again): not yet
    made = sorted({int(n) for n, status, ok, _e in rows if status == "received" and ok and n})
    with conn.cursor() as cur:
        cur.execute("SELECT status FROM outbox WHERE tenant_id = %s AND idempotency_key = %s", (tenant_id, _late_key(search_job)))
        late = cur.fetchone()
        if late is not None and late[0] != "pending":
            return   # the late buttons already went out: these would be a second set
        cur.execute("DELETE FROM outbox WHERE tenant_id = %s AND idempotency_key = %s AND status = 'pending'", (tenant_id, _late_key(search_job)))   # everything settled in time: the late ones are not needed
    conn.commit()
    if made:
        enqueue_buttons(conn, tenant_id, person_id, number, mode, made, search_job)


def enqueue_buttons(conn, tenant_id: int, person_id: int, number: str, mode: str, numbers: list[int], search_job: int) -> None:
    """Under the options of a search: one button per option that has its quotation made ahead (at most three, WhatsApp's limit). A tap is answered by code (`button_reply`)."""
    kind = BUTTON_KIND.get(mode)
    numbers = [n for n in numbers if 1 <= n <= TOP]
    if not kind or not numbers:
        return
    from staff_bot_v2 import outbound
    body = {"body": "¿Quieres la cotización de HotelDO de alguna? Toca el botón.", "buttons": [{"id": f"hq:{kind}:{i}", "label": f"Cotización {i}"} for i in numbers]}
    outbound.enqueue_message(conn, tenant_id, person_id, number, "buttons", body, sort_order=50, idempotency_key=f"portal_quote_buttons:{search_job}", commit=True)

