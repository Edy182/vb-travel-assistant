"""The answers of the legacy scrapers (Travel Inn, Xiinbal) in the shape the bot already knows from HotelDO: what `portal_quotes.clean_result` returns, so `portal_packages.curate`, the renderers, the filters and the
flight differences work on them unchanged (document 55; Edgar, 2026-10-30: «homologar a la forma de respuesta que ya maneja HotelDO: las 3 opciones»).

Pure functions, no browser and no network: the scrapers run elsewhere and hand over their dictionaries. Facts this relies on, all read from the live portals on 2026-10-30:
- Travel Inn pays the agency 15 % of the hotel's price (taxes included in that price), plus the «+N % extra de comisión» of the hotels that carry that label in their card (all inclusive Riu Dunamar 15 %, All Ritmo 17 %,
  Krystal Cancún 18 %: the same for every room and meal plan of the hotel). A flight pays 0 %. Paying in installments lowers it; the bot quotes the single payment.
- Xiinbal hotel-only pays 15 % of the total (two hotels checked); in a package it varies by hotel (8.36 % and 12.03 % were seen) and it is only shown after choosing the option: it is NOT estimated here (0 until a scraper
  reads «Comisión base» of the summary and hands it over as `commission_amount`).
- Both portals give the total for the whole party («Precio total», «Total»), not per person: a package's `price_client` is that total divided by the party, which is what HotelDO's package cards say and what
  `portal_packages` multiplies back.
HEURISTICS (named): 15 % is measured on two portals and a handful of hotels, not on a contract; `days_later` is inferred from the arrival being earlier than the departure."""
from __future__ import annotations

import re

from staff_bot_v2 import portal_quotes as pq

BASE_COMMISSION_PCT = {"Travel Inn": 15.0, "Xiinbal": 15.0}   # hotel-only; a Xiinbal package is not estimated
INCLUDED_LUGGAGE = ["Mochila"]                                  # the fare Travel Inn lists first (Zero): the personal item only (read from its fares dialog); Basica and Plus add bags for an extra


def _party(request: dict) -> int:
    return request["adults"] + len(request["childAges"])


def _airline(name: str) -> str:
    return re.split(r"\s+-\s+", name or "", maxsplit=1)[0].strip()[:40]


def _clock(value) -> str | None:
    """«0:37» -> «00:37»: Xiinbal writes the hour with one digit before ten (2026-11-03: a flight landing at 0:37 and one at 1:20 were thrown away as «no time», and the package went out with no flight at all). None when it is not a time."""
    found = re.fullmatch(r"\s*(\d{1,2}):(\d{2})\s*", value) if isinstance(value, str) else None
    return f"{int(found.group(1)):02d}:{found.group(2)}" if found and int(found.group(1)) < 24 and int(found.group(2)) < 60 else None


def _leg(raw: dict, *, baggage: list[str] | None = None) -> dict | None:
    """One flight_details entry of a scraper as a leg of the shape `portal_quotes._leg` accepts; None when it lacks the airports or the times."""
    depart, arrive = _clock(raw.get("departure_time")), _clock(raw.get("arrival_time"))
    if not (re.fullmatch(r"[A-Z]{3}", raw.get("departure_airport") or "") and re.fullmatch(r"[A-Z]{3}", raw.get("arrival_airport") or "") and re.fullmatch(r"\d{2}:\d{2}", depart or "") and re.fullmatch(r"\d{2}:\d{2}", arrive or "")):
        return None
    stops = raw.get("stops")
    stops_text = "Directo" if not stops else f"{int(stops)} Escala" + ("s" if int(stops) > 1 else "")
    days = raw.get("days_later")
    if not isinstance(days, int):
        days = 1 if arrive < depart else 0   # a landing earlier than the take-off is the next day
    return {"airline": _airline(raw.get("airline")), "from": raw["departure_airport"], "to": raw["arrival_airport"], "depart": depart, "arrive": arrive, "stops": stops_text, "days_later": days, "baggage": list(baggage or [])}


