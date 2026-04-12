"""
Azabache hand-coded Playwright scraper.

Portal: https://portal.azabache.travel
Login: reCAPTCHA present — uses saved cookies from refresh_azabache_cookies.py
Credentials: AZABACHE_USER / AZABACHE_PASS env vars.
Cookies: azabache_cookies.json
"""

import json
import os
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

PROJECT_ROOT = Path(__file__).resolve().parent.parent
AZABACHE_URL = "https://portal.azabache.travel"
COOKIES_PATH = PROJECT_ROOT / "azabache_cookies.json"


def _login(page, context):
    """Log into Azabache via saved localStorage tokens (NOT cookies).

    Azabache uses JWT auth stored in localStorage, not cookies. We
    save the localStorage entries to azabache_cookies.json (misnomer,
    but keeps the pattern consistent) and inject them before navigating.
    """
    if not COOKIES_PATH.exists():
        b64 = os.getenv("AZABACHE_COOKIES_B64", "")
        if b64:
            import base64
            decoded = base64.b64decode(b64.strip(), validate=False)
            COOKIES_PATH.write_bytes(decoded)
            print("[Azabache] Decoded tokens from env var", flush=True)
        else:
            print("[Azabache] No tokens. Run: python scripts/refresh_azabache_cookies.py", flush=True)
            return False

    try:
        with open(COOKIES_PATH) as f:
            storage_data = json.load(f)
        print(f"[Azabache] Loaded {len(storage_data)} localStorage entries", flush=True)
    except Exception as e:
        print(f"[Azabache] Token load error: {e}", flush=True)
        return False

    # Navigate to login page first (needed to set localStorage on the right origin)
    page.goto(f"{AZABACHE_URL}/login", wait_until="networkidle", timeout=30000)
    time.sleep(1)

    # Inject localStorage entries
    for key, value in storage_data.items():
        # value might be a string or an object — stringify objects
        val_str = json.dumps(value) if isinstance(value, (dict, list)) else str(value)
        page.evaluate(f"() => localStorage.setItem('{key}', {json.dumps(val_str)})")

    print("[Azabache] Injected localStorage tokens", flush=True)

    # Now navigate to dashboard — the app should read the token and authenticate
    page.goto(f"{AZABACHE_URL}/home", wait_until="networkidle", timeout=30000)
    time.sleep(3)

    if "login" in page.url.lower():
        print(f"[Azabache] Tokens expired — redirected to login: {page.url}", flush=True)
        return False

    print(f"[Azabache] Logged in: {page.url}", flush=True)
    return True


def _search(page, quote_request):
    """Fill the search form and submit."""
    destino = quote_request.get("destino", "Cancun")
    fecha_ida = quote_request.get("fecha_ida", "")
    fecha_vuelta = quote_request.get("fecha_vuelta", "")
    adultos = quote_request.get("adultos", 2)
    ninos = quote_request.get("ninos", 0)

    # Dismiss any popups/modals
    page.evaluate("""() => {
        document.querySelectorAll('[class*=modal] .close, [class*=modal] button, [aria-label=Close]').forEach(el => {
            if (el.offsetParent !== null) el.click();
        });
    }""")
    time.sleep(1)

    # Probe for visible search inputs
    inputs = page.evaluate("""() => {
        const result = [];
        document.querySelectorAll('input, select').forEach(inp => {
            if (inp.offsetParent !== null) {
                result.push({ id: inp.id || '', name: inp.name || '', type: inp.type || '',
                    placeholder: inp.placeholder || '', class: (inp.className || '').substring(0, 60) });
            }
        });
        return result;
    }""")
    print(f"[Azabache] Found {len(inputs)} visible inputs", flush=True)

    # Fill destination — find by placeholder or name containing dest/hotel/city
    for inp in inputs:
        lower = (inp['placeholder'] + inp['name'] + inp['id']).lower()
        if any(k in lower for k in ['destino', 'destination', 'hotel', 'ciudad', 'city', 'donde']):
            sel = f"[id='{inp['id']}']" if inp['id'] else f"[name='{inp['name']}']" if inp['name'] else f"[placeholder='{inp['placeholder']}']"
            try:
                el = page.query_selector(sel)
                if el:
                    el.click()
                    time.sleep(0.3)
                    page.keyboard.type(destino, delay=50)
                    time.sleep(2)
                    page.keyboard.press("ArrowDown")
                    time.sleep(0.3)
                    page.keyboard.press("Enter")
                    time.sleep(1)
                    print(f"[Azabache] Filled destination: {destino}", flush=True)
                    break
            except Exception as e:
                print(f"[Azabache] Dest error: {e}", flush=True)

    # Fill dates
    def _fmt(d):
        parts = d.split("-")
        return f"{parts[2]}/{parts[1]}/{parts[0]}" if len(parts) == 3 else d

    for inp in inputs:
        lower = (inp['placeholder'] + inp['name'] + inp['id']).lower()
        try:
            if any(k in lower for k in ['checkin', 'check-in', 'entrada', 'inicio', 'from']):
                sel = f"[id='{inp['id']}']" if inp['id'] else f"[name='{inp['name']}']"
                el = page.query_selector(sel)
                if el:
                    el.click()
                    el.fill(_fmt(fecha_ida))
                    page.keyboard.press("Escape")
                    time.sleep(0.3)
                    print(f"[Azabache] Filled check-in", flush=True)
            elif any(k in lower for k in ['checkout', 'check-out', 'salida', 'fin', 'to']):
                sel = f"[id='{inp['id']}']" if inp['id'] else f"[name='{inp['name']}']"
                el = page.query_selector(sel)
                if el:
                    el.click()
                    el.fill(_fmt(fecha_vuelta))
                    page.keyboard.press("Escape")
                    time.sleep(0.3)
                    print(f"[Azabache] Filled check-out", flush=True)
        except Exception:
            pass

    # Click search
    page.evaluate("""() => {
        const btns = document.querySelectorAll('button, a, input[type=submit]');
        for (const b of btns) {
            const t = (b.textContent || '').trim().toLowerCase();
            if (b.offsetParent !== null && (t.includes('buscar') || t.includes('search'))) {
                b.click(); return true;
            }
        }
        return false;
    }""")
    print("[Azabache] Clicked search", flush=True)

    time.sleep(5)
    try:
        page.wait_for_load_state("networkidle", timeout=30000)
    except Exception:
        pass
    time.sleep(3)
    return True


