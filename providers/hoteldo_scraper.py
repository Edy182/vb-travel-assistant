"""
HotelDO hand-coded Playwright scraper.

Portal: https://ag00098279-hoteldo.e-agencias.com
Login: reCAPTCHA — uses saved cookies from manual login.
Credentials: HOTELDO_USER / HOTELDO_PASS env vars.
Cookies: hoteldo_cookies.json (Playwright format).

Tabs: Alojamientos (hotel-only), Paquetes (hotel+flight), Vuelos (flights-only).
Tech: Angular SPA with data-cy selectors.
"""

import json
import os
import re
import time
from datetime import datetime
from pathlib import Path

from playwright.sync_api import sync_playwright

PROJECT_ROOT = Path(__file__).resolve().parent.parent
HOTELDO_URL = "https://ag00098279-hoteldo.e-agencias.com"
COOKIES_PATH = PROJECT_ROOT / "hoteldo_cookies.json"


def _login(page, context):
    """Load saved cookies and navigate to dashboard."""
    if not COOKIES_PATH.exists():
        b64 = os.getenv("HOTELDO_COOKIES_B64", "")
        if b64:
            import base64
            decoded = base64.b64decode(b64.strip(), validate=False)
            COOKIES_PATH.write_bytes(decoded)
            print("[HotelDO] Decoded cookies from env var", flush=True)
        else:
            print("[HotelDO] No cookies. Run: python scripts/hoteldo_manual_login.py", flush=True)
            return False

    try:
        with open(COOKIES_PATH) as f:
            cookies = json.load(f)
        context.add_cookies(cookies)
        print(f"[HotelDO] Loaded {len(cookies)} cookies", flush=True)
    except Exception as e:
        print(f"[HotelDO] Cookie load error: {e}", flush=True)
        return False

    page.goto(HOTELDO_URL, wait_until="domcontentloaded", timeout=30000)
    time.sleep(3)

    if "login" in page.url.lower():
        print(f"[HotelDO] Cookies expired — redirected to login: {page.url}", flush=True)
        return False

    print(f"[HotelDO] Logged in: {page.url}", flush=True)
    return True


def _needs_flights(quote_request):
    """Determine if Paquetes tab should be used."""
    tipo = (quote_request.get("tipo") or "").lower()
    ciudad_salida = (quote_request.get("ciudad_salida") or "").strip()
    flight_keywords = ["vuelo", "flight", "paquete", "transporte"]
    return any(w in tipo for w in flight_keywords) or bool(ciudad_salida)


def _resolve_city_code(page, destino):
    """Call the suggestions API to get the HotelDO city code for a destination."""
    import urllib.parse
    hint = urllib.parse.quote(destino)
    result = page.evaluate(f"""async () => {{
        try {{
            const resp = await fetch('/suggestions?locale=es_MX&profile=sbox-hotels-facet&hint={hint}');
            const data = await resp.json();
            const groups = data.items || data.groups || [];
            for (const g of groups) {{
                for (const item of (g.items || [])) {{
                    const t = item.target || {{}};
                    if (t.type === 'CITY' || t.type === 'DESTINATION') {{
                        return {{code: t.gid || t.id, display: item.display, facet: 'city'}};
                    }}
                }}
            }}
            for (const g of groups) {{
                for (const item of (g.items || [])) {{
                    const parents = (item.target || {{}}).parents || {{}};
                    if (parents.city) return {{code: parents.city, display: item.display, facet: 'city'}};
                }}
            }}
            return null;
        }} catch(e) {{ return null; }}
    }}""")
    if result:
        print(f"[HotelDO] Resolved '{destino}' -> {result['code']} ({result.get('display','')})", flush=True)
    return result


def _search(page, quote_request):
    """Resolve city code and navigate directly to results URL."""
    destino = quote_request.get("destino", "Cancun")
    fecha_ida = quote_request.get("fecha_ida", "")
    fecha_vuelta = quote_request.get("fecha_vuelta", "")
    adultos = quote_request.get("adultos", 2)
    ninos = quote_request.get("ninos", 0)
    use_flights = _needs_flights(quote_request)

    city = _resolve_city_code(page, destino)
    if not city:
        print(f"[HotelDO] Could not resolve city code for '{destino}'", flush=True)
        return use_flights

    city_code = city["code"]

    # Build occupancy string for URL: adults[-childage1[-childage2...]]
    occ_parts = [str(adultos)]
    if ninos > 0:
        edades = quote_request.get("edades_ninos", [])
        for i in range(ninos):
            age = edades[i] if i < len(edades) else 8
            occ_parts.append(str(age))
    occ_str = "-".join(occ_parts)

    # URL pattern: /accommodations/results/{CITY_CODE}/{CHECKIN}/{CHECKOUT}/{OCCUPANCY}
    results_url = (
        f"{HOTELDO_URL}/accommodations/results/{city_code}"
        f"/{fecha_ida}/{fecha_vuelta}/{occ_str}"
        f"?from=SB2&facet=city&reSearch=true"
    )
    print(f"[HotelDO] Navigating to results: {results_url}", flush=True)
    page.goto(results_url, wait_until="domcontentloaded", timeout=30000)

    # Wait for hotel cards to render
    time.sleep(5)
    try:
        page.wait_for_selector('.accommodation-cluster, .results-cluster-container', timeout=30000)
        print("[HotelDO] Results loaded", flush=True)
    except Exception:
        time.sleep(10)
        print("[HotelDO] Results wait extended — continuing", flush=True)

    return use_flights