def _legs(details: list[dict], baggage: list[str] | None = None) -> list[dict]:
    legs = [_leg(d, baggage=baggage) for d in details if d.get("direction") in ("ida", "vuelta")]
    return [leg for leg in legs if leg]


def _commission(raw: dict, price: float, *, package: bool) -> float:
    """What the portal leaves the agency on this hotel: the amount the scraper read when it has one, else the portal's percentage of the price (Travel Inn: its card's tier; Xiinbal: only in hotel-only)."""
    if isinstance(raw.get("commission_amount"), (int, float)) and raw["commission_amount"] > 0:
        return float(raw["commission_amount"])
    supplier = raw.get("supplier") or ""
    if supplier == "Xiinbal" and package:
        return 0.0
    pct = raw.get("commission_pct") if isinstance(raw.get("commission_pct"), (int, float)) else BASE_COMMISSION_PCT.get(supplier, 0.0)
    return round(price * pct / 100, 2)


BAGGAGE_LABELS = (("personal", "Mochila"), ("carry_on", "Equipaje de mano"), ("checked", "Equipaje documentado"))   # the words HotelDO's legs use, which the luggage filter reads


def fare_choice(fares: list[dict] | None, request: dict) -> tuple[float, list[str]] | None:
    """The fare of the flight to quote, from the fare families a portal showed: the one it had selected, or — when the person asked for carry-on or checked luggage — the cheapest that has it. Returns
    `(extra per person against the selected fare, the luggage it includes)`, or None when there are no fares. If no fare has what was asked the selected one stays (the flight then fails the luggage filter and the
    answer says so). Prices are per person for the round trip."""
    if not fares:
        return None
    base = next((f for f in fares if f.get("selected")), fares[0])
    key = {"carry_on": "carry_on", "checked": "checked"}.get((request.get("filters") or {}).get("baggage"))
    pick = base
    if key:
        having = [f for f in fares if f["includes"].get(key) and f.get("price_pp") is not None]
        if having:
            pick = min(having, key=lambda f: f["price_pp"])
    extra = 0.0
    if pick is not base and pick.get("price_pp") is not None and base.get("price_pp") is not None:
        extra = max(0.0, pick["price_pp"] - base["price_pp"])
    return round(extra, 2), [label for name, label in BAGGAGE_LABELS if pick["includes"].get(name)]


def _hotel(raw: dict, request: dict, *, package: bool, extra_pp: float = 0.0) -> dict | None:
    total = raw.get("price_total")
    if not isinstance(total, (int, float)) or total <= 0:
        return None
    price = (total / _party(request) + extra_pp) if package else total
    rating = raw.get("rating")
    return {"hotel_name": raw.get("hotel_name"), "photos": raw.get("photos") or [], "stars": int(raw.get("stars") or 0), "rating": rating if rating not in (None, "") else None, "board": raw.get("board") or "", "price_client": round(price, 2),
            "price_base": 0, "commission_amount": round(_commission(raw, total, package=package) / (_party(request) if package else 1), 2), "price_currency": raw.get("price_currency") or "MXN",
            "price_basis": "per_person" if package else "stay_total", "taxes_included": True, "free_cancellation": bool(raw.get("free_cancellation", raw.get("refundable"))), "sponsored": False}


PRICE_KEYS = ("price_total", "price_per_person", "price_per_night", "commission_amount", "price_pp", "extra", "extra_pp")


def to_pesos(raw: dict, rate=None) -> dict | None:
    """The scraper's answer with every amount multiplied by the day's USD to MXN rate (`rates.fetch_from_api`, the ECB reference through Frankfurter), or None when no rate can be had. Walks the nested rooms, flight options and fare families too."""
    if rate is None:
        from datetime import date
        from staff_bot_v2 import rates
        found = rates.fetch_from_api("USD", date.today())
        rate = float(found) if found else None
    if not rate:
        return None

    def scale(value):
        if isinstance(value, dict):
            return {k: (round(v * rate, 2) if k in PRICE_KEYS and isinstance(v, (int, float)) and not isinstance(v, bool) else scale(v)) for k, v in value.items()}
        if isinstance(value, list):
            return [scale(v) for v in value]
        return value
    out = scale(raw)
    out["currency_is_peso"] = True
    out["converted_from_usd_at"] = rate
    for row in out.get("results") or []:
        row["price_currency"] = "MXN"
        row["price_approximate"] = True
    return out


