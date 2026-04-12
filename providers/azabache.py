"""
Azabache provider — uses Browser-use (AI-driven browser agent) to
search the Azabache B2B portal for hotel packages.

Portal URL: https://portal.azabache.travel/login
Simple username/password login (no CAPTCHA).
Credentials: AZABACHE_USER and AZABACHE_PASS env vars.
"""

import asyncio
import json
import os
import time

from browser_use import Agent, Browser, ChatAnthropic

AZABACHE_URL = "https://portal.azabache.travel/login"
AZABACHE_DASHBOARD = "https://portal.azabache.travel"


def _build_search_task(quote_request: dict, max_results: int = 5) -> str:
    destino = quote_request.get("destino", "Cancun")
    fecha_ida = quote_request.get("fecha_ida", "")
    fecha_vuelta = quote_request.get("fecha_vuelta", "")
    adultos = quote_request.get("adultos", 2)
    ninos = quote_request.get("ninos", 0)
    edades_ninos = quote_request.get("edades_ninos", [])
    categoria = quote_request.get("categoria_hotel", "")
    tipo = quote_request.get("tipo", "")

    user = os.getenv("AZABACHE_USER", "")
    password = os.getenv("AZABACHE_PASS", "")

    needs_flights = any(w in tipo.lower() for w in ["vuelo", "flight", "paquete"])

    kids_text = ""
    if ninos > 0:
        ages = ", ".join(str(a) for a in edades_ninos) if edades_ninos else "unknown ages"
        kids_text = f", {ninos} children (ages: {ages})"

    return f"""You are a travel agent searching on Azabache (Mexican B2B travel portal). Be FAST — minimize clicks.

STEP 1 — LOGIN:
Go to {AZABACHE_URL}
Enter username: {user}
Enter password: {password}
Click login. If a popup appears, close it.

STEP 2 — SEARCH:
Find the hotel/package search form on the dashboard.
{"Look for a 'Paquetes' or 'Vuelo+Hotel' tab since the customer needs flights." if needs_flights else "Look for a 'Hoteles' or 'Alojamiento' tab."}
Fill in:
  Destination: {destino}
  Check-in: {fecha_ida}
  Check-out: {fecha_vuelta}
  Adults: {adultos}
  {"Children: " + str(ninos) + " (ages: " + ", ".join(str(a) for a in edades_ninos) + ")" if ninos > 0 else "No children"}
  Rooms: 1
{"  Origin: " + quote_request.get("ciudad_salida", "") if needs_flights else ""}
Click search/buscar.

STEP 3 — FILTER:
When results load, {"apply " + categoria + " star filter if available" if categoria else "no filter needed"}.
{"Apply 'Todo Incluido' meal plan filter if available." if "todo incluido" in tipo.lower() else ""}
Sort by price if possible.

STEP 4 — EXTRACT TOP {max_results}:
For each hotel:
  - hotel_name: full name
  - stars: count star icons (1-5)
  - zone: location
  - board: meal plan
  - price_total: TOTAL price (read digits carefully)
  - price_currency: "MXN" or "USD"
  - room_type: room name if visible
  - highlights: badges/tags

Return ONLY a JSON array:
[{{"hotel_name": "...", "stars": 5, "zone": "...", "board": "Todo Incluido", "price_total": 25000, "price_currency": "MXN", "room_type": "...", "highlights": ""}}]
"""


async def _async_search_azabache(quote_request: dict, max_results: int = 5) -> dict:
    t0 = time.time()
    results = []
    errors = []

    if not os.getenv("AZABACHE_USER") or not os.getenv("AZABACHE_PASS"):
        return {
            "source": "azabache",
            "results": [],
            "errors": ["AZABACHE_USER/AZABACHE_PASS not set in environment"],
        }

    try:
        llm = ChatAnthropic(model="claude-sonnet-4-6", temperature=0.0)
        browser = Browser(headless=False)

        task = _build_search_task(quote_request, max_results)
        agent = Agent(task=task, llm=llm, browser=browser)

        print(f"[Azabache] Starting Browser-use agent...", flush=True)
        result = await agent.run()

        output_text = result.final_result() if hasattr(result, "final_result") else str(result)
        print(f"[Azabache] Agent finished in {time.time() - t0:.1f}s", flush=True)

        if output_text:
            try:
                text = output_text.strip()
                start = text.index("[")
                end = text.rindex("]") + 1
                hotels = json.loads(text[start:end])

                for i, h in enumerate(hotels[:max_results]):
                    results.append({
                        "hotel_name": h.get("hotel_name", ""),
                        "supplier": "Azabache",
                        "stars": int(h.get("stars", 0) or 0),
                        "zone": h.get("zone", ""),
                        "board": h.get("board", ""),
                        "nights": 0,
                        "price_per_person": float(h.get("price_total", 0) or 0),
                        "price_per_night": float(h.get("price_per_night", 0) or 0),
                        "price_total": float(h.get("price_total", 0) or 0),
                        "price_currency": h.get("price_currency", "MXN"),
                        "badge": h.get("highlights", ""),
                        "highlights": h.get("highlights", ""),
                        "rooms": [],
                        "recommended_room": {"room_type": h.get("room_type", "")},
                        "flight_details": [],
                        "all_flight_options": [],
                        "cheapest_combo": {},
                        "flight_included": "vuelo" in (quote_request.get("tipo", "") or "").lower(),
                        "option_id": f"azabache_{i}",
                    })
                print(f"[Azabache] Parsed {len(results)} hotels", flush=True)
            except (json.JSONDecodeError, ValueError) as e:
                print(f"[Azabache] Failed to parse output: {e}", flush=True)
                errors.append(f"Parse error: {str(e)[:100]}")
        else:
            errors.append("Agent returned no output")

        try:
            await browser.close()
        except Exception:
            pass

    except Exception as e:
        print(f"[Azabache] Agent error: {e}", flush=True)
        errors.append(str(e)[:200])

    return {
        "source": "azabache",
        "results": results,
        "errors": errors,
        "search_time_seconds": round(time.time() - t0, 1),
    }


def search_azabache(quote_request: dict, max_results: int = 5) -> dict:
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(_async_search_azabache(quote_request, max_results))
    finally:
        loop.close()
