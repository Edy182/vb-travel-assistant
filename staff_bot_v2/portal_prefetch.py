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
from datetime import datetime, timezone

from staff_bot_v2 import portal_flights, portal_packages, portal_quotes  # noqa: F401  (portal_flights: the flight picks `flight_quote_request` reads)

log = logging.getLogger(__name__)

TOP = 3   # the options of every answer (cheapest, best, most commission): the ones the person receives first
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
