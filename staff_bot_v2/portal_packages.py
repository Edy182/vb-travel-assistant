# -*- coding: utf-8 -*-
"""The answer to a PACKAGE search: three finished packages instead of a list to combine (document 55, Edgar 2026-10-29).

What it replaces: five hotels and four flights, numbered apart, that the person had to put together in their head. What it gives: «la más barata», «la mejor opción» and «la que más te deja», each with its hotel, its
flight, ONE total and the reason, in one message. The text for the client is a second step, for ONE package, when the person asks for it (two messages at once was too much to read).

Everything is arithmetic over what the portal showed; no model chooses anything:
- the total of a package is the hotel's price per person times the travellers, plus the difference between the chosen flight's total and the reference flight's (the flight the portal had selected). Checked on the live
  portal on 2026-10-29 (two searches, 40 of 40 hotels exact; with one minor 20 of 20): picking another flight moved every hotel by exactly that difference, and the commission did not move. With minors the portal's price
  «por persona» is the average of the party (total / people), so the party's total is that price times everybody.
- «la mejor opción» is the package with the lowest price AFTER adding what its discomforts are worth in pesos (the same idea as the public flight rankers: price plus a value for each stop or hour, see document 55): a stop,
  an airport that is not the one the trip started at, a schedule outside Gisela's rule, no free cancellation; and a bonus for a hotel rating above 8.0.

HEURISTICS (named, per the project rule): the pesos below were set by the author, not measured. They are first values for Gisela to adjust after trying about ten real searches; the nearest public reference found (an open flight
ranker: 30 currency units per stop and 15 per hour of travel) is of the same order of magnitude as the stop's.
"""
from __future__ import annotations

import re
from datetime import date, datetime, timezone

from staff_bot_v2 import flight_hours
from staff_bot_v2 import portal_format as fmt
from staff_bot_v2 import portal_quotes as pq

# Pesos PER PERSON that a discomfort is worth (heuristic, see the docstring).
STOP_PENALTY = 750                    # per stop in a leg
AIRPORT_PENALTY = 400                 # the trip leaves from one airport and comes back to another (or arrives at one and leaves from another)
SCHEDULE_PENALTY = 200                # each leg outside Gisela's rule
NO_FREE_CANCELLATION_PENALTY = 300
RATING_BONUS_PER_POINT = 250          # per rating point above RATING_FLOOR
RATING_FLOOR = 8.0
# Gisela's rule (operations; CLAUDE.md "cross-provider flight-time preference"): on the way there, arrive by 14:00; on the way back, leave between 13:00 and 16:00.
ARRIVE_BY = "14:00"
RETURN_FROM, RETURN_UNTIL = "13:00", "16:00"

# What a discomfort is worth in the PACKAGES' «best», as a FRACTION of the package's total (Edgar, 2026-11-02: a fixed 200 pesos weighed nothing next to the price difference between two flights, and the search engines weigh
# price against convenience relative to the search: Kayak says so, Google Flights and Skyscanner blend price with duration, stops and airport changes). HEURISTICS, set by the author, to be adjusted with the franchises' feedback:
# at about $5,000 per person they equal the old fixed pesos (a stop 750, an airport 400, a leg outside Gisela's rule 200, no free cancellation 300, 250 per rating point), and they grow with the price.
STOP_SHARE = 0.12                     # per stop in a leg
AIRPORT_SHARE = 0.08                  # the trip leaves from one airport and comes back to another
SCHEDULE_SHARE = 0.05                 # each leg outside Gisela's rule
NO_FREE_CANCELLATION_SHARE = 0.05
RATING_BONUS_SHARE = 0.03             # per rating point above RATING_FLOOR
PACKAGES_SHOWN = 5                    # the cheapest, the best, the one that leaves the most commission, and the next best hotels up to this many (5 to 10 options is what the search engines show)

LABELS = {"cheapest": "La más barata", "best": "La mejor opción", "commission": "La que más te deja", "also": "Otra buena opción"}
NO_PACKAGE_REASONS = {
    "no_search": "there is no package or hotel search of this person with results from the last 6 hours: they have to ask for one (request_portal_quote)",
    "bad_package": "that number is not one of the packages they received: ask which one they mean",
    "bad_hotel": "that number is not one of the hotels they received: ask which one they mean",
    "multi": "that search was made in several platforms: there is no HotelDO quotation to bring; the text for the client is the answer",
    "bad_option": "that number is not one of the flights they received: ask which one they mean",
    "not_available": "that search has no packages to choose from (it has no hotels that meet the filters or no flight): tell them what the message said",
}


def _peso(amount: float) -> str:
    return f"${round(amount):,}"


def _who(request: dict) -> str:
    adults, minors = request["adults"], len(request["childAges"])
    return f"{adults} adulto{'' if adults == 1 else 's'}" + (f" y {minors} menor{'' if minors == 1 else 'es'}" if minors else "")


def _latest(conn, tenant_id: int, person_id: int, modes: tuple, now: datetime | None):
    """The person's latest RECEIVED search of these modes that is still fresh (the prices move: after RESULT_FRESH they search again), as `(request, result)`, or None."""
    now = now or datetime.now(timezone.utc)
    with conn.cursor() as cur:
        cur.execute("SELECT request, result FROM portal_quote_jobs WHERE tenant_id = %s AND vendedor_id = %s AND status = 'received' AND received_at > %s AND request->>'mode' = ANY(%s) AND request->'faresFor' IS NULL "
                    "ORDER BY received_at DESC, id DESC LIMIT 1", (tenant_id, person_id, now - pq.RESULT_FRESH, list(modes)))
        row = cur.fetchone()
    if row is None or not row[1].get("ok") or not row[1].get("hotels"):
        return None
    return row


