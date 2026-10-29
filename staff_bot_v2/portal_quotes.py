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
import unicodedata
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
    "fare_option_not_found": "No encontré ese vuelo en el portal (la lista puede haber cambiado) o no ofrece otras tarifas. Pídeme la búsqueda otra vez.",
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


# ----------------------------------------------------------------------------- the filters

# What the person can narrow the options by. Applied by code to the cards the browser read (a deterministic filter, never a model's judgement). NOT here, on purpose: the airport of departure, the airline and the stops
# (in a package they belong to the flight of each combination, which the list cards do not show) and BEING ON THE BEACH: the portal says it with a code in its data («PDBEACH», «Propiedad directamente en la playa»), not on the card;
# the card's own text misses most beachfront hotels (checked 2026-10-28: «Secrets Playa Blanca», «Le Blanc», «St. Regis» and «Moon Palace» have the code and a card that says only «Costa Mujeres», «Plaza» or «Cerca de la playa»). It comes back when the browser reads that data (document 55).
FLIGHT_FILTER_KEYS = ("max_stops", "airlines", "airports", "baggage")   # the filters of a FLIGHT-ONLY search (the sidebar of the portal's flight page)
FILTER_KEYS = ("min_stars", "all_inclusive", "max_total", "min_rating", "free_cancellation", "pay_in_installments", *FLIGHT_FILTER_KEYS)
MAX_FLIGHTS = 10                   # the portal shows ten options per page of a flight search
FILTERS_NOT_FOR_FLIGHTS = "Esos filtros son de hotel y no aplican a una búsqueda de solo vuelo."
FLIGHT_FILTERS_NOT_HERE = "No puedo filtrar por escalas, aerolínea, aeropuerto ni equipaje en una búsqueda de solo hotel: revísalo en el portal."
MAX_PACKAGE_FLIGHTS_SHOWN = 4      # the alternative flights of a package shown under the hotels
RESULT_FRESH = timedelta(hours=6)   # a result older than this is not re-filtered: the prices have moved, the person searches again

# The portal filters on ITS side, over every result, and its address carries the filters (read in the address bar on 2026-10-28: ticking 5 stars added `&stars=5`, 258 -> 53 hotels; several values repeat the
# parameter, `&stars=5&stars=4`; then `&meal_plans=A` and `&rate_score=9`, 13 left; the sort is `&sorting=`). The browser opens the search with those parameters, so the first page is the cheapest of ALL the matches and not
# of the first 21. Only these four parameters and only these values are ever sent: the link is built here and the extension refuses anything else.
PORTAL_STARS = ("2", "3", "4", "5")
PORTAL_MEAL_PLANS = ("A", "B", "H", "M")      # A all inclusive, B breakfast, H lodging only, M half board (the portal's own labels)
PORTAL_RATING = (6, 7, 8, 9)                  # «6 o más» ... «9 o más»
PORTAL_INSTALLMENTS = "prepaid_installments"  # «pagar a meses»: read from the address bar on 2026-10-28; it CHANGES the price (the same hotel went from $20,560 to $21,788, about 6 % more: the financed price)
NO_INSTALLMENTS_IN_PACKAGES = "No puedo filtrar por pagar a meses en paquetes: revísalo en el portal."   # the parameter was only tried on the hotel-only route
PORTAL_SORT = "total_price_ascending"         # cheapest first (seen working on the hotel-only route; the package route is checked by the extension's test against the real page)


def portal_query(filters: dict | None, mode: str = "hotels") -> dict:
    """The parameters of the portal's address for these filters, as lists of values. What the portal cannot filter (an exact rating such as 8.5, anything in a package that was not checked) stays with
    `apply_filters`, which always runs on what arrives, so the message is right even if a parameter is ignored. «Cheapest first» is always asked.
    The budget and free cancellation were read from the address bar and tried on the HOTEL-ONLY route (2026-10-28: `&total_price_range=0-40000` kept every result under 40,000, the portal moving the minimum to its
    cheapest; `&roompack_tags=free_cancellation`). On the package pages the price is per person and nobody has checked either parameter, so there they stay with `apply_filters`."""
    filters = filters or {}
    if mode == "flights":   # the flight page filters through its own signed requests, not through its address (read 2026-10-28): the link carries WHAT to tick in its sidebar, by the checkboxes' own values
        flight_query: dict = {}
        if "max_stops" in filters:
            flight_query["stops"] = ["NONE"] if filters["max_stops"] == 0 else ["NONE", "ONE"]
        if filters.get("airlines"):
            flight_query["airlines"] = list(filters["airlines"])
        if filters.get("airports"):
            flight_query["outboundAirports"] = list(filters["airports"])
        if filters.get("baggage"):
            flight_query["baggage"] = [filters["baggage"]]
        return flight_query
    query: dict = {}
    if mode == "hotels":
        if filters.get("max_total") is not None:
            query["total_price_range"] = [f"0-{int(filters['max_total'])}"]
        if filters.get("free_cancellation"):
            query["roompack_tags"] = ["free_cancellation"]
        if filters.get("pay_in_installments"):
            query["payment_type"] = [PORTAL_INSTALLMENTS]
    stars = filters.get("min_stars")
    if stars is not None and stars >= 2:
        query["stars"] = [s for s in PORTAL_STARS if int(s) >= stars]
    if filters.get("all_inclusive"):
        query["meal_plans"] = ["A"]
    rating = filters.get("min_rating")
    if rating is not None:
        floor = [r for r in PORTAL_RATING if r <= rating]
        if floor:   # the portal's bound is the highest option not above the person's (8.5 asks the portal for «8 o más»; the exact 8.5 is applied by code)
            query["rate_score"] = [str(max(floor))]
    query["sorting"] = [PORTAL_SORT]
    return query


