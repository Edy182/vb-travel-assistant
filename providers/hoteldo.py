"""
HotelDO provider — uses Browser-use (AI-driven browser agent) to
search the HotelDO B2B portal for hotel packages.

Unlike the TravelInn scraper (hand-coded CSS selectors), this agent
uses Claude's vision to navigate the portal, fill search forms, and
extract results. It's slower and costs ~$2-5 MXN per search in LLM
tokens, but self-heals when HotelDO changes their UI.

Credentials: HOTELDO_USER and HOTELDO_PASS env vars, or per-tenant
fields in the DB (not yet implemented).

Portal URL: https://backend.hoteldo.com/Login
"""

import asyncio
import json
import os
import time
from pathlib import Path

from browser_use import Agent, Browser, ChatAnthropic

PROJECT_ROOT = Path(__file__).resolve().parent.parent
HOTELDO_URL = "https://ag00098279-hoteldo.e-agencias.com/login/signin"
HOTELDO_DASHBOARD_URL = "https://ag00098279-hoteldo.e-agencias.com"
HOTELDO_COOKIES_PATH = PROJECT_ROOT / "hoteldo_cookies.json"


def _build_search_task(quote_request: dict, max_results: int = 5) -> str:
    """Build the natural-language task prompt for the Browser-use agent."""
    destino = quote_request.get("destino", "Cancun")
    fecha_ida = quote_request.get("fecha_ida", "")
    fecha_vuelta = quote_request.get("fecha_vuelta", "")
    adultos = quote_request.get("adultos", 2)
    ninos = quote_request.get("ninos", 0)
    edades_ninos = quote_request.get("edades_ninos", [])
    tipo = quote_request.get("tipo", "hotel + vuelo")
    categoria = quote_request.get("categoria_hotel", "")

    kids_text = ""
    if ninos > 0:
        ages = ", ".join(str(a) for a in edades_ninos) if edades_ninos else "unknown ages"
        kids_text = f", {ninos} children (ages: {ages})"

    user = os.getenv("HOTELDO_USER", "")
    password = os.getenv("HOTELDO_PASS", "")

    return f"""You are a travel agent assistant searching for hotel packages on HotelDO (a B2B travel portal).

You are ALREADY LOGGED IN (cookies were pre-loaded). Do NOT try to log in — go directly to the dashboard/search.

STEP 1 — NAVIGATE:
Go to {HOTELDO_DASHBOARD_URL}
If there's a popup or modal, close it.
Look for a hotel search form on the dashboard.

STEP 2 — SEARCH:
Search for:
  Destination: {destino}
  Check-in: {fecha_ida}
  Check-out: {fecha_vuelta}
  Guests: {adultos} adults{kids_text}
  Room: 1 room
Look for a search form — it might be labeled "Buscar", "Search", "Hoteles", or similar.
Fill in the fields and submit the search.

STEP 3 — EXTRACT RESULTS:
From the results page, extract the TOP {max_results} hotel options.
For EACH hotel, extract:
  - hotel_name: the hotel's full name
  - stars: number of stars (1-5)
  - zone: location/area name
  - board: meal plan (e.g., "Todo Incluido", "Desayuno", "Solo Hospedaje")
  - price_total: the total price shown (for all travelers combined)
  - price_currency: "MXN" or "USD"
  - rooms: list of available room types with prices if shown
  - highlights: any special tags (e.g., "Best Seller", "Free Cancellation")

IMPORTANT:
- Read the prices CAREFULLY — distinguish between per-night, per-person, and total prices
- If the portal shows prices in USD, note that in price_currency
- If there are filters for star rating or meal plan, apply them if the customer specified a category ({categoria})

STEP 4 — RETURN DATA:
Return the results as a JSON array. Each element should have the fields listed above.
Return ONLY the JSON array, no other text.
"""