def _acceptable(request: dict):
    """A predicate over the legs of a flight: it leaves from the airports the person asked for (or, if they named none, from the city they asked for) and comes back to them (None when that city is not in the airports table: nothing is restricted)."""
    allowed, _ = fmt.asked_airports(request)
    return None if allowed is None else (lambda legs: fmt.within(legs, allowed))


def flight_plan(request: dict, result: dict) -> dict:
    """The flights of a package search as the full list tells them. The hotel prices are with the REFERENCE flight (the one the portal had selected); when that flight does not leave from and return to the asked city
    (the portal pairs a return at Toluca with an outbound at AIFA), the prices are shifted to the cheapest flight that does, by the difference between the two (checked on the live portal: a flight moves every hotel by
    exactly that difference). `legs`: the flight the prices include; `shift`: what to add to every hotel's total; `others`: `(option, difference)` against that flight, cheapest first, numbered from 1 in the message;
    `measurable`: the differences can be told (the reference flight is among the options); `offered`: how many options met the flight filters; `warning`: no flight meets what they asked (the prices stay the portal's)."""
    reference, options = result.get("flight") or [], result.get("flight_options") or []
    flight_filters = {k: v for k, v in (request.get("filters") or {}).items() if k in pq.FLIGHT_FILTER_KEYS}
    offered = pq.apply_flight_filters(options, flight_filters) if flight_filters else list(options)
    acceptable = _acceptable(request)
    usable = [o for o in offered if (acceptable is None or acceptable(o["legs"])) and flight_hours.humane(o["legs"])]
    ref_total = next((o["price_total"] for o in options if fmt.same_flight(o["legs"], reference)), None)
    plan = {"legs": reference, "shift": 0.0, "ref_total": ref_total, "base_total": ref_total, "offered": len(offered), "warning": ""}
    as_listed = next((o for o in usable if fmt.same_flight(o["legs"], reference)), None)
    reference_usable = as_listed is not None and not as_listed["legs"][0].get("fare_extra")   # the reference with a better fare (to have the luggage) is not the flight the prices include: they move by its extra
    if reference and ref_total is not None and not reference_usable:   # the flight the prices include fails what they asked (airports, stops, airline or luggage): the prices move to the cheapest that meets it
        if usable:
            base = min(usable, key=lambda o: o["price_total"])
            plan.update(legs=base["legs"], shift=base["price_total"] - ref_total, base_total=base["price_total"])
        else:
            plan["warning"] = _no_flight(request, flight_filters)
    elif reference and ref_total is None and acceptable is not None and not acceptable(reference):
        plan["warning"] = _no_flight(request, flight_filters)
    plan["measurable"] = plan["base_total"] is not None
    others = [o for o in usable if not fmt.same_flight(o["legs"], plan["legs"])] if plan["measurable"] else []
    plan["others"] = sorted(((o, o["price_total"] - plan["base_total"]) for o in others), key=lambda pair: pair[0]["price_total"])[:pq.MAX_PACKAGE_FLIGHTS_SHOWN]
    return plan


def _no_flight(request: dict, flight_filters: dict) -> str:
    if flight_filters:
        return "⚠️ Ningún vuelo del portal cumple lo que pediste (aeropuertos, escalas, aerolínea o equipaje): revisa los vuelos en el portal."
    label = fmt.asked_airports(request)[1]
    return f"⚠️ Ningún vuelo del portal sale de {label} y regresa a {label}: revisa los vuelos en el portal."


def _inputs(request: dict, result: dict, relax: bool = False) -> tuple[list[dict], list[tuple[list[dict], float]]]:
    """The hotels that meet the hotel filters and the flights that meet the flight ones, each flight with its price difference against the reference flight (0 for the reference itself).
    `relax`: ignore the flight filters and the airports rule (when no flight meets them, so that the person still gets the packages, with the flights that exist)."""
    adults, minors = request["adults"], len(request["childAges"])
    filters = request.get("filters") or {}
    hotel_filters = {k: v for k, v in filters.items() if k not in pq.FLIGHT_FILTER_KEYS}
    flight_filters = {} if relax else {k: v for k, v in filters.items() if k in pq.FLIGHT_FILTER_KEYS}
    hotels = pq.apply_filters(result["hotels"], hotel_filters, adults=adults, minors=minors)[0] if hotel_filters else list(result["hotels"])
    reference, options = result.get("flight") or [], result.get("flight_options") or []
    base = next((o["price_total"] for o in options if fmt.same_flight(o["legs"], reference)), None)
    acceptable = None if relax else _acceptable(request)   # only flights that leave from the asked city and come back to it
    if options and base is not None:   # every alternative is measured against the reference flight's total, which is among them
        offered = pq.apply_flight_filters(options, flight_filters) if flight_filters else options
        flights = [(o["legs"], o["price_total"] - base) for o in offered if (acceptable is None or acceptable(o["legs"])) and (relax or flight_hours.humane(o["legs"]))]
    elif reference:   # no alternatives were read (or the reference is not among them): the reference flight is the only one that can be priced
        meets = pq.apply_flight_filters([{"legs": reference}], flight_filters) if flight_filters else [{"legs": reference}]
        flights = [(reference, 0.0)] if meets and (acceptable is None or acceptable(reference)) and (relax or flight_hours.humane(reference)) else []
    else:
        flights = [([], 0.0)] if not flight_filters else []   # the portal showed no flight at all: the hotels' prices are all there is
    return hotels, flights


def _flight_penalty(legs: list[dict]) -> int:
    """Pesos per person of what makes this flight uncomfortable."""
    penalty = sum(STOP_PENALTY * (fmt.stops_of(leg.get("stops")) or 0) for leg in legs)
    if len(legs) >= 2:
        going, coming = legs[0], legs[1]
        penalty += AIRPORT_PENALTY * ((going["from"] != coming["to"]) + (going["to"] != coming["from"]))
        if not RETURN_FROM <= coming["depart"] <= RETURN_UNTIL:
            penalty += SCHEDULE_PENALTY
    if legs and (legs[0]["days_later"] or legs[0]["arrive"] > ARRIVE_BY):
        penalty += SCHEDULE_PENALTY
    return penalty