def _apply_filters(page, quote_request):
    """Apply star and meal plan filters on results sidebar."""
    tipo = (quote_request.get("tipo") or "").lower()
    categoria = (quote_request.get("categoria_hotel") or "").lower()

    # Wait for filters to render
    time.sleep(3)

    # Star filter
    if categoria:
        target_stars = 0
        if "5" in categoria or "lujo" in categoria:
            target_stars = 5
        elif "4" in categoria:
            target_stars = 4
        elif "3" in categoria:
            target_stars = 3

        if target_stars > 0:
            for s in range(target_stars, 6):
                page.evaluate(f"""() => {{
                    const labels = document.querySelectorAll('label, span, [class*=filter-item], [class*=checkbox]');
                    for (const el of labels) {{
                        const text = (el.textContent || '').trim();
                        if (text.includes('{s}') && text.toLowerCase().includes('estrella')) {{
                            const chk = el.querySelector('input[type=checkbox]') || el;
                            chk.click();
                            return true;
                        }}
                    }}
                    return false;
                }}""")
                time.sleep(0.5)
            print(f"[HotelDO] Applied star filter: {target_stars}+", flush=True)
            time.sleep(3)

    # Meal plan filter
    meal_map = {
        "todo incluido": "all inclusive",
        "all inclusive": "all inclusive",
        "desayuno": "desayuno",
        "breakfast": "desayuno",
        "sin alimentos": "solo habitacion",
        "solo hospedaje": "solo habitacion",
        "media pension": "media pension",
    }
    target_meal = ""
    for keyword, label in meal_map.items():
        if keyword in tipo:
            target_meal = label
            break

    if target_meal:
        page.evaluate(f"""() => {{
            const items = document.querySelectorAll('label, span, [class*=filter-item], [class*=checkbox]');
            for (const el of items) {{
                const text = (el.textContent || '').trim().toLowerCase();
                if (text.includes('{target_meal}')) {{
                    const chk = el.querySelector('input[type=checkbox]') || el;
                    chk.click();
                    return true;
                }}
            }}
            return false;
        }}""")
        print(f"[HotelDO] Applied meal filter: {target_meal}", flush=True)
        time.sleep(3)


def _extract_results(page, max_results=10):
    """Extract hotels from HotelDO results page."""
    # Wait for cards and scroll to load more
    time.sleep(3)
    for _ in range(5):
        page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
        time.sleep(1.5)

    results = page.evaluate("""() => {
        const results = [];
        const seen = new Set();
        const cards = document.querySelectorAll('.accommodation-cluster, .results-cluster-container');

        cards.forEach(card => {
            const nameEl = card.querySelector('h2.accommodation-name, [class*=accommodation-name]');
            const name = nameEl ? nameEl.textContent.trim() : '';
            if (!name || seen.has(name)) return;
            seen.add(name);

            // Stars
            const starEls = card.querySelectorAll('i.eva-3-icon-star-filled, [class*=icon-star-filled]');
            const stars = starEls.length;

            // Rating
            const ratingEl = card.querySelector('.rating-text, [class*=rating-text]');
            const rating = ratingEl ? ratingEl.textContent.trim() : '';

            // Meal plan
            const mealEl = card.querySelector('[class*=mealplan], [class*=meal]');
            let board = mealEl ? mealEl.textContent.trim() : '';
            if (board.toLowerCase().includes('all inclusive')) board = 'Todo Incluido';
            else if (board.toLowerCase().includes('desayuno') || board.toLowerCase().includes('breakfast')) board = 'Desayuno';
            else if (board.toLowerCase().includes('media pension') || board.toLowerCase().includes('half board')) board = 'Media Pension';

            // Price — final price
            let priceTotal = 0;
            let currency = 'MXN';
            const priceEl = card.querySelector('.price-info-wrapper, [class*=price-info]');
            if (priceEl) {
                const priceText = priceEl.textContent || '';
                const m = priceText.match(/(MXN|USD)[\\s$]*(\\d[\\d,.]+)/);
                if (m) {
                    currency = m[1];
                    priceTotal = parseFloat(m[2].replace(/,/g, '')) || 0;
                }
            }

            // Stay info (nights, persons)
            let nights = 0;
            const stayEl = card.querySelector('[class*=pricebox-value-container], [class*=stay-info]');
            if (stayEl) {
                const stayText = stayEl.textContent || '';
                const nm = stayText.match(/(\\d+)\\s*noche/);
                if (nm) nights = parseInt(nm[1]);
            }

            // Location
            const locEl = card.querySelector('[class*=location], [class*=address]');
            const zone = locEl ? locEl.textContent.trim() : '';

            // Commission
            const commEl = card.querySelector('[class*=agency-revenue], [class*=commission]');
            const commission = commEl ? commEl.textContent.trim() : '';

            results.push({
                hotel_name: name,
                stars: stars,
                rating: rating,
                board: board,
                price_total: priceTotal,
                price_currency: currency,
                nights: nights,
                zone: zone,
                commission: commission,
            });
        });
        return results;
    }""")
    return results[:max_results]


