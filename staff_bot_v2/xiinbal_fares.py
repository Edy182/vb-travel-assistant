# -*- coding: utf-8 -*-
"""The fare families of a flight in Xiinbal («Ver más tarifas»: Zero, Basic, Plus...), read from the flight page of its package search (explored live from the worker on 2026-11-03, Edgar: «las tarifas con equipaje de
mano y documentado»). Each family is a card (`.c-transport-fare`) with a price per person for the round trip and a list of rows; a row ticked with `fa-check` is included and one with `fa-times` is not. The family the
portal selected (the cheapest, «Zero») shows «Seleccionado» instead of a price, which the page gives elsewhere («Seleccionado: 2,482 MXN»).

Seen: Zero = personal item only; Basic = + checked bag of 15 kg (no carry-on); Plus = + cabin bag + 25 kg. So «equipaje de mano» means Plus, which also carries the checked bag (the same as HotelDO's Smart).
`parse` is pure (tested with the real cards); `read` drives the page and is NOT covered by a test with a live portal beyond the exploration it comes from."""
from __future__ import annotations

import re

READ_JS = """() => ({
  selected: ((document.body.innerText.match(/Seleccionado:\\s*([\\d,]+)\\s*MXN/) || [])[1]) || null,
  cards: Array.from(document.querySelectorAll('.c-transport-fare')).map((card) => ({
    title: ((card.querySelector('.c-transport-fare__title') || {}).innerText || '').trim(),
    heading: ((card.querySelector('.c-transport-fare__heading') || {}).innerText || '').replace(/\\s+/g, ' ').trim(),
    rows: Array.from(card.querySelectorAll('.c-transport-fare__item')).map((row) => [(row.innerText || '').replace(/\\s+/g, ' ').trim(), ((row.querySelector('i.c-transport-fare__icon') || {}).className || '')]),
  })),
})"""


def _money(text: str | None) -> float | None:
    found = re.search(r"(\d[\d,]*)\s*MXN", text or "")
    return float(found.group(1).replace(",", "")) if found else None


def parse(raw: dict) -> list[dict]:
    """`[{name, price_pp, selected, includes: {personal, carry_on, checked}}]` from what `READ_JS` returned: only the cards that have rows (the others are the page's other flights). `price_pp` is per person for the round trip."""
    selected_price = float(str(raw.get("selected")).replace(",", "")) if raw.get("selected") else None
    fares = []
    for card in raw.get("cards") or []:
        rows = card.get("rows") or []
        if not rows or not card.get("title"):
            continue
        ticked = lambda pattern: any(re.search(pattern, label, re.I) and "fa-check" in icon for label, icon in rows)   # noqa: E731
        chosen = "SELECCIONADO" in (card.get("heading") or "").upper()
        if any(f["name"] == card["title"] for f in fares):   # the page lists the families of the OUTBOUND flight and then those of the RETURN one (Zero, Basic, Plus twice, seen 2026-11-03): only the first group is the flight's price; mixing both made `fare_choice` compare two legs
            break
        fares.append({"name": card["title"], "price_pp": selected_price if chosen else _money(card.get("heading")), "selected": chosen,
                      "includes": {"personal": ticked(r"bolso de mano|objeto personal"), "carry_on": ticked(r"equipaje de mano"), "checked": ticked(r"equipaje facturado")}})
    return fares


def read(page) -> list[dict]:
    """Opens the fares of the flight the page has selected and reads them. [] when the page has none (never raises)."""
    for _ in range(3):   # the cards come after the page's own scripts: a read that finds none is tried again (an empty list used to be kept as the answer for the whole search)
        try:
            button = page.get_by_text("Ver más tarifas")
            if button.count():
                button.first.scroll_into_view_if_needed(timeout=8000)
                button.first.click(timeout=8000)
                page.wait_for_timeout(2500)
            fares = parse(page.evaluate(READ_JS))
            if fares:
                return fares
        except Exception:   # noqa: BLE001  the search goes on without the fares
            pass
        page.wait_for_timeout(2000)
    return []
