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
from staff_bot_v2 import portal_format as fmt

JOB_TTL = timedelta(hours=6)   # a link works for six hours (Edgar, 2026-10-30: a yesterday's link read the portal and the answer never came): it is single-use and the prices are read when it is tapped, so the wait costs nothing
MAX_OPEN_JOBS = 5            # per person: more is a loop or an abuse, not a use
MAX_NIGHTS = 60
MAX_HOTELS = 50              # the result keeps this many cards; the message shows OPTIONS_SHOWN
MAX_LEGS = 4
OPTIONS_SHOWN = 5
OTHER_PLATFORMS = ("Travel Inn", "Xiinbal")   # the platforms besides HotelDO whose answers can travel inside a result (`result["others"]`)
MAX_RESULT_BYTES = 200_000
GENERIC_HOTELDO_HOST = "es-hoteldo.e-agencias.com"   # the default of every franchise (panel_links.DEFAULT_LINKS): the real address carries the agency's code
HOTELDO_HOST = re.compile(r"^[a-z0-9][a-z0-9-]*\.e-agencias\.com$")
FAILURES = {
    "challenge": "HotelDO pidió una verificación en tu navegador. Resuélvela ahí y vuelve a tocar el enlace.",
    "no_results": "HotelDO no mostró resultados para esa búsqueda (puede que no haya disponibilidad o que tu sesión haya vencido). Revísalo en el portal o pídeme otra búsqueda.",
    "wrong_page": "No pude llegar a la página de resultados de HotelDO. Vuelve a tocar el enlace.",
    "no_availability": "HotelDO no mostró disponibilidad para esas fechas (las plataformas solo publican hasta cierta fecha por delante, y puede que estén agotadas). Pídeme otras fechas.",
    "error": "No pude leer los resultados de HotelDO. Vuelve a tocar el enlace o pídeme otra búsqueda.",
    "fare_option_not_found": "No encontré ese vuelo en el portal (la lista puede haber cambiado) o no ofrece otras tarifas. Pídeme la búsqueda otra vez.",
    # the walk to HotelDO's own quotation (document 55): where it stopped
    "quote_hotel_not_found": "No encontré ese hotel en la lista del portal (cambió el orden o ya no está), así que no armé la cotización de HotelDO. Pídeme los paquetes otra vez.",
    "quote_room_not_found": "No encontré la tarifa de ese hotel en el portal, así que no armé la cotización de HotelDO.",
    "quote_flight_not_found": "No encontré ese vuelo entre las opciones del portal, así que no armé la cotización de HotelDO. Pídeme los paquetes otra vez.",
    "quote_fare_mismatch": "La tarifa que HotelDO tiene seleccionada para ese vuelo no es la del precio que te di, así que no armé la cotización de HotelDO. Hazla a mano en el portal.",
    "quote_fare_not_found": "No encontré en el portal la tarifa de ese vuelo que lleva el equipaje que pediste, así que no armé la cotización de HotelDO (saldría sin ese equipaje). Hazla a mano en el portal.",
    "quote_form_empty": "El formulario de cotización de HotelDO no trae tus datos de agente. Llénalo tú en el portal y toca Generar.",
    "quote_not_created": "Toqué Generar pero HotelDO no mostró la cotización. Revisa «Mis cotizaciones» en el portal por si sí se creó.",
    "quote_stuck": "El portal no avanzó como esperaba y detuve el recorrido. No se compró nada. Vuelve a tocar el enlace o hazla a mano en el portal.",
}
QUOTATION_URL = re.compile(r"https://([a-z0-9][a-z0-9-]*\.e-agencias\.com)/quotations/(PR[A-Za-z0-9]{10,80})")   # the public page HotelDO makes for a quotation (seen on 2026-10-29: the id of the checkout it came from)
MONTHS = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre"]


# The price search at the portals is PAUSED (2026-11-26, Edgar): the feature is still in development. While True, the agent's tools that START a search (`request_portal_quote`, `request_flight_fares`) answer that it is not available and create
# no job, so nothing is opened, read or sent; what was already received (refining a stored result, the text for the client) keeps working. A constant in the code on purpose, not an environment switch (no new flags: the way back is a change that is
# reviewed and deployed): to turn the search on again set it to False, put the line back in `wording.CAPABILITIES` and update `test_portal_search_paused.py`.
SEARCH_PAUSED = True
SEARCH_PAUSED_ERROR = ("searching HotelDO is paused for now: the feature is still in development. Tell the person in ONE short line that the price search is not available yet, and do not offer it again. "
                       "Do not look the prices up anywhere else and do not state any.")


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
FILTER_KEYS = ("min_stars", "all_inclusive", "meal_plan", "max_total", "min_rating", "free_cancellation", "pay_in_installments", *FLIGHT_FILTER_KEYS)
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
# The portal's «Alimentación» filter has five options (read on the live portal, 2026-10-29): All inclusive, Desayuno, Pensión completa, Media pensión, Sólo hospedaje. The person's key -> the portal's code. Full board has no code
# here: it was never read from the address bar, so it stays with `apply_filters`. A hotel with no meal plan shows nothing on its card (it is «sólo hospedaje»).
MEAL_PLANS = {"breakfast": "B", "half_board": "M", "room_only": "H", "full_board": None}
PORTAL_RATING = (6, 7, 8, 9)                  # «6 o más» ... «9 o más»
PORTAL_INSTALLMENTS = "prepaid_installments"  # «pagar a meses»: read from the address bar on 2026-10-28; it CHANGES the price (the same hotel went from $20,560 to $21,788, about 6 % more: the financed price)
NO_INSTALLMENTS_IN_PACKAGES = "No puedo filtrar por pagar a meses en paquetes: revísalo en el portal."   # the parameter was only tried on the hotel-only route
PORTAL_SORT = "total_price_ascending"         # cheapest first (seen working on the hotel-only route; the package route is checked by the extension's test against the real page)


