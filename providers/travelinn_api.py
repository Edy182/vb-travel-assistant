# -*- coding: utf-8 -*-
"""Travel Inn's hotel list as its OWN service gives it (explored live from the worker on 2026-11-03).

The results page does not build its list: it asks `hotel-api.web-travel.com/filter/v2/list` (JSON, 20 hotels per page, `totalHotels`, `pageSize`, `page`) and draws what comes back. The scraper used to read the page's
cards: only the first page (20 of 27 for Edgar's Cancún search, and it read 15), no board when the card did not write it («Elite», «Estándar» instead of «Todo incluido»), and no rating. The same service, asked from the page
itself (`fetch` in the page's context: same cookies, same headers), answers 50 hotels per call with, for each: `price` (per person, the whole stay), `stars`, `surveyAverage` (out of 5), `mainPhoto`, `hasFreeCancellation`, `uri`
and `rates[]` with `mealPlanCode` («I» all inclusive, «L» breakfast, «E» room only, the codes of the portal's own meal-plan filters) and `totalRoomRate`.
Declared: the sort parameter `orderBy` changes nothing (tried), so the order is ours; the hotel's page is `/paquete/<uri>/detalle/habitaciones`; the package's flight is the same for every hotel of the list (the rows added here take the
flight of the first row the scraper read, as `provider_results` already assumes).
Pure functions: no browser, no network. The scraper (`browser_agent._tinn_complete_from_api`) does the fetching and calls these."""
from __future__ import annotations

import math
import re
import unicodedata
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

PAGE_SIZE = 50   # the service honoured 50 per call (tried); the page itself asks 20
MEAL_BOARD = {"I": "Todo Incluido", "L": "Desayuno", "E": ""}   # the codes of the portal's own meal-plan filters (`#mealplans_I`, `_L`, `_E`)


def page_url(list_url: str, page: int, size: int = PAGE_SIZE) -> str:
    """The same call the page made, asking for `size` hotels from `page` (same filters, same dates, same people)."""
    parts = urlsplit(list_url)
    query = dict(parse_qsl(parts.query, keep_blank_values=True))
    query.update(page=str(page), pageSize=str(size))
    return urlunsplit(parts._replace(query=urlencode(query)))


def pages_needed(total: int, size: int = PAGE_SIZE) -> int:
    return max(1, math.ceil(max(0, int(total or 0)) / size))


def norm(name: str) -> str:
    """The hotel's name as a key: no accents, no punctuation, «&» as «y» (the card and the service can write the same hotel a little differently)."""
    plain = unicodedata.normalize("NFKD", (name or "").lower().replace("&amp;", "&")).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]", "", plain.replace("&", "y"))[:60]


def board_of(hotel: dict) -> str:
    """The meal plan of the hotel's cheapest rate (`price` is that rate's per-person price), in the words the bot uses; «» when the code is not one of the three the portal filters by."""
    rates = [r for r in hotel.get("rates") or [] if isinstance(r, dict)]
    if not rates:
        return ""
    cheapest = min(rates, key=lambda r: r.get("totalRoomRate") if isinstance(r.get("totalRoomRate"), (int, float)) else float("inf"))
    return MEAL_BOARD.get(str(cheapest.get("mealPlanCode") or "").upper(), "")


def rating_of(hotel: dict) -> float | None:
    """The guest rating on the 0-10 scale the bot uses (the service's is out of 5: ×2); None when it has none."""
    average = (hotel.get("surveyAverage") or {}).get("averageValue") if isinstance(hotel.get("surveyAverage"), dict) else None
    return round(float(average) * 2, 1) if isinstance(average, (int, float)) and 0 < average <= 5 else None


def row_of(hotel: dict, party: int, nights: int, flight_details: list[dict], base_commission_pct: float = 15.0) -> dict | None:
    """A hotel of the service as a row of the scraper's result, in the shape its card reader (`_scrape_hotel_card`) gives for a package: `price_per_night` is the card's displayed per-person price, `price_total` the stay for the whole party,
    `price_per_person` the card's own approximation (the total). `provider_results` reads `price_total` / party. The commission is the portal's base: the card's «+N % extra» tooltip is not in the service's answer, so the exact
    commission read (`with_exact_commission`) is what corrects it for the hotels that reach the three options. None when the hotel has no price."""
    price = hotel.get("price")
    if not isinstance(price, (int, float)) or price <= 0 or not hotel.get("name"):
        return None
    total = round(price * max(1, party), 2)
    photo = (hotel.get("mainPhoto") or {}).get("cloudUri") if isinstance(hotel.get("mainPhoto"), dict) else None
    stars = hotel.get("stars")
    return {"hotel_name": str(hotel["name"]).replace("&amp;", "&"), "stars": int(stars) if isinstance(stars, (int, float)) else 0, "board": board_of(hotel), "rating": rating_of(hotel),
            "price_per_night": round(price, 2), "price_type": "por_persona", "price_total": total, "price_per_person": total, "nights": nights, "price_currency": "MXN", "refundable": bool(hotel.get("hasFreeCancellation")),
            "zone": ((hotel.get("locationInfo") or {}).get("city") if isinstance(hotel.get("locationInfo"), dict) else "") or "", "commission_pct": base_commission_pct,
            "hotel_code": f"TI_{str(hotel['name'])[:8].upper().replace(' ', '')}", "supplier": "Travel Inn", "photos": [photo] if isinstance(photo, str) and photo else [], "flight_details": list(flight_details), "rooms": [],
            "uri": hotel.get("uri") or "", "from_api": True, "option_id": f"ti_{str(hotel['name'])[:15].lower().replace(' ', '_')}"}


def merge(results: list[dict], hotels: list[dict], *, party: int, nights: int, base_commission_pct: float = 15.0) -> tuple[list[dict], int]:
    """Completes the scraper's rows with the service's list: a row the scraper read keeps everything it read and gets the board, the rating and the photo it lacked; a hotel the scraper did not reach is added as a row of its own
    with the package's flight (the first the scraper read). Returns `(rows, how many were added)`. A hotel is the same hotel by its name without punctuation."""
    by_name = {norm(r.get("hotel_name")): r for r in results}
    flight = next((r["flight_details"] for r in results if r.get("flight_details")), [])
    added = 0
    for hotel in hotels:
        key = norm(hotel.get("name"))
        row = by_name.get(key)
        if row is not None:
            if not row.get("board"):
                row["board"] = board_of(hotel)
            if row.get("rating") in (None, ""):
                row["rating"] = rating_of(hotel)
            if hotel.get("uri"):
                row.setdefault("uri", hotel["uri"])
            continue
        if not flight:   # a package row without its flight would be priced as a hotel: only when the scraper read one
            continue
        made = row_of(hotel, party, nights, flight, base_commission_pct)
        if made is not None:
            results.append(made)
            by_name[key] = made
            added += 1
    return results, added
