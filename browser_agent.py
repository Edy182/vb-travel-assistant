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
            for selector in ['button:has-text("Cerrar")', 'button:has-text("OK")', 'button:has-text("Aceptar")', '.close', '[aria-label="Close"]', 'button:has-text("×")', '.modal-close', '[data-dismiss="modal"]']:
                try:
                    popup_btn = page.query_selector(selector)
                    if popup_btn and popup_btn.is_visible():
                        popup_btn.click()
                        time.sleep(0.5)
                        print(f"[TravelInn] Dismissed popup with: {selector}")
                        break
                except:
                    pass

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

            # Make sure we're on the hotel search tab
            hotel_tab = page.query_selector('a:has-text("Hoteles"), [href*="hotel"]')
            if hotel_tab:
                hotel_tab.click()
                time.sleep(1)

            # Step A: Fill destination (needs autocomplete interaction)
            # Debug: find the actual destination input
            dest_debug = page.evaluate("""() => {
                const inputs = document.querySelectorAll('input, [contenteditable], [role="textbox"], [role="combobox"], [role="searchbox"]');
                return Array.from(inputs).slice(0, 30).map(i => ({tag: i.tagName, id: i.id, name: i.name || '', type: i.type || '', placeholder: i.placeholder || '', cls: (i.className || '').substring(0, 60)}));
            }""")
            print(f"[TravelInn] Text inputs found: {dest_debug}")

            # Wait for the destination input to be available
            try:
                page.wait_for_selector('input[placeholder*="Ciudad"], input[placeholder*="zona"], input[placeholder*="hotel"]', timeout=10000)
            except:
                print("[TravelInn] Destination input not found, waiting more...")
                time.sleep(3)
            dest_input = page.query_selector('input[placeholder*="Ciudad"]')
            if not dest_input:
                dest_input = page.query_selector('input[placeholder*="zona"]')
            if not dest_input:
                dest_input = page.query_selector('input[placeholder*="hotel"]')
            if dest_input:
                dest_input.click()
                time.sleep(0.3)
                dest_input.fill("")
                time.sleep(0.3)
                # Type slowly to trigger autocomplete
                dest_input.type(destino, delay=100)
                time.sleep(1)
                # Wait for autocomplete dropdown to appear
                try:
                    page.wait_for_selector('.ui-menu-item, .autocomplete-suggestion, .tt-suggestion, [role="option"]', timeout=5000)
                    time.sleep(0.5)
                except:
                    print("[TravelInn] Autocomplete didn't appear, retrying...")
                    dest_input.fill("")
                    time.sleep(0.3)
                    dest_input.type(destino, delay=150)
                    time.sleep(3)
                # Click first suggestion
                suggestion = page.query_selector('.ui-menu-item a, .ui-menu-item, .autocomplete-suggestion, .tt-suggestion, [role="option"]')
                if suggestion:
                    suggestion.click()
                    print(f"[TravelInn] Selected destination: {suggestion.inner_text().strip()[:50]}")
                else:
                    page.keyboard.press("ArrowDown")
                    time.sleep(0.3)
                    page.keyboard.press("Enter")
                    print("[TravelInn] Used keyboard to select destination")
                time.sleep(1)

            # Step B: Set dates by clicking the calendar
            ci_day = int(check_in.split('/')[0])
            ci_month = int(check_in.split('/')[1]) - 1  # 0-indexed
            ci_year = int(check_in.split('/')[2])
            co_day = int(check_out.split('/')[0])
            co_month = int(check_out.split('/')[1]) - 1
            co_year = int(check_out.split('/')[2])

            print(f"[TravelInn] Setting check-in: {check_in}")
            # Click check-in field to open calendar
            page.click('#ap_dest_start')
            time.sleep(1)

            # Navigate to the correct month
            _navigate_datepicker(page, ci_year, ci_month)
            # Click the day
            page.click(f'td[data-month="{ci_month}"][data-year="{ci_year}"] a:text-is("{ci_day}")')
            time.sleep(1)

            print(f"[TravelInn] Setting check-out: {check_out}")
            # The check-out calendar should open automatically after selecting check-in
            # If not, click it
            checkout_visible = page.evaluate("() => $('#ptw-ui-datepicker-div').is(':visible')")
            if not checkout_visible:
                page.click('#ap_dest_end')
                time.sleep(1)

            _navigate_datepicker(page, co_year, co_month)
            page.click(f'td[data-month="{co_month}"][data-year="{co_year}"] a:text-is("{co_day}")')
            time.sleep(1)

            page.screenshot(path="static/debug_before_search.png")
            print("[TravelInn] Dates set, screenshot saved")

            # Step C: Set occupancy (rooms, adults, children)
            print(f"[TravelInn] Setting occupancy: {adultos} adults, {ninos} children")
            page.evaluate(f"""() => {{
                var selects = document.querySelectorAll('select');
                selects.forEach(s => {{
                    var id = (s.id || s.name || s.className || '').toLowerCase();
                    if (id.match(/adult|adulto/)) {{ s.value = '{adultos}'; s.dispatchEvent(new Event('change', {{bubbles: true}})); }}
                    if (id.match(/minor|menor|child|nino/)) {{ s.value = '{ninos}'; s.dispatchEvent(new Event('change', {{bubbles: true}})); }}
                    if (id.match(/room|habit/)) {{ s.value = '{habitaciones}'; s.dispatchEvent(new Event('change', {{bubbles: true}})); }}
                }});
            }}""")
            time.sleep(1)

            # Set children ages if needed
            if ninos > 0:
                edades = quote_request.get("edades_ninos", [])
                time.sleep(1)
                for i in range(ninos):
                    age = edades[i] if i < len(edades) else 8
                    page.evaluate(f"""() => {{
                        var ageSelects = document.querySelectorAll('select[id*="age"], select[name*="age"], select[id*="edad"], select[name*="edad"]');
                        if (ageSelects[{i}]) {{ ageSelects[{i}].value = '{age}'; ageSelects[{i}].dispatchEvent(new Event('change', {{bubbles: true}})); }}
                    }}""")
                    time.sleep(0.3)

            # Click search
            search_btn = page.query_selector('button:has-text("Buscar"), input[value*="Buscar"], .btn-search, button.search-btn')
            if search_btn:
                search_btn.click()
            else:
                page.keyboard.press("Enter")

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
            print("[TravelInn] Scraping results...")
            hotel_cards = page.query_selector_all('.hotel-item')
            print(f"[TravelInn] Found {len(hotel_cards)} hotel cards")

            if not hotel_cards:
                page.screenshot(path="static/debug_travelinn.png")
                errors.append("No hotel results found on page")
            else:
                for card in hotel_cards[:max_results]:
                    try:
                        hotel = _scrape_hotel_card(card, nights)
                        if hotel:
                            results.append(hotel)
                    except Exception as e:
                        print(f"[TravelInn] Error scraping card: {e}")

        except Exception as e:
            print(f"[TravelInn] Error: {e}")
            errors.append(str(e))
            try:
                page.screenshot(path="static/debug_travelinn.png")
            except:
                pass
        finally:
            browser.close()

    results.sort(key=lambda x: x.get("price_per_night", 0))
    print(f"[TravelInn] Done: {len(results)} results, {len(errors)} errors")

    return {"results": results, "errors": errors, "source": "travelinn"}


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
    # Fallback: check hotel name for common star indicators
    if hotel["stars"] == 0:
        name_lower = hotel.get("hotel_name", "").lower()
        if "grand" in name_lower or "secrets" in name_lower or "hyatt" in name_lower:
            hotel["stars"] = 5
        elif "palace" in name_lower or "paradise" in name_lower:
            hotel["stars"] = 4

    # Zone
    zone_el = card.query_selector('p.light, .card-hotel-info p')
    if zone_el:
        zone_text = zone_el.inner_text().strip()
        hotel["zone"] = zone_text.replace("Zona: ", "").replace("Zona:", "").strip()

    # Price per night
    price_el = card.query_selector('.HotPri')
    if price_el:
        hotel["price_per_night"] = _parse_price(price_el.inner_text())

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

    # Board/meal plan — check hotel name for "Todo Incluido"
    name = hotel.get("hotel_name", "")
    if "todo incluido" in name.lower() or "all inclusive" in name.lower():
        hotel["board"] = "Todo Incluido"
    else:
        hotel["board"] = ""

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
    # Quick test
    result = search_travelinn({
        "destino": "Cancún",
        "fecha_ida": "2026-04-07",
        "fecha_vuelta": "2026-04-14",
        "adultos": 2,
        "ninos": 0,
    })
    print(f"\nSource: {result['source']}")
    print(f"Errors: {result['errors']}")
    print(f"Results: {len(result['results'])}")
    for r in result["results"]:
        print(f"  {r.get('hotel_name', '?')} - ${r.get('price_per_night', 0):,.0f}/noche - {r.get('stars', '?')}*")