def _extract_results(page, max_results=5):
    """Extract hotels from results page."""
    results = page.evaluate("""() => {
        const results = [];
        const seen = new Set();

        // Try data attributes first
        document.querySelectorAll('[data-hotelname], [data-hotel-name]').forEach(el => {
            const name = el.getAttribute('data-hotelname') || el.getAttribute('data-hotel-name') || '';
            if (!name || seen.has(name)) return;
            seen.add(name);
            const priceStr = el.getAttribute('data-hotel-totalprice') || el.getAttribute('data-price') || '';
            const pm = priceStr.match(/([\\d,]+)/);
            const price = pm ? parseInt(pm[1].replace(/,/g, ''), 10) : 0;
            results.push({ hotel_name: name, price_total: price, stars: parseInt(el.getAttribute('data-hotel-category')||'0',10), zone: '', board: '', price_currency: priceStr.includes('USD')?'USD':'MXN' });
        });

        // Fallback: parse card elements
        if (results.length === 0) {
            const cards = document.querySelectorAll('.card, .hotel-card, [class*=hotel], [class*=result-item], article');
            cards.forEach(card => {
                const nameEl = card.querySelector('h1, h2, h3, h4, h5, strong, [class*=name], [class*=title]');
                const name = nameEl ? nameEl.textContent.trim() : '';
                if (!name || name.length < 3 || seen.has(name)) return;
                seen.add(name);

                const text = card.innerText || '';
                let price = 0;
                const pm = text.match(/(\\d[\\d,]+)\\s*(?:MXN|USD|\\$)/);
                if (pm) price = parseInt(pm[1].replace(/,/g, ''), 10);
                if (!price) {
                    const pm2 = text.match(/\\$\\s*(\\d[\\d,]+)/);
                    if (pm2) price = parseInt(pm2[1].replace(/,/g, ''), 10);
                }

                let stars = 0;
                const starEls = card.querySelectorAll('.fa-star, [class*=star]:not([class*=all])');
                stars = starEls.length;

                let board = '';
                const lower = text.toLowerCase();
                if (lower.includes('todo incluido') || lower.includes('all inclusive')) board = 'Todo Incluido';
                else if (lower.includes('desayuno')) board = 'Desayuno';

                const currency = text.includes('USD') ? 'USD' : 'MXN';

                results.push({ hotel_name: name, price_total: price, stars: stars, zone: '', board: board, price_currency: currency });
            });
        }
        return results;
    }""")
    return results[:max_results]


def search_azabache(quote_request, max_results=5):
    t0 = time.time()
    all_results = []
    errors = []

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
            viewport={"width": 1280, "height": 900},
        )
        page = context.new_page()

        try:
            if not _login(page, context):
                errors.append("Login failed — run scripts/refresh_azabache_cookies.py")
                browser.close()
                return {"source": "azabache", "results": [], "errors": errors}

            _search(page, quote_request)

            try:
                page.screenshot(path="static/debug_azabache_results.png", full_page=True)
                print(f"[Azabache] Results URL: {page.url}", flush=True)
            except Exception:
                pass

            raw = _extract_results(page, max_results)
            print(f"[Azabache] Extracted {len(raw)} hotels", flush=True)

            for i, h in enumerate(raw):
                all_results.append({
                    "hotel_name": h.get("hotel_name", ""),
                    "supplier": "Azabache",
                    "stars": h.get("stars", 0),
                    "zone": h.get("zone", ""),
                    "board": h.get("board", ""),
                    "nights": 0,
                    "price_per_person": h.get("price_total", 0),
                    "price_per_night": 0,
                    "price_total": h.get("price_total", 0),
                    "price_currency": h.get("price_currency", "MXN"),
                    "badge": "",
                    "highlights": "",
                    "rooms": [],
                    "recommended_room": {},
                    "flight_details": [],
                    "all_flight_options": [],
                    "cheapest_combo": {},
                    "flight_included": "vuelo" in (quote_request.get("tipo", "") or "").lower(),
                    "option_id": f"azabache_{i}",
                })

        except Exception as e:
            print(f"[Azabache] Error: {e}", flush=True)
            errors.append(str(e)[:200])
        finally:
            browser.close()

    return {
        "source": "azabache",
        "results": all_results,
        "errors": errors,
        "search_time_seconds": round(time.time() - t0, 1),
    }
