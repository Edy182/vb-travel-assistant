"""
Daily health check for the TravelInn scraper.

Runs ONE minimal scrape with fixed params (Cancún, 2 adults, 30 days
out) and verifies: (1) at least 1 hotel returned, (2) cheapest_combo
is populated. If either fails, sends a WhatsApp alert to the admin's
notify_numbers via Twilio.

Run manually:
    venv/Scripts/python.exe scripts/health_check.py

Or schedule as a Railway cron job (daily at 8am Mexico time):
    python scripts/health_check.py

Loads .env automatically. Uses the same TravelInn cookies + Twilio
credentials as the production app.
"""

import os
import sys
from datetime import datetime, timedelta
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

try:
    from dotenv import load_dotenv
    load_dotenv(PROJECT_ROOT / ".env", override=True)
except ImportError:
    pass


def send_alert(message):
    """Send WhatsApp alert to the admin tenant's notify_numbers."""
    try:
        from db import init_db, list_tenants, get_tenant
        init_db()
        tenants = list_tenants()
        # Find the admin tenant (or first tenant as fallback)
        admin = None
        for t in tenants:
            full = get_tenant(t["id"])
            if full and full.get("is_admin"):
                admin = full
                break
        if not admin and tenants:
            admin = get_tenant(tenants[0]["id"])
        if not admin:
            print(f"[health_check] No tenant found to send alert", flush=True)
            return

        notify_numbers = [n.strip() for n in (admin.get("notify_numbers", "") or "").split(",") if n.strip()]
        if not notify_numbers:
            print(f"[health_check] No notify_numbers configured for admin tenant", flush=True)
            return

        from twilio.rest import Client
        sid = admin.get("twilio_account_sid") or os.getenv("TWILIO_ACCOUNT_SID")
        token = admin.get("twilio_auth_token") or os.getenv("TWILIO_AUTH_TOKEN")
        from_phone = admin.get("twilio_phone") or os.getenv("TWILIO_WHATSAPP_NUMBER", "")
        if not from_phone.startswith("whatsapp:"):
            from_phone = f"whatsapp:+{from_phone.lstrip('+')}"

        client = Client(sid, token)
        for number in notify_numbers:
            try:
                client.messages.create(body=message, from_=from_phone, to=number)
                print(f"[health_check] Alert sent to {number}", flush=True)
            except Exception as e:
                print(f"[health_check] Alert send error to {number}: {e}", flush=True)
    except Exception as e:
        print(f"[health_check] Alert system error: {e}", flush=True)


def main():
    print("[health_check] Starting TravelInn scraper health check...", flush=True)

    # Fixed search params — 30 days out so dates are always in the future
    check_in = (datetime.now() + timedelta(days=30)).strftime("%Y-%m-%d")
    check_out = (datetime.now() + timedelta(days=34)).strftime("%Y-%m-%d")

    quote_request = {
        "destino": "Cancun",
        "fecha_ida": check_in,
        "fecha_vuelta": check_out,
        "adultos": 2,
        "ninos": 0,
        "edades_ninos": [],
        "tipo": "todo incluido + vuelo",
        "ciudad_salida": "Ciudad de Mexico",
        "categoria_hotel": "5 estrellas",
        "preferencias": "ninguna",
        "nombre_cliente": "HealthCheck",
    }

    try:
        from browser_agent import search_travelinn
        result = search_travelinn(quote_request, max_results=2)
    except Exception as e:
        msg = f"⚠️ VOYAGE HEALTH CHECK FAILED\n\nEl scraper de TravelInn no pudo ejecutarse:\n{str(e)[:200]}\n\nRevisa Railway logs."
        print(f"[health_check] FAIL — scraper crashed: {e}", flush=True)
        send_alert(msg)
        sys.exit(1)

    hotels = result.get("results", [])
    errors = result.get("errors", [])
    has_combo = any(h.get("cheapest_combo") for h in hotels)
    has_flights = any(h.get("all_flight_options") for h in hotels)

    issues = []
    if len(hotels) == 0:
        issues.append("0 hoteles encontrados")
    if not has_combo:
        issues.append("ningún hotel tiene cheapest_combo")
    if not has_flights:
        issues.append("ningún hotel tiene flight_options")
    if errors:
        issues.append(f"errores: {', '.join(errors[:2])}")

    if issues:
        msg = (
            f"⚠️ VOYAGE HEALTH CHECK FAILED\n\n"
            f"Búsqueda: Cancún {check_in} → {check_out}, 2 adultos\n"
            f"Hoteles: {len(hotels)}\n"
            f"Problemas: {'; '.join(issues)}\n\n"
            f"Revisa Railway logs y cookies de TravelInn."
        )
        print(f"[health_check] FAIL — {'; '.join(issues)}", flush=True)
        send_alert(msg)
        sys.exit(1)
    else:
        print(
            f"[health_check] OK — {len(hotels)} hotels, "
            f"cheapest_combo={'yes' if has_combo else 'no'}, "
            f"flights={'yes' if has_flights else 'no'}",
            flush=True,
        )
        # Send success alert so you know the cron is running.
        # Remove this after the first week of green results.
        send_alert(
            f"✅ VOYAGE HEALTH CHECK OK\n\n"
            f"Búsqueda: Cancún {check_in} → {check_out}\n"
            f"Hoteles: {len(hotels)}, combo: {'sí' if has_combo else 'no'}, "
            f"vuelos: {'sí' if has_flights else 'no'}"
        )
        sys.exit(0)


if __name__ == "__main__":
    main()
