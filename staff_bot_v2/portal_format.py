# -*- coding: utf-8 -*-
"""How a flight is written for a person on WhatsApp (document 55, Edgar 2026-10-29).

The rules, from what Edgar asked and what was read about flight results (one block per flight, times always visible, stops in plain words, the price where the eye lands):
- times in the 12-hour clock with am/pm (the everyday way in Mexico), a leg as a phrase («de 8:05 pm a 11:38 pm»), never arrows or dots as separators;
- the day of each leg (`sáb 12`) instead of the label «Ida»/«Vuelta» alone;
- the airport only when it is news: a flight that leaves from a different airport than most of the options, or that comes back to another one than it left from;
- the luggage in one line («Solo mochila», «Con equipaje de mano», «Con maleta documentada»).

Pure functions over the legs the extension read (`portal_quotes._leg`); nothing here touches the database or a model.
"""
from __future__ import annotations

import re
import unicodedata
from collections import Counter
from datetime import date

WEEKDAYS = ["lun", "mar", "mié", "jue", "vie", "sáb", "dom"]

# The airports the franchises fly from and to most. Anything else is written with its code. «Ojo: sale de AIFA» is the whole point of this table: the portal lists NLU and MEX both as «Ciudad de México».
AIRPORTS = {
    "MEX": "Ciudad de México", "NLU": "AIFA, Ciudad de México", "TLC": "Toluca", "CUN": "Cancún", "GDL": "Guadalajara", "MTY": "Monterrey", "TIJ": "Tijuana", "SJD": "Los Cabos", "PVR": "Puerto Vallarta",
    "MID": "Mérida", "BJX": "El Bajío", "OAX": "Oaxaca", "VER": "Veracruz", "CUU": "Chihuahua", "HMO": "Hermosillo", "QRO": "Querétaro", "PBC": "Puebla", "ACA": "Acapulco", "ZIH": "Ixtapa-Zihuatanejo",
    "CZM": "Cozumel", "VSA": "Villahermosa", "TGZ": "Tuxtla Gutiérrez", "CUL": "Culiacán", "MZT": "Mazatlán", "LAP": "La Paz", "SLP": "San Luis Potosí", "AGU": "Aguascalientes", "MLM": "Morelia",
    "TAM": "Tampico", "PXM": "Puerto Escondido", "HUX": "Huatulco", "CJS": "Ciudad Juárez", "TRC": "Torreón", "DGO": "Durango", "ZCL": "Zacatecas", "CME": "Ciudad del Carmen", "CPE": "Campeche",
}


ORIGIN_ALIASES = {"cdmx": "ciudad de mexico", "df": "ciudad de mexico", "aicm": "ciudad de mexico", "mex": "ciudad de mexico", "aifa": "ciudad de mexico", "nlu": "ciudad de mexico"}


