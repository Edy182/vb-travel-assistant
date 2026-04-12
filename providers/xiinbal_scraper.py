"""
Xiinbal hand-coded Playwright scraper.

Based on observing the Browser-use agent navigate xiinbal.paquetedinamico.com.
Zero LLM cost per search — pure DOM extraction like TravelInn.

Portal: https://xiinbal.paquetedinamico.com
Tech: PrimeFaces JSF
Login form IDs:
  - Email: #login-form\\:login-content\\:login\\:Email
  - Password: #login-form\\:login-content\\:login\\:j_password
  - Submit: #login-form\\:login-content\\:login\\:signin

Credentials: XIINBAL_USER / XIINBAL_PASS env vars.
Cookies: xiinbal_cookies.json (saved after manual login).
"""

import json
import os
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

PROJECT_ROOT = Path(__file__).resolve().parent.parent
XIINBAL_URL = "https://xiinbal.paquetedinamico.com"
COOKIES_PATH = PROJECT_ROOT / "xiinbal_cookies.json"


def _login(page, context):
    """Log into Xiinbal. Try saved cookies first, fall back to credentials."""
    # Try cookies first
    if COOKIES_PATH.exists():
        try:
            with open(COOKIES_PATH) as f:
                cookies = json.load(f)
            context.add_cookies(cookies)
            page.goto(f"{XIINBAL_URL}/home", wait_until="networkidle", timeout=30000)
            time.sleep(2)
            if "login" not in page.url.lower() and "signin" not in page.url.lower():
                print("[Xiinbal] Logged in via saved cookies", flush=True)
                return True
            print("[Xiinbal] Cookies expired, falling back to credentials", flush=True)
        except Exception as e:
            print(f"[Xiinbal] Cookie load error: {e}", flush=True)

    # Credential login
    user = os.getenv("XIINBAL_USER", "")
    password = os.getenv("XIINBAL_PASS", "")
    if not user or not password:
        print("[Xiinbal] ERROR: XIINBAL_USER/XIINBAL_PASS not set", flush=True)
        return False

    page.goto(XIINBAL_URL, wait_until="networkidle", timeout=30000)
    time.sleep(2)

    # Dismiss cookie popup if present
    try:
        cookie_btn = page.query_selector('button:has-text("Aceptar"), button:has-text("Accept")')
        if cookie_btn and cookie_btn.is_visible():
            cookie_btn.click()
            time.sleep(0.5)
    except Exception:
        pass

    # Dismiss cookie popup first
    try:
        accept_btn = page.query_selector('button.dev-accept-all, button:has-text("Aceptar todo")')
        if accept_btn:
            accept_btn.click()
            time.sleep(0.5)
            print("[Xiinbal] Dismissed cookie popup", flush=True)
    except Exception:
        pass

    # Fill login form — JSF uses colon-separated IDs
    try:
        email_input = page.query_selector('[id="login-form:login-content:login:Email"]')
        pass_input = page.query_selector('[id="login-form:login-content:login:j_password"]')
        submit_btn = page.query_selector('[id="login-form:login-content:login:signin"]')

        if not email_input or not pass_input or not submit_btn:
            print("[Xiinbal] Login form elements not found", flush=True)
            return False

        email_input.fill(user)
        time.sleep(0.3)
        pass_input.fill(password)
        time.sleep(0.3)

        # PrimeFaces AJAX submit — click and wait for navigation
        submit_btn.click()
        print("[Xiinbal] Clicked login button, waiting...", flush=True)

        # Wait for URL to change (JSF may do a full page redirect or AJAX)
        try:
            page.wait_for_url("**/home**", timeout=15000)
        except Exception:
            # Maybe it redirected somewhere else — just wait
            time.sleep(5)
            page.wait_for_load_state("networkidle", timeout=10000)

    except Exception as e:
        print(f"[Xiinbal] Login form error: {e}", flush=True)
        return False

    current_url = page.url.lower()
    if "login" in current_url or "signin" in current_url:
        # Check if there's an error message
        error_msg = page.evaluate("() => { const el = document.querySelector('.ui-messages-error, .c-alert--error, [class*=error]'); return el ? el.textContent.trim() : ''; }")
        print(f"[Xiinbal] Login failed — still on login page: {page.url}. Error: {error_msg}", flush=True)
        return False

    # Save cookies for next time
    try:
        cookies = context.cookies()
        with open(COOKIES_PATH, "w") as f:
            json.dump(cookies, f, indent=2)
        print(f"[Xiinbal] Saved {len(cookies)} cookies", flush=True)
    except Exception:
        pass

    print(f"[Xiinbal] Logged in successfully: {page.url}", flush=True)

    # Dismiss any post-login popups/modals/cookie banners
    time.sleep(2)
    for sel in [
        'button.dev-accept-all', 'button:has-text("Aceptar todo")',
        'button:has-text("Aceptar")', 'button:has-text("Accept")',
        '.c-modal__close-btn', 'button:has-text("Cerrar")',
        '[aria-label="Close"]', '.close',
    ]:
        try:
            btn = page.query_selector(sel)
            if btn and btn.is_visible():
                btn.click()
                time.sleep(0.5)
                print(f"[Xiinbal] Dismissed post-login popup: {sel}", flush=True)
        except Exception:
            pass
    page.evaluate("""() => {
        document.querySelectorAll('.modal-backdrop, .c-modal--visible, [class*=overlay]').forEach(el => el.remove());
        document.body.style.overflow = 'auto';
    }""")

    return True