def portal_query(filters: dict | None, mode: str = "hotels") -> dict:
    """The parameters of the portal's address for these filters, as lists of values. What the portal cannot filter (an exact rating such as 8.5, anything in a package that was not checked) stays with
    `apply_filters`, which always runs on what arrives, so the message is right even if a parameter is ignored. «Cheapest first» is always asked.
    The budget and free cancellation were read from the address bar and tried on the HOTEL-ONLY route (2026-10-28: `&total_price_range=0-40000` kept every result under 40,000, the portal moving the minimum to its
    cheapest; `&roompack_tags=free_cancellation`). Free cancellation was checked on the PACKAGE route too (2026-10-29: 21 of 21 hotels with «Reserva flexible» against 10 of 21 without it), so it goes in both; the budget
    is not checked on the package pages (the price there is per person), so it stays with `apply_filters` there."""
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
    if filters.get("free_cancellation") and mode in ("hotels", "packages"):
        query["roompack_tags"] = ["free_cancellation"]
    if mode == "hotels":
        if filters.get("max_total") is not None:
            query["total_price_range"] = [f"0-{int(filters['max_total'])}"]
        if filters.get("pay_in_installments"):
            query["payment_type"] = [PORTAL_INSTALLMENTS]
    stars = filters.get("min_stars")
    if stars is not None and stars >= 2:
        query["stars"] = [s for s in PORTAL_STARS if int(s) >= stars]
    if filters.get("all_inclusive"):
        query["meal_plans"] = ["A"]
    elif MEAL_PLANS.get(filters.get("meal_plan")):
        query["meal_plans"] = [MEAL_PLANS[filters["meal_plan"]]]
    rating = filters.get("min_rating")
    if rating is not None:
        floor = [r for r in PORTAL_RATING if r <= rating]
        if floor:   # the portal's bound is the highest option not above the person's (8.5 asks the portal for «8 o más»; the exact 8.5 is applied by code)
            query["rate_score"] = [str(max(floor))]
    query["sorting"] = [PORTAL_SORT]
    return query


HOTEL_PAGE = 20   # the cards the portal renders on load (the extension reads them without scrolling: 20 or 21 were seen on 2026-10-28 and 29): a result this big may be only the first page of more
FLIGHT_PAGE = MAX_FLIGHTS


def query_covers(stored: dict, needed: dict, *, complete: bool = True) -> bool:
    """Can the result stored from a search made with `stored` answer filters that need `needed`? Only if every constraint the portal applied then is still wanted now, at least as narrowly: a wider filter would
    need options the portal never sent. The payment type is not a narrowing: it changes the PRICES, so the stored result answers only a request that asks for exactly the same one.
    `complete`: the stored result holds EVERY option the portal has for that search. When it is only the first page (the cheapest ones), a narrower filter applied in code would miss what the portal would put on that
    page (the 5-star hotels are not among the 20 cheapest of all), so only the very same constraints are answered from it; anything else is a new search."""
    if ("payment_type" in stored) != ("payment_type" in needed):
        return False
    if not complete and {k: v for k, v in stored.items() if k != "sorting"} != {k: v for k, v in needed.items() if k != "sorting"}:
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
    if raw.get("meal_plan") is not None:
        if raw["meal_plan"] not in MEAL_PLANS:
            raise PortalQuoteError("El plan de alimentos debe ser desayuno, media pensión, pensión completa o solo hospedaje (todo incluido es otro filtro).")
        if out.get("all_inclusive"):
            raise PortalQuoteError("Elige un solo plan de alimentos: todo incluido, desayuno, media pensión, pensión completa o solo hospedaje.")
        out["meal_plan"] = raw["meal_plan"]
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
    if filters.get("meal_plan"):
        parts.append({"breakfast": "solo desayuno", "half_board": "media pensión", "full_board": "pensión completa", "room_only": "sin alimentos (solo hospedaje)"}[filters["meal_plan"]])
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
    """The options that meet the filters code can check on what arrived: the stops, the airline (any leg), the airport of departure and the luggage. The luggage is what the page showed of each leg (the icons, or the sentences of the
    narrow layout): a leg that SAYS it lacks the asked luggage fails; a leg whose luggage was not read passes, because the portal's own filter answered for it. It matters for the flight a package's prices include: the portal
    pins it on top of its picker even when it does not have the luggage that was ticked (checked on the live portal, 2026-10-29). A luggage filter the stored result lacks still needs a new search."""
    def meets(option: dict) -> bool:
        if "max_stops" in filters:
            for leg in option["legs"]:
                n = fmt.stops_of(leg["stops"])
                if n is None or n > filters["max_stops"]:
                    return False
        if filters.get("airlines"):
            wanted = [_plain(n) for n in filters["airlines"]]
            if not any(w in _plain(leg["airline"]) or _plain(leg["airline"]) in w for w in wanted for leg in option["legs"] if leg["airline"]):
                return False
        if filters.get("airports") and option["legs"][0]["from"] not in filters["airports"]:
            return False
        return True

    def luggage(option: dict) -> dict | None:
        """The option itself when its listed fare has the luggage on EVERY leg (a leg whose luggage was not read passes: the portal's own filter answered for it); else the option priced with its cheapest fare that
        has it (the extra added to its total, the luggage of that fare on every leg, `fare_extra` on the first leg for the message); else None. The portal lists a flight with the luggage on one way and not on the
        other (2026-10-31: Viva with carry-on out, Aeroméxico with the backpack back): the option that has it both ways is the one with a better fare, which the dialog of each flight tells."""
        want = filters.get("baggage")
        if not want:
            return option
        if all((fmt.baggage_kinds(leg.get("baggage")) is None) or (want in fmt.baggage_kinds(leg.get("baggage"))) for leg in option["legs"]):
            return option
        word = {"carry_on": "mano", "checked": "document"}[want]
        better = [f for f in option.get("fares") or [] if f["extra"] > 0 and any(word in str(b).lower() for b in f["baggage"])]
        if not better:
            return None
        best = min(better, key=lambda f: f["extra"])
        legs = [{**leg, "baggage": list(best["baggage"])} for leg in option["legs"]]
        legs[0] = {**legs[0], "fare_extra": best["extra"]}
        return {**option, "price_total": option["price_total"] + best["extra"], "legs": legs}

    return [o for o in (luggage(o) for o in options if meets(o)) if o is not None]


def _board_is(board: str, plan: str) -> bool:
    """Is this card's meal plan the one asked for? The card's wording, as the extension normalises it («Desayuno», «Media Pension», «Pension Completa»); a hotel with no meal plan shows nothing (or says so)."""
    plain = _plain(board)
    if plan == "breakfast":
        return plain.startswith("desayuno")
    if plan == "half_board":
        return "media pension" in plain
    if plan == "full_board":
        return "pension completa" in plain
    return plain == "" or any(word in plain for word in ("hospedaje", "alojamiento", "sin comidas", "sin alimentos", "solo habitacion"))


def apply_filters(hotels: list[dict], filters: dict, *, adults: int, minors: int) -> tuple[list[dict], list[str]]:
    """The cards that meet EVERY filter, and notes for what could not be applied. The budget is for the whole party: a hotel-only price already is; a package price is per person, so it is multiplied by everybody
    who travels (with minors the portal's price per person is the party's average, so adults + minors times it is the party's total: checked on the live portal on 2026-10-29)."""
    notes: list[str] = []
    budget = filters.get("max_total")

    def meets(h: dict) -> bool:
        if "min_stars" in filters and h["stars"] < filters["min_stars"]:
            return False
        if filters.get("meal_plan") and not _board_is(h["board"], filters["meal_plan"]):
            return False
        if filters.get("all_inclusive") and h["board"] != "Todo Incluido":   # «Todo Incluido (opcional)» is an upgrade, not what is quoted
            return False
        if budget is not None:
            party_total = h["price_client"] * (adults + minors if h["price_basis"] == "per_person" else 1)
            if party_total > budget:
                return False
        if "min_rating" in filters and (h.get("rating") is None or h["rating"] < filters["min_rating"]):
            return False
        if filters.get("free_cancellation") and h["free_cancellation"] is not True:
            return False
        return True

    return [h for h in hotels if meets(h)], notes


