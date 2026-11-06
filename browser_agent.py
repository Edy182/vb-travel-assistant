"""
Browser automation agent for Travel Inn (PriceAgencies).
Logs in, searches hotels, and scrapes results.
"""
import os
from dotenv import load_dotenv
load_dotenv(override=True)
import time
import builtins
_original_print = builtins.print
def print(*args, **kwargs):
    kwargs.setdefault("flush", True)
    _original_print(*args, **kwargs)
from datetime import datetime
from playwright.sync_api import sync_playwright


# Hooks for a caller that cannot type in the browser (the staff bot's worker, `staff_bot_v2/portal_platforms.py`). All None = the scraper behaves exactly as before.
COOKIES_LOADER = None              # () -> a list of cookies (a saved signed-in session) or None; read before the env var and the file
COOKIES_SAVER = None               # (cookies) -> None; called after a login, with the cookies of the signed-in browser
VERIFICATION_CODE_PROVIDER = None  # () -> the code the portal e-mailed (asked from the person), or None; used instead of waiting for someone to type it in the browser

TRAVELINN_URL = "https://res.priceagencies.com.mx/inicio"
TRAVELINN_USER = os.getenv("TRAVELINN_USER", "")
TRAVELINN_PASS = os.getenv("TRAVELINN_PASS", "")


def _resolve_iata_code(city_text):
    """Resolve any city/airport name or alias to its IATA code using a lookup table + AI fallback."""
    text = city_text.strip().lower().split(",")[0].strip()
    # Common Mexican airports and aliases
    iata_map = {
        "cdmx": "MEX", "ciudad de mexico": "MEX", "ciudad de méxico": "MEX",
        "mexico city": "MEX", "benito juarez": "MEX", "benito juárez": "MEX",
        "aifa": "NLU", "felipe angeles": "NLU", "felipe ángeles": "NLU",
        "santa lucia": "NLU", "santa lucía": "NLU",
        "guadalajara": "GDL", "gdl": "GDL",
        "monterrey": "MTY", "mty": "MTY",
        "tijuana": "TIJ", "tij": "TIJ",
        "cancun": "CUN", "cancún": "CUN",
        "merida": "MID", "mérida": "MID", "mid": "MID",
        "los cabos": "SJD", "cabo san lucas": "SJD", "sjd": "SJD",
        "puerto vallarta": "PVR", "pvr": "PVR",
        "oaxaca": "OAX", "oax": "OAX",
        "leon": "BJX", "león": "BJX", "bajio": "BJX", "bajío": "BJX",
        "queretaro": "QRO", "querétaro": "QRO", "qro": "QRO",
        "puebla": "PBC", "pbc": "PBC",
        "villahermosa": "VSA", "vsa": "VSA",
        "tuxtla": "TGZ", "tuxtla gutierrez": "TGZ", "tgz": "TGZ",
        "chihuahua": "CUU", "cuu": "CUU",
        "mazatlan": "MZT", "mazatlán": "MZT", "mzt": "MZT",
        "acapulco": "ACA", "aca": "ACA",
        "veracruz": "VER", "ver": "VER",
        "huatulco": "HUX", "hux": "HUX",
        "ixtapa": "ZIH", "zihuatanejo": "ZIH", "zih": "ZIH",
        "cozumel": "CZM", "czm": "CZM",
        "toluca": "TLC", "tlc": "TLC",
        "aguascalientes": "AGU", "agu": "AGU",
        "tampico": "TAM", "tam": "TAM",
        "punta cana": "PUJ", "puj": "PUJ",
        "bogota": "BOG", "bogotá": "BOG", "bog": "BOG",
        "miami": "MIA", "mia": "MIA",
        "new york": "JFK", "nueva york": "JFK", "jfk": "JFK",
        "los angeles": "LAX", "lax": "LAX",
        "houston": "IAH", "iah": "IAH",
        "dallas": "DFW", "dfw": "DFW",
        "la habana": "HAV", "havana": "HAV", "hav": "HAV",
    }
    # Check direct match
    for key, code in iata_map.items():
        if key in text:
            print(f"[TravelInn] IATA resolved: '{city_text}' -> {code}")
            return code
    # If it's already a 3-letter code, use it
    import re
    code_match = re.match(r'^[A-Z]{3}$', city_text.strip())
    if code_match:
        return city_text.strip()
    # AI fallback for unknown cities
    try:
        import anthropic
        client = anthropic.Anthropic()
        resp = client.messages.create(
            model="claude-haiku-4-5-20251001",
            max_tokens=10,
            messages=[{"role": "user", "content": f"What is the IATA airport code for {city_text}? Reply with ONLY the 3-letter code, nothing else."}]
        )
        code = resp.content[0].text.strip().upper()[:3]
        if re.match(r'^[A-Z]{3}$', code):
            print(f"[TravelInn] IATA resolved via AI: '{city_text}' -> {code}")
            return code
    except:
        pass
    # Last resort: return as-is
    print(f"[TravelInn] IATA not resolved: '{city_text}', using as-is")
    return city_text.split(",")[0].strip()


def _fill_autocomplete(page, selector, text):
    """Fill an autocomplete input by selector and select the first suggestion."""
    import time
    el = page.query_selector(selector)
    if el:
        _fill_autocomplete_el(page, el, text)


def _fill_autocomplete_el(page, el, text):
    """Fill an autocomplete input element and select the first suggestion."""
    import time
    el.click()
    time.sleep(0.3)
    el.fill("")
    time.sleep(0.3)
    el.type(text, delay=100)
    time.sleep(1)
    try:
        page.wait_for_selector('.ui-menu-item, .autocomplete-suggestion, .tt-suggestion, [role="option"]', timeout=5000)
        time.sleep(0.5)
    except:
        print(f"[TravelInn] Autocomplete didn't appear for '{text}', retrying...")
        el.fill("")
        time.sleep(0.3)
        el.type(text, delay=150)
        time.sleep(3)
    suggestion = page.query_selector('.ui-menu-item a, .ui-menu-item, .autocomplete-suggestion')
    if suggestion:
        suggestion.click()
        print(f"[TravelInn] Selected: {suggestion.inner_text().strip()[:50]}")
    else:
        page.keyboard.press("ArrowDown")
        time.sleep(0.3)
        page.keyboard.press("Enter")
        print(f"[TravelInn] Used keyboard for: {text}")
    time.sleep(1)


def _navigate_datepicker(page, target_year, target_month):
    """Navigate jQuery UI datepicker to the target month/year by clicking next."""
    import time
    for _ in range(24):  # Max 24 months forward
        # Read current displayed month/year from the FIRST calendar panel
        current = page.evaluate("""() => {
            const g = document.querySelector('.ui-datepicker-group-first') || document.querySelector('.ui-datepicker');
            if (!g) return null;
            const m = g.querySelector('.ui-datepicker-month');
            const y = g.querySelector('.ui-datepicker-year');
            if (!m || !y) return null;
            const months = {'Enero':0,'Febrero':1,'Marzo':2,'Abril':3,'Mayo':4,'Junio':5,'Julio':6,'Agosto':7,'Septiembre':8,'Octubre':9,'Noviembre':10,'Diciembre':11};
            return { month: months[m.textContent] ?? -1, year: parseInt(y.textContent) };
        }""")
        if not current:
            break
        # Check if we also see target in the second panel (2-month view)
        if current["year"] == target_year and current["month"] == target_month:
            break
        second_month = current["month"] + 1
        second_year = current["year"]
        if second_month > 11:
            second_month = 0
            second_year += 1
        if second_year == target_year and second_month == target_month:
            break
        # Need to go forward
        next_btn = page.query_selector('.ui-datepicker-next:not(.ui-state-disabled)')
        if next_btn:
            next_btn.click()
            time.sleep(0.5)
        else:
            break


def _parse_combo_leg_text(text, direction):
    """Convert a cheapest_combo leg text like
    'MEX - CUN Sin escalas 16:55 - 20:26' into a flight dict that
    matches the shape of cards extracted by _dom_extract_flights_from_cards.

    In TravelInn's v2 picker the 'all flights' page is a list of
    ida-side combo options; there's no separate vuelta picker — the SPA
    binds a default vuelta to the selected ida. We can still expose at
    least one vuelta per hotel by parsing the mainPackageCard's vuelta
    summary text. Returns None if the text doesn't match the expected
    'ORIG - DEST [escalas] HH:MM - HH:MM' shape."""
    import re as _re
    if not text:
        return None
    raw = (text or "").replace(" ", " ").strip()
    m = _re.match(
        r"^([A-Z]{3})\s*-\s*([A-Z]{3}).*?(\d{1,2}:\d{2})\s*-\s*(\d{1,2}:\d{2})",
        raw,
    )
    if not m:
        return None
    dep, arr, dep_t, arr_t = m.groups()
    low = raw.lower()
    if "sin escalas" in low or "sin escala" in low or "directo" in low:
        stops = 0
    elif "1 escala" in low or "una escala" in low:
        stops = 1
    elif "2 escalas" in low:
        stops = 2
    else:
        stops = 0
    return {
        "direction": direction,
        "departure_airport": dep,
        "arrival_airport": arr,
        "departure_time": dep_t,
        "arrival_time": arr_t,
        "stops": stops,
        "route": f"{dep} - {arr}",
        "_source": "cheapest_combo",
    }


PACKAGE_FARE = {"want": None, "flight": None, "done": False, "value": None}   # the fare of a package's flight with the luggage that was asked for: read ONCE per search (`_tinn_package_fare`)
LIST_CALLS = []   # the addresses of the portal's list service the results page asked while it ran (`providers/travelinn_api.py`)
MEAL_APPLIED = {"v": False}   # did the portal's own meal-plan checkbox get clicked and leave hotels: `staff_bot_v2.provider_results` then trusts it for the cards that show no meal plan
API_ONLY = {}     # hotels of the service the cards did not give: name -> its address in the portal, for the commission and photos read


def _tinn_complete_from_api(page, results, party, nights):
    """The list the portal's own service gives, merged into what the cards gave (`providers.travelinn_api`): the hotels the first page did not reach, the board and the rating the card did not write. The call the page made is replayed from the page
    (same session) asking 50 per call. Any failure leaves `results` as the cards gave them: this only ever adds."""
    from urllib.parse import parse_qsl, urlsplit
    from providers import travelinn_api
    API_ONLY.clear()
    calls = list(LIST_CALLS)
    if not calls:
        print("[TravelInn] The list service was not seen: results stay as the cards gave them")
        return results
    def filtered(url):
        query = dict(parse_qsl(urlsplit(url).query, keep_blank_values=True))
        return bool((query.get("filters") or "").strip("[]{} ") or (query.get("filtersCustom") or "").strip("[]{} "))
    url = next((u for u in reversed(calls) if filtered(u)), calls[-1])   # the last call that carried the filters the scraper applied (stars, meal plan)
    hotels, total, number = [], None, 1
    while number <= 8:   # 400 hotels at most
        out = page.evaluate("""async (u) => { try { const r = await fetch(u); if (!r.ok) return {status: r.status}; return {status: r.status, j: await r.json()}; } catch (e) { return {error: String(e)}; } }""", travelinn_api.page_url(url, number))
        j = (out or {}).get("j") or {}
        got = j.get("hotels") if isinstance(j.get("hotels"), list) else []
        if not got:
            if number == 1:
                print(f"[TravelInn] The list service gave nothing (status {(out or {}).get('status')}, {(out or {}).get('error')}): results stay as the cards gave them")
            break
        hotels.extend(got)
        total = j.get("totalHotels") if isinstance(j.get("totalHotels"), int) else total
        if number >= travelinn_api.pages_needed(total or len(got)):
            break
        number += 1
    if not hotels:
        return results
    before = len(results)
    results, added = travelinn_api.merge(results, hotels, party=party, nights=nights, base_commission_pct=TRAVELINN_BASE_COMMISSION_PCT)
    for row in results:
        if row.get("from_api") and row.get("uri"):
            API_ONLY[row["hotel_name"]] = f"/paquete/{row['uri']}/detalle/habitaciones"
    print(f"[TravelInn] The list service has {total or len(hotels)} hotels: {before} read from the cards, {added} added from the service")
    return results

TINN_FARE_PANEL_JS = r"""() => { let best = null; for (const e of document.querySelectorAll('div, section, aside, ul')) { const t = e.innerText || ''; if ((t.match(/Ida y regreso por persona/g) || []).length >= 2 && (!best || t.length < best.innerText.length)) best = e; } return best ? best.innerText : ''; }"""
TINN_FIND_CARD_JS = r"""([dep, arr, airline]) => { const cards = Array.from(document.querySelectorAll('article.flightCard, .ffflightGroup')); return cards.findIndex((c) => { const t = (c.innerText || '').toLowerCase(); return t.includes(dep) && t.includes(arr) && t.includes(airline); }); }"""


def _tinn_package_fare(page, href):
    """When luggage was asked for: the cheapest fare of the package's flight that has it, read once per search from the fares panel that opens when the flight is chosen on «Cambiar vuelo» (explored live on 2026-11-03: the
    same panel as a flight-only search, with «Ida y regreso por persona + $ N» per fare). `{fare, extra_pp, baggage}` or None. Opened in a tab of its own; nothing is confirmed (no «Continuar»). Never raises."""
    state = PACKAGE_FARE
    if state["done"] or not state["want"] or not state["flight"]:
        return state["value"]
    state["done"] = True
    ida = next((f for f in state["flight"] if f.get("direction") == "ida"), None)
    if not ida or not ida.get("departure_time") or not ida.get("arrival_time"):
        return None
    from urllib.parse import urljoin
    from staff_bot_v2 import travelinn_fares
    detail = page.context.new_page()
    try:
        detail.goto(urljoin(page.url, href), wait_until="domcontentloaded", timeout=60000)
        time.sleep(4)
        detail.get_by_text("Cambiar vuelo", exact=False).first.click(timeout=20000)
        detail.wait_for_url("**/paquetes/vuelos**", timeout=30000)
        airline = (ida.get("airline") or "").split(" - ")[0].strip().lower()
        index = -1
        for _ in range(30):   # the list fills in progressively and slowly (20 cards, a pause, then 42; seen on 2026-11-03): look for the flight on every poll, up to ~45 s
            index = detail.evaluate(TINN_FIND_CARD_JS, [ida["departure_time"], ida["arrival_time"], airline])
            if index >= 0:
                break
            detail.mouse.wheel(0, 2500)
            time.sleep(1.5)
        if index < 0:
            print("[TravelInn]   package flight not found in the flight list: fares not read", flush=True)
            return None
        card = detail.locator("article.flightCard, .ffflightGroup").nth(index)
        card.scroll_into_view_if_needed()
        card.click(timeout=15000)
        time.sleep(5)
        fares = travelinn_fares.parse(detail.evaluate(TINN_FARE_PANEL_JS))
        state["value"] = travelinn_fares.cheapest_with(fares, state["want"])
        print(f"[TravelInn]   package fares: {[(f['name'], f['extra_pp']) for f in fares]} -> {state['value']}", flush=True)
    except Exception as e:
        print(f"[TravelInn]   package fares not read: {str(e)[:100]}", flush=True)
    finally:
        try:
            detail.close()
        except Exception:
            pass
    return state["value"]


