"""Xiinbal via Claude Computer Use agent.

Same pattern as hoteldo_agent but simpler infrastructure: Xiinbal runs
fine on Playwright's bundled Chromium through Railway's own IP (no
DataDome, no residential proxy needed). We reuse the existing
xiinbal_scraper._login() + _search() for the deterministic navigation,
then hand the results page to Claude's Computer Use agent for extraction.

Activation:
  XIINBAL_USE_AGENT=1   (feature flag)
  ANTHROPIC_API_KEY     (required for the agent)

If the flag is unset, providers/xiinbal_scraper.search_xiinbal runs the
legacy hand-rolled extraction.
"""

from __future__ import annotations

import os
import time
from typing import Any, Optional

from providers.computer_use_agent import ComputerUseAgent, AgentResult

XIINBAL_URL = "https://xiinbal.paquetedinamico.com"


_BASE_SYSTEM = """You are a travel agent's automation assistant. You are looking at
Xiinbal's package-search RESULTS page — the navigation and search have
already been executed by deterministic code. Your job is to inspect
the current page and extract the top matching hotel packages.

Strict business rules (do not violate):
  1. AIRPORTS: Only accept flights from/to the client's requested origin
     airport. If the client asked for CDMX / AICM / MEX, the Ida flight
     MUST depart from MEX or NLU (both are Mexico City metro). NEVER
     return a package whose outbound leg departs from TLC (Toluca);
     drop the whole option rather than substitute.
  2. RETURN LEG: if the return lands at a different airport than
     origin, include the option but flag `return_mismatch: true`.
  3. CIVIL HOURS: Mark `return_predawn: true` if the return leg departs
     before 05:00 or arrives after 23:30.
  4. NO INVENTORY: If Xiinbal shows no matching packages, return an
     empty list with a short explanation in `no_inventory_reason`.
     Do not invent results.
  5. FLIGHTS INCLUDED: Only return package-style results (hotel + flight).
  6. RANKING: Order by best value (price vs. star rating).

How to work on this page:
  - You should already be on the Xiinbal results page when you start.
    Hotel cards (or an 'Alojamientos' list) should be visible.
  - If you see a login page or an empty search form, do NOT try to
    navigate. Report `authentication_failed: true` and stop.
  - Scroll to see all hotel options. Click a hotel card if you need
    detailed flight times — Xiinbal's vmash page shows ida + vuelta
    segments and package price.
  - For each hotel you return: extract name, stars, board, price per
    person, price total, and flight details (ida + vuelta times, IATA
    airport codes, airline, stops).
  - When you have 3-5 solid options, call the `return_results` tool.
    Don't keep clicking once you have the data.
"""


_EXTRACTION_SCHEMA = {
    "hotels": [
        {
            "hotel_name": "string — hotel commercial name",
            "stars": "int — star rating (1-5)",
            "board": "string — 'Todo Incluido' / 'Desayuno' / 'Solo Hospedaje' etc.",
            "price_per_person_mxn": "number — price per person in MXN",
            "price_total_mxn": "number — total for the whole party in MXN",
            "nights": "int",
            "zone": "string — neighborhood / area if visible, else empty",
            "flight_ida": {
                "departure_airport": "string — IATA (e.g. MEX)",
                "arrival_airport": "string — IATA",
                "departure_time": "string — HH:MM",
                "arrival_time": "string — HH:MM",
                "airline": "string",
                "stops": "int — 0 for direct",
            },
            "flight_vuelta": {
                "departure_airport": "string — IATA",
                "arrival_airport": "string — IATA",
                "departure_time": "string — HH:MM",
                "arrival_time": "string — HH:MM",
                "airline": "string",
                "stops": "int",
            },
            "origin_mismatch": "bool",
            "return_mismatch": "bool",
            "return_predawn": "bool",
            "notes": "string — anything noteworthy",
        }
    ],
    "no_inventory_reason": "string — empty if hotels list is non-empty",
    "authentication_failed": "bool",
}


def _build_task(quote_request: dict) -> str:
    q = quote_request
    dest = q.get("destino") or ""
    origin = q.get("ciudad_salida") or ""
    adults = q.get("adultos") or 2
    kids = q.get("ninos") or 0
    fecha_ida = q.get("fecha_ida") or ""
    fecha_vuelta = q.get("fecha_vuelta") or ""
    categoria = q.get("categoria_hotel") or ""
    prefs = q.get("preferencias") or ""
    tipo = q.get("tipo") or "paquete"

    lines = [
        f"The page below shows Xiinbal results for a {tipo} search.",
        f"Client context:",
        f"  Destination: {dest}",
        f"  Origin: {origin}",
        f"  Dates: {fecha_ida} → {fecha_vuelta}",
        f"  Party: {adults} adults" + (f", {kids} children" if kids else ""),
    ]
    if categoria:
        lines.append(f"  Preferred category: {categoria}")
    if prefs:
        lines.append(f"  Client notes: {prefs}")
    lines.append("")
    lines.append(
        "Read the hotels shown on this page, click any cards needed to see "
        "flight details, and return the top 3-5 matching packages via the "
        "return_results tool. Respect the business rules above — especially "
        "the airport rule (no TLC under an AICM ask)."
    )
    return "\n".join(lines)