# ----------------------------------------------------------------------------- the request

MAX_DAYS_AHEAD = 350   # HEURISTIC from one measurement (Edgar's HotelDO, 2026-11-03): a package searched 250 days ahead answered, one 355 and one 380 days ahead landed on the portal's «alternatives» page (no availability). The airlines open about 331 days ahead (Delta Vacations says so); the real limit of each platform lies between 250 and 355 days and was not pinned down.


def _a_year_earlier(day: date) -> date:
    try:
        return day.replace(year=day.year - 1)
    except ValueError:   # 29 February
        return day.replace(year=day.year - 1, day=28)


def too_far_text(check_in: date, check_out: date, today: date, *, searched: bool = False) -> str:
    """What the person is told when the dates are further ahead than the platforms publish (Edgar, 2026-11-03: «las plataformas solo publican hasta cierta fecha, ¿quisiste decir 2026?»). Written by code, never by the model. If the same days a year earlier are still ahead, it offers them;
    `searched`: the portal already answered «no availability» (the sentence then says it was searched and found nothing, not that it was not tried)."""
    asked = _date_range(check_in.isoformat(), check_out.isoformat())
    lead = (f"HotelDO no mostró disponibilidad del {asked}: " if searched else f"Del {asked} todavía no hay nada que buscar: ") + "las plataformas solo publican hasta cierta fecha (más o menos un año por delante)."
    earlier_in, earlier_out = _a_year_earlier(check_in), _a_year_earlier(check_out)
    if earlier_in >= today:
        return f"{lead} ¿Quisiste decir del {_date_range(earlier_in.isoformat(), earlier_out.isoformat())}? Dime si es esa fecha y la busco."
    return f"{lead} Dime otra fecha y la busco."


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
    if (check_in - today).days > MAX_DAYS_AHEAD:   # known to find nothing: asked BEFORE searching (3 minutes of three browsers for an answer that is «no availability»)
        raise PortalQuoteError(too_far_text(check_in, check_out, today))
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
        cur.execute("SELECT count(*) FROM portal_quote_jobs WHERE tenant_id = %s AND vendedor_id = %s AND status = 'link_sent' AND expires_at > %s AND request->'prefetch' IS NULL", (tenant_id, person_id, now))
        if not request.get("prefetch") and cur.fetchone()[0] >= MAX_OPEN_JOBS:
            raise PortalQuoteError("Tienes varias búsquedas abiertas. Toca los enlaces que ya te mandé o espera unos minutos.", 429)
        token = secrets.token_urlsafe(32)
        cur.execute("INSERT INTO portal_quote_jobs (tenant_id, vendedor_id, portal, request, token_hash, expires_at) VALUES (%s, %s, 'hoteldo', %s, %s, %s) RETURNING id",
                    (tenant_id, person_id, Jsonb(request), _hash(token), now + JOB_TTL))
        job_id = cur.fetchone()[0]
    conn.commit()
    return job_id, token


def build_link(host: str, job_id: int, token: str, request: dict, base_url: str, *, now: datetime | None = None) -> str:
    """The link the person taps: the search, the job and the token travel in the fragment (it never reaches the portal's server), and so does the moment it stops working (`exp`, seconds since 1970): the extension
    says it expired and reads nothing, instead of searching the portal for an answer the server will refuse."""
    payload = {**{k: v for k, v in request.items() if k not in ("filters", "portal_query", "flight_query", "portal_host", "prefetch")}, "query": request.get("portal_query") or {}, "job": job_id, "token": token, "exp": int(((now or datetime.now(timezone.utc)) + JOB_TTL).timestamp()), "callback": f"{base_url.rstrip('/')}/api/portal-quotes/{job_id}/results"}
    if request.get("flight_query"):
        payload["flightQuery"] = request["flight_query"]
    encoded = base64.urlsafe_b64encode(json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode()).decode().rstrip("=")
    return f"https://{host}/#v={encoded}"


def build_open_link(host: str, job_id: int, token: str, request: dict, base_url: str) -> str:
    """The link the bot sends: SHORT (`/q/<job>.<token>`, about 100 characters; Edgar, 2026-10-30: the long one, about 1,000, did not fit three to a message). The server already holds the job, so it builds the long
    link when this one is opened (`open_payload`) and hands it to the page that opens it in Firefox (`open_link`). `host` and `request` are kept in the signature of the old long form."""
    return f"{base_url.rstrip('/')}/q/{job_id}.{token}"


SHORT_CODE = re.compile(r"^(\d{1,9})\.([A-Za-z0-9_-]{20,100})$")


def open_payload(conn, code: str, base_url: str, *, now: datetime | None = None) -> tuple[tuple[str, str] | None, str | None]:
    """What a short link opens: `((host, payload), None)` where `payload` is the long link's fragment (the search, the job, the single-use token, the moment it stops working, where to post), or `(None, reason)`:
    `bad` (not a short link of ours: nothing is looked up), `gone` (no such job, a wrong token, already used or expired: the person asks for another). The token travels in the path, so it is in the server's access log:
    it only lets the browser post the result of THIS job once, and the job lives six hours.
    A job made before the host was kept in its request has none: it is `gone` too."""
    found = SHORT_CODE.match(code or "")
    if not found:
        return None, "bad"
    job_id, token = int(found.group(1)), found.group(2)
    now = now or datetime.now(timezone.utc)
    with conn.cursor() as cur:
        cur.execute("SELECT request, token_hash, status, expires_at, created_at FROM portal_quote_jobs WHERE id = %s", (job_id,))
        row = cur.fetchone()
    if row is None or not hmac.compare_digest(_hash(token), row[1]) or row[2] != "link_sent" or row[3] <= now:
        return None, "gone"
    request, host = row[0], row[0].get("portal_host")
    if not isinstance(host, str) or not HOTELDO_HOST.match(host):
        return None, "gone"
    if request.get("mode") == "session":   # a link that hands the signed-in session over (portal_session.py), not a search
        from staff_bot_v2 import portal_session
        return (host, portal_session.fragment(job_id, token, base_url, now=row[4], searching=bool(request.get("pending")))), None
    plain = build_link(host, job_id, token, request, base_url, now=row[4])   # `exp` counted from the moment the job was made, as the long link always did
    return (host, plain.split("#v=", 1)[1]), None


# ----------------------------------------------------------------------------- the result

def _number(value, low: float, high: float) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not low <= value <= high:
        raise PortalQuoteError("resultado inválido")
    return float(value)


