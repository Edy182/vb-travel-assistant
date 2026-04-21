"""
Health check for all three scrapers: TravelInn, HotelDO, Xiinbal.

Runs a single known-good search (Cancún, 2 adultos, 30 días out) against
each scraper serially and reports pass/fail per provider plus what came
back. Exits 0 if all three pass, 1 if any fails.

Run from repo root:
    venv/Scripts/python.exe scripts/health_check_all.py

Optional flags:
    --provider travelinn|hoteldo|xiinbal   run only one
    --destino Cancun                        override destination
    --alert                                 send WhatsApp alert on failures
"""

import argparse
import os
import sys
import time
import traceback
from datetime import datetime, timedelta
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

try:
    from dotenv import load_dotenv
    load_dotenv(PROJECT_ROOT / ".env", override=True)
except ImportError:
    pass


def _build_quote(destino: str):
    check_in = (datetime.now() + timedelta(days=30)).strftime("%Y-%m-%d")
    check_out = (datetime.now() + timedelta(days=34)).strftime("%Y-%m-%d")
    return {
        "destino": destino,
        "fecha_ida": check_in,
        "fecha_vuelta": check_out,
        "adultos": 2,
        "ninos": 0,
        "edades_ninos": [],
        "tipo": "todo incluido + vuelo",
        "ciudad_salida": "AICM",
        "categoria_hotel": "5 estrellas",
        "preferencias": "ninguna",
        "nombre_cliente": "HealthCheck",
    }


def _run_one(name, fn, quote, max_results):
    print(f"\n━━━ {name} ━━━", flush=True)
    t0 = time.time()
    try:
        result = fn(quote, max_results=max_results)
    except Exception as e:
        elapsed = time.time() - t0
        print(f"[{name}] CRASHED after {elapsed:.1f}s: {e}", flush=True)
        traceback.print_exc()
        return {"provider": name, "ok": False, "reason": f"crashed: {e}", "elapsed": elapsed, "hotels": 0}
    elapsed = time.time() - t0
    hotels = result.get("results", []) if isinstance(result, dict) else (result or [])
    errors = result.get("errors", []) if isinstance(result, dict) else []
    issues = []
    if not hotels:
        issues.append("0 hoteles")
    has_price = any((h.get("price_total") or h.get("price_per_person") or 0) for h in hotels)
    if hotels and not has_price:
        issues.append("hoteles sin precio")
    has_flights = any(h.get("flight_details") or h.get("all_flight_options") for h in hotels)
    if hotels and not has_flights:
        issues.append("hoteles sin vuelos")
    if errors:
        issues.append(f"errores: {errors[:1]}")
    ok = not issues
    print(f"[{name}] {'OK' if ok else 'FAIL'} — {len(hotels)} hoteles, {elapsed:.1f}s"
          + (f", problemas: {'; '.join(issues)}" if issues else ""),
          flush=True)
    if hotels:
        sample = hotels[0]
        print(f"  sample: {sample.get('hotel_name','?')} "
              f"${sample.get('price_total') or sample.get('price_per_person') or 0:,} "
              f"flights={len(sample.get('flight_details') or [])}",
              flush=True)
    return {
        "provider": name,
        "ok": ok,
        "reason": "; ".join(issues) if issues else "ok",
        "elapsed": elapsed,
        "hotels": len(hotels),
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--provider", choices=["travelinn", "hoteldo", "xiinbal", "all"], default="all")
    ap.add_argument("--destino", default="Cancun")
    ap.add_argument("--max-results", type=int, default=3)
    ap.add_argument("--alert", action="store_true", help="Send WhatsApp alert on failure")
    args = ap.parse_args()

    quote = _build_quote(args.destino)
    print(f"Health check: {quote['destino']} {quote['fecha_ida']} → {quote['fecha_vuelta']}, "
          f"{quote['adultos']} adultos, desde {quote['ciudad_salida']}", flush=True)

    results = []
    if args.provider in ("travelinn", "all"):
        from browser_agent import search_travelinn
        results.append(_run_one("TravelInn", search_travelinn, quote, args.max_results))
    if args.provider in ("hoteldo", "all"):
        from providers.hoteldo_scraper import search_hoteldo_scraper
        results.append(_run_one("HotelDO", search_hoteldo_scraper, quote, args.max_results))
    if args.provider in ("xiinbal", "all"):
        from providers.xiinbal_scraper import search_xiinbal
        results.append(_run_one("Xiinbal", search_xiinbal, quote, args.max_results))

    print("\n━━━ RESUMEN ━━━", flush=True)
    for r in results:
        badge = "✅" if r["ok"] else "❌"
        print(f"  {badge} {r['provider']:10s}  {r['hotels']:2d} hoteles  {r['elapsed']:5.1f}s  {r['reason']}", flush=True)

    failed = [r for r in results if not r["ok"]]
    if failed and args.alert:
        try:
            from scripts.health_check import send_alert
            lines = [f"- {r['provider']}: {r['reason']}" for r in failed]
            send_alert(
                "⚠️ VOYAGE HEALTH CHECK (multi-scraper)\n\n"
                f"Búsqueda: {quote['destino']} {quote['fecha_ida']} → {quote['fecha_vuelta']}\n"
                f"Fallas:\n" + "\n".join(lines)
            )
        except Exception as e:
            print(f"Alert failed: {e}", flush=True)

    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
