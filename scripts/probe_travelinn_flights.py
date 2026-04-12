"""
One-off diagnostic probe for the TravelInn 'Cambiar vuelo' screen.

Why this exists
---------------
The second-pass flight scraper in browser_agent.py was working on the dev
branch in early April 2026 but has been returning 0 flights for every
hotel since we started testing on Railway. The code is byte-identical
to the dev version, so TravelInn must have changed something on their
side. This probe loads the saved cookies, runs a real search, and
reports exactly what's on the Cambiar-vuelo screen so we can see what
selector to update.

How to run
----------
    venv/Scripts/python.exe scripts/probe_travelinn_flights.py

Loads .env automatically. Uses headed Chrome (visible window) so you
can see what's happening. Takes a screenshot to /tmp/travelinn_probe.png
and prints a structured report to stdout.
"""

import json
import os
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

try:
    from dotenv import load_dotenv
    PROJECT_ROOT = Path(__file__).resolve().parent.parent
    load_dotenv(PROJECT_ROOT / ".env", override=True)
except ImportError:
    PROJECT_ROOT = Path(__file__).resolve().parent.parent

try:
    from playwright.sync_api import sync_playwright
except ImportError:
    print("ERROR: playwright not installed. Run: pip install playwright && playwright install chromium")
    sys.exit(1)

COOKIES_PATH = PROJECT_ROOT / "travelinn_cookies.json"
SCREENSHOT_PATH = PROJECT_ROOT / "travelinn_probe.png"
TRAVELINN_URL = "https://res.priceagencies.com.mx/inicio"