def search_travelinn(quote_request, max_results=10, read_exact=None):
    """
    Search Travel Inn portal for hotel availability.
    Returns list of hotel options with pricing.
    """
    PACKAGE_FARE.update(want=quote_request.get("equipaje"), flight=None, done=False, value=None)
    LIST_CALLS.clear()
    API_ONLY.clear()
    MEAL_APPLIED["v"] = False
    if not TRAVELINN_USER or not TRAVELINN_PASS:
        return {"results": [], "errors": ["TRAVELINN_USER and TRAVELINN_PASS not set"], "source": "travelinn"}

    destino = quote_request.get("destino", "")
    fecha_ida = quote_request.get("fecha_ida", "")  # YYYY-MM-DD
    fecha_vuelta = quote_request.get("fecha_vuelta", "")
    adultos = quote_request.get("adultos", 2)
    ninos = quote_request.get("ninos", 0)
    habitaciones = 1
    tipo = (quote_request.get("tipo") or "").lower()
    ciudad_salida = (quote_request.get("ciudad_salida") or "").strip()

    # Determine if flights should be included
    from suppliers import _should_include_flights
    include_flights = _should_include_flights(tipo, ciudad_salida)

    # Convert dates from YYYY-MM-DD to DD/MM/YYYY for the portal
    try:
        check_in = datetime.strptime(fecha_ida, "%Y-%m-%d").strftime("%d/%m/%Y")
        check_out = datetime.strptime(fecha_vuelta, "%Y-%m-%d").strftime("%d/%m/%Y")
        nights = (datetime.strptime(fecha_vuelta, "%Y-%m-%d") - datetime.strptime(fecha_ida, "%Y-%m-%d")).days
    except (ValueError, TypeError):
        return {"results": [], "errors": ["Invalid dates"], "source": "travelinn"}

    results = []
    errors = []
    t_start = time.time()

    with sync_playwright() as p:
        from providers.steel_browser import launch_browser
        browser = launch_browser(p)
        context = browser.new_context(
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
            viewport={"width": 1280, "height": 900},
            locale="es-MX",
        )
        page = context.new_page()
        try:
            page.on("response", lambda response: LIST_CALLS.append(response.url) if "/filter/v2/list" in response.url else None)
        except Exception:
            pass

        try:
            # Step 1: Try loading saved cookies. Prefer the TRAVELINN_COOKIES_B64
            # env var over the on-disk file: when the cookie-refresh daemon
            # pushes fresh cookies via Railway's API the env var updates
            # immediately, but the running container's /app/travelinn_cookies.json
            # (written by start.sh at container startup only) stays stale until
            # the next deploy. Reading env var on every scraper run picks up the
            # freshest cookies without waiting for a redeploy.
            import json
            cookies_loaded = False
            cookies = None
            if COOKIES_LOADER is not None:
                try:
                    cookies = COOKIES_LOADER()
                    if cookies:
                        print(f"[TravelInn] Loaded {len(cookies)} cookies from the saved session")
                except Exception as e:
                    print(f"[TravelInn] Saved session could not be loaded: {e}")
                    cookies = None
            b64 = os.getenv("TRAVELINN_COOKIES_B64", "").strip() if not cookies else ""
            if b64:
                try:
                    import base64
                    cookies = json.loads(base64.b64decode("".join(b64.split())).decode())
                    print(f"[TravelInn] Loaded {len(cookies)} cookies from env var")
                except Exception as e:
                    print(f"[TravelInn] Env var cookie decode failed: {e} — falling back to file")
                    cookies = None
            if cookies is None and os.path.exists("travelinn_cookies.json"):
                try:
                    with open("travelinn_cookies.json") as f:
                        cookies = json.load(f)
                    print(f"[TravelInn] Loaded {len(cookies)} cookies from file")
                except:
                    pass
            if cookies:
                # Normalize sameSite. Cookie-Editor exports "no_restriction",
                # "lax", "strict" (any case); Playwright only accepts
                # "None"/"Lax"/"Strict". Missing → "Lax" default.
                _SAMESITE_MAP = {
                    "no_restriction": "None", "none": "None",
                    "lax": "Lax", "strict": "Strict", "unspecified": "Lax",
                }
                for c in cookies:
                    ss = str(c.get("sameSite") or "").lower()
                    c["sameSite"] = _SAMESITE_MAP.get(ss, "Lax")
                context.add_cookies(cookies)
                cookies_loaded = True

            # Step 2: Login
            print("[TravelInn] Logging in...")
            try:
                page.goto(TRAVELINN_URL, wait_until="networkidle", timeout=30000)
            except Exception as e:
                # The portal keeps requesting things in the background (analytics), so «network idle» sometimes never comes (seen 2026-10-28) although the page is there: what is loaded is enough to go on.
                print(f"[TravelInn] Page load did not go idle ({str(e)[:60]}...): continuing with what loaded")
                time.sleep(5)
            time.sleep(1)

            # Dismiss any popup/modal
            for selector in ['.close', 'a:has-text("no me intersa")', 'a:has-text("no me interesa")', 'button:has-text("Cerrar")', 'button:has-text("OK")', 'button:has-text("Aceptar")', '[aria-label="Close"]', 'button:has-text("×")', '.modal-close', '[data-dismiss="modal"]']:
                try:
                    popup_btn = page.query_selector(selector)
                    if popup_btn and popup_btn.is_visible():
                        popup_btn.click()
                        time.sleep(0.5)
                        print(f"[TravelInn] Dismissed popup with: {selector}")
                        break
                except:
                    pass
            # Force remove any modal backdrops that block clicks
            page.evaluate("""() => {
                document.querySelectorAll('.modal-backdrop, .modal.show').forEach(el => el.remove());
                document.body.classList.remove('modal-open');
                document.body.style.overflow = 'auto';
            }""")
            time.sleep(0.5)

            # Check if we need to log in (look for login form)
            login_form = page.query_selector('input[type="email"], input[name="email"], input[name="username"], input[id="email"]')
            if login_form:
                login_form.fill(TRAVELINN_USER)
                time.sleep(0.5)

                pass_field = page.query_selector('input[type="password"]')
                if pass_field:
                    pass_field.fill(TRAVELINN_PASS)
                    time.sleep(0.5)

                # Click login button
                login_btn = page.query_selector('button[type="submit"], input[type="submit"]')
                if login_btn:
                    login_btn.click()
                    page.wait_for_load_state("networkidle", timeout=15000)
                    time.sleep(2)

                # Check if verification code is needed
                verify_input = page.query_selector('input[name*="code"], input[name*="verif"], input[name*="otp"], input[placeholder*="código"], input[placeholder*="code"]')
                if verify_input or "verif" in page.content().lower() or "código" in page.content().lower():
                    print("[TravelInn] Verification code required. Check your email and type it in the browser.")
                    if VERIFICATION_CODE_PROVIDER is not None:   # asked from the person on WhatsApp: typed here, in the page's own field
                        try:
                            code = VERIFICATION_CODE_PROVIDER()
                            field = page.query_selector('input[name*="code"], input[name*="verif"], input[name*="otp"], input[placeholder*="código"], input[placeholder*="code"], input[type="text"], input[type="tel"], input[type="number"]')
                            if code and field:
                                field.fill(code)
                                time.sleep(0.5)
                                button = page.query_selector('button[type="submit"], input[type="submit"]')
                                button.click() if button else page.keyboard.press("Enter")
                                time.sleep(3)
                                print("[TravelInn] Verification code sent")
                            else:
                                print("[TravelInn] No code was given")
                        except Exception as e:
                            print(f"[TravelInn] Verification step failed: {str(e)[:80]}")
                    print("[TravelInn] Waiting up to 2 minutes...")
                    # Wait until we're past the verification (URL changes or form disappears)
                    try:
                        page.wait_for_url("**/inicio*", timeout=120000)
                    except:
                        # Also try waiting for the search form to appear
                        try:
                            page.wait_for_selector('input[placeholder*="Ciudad"], input[placeholder*="destino"]', timeout=120000)
                        except:
                            print("[TravelInn] Verification timed out")
                    time.sleep(2)

                # Save cookies for future sessions
                cookies = context.cookies()
                import json
                with open("travelinn_cookies.json", "w") as f:
                    json.dump(cookies, f)
                if COOKIES_SAVER is not None and page.query_selector('input[type="password"]') is None:   # only a signed-in browser is kept (on 2026-11-02 a login that never got its code was kept as if it were a session)
                    try:
                        COOKIES_SAVER(cookies)
                    except Exception as e:
                        print(f"[TravelInn] Session could not be kept: {str(e)[:80]}")
                print("[TravelInn] Session cookies saved")

            # Step 2: Fill search form
            print(f"[TravelInn] Searching: {destino}, {check_in} - {check_out}, {adultos} adults...")

            # Determine search mode
            flights_only = "solo vuelo" in tipo or "only flight" in tipo or ("vuelo" in tipo and "hotel" not in tipo and "paquete" not in tipo and "todo incluido" not in tipo)
            if flights_only:
                search_mode = "vuelos"
            elif include_flights:
                search_mode = "paquetes"
            else:
                search_mode = "hoteles"

            # Clear any modal backdrops before interacting with tabs
            page.evaluate("""() => {
                document.querySelectorAll('.modal-backdrop, .modal.show, .modal.fade.show').forEach(el => el.remove());
                document.body.classList.remove('modal-open');
                document.body.style.overflow = 'auto';
                document.body.style.paddingRight = '';
            }""")
            time.sleep(0.5)

            # Select the right tab
            tab_map = {"hoteles": "Hoteles", "paquetes": "Paquetes", "vuelos": "Vuelos"}
            tab = page.query_selector(f'a:has-text("{tab_map[search_mode]}")')
            if tab:
                tab.click()
                time.sleep(1)
                print(f"[TravelInn] Selected tab: {tab_map[search_mode]}")

            # Form IDs depend on the selected tab
            if search_mode == "vuelos":
                origin_id = '#ap_origin_flight'
                dest_id = '#ap_dest_flight'
                checkin_id = '#ap_flight_start'
                checkout_id = '#ap_flight_end'
            elif search_mode == "paquetes":
                origin_id = '#ap_origin_flightPackage'
                dest_id = '#ap_dest_flightPackage'
                checkin_id = '#ap_flightPackage_start'
                checkout_id = '#ap_flightPackage_end'
            else:
                origin_id = None
                dest_id = None
                checkin_id = '#ap_dest_start'
                checkout_id = '#ap_dest_end'

            # Step A: Fill origin (Paquetes and Vuelos) — then destination
            if (include_flights or search_mode == "vuelos") and ciudad_salida:
                # Always translate to IATA code — the portal autocomplete works best with codes
                origin_search = _resolve_iata_code(ciudad_salida)
                print(f"[TravelInn] Setting origin: {origin_search}")
                # Wait for origin field to be ready and click it explicitly.
                # Bumped from 5s → 20s: the paquetes tab has a slow client-side
                # render after login redirects, and stale sessions don't render
                # the form at all (login page instead). A longer wait both
                # tolerates slow renders and lets a login-redirect failure
                # bubble up as a clearer "not logged in" state.
                try:
                    page.wait_for_selector(origin_id, timeout=20000)
                except Exception:
                    if "login" in page.url.lower():
                        raise Exception(
                            "TravelInn session expired — re-export travelinn_cookies.json "
                            "and run scripts/refresh_cookies_daemon.py --once"
                        )
                    raise
                page.click(origin_id)
                time.sleep(0.5)
                page.fill(origin_id, "")
                time.sleep(0.3)
                page.type(origin_id, origin_search, delay=100)
                time.sleep(2)
                # Select best autocomplete result — prefer airport entries
                suggestions = page.query_selector_all('.ui-menu-item a, .ui-menu-item')
                import re as _re
                best = None
                for s in suggestions:
                    if not s.is_visible():
                        continue
                    text = s.inner_text().strip()
                    if _re.search(r'\([A-Z]{3}\)', text):
                        best = s
                        break
                    if not best:
                        best = s
                if best:
                    best.click()
                    print(f"[TravelInn] Origin selected: {best.inner_text().strip()[:50]}")
                else:
                    page.keyboard.press("ArrowDown")
                    time.sleep(0.3)
                    page.keyboard.press("Enter")
                    print("[TravelInn] Origin: used keyboard")
                time.sleep(1)

            # Step B: Fill destination
            # Clean destination: remove country, accents, keep just the city/zone
            dest_search = destino.split(",")[0].strip()  # "Punta Cana, Rep. Dominicana" -> "Punta Cana"
            dest_search = dest_search.replace("á","a").replace("é","e").replace("í","i").replace("ó","o").replace("ú","u").replace("ñ","n")
            print(f"[TravelInn] Setting destination: {dest_search}")
            if dest_id:
                page.wait_for_selector(dest_id, timeout=5000)
                page.click(dest_id)
                time.sleep(0.5)
                page.fill(dest_id, "")
                time.sleep(0.3)
                page.type(dest_id, dest_search, delay=100)
                time.sleep(2)
                # Debug: screenshot + check what autocomplete looks like
                page.screenshot(path="static/debug_dest.png")
                visible_menus = page.evaluate("() => document.querySelectorAll('.ui-menu, .ui-autocomplete').length")
                print(f"[TravelInn] Visible autocomplete menus: {visible_menus}")
                # Pick the best autocomplete match — prefer airport/zone entries over businesses
                suggestions = page.query_selector_all('.ui-menu-item a, .ui-menu-item')
                best = None
                for s in suggestions:
                    if not s.is_visible():
                        continue
                    text = s.inner_text().strip()
                    # Prefer entries with airport codes like (CUN), (PUJ) or zone keywords
                    import re
                    if re.search(r'\([A-Z]{3}\)', text) and 'establo' not in text.lower() and 'horse' not in text.lower():
                        best = s
                        break
                    if not best:
                        best = s
                if best:
                    best.click()
                    print(f"[TravelInn] Destination selected: {best.inner_text().strip()[:50]}")
                else:
                    # Try Tab to move to next field (some autocompletes accept on blur)
                    page.keyboard.press("ArrowDown")
                    time.sleep(0.5)
                    page.keyboard.press("Enter")
                    time.sleep(1)
                    # Check if destination was set
                    dest_val = page.evaluate(f"() => document.querySelector('{dest_id}').value")
                    print(f"[TravelInn] Destination field value: {dest_val}")
                time.sleep(1)
            else:
                # Hotels tab — find by placeholder
                try:
                    page.wait_for_selector('input[placeholder*="Ciudad"], input[placeholder*="zona"]', timeout=10000)
                except:
                    time.sleep(3)
                dest_input = page.query_selector('input[placeholder*="Ciudad"]') or page.query_selector('input[placeholder*="zona"]')
                if dest_input:
                    _fill_autocomplete_el(page, dest_input, destino)

            # Step C: Set dates by clicking the calendar
            ci_day = int(check_in.split('/')[0])
            ci_month = int(check_in.split('/')[1]) - 1
            ci_year = int(check_in.split('/')[2])
            co_day = int(check_out.split('/')[0])
            co_month = int(check_out.split('/')[1]) - 1
            co_year = int(check_out.split('/')[2])

            print(f"[TravelInn] Setting dates: {check_in} - {check_out}")
            page.click(checkin_id)
            time.sleep(1)
            _navigate_datepicker(page, ci_year, ci_month)
            page.click(f'td[data-month="{ci_month}"][data-year="{ci_year}"] a:text-is("{ci_day}")')
            time.sleep(1)

            checkout_visible = page.evaluate("() => Array.from(document.querySelectorAll('.ui-datepicker')).some(d => d.getBoundingClientRect().width > 0)")   # `$` is not jQuery on this page (2026-10-28): jQuery's «:visible» cannot be used
            if not checkout_visible:
                page.click(checkout_id)
                time.sleep(1)
            _navigate_datepicker(page, co_year, co_month)
            page.click(f'td[data-month="{co_month}"][data-year="{co_year}"] a:text-is("{co_day}")')
            time.sleep(1)

            page.screenshot(path="static/debug_before_search.png")
            print("[TravelInn] Dates set")

            # Step C: Set occupancy using Playwright's native select_option
            print(f"[TravelInn] Setting occupancy: {habitaciones} rooms, {adultos} adults, {ninos} children")

            try:
                if search_mode == "vuelos":
                    page.select_option('#ap_booker_flight_adults1', str(adultos))
                    time.sleep(0.3)
                    page.select_option('#ap_booker_flight_minors1', str(ninos))
                    time.sleep(0.3)
                else:
                    prefix = "FlightPackage" if search_mode == "paquetes" else "Hotel"
                    page.select_option(f'#ap_booker_{prefix}_rooms', str(habitaciones))
                    time.sleep(0.3)
                    page.select_option(f'#ap_booker_{prefix}_adults0', str(adultos))
                    time.sleep(0.3)
                    page.select_option(f'#ap_booker_{prefix}_minors0', str(ninos))
                    time.sleep(0.3)
                print("[TravelInn] Occupancy set")
            except Exception as e:
                print(f"[TravelInn] Occupancy set error: {e}")

            # Set children ages if needed
            if ninos > 0:
                edades = quote_request.get("edades_ninos", [])
                time.sleep(1)
                age_selects = page.query_selector_all('select.ap_age:visible') or page.query_selector_all('select.ap_age')
                print(f"[TravelInn] Found {len(age_selects)} age selects")
                for i in range(min(ninos, len(age_selects))):
                    age = edades[i] if i < len(edades) else 8
                    try:
                        age_selects[i].select_option(str(age))
                        time.sleep(0.3)
                    except:
                        pass

            # Click search button
            btn_text = {"hoteles": "Buscar hoteles", "paquetes": "Buscar hotel + vuelo", "vuelos": "Buscar vuelos"}
            search_btn = page.query_selector(f'button:has-text("{btn_text[search_mode]}")')
            if not search_btn:
                search_btn = page.query_selector('button:has-text("Buscar"), input[value*="Buscar"]')
            if search_btn:
                search_btn.click()
                print(f"[TravelInn] Clicked search button")
            else:
                page.keyboard.press("Enter")
                print("[TravelInn] Pressed Enter to search")

            # Step 3: Wait for results — prices load asynchronously via Angular
            print("[TravelInn] Waiting for results...")
            page.wait_for_load_state("networkidle", timeout=60000)
            time.sleep(2)
            # Wait for prices to actually render
            try:
                page.wait_for_selector('.HotPri', timeout=15000)
                time.sleep(1)
            except:
                print("[TravelInn] Prices didn't load, waiting more...")
                time.sleep(3)

            # Step 3b: Apply star filter on portal if customer specified category
            categoria = (quote_request.get("categoria_hotel") or "").lower()
            target_stars = 0
            if "5" in categoria or "lujo" in categoria:
                target_stars = 5
            elif "4" in categoria:
                target_stars = 4
            elif "3" in categoria:
                target_stars = 3

            if target_stars > 0:
                print(f"[TravelInn] Applying {target_stars}-star filter on portal...")
                try:
                    # Debug: dump sidebar filter HTML to find the right selectors
                    filter_html = page.evaluate("""() => {
                        const sidebar = document.querySelector('.filters, .sidebar, [class*="filter"], [class*="sidebar"]');
                        if (sidebar) return sidebar.innerHTML.substring(0, 3000);
                        // Fallback: find any element containing "estrellas" or "star"
                        const all = document.querySelectorAll('*');
                        for (let el of all) {
                            if (el.textContent.includes('Estrellas') && el.children.length > 0 && el.innerHTML.length < 5000) {
                                return 'FOUND: ' + el.tagName + '.' + el.className + '\\n' + el.innerHTML.substring(0, 3000);
                            }
                        }
                        return 'NO FILTER FOUND';
                    }""")
                    print(f"[TravelInn] Filter HTML: {filter_html[:500]}")

                    stars_clicked = False
                    # Try multiple selector strategies
                    for s in range(target_stars, 6):
                        selectors = [
                            f'label:has(i.icon-{s}-star)',
                            f'i.icon-{s}-star',
                            f'label:has(.icon-{s}-star)',
                            f'input[value="{s}"]',
                            f'.icon-{s}-star',
                        ]
                        for sel in selectors:
                            try:
                                el = page.query_selector(sel)
                                if el and el.is_visible():
                                    el.click()
                                    stars_clicked = True
                                    time.sleep(0.5)
                                    print(f"[TravelInn] Clicked {s}-star filter via: {sel}")
                                    break
                            except:
                                pass
                    # Fallback: click by JavaScript on checkboxes near star icons
                    if not stars_clicked:
                        for s in range(target_stars, 6):
                            clicked = page.evaluate(f"""() => {{
                                const icons = document.querySelectorAll('i.icon-{s}-star, .icon-{s}-star');
                                for (let icon of icons) {{
                                    const parent = icon.closest('label') || icon.parentElement;
                                    if (parent) {{
                                        const input = parent.querySelector('input') || parent;
                                        input.click();
                                        return true;
                                    }}
                                }}
                                return false;
                            }}""")
                            if clicked:
                                stars_clicked = True
                                time.sleep(0.5)
                                print(f"[TravelInn] Clicked {s}-star filter via JS")
                    if stars_clicked:
                        # Wait for results to re-render
                        time.sleep(3)
                        try:
                            page.wait_for_selector('.hotel-item', timeout=10000)
                            time.sleep(1)
                        except:
                            pass
                        new_count = len(page.query_selector_all('.hotel-item'))
                        print(f"[TravelInn] After star filter: {new_count} hotels")
                    else:
                        print(f"[TravelInn] Star filter not found on page — falling back to post-scrape filter")
                except Exception as e:
                    print(f"[TravelInn] Star filter error: {e}")

            # Step 3c: Apply meal plan filter on portal
            meal_filter_map = {
                "todo incluido": "#mealplans_I",
                "all inclusive": "#mealplans_I",
                "desayuno": "#mealplans_L",
                "breakfast": "#mealplans_L",
                "sin alimentos": "#mealplans_E",
                "solo hospedaje": "#mealplans_E",
                "room only": "#mealplans_E",
            }
            meal_selector = None
            for key, sel in meal_filter_map.items():
                if key in tipo:
                    meal_selector = sel
                    break

            if meal_selector:
                print(f"[TravelInn] Applying meal plan filter: {meal_selector}")
                try:
                    meal_checkbox = page.query_selector(meal_selector)
                    if meal_checkbox:
                        # Click the label (more reliable than checkbox)
                        label = page.query_selector(f'label[for="{meal_selector[1:]}"]')
                        if label:
                            label.click()
                        else:
                            meal_checkbox.click()
                        time.sleep(3)
                        try:
                            page.wait_for_selector('.hotel-item', timeout=10000)
                            time.sleep(1)
                        except:
                            pass
                        new_count = len(page.query_selector_all('.hotel-item'))
                        print(f"[TravelInn] After meal plan filter: {new_count} hotels")
                        MEAL_APPLIED["v"] = new_count > 0
                    else:
                        print(f"[TravelInn] Meal plan checkbox not found: {meal_selector}")
                except Exception as e:
                    print(f"[TravelInn] Meal plan filter error: {e}")

            # Save results page screenshot and HTML for debugging.
            # Also save a provider-tagged copy so the nightly-judge cron can
            # find it via SCREENSHOT_PATTERNS — same naming convention as
            # debug_hoteldo_results.png / debug_xiinbal_results.png.
            page.screenshot(path="static/debug_results.png", full_page=False)
            page.screenshot(path="static/debug_travelinn_results.png", full_page=True)
            results_html = page.evaluate("""() => {
                // Get the first two hotel result blocks
                const els = document.querySelectorAll('.hotel-block, .hotel-item, .ptw-hotel, [class*="hotelItem"], [class*="hotel-result"], [class*="htl-"]');
                if (els.length > 0) return 'FOUND ' + els.length + ' hotels with selector\\n' + Array.from(els).slice(0,2).map(e => e.outerHTML).join('\\n---\\n');
                // Fallback: get all elements with price-like content
                const all = document.querySelectorAll('*');
                let hotelEls = [];
                for (let el of all) {
                    if (el.textContent.includes('MXN') && el.children.length > 2 && el.className) {
                        hotelEls.push(el.className + ': ' + el.outerHTML.substring(0, 500));
                        if (hotelEls.length >= 3) break;
                    }
                }
                return 'FALLBACK:\\n' + hotelEls.join('\\n---\\n');
            }""")
            with open("static/debug_results.html", "w", encoding="utf-8") as f:
                f.write(results_html)
            print(f"[TravelInn] Results page URL: {page.url}")
            print("[TravelInn] Saved results screenshot + HTML")

            # Step 4: Scrape results
            # For Vuelos: use AI vision (different page structure)
            if search_mode == "vuelos":
                print("[TravelInn] Reading flight results from the page...")
                results = _tinn_flight_only(page, adultos + ninos, bool(ninos))
                if not results:
                    errors.append("No flights read")

            # For Hoteles/Paquetes: CSS scraper
            else:
                print("[TravelInn] Scraping results...")
                hotel_cards = page.query_selector_all('.hotel-item, article.hotelCard')
                print(f"[TravelInn] Found {len(hotel_cards)} hotel cards")

                if not hotel_cards:
                    page.screenshot(path="static/debug_travelinn.png")
                    errors.append("No hotel results found")
                else:
                    for i, card in enumerate(hotel_cards[:max_results]):
                        try:
                            hotel = _scrape_hotel_card(card, nights)
                            if hotel:
                                hotel["rooms"] = []
                                results.append(hotel)
                        except Exception as e:
                            print(f"[TravelInn] Error scraping card {i}: {e}")
                    print(f"[TravelInn] Scraped {len(results)} hotels")

                    # Get room + flight details per hotel
                    # DOM structure: #HotelListContainer has alternating .card-hotel / .content-info-hotel
                    # The tabs (Habitaciones, Detalles de vuelo) are in .content-info-hotel
                    info_panels = page.query_selector_all('.content-info-hotel')
                    print(f"[TravelInn] Found {len(info_panels)} detail panels")

                    for i, hotel in enumerate(results):
                        hotel_name = hotel.get('hotel_name', '?')[:35]
                        print(f"[TravelInn] Details for: {hotel_name}")

                        # Find the detail panel for this hotel
                        panel = info_panels[i] if i < len(info_panels) else None

                        # --- Rooms ---
                        try:
                            # Clear modal backdrops before interacting
                            page.evaluate("""() => {
                                document.querySelectorAll('.modal-backdrop, .modal.show, .modal.fade.show').forEach(el => el.remove());
                                document.body.classList.remove('modal-open');
                                document.body.style.overflow = 'auto';
                                document.body.style.paddingRight = '';
                            }""")

                            if panel:
                                hab_tab = panel.query_selector('a:has-text("Habitaciones"), span:has-text("Habitaciones")')
                            else:
                                all_hab = page.query_selector_all('a:has-text("Habitaciones"), span:has-text("Habitaciones")')
                                hab_tab = all_hab[i] if i < len(all_hab) else None

                            if hab_tab:
                                hab_tab.evaluate("(el) => el.scrollIntoView({block: 'start'})")
                                time.sleep(0.3)
                                hab_tab.click(timeout=5000)
                                time.sleep(1)

                                # DOM extraction — instant, no AI calls
                                all_rooms = _dom_extract_rooms(panel)
                                results[i]["rooms"] = all_rooms
                                print(f"[TravelInn]   Rooms: {len(all_rooms)} (DOM)")
                                # Collapse rooms
                                try: hab_tab.click(); time.sleep(0.2)
                                except: pass
                            else:
                                print(f"[TravelInn]   No Habitaciones tab found")
                        except Exception as e:
                            print(f"[TravelInn]   Room error: {e}")

                        # --- Flight details (Paquetes only) — extract from DOM, no navigation ---
                        if search_mode == "paquetes":
                            try:
                                # Clear any modal backdrops before flight tab interaction
                                page.evaluate("""() => {
                                    document.querySelectorAll('.modal-backdrop, .modal.show, .modal.fade.show').forEach(el => el.remove());
                                    document.body.classList.remove('modal-open');
                                    document.body.style.overflow = 'auto';
                                    document.body.style.paddingRight = '';
                                }""")

                                panel = info_panels[i] if i < len(info_panels) else None
                                if panel:
                                    # Expand flight tab to ensure content is rendered
                                    flight_tab = panel.query_selector('a:has-text("Detalles de vuelo")')
                                    if flight_tab:
                                        flight_tab.evaluate("(el) => el.scrollIntoView({block: 'start'})")
                                        time.sleep(0.3)
                                        flight_tab.click(timeout=5000)
                                        time.sleep(1)

                                    # Extract flights from DOM — airline logo URL has the code
                                    # Structure: .item-flight-leg > img.item-flight-logo + .item-flight-information
                                    flights = panel.evaluate("""(el) => {
                                        const AIRLINE_CODES = {
                                            'VB': 'VivaAerobus', 'Y4': 'Volaris', 'AM': 'Aeromexico',
                                            '4O': 'Interjet', 'VW': 'Aeromar', 'NK': 'Spirit',
                                            'UA': 'United', 'AA': 'American Airlines', 'DL': 'Delta',
                                            'WS': 'WestJet', 'AC': 'Air Canada', 'B6': 'JetBlue',
                                            'F9': 'Frontier', 'WN': 'Southwest'
                                        };
                                        const legs = el.querySelectorAll('.item-flight-leg');
                                        const results = [];
                                        legs.forEach(leg => {
                                            const img = leg.querySelector('img.item-flight-logo');
                                            const info = leg.querySelector('.item-flight-information');
                                            if (!info) return;

                                            // Airline from logo URL: .../airlines-logos/VB.svg
                                            let airline = '';
                                            if (img) {
                                                const src = img.getAttribute('src') || '';
                                                const match = src.match(/airlines-logos\\/([A-Z0-9]+)\\./);
                                                if (match) {
                                                    const code = match[1];
                                                    airline = AIRLINE_CODES[code] || code;
                                                }
                                            }

                                            // Direction from title
                                            const title = (info.querySelector('.flight-leg-title') || {}).textContent || '';
                                            const direction = title.toLowerCase().includes('regreso') ? 'vuelta' : 'ida';

                                            // Route
                                            const routeEl = info.querySelector('.flight-leg-route strong');
                                            const route = routeEl ? routeEl.textContent.trim() : '';
                                            const airports = route.split('-').map(s => s.trim());

                                            // Times and stops
                                            const timeEl = info.querySelector('.flight-leg-time');
                                            const timeText = timeEl ? timeEl.textContent.trim() : '';
                                            const timeMatch = timeText.match(/(\\d{1,2}:\\d{2})\\s*-\\s*(\\d{1,2}:\\d{2})/);
                                            const isDirect = timeText.toLowerCase().includes('directo');

                                            results.push({
                                                direction: direction,
                                                airline: airline,
                                                departure_time: timeMatch ? timeMatch[1] : '',
                                                arrival_time: timeMatch ? timeMatch[2] : '',
                                                stops: isDirect ? 0 : 1,
                                                departure_airport: airports[0] || '',
                                                arrival_airport: airports[1] || '',
                                                route: route
                                            });
                                        });
                                        return results;
                                    }""")
                                    results[i]["flight_details"] = flights
                                    print(f"[TravelInn]   Flights: {len(flights)} (DOM)")

                                    # Collapse flight tab
                                    if flight_tab:
                                        try: flight_tab.click(); time.sleep(0.2)
                                        except: pass
                                else:
                                    print(f"[TravelInn]   No panel for flights")
                            except Exception as e:
                                print(f"[TravelInn]   Flight error: {e}")

                    # --- Second pass: get ALL flight options per hotel via "Cambiar vuelo" ---
                    # This loop is the slowest part of the TravelInn scraper (60-120s
                    # depending on hotel count) because it navigates into each result
                    # to capture every available flight pair. In auto-search we skip
                    # it (first-pass prices are already good enough for the agent to
                    # decide). The agent can re-run with SKIP_TRAVELINN_SECOND_PASS=0
                    # or trigger an on-demand fetch later if they need the full combo.
                    skip_second = os.getenv("SKIP_TRAVELINN_SECOND_PASS", "1") == "1"
                    if search_mode == "paquetes" and results and not skip_second:
                        print(f"[TravelInn] Extracting all flight options...")
                        for i, hotel in enumerate(results):
                            try:
                                page.evaluate("""() => {
                                    document.querySelectorAll('.modal-backdrop, .modal.show, .modal.fade.show').forEach(el => el.remove());
                                    document.body.classList.remove('modal-open');
                                    document.body.style.overflow = 'auto';
                                }""")
                                card_id = hotel.get("_card_id", "")
                                hotel_name = hotel.get("hotel_name", "")
                                hotel_name_short = hotel_name[:30] if hotel_name else "?"
                                # JS-escape the name for embedding in template
                                hotel_name_js = (hotel_name or "").replace("\\", "\\\\").replace("'", "\\'")

                                # Open flight tab and click "Cambiar vuelo". Look up the card
                                # by ID first, then by hotel name. Returns a dict with
                                # diagnostic info on failure.
                                clicked = page.evaluate(f"""() => {{
                                    document.querySelectorAll('.modal-backdrop, .modal.show').forEach(e => e.remove());
                                    document.body.classList.remove('modal-open');
                                    document.body.style.overflow = 'auto';

                                    const allCards = document.querySelectorAll('.card-hotel');
                                    const allCardNames = [];
                                    for (let ch of allCards) {{
                                        const nameEl = ch.querySelector('.hotel-name, h2, h3, [class*=hotel-name]');
                                        const n = (nameEl ? nameEl.textContent : '').trim();
                                        if (n) allCardNames.push(n.substring(0, 40));
                                    }}

                                    let card = document.querySelector('#{card_id}');
                                    let foundBy = card ? 'id' : null;
                                    if (!card) {{
                                        const target = '{hotel_name_js}'.toLowerCase();
                                        for (let ch of allCards) {{
                                            const nameEl = ch.querySelector('.hotel-name, h2, h3, [class*=hotel-name]');
                                            const name = (nameEl ? nameEl.textContent : ch.textContent || '').trim().toLowerCase();
                                            if (target && name.includes(target.substring(0, 25))) {{
                                                card = ch;
                                                foundBy = 'name';
                                                break;
                                            }}
                                        }}
                                    }}
                                    if (!card) {{
                                        return {{
                                            status: 'no_card',
                                            cardId: '{card_id}',
                                            cardCount: allCards.length,
                                            availableNames: allCardNames,
                                        }};
                                    }}
                                    card.scrollIntoView({{block: 'center'}});
                                    const cardHotel = card.closest('.card-hotel') || card;
                                    const panel = cardHotel.nextElementSibling;
                                    if (!panel) return {{ status: 'no_panel', foundBy }};
                                    const tabs = panel.querySelectorAll('a, span');
                                    let flightTab = null;
                                    for (let t of tabs) {{
                                        if (t.textContent.includes('Detalles de vuelo')) {{
                                            flightTab = t;
                                            t.click();
                                            break;
                                        }}
                                    }}
                                    if (!flightTab) return {{ status: 'no_flight_tab', foundBy }};
                                    return {{ status: 'ok', foundBy }};
                                }}""")
                                # Backwards compat: existing checks expect a string
                                if isinstance(clicked, dict):
                                    if clicked.get("status") != "ok":
                                        print(f"[TravelInn]   {hotel_name_short}: SKIP DETAIL: {clicked}", flush=True)
                                    clicked = clicked.get("status", "no_card")

                                if clicked != "ok":
                                    print(f"[TravelInn]   {hotel_name_short}: skip ({clicked})")
                                    continue

                                time.sleep(1.5)
                                # Now click "Cambiar vuelo" — find the visible one near this hotel
                                cambiar_clicked = page.evaluate(f"""() => {{
                                    const card = document.querySelector('#{card_id}');
                                    if (!card) return 'no_card';
                                    const cardHotel = card.closest('.card-hotel');
                                    const panel = cardHotel ? cardHotel.nextElementSibling : null;
                                    if (!panel) return 'no_panel';
                                    const btn = panel.querySelector('.changeFlightClass, a[title="Cambiar vuelo"], a.ap_changeFlight');
                                    if (btn) {{ btn.click(); return 'ok'; }}
                                    // Fallback: find any visible "Cambiar vuelo" link
                                    const allBtns = document.querySelectorAll('.changeFlightClass, a[title="Cambiar vuelo"]');
                                    for (let b of allBtns) {{
                                        if (b.offsetParent !== null) {{ b.click(); return 'ok_fallback'; }}
                                    }}
                                    return 'no_btn';
                                }}""")

                                if not cambiar_clicked.startswith("ok"):
                                    print(f"[TravelInn]   {hotel_name_short}: no Cambiar vuelo ({cambiar_clicked})")
                                    continue
                                print(f"[TravelInn]   {hotel_name_short}: Cambiar vuelo clicked ({cambiar_clicked})")
                                time.sleep(3)
                                # Wait for the real flight cards to render. The
                                # FIRST hotel iteration is slow because TravelInn's
                                # /paquetes/vuelos page renders skeleton placeholders
                                # (`.flightCard.skeleton__element`) for several
                                # seconds before swapping in real `<article>` cards.
                                # The previous wait targeted the descendant price
                                # selector with a 15s timeout — not enough on a
                                # cold page load. We now:
                                #   1) wait up to 30s for `<article class=flightCard>`
                                #      (the real cards, not the div skeletons)
                                #   2) then wait_for_function until the price values
                                #      have actually rendered (data populated, not
                                #      empty article shells)
                                #   3) extra sleep so any tail-end animation settles
                                try:
                                    # Wait for EITHER layout to render real data:
                                    #   legacy: article.flightCard
                                    #   v2:     .ffflightGroup.schedule
                                    # Then wait for skeletons to disappear so we
                                    # don't extract empty placeholders.
                                    page.wait_for_function(
                                        """() => {
                                            const legacy = document.querySelectorAll('article.flightCard').length;
                                            const v2 = document.querySelectorAll('.ffflightGroup.schedule').length;
                                            const skeletons = document.querySelectorAll('.flightCard.skeleton__element, .flightCard__container .skeleton__element').length;
                                            // Have content AND skeletons are gone (or were never there)
                                            return (legacy > 0 || v2 > 0) && skeletons === 0;
                                        }""",
                                        timeout=30000,
                                    )
                                    time.sleep(1.5)
                                except Exception as wait_err:
                                    print(f"[TravelInn]   wait timed out: {wait_err}")
                                    time.sleep(4)

                                # Capture the Cambiar vuelo URL — this becomes
                                # the "Abrir en TravelInn" deep link so the
                                # agent can finalize complex baggage / combo
                                # cases on TravelInn directly. We grab it
                                # AFTER skeletons have resolved but BEFORE
                                # any further navigation, so the URL points
                                # at this hotel's flight picker.
                                try:
                                    results[i]["travelinn_url"] = page.url
                                except Exception:
                                    pass

                                # Read the "Paquete más económico" card
                                # (TravelInn's own suggested optimal combo
                                # for this hotel). Identical on ida and
                                # vuelta screens, so we only read it on the
                                # ida pass. Stored as cheapest_combo so the
                                # frontend can offer it as a one-click
                                # default to the agent.
                                combo = _dom_extract_cheapest_combo(page)
                                if combo and combo.get("price_per_person"):
                                    results[i]["cheapest_combo"] = combo
                                    print(f"[TravelInn]   cheapest_combo: {combo['airline']} ${combo['price_per_person']:,} p/p", flush=True)

                                # DOM extraction — reads all cards at once.
                                # _dom_extract_flights_from_cards auto-detects
                                # whether the page is the legacy article-based
                                # layout or the new .ffflightGroup.schedule
                                # layout and dispatches to the right reader.
                                all_flights = _dom_extract_flights_from_cards(page, direction="ida")
                                print(f"[TravelInn]   Ida: {len(all_flights)} (DOM)", flush=True)

                                # --- Now get regreso flights: advance to "Vuelo de
                                # regreso" tab. Two-step strategy:
                                #   1. Click the breadcrumb/tab labeled "Elige
                                #      vuelo de regreso" (v2 layout) — most
                                #      reliable when present.
                                #   2. Fallback: click a flight card to commit
                                #      the ida and let the wizard auto-advance.
                                # The old code only used step 2, but on the v2
                                # picker the card click no longer advances the
                                # tab silently — the page stays on ida cards
                                # and we ship duplicate MEX→CUN legs.
                                regreso_flights = []
                                dest_iata_for_check = (
                                    _resolve_iata_code(destino).upper() if destino else ""
                                )

                                def _wait_for_cards_then_extract():
                                    """Wait until at least one card on the page
                                    actually represents a vuelta (dest→origin),
                                    then extract. The v2 SPA keeps the old ida
                                    cards in the DOM for a moment after the
                                    'Continuar paquete' click, so just waiting
                                    for `article.flightCard` to exist gives us
                                    stale ida cards. We watch the card
                                    aria-label / route to flip instead. If
                                    nothing flips within 8s, the click didn't
                                    actually advance — return ([], reason)."""
                                    origin_iata = (
                                        _resolve_iata_code(ciudad_salida).upper()
                                        if ciudad_salida else ""
                                    )
                                    try:
                                        page.wait_for_function(
                                            """(args) => {
                                                const dest = args.dest;
                                                const origin = args.origin;
                                                const v2cards = document.querySelectorAll('.ffflightGroup.schedule').length;
                                                if (v2cards > 0) return true;
                                                const cards = Array.from(document.querySelectorAll('article.flightCard'));
                                                if (cards.length === 0) return false;
                                                // Look for any card whose aria-label says
                                                // 'Vuelo de <dest> a <origin>' — that means
                                                // the wizard has moved to the regreso step.
                                                return cards.some(c => {
                                                    const lbl = (c.getAttribute('aria-label') || '').toLowerCase();
                                                    return dest && lbl.includes('de ' + dest.toLowerCase() + ' a');
                                                });
                                            }""",
                                            arg={"dest": dest_iata_for_check, "origin": origin_iata},
                                            timeout=8000,
                                        )
                                        time.sleep(1)
                                    except Exception:
                                        # Didn't flip in 8s — page didn't advance.
                                        return [], "card aria-label never flipped to dest->origin within 8s"

                                    candidate = _dom_extract_flights_from_cards(page, direction="vuelta")
                                    if dest_iata_for_check and candidate:
                                        still_ida = sum(
                                            1 for f in candidate
                                            if (f.get("arrival_airport") or "").upper() == dest_iata_for_check
                                        )
                                        if still_ida >= len(candidate) * 0.8:
                                            return [], f"{still_ida}/{len(candidate)} cards still {dest_iata_for_check} arrivals"
                                    return candidate, None

                                def _dismiss_benefits_modal():
                                    """The /paquetes/vuelos picker auto-opens an 'Añade
                                    beneficios' upsell modal. If we leave it open the
                                    'Continuar paquete' click below hits the modal's
                                    own footer button instead of the main CTA, and the
                                    wizard goes sideways. Confirm with the cheapest
                                    benefit option (default 'Light') by clicking the
                                    modal footer Continuar, OR close it via X / aria-
                                    label dismiss buttons. Returns True if we did
                                    something, False if there was no modal to handle."""
                                    return page.evaluate("""() => {
                                        const modalRoot = document.querySelector('[class*="modalUS"], .modal.show, .modal[style*="display: block"]');
                                        if (!modalRoot) return false;
                                        // Prefer explicit close X / dismiss buttons so we
                                        // don't accidentally enroll in a paid benefit.
                                        const closeBtn = modalRoot.querySelector('[aria-label*="cerrar" i], [aria-label*="close" i], .modalUS__close, .modal__close, button.close, [class*="close-btn"]');
                                        if (closeBtn && closeBtn.offsetParent !== null) {
                                            closeBtn.click();
                                            return 'closed';
                                        }
                                        // Fallback: click the Light/cheapest tier card
                                        // first if present, then the footer Continuar.
                                        const lightCard = Array.from(modalRoot.querySelectorAll('[class*="article"], [class*="card"], [class*="tier"]'))
                                            .find(el => /^\\s*light\\s*$/i.test((el.querySelector('h3, h4, [class*="title"]')?.textContent || '').trim()));
                                        if (lightCard) lightCard.click();
                                        const footerBtn = modalRoot.querySelector('button.modalUS__footer--button, .modal-footer button.btn-primary, button.button__primary');
                                        if (footerBtn && footerBtn.offsetParent !== null) {
                                            footerBtn.click();
                                            return 'continuar-modal';
                                        }
                                        return 'noop';
                                    }""")

                                def _click_continuar_paquete():
                                    """v2 layout: the button that actually advances the
                                    wizard from ida -> regreso is the primary CTA
                                    'Continuar paquete' (class mainPackageCard__button).
                                    The 'Elige vuelo de regreso' text exists but is a
                                    step label, not clickable. We pin to the specific
                                    class so we don't accidentally click the upsell
                                    modal's 'Continuar' button."""
                                    return page.evaluate("""() => {
                                        const candidates = Array.from(document.querySelectorAll(
                                            'button.mainPackageCard__button'
                                        ));
                                        const btn = candidates.find(b =>
                                            b.offsetParent !== null &&
                                            /continuar/i.test((b.textContent || '').trim())
                                        );
                                        if (btn) { btn.scrollIntoView({block:'center'}); btn.click(); return true; }
                                        return false;
                                    }""")

                                def _click_card_to_advance():
                                    """Legacy fallback: click the first flight card.
                                    On the old layout this committed the ida and
                                    auto-advanced. On v2 it usually opens a details
                                    modal but is kept as a last-resort attempt."""
                                    btn = (
                                        page.query_selector('article.flightCard')
                                        or page.query_selector('.itemRate.flight-list')
                                        or page.query_selector('[class*="itemRate"]')
                                        or page.query_selector('.ffflightGroup.schedule')
                                    )
                                    if btn and btn.is_visible():
                                        btn.click()
                                        return True
                                    return False

                                try:
                                    via_used = None
                                    sanity_msg = None

                                    # The picker auto-opens an "Añade beneficios" upsell
                                    # modal that, if left open, occludes the wizard step
                                    # transition. Dismiss it first.
                                    dismissed = _dismiss_benefits_modal()
                                    if dismissed:
                                        print(f"[TravelInn]   benefits modal: {dismissed}", flush=True)
                                        time.sleep(1)

                                    # NOTE on strategy ordering: the legacy Continuar/tab/
                                    # card-click strategies actually DESTROY the v2 page
                                    # state — clicking "Continuar paquete" navigates the
                                    # SPA away from the combo list and the article cards
                                    # disappear. That breaks the combo-iterate path below
                                    # because by then there's nothing to click. So we run
                                    # combo-iterate FIRST (works on v2 which is the only
                                    # layout in the wild as of 2026-05) and only fall
                                    # through to the legacy strategies if iterate
                                    # produced nothing.

                                    # Strategy 1 (v2 multi-vuelta enumeration) — primary
                                    # by intent, but currently DISABLED by default
                                    # because production runs proved the
                                    # SPA's @click handler ignores both
                                    # programmatic el.click() (untrusted)
                                    # and Playwright's locator.click() (trusted via
                                    # CDP). Every iteration read the same combo,
                                    # producing 1 unique vuelta after 12 clicks,
                                    # while adding ~40s per hotel of dead wait time
                                    # (~9 min per search). Until we find a click
                                    # path the SPA accepts (maybe an internal
                                    # input element or a JSON API), keep the loop
                                    # behind an env flag so we can experiment
                                    # without slowing the whole pipeline.
                                    enable_iterate = os.getenv("TRAVELINN_COMBO_ITERATE", "").strip().lower() in ("1", "true", "yes")
                                    MAX_CLICKS = 12
                                    TARGET_UNIQUE_VUELTAS = 8
                                    try:
                                        collected_vueltas = []
                                        seen_vuelta_keys = set()
                                        # SOURCE 1: the per-hotel detail panel's
                                        # vuelta (already extracted as
                                        # flight_details[1]). TravelInn picks this
                                        # as the recommended itinerary for the
                                        # hotel — often DIFFERENT from the
                                        # cheapest_combo's vuelta which optimizes
                                        # for price. Adding both gives the agent
                                        # 2 distinct vueltas without clicks.
                                        panel_legs = results[i].get("flight_details") or []
                                        panel_vuelta = next(
                                            (l for l in panel_legs
                                             if (l.get("direction") or "").startswith("vuelta")
                                             or (l.get("direction") or "").startswith("regreso")),
                                            None,
                                        )
                                        if panel_vuelta and panel_vuelta.get("departure_time"):
                                            pv = dict(panel_vuelta)
                                            pv["direction"] = "vuelta"
                                            pv["_source"] = "panel"
                                            # Mark this one as selected since it's
                                            # the panel's headline choice.
                                            pv["selected"] = True
                                            key = (pv.get("departure_time"), pv.get("arrival_time"), pv.get("airline") or "")
                                            seen_vuelta_keys.add(key)
                                            collected_vueltas.append(pv)
                                        # SOURCE 2: the cheapest_combo vuelta from
                                        # the mainPackageCard on /paquetes/vuelos.
                                        # Deduped against the panel vuelta — if
                                        # TravelInn picked the same vuelta for
                                        # both, only one entry ships.
                                        seed = results[i].get("cheapest_combo") or {}
                                        seed_text = seed.get("vuelta_text") or ""
                                        seed_synth = _parse_combo_leg_text(seed_text, "vuelta")
                                        if seed_synth:
                                            seed_synth["airline"] = seed.get("airline") or ""
                                            seed_synth["selected"] = not collected_vueltas
                                            # Carry the per-person combo price so the
                                            # frontend's handleUseFlight can compute a
                                            # delta when the agent swaps to a different
                                            # vuelta. Without this the vuelta options
                                            # render but selecting them doesn't move the
                                            # headline price.
                                            seed_pp = seed.get("price_per_person")
                                            if isinstance(seed_pp, (int, float)) and seed_pp > 0:
                                                seed_synth["package_price"] = float(seed_pp)
                                            key = (seed_synth.get("departure_time"), seed_synth.get("arrival_time"), seed_synth["airline"])
                                            if key not in seen_vuelta_keys:
                                                seen_vuelta_keys.add(key)
                                                collected_vueltas.append(seed_synth)
                                        n_cards = page.evaluate(
                                            "() => document.querySelectorAll('article.flightCard').length"
                                        ) or 0
                                        click_budget = min(int(n_cards), MAX_CLICKS) if enable_iterate else 0
                                        if enable_iterate:
                                            print(f"[TravelInn]   Enumerating up to {click_budget} ida combos for unique vueltas (target {TARGET_UNIQUE_VUELTAS})...", flush=True)
                                        else:
                                            print(f"[TravelInn]   Combo iterate disabled (TRAVELINN_COMBO_ITERATE=0). Shipping seed vuelta only.", flush=True)
                                        # Previously we clicked via page.evaluate
                                        # which invokes el.click() JS-side. Vue's
                                        # @click handler on these cards appears to
                                        # check event.isTrusted and ignore
                                        # programmatic clicks — the SPA never
                                        # re-binds the combo, so every iteration
                                        # read the same vuelta. We now use
                                        # Playwright's locator.click() which
                                        # synthesizes OS-level mouse events
                                        # (isTrusted=true). Skip the currently-
                                        # selected card (clicking it is a no-op
                                        # and wastes budget).
                                        card_locator = page.locator("article.flightCard")
                                        prev_combo_text = None
                                        if collected_vueltas:
                                            prev_combo_text = collected_vueltas[0].get("departure_time", "") + collected_vueltas[0].get("arrival_time", "")
                                        for idx in range(click_budget):
                                            if len(collected_vueltas) >= TARGET_UNIQUE_VUELTAS:
                                                break
                                            try:
                                                card = card_locator.nth(idx)
                                                # Skip the already-selected card —
                                                # `is-hidden` span carries "...- true"
                                                # on the SPA-selected leg. Cheap
                                                # signal to avoid a wasted click.
                                                marker = card.locator(".is-hidden").first
                                                marker_text = ""
                                                try:
                                                    marker_text = marker.text_content(timeout=500) or ""
                                                except Exception:
                                                    pass
                                                if marker_text.strip().endswith("- true"):
                                                    continue
                                                card.scroll_into_view_if_needed(timeout=2000)
                                                card.click(timeout=3000, force=True, no_wait_after=True)
                                            except Exception as click_err:
                                                print(f"[TravelInn]   combo-iterate click idx={idx} failed: {click_err}", flush=True)
                                                continue
                                            # Wait for the mainPackageCard combo
                                            # to actually swap before reading.
                                            # Watching the price-amount text flip
                                            # is a stronger signal than a fixed
                                            # sleep — if it doesn't flip in 3s,
                                            # this click didn't take.
                                            try:
                                                page.wait_for_function(
                                                    """(prev) => {
                                                        const el = document.querySelector('.mainPackageCard__price-amount');
                                                        const t = el ? (el.textContent || '').trim() : '';
                                                        return t && t !== prev;
                                                    }""",
                                                    arg=prev_combo_text or "",
                                                    timeout=3000,
                                                )
                                            except Exception:
                                                # No flip — the click likely
                                                # didn't take. Skip to the next.
                                                continue
                                            time.sleep(0.5)
                                            combo = _dom_extract_cheapest_combo(page)
                                            if not combo:
                                                continue
                                            prev_combo_text = (
                                                page.evaluate(
                                                    "() => (document.querySelector('.mainPackageCard__price-amount')?.textContent || '').trim()"
                                                ) or ""
                                            )
                                            vu_text = combo.get("vuelta_text") or ""
                                            vu = _parse_combo_leg_text(vu_text, "vuelta")
                                            if not vu:
                                                continue
                                            airline = combo.get("airline") or ""
                                            key = (vu.get("departure_time"), vu.get("arrival_time"), airline)
                                            if key in seen_vuelta_keys:
                                                continue
                                            seen_vuelta_keys.add(key)
                                            vu["airline"] = airline
                                            vu["_source"] = "combo-iterate"
                                            combo_pp = combo.get("price_per_person")
                                            if isinstance(combo_pp, (int, float)) and combo_pp > 0:
                                                vu["package_price"] = float(combo_pp)
                                            collected_vueltas.append(vu)
                                        if collected_vueltas:
                                            collected_vueltas[0]["selected"] = True
                                            regreso_flights = collected_vueltas
                                            via_used = "combo-iterate"
                                            print(f"[TravelInn]   Enumerated {len(collected_vueltas)} unique vueltas via combo iteration", flush=True)
                                    except Exception as iter_err:
                                        print(f"[TravelInn]   combo-iterate failed: {iter_err}", flush=True)

                                    # Strategy 2 (legacy v1): the "Elige vuelo de regreso"
                                    # tab/breadcrumb. Worked on the old layout, harmless
                                    # to try if combo-iterate produced nothing.
                                    if not regreso_flights:
                                        advanced = page.evaluate("""() => {
                                            const els = Array.from(document.querySelectorAll('a, button, [role="tab"], [role="button"], span, div, li'));
                                            const tab = els.find(el => /elige\\s+vuelo\\s+de\\s+regreso|^\\s*regreso\\s*$|vuelo de regreso/i.test((el.textContent || '').trim()) && el.children.length <= 3);
                                            if (tab) { tab.scrollIntoView({block:'center'}); tab.click(); return 'tab'; }
                                            return null;
                                        }""")
                                        if advanced == "tab":
                                            regreso_flights, sanity_msg = _wait_for_cards_then_extract()
                                            if regreso_flights:
                                                via_used = "tab"

                                    # Strategy 3 (legacy v1): click the first flight card.
                                    if not regreso_flights:
                                        if _click_card_to_advance():
                                            regreso_flights, sanity_msg = _wait_for_cards_then_extract()
                                            if regreso_flights:
                                                via_used = "card"
                                        elif not sanity_msg:
                                            sanity_msg = "no Continuar/tab/card advance affordance found"

                                    # Strategy 4 (last resort): just the seed cheapest_combo
                                    # vuelta. Only kicks in if the click iteration above
                                    # produced literally zero results AND the seed parser
                                    # rejected the text format (very rare). Keeps the
                                    # previous behavior so we never ship a hotel with
                                    # zero vueltas if the portal showed at least one combo.
                                    if not regreso_flights:
                                        combo_synth = results[i].get("cheapest_combo") or {}
                                        vuelta_text = combo_synth.get("vuelta_text") or ""
                                        synth = _parse_combo_leg_text(vuelta_text, "vuelta")
                                        if synth:
                                            synth["airline"] = combo_synth.get("airline") or ""
                                            synth["selected"] = True
                                            regreso_flights = [synth]
                                            via_used = "combo-synth"
                                            print(f"[TravelInn]   Synthesized 1 vuelta from cheapest_combo: {synth['departure_airport']}-{synth['arrival_airport']} {synth['departure_time']}-{synth['arrival_time']}", flush=True)

                                    if not regreso_flights:
                                        # Both strategies failed. Capture a richer
                                        # diagnostic so the next iteration has real
                                        # selectors to work with — beats guessing.
                                        # We dump visible buttons, headings, section
                                        # markers AND a tiny outerHTML peek of the
                                        # main content container.
                                        try:
                                            diag = page.evaluate("""() => {
                                                const trim = (s, n) => ((s || '').toString()).trim().slice(0, n);
                                                const isVisible = el => el.offsetParent !== null;
                                                const buttons = Array.from(document.querySelectorAll('button, a[role="button"], input[type="submit"], input[type="button"], [class*="btn"]'))
                                                    .filter(isVisible)
                                                    .filter(el => trim(el.textContent, 200).length > 0 && trim(el.textContent, 200).length < 60)
                                                    .slice(0, 20)
                                                    .map(el => ({
                                                        t: el.tagName.toLowerCase(),
                                                        c: trim(el.className?.toString?.(), 80),
                                                        x: trim(el.textContent, 60),
                                                    }));
                                                const headings = Array.from(document.querySelectorAll('h1, h2, h3, h4, [class*="title"], [class*="heading"]'))
                                                    .filter(isVisible)
                                                    .slice(0, 10)
                                                    .map(el => ({
                                                        t: el.tagName.toLowerCase(),
                                                        c: trim(el.className?.toString?.(), 60),
                                                        x: trim(el.textContent, 80),
                                                    }));
                                                // Section markers — anything that looks like a step indicator,
                                                // wizard nav, tab strip, or accordion header.
                                                const sections = Array.from(document.querySelectorAll('[role="tab"], [role="tablist"], .nav-item, .nav-tabs, [class*="wizard"], [class*="step"], [class*="breadcrumb"], [class*="stepper"], nav'))
                                                    .filter(isVisible)
                                                    .slice(0, 10)
                                                    .map(el => ({
                                                        t: el.tagName.toLowerCase(),
                                                        c: trim(el.className?.toString?.(), 80),
                                                        x: trim(el.textContent, 80),
                                                    }));
                                                // First-card structure: what does an article.flightCard look like?
                                                const firstCard = document.querySelector('article.flightCard, .ffflightGroup.schedule');
                                                const firstCardHtml = firstCard ? trim(firstCard.outerHTML, 800) : null;
                                                const cardClickables = firstCard
                                                    ? Array.from(firstCard.querySelectorAll('button, a, [role="button"], [class*="btn"]'))
                                                        .filter(isVisible)
                                                        .slice(0, 8)
                                                        .map(el => ({
                                                            t: el.tagName.toLowerCase(),
                                                            c: trim(el.className?.toString?.(), 80),
                                                            x: trim(el.textContent, 40),
                                                        }))
                                                    : [];
                                                return {
                                                    url: location.href,
                                                    title: document.title,
                                                    h: headings,
                                                    btns: buttons,
                                                    secs: sections,
                                                    cardClickables,
                                                    cardHtml: firstCardHtml,
                                                };
                                            }""")
                                            # Print as separate lines so Railway log
                                            # readers can grep without re-wrapping.
                                            print(f"[TravelInn]   regreso-advance failed: {sanity_msg}", flush=True)
                                            print(f"[TravelInn]   diag.url={diag.get('url')}", flush=True)
                                            print(f"[TravelInn]   diag.h={diag.get('h')}", flush=True)
                                            print(f"[TravelInn]   diag.btns={diag.get('btns')}", flush=True)
                                            print(f"[TravelInn]   diag.secs={diag.get('secs')}", flush=True)
                                            print(f"[TravelInn]   diag.cardClickables={diag.get('cardClickables')}", flush=True)
                                            print(f"[TravelInn]   diag.cardHtml={diag.get('cardHtml')}", flush=True)
                                        except Exception as diag_err:
                                            print(f"[TravelInn]   regreso-advance failed ({sanity_msg}); diag-capture errored: {diag_err}", flush=True)
                                        print(f"[TravelInn]   No tab or flight card to advance to regreso", flush=True)
                                    else:
                                        print(f"[TravelInn]   Regreso: {len(regreso_flights)} (DOM, via {via_used})", flush=True)
                                        page.go_back()
                                        time.sleep(1)
                                except Exception as e:
                                    print(f"[TravelInn]   Regreso error: {e}", flush=True)

                                # Combine ida + regreso
                                all_flights.extend(regreso_flights)
                                if all_flights:
                                    # Route-correct direction labels. The
                                    # "click first card to advance to vuelta
                                    # tab" trick sometimes silently fails
                                    # (UI changed) and we re-extract the same
                                    # MEX→CUN ida cards stamped vuelta. Route
                                    # is authoritative: arrival=dest → ida,
                                    # departure=dest → vuelta. Dedupe after
                                    # so the same leg never ships twice.
                                    dest_iata_for_correction = (
                                        _resolve_iata_code(destino).upper() if destino else ""
                                    )
                                    if dest_iata_for_correction:
                                        for f in all_flights:
                                            dep = (f.get("departure_airport") or "").upper()
                                            arr = (f.get("arrival_airport") or "").upper()
                                            if arr == dest_iata_for_correction:
                                                f["direction"] = "ida"
                                            elif dep == dest_iata_for_correction:
                                                f["direction"] = "vuelta"
                                        seen_legs = set()
                                        deduped = []
                                        for f in all_flights:
                                            key = (
                                                f.get("direction"),
                                                f.get("departure_airport"),
                                                f.get("arrival_airport"),
                                                f.get("departure_time"),
                                                f.get("arrival_time"),
                                                f.get("airline"),
                                            )
                                            if key in seen_legs:
                                                continue
                                            seen_legs.add(key)
                                            deduped.append(f)
                                        dropped = len(all_flights) - len(deduped)
                                        if dropped:
                                            print(f"[TravelInn]   route-correction dropped {dropped} duplicate leg(s)", flush=True)
                                        all_flights = deduped
                                    # Shared civil-hours filter: drop
                                    # redeyes and keep the top few
                                    # alternatives per direction close
                                    # to hotel check-in/out. Selected
                                    # leg is always preserved so the
                                    # agent still sees the portal's
                                    # default combo.
                                    from providers.flight_filter import filter_flight_options
                                    # 10 instead of 5 — agents wanted TravelInn
                                    # to show flight alternatives in the same
                                    # depth HotelDO does (HotelDO returns the
                                    # whole cluster, often 50+ legs). We can't
                                    # match that without scraping the full 46-
                                    # combo picker per hotel, but we can stop
                                    # the civil-hours filter from being the
                                    # bottleneck. 10 keeps Volaris/Aeromexico/
                                    # Viva alts visible across the morning and
                                    # afternoon windows without flooding the
                                    # banner.
                                    all_flights = filter_flight_options(all_flights, keep_per_direction=10)
                                    results[i]["all_flight_options"] = all_flights
                                    # Override flight_details (the headline pair the
                                    # dashboard renders) with the filter-promoted
                                    # selected pair. Without this the dashboard keeps
                                    # showing the per-hotel card panel's portal
                                    # default — usually the pre-dawn 6:03 vuelta —
                                    # even though we already paid the cost of
                                    # extracting the full alts pool and ranking it.
                                    selected_legs = [f for f in all_flights if f.get("selected")]
                                    ida_pick = next(
                                        (f for f in selected_legs if (f.get("direction") or "ida").startswith("ida")),
                                        None,
                                    ) or next(
                                        (f for f in all_flights if (f.get("direction") or "ida").startswith("ida")),
                                        None,
                                    )
                                    vu_pick = next(
                                        (f for f in selected_legs if (f.get("direction") or "").startswith("vuelta") or (f.get("direction") or "").startswith("regreso")),
                                        None,
                                    ) or next(
                                        (f for f in all_flights if (f.get("direction") or "").startswith("vuelta") or (f.get("direction") or "").startswith("regreso")),
                                        None,
                                    )
                                    new_flight_details = [x for x in (ida_pick, vu_pick) if x]
                                    # Only overwrite the headline pair when we have BOTH
                                    # ida AND vuelta from the second pass. Otherwise we'd
                                    # downgrade the per-hotel panel's already-good 2-leg
                                    # banner into a 1-leg ida-only — and the dashboard
                                    # would lose the vuelta entirely even though the panel
                                    # had it.
                                    if ida_pick and vu_pick:
                                        results[i]["flight_details"] = new_flight_details
                                    ida_count = len([f for f in all_flights if f.get("direction") == "ida"])
                                    reg_count = len([f for f in all_flights if f.get("direction") == "vuelta"])
                                    print(f"[TravelInn]   {hotel_name_short}: {ida_count} ida + {reg_count} regreso (civil-filtered)")
                                else:
                                    print(f"[TravelInn]   {hotel_name_short}: no flights")

                                # Navigate back to results, then RE-APPLY the filter.
                                # Both page.goto and page.go_back lose TravelInn's
                                # filter state, returning the unfiltered top-20 hotels
                                # by default ordering. We have to re-click the filter
                                # checkboxes after every iteration so cached card_ids
                                # for filtered hotels still resolve.
                                try:
                                    if "/paquetes/resultados" not in page.url:
                                        page.go_back(wait_until="networkidle", timeout=15000)
                                except Exception:
                                    pass
                                if "/paquetes/resultados" not in page.url:
                                    page.goto("https://res.priceagencies.com.mx/paquetes/resultados", wait_until="networkidle", timeout=30000)
                                time.sleep(1.5)
                                page.evaluate("() => { document.querySelectorAll('.modal-backdrop, .modal.show').forEach(e => e.remove()); document.body.classList.remove('modal-open'); document.body.style.overflow = 'auto'; }")
                                _apply_results_filters(page, target_stars=target_stars, meal_selector=meal_selector)

                            except Exception as e:
                                print(f"[TravelInn]   Flight error for {hotel_name_short}: {e}")

            if results and search_mode == "paquetes":
                try:   # the portal's own list completes the cards' (hotels the first page did not reach, board, rating); a failure leaves the cards' rows as they are
                    results = _tinn_complete_from_api(page, results, adultos + ninos, nights)
                except Exception as e:
                    print(f"[TravelInn] Completing from the list service failed: {e}")

            if read_exact and results and search_mode in ("hoteles", "paquetes"):
                # The exact commission of the hotels that came out in the three options (provider_results.with_exact_commission): the list page is still open, and each hotel is read in a page of its own.
                try:
                    results = read_exact(results, lambda name: _tinn_read_commission(page, name)) or results
                except Exception as e:
                    print(f"[TravelInn] Reading the exact commissions failed: {e}")

        except Exception as e:
            print(f"[TravelInn] Error: {e}")
            errors.append(str(e))
            try:
                page.screenshot(path="static/debug_travelinn.png")
            except:
                pass
        finally:
            browser.close()

    # Post-scrape filtering — stars are now handled by portal filter above
    tipo = (quote_request.get("tipo") or "").lower()

    if results:
        filtered = results

        # Filter by meal plan if requested
        if "todo incluido" in tipo or "all inclusive" in tipo:
            # Filter hotels that have todo incluido rooms
            ai_filtered = [r for r in filtered if r.get("board") == "Todo Incluido"
                          or any("todo incluido" in (rm.get("board") or "").lower() for rm in r.get("rooms", []))]
            if ai_filtered:
                filtered = ai_filtered
                # Also filter rooms within each hotel to only show todo incluido options
                for hotel in filtered:
                    ti_rooms = [rm for rm in hotel.get("rooms", []) if "todo incluido" in (rm.get("board") or "").lower()]
                    if ti_rooms:
                        hotel["rooms"] = ti_rooms
        elif "desayuno" in tipo or "breakfast" in tipo:
            # Prefer hotels/rooms with breakfast
            for hotel in filtered:
                bk_rooms = [rm for rm in hotel.get("rooms", []) if "desayuno" in (rm.get("board") or "").lower()]
                if bk_rooms:
                    hotel["rooms"] = bk_rooms
        elif "solo hospedaje" in tipo or "solo hotel" in tipo or "sin alimentos" in tipo:
            # Prefer rooms without meals (cheapest)
            for hotel in filtered:
                basic_rooms = [rm for rm in hotel.get("rooms", [])
                              if any(x in (rm.get("board") or "").lower() for x in ["sin alimento", "solo hab", "solo hosp", "room only"])]
                if basic_rooms:
                    hotel["rooms"] = basic_rooms

        results = filtered

    # For each hotel, pick the best room: cheapest with free cancellation
    # Unless client specified preferences
    preferencias = (quote_request.get("preferencias") or "").lower()
    for hotel in results:
        rooms = hotel.get("rooms", [])
        if len(rooms) <= 1:
            continue

        # If client has preferences, use AI to pick the best match
        if preferencias:
            hotel["recommended_room"] = _ai_pick_room(rooms, preferencias)
        else:
            # Default: cheapest room with free cancellation
            free_cancel = [r for r in rooms if "gratis" in (r.get("cancellation") or "").lower() or "free" in (r.get("cancellation") or "").lower()]
            if free_cancel:
                # Sort by price, pick cheapest free-cancel
                free_cancel.sort(key=lambda r: r.get("price_total", 0))
                hotel["recommended_room"] = free_cancel[0]
            else:
                # No free cancellation available, pick cheapest
                rooms_sorted = sorted(rooms, key=lambda r: r.get("price_total", 0))
                hotel["recommended_room"] = rooms_sorted[0]

    results.sort(key=lambda x: x.get("price_per_night", 0))
    elapsed = time.time() - t_start
    print(f"[TravelInn] Done: {len(results)} results, {len(errors)} errors in {elapsed:.0f}s")

    return {"results": results, "errors": errors, "source": "travelinn", "search_time_seconds": round(elapsed, 1), "meal_filter_applied": MEAL_APPLIED["v"]}