def query_covers(stored: dict, needed: dict) -> bool:
    """Can the result stored from a search made with `stored` answer filters that need `needed`? Only if every constraint the portal applied then is still wanted now, at least as narrowly: a wider filter would
    need options the portal never sent. The payment type is not a narrowing: it changes the PRICES, so the stored result answers only a request that asks for exactly the same one."""
    if ("payment_type" in stored) != ("payment_type" in needed):
        return False
    for key, values in stored.items():
        if key == "sorting":
            continue
        if key == "total_price_range":   # «0-40000»: a budget at or under the stored one is narrower; a higher one, or none, is wider
            if key not in needed:
                return False
            (new_low, new_high), (old_low, old_high) = (map(int, needed[key][0].split("-")), map(int, values[0].split("-")))
            if new_low < old_low or new_high > old_high:
                return False
        elif key not in needed or not set(needed[key]) <= set(values):
            return False
    return True


def _plain_number(value, low: float, high: float) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not low <= value <= high:
        return None
    return float(value)


def clean_filters(raw) -> dict:
    """The filters of a search, rebuilt: only the known ones, with sound values, and only those that actually narrow (a false switch is no filter). Raises PortalQuoteError for a value that is not sound."""
    if raw in (None, "", {}):
        return {}
    if not isinstance(raw, dict):
        raise PortalQuoteError("Los filtros no son válidos.")
    out: dict = {}
    if raw.get("min_stars") is not None:
        stars = raw["min_stars"]
        if isinstance(stars, bool) or not isinstance(stars, int) or not 1 <= stars <= 5:
            raise PortalQuoteError("Las estrellas deben ser de 1 a 5.")
        out["min_stars"] = stars
    for switch in ("all_inclusive", "free_cancellation", "pay_in_installments"):
        if raw.get(switch) is True:
            out[switch] = True
    if raw.get("max_total") is not None:
        budget = _plain_number(raw["max_total"], 1, 10_000_000)
        if budget is None:
            raise PortalQuoteError("El presupuesto debe ser un número positivo.")
        out["max_total"] = budget
    if raw.get("min_rating") is not None:
        rating = _plain_number(raw["min_rating"], 0, 10)
        if rating is None:
            raise PortalQuoteError("La calificación debe ser de 0 a 10.")
        out["min_rating"] = rating
    if raw.get("max_stops") is not None:
        if isinstance(raw["max_stops"], bool) or raw["max_stops"] not in (0, 1):
            raise PortalQuoteError("Las escalas máximas deben ser 0 (directo) o 1.")
        out["max_stops"] = raw["max_stops"]
    for key in ("airlines", "airports"):
        wanted = raw.get(key)
        if wanted in (None, [], ""):
            continue
        if not isinstance(wanted, list) or len(wanted) > 4:
            raise PortalQuoteError("Las aerolíneas y los aeropuertos van en una lista corta (hasta 4).")
        names = []
        for item in wanted:
            name = _text(item, 2, 30)
            if key == "airports":
                name = name.upper()
                ok = bool(re.fullmatch(r"[A-Z]{3}", name))   # the IATA code: the checkbox's own value
            else:
                ok = bool(re.fullmatch(r"(?:[^\W_]|[ .&'-]){2,30}", name))
            if not ok:
                raise PortalQuoteError("Los aeropuertos van con su código de tres letras (MEX, NLU, TLC) y las aerolíneas con su nombre.")
            names.append(name)
        out[key] = list(dict.fromkeys(names))
    if raw.get("baggage") is not None:
        if raw["baggage"] not in ("carry_on", "checked"):
            raise PortalQuoteError("El equipaje es de mano (carry_on) o documentado (checked).")
        out["baggage"] = raw["baggage"]
    return out


def _for_mode(filters: dict, mode: str) -> dict:
    """The filters that mean something for this kind of search: the flight ones for a flight-only search, the hotel ones for the rest."""
    if mode == "packages":   # the hotel filters narrow the hotels, the flight ones the alternative flights offered with them
        return dict(filters)
    keys = FLIGHT_FILTER_KEYS if mode == "flights" else tuple(k for k in FILTER_KEYS if k not in FLIGHT_FILTER_KEYS)
    return {k: v for k, v in filters.items() if k in keys}


def describe_filters(filters: dict) -> str:
    parts = []
    if "min_stars" in filters:
        parts.append("5 estrellas" if filters["min_stars"] == 5 else f"{filters['min_stars']} estrellas o más")
    if filters.get("all_inclusive"):
        parts.append("todo incluido")
    if "max_total" in filters:
        parts.append(f"hasta ${round(filters['max_total']):,} en total")
    if "min_rating" in filters:
        parts.append(f"calificación de {filters['min_rating']:g} o más")
    if filters.get("free_cancellation"):
        parts.append("cancelación gratis")
    if filters.get("pay_in_installments"):
        parts.append("precios pagando a meses (precio financiado, más alto que el de contado)")
    return ", ".join(parts)


