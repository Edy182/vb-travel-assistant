"""
Xiinbal provider — uses Browser-use (AI-driven browser agent) to
search the Xiinbal B2B portal for hotel packages.

Portal URL: https://xiinbal.paquetedinamico.com
No CAPTCHA — simple email/password login.
Credentials: XIINBAL_USER and XIINBAL_PASS env vars.
"""

import asyncio
import json
import os
import time
from pathlib import Path

from browser_use import Agent, Browser, ChatAnthropic

XIINBAL_URL = "https://xiinbal.paquetedinamico.com"


def _build_search_task(quote_request: dict, max_results: int = 5) -> str:
    destino = quote_request.get("destino", "Cancun")
    fecha_ida = quote_request.get("fecha_ida", "")
    fecha_vuelta = quote_request.get("fecha_vuelta", "")
    adultos = quote_request.get("adultos", 2)
    ninos = quote_request.get("ninos", 0)
    edades_ninos = quote_request.get("edades_ninos", [])
    categoria = quote_request.get("categoria_hotel", "")

    kids_text = ""
    if ninos > 0:
        ages = ", ".join(str(a) for a in edades_ninos) if edades_ninos else "unknown ages"
        kids_text = f", {ninos} children (ages: {ages})"

    user = os.getenv("XIINBAL_USER", "")
    password = os.getenv("XIINBAL_PASS", "")

    needs_flights = any(w in (quote_request.get("tipo", "") or "").lower() for w in ["vuelo", "flight", "paquete"])
    search_tab = "Transporte+Alojamiento" if needs_flights else "Alojamiento"

    return f"""You are a travel agent searching on Xiinbal (Mexican B2B portal). Be FAST — minimize unnecessary clicks and exploration.

STEP 1 — LOGIN (do this quickly):
Go to {XIINBAL_URL}
Enter email: {user}
Enter password: {password}
Click the login button. If a popup appears, close it immediately.

STEP 2 — SELECT THE RIGHT TAB:
Look for tabs or sections on the dashboard. Select "{search_tab}".
- If the customer wants flights + hotel, click "Transporte+Alojamiento" (NOT just "Alojamiento")
- If the customer wants hotel only, click "Alojamiento"

STEP 3 — FILL SEARCH FORM (be precise):
  Destination: {destino}
  Check-in date: {fecha_ida}
  Check-out date: {fecha_vuelta}
  Adults: {adultos}
  {"Children: " + str(ninos) + " (ages: " + ", ".join(str(a) for a in edades_ninos) + ")" if ninos > 0 else "No children"}
  Rooms: 1
{"  Origin city: " + quote_request.get("ciudad_salida", "") if needs_flights else ""}
Click "Buscar" or the search button.

STEP 4 — APPLY FILTERS:
Wait for results to load. If there are star-rating filters, {"select " + categoria + " filter" if categoria else "do not filter"}.
If there's a meal plan filter and the customer wants "todo incluido", apply that filter.
Sort by price (cheapest first) if a sort option is available.

STEP 5 — EXTRACT TOP {max_results} RESULTS:
For each hotel read CAREFULLY:
  - hotel_name: full name
  - stars: count the star icons (1-5)
  - zone: location text
  - board: meal plan shown
  - price_total: the TOTAL price number (not per night). Read digits carefully.
  - price_currency: "MXN" or "USD"
  - room_type: room name if visible
  - highlights: any badges or tags

Return ONLY a JSON array, no explanation:
[{{"hotel_name": "...", "stars": 5, "zone": "...", "board": "Todo Incluido", "price_total": 25000, "price_currency": "MXN", "room_type": "...", "highlights": ""}}]
"""


async def _async_search_xiinbal(quote_request: dict, max_results: int = 5) -> dict:
    t0 = time.time()
    results = []
    errors = []

    if not os.getenv("XIINBAL_USER") or not os.getenv("XIINBAL_PASS"):
        return {
            "source": "xiinbal",
            "results": [],
            "errors": ["XIINBAL_USER/XIINBAL_PASS not set in environment"],
        }

    try:
        llm = ChatAnthropic(model="claude-sonnet-4-6", temperature=0.0)
        browser = Browser(headless=False)

        task = _build_search_task(quote_request, max_results)
        agent = Agent(task=task, llm=llm, browser=browser)

        print(f"[Xiinbal] Starting Browser-use agent...", flush=True)
        result = await agent.run()

        output_text = result.final_result() if hasattr(result, "final_result") else str(result)
        print(f"[Xiinbal] Agent finished in {time.time() - t0:.1f}s", flush=True)

        if output_text:
            try:
                text = output_text.strip()
                start = text.index("[")
                end = text.rindex("]") + 1
                hotels = json.loads(text[start:end])

                for i, h in enumerate(hotels[:max_results]):
                    results.append({
                        "hotel_name": h.get("hotel_name", ""),
                        "supplier": "Xiinbal",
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
                        "option_id": f"xiinbal_{i}",
                    })
                print(f"[Xiinbal] Parsed {len(results)} hotels", flush=True)
            except (json.JSONDecodeError, ValueError) as e:
                print(f"[Xiinbal] Failed to parse output: {e}", flush=True)
                errors.append(f"Parse error: {str(e)[:100]}")
        else:
            errors.append("Agent returned no output")

        try:
            await browser.close()
        except Exception:
            pass

    except Exception as e:
        print(f"[Xiinbal] Agent error: {e}", flush=True)
        errors.append(str(e)[:200])

    return {
        "source": "xiinbal",
        "results": results,
        "errors": errors,
        "search_time_seconds": round(time.time() - t0, 1),
    }


def search_xiinbal(quote_request: dict, max_results: int = 5) -> dict:
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(_async_search_xiinbal(quote_request, max_results))
    finally:
        loop.close()