def _search(page, quote_request):
    """Navigate to search form, fill it, submit, and wait for results."""
    # Dismiss any cookie/modal popups blocking the search form
    for sel in [
        'button.dev-accept-all', 'button:has-text("Aceptar todo")',
        'button:has-text("Aceptar")', '.c-modal__close-btn',
        'button:has-text("Cerrar")', '[aria-label="Close"]',
    ]:
        try:
            btn = page.query_selector(sel)
            if btn and btn.is_visible():
                btn.click()
                time.sleep(0.5)
                print(f"[Xiinbal] Dismissed popup in search: {sel}", flush=True)
        except Exception:
            pass
    page.evaluate("""() => {
        document.querySelectorAll('.c-modal--visible, [class*=cookie], [class*=overlay][class*=visible]').forEach(el => el.remove());
        document.body.style.overflow = 'auto';
    }""")
    time.sleep(1)

    destino = quote_request.get("destino", "Cancun")
    fecha_ida = quote_request.get("fecha_ida", "")
    fecha_vuelta = quote_request.get("fecha_vuelta", "")
    adultos = quote_request.get("adultos", 2)
    ninos = quote_request.get("ninos", 0)
    tipo = quote_request.get("tipo", "")

    needs_flights = any(w in tipo.lower() for w in ["vuelo", "flight", "paquete", "transporte"])

    # Click the right tab (exact JSF IDs from DOM probe)
    if needs_flights:
        tab_id = 'j_id_6v:init-compositor-all:homeTab:2:flightHotel'  # + Transporte + Alojamiento
    else:
        tab_id = 'j_id_6v:init-compositor-all:homeTab:0:onlyHotel'  # HOTEL

    try:
        tab = page.query_selector(f'[id="{tab_id}"]')
        if tab and tab.is_visible():
            tab.click()
            time.sleep(2)
            page.wait_for_load_state("networkidle", timeout=10000)
            print(f"[Xiinbal] Selected tab: {tab_id}", flush=True)
        else:
            # Fallback to text match
            for text in ["Transporte + Alojamiento", "HOTEL"]:
                t = page.query_selector(f'a:has-text("{text}")')
                if t and t.is_visible():
                    t.click()
                    time.sleep(2)
                    print(f"[Xiinbal] Selected tab by text: {text}", flush=True)
                    break
    except Exception as e:
        print(f"[Xiinbal] Tab selection error: {e}", flush=True)

    time.sleep(1)

    def _fmt_date(d):
        if not d:
            return ""
        parts = d.split("-")
        if len(parts) == 3:
            return f"{parts[2]}/{parts[1]}/{parts[0]}"
        return d

    def _fill_autocomplete(page, input_id, value):
        try:
            inp = page.query_selector(f'[id="{input_id}"]')
            if inp and inp.is_visible():
                inp.fill("")
                inp.type(value, delay=60)
                time.sleep(2)
                page.keyboard.press("ArrowDown")
                time.sleep(0.3)
                page.keyboard.press("Enter")
                time.sleep(1)
                return True
        except Exception as e:
            print(f"[Xiinbal] Fill error for {input_id}: {e}", flush=True)
        return False

    def _fill_date(page, input_id, date_str):
        try:
            inp = page.query_selector(f'[id="{input_id}"]')
            if inp and inp.is_visible():
                inp.click()
                time.sleep(0.5)
                inp.fill(_fmt_date(date_str))
                page.keyboard.press("Escape")
                time.sleep(0.3)
                return True
        except Exception as e:
            print(f"[Xiinbal] Date fill error for {input_id}: {e}", flush=True)
        return False

    ciudad_salida = quote_request.get("ciudad_salida", "Ciudad de Mexico")
    prefix = "j_id_6v:init-compositor-all:"

    if needs_flights:
        # Transporte+Alojamiento form
        if _fill_autocomplete(page, f"{prefix}startlocation_input", ciudad_salida):
            print(f"[Xiinbal] Filled origin: {ciudad_salida}", flush=True)
        if _fill_autocomplete(page, f"{prefix}endlocation_input", destino):
            print(f"[Xiinbal] Filled destination: {destino}", flush=True)
        _fill_date(page, f"{prefix}flightPlusHotelDeparture:input", fecha_ida)
        print(f"[Xiinbal] Filled check-in: {fecha_ida}", flush=True)
        _fill_date(page, f"{prefix}flightPlusHotelArrival:input", fecha_vuelta)
        print(f"[Xiinbal] Filled check-out: {fecha_vuelta}", flush=True)
    else:
        # Hotel-only form
        if _fill_autocomplete(page, f"{prefix}destinationOnlyAccommodation_input", destino):
            print(f"[Xiinbal] Filled destination: {destino}", flush=True)
        _fill_date(page, f"{prefix}departureOnlyAccommodation:input", fecha_ida)
        print(f"[Xiinbal] Filled check-in: {fecha_ida}", flush=True)
        _fill_date(page, f"{prefix}arrivalOnlyAccommodation:input", fecha_vuelta)
        print(f"[Xiinbal] Filled check-out: {fecha_vuelta}", flush=True)

    # Click search button
    search_clicked = False
    for sel in [
        'button:has-text("Buscar")', 'a:has-text("Buscar")',
        'button[type="submit"]', '.sb-search-btn',
        '[class*="search-btn"]', '[class*="btn-search"]',
    ]:
        try:
            btn = page.query_selector(sel)
            if btn and btn.is_visible():
                btn.click()
                search_clicked = True
                print(f"[Xiinbal] Clicked search: {sel}", flush=True)
                break
        except Exception:
            pass

    if not search_clicked:
        # Last resort: find any visible button with "Buscar" in its text via JS
        page.evaluate("""() => {
            const btns = document.querySelectorAll('button, a, input[type=submit]');
            for (const b of btns) {
                if (b.offsetParent !== null && (b.textContent || '').includes('Buscar')) {
                    b.click();
                    return true;
                }
            }
            return false;
        }""")
        print("[Xiinbal] Clicked search via JS fallback", flush=True)

    # Wait for results page to load
    print("[Xiinbal] Waiting for results...", flush=True)
    time.sleep(5)
    try:
        page.wait_for_load_state("networkidle", timeout=30000)
    except Exception:
        pass
    time.sleep(3)

    return True