def _flight_discomfort(legs: list[dict]) -> float:
    """What makes this flight uncomfortable, as a fraction of the package's total (see the shares above)."""
    share = sum(STOP_SHARE * (fmt.stops_of(leg.get("stops")) or 0) for leg in legs)
    if len(legs) >= 2:
        going, coming = legs[0], legs[1]
        share += AIRPORT_SHARE * ((going["from"] != coming["to"]) + (going["to"] != coming["from"]))
        if not RETURN_FROM <= coming["depart"] <= RETURN_UNTIL:
            share += SCHEDULE_SHARE
    if legs and (legs[0]["days_later"] or legs[0]["arrive"] > ARRIVE_BY):
        share += SCHEDULE_SHARE
    return share


def _hotel_discomfort(hotel: dict) -> float:
    share = 0.0 if hotel["free_cancellation"] else NO_FREE_CANCELLATION_SHARE
    if hotel.get("rating") is not None:
        share -= max(0.0, hotel["rating"] - RATING_FLOOR) * RATING_BONUS_SHARE
    return share


def _hotel_penalty(hotel: dict) -> float:
    penalty = 0 if hotel["free_cancellation"] else NO_FREE_CANCELLATION_PENALTY
    if hotel.get("rating") is not None:
        penalty -= max(0.0, hotel["rating"] - RATING_FLOOR) * RATING_BONUS_PER_POINT
    return penalty


HID_FILLER = frozenset({"hotel", "the", "and", "y"})


def hid(candidate: dict) -> str:
    """The identity of a hotel across platforms: its name without accents, case, punctuation, the filler words «hotel», «the», «and»/«y» and what follows the first comma («Grand Oasis Cancún» is the same hotel in HotelDO and in Xiinbal; Edgar's Acapulco search of 2026-11-05 had
    «Ritz Acapulco All Inclusive» and «Ritz Acapulco Hotel All Inclusive», and Las Vegas «Rio Hotel & Casino» and «Rio Hotel & Casino, a Destination by Hyatt Hotel», as two hotels each). HEURISTIC, named: names that differ only in those words are one hotel; two different hotels that differ only by them would be
    merged (none was seen). What would replace it: the portals' own hotel ids, which the three platforms do not share."""
    name = fmt._plain(candidate["hotel"]["hotel_name"]).split(",")[0]
    return "".join(word for word in re.findall(r"[a-z0-9]+", name) if word not in HID_FILLER)


def _sources(result: dict) -> list[tuple[str, dict]]:
    """The platforms an answer has: HotelDO's own result and, when the search was made in more places (Edgar, 2026-11-02), the others that could be read (`result["others"]`, Travel Inn and Xiinbal)."""
    return [("HotelDO", result)] + [(name, part) for name, part in (result.get("others") or {}).items() if part.get("ok") and part.get("hotels")]


def is_multi(result: dict) -> bool:
    """The search was made in more than one platform (even if only HotelDO's answer came back)."""
    return bool(result.get("others") or result.get("multi"))


def _flight_key(legs: list[dict]) -> tuple:
    return tuple((leg["from"], leg["depart"], leg["to"], leg["arrive"]) for leg in legs)


def curate(request: dict, result: dict) -> list[dict] | None:
    """Up to `PACKAGES_SHOWN` packages, each with its own hotel: the cheapest, the best and the one that leaves the most commission (one package that wins several is shown once with every label), then the next best
    hotels. None when there is nothing to choose from or the prices
    are not per person in pesos (then the full list is the answer)."""
    if request.get("mode") != "packages" or not result.get("ok") or not result.get("hotels"):
        return None
    party = request["adults"] + len(request["childAges"])
    candidates, relaxed_from, sources = [], set(), _sources(result)
    for name, source in sources:   # every platform gives its own candidates (its hotels, its flights): they are ranked together
        hotels, flights = _inputs(request, source)
        if hotels and not flights:   # no flight meets what they asked (or the airports rule): the packages are still the answer, with the flights that exist, and the message says it
            hotels, flights = _inputs(request, source, relax=True)
            if flights:
                relaxed_from.add(name)   # this platform's options carry the flights that exist, not the ones that were asked for
        if not hotels or not flights or any(h["price_basis"] != "per_person" or h["price_currency"] != "MXN" for h in hotels):
            continue   # this platform's answer cannot be priced like a package: left out
        for hotel in hotels:
            for legs, delta in flights:
                total = round(hotel["price_client"] * party) + delta
                adjusted = total * (1 + _flight_discomfort(legs) + _hotel_discomfort(hotel))
                candidates.append({"hotel": hotel, "legs": legs, "total": total, "adjusted": adjusted, "commission": hotel["commission_amount"] * party, "source": name})
    if not candidates:
        return None
    rank = lambda c, *keys: (*[c[k] for k in keys], c["hotel"]["hotel_name"])   # noqa: E731  (the hotel's name breaks every tie the same way)
    winners = [("cheapest", min(candidates, key=lambda c: rank(c, "total", "adjusted"))), ("best", min(candidates, key=lambda c: rank(c, "adjusted", "total")))]
    top_commission = max(c["commission"] for c in candidates)
    if top_commission > 0:
        winners.append(("commission", min((c for c in candidates if c["commission"] == top_commission), key=lambda c: rank(c, "adjusted", "total"))))
    # Three DIFFERENT hotels (Edgar, 2026-11-01: «si la segunda opción es la misma que la primera, eso no debería pasar»): a label whose winner is a hotel already offered with ANOTHER flight takes the best of the other hotels
    # (the other flights of a hotel are in the full list). The same hotel with the SAME flight winning several labels is still one package with every label.
    def choose(label: str, pool: list[dict]):
        if label == "cheapest":
            return min(pool, key=lambda c: rank(c, "total", "adjusted"))
        if label == "best":
            return min(pool, key=lambda c: rank(c, "adjusted", "total"))
        top = max(c["commission"] for c in pool)
        return min((c for c in pool if c["commission"] == top), key=lambda c: rank(c, "adjusted", "total")) if top > 0 else None
    picks: list[dict] = []
    for label in ("cheapest", "best", "commission"):
        candidate = choose(label, candidates)
        if candidate is None:
            continue
        name = hid(candidate)
        same = next((p for p in picks if hid(p) == name and _flight_key(p["legs"]) == _flight_key(candidate["legs"])), None)
        if same:
            same["labels"].append(label)
            continue
        if any(hid(p) == name for p in picks):   # the same hotel with another flight: the best of the OTHER hotels, if there are any
            rest = [c for c in candidates if all(hid(c) != hid(p) for p in picks)]
            candidate = choose(label, rest) if rest else None
            if candidate is None:
                next(p for p in picks if hid(p) == name)["labels"].append(label)
                continue
        picks.append({**candidate, "labels": [label]})
    while len(picks) < PACKAGES_SHOWN:   # never just two (a package that wins several labels is shown once): the next best of the OTHER hotels fills the rest
        rest = [c for c in candidates if all(hid(c) != hid(p) for p in picks)]
        if not rest:
            break
        picks.append({**min(rest, key=lambda c: rank(c, "adjusted", "total")), "labels": ["also"]})
    multi = len({c["source"] for c in candidates}) > 1
    for pick in picks:
        pick["reasons"] = [_reason(label, pick) for label in pick["labels"]]
        pick["relaxed"] = pick["source"] in relaxed_from
        pick["multi"] = multi
        pick["also_in"] = sorted(((c["source"], c["total"]) for c in candidates if hid(c) == hid(pick) and c["source"] != pick["source"]), key=lambda pair: pair[1])[:2] if multi else []
    return picks


