# -*- coding: utf-8 -*-
"""Quote searches run in the person's own signed-in portal (document 55, Edgar 2026-10-28).

The person asks the bot for a search; the bot answers with a link built here; the person taps it in the browser where they are signed in to HotelDO; the browser extension (`browser_assistant/`)
searches, reads the cards and posts them back to `POST /api/portal-quotes/<job>/results`; this module checks and stores them and writes the options to the person's WhatsApp.

What is decided here, in code, and never by a model:
- the link: built from the franchise's OWN HotelDO address (`portal_links`), never typed by the agent;
- the token: random, stored only as a hash, valid for ONE result of ONE job for 30 minutes (it opens nothing else);
- the result: rebuilt field by field from what the browser sent (the browser is the person's, the portal's text is third-party data); the model never sees it;
- the message: rendered by code, so a figure is the portal's figure and not a model's rewrite (document 50).

Nothing in this file imports `langgraph` or `langchain`.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import re
import secrets
from datetime import date, datetime, timedelta, timezone
from urllib.parse import urlsplit

from psycopg.types.json import Jsonb

from staff_bot_v2 import outbound, person_numbers, wording

JOB_TTL = timedelta(minutes=30)
MAX_OPEN_JOBS = 5            # per person: more is a loop or an abuse, not a use
MAX_NIGHTS = 60
MAX_HOTELS = 50              # the result keeps this many cards; the message shows OPTIONS_SHOWN
MAX_LEGS = 4
OPTIONS_SHOWN = 5
MAX_RESULT_BYTES = 200_000
GENERIC_HOTELDO_HOST = "es-hoteldo.e-agencias.com"   # the default of every franchise (panel_links.DEFAULT_LINKS): the real address carries the agency's code
HOTELDO_HOST = re.compile(r"^[a-z0-9][a-z0-9-]*\.e-agencias\.com$")
FAILURES = {
    "challenge": "HotelDO pidió una verificación en tu navegador. Resuélvela ahí y vuelve a tocar el enlace.",
    "no_results": "HotelDO no mostró resultados para esa búsqueda (puede que no haya disponibilidad o que tu sesión haya vencido). Revísalo en el portal o pídeme otra búsqueda.",
    "wrong_page": "No pude llegar a la página de resultados de HotelDO. Vuelve a tocar el enlace.",
    "error": "No pude leer los resultados de HotelDO. Vuelve a tocar el enlace o pídeme otra búsqueda.",
}
MONTHS = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre"]


class PortalQuoteError(Exception):
    """What the caller is told: a message in the person's words (or a short reason for the browser) and the HTTP status."""

    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


# ----------------------------------------------------------------------------- the request

def _text(value, low: int, high: int) -> str:
    text = re.sub(r"[\x00-\x1f<>]", "", str(value or "")).strip()
    return text[:high] if len(text) >= low else ""


def _day(value) -> date | None:
    try:
        return date.fromisoformat(str(value)) if re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(value)) else None
    except ValueError:
        return None


def clean_request(raw: dict, *, today: date) -> dict:
    """The search as the browser needs it, rebuilt field by field (the same rules as `parseJobFragment` of the extension). Raises PortalQuoteError with what the person must fix."""
    if not isinstance(raw, dict):
        raise PortalQuoteError("Faltan los datos de la búsqueda.")
    mode = raw.get("mode")
    if mode not in ("hotels", "packages"):
        raise PortalQuoteError("Dime si buscas solo hotel o paquete con vuelo.")
    destination = _text(raw.get("destination"), 2, 60)
    if not destination:
        raise PortalQuoteError("Falta el destino.")
    origin = _text(raw.get("origin"), 2, 60)
    if mode == "packages" and not origin:
        raise PortalQuoteError("Falta la ciudad de salida del vuelo.")
    check_in, check_out = _day(raw.get("check_in")), _day(raw.get("check_out"))
    if check_in is None or check_out is None:
        raise PortalQuoteError("Faltan las fechas (entrada y salida).")
    if check_in < today:
        raise PortalQuoteError("La fecha de entrada ya pasó.")
    if check_out <= check_in or (check_out - check_in).days > MAX_NIGHTS:
        raise PortalQuoteError(f"La salida debe ser después de la entrada y a lo más {MAX_NIGHTS} noches después.")
    adults = raw.get("adults")
    if not isinstance(adults, int) or isinstance(adults, bool) or not 1 <= adults <= 8:
        raise PortalQuoteError("Los adultos deben ser de 1 a 8.")
    ages = raw.get("child_ages") or []
    if not isinstance(ages, list) or len(ages) > 6 or not all(isinstance(a, int) and not isinstance(a, bool) and 0 <= a <= 17 for a in ages):
        raise PortalQuoteError("Las edades de los menores deben ser números de 0 a 17 (hasta 6 menores).")
    return {"mode": mode, "destination": destination, "origin": origin if mode == "packages" else "", "checkIn": check_in.isoformat(), "checkOut": check_out.isoformat(), "adults": adults, "childAges": ages}


