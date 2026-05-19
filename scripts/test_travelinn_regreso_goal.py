"""
Goal-acceptance test for the TravelInn regreso fallback PR.

Runs search_travelinn against MEX→CUN 15-22 jun 2 adults using local
cookies, then verifies:
  - >=80% of hotel results have len(all_flight_options['vueltas']) >= 1
  - those hotels have flight_details with 2 legs (ida + vuelta)

Exits 0 if the threshold holds, 1 otherwise. Writes full result JSON
to /tmp/travelinn_goal_result.json for inspection.
"""

import json
import sys
import os
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
os.chdir(PROJECT_ROOT)
sys.path.insert(0, str(PROJECT_ROOT))

from browser_agent import search_travelinn

QUOTE = {
    "destino": "Cancún",
    "fecha_ida": "2026-06-15",
    "fecha_vuelta": "2026-06-22",
    "adultos": 2,
    "ninos": 0,
    "tipo": "hotel + vuelo",
    "ciudad_salida": "Ciudad de Mexico",
}

OUT_PATH = PROJECT_ROOT / "tmp_travelinn_goal_result.json"


def main():
    print(f"[goal-test] Running search_travelinn with {QUOTE}", flush=True)
    result = search_travelinn(QUOTE, max_results=8)

    OUT_PATH.write_text(json.dumps(result, indent=2, ensure_ascii=False, default=str))
    print(f"[goal-test] Full result written to {OUT_PATH}", flush=True)

    hotels = [r for r in result.get("results", []) if r.get("hotel_name")]
    print(f"[goal-test] hotels: {len(hotels)}", flush=True)
    if not hotels:
        print(f"[goal-test] No hotels in result. Errors: {result.get('errors')}", flush=True)
        sys.exit(1)

    with_vuelta = 0
    with_two_legs = 0
    for h in hotels:
        opts = h.get("all_flight_options") or []
        vueltas = [o for o in opts if (o.get("direction") or "").startswith("vuelta")]
        legs = h.get("flight_details") or []
        has_v = len(vueltas) >= 1
        has_two = len(legs) >= 2 and any(
            (l.get("direction") or "").startswith("ida") for l in legs
        ) and any(
            (l.get("direction") or "").startswith("vuelta") for l in legs
        )
        if has_v:
            with_vuelta += 1
        if has_two:
            with_two_legs += 1
        print(
            f"  {h.get('hotel_name','?')[:40]:40s} | vueltas={len(vueltas)} | legs={len(legs)} | "
            f"has_v={has_v} has_two={has_two}",
            flush=True,
        )

    ratio_v = with_vuelta / len(hotels)
    ratio_t = with_two_legs / len(hotels)
    print(
        f"[goal-test] ratio with vuelta: {ratio_v:.0%} ({with_vuelta}/{len(hotels)})",
        flush=True,
    )
    print(
        f"[goal-test] ratio with 2-leg flight_details: {ratio_t:.0%} ({with_two_legs}/{len(hotels)})",
        flush=True,
    )

    if ratio_v >= 0.8 and ratio_t >= 0.8:
        print("[goal-test] PASS — both ratios >= 80%", flush=True)
        sys.exit(0)
    print("[goal-test] FAIL — at least one ratio under 80%", flush=True)
    sys.exit(1)


if __name__ == "__main__":
    main()
