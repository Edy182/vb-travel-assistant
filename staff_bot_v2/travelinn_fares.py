# -*- coding: utf-8 -*-
"""The fares dialog of a flight in Travel Inn («Añade beneficios a tus vuelos»), read from the text of the dialog (`.modalUS__container`; explored live from the worker on 2026-11-03, Edgar: «las tarifas con equipaje de
mano y documentado»). The dialog opens when an outbound flight is chosen and lists the airline's fare families, each ending with «Ida y regreso por persona + $ N MXN»: the extra per person for the round trip against
the first (cheapest) fare, which is the price of the list («$ 0 MXN»).

What was seen: the wording changes with the airline. Volaris: Zero / Basica / Plus with «Equipaje documentado No incluido» or «1 pieza incluida (15 kg.)» and «Equipaje de mano No incluida» or «1 pieza incluida».
Aeroméxico: Light / Basica / Am plus basica / Clasica with the checked bag as «Desde $43 USD (25 kg/130 cm lineales)», which is a price to ADD it, not an inclusion. So a bag counts as included only when its text says
«incluid…» and does not say «no incluid…» or «Desde $». `parse` is pure; the page driving is in `browser_agent._tinn_fares`.
HEURISTIC (named): the reading is by the words of the two airlines seen; a new airline with another wording makes a bag read as not included (the safe side: the bot offers a dearer fare, never a wrong promise)."""
from __future__ import annotations

import re

_PRICE = re.compile(r"Ida y regreso por persona\s*(?:\+\s*)?\$\s*([\d,]+)\s*MXN", re.I)
_HEADER = re.compile(r"^\s*A[ñn]ade beneficios a tus vuelos\s*", re.I)


def _included(text: str) -> bool:
    return bool(re.search(r"incluid", text, re.I)) and not re.search(r"\bno\s+incluid|desde\s*\$", text, re.I)


def parse(body: str) -> list[dict]:
    """`[{name, extra_pp, personal, carry_on, checked}]` from the dialog's text, in the order of the dialog (the first is the cheapest, extra 0). `extra_pp` is per person for the round trip."""
    body = re.sub(r"\s+", " ", body or "")
    fares = []
    start = 0
    for price in _PRICE.finditer(body):
        segment = _HEADER.sub("", body[start:price.start()]).strip()
        start = price.end()
        first = re.search(r"Equipaje", segment, re.I)
        checked = re.search(r"Equipaje\s+documentado(.*?)(?=Equipaje\s+de\s+mano|$)", segment, re.I)
        carry_on = re.search(r"Equipaje\s+de\s+mano(.*?)(?=Art[ií]culo\s+Personal|$)", segment, re.I)
        personal = re.search(r"Art[ií]culo\s+Personal(.*?)(?=Prioridad|Check-?in|Reembolso|Cambios|$)", segment, re.I)
        if not first or not first.start():
            continue
        fares.append({"name": segment[:first.start()].strip(), "extra_pp": float(price.group(1).replace(",", "")),
                      "personal": bool(personal and _included(personal.group(1))), "carry_on": bool(carry_on and _included(carry_on.group(1))), "checked": bool(checked and _included(checked.group(1)))})
    return fares


# ----------------------------------------------------------------------------- the fare of a PACKAGE's flight (reservation review page)
# A package's flight is not chosen in a dialog: its fare is named on the reservation review («Aeromexico - Light» above «¿Qué incluye mi tarifa?», once per leg; read live on 2026-11-03, `window.__params` is not
# needed). The luggage each fare includes is what the fares dialog of a flight-only search showed for the same airline (the table below). A fare that is not in the table says NOTHING about luggage (the leg stays
# «sin confirmar»), never a guess. HEURISTIC, named: the table has the fares seen (Aeroméxico Light / Basica / Am plus basica, Volaris Zero / Basica / Plus); what would replace it: reading «¿Qué incluye mi tarifa?».
_PERSONAL, _CARRY, _CHECKED = "Mochila", "Equipaje de mano", "Equipaje documentado"
FARE_BAGGAGE = {
    ("aeromexico", "light"): [_PERSONAL],
    ("aeromexico", "basica"): [_PERSONAL, _CARRY],
    ("aeromexico", "am plus basica"): [_PERSONAL, _CARRY],
    ("volaris", "zero"): [_PERSONAL],
    ("volaris", "basica"): [_PERSONAL, _CHECKED],
    ("volaris", "plus"): [_PERSONAL, _CARRY, _CHECKED],
}
_REVIEW_FARE = re.compile(r"([^\n]{2,40}?)\s+-\s+([^\n]{2,30})\n\s*¿Qué incluye mi tarifa\?")


def _plain(text: str) -> str:
    import unicodedata
    return " ".join("".join(c for c in unicodedata.normalize("NFD", text or "") if unicodedata.category(c) != "Mn").lower().split())


def baggage_of(airline: str, fare: str) -> list[str]:
    """The luggage a fare includes, or [] when the pair is not one that was seen (nothing is claimed)."""
    return list(FARE_BAGGAGE.get((_plain(airline), _plain(fare)), []))


def parse_review(text: str) -> list[list[str]]:
    """`[luggage of the outbound, luggage of the return]` from the text of the reservation review; [] when it does not name two fares."""
    found = _REVIEW_FARE.findall(text or "")
    return [baggage_of(a, f) for a, f in found[:2]] if len(found) >= 2 else []


def cheapest_with(fares: list[dict], want: str | None) -> dict | None:
    """The cheapest fare of a flight that has the luggage asked for (`want`: «carry_on» or «checked»): `{fare, extra_pp, baggage}` with the extra per person for the round trip and the luggage it includes (the labels HotelDO's legs
    use); None when none has it or `want` is something else. A fare whose extra was not read is not a candidate."""
    key = {"carry_on": "carry_on", "checked": "checked"}.get(want or "")
    having = [f for f in fares if key and f.get(key) and f.get("extra_pp") is not None]
    if not having:
        return None
    best = min(having, key=lambda f: f["extra_pp"])
    return {"fare": best["name"], "extra_pp": best["extra_pp"], "baggage": [label for k, label in (("personal", _PERSONAL), ("carry_on", _CARRY), ("checked", _CHECKED)) if best.get(k)]}