def curate_hotels(request: dict, result: dict) -> list[dict] | None:
    """A HOTEL-ONLY search is answered like the packages (Edgar, 2026-10-29): up to three hotels, the cheapest, the best and the one that leaves the most commission (one that wins several is shown once with every label).
    The prices are the stay's total for the whole party; «best» is the same heuristic as the packages' (price plus pesos per person for no free cancellation, less a bonus for the rating). None when nothing meets the filters."""
    if request.get("mode") != "hotels" or not result.get("ok") or not result.get("hotels"):
        return None
    filters = request.get("filters") or {}
    party = request["adults"] + len(request["childAges"])
    candidates = []
    for name, source in _sources(result):   # every platform's hotels are ranked together
        found = pq.apply_filters(source["hotels"], filters, adults=request["adults"], minors=len(request["childAges"]))[0] if filters else list(source["hotels"])
        candidates += [{"hotel": h, "total": h["price_client"], "adjusted": h["price_client"] + party * _hotel_penalty(h), "commission": h["commission_amount"], "source": name} for h in found if h["price_basis"] == "stay_total"]
    if not candidates:
        return None
    rank = lambda c, *keys: (*[c[k] for k in keys], c["hotel"]["hotel_name"])   # noqa: E731  (the hotel's name breaks every tie the same way)
    winners = [("cheapest", min(candidates, key=lambda c: rank(c, "total", "adjusted"))), ("best", min(candidates, key=lambda c: rank(c, "adjusted", "total")))]
    top_commission = max(c["commission"] for c in candidates)
    if top_commission > 0:
        winners.append(("commission", min((c for c in candidates if c["commission"] == top_commission), key=lambda c: rank(c, "adjusted", "total"))))
    picks: list[dict] = []
    for label, candidate in winners:
        same = next((p for p in picks if hid(p) == hid(candidate)), None)
        if same:
            same["labels"].append(label)
        else:
            picks.append({**candidate, "labels": [label]})
    for candidate in sorted(candidates, key=lambda c: rank(c, "adjusted", "total")):   # never just one or two (Edgar, 2026-11-02): the next best hotels fill the answer up to PACKAGES_SHOWN
        if len(picks) >= PACKAGES_SHOWN:
            break
        if all(hid(p) != hid(candidate) for p in picks):
            picks.append({**candidate, "labels": ["also"]})
    multi = len({c["source"] for c in candidates}) > 1
    for pick in picks:
        pick["reasons"] = [_hotel_reason(label, pick) for label in pick["labels"]]
        pick["multi"] = multi
        pick["also_in"] = sorted(((c["source"], c["total"]) for c in candidates if hid(c) == hid(pick) and c["source"] != pick["source"]), key=lambda pair: pair[1])[:2] if multi else []
    return picks


def _hotel_reason(label: str, pick: dict) -> str:
    if label == "cheapest":
        return "Es la de menor precio."
    if label == "commission":
        return "Es la que deja más comisión."
    hotel = pick["hotel"]
    facts = (["cancelación gratis"] if hotel["free_cancellation"] else []) + ([f"calificación {hotel['rating']:.1f}"] if hotel.get("rating") is not None and hotel["rating"] > RATING_FLOOR else [])
    lead = "Buen equilibrio entre precio y calidad" if "also" in pick["labels"] else "El mejor equilibrio entre precio y calidad"
    return lead + (f": {_list_words(facts)}." if facts else ".")