def _ai_extract_hotel_list(page, screenshot_path):
    """Use Claude vision to extract hotel list from results page screenshot."""
    import anthropic
    import base64

    with open(screenshot_path, "rb") as f:
        img_data = base64.standard_b64encode(f.read()).decode("utf-8")

    client = anthropic.Anthropic()
    resp = client.messages.create(
        model="claude-haiku-4-5-20251001",
        max_tokens=2000,
        messages=[{
            "role": "user",
            "content": [
                {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": img_data}},
                {"type": "text", "text": """Extract all visible hotels from this travel agency search results page.
For each hotel return a JSON object with:
- hotel_name: full name
- stars: number (1-5)
- zone: location/zone
- price_per_night: number (MXN, no symbols)
- price_total: total price number (MXN)
- board: meal plan if visible (e.g. "Todo Incluido" or "")
- refundable: true if "Cancelación GRATIS" visible, false otherwise
- discount: discount percentage if shown (e.g. "31%") or ""

Return ONLY a JSON array, no other text. Example:
[{"hotel_name":"Hotel X","stars":5,"zone":"Cancún","price_per_night":6981,"price_total":48864,"board":"Todo Incluido","refundable":true,"discount":"31%"}]"""}
            ]
        }]
    )

    try:
        import json
        text = resp.content[0].text.strip()
        # Find JSON array in response
        start = text.index("[")
        end = text.rindex("]") + 1
        hotels = json.loads(text[start:end])
        print(f"[TravelInn AI] Extracted {len(hotels)} hotels from results page")
        return hotels
    except Exception as e:
        print(f"[TravelInn AI] Failed to parse hotel list: {e}")
        return []


def _ai_extract_rooms(screenshot_path, hotel_name):
    """Use Claude vision to extract room types and prices from hotel detail page."""
    import anthropic
    import base64

    with open(screenshot_path, "rb") as f:
        img_data = base64.standard_b64encode(f.read()).decode("utf-8")

    client = anthropic.Anthropic()
    resp = client.messages.create(
        model="claude-haiku-4-5-20251001",
        max_tokens=2000,
        messages=[{
            "role": "user",
            "content": [
                {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": img_data}},
                {"type": "text", "text": f"""This is the room details panel for "{hotel_name}".
Extract ONLY the room types for THIS hotel. The page may show other hotels nearby — IGNORE them.
Room types are things like "Estándar", "Suite", "Junior Suite", "Deluxe", "Superior", "Double", "Club", etc.
If an entry looks like a hotel name (contains "Hotel", "Resort", "Cancún", "Palace", etc.) it is NOT a room — skip it.

For each room return a JSON object with:
- room_type: room name only (e.g. "Estándar 2 camas", "Crown Club", "Suite")
- board: meal plan (e.g. "Todo incluido", "Desayuno", "Solo habitación")
- price_total: total price in MXN (number only)
- cancellation: cancellation policy text (e.g. "Cancelación GRATIS", "Aplican cargos")
- badge: category badge if visible (e.g. "Gold", "Elite") or ""

Return ONLY a JSON array. Example:
[{{"room_type":"Estándar 2 camas","board":"Todo incluido","price_total":39912,"cancellation":"Aplican cargos","badge":"Gold"}}]"""}
            ]
        }]
    )

    try:
        import json
        text = resp.content[0].text.strip()
        start = text.index("[")
        end = text.rindex("]") + 1
        rooms = json.loads(text[start:end])
        # Filter out entries that look like hotel names rather than room types
        import re
        hotel_keywords = re.compile(r'(hotel|resort|cancun|cancún|palace|oasis|inn|beach|arenas|occidental|riu |breathless|secrets|dreams|hilton|hyatt|fiesta americana|hard rock|park royal|sls |canopy|presidente|paradisus)', re.IGNORECASE)
        filtered = [r for r in rooms if not hotel_keywords.search(r.get("room_type", ""))]
        if filtered:
            removed = len(rooms) - len(filtered)
            if removed > 0:
                print(f"[TravelInn AI] Filtered out {removed} bogus room entries for {hotel_name}")
            rooms = filtered
        print(f"[TravelInn AI] Extracted {len(rooms)} rooms for {hotel_name}")
        return rooms
    except Exception as e:
        print(f"[TravelInn AI] Failed to parse rooms for {hotel_name}: {e}")
        return []


def _ai_pick_room(rooms, preferences):
    """Use AI to pick the best room based on client preferences."""
    import anthropic
    import json

    rooms_text = json.dumps(rooms, ensure_ascii=False, indent=2)
    client = anthropic.Anthropic()
    try:
        resp = client.messages.create(
            model="claude-haiku-4-5-20251001",
            max_tokens=500,
            messages=[{"role": "user", "content": f"""Given these hotel room options:
{rooms_text}

The client's preferences are: "{preferences}"

Pick the single best room that matches their preferences. Prefer free cancellation when possible.
Return ONLY the JSON object of the chosen room, nothing else."""}]
        )
        text = resp.content[0].text.strip()
        start = text.index("{")
        end = text.rindex("}") + 1
        return json.loads(text[start:end])
    except Exception as e:
        print(f"[TravelInn AI] Room pick error: {e}")
        # Fallback: cheapest with free cancel
        free = [r for r in rooms if "gratis" in (r.get("cancellation") or "").lower()]
        if free:
            return sorted(free, key=lambda r: r.get("price_total", 0))[0]
        return sorted(rooms, key=lambda r: r.get("price_total", 0))[0]


def _ai_extract_package_flights(screenshot_path, hotel_name):
    """Use Claude vision to extract flight details from a Paquetes detail tab."""
    import anthropic
    import base64

    with open(screenshot_path, "rb") as f:
        img_data = base64.standard_b64encode(f.read()).decode("utf-8")

    client = anthropic.Anthropic()
    resp = client.messages.create(
        model="claude-sonnet-4-6",
        max_tokens=2000,
        messages=[{
            "role": "user",
            "content": [
                {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": img_data}},
                {"type": "text", "text": f"""This shows flight options for the travel package "{hotel_name}".
Extract ALL visible flight rows. Read CAREFULLY — each row has:
- An airline logo on the left (e.g. Aeromexico logo is a blue eagle, Volaris is purple, VivaAerobus is orange/red, United has a blue globe, American Airlines has a red/blue eagle)
- Departure and arrival times (e.g. "21:05" to "00:10")
- Airport codes and stops (e.g. "MEX - CUN", "Sin escalas" or "2 escalas")
- A price on the right side in MXN

Look at the page header to determine if these are "Vuelo de ida" or "Elige vuelo de regreso" flights.

For each flight return a JSON object with:
- direction: "ida" or "vuelta" (check the page title/header)
- airline: airline name — read the logo carefully. Common airlines: Aeromexico, Volaris, VivaAerobus, United Airlines, American Airlines, Delta, Spirit, Frontier, JetBlue
- departure_time: (e.g. "21:05")
- arrival_time: (e.g. "00:10")
- duration: if shown (e.g. "2h 5m")
- stops: number (0 for "Sin escalas"/"Directo", 1 for "1 escala", 2 for "2 escalas")
- departure_airport: 3-letter code (e.g. "MEX")
- arrival_airport: 3-letter code (e.g. "CUN")
- package_price: the price number shown on the right, MXN, numbers only (e.g. 28728)

Return ONLY a JSON array. Do NOT include entries you cannot read clearly."""}
            ]
        }]
    )

    try:
        import json
        text = resp.content[0].text.strip()
        start = text.index("[")
        end = text.rindex("]") + 1
        flights = json.loads(text[start:end])
        # Filter out garbage entries
        clean = []
        for f in flights:
            airline = (f.get("airline") or "").lower()
            if any(bad in airline for bad in ["unknown", "not clearly", "not visible", "?", "n/a", "unclear"]):
                continue
            if not f.get("departure_time"):
                continue
            clean.append(f)
        return clean
    except Exception as e:
        print(f"[TravelInn AI] Failed to parse package flights: {e}")
        return []


# ═══════════════════════════════════════════════════════════════
# DOM-based extraction (faster, more accurate than AI vision)
# ═══════════════════════════════════════════════════════════════

AIRLINE_CODES = {
    'VB': 'VivaAerobus', 'Y4': 'Volaris', 'AM': 'Aeromexico',
    '4O': 'Interjet', 'VW': 'Aeromar', 'NK': 'Spirit',
    'UA': 'United Airlines', 'AA': 'American Airlines', 'DL': 'Delta',
    'WS': 'WestJet', 'AC': 'Air Canada', 'B6': 'JetBlue',
    'F9': 'Frontier', 'WN': 'Southwest',
}


def _dom_extract_rooms(panel):
    """Extract room data from DOM instead of AI vision. Panel is a .content-info-hotel element."""
    import re
    rooms = panel.evaluate("""(el) => {
        const roomEls = el.querySelectorAll('.list-rooms');
        const results = [];
        roomEls.forEach(room => {
            const nameEl = room.querySelector('.name-room');
            const mealEl = room.querySelector('.plan-food .meal-I, .plan-food .meal-BB, .plan-food .meal-RO, .plan-food span[class*="meal"]');
            const priceEl = room.querySelector('.tot-mainRate');
            const badgeEl = room.querySelector('[class*="category__"]');
            const cancelEl = room.querySelector('.badge-free-cancel, [class*="free-cancel"]');
            if (!nameEl || !priceEl) return;
            const priceText = priceEl.textContent.replace(/[^0-9.]/g, '');
            results.push({
                room_type: nameEl.textContent.trim(),
                board: mealEl ? mealEl.textContent.trim() : '',
                price_total: parseFloat(priceText) || 0,
                cancellation: cancelEl ? 'Cancelación GRATIS' : '',
                badge: badgeEl ? badgeEl.textContent.trim() : ''
            });
        });
        return results;
    }""")
    return rooms


def _dom_extract_flights_v2(page, direction="ida"):
    """Extract flights from the NEW TravelInn /paquetes/vuelos layout
    that uses .ffflightGroup.schedule blocks instead of article.flightCard.

    Sometime in late 2026 TravelInn rebuilt the alternative-flights page
    away from <article class="flightCard"> markup. The new layout still
    has flight data but under different class names. This function reads
    that new structure. Used as a fallback by _dom_extract_flights_from_cards
    when the article-based selector returns nothing.
    """
    flights = page.evaluate("""() => {
        const results = [];
        // Each .ffflightGroup.schedule represents one flight leg.
        // Inside it: airline name, "Sale:HH:MMhrs Terminal X", "Llega:HH:MMhrs",
        // duration, "Vuelo NNN", "Aeronave XXX", and "sin escalas"/"X escalas".
        document.querySelectorAll('.ffflightGroup.schedule').forEach(schedule => {
            // Walk up to the rate card to grab the package price.
            const card = schedule.closest('.itemRate.flight-list, [class*="itemRate"]');
            let packagePrice = 0;
            if (card) {
                const priceText = card.innerText || '';
                const m = priceText.match(/\\$\\s*([\\d,]+)/);
                if (m) packagePrice = parseInt(m[1].replace(/,/g, ''), 10) || 0;
            }

            const text = (schedule.innerText || '').replace(/\\s+/g, ' ').trim();

            // Airline = first word(s) before "Sale:"
            const airlineMatch = text.match(/^(.+?)\\s+Sale:/);
            const airline = airlineMatch ? airlineMatch[1].trim() : '';

            // Times
            const depMatch = text.match(/Sale:\\s*(\\d{1,2}:\\d{2})/);
            const arrMatch = text.match(/Llega:\\s*(\\d{1,2}:\\d{2})/);
            const depTime = depMatch ? depMatch[1] : '';
            const arrTime = arrMatch ? arrMatch[1] : '';

            // Stops — "sin escalas" / "directo" / "N escalas"
            const lowText = text.toLowerCase();
            const isDirect = lowText.includes('sin escala') || lowText.includes('directo');
            const stopsMatch = lowText.match(/(\\d+)\\s*escala/);
            const stops = isDirect ? 0 : (stopsMatch ? parseInt(stopsMatch[1], 10) : 0);

            // Flight number (e.g. "Vuelo 536")
            const flightNumEl = schedule.querySelector('.number-flight');
            const flightNum = flightNumEl
                ? flightNumEl.textContent.replace(/[^0-9]/g, '')
                : '';

            // Duration (e.g. "2 hrs 33 min")
            const durMatch = text.match(/(\\d+\\s*hrs?\\s*\\d*\\s*min?)/);
            const duration = durMatch ? durMatch[1] : '';

            // Skip if essential data missing.
            if (!depTime || !arrTime || !airline) return;

            results.push({
                airline: airline,
                departure_time: depTime,
                arrival_time: arrTime,
                departure_airport: '',  // not exposed in the schedule block
                arrival_airport: '',
                route: '',
                stops: stops,
                duration: duration,
                flight_number: flightNum,
                package_price: packagePrice,
            });
        });

        // Dedup: same airline + departure_time + flight_number = same flight.
        const seen = new Set();
        const unique = [];
        for (const f of results) {
            const key = f.airline + '|' + f.departure_time + '|' + f.flight_number;
            if (seen.has(key)) continue;
            seen.add(key);
            unique.push(f);
        }
        return unique;
    }""")

    for f in flights:
        f["direction"] = direction
    return flights


def _apply_results_filters(page, target_stars=0, meal_selector=None):
    """Re-apply the star + meal-plan filters on the results page.

    Called after each second-pass iteration's navigation back, because
    page.go_back() / page.goto on TravelInn lose the filter state and
    return an unfiltered top-20 hotels list. Without re-application,
    cached card_ids for hotels not in the unfiltered top-20 fail to
    resolve and those hotels get skipped.

    Quieter than the initial filter application — assumes the filter
    DOM is the same as before, no diagnostic dumps.
    """
    if target_stars and target_stars > 0:
        clicked = False
        for s in range(target_stars, 6):
            for sel in [
                f'label:has(i.icon-{s}-star)',
                f'i.icon-{s}-star',
                f'label:has(.icon-{s}-star)',
            ]:
                try:
                    el = page.query_selector(sel)
                    if el and el.is_visible():
                        el.click()
                        clicked = True
                        time.sleep(0.4)
                        break
                except Exception:
                    pass
        if clicked:
            time.sleep(2)

    if meal_selector:
        try:
            label = page.query_selector(f'label[for="{meal_selector[1:]}"]')
            cb = label or page.query_selector(meal_selector)
            if cb and cb.is_visible():
                cb.click()
                time.sleep(2)
        except Exception:
            pass


def _scroll_results_until_loaded(page, expected_min=10, max_attempts=30):
    """Scroll the results page until target hotels are in the DOM.

    TravelInn lazy-loads hotel cards: initially only ~20 are rendered,
    more stream in as the user scrolls. The second-pass flight loop
    iterates over a cached list of card IDs from the first scrape, so
    any card not yet loaded returns 'no_card' and gets skipped.

    Two complications make this trickier:
    1. After page.go_back() the filter state is lost; the page now
       shows a DIFFERENT set of 20 hotels by default ordering. The
       4 hotels we want may live further down in this unfiltered list.
    2. Lazy-loading on TravelInn requires real scroll events, not just
       window.scrollTo — scrolling the inner list container helps.

    Strategy: scroll repeatedly, polling .card-hotel count, until it
    reaches expected_min OR stops growing for 3 attempts (we've hit
    the bottom of the list).
    """
    last_count = 0
    stable_for = 0
    for attempt in range(max_attempts):
        count = page.evaluate("() => document.querySelectorAll('.card-hotel').length")
        if count >= expected_min:
            return count
        if count == last_count:
            stable_for += 1
            if stable_for >= 3:
                return count
        else:
            stable_for = 0
        last_count = count
        # Scroll both the window AND any list containers TravelInn might use
        page.evaluate("""() => {
            window.scrollTo(0, document.body.scrollHeight);
            // Also try scrolling specific result list containers
            const containers = document.querySelectorAll('.results, .hotel-list, [class*="result-list"], main');
            for (const c of containers) {
                if (c.scrollHeight > c.clientHeight) {
                    c.scrollTop = c.scrollHeight;
                }
            }
        }""")
        try:
            page.wait_for_load_state("networkidle", timeout=3000)
        except Exception:
            pass
        time.sleep(0.7)
    return last_count


def _dom_extract_cheapest_combo(page):
    """Read the 'Paquete más económico' card on the Cambiar vuelo
    screen and return a dict with the suggested combo's per-person
    price, airline, room, meal plan, and ida/vuelta texts.

    The card is rendered by TravelInn at the top of the flight picker
    as section.mainPackageCard. It represents the optimal flight pair
    for the current room selection — i.e. the answer to "if you don't
    want to think about flights, here's the best one." Identical on
    both ida and vuelta screens, so caller should invoke once per
    hotel.

    Returns None if the card isn't present (e.g. layout changed).
    """
    try:
        return page.evaluate("""() => {
            const card = document.querySelector('.mainPackageCard');
            if (!card) return null;

            const priceEl = card.querySelector('.mainPackageCard__price-amount');
            const airlineEl = card.querySelector('.mainPackageCard__airline-name');
            const resTexts = card.querySelectorAll(
                '.mainPackageCard__reservation-details .mpcAmenity__amenityText'
            );
            const flightTexts = card.querySelectorAll(
                '.mainPackageCard__section-flight .mpcAmenity__amenityText'
            );

            // reservation-details order: Entrada date, Salida date,
            // Habitación, Plan de alimentos
            const room = resTexts.length >= 3 ? resTexts[2].textContent.trim() : '';
            const meal = resTexts.length >= 4 ? resTexts[3].textContent.trim() : '';

            const idaText = flightTexts.length >= 1 ? flightTexts[0].textContent.replace(/\\s+/g, ' ').trim() : '';
            const vueltaText = flightTexts.length >= 2 ? flightTexts[1].textContent.replace(/\\s+/g, ' ').trim() : '';

            let pricePerPerson = 0;
            if (priceEl) {
                const m = priceEl.textContent.match(/[\\d,]+/);
                if (m) pricePerPerson = parseInt(m[0].replace(/,/g, ''), 10) || 0;
            }

            // Extract fare brand from window.__params
            let fareBrand = '';
            let baggage = '';
            try {
                const params = window.__params || {};
                const fd = params.defaultFlight ? JSON.parse(params.defaultFlight || params.flightDetails || '{}') : {};
                const depFare = (fd.departure || {}).fare || '';
                const retFare = (fd.returning || {}).fare || '';
                fareBrand = depFare || retFare || '';
            } catch(e) {}

            // Map fare brand to baggage
            const fareMap = {
                'LIGHT': 'Solo bolso personal (sin equipaje documentado)',
                'CLASSIC': 'Bolso personal + equipaje de mano (10kg)',
                'PREMIER': 'Bolso personal + equipaje de mano + 1 maleta documentada (25kg)',
                'ZERO': 'Solo bolso personal (sin carry-on ni documentado)',
                'BASIC': 'Bolso personal + equipaje de mano',
                'REGULAR': 'Bolso personal + equipaje de mano + 1 maleta documentada (25kg)',
                'SMART': 'Bolso personal + equipaje de mano + 1 maleta documentada (25kg)',
                'FULL': 'Todo incluido: carry-on + 2 maletas documentadas',
            };
            baggage = fareMap[fareBrand.toUpperCase()] || fareBrand || '';

            return {
                price_per_person: pricePerPerson,
                airline: airlineEl ? airlineEl.textContent.trim() : '',
                room_type: room,
                meal_plan: meal,
                ida_text: idaText,
                vuelta_text: vueltaText,
                fare_brand: fareBrand,
                baggage: baggage,
            };
        }""")
    except Exception as e:
        print(f"[TravelInn]   cheapest_combo extract error: {e}", flush=True)
        return None


def _dom_extract_flights_from_cards(page, direction="ida"):
    """Extract all flight options from the 'Cambiar vuelo' page DOM.

    Three-layer extraction with automatic fallback:
    1. Legacy article.flightCard layout (original TravelInn DOM)
    2. Newer .ffflightGroup.schedule layout (v2, post-migration)
    3. AI vision via Claude (screenshot → structured JSON) — last
       resort when TravelInn changes their DOM and both CSS-based
       extractors return nothing.

    The vision fallback is slower (~5s) and costs ~$2 MXN per call
    but works regardless of DOM structure changes.
    """
    import re

    # First try: legacy article-based layout
    legacy_count = page.evaluate("() => document.querySelectorAll('article.flightCard').length")
    if not legacy_count:
        v2_flights = _dom_extract_flights_v2(page, direction=direction)
        print(f"[TravelInn]   _dom_extract: legacy=0, v2={len(v2_flights)}", flush=True)
        if not v2_flights:
            # Both DOM extractors failed — fall back to AI vision.
            print(f"[TravelInn]   DOM extraction returned 0 flights, trying AI vision fallback...", flush=True)
            try:
                screenshot_path = f"static/vision_fallback_{direction}_{int(time.time())}.png"
                page.screenshot(path=screenshot_path, full_page=True)
                vision_flights = _ai_extract_package_flights(screenshot_path, "")
                for f in vision_flights:
                    if not f.get("direction"):
                        f["direction"] = direction
                print(f"[TravelInn]   AI vision fallback: {len(vision_flights)} flights", flush=True)
                # Clean up screenshot
                try:
                    os.remove(screenshot_path)
                except Exception:
                    pass
                return vision_flights
            except Exception as e:
                print(f"[TravelInn]   AI vision fallback error: {e}", flush=True)
                return []
        return v2_flights

    flights = page.evaluate("""() => {
        const cards = document.querySelectorAll('article.flightCard');
        const results = [];
        const seen = new Set();
        cards.forEach(card => {
            // Airline from figcaption or logo
            const caption = card.querySelector('.flightCard__logo figcaption');
            let airline = caption ? caption.textContent.trim() : '';
            if (!airline) {
                const img = card.querySelector('.flightCard__logo img');
                if (img) {
                    const src = img.getAttribute('src') || '';
                    const m = src.match(/airlines-logos\\/([A-Z0-9]+)\\./);
                    if (m) airline = m[1];
                }
            }

            // Times
            const times = card.querySelectorAll('.flightCard__times time');
            const depTime = times[0] ? times[0].textContent.trim() : '';
            const arrTime = times[1] ? times[1].textContent.trim() : '';

            // Airports
            const airports = card.querySelectorAll('.flightCard__airports > span');
            const depAirport = airports[0] ? airports[0].textContent.trim() : '';
            const arrAirport = airports[1] ? airports[1].textContent.trim() : '';

            // Stops
            const stopsEl = card.querySelector('.flightCard__stops');
            const stopsText = stopsEl ? stopsEl.textContent.trim().toLowerCase() : '';
            const isDirect = stopsText.includes('sin escala') || stopsText.includes('directo');
            const stopsMatch = stopsText.match(/(\\d+)/);
            const stops = isDirect ? 0 : (stopsMatch ? parseInt(stopsMatch[1]) : 0);

            // Duration
            const durEl = card.querySelector('.flightCard__duration--text');
            const duration = durEl ? durEl.textContent.trim().split('\\n')[0].trim() : '';

            // Price
            const priceEl = card.querySelector('.flightCard__price--value');
            const priceText = priceEl ? priceEl.textContent.replace(/[^0-9]/g, '') : '0';

            const key = airline + depTime + priceText;
            if (seen.has(key) || !depTime) return;
            seen.add(key);

            results.push({
                airline: airline,
                departure_time: depTime,
                arrival_time: arrTime,
                departure_airport: depAirport,
                arrival_airport: arrAirport,
                route: depAirport + ' - ' + arrAirport,
                stops: stops,
                duration: duration,
                package_price: parseInt(priceText) || 0
            });
        });
        return results;
    }""")

    for f in flights:
        f["direction"] = direction
    return flights


# --- flight-only search (2026-10-30, read from the live portal): the page lists the OUTBOUND flights, each with the price of the round trip per person with its cheapest return; choosing one opens a
# dialog of fares (Zero / Basica / Plus: luggage, changes, the extra per person) and «Continuar» shows the RETURN flights, each with the extra over that price («+ $ 245 MXN») and the round-trip total.
# So a complete round trip is an outbound plus one of ITS returns. Reading every outbound's returns would be 48 round trips of the page: the cheapest few outbound flights (and the cheapest one that arrives
# by 14:00, Gisela's rule) are read, each with ALL its returns.

TINN_FLIGHT_CARDS_JS = """() => Array.from(document.querySelectorAll('article.flightCard')).map((card, index) => {
    const t = (sel) => { const e = card.querySelector(sel); return e ? e.textContent.trim() : ''; };
    const times = Array.from(card.querySelectorAll('.flightCard__times time')).map(e => e.textContent.trim());
    const airports = Array.from(card.querySelectorAll('.flightCard__airports > span')).filter(e => !e.classList.contains('is-hidden')).map(e => e.textContent.trim());
    const text = card.innerText.replace(/\\s+/g, ' ');
    return { index, airline: t('.flightCard__logo figcaption') || t('.flightCard__airline'), depart: times[0] || '', arrive: times[1] || '', from: airports[0] || '', to: airports[1] || '',
             stops_text: t('.flightCard__stops'), duration: t('.flightCard__duration--text').split('\\n')[0].trim(), text };
})"""


def _tinn_money(text, pattern):
    import re
    m = re.search(pattern, text or "")
    return float(m.group(1).replace(",", "")) if m else None


def _tinn_parse_card(raw):
    """One flight card of the page as a leg, with the round-trip price per person (and the extra over the cheapest return, on the return page), or None when it is not a flight."""
    import re
    text = raw.get("text") or ""
    total = _tinn_money(text, r"\$\s*([\d,]+)\s*MXN\s*Vuelo redondo")
    if not total or not raw.get("depart") or not raw.get("arrive") or not re.fullmatch(r"[A-Z]{3}", raw.get("from") or "") or not re.fullmatch(r"[A-Z]{3}", raw.get("to") or ""):
        return None
    stops_text = (raw.get("stops_text") or "").lower()
    stops = 0 if "sin escala" in stops_text or "directo" in stops_text else int((re.search(r"(\d+)", stops_text) or [0, 1])[1])
    days = re.search(r"\+\s*(\d)\b(?!\s*\$)", text.split("Detalles")[0])
    return {"index": raw["index"], "airline": raw.get("airline") or "", "departure_time": raw["depart"], "arrival_time": raw["arrive"], "departure_airport": raw["from"], "arrival_airport": raw["to"],
            "stops": stops, "days_later": int(days.group(1)) if days else 0, "duration": raw.get("duration") or "", "round_trip_pp": total,
            "extra_pp": _tinn_money(text, r"\+\s*\$\s*([\d,]+)\s*MXN")}


def _tinn_read_cards(page):
    return [c for c in (_tinn_parse_card(r) for r in page.evaluate(TINN_FLIGHT_CARDS_JS)) if c]


def _tinn_wait_prices(page, seconds=60):
    for _ in range(seconds // 2):
        if page.evaluate("() => Array.from(document.querySelectorAll('article.flightCard')).some(c => /MXN/.test(c.innerText))"):
            return True
        time.sleep(2)
    return False


def _tinn_pick_outbound(outbound, how_many=4):
    """The outbound flights whose returns are read: the cheapest few and the cheapest that arrives by 14:00 (Gisela's rule), each flight once."""
    ranked = sorted(outbound, key=lambda c: (c["round_trip_pp"], c["departure_time"]))
    picked = ranked[:how_many - 1]
    early = next((c for c in ranked if not c["days_later"] and c["arrival_time"] <= "14:00" and c not in picked), None)
    return picked + ([early] if early else ranked[how_many - 1:how_many])


def _tinn_fares(page):
    """The fares dialog that opens when an outbound flight is chosen: name, what it includes, extra per person (parsed by `staff_bot_v2.travelinn_fares`, which has the wording of each airline). The dialog is
    `.modalUS__container` (it was `modalGC__section--container` before: the old selector read nothing on 2026-11-03). Text only; [] when the dialog is not there."""
    from staff_bot_v2 import travelinn_fares
    body = page.evaluate("() => { const m = document.querySelector('.modalUS__container') || document.querySelector('[class*=modalGC__section--container]'); return m ? m.innerText : ''; }")
    return travelinn_fares.parse(body)


def _tinn_commission_pct(text):
    """The percentage the reservation page says the agency earns on the HOTEL («Revisa el pago de comisiones … (15.00%) $3,000.00»): the first one of the block, which is the hotel's row (a package's flight row, 0 %, comes
    after). None when the block is not in the text."""
    import re
    block = text.split("Revisa el pago de comisiones", 1)
    m = re.search(r"\((\d+(?:[.,]\d+)?)\s*%\)", block[1]) if len(block) == 2 else None
    return float(m.group(1).replace(",", ".")) if m else None


TINN_PHOTOS_JS = r"""() => Array.from(document.images).filter((i) => i.naturalWidth >= 300 && /img\.cdnpth\.com\/media\//.test(i.currentSrc || i.src)).map((i) => i.currentSrc || i.src)"""


def _tinn_photos(detail, main_photo):
    """The photos of a hotel (or package) of Travel Inn: the card's own picture (the only one the list carries) and the pictures of the rooms on the hotel's page (read on 2026-11-03: there is no gallery in the page
    before it is opened). Addresses only; `staff_bot_v2.photo_collage` checks and sizes them. Never raises."""
    photos = [main_photo] if main_photo else []
    try:
        for _ in range(6):
            found = [src for src in detail.evaluate(TINN_PHOTOS_JS) if src not in photos]
            if found:
                photos += found
                break
            time.sleep(1.5)
    except Exception:
        pass
    return photos[:5]


def _tinn_read_commission(page, hotel_name):
    """The exact commission of a hotel of the results list: its page opens in a new tab, «Reservar ahora» of its first rate leads to the reservation details (read on 2026-10-30; nothing is paid or confirmed there: the
    next step, «Continuar reservación», is never pressed), and the commission block, which is in the DOM but not visible, gives the percentage. The same for every rate of the hotel. `{"commission_pct": p}` or None."""
    link = None
    package_href = None
    main_photo = None
    for card in page.query_selector_all("article.hotelCard, .hotel-item"):
        name = card.query_selector(".hotelCard__name-link .ds-link__content, .hotelCard__name-link, .hotNam a, .hotNam, h2 a")
        if name and name.inner_text().strip() == hotel_name:
            picture = card.query_selector(".hotelCard__carousel--slide img")
            main_photo = picture.get_attribute("src") if picture else None
            link = next((a for a in card.query_selector_all("a, button") if (a.inner_text() or "").strip().lower() == "ver hotel"), None)
            if link is None:   # a package's card: «Elegir» leads to the package's rooms (same address in the same tab: it is opened in a tab of its own)
                anchor = card.query_selector("a[href^='/paquete/']")
                package_href = anchor.get_attribute("href") if anchor else None
            break
    if package_href is None and link is None and API_ONLY.get(hotel_name):   # a hotel only the list service gave: no card, its package page by address
        package_href = API_ONLY[hotel_name]
    if package_href:
        return _tinn_read_package_commission(page, package_href, hotel_name, main_photo)
    if link is None:
        return None
    from urllib.parse import urljoin
    detail = None
    photos = []
    try:
        # The hotel's page is opened by its address in a tab of our own, like the package's: the click on «Ver hotel» opened no tab in Steel (2026-11-03), so the commission was never read that way.
        detail = page.context.new_page()
        detail.goto(urljoin(page.url, link.get_attribute("href")), wait_until="domcontentloaded", timeout=60000)
        photos = _tinn_photos(detail, main_photo)
        detail.get_by_role("button", name="Reservar ahora").first.click(timeout=30000)
        detail.wait_for_url("**/reservar/**", timeout=30000)
        for _ in range(10):
            pct = _tinn_commission_pct(detail.evaluate(r"() => document.body.textContent.replace(/\s+/g, ' ')"))
            if pct is not None:
                return {"commission_pct": pct, "photos": photos}
            time.sleep(1.5)
        return {"photos": photos} if photos else None
    except Exception as e:
        print(f"[TravelInn]   commission of {hotel_name[:30]} not read: {e}")
        return {"photos": photos} if photos else None
    finally:
        if detail is not None:
            try:
                detail.close()
            except Exception:
                pass


def _tinn_read_package_commission(page, href, hotel_name, main_photo=None):
    """The commission of a PACKAGE's hotel: the package's rooms open in a tab of their own, «Reservar» of the first leads to `/reservar/paquete/review`, and its «Sección Agencia» (open by default; Edgar showed it on 2026-10-30)
    has the block «Revisa el pago de comisiones» with the hotel's row (the flight's is 0 %). «Continuar reservación», the next step, is never pressed. `{"commission_pct": p}` or None."""
    from urllib.parse import urljoin
    detail = page.context.new_page()
    photos = []
    flight_baggage = []
    fare = _tinn_package_fare(page, href)   # only when luggage was asked for, and once per search
    try:
        detail.goto(urljoin(page.url, href), wait_until="domcontentloaded", timeout=60000)
        photos = _tinn_photos(detail, main_photo)
        detail.get_by_text("Reservar", exact=True).first.click(timeout=30000)
        detail.wait_for_url("**/reservar/paquete/review**", timeout=40000)
        try:   # the fare of each leg of the package's flight, named on this page: its luggage (`staff_bot_v2.travelinn_fares`)
            from staff_bot_v2 import travelinn_fares
            for _ in range(5):
                flight_baggage = travelinn_fares.parse_review(detail.evaluate("document.body.innerText"))
                if flight_baggage:
                    break
                time.sleep(1.5)
        except Exception:
            flight_baggage = []
        for _ in range(10):
            # The block is rendered by a custom element, <wc-commission>, INSIDE its shadow root: the page's text content does not have it (found on 2026-10-30, after the readers that looked at the text found nothing).
            text = detail.evaluate(r"() => { const h = document.querySelector('wc-commission'); return h && h.shadowRoot ? h.shadowRoot.textContent.replace(/\s+/g, ' ') : ''; }")
            pct = _tinn_commission_pct(text)
            if pct is not None:
                return {"commission_pct": pct, "photos": photos, "flight_baggage": flight_baggage, "flight_fare": fare}
            time.sleep(2)
        return {"photos": photos, "flight_baggage": flight_baggage, "flight_fare": fare} if photos or flight_baggage or fare else None
    except Exception as e:
        print(f"[TravelInn]   package commission of {hotel_name[:30]} not read: {e}")
        return {"photos": photos, "flight_baggage": flight_baggage, "flight_fare": fare} if photos or flight_baggage or fare else None
    finally:
        try:
            detail.close()
        except Exception:
            pass


def _tinn_back_to_outbound(page, results_url):
    page.goto(results_url, wait_until="domcontentloaded", timeout=60000)
    _tinn_wait_prices(page)


def _tinn_flight_only(page, party, approximate):
    """Round trips of a flight-only search: `[{supplier, flight_only, price_per_person, price_total, flight_details: [ida, vuelta], fares}]`, cheapest first. Empty when the page gave no flights."""
    if not _tinn_wait_prices(page):
        print("[TravelInn] Flight prices never loaded")
        return []
    results_url = page.url
    outbound = _tinn_read_cards(page)
    print(f"[TravelInn] {len(outbound)} outbound flights")
    options = []
    for cand in _tinn_pick_outbound(outbound):
        try:
            if page.evaluate("() => /Detalles de vuelo de ida/i.test(document.body.innerText)"):   # the return step has the same address as the outbound list: back to the list for the next flight
                _tinn_back_to_outbound(page, results_url)
            fresh = next((c for c in _tinn_read_cards(page) if (c["airline"], c["departure_time"], c["arrival_time"]) == (cand["airline"], cand["departure_time"], cand["arrival_time"])), None)
            if not fresh:
                continue
            page.evaluate("(i) => document.querySelectorAll('article.flightCard')[i].click()", fresh["index"])
            time.sleep(4)
            fares = _tinn_fares(page)
            if not page.evaluate("() => { const b = Array.from(document.querySelectorAll('button, a')).find(e => e.offsetWidth && /^\\s*Continuar\\s*$/.test(e.innerText)); if (!b) return false; b.click(); return true; }"):
                print(f"[TravelInn]   no «Continuar» for {cand['airline']} {cand['departure_time']}")
                continue
            for _ in range(15):
                time.sleep(2)
                if page.evaluate("() => /Detalles de vuelo de ida/i.test(document.body.innerText)"):
                    break
            time.sleep(2)
            returns = [c for c in _tinn_read_cards(page) if c["departure_airport"] == cand["arrival_airport"]]
            print(f"[TravelInn]   {cand['airline']} {cand['departure_time']}: {len(returns)} returns")
            for ret in returns:
                total_pp = ret["round_trip_pp"]
                options.append({
                    "supplier": "Travel Inn", "flight_only": True, "price_currency": "MXN", "price_per_person": total_pp, "price_total": round(total_pp * party), "price_approximate": approximate,
                    "flight_details": [
                        {"direction": "ida", "airline": cand["airline"], "departure_airport": cand["departure_airport"], "arrival_airport": cand["arrival_airport"], "departure_time": cand["departure_time"],
                         "arrival_time": cand["arrival_time"], "days_later": cand["days_later"], "stops": cand["stops"], "package_price": total_pp},
                        {"direction": "vuelta", "airline": ret["airline"], "departure_airport": ret["departure_airport"], "arrival_airport": ret["arrival_airport"], "departure_time": ret["departure_time"],
                         "arrival_time": ret["arrival_time"], "days_later": ret["days_later"], "stops": ret["stops"], "package_price": total_pp}],
                    "fares": fares, "option_id": f"ti_fl_{cand['airline']}_{cand['departure_time']}_{ret['airline']}_{ret['departure_time']}".replace(" ", "")})
        except Exception as e:
            print(f"[TravelInn]   outbound {cand.get('airline')} {cand.get('departure_time')} failed: {e}")
    options.sort(key=lambda o: (o["price_per_person"], o["flight_details"][0]["departure_time"]))
    return options


def _ai_extract_flights(screenshot_path):
    """Use Claude vision to extract flight results from screenshot."""
    import anthropic
    import base64

    with open(screenshot_path, "rb") as f:
        img_data = base64.standard_b64encode(f.read()).decode("utf-8")

    client = anthropic.Anthropic()
    resp = client.messages.create(
        model="claude-haiku-4-5-20251001",
        max_tokens=2000,
        messages=[{
            "role": "user",
            "content": [
                {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": img_data}},
                {"type": "text", "text": """Extract all visible flights from this travel agency flight search results page.
For each flight return a JSON object with:
- airline: airline name
- departure_time: departure time
- arrival_time: arrival time
- duration: flight duration
- stops: number of stops (0=direct, 1, 2)
- price_per_person: price per person in MXN (number only)
- price_total: total price in MXN (number only)
- route: origin - destination (e.g. "MEX - CUN")

Return ONLY a JSON array. Example:
[{"airline":"Aeromexico","departure_time":"08:30","arrival_time":"11:45","duration":"3h 15m","stops":0,"price_per_person":2800,"price_total":5600,"route":"MEX - CUN"}]"""}
            ]
        }]
    )

    try:
        import json
        text = resp.content[0].text.strip()
        start = text.index("[")
        end = text.rindex("]") + 1
        flights = json.loads(text[start:end])
        print(f"[TravelInn AI] Extracted {len(flights)} flights")
        return flights
    except Exception as e:
        print(f"[TravelInn AI] Failed to parse flights: {e}")
        return []


TRAVELINN_BASE_COMMISSION_PCT = 15   # of the hotel's price, taxes included; measured on three hotels of the live portal (15, 17 and 18 %)


def _scrape_hotel_card(card, nights):
    """Extract hotel info from a PriceAgencies .hotel-item card."""
    hotel = {}

    # Card DOM ID (e.g. "hotel_100165") for later tab lookups
    try:
        hotel["_card_id"] = card.get_attribute("id") or ""
    except:
        hotel["_card_id"] = ""

    # Hotel name
    name_el = card.query_selector('.hotelCard__name-link .ds-link__content, .hotelCard__name-link, .hotNam a, .hotNam, h2 a')
    if name_el:
        hotel["hotel_name"] = name_el.inner_text().strip()
    else:
        return None

    # Stars — check the full HTML of the rate container for "icon-X-star"
    hotel["stars"] = 0
    rate_container = card.query_selector('.card-hotel-rate')
    if rate_container:
        rate_html = rate_container.inner_html()
        import re
        match = re.search(r'icon-(\d)-star', rate_html)
        if match:
            hotel["stars"] = int(match.group(1))
    # New layout: one icon per star, «icons-star» (full) or «icons-star-half»; the full ones are counted (a 4.5 is a 4, never rounded up)
    if hotel["stars"] == 0:
        hotel["stars"] = len(card.query_selector_all('.hotelCard__star.icons-star'))
    # Fallback: use AI to detect stars if not found via CSS
    if hotel["stars"] == 0:
        # Check the full card HTML for any star indicator
        card_html = card.inner_html()
        import re
        star_match = re.search(r'icon-(\d)-star|(\d)\s*(?:estrellas|stars)|rating["\s:]+(\d)', card_html)
        if star_match:
            hotel["stars"] = int(star_match.group(1) or star_match.group(2) or star_match.group(3))
        else:
            # Name-based fallback
            name_lower = hotel.get("hotel_name", "").lower()
            if any(w in name_lower for w in ["grand", "secrets", "hyatt", "dreams", "breathless", "excellence"]):
                hotel["stars"] = 5
            elif any(w in name_lower for w in ["palace", "paradise", "riu", "barcelo", "occidental", "krystal"]):
                hotel["stars"] = 4
            elif any(w in name_lower for w in ["oasis", "all ritmo"]):
                hotel["stars"] = 4

    # Zone
    zone_el = card.query_selector('.hotelCard__location, p.light, .card-hotel-info p')
    if zone_el:
        zone_text = zone_el.inner_text().strip()
        hotel["zone"] = zone_text.replace("Zona: ", "").replace("Zona:", "").strip()

    # Price (main displayed price)
    price_el = card.query_selector('.hotelCard__price--value .hotelCard__price--amount, .HotPri')
    if price_el:
        hotel["price_per_night"] = _parse_price(price_el.inner_text())

    # Price type — "por noche" (hotels) or "por persona" (packages)
    spec_el = card.query_selector('.hotelCard__price--perNight, .spec')
    if spec_el:
        spec_text = spec_el.inner_text().strip().lower()
        hotel["price_type"] = "por_persona" if "persona" in spec_text else "por_noche"
    else:
        hotel["price_type"] = "por_noche"

    # Total price
    total_el = card.query_selector('.hotelCard__price--total .hotelCard__price--amount, .total-price')
    if total_el:
        hotel["price_total"] = _parse_price(total_el.inner_text())

    # Free cancellation
    cancel_el = card.query_selector('.badge-free-cancel')
    badge_el_new = card.query_selector('.hotelCard__badge')
    hotel["refundable"] = cancel_el is not None or (badge_el_new is not None and 'cancelaci' in badge_el_new.inner_text().lower())

    # Category badge (Gold, Elite, etc)
    badge_el = card.query_selector('[class*="category__"]')
    if badge_el:
        hotel["badge"] = badge_el.inner_text().strip()

    # Board/meal plan — check hotel name and room details
    name = hotel.get("hotel_name", "")
    if "todo incluido" in name.lower() or "all inclusive" in name.lower():
        hotel["board"] = "Todo Incluido"
    else:
        # Check if the room/card mentions meal plan
        card_text = card.inner_text().lower()
        if "todo incluido" in card_text:
            hotel["board"] = "Todo Incluido"
        elif "desayuno" in card_text:
            hotel["board"] = "Desayuno"
        else:
            hotel["board"] = ""

    # Discount percentage
    discount_el = card.query_selector('.hotelCard__price--percent, [class*="discount"], [class*="Discount"], .badge-discount')
    if discount_el:
        hotel["discount"] = discount_el.inner_text().strip()

    # Original price (before discount)
    orig_price_el = card.query_selector('.hotelCard__price--original .hotelCard__price--amount, [class*="old-price"], [class*="before"], .price-old, [style*="line-through"]')
    if orig_price_el:
        hotel["original_price"] = _parse_price(orig_price_el.inner_text())

    # Highlights
    highlights_el = card.query_selector('.hotelCard__highlights, [class*="card-highlights"], [class*="card-label"]')
    if highlights_el:
        hotel["highlights"] = highlights_el.inner_text().strip()

    # Commission tier (read from the live portal on 2026-10-30): a card says «Este hotel te da +2% extra de comisión» (in a tooltip: it is in the DOM, not in the visible text) when the hotel pays
    # more than the base 15 %, which is what every other hotel pays; the commission is that percentage of the price (the same for every room and meal plan of the hotel).
    import re as _re
    extra = _re.search(r"\+\s*(\d+)\s*%\s*extra de comisi", card.text_content() or "", _re.I)
    hotel["commission_pct"] = TRAVELINN_BASE_COMMISSION_PCT + (int(extra.group(1)) if extra else 0)

    # Fill computed fields
    ppn = hotel.get("price_per_night", 0)
    total = hotel.get("price_total", 0)
    if not total and ppn and nights:
        total = ppn * nights
        hotel["price_total"] = total
    hotel["price_per_person"] = total  # Price is per room; approximate as per person for now

    hotel["nights"] = nights
    hotel["supplier"] = "Travel Inn"
    hotel["price_currency"] = "MXN"
    hotel["hotel_code"] = f"TI_{hotel['hotel_name'][:8].upper().replace(' ', '')}"
    hotel["option_id"] = f"ti_{hotel['hotel_name'][:15].lower().replace(' ', '_')}"

    return hotel


def _parse_price(text):
    """Extract numeric price from text like '$6,981 MXN'."""
    import re
    numbers = re.findall(r'[\d,]+(?:\.\d+)?', text.replace(",", "").replace(" ", ""))
    if numbers:
        try:
            return float(numbers[0])
        except ValueError:
            pass
    # Try with commas as thousands
    numbers = re.findall(r'[\d,.]+', text)
    if numbers:
        try:
            return float(numbers[0].replace(",", ""))
        except ValueError:
            pass
    return 0


if __name__ == "__main__":
    # Quick test — change tipo to test different modes:
    # "solo hotel", "hotel + vuelo", "solo vuelo"
    # Test 1: Paquetes with 2 adults + 1 child age 5
    print("=" * 60)
    print("TEST: Paquetes - 2 adults, 1 child (5), CDMX - Cancun")
    print("=" * 60)
    result = search_travelinn({
        "destino": "Cancún",
        "fecha_ida": "2026-04-07",
        "fecha_vuelta": "2026-04-14",
        "adultos": 2,
        "ninos": 1,
        "edades_ninos": [5],
        "tipo": "hotel + vuelo",
        "ciudad_salida": "Ciudad de Mexico",
    }, max_results=10)
    print(f"\nSource: {result['source']}")
    print(f"Errors: {result['errors']}")
    print(f"Results: {len(result['results'])}")
    for r in result["results"]:
        if r.get("airline"):
            print(f"  {r['airline']} | {r.get('departure_time','')} - {r.get('arrival_time','')} | {r.get('stops',0)} stops | ${r.get('price_per_person',0):,.0f}/persona | {r.get('route','')}")
        else:
            rooms = r.get("rooms", [])
            room_str = f" | {len(rooms)} rooms" if rooms else ""
            print(f"  {r.get('hotel_name', '?')} - ${r.get('price_per_night', 0):,.0f}/noche - {r.get('stars', '?')}*{room_str}")
            for room in rooms:
                print(f"    -> {room.get('room_type','?')} | {room.get('board','')} | ${room.get('price_total',0):,.0f} | {room.get('cancellation','')}")
            for flight in r.get("flight_details", []):
                print(f"    >> {flight.get('direction','?')} | {flight.get('airline','')} | {flight.get('departure_time','')}-{flight.get('arrival_time','')} | {flight.get('departure_airport','')}-{flight.get('arrival_airport','')} | {flight.get('stops',0)} stops")