def search_xiinbal_agent(quote_request: dict, max_results: int = 5) -> dict:
    """Entry point matching search_xiinbal's result shape. Deterministic
    code navigates to the Xiinbal results page via the legacy _login()
    + _search(); the agent extracts from whatever is rendered there.
    Falls back gracefully if login or navigation fails."""
    t0 = time.time()
    errors: list[str] = []
    from playwright.sync_api import sync_playwright
    from providers.xiinbal_scraper import _login, _search

    viewport = (
        int(os.getenv("AGENT_SCREENSHOT_WIDTH", "1280")),
        int(os.getenv("AGENT_SCREENSHOT_HEIGHT", "768")),
    )

    agent_result: Optional[AgentResult] = None
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True)
            ctx = browser.new_context(
                user_agent=(
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/120.0.0.0 Safari/537.36"
                ),
                viewport={"width": viewport[0], "height": viewport[1]},
                locale="es-MX",
            )
            page = ctx.new_page()
            try:
                if not _login(page, ctx):
                    errors.append("Xiinbal login failed")
                    browser.close()
                    return {"source": "xiinbal", "results": [], "errors": errors}
                # Navigate to results. _search handles the form fill +
                # Buscar click. It returns (mode, flight_data) — we
                # ignore the flight_data because the agent will read
                # flights from the rendered page.
                _search(page, quote_request)
                time.sleep(5)  # results page settle
                agent = ComputerUseAgent(page, viewport=viewport)
                agent_result = agent.run(
                    task=_build_task(quote_request),
                    extraction_schema=_EXTRACTION_SCHEMA,
                    max_turns=int(os.getenv("AGENT_MAX_TURNS", "20")),
                    budget_usd=float(os.getenv("AGENT_PER_RUN_BUDGET_USD", "0.50")),
                )
            finally:
                try:
                    browser.close()
                except Exception:
                    pass
    except Exception as e:
        errors.append(f"Xiinbal agent error: {type(e).__name__}: {e}")
        return {"source": "xiinbal", "results": [], "errors": errors,
                "search_time_seconds": round(time.time() - t0, 1)}

    elapsed = round(time.time() - t0, 1)
    if agent_result is None or not agent_result.ok:
        errors.append(agent_result.message if agent_result else "agent did not run")
        return {"source": "xiinbal", "results": [], "errors": errors,
                "search_time_seconds": elapsed}

    data = agent_result.data or {}
    if data.get("authentication_failed"):
        errors.append("Agent reported authentication_failed")

    hotels = data.get("hotels") or []
    results = []
    for h in hotels[:max_results]:
        ida = h.get("flight_ida") or {}
        vuelta = h.get("flight_vuelta") or {}
        flight_details = []
        if ida:
            flight_details.append({"direction": "ida", **ida})
        if vuelta:
            flight_details.append({"direction": "vuelta", **vuelta})
        results.append({
            "hotel_name": h.get("hotel_name"),
            "supplier": "Xiinbal",
            "stars": h.get("stars"),
            "zone": h.get("zone", ""),
            "board": h.get("board", ""),
            "nights": h.get("nights", 0),
            "price_per_person": h.get("price_total_mxn", h.get("price_per_person_mxn", 0)),
            "price_total": h.get("price_total_mxn", 0),
            "price_currency": "MXN",
            "flight_details": flight_details,
            "origin_mismatch": bool(h.get("origin_mismatch")),
            "return_mismatch": bool(h.get("return_mismatch")),
            "return_predawn": bool(h.get("return_predawn")),
            "badge": "Vuelo incluido",
            "highlights": h.get("notes", ""),
            "option_id": f"xiinbal_agent_{len(results)}",
        })

    return {
        "source": "xiinbal",
        "results": results,
        "errors": errors,
        "search_time_seconds": elapsed,
        "agent_turns": agent_result.turns_used,
        "agent_cost_usd": round(agent_result.cost_usd, 4),
        "no_inventory_reason": data.get("no_inventory_reason", ""),
    }
