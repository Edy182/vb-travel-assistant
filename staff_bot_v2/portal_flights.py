# -*- coding: utf-8 -*-
"""The answer to a FLIGHT-ONLY search: the cheapest, the most comfortable and the best flight, in one message (document 55, Edgar 2026-10-29).

The same idea and the same discomfort prices as the packages (`portal_packages`, see its docstring for what is heuristic and why), without a hotel: the portal's price of a flight is for the whole party and is what it is.
- «La más barata»: the lowest price;
- «La más cómoda»: the fewest discomforts (stops, an airport that is not the one the trip started at, a schedule outside Gisela's rule), the cheaper one when they tie;
- «La mejor opción»: the lowest price AFTER adding what the discomforts are worth in pesos per person.
A flight that wins several labels is shown once with all of them. The message has no commission to hide (flights have none), so it is already the text to forward to a client.

The numbers of the message are the numbers the person uses for `request_flight_fares` (the fares of one flight): `fares_request` reads them through `curate`.
"""
from __future__ import annotations

from staff_bot_v2 import flight_hours
from staff_bot_v2 import portal_format as fmt
from staff_bot_v2 import portal_packages as pk
from staff_bot_v2 import portal_quotes as pq

LABELS = {"cheapest": "La más barata", "comfortable": "La más cómoda", "best": "La mejor opción", "other": "Otra opción"}
FLIGHTS_SHOWN = 5   # up to this many flights (Edgar, 2026-11-02; the search engines show 5 to 10)


def eligible(request: dict, result: dict) -> tuple[list[dict], str]:
    """The options that meet the flight filters and leave from (and return to) the asked airports or city, and why there are none when there are none: `filters` or `airports`."""
    filters = request.get("filters") or {}
    options = pq.apply_flight_filters(result["flights"], filters) if filters else list(result["flights"])
    allowed, _ = fmt.asked_airports(request)
    if allowed is not None:   # MEX and AIFA are both Ciudad de México; Toluca is not
        in_city = [o for o in options if fmt.within(o["legs"], allowed)]
        if options and not in_city:
            return [], "airports"
        options = in_city
    humane = [o for o in options if flight_hours.humane(o["legs"])]   # the hours of `flight_hours`; when the portal has nothing inside them, what exists is offered
    return (humane or options), ("filters" if filters and not options else "")


def curate(request: dict, result: dict) -> list[dict] | None:
    """Up to `FLIGHTS_SHOWN` flights (the cheapest, the most comfortable, the best, then the next cheapest), each with every label it wins. None when there is none to choose from."""
    if request.get("mode") != "flights" or request.get("faresFor") or not result.get("ok") or not result.get("flights"):
        return None
    party = request["adults"] + len(request["childAges"])
    sources = [("HotelDO", result)] + [(name, part) for name, part in (result.get("others") or {}).items() if part.get("flights")]
    every = []
    for name, source in sources:   # every platform's eligible flights are ranked together (Edgar, 2026-11-03)
        every += [(name, option) for option in eligible(request, source)[0]]
    if not every:
        return None
    ident = lambda option: pk._flight_key(option["legs"]) + (option["legs"][0]["airline"],)   # noqa: E731  (the same flight: the same airports, times and airline)
    order = {name: i for i, (name, _) in enumerate(sources)}
    candidates = []
    for name, option in every:
        # the same flight in ANOTHER platform is offered once, where it is cheaper (HotelDO first on a tie), and says where else it is; fare variants of a flight inside ONE platform all stay
        elsewhere = [(other, o) for other, o in every if other != name and ident(o) == ident(option)]
        if any(o["price_total"] < option["price_total"] or (o["price_total"] == option["price_total"] and order[other] < order[name]) for other, o in elsewhere):
            continue
        penalty = pk._flight_penalty(option["legs"])
        also = sorted(((other, o["price_total"]) for other, o in elsewhere), key=lambda pair: pair[1])[:2]
        candidates.append({"option": option, "legs": option["legs"], "total": option["price_total"], "penalty": penalty, "adjusted": option["price_total"] + party * penalty, "key": pk._flight_key(option["legs"]), "source": name,
                           "multi": len(sources) > 1, "also_in": also if len(sources) > 1 else []})
    winners = [("cheapest", min(candidates, key=lambda c: (c["total"], c["penalty"], c["key"]))), ("comfortable", min(candidates, key=lambda c: (c["penalty"], c["total"], c["key"]))),
               ("best", min(candidates, key=lambda c: (c["adjusted"], c["total"], c["key"])))]
    picks: list[dict] = []
    for label, candidate in winners:
        same = next((p for p in picks if p["key"] == candidate["key"] and p["total"] == candidate["total"]), None)
        if same:
            same["labels"].append(label)
        else:
            picks.append({**candidate, "labels": [label]})
    for candidate in sorted(candidates, key=lambda c: (c["total"], c["penalty"], c["key"])):   # one flight that wins everything would leave the person with nothing to compare: complete to FLIGHTS_SHOWN with the next cheapest
        if len(picks) >= FLIGHTS_SHOWN:
            break
        if not any(p["key"] == candidate["key"] and p["total"] == candidate["total"] for p in picks):
            picks.append({**candidate, "labels": ["other"]})
    for pick in picks:
        pick["reasons"] = [_reason(label, pick) for label in pick["labels"]]
    return picks


