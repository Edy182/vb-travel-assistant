# -*- coding: utf-8 -*-
"""HotelDO's flight options as its OWN service gives them (explored live from the worker on 2026-11-05, read-only; Edgar's Las Vegas package search, 2 adults, from MEX).

The flight picker asks `/shop/flights-busquets/api/v1/web/search-trips` (JSON; `pagination` has `itemsCount`/`itemsPerPage`, and the call takes `limit`, `offset`, `baggage`, `outboundAirports`). Each `items[].item` carries `routeChoices` (`OUTBOUND` and `INBOUND`, each with `routes[selectedRouteIndex - 1]`: `departure`/`arrival`
(`airportCode`, local `date`), `airlines`, `stopsCount`, `daysDifference` and `baggageInfo` with `backpackType`, `carryonType`, `quantity`) and `priceDetail.totalFare.amount` (the package's final price for the whole party with the cheapest hotel and THAT flight; `differenceAmount` is
the gap against the flight the page had selected, which is the item with `bookingInfoMap[*].selectedAlternative`). The extension's read of the picker's DOM came back with no options on that search (the markup it looks for was not there), so every platform used its single reference flight, none had the checked bag
Edgar asked for and the answer said so. This turns the JSON into the options `portal_quotes` already reads (`legs` with `airline`, `from`, `to`, `depart`, `arrive`, `stops`, `days_later`, `baggage`; `price_total`). Pure functions: no browser, no network. `portal_runner.Runner` does the fetching.
Declared, not measured: the airline names for the codes below are the ones HotelDO's own page showed («Volaris», «Viva»); a code that is not in the table is shown as the code. A flight with a stop uses the first segment's airline."""
from __future__ import annotations

import re
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

SEARCH_TRIPS = "/shop/flights-busquets/api/v1/web/search-trips"
PAGE = 10        # the picker's own `limit`
MAX_PAGES = 4    # 40 options: the cheapest ones leave at night, and the hours rule needs some to choose from; more than this is a bound, not a need
AIRLINES = {"Y4": "Volaris", "VB": "Viva", "AM": "Aeroméxico", "AA": "American Airlines", "DL": "Delta Air Lines", "UA": "United Airlines", "F9": "Frontier Airlines", "NK": "Spirit Airlines", "WN": "Southwest", "AS": "Alaska Airlines",
            "B6": "JetBlue", "AC": "Air Canada", "AV": "Avianca", "CM": "Copa Airlines", "IB": "Iberia", "AF": "Air France", "KL": "KLM", "LH": "Lufthansa", "BA": "British Airways", "LA": "LATAM", "TK": "Turkish Airlines"}


def page_url(url: str, offset: int) -> str:
    """The same call with another `offset`."""
    parts = urlsplit(url)
    query = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if k != "offset"] + [("offset", str(offset))]
    return urlunsplit(parts._replace(query=urlencode(query)))


def offsets_missing(data: dict) -> list[int]:
    """The offsets still to ask for so that up to `MAX_PAGES` pages of the call are in; empty when `pagination` is not what it was."""
    page = data.get("pagination") if isinstance(data, dict) else None
    if not isinstance(page, dict) or not all(isinstance(page.get(k), int) and page[k] > 0 for k in ("itemsCount", "itemsPerPage")):
        return []
    pages = min(-(-page["itemsCount"] // page["itemsPerPage"]), MAX_PAGES)
    return [n * page["itemsPerPage"] for n in range(1, pages)]


def _clock(date) -> str | None:
    found = re.match(r"\d{4}-\d{2}-\d{2}T(\d{2}:\d{2})", date) if isinstance(date, str) else None
    return found.group(1) if found else None


def baggage_of(info) -> list[str]:
    """What the leg includes, in the portal's own sentences (the words `portal_format.baggage_kinds` reads): the backpack, the carry-on and the checked bag."""
    info = info if isinstance(info, dict) else {}
    checked = (isinstance(info.get("quantity"), (int, float)) and info["quantity"] > 0) or str(info.get("baggageInfoType") or "").startswith("INCLUDED")
    return ["Incluye una mochila o bolsa" if info.get("backpackType") == "INCLUDED" else "No incluye una mochila o bolsa",
            "Incluye equipaje de mano" if info.get("carryonType") == "INCLUDED" else "No incluye equipaje de mano",
            "Incluye equipaje para documentar" if checked else "No incluye equipaje para documentar"]


def leg_of(choice) -> dict | None:
    """One direction (`routeChoices[i]`) as a leg; None when it lacks what a leg needs."""
    if not isinstance(choice, dict):
        return None
    routes = choice.get("routes")
    index = choice.get("selectedRouteIndex")
    route = routes[index - 1] if isinstance(routes, list) and isinstance(index, int) and 1 <= index <= len(routes) else (routes[0] if isinstance(routes, list) and routes else None)
    if not isinstance(route, dict):
        return None
    start, end = route.get("departure") or {}, route.get("arrival") or {}
    depart, arrive = _clock(start.get("date")), _clock(end.get("date"))
    origin, target = start.get("airportCode"), end.get("airportCode")
    if not (isinstance(origin, str) and isinstance(target, str) and re.fullmatch(r"[A-Z]{3}", origin) and re.fullmatch(r"[A-Z]{3}", target) and depart and arrive):
        return None
    segments = route.get("segments") if isinstance(route.get("segments"), list) else []
    code = (segments[0].get("airlineCode") if segments and isinstance(segments[0], dict) else None) or next(iter(route.get("airlines") or []), "")
    stops = route.get("stopsCount") if isinstance(route.get("stopsCount"), int) else max(0, len(segments) - 1)
    days = route.get("daysDifference") if isinstance(route.get("daysDifference"), int) and 0 <= route["daysDifference"] <= 3 else 0
    return {"airline": AIRLINES.get(code, str(code))[:40], "from": origin, "to": target, "depart": depart, "arrive": arrive, "stops": "Directo" if not stops else f"{stops} Escala" + ("s" if stops > 1 else ""),
            "days_later": days, "baggage": baggage_of(route.get("baggageInfo"))}


def option_of(entry) -> dict | None:
    """One `items[]` entry as `{"price_total", "legs"}` (outbound then return), None when it cannot be read."""
    item = entry.get("item") if isinstance(entry, dict) else None
    if not isinstance(item, dict):
        return None
    by_type = {c.get("type"): c for c in item.get("routeChoices") or [] if isinstance(c, dict)}
    legs = [leg_of(by_type.get("OUTBOUND")), leg_of(by_type.get("INBOUND"))]
    total = ((item.get("priceDetail") or {}).get("totalFare") or {}).get("amount")
    if not all(legs) or isinstance(total, bool) or not isinstance(total, (int, float)) or total <= 0:
        return None
    return {"price_total": float(total), "currency": "MXN", "legs": legs}


def options_of(bodies: list[dict]) -> list[dict]:
    """The distinct flights of every body seen (the page's own calls, the unfiltered one included: it carries the flight the page had selected), cheapest first."""
    seen: dict[tuple, dict] = {}
    for body in bodies:
        for entry in (body.get("items") if isinstance(body, dict) else None) or []:
            option = option_of(entry)
            if option is None:
                continue
            key = tuple((leg["from"], leg["depart"], leg["to"], leg["arrive"], leg["airline"]) for leg in option["legs"])
            if key not in seen or option["price_total"] < seen[key]["price_total"]:
                seen[key] = option
    return sorted(seen.values(), key=lambda o: o["price_total"])
