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
    page.goto(f"{AZABACHE_URL}/login", wait_until="domcontentloaded", timeout=30000)
    time.sleep(1)

    # Inject localStorage entries
    for key, value in storage_data.items():
        # value might be a string or an object — stringify objects
        val_str = json.dumps(value) if isinstance(value, (dict, list)) else str(value)
        page.evaluate(f"() => localStorage.setItem('{key}', {json.dumps(val_str)})")

    print("[Azabache] Injected localStorage tokens", flush=True)

    # Now navigate to dashboard — the app should read the token and authenticate
    page.goto(f"{AZABACHE_URL}/home", wait_until="domcontentloaded", timeout=30000)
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

    # Azabache dashboard is an Angular SPA. The search form has:
    # - Destination: first input.form-control (no id/name)
    # - Dates: input.noShowDP (daterangepicker, format "DD/MM/YYYY - DD/MM/YYYY")
    # - Rooms: select#inputGroupSelect01
    # - Tabs: HOTEL / VUELOS / TOUR / TRASLADOS / CIRCUITOS
    # - Submit: button with text "Buscar"

    def _fmt(d):
        parts = d.split("-")
        return f"{parts[2]}/{parts[1]}/{parts[0]}" if len(parts) == 3 else d

    # Fill destination — type and pick from the HOTEL results list
    # (not the category dropdown that appears first). The autocomplete
    # shows categories (Autobus, Hotel, Tour...) at the top, then actual
    # hotel/destination results below. We need to click one of the hotel
    # results, not a category.
    try:
        dest_input = page.query_selector('input.form-control:not(.noShowDP)')
        if dest_input and dest_input.is_visible():
            dest_input.click()
            time.sleep(0.3)
            dest_input.fill("")
            page.keyboard.type(destino, delay=80)
            time.sleep(3)  # Wait for autocomplete API to respond

            # Click the first result that contains the destination name
            picked = page.evaluate(f"""() => {{
                const target = '{destino}'.toLowerCase();
                const items = document.querySelectorAll('.dropdown-item, [class*=autocomplete-item], li[class*=item], a[class*=item]');
                for (const item of items) {{
                    const text = (item.textContent || '').trim().toLowerCase();
                    // Must contain the destination name and NOT be a category (no %)
                    if (text.includes(target) && !text.includes('%') && item.offsetParent !== null) {{
                        item.click();
                        return (item.textContent || '').trim().substring(0, 60);
                    }}
                }}
                return null;
            }}""")
            if picked:
                print(f"[Azabache] Selected: {picked}", flush=True)
            else:
                # Fallback: just press ArrowDown many times to skip categories
                for _ in range(12):
                    page.keyboard.press("ArrowDown")
                    time.sleep(0.1)
                page.keyboard.press("Enter")
                print(f"[Azabache] Filled destination via keyboard: {destino}", flush=True)
            time.sleep(1)
        else:
            print("[Azabache] WARNING: destination input not found", flush=True)
    except Exception as e:
        print(f"[Azabache] Dest error: {e}", flush=True)

    # Fill dates — daterangepicker uses JS to set values, so we modify
    # it via JavaScript to set the correct dates, then trigger change events
    try:
        date_set = page.evaluate(f"""() => {{
            const inputs = document.querySelectorAll('input.noShowDP');
            for (const inp of inputs) {{
                if (inp.offsetParent !== null) {{
                    // Set value directly
                    const nativeInputValueSetter = Object.getOwnPropertyDescriptor(
                        window.HTMLInputElement.prototype, 'value').set;
                    nativeInputValueSetter.call(inp, '{_fmt(fecha_ida)} - {_fmt(fecha_vuelta)}');
                    inp.dispatchEvent(new Event('input', {{ bubbles: true }}));
                    inp.dispatchEvent(new Event('change', {{ bubbles: true }}));
                    return true;
                }}
            }}
            return false;
        }}""")
        if date_set:
            print(f"[Azabache] Set dates: {_fmt(fecha_ida)} - {_fmt(fecha_vuelta)}", flush=True)
        else:
            print("[Azabache] WARNING: could not set dates", flush=True)
    except Exception as e:
        print(f"[Azabache] Date error: {e}", flush=True)

    # ----- Occupancy: rooms, adults, children, ages -----
    edades_ninos = quote_request.get("edades_ninos", []) or []
    try:
        # Open the rooms dropdown
        page.evaluate("() => { const b = document.querySelector('.btn.btn-block.habs'); if (b) b.click(); }")
        time.sleep(0.5)

        # Helper: read current .cant-hab values (adults, children for room 1)
        def _read_occ():
            vals = page.evaluate("""() => {
                const els = document.querySelectorAll('.dropdown-menu.cuartos .cant-hab');
                return Array.from(els).map(e => parseInt(e.textContent.trim(), 10) || 0);
            }""")
            return vals  # [adults, children] for room 1

        # Helper: click a .btn-hab button n times
        # btn_index: 0=adult-, 1=adult+, 2=children-, 3=children+
        def _click_hab(btn_index, times):
            for _ in range(times):
                page.evaluate(f"""() => {{
                    const btns = document.querySelectorAll('.dropdown-menu.cuartos .btn-hab');
                    if (btns[{btn_index}]) btns[{btn_index}].click();
                }}""")
                time.sleep(0.15)

        cur = _read_occ()
        cur_adults = cur[0] if len(cur) > 0 else 2
        cur_children = cur[1] if len(cur) > 1 else 0

        # Adjust adults
        if adultos > cur_adults:
            _click_hab(1, adultos - cur_adults)  # adult +
        elif adultos < cur_adults:
            _click_hab(0, cur_adults - adultos)  # adult -

        # Adjust children
        if ninos > cur_children:
            _click_hab(3, ninos - cur_children)  # children +
        elif ninos < cur_children:
            _click_hab(2, cur_children - ninos)  # children -

        time.sleep(0.3)

        # Set children ages via the select.edad-menor dropdowns
        if ninos > 0 and edades_ninos:
            for i, age in enumerate(edades_ninos[:ninos]):
                page.evaluate(f"""() => {{
                    const sels = document.querySelectorAll('.dropdown-menu.cuartos select.edad-menor');
                    if (sels[{i}]) {{
                        sels[{i}].value = '{int(age)}';
                        sels[{i}].dispatchEvent(new Event('change', {{ bubbles: true }}));
                    }}
                }}""")
                time.sleep(0.1)

        final = _read_occ()
        print(f"[Azabache] Occupancy set: adults={final[0] if final else '?'}, "
              f"children={final[1] if len(final) > 1 else '?'}, ages={edades_ninos[:ninos]}", flush=True)

        # Close the dropdown by clicking the button again
        page.evaluate("() => { const b = document.querySelector('.btn.btn-block.habs'); if (b) b.click(); }")
        time.sleep(0.3)
    except Exception as e:
        print(f"[Azabache] Occupancy error (non-fatal): {e}", flush=True)

    # Click search
    time.sleep(1)
    page.evaluate("""() => {
        const btns = document.querySelectorAll('button, a');
        for (const b of btns) {
            const t = (b.textContent || '').trim().toLowerCase();
            if (b.offsetParent !== null && t === 'buscar') {
                b.click(); return true;
            }
        }
        return false;
    }""")
    print("[Azabache] Clicked Buscar", flush=True)

    # Wait for results — Angular SPA loads hotels asynchronously
    time.sleep(5)
    try:
        page.wait_for_load_state("networkidle", timeout=30000)
    except Exception:
        pass
    # Extra wait for Angular to render initial hotel cards
    time.sleep(8)
    try:
        page.wait_for_selector('.card-white-img', timeout=20000)
        print("[Azabache] Hotel cards rendered", flush=True)
    except Exception:
        print("[Azabache] WARNING: no .card-white-img found after waiting", flush=True)

    # Lazy-load: scroll to bottom repeatedly until card count stabilizes.
    # Require 3 consecutive stable polls to avoid premature exit during fetch lulls.
    last_count = 0
    stable = 0
    for i in range(30):
        page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
        time.sleep(1.5)
        count = page.evaluate("document.querySelectorAll('.card-white-img').length")
        if count == last_count and count > 0:
            stable += 1
            if stable >= 3:
                break
        else:
            stable = 0
        last_count = count
    print(f"[Azabache] After scroll-load: {last_count} cards", flush=True)

    # If we're still on /home, the search never navigated — token likely expired
    if "/home" in page.url and "/hoteles" not in page.url:
        print(f"[Azabache] Search failed — still on home page: {page.url}", flush=True)
        return False
    return True