PHOTO_BUTTON_LABEL = "📷 Ver fotos"
PHOTO_BUTTON_BODY = "¿Quieres ver las fotos de las opciones?"
PHOTO_BUTTON = re.compile(r"ph:(\d+)")


def photo_sets(request: dict, result: dict) -> list[dict]:
    return photo_report(request, result)[0]


def photo_report(request: dict, result: dict) -> tuple[list[dict], list[int]]:
    """The photos of the options of a hotel or package search (Edgar, 2026-11-03: a button «📷 Ver fotos» and ONE collage of four photos per option, instead of up to five loose photos each): `[{number, name, refs}]`,
    `number` being the option's number in the message and `refs` its photo references (`photo_collage`), at most one set per hotel (two options can be the same hotel with another flight: its photos are sent once, with
    the first). An option without photos has no set. A multi-platform answer has them too: each option brings those of the portal it came from."""
    if not result.get("ok") or request.get("mode") not in ("hotels", "packages"):
        return [], []
    from staff_bot_v2 import photo_collage, portal_packages
    picks = portal_packages.curate(request, result) if request["mode"] == "packages" else portal_packages.curate_hotels(request, result)
    sets, shown, without = [], set(), []
    for number, pick in enumerate(picks or [], 1):
        name = pick["hotel"]["hotel_name"]
        refs = photo_collage.clean(pick["hotel"].get("photos"))
        if refs and name not in shown:
            shown.add(name)
            sets.append({"number": number, "name": name, "refs": refs})
        elif not refs and name not in shown:
            without.append(number)   # `photo_sets` is the sets; this is the options (by number) that have no photos to show
    return sets, without


PHOTO_FRESH = timedelta(hours=6)   # as long as an option is current (`STALE_BUTTON`)


def _job_for_photos(conn, tenant_id: int, job_id: int, person_id: int | None = None):
    with conn.cursor() as cur:
        if person_id is None:
            cur.execute("SELECT request, result, received_at FROM portal_quote_jobs WHERE id = %s AND tenant_id = %s AND status = 'received'", (job_id, tenant_id))
        else:
            cur.execute("SELECT request, result, received_at FROM portal_quote_jobs WHERE id = %s AND tenant_id = %s AND vendedor_id = %s AND status = 'received'", (job_id, tenant_id, person_id))
        return cur.fetchone()


def photos_reply(conn, tenant_id: int, person_id: int, job_id: int, base_url: str, now: datetime | None = None) -> tuple[list[dict], list[int]] | None:
    """What a tap on «📷 Ver fotos» sends: one picture per option (its collage), with the option's number and hotel as the caption. None when that search is not the person's, is not a received search or is more than
    six hours old. Otherwise `(attachments, the numbers of the options that have no photos)`."""
    from staff_bot_v2 import photo_collage
    row = _job_for_photos(conn, tenant_id, job_id, person_id)
    now = now or datetime.now(timezone.utc)
    if row is None or not row[2] or now - row[2] > PHOTO_FRESH or row[0].get("mode") not in ("hotels", "packages"):
        return None
    sets, without = photo_report(row[0], row[1])
    return [{"url": photo_collage.photo_url(base_url, tenant_id, job_id, s["number"]), "caption": f"{s['number']}. {s['name']}"[:200], "name": f"opcion-{s['number']}.jpg"} for s in sets], without


def collage_for(conn, tenant_id: int, job_id: int, number: int) -> bytes | None:
    """The collage of option `number` of a stored search: its photo references are read back from the stored result (never from the address) and composed. None when the search or the option is not there or no photo can be read."""
    from staff_bot_v2 import photo_collage
    row = _job_for_photos(conn, tenant_id, job_id)
    if row is None or row[0].get("mode") not in ("hotels", "packages"):
        return None
    chosen = next((s for s in photo_sets(row[0], row[1]) if s["number"] == number), None)
    return photo_collage.compose(chosen["refs"]) if chosen else None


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
    from staff_bot_v2 import photo_collage
    photos = photo_collage.clean(raw.get("photos"))   # HotelDO's picture ids or an address on the portals' own image hosts that matches a fixed pattern (`photo_collage`), never any other address
    return {"hotel_name": name, "photos": photos, "stars": stars, "rating": rating, "board": _text(raw.get("board"), 0, 40), "price_client": _number(raw.get("price_client"), 1, 10_000_000),
            "price_base": _number(raw.get("price_base", 0), 0, 10_000_000), "commission_amount": _number(raw.get("commission_amount", 0), 0, 10_000_000),
            "price_currency": currency, "price_basis": basis, "taxes_included": raw.get("taxes_included") is True, "free_cancellation": raw.get("free_cancellation") is True,
            "sponsored": raw.get("sponsored") is True, "notice": _text(raw.get("notice"), 0, 400)}   # `notice`: the charges the hotel makes on arrival, in the portal's words (`hoteldo_json`)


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
    option = {"price_total": _number(raw.get("price_total"), 1, 10_000_000), "currency": currency, "legs": [_leg(leg) for leg in legs]}
    fares = raw.get("fares")
    if fares is not None:   # the fares read in the option's dialog (document 55): what each costs more, for the whole party, and the luggage it includes
        if not isinstance(fares, list) or len(fares) > 8:
            raise PortalQuoteError("resultado inválido")
        option["fares"] = [{"extra": _number(f.get("extra", 0), 0, 10_000_000), "baggage": [_text(b, 0, 40) for b in (f.get("baggage") or [])][:4]} for f in fares if isinstance(f, dict)]
    return option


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


def _platforms_of(raw: dict, mode: str, result: dict) -> dict:
    """Adds to a cleaned result what says the search was made in more than HotelDO: `multi`, `missing` (the platforms that gave nothing) and `others` (the answers of the other platforms, each cleaned the same way)."""
    if raw.get("multi") is True and mode in ("hotels", "packages", "flights"):   # the search was made in more than HotelDO (even if only HotelDO's came back): no pictures and no HotelDO links
        result["multi"] = True
        if isinstance(raw.get("missing"), list):   # the platforms that gave nothing after the retries: the answer says so
            result["missing"] = [name for name in raw["missing"] if name in OTHER_PLATFORMS]
    others = raw.get("others")
    if isinstance(others, dict) and others and mode in ("hotels", "packages", "flights"):   # the same search made in other platforms (Travel Inn, Xiinbal), each in this same shape: a platform that cannot be read is left out, not the answer
        kept = {}
        for name, part in list(others.items())[:len(OTHER_PLATFORMS)]:
            if name in OTHER_PLATFORMS and isinstance(part, dict):
                try:
                    cleaned = clean_result({k: v for k, v in part.items() if k != "others"}, mode)
                except PortalQuoteError:
                    continue
                if (cleaned.get("hotels") or cleaned.get("flights")):
                    kept[name] = cleaned
        if kept:
            result["others"] = kept
    return result


