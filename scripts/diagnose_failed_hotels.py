"""
Reproduce the user's search exactly and watch stdout for per-hotel
markers to see WHY Grand Park Royal Cancun and Paradisus Cancun fail
to get flight options.

Headless. Just runs browser_agent.search_travelinn with the same
params and prints all [TravelInn] log lines so we can see the
specific failure mode (no_flight_tab / no_btn / wait timed out /
no flights / regreso error) for those two hotels.
"""

import os
import sys
import time
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

try:
    from dotenv import load_dotenv
    load_dotenv(PROJECT_ROOT / ".env", override=True)
except ImportError:
    pass

import browser_agent  # noqa: E402


def main():
    if not os.getenv("TRAVELINN_USER") or not os.getenv("TRAVELINN_PASS"):
        print("ERROR: TRAVELINN_USER / TRAVELINN_PASS not in environment.")
        sys.exit(1)

    # Match the user's screenshot:
    #   Cancún · 7 nov 2026 – 11 nov 2026 · 2 adultos · 5 estrellas
    #   · todo incluido + vuelo · AIFA (Mexico City secondary airport)
    quote_request = {
        "destino": "Cancun",
        "fecha_ida": "2026-11-07",
        "fecha_vuelta": "2026-11-11",
        "adultos": 2,
        "ninos": 0,
        "edades_ninos": [],
        "tipo": "todo incluido + vuelo",
        "ciudad_salida": "AIFA",
        "categoria_hotel": "5 estrellas",
        "preferencias": "ninguna",
        "nombre_cliente": "Diagnose",
    }

    print("=" * 70)
    print("DIAGNOSE: reproducing user's failing search")
    print("=" * 70)
    for k, v in quote_request.items():
        print(f"  {k}: {v}")
    print()

    t0 = time.time()
    try:
        result = browser_agent.search_travelinn(quote_request, max_results=10)
    except Exception as e:
        import traceback
        print(f"FATAL: {e}")
        traceback.print_exc()
        return
    print(f"\n[diagnose] Scrape took {time.time() - t0:.1f}s")
    print(f"[diagnose] Hotels returned: {len(result.get('results', []))}")
    print()

    print("=" * 70)
    print("PER-HOTEL FLIGHT EXTRACTION SUMMARY")
    print("=" * 70)
    for i, h in enumerate(result.get("results", [])):
        name = h.get("hotel_name", "?")
        all_flights = h.get("all_flight_options") or []
        cheapest = h.get("cheapest_combo")
        ida = len([f for f in all_flights if f.get("direction") == "ida"])
        reg = len([f for f in all_flights if f.get("direction") == "vuelta"])
        marker = "OK" if all_flights else "FAIL"
        cb = "yes" if cheapest else "no"
        print(f"  [{marker}] {i+1:2d}. {name[:50]:50s}  ida={ida:3d} reg={reg:3d} cheapest_combo={cb}")


if __name__ == "__main__":
    main()
