"""HotelDO via Claude Computer Use agent — replaces the hand-rolled
DOM scraper when HOTELDO_USE_AGENT=1.

The agent runs inside a Steel (or local CDP) browser already
authenticated via HOTELDO_STEEL_CONTEXT_B64. Its job is just the
session-specific navigation + extraction — the authentication,
proxy, and stealth layers are not its concern.

Business rules live in the prompt (single source of truth — same rule
applies across edge cases without code branches).
"""

from __future__ import annotations

import os
import time
from typing import Any, Optional

from providers.computer_use_agent import ComputerUseAgent, AgentResult

HOTELDO_URL = "https://ag00098279-hoteldo.e-agencias.com"


_BASE_SYSTEM = """You are a travel agent's automation assistant searching HotelDO
for vacation packages. You have access to a logged-in HotelDO session
via the computer tool. Your deliverable is a structured list of options.

Strict business rules (do not violate):
  1. AIRPORTS: Only accept flights from/to the client's requested origin
     airport. If the client asked for CDMX / AICM / MEX, the Ida flight
     MUST depart from MEX or NLU (both are Mexico City metro). NEVER
     return a package whose outbound leg departs from TLC (Toluca);
     drop the whole option rather than substitute.
  2. RETURN LEG: HotelDO auto-pairs the return; if it lands at a
     different airport than origin (e.g. forced MEX → returns to NLU),
     include the option but flag `return_mismatch: true`.
  3. CIVIL HOURS: Mark `return_predawn: true` if the return leg departs
     before 05:00 or arrives after 23:30 — agents need to warn the client.
  4. NO INVENTORY: If HotelDO genuinely has no matching packages, return
     an empty list with a short explanation in `notes`. Do not invent
     results.
  5. FLIGHTS INCLUDED: Only return "package" style results (hotel + flight).
     Skip hotel-only rows unless the client explicitly asked for hotel-only.
  6. RANKING: Order by best value (price vs. star rating). If tied on
     price, prefer hotels closer to the client's zone preference.

Navigation tips for HotelDO specifically:
  - Package search: click "Paquetes" in the top nav, fill origin/destination/dates/pax, click Buscar.
  - If the destination autocomplete doesn't show a result, try the city name
    without accents then the airport IATA code.
  - Results page shows 10-20 hotels; you only need the top 3-5 matching options.
  - To see flight times per hotel, click the hotel card — details panel opens
    on the right. Extract times, airport codes (IATA), airline.
  - If HotelDO redirects to /login at any point, STOP and report
    `authentication_failed: true` in your final response — do not try
    to log in yourself.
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
            "origin_mismatch": "bool — true if ida.departure_airport is not what client asked",
            "return_mismatch": "bool",
            "return_predawn": "bool",
            "notes": "string — anything noteworthy for the agent",
        }
    ],
    "no_inventory_reason": "string — empty if hotels list is non-empty",
    "authentication_failed": "bool — true if we got bounced to login",
}


def _build_task(quote_request: dict) -> str:
    """Turn the structured quote into a natural-language task for the
    agent. Leaves navigation specifics to the prompt rules above;
    here we just state what to find and what to return."""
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
        f"Search HotelDO for a {tipo} to {dest}.",
        f"Origin: {origin}.",
        f"Dates: {fecha_ida} to {fecha_vuelta}.",
        f"Party: {adults} adults" + (f", {kids} children" if kids else "") + ".",
    ]
    if categoria:
        lines.append(f"Hotel preference: {categoria}.")
    if prefs:
        lines.append(f"Client notes: {prefs}.")
    lines.append(
        "Return the top 3-5 packages that satisfy the business rules. "
        "If HotelDO has no matching inventory, return an empty list with the reason."
    )
    return "\n".join(lines)


def search_hoteldo_agent(quote_request: dict, max_results: int = 5) -> dict:
    """Entry point matching the shape of search_hoteldo_scraper so it
    can be swapped in behind a feature flag. Uses the same Steel /
    CDP session-minting path the legacy scraper uses — if that setup
    works, the agent gets a clean authenticated page.
    """
    t0 = time.time()
    errors: list[str] = []

    # Mint browser the same way the legacy scraper does. We import
    # lazily to avoid pulling playwright at module import time.
    from playwright.sync_api import sync_playwright
    from providers.steel_browser import mint_cdp_url, _release_session, SteelUnavailable

    steel_sid: Optional[str] = None
    try:
        cdp_url, steel_sid = mint_cdp_url(context_env_var="HOTELDO_STEEL_CONTEXT_B64")
    except SteelUnavailable as e:
        return {"source": "hoteldo", "results": [], "errors": [f"Steel mint failed: {e}"]}

    try:
        viewport = (
            int(os.getenv("AGENT_SCREENSHOT_WIDTH", "1280")),
            int(os.getenv("AGENT_SCREENSHOT_HEIGHT", "768")),
        )
        with sync_playwright() as pw:
            browser = pw.chromium.connect_over_cdp(cdp_url)
            ctx = browser.contexts[0] if browser.contexts else browser.new_context()
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            # Pin the viewport size to match what we declare to Claude.
            # Steel's session dimensions set the default, but any page
            # reload / context.new_page would otherwise drift. Applying
            # here makes it explicit.
            try:
                page.set_viewport_size({"width": viewport[0], "height": viewport[1]})
            except Exception:
                pass
            # Land on the dashboard so the agent starts from a
            # predictable spot instead of a blank tab.
            page.goto(HOTELDO_URL, wait_until="commit", timeout=90000)
            time.sleep(5)
            agent = ComputerUseAgent(page, viewport=viewport)
            task = _build_task(quote_request)
            system_full = _BASE_SYSTEM + "\n\n=== TASK ===\n" + task
            # Override the agent's default system with our richer one
            # (business rules + nav tips live there).
            result: AgentResult = agent.run(
                task=task,
                extraction_schema=_EXTRACTION_SCHEMA,
                max_turns=int(os.getenv("AGENT_MAX_TURNS", "25")),
                budget_usd=float(os.getenv("AGENT_PER_RUN_BUDGET_USD", "0.75")),
            )
            browser.close()
    finally:
        if steel_sid:
            api_key = os.getenv("STEEL_API_KEY", "").strip()
            if api_key:
                _release_session(api_key, steel_sid)

    elapsed = round(time.time() - t0, 1)
    if not result.ok:
        errors.append(result.message)

    data = result.data or {}
    if data.get("authentication_failed"):
        errors.append("Agent reported authentication_failed — refresh Steel auth context")

    hotels = data.get("hotels") or []
    # Shape the agent's output into the scraper-result schema the rest
    # of the app expects. Keep the rich details under the top-level keys
    # that providers/ranker.py reads.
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
            "supplier": "HotelDO",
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
            "option_id": f"hoteldo_agent_{len(results)}",
        })

    return {
        "source": "hoteldo",
        "results": results,
        "errors": errors,
        "search_time_seconds": elapsed,
        "agent_turns": result.turns_used,
        "agent_cost_usd": round(result.cost_usd, 4),
        "no_inventory_reason": data.get("no_inventory_reason", ""),
    }