def clean_result(raw, mode: str = "hotels") -> dict:
    """What the browser sent, rebuilt: either `{"ok": False, "reason": ...}` or `{"ok": True, "hotels": [...], "flight": [...]}` (a flight-only search: `"flights": [...]` and no hotels). Anything else is refused."""
    if not isinstance(raw, dict):
        raise PortalQuoteError("resultado inválido")
    if raw.get("ok") is not True:
        reason = raw.get("reason")
        failed = {"ok": False, "reason": reason if reason in FAILURES else "error"}
        detail = raw.get("detail")
        if isinstance(detail, str) and detail.strip():   # what the page showed when the walk could not go on: it travels so the cause is read from the message (text only, cut, no markup)
            failed["detail"] = re.sub(r"[\u0000-\u001f<>]", " ", detail).strip()[:700]
        return failed
    if mode == "session":   # the cookies of the person's signed-in portal tab: kept encrypted by `receive_result`, never returned
        from staff_bot_v2 import portal_session
        try:
            return {"ok": True, "hotels": [], "flight": [], "cookies": portal_session.clean_cookies(raw.get("cookies")), "probe": portal_session.clean_probe(raw.get("probe"))}
        except ValueError:
            raise PortalQuoteError("resultado inválido")
    if mode == "quote":   # the address of the quotation HotelDO made, and the total the portal showed for the trip
        url = raw.get("quote_url")
        if not isinstance(url, str) or not QUOTATION_URL.fullmatch(url):
            raise PortalQuoteError("resultado inválido")
        total = raw.get("total")
        return {"ok": True, "hotels": [], "flight": [], "quote": {"url": url, "total": _number(total, 1, 10_000_000) if total is not None else None}}
    if mode == "flights" and raw.get("fares") is not None:   # the fares of ONE flight (document 55): the extension opened its fare dialog and read the cards
        return {"ok": True, "hotels": [], "flight": [], "flights": [], "fares": _fares(raw["fares"])}
    if mode == "flights":
        flights = raw.get("flights")
        if not isinstance(flights, list) or not 1 <= len(flights) <= MAX_FLIGHTS:
            raise PortalQuoteError("resultado inválido")
        return _platforms_of(raw, mode, {"ok": True, "hotels": [], "flight": [], "flights": [_flight_option(f) for f in flights]})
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
    return _platforms_of(raw, mode, result)


def _long_date(day: str) -> str:
    d = date.fromisoformat(day)
    return f"{d.day} de {MONTHS[d.month - 1]} de {d.year}"


def _money(amount: float, currency: str) -> str:
    return f"${round(amount):,} {currency}"


def _amount(amount: float, currency: str) -> str:
    """«$16,605» for pesos, with the currency only when it is not pesos."""
    return f"${round(amount):,}" + ("" if currency == "MXN" else f" {currency}")


def _render_fares(request: dict, result: dict) -> str:
    """The fares of one flight, written by code. The total of a fare is the flight's price plus its extra per traveller times the adults (checked on the live portal: Basic +$725 over $6,687 for 2 adults = $8,137, the dialog's own total); with minors the portal prices them differently, so only the extra per person is said."""
    fares, adults, minors = result["fares"], request["adults"], len(request["childAges"])
    who = f"{adults} adulto{'' if adults == 1 else 's'}" + (f" y {minors} menor{'' if minors == 1 else 'es'}" if minors else "")
    sig = request["faresFor"]
    legs = sig["legs"]
    lines = [f"*Tarifas del vuelo de {fmt.airlines_of(legs)}*", f"{_date_range(request['checkIn'], request['checkOut'])} ({who})"]
    for i, leg in enumerate(legs):
        lines.append(fmt.leg_line({**leg, "days_later": leg.get("days_later", 0)}, "Ida" if i == 0 else "Vuelta", fmt.day_label(request["checkIn"] if i == 0 else request["checkOut"])))
    for i, item in enumerate(fares["items"], start=1):
        cabin = f", {item['cabin']}" if item["cabin"] else ""
        lines += ["", f"*{i}. {item['name']}{cabin}*"]
        if minors:
            lines.append("💰 Ya incluida en el precio del vuelo" if not item["extra"] else f"💰 +{_money(item['extra'], fares['currency'])} por persona sobre el precio del vuelo")
        else:
            total = fares["base_total"] + item["extra"] * adults
            lines.append(f"💰 {_money(total, fares['currency'])} en total" + (f" (+{_money(item['extra'], fares['currency'])} por persona)" if item["extra"] else " (la tarifa del precio de la lista)"))
        lines.append(fmt.baggage_line(item["baggage"]) or "🎒 Solo mochila")   # a fare that lists nothing includes only what fits under the seat
    if minors:
        lines += ["", "(El total con menores se confirma al reservar.)"]
    lines += ["", "Precio vigente hoy; se confirma al reservar. Los boletos de avión no son reembolsables."]
    return "\n".join(lines)


def _render_flights(request: dict, result: dict) -> str:
    """The options of a flight-only search as the person reads them: cheapest first, the portal's final price for the whole party (read 2026-10-28: 2 adults, MXN$6,687 = the price per adult plus taxes, twice)."""
    adults, children = request["adults"], len(request["childAges"])
    who = f"{adults} adulto{'' if adults == 1 else 's'}" + (f" y {children} menor{'' if children == 1 else 'es'}" if children else "")
    lines = [f"Hola, estas son las opciones de vuelo de {request['origin']} a {request['destination']}, ida el {_long_date(request['checkIn'])} y regreso el {_long_date(request['checkOut'])} ({who}):"]
    from staff_bot_v2 import portal_flights
    filters = request.get("filters") or {}
    options, why = portal_flights.eligible(request, result)
    if why == "airports":   # leaves from the asked airports (or city) and comes back to them (MEX and AIFA are both Ciudad de México; Toluca is not)
        label = fmt.asked_airports(request)[1]
        return "\n".join(lines + ["", f"Ninguno de los vuelos del portal sale de {label} y regresa a {label}: revísalos en el portal."])
    if filters:
        counted = f" De {len(result['flights'])} opciones, {len(options)} cumplen." if len(options) != len(result["flights"]) else ""
        lines.append(f"Filtros: {describe_flight_filters(filters)}.{counted}")
        if not options:
            return "\n".join(lines + ["", "Ninguna cumple esos filtros. Dime si quito alguno y te las vuelvo a buscar."])
    origin = fmt.main_origin(result)
    for i, option in enumerate(sorted(options, key=lambda f: f["price_total"])[:OPTIONS_SHOWN], start=1):
        lines += ["", f"*{i}. {fmt.header(option['legs'])}*", f"💰 {_money(option['price_total'], option['currency'])} en total"] + fmt.flight_lines(option["legs"], request["checkIn"], request["checkOut"], origin=origin)
    lines += ["", "Precio vigente hoy; se confirma al reservar. Los boletos de avión no son reembolsables."]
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
    """The answer as the messages the person gets: ONE, always (Edgar, 2026-10-29: two at once was too much to read). A package search: the three finished packages (`portal_packages`), or the full list when they cannot
    be made. A hotel-only search: the list with the commission of each option. The text for the client (without the commission) comes when they pick one: `portal_packages.package_for_client` and `hotel_for_client`."""
    if request.get("mode") == "session":
        return [("Listo, buscando las mejores opciones..." if request.get("pending") else "Listo.") if result["ok"] else "No pude guardar tu sesión de HotelDO. Vuelve a tocar el enlace."]
    if result["ok"] and request["mode"] == "packages":
        from staff_bot_v2 import portal_packages
        picks = portal_packages.curate(request, result)
        if picks:
            return [portal_packages.render_curated(request, result, picks)]
    if result["ok"] and request["mode"] == "hotels":
        from staff_bot_v2 import portal_packages
        picks = portal_packages.curate_hotels(request, result)
        if picks:
            return [portal_packages.render_curated_hotels(request, result, picks)]
    if result["ok"] and request["mode"] == "quote":
        return render_quote(request, result)
    if result["ok"] and request["mode"] == "flights" and not request.get("faresFor"):
        from staff_bot_v2 import portal_flights
        picks = portal_flights.curate(request, result)
        if picks:
            return [portal_flights.render_curated(request, result, picks)]
    return [render_result(request, result)]