# ----------------------------------------------------------------------------- the link and the job

def hotel_portal_host(conn, tenant_id: int) -> str | None:
    """The franchise's own HotelDO address, from its portal links; None while it still has the generic default (that page is not the agency's portal)."""
    with conn.cursor() as cur:
        cur.execute("SELECT name, url FROM portal_links WHERE tenant_id = %s ORDER BY position, id", (tenant_id,))
        rows = cur.fetchall()
    for name, url in rows:
        if re.search(r"hotel\s*-?\s*do", name or "", re.I):
            host = (urlsplit(url or "").hostname or "").lower()
            if HOTELDO_HOST.match(host) and host != GENERIC_HOTELDO_HOST:
                return host
    return None


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def create_job(conn, tenant_id: int, person_id: int, request: dict, *, now: datetime | None = None) -> tuple[int, str]:
    """A job and its token (returned once; only its hash is kept). Refused when the person already has too many open."""
    now = now or datetime.now(timezone.utc)
    with conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM portal_quote_jobs WHERE tenant_id = %s AND vendedor_id = %s AND status = 'link_sent' AND expires_at > %s", (tenant_id, person_id, now))
        if cur.fetchone()[0] >= MAX_OPEN_JOBS:
            raise PortalQuoteError("Tienes varias búsquedas abiertas. Toca los enlaces que ya te mandé o espera unos minutos.", 429)
        token = secrets.token_urlsafe(32)
        cur.execute("INSERT INTO portal_quote_jobs (tenant_id, vendedor_id, portal, request, token_hash, expires_at) VALUES (%s, %s, 'hoteldo', %s, %s, %s) RETURNING id",
                    (tenant_id, person_id, Jsonb(request), _hash(token), now + JOB_TTL))
        job_id = cur.fetchone()[0]
    conn.commit()
    return job_id, token


def build_link(host: str, job_id: int, token: str, request: dict, base_url: str) -> str:
    """The link the person taps: the search, the job and the token travel in the fragment (it never reaches the portal's server)."""
    payload = {**request, "job": job_id, "token": token, "callback": f"{base_url.rstrip('/')}/api/portal-quotes/{job_id}/results"}
    encoded = base64.urlsafe_b64encode(json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode()).decode().rstrip("=")
    return f"https://{host}/#v={encoded}"


# ----------------------------------------------------------------------------- the result

def _number(value, low: float, high: float) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not low <= value <= high:
        raise PortalQuoteError("resultado inválido")
    return float(value)


def _hotel(raw) -> dict:
    if not isinstance(raw, dict):
        raise PortalQuoteError("resultado inválido")
    currency = raw.get("price_currency", "MXN")
    basis = raw.get("price_basis", "stay_total")
    if currency not in ("MXN", "USD") or basis not in ("per_person", "stay_total"):
        raise PortalQuoteError("resultado inválido")
    name = _text(raw.get("hotel_name"), 1, 120)
    if not name:
        raise PortalQuoteError("resultado inválido")
    stars = raw.get("stars", 0)
    if isinstance(stars, bool) or not isinstance(stars, int) or not 0 <= stars <= 5:
        raise PortalQuoteError("resultado inválido")
    return {"hotel_name": name, "stars": stars, "board": _text(raw.get("board"), 0, 40), "price_client": _number(raw.get("price_client"), 1, 10_000_000),
            "price_base": _number(raw.get("price_base", 0), 0, 10_000_000), "commission_amount": _number(raw.get("commission_amount", 0), 0, 10_000_000),
            "price_currency": currency, "price_basis": basis, "taxes_included": raw.get("taxes_included") is True, "free_cancellation": raw.get("free_cancellation") is True,
            "sponsored": raw.get("sponsored") is True}