def main():
    if not COOKIES_PATH.exists():
        print(f"ERROR: {COOKIES_PATH} not found. Run scripts/refresh_travelinn_cookies.py first.")
        sys.exit(1)

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=False)
        context = browser.new_context(
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
            viewport={"width": 1280, "height": 900},
            locale="es-MX",
        )
        # Load saved cookies so we skip 2FA
        try:
            with open(COOKIES_PATH) as f:
                cookies = json.load(f)
            context.add_cookies(cookies)
            print(f"[probe] Loaded {len(cookies)} cookies from {COOKIES_PATH}")
        except Exception as e:
            print(f"[probe] WARN: cookie load failed: {e}")

        page = context.new_page()

        try:
            print("[probe] Loading TravelInn...")
            page.goto(TRAVELINN_URL, wait_until="networkidle", timeout=30_000)
            time.sleep(2)

            # Dismiss promo popup
            for sel in ['a:has-text("no me intersa")', 'a:has-text("no me interesa")', '.close', '[aria-label="Close"]']:
                try:
                    btn = page.query_selector(sel)
                    if btn and btn.is_visible():
                        btn.click()
                        time.sleep(0.5)
                        print(f"[probe] Dismissed popup: {sel}")
                        break
                except Exception:
                    pass
            page.evaluate("""() => {
                document.querySelectorAll('.modal-backdrop, .modal.show').forEach(el => el.remove());
                document.body.classList.remove('modal-open');
                document.body.style.overflow = 'auto';
            }""")
            time.sleep(0.5)

            # Are we logged in?
            if "login" in page.url:
                print(f"[probe] ERROR: redirected to login. Cookies might be expired.")
                print(f"[probe] Run scripts/refresh_travelinn_cookies.py to refresh.")
                input("[probe] Press Enter to close...")
                return

            # Click the Paquetes tab
            print("[probe] Selecting Paquetes tab...")
            tab = page.query_selector('a:has-text("Paquetes")')
            if tab:
                tab.click()
                time.sleep(1)
            else:
                print("[probe] WARN: no Paquetes tab found, continuing anyway")

            # Fill the search form (Cancún, ~30 days from now, 5 nights, 2 adults)
            check_in = (datetime.now() + timedelta(days=30)).strftime("%d/%m/%Y")
            check_out = (datetime.now() + timedelta(days=35)).strftime("%d/%m/%Y")
            print(f"[probe] Search params: CDMX -> CUN, {check_in} - {check_out}, 2 adults")

            # Origin: type the full city name and pick the first match.
            # 'MEX' country code matches Querétaro alphabetically — typing
            # the actual city name avoids that gotcha.
            print("[probe] Filling origin: Ciudad de México")
            page.fill('#ap_origin_flightPackage', "")
            time.sleep(0.3)
            page.type('#ap_origin_flightPackage', "Ciudad de Mexico", delay=80)
            time.sleep(2)  # let autocomplete render
            page.keyboard.press("ArrowDown")
            time.sleep(0.3)
            page.keyboard.press("Enter")
            time.sleep(0.5)

            print("[probe] Filling destination: Cancun")
            page.fill('#ap_dest_flightPackage', "")
            time.sleep(0.3)
            page.type('#ap_dest_flightPackage', "Cancun", delay=80)
            time.sleep(2)
            page.keyboard.press("ArrowDown")
            time.sleep(0.3)
            page.keyboard.press("Enter")
            time.sleep(0.5)

            # Dates
            try:
                page.fill('#ap_flightPackage_start', check_in)
                page.keyboard.press("Escape")
                time.sleep(0.3)
                page.fill('#ap_flightPackage_end', check_out)
                page.keyboard.press("Escape")
                time.sleep(0.3)
            except Exception as e:
                print(f"[probe] WARN: date fill failed: {e}")

            # Submit — find the search button
            print("[probe] Clicking search...")
            for btn_sel in ['button:has-text("Buscar")', 'input[type="submit"]', '.btn-buscar', '#searchPackageButton']:
                try:
                    btn = page.query_selector(btn_sel)
                    if btn and btn.is_visible():
                        btn.click()
                        print(f"[probe] Clicked search button: {btn_sel}")
                        break
                except Exception:
                    pass

            # Wait for results — try a few plausible selectors so we don't
            # time out if TravelInn renamed .hotel-item too.
            print("[probe] Waiting for results page...")
            results_loaded = False
            for sel in ['.hotel-item', '[class*=hotel-item]', '[class*=card-hotel]', 'article[id*=hotel]']:
                try:
                    page.wait_for_selector(sel, timeout=20_000)
                    print(f"[probe] Results loaded via selector: {sel}")
                    results_loaded = True
                    break
                except Exception:
                    print(f"[probe]   {sel}: timed out, trying next...")
                    continue

            if not results_loaded:
                # Last resort: see what's on the page right now
                print("[probe] ERROR: no known result selector matched.")
                diag = page.evaluate("""() => ({
                    url: location.href,
                    title: document.title,
                    bodyText: (document.body.innerText || '').substring(0, 500),
                    anyArticles: document.querySelectorAll('article').length,
                    anyHotelClass: document.querySelectorAll('[class*=hotel]').length,
                    anyCardClass: document.querySelectorAll('[class*=card]').length,
                })""")
                print(json.dumps(diag, indent=2, ensure_ascii=False))
                page.screenshot(path=str(SCREENSHOT_PATH), full_page=True)
                print(f"[probe] Full-page screenshot saved to {SCREENSHOT_PATH}")
                return

            time.sleep(2)
            hotels = page.query_selector_all('.hotel-item, [class*=hotel-item], [class*=card-hotel], article[id*=hotel]')
            print(f"[probe] Found {len(hotels)} hotel cards on results page")

            # Now click Cambiar vuelo on the first hotel
            print()
            print("[probe] Looking for first hotel's Cambiar vuelo link...")
            page.evaluate("""() => {
                document.querySelectorAll('.modal-backdrop, .modal.show').forEach(el => el.remove());
                document.body.classList.remove('modal-open');
                document.body.style.overflow = 'auto';
            }""")
            time.sleep(0.5)

            # First expand the first hotel card to reveal the Cambiar vuelo link
            first_hotel = page.query_selector('.hotel-item')
            if first_hotel:
                hotel_id = first_hotel.get_attribute('id')
                print(f"[probe] First hotel ID: {hotel_id}")
                # Try to click the hotel card to expand it
                first_hotel.click()
                time.sleep(2)

            cambiar_clicked = page.evaluate("""() => {
                const btns = document.querySelectorAll('.changeFlightClass, a[title="Cambiar vuelo"], a.ap_changeFlight');
                for (let b of btns) {
                    if (b.offsetParent !== null) {
                        const rect = b.getBoundingClientRect();
                        b.click();
                        return { ok: true, rect: { x: rect.x, y: rect.y, w: rect.width, h: rect.height } };
                    }
                }
                return { ok: false, count: btns.length };
            }""")
            print(f"[probe] Cambiar vuelo click result: {json.dumps(cambiar_clicked)}")

            if not cambiar_clicked.get("ok"):
                print(f"[probe] ERROR: no visible Cambiar vuelo link found ({cambiar_clicked.get('count')} hidden)")
                page.screenshot(path=str(SCREENSHOT_PATH))
                print(f"[probe] Screenshot saved to {SCREENSHOT_PATH}")
                input("[probe] Press Enter to close...")
                return

            # Wait and probe
            time.sleep(5)
            print("[probe] On Cambiar vuelo screen. Probing structure...")

            structure = page.evaluate("""() => {
                const result = {
                    url: location.href,
                    title: document.title,
                    bodyClasses: document.body.className,
                    counts: {
                        articles: document.querySelectorAll('article').length,
                        flightCardArticles: document.querySelectorAll('article.flightCard').length,
                        anyFlightCard: document.querySelectorAll('[class*=flightCard], [class*=flight-card]').length,
                        flightCardPriceValue: document.querySelectorAll('.flightCard__price--value').length,
                        flightLogo: document.querySelectorAll('img[src*="airlines"]').length,
                        anyFlightClass: document.querySelectorAll('[class*=flight]').length,
                        iframes: document.querySelectorAll('iframe').length,
                        loadingSpinners: document.querySelectorAll('[class*=loading]').length,
                        modals: document.querySelectorAll('.modal.show, .modal[style*="display: block"]').length,
                    },
                    sampleClasses: [],
                };
                // Find anything with "flight" in its class and report a sample
                const seen = new Set();
                document.querySelectorAll('[class*=flight]').forEach(el => {
                    const cls = el.className;
                    if (typeof cls === 'string' && !seen.has(cls)) {
                        seen.add(cls);
                        if (result.sampleClasses.length < 20) {
                            result.sampleClasses.push({
                                tag: el.tagName.toLowerCase(),
                                class: cls.substring(0, 120),
                            });
                        }
                    }
                });
                return result;
            }""")

            print()
            print("=" * 70)
            print("STRUCTURE REPORT")
            print("=" * 70)
            print(json.dumps(structure, indent=2, ensure_ascii=False))
            print("=" * 70)

            page.screenshot(path=str(SCREENSHOT_PATH), full_page=True)
            print(f"[probe] Full-page screenshot saved to {SCREENSHOT_PATH}")

            print()
            print("[probe] Done. Inspect the screenshot and the structure report above.")

        except Exception as e:
            import traceback
            print(f"[probe] FATAL: {e}")
            traceback.print_exc()
            try:
                page.screenshot(path=str(SCREENSHOT_PATH))
                print(f"[probe] Crash screenshot saved to {SCREENSHOT_PATH}")
            except Exception:
                pass
        finally:
            if sys.stdin.isatty():
                input("[probe] Press Enter to close the browser...")
            browser.close()


if __name__ == "__main__":
    main()