def totals_agree(portal: float | None, expected: float) -> bool:
    """The portal's total for the trip is what Voyage said (a few pesos of rounding): the same rule as the extension's `totalsAgree`."""
    return portal is not None and expected > 0 and abs(portal - expected) <= max(50, expected * 0.01)


def render_quote(request: dict, result: dict) -> list[str]:
    """HotelDO's own quotation as the person receives it (Edgar, 2026-10-31: «juntar el mensaje para el cliente y el enlace en un solo mensaje»): ONE message to forward as it is, the trip in a line and the public address
    (hotel, flights, price and no commission are on that page), with the one-line notes the franchise's contract obliges it to tell the client (the flight is not refundable, a rate without free cancellation). When the
    total the portal showed is not the one Voyage had said, a second message, for the person alone, says it (a difference is said, never hidden)."""
    from staff_bot_v2 import portal_packages
    quote, found = request["quote"], result["quote"]
    nights = (date.fromisoformat(request["checkOut"]) - date.fromisoformat(request["checkIn"])).days
    what = "vuelo" if quote.get("flightOnly") else "hotel" if quote.get("hotelOnly") else "paquete de vuelo y hotel"
    notes = ["Precio vigente hoy; se confirma al reservar."]
    if quote.get("legs"):
        notes.append("La parte aérea no es reembolsable ni transferible, y las tarifas pueden cambiar sin previo aviso.")
    if not quote.get("flightOnly") and not quote.get("freeCancellation"):
        notes.append("Esta tarifa de hotel no tiene cancelación gratis.")
    message = "\n".join([f"Hola, esta es la opción de {what} para {request['destination']}", f"{_date_range(request['checkIn'], request['checkOut'])} ({nights} noches, {portal_packages._who(request)})", "", found["url"], "", " ".join(notes)])
    messages = [message]
    if found["total"] is not None and not totals_agree(found["total"], quote["total"]):
        messages.append(f"⚠️ El total en HotelDO es {_money(found['total'], quote.get('currency', 'MXN'))} y mi mensaje decía {_money(quote['total'], quote.get('currency', 'MXN'))}: revisa la cotización antes de mandarla.")
    return messages


def _with_note(request: dict, result: dict, note: str) -> str:
    """The messages as one text, the note (what could not be done) at the end of the first one, which is the person's own."""
    messages = render_messages(request, result)
    messages[0] += note
    return MESSAGE_BREAK.join(messages)


def render_result(request: dict, result: dict) -> str:
    """The options as the person reads them on WhatsApp. Built by code from the stored result: the portal's own "Final cliente" figure, cheapest first, the flight of a package as the portal showed it."""
    if not result["ok"]:
        if result["reason"] == "no_availability" and request.get("checkIn") and request.get("checkOut"):   # far ahead: say so and offer the year before (written by code)
            today = datetime.now(timezone.utc).date()
            first, last = date.fromisoformat(request["checkIn"]), date.fromisoformat(request["checkOut"])
            if (first - today).days > MAX_DAYS_AHEAD - 100:
                return too_far_text(first, last, today, searched=True)
        return FAILURES[result["reason"]] + (f"\n\n(Lo que vi: {result['detail']})" if result.get("detail") else "")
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
    plan, shift = None, 0.0
    if request["mode"] == "packages":   # which flight the prices include and how the others differ: `portal_packages.flight_plan`
        from staff_bot_v2 import portal_packages
        plan = portal_packages.flight_plan(request, result)
        shift = plan["shift"]
    shown = sorted(candidates, key=lambda h: h["price_client"])[:OPTIONS_SHOWN]
    for i, hotel in enumerate(shown, start=1):
        money = lambda amount: _money(amount, hotel["price_currency"])   # noqa: E731
        details = " · ".join(x for x in ("⭐" * hotel["stars"] if hotel["stars"] else "", hotel["board"], "Cancelación gratis" if hotel["free_cancellation"] else "") if x)
        taxes = " (impuestos incluidos)" if hotel["taxes_included"] else ""
        per_person = hotel["price_basis"] == "per_person"
        lines += ["", f"*{i}. {hotel['hotel_name']}*"] + ([details] if details else [])
        if per_person:   # a package: the portal's price per person is the party's average with minors, so times everybody it is the party's total (checked on the live portal, 2026-10-29); `shift`: the prices moved to a flight that leaves from and returns to the asked city
            party = adults + children
            lines.append(f"💰 {_amount(hotel['price_client'] * party + shift, hotel['price_currency'])} en total" + (f", {party} personas" if party > 1 else ""))
        else:
            lines.append(f"💰 Total {money(hotel['price_client'])}{taxes}")
        if for_agent and hotel["commission_amount"]:   # «Tu Comisión» of the portal's card: the whole stay in a hotel, per person in a package
            if per_person:
                lines.append(f"🧾 Comisión {_amount(hotel['commission_amount'] * (adults + children), hotel['price_currency'])}")
            else:
                lines.append(f"🧾 Tu comisión {money(hotel['commission_amount'])} ({round(hotel['commission_amount'] / hotel['price_client'] * 100)} %)")
    legs = plan["legs"] if plan else (result.get("flight") or [])
    origin = fmt.main_origin(result)
    if plan and plan["warning"]:
        lines += ["", plan["warning"]]
    if legs:
        lines += ["", "✈️ *Vuelo incluido en esos precios*", fmt.header(legs)] + fmt.flight_lines(legs, request["checkIn"], request["checkOut"], origin=origin)
    if plan and result.get("flight_options"):
        flight_filters = {k: v for k, v in all_filters.items() if k in FLIGHT_FILTER_KEYS}
        lines += ["", "✈️ *Otros vuelos*"] + ([f"Filtros: {describe_flight_filters(flight_filters)}."] if flight_filters else [])
        if not plan["measurable"]:
            lines.append("No pude medir cuánto cambia el precio con cada vuelo: revísalos en el portal.")
        elif not plan["offered"]:
            lines.append("Ninguna opción de vuelo cumple esos filtros.")
        elif not plan["others"]:
            lines.append("No hay otros vuelos aparte del que ya incluyen esos precios.")
        else:
            lines.append("Si el cliente prefiere otro, súmale esto al total de cualquier hotel:")
            for i, (option, delta) in enumerate(plan["others"], start=1):
                change = f"+{_amount(delta, option['currency'])}" if delta > 0 else (f"−{_amount(-delta, option['currency'])} (más barato)" if delta < 0 else "Mismo precio")
                lines += ["", f"*Vuelo {i}: {fmt.header(option['legs'])}*", change] + fmt.flight_lines(option["legs"], request["checkIn"], request["checkOut"], origin=origin)
            if for_agent:
                lines += ["", "Dime \"el hotel 2 con el vuelo 1\" y te doy el total ya sumado."]
    if for_agent and request["mode"] == "hotels":   # the FULL list of a hotel-only search (the answer itself is the three of `portal_packages.curate_hotels`): its numbers are its own
        lines += ["", "Dime el número del hotel de esta lista y te mando el texto para tu cliente."]
    lines += ["", "Precio vigente hoy; se confirma al reservar."]
    return "\n".join(lines)