def _plain(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", text or "") if unicodedata.category(c) != "Mn").lower().strip()


def allowed_airports(origin: str | None) -> set[str] | None:
    """The airports of the city the person asked to leave from, or None when the city is not in the table (then nothing is restricted). «Ciudad de México» is MEX and AIFA (NLU), the same metro; Toluca is another city.
    The old scraper's policy (providers/hoteldo_scraper.py, «Hard policy»): when the client asked for CDMX, MEX and NLU are acceptable and TLC is not."""
    key = _plain(origin)
    key = ORIGIN_ALIASES.get(key, key)
    codes = {code for code, name in AIRPORTS.items() if key and key in _plain(name)}
    return codes or None


def airport_choices(origin: str | None) -> list[str]:
    """How to name the airports of the city to leave from, when there is more than one to choose (Ciudad de México: «AICM (MEX)» and «AIFA (NLU)»); an empty list when the city has one airport or is not in the table."""
    codes = sorted(allowed_airports(origin) or [])
    if len(codes) < 2:
        return []
    return [f"{'AICM' if code == 'MEX' else AIRPORTS.get(code, code).split(',')[0]} ({code})" for code in codes]


def asked_airports(request: dict) -> tuple[set[str] | None, str]:
    """The airports a flight must leave from and return to, and how to name them to the person. The airports they NAMED (the filter) win over the city's own: «solo MEX» is MEX at both ends, «MEX y AIFA» both,
    «también Toluca» adds it; without them, the airports of the city they asked to leave from (None when it is not in the table)."""
    named = (request.get("filters") or {}).get("airports")
    if named:
        return set(named), " o ".join(named)
    return allowed_airports(request.get("origin")), request.get("origin") or ""


def within(legs: list[dict], allowed: set[str]) -> bool:
    """A flight that leaves from the asked city and, when it is a round trip, comes back to it."""
    return bool(legs) and legs[0]["from"] in allowed and (len(legs) < 2 or legs[-1]["to"] in allowed)


def clock(hhmm: str) -> str:
    """«20:05» -> «8:05 pm», «00:32» -> «12:32 am»."""
    hour, minute = int(hhmm[:2]), hhmm[3:5]
    return f"{hour % 12 or 12}:{minute} {'am' if hour < 12 else 'pm'}"


def day_label(iso: str) -> str:
    """«2026-12-12» -> «sáb 12»."""
    day = date.fromisoformat(iso)
    return f"{WEEKDAYS[day.weekday()]} {day.day}"


def airport_name(code: str) -> str:
    return AIRPORTS.get(code, code)


def stops_of(text: str | None) -> int | None:
    """The number of stops the portal wrote («Directo» = 0, «1 Escala» = 1); None when it did not say."""
    if re.search(r"directo", text or "", re.I):
        return 0
    found = re.search(r"\d+", text or "")
    return int(found.group()) if found else None


def _stops_words(count: int) -> str:
    return f"{count} escala{'' if count == 1 else 's'}"


def stops_summary(legs: list[dict]) -> str:
    """«vuelo directo», «1 escala», or each leg apart when they differ; empty when the portal did not say."""
    counts = [stops_of(leg.get("stops")) for leg in legs]
    if not counts or any(c is None for c in counts):
        return ""
    if all(c == 0 for c in counts):
        return "vuelo directo"
    if len(set(counts)) == 1:
        return _stops_words(counts[0])
    return ", ".join(f"{name} {'directa' if c == 0 else 'con ' + _stops_words(c)}" for name, c in zip(("ida", "vuelta"), counts))


def airlines_of(legs: list[dict]) -> str:
    return " / ".join(dict.fromkeys(leg["airline"] for leg in legs if leg.get("airline"))) or "Vuelo"


def header(legs: list[dict]) -> str:
    """«Aeroméxico, vuelo directo»."""
    stops = stops_summary(legs)
    return f"{airlines_of(legs)}, {stops}" if stops else airlines_of(legs)


def baggage_kinds(baggage: list[str] | None) -> set[str] | None:
    """What a leg includes: «backpack», «carry_on», «checked» (three separate icons on the portal: any combination exists). None when the page did not say (an empty list); an empty set when it said nothing is included."""
    entries = [str(item).lower() for item in (baggage or []) if item]
    if not entries:
        return None
    kinds: set[str] = set()
    for entry in entries:
        if entry.startswith(("no incluye", "sin ")):
            continue
        if "document" in entry:
            kinds.add("checked")
        elif "mano" in entry:
            kinds.add("carry_on")
        elif "mochila" in entry or "bolsa" in entry:
            kinds.add("backpack")
    return kinds


def baggage_line(baggage: list[str] | None) -> str:
    """What the first leg includes, in one line. The extension lists what the icons say is INCLUDED («Mochila», «Equipaje de mano», «Equipaje documentado»); older reads kept the portal's sentences, whose «No incluye…»
    entries are skipped. An empty list means the page did not say, so no line."""
    kinds = baggage_kinds(baggage)
    if kinds is None:
        return ""
    included = [name for key, name in (("backpack", "mochila"), ("carry_on", "equipaje de mano"), ("checked", "maleta documentada")) if key in kinds]
    if not included:
        return "🎒 Sin equipaje incluido"
    if included == ["mochila"]:
        return "🎒 Solo mochila"
    text = included[0] if len(included) == 1 else ", ".join(included[:-1]) + " y " + included[-1]
    return "🧳 " + text[0].upper() + text[1:]


def leg_line(leg: dict, label: str, day: str | None = None) -> str:
    later = f" (+{leg['days_later']} día{'' if leg['days_later'] == 1 else 's'})" if leg.get("days_later") else ""
    return f"{label}{' ' + day if day else ''}: de {clock(leg['depart'])} a {clock(leg['arrive'])}{later}"


def airport_notes(legs: list[dict], main_origin: str | None = None) -> list[str]:
    """A line only when the airports are news: the flight comes back to another airport than it left from (or leaves another than it arrived at), or it leaves from an airport that is not the one most options use."""
    if len(legs) >= 2:
        going, coming = legs[0], legs[1]
        if going["from"] != coming["to"]:
            return [f"Ojo: sale de {airport_name(going['from'])} y regresa a {airport_name(coming['to'])}"]
        if going["to"] != coming["from"]:
            return [f"Ojo: llega a {airport_name(going['to'])} y regresa desde {airport_name(coming['from'])}"]
    if main_origin and legs and legs[0]["from"] != main_origin:
        return [f"Sale de {airport_name(legs[0]['from'])}"]
    return []


def main_origin(result: dict) -> str | None:
    """The airport most of the options leave from (the reference flight and the alternatives of a package, or the options of a flight search)."""
    origins = [option["legs"][0]["from"] for option in (result.get("flight_options") or []) + (result.get("flights") or []) if option.get("legs")]
    if result.get("flight"):
        origins.append(result["flight"][0]["from"])
    return Counter(origins).most_common(1)[0][0] if origins else None


def _baggage_words(kinds: set[str]) -> str:
    included = [name for key, name in (("backpack", "mochila"), ("carry_on", "equipaje de mano"), ("checked", "maleta documentada")) if key in kinds]
    if not included:
        return "sin equipaje incluido"
    if included == ["mochila"]:
        return "solo mochila"
    return included[0] if len(included) == 1 else ", ".join(included[:-1]) + " y " + included[-1]


def baggage_lines(legs: list[dict]) -> list[str]:
    """The luggage line of a flight: one line when every leg that says what it includes says the same (as always), and, when the outbound and the return differ (a combination of two fares, seen on 2026-10-31:
    the outbound with carry-on and the return only with the backpack), one line that says each way, so a filter that is met on the outbound is never presented as met on both."""
    first = baggage_line(legs[0].get("baggage"))
    if len(legs) < 2:
        return [first] if first else []
    kinds = [baggage_kinds(leg.get("baggage")) for leg in legs[:2]]
    if kinds[0] is None or kinds[1] is None or kinds[0] == kinds[1]:
        return [first] if first else []
    return ["🎒 Ida: " + _baggage_words(kinds[0]) + " · Vuelta: " + _baggage_words(kinds[1])]


def flight_lines(legs: list[dict], check_in: str | None = None, check_out: str | None = None, *, origin: str | None = None, baggage: bool = True) -> list[str]:
    """The legs as phrases with their day, an airport note when there is one, and the luggage line."""
    lines = []
    for i, leg in enumerate(legs):
        if len(legs) == 1:
            label, day = "Vuelo", check_in
        elif i == 0:
            label, day = "Ida", check_in
        elif i == 1:
            label, day = "Vuelta", check_out
        else:
            label, day = f"Tramo {i + 1}", None
        lines.append(leg_line(leg, label, day_label(day) if day else None))
    lines += airport_notes(legs, origin)
    if baggage and legs:
        lines += baggage_lines(legs)
        if legs[0].get("fare_extra"):   # the flight is priced with a better fare to have the luggage on the whole trip (its dialog on the portal)
            lines.append(f"⬆️ Con cambio de tarifa para llevar ese equipaje: +${round(legs[0]['fare_extra']):,} en el total.")
    return lines


_NAME_CUTS = (" by ", " - ", ", ", " (", " All Inclusive", " All-Inclusive")


def short_name(name: str, limit: int = 46) -> str:
    """A hotel's name for the title of an option (Edgar, 2026-11-03: it has to be read in seconds): the portals append the chain, the collection or the plan («… by Royalton, An Autograph Collection All-Inclusive Resort - Adults Only»);
    the title keeps what comes before the first of those, when that is a name by itself (8+ characters), and cuts at a word when it is still longer than `limit`. The text for the client keeps the full name.
    HEURISTIC, named: the separators are the ones seen in HotelDO, Xiinbal and Travel Inn; what would replace it: the portals' own short name, if they gave one."""
    name = " ".join((name or "").split())
    cut = len(name)
    for separator in _NAME_CUTS:
        at = name.find(separator)
        if at >= 8:
            cut = min(cut, at)
    short = name[:cut].strip()
    if len(short) > limit:
        short = short[:limit].rsplit(" ", 1)[0].rstrip(" ,-") + "…"
    return short or name


def leg_compact(leg: dict, label: str, day: str | None = None) -> str:
    """«Ida sáb 16 · 10:45 am → 1:57 pm» (+1 día when it lands the next day)."""
    later = f" (+{leg['days_later']} día{'' if leg['days_later'] == 1 else 's'})" if leg.get("days_later") else ""
    return f"{label}{' ' + day if day else ''} · {clock(leg['depart'])} → {clock(leg['arrive'])}{later}"


def flight_block(legs: list[dict], check_in: str | None = None, check_out: str | None = None, *, origin: str | None = None, compact: bool = True) -> list[str]:
    """A flight as the compact block of an option: the airline in bold with its stops, the legs quoted (WhatsApp draws a bar at their left, which groups them), and the luggage line below them. Empty without legs."""
    if not legs:
        return []
    stops = stops_summary(legs)
    lines = [f"✈️ *{airlines_of(legs)}*" + ((" · " if compact else ", ") + stops if stops else "")]   # `compact=False`: the message that is forwarded to the client keeps phrases, no dots or arrows (an earlier decision, tested)
    for i, leg in enumerate(legs):
        if len(legs) == 1:
            label, day = "Vuelo", check_in
        elif i == 0:
            label, day = "Ida", check_in
        elif i == 1:
            label, day = "Vuelta", check_out
        else:
            label, day = f"Tramo {i + 1}", None
        lines.append("> " + (leg_compact if compact else leg_line)(leg, label, day_label(day) if day else None))
    lines += ["> " + note for note in airport_notes(legs, origin)]
    lines += baggage_lines(legs)
    if legs[0].get("fare_extra"):   # the flight is priced with a better fare to have the luggage on the whole trip (its dialog on the portal)
        lines.append(f"⬆️ Con cambio de tarifa para llevar ese equipaje: +${round(legs[0]['fare_extra']):,} en el total.")
    return lines


def same_flight(legs_a: list[dict], legs_b: list[dict]) -> bool:
    key = lambda legs: [(leg["from"], leg["depart"], leg["to"], leg["arrive"]) for leg in legs]   # noqa: E731
    return bool(legs_a) and key(legs_a) == key(legs_b)