def hotels_result(raw: dict, request: dict) -> dict:
    """A hotel-only or package search of Travel Inn or Xiinbal as `clean_result` would give it. A package carries the flight of its first hotel as the flight the prices include (the legs the scraper read)."""
    package = request["mode"] == "packages"
    choice = fare_choice(raw.get("fares"), request) if package else None   # the fare family of the package's flight (Xiinbal): every hotel of the list shares the same flight
    extra = choice[0] if choice else 0.0
    paid = None
    if package and not choice and (request.get("filters") or {}).get("baggage") in ("carry_on", "checked"):
        # Travel Inn: the fare of the package's flight that has the luggage asked for, read once from the flight list (`flight_fare`): the same upgrade for every hotel, per person for the round trip
        paid = next((r["flight_fare"] for r in raw.get("results") or [] if isinstance(r.get("flight_fare"), dict) and isinstance(r["flight_fare"].get("extra_pp"), (int, float))), None)
        extra = float(paid["extra_pp"]) if paid else 0.0
    if raw.get("currency_is_peso") is False:   # Xiinbal's currency switch did not take, even asked three times: its amounts are DOLLARS (seen as «$560» for a Las Vegas package, 2026-11-05). They are converted at the day's reference rate (an ESTIMATE: the portal's own rate is not known); with no rate the answer is dropped rather than shown as pesos
        raw = to_pesos(raw)
        if raw is None:
            return {"ok": False, "hotels": [], "flight": []}
    hotels = [h for h in (_hotel(r, request, package=package, extra_pp=extra) for r in raw.get("results") or []) if h]
    filters = request.get("filters") or {}
    asked = "Todo Incluido" if filters.get("all_inclusive") else "Desayuno" if filters.get("meal_plan") == "breakfast" else ""
    if asked and raw.get("meal_filter_applied"):   # HEURISTIC, named: the portal's own meal-plan filter was applied, so the hotels it left are the ones that have that plan; its cards often show no plan (Travel Inn 59 of 245, Xiinbal 3 of 15). What would replace it: the plan of each room, read per hotel
        for hotel in hotels:
            hotel["board"] = hotel["board"] or asked
    payload = {"ok": bool(hotels), "hotels": hotels[:pq.MAX_HOTELS], "flight": []}
    if not hotels:
        return pq.clean_result({"ok": False, "reason": "no_results"}, request["mode"])
    if package:
        first = next((r for r in raw["results"] if _legs(r.get("flight_details") or [])), None)
        payload["flight"] = _legs(first["flight_details"], choice[1] if choice else None) if first else []
        same = lambda legs: [(l["from"], l["depart"], l["arrive"]) for l in legs]   # noqa: E731
        known = next((r["flight_baggage"] for r in raw["results"] if r.get("flight_baggage") and first and same(_legs(r.get("flight_details") or [])) == same(payload["flight"])), None)
        if paid and paid.get("baggage"):
            for leg in payload["flight"]:
                leg["baggage"] = list(paid["baggage"])   # the upgraded fare covers the round trip (the panel prices it «ida y regreso»)
        elif known and len(known) == len(payload["flight"]):   # Travel Inn names the fare of each leg on its reservation review: the luggage is that fare's (the flight is the same for every hotel of the list; only read from a hotel that has THIS flight)
            for leg, baggage in zip(payload["flight"], known):
                leg["baggage"] = list(baggage)
    return pq.clean_result(payload, request["mode"])