def agent_data(conn, tenant_id: int, person_id: int) -> dict:
    """The person's own name, phone (the last ten digits of their WhatsApp) and e-mail, as HotelDO's quotation form wants them. Only what exists: an empty field is left out and the extension stops there."""
    with conn.cursor() as cur:
        cur.execute("SELECT nombre, email, whatsapp FROM vendedores WHERE id = %s AND tenant_id = %s", (person_id, tenant_id))
        row = cur.fetchone()
    if not row:
        return {}
    name, email, whatsapp = row
    digits = re.sub(r"\D", "", whatsapp or "")
    data = {"name": (name or "").strip()[:80], "phone": digits[-10:] if len(digits) >= 10 else "", "email": (email or "").strip()[:120]}
    return {k: v for k, v in data.items() if v}


MIN_PREFETCH_VERSION = (0, 9, 13)   # the first extension that walks the quotations a search asks for (document 55): older ones ignore the order, so nothing is promised to them


def _version_tuple(text: str | None) -> tuple[int, int, int] | None:
    found = re.fullmatch(r"(\d+)\.(\d+)\.(\d+)", (text or "").strip())
    return tuple(int(part) for part in found.groups()) if found else None


def receive_result(conn, job_id: int, token: str, payload, *, now: datetime | None = None, base_url: str | None = None, extension_version: str | None = None) -> dict:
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
            if result["ok"] and request.get("mode") == "quote" and QUOTATION_URL.fullmatch(result["quote"]["url"]).group(1) != request.get("portal_host"):
                raise PortalQuoteError("resultado inválido")   # a quotation of another portal is never forwarded: only the address the job was made for
        except PortalQuoteError:
            conn.rollback()
            raise
        if request.get("mode") == "session" and result["ok"]:
            from staff_bot_v2 import portal_session
            try:
                saved = portal_session.store(cur, tenant_id, person_id, request.get("portal_host") or "", result.pop("cookies"), now=now)
            except portal_session.SessionKeyMissing:
                conn.rollback()
                raise PortalQuoteError("no disponible", 503)   # no key to encrypt with: nothing is stored and the job stays open
            result = {"ok": True, "hotels": [], "flight": [], "saved": saved, "probe": result.get("probe")}   # the job keeps how many and the NAMES the browser gave (the probe), never the cookies
        stored = {**result, "extension": "server" if extension_version == "server" else re.sub(r"[^0-9.]", "", str(extension_version or ""))[:20],
                  "awake": re.sub(r"[^A-Za-z0-9:_ ./-]", "", str(payload.get("awake") or "") if isinstance(payload, dict) else "")[:40]}   # whether the background tone ran on that phone («on», «off», «none» or «error: …»)   # which version of the extension answered: asked for when a phone did not do what the latest one does (2026-10-31); nothing else reads it
        cur.execute("UPDATE portal_quote_jobs SET status = %s, result = %s, received_at = %s WHERE id = %s AND tenant_id = %s", ("received" if result["ok"] else "failed", Jsonb(stored), now, job_id, tenant_id))
        number = person_numbers.reply_number(cur, tenant_id, person_id)
        if not number:
            cur.execute("SELECT whatsapp FROM vendedores WHERE id = %s AND tenant_id = %s", (person_id, tenant_id))
            found = cur.fetchone()
            number = found[0] if found else None
    retrying = bool(request.get("prefetch")) and not result["ok"] and (request["prefetch"].get("attempt", 1) < 2) and bool(base_url) and bool(request.get("portal_host"))   # a failed quotation made ahead is tried once more before anyone is told
    if number and (not request.get("prefetch") or (request.get("notify") and not retrying)):   # a quotation made ahead is kept, not written to the person, unless they already asked for it (it is then sent as it arrives)
        parts = [message.body for body in render_messages(request, result) for message in wording.text_messages(body)]
        for i, body in enumerate(parts):
            outbound.enqueue_message(conn, tenant_id, person_id, number, "text", {"body": body}, sort_order=i, idempotency_key=f"portal_quote:{job_id}:{i}", commit=False)
        if not request.get("prefetch") and photo_sets(request, result):   # the photos are not sent: the person asks for them (one collage per option, `photos_reply`)
            outbound.enqueue_message(conn, tenant_id, person_id, number, "buttons", {"body": PHOTO_BUTTON_BODY, "buttons": [{"id": f"ph:{job_id}", "label": PHOTO_BUTTON_LABEL}]},
                                     sort_order=len(parts), idempotency_key=f"portal_quote_photos:{job_id}", commit=False)
    conn.commit()
    reply = {"status": "received" if result["ok"] else "failed"}
    current = (99, 0, 0) if extension_version == "server" else _version_tuple(extension_version)   # the server's own browser is always current; an extension that does not say its version (before 0.9.15) is an old one
    if base_url:
        from staff_bot_v2 import extension_updates, portal_prefetch
        newest = extension_updates.latest_version()
        if newest and (current is None or current < newest[0]):
            # Firefox cannot be made to update an extension (no button on Android, no API to ask, a check once a day at most): so the server says it every time, in the answer for the browser (a button on the panel) and,
            # at most every twelve hours, to the person by WhatsApp, both with the one-tap install address of the newest signed version (Edgar, 2026-10-31).
            reply["update"] = {"version": ".".join(str(n) for n in newest[0]), "url": f"{base_url.rstrip('/')}/extension/{newest[1]}"}
            if number and not request.get("prefetch"):
                portal_prefetch.enqueue_update_note(conn, tenant_id, person_id, number, base_url, extension_version)
    if retrying:
        from staff_bot_v2 import portal_prefetch
        again = portal_prefetch.retry(conn, tenant_id, person_id, request, base_url, now=now)
        if again:
            reply["followups"] = [again]   # the browser that is making the quotations makes this one next
    if base_url and result["ok"] and request.get("mode") in ("hotels", "packages", "flights") and not request.get("faresFor"):
        from staff_bot_v2 import portal_prefetch
        if current is None or current < MIN_PREFETCH_VERSION:   # it cannot make the quotations ahead (the note to update was written above)
            return reply
        made = portal_prefetch.followups(conn, tenant_id, person_id, request, base_url, search_job=job_id, now=now)   # the quotations of the top options, for the browser to make next
        if made:
            reply["followups"] = made   # the buttons come later, when every one of these quotations has settled (`buttons_when_ready`, called below as each arrives), or after a while if they never do
            if number:
                portal_prefetch.enqueue_late_buttons(conn, tenant_id, person_id, number, request["mode"], len(made), job_id)
    if number and (request.get("prefetch") or {}).get("search"):
        from staff_bot_v2 import portal_prefetch
        portal_prefetch.buttons_when_ready(conn, tenant_id, person_id, number, request["prefetch"]["search"])   # a quotation made ahead settled: were they all?
    return reply


