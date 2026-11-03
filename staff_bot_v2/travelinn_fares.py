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
