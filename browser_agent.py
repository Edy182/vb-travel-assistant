"""
Browser automation agent for Travel Inn (PriceAgencies).
Logs in, searches hotels, and scrapes results.
"""
import os
from dotenv import load_dotenv
load_dotenv(override=True)
import time
from datetime import datetime
from playwright.sync_api import sync_playwright


TRAVELINN_URL = "https://res.priceagencies.com.mx/inicio"
TRAVELINN_USER = os.getenv("TRAVELINN_USER", "")
TRAVELINN_PASS = os.getenv("TRAVELINN_PASS", "")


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


def search_travelinn(quote_request, max_results=10):
    """
    Search Travel Inn portal for hotel availability.
    Returns list of hotel options with pricing.
    """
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

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=False)
        context = browser.new_context(
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
            viewport={"width": 1280, "height": 900},
            locale="es-MX",
        )
        page = context.new_page()

        try:
            # Step 1: Try loading saved cookies first
            import json
            cookies_loaded = False
            if os.path.exists("travelinn_cookies.json"):
                try:
                    with open("travelinn_cookies.json") as f:
                        cookies = json.load(f)
                    context.add_cookies(cookies)
                    cookies_loaded = True
                    print("[TravelInn] Loaded saved cookies")
                except:
                    pass

            # Step 2: Login
            print("[TravelInn] Logging in...")
            page.goto(TRAVELINN_URL, wait_until="networkidle", timeout=30000)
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
                print("[TravelInn] Session cookies saved")

            # Step 2: Fill search form
            print(f"[TravelInn] Searching: {destino}, {check_in} - {check_out}, {adultos} adults...")

            # Determine search mode
            flights_only = "solo vuelo" in tipo or "only flight" in tipo or ("vuelo" in tipo and "hotel" not in tipo and "paquete" not in tipo)
            if flights_only:
                search_mode = "vuelos"
            elif include_flights:
                search_mode = "paquetes"
            else:
                search_mode = "hoteles"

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

            # Step A: Fill origin (Paquetes only) — then destination
            if include_flights and ciudad_salida:
                origin_search = ciudad_salida.split(",")[0].strip()
                if "cdmx" in origin_search.lower() or "ciudad de m" in origin_search.lower() or "mexico" in origin_search.lower():
                    origin_search = "Ciudad de"
                print(f"[TravelInn] Setting origin: {origin_search}")
                # Wait for origin field to be ready and click it explicitly
                page.wait_for_selector(origin_id, timeout=5000)
                page.click(origin_id)
                time.sleep(0.5)
                page.fill(origin_id, "")
                time.sleep(0.3)
                page.type(origin_id, origin_search, delay=100)
                time.sleep(2)
                # Select first autocomplete result
                suggestion = page.query_selector('.ui-menu-item a, .ui-menu-item')
                if suggestion:
                    suggestion.click()
                    print(f"[TravelInn] Origin selected: {suggestion.inner_text().strip()[:50]}")
                else:
                    page.keyboard.press("ArrowDown")
                    time.sleep(0.3)
                    page.keyboard.press("Enter")
                    print("[TravelInn] Origin: used keyboard")
                time.sleep(1)

            # Step B: Fill destination
            # Remove accents for better autocomplete matching
            dest_search = destino.replace("á","a").replace("é","e").replace("í","i").replace("ó","o").replace("ú","u").replace("ñ","n")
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
                suggestion = page.query_selector('.ui-menu-item a, .ui-menu-item')
                if suggestion and suggestion.is_visible():
                    suggestion.click()
                    print(f"[TravelInn] Destination selected: {suggestion.inner_text().strip()[:50]}")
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

            checkout_visible = page.evaluate("() => $('.ui-datepicker:visible').length > 0")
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
            time.sleep(3)
            # Wait for prices to actually render
            try:
                page.wait_for_selector('.HotPri', timeout=15000)
                time.sleep(2)
            except:
                print("[TravelInn] Prices didn't load, waiting more...")
                time.sleep(5)

            # Save results page screenshot and HTML for debugging
            page.screenshot(path="static/debug_results.png", full_page=False)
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
                print("[TravelInn] Extracting flight results with AI vision...")
                page.screenshot(path="static/travelinn_flights.png", full_page=False)
                results = _ai_extract_flights("static/travelinn_flights.png")
                for r in results:
                    r["supplier"] = "Travel Inn"
                    r["price_currency"] = "MXN"

            # For Hoteles/Paquetes: CSS scraper
            else:
                print("[TravelInn] Scraping results...")
                hotel_cards = page.query_selector_all('.hotel-item')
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

                    # Get room + flight details — prioritize client's star preference
                    hab_tabs = page.query_selector_all('a:has-text("Habitaciones"), span:has-text("Habitaciones")')
                    flight_tabs = page.query_selector_all('a:has-text("Detalles de vuelo")') if search_mode == "paquetes" else []
                    print(f"[TravelInn] Found {len(hab_tabs)} Habitaciones, {len(flight_tabs)} flight tabs")

                    detail_limit = min(max_results, len(results), len(hab_tabs))
                    for i in range(detail_limit):
                        hotel_name = results[i].get('hotel_name', '?')[:35]
                        print(f"[TravelInn] Details for: {hotel_name}")

                        # --- Rooms ---
                        try:
                            hab_tabs[i].evaluate("(el) => el.scrollIntoView({block: 'start'})")
                            time.sleep(0.5)
                            hab_tabs[i].click()
                            time.sleep(2)

                            all_rooms = []
                            prev_count = -1
                            for scroll_pass in range(3):
                                if scroll_pass > 0:
                                    page.evaluate("() => window.scrollBy(0, 500)")
                                    time.sleep(0.8)
                                room_path = f"static/travelinn_rooms_{i}_{scroll_pass}.png"
                                page.screenshot(path=room_path, full_page=False)
                                new_rooms = _ai_extract_rooms(room_path, results[i].get("hotel_name", ""))
                                for nr in new_rooms:
                                    key = (nr.get("room_type", ""), nr.get("price_total", 0))
                                    if not any((r.get("room_type", ""), r.get("price_total", 0)) == key for r in all_rooms):
                                        all_rooms.append(nr)
                                if len(all_rooms) == prev_count or (scroll_pass > 0 and not new_rooms):
                                    break
                                prev_count = len(all_rooms)

                            results[i]["rooms"] = all_rooms
                            print(f"[TravelInn]   Rooms: {len(all_rooms)}")
                            # Collapse rooms
                            try: hab_tabs[i].click(); time.sleep(0.3)
                            except: pass
                        except Exception as e:
                            print(f"[TravelInn]   Room error: {e}")

                        # --- Flight details (Paquetes only) ---
                        if i < len(flight_tabs):
                            try:
                                flight_tabs[i].evaluate("(el) => el.scrollIntoView({block: 'start'})")
                                time.sleep(0.5)
                                flight_tabs[i].click()
                                time.sleep(2)
                                page.evaluate("() => window.scrollBy(0, 100)")
                                time.sleep(0.5)

                                # Click "Cambiar vuelo" to see full flight details with airline
                                cambiar_btn = page.query_selector('a:has-text("Cambiar vuelo"), button:has-text("Cambiar vuelo")')
                                if cambiar_btn and cambiar_btn.is_visible():
                                    cambiar_btn.click()
                                    time.sleep(3)
                                    # Screenshot the flight selection modal/page
                                    flight_path = f"static/travelinn_flight_{i}.png"
                                    page.screenshot(path=flight_path, full_page=False)
                                    flights = _ai_extract_package_flights(flight_path, results[i].get("hotel_name", ""))
                                    results[i]["flight_details"] = flights
                                    print(f"[TravelInn]   Flights: {len(flights)}")
                                    # Close the modal — try back button first, then close button
                                    page.go_back()
                                    try:
                                        page.wait_for_selector('.hotel-item', timeout=10000)
                                    except:
                                        pass
                                    time.sleep(2)
                                    # Remove any leftover modals
                                    page.evaluate("() => { document.querySelectorAll('.modal-backdrop, .modal.show').forEach(e => e.remove()); document.body.classList.remove('modal-open'); document.body.style.overflow = 'auto'; }")
                                    time.sleep(0.5)
                                    # Re-query tabs since DOM may have changed
                                    hab_tabs = page.query_selector_all('a:has-text("Habitaciones"), span:has-text("Habitaciones")')
                                    flight_tabs = page.query_selector_all('a:has-text("Detalles de vuelo")') if search_mode == "paquetes" else []
                                else:
                                    # Fallback: screenshot the basic flight tab
                                    flight_path = f"static/travelinn_flight_{i}.png"
                                    page.screenshot(path=flight_path, full_page=False)
                                    flights = _ai_extract_package_flights(flight_path, results[i].get("hotel_name", ""))
                                    results[i]["flight_details"] = flights
                                    print(f"[TravelInn]   Flights: {len(flights)} (basic)")

                                # Collapse flight tab
                                try: flight_tabs[i].click(); time.sleep(0.3)
                                except: pass
                            except Exception as e:
                                print(f"[TravelInn]   Flight error: {e}")

        except Exception as e:
            print(f"[TravelInn] Error: {e}")
            errors.append(str(e))
            try:
                page.screenshot(path="static/debug_travelinn.png")
            except:
                pass
        finally:
            browser.close()

    # Post-scrape filtering based on customer preferences
    categoria = (quote_request.get("categoria_hotel") or "").lower()
    tipo = (quote_request.get("tipo") or "").lower()

    if results:
        filtered = results

        # Filter by stars if customer specified
        if "5" in categoria or "lujo" in categoria:
            star_filtered = [r for r in filtered if r.get("stars", 0) >= 5]
            if star_filtered:
                filtered = star_filtered
        elif "4" in categoria:
            star_filtered = [r for r in filtered if r.get("stars", 0) >= 4]
            if star_filtered:
                filtered = star_filtered
        elif "3" in categoria:
            star_filtered = [r for r in filtered if r.get("stars", 0) >= 3]
            if star_filtered:
                filtered = star_filtered

        # Filter by all-inclusive if requested
        if "todo incluido" in tipo or "all inclusive" in tipo:
            ai_filtered = [r for r in filtered if r.get("board") == "Todo Incluido"]
            if ai_filtered:
                filtered = ai_filtered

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
    print(f"[TravelInn] Done: {len(results)} results, {len(errors)} errors")

    return {"results": results, "errors": errors, "source": "travelinn"}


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
                {"type": "text", "text": f"""This is the room details page for "{hotel_name}".
Extract all visible room types with their prices.
For each room return a JSON object with:
- room_type: name (e.g. "Estándar 2 camas", "Crown Club", "Suite")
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
        model="claude-haiku-4-5-20251001",
        max_tokens=1500,
        messages=[{
            "role": "user",
            "content": [
                {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": img_data}},
                {"type": "text", "text": f"""This shows flight details for the travel package "{hotel_name}".
Extract ALL visible flight information (outbound "ida" and return "vuelta").
Look carefully for: airline logo/name, departure and arrival times, airport codes, number of stops.
The airline name might be shown as a logo or text near the flight times.
For each flight segment return a JSON object with:
- direction: "ida" or "vuelta"
- airline: airline name (e.g. "Aeromexico", "Volaris", "VivaAerobus") - look for logos or text
- departure_time: departure time (e.g. "21:05")
- arrival_time: arrival time (e.g. "00:10")
- duration: flight duration if shown (e.g. "3h 05m")
- stops: number of stops (0=direct, 1, 2)
- departure_airport: airport code (e.g. "MEX")
- arrival_airport: airport code (e.g. "CUN")

Return ONLY a JSON array."""}
            ]
        }]
    )

    try:
        import json
        text = resp.content[0].text.strip()
        start = text.index("[")
        end = text.rindex("]") + 1
        flights = json.loads(text[start:end])
        return flights
    except Exception as e:
        print(f"[TravelInn AI] Failed to parse package flights: {e}")
        return []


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


def _scrape_hotel_card(card, nights):
    """Extract hotel info from a PriceAgencies .hotel-item card."""
    hotel = {}

    # Hotel name
    name_el = card.query_selector('.hotNam a, .hotNam, h2 a')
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
    zone_el = card.query_selector('p.light, .card-hotel-info p')
    if zone_el:
        zone_text = zone_el.inner_text().strip()
        hotel["zone"] = zone_text.replace("Zona: ", "").replace("Zona:", "").strip()

    # Price (main displayed price)
    price_el = card.query_selector('.HotPri')
    if price_el:
        hotel["price_per_night"] = _parse_price(price_el.inner_text())

    # Price type — "por noche" (hotels) or "por persona" (packages)
    spec_el = card.query_selector('.spec')
    if spec_el:
        spec_text = spec_el.inner_text().strip().lower()
        hotel["price_type"] = "por_persona" if "persona" in spec_text else "por_noche"
    else:
        hotel["price_type"] = "por_noche"

    # Total price
    total_el = card.query_selector('.total-price')
    if total_el:
        hotel["price_total"] = _parse_price(total_el.inner_text())

    # Free cancellation
    cancel_el = card.query_selector('.badge-free-cancel')
    hotel["refundable"] = cancel_el is not None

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
    discount_el = card.query_selector('[class*="discount"], [class*="Discount"], .badge-discount')
    if discount_el:
        hotel["discount"] = discount_el.inner_text().strip()

    # Original price (before discount)
    orig_price_el = card.query_selector('[class*="old-price"], [class*="before"], .price-old, [style*="line-through"]')
    if orig_price_el:
        hotel["original_price"] = _parse_price(orig_price_el.inner_text())

    # Highlights
    highlights_el = card.query_selector('[class*="card-highlights"], [class*="card-label"]')
    if highlights_el:
        hotel["highlights"] = highlights_el.inner_text().strip()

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