def curated_hotels_parts(request: dict, result: dict, picks: list[dict]) -> tuple[list[str], list[list[str]], list[str]]:
    """The hotel-only answer in its three parts: the heading lines, one block of lines per option and the closing lines (joined with a blank line before each block and the closing: `render_curated_hotels`).
    The parts exist so that, when the cards carried photos, each option can travel as its own message followed by its photos (Edgar, 2026-10-31)."""
    nights = (date.fromisoformat(request["checkOut"]) - date.fromisoformat(request["checkIn"])).days
    head = [f"*Hoteles en {request['destination']}*", f"{pq._date_range(request['checkIn'], request['checkOut'])} · {nights} noches · {_who(request)}"]
    if result.get("missing"):
        head.append(_missing_note(result))
    filters = request.get("filters") or {}
    if filters:
        met, notes = pq.apply_filters(result["hotels"], filters, adults=request["adults"], minors=len(request["childAges"]))
        counted = f" De {len(result['hotels'])} opciones, {len(met)} cumplen." if len(met) != len(result["hotels"]) else ""   # when the portal already applied them, every option met them
        head += [f"Filtros: {pq.describe_filters(filters)}.{counted}"] + notes
    blocks = []
    for i, pick in enumerate(picks, start=1):
        hotel = pick["hotel"]
        money = lambda amount: pq._money(amount, hotel["price_currency"])   # noqa: E731
        taxes = " (impuestos incluidos)" if hotel["taxes_included"] else ""
        block = [f"*{i}. {fmt.short_name(hotel['hotel_name'])}*"] + ([f"_{_tags(pick)}_"] if _tags(pick) else []) + ["", f"💰 *{money(pick['total'])}* en total{taxes}", _hotel_line(hotel)]
        tail = _tail(pick, "Tu comisión", money)
        if tail:
            tail[0] += f" ({round(pick['commission'] / pick['total'] * 100)} %)" if pick["commission"] > 0 and "🧾" in tail[0] else ""
            block += [""] + tail
        blocks.append(block)
    foot = ["Dime cuál hotel y te mando el texto para tu cliente. Si prefieres ver todos los hoteles, pídemelo, o dime otras fechas y busco de nuevo.", "", "Precio vigente hoy; se confirma al reservar."]
    return head, blocks, foot


def _joined(head: list[str], blocks: list[list[str]], foot: list[str]) -> str:
    lines = list(head)
    for block in blocks:
        lines += [""] + block
    return "\n".join(lines + [""] + foot)


def render_curated_hotels(request: dict, result: dict, picks: list[dict]) -> str:
    """The person's own message for a hotel-only search: the hotels with their reason, their total and what each leaves them, and how to go on."""
    return _joined(*curated_hotels_parts(request, result, picks))


def _asked_flight(request: dict) -> str:
    flight_filters = {k: v for k, v in (request.get("filters") or {}).items() if k in pq.FLIGHT_FILTER_KEYS}
    return pq.describe_flight_filters(flight_filters) if flight_filters else f"salir de {fmt.asked_airports(request)[1]} y regresar a esa ciudad"


def _relaxed_note(request: dict, result: dict | None = None) -> str:
    if result is not None and not result.get("flight") and not result.get("flight_options"):   # the portal showed no flight at all (seen on 2026-10-31: the picker came up empty): that is not «no flight meets what you asked»
        return "⚠️ No pude leer los vuelos de HotelDO esta vez (el portal no los mostró): los precios incluyen vuelo, pero no sé cuál ni si lleva lo que pediste. Búscalo otra vez en unos minutos."
    return f"⚠️ Ningún vuelo del portal cumple lo que pediste ({_asked_flight(request)}): estos paquetes usan los vuelos que sí hay."


def _list_words(items: list[str]) -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " y " + items[-1]


def _reason(label: str, pick: dict) -> str:
    if label == "cheapest":
        return "Es la de menor precio."
    if label == "commission":
        return "Es la que deja más comisión."
    facts = []
    legs, hotel = pick["legs"], pick["hotel"]
    if fmt.stops_summary(legs) == "vuelo directo":
        facts.append("vuelo directo")
    if legs and not legs[0]["days_later"] and legs[0]["arrive"] <= ARRIVE_BY:
        facts.append("llegas temprano")
    if hotel["free_cancellation"]:
        facts.append("cancelación gratis")
    if hotel.get("rating") is not None and hotel["rating"] > RATING_FLOOR:
        facts.append(f"calificación {hotel['rating']:.1f}")
    lead = "Buen equilibrio entre precio y comodidad" if "also" in pick["labels"] else "El mejor equilibrio entre precio y comodidad"
    return lead + (f": {_list_words(facts)}." if facts else ".")


def _title(pick: dict) -> str:
    names = [LABELS[label] for label in pick["labels"]]
    return " y ".join([names[0]] + [name[0].lower() + name[1:] for name in names[1:]])


def _tags(pick: dict) -> str:
    """The short labels of an option under its title («La más barata · La mejor opción»); the filler «Otra buena opción» says nothing, so it has none."""
    return " · ".join(LABELS[label] for label in pick["labels"] if label != "also")


def _hotel_line(hotel: dict) -> str:
    """«🏨 5★ · todo incluido · Calificación 8.4 · Cancelación gratis»: the facts of the room in one line (the name is the title of the option)."""
    parts = [f"{hotel['stars']}★" if hotel["stars"] else "", (hotel["board"] or "").lower(), f"Calificación {hotel['rating']:.1f}" if hotel.get("rating") is not None else "", "Cancelación gratis" if hotel["free_cancellation"] else ""]
    return "🏨 " + " · ".join(part for part in parts if part)


def _tail(pick: dict, commission_word: str, money) -> list[str]:
    """The last group of an option: where it comes from and what it leaves the agent, then where else it is."""
    line = " · ".join(part for part in ((f"📍 {pick['source']}" if pick.get("multi") else ""), (f"🧾 {commission_word} *{money(pick['commission'])}*" if pick["commission"] > 0 else "")) if part)
    also = [f"También en {name} por {money(total)}" for name, total in pick.get("also_in") or []] if pick.get("multi") else []
    return [line] + also if line else also