def _received_flight(conn, tenant_id: int, person_id: int, option: int, now: datetime | None):
    """The trip and ONE of the flight options the person last received (the number it had in the message: cheapest first, after the filters), with the signature that tells it apart on the page.
    `(request, signature, None)` or `(None, None, reason)`: `no_search` (no flight-only result of the last 6 hours) or `bad_option`."""
    now = now or datetime.now(timezone.utc)
    with conn.cursor() as cur:
        cur.execute("SELECT request, result FROM portal_quote_jobs WHERE tenant_id = %s AND vendedor_id = %s AND status = 'received' AND received_at > %s AND request->>'mode' = 'flights' AND request->'faresFor' IS NULL ORDER BY received_at DESC, id DESC LIMIT 1",
                    (tenant_id, person_id, now - RESULT_FRESH))
        row = cur.fetchone()
    if row is None or not row[1].get("ok") or not row[1].get("flights"):
        return None, None, "no_search"
    request, result = row
    if result.get("others") or result.get("multi"):   # several platforms: no HotelDO fares or quotation to bring
        return None, None, "multi"
    from staff_bot_v2 import portal_flights
    picks = portal_flights.curate(request, result)   # the numbers of the message the person got: its flights (the cheapest, the most comfortable, the best), or the cheapest five when there is nothing to choose from
    shown = [pick["option"] for pick in picks] if picks else sorted(portal_flights.eligible(request, result)[0], key=lambda f: f["price_total"])[:OPTIONS_SHOWN]
    if isinstance(option, bool) or not isinstance(option, int) or not 1 <= option <= len(shown):
        return None, None, "bad_option"
    chosen = shown[option - 1]
    signature = {"price_total": chosen["price_total"], "currency": chosen["currency"], "legs": [{key: leg[key] for key in ("airline", "from", "to", "depart", "arrive")} for leg in chosen["legs"]]}
    return request, signature, None


def fares_request(conn, tenant_id: int, person_id: int, option: int, *, now: datetime | None = None) -> tuple[dict | None, str | None]:
    """The search that reads the fares of ONE of the flight options the person last received. `(request, None)`, or `(None, reason)` with reason `no_search` or `bad_option`.
    The request is the same trip with `faresFor`: the option's price and legs, which is how the page tells it apart."""
    request, signature, problem = _received_flight(conn, tenant_id, person_id, option, now)
    if request is None:
        return None, problem
    return {**{k: v for k, v in request.items() if k != "filters"}, "faresFor": signature}, None


def flight_quote_request(conn, tenant_id: int, person_id: int, option: int, *, now: datetime | None = None) -> tuple[dict | None, str | None]:
    """The job that makes HotelDO's own quotation of ONE flight-only option (document 55): the same trip, the option's legs and the total that was said (the fare the page lists it with, the one selected in its
    «Selecciona tu tarifa» dialog). Mode `quote`, `flightOnly`. `(request, None)` or `(None, reason)` (no_search, bad_option)."""
    request, signature, problem = _received_flight(conn, tenant_id, person_id, option, now)
    if request is None:
        return None, problem
    quote = {"hotel": f"Vuelo {request['origin']} - {request['destination']}", "legs": signature["legs"], "flightOnly": True, "freeCancellation": False, "total": float(signature["price_total"]), "currency": signature["currency"]}
    return {"mode": "quote", "destination": request["destination"], "origin": request["origin"], "checkIn": request["checkIn"], "checkOut": request["checkOut"], "adults": request["adults"], "childAges": request["childAges"],
            "portal_query": request.get("portal_query") or {}, "quote": quote}, None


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
        if not query_covers(stored_flight, needed_flight, complete=len(result.get("flight_options") or []) < FLIGHT_PAGE) or needed_flight.get("baggage") != stored_flight.get("baggage"):
            return None, request
    if mode == "flights":
        stored, needed = request.get("portal_query") or {}, portal_query(filters, "flights")
        if not query_covers(stored, needed, complete=len(result.get("flights") or []) < FLIGHT_PAGE) or needed.get("baggage") != stored.get("baggage"):   # code cannot check the luggage: a luggage filter the search did not have needs the portal
            return None, request
        request = {key: value for key, value in request.items() if key not in ("filters", "portal_query")}
        if filters:
            request["filters"] = filters
        return _with_note(request, result, foreign_note), None
    package_installments = bool(filters.get("pay_in_installments")) and request.get("mode") == "packages"
    if package_installments:   # never tried on the package pages: said, not applied
        filters = {k: v for k, v in filters.items() if k != "pay_in_installments"}
    if not query_covers(request.get("portal_query") or {}, portal_query(filters, request.get("mode", "hotels")), complete=len(result.get("hotels") or []) < HOTEL_PAGE):
        return None, request
    request = {key: value for key, value in request.items() if key not in ("filters", "portal_query", "flight_query")}
    if filters:
        request["filters"] = filters
    installments_note = "\n\n" + NO_INSTALLMENTS_IN_PACKAGES if package_installments else ""
    return _with_note(request, result, installments_note + foreign_note), None