def _extract_results(page, max_results=5):
    """Extract hotel results from the results page DOM.

    Two layouts depending on search type:
    1. Hotel-only: .c-card--accommodation with data-* attributes
    2. Transporte+Alojamiento: multi-step wizard with hotel cards
       showing name, stars, price delta, board, and a "Seleccionar" button.
       "Ver más alojamientos" loads more hotels.
    """
    # First click "Ver más alojamientos" a few times to load more hotels
    for _ in range(3):
        try:
            more_btn = page.query_selector('a:has-text("Ver más alojamientos"), a:has-text("Ver mas alojamientos")')
            if more_btn and more_btn.is_visible():
                more_btn.click()
                time.sleep(3)
                try:
                    page.wait_for_load_state("networkidle", timeout=8000)
                except Exception:
                    pass
                print("[Xiinbal] Clicked 'Ver más alojamientos'", flush=True)
            else:
                break
        except Exception:
            break

    results = page.evaluate("""() => {
        const results = [];
        const seen = new Set();

        // Method 1: data-hotelname attributes (works for both layouts)
        document.querySelectorAll('[data-hotelname]').forEach(card => {
            const name = card.getAttribute('data-hotelname') || '';
            if (!name || seen.has(name)) return;
            seen.add(name);

            const priceStr = card.getAttribute('data-hotel-totalprice') || '';
            const priceMatch = priceStr.match(/([\\d,]+)/);
            const price = priceMatch ? parseInt(priceMatch[1].replace(/,/g, ''), 10) : 0;
            const currency = priceStr.includes('USD') ? 'USD' : 'MXN';
            const stars = parseInt(card.getAttribute('data-hotel-category') || '0', 10);
            const destination = card.getAttribute('data-destinationname') || '';

            const text = (card.innerText || '').toLowerCase();
            let board = '';
            if (text.includes('todo incluido') || text.includes('all inclusive')) board = 'Todo Incluido';
            else if (text.includes('desayuno') || text.includes('breakfast')) board = 'Desayuno';
            else if (text.includes('solo habitacion') || text.includes('solo hospedaje')) board = 'Solo Hospedaje';

            // Room type
            const roomEl = card.querySelector('[class*=room-type], [class*=roomType]');
            const roomType = roomEl ? roomEl.textContent.trim() : '';

            results.push({
                hotel_name: name,
                stars: stars,
                zone: destination,
                board: board,
                price_total: price,
                price_currency: currency,
                room_type: roomType,
            });
        });

        // Method 2: if no data-hotelname found, try card text parsing
        // (fallback for layouts without data attributes)
        if (results.length === 0) {
            const cards = document.querySelectorAll('.c-card, [class*=hotel-card], [class*=accommodation-card]');
            cards.forEach(card => {
                const nameEl = card.querySelector('h1, h2, h3, h4, strong, [class*=name], [class*=title]');
                const name = nameEl ? nameEl.textContent.trim() : '';
                if (!name || name.length < 3 || seen.has(name)) return;
                seen.add(name);

                const text = card.innerText || '';
                const pm = text.match(/(\\d[\\d,]+)\\s*MXN/);
                const price = pm ? parseInt(pm[1].replace(/,/g, ''), 10) : 0;

                results.push({
                    hotel_name: name, stars: 0, zone: '', board: '',
                    price_total: price, price_currency: 'MXN', room_type: '',
                });
            });
        }

        return results;
    }""")

    return results