def _hotel_lines(hotel: dict) -> list[str]:
    stars = f"{hotel['stars']} estrella{'' if hotel['stars'] == 1 else 's'}" if hotel["stars"] else ""
    lines = ["🏨 " + ", ".join(part for part in (hotel["hotel_name"], stars, (hotel["board"] or "").lower()) if part)]
    facts = ([f"calificación {hotel['rating']:.1f}"] if hotel.get("rating") is not None else []) + (["cancelación gratis"] if hotel["free_cancellation"] else [])
    if facts:
        text = " y ".join(facts)
        lines.append(text[0].upper() + text[1:])
    return lines


def _flight_lines(request: dict, result: dict, legs: list[dict]) -> list[str]:
    if not legs:
        return []
    return [f"✈️ {fmt.header(legs)}"] + fmt.flight_lines(legs, request["checkIn"], request["checkOut"], origin=fmt.main_origin(result))


def _luggage_note(request: dict, legs: list[dict]) -> list[str]:
    """Edgar asked for carry-on only and got a flight with a checked bag too (2026-10-31): the cheapest fare that has the carry-on is the one that also has the checked bag. Said, so it does not look like a mistake."""
    if (request.get("filters") or {}).get("baggage") == "carry_on" and legs and legs[0].get("fare_extra") and any("document" in str(b).lower() for leg in legs for b in leg.get("baggage") or []):
        return ["ℹ️ La tarifa más barata con equipaje de mano ya incluye la maleta documentada."]
    return []


def searched_line(result: dict) -> str | None:
    """«Busqué en HotelDO (21 hoteles), Xiinbal (15) y Travel Inn (15).» for a search made in several platforms; None for one platform."""
    if not is_multi(result):
        return None
    counts = [("HotelDO", len(result.get("hotels") or []))] + [(name, len(part.get("hotels") or [])) for name, part in (result.get("others") or {}).items()]
    if len(counts) < 2:
        return None
    shown = [f"{name} ({n} hoteles)" if i == 0 else f"{name} ({n})" for i, (name, n) in enumerate(counts)]
    return "Busqué en " + (", ".join(shown[:-1]) + " y " + shown[-1]) + "."


def _missing_note(result: dict) -> str:
    names = result["missing"]
    return f"⚠️ No pude leer {' ni '.join(names)} después de intentarlo varias veces: estas opciones no la incluyen. Pídeme la búsqueda otra vez para volver a intentarlo."


def curated_parts(request: dict, result: dict, picks: list[dict]) -> tuple[list[str], list[list[str]], list[str]]:
    """The package answer in its three parts (see `curated_hotels_parts`)."""
    nights = (date.fromisoformat(request["checkOut"]) - date.fromisoformat(request["checkIn"])).days
    head = [f"*Paquetes para {request['destination']}*", f"{pq._date_range(request['checkIn'], request['checkOut'])} · {nights} noches · {_who(request)}"]
    if request.get("filters"):
        head.append(f"Filtros: {pq.describe_all_filters(request['filters'])}.")
    if result.get("missing"):
        head.append(_missing_note(result))
    everywhere = bool(picks) and all(p.get("relaxed") for p in picks)
    if everywhere:   # no option has a flight that meets what was asked: said once, at the top
        head.append(_relaxed_note(request, result))
    blocks = []
    for i, pick in enumerate(picks, start=1):
        flight = fmt.flight_block(pick["legs"], request["checkIn"], request["checkOut"], origin=fmt.main_origin(result)) + _luggage_note(request, pick["legs"])
        if pick.get("relaxed") and not everywhere:   # only THIS option's platform could not confirm a flight that meets it
            known = any(leg.get("baggage") for leg in pick["legs"])   # the luggage of this flight is known: it is not that it could not be confirmed, it does not meet it
            flight.append(f"⚠️ Este vuelo no cumple lo que pediste ({_asked_flight(request)})." if known else f"⚠️ No pude confirmar que este vuelo cumpla lo que pediste ({_asked_flight(request)}).")
        # Four groups with a blank line between them (Edgar, 2026-11-03: «saltos de línea de cada sección»): the title with its tags, the price and the room, the flight, and where it comes from with the commission.
        block = [f"*{i}. {fmt.short_name(pick['hotel']['hotel_name'])}*"] + ([f"_{_tags(pick)}_"] if _tags(pick) else []) + ["", f"💰 *{_peso(pick['total'])}* en total", _hotel_line(pick["hotel"])]
        if flight:
            block += [""] + flight
        tail = _tail(pick, "Comisión", _peso)
        if tail:
            block += [""] + tail
        blocks.append(block)
    foot = ["Dime cuál paquete y te mando el texto para tu cliente. Si prefieres ver todos los hoteles y vuelos, pídemelo, o dime otras fechas y busco de nuevo.", "", "Precios vigentes hoy; se confirman al reservar."]
    if searched_line(result):
        foot.insert(0, searched_line(result) + "\n")
    return head, blocks, foot


def render_curated(request: dict, result: dict, picks: list[dict]) -> str:
    """The person's own message: the packages with their reason, their total and what each leaves them, and how to go on."""
    return _joined(*curated_parts(request, result, picks))