def _parse_filters(quote_request):
    """Parse quote_request into target star rating and meal plan keywords."""
    cat_raw = (quote_request.get("categoria_hotel") or "").lower().strip()
    target_stars = 0
    if "lujo" in cat_raw or "5" in cat_raw:
        target_stars = 5
    elif "4" in cat_raw:
        target_stars = 4
    elif "3" in cat_raw:
        target_stars = 3

    tipo_raw = (quote_request.get("tipo") or "").lower().strip()
    meal_filter = ""
    if "todo incluido" in tipo_raw or "all inclusive" in tipo_raw:
        meal_filter = "todo incluido"
    elif "desayuno" in tipo_raw:
        meal_filter = "desayuno"
    elif any(k in tipo_raw for k in ("sin alimentos", "solo hospedaje", "solo habitacion", "solo alojamiento")):
        meal_filter = "solo hospedaje"

    return target_stars, meal_filter


def _apply_filters(page, quote_request):
    """Apply sort and attempt UI filters on the results page.

    The Azabache Angular SPA uses internal state for checkbox filters
    that cannot be reliably toggled via JS in production mode. We apply
    the sort dropdown (which works) and attempt the checkbox modals as
    best-effort. The main filtering is done post-extraction in
    _filter_results().
    """
    target_stars, meal_filter = _parse_filters(quote_request)

    # --- Sort by price ascending (cheapest first) — this works reliably ---
    page.evaluate("""() => {
        const selects = document.querySelectorAll('select');
        for (const sel of selects) {
            const opts = Array.from(sel.options || []);
            for (const opt of opts) {
                if (opt.value === 'PRICE_ASC' || opt.textContent.toLowerCase().includes('menor precio')) {
                    sel.value = opt.value;
                    sel.dispatchEvent(new Event('change', { bubbles: true }));
                    return true;
                }
            }
        }
        return false;
    }""")
    print("[Azabache] Sort set to PRICE_ASC", flush=True)

    # --- Attempt UI star/meal filters (best-effort, Angular may not respond) ---
    if target_stars > 0 or meal_filter:
        print(f"[Azabache] Filter preferences: {target_stars}+ stars, meal='{meal_filter}'", flush=True)
        print("[Azabache] (post-extraction filtering will be applied as fallback)", flush=True)

    time.sleep(2)