def _leg(raw) -> dict:
    if not isinstance(raw, dict):
        raise PortalQuoteError("resultado inválido")
    leg = {"airline": _text(raw.get("airline"), 0, 40), "from": str(raw.get("from", "")), "to": str(raw.get("to", "")), "depart": str(raw.get("depart", "")), "arrive": str(raw.get("arrive", "")),
           "stops": _text(raw.get("stops"), 0, 30), "days_later": raw.get("days_later", 0)}
    if not (re.fullmatch(r"[A-Z]{3}", leg["from"]) and re.fullmatch(r"[A-Z]{3}", leg["to"]) and re.fullmatch(r"\d{2}:\d{2}", leg["depart"]) and re.fullmatch(r"\d{2}:\d{2}", leg["arrive"])):
        raise PortalQuoteError("resultado inválido")
    if isinstance(leg["days_later"], bool) or not isinstance(leg["days_later"], int) or not 0 <= leg["days_later"] <= 3:
        raise PortalQuoteError("resultado inválido")
    baggage = raw.get("baggage") or []
    if not isinstance(baggage, list) or len(baggage) > 4:
        raise PortalQuoteError("resultado inválido")
    leg["baggage"] = [_text(b, 0, 80) for b in baggage]
    return leg


def clean_result(raw) -> dict:
    """What the browser sent, rebuilt: either `{"ok": False, "reason": ...}` or `{"ok": True, "hotels": [...], "flight": [...]}`. Anything else is refused."""
    if not isinstance(raw, dict):
        raise PortalQuoteError("resultado inválido")
    if raw.get("ok") is not True:
        reason = raw.get("reason")
        return {"ok": False, "reason": reason if reason in FAILURES else "error"}
    hotels = raw.get("hotels")
    legs = raw.get("flight") or []
    if not isinstance(hotels, list) or not 1 <= len(hotels) <= MAX_HOTELS or not isinstance(legs, list) or len(legs) > MAX_LEGS:
        raise PortalQuoteError("resultado inválido")
    return {"ok": True, "hotels": [_hotel(h) for h in hotels], "flight": [_leg(leg) for leg in legs]}


def _long_date(day: str) -> str:
    d = date.fromisoformat(day)
    return f"{d.day} de {MONTHS[d.month - 1]} de {d.year}"


def _money(amount: float, currency: str) -> str:
    return f"${round(amount):,} {currency}"