def render_client_copy(request: dict, result: dict, pick: dict) -> str:
    """The text to forward to the client: no commission, no labels of the agency's own, and what the franchise's contract with the portal obliges it to tell them (the flight is not refundable, the price is only
    guaranteed the day it is paid, a rate without free cancellation)."""
    nights = (date.fromisoformat(request["checkOut"]) - date.fromisoformat(request["checkIn"])).days
    lines = [f"Hola, esta es la opción de paquete de vuelo y hotel para {request['destination']}", f"{pq._date_range(request['checkIn'], request['checkOut'])} ({nights} noches, {_who(request)})", ""]
    lines += _hotel_lines(pick["hotel"]) + _flight_lines(request, result, pick["legs"])
    lines += [f"💰 {_peso(pick['total'])} en total para {_who(request)}", ""]
    if pick["hotel"].get("notice"):   # the charges the hotel makes on arrival, in the portal's words: the surprise at the price the client was given
        lines += [pick["hotel"]["notice"], ""]
    notes = ["Precio vigente hoy; se confirma al reservar."]
    if pick["legs"]:
        notes.append("La parte aérea no es reembolsable ni transferible, y las tarifas pueden cambiar sin previo aviso.")
    if not pick["hotel"]["free_cancellation"]:
        notes.append("Esta tarifa de hotel no tiene cancelación gratis.")
    return "\n".join(lines + [" ".join(notes)])


def package_for_client(conn, tenant_id: int, person_id: int, number: int, *, now: datetime | None = None) -> tuple[str | None, str | None]:
    """The text for the client of package `number` of the last package search's message. `(text, None)` or `(None, reason)` (no_search, not_available, bad_package)."""
    found = _latest(conn, tenant_id, person_id, ("packages",), now)
    if found is None:
        return None, "no_search"
    request, result = found
    picks = curate(request, result)
    if not picks:
        return None, "not_available"
    if isinstance(number, bool) or not isinstance(number, int) or not 1 <= number <= len(picks):
        return None, "bad_package"
    return render_client_copy(request, result, picks[number - 1]), None


def _quote_job(request: dict, pick: dict) -> dict:
    """The job that makes HotelDO's own quotation of `pick` (a hotel, the flight and the total that were said), for the trip of `request`. Mode `quote`: it never answers a search, so the latest-search lookups skip it."""
    legs = [{"from": leg["from"], "to": leg["to"], "depart": leg["depart"], "arrive": leg["arrive"], "airline": leg.get("airline", "")} for leg in pick["legs"]]
    quote = {"hotel": pick["hotel"]["hotel_name"], "legs": legs, "freeCancellation": pick["hotel"]["free_cancellation"], "total": float(pick["total"]), "currency": pick["hotel"]["price_currency"]}
    if pick["legs"] and pick["legs"][0].get("fare_extra"):   # the flight was priced with a better fare to have the luggage that was asked for: the walk must choose THAT fare in the picker (2026-10-31: the quotation came out with the base fare, no carry-on)
        quote["fareExtra"] = float(pick["legs"][0]["fare_extra"])
    return {"mode": "quote", "destination": request["destination"], "origin": request["origin"], "checkIn": request["checkIn"], "checkOut": request["checkOut"], "adults": request["adults"], "childAges": request["childAges"],
            "portal_query": request.get("portal_query") or {}, "quote": quote}


def quote_request(conn, tenant_id: int, person_id: int, number: int, *, now: datetime | None = None) -> tuple[dict | None, str | None]:
    """The job that makes HotelDO's own quotation of package `number` of the last package search's message (document 55): the same trip, plus WHICH hotel, flight and rate, and the total Voyage said for it.
    `(request, None)` or `(None, reason)` (no_search, not_available, bad_package)."""
    found = _latest(conn, tenant_id, person_id, ("packages",), now)
    if found is None:
        return None, "no_search"
    request, result = found
    if is_multi(result):   # Edgar, 2026-11-02: «apague la traída del enlace» when the search was made in several platforms
        return None, "multi"
    picks = curate(request, result)
    if not picks:
        return None, "not_available"
    if isinstance(number, bool) or not isinstance(number, int) or not 1 <= number <= len(picks):
        return None, "bad_package"
    return _quote_job(request, picks[number - 1]), None


def combo_quote_request(conn, tenant_id: int, person_id: int, hotel: int, flight: int | None = None, *, now: datetime | None = None) -> tuple[dict | None, str | None]:
    """The same for a hotel and a flight chosen by the numbers of the FULL list (what `package_combo` writes the text for). `(request, None)` or `(None, reason)` (the reasons of `package_combo`)."""
    request, _result, pick, problem = _combo_pick(conn, tenant_id, person_id, hotel, flight, now)
    return (None, problem) if pick is None else (_quote_job(request, pick), None)


def _hotel_pick(conn, tenant_id: int, person_id: int, number: int, from_full_list: bool, now: datetime | None):
    """The trip, and the hotel `number` of the last HOTEL-ONLY search's message: of its three hotels (cheapest, best, most commission), or, with `from_full_list`, of the full list of five (cheapest first, after the filters)
    that `show_all_options` sends. `(request, hotel, None)` or `(None, None, reason)` (no_search, bad_hotel)."""
    found = _latest(conn, tenant_id, person_id, ("hotels",), now)
    if found is None:
        return None, None, "no_search"
    request, result = found
    filters = request.get("filters") or {}
    candidates = pq.apply_filters(result["hotels"], filters, adults=request["adults"], minors=len(request["childAges"]))[0] if filters else result["hotels"]
    picks = None if from_full_list else curate_hotels(request, result)
    shown = [p["hotel"] for p in picks] if picks else sorted(candidates, key=lambda h: h["price_client"])[:pq.OPTIONS_SHOWN]
    if isinstance(number, bool) or not isinstance(number, int) or not 1 <= number <= len(shown):
        return None, None, "bad_hotel"
    return request, shown[number - 1], None