def describe_flight_filters(filters: dict) -> str:
    parts = []
    if "max_stops" in filters:
        parts.append("directo" if filters["max_stops"] == 0 else "a lo más 1 escala")
    if filters.get("airlines"):
        parts.append("aerolínea: " + ", ".join(filters["airlines"]))
    if filters.get("airports"):
        parts.append("saliendo de " + ", ".join(filters["airports"]))
    if filters.get("baggage"):
        parts.append("con equipaje " + ("de mano" if filters["baggage"] == "carry_on" else "documentado"))
    return ", ".join(parts)


def _plain(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", text or "") if unicodedata.category(c) != "Mn").lower().strip()


def describe_all_filters(filters: dict) -> str:
    """What the link message says it will apply: the hotel filters and, apart, the flight ones."""
    hotel = describe_filters({k: v for k, v in filters.items() if k not in FLIGHT_FILTER_KEYS})
    flight = describe_flight_filters({k: v for k, v in filters.items() if k in FLIGHT_FILTER_KEYS})
    return ", ".join(x for x in (hotel, f"vuelo: {flight}" if flight else "") if x)


def apply_flight_filters(options: list[dict], filters: dict) -> list[dict]:
    """The options that meet the filters code can check on what arrived: the stops, the airline (any leg) and the airport of departure. The luggage is NOT checked here: the page shows the icons of the selected row only, and the portal's own
    luggage filter answers for every alternative, so it is trusted (and a luggage filter the stored result lacks always needs a new search)."""
    def stops_of(text: str) -> int | None:
        if re.search(r"directo", text or "", re.I):
            return 0
        found = re.search(r"\d+", text or "")
        return int(found.group()) if found else None

    def meets(option: dict) -> bool:
        if "max_stops" in filters:
            for leg in option["legs"]:
                n = stops_of(leg["stops"])
                if n is None or n > filters["max_stops"]:
                    return False
        if filters.get("airlines"):
            wanted = [_plain(n) for n in filters["airlines"]]
            if not any(w in _plain(leg["airline"]) or _plain(leg["airline"]) in w for w in wanted for leg in option["legs"] if leg["airline"]):
                return False
        if filters.get("airports") and option["legs"][0]["from"] not in filters["airports"]:
            return False
        return True

    return [o for o in options if meets(o)]


def apply_filters(hotels: list[dict], filters: dict, *, adults: int, minors: int) -> tuple[list[dict], list[str]]:
    """The cards that meet EVERY filter, and notes for what could not be applied. The budget is for the whole party: a hotel-only price already is; a package price is per person, so it is multiplied by the adults,
    and with minors (priced differently by the portal) it cannot be told, so that one filter is skipped and the note says so."""
    notes: list[str] = []
    budget = filters.get("max_total")
    if budget is not None and minors and any(h["price_basis"] == "per_person" for h in hotels):
        notes.append("Con menores no puedo filtrar por presupuesto en paquetes (el portal les cobra distinto).")
        budget = None

    def meets(h: dict) -> bool:
        if "min_stars" in filters and h["stars"] < filters["min_stars"]:
            return False
        if filters.get("all_inclusive") and h["board"] != "Todo Incluido":   # «Todo Incluido (opcional)» is an upgrade, not what is quoted
            return False
        if budget is not None:
            party_total = h["price_client"] * (adults if h["price_basis"] == "per_person" else 1)
            if party_total > budget:
                return False
        if "min_rating" in filters and (h.get("rating") is None or h["rating"] < filters["min_rating"]):
            return False
        if filters.get("free_cancellation") and h["free_cancellation"] is not True:
            return False
        return True

    return [h for h in hotels if meets(h)], notes


# ----------------------------------------------------------------------------- the request

def clean_request(raw: dict, *, today: date) -> dict:
    """The search as the browser needs it, rebuilt field by field (the same rules as `parseJobFragment` of the extension). Raises PortalQuoteError with what the person must fix."""
    if not isinstance(raw, dict):
        raise PortalQuoteError("Faltan los datos de la búsqueda.")
    mode = raw.get("mode")
    if mode not in ("hotels", "packages", "flights"):
        raise PortalQuoteError("Dime si buscas solo hotel, solo vuelo o paquete con vuelo.")
    destination = _text(raw.get("destination"), 2, 60)
    if not destination:
        raise PortalQuoteError("Falta el destino.")
    origin = _text(raw.get("origin"), 2, 60)
    if mode in ("packages", "flights") and not origin:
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
    request = {"mode": mode, "destination": destination, "origin": origin if mode in ("packages", "flights") else "", "checkIn": check_in.isoformat(), "checkOut": check_out.isoformat(), "adults": adults, "childAges": ages}
    filters = _for_mode(clean_filters(raw.get("filters")), mode)   # the hotel filters mean nothing for a flight and the flight ones nothing for a hotel
    if filters:
        request["filters"] = filters   # kept with the job and applied by code when the result arrives
    flight_part = {k: filters[k] for k in FLIGHT_FILTER_KEYS if k in filters}
    if mode == "packages" and flight_part:   # ticked in the flight picker the extension opens after reading the hotels
        request["flight_query"] = portal_query(flight_part, "flights")
    request["portal_query"] = portal_query(filters, mode)   # the part the PORTAL applies: it goes in the link, so the browser opens the search already filtered and sorted
    return request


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
    payload = {**{k: v for k, v in request.items() if k not in ("filters", "portal_query", "flight_query")}, "query": request.get("portal_query") or {}, "job": job_id, "token": token, "callback": f"{base_url.rstrip('/')}/api/portal-quotes/{job_id}/results"}
    if request.get("flight_query"):
        payload["flightQuery"] = request["flight_query"]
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
    try:   # the card's rating is text («8.6»); a figure out of 0-10 or one that is not a number is dropped, not guessed
        rating = float(str(raw.get("rating")).replace(",", ".")) if raw.get("rating") not in (None, "") else None
    except ValueError:
        rating = None
    if rating is not None and not 0 <= rating <= 10:
        rating = None
    return {"hotel_name": name, "stars": stars, "rating": rating, "board": _text(raw.get("board"), 0, 40), "price_client": _number(raw.get("price_client"), 1, 10_000_000),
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


def _flight_option(raw) -> dict:
    """One option of a flight-only search: the portal's final price for the whole party and its legs (outbound, return)."""
    if not isinstance(raw, dict):
        raise PortalQuoteError("resultado inválido")
    currency = raw.get("currency", "MXN")
    legs = raw.get("legs")
    if currency not in ("MXN", "USD") or not isinstance(legs, list) or not 1 <= len(legs) <= 2:
        raise PortalQuoteError("resultado inválido")
    return {"price_total": _number(raw.get("price_total"), 1, 10_000_000), "currency": currency, "legs": [_leg(leg) for leg in legs]}


MAX_FARES = 12


def _fares(raw) -> dict:
    """The fares of one flight as the portal's dialog showed them: each one with the EXTRA price per traveller over the fare the flight was listed with (0 for that one)."""
    if not isinstance(raw, dict) or raw.get("currency") not in ("MXN", "USD") or not isinstance(raw.get("items"), list) or not 1 <= len(raw["items"]) <= MAX_FARES:
        raise PortalQuoteError("resultado inválido")
    items = []
    for item in raw["items"]:
        baggage = item.get("baggage") if isinstance(item, dict) else None
        name = _text(item.get("name"), 1, 40) if isinstance(item, dict) else ""
        if not name or not isinstance(baggage, list) or len(baggage) > 4:
            raise PortalQuoteError("resultado inválido")
        items.append({"name": name, "cabin": _text(item.get("cabin"), 0, 40), "extra": _number(item.get("extra", 0), 0, 1_000_000), "baggage": [_text(b, 0, 40) for b in baggage], "selected": item.get("selected") is True})
    return {"base_total": _number(raw.get("base_total"), 1, 10_000_000), "currency": raw["currency"], "items": items}


def clean_result(raw, mode: str = "hotels") -> dict:
    """What the browser sent, rebuilt: either `{"ok": False, "reason": ...}` or `{"ok": True, "hotels": [...], "flight": [...]}` (a flight-only search: `"flights": [...]` and no hotels). Anything else is refused."""
    if not isinstance(raw, dict):
        raise PortalQuoteError("resultado inválido")
    if raw.get("ok") is not True:
        reason = raw.get("reason")
        return {"ok": False, "reason": reason if reason in FAILURES else "error"}
    if mode == "flights" and raw.get("fares") is not None:   # the fares of ONE flight (document 55): the extension opened its fare dialog and read the cards
        return {"ok": True, "hotels": [], "flight": [], "flights": [], "fares": _fares(raw["fares"])}
    if mode == "flights":
        flights = raw.get("flights")
        if not isinstance(flights, list) or not 1 <= len(flights) <= MAX_FLIGHTS:
            raise PortalQuoteError("resultado inválido")
        return {"ok": True, "hotels": [], "flight": [], "flights": [_flight_option(f) for f in flights]}
    hotels = raw.get("hotels")
    legs = raw.get("flight") or []
    if not isinstance(hotels, list) or not 1 <= len(hotels) <= MAX_HOTELS or not isinstance(legs, list) or len(legs) > MAX_LEGS:
        raise PortalQuoteError("resultado inválido")
    result = {"ok": True, "hotels": [_hotel(h) for h in hotels], "flight": [_leg(leg) for leg in legs]}
    options = raw.get("flight_options") or []
    if not isinstance(options, list) or len(options) > MAX_FLIGHTS:
        raise PortalQuoteError("resultado inválido")
    if options:   # the picker's clusters: each one the TOTAL price of the package with that flight and the hotel the portal had selected
        result["flight_options"] = [_flight_option(o) for o in options]
        result["base_hotel"] = _text(raw.get("base_hotel"), 0, 120)
    return result


def _long_date(day: str) -> str:
    d = date.fromisoformat(day)
    return f"{d.day} de {MONTHS[d.month - 1]} de {d.year}"


def _money(amount: float, currency: str) -> str:
    return f"${round(amount):,} {currency}"


def _option_lines(option: dict, total_line: str) -> list[str]:
    lines = []
    for j, leg in enumerate(option["legs"]):
        label = "Ida" if j == 0 else "Regreso"
        later = f" (+{leg['days_later']} día{'' if leg['days_later'] == 1 else 's'})" if leg["days_later"] else ""
        stops = f", {leg['stops'].lower()}" if leg["stops"] else ""
        lines.append(f"   {label}: {leg['from']} {leg['depart']} → {leg['to']} {leg['arrive']}{later}{stops}")
    baggage = option["legs"][0]["baggage"]
    if baggage:
        lines.append("   Equipaje: " + ", ".join(baggage).lower())
    lines.append(total_line)
    return lines


def _render_fares(request: dict, result: dict) -> str:
    """The fares of one flight, written by code. The total of a fare is the flight's price plus its extra per traveller times the adults (checked on the live portal: Basic +$725 over $6,687 for 2 adults = $8,137, the dialog's own total); with minors the portal prices them differently, so only the extra per person is said."""
    fares, adults, minors = result["fares"], request["adults"], len(request["childAges"])
    who = f"{adults} adulto{'' if adults == 1 else 's'}" + (f" y {minors} menor{'' if minors == 1 else 'es'}" if minors else "")
    sig = request["faresFor"]
    airline = " / ".join(dict.fromkeys(leg.get("airline") for leg in sig["legs"] if leg.get("airline"))) or "Vuelo"
    first = sig["legs"][0]
    lines = [f"Tarifas del vuelo de {airline} ({first['from']} {first['depart']} → {first['to']} {first['arrive']}, ida el {_long_date(request['checkIn'])} y regreso el {_long_date(request['checkOut'])}, {who}):", ""]
    for i, item in enumerate(fares["items"], start=1):
        cabin = f" · {item['cabin']}" if item["cabin"] else ""
        lines.append(f"{i}) {item['name']}{cabin}")
        if minors:
            lines.append("   Ya incluida en el precio del vuelo" if not item["extra"] else f"   +{_money(item['extra'], fares['currency'])} por persona sobre el precio del vuelo")
        else:
            total = fares["base_total"] + item["extra"] * adults
            lines.append(f"   Total {_money(total, fares['currency'])}" + (f" (+{_money(item['extra'], fares['currency'])} por persona)" if item["extra"] else " (la tarifa del precio de la lista)"))
        lines.append("   Equipaje incluido: " + (", ".join(item["baggage"]).lower() if item["baggage"] else "solo lo que cabe bajo el asiento (mochila)"))
    if minors:
        lines.append("\n(El total con menores se confirma al reservar.)")
    lines += ["", "Precios sujetos a disponibilidad al momento de reservar."]
    return "\n".join(lines)


def _render_flights(request: dict, result: dict) -> str:
    """The options of a flight-only search as the person reads them: cheapest first, the portal's final price for the whole party (read 2026-10-28: 2 adults, MXN$6,687 = the price per adult plus taxes, twice)."""
    adults, children = request["adults"], len(request["childAges"])
    who = f"{adults} adulto{'' if adults == 1 else 's'}" + (f" y {children} menor{'' if children == 1 else 'es'}" if children else "")
    lines = [f"Hola, estas son las opciones de vuelo de {request['origin']} a {request['destination']}, ida el {_long_date(request['checkIn'])} y regreso el {_long_date(request['checkOut'])} ({who}):", ""]
    filters = request.get("filters") or {}
    options = apply_flight_filters(result["flights"], filters) if filters else result["flights"]
    if filters:
        counted = f" De {len(result['flights'])} opciones, {len(options)} cumplen." if len(options) != len(result["flights"]) else ""
        lines[1:1] = [f"Filtros: {describe_flight_filters(filters)}.{counted}"]
        if not options:
            return "\n".join(lines[:-1] + ["", "Ninguna cumple esos filtros. Dime si quito alguno y te las vuelvo a buscar."])
    for i, option in enumerate(sorted(options, key=lambda f: f["price_total"])[:OPTIONS_SHOWN], start=1):
        airlines = " / ".join(dict.fromkeys(leg["airline"] for leg in option["legs"] if leg["airline"])) or "Vuelo"
        lines.append(f"{i}) {airlines}")
        lines += _option_lines(option, f"   Total {_money(option['price_total'], option['currency'])} ({who})")
    lines += ["", "Precios sujetos a disponibilidad al momento de reservar."]
    return "\n".join(lines)


MESSAGE_BREAK = "\n\n\u241e\n\n"   # separates the messages of one answer when they travel as a single text (refining)


def _date_range(check_in: str, check_out: str) -> str:
    first, last = date.fromisoformat(check_in), date.fromisoformat(check_out)
    if (first.year, first.month) == (last.year, last.month):
        return f"{first.day} al {last.day} de {MONTHS[last.month - 1]} de {last.year}"
    if first.year == last.year:
        return f"{first.day} de {MONTHS[first.month - 1]} al {last.day} de {MONTHS[last.month - 1]} de {last.year}"
    return f"{_long_date(check_in)} al {_long_date(check_out)}"


def render_messages(request: dict, result: dict) -> list[str]:
    """The answer as the messages the person gets: for a hotel or package search, one for THEM (with the commission of each option) and one to forward to the client (the same options without it,
    so a forward by mistake never shows the commission); for the rest, one."""
    agent = render_result(request, result)
    if not result["ok"] or request["mode"] == "flights":
        return [agent]
    client = _render_hotel_search(request, result, for_agent=False)
    if not client:   # nothing met the filters: there is nothing to forward
        return [agent]
    return [agent + "\n\n👇 Abajo va la copia para tu cliente, sin tu comisión.", client]


def _with_note(request: dict, result: dict, note: str) -> str:
    """The messages as one text, the note (what could not be done) at the end of the first one, which is the person's own."""
    messages = render_messages(request, result)
    messages[0] += note
    return MESSAGE_BREAK.join(messages)


def render_result(request: dict, result: dict) -> str:
    """The options as the person reads them on WhatsApp. Built by code from the stored result: the portal's own "Final cliente" figure, cheapest first, the flight of a package as the portal showed it."""
    if not result["ok"]:
        return FAILURES[result["reason"]]
    if request["mode"] == "flights":
        return _render_fares(request, result) if request.get("faresFor") else _render_flights(request, result)
    return _render_hotel_search(request, result, for_agent=True)


def _render_hotel_search(request: dict, result: dict, *, for_agent: bool) -> str:
    """The options of a hotel or package search. `for_agent`: the person's own message (the filters, the notes, and the commission of each option); otherwise the copy to forward to the client (a greeting and the
    options, nothing about the agency's earnings). Empty text when the client copy would have nothing to show."""
    adults, children = request["adults"], len(request["childAges"])
    nights = (date.fromisoformat(request["checkOut"]) - date.fromisoformat(request["checkIn"])).days
    who = f"{adults} adulto{'' if adults == 1 else 's'}" + (f" y {children} menor{'' if children == 1 else 'es'}" if children else "")
    what = "paquete de vuelo y hotel" if request["mode"] == "packages" else "hotel"
    if for_agent:
        header = [f"*Opciones de {what} en {request['destination']}*", f"{_date_range(request['checkIn'], request['checkOut'])} · {nights} noches · {who}"]
    else:
        header = [f"Hola, estas son las opciones de {what} para {request['destination']}, del {_long_date(request['checkIn'])} al {_long_date(request['checkOut'])} ({nights} noches, {who}):"]
    lines = list(header)
    all_filters = request.get("filters") or {}
    filters = {k: v for k, v in all_filters.items() if k not in FLIGHT_FILTER_KEYS}   # the flight filters narrow the alternative flights, not the hotels
    candidates, notes = apply_filters(result["hotels"], filters, adults=adults, minors=children) if filters else (result["hotels"], [])
    if filters:
        counted = f" De {len(result['hotels'])} opciones, {len(candidates)} cumplen." if len(candidates) != len(result["hotels"]) else ""   # when the portal already applied them, every option met them
        if for_agent:
            lines += [f"Filtros: {describe_filters(filters)}.{counted}"] + notes
        if not candidates:
            return "\n".join(lines + ["", "Ninguna cumple esos filtros. Dime si quito alguno y te las vuelvo a filtrar."]) if for_agent else ""
    shown = sorted(candidates, key=lambda h: h["price_client"])[:OPTIONS_SHOWN]
    for i, hotel in enumerate(shown, start=1):
        money = lambda amount: _money(amount, hotel["price_currency"])   # noqa: E731
        details = " · ".join(x for x in ("⭐" * hotel["stars"] if hotel["stars"] else "", hotel["board"], "Cancelación gratis" if hotel["free_cancellation"] else "") if x)
        taxes = " (impuestos incluidos)" if hotel["taxes_included"] else ""
        per_person = hotel["price_basis"] == "per_person"
        lines += ["", f"*{i}. {hotel['hotel_name']}*"] + ([details] if details else [])
        if per_person:
            lines.append(f"💰 {money(hotel['price_client'])} por persona{taxes}")
            if not children and adults > 1:
                lines.append(f"({adults} personas: {money(round(hotel['price_client']) * adults)})")
            if children:
                lines.append("(el precio con menores se confirma al reservar)")
        else:
            lines.append(f"💰 Total {money(hotel['price_client'])}{taxes}")
        if for_agent and hotel["commission_amount"]:   # «Tu Comisión» of the portal's card: the whole stay in a hotel, per person in a package
            lines.append(f"🧾 Tu comisión {money(hotel['commission_amount'])} ({round(hotel['commission_amount'] / hotel['price_client'] * 100)} %)" + (" por persona" if per_person else ""))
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
    options = result.get("flight_options") or []
    if options:
        flight_filters = {k: v for k, v in all_filters.items() if k in FLIGHT_FILTER_KEYS}
        offered = apply_flight_filters(options, flight_filters) if flight_filters else options
        base = f" con {result['base_hotel']}" if result.get("base_hotel") else ""
        lines += ["", f"Otras opciones de vuelo (precio total del paquete{base}, {who}):" + (f" Filtros: {describe_flight_filters(flight_filters)}." if flight_filters else "")]
        if not offered:
            lines.append("Ninguna opción de vuelo cumple esos filtros.")
        for i, option in enumerate(sorted(offered, key=lambda f: f["price_total"])[:MAX_PACKAGE_FLIGHTS_SHOWN], start=1):
            lines.append(f"{i}) {' / '.join(dict.fromkeys(leg['airline'] for leg in option['legs'] if leg['airline'])) or 'Vuelo'}")
            lines += _option_lines(option, f"   Paquete {_money(option['price_total'], option['currency'])}")
        lines.append("(El precio cambia el paquete completo: el hotel que elija el cliente puede variar.)")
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
            result = clean_result(payload, request.get("mode", "hotels"))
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
        parts = [message.body for body in render_messages(request, result) for message in wording.text_messages(body)]
        for i, body in enumerate(parts):
            outbound.enqueue_message(conn, tenant_id, person_id, number, "text", {"body": body}, sort_order=i, idempotency_key=f"portal_quote:{job_id}:{i}", commit=False)
    conn.commit()
    return {"status": "received" if result["ok"] else "failed"}


def _same_flight(legs_a: list[dict], legs_b: list[dict]) -> bool:
    key = lambda legs: [(leg["from"], leg["depart"], leg["to"], leg["arrive"]) for leg in legs]   # noqa: E731
    return bool(legs_a) and key(legs_a) == key(legs_b)


def package_combo(conn, tenant_id: int, person_id: int, hotel: int, flight: int | None = None, *, now: datetime | None = None) -> tuple[list[str] | None, str | None]:
    """The combination of ONE of the hotels and ONE of the alternative flights of the package search the person last received, by the numbers those messages gave them. `(messages, None)` or `(None, reason)`.
    HotelDO prices a package as hotel + flight, and a flight applies to every hotel (the old scraper's model, the old panel's quote card summed «hotel + flight difference»): the combination is the
    hotel's price with the reference flight plus the difference between the chosen flight's total and the reference flight's total (both are the package total with the hotel the portal had selected).
    It is an APPROXIMATION and says so: the portal does not re-price the list when another flight is picked. Reasons: no_search, bad_hotel, bad_flight, no_reference, minors."""
    now = now or datetime.now(timezone.utc)
    with conn.cursor() as cur:
        cur.execute("SELECT request, result FROM portal_quote_jobs WHERE tenant_id = %s AND vendedor_id = %s AND status = 'received' AND received_at > %s AND request->>'mode' = 'packages' AND request->'faresFor' IS NULL ORDER BY received_at DESC, id DESC LIMIT 1",
                    (tenant_id, person_id, now - RESULT_FRESH))
        row = cur.fetchone()
    if row is None or not row[1].get("ok") or not row[1].get("hotels"):
        return None, "no_search"
    request, result = row
    adults, minors = request["adults"], len(request["childAges"])
    if minors:
        return None, "minors"   # the portal prices a minor differently: the sum would be wrong
    all_filters = request.get("filters") or {}
    hotel_filters = {k: v for k, v in all_filters.items() if k not in FLIGHT_FILTER_KEYS}
    flight_filters = {k: v for k, v in all_filters.items() if k in FLIGHT_FILTER_KEYS}
    candidates = apply_filters(result["hotels"], hotel_filters, adults=adults, minors=0)[0] if hotel_filters else result["hotels"]
    shown = sorted(candidates, key=lambda h: h["price_client"])[:OPTIONS_SHOWN]
    if isinstance(hotel, bool) or not isinstance(hotel, int) or not 1 <= hotel <= len(shown):
        return None, "bad_hotel"
    chosen_hotel = shown[hotel - 1]
    reference = result.get("flight") or []
    options = result.get("flight_options") or []
    delta, legs = 0.0, reference
    if flight is not None:
        offered = sorted(apply_flight_filters(options, flight_filters) if flight_filters else options, key=lambda f: f["price_total"])[:MAX_PACKAGE_FLIGHTS_SHOWN]
        if isinstance(flight, bool) or not isinstance(flight, int) or not 1 <= flight <= len(offered):
            return None, "bad_flight"
        base = next((o["price_total"] for o in options if _same_flight(o["legs"], reference)), None)
        if base is None:
            return None, "no_reference"   # the reference flight is not among the options read: there is nothing to measure the difference against
        delta, legs = offered[flight - 1]["price_total"] - base, offered[flight - 1]["legs"]
    adults_total = round(chosen_hotel["price_client"]) * adults
    total = adults_total + delta
    currency = chosen_hotel["price_currency"]
    nights = (date.fromisoformat(request["checkOut"]) - date.fromisoformat(request["checkIn"])).days
    who = f"{adults} adulto{'' if adults == 1 else 's'}"
    details = " · ".join(x for x in ("⭐" * chosen_hotel["stars"] if chosen_hotel["stars"] else "", chosen_hotel["board"], "Cancelación gratis" if chosen_hotel["free_cancellation"] else "") if x)
    airlines = " / ".join(dict.fromkeys(leg["airline"] for leg in legs if leg.get("airline"))) or "Vuelo"
    flight_lines = ([f"✈️ {airlines}"] + [line.strip() for line in _option_lines({"legs": legs}, "")[:-1]]) if legs else []
    money = lambda amount: _money(amount, currency)   # noqa: E731
    shared = [f"*{chosen_hotel['hotel_name']}*"] + ([details] if details else []) + flight_lines
    price_line = f"💰 Total aproximado {money(total)} para {who} ({money(round(total / adults))} por persona, impuestos incluidos)"
    mine = ([f"*Combinación elegida en {request['destination']}*", f"{_date_range(request['checkIn'], request['checkOut'])} · {nights} noches · {who}", ""] + shared + [price_line]
            + ([f"🧾 Tu comisión {money(chosen_hotel['commission_amount'])} por persona" + (" (con el vuelo de referencia: otro vuelo puede cambiarla)" if delta else "")] if chosen_hotel["commission_amount"] else [])
            + ["", f"Cuenta aproximada: el hotel {money(adults_total)}" + (f" {'más' if delta >= 0 else 'menos'} {money(abs(delta))} de diferencia del vuelo" if flight is not None else " con el vuelo de referencia") + ". El portal no vuelve a calcular la lista al cambiar de vuelo: confirma el precio final ahí antes de cotizar.",
               "", "👇 Abajo va la copia para tu cliente, sin tu comisión."])
    client = ([f"Hola, esta es la opción de paquete de vuelo y hotel para {request['destination']}, del {_long_date(request['checkIn'])} al {_long_date(request['checkOut'])} ({nights} noches, {who}):", ""] + shared + [price_line, "", "Precio aproximado, sujeto a disponibilidad y a confirmación al reservar."])
    return ["\n".join(mine), "\n".join(client)], None


def fares_request(conn, tenant_id: int, person_id: int, option: int, *, now: datetime | None = None) -> tuple[dict | None, str | None]:
    """The search that reads the fares of ONE of the flight options the person last received (the number it had in the message: cheapest first, after the filters). `(request, None)`, or `(None, reason)` with
    reason `no_search` (no flight-only result of the last 6 hours) or `bad_option`. The request is the same trip with `faresFor`: the option's price and legs, which is how the page tells it apart."""
    now = now or datetime.now(timezone.utc)
    with conn.cursor() as cur:
        cur.execute("SELECT request, result FROM portal_quote_jobs WHERE tenant_id = %s AND vendedor_id = %s AND status = 'received' AND received_at > %s AND request->>'mode' = 'flights' AND request->'faresFor' IS NULL ORDER BY received_at DESC, id DESC LIMIT 1",
                    (tenant_id, person_id, now - RESULT_FRESH))
        row = cur.fetchone()
    if row is None or not row[1].get("ok") or not row[1].get("flights"):
        return None, "no_search"
    request, result = row
    filters = request.get("filters") or {}
    shown = sorted(apply_flight_filters(result["flights"], filters) if filters else result["flights"], key=lambda f: f["price_total"])[:OPTIONS_SHOWN]
    if isinstance(option, bool) or not isinstance(option, int) or not 1 <= option <= len(shown):
        return None, "bad_option"
    chosen = shown[option - 1]
    signature = {"price_total": chosen["price_total"], "currency": chosen["currency"], "legs": [{key: leg[key] for key in ("airline", "from", "to", "depart", "arrive")} for leg in chosen["legs"]]}
    return {**{k: v for k, v in request.items() if k != "filters"}, "faresFor": signature}, None


def refine_latest(conn, tenant_id: int, person_id: int, filters: dict, *, now: datetime | None = None) -> tuple[str | None, dict | None]:
    """The person's latest RECEIVED search, filtered again with `filters` (they replace the earlier ones). Returns `(text, None)`; `(None, None)` when there is none fresh enough (RESULT_FRESH: the prices have moved and
    the person searches again); or `(None, previous_request)` when the portal was asked more narrowly then than these filters need now (it never sent the wider options), so the SAME trip must be searched again.
    Nothing is searched and nothing is written: it is the stored result seen through other filters."""
    now = now or datetime.now(timezone.utc)
    with conn.cursor() as cur:
        cur.execute("SELECT request, result FROM portal_quote_jobs WHERE tenant_id = %s AND vendedor_id = %s AND status = 'received' AND received_at > %s AND request->'faresFor' IS NULL ORDER BY received_at DESC, id DESC LIMIT 1",
                    (tenant_id, person_id, now - RESULT_FRESH))
        row = cur.fetchone()
    if row is None:
        return None, None
    request, result = row
    mode = request.get("mode", "hotels")
    foreign = {k: v for k, v in filters.items() if k not in _for_mode(filters, mode)}   # hotel filters over a flight, flight filters over a hotel: said, not applied
    foreign_note = ("\n\n" + (FILTERS_NOT_FOR_FLIGHTS if mode == "flights" else FLIGHT_FILTERS_NOT_HERE)) if foreign else ""
    filters = _for_mode(filters, mode)
    if mode == "packages":   # the flight part is ticked in the picker: the stored alternatives answer a narrower request, never a wider one or a luggage filter the search lacked
        stored_flight = request.get("flight_query") or {}
        needed_flight = portal_query({k: v for k, v in filters.items() if k in FLIGHT_FILTER_KEYS}, "flights")
        if needed_flight and not result.get("flight_options"):
            return None, request
        if not query_covers(stored_flight, needed_flight) or needed_flight.get("baggage") != stored_flight.get("baggage"):
            return None, request
    if mode == "flights":
        stored, needed = request.get("portal_query") or {}, portal_query(filters, "flights")
        if not query_covers(stored, needed) or needed.get("baggage") != stored.get("baggage"):   # code cannot check the luggage: a luggage filter the search did not have needs the portal
            return None, request
        request = {key: value for key, value in request.items() if key not in ("filters", "portal_query")}
        if filters:
            request["filters"] = filters
        return _with_note(request, result, foreign_note), None
    package_installments = bool(filters.get("pay_in_installments")) and request.get("mode") == "packages"
    if package_installments:   # never tried on the package pages: said, not applied
        filters = {k: v for k, v in filters.items() if k != "pay_in_installments"}
    if not query_covers(request.get("portal_query") or {}, portal_query(filters, request.get("mode", "hotels"))):
        return None, request
    request = {key: value for key, value in request.items() if key not in ("filters", "portal_query", "flight_query")}
    if filters:
        request["filters"] = filters
    installments_note = "\n\n" + NO_INSTALLMENTS_IN_PACKAGES if package_installments else ""
    return _with_note(request, result, installments_note + foreign_note), None