async def _async_search_hoteldo(quote_request: dict, max_results: int = 5) -> dict:
    """Run the Browser-use agent to search HotelDO."""
    t0 = time.time()
    results = []
    errors = []

    if not os.getenv("HOTELDO_USER") or not os.getenv("HOTELDO_PASS"):
        return {
            "source": "hoteldo",
            "results": [],
            "errors": ["HOTELDO_USER/HOTELDO_PASS not set in environment"],
        }

    try:
        # Load saved cookies for pre-authenticated session
        cookies_file = HOTELDO_COOKIES_PATH
        if not cookies_file.exists():
            # Try decoding from env var (Railway deployment)
            b64 = os.getenv("HOTELDO_COOKIES_B64", "")
            if b64:
                import base64
                decoded = base64.b64decode(b64.strip(), validate=False)
                cookies_file.write_bytes(decoded)
                print(f"[HotelDO] Decoded cookies from HOTELDO_COOKIES_B64", flush=True)
            else:
                return {
                    "source": "hoteldo",
                    "results": [],
                    "errors": ["No hoteldo_cookies.json found. Run: python scripts/refresh_hoteldo_cookies.py"],
                }

        with open(cookies_file) as f:
            cookies = json.load(f)
        print(f"[HotelDO] Loaded {len(cookies)} saved cookies", flush=True)

        # Build browser with cookies as storage state
        storage_state = {"cookies": cookies, "origins": []}

        llm = ChatAnthropic(model="claude-sonnet-4-6", temperature=0.0)
        browser = Browser(headless=False, storage_state=storage_state)

        task = _build_search_task(quote_request, max_results)
        agent = Agent(task=task, llm=llm, browser=browser)

        print(f"[HotelDO] Starting Browser-use agent...", flush=True)
        result = await agent.run()

        # Parse the agent's output — it should be a JSON array
        output_text = result.final_result() if hasattr(result, "final_result") else str(result)
        print(f"[HotelDO] Agent finished in {time.time() - t0:.1f}s", flush=True)
        print(f"[HotelDO] Raw output length: {len(output_text or '')}", flush=True)

        if output_text:
            try:
                # Find the JSON array in the output
                text = output_text.strip()
                start = text.index("[")
                end = text.rindex("]") + 1
                hotels = json.loads(text[start:end])

                for i, h in enumerate(hotels[:max_results]):
                    results.append({
                        "hotel_name": h.get("hotel_name", ""),
                        "supplier": "HotelDO",
                        "stars": int(h.get("stars", 0) or 0),
                        "zone": h.get("zone", ""),
                        "board": h.get("board", ""),
                        "nights": 0,  # computed from dates
                        "price_per_person": float(h.get("price_total", 0) or 0),
                        "price_per_night": float(h.get("price_per_night", 0) or 0),
                        "price_total": float(h.get("price_total", 0) or 0),
                        "price_currency": h.get("price_currency", "MXN"),
                        "badge": h.get("highlights", ""),
                        "highlights": h.get("highlights", ""),
                        "rooms": h.get("rooms", []),
                        "recommended_room": {},
                        "flight_details": [],
                        "all_flight_options": [],
                        "cheapest_combo": {},
                        "flight_included": "vuelo" in (quote_request.get("tipo", "") or "").lower(),
                        "option_id": f"hoteldo_{i}",
                    })
                print(f"[HotelDO] Parsed {len(results)} hotels", flush=True)
            except (json.JSONDecodeError, ValueError) as e:
                print(f"[HotelDO] Failed to parse output: {e}", flush=True)
                errors.append(f"Parse error: {str(e)[:100]}")
        else:
            errors.append("Agent returned no output")

        try:
            await browser.close()
        except Exception:
            pass

    except Exception as e:
        print(f"[HotelDO] Agent error: {e}", flush=True)
        errors.append(str(e)[:200])

    return {
        "source": "hoteldo",
        "results": results,
        "errors": errors,
        "search_time_seconds": round(time.time() - t0, 1),
    }


def search_hoteldo(quote_request: dict, max_results: int = 5) -> dict:
    """Synchronous wrapper for the async Browser-use agent.

    Called by the provider registry, which runs each provider in a
    thread. We create a new event loop per call since Flask threads
    don't have one by default.
    """
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(_async_search_hoteldo(quote_request, max_results))
    finally:
        loop.close()