def _finalists(options: list[dict], request: dict, how_many: int) -> list[dict]:
    """The stored result keeps `how_many` round trips (the portal's page size), and Travel Inn's reader hands over hundreds: the ones kept are those that can win any of the three labels of
    `portal_flights.curate` (the cheapest, the one with the fewest discomforts, the lowest price once the discomforts are priced), then the next cheapest. The filters of the search are NOT applied here: a later
    refinement can only choose among these (declared limit)."""
    from staff_bot_v2 import portal_packages as pk
    party = _party(request)
    scored = [{"option": o, "penalty": pk._flight_penalty(o["legs"]), "key": pk._flight_key(o["legs"])} for o in options]
    for c in scored:
        c["adjusted"] = c["option"]["price_total"] + party * c["penalty"]
    orders = [lambda c: (c["option"]["price_total"], c["penalty"], c["key"]), lambda c: (c["penalty"], c["option"]["price_total"], c["key"]), lambda c: (c["adjusted"], c["option"]["price_total"], c["key"])]
    kept: list[dict] = []

    def add(order, n):
        for c in sorted(scored, key=order):
            if n == 0 or len(kept) >= how_many:
                break
            if not any(c is k for k in kept):
                kept.append(c)
                n -= 1

    add(orders[0], 3)
    add(orders[1], 3)
    add(orders[2], 4)
    add(orders[0], how_many)
    return [c["option"] for c in sorted(kept, key=orders[0])]


def flights_result(raw: dict, request: dict) -> dict:
    """A flight-only search of Travel Inn as `clean_result` would give it: each round trip with the party's total and the legs of its two flights."""
    options = []
    party = _party(request)
    for r in raw.get("results") or []:
        legs = _legs(r.get("flight_details") or [], INCLUDED_LUGGAGE)
        total = r.get("price_total")
        if len(legs) == 2 and isinstance(total, (int, float)) and total > 0:
            option = {"price_total": float(total), "currency": r.get("price_currency") or "MXN", "legs": legs}
            fares = [{"extra": round(f["extra_pp"] * party), "baggage": [label for key, label in BAGGAGE_LABELS if f.get(key)]}
                     for f in (r.get("fares") or []) if f.get("extra_pp")][:8]   # the dearer fares of the flight (Travel Inn's dialog), for the whole party: `portal_quotes` picks the cheapest that has the luggage that was asked for
            if fares:
                option["fares"] = fares
            options.append(option)
    if not options:
        return pq.clean_result({"ok": False, "reason": "no_results"}, "flights")
    return pq.clean_result({"ok": True, "flights": _finalists(options, request, pq.MAX_FLIGHTS)}, "flights")


def with_exact_commission(raw: dict, request: dict, read, *, rounds: int = 2) -> tuple[dict, dict]:
    """Ranks with the estimated commissions, asks `read(hotel_name)` for the exact one of the hotels that came out in the three packages (or hotels) and ranks again with them, until nothing new is asked
    (at most `rounds` times: a hotel whose exact commission is higher can enter the three). `read` returns `{"commission_pct": p}` (the portal's percentage of the price, the same for every rate of a hotel) or
    `{"commission_amount": a}` (the amount for the whole stay and party), or None when it could not read it: the estimate stays and it is not asked again. Returns `(result, what was read)`."""
    from staff_bot_v2 import portal_packages as pk
    package = request["mode"] == "packages"
    exact: dict[str, dict] = {}

    def merged() -> dict:
        rows = []
        for r in raw.get("results") or []:
            got = exact.get(r.get("hotel_name")) or {}
            rows.append({**r, **{k: v for k, v in got.items() if k in ("commission_pct", "commission_amount", "photos", "flight_baggage", "flight_fare")}})
        return {**raw, "results": rows}

    for _ in range(rounds):
        result = hotels_result(merged(), request)
        picks = (pk.curate(request, result) if package else pk.curate_hotels(request, result)) if result.get("ok") else None
        pending = [p["hotel"]["hotel_name"] for p in picks or [] if p["hotel"]["hotel_name"] not in exact]
        if not pending:
            break
        for name in pending:
            got = dict(read(name) or {})
            reference = got.pop("reference_total", None)
            row = next((r for r in raw.get("results") or [] if r.get("hotel_name") == name), {})
            if reference and got.get("commission_amount") and row.get("price_total"):   # the amount is for the rate that was opened: the ranked option may be another rate of the hotel, so the share of the price is kept
                got["commission_amount"] = round(got["commission_amount"] / reference * row["price_total"], 2)
            exact[name] = got
    return hotels_result(merged(), request), exact