def search_xiinbal(quote_request, max_results=5):
    """Main entry point — login, search, extract, return."""
    t0 = time.time()
    all_results = []
    errors = []

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=False)
        context = browser.new_context(
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
            viewport={"width": 1280, "height": 900},
            locale="es-MX",
        )
        page = context.new_page()

        try:
            if not _login(page, context):
                errors.append("Login failed")
                browser.close()
                return {"source": "xiinbal", "results": [], "errors": errors}

            _search(page, quote_request)

            # Diagnostic: screenshot + DOM probe to understand the results page
            try:
                page.screenshot(path="static/debug_xiinbal_results.png", full_page=True)
                print(f"[Xiinbal] Results page URL: {page.url}", flush=True)
                probe = page.evaluate("""() => {
                    const body = document.body.innerText.substring(0, 500);
                    const cards = [];
                    for (const sel of ['.hotel-card', '.hotel-item', '.result-item', '.card', 'article', '[class*=hotel]', '[class*=accommodation]', '[class*=result]']) {
                        const els = document.querySelectorAll(sel);
                        if (els.length > 0) cards.push(sel + ': ' + els.length);
                    }
                    return { bodySnippet: body, cardSelectors: cards, title: document.title };
                }""")
                print(f"[Xiinbal] Page title: {probe.get('title', '')}", flush=True)
                print(f"[Xiinbal] Card selectors found: {probe.get('cardSelectors', [])}", flush=True)
                print(f"[Xiinbal] Body snippet: {probe.get('bodySnippet', '')[:200]}", flush=True)
            except Exception as e:
                print(f"[Xiinbal] Probe error: {e}", flush=True)

            raw = _extract_results(page, max_results)
            print(f"[Xiinbal] Extracted {len(raw)} hotels from DOM", flush=True)

            for i, h in enumerate(raw):
                all_results.append({
                    "hotel_name": h.get("hotel_name", ""),
                    "supplier": "Xiinbal",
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
                    "option_id": f"xiinbal_{i}",
                })

        except Exception as e:
            print(f"[Xiinbal] Error: {e}", flush=True)
            errors.append(str(e)[:200])
            try:
                page.screenshot(path="static/debug_xiinbal_error.png")
            except Exception:
                pass
        finally:
            browser.close()

    return {
        "source": "xiinbal",
        "results": all_results,
        "errors": errors,
        "search_time_seconds": round(time.time() - t0, 1),
    }
