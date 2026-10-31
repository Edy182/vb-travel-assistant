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
            return portal_quotes.render_quote(request, result)
    return None


def wait_for(conn, tenant_id: int, person_id: int, wanted: dict, *, now: datetime | None = None) -> bool:
    """The quotation of `wanted` is being prepared right now (its job is open and recent): the person is told it will arrive by itself and the job is marked so that its result is written to them when it comes
    (`receive_result`). A one-tap link must NOT be sent meanwhile: tapping it would take the browser away from the quotations it is making. False when there is nothing being prepared for that option."""
    now = now or datetime.now(timezone.utc)
    with conn.cursor() as cur:
        cur.execute("SELECT id, request FROM portal_quote_jobs WHERE tenant_id = %s AND vendedor_id = %s AND status = 'link_sent' AND expires_at > %s AND created_at > %s AND request->>'mode' = 'quote' "
                    "AND request->'prefetch' IS NOT NULL ORDER BY id DESC LIMIT 12", (tenant_id, person_id, now, now - PENDING_WAIT))
        rows = cur.fetchall()
        for job_id, request in rows:
            if _same(request, wanted):
                cur.execute("UPDATE portal_quote_jobs SET request = request || '{\"notify\": true}'::jsonb WHERE id = %s AND tenant_id = %s AND status = 'link_sent'", (job_id, tenant_id))
                done = cur.rowcount == 1   # false: its result came between the look and the mark, and the caller looks again
                conn.commit()
                return done
    conn.commit()
    return False

def quote_message(conn, tenant_id: int, person_id: int, find, base_url: str, *, after_the_text: bool = False) -> tuple[str | None, tuple[str, str] | None]:
    """The message that answers «the link of this option»: the quotation made ahead when it is ready, «being prepared» when it is (it arrives by itself), else the one-tap link that makes HotelDO create it (document 55).
    `find()` gives the option's quote request, or `(None, reason)`. `(text, None)` or `(None, (code, detail))` with code `no_pick` (detail: the reason of `find`), `no_host` or `refused` (detail: what to tell). The code,
    not the model, decides which of the three: the typed ask and the tap of a button both come here."""
    request, problem = find()
    if request is None:
        return None, ("no_pick", problem)
    made = ready(conn, tenant_id, person_id, request)   # one of the top options whose quotation was made ahead: it is sent at once, no link to tap
    if made is None and wait_for(conn, tenant_id, person_id, request):
        made = ready(conn, tenant_id, person_id, request)   # it may have arrived while we looked
        if made is None:
            kind = "del vuelo" if request["quote"].get("flightOnly") else "de este hotel" if request["quote"].get("hotelOnly") else "de este paquete"
            return f"Ya estoy preparando la cotización de HotelDO {kind}. Te la mando por aquí en cuanto esté lista.", None   # no link to tap meanwhile: it would take the browser away from the quotations it is making
    if made:
        return made, None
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
    intro = f"Y para la cotización de HotelDO de {what} (la página que HotelDO arma para tu cliente), toca el enlace" if after_the_text else f"Toca el enlace para que HotelDO arme su cotización de {what}"
    return intro + ". Se abre en Firefox, donde tienes tu sesión de HotelDO y la extensión de Voyage:\n" + link + "\n\nCrea la cotización en tu cuenta de HotelDO (no compra nada) y te mando aquí su enlace.", None


BUTTON_KIND = {"hotels": "hotel", "packages": "package", "flights": "flight"}   # the kind in a button's id (`hq:<kind>:<n>`) for each kind of search


def _finder(conn, tenant_id: int, person_id: int, kind: str, number: int):
    if kind == "hotel":
        return lambda: portal_packages.hotel_quote_request(conn, tenant_id, person_id, number)
    if kind == "package":
        return lambda: portal_packages.quote_request(conn, tenant_id, person_id, number)
    return lambda: portal_quotes.flight_quote_request(conn, tenant_id, person_id, number)


STALE_BUTTON = "Esa opción ya no está vigente (pasaron más de 6 horas o hiciste otra búsqueda). Pídeme la búsqueda otra vez."


def button_reply(conn, tenant_id: int, person_id: int, kind: str, number: int, base_url: str) -> list[str]:
    """What a tap on «Cotización N» answers, with no model, as the messages to send in order: the text for the client of that option (as picking it by number does; a flight has none) and then what asking for the quotation
    gives (`quote_message`), or a plain Spanish line when there is nothing to quote any more."""
    text, error = quote_message(conn, tenant_id, person_id, _finder(conn, tenant_id, person_id, kind, number), base_url, after_the_text=kind != "flight")
    if not text:
        if error and error[0] == "no_host":
            return ["Tu franquicia todavía no tiene la dirección de su HotelDO en el panel (Proveedores, el enlace «HOTEL DO»): sin ella no puedo armar el enlace."]
        return [error[1]] if error and error[0] == "refused" else [STALE_BUTTON]
    client = None
    if kind == "hotel":
        client, _ = portal_packages.hotel_for_client(conn, tenant_id, person_id, number)
    elif kind == "package":
        client, _ = portal_packages.package_for_client(conn, tenant_id, person_id, number)
    return [client, text] if client else [text]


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
    text = (f"{UPDATE_NOTE_START}{shown}. Con la nueva, las cotizaciones de HotelDO de las opciones te llegan ya hechas y con botones."
            + (f" Ábrela en tu navegador para instalarla: {base_url.rstrip('/')}/extension/{latest}" if latest and base_url else ""))
    outbound.enqueue_message(conn, tenant_id, person_id, number, "text", {"body": text}, sort_order=60, idempotency_key=f"extension_update_note:{person_id}:{int(datetime.now(timezone.utc).timestamp() // 43200)}", commit=True)


def enqueue_buttons(conn, tenant_id: int, person_id: int, number: str, mode: str, count: int, search_job: int) -> None:
    """Under the options of a search: one button per option that has its quotation made ahead (at most three, WhatsApp's limit). A tap is answered by code (`button_reply`)."""
    kind = BUTTON_KIND.get(mode)
    if not kind or not 1 <= count <= TOP:
        return
    from staff_bot_v2 import outbound
    body = {"body": "¿Quieres la cotización de HotelDO de alguna? Toca el botón.", "buttons": [{"id": f"hq:{kind}:{i}", "label": f"Cotización {i}"} for i in range(1, count + 1)]}
    outbound.enqueue_message(conn, tenant_id, person_id, number, "buttons", body, sort_order=50, idempotency_key=f"portal_quote_buttons:{search_job}", commit=True)