def hotel_for_client(conn, tenant_id: int, person_id: int, number: int, *, from_full_list: bool = False, now: datetime | None = None) -> tuple[str | None, str | None]:
    """The text for the client of hotel `number` of the last HOTEL-ONLY search's message (see `_hotel_pick` for the numbers). `(text, None)` or `(None, reason)` (no_search, bad_hotel)."""
    request, hotel, problem = _hotel_pick(conn, tenant_id, person_id, number, from_full_list, now)
    if hotel is None:
        return None, problem
    nights = (date.fromisoformat(request["checkOut"]) - date.fromisoformat(request["checkIn"])).days
    taxes = " (impuestos incluidos)" if hotel["taxes_included"] else ""
    lines = [f"Hola, esta es la opción de hotel para {request['destination']}", f"{pq._date_range(request['checkIn'], request['checkOut'])} ({nights} noches, {_who(request)})", ""]
    lines += _hotel_lines(hotel) + [f"💰 {pq._money(hotel['price_client'], hotel['price_currency'])} en total{taxes}", ""]
    if hotel.get("notice"):
        lines += [hotel["notice"], ""]
    notes = ["Precio vigente hoy; se confirma al reservar."]
    if not hotel["free_cancellation"]:
        notes.append("Esta tarifa de hotel no tiene cancelación gratis.")
    return "\n".join(lines + [" ".join(notes)]), None


def latest_is_multi(conn, tenant_id: int, person_id: int, *, now: datetime | None = None) -> bool:
    """The person's latest package or hotel search was made in more than one platform: there is no HotelDO quotation to bring, only the text for the client."""
    found = _latest(conn, tenant_id, person_id, ("packages", "hotels"), now)
    return found is not None and is_multi(found[1])


def hotel_quote_request(conn, tenant_id: int, person_id: int, number: int, *, from_full_list: bool = False, now: datetime | None = None) -> tuple[dict | None, str | None]:
    """The job that makes HotelDO's own quotation of a HOTEL-ONLY pick (no flight: `hotelOnly`, no legs): the same trip, the hotel, whether its card had free cancellation and the total that was said.
    `(request, None)` or `(None, reason)` (no_search, bad_hotel)."""
    if latest_is_multi(conn, tenant_id, person_id, now=now):
        return None, "multi"
    request, hotel, problem = _hotel_pick(conn, tenant_id, person_id, number, from_full_list, now)
    if hotel is None:
        return None, problem
    quote = {"hotel": hotel["hotel_name"], "legs": [], "hotelOnly": True, "freeCancellation": hotel["free_cancellation"], "total": float(hotel["price_client"]), "currency": hotel["price_currency"]}
    return {"mode": "quote", "destination": request["destination"], "origin": "", "checkIn": request["checkIn"], "checkOut": request["checkOut"], "adults": request["adults"], "childAges": request["childAges"],
            "portal_query": request.get("portal_query") or {}, "quote": quote}, None


def full_results(conn, tenant_id: int, person_id: int, *, now: datetime | None = None) -> tuple[str | None, str | None]:
    """The whole list of the last package or hotel search (every hotel with its commission, the alternative flights), for the person who wants to choose by themselves."""
    found = _latest(conn, tenant_id, person_id, ("packages", "hotels"), now)
    if found is None:
        return None, "no_search"
    request, result = found
    return pq.render_result(request, result), None


def package_combo(conn, tenant_id: int, person_id: int, hotel: int, flight: int | None = None, *, now: datetime | None = None) -> tuple[list[str] | None, str | None]:
    """The text for the client of ONE hotel and ONE of the «Otros vuelos» of the FULL list the person received, by the numbers that list gave them (no flight number: the flight the prices already include). `([text], None)` or `(None, reason)`.
    The price is the hotel's price per person times the party plus the chosen flight's difference against the reference flight (the way the packages above are priced; checked on the live portal).
    Reasons: no_search, bad_hotel, bad_flight, no_reference."""
    request, result, pick, problem = _combo_pick(conn, tenant_id, person_id, hotel, flight, now)
    return (None, problem) if pick is None else ([render_client_copy(request, result, pick)], None)


def _combo_pick(conn, tenant_id: int, person_id: int, hotel: int, flight: int | None, now: datetime | None):
    """The trip, its result and the pick (hotel, flight, total) of ONE hotel and ONE of the «Otros vuelos» of the FULL list, by the numbers that list gave the person (no flight number: the flight the prices already include).
    The price is the hotel's price per person times the party plus the chosen flight's difference against the reference flight (checked on the live portal). `(request, result, pick, None)` or `(None, None, None, reason)`: no_search, bad_hotel, bad_flight, no_reference."""
    found = _latest(conn, tenant_id, person_id, ("packages",), now)
    if found is None:
        return None, None, None, "no_search"
    request, result = found
    adults, minors = request["adults"], len(request["childAges"])
    all_filters = request.get("filters") or {}
    hotel_filters = {k: v for k, v in all_filters.items() if k not in pq.FLIGHT_FILTER_KEYS}
    flight_filters = {k: v for k, v in all_filters.items() if k in pq.FLIGHT_FILTER_KEYS}
    candidates = pq.apply_filters(result["hotels"], hotel_filters, adults=adults, minors=minors)[0] if hotel_filters else result["hotels"]
    shown = sorted(candidates, key=lambda h: h["price_client"])[:pq.OPTIONS_SHOWN]
    if isinstance(hotel, bool) or not isinstance(hotel, int) or not 1 <= hotel <= len(shown):
        return None, None, None, "bad_hotel"
    chosen_hotel = shown[hotel - 1]
    plan = flight_plan(request, result)   # the same flights, in the same order, as the «Otros vuelos» of the full list
    delta, legs = plan["shift"], plan["legs"]   # no flight number: the flight the prices include
    if flight is not None:
        if not plan["measurable"]:
            return None, None, None, "no_reference"   # the reference flight is not among the options read: there is nothing to measure the difference against
        if isinstance(flight, bool) or not isinstance(flight, int) or not 1 <= flight <= len(plan["others"]):
            return None, None, None, "bad_flight"
        option, _ = plan["others"][flight - 1]
        delta, legs = option["price_total"] - plan["ref_total"], option["legs"]
    party = adults + minors
    pick = {"hotel": chosen_hotel, "legs": legs, "total": round(chosen_hotel["price_client"] * party) + delta}
    return request, result, pick, None