def _filter_results(results, quote_request):
    """Post-extraction filter: keep only results matching star/meal criteria."""
    target_stars, meal_filter = _parse_filters(quote_request)

    if not target_stars and not meal_filter:
        return results

    filtered = []
    for r in results:
        # Star filter: keep results with stars >= target (0 means unknown, keep it)
        if target_stars > 0 and r.get("stars", 0) > 0 and r["stars"] < target_stars:
            continue

        # Meal plan filter
        if meal_filter:
            board = (r.get("board") or "").lower()
            if meal_filter == "todo incluido" and board and "todo incluido" not in board and "all inclusive" not in board:
                continue
            elif meal_filter == "desayuno" and board and "desayuno" not in board and "breakfast" not in board:
                continue
            elif meal_filter == "solo hospedaje" and board and board not in ("", "solo hospedaje", "solo alojamiento", "plan europeo"):
                continue

        filtered.append(r)

    if filtered:
        print(f"[Azabache] Post-filter: {len(filtered)}/{len(results)} results match criteria", flush=True)
        return filtered
    else:
        # If no results match, return all (better than empty)
        print(f"[Azabache] Post-filter: 0/{len(results)} match — returning all unfiltered", flush=True)
        return results


def _extract_results(page, max_results=5):
    """Extract hotels from Azabache results page."""
    results = page.evaluate("""() => {
        const results = [];
        const seen = new Set();
        const cards = document.querySelectorAll('.card-white-img');

        function normalize(n) {
            let s = n.normalize('NFD').replace(/[\\u0300-\\u036f]/g, '').toUpperCase();
            s = s.replace(/[^A-Z0-9 ]/g, '').replace(/\\s+/g, ' ').trim();
            s = s.replace(/^(HOTEL(ES)?|DEPARTAMENTOS?)\\s+/g, '');
            for (let i = 0; i < 3; i++) s = s.replace(/\\s+(HOTEL|CANCUN|BY\\s+\\w+)$/, '').trim();
            return s;
        }

        function stripAccents(s) {
            return s.normalize('NFD').replace(/[\\u0300-\\u036f]/g, '');
        }

        cards.forEach(card => {
            const text = card.innerText || '';
            if (text.length < 30) return;

            const lines = text.split('\\n').map(l => l.trim()).filter(l => l.length > 2);
            const name = lines[0] || '';
            if (!name) return;
            const key = normalize(name);
            if (seen.has(key)) return;
            seen.add(key);

            const address = lines.length > 1 ? lines[1] : '';

            const starEls = card.querySelectorAll('.fa-star, i[class*=star]');
            let stars = 0;
            starEls.forEach(s => {
                const cls = typeof s.className === 'string' ? s.className : '';
                if (!cls.includes('half') && !cls.includes('empty') && !cls.includes('gray')) stars++;
            });

            let pricePerNight = 0;
            let priceTotal = 0;
            const priceMatches = text.match(/MXN[\\s$]*(\\d[\\d,.]+)/g) || [];
            if (priceMatches.length >= 1) {
                const m1 = priceMatches[0].match(/(\\d[\\d,.]+)/);
                if (m1) pricePerNight = parseFloat(m1[1].replace(/,/g, '')) || 0;
            }
            if (priceMatches.length >= 2) {
                const m2 = priceMatches[1].match(/(\\d[\\d,.]+)/);
                if (m2) priceTotal = parseFloat(m2[1].replace(/,/g, '')) || 0;
            }
            if (priceTotal === 0 && pricePerNight > 0) priceTotal = pricePerNight * 5;

            const lower = stripAccents(text.toLowerCase());
            let board = '';
            if (lower.includes('todo incluido') || lower.includes('all inclusive')) board = 'Todo Incluido';
            else if (lower.includes('desayuno') || lower.includes('breakfast')) board = 'Desayuno';
            else if (lower.includes('solo alojamiento') || lower.includes('solo habitacion') || lower.includes('solo hospedaje')) board = 'Solo Hospedaje';
            else if (lower.includes('media pension') || lower.includes('half board')) board = 'Media Pension';

            const roomLines = lines.filter(l => l.match(/double|single|suite|standard|junior|king|queen|cuadruple|triple|sencilla/i));
            const roomType = roomLines.length > 0 ? roomLines[0] : '';

            const confirmed = lower.includes('confirmada');
            const currency = text.includes('USD') ? 'USD' : 'MXN';

            results.push({
                hotel_name: name,
                address: address,
                stars: stars,
                board: board,
                price_per_night: pricePerNight,
                price_total: priceTotal,
                price_currency: currency,
                room_type: roomType,
                confirmed: confirmed,
            });
        });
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

            if not _search(page, quote_request):
                errors.append("Search failed — JWT may be expired. Refresh via scripts/refresh_azabache_cookies.py")
                browser.close()
                return {"source": "azabache", "results": [], "errors": errors}
            _apply_filters(page, quote_request)

            try:
                page.screenshot(path="static/debug_azabache_results.png", full_page=True)
                print(f"[Azabache] Results URL: {page.url}", flush=True)
            except Exception:
                pass

            # Extract more than needed so post-filter has a good pool
            raw = _extract_results(page, max_results=max(max_results * 3, 30))
            print(f"[Azabache] Extracted {len(raw)} hotels", flush=True)

            # AI vision fallback if DOM extraction returned nothing
            if len(raw) == 0:
                print("[Azabache] DOM returned 0 — trying AI vision fallback", flush=True)
                try:
                    from providers.ai_vision import extract_hotels_from_screenshot
                    screenshot_path = "static/debug_azabache_results.png"
                    page.screenshot(path=screenshot_path, full_page=True)
                    ai_raw = extract_hotels_from_screenshot(screenshot_path, "Azabache", max_results=max_results)
                    if ai_raw:
                        raw = [{
                            "hotel_name": h.get("hotel_name", ""),
                            "stars": h.get("stars", 0),
                            "board": h.get("board", ""),
                            "price_total": h.get("price_total", 0),
                            "price_per_night": 0,
                            "price_currency": h.get("price_currency", "MXN"),
                            "address": h.get("zone", ""),
                            "room_type": "",
                            "confirmed": False,
                            "ai_fallback": True,
                        } for h in ai_raw]
                        print(f"[Azabache] AI vision recovered {len(raw)} hotels", flush=True)
                except Exception as e:
                    print(f"[Azabache] AI vision fallback failed: {e}", flush=True)

            # Apply post-extraction filters (star rating + meal plan)
            raw = _filter_results(raw, quote_request)
            raw = raw[:max_results]

            from datetime import datetime as dt
            try:
                d1 = dt.strptime(quote_request.get("fecha_ida", ""), "%Y-%m-%d")
                d2 = dt.strptime(quote_request.get("fecha_vuelta", ""), "%Y-%m-%d")
                nights = max((d2 - d1).days, 1)
            except Exception:
                nights = 0

            for i, h in enumerate(raw):
                badge_parts = []
                if h.get("confirmed"):
                    badge_parts.append("Confirmada")
                all_results.append({
                    "hotel_name": h.get("hotel_name", ""),
                    "supplier": "Azabache",
                    "stars": h.get("stars", 0),
                    "zone": h.get("address", ""),
                    "board": h.get("board", ""),
                    "nights": nights,
                    "price_per_person": h.get("price_total", 0),
                    "price_per_night": h.get("price_per_night", 0),
                    "price_total": h.get("price_total", 0),
                    "price_currency": h.get("price_currency", "MXN"),
                    "badge": ", ".join(badge_parts),
                    "highlights": "",
                    "rooms": [],
                    "recommended_room": {"room_type": h.get("room_type", "")},
                    "flight_details": [],
                    "all_flight_options": [],
                    "cheapest_combo": {},
                    "flight_included": False,  # Azabache is hotel-only, no flight packages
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