def render_result(request: dict, result: dict) -> str:
    """The options as the person reads them on WhatsApp. Built by code from the stored result: the portal's own "Final cliente" figure, cheapest first, the flight of a package as the portal showed it."""
    if not result["ok"]:
        return FAILURES[result["reason"]]
    adults, children = request["adults"], len(request["childAges"])
    nights = (date.fromisoformat(request["checkOut"]) - date.fromisoformat(request["checkIn"])).days
    who = f"{adults} adulto{'' if adults == 1 else 's'}" + (f" y {children} menor{'' if children == 1 else 'es'}" if children else "")
    what = "paquete de vuelo y hotel" if request["mode"] == "packages" else "hotel"
    lines = [f"Hola, estas son las opciones de {what} para {request['destination']}, del {_long_date(request['checkIn'])} al {_long_date(request['checkOut'])} ({nights} noches, {who}):", ""]
    shown = sorted(result["hotels"], key=lambda h: h["price_client"])[:OPTIONS_SHOWN]
    for i, hotel in enumerate(shown, start=1):
        stars = " " + "★" * hotel["stars"] if hotel["stars"] else ""
        board = f" · {hotel['board']}" if hotel["board"] else ""
        taxes = " (impuestos incluidos)" if hotel["taxes_included"] else ""
        lines.append(f"{i}) {hotel['hotel_name']}{stars}{board}")
        if hotel["price_basis"] == "per_person":
            lines.append(f"   Desde {_money(hotel['price_client'], hotel['price_currency'])} por persona{taxes}")
            if not children and adults > 1:
                lines.append(f"   ({adults} personas: {_money(round(hotel['price_client']) * adults, hotel['price_currency'])})")
            if children:
                lines.append("   (el precio con menores se confirma al reservar)")
        else:
            lines.append(f"   Total desde {_money(hotel['price_client'], hotel['price_currency'])}{taxes}")
    legs = result["flight"]
    if legs:
        lines += ["", "Vuelo (referencia del portal):"]
        for i, leg in enumerate(legs):
            label = "Vuelo" if len(legs) == 1 else ("Ida" if i == 0 else "Regreso" if i == 1 else f"Tramo {i + 1}")
            later = f" (+{leg['days_later']} día{'' if leg['days_later'] == 1 else 's'})" if leg["days_later"] else ""
            stops = f", {leg['stops'].lower()}" if leg["stops"] else ""
            lines.append(f"{label}: {(leg['airline'] + ' ') if leg['airline'] else ''}{leg['from']} {leg['depart']} → {leg['to']} {leg['arrive']}{later}{stops}")
        baggage = [", ".join(leg["baggage"]) for leg in legs]
        if all(baggage) and len(set(baggage)) == 1:
            lines.append("Equipaje: " + baggage[0][0].lower() + baggage[0][1:])
        lines.append("(Es el vuelo de la combinación que eligió el portal: confírmalo para el hotel que escoja el cliente.)")
    lines += ["", "Precios sujetos a disponibilidad al momento de reservar."]
    return "\n".join(lines)


def receive_result(conn, job_id: int, token: str, payload, *, now: datetime | None = None) -> dict:
    """The browser posts what it read. Every refusal is the same 404 for a missing job or a wrong token (nothing to learn by guessing); a job answered once or past its 30 minutes is refused as such."""
    now = now or datetime.now(timezone.utc)
    with conn.cursor() as cur:
        cur.execute("SELECT tenant_id, vendedor_id, request, token_hash, status, expires_at FROM portal_quote_jobs WHERE id = %s FOR UPDATE", (job_id,))
        row = cur.fetchone()
        if row is None or not token or not hmac.compare_digest(_hash(token), row[3]):
            conn.rollback()
            raise PortalQuoteError("no encontrado", 404)
        tenant_id, person_id, request, _hash_stored, status, expires_at = row
        if status != "link_sent":
            conn.rollback()
            raise PortalQuoteError("ya recibido", 409)
        if expires_at <= now:
            cur.execute("UPDATE portal_quote_jobs SET status = 'expired' WHERE id = %s AND tenant_id = %s", (job_id, tenant_id))
            conn.commit()
            raise PortalQuoteError("vencido", 410)
        try:
            result = clean_result(payload)
        except PortalQuoteError:
            conn.rollback()
            raise
        cur.execute("UPDATE portal_quote_jobs SET status = %s, result = %s, received_at = %s WHERE id = %s AND tenant_id = %s", ("received" if result["ok"] else "failed", Jsonb(result), now, job_id, tenant_id))
        number = person_numbers.reply_number(cur, tenant_id, person_id)
        if not number:
            cur.execute("SELECT whatsapp FROM vendedores WHERE id = %s AND tenant_id = %s", (person_id, tenant_id))
            found = cur.fetchone()
            number = found[0] if found else None
    if number:
        for i, message in enumerate(wording.text_messages(render_result(request, result))):
            outbound.enqueue_message(conn, tenant_id, person_id, number, "text", {"body": message.body}, sort_order=i, idempotency_key=f"portal_quote:{job_id}:{i}", commit=False)
    conn.commit()
    return {"status": "received" if result["ok"] else "failed"}