def _filter_results(results, quote_request):
    """Post-extraction filter for star/meal criteria."""
    categoria = (quote_request.get("categoria_hotel") or "").lower()
    tipo = (quote_request.get("tipo") or "").lower()

    target_stars = 0
    if "5" in categoria or "lujo" in categoria:
        target_stars = 5
    elif "4" in categoria:
        target_stars = 4
    elif "3" in categoria:
        target_stars = 3

    meal_filter = ""
    if "todo incluido" in tipo or "all inclusive" in tipo:
        meal_filter = "todo incluido"
    elif "desayuno" in tipo:
        meal_filter = "desayuno"

    if not target_stars and not meal_filter:
        return results

    filtered = []
    for r in results:
        if target_stars > 0 and r.get("stars", 0) > 0 and r["stars"] < target_stars:
            continue
        if meal_filter:
            board = (r.get("board") or "").lower()
            if meal_filter == "todo incluido" and board and "todo incluido" not in board:
                continue
            elif meal_filter == "desayuno" and board and "desayuno" not in board:
                continue
        filtered.append(r)

    if filtered:
        print(f"[HotelDO] Post-filter: {len(filtered)}/{len(results)} match", flush=True)
        return filtered
    print(f"[HotelDO] Post-filter: 0/{len(results)} match — returning all", flush=True)
    return results


def search_hoteldo_scraper(quote_request, max_results=10):
    """Main entry point — login, search, extract, return."""
    t0 = time.time()
    all_results = []
    errors = []

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
            viewport={"width": 1280, "height": 900},
            locale="es-MX",
        )
        page = context.new_page()

        try:
            if not _login(page, context):
                errors.append("Login failed — run scripts/hoteldo_manual_login.py")
                browser.close()
                return {"source": "hoteldo", "results": [], "errors": errors}

            used_flights = _search(page, quote_request)

            try:
                _apply_filters(page, quote_request)
            except Exception as e:
                print(f"[HotelDO] Filter error: {e}", flush=True)

            try:
                page.screenshot(path="static/debug_hoteldo_results.png", full_page=True)
            except Exception:
                pass

            raw = _extract_results(page, max_results=max(max_results * 3, 30))
            print(f"[HotelDO] Extracted {len(raw)} hotels", flush=True)

            raw = _filter_results(raw, quote_request)
            raw = raw[:max_results]

            try:
                d1 = datetime.strptime(quote_request.get("fecha_ida", ""), "%Y-%m-%d")
                d2 = datetime.strptime(quote_request.get("fecha_vuelta", ""), "%Y-%m-%d")
                nights = max((d2 - d1).days, 1)
            except Exception:
                nights = 0

            for i, h in enumerate(raw):
                n = h.get("nights") or nights
                price_total = h.get("price_total", 0)
                price_per_night = round(price_total / n, 2) if n > 0 and price_total > 0 else 0

                all_results.append({
                    "hotel_name": h.get("hotel_name", ""),
                    "supplier": "HotelDO",
                    "stars": h.get("stars", 0),
                    "zone": h.get("zone", ""),
                    "board": h.get("board", ""),
                    "nights": n,
                    "price_per_person": price_total,
                    "price_per_night": price_per_night,
                    "price_total": price_total,
                    "price_currency": h.get("price_currency", "MXN"),
                    "badge": h.get("commission", ""),
                    "highlights": h.get("rating", ""),
                    "rooms": [],
                    "recommended_room": {},
                    "flight_details": [],
                    "all_flight_options": [],
                    "cheapest_combo": {},
                    "flight_included": used_flights,
                    "option_id": f"hoteldo_{i}",
                })

        except Exception as e:
            print(f"[HotelDO] Error: {e}", flush=True)
            errors.append(str(e)[:200])
        finally:
            browser.close()

    return {
        "source": "hoteldo",
        "results": all_results,
        "errors": errors,
        "search_time_seconds": round(time.time() - t0, 1),
    }
