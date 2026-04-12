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

    # After tab click, the form inputs change. Probe for visible inputs.
    visible_inputs = page.evaluate("""() => {
        const inputs = [];
        document.querySelectorAll('input').forEach(inp => {
            if (inp.offsetParent !== null && (inp.type === 'text' || inp.type === 'search' || inp.placeholder)) {
                inputs.push({ id: inp.id, placeholder: inp.placeholder, name: inp.name });
            }
        });
        return inputs;
    }""")
    print(f"[Xiinbal] Visible inputs after tab: {len(visible_inputs)}", flush=True)
    for vi in visible_inputs[:5]:
        print(f"[Xiinbal]   input: id={vi['id'][:60]} placeholder={vi['placeholder'][:30]}", flush=True)

    # Fill destination — find the destination autocomplete input
    dest_filled = False
    for vi in visible_inputs:
        if 'destination' in vi['id'].lower() or 'destino' in vi['id'].lower() or 'gustaría' in vi['placeholder'].lower() or 'donde' in vi['placeholder'].lower():
            try:
                inp = page.query_selector(f'[id="{vi["id"]}"]')
                if inp:
                    inp.fill("")
                    inp.type(destino, delay=60)
                    time.sleep(2)
                    page.keyboard.press("ArrowDown")
                    time.sleep(0.3)
                    page.keyboard.press("Enter")
                    time.sleep(1)
                    dest_filled = True
                    print(f"[Xiinbal] Filled destination: {destino}", flush=True)
                    break
            except Exception as e:
                print(f"[Xiinbal] Dest fill error: {e}", flush=True)

    if not dest_filled:
        print("[Xiinbal] WARNING: could not fill destination", flush=True)

    # Fill dates — find check-in and check-out inputs
    def _fmt_date(d):
        if not d:
            return ""
        parts = d.split("-")
        if len(parts) == 3:
            return f"{parts[2]}/{parts[1]}/{parts[0]}"
        return d

    for vi in visible_inputs:
        vid_lower = vi['id'].lower()
        try:
            if 'departure' in vid_lower or 'checkin' in vid_lower or 'datein' in vid_lower:
                inp = page.query_selector(f'[id="{vi["id"]}"]')
                if inp:
                    inp.click()
                    time.sleep(0.5)
                    inp.fill(_fmt_date(fecha_ida))
                    page.keyboard.press("Escape")
                    time.sleep(0.3)
                    print(f"[Xiinbal] Filled check-in: {fecha_ida}", flush=True)
            elif 'arrival' in vid_lower or 'checkout' in vid_lower or 'dateout' in vid_lower:
                inp = page.query_selector(f'[id="{vi["id"]}"]')
                if inp:
                    inp.click()
                    time.sleep(0.5)
                    inp.fill(_fmt_date(fecha_vuelta))
                    page.keyboard.press("Escape")
                    time.sleep(0.3)
                    print(f"[Xiinbal] Filled check-out: {fecha_vuelta}", flush=True)
        except Exception as e:
            print(f"[Xiinbal] Date fill error: {e}", flush=True)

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
    """Extract hotel results from the results page DOM."""
    results = page.evaluate(f"""() => {{
        const results = [];
        // Try common hotel card selectors
        const cardSelectors = [
            '.hotel-card', '.hotel-item', '.hotel-result',
            '[class*="hotel-card"]', '[class*="hotelCard"]',
            '.result-item', '.search-result', '.accommodation-item',
            '.card', 'article'
        ];
        let cards = [];
        for (const sel of cardSelectors) {{
            cards = document.querySelectorAll(sel);
            if (cards.length > 0) break;
        }}

        for (let i = 0; i < Math.min(cards.length, {max_results}); i++) {{
            const card = cards[i];
            const text = card.innerText || '';

            // Hotel name — usually the first heading or strong text
            const nameEl = card.querySelector('h1, h2, h3, h4, .hotel-name, [class*="hotel-name"], [class*="hotelName"], strong');
            const name = nameEl ? nameEl.textContent.trim() : '';
            if (!name || name.length < 3) continue;

            // Stars
            let stars = 0;
            const starEls = card.querySelectorAll('.star, .fa-star, [class*="star"]:not([class*="all"])');
            stars = starEls.length || 0;
            if (stars === 0) {{
                const starMatch = text.match(/(\\d)\\s*(?:estrellas|stars)/i);
                if (starMatch) stars = parseInt(starMatch[1]);
            }}

            // Price
            let price = 0;
            const priceEl = card.querySelector('.price, [class*="price"], [class*="rate"], [class*="total"]');
            if (priceEl) {{
                const priceMatch = priceEl.textContent.match(/[\\d,]+\\.?\\d*/);
                if (priceMatch) price = parseFloat(priceMatch[0].replace(/,/g, '')) || 0;
            }}
            if (price === 0) {{
                const priceMatch = text.match(/\\$\\s*([\\d,]+)/);
                if (priceMatch) price = parseFloat(priceMatch[1].replace(/,/g, '')) || 0;
            }}

            // Board / meal plan
            let board = '';
            const lowText = text.toLowerCase();
            if (lowText.includes('todo incluido') || lowText.includes('all inclusive')) board = 'Todo Incluido';
            else if (lowText.includes('desayuno') || lowText.includes('breakfast')) board = 'Desayuno';
            else if (lowText.includes('european') || lowText.includes('solo hospedaje')) board = 'Solo Hospedaje';

            // Zone
            const zoneEl = card.querySelector('.location, .zone, [class*="location"], [class*="zone"], [class*="address"]');
            const zone = zoneEl ? zoneEl.textContent.trim() : '';

            // Currency
            const currency = text.includes('USD') ? 'USD' : 'MXN';

            results.push({{
                hotel_name: name,
                stars: stars,
                zone: zone,
                board: board,
                price_total: price,
                price_currency: currency,
            }});
        }}
        return results;
    }}""")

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
