"""
Run the production scraper locally in HEADED mode so we can see what
the Cambiar vuelo screen actually looks like and capture the diagnostic
output that commit 5e2f1db added.

Usage:
    venv/Scripts/python.exe scripts/debug_scraper.py

Loads .env, monkey-patches Playwright to launch a visible browser,
then calls browser_agent.search_travelinn with a real-looking
quote_request. The scraper does its full normal flow (login via
saved cookies, search, hotel scrape, second-pass Cambiar vuelo loop)
and prints every [TravelInn] log line as it goes — including the
diag: line from the second pass.

This is the same code path that runs on Railway, just visible.
"""

import os
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

# Load environment variables BEFORE importing browser_agent (it reads
# TRAVELINN_USER / TRAVELINN_PASS at module load time).
try:
    from dotenv import load_dotenv
    load_dotenv(PROJECT_ROOT / ".env", override=True)
except ImportError:
    pass

# Monkey-patch Playwright's BrowserType.launch to force headless=False
# so we can see the browser during the run. Must happen BEFORE importing
# browser_agent because that module imports playwright at the top.
from playwright.sync_api import BrowserType as _BrowserType
_original_launch = _BrowserType.launch

def _patched_launch(self, **kwargs):
    kwargs["headless"] = False
    kwargs.setdefault("slow_mo", 100)  # 100ms delay between actions for visibility
    print(f"[debug] Forcing headless=False for {self.name}")
    return _original_launch(self, **kwargs)

_BrowserType.launch = _patched_launch  # type: ignore[method-assign]

# Now import the scraper module — it picks up the patched launch
import browser_agent  # noqa: E402

import json  # noqa: E402


def main():
    if not os.getenv("TRAVELINN_USER") or not os.getenv("TRAVELINN_PASS"):
        print("ERROR: TRAVELINN_USER / TRAVELINN_PASS not in environment.")
        print("       Make sure your .env file is in the project root.")
        sys.exit(1)

    print("=" * 70)
    print("DEBUG SCRAPER — running search_travelinn in HEADED mode")
    print("=" * 70)
    print(f"User: {os.getenv('TRAVELINN_USER')}")
    print(f"Cookies: {(PROJECT_ROOT / 'travelinn_cookies.json').exists()}")
    print()

    quote_request = {
        "destino": "Cancun",
        "fecha_ida": "2026-08-15",
        "fecha_vuelta": "2026-08-20",
        "adultos": 2,
        "ninos": 1,
        "edades_ninos": [7],
        "tipo": "todo incluido + vuelo",
        "ciudad_salida": "Ciudad de Mexico",
        "categoria_hotel": "5 estrellas",
        "preferencias": "ninguna",
        "nombre_cliente": "Debug",
    }

    print("Calling search_travelinn with:")
    print(json.dumps(quote_request, indent=2, ensure_ascii=False))
    print()
    print("-" * 70)
    print("Scraper output below — watch the [TravelInn] lines:")
    print("-" * 70)
    print()

    try:
        result = browser_agent.search_travelinn(quote_request, max_results=3)
    except Exception as e:
        import traceback
        print(f"\nFATAL: {e}")
        traceback.print_exc()
        return

    print()
    print("=" * 70)
    print("FINAL RESULT")
    print("=" * 70)
    print(f"source: {result.get('source')}")
    print(f"results: {len(result.get('results', []))}")
    print(f"errors: {result.get('errors', [])}")
    print()
    if result.get("results"):
        for i, r in enumerate(result["results"][:3]):
            print(f"  hotel {i + 1}: {r.get('hotel_name')}")
            print(f"    flight_details: {len(r.get('flight_details') or [])} legs")
            print(f"    all_flight_options: {len(r.get('all_flight_options') or [])} legs")
            print(f"    rooms: {len(r.get('rooms') or [])} rooms")


if __name__ == "__main__":
    main()