def _facts(legs: list[dict]) -> list[str]:
    facts = []
    if fmt.stops_summary(legs) == "vuelo directo":
        facts.append("vuelo directo")
    if legs and not legs[0]["days_later"] and legs[0]["arrive"] <= pk.ARRIVE_BY:
        facts.append("llegas temprano")
    if len(legs) >= 2 and pk.RETURN_FROM <= legs[1]["depart"] <= pk.RETURN_UNTIL:
        facts.append("regresas a buena hora")
    if len(legs) >= 2 and legs[0]["from"] == legs[1]["to"] and legs[0]["to"] == legs[1]["from"]:
        facts.append("sale y regresa al mismo aeropuerto")
    return facts


def _reason(label: str, pick: dict) -> str:
    if label == "other":
        return ""
    if label == "cheapest":
        return "Es el menor precio."
    facts = _facts(pick["legs"])
    lead = "La de menos molestias" if label == "comfortable" else "El mejor equilibrio entre precio y comodidad"
    return lead + (f": {pk._list_words(facts)}." if facts else ".")


def _title(pick: dict) -> str:
    names = [LABELS[label] for label in pick["labels"]]
    return " y ".join([names[0]] + [name[0].lower() + name[1:] for name in names[1:]])


def render_curated(request: dict, result: dict, picks: list[dict]) -> str:
    """The message: the flights with their reason and their price for the whole party, ready to forward (no commission exists to hide)."""
    adults, children = request["adults"], len(request["childAges"])
    who = f"{adults} adulto{'' if adults == 1 else 's'}" + (f" y {children} menor{'' if children == 1 else 'es'}" if children else "")
    lines = [f"Hola, estas son las opciones de vuelo de {request['origin']} a {request['destination']}, ida el {pq._long_date(request['checkIn'])} y regreso el {pq._long_date(request['checkOut'])} ({who}):"]
    filters = request.get("filters") or {}
    if filters:
        eligible_count = len(eligible(request, result)[0])
        counted = f" De {len(result['flights'])} opciones, {eligible_count} cumplen." if eligible_count != len(result["flights"]) else ""
        lines.append(f"Filtros: {pq.describe_flight_filters(filters)}.{counted}")
    origin = fmt.main_origin(result)
    for i, pick in enumerate(picks, start=1):
        money = lambda amount: pq._money(amount, pick["option"]["currency"])   # noqa: E731
        reasons = " ".join(pick["reasons"]).strip()
        lines += ["", f"*{i}. {_title(pick)}*"] + ([f"_{reasons}_"] if reasons else []) + ["", f"💰 *{money(pick['total'])}* en total", ""] + fmt.flight_block(pick["legs"], request["checkIn"], request["checkOut"], origin=origin, compact=False)
        if pick.get("multi"):
            lines += ["", f"📍 {pick['source']}"] + [f"También en {other} por {money(total)}" for other, total in pick.get("also_in") or []]
    lines += ["", "Precio vigente hoy; se confirma al reservar. Los boletos de avión no son reembolsables."]
    return "\n".join(lines)
