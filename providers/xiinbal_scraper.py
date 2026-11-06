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
import re
import time
from datetime import datetime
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

    # Force MXN currency. Xiinbal does GeoIP currency detection on first
    # visit and Railway's egress IP resolves to US → defaults to USD.
    # Same login from a Mexican IP gets MXN. The whole downstream
    # scraper (regexes, `data-hotel-totalprice` interpretation, price
    # caps) assumes MXN, so a USD session silently emitted hotel
    # totals ~30x too low (delta-mode cards) until the safety net
    # PR started dropping them. Click the currency switcher when the
    # current label isn't already Peso Mexicano; #btnChangeCurrency
    # is the "swap to the other currency" link Xiinbal hides under
    # the dropdown.
    try:
        def _read_currency():
            return (page.evaluate(
                "() => document.querySelector('a.change-currency-list')?.textContent.trim() || ''"
            ) or "")
        current_currency = _read_currency()
        if "Peso" not in current_currency:
            # MCP probe of the live currency widget showed what looked
            # like one `a#btnChangeCurrency` is actually MULTIPLE anchors
            # with the same (illegal) id — one per available currency.
            # Each carries `data-target-currency="USD"` / "EUR" / "MXN"
            # / etc. and an inline `onclick="changeCurrency([{name:
            # 'currency', value:'XXX'}])"`. Clicking the first match
            # always landed on USD or EUR; cycling didn't help on the
            # agencies-MX storefront. We now invoke window.changeCurrency
            # directly with MXN, and fall back to clicking the specific
            # anchor with data-target-currency="MXN" if the JS hook
            # isn't exposed.
            for _attempt in range(3):   # the switch sometimes does not take (a US-resolved session stayed in dollars on 2026-11-05): it is asked again, up to three times, before the prices are converted
                result = page.evaluate("""() => {
                    try {
                        if (typeof window.changeCurrency === 'function') {
                            window.changeCurrency([{name: 'currency', value: 'MXN'}]);
                            return 'changeCurrency()';
                        }
                    } catch (e) {}
                    const anchors = document.querySelectorAll('a#btnChangeCurrency, a[id="btnChangeCurrency"]');
                    for (const a of anchors) {
                        if ((a.getAttribute('data-target-currency') || '') === 'MXN'
                            || /Peso\\s*Mexicano|\\bMXN\\b/i.test(a.textContent || '')) {
                            a.click();
                            return 'click-data-target';
                        }
                    }
                    return 'not-found';
                }""")
                try:
                    page.wait_for_function(
                        "() => (document.querySelector('a.change-currency-list')?.textContent || '').includes('Peso')",
                        timeout=8000,
                    )
                except Exception:
                    time.sleep(2)
                new_currency = _read_currency()
                if "Peso" in new_currency:
                    break
                time.sleep(2)
            print(f"[Xiinbal] Currency switch via {result}: '{current_currency}' -> '{new_currency}'", flush=True)
            CURRENCY["peso"] = "Peso" in new_currency
            if "Peso" not in new_currency:
                print("[Xiinbal] WARNING: currency did not flip to Peso — agency may not have MXN enabled on this account/region.", flush=True)
        else:
            CURRENCY["peso"] = True
            print(f"[Xiinbal] Currency already MXN ({current_currency})", flush=True)
    except Exception as e:
        print(f"[Xiinbal] Currency switch failed: {e}", flush=True)

    return True


# City name → IATA lookup for the handful of destinations + origins we
# scrape. Used for route-based direction detection and for forcing a
# specific origin airport when the client explicitly asked for CDMX
# (which the portal would otherwise resolve to NLU/AIFA as cheapest).
_CITY_IATA = {
    "cancun": "CUN", "cancún": "CUN",
    "ciudad de mexico": "MEX", "ciudad de méxico": "MEX", "cdmx": "MEX",
    "aicm": "MEX", "mexico": "MEX", "méxico": "MEX",
    "monterrey": "MTY", "guadalajara": "GDL",
    "los cabos": "SJD", "puerto vallarta": "PVR",
    "huatulco": "HUX", "mazatlan": "MZT", "mazatlán": "MZT", "leon": "BJX",
    "aifa": "NLU", "toluca": "TLC",
}


def _city_to_iata(name):
    return _CITY_IATA.get((name or "").strip().lower(), "")


def _is_aicm_request(raw):
    """Did the client explicitly ask for the AICM/Benito Juárez airport?"""
    v = (raw or "").strip().lower()
    return v in ("ciudad de mexico", "ciudad de méxico", "cdmx", "aicm", "mex")


def _forced_origin_iata(ciudad_salida_raw):
    """Return the IATA code we should force the portal to use for
    the origin, or empty string if the client didn't pin a specific
    airport. Any ciudad_salida that maps to an IATA via _CITY_IATA
    is treated as a hard ask — the portal otherwise picks the cheapest
    metro-area airport (e.g. NLU over MEX when the client said CDMX).
    """
    return _city_to_iata(ciudad_salida_raw)


def _needs_flights(quote_request):
    """Determine if flight+hotel tab should be used."""
    tipo = (quote_request.get("tipo") or "").lower()
    ciudad_salida = (quote_request.get("ciudad_salida") or "").strip()
    flight_keywords = ["vuelo", "flight", "paquete", "transporte"]
    has_flight_keyword = any(w in tipo for w in flight_keywords)
    # Trigger flight+hotel when ciudad_salida is explicitly provided OR tipo mentions flights
    return has_flight_keyword or bool(ciudad_salida)


from providers.flight_filter import filter_flight_options as _filter_flights_to_civil_hours


def _force_flight_via_picker(page, origin_iata, dest_iata):
    """COMMIT the MEX selection on Xiinbal's picker pages and land on
    the hotel list page with portal-exact pricing. Flow:

        vmash → Otras opciones → flightPosition=0 (ida)
        apply (IATA) filter → scrape ida → click cheapest ida's Seleccionar
        flightPosition=1 (vuelta) [either auto-advance or direct URL]
        apply (IATA) filter → scrape vuelta → click cheapest vuelta's Seleccionar
        wait for wizard to advance → if on summary, navigate back to
        /accommodation/accommodationCityAvail.xhtml

    Returns (flights, landed_on_hotels). `landed_on_hotels=True` means
    hotel prices in the DOM are now computed against the MEX combo;
    the caller can skip the usual vmash→hotels Continuar click. On
    any failure returns the flights scraped so far plus False, and the
    caller handles the price-approximate fallback.
    """
    vmash_url = page.url
    print(f"[Xiinbal] Picker fallback: attempting from {vmash_url}", flush=True)

    clicked = page.evaluate(r"""() => {
        const links = Array.from(document.querySelectorAll('a, button'));
        for (const l of links) {
            if (!l.offsetParent) continue;
            const t = (l.textContent || '').trim().toLowerCase();
            if (t === 'otras opciones' || t === 'otras opciones de vuelo'
                || t.startsWith('ver todos los vuelos') || t === 'cambiar vuelo'
                || t === 'cambiar vuelos') {
                l.scrollIntoView({block: 'center'});
                l.click();
                return t;
            }
        }
        return null;
    }""")
    if not clicked:
        print("[Xiinbal] Picker: no 'Otras opciones' link — aborting", flush=True)
        return [], False
    print(f"[Xiinbal] Picker: clicked '{clicked}'", flush=True)
    time.sleep(5)
    try:
        page.wait_for_load_state("networkidle", timeout=15000)
    except Exception:
        pass
    try:
        page.screenshot(path="static/debug_xiinbal_picker_ida.png", full_page=True)
    except Exception:
        pass
    picker_url = page.url
    print(f"[Xiinbal] Picker: URL after nav = {picker_url}", flush=True)

    _apply_airport_filter(page, origin_iata)
    try:
        page.wait_for_load_state("networkidle", timeout=10000)
    except Exception:
        pass
    time.sleep(2)
    ida_cards = _extract_filtered_flight_cards(page, dest_iata)
    ida_cards = [f for f in ida_cards if not (f.get("direction") or "").startswith("vuelta")]
    print(f"[Xiinbal] Picker: {len(ida_cards)} ida legs after filter", flush=True)
    for i, f in enumerate(ida_cards):
        print(f"[Xiinbal]   ida[{i}] {f.get('airline'):<25} {f.get('departure_time'):>5} {f.get('departure_airport')}->{f.get('arrival_airport')} ${f.get('package_price') or 0:,.0f} pd={f.get('portal_default')}", flush=True)
    if not ida_cards:
        return [], False

    # Pick order: 1) portal's highlighted default MEX card (if
    # present) → guarantees our price matches the agent's manual
    # click-through. 2) otherwise cheapest MEX in civil hours.
    # 3) otherwise any MEX.
    from providers.flight_filter import is_civil as _is_civil_time
    def _matches_origin(f):
        return (f.get("departure_airport") or "").upper() == origin_iata.upper()
    mex_ida = [f for f in ida_cards if _matches_origin(f)]
    portal_default = next((f for f in mex_ida if f.get("portal_default")), None)
    # Portal's pick pattern (observed): among MEX civil flights,
    # choose the one whose arrival is closest to hotel check-in
    # (~15:00). Time-anchor proximity beats raw price. Falls back
    # to cheapest if no arrival_time is available.
    from providers.flight_filter import score_flight as _score_time
    civil_matches = [f for f in mex_ida if not f.get("selected") and _is_civil_time(f)]
    if portal_default:
        chosen_ida = portal_default
        print(f"[Xiinbal] Picker: using portal-default ida {chosen_ida.get('airline')} {chosen_ida.get('departure_time')}", flush=True)
    elif civil_matches:
        chosen_ida = sorted(civil_matches, key=lambda f: (_score_time(f), f.get("package_price") or 10**9))[0]
        print(f"[Xiinbal] Picker: closest-to-check-in MEX ida: {chosen_ida.get('airline')} {chosen_ida.get('departure_time')}->{chosen_ida.get('arrival_time')} (score={_score_time(chosen_ida)})", flush=True)
    elif mex_ida:
        chosen_ida = sorted(mex_ida, key=lambda f: f.get("package_price") or 10**9)[0]
    else:
        print(f"[Xiinbal] Picker: no commitable {origin_iata} ida — keeping read-only result", flush=True)
        return ida_cards, False
    chosen_ida["selected"] = True
    print(f"[Xiinbal] Picker: committing ida {chosen_ida.get('airline')} {chosen_ida.get('departure_time')} {chosen_ida.get('departure_airport')}->{chosen_ida.get('arrival_airport')}", flush=True)
    # Click the chosen card by its stable Seleccionar button id —
    # bypasses airline-text matching that was failing on multi-line
    # name-company elements.
    ida_btn_id = chosen_ida.get("select_btn_id") or ""
    if ida_btn_id:
        clicked_ok = page.evaluate(r"""(id) => {
            const el = document.getElementById(id);
            if (!el || !el.offsetParent) return false;
            el.scrollIntoView({block: 'center'});
            el.click();
            return true;
        }""", ida_btn_id)
        print(f"[Xiinbal] Picker: ida click by id {ida_btn_id[-50:]}: {clicked_ok}", flush=True)
        if not clicked_ok:
            _click_flight_card(page, chosen_ida)
    else:
        _click_flight_card(page, chosen_ida)
    time.sleep(6)
    try:
        page.wait_for_load_state("networkidle", timeout=15000)
    except Exception:
        pass
    print(f"[Xiinbal] Picker: URL after ida commit = {page.url}", flush=True)
    _survey_page_buttons(page, "after ida commit")

    # Vuelta step. Xiinbal's Seleccionar button is literally
    # `selectAndContinueToAccommodation` — it commits the current
    # leg AND swaps the same URL's cards to the next direction.
    # Forcing a URL change would reset the whole wizard. Let the
    # portal handle transitions naturally.
    vuelta_cards = []
    # Re-apply airport filter (not always sticky across the step swap).
    _apply_airport_filter(page, origin_iata)
    time.sleep(2)
    try:
        page.screenshot(path="static/debug_xiinbal_picker_vuelta.png", full_page=True)
    except Exception:
        pass
    v_raw = _extract_filtered_flight_cards(page, dest_iata)
    vuelta_cards = [f for f in v_raw if (f.get("direction") or "").startswith("vuelta")]
    print(f"[Xiinbal] Picker: {len(vuelta_cards)} vuelta legs after filter (same URL)", flush=True)
    # Vuelta: prefer portal-default, then closest-to-checkout
    # (~12:00 anchor via score_flight), then any.
    def _vuelta_origin(f):
        return (f.get("arrival_airport") or "").upper() == origin_iata.upper()
    mex_vuelta = [f for f in vuelta_cards if _vuelta_origin(f)]
    vuelta_portal = next((f for f in mex_vuelta if f.get("portal_default")), None)
    vuelta_civil = [f for f in mex_vuelta if _is_civil_time(f)]
    # Priority:
    #   1. Portal default if it's civil-hours (best: matches portal exactly)
    #   2. Any civil-hours MEX vuelta (prefer civilized times over portal exactness)
    #   3. Portal default even if pre-dawn (last resort, will raise pill)
    #   4. Any MEX vuelta
    if vuelta_portal and _is_civil_time(vuelta_portal):
        vuelta_commitable = [vuelta_portal]
        print(f"[Xiinbal] Picker: portal-default vuelta is civil — using {vuelta_portal.get('airline')} {vuelta_portal.get('departure_time')}", flush=True)
    elif vuelta_civil:
        vuelta_commitable = sorted(vuelta_civil, key=lambda f: (_score_time(f), f.get("package_price") or 10**9))
        print(f"[Xiinbal] Picker: portal default pre-dawn or missing — preferring civil from {len(vuelta_civil)} options", flush=True)
    elif vuelta_portal:
        vuelta_commitable = [vuelta_portal]
        print(f"[Xiinbal] Picker: no civil vuelta — falling back to portal default at {vuelta_portal.get('departure_time')} (will raise pre-dawn warning)", flush=True)
    else:
        vuelta_commitable = mex_vuelta
    if vuelta_commitable:
        vu_sorted = sorted(vuelta_commitable, key=lambda f: f.get("package_price") or 10**9)
        chosen_vuelta = vu_sorted[0]
        chosen_vuelta["selected"] = True
        print(f"[Xiinbal] Picker: committing vuelta {chosen_vuelta.get('airline')} {chosen_vuelta.get('departure_time')} {chosen_vuelta.get('departure_airport')}->{chosen_vuelta.get('arrival_airport')}", flush=True)
        vuelta_btn_id = chosen_vuelta.get("select_btn_id") or ""
        if vuelta_btn_id:
            vcommit = page.evaluate(r"""(id) => {
                const el = document.getElementById(id);
                if (!el || !el.offsetParent) return {clicked: false};
                el.scrollIntoView({block: 'center'});
                el.click();
                return {clicked: true, id};
            }""", vuelta_btn_id)
        else:
            vcommit = page.evaluate(r"""() => {
                const btns = Array.from(document.querySelectorAll(
                    'a.dev-select-and-continu, a[id*=selectAndContinueToAccommodation]'
                ));
                for (const b of btns) {
                    if (!b.offsetParent) continue;
                    const t = (b.textContent || '').trim().toLowerCase();
                    if (t.startsWith('seleccionar') && !t.includes('tarifa')) {
                        b.scrollIntoView({block: 'center'});
                        b.click();
                        return {clicked: true, id: b.id, text: t};
                    }
                }
                return {clicked: false};
            }""")
        print(f"[Xiinbal] Picker: vuelta commit click → {vcommit}", flush=True)
        time.sleep(8)
        try:
            page.wait_for_load_state("networkidle", timeout=20000)
        except Exception:
            pass
        print(f"[Xiinbal] Picker: URL after vuelta commit = {page.url}", flush=True)
        _survey_page_buttons(page, "after vuelta commit")

    # After BOTH Seleccionar clicks, Xiinbal typically lands on
    # summary.xhtml. We don't click further Confirmar — that'd push
    # into the confirm/pay flow. Go straight to the breadcrumb to
    # navigate back to the hotel list with the MEX selection intact.
    landed_on_hotels = "accommodation" in page.url

    # If wizard clicks landed us on summary/confirm, click the actual
    # wizard BREADCRUMB (class c-breadcrumb__link) for "Transporte +
    # Alojamiento" — not the site-nav "Hoteles" submenu link which
    # has the wrong class and leads to a fresh search.
    if not landed_on_hotels and ("summary" in page.url or "confirm" in page.url or "resumen" in page.url.lower()):
        print("[Xiinbal] Picker: on summary, clicking breadcrumb back to Transporte + Alojamiento", flush=True)
        crumb = page.evaluate(r"""() => {
            // Scope to breadcrumb link class to avoid matching the
            // site-header "Hoteles" nav which resets the search.
            const crumbs = Array.from(document.querySelectorAll('a.c-breadcrumb__link, .c-breadcrumb a'));
            for (const c of crumbs) {
                if (!c.offsetParent) continue;
                const t = (c.textContent || '').trim().toLowerCase();
                if (t === 'transporte + alojamiento' || t === 'alojamiento') {
                    c.scrollIntoView({block: 'center'});
                    c.click();
                    return t;
                }
            }
            return null;
        }""")
        if crumb:
            print(f"[Xiinbal] Picker: breadcrumb clicked '{crumb}'", flush=True)
            time.sleep(8)
            try:
                page.wait_for_load_state("networkidle", timeout=20000)
            except Exception:
                pass
            print(f"[Xiinbal] Picker: URL after breadcrumb = {page.url}", flush=True)
            landed_on_hotels = "accommodation" in page.url
        else:
            print("[Xiinbal] Picker: no breadcrumb link found with correct class", flush=True)

    try:
        page.screenshot(path="static/debug_xiinbal_picker_after_commit.png", full_page=True)
    except Exception:
        pass

    combined = ida_cards + vuelta_cards
    # Stash a flag so downstream knows we reached hotels with MEX
    # pricing — callers can then skip the usual Continuar click and
    # scrape hotels straight from the current page.
    if combined:
        combined[0]["_landed_on_hotels"] = landed_on_hotels
    return combined, landed_on_hotels


def _fetch_hotel_rate_options(page, hotel_name):
    """From the accommodation list, open a specific hotel's detail
    page and scrape EVERY rate row shown under Habitaciones (room +
    board + conditions + displayed package total + any badges like
    'deal of the day'). The displayed price on Xiinbal's rate rows
    equals the committed summary total for that rate, verified
    against the portal ($13,959 pp on detail → $41,877 total on
    summary for the cheapest Krystal Grand rate). So we can skip
    the expensive per-rate commit roundtrip and return the rate
    list directly.

    Returns a list of dicts:
        {"room_type", "board", "cancellation", "badges",
         "price_per_person", "price_total"}
    sorted cheapest-first. Returns [] on any failure. Navigates
    back to the accommodation list before returning.
    """
    list_url = page.url
    target_lc = (hotel_name or "").strip().lower()
    if not target_lc:
        return []

    # Click "Ver opciones" on the hotel card matching the name.
    clicked = page.evaluate(r"""(target) => {
        const cards = Array.from(document.querySelectorAll('[data-hotelname], .c-card--accommodation, [class*=hotel-card], [class*=accommodation]'));
        for (const card of cards) {
            const nm = (card.getAttribute('data-hotelname') || '').trim().toLowerCase();
            const txt = (card.innerText || '').toLowerCase();
            if (nm === target || txt.indexOf(target) !== -1) {
                const btns = Array.from(card.querySelectorAll('a, button'));
                for (const b of btns) {
                    if (!b.offsetParent) continue;
                    const t = (b.textContent || '').trim().toLowerCase();
                    if (t.startsWith('ver opcion')) {
                        b.scrollIntoView({block: 'center'});
                        b.click();
                        return true;
                    }
                }
            }
        }
        return false;
    }""", target_lc)
    if not clicked:
        print(f"[Xiinbal]     rates: Ver opciones not found for '{hotel_name[:40]}'", flush=True)
        return []
    time.sleep(5)
    try:
        page.wait_for_load_state("networkidle", timeout=15000)
    except Exception:
        pass

    # Activate Habitaciones tab (some hotels default to overview).
    page.evaluate(r"""() => {
        const tabs = Array.from(document.querySelectorAll('a.dev-go-to-section-rooms, a[class*=dev-go-to-section-rooms]'));
        for (const t of tabs) {
            if (t.offsetParent) { t.scrollIntoView({block: 'center'}); t.click(); return true; }
        }
        return false;
    }""")
    time.sleep(3)

    detail_url = page.url
    # First pass: extract metadata for each rate row (no price math
    # yet — the visible "+X MXN" is a DIFFERENCE, not a total).
    #
    # CRITICAL: the portal pre-selects one rate ("Tu selección") which
    # carries a "Continuar" button instead of "Elegir". The agent sees
    # THAT rate's total as the headline, so we include it first in the
    # rate list even though the DOM button text differs.
    rates = page.evaluate(r"""() => {
        const clean = s => (s || '').replace(/\s+/g, ' ').trim();
        const ctaSelector = 'a.dev-select-combination-and-continue, a[id*=selectLinkAndContinue], a[class*=dev-select-combination]';
        const allCtas = Array.from(document.querySelectorAll(ctaSelector))
            .filter(el => el.offsetParent && /^(elegir|continuar)$/i.test((el.textContent || '').trim()));
        // Preselected row (Tu selección) first — its button text is
        // "Continuar" rather than "Elegir". Everything else next.
        const preselected = allCtas.filter(el => /^continuar$/i.test((el.textContent || '').trim()));
        const elegirs = preselected.concat(
            allCtas.filter(el => /^elegir$/i.test((el.textContent || '').trim()))
        );

        const out = [];
        elegirs.forEach((btn, idx) => {
            // Walk up to find a container that holds the room
            // info — typically 4-8 levels up where class contains
            // "booking-option" or "room".
            let row = btn;
            for (let i = 0; i < 8; i++) {
                if (!row.parentElement) break;
                row = row.parentElement;
                const cls = (row.className || '').toLowerCase();
                if (cls.includes('booking-option') || cls.includes('room-option') || cls.includes('rate') || cls.includes('c-accomo')) break;
            }
            const rowText = row.innerText || '';
            // Try to pull room name — first short line or element
            // labelled as heading / name.
            const nameEl = row.querySelector('[class*=room-name], [class*=roomName], h2, h3, h4, strong');
            const roomType = clean(nameEl ? nameEl.textContent : rowText.split('\n')[0] || '');
            // Board: search common strings.
            let board = '';
            const lower = rowText.toLowerCase();
            if (/todo incluido|all inclusive/.test(lower)) board = 'Todo Incluido';
            else if (/desayuno/.test(lower)) board = 'Desayuno';
            else if (/media pensi[oó]n/.test(lower)) board = 'Media Pension';
            else if (/pensi[oó]n completa/.test(lower)) board = 'Pension Completa';
            else if (/solo (alojamiento|hospedaje|habitaci)/.test(lower)) board = 'Solo Hospedaje';
            // Cancellation.
            let cancellation = '';
            if (/cancelaci[oó]n gratuita|cancelaci[oó]n gratis/i.test(rowText)) cancellation = 'Cancelación gratuita';
            else if (/no reembolsable|no\s*refundable/i.test(rowText)) cancellation = 'No reembolsable';
            // Badges (deal of the day, oferta, etc).
            const badges = [];
            if (/deal of the day/i.test(rowText)) badges.push('Deal of the day');
            if (/oferta/i.test(rowText)) badges.push('Oferta');
            if (/promo/i.test(rowText)) badges.push('Promo');
            if (/descuento/i.test(rowText)) badges.push('Descuento');
            // Capture the Elegir button's unique id so we can re-click
            // it after returning from summary for the NEXT rate. JSF
            // ids follow `booking-options:j_id_ry:IDX:j_id_rz:j_id_t3:0:j_id_t5:selectLinkAndContinue`.
            const btnId = btn.id || '';
            out.push({
                idx,
                room_type: roomType.slice(0, 120),
                board,
                cancellation,
                badges,
                btn_id: btnId,
                price_total: 0,  // filled per-rate by the commit loop
            });
        });
        return out;
    }""")

    # Per-rate commit loop: for each scraped rate, click its Elegir,
    # read the summary page's Precio total (the real portal number),
    # navigate back to the detail page, repeat.
    # Before per-rate commits, try to expand every "Ver más tarifas"
    # / "Seleccionar tarifa" button so hidden fare families (LIGHT,
    # CLASSIC, PREMIER, "Deal of the day" variants) become part of
    # the rate list. Those hidden tiers are often where the portal's
    # displayed price actually lives.
    try:
        expanded = page.evaluate(r"""() => {
            const btns = Array.from(document.querySelectorAll(
                'a[id*=openMoreFares], a[class*=collapse-button--fares], a.c-transport__collapse-button--fares'
            ));
            let n = 0;
            for (const b of btns) {
                if (!b.offsetParent) continue;
                const t = (b.textContent || '').trim().toLowerCase();
                if (t.includes('tarifa') || t.includes('ver más') || t.includes('ver mas')) {
                    b.click();
                    n += 1;
                }
            }
            return n;
        }""")
        if expanded:
            print(f"[Xiinbal]     rates: expanded {expanded} fare-family panels", flush=True)
            time.sleep(2)
            # Re-scrape the rate list now that more rows are visible.
            extra_rates = page.evaluate(r"""() => {
                const clean = s => (s || '').replace(/\s+/g, ' ').trim();
                const ctaSelector = 'a.dev-select-combination-and-continue, a[id*=selectLinkAndContinue], a[class*=dev-select-combination]';
                const allCtas = Array.from(document.querySelectorAll(ctaSelector))
                    .filter(el => el.offsetParent && /^(elegir|continuar)$/i.test((el.textContent || '').trim()));
                const preselected = allCtas.filter(el => /^continuar$/i.test((el.textContent || '').trim()));
                const elegirs = preselected.concat(
                    allCtas.filter(el => /^elegir$/i.test((el.textContent || '').trim()))
                );
                const known = new Set();
                const out = [];
                elegirs.forEach((btn, idx) => {
                    if (known.has(btn.id)) return;
                    known.add(btn.id);
                    let row = btn;
                    for (let j = 0; j < 8; j++) {
                        if (!row.parentElement) break;
                        row = row.parentElement;
                        const cls = (row.className || '').toLowerCase();
                        if (cls.includes('booking-option') || cls.includes('room-option') || cls.includes('rate') || cls.includes('c-accomo')) break;
                    }
                    const rowText = row.innerText || '';
                    const nameEl = row.querySelector('[class*=room-name], [class*=roomName], h2, h3, h4, strong');
                    const roomType = clean(nameEl ? nameEl.textContent : rowText.split('\n')[0] || '');
                    let board = '';
                    const lower = rowText.toLowerCase();
                    if (/todo incluido|all inclusive/.test(lower)) board = 'Todo Incluido';
                    else if (/desayuno/.test(lower)) board = 'Desayuno';
                    let cancellation = '';
                    if (/cancelaci[oó]n gratuita|cancelaci[oó]n gratis/i.test(rowText)) cancellation = 'Cancelación gratuita';
                    else if (/no reembolsable/i.test(rowText)) cancellation = 'No reembolsable';
                    const badges = [];
                    if (/deal of the day/i.test(rowText)) badges.push('Deal of the day');
                    if (/oferta/i.test(rowText)) badges.push('Oferta');
                    if (/promo/i.test(rowText)) badges.push('Promo');
                    if (/tarifa publica|tarifa pública|pública/i.test(rowText)) badges.push('Tarifa pública');
                    if (/light|classic|premier|flex/i.test(rowText)) {
                        const m = rowText.match(/\b(light|classic|premier|flex\w*)\b/i);
                        if (m) badges.push(m[1].toUpperCase());
                    }
                    out.push({idx, room_type: roomType.slice(0, 120), board, cancellation, badges, btn_id: btn.id || '', price_total: 0});
                });
                return out;
            }""")
            if extra_rates and len(extra_rates) > len(rates):
                print(f"[Xiinbal]     rates: found {len(extra_rates)} rates after expansion (was {len(rates)})", flush=True)
                rates = extra_rates
    except Exception as e:
        print(f"[Xiinbal]     rates: fare-family expansion failed: {e}", flush=True)

    if rates:
        # Keep a conservative cap so watchdog doesn't fire. Fare
        # expansion above may surface extra rates; we still only
        # price the first 4 by default.
        max_rates_to_price = 4
        rates_to_price = rates[:max_rates_to_price]
        print(f"[Xiinbal]     rates: committing {len(rates_to_price)}/{len(rates)} to fetch totals...", flush=True)
        for ri, rate in enumerate(rates_to_price):
            btn_id = rate.get("btn_id") or ""
            if not btn_id:
                continue
            # Click the specific rate's Elegir by id.
            clicked_rate = page.evaluate(r"""(id) => {
                const el = document.getElementById(id);
                if (!el || !el.offsetParent) return false;
                el.scrollIntoView({block: 'center'});
                el.click();
                return true;
            }""", btn_id)
            if not clicked_rate:
                print(f"[Xiinbal]     rate {ri}: Elegir id {btn_id[:60]} not clickable", flush=True)
                continue
            # Wait for summary.
            time.sleep(6)
            try:
                page.wait_for_load_state("networkidle", timeout=15000)
            except Exception:
                pass

            total = page.evaluate(r"""() => {
                const text = document.body.innerText || '';
                const m = text.match(/([\d,.]+)\s*MXN\s*Precio total/i)
                      || text.match(/Precio total[^\d]*([\d,.]+)\s*MXN/i);
                return m ? parseFloat(m[1].replace(/,/g, '')) : 0;
            }""") or 0
            rate["price_total"] = total
            print(f"[Xiinbal]     rate {ri}: '{(rate.get('room_type') or '')[:40]}' → ${total:,.0f}", flush=True)
            # Navigate back to the hotel detail page (not the list —
            # that'd lose rate context and force another Ver opciones
            # click). Direct-URL nav preserves session.
            if ri < len(rates_to_price) - 1:
                try:
                    page.goto(detail_url, wait_until="domcontentloaded", timeout=30000)
                    time.sleep(4)
                    try:
                        page.wait_for_load_state("networkidle", timeout=10000)
                    except Exception:
                        pass
                    # Re-activate Habitaciones tab if needed.
                    page.evaluate(r"""() => {
                        const tabs = Array.from(document.querySelectorAll('a.dev-go-to-section-rooms, a[class*=dev-go-to-section-rooms]'));
                        for (const t of tabs) {
                            if (t.offsetParent) { t.scrollIntoView({block: 'center'}); t.click(); return true; }
                        }
                        return false;
                    }""")
                    time.sleep(2)
                except Exception as e:
                    print(f"[Xiinbal]     rate {ri}: detail re-nav failed: {e}", flush=True)
                    break

    # Return to the hotel list via the breadcrumb.
    returned = page.evaluate(r"""() => {
        const crumbs = Array.from(document.querySelectorAll('a.c-breadcrumb__link, .c-breadcrumb a'));
        for (const c of crumbs) {
            if (!c.offsetParent) continue;
            const t = (c.textContent || '').trim().toLowerCase();
            if (t === 'transporte + alojamiento' || t === 'alojamiento') {
                c.click();
                return t;
            }
        }
        return null;
    }""")
    time.sleep(4)
    try:
        page.wait_for_load_state("networkidle", timeout=15000)
    except Exception:
        pass
    if not returned or "accommodation" not in page.url:
        try:
            page.goto(list_url, wait_until="domcontentloaded", timeout=30000)
            time.sleep(3)
        except Exception:
            pass

    # Rate-ordering heuristic aligned with what the portal features:
    #   1. Rates tagged "Deal of the day" / "Oferta" / "Promo" /
    #      "Descuento" first — these are what the portal highlights
    #      on the summary page the agent sees.
    #   2. Otherwise preserve DOM order (Xiinbal's detail page lists
    #      rates in portal-display order).
    # Sorting by raw cheapest total was surfacing a sibling LIGHT
    # tier ~1-2% cheaper than the portal's featured rate, which made
    # the hotel card's headline drift from the portal screenshot.
    rates = [r for r in (rates or []) if r.get("price_total", 0) > 0]
    def _featured_priority(r):
        badges = [str(b).lower() for b in (r.get("badges") or [])]
        blob = " ".join(badges)
        if any(k in blob for k in ("deal of the day", "oferta", "promo", "descuento")):
            return 0
        return 1
    # stable sort — preserves DOM order within each priority bucket
    rates.sort(key=_featured_priority)
    for r in rates:
        r.pop("_price_candidates", None)
    return rates


def _survey_page_buttons(page, label):
    """Dump all visible buttons/links on the current page so log
    readers can spot the right wizard Continuar selector."""
    try:
        btns = page.evaluate(r"""() => {
            const out = [];
            const seen = new Set();
            const els = Array.from(document.querySelectorAll('a, button, [role=button], input[type=submit]'));
            for (const el of els) {
                if (!el.offsetParent) continue;
                const t = ((el.textContent || el.value || '') + '').trim();
                if (!t || t.length > 50) continue;
                const key = t.toLowerCase();
                if (seen.has(key)) continue;
                seen.add(key);
                out.push({text: t, tag: el.tagName, cls: (el.className || '').slice(0, 90), id: (el.id || '').slice(0, 80)});
                if (out.length >= 40) break;
            }
            return out;
        }""")
        print(f"[Xiinbal] button survey ({label}): {btns}", flush=True)
    except Exception as e:
        print(f"[Xiinbal] button survey ({label}) error: {e}", flush=True)


def _click_wizard_next(page, context=""):
    """Click the page-level wizard advance button (NOT a per-card
    Seleccionar). Prefers Continuar / Siguiente / Confirmar over
    any per-flight CTAs."""
    keywords = ['continuar', 'siguiente', 'aceptar', 'confirmar', 'next']
    clicked = page.evaluate(r"""(keywords) => {
        const match = t => {
            const lc = (t || '').trim().toLowerCase();
            return keywords.some(k => lc === k || lc.startsWith(k));
        };
        // Skip Seleccionar — that's per-card. We want page-wide
        // wizard advance buttons only.
        const inHeader = el => {
            while (el) {
                const cls = (el.className || '').toLowerCase();
                if (cls.includes('c-transport') || cls.includes('flight-option')
                    || cls.includes('card') || cls.includes('hotel')) return true;
                el = el.parentElement;
            }
            return false;
        };
        const btns = Array.from(document.querySelectorAll('a, button, [role=button], input[type=submit]'));
        // Prefer outside per-card containers.
        for (const b of btns) {
            if (!b.offsetParent) continue;
            if (inHeader(b)) continue;
            const t = ((b.textContent || b.value || '') + '').trim().toLowerCase();
            if (match(t)) {
                b.scrollIntoView({block: 'center'});
                b.click();
                return {label: t, scope: 'page_level'};
            }
        }
        // Fallback: allow per-card if that's all we find.
        for (const b of btns) {
            if (!b.offsetParent) continue;
            const t = ((b.textContent || b.value || '') + '').trim().toLowerCase();
            if (match(t)) {
                b.scrollIntoView({block: 'center'});
                b.click();
                return {label: t, scope: 'any'};
            }
        }
        return null;
    }""", keywords)
    if clicked:
        print(f"[Xiinbal] Wizard next: '{clicked.get('label')}' ({clicked.get('scope')}) ({context})", flush=True)
    else:
        print(f"[Xiinbal] Wizard next: no button found ({context})", flush=True)
    return bool(clicked)


def _click_flight_continue(page, context=""):
    """Click the next/continue button on Xiinbal's flight-picker page
    to advance from ida selection to vuelta, or from vuelta back to
    the vmash summary. Looks for a primary CTA with text like
    Continuar / Siguiente / Aceptar."""
    keywords = ['continuar', 'siguiente', 'aceptar', 'confirmar', 'next']
    clicked = page.evaluate(r"""(keywords) => {
        const match = t => {
            const lc = (t || '').trim().toLowerCase();
            return keywords.some(k => lc === k || lc.startsWith(k));
        };
        const btns = Array.from(document.querySelectorAll('a, button, [role=button], input[type=submit]'));
        for (const b of btns) {
            if (!b.offsetParent) continue;
            if (match(b.textContent || b.value || '')) {
                b.scrollIntoView({block: 'center'});
                b.click();
                return (b.textContent || b.value || '').trim().toLowerCase().slice(0,30);
            }
        }
        return null;
    }""", keywords)
    if clicked:
        print(f"[Xiinbal] Picker: continue button '{clicked}' clicked ({context})", flush=True)
    else:
        print(f"[Xiinbal] Picker: no continue button found ({context})", flush=True)
    return bool(clicked)


def _click_flight_card(page, leg):
    """Click the Seleccionar button of the flight card whose
    airline + time + route matches `leg`. Prefers buttons whose text
    literally says Seleccionar/Elegir — a page-wide button match
    would risk picking some generic CTA instead of committing the
    selection."""
    key = {
        "airline": leg.get("airline", ""),
        "dep_time": leg.get("departure_time", ""),
        "dep_ap": leg.get("departure_airport", ""),
        "arr_ap": leg.get("arrival_airport", ""),
    }
    result = page.evaluate(r"""(k) => {
        const clean = s => (s || '').replace(/\s+/g, ' ').replace(/\s*-\s*[A-Z]{1,3}\s*\d+.*$/, '').trim();
        const cards = Array.from(document.querySelectorAll('.c-transport, .c-transport--selected, [class*=flight-option]'));
        for (const card of cards) {
            const nameEl = card.querySelector('.c-transport-journey__name-company, [class*=name-company]');
            const airline = clean(nameEl ? nameEl.textContent : '');
            const timeEls = card.querySelectorAll('.c-transport-journey__point-head b, [class*=point-head] b');
            const times = Array.from(timeEls).map(t => (t.textContent || '').trim()).filter(t => t.match(/\d{1,2}:\d{2}/));
            const pointInfos = card.querySelectorAll('.c-transport-journey__point-info, [class*=point-info]');
            const airports = Array.from(pointInfos).map(p => {
                const m = p.textContent.match(/\(([A-Z]{3})\)/);
                return m ? m[1] : '';
            }).filter(a => a);
            if (airline === k.airline && times[0] === k.dep_time
                    && airports[0] === k.dep_ap && airports[1] === k.arr_ap) {
                // Survey the card's clickables so the log reveals
                // what the portal renders if none commit a selection.
                const clickables = Array.from(card.querySelectorAll('a, button, [role=button]'))
                    .filter(el => el.offsetParent)
                    .map(el => ({text: (el.textContent||'').trim().slice(0,40), cls: (el.className||'').slice(0,80)}));
                // Prefer an explicit Seleccionar/Elegir/Confirmar.
                const keywords = ['seleccionar', 'elegir', 'confirmar selección', 'confirmar seleccion', 'usar'];
                const btns = Array.from(card.querySelectorAll('a, button, [role=button], input[type=submit]'));
                for (const b of btns) {
                    if (!b.offsetParent) continue;
                    const t = ((b.textContent || b.value || '') + '').trim().toLowerCase();
                    if (keywords.some(k => t === k || t.startsWith(k))) {
                        b.scrollIntoView({block: 'center', behavior: 'instant'});
                        b.click();
                        return {clicked: true, via: 'keyword', label: t, card_buttons: clickables};
                    }
                }
                // Fallback: anything in a [class*=selection] wrapper
                // (Xiinbal's `.c-transport__selection` often hosts the
                // Seleccionar CTA as a <a class=c-btn>).
                const selWrap = card.querySelector('[class*=selection]');
                if (selWrap) {
                    const sb = selWrap.querySelector('a, button');
                    if (sb && sb.offsetParent) {
                        sb.scrollIntoView({block: 'center', behavior: 'instant'});
                        sb.click();
                        return {clicked: true, via: 'selection_wrap', card_buttons: clickables};
                    }
                }
                // Last resort: click the card body.
                card.scrollIntoView({block: 'center', behavior: 'instant'});
                card.click();
                return {clicked: true, via: 'card_body', card_buttons: clickables};
            }
        }
        return {clicked: false};
    }""", key)
    print(f"[Xiinbal] _click_flight_card → {result}", flush=True)
    return bool(result and result.get("clicked"))


def _extract_filtered_flight_cards(page, destiata=""):
    """Scrape the flight list currently VISIBLE on the flight-picker
    page into the same shape as _select_flights' main extraction.
    Visibility matters: the portal hides filtered-out cards via CSS
    rather than removing them from the DOM, and grabbing hidden
    cards would re-include the NLU default we're trying to exclude.
    Each card also carries its selectAndContinueToAccommodation
    button id so the caller can click a specific flight without
    relying on textual airline matching (which breaks on Xiinbal's
    multi-line name-company elements)."""
    return page.evaluate(r"""(destIata) => {
        const allCards = Array.from(document.querySelectorAll('.c-transport, .c-transport--selected, [class*=flight-option]'))
            .filter(c => c.offsetParent !== null);
        const clean = s => (s || '').replace(/\s+/g, ' ').trim();
        const parse = (card, fallbackDir) => {
            const nameEl = card.querySelector('.c-transport-journey__name-company, [class*=name-company]');
            let airline = clean(nameEl ? nameEl.textContent : '');
            airline = airline.replace(/\s*-\s*[A-Z]{1,3}\s*\d{2,5}.*$/, '').trim();
            const timeEls = card.querySelectorAll('.c-transport-journey__point-head b, [class*=point-head] b');
            const times = Array.from(timeEls).map(t => clean(t.textContent)).filter(t => t.match(/\d{1,2}:\d{2}/));
            const pointInfos = card.querySelectorAll('.c-transport-journey__point-info, [class*=point-info]');
            const airports = Array.from(pointInfos).map(p => {
                const m = p.textContent.match(/\(([A-Z]{3})\)/);
                return m ? m[1] : '';
            }).filter(a => a);
            const durEl = card.querySelector('.c-transport-journey__path-info, [class*=path-info]');
            const duration = clean(durEl ? durEl.textContent : '');
            const header = card.innerText || '';
            let stops = 0;
            if (header.match(/directo/i)) stops = 0;
            else if (header.match(/(\d)\s*escala/i)) stops = parseInt(RegExp.$1);
            const priceEl = card.querySelector('.c-transport__selection, [class*=selection]');
            let price = 0;
            if (priceEl) {
                const m = priceEl.textContent.match(/([+-]?[\d,.]+)\s*MXN/);
                if (m) price = parseFloat(m[1].replace(/[+,\s]/g, ''));
            }
            const tagEl = card.querySelector('.c-transport__tags, [class*=tags]');
            const tags = clean(tagEl ? tagEl.textContent : '');
            if (!airline && times.length === 0) return null;
            const depAp = airports[0] || '';
            const arrAp = airports[1] || '';
            let direction = fallbackDir;
            if (destIata) {
                if (arrAp === destIata) direction = 'ida';
                else if (depAp === destIata) direction = 'vuelta';
            }
            // Grab the Seleccionar button id so the caller can click
            // this specific card by id instead of by airline/time
            // matching (fragile on multi-line name-company text).
            const selectBtn = card.querySelector('a[id*=selectAndContinueToAccommodation], a[class*=dev-select-and-continue]');
            // Detect whether THIS card is the portal's highlighted
            // default (modifier class `--selected` or text badge
            // "Seleccionad[oa]"). We want to pick this one in the
            // commit step so the scraper's price matches what the
            // agent sees when they click through manually.
            const cardCls = (card.className || '');
            const portalDefault = /--selected/.test(cardCls)
                || /seleccionad[oa]/i.test(card.innerText || '');
            return {
                airline,
                departure_time: times[0] || '',
                arrival_time: times[1] || '',
                departure_airport: depAp,
                arrival_airport: arrAp,
                duration, stops, price,
                package_price: price,
                baggage: tags,
                direction,
                selected: false,
                select_btn_id: selectBtn ? (selectBtn.id || '') : '',
                portal_default: portalDefault,
            };
        };
        const out = [];
        const half = Math.ceil(allCards.length / 2);
        allCards.forEach((card, i) => {
            const parsed = parse(card, i < half ? 'ida' : 'vuelta');
            if (parsed) out.push(parsed);
        });
        return out;
    }""", destiata or "")


def _fetch_flights_with_airport_filter(page, origin_iata, dest_iata, portal_url_hint=""):
    """Drive the Xiinbal wizard to the Edita-flight page, tick the
    origin-airport filter, and return the filtered card list.

    The filter sidebar only appears on the flight-edit page reached
    via: hotel results → pick hotel → review → "Edita" on the ida
    flight block. Heavy flow; every step can fail if Xiinbal tweaks
    its DOM, so callers MUST wrap this in try/except and fall back
    to post-filtering the vmash scrape if this returns an empty list.

    Returns a list of flight cards (same shape as _select_flights)
    or []. Doesn't try to restore the previous wizard state — the
    caller should assume the browser is now on an Edita-flight page
    and navigate away explicitly if it needs the hotel list again.
    """
    if not origin_iata:
        return []

    # Step 1: on the hotel results page, pick the first hotel to
    # advance to the review step. All hotels share the same flight
    # schedule so which one we pick doesn't matter.
    print(f"[Xiinbal] Navigating to flight-edit to apply airport filter {origin_iata}...", flush=True)
    print(f"[Xiinbal]   step1: current URL = {page.url}", flush=True)
    try:
        page.screenshot(path="static/debug_xiinbal_filter_step0.png", full_page=True)
    except Exception:
        pass

    # First, enumerate candidate CTAs so the Railway log shows what
    # the DOM actually offers. Past runs had us guessing at labels.
    try:
        candidates = page.evaluate(r"""() => {
            const out = [];
            const seen = new Set();
            const cards = Array.from(document.querySelectorAll('[data-hotelname], .c-card--accommodation, [class*=hotel-card], [class*=accommodation]'));
            const targets = cards.length
                ? cards.flatMap(c => Array.from(c.querySelectorAll('a, button, [role=button], input[type=submit]')))
                : Array.from(document.querySelectorAll('a, button, [role=button]'));
            for (const b of targets) {
                if (!b.offsetParent) continue;
                const t = (b.textContent || b.value || '').trim();
                if (!t || t.length > 40) continue;
                const key = t.toLowerCase();
                if (seen.has(key)) continue;
                seen.add(key);
                out.push({text: t, tag: b.tagName, cls: (b.className||'').slice(0,80)});
                if (out.length >= 25) break;
            }
            return {in_cards: cards.length, candidates: out};
        }""")
        print(f"[Xiinbal]   step1 CTA survey: {candidates}", flush=True)
    except Exception as e:
        print(f"[Xiinbal]   step1 CTA survey error: {e}", flush=True)

    # Step 1: click "Ver opciones" on the first hotel to advance to
    # the room-selection page. Confirmed by local DOM survey that
    # this is the primary CTA on hotel cards (not "Seleccionar" or
    # "Continuar"). Keep "Seleccionar" as a secondary keyword in case
    # the portal layout varies by flow.
    clicked = page.evaluate(r"""() => {
        const cards = Array.from(document.querySelectorAll('[data-hotelname], .c-card--accommodation, [class*=hotel-card], [class*=accommodation]'));
        const preferred = ['ver opciones', 'ver opción', 'ver tarifas'];
        const secondary = ['seleccionar', 'elegir', 'reservar'];
        const match = (txt, bag) => {
            const t = (txt || '').trim().toLowerCase();
            if (!t) return false;
            return bag.some(k => t === k || t.startsWith(k));
        };
        const tryClick = (el, label, hint='') => {
            if (!el) return null;
            // Some offscreen buttons have offsetParent=null but are
            // real targets once scrolled into view — try a gentle
            // scroll first then re-check.
            try { el.scrollIntoView({block: 'center', behavior: 'instant'}); } catch(e){}
            if (!el.offsetParent) {
                // Still hidden — skip.
                return null;
            }
            el.click();
            return {label, hint, cls: (el.className||'').slice(0,80)};
        };
        // Pass 1: preferred keyword inside a hotel card.
        for (const card of cards) {
            const btns = Array.from(card.querySelectorAll('a, button, [role=button], input[type=submit]'));
            for (const b of btns) {
                if (match(b.textContent, preferred)) {
                    const r = tryClick(b, b.textContent.trim().toLowerCase().slice(0,30), 'preferred_in_card');
                    if (r) return r;
                }
            }
        }
        // Pass 2: preferred keyword page-wide.
        for (const b of document.querySelectorAll('a, button, [role=button], input[type=submit]')) {
            if (match(b.textContent, preferred)) {
                const r = tryClick(b, b.textContent.trim().toLowerCase().slice(0,30), 'preferred_loose');
                if (r) return r;
            }
        }
        // Pass 3: secondary keyword inside a hotel card.
        for (const card of cards) {
            const btns = Array.from(card.querySelectorAll('a, button, [role=button], input[type=submit]'));
            for (const b of btns) {
                if (match(b.textContent, secondary)) {
                    const r = tryClick(b, b.textContent.trim().toLowerCase().slice(0,30), 'secondary_in_card');
                    if (r) return r;
                }
            }
        }
        return null;
    }""")
    print(f"[Xiinbal]   step1: clicked = {clicked}", flush=True)
    if not clicked:
        print("[Xiinbal] No 'Ver opciones' button found on hotel page", flush=True)
        return []
    time.sleep(6)
    try:
        page.wait_for_load_state("networkidle", timeout=20000)
    except Exception:
        pass
    print(f"[Xiinbal]   step1 after: URL = {page.url}", flush=True)
    try:
        page.screenshot(path="static/debug_xiinbal_filter_step1.png", full_page=True)
    except Exception:
        pass

    # Step 2: on the review page, click "Edita" next to the ida
    # flight block. Labels vary by layout version. We enumerate all
    # short-text buttons first so Railway logs tell us what's actually
    # rendered if none of our guesses match.
    try:
        edit_survey = page.evaluate(r"""() => {
            const out = [];
            const seen = new Set();
            const btns = Array.from(document.querySelectorAll('a, button, [role=button]'));
            for (const b of btns) {
                if (!b.offsetParent) continue;
                const t = (b.textContent || '').trim();
                if (!t || t.length > 24) continue;
                const key = t.toLowerCase();
                if (seen.has(key)) continue;
                seen.add(key);
                out.push({text: t, tag: b.tagName, cls: (b.className||'').slice(0,80)});
                if (out.length >= 30) break;
            }
            return out;
        }""")
        print(f"[Xiinbal]   step2 button survey: {edit_survey}", flush=True)
    except Exception as e:
        print(f"[Xiinbal]   step2 survey error: {e}", flush=True)

    clicked_edit = page.evaluate(r"""() => {
        const keywords = ['edita', 'editar', 'cambiar', 'modificar', 'cambiar vuelo', 'cambiar ida', 'cambiar aeropuerto', 'otras opciones', 'ver opciones', 'otras'];
        const match = txt => {
            const t = (txt || '').trim().toLowerCase();
            if (!t) return false;
            return keywords.some(k => t === k || t.startsWith(k));
        };
        // Scope to flight-related containers when possible so we don't
        // accidentally click a hotel Edita.
        const flightBlocks = Array.from(document.querySelectorAll('[class*=flight], [class*=transport], [class*=vuelo], [class*=ida]'));
        for (const blk of flightBlocks) {
            const btns = Array.from(blk.querySelectorAll('a, button, [role=button]'));
            for (const b of btns) {
                if (!b.offsetParent) continue;
                const t = (b.textContent || '').trim().toLowerCase();
                if (match(t)) {
                    b.scrollIntoView({block: 'center', behavior: 'instant'});
                    b.click();
                    return {label: t, scoped: 'flight_block'};
                }
            }
        }
        // Global fallback.
        const all = Array.from(document.querySelectorAll('a, button, [role=button]'));
        for (const b of all) {
            if (!b.offsetParent) continue;
            const t = (b.textContent || '').trim().toLowerCase();
            if (match(t)) {
                b.scrollIntoView({block: 'center', behavior: 'instant'});
                b.click();
                return {label: t, scoped: 'global'};
            }
        }
        return {label: null};
    }""")
    print(f"[Xiinbal]   step2: clicked_edit = {clicked_edit}", flush=True)
    if not clicked_edit or not clicked_edit.get("label"):
        try:
            page.screenshot(path="static/debug_xiinbal_filter_step2_noedit.png", full_page=True)
        except Exception:
            pass
        print("[Xiinbal] No Edita/Cambiar button on review page", flush=True)
        return []
    time.sleep(6)
    try:
        page.wait_for_load_state("networkidle", timeout=20000)
    except Exception:
        pass

    time.sleep(6)
    try:
        page.wait_for_load_state("networkidle", timeout=20000)
    except Exception:
        pass
    print(f"[Xiinbal]   step2 after Edita click: URL = {page.url}", flush=True)
    try:
        page.screenshot(path="static/debug_xiinbal_filter_step2_afteredit.png", full_page=True)
    except Exception:
        pass

    # Step 3: apply the airport filter. Ticks both "Salida desde"
    # and "Llegada a" in one sweep if both are present.
    toggled = _apply_airport_filter(page, origin_iata)
    if not toggled:
        print(f"[Xiinbal] Filter checkbox for {origin_iata} not found on Edita page", flush=True)
        try:
            page.screenshot(path="static/debug_xiinbal_filter_step3_nocheckbox.png", full_page=True)
        except Exception:
            pass

    # Step 4: wait for portal to re-render with filter applied.
    time.sleep(3)
    try:
        page.wait_for_selector('.c-transport, [class*=transport-journey], [class*=flight-option]', timeout=15000)
    except Exception:
        pass
    try:
        page.screenshot(path="static/debug_xiinbal_filter_step4_afterfilter.png", full_page=True)
    except Exception:
        pass

    flights = _extract_filtered_flight_cards(page, dest_iata)
    # Tag every leg as a filter-sourced alternative so the frontend
    # can show them in the Usar dropdown, and so downstream logic
    # can tell them apart from the original vmash selection.
    for f in flights:
        f['source'] = 'airport_filter'
    print(f"[Xiinbal] Filter-page extracted {len(flights)} flight legs for {origin_iata}", flush=True)
    return flights


def _apply_airport_filter(page, iata):
    """Tick the 'Salida desde (IATA)' and/or 'Llegada a (IATA)' filter
    checkboxes in Xiinbal's flight-selection sidebar so the portal
    re-queries with the origin/arrival restricted server-side.

    Returns the number of checkboxes successfully toggled. Safe to
    call on any page — if no matching filter is present, returns 0
    and the caller falls back to post-filtering the scraped data.
    """
    if not iata:
        return 0
    # Diagnostic pass: survey filter-looking text on the page so we
    # can see in Railway logs what's actually there.
    try:
        survey = page.evaluate(r"""(iata) => {
            const needle = '(' + iata.toUpperCase() + ')';
            const filters = Array.from(document.querySelectorAll('label, li, [class*=facet], [class*=filter], [class*=chkbox]'));
            const matching = [];
            let total = 0;
            for (const el of filters) {
                const text = (el.innerText || el.textContent || '').trim();
                if (!text || text.length > 120) continue;
                total += 1;
                const upper = text.toUpperCase();
                if (upper.includes('AEROPUERTO') || upper.includes('SALIDA') || upper.includes('LLEGADA') || upper.includes(needle) || upper.includes('AIFA') || upper.includes('AICM') || upper.includes('TOLUCA')) {
                    matching.push({text: text.slice(0, 80), cls: (el.className||'').slice(0,60)});
                }
                if (matching.length >= 20) break;
            }
            return {total_scanned: total, airport_like: matching};
        }""", iata)
        print(f"[Xiinbal]   filter survey: {survey}", flush=True)
    except Exception as e:
        print(f"[Xiinbal]   filter survey error: {e}", flush=True)

    toggled = page.evaluate(r"""(iata) => {
        const needle = '(' + iata.toUpperCase() + ')';
        let count = 0;
        const candidates = Array.from(document.querySelectorAll('label, li, .ui-chkbox, [class*=facet], [class*=filter], [class*=chkbox], span, div'));
        const seen = new Set();
        for (const el of candidates) {
            const text = (el.innerText || el.textContent || '').toUpperCase();
            if (!text.includes(needle)) continue;
            if (text.length > 200) continue;  // skip giant containers
            const cb = el.querySelector('input[type=checkbox]');
            if (cb && !cb.checked && !seen.has(cb)) {
                seen.add(cb);
                cb.click();
                count += 1;
                continue;
            }
            if (!cb) {
                const box = el.querySelector('.ui-chkbox-box, [class*=checkbox-box], [role=checkbox]');
                if (box && !seen.has(box)) {
                    seen.add(box);
                    box.click();
                    count += 1;
                }
            }
        }
        return count;
    }""", iata)
    if toggled:
        print(f"[Xiinbal] Applied airport filter {iata}: toggled {toggled} checkbox(es)", flush=True)
        time.sleep(3)
        try:
            page.wait_for_load_state("networkidle", timeout=10000)
        except Exception:
            pass
        time.sleep(2)
    else:
        print(f"[Xiinbal] Airport filter {iata}: no matching checkbox on current page", flush=True)
    return toggled


MEAL_APPLIED = {"v": False}   # did the portal's own meal-plan filter get clicked (and not cleared again): `staff_bot_v2.provider_results` then trusts it for the cards that show no meal plan
CURRENCY = {"peso": None}   # the portal's currency widget after the switch: True (Peso), False (it stayed on another currency: its prices are NOT pesos) or None (not read)
FARES_HOOK = None   # (page) -> None; called when the flight page is up, before a flight is committed (the staff bot's worker reads the fare families there: staff_bot_v2/xiinbal_fares.py). None = as before.


def _select_flights(page, dest_iata="", required_origin_iata=""):
    """Extract flight info from the Transporte+Alojamiento summary page.

    Direction is determined by each card's route: arrival=dest_iata → ida,
    departure=dest_iata → vuelta. Falls back to DOM position if dest_iata
    is unknown.
    """
    if FARES_HOOK is not None:
        try:
            FARES_HOOK(page)
        except Exception as e:
            print(f"[Xiinbal] Reading the fares failed: {str(e)[:80]}", flush=True)
    flight_details = []
    all_flight_options = []

    # Wait for the summary page to load
    print("[Xiinbal] Waiting for flight summary...", flush=True)
    time.sleep(5)
    try:
        page.wait_for_selector('.c-transport, [class*=transport-journey], [class*=vmash]', timeout=15000)
    except Exception:
        pass

    # If the client asked for a specific origin (e.g. MEX/AICM), tick
    # the portal's "Salida desde (MEX)" filter BEFORE extraction so
    # Xiinbal re-queries with only MEX flights. This is way cleaner
    # than post-filtering — the portal rebuilds all card prices
    # against the restricted origin, so our deltas stay honest.
    if required_origin_iata:
        try:
            _apply_airport_filter(page, required_origin_iata)
        except Exception as e:
            print(f"[Xiinbal] Airport filter error ({e}) — continuing without it", flush=True)
    try:
        page.wait_for_selector('.c-transport, [class*=transport-journey], [class*=vmash]', timeout=5000)
    except Exception:
        time.sleep(5)

    extract_js = r"""(destIata) => {
        const allCards = Array.from(document.querySelectorAll('.c-transport, .c-transport--selected, [class*=flight-option]'));
        // "Seleccionado" badge; also catch the `--selected` modifier class.
        const isSelected = card => {
            if (/--selected/.test(card.className || '')) return true;
            return /\bseleccionad[oa]\b/i.test(card.innerText || '');
        };
        const clean = s => (s || '').replace(/\s+/g, ' ').trim();

        const parseCard = (card, fallbackDir) => {
            const nameEl = card.querySelector('.c-transport-journey__name-company, [class*=name-company]');
            let airline = clean(nameEl ? nameEl.textContent : '');
            // Strip trailing " - XX 1234" flight number so the airline
            // field is just the carrier name.
            airline = airline.replace(/\s*-\s*[A-Z]{1,3}\s*\d{2,5}.*$/, '').trim();
            const timeEls = card.querySelectorAll('.c-transport-journey__point-head b, [class*=point-head] b');
            const times = Array.from(timeEls).map(t => clean(t.textContent)).filter(t => t.match(/\d{1,2}:\d{2}/));
            const pointInfos = card.querySelectorAll('.c-transport-journey__point-info, [class*=point-info]');
            const airports = Array.from(pointInfos).map(p => {
                const m = p.textContent.match(/\(([A-Z]{3})\)/);
                return m ? m[1] : '';
            }).filter(a => a);
            const durEl = card.querySelector('.c-transport-journey__path-info, [class*=path-info]');
            const duration = clean(durEl ? durEl.textContent : '');
            const headerText = card.innerText || '';
            let stops = 0;
            if (headerText.match(/directo/i)) stops = 0;
            else if (headerText.match(/(\d)\s*escala/i)) stops = parseInt(RegExp.$1);
            const priceEl = card.querySelector('.c-transport__selection, [class*=selection]');
            let price = 0;
            if (priceEl) {
                // Match optional leading + or - so "+ $202 MXN" style
                // delta prices parse as positive. Xiinbal shows the
                // selected card's absolute cost and alternatives as
                // deltas like "+ 202 MXN" — we want the absolute
                // numeric value regardless of sign prefix.
                const m = priceEl.textContent.match(/([+-]?[\d,.]+)\s*MXN/);
                if (m) price = parseFloat(m[1].replace(/[+,\s]/g, ''));
            }
            const tagEl = card.querySelector('.c-transport__tags, [class*=tags]');
            const tags = clean(tagEl ? tagEl.textContent : '');
            if (!airline && times.length === 0) return null;
            const depAp = airports[0] || '';
            const arrAp = airports[1] || '';
            // Route-based direction: if we know the destination IATA,
            // arrival=dest → ida, departure=dest → vuelta. Falls back
            // to positional guess.
            let direction = fallbackDir;
            if (destIata) {
                if (arrAp === destIata) direction = 'ida';
                else if (depAp === destIata) direction = 'vuelta';
            }
            return {
                airline,
                departure_time: times[0] || '',
                arrival_time: times[1] || '',
                departure_airport: depAp,
                arrival_airport: arrAp,
                duration,
                stops,
                // Keep both keys: `price` for legacy prints / back-compat,
                // and `package_price` to match the shared ProviderFlight
                // schema the frontend reads (SupplierFlightLeg.package_price).
                // This is what makes Usar on an alternative actually
                // update the quote form's total.
                price,
                package_price: price,
                baggage: tags,
                direction,
                selected: isSelected(card),
            };
        };

        const out = [];
        const half = Math.ceil(allCards.length / 2);
        allCards.forEach((card, i) => {
            const parsed = parseCard(card, i < half ? 'ida' : 'vuelta');
            if (parsed) out.push(parsed);
        });
        // If no card was detected as selected, pick the first of each
        // direction as the de-facto selected (Xiinbal always lists the
        // chosen one first inside its section).
        if (!out.some(f => f.selected)) {
            const firstIda = out.find(f => f.direction === 'ida');
            const firstVuelta = out.find(f => f.direction === 'vuelta');
            if (firstIda) firstIda.selected = true;
            if (firstVuelta) firstVuelta.selected = true;
        }
        return out;
    }"""

    # Retry until vmash DOM exposes BOTH an arr=dest card (ida) and a
    # dep=dest card (vuelta). The page re-renders asynchronously and an
    # early read can return only the return leg duplicated into both
    # slots — the route-based correction below then collapses to a
    # single ida and vuelta is silently lost. Re-extracting after a
    # short wait usually clears it.
    flights = []
    dest_upper = (dest_iata or "").upper()
    max_attempts = 4
    for attempt in range(1, max_attempts + 1):
        flights = page.evaluate(extract_js, dest_iata or "")
        if not dest_upper:
            break
        has_ida = any((f.get("arrival_airport") or "").upper() == dest_upper for f in flights)
        has_vuelta = any((f.get("departure_airport") or "").upper() == dest_upper for f in flights)
        if has_ida and has_vuelta:
            if attempt > 1:
                print(f"[Xiinbal] vmash extraction settled on attempt {attempt} (both directions present)", flush=True)
            break
        print(f"[Xiinbal] vmash extraction attempt {attempt}/{max_attempts}: ida={has_ida} vuelta={has_vuelta} — retrying in 2s", flush=True)
        time.sleep(2)
    else:
        print(f"[Xiinbal] vmash extraction never converged on both directions; shipping {len(flights)} legs as-is", flush=True)

    if flights:
        # Post-process: the vmash DOM occasionally reuses the same
        # c-transport card in the ida and vuelta slots during an async
        # re-render, so we can end up with two legs that describe the
        # identical PVR→MEX flight — one mislabeled as ida. Two fixes:
        #   1. Force direction from the route whenever we know the
        #      destination IATA. Route is authoritative; positional
        #      fallbacks can lie.
        #   2. Drop duplicate (dep, arr, dep_time, arr_time) tuples per
        #      direction so we don't render the same leg twice.
        if dest_iata:
            for f in flights:
                dep = (f.get('departure_airport') or '').upper()
                arr = (f.get('arrival_airport') or '').upper()
                if arr == dest_iata.upper():
                    f['direction'] = 'ida'
                elif dep == dest_iata.upper():
                    f['direction'] = 'vuelta'
        seen = set()
        deduped = []
        for f in flights:
            key = (
                f.get('direction'),
                f.get('departure_airport'),
                f.get('arrival_airport'),
                f.get('departure_time'),
                f.get('arrival_time'),
                f.get('airline'),
            )
            if key in seen:
                continue
            seen.add(key)
            deduped.append(f)
        dropped = len(flights) - len(deduped)
        if dropped:
            print(f"[Xiinbal] Dropped {dropped} duplicate flight leg(s) after route-correction", flush=True)
        flights = deduped

        # Selected cards → the "chosen combo" shown in the main card header.
        # All cards (selected + alternatives) → informational list in the UI.
        for f in flights:
            all_flight_options.append(f)
            if f.get('selected'):
                flight_details.append(f)
        n_sel = sum(1 for f in flights if f.get('selected'))
        print(f"[Xiinbal] Extracted {len(flights)} flight legs from summary ({n_sel} selected)", flush=True)
        for f in flights:
            marker = '★' if f.get('selected') else ' '
            print(f"[Xiinbal]  {marker} {f['direction'].upper()}: {f['airline']} {f['departure_airport']}->{f['arrival_airport']} {f['departure_time']}-{f['arrival_time']} {f['duration']} ${f['price']:,.0f}", flush=True)
    else:
        print("[Xiinbal] No flight info found on summary page", flush=True)

    # Read the package-per-person as shown in the vmash sidebar. This
    # is the authoritative number Xiinbal displays for the selected
    # combo, and the anchor we delta against when repricing alts.
    def _read_vmash_per_person():
        return page.evaluate(r"""() => {
            const text = document.body.innerText || '';
            const m = text.match(/([\d,.]+)\s*MXN\s*precio del paquete por persona/i)
                  || text.match(/precio del paquete por persona[^\d]*([\d,.]+)\s*MXN/i);
            return m ? parseFloat(m[1].replace(/,/g, '')) : 0;
        }""") or 0

    def _read_vmash_total():
        # Xiinbal's sidebar shows "Precio total" with EITHER MXN or US$
        # depending on the agency's currency setting. The original regex
        # only matched MXN; in prod (May 2026) the wizard rendered
        # "US$903 Precio total" instead, so both regexes silently
        # returned 0 and delta-mode hotel cards emitted ~30x-too-low
        # totals. Match both currencies; downstream code can apply FX
        # if needed (or trust the absolute MXN delta cards directly).
        result = page.evaluate(r"""() => {
            const text = document.body.innerText || '';
            // Try MXN first (preferred when present), then USD with
            // both US$ and USD$ prefixes seen in agency portals.
            let m = text.match(/([\d,.]+)\s*MXN\s*Precio total/i)
                 || text.match(/Precio total[^\d]*([\d,.]+)\s*MXN/i);
            let currency = 'MXN';
            if (!m) {
                m = text.match(/USD?\$\s*([\d,.]+)\s*Precio total/i)
                 || text.match(/Precio total[^\d]*USD?\$\s*([\d,.]+)/i);
                if (m) currency = 'USD';
            }
            // Wider diagnostic window (500 chars on each side around
            // the first price-context keyword) so when this still
            // misses we can see what per-person amount lives nearby
            // and whether an MXN value is present somewhere.
            let diag = '';
            if (!m) {
                const tags = ['Precio total', 'Precio', 'Total', 'MXN', 'US$', 'USD', 'Resumen'];
                for (const t of tags) {
                    const i = text.indexOf(t);
                    if (i >= 0) {
                        diag = `(near "${t}"): ` + text.slice(Math.max(0, i-500), i+500).replace(/\s+/g, ' ');
                        break;
                    }
                }
                if (!diag) diag = '(no price keywords in body)';
            }
            return {
                value: m ? parseFloat(m[1].replace(/,/g, '')) : 0,
                currency: currency,
                diag: diag,
            };
        }""") or {"value": 0, "currency": "", "diag": "(page.evaluate returned null)"}
        if isinstance(result, dict):
            val = result.get("value") or 0
            cur = result.get("currency") or ""
            if not val:
                print(f"[Xiinbal] _read_vmash_total miss: {result.get('diag', '?')[:1100]}", flush=True)
            else:
                print(f"[Xiinbal] _read_vmash_total: matched {val:,.0f} {cur}", flush=True)
            # Returning the bare value preserves the existing contract:
            # the caller (Python) interprets MXN as party-total. If
            # currency=USD we still need to figure out whether $X is
            # per-person or party-total before converting — wait one
            # more log to nail down position relative to "por persona".
            return val
        return result or 0

    base_per_person = _read_vmash_per_person()
    base_price = _read_vmash_total()
    if base_price > 0:
        print(f"[Xiinbal] Base package: ${base_per_person:,.0f} p/p, ${base_price:,.0f} total", flush=True)

    # Civil-hours + best-score filter. We used to try clicking each
    # alternative on vmash to read a "portal-exact" total, but the
    # clicks proved unreliable (some didn't trigger a sidebar recalc,
    # leaving every alt stamped with the selected combo's total → UI
    # showed "Sin cambio" everywhere). Raw card-price deltas are
    # ~99.8% accurate against the portal and the ≈ Aprox badge warns
    # the agent to reconfirm before quoting.
    # If the client pinned a specific airport and the vmash default
    # combo doesn't include it, navigate to the flight picker page
    # where the sidebar airport filter lives, tick (IATA), pick the
    # cheapest matching ida+vuelta, then fall back out to the vmash
    # summary so the downstream hotel step sees the portal configured
    # with the forced combo. This is cleaner than the hotel→review→
    # Edita dive: the flight picker is linked directly from vmash
    # (via "Otras opciones") and works with whatever hotel we pick
    # later.
    # Declared at function scope so later hotel-loop references
    # (base_pkg refresh, conditional Aprox marker) are safe even when
    # the picker fallback didn't run.
    picker_landed_on_hotels = False
    _dummy_avoid_rebind_warning = None
    if required_origin_iata:
        salida_airports = {(f.get("departure_airport") or "") for f in all_flight_options if not (f.get("direction") or "").startswith("vuelta")}
        if required_origin_iata not in salida_airports:
            try:
                replaced, picker_landed_on_hotels = _force_flight_via_picker(page, required_origin_iata, dest_iata)
                if replaced:
                    # Force exactly one `selected=True` per direction
                    # on the merged list so the frontend's baseline
                    # logic has a valid reference — and so the
                    # Ida/Regreso summary pills pick the right leg
                    # for each row. Without this the ida selected
                    # flag sometimes didn't survive the picker
                    # round-trip and both pills resolved to the
                    # first flight_details entry (= vuelta).
                    for f in replaced:
                        f["selected"] = False
                    ida_replaced = [f for f in replaced if not (f.get("direction") or "").startswith("vuelta")]
                    vuelta_replaced = [f for f in replaced if (f.get("direction") or "").startswith("vuelta")]
                    # Sort so civil-hours legs rank above pre-dawn ones,
                    # THEN by price. This keeps the old "mark cheapest"
                    # behavior but prevents the cheapest-option-being-
                    # a-6-AM-redeye problem. score_flight returns
                    # distance-from-ideal in minutes (15:00 ida / 12:00
                    # vuelta) — smaller wins.
                    def _civil_first_key(f):
                        # Civil = inside the flight_filter's civil window;
                        # returns (0, price) for civil, (1, time-score)
                        # for non-civil so any civil option beats any
                        # non-civil one.
                        from providers.flight_filter import is_civil as _ic, score_flight as _sc
                        civil = _ic(f)
                        return (0 if civil else 1,
                                f.get("package_price") or 10**9 if civil else _sc(f))
                    if ida_replaced:
                        sorted(ida_replaced, key=_civil_first_key)[0]["selected"] = True
                    if vuelta_replaced:
                        sorted(vuelta_replaced, key=_civil_first_key)[0]["selected"] = True
                    all_flight_options = replaced
                    flight_details = [f for f in replaced if f.get("selected")]
                    n_ida_sel = sum(1 for f in flight_details if not (f.get("direction") or "").startswith("vuelta"))
                    n_vuelta_sel = sum(1 for f in flight_details if (f.get("direction") or "").startswith("vuelta"))
                    print(f"[Xiinbal] Replaced flight options via picker: {len(replaced)} legs, {n_ida_sel} ida / {n_vuelta_sel} vuelta marked selected", flush=True)
                    # Clean the sentinel used for caller-side routing.
                    if replaced:
                        replaced[0].pop("_landed_on_hotels", None)
                    # Flag Aprox only when the commit path didn't land
                    # on hotels. When we DID land, the list-page total
                    # IS the portal-exact number for the committed
                    # combo — no Aprox needed.
                    if not picker_landed_on_hotels:
                        for f in replaced:
                            f["from_airport_filter"] = True
                    # Trim to ONE ida + ONE vuelta (the selected pair).
                    # We're no longer surfacing flight alternatives in
                    # the UI — one default combo per option, matching
                    # the portal's own default view.
                    only_selected = [f for f in replaced if f.get("selected")]
                    if only_selected:
                        flight_data["all_flight_options"] = only_selected
                        flight_data["flight_details"] = only_selected
            except Exception as e:
                import traceback
                print(f"[Xiinbal] Picker-page fallback failed: {e}\n{traceback.format_exc()}", flush=True)

    pre_filter_count = len(all_flight_options)
    all_flight_options = _filter_flights_to_civil_hours(
        all_flight_options,
        keep_per_direction=3,
        required_origin_iata=required_origin_iata,
    )
    if required_origin_iata:
        print(f"[Xiinbal] After civil+origin={required_origin_iata} filter: {len(all_flight_options)} legs (from {pre_filter_count})", flush=True)
    else:
        print(f"[Xiinbal] After civil-hours filter: {len(all_flight_options)} legs", flush=True)

    # Guarantee exactly one selected leg per direction after the civil
    # filter. The picker flow marks cheapest-before-civil-filter, but
    # that leg may be dropped by the origin filter (e.g. picker
    # returned a non-MEX leg whose package_price wasn't parsed).
    # Re-mark here so flight_details and the frontend pill always
    # resolve to a real surviving leg.
    if all_flight_options:
        ida_pool = [f for f in all_flight_options if not (f.get("direction") or "").startswith("vuelta")]
        vuelta_pool = [f for f in all_flight_options if (f.get("direction") or "").startswith("vuelta")]
        if ida_pool and not any(f.get("selected") for f in ida_pool):
            ida_pool[0]["selected"] = True
        if vuelta_pool and not any(f.get("selected") for f in vuelta_pool):
            vuelta_pool[0]["selected"] = True
        # Rebuild flight_details from the post-filter selected set so
        # downstream code (pills, cheapest_combo) sees the right pair.
        flight_details = [f for f in all_flight_options if f.get("selected")]

    # Also prune flight_details to only legs that survived the origin
    # filter so the "selected combo" the UI shows on the hotel card
    # doesn't reference an airport that was just dropped.
    origin_mismatch = False
    if required_origin_iata:
        origin = required_origin_iata.upper()
        def _ok(f):
            d = (f.get("direction") or "").lower()
            if "vuelta" in d or "regreso" in d:
                return (f.get("arrival_airport") or "").upper() == origin
            return (f.get("departure_airport") or "").upper() == origin
        before = len(flight_details)
        flight_details = [f for f in flight_details if _ok(f)]
        # If the portal's default combo got dropped, or every leg was
        # dropped, the portal never offered the requested origin for
        # this search — set the mismatch flag so the result card can
        # warn the agent.
        origin_mismatch = (before > 0 and len(flight_details) == 0) or pre_filter_count > 0 and len(all_flight_options) == 0

    # Navigate to hotel selection. Skipped when the picker fallback
    # already committed the MEX combo AND landed on the accommodation
    # page — hotels are ready to scrape with portal-exact MEX pricing.
    if picker_landed_on_hotels:
        print(f"[Xiinbal] Skipping Continuar — picker already landed on hotel list: {page.url}", flush=True)
    else:
        page.evaluate(r"""() => {
            const links = document.querySelectorAll('a, button');
            for (const l of links) {
                const t = (l.textContent || '').trim().toLowerCase();
                if ((t.includes('alojamiento') || t.includes('continuar') || t.includes('hotel')) && l.offsetParent !== null) {
                    l.click();
                    return true;
                }
            }
            return false;
        }""")
        time.sleep(5)
        try:
            page.wait_for_load_state("networkidle", timeout=20000)
        except Exception:
            pass
        time.sleep(3)

    return {
        'flight_details': flight_details,
        'all_flight_options': all_flight_options,
        'base_package_price': base_price,
        'base_per_person': base_per_person,
        'origin_mismatch': origin_mismatch,
        'picker_landed_on_hotels': picker_landed_on_hotels,
    }


# The vmash-reprice loop used to live here. Removed — clicks on
# alternative cards weren't reliably triggering a sidebar recalc, so
# alternatives ended up stamped with the selected combo's total and
# the UI showed "Sin cambio" for every swap. Raw card-price deltas
# with the ≈ Aprox badge are more honest.


def _load_more_hotels(page):
    """Click 'Ver más alojamientos' repeatedly BEFORE filters to load all hotels.

    The portal initially shows only ~3 hotels. The 'Ver más alojamientos' button
    loads more via AJAX. This MUST run before any star/meal filters are applied,
    otherwise the filters narrow the already-small set and you get very few results.

    Clicks up to 5 times with 3s waits between clicks for AJAX to settle.
    Stops early when the button is no longer visible.
    """
    # Wait for the hotel page to stabilize after flight selection / navigation
    print("[Xiinbal] Waiting 3s for hotel page to stabilize...", flush=True)
    time.sleep(3)
    try:
        page.wait_for_load_state("networkidle", timeout=10000)
    except Exception:
        pass

    initial_count = page.evaluate(
        r"() => document.querySelectorAll('[data-hotelname], .c-card, [class*=accommodation-card]').length"
    )
    print(f"[Xiinbal] Hotels before 'Ver más': {initial_count}", flush=True)

    # Selectors to try for the "load more" button (in priority order)
    BUTTON_SELECTORS = [
        'a.dev-more_options',
        'a:has-text("Ver más alojamientos")',
        'a:has-text("Ver mas alojamientos")',
    ]

    clicks = 0
    for i in range(5):
        try:
            # Try each selector until one finds a visible button
            more_btn = None
            for sel in BUTTON_SELECTORS:
                btn = page.query_selector(sel)
                if btn and btn.is_visible():
                    more_btn = btn
                    break

            # Also try JS fallback: any <a> whose text contains "más alojamientos"
            if not more_btn:
                more_btn_handle = page.evaluate_handle(r"""() => {
                    const links = document.querySelectorAll('a');
                    for (const a of links) {
                        const t = (a.textContent || '').toLowerCase();
                        if (t.includes('más alojamientos') || t.includes('mas alojamientos')) {
                            if (a.offsetParent !== null) return a;
                        }
                    }
                    return null;
                }""")
                if more_btn_handle and more_btn_handle.as_element():
                    more_btn = more_btn_handle.as_element()

            if not more_btn:
                print(f"[Xiinbal] 'Ver más alojamientos' button not found/visible after {clicks} clicks", flush=True)
                break

            # Scroll into view and click
            more_btn.scroll_into_view_if_needed()
            more_btn.click()
            clicks += 1

            # Wait for AJAX to load new hotels
            time.sleep(3)
            try:
                page.wait_for_load_state("networkidle", timeout=8000)
            except Exception:
                pass

            count = page.evaluate(
                r"() => document.querySelectorAll('[data-hotelname], .c-card, [class*=accommodation-card]').length"
            )
            print(f"[Xiinbal] Clicked 'Ver más alojamientos' ({clicks}/5) — now {count} hotels", flush=True)

        except Exception as e:
            print(f"[Xiinbal] 'Ver más' click error on attempt {i+1}: {e}", flush=True)
            break

    final_count = page.evaluate(
        r"() => document.querySelectorAll('[data-hotelname], .c-card, [class*=accommodation-card]').length"
    )
    print(f"[Xiinbal] Hotels after 'Ver más': {final_count} (clicked {clicks} times)", flush=True)
    return final_count


def _apply_filters(page, quote_request):
    """Apply star and meal plan filters on the results sidebar."""
    tipo = (quote_request.get("tipo") or "").lower()
    categoria = (quote_request.get("categoria_hotel") or "").lower()

    filters_applied = []

    # --- Star filter (Categoria) via dev-categoryFilter class ---
    if categoria:
        star_match = re.search(r'(\d)', categoria)
        if star_match:
            min_stars = int(star_match.group(1))
        elif "lujo" in categoria:
            min_stars = 5
        else:
            min_stars = 0

        if min_stars > 0:
            stars_clicked = page.evaluate(r"""(minStars) => {
                const clicked = [];
                const all = document.querySelectorAll('[class*=dev-categoryFilter]');
                for (const el of all) {
                    const cls = el.className || '';
                    const m = cls.match(/dev-categoryFilter-(\d)\s/);
                    if (m && parseInt(m[1]) >= minStars) {
                        const input = el.querySelector('input[type=checkbox]');
                        if (input && !input.checked) {
                            input.click();
                            clicked.push(parseInt(m[1]));
                        }
                    }
                }
                return clicked;
            }""", min_stars)

            if stars_clicked:
                filters_applied.append(f"stars>={min_stars} (clicked: {stars_clicked})")
                print(f"[Xiinbal] Applied star filter: {stars_clicked}", flush=True)
                time.sleep(3)

    # --- Meal plan filter (Regimen) via dev-mealPlanFilter class ---
    meal_plan_map = {
        "todo incluido": "todo incluido",
        "all inclusive": "todo incluido",
        "desayuno": "con desayuno",
        "breakfast": "con desayuno",
        "sin alimentos": "solo alojamiento",
        "solo hospedaje": "solo alojamiento",
        "room only": "solo alojamiento",
        "media pension": "media pension",
        "half board": "media pension",
        "pension completa": "pension completa",
        "full board": "pension completa",
    }

    target_meal = ""
    for keyword, label in meal_plan_map.items():
        if keyword in tipo:
            target_meal = label
            break

    if target_meal:
        meal_clicked = page.evaluate(r"""(targetMeal) => {
            // Try dev-mealPlanFilter class pattern first
            const all = document.querySelectorAll('[class*=dev-mealPlan]');
            for (const el of all) {
                const label = el.closest('.o-flexbox')?.querySelector('label');
                if (label && label.textContent.trim().toLowerCase().includes(targetMeal)) {
                    const input = el.querySelector('input[type=checkbox]');
                    if (input && !input.checked) { input.click(); return targetMeal; }
                }
            }
            // Fallback: find label with matching text, then checkbox nearby
            const labels = document.querySelectorAll('label.u-cursor--pointer, label[class*=cursor]');
            for (const l of labels) {
                if (l.textContent.trim().toLowerCase() === targetMeal && l.offsetParent) {
                    const chk = l.closest('.o-flexbox')?.querySelector('input[type=checkbox]');
                    if (chk && !chk.checked) { chk.click(); return targetMeal; }
                }
            }
            return null;
        }""", target_meal)

        if meal_clicked:
            filters_applied.append(f"meal_plan={meal_clicked}")
            MEAL_APPLIED["v"] = True
            print(f"[Xiinbal] Applied meal plan filter: {meal_clicked}", flush=True)
            time.sleep(3)

    # Wait for filter JS to remove non-matching cards from DOM
    if filters_applied:
        time.sleep(2)
        remaining = page.evaluate(r"""() => document.querySelectorAll('[data-hotelname][data-view-type=horizontal]').length""")
        print(f"[Xiinbal] Cards after filters: {remaining}", flush=True)

    # Check if filters produced 0 results — if so, clear all filters
    no_results = page.evaluate(r"""() => {
        const text = document.body.innerText || '';
        return text.includes('No hay resultados') || text.includes('no results');
    }""")
    if no_results:
        print("[Xiinbal] Filters produced 0 results — clearing all filters", flush=True)
        page.evaluate(r"""() => {
            const btns = document.querySelectorAll('a, button, span');
            for (const b of btns) {
                const t = (b.textContent || '').trim().toLowerCase();
                if (t.includes('quitar todos') && b.offsetParent !== null) {
                    b.click(); return true;
                }
            }
            return false;
        }""")
        time.sleep(5)
        try:
            page.wait_for_load_state("networkidle", timeout=10000)
        except Exception:
            pass
        filters_applied.append("CLEARED (0 results)")
        MEAL_APPLIED["v"] = False

    return filters_applied


def _form_prefix(page):
    """The prefix JSF puts on the home form's ids («j_id_6v» in May, «j_id_7h» on 2026-10-28): it is regenerated on every deployment of the portal, so it is read from the live
    page (the tab links carry it) instead of being hardcoded. Falls back to the last one known."""
    try:
        found = page.evaluate("""() => { const t = document.querySelector('[id$=":onlyHotel"]'); return t ? t.id.split(':')[0] : ''; }""")
    except Exception:
        found = ""
    return found if re.fullmatch(r"j_id_[0-9a-z]+", found or "") else "j_id_6v"


def _dismiss_modals(page):
    """Force-dismiss cookie policy modal and any blocking overlays."""
    page.evaluate("""() => {
        document.querySelectorAll('.c-modal[data-active="true"], .c-modal.cookiesPolicy, [id*=cookiesPolicy]').forEach(el => el.remove());
        document.querySelectorAll('.c-modal--visible, [class*=cookie], [class*=overlay][class*=visible]').forEach(el => el.remove());
        document.body.style.overflow = 'auto';
        document.body.style.pointerEvents = 'auto';
    }""")
    # Also try clicking dismiss buttons (some may regenerate)
    for sel in [
        'button.dev-accept-all', 'button:has-text("Aceptar todo")',
        '.c-modal__close-btn', 'button:has-text("Cerrar")',
        '[aria-label="Close"]',
    ]:
        try:
            btn = page.query_selector(sel)
            if btn and btn.is_visible():
                btn.click()
                time.sleep(0.3)
        except Exception:
            pass
    time.sleep(0.5)


def _set_occupancy(page, adultos=2, ninos=0, edades_ninos=None, use_flights=False):
    """Configure room occupancy (adults, children, ages) in the search form.

    The portal uses a dropdown panel with PrimeFaces AJAX +/- buttons:
      - dev-adult-plus / dev-adult-minus  → adults count
      - dev-child-plus / dev-child-minus  → children count
      - dev-adult-count / dev-child-count → current value display
    After adding children, age <select> elements appear with class dev-child-age.

    Hotel-only tab uses roomsSH prefix, flight+hotel tab uses roomVH prefix.
    """
    if edades_ninos is None:
        edades_ninos = []

    adultos = max(1, min(adultos, 6))  # portal limits
    ninos = max(0, min(ninos, 4))

    # Detect correct room distribution prefix based on active tab
    room_prefix = "roomVH" if use_flights else "roomsSH"
    form_prefix = _form_prefix(page)

    # Open the room distribution dropdown
    _dismiss_modals(page)
    page.evaluate(f"""() => {{
        const el = document.getElementById('{form_prefix}:init-compositor-all:{room_prefix}:dropdownTextWrapper');
        if (el) {{ el.click(); return true; }}
        // Fallback: try the other prefix
        const alt = document.getElementById('{form_prefix}:init-compositor-all:{"roomsSH" if use_flights else "roomVH"}:dropdownTextWrapper');
        if (alt) {{ alt.click(); return true; }}
        return false;
    }}""")
    time.sleep(2)

    # --- Set adults ---
    current_adults = int(page.evaluate(
        "() => { const el = document.querySelector('.dev-adult-count'); return el ? el.textContent.trim() : '2'; }"
    ) or 2)

    diff = adultos - current_adults
    btn_cls = '.dev-adult-plus' if diff > 0 else '.dev-adult-minus'
    for _ in range(abs(diff)):
        _dismiss_modals(page)  # re-dismiss in case modal reappears
        page.click(btn_cls)
        time.sleep(1.5)  # PrimeFaces AJAX round-trip re-renders the panel

    actual_adults = page.evaluate(
        "() => { const el = document.querySelector('.dev-adult-count'); return el ? el.textContent.trim() : '?'; }"
    )
    print(f"[Xiinbal] Adults set: requested={adultos}, actual={actual_adults}", flush=True)

    # --- Set children ---
    current_children = int(page.evaluate(
        "() => { const el = document.querySelector('.dev-child-count'); return el ? el.textContent.trim() : '0'; }"
    ) or 0)

    diff = ninos - current_children
    btn_cls = '.dev-child-plus' if diff > 0 else '.dev-child-minus'
    for _ in range(abs(diff)):
        _dismiss_modals(page)
        page.click(btn_cls)
        time.sleep(1.5)

    actual_children = page.evaluate(
        "() => { const el = document.querySelector('.dev-child-count'); return el ? el.textContent.trim() : '?'; }"
    )
    print(f"[Xiinbal] Children set: requested={ninos}, actual={actual_children}", flush=True)

    # --- Set child ages ---
    if ninos > 0 and edades_ninos:
        time.sleep(1)
        age_selects = page.query_selector_all('select.dev-child-age')
        for i, sel in enumerate(age_selects):
            age = edades_ninos[i] if i < len(edades_ninos) else 2  # default age 2
            age = max(0, min(age, 17))
            sel.select_option(value=str(age))
            time.sleep(0.5)
            print(f"[Xiinbal] Child {i} age set to {age}", flush=True)

        # Trigger PrimeFaces AJAX on the last age select so the form state updates
        page.evaluate("""() => {
            const selects = document.querySelectorAll('select.dev-child-age');
            if (selects.length > 0) {
                const last = selects[selects.length - 1];
                last.dispatchEvent(new Event('change', {bubbles: true}));
            }
        }""")
        time.sleep(1.5)

    # Click "Aceptar" to confirm the distribution
    try:
        accept_btn = page.query_selector(f'[id$="{room_prefix}:accept"]')
        if accept_btn and accept_btn.is_visible():
            accept_btn.click()
            time.sleep(1.5)
            print("[Xiinbal] Clicked Aceptar on room distribution", flush=True)
        else:
            # Fallback: click via JS
            page.evaluate("""() => {
                const btn = document.querySelector('.accept-distributions');
                if (btn) btn.click();
            }""")
            time.sleep(1.5)
    except Exception as e:
        print(f"[Xiinbal] Accept button error: {e}", flush=True)

    # Verify final state
    summary = page.evaluate("""() => {
        const el = document.getElementById('""" + form_prefix + """:init-compositor-all:""" + room_prefix + """:dropdownTextWrapper');
        return el ? el.textContent.trim() : '';
    }""")
    print(f"[Xiinbal] Room config summary: {summary}", flush=True)


def _search(page, quote_request):
    """Navigate to search form, fill it, submit, and wait for results."""
    # Dismiss any cookie/modal popups blocking the search form
    _dismiss_modals(page)
    time.sleep(1)

    destino = quote_request.get("destino", "Cancun")
    fecha_ida = quote_request.get("fecha_ida", "")
    fecha_vuelta = quote_request.get("fecha_vuelta", "")
    adultos = quote_request.get("adultos", 2)
    ninos = quote_request.get("ninos", 0)
    edades_ninos = quote_request.get("edades_ninos", [])

    use_flights = _needs_flights(quote_request)

    # Click the right tab (exact JSF IDs from DOM probe)
    if use_flights:
        tab_id = f'{_form_prefix(page)}:init-compositor-all:homeTab:2:flightHotel'  # + Transporte + Alojamiento
    else:
        tab_id = f'{_form_prefix(page)}:init-compositor-all:homeTab:0:onlyHotel'  # HOTEL

    try:
        tab = page.query_selector(f'[id="{tab_id}"]')
        if tab and tab.is_visible():
            tab.click()
            time.sleep(2)
            page.wait_for_load_state("networkidle", timeout=10000)
            print(f"[Xiinbal] Selected tab: {tab_id}", flush=True)
        else:
            # Fallback to text match
            for text in (["Transporte + Alojamiento"] if use_flights else ["HOTEL"]):   # the mode's own tab, and the exact text: «has-text» also matches the «Hoteles» link of the top bar
                t = page.query_selector(f'a:text-is("{text}")')
                if t and t.is_visible():
                    t.click()
                    time.sleep(2)
                    print(f"[Xiinbal] Selected tab by text: {text}", flush=True)
                    break
    except Exception as e:
        print(f"[Xiinbal] Tab selection error: {e}", flush=True)

    time.sleep(1)

    # Configure room occupancy (adults, children, ages)
    if adultos != 2 or ninos > 0:
        try:
            _set_occupancy(page, adultos=adultos, ninos=ninos, edades_ninos=edades_ninos, use_flights=use_flights)
        except Exception as e:
            print(f"[Xiinbal] Occupancy config error: {e}", flush=True)
    else:
        print(f"[Xiinbal] Using default occupancy: 2 adults, 0 children", flush=True)

    def _fmt_date(d):
        if not d:
            return ""
        parts = d.split("-")
        if len(parts) == 3:
            return f"{parts[2]}/{parts[1]}/{parts[0]}"
        return d

    # When prefer_iata is set, the autocomplete typed term rarely
    # surfaces the airport row (Xiinbal only shows CITY items for a
    # generic city name like "Ciudad de Mexico"). Typing the airport
    # name or IATA directly tends to surface the airport entry. We
    # retry in order: IATA literal → airport long name → fall through
    # to the plain city term if the portal still won't offer an
    # airport row.
    _IATA_AUTOCOMPLETE_TERMS = {
        "MEX": ["AICM", "Benito Juarez"],
        "NLU": ["AIFA", "Felipe Angeles"],
        "TLC": ["Toluca", "Lopez Mateos"],
        "MTY": ["Mariano Escobedo", "MTY"],
        "GDL": ["Miguel Hidalgo", "GDL"],
        "SJD": ["Los Cabos", "SJD"],
        "CUN": ["Cancun", "CUN"],
        "PVR": ["Puerto Vallarta", "PVR"],
    }

    def _find_airport_row(iata):
        return page.evaluate(r"""(iata) => {
            const rows = document.querySelectorAll('tr.ui-autocomplete-item');
            for (const row of rows) {
                const label = (row.getAttribute('data-item-label') || row.textContent || '').toUpperCase();
                const val = (row.getAttribute('data-item-value') || '').toUpperCase();
                if (label.includes('(' + iata + ')') || val.endsWith('::' + iata) || val.includes('AIRPORT::' + iata)) {
                    row.dispatchEvent(new MouseEvent('mousedown', {bubbles: true}));
                    row.click();
                    return row.getAttribute('data-item-label') || label;
                }
            }
            return null;
        }""", iata)

    def _fill_autocomplete(page, input_id, value, prefer_iata=""):
        """Single-pass autocomplete fill. Type `value` once, let
        PrimeFaces settle, then:

          1. If prefer_iata is set and an airport row for it is
             visible in the suggestion table, click it.
          2. Otherwise click the first Destination (city) row.

        We do NOT multi-type different search terms — clearing and
        retyping destabilized the PrimeFaces model binding badly
        enough that the Buscar button no longer navigated to vmash.
        Xiinbal's autocomplete only exposes city rows anyway, so the
        airport-row fast path almost never hits; the Edita-page
        fallback in search_xiinbal is where the AICM force actually
        happens.
        """
        try:
            inp = page.query_selector(f'[id="{input_id}"]')
            if not inp or not inp.is_visible():
                return False
            inp.fill("")
            inp.type(value, delay=60)
            time.sleep(3)
            if prefer_iata:
                picked = _find_airport_row(prefer_iata)
                if picked:
                    print(f"[Xiinbal] Autocomplete forced {prefer_iata}: {picked[:80]}", flush=True)
                    time.sleep(1)
                    return True
                # Expected for CDMX — autocomplete only shows CITY.
                # Fall through to city selection; the Edita fallback
                # handles the actual airport restriction later.
            # Select the highlighted city row via Enter.
            highlighted = page.evaluate(r"""() => {
                const el = document.querySelector('tr.ui-autocomplete-item.ui-state-highlight');
                if (el) {
                    return {
                        label: el.getAttribute('data-item-label') || el.textContent.trim(),
                        value: el.getAttribute('data-item-value') || '',
                    };
                }
                return null;
            }""")
            if highlighted and highlighted.get("value", "").startswith("Destination::"):
                print(f"[Xiinbal] Autocomplete: {highlighted['label']} (city)", flush=True)
                page.keyboard.press("Enter")
                time.sleep(1)
                return True
                # If auto-highlight isn't the city, click it directly
                clicked = page.evaluate(r"""() => {
                    const rows = document.querySelectorAll('tr.ui-autocomplete-item');
                    for (const row of rows) {
                        const val = row.getAttribute('data-item-value') || '';
                        if (val.startsWith('Destination::')) {
                            row.dispatchEvent(new MouseEvent('mousedown', {bubbles: true}));
                            row.click();
                            return row.getAttribute('data-item-label');
                        }
                    }
                    return null;
                }""")
                if clicked:
                    print(f"[Xiinbal] Autocomplete clicked: {clicked[:60]}", flush=True)
                    time.sleep(1)
                    return True
                # Last resort: keyboard
                page.keyboard.press("ArrowDown")
                time.sleep(0.3)
                page.keyboard.press("Enter")
                time.sleep(1)
                print("[Xiinbal] Autocomplete: keyboard fallback", flush=True)
                return True
        except Exception as e:
            print(f"[Xiinbal] Fill error for {input_id}: {e}", flush=True)
        return False

    def _fill_date(page, input_id, date_str):
        try:
            inp = page.query_selector(f'[id="{input_id}"]')
            if inp and inp.is_visible():
                try:
                    inp.click(timeout=4000)
                except Exception:
                    # Another layer of the page («dev-searchbox») covers the field in some viewports (seen 2026-10-28): the page's own click handler still opens the calendar.
                    inp.evaluate("el => { el.click(); el.focus(); }")
                time.sleep(0.5)
                inp.fill(_fmt_date(date_str))
                page.keyboard.press("Escape")
                time.sleep(0.3)
                return True
        except Exception as e:
            print(f"[Xiinbal] Date fill error for {input_id}: {e}", flush=True)
        return False

    # Normalize airport codes / common aliases to city names that the autocomplete recognizes
    _city_aliases = {
        "aicm": "Ciudad de Mexico", "mex": "Ciudad de Mexico", "cdmx": "Ciudad de Mexico",
        "mty": "Monterrey", "gdl": "Guadalajara", "cun": "Cancun", "sjd": "Los Cabos",
        "pvr": "Puerto Vallarta", "hux": "Huatulco", "mzt": "Mazatlan", "bjx": "Leon",
    }
    ciudad_salida_raw = (quote_request.get("ciudad_salida") or "Ciudad de Mexico").strip()
    ciudad_salida = _city_aliases.get(ciudad_salida_raw.lower(), ciudad_salida_raw)
    if ciudad_salida != ciudad_salida_raw:
        print(f"[Xiinbal] Normalized origin '{ciudad_salida_raw}' -> '{ciudad_salida}'", flush=True)
    # When the client explicitly asked for CDMX/AICM, force the portal
    # to pick MEX (Benito Juárez) instead of defaulting to NLU (AIFA).
    # Generalize: any ciudad_salida that maps to an IATA in _CITY_IATA
    # is treated as a specific-airport request (CDMX→MEX, AIFA→NLU,
    # Monterrey→MTY, …). The autocomplete then retries with
    # airport-specific terms from _IATA_AUTOCOMPLETE_TERMS.
    origin_prefer_iata = _forced_origin_iata(ciudad_salida_raw)

    prefix = f"{_form_prefix(page)}:init-compositor-all:"

    if use_flights:
        # Transporte+Alojamiento form
        if _fill_autocomplete(page, f"{prefix}startlocation_input", ciudad_salida, prefer_iata=origin_prefer_iata):
            print(f"[Xiinbal] Filled origin: {ciudad_salida}" + (f" [force IATA {origin_prefer_iata}]" if origin_prefer_iata else ""), flush=True)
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

    # Click search button — flight+hotel has a specific ID
    search_clicked = False
    if use_flights:
        try:
            btn = page.query_selector('[id$=":startTrip"]')   # the id in between is generated too (j_id_1ul, j_id_2gh...)
            if btn and btn.is_visible():
                btn.click()
                search_clicked = True
                print("[Xiinbal] Clicked flight+hotel search (startTrip)", flush=True)
        except Exception:
            pass

    if not search_clicked:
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

    # Verify navigation happened — if still on home, the search didn't submit.
    # Retry by pressing Enter on the destination field or clicking startTrip again.
    current_url = page.url
    still_on_home = "/home" in current_url or current_url.endswith("?tripType=FLIGHT_HOTEL") or current_url.rstrip("/").endswith(".com")
    if still_on_home:
        print(f"[Xiinbal] Still on home after search — retrying ({current_url})", flush=True)
        time.sleep(2)
        # Retry click via JS — more resilient than Python element handles
        clicked = page.evaluate(r"""() => {
            const btn = document.querySelector('[id$=":startTrip"]')
                || document.querySelector('a.ui-commandlink.dev-button-startTrip')
                || Array.from(document.querySelectorAll('a, button')).find(b =>
                    (b.textContent || '').trim().toLowerCase() === 'buscar' && b.offsetParent !== null
                );
            if (btn) { btn.click(); return true; }
            return false;
        }""")
        if clicked:
            time.sleep(10)
            try:
                page.wait_for_load_state("networkidle", timeout=20000)
            except Exception:
                pass
            print(f"[Xiinbal] After retry URL: {page.url}", flush=True)
        else:
            print("[Xiinbal] Retry: button not found", flush=True)

    return use_flights


def _extract_results(page, max_results=5):
    """Extract hotel results from the results page DOM.

    Two layouts depending on search type:
    1. Hotel-only: .c-card--accommodation with data-* attributes
    2. Transporte+Alojamiento: multi-step wizard with hotel cards
       showing name, stars, price delta, board, and a "Seleccionar" button.
       "Ver más alojamientos" loads more hotels.
    """
    # Read base package price from sidebar for flight+hotel delta calculations.
    # 2026-05 portal change: the sidebar element itself no longer exposes the
    # price text — it lives on the body in the format "10,614 MXN Precio total"
    # (digits BEFORE the label). The old regex looked for "Precio total" then
    # digits, which stopped matching. We try both orderings and fall back to
    # "precio del paquete por persona" × 2 if neither hits.
    base_package_price = page.evaluate(r"""() => {
        const text = document.body.innerText || '';
        // New format: "10,614 MXN Precio total"
        let m = text.match(/([\d,]+)\s*MXN\s*Precio total/i);
        if (m) return parseFloat(m[1].replace(/,/g, ''));
        // Legacy: "Precio total ... 10,614 MXN"
        m = text.match(/Precio total[^\d]*([\d,]+)\s*MXN/i);
        if (m) return parseFloat(m[1].replace(/,/g, ''));
        return 0;
    }""") or 0
    if base_package_price > 0:
        print(f"[Xiinbal] Base package price: ${base_package_price:,.0f} MXN", flush=True)

    results = page.evaluate(r"""(args) => {
        const results = [];
        const seen = new Set();
        const basePkg = args.basePkg || 0;

        // 2026-05 portal change: two coexisting card layouts on the same
        // page — data-view-type="horizontal" (full card) and
        // data-view-type="miniFicha" (compact duplicate, often the
        // selected hotel). Both carry data-hotelname so we dedupe by
        // name to avoid double-counting.
        //
        // Price source priority:
        //   1. data-hotel-totalprice attribute — populated with a signed
        //      delta like "-2,670 MXN" or "+10,916 MXN" on
        //      /accommodation/accommodationCityAvail.xhtml (where the
        //      production scraper actually lands).
        //   2. .c-price__primary visible text — used by the /vmash flow
        //      where the attribute is "0 MXN" for every card (different
        //      page layout). Falling back here keeps both code paths
        //      working from one place.
        //
        // Selected-hotel detection: data-selected="selected" attribute
        // is the canonical signal on the /accommodation page. Class-
        // based fallbacks cover other layouts.
        const cardList = document.querySelectorAll('[data-hotelname]');

        cardList.forEach(card => {
            const name = card.getAttribute('data-hotelname') || '';
            if (!name || seen.has(name)) return;
            seen.add(name);

            const isSelectedHotel = card.getAttribute('data-selected') === 'selected'
                                 || card.classList.contains('c-card--selected')
                                 || card.classList.contains('selected-hotel');

            // Source 1: the data attribute (works on /accommodation).
            const priceAttr = card.getAttribute('data-hotel-totalprice') || '';
            const attrMatch = priceAttr.match(/(-?\s*[\d,]+)/);
            let visiblePrice = attrMatch ? parseInt(attrMatch[1].replace(/[,\s]/g, ''), 10) : 0;
            let priceText = priceAttr;
            // Source 2: visible markup (works on /vmash where the
            // attribute is "0 MXN" for everyone). Selected hotel doesn't
            // need this — its price is the base by definition.
            if (visiblePrice === 0 && !isSelectedHotel) {
                const pEl = card.querySelector('.c-price__primary, .c-card__price .c-price__primary, .c-extended__button__price');
                priceText = pEl ? (pEl.textContent || '').replace(/\s+/g, ' ').trim() : priceAttr;
                const m = priceText.match(/([+-]?\s*[\d,]+)/);
                if (m) {
                    visiblePrice = parseInt(m[1].replace(/[,\s]/g, ''), 10) || 0;
                }
            }

            // Selected hotel: price = base. Non-selected: price = base + delta.
            // If base unknown (basePkg=0), price_delta=true and the Python
            // safety net drops the row. If base known, the delta path produces
            // an absolute total directly.
            let price;
            let isDelta;
            if (isSelectedHotel) {
                price = basePkg;          // already absolute
                isDelta = false;
            } else if (basePkg > 0) {
                price = basePkg + visiblePrice;  // absolute = base + delta
                isDelta = false;
            } else {
                price = visiblePrice;     // delta-mode, safety net handles
                isDelta = true;
            }

            const currency = priceText.includes('USD') ? 'USD' : 'MXN';
            const stars = parseInt(card.getAttribute('data-hotel-category') || '0', 10);
            const destination = card.getAttribute('data-destinationname') || '';

            const text = (card.innerText || '').toLowerCase();
            let board = '';
            if (text.includes('todo incluido') || text.includes('all inclusive')) board = 'Todo Incluido';
            else if (text.includes('desayuno') || text.includes('breakfast')) board = 'Desayuno';
            else if (text.includes('media pension') || text.includes('half board')) board = 'Media Pension';
            else if (text.includes('pension completa') || text.includes('full board')) board = 'Pension Completa';
            else if (text.includes('solo alojamiento') || text.includes('solo habitacion') || text.includes('solo hospedaje') || text.includes('room only')) board = 'Solo Hospedaje';

            const roomEl = card.querySelector('[class*=room-type], [class*=roomType], [class*=room_type]');
            const roomType = roomEl ? roomEl.textContent.trim() : '';

            // Read from the live portal on 2026-10-30: a green «Cancelacion gratuita» badge, and the guests' score in `.c-rating__score` («7,6»).
            const ratingEl = card.querySelector('.c-rating__score');
            const rating = ratingEl ? (ratingEl.textContent || '').trim().replace(',', '.') : '';

            results.push({
                hotel_name: name,
                stars: stars,
                zone: destination,
                board: board,
                price_total: price,
                price_delta: isDelta,
                price_currency: currency,
                room_type: roomType,
                free_cancellation: /cancelaci[oó]n gratuita/i.test(card.innerText || ''),
                rating: rating,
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
    }""", {"basePkg": base_package_price})

    return results


XIINBAL_COMMISSION_JS = r"""() => {
    const money = (text) => { const m = /([\d,]+(?:\.\d+)?)\s*MXN/.exec(text || ''); return m ? parseFloat(m[1].replace(/,/g, '')) : null; };
    const label = Array.from(document.querySelectorAll('label, span, div')).find(e => /^Comisi[oó]n base$/.test((e.textContent || '').trim()));
    let box = label;
    for (let i = 0; i < 6 && box && !box.querySelector('input'); i++) box = box.parentElement;
    const input = box ? box.querySelector('input') : null;
    const total = /([\d,]+(?:\.\d+)?)\s*MXN\s*Precio total/i.exec(document.body.textContent.replace(/\s+/g, ' '));
    return { commission: input ? money(input.value) : null, total: total ? parseFloat(total[1].replace(/,/g, '')) : null };
}"""


XIINBAL_PHOTOS_JS = """() => Array.from(document.querySelectorAll('.dev-gallery-hotel-image img, img[src*="static-images.webbeds.com"], img[data-src*="static-images.webbeds.com"]')).map((i) => i.currentSrc || i.src || i.getAttribute('data-src') || '').filter((s) => s.indexOf('cdn.travelconline.com') >= 0)"""   # the hotel's own pictures (static-images.webbeds.com); the rooms' are another host


def _xiinbal_photos(detail):
    """The photos of the hotel's gallery on its page (read on 2026-11-03: `.dev-gallery-hotel-image`, the same carousel several times over, behind the image resizer `cdn.travelconline.com`), distinct and in order. Never raises."""
    try:
        detail.mouse.wheel(0, 700)   # the gallery loads its pictures as the page is scrolled (the 5th option of Edgar's search of 2026-11-03 came back with none)
        for _ in range(10):
            found = list(dict.fromkeys(detail.evaluate(XIINBAL_PHOTOS_JS)))
            if found:
                return found[:5]
            time.sleep(1.5)
    except Exception:
        pass
    return []


def _xiinbal_read_commission(page, hotel_name):
    """`_xiinbal_read_commission_once` up to twice: on Edgar's Las Vegas search of 2026-11-05 two of the five options came back without their commission or photos although the same read, run alone minutes later, got both for all three hotels, so the failure is intermittent (the page's timing). A read that comes back without the commission or without photos is asked once more, and a read that still lacks them says so in the log (it used to leave nothing)."""
    got = None
    for attempt in (1, 2):
        got = _xiinbal_read_commission_once(page, hotel_name)
        if got and got.get("commission_amount") and got.get("photos"):
            return got
        print(f"[Xiinbal]   read of {hotel_name[:30]} incomplete (try {attempt}): commission={'yes' if (got or {}).get('commission_amount') else 'no'} photos={len((got or {}).get('photos') or [])}", flush=True)
    return got


def _xiinbal_read_commission_once(page, hotel_name):
    """The exact «Comisión base» of a hotel of the results list (read from the live portal on 2026-10-30): «Ver opciones» opens its page in a new tab, «Elegir» of its first rate leads to the summary, and the summary's «Datos de
    agencia» has the amount (a section that is in the DOM when it is folded). Nothing is confirmed or paid: the summary's «Confirmar» is never pressed. `{"commission_amount": a, "reference_total": t}`: the amount is the
    commission for the whole trip of THAT rate, `t` the summary's total price for it (the caller scales it to the price of the option it ranks), or None."""
    name = hotel_name.replace('"', '\\"')
    card = page.locator(f'[data-hotelname="{name}"]').filter(has_text="Ver opciones").first
    detail = None
    photos = []
    try:
        href = card.locator("a", has_text="Ver opciones").first.get_attribute("href", timeout=15000)   # opened in a tab of its own: the list page is left as it is (a click opens it in the same tab or in a new one, depending on the list)
        if not href:
            return None
        detail = page.context.new_page()
        detail.goto(page.url if href.startswith("#") else __import__("urllib.parse", fromlist=["urljoin"]).urljoin(page.url, href), wait_until="domcontentloaded", timeout=60000)
        try:
            detail.wait_for_url("**/available/**", timeout=45000)   # the hotel's page first shows a «waiting» page and then the rates
        except Exception:
            pass
        _dismiss_modals(detail)   # the cookies dialog of a new tab covers the rates (the scraper's own helper removes it)
        photos = _xiinbal_photos(detail)   # the hotel's gallery, read on the page the commission needs anyway
        detail.locator("a:text-is('Elegir')").first.click(timeout=30000)   # JSF command links have no href: they are not «links» for the role locator
        detail.wait_for_url("**/summary.xhtml**", timeout=30000)
        for _ in range(10):
            got = detail.evaluate(XIINBAL_COMMISSION_JS)
            if got.get("commission") and got.get("total"):
                return {"commission_amount": got["commission"], "reference_total": got["total"], "photos": photos}
            time.sleep(1.5)
        return {"photos": photos} if photos else None
    except Exception as e:
        print(f"[Xiinbal]   commission of {hotel_name[:30]} not read: {e}", flush=True)
        return {"photos": photos} if photos else None
    finally:
        if detail is not None:
            try:
                detail.close()
            except Exception:
                pass


def _post_filter(results, quote_request):
    """Post-extraction filter for star/meal when portal filters fail or are unreliable."""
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
        print(f"[Xiinbal] Post-filter: {len(filtered)}/{len(results)} match", flush=True)
        return filtered
    print(f"[Xiinbal] Post-filter: 0/{len(results)} match — returning all", flush=True)
    return results


def _calculate_nights(fecha_ida, fecha_vuelta):
    """Calculate number of nights between two dates (YYYY-MM-DD format)."""
    try:
        d1 = datetime.strptime(fecha_ida, "%Y-%m-%d")
        d2 = datetime.strptime(fecha_vuelta, "%Y-%m-%d")
        return max((d2 - d1).days, 1)
    except Exception:
        return 0


def search_xiinbal(quote_request, max_results=5, read_exact=None):
    MEAL_APPLIED["v"] = False
    CURRENCY["peso"] = None
    """Main entry point — login, search, extract, return.

    When XIINBAL_USE_AGENT=1, delegates to the Claude Computer Use
    agent (providers/xiinbal_agent.py) instead of the hand-rolled
    extraction. Flag-gated, falls back to legacy on agent error.
    """
    if os.getenv("XIINBAL_USE_AGENT", "").strip().lower() in ("1", "true", "yes"):
        try:
            from providers.xiinbal_agent import search_xiinbal_agent
            return search_xiinbal_agent(quote_request, max_results=max_results)
        except Exception as e:
            print(f"[Xiinbal] Agent mode failed: {e} — falling through to legacy scraper", flush=True)

    t0 = time.time()
    all_results = []
    errors = []
    flight_data = {'flight_details': [], 'all_flight_options': []}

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
            if not _login(page, context):
                errors.append("Login failed")
                browser.close()
                return {"source": "xiinbal", "results": [], "errors": errors}

            used_flights = _search(page, quote_request)

            # If flight+hotel flow, handle flight selection wizard.
            # Keep the airport-force picker: when the client asks for
            # AICM/MEX (or other specific airport), we apply the
            # Xiinbal (MEX) filter and commit whatever flight combo
            # Xiinbal defaults to after filtering. Per-hotel rate
            # commits are OFF by default (created session-drifted
            # totals), so every hotel just carries the committed
            # default combo + the list-page total.
            if used_flights:
                try:
                    destino = quote_request.get("destino", "Cancun")
                    dest_iata = _city_to_iata(destino)
                    salida_raw = (quote_request.get("ciudad_salida") or "").strip()
                    req_origin = _forced_origin_iata(salida_raw)
                    flight_data = _select_flights(
                        page,
                        dest_iata=dest_iata,
                        required_origin_iata=req_origin,
                    )
                except Exception as e:
                    print(f"[Xiinbal] Flight selection error: {e}", flush=True)
                    errors.append(f"Flight selection: {str(e)[:100]}")

            # Load all hotels before filtering (click "Ver más alojamientos")
            # This must run BEFORE _apply_filters for both flight+hotel and hotel-only flows
            try:
                _load_more_hotels(page)
            except Exception as e:
                print(f"[Xiinbal] Load more hotels error: {e}", flush=True)

            # Apply filters (star, meal plan)
            try:
                _apply_filters(page, quote_request)
            except Exception as e:
                print(f"[Xiinbal] Filter application error: {e}", flush=True)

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

            raw = _extract_results(page, max(max_results * 3, 30))
            print(f"[Xiinbal] Extracted {len(raw)} hotels from DOM", flush=True)

            # AI vision fallback if DOM extraction returned nothing
            if len(raw) == 0:
                print("[Xiinbal] DOM returned 0 — trying AI vision fallback", flush=True)
                try:
                    from providers.ai_vision import extract_hotels_from_screenshot
                    screenshot_path = "static/debug_xiinbal_results.png"
                    page.screenshot(path=screenshot_path, full_page=True)
                    ai_raw = extract_hotels_from_screenshot(screenshot_path, "Xiinbal", max_results=max_results)
                    if ai_raw:
                        # Reshape to match DOM extraction format
                        raw = [{
                            "hotel_name": h.get("hotel_name", ""),
                            "stars": h.get("stars", 0),
                            "zone": h.get("zone", ""),
                            "board": h.get("board", ""),
                            "price_total": h.get("price_total", 0),
                            "price_currency": h.get("price_currency", "MXN"),
                            "price_delta": False,
                            "room_type": "",
                            "ai_fallback": True,
                        } for h in ai_raw]
                        print(f"[Xiinbal] AI vision recovered {len(raw)} hotels", flush=True)
                except Exception as e:
                    print(f"[Xiinbal] AI vision fallback failed: {e}", flush=True)

            # Post-extraction filtering (fallback when portal filters fail)
            raw = _post_filter(raw, quote_request)
            raw = raw[:max_results]

            # Calculate nights
            fecha_ida = quote_request.get("fecha_ida", "")
            fecha_vuelta = quote_request.get("fecha_vuelta", "")
            nights = _calculate_nights(fecha_ida, fecha_vuelta)

            # Get base package price for delta→absolute conversion.
            # When the picker fallback committed a new combo and we
            # landed on the accommodation page, the vmash-captured
            # base is STALE (reflects the default NLU combo). Re-read
            # from the current sidebar so hotel price deltas compute
            # against the committed MEX base.
            base_pkg = flight_data.get('base_package_price', 0) if used_flights else 0
            fd_picker_landed = bool(flight_data.get('picker_landed_on_hotels'))
            if used_flights and fd_picker_landed:
                fresh_result = page.evaluate(r"""() => {
                    const text = document.body.innerText || '';
                    let m = text.match(/([\d,.]+)\s*MXN\s*Precio total/i)
                         || text.match(/Precio total[^\d]*([\d,.]+)\s*MXN/i);
                    let currency = 'MXN';
                    if (!m) {
                        m = text.match(/USD?\$\s*([\d,.]+)\s*Precio total/i)
                         || text.match(/Precio total[^\d]*USD?\$\s*([\d,.]+)/i);
                        if (m) currency = 'USD';
                    }
                    let diag = '';
                    if (!m) {
                        const tags = ['Precio total', 'Precio', 'Total', 'MXN', 'US$', 'USD', 'Resumen'];
                        for (const t of tags) {
                            const i = text.indexOf(t);
                            if (i >= 0) {
                                diag = `(near "${t}"): ` + text.slice(Math.max(0, i-500), i+500).replace(/\s+/g, ' ');
                                break;
                            }
                        }
                        if (!diag) diag = '(no price keywords in body)';
                    }
                    return {value: m ? parseFloat(m[1].replace(/,/g, '')) : 0, currency: currency, diag: diag};
                }""") or {"value": 0, "currency": "", "diag": "(eval returned null)"}
                fresh = fresh_result.get("value", 0) if isinstance(fresh_result, dict) else (fresh_result or 0)
                fresh_cur = fresh_result.get("currency", "") if isinstance(fresh_result, dict) else ""
                if fresh > 0:
                    print(f"[Xiinbal] Committed-combo base package price (post-picker): "
                          f"{fresh:,.0f} {fresh_cur} (was ${base_pkg:,.0f})", flush=True)
                    base_pkg = fresh
                elif isinstance(fresh_result, dict):
                    print(f"[Xiinbal] post-picker base price miss: {fresh_result.get('diag', '?')[:1100]}", flush=True)
            if used_flights and base_pkg > 0 and not fd_picker_landed:
                print(f"[Xiinbal] Using base package price from summary: ${base_pkg:,.0f}", flush=True)
            elif used_flights and base_pkg == 0:
                # Fallback: try reading from current page
                base_pkg = page.evaluate(r"""() => {
                    const text = document.body.innerText || '';
                    const m = text.match(/Precio total[^0-9]*([\d,.]+)\s*MXN/i);
                    return m ? parseFloat(m[1].replace(/,/g, '')) : 0;
                }""") or 0
                if base_pkg > 0:
                    print(f"[Xiinbal] Base package price from page: ${base_pkg:,.0f}", flush=True)

            # If the client pinned a specific origin airport AND the
            # vmash extraction came back empty of it (portal defaulted
            # to a different metro airport), drive the wizard one hotel
            # deeper to reach the Edita-flight page where the airport
            # filter sidebar lives, tick the filter, and read the
            # filtered list. These become the shared flight options for
            # every hotel in the result. Navigates away from the hotel
            # list irreversibly, so we do it AFTER extracting all
            # hotels. Fails gracefully: if anything throws, the
            # origin_mismatch badge still warns the agent.
            # Edita-flow fallback: when the vmash scrape lacks the
            # client-forced airport for either direction, drive through
            # hotel → review → Edita → tick filter → read.
            salida_raw = (quote_request.get("ciudad_salida") or "").strip()
            forced_iata = _forced_origin_iata(salida_raw)
            all_legs = flight_data.get("all_flight_options") or []
            has_forced_ida = any(
                f.get("departure_airport") == forced_iata
                and not f.get("direction", "ida").startswith("vuelta")
                for f in all_legs
            ) if forced_iata else True
            has_forced_vuelta = any(
                f.get("arrival_airport") == forced_iata
                and f.get("direction", "ida").startswith("vuelta")
                for f in all_legs
            ) if forced_iata else True
            if forced_iata and used_flights and not (has_forced_ida and has_forced_vuelta):
                print(f"[Xiinbal] Triggering Edita fallback for {forced_iata} (has_ida={has_forced_ida}, has_vuelta={has_forced_vuelta})", flush=True)
                try:
                    destino = quote_request.get("destino", "Cancun")
                    dest_iata = _city_to_iata(destino)
                    filtered = _fetch_flights_with_airport_filter(page, forced_iata, dest_iata)
                    if filtered:
                        ida = [f for f in filtered if not f.get("direction","ida").startswith("vuelta")]
                        vuelta = [f for f in filtered if f.get("direction","ida").startswith("vuelta")]
                        ida.sort(key=lambda f: f.get("package_price") or 10**9)
                        vuelta.sort(key=lambda f: f.get("package_price") or 10**9)
                        if ida:
                            ida[0]["selected"] = True
                        if vuelta:
                            vuelta[0]["selected"] = True
                        flight_data["flight_details"] = (
                            ([ida[0]] if ida else []) + ([vuelta[0]] if vuelta else [])
                        )
                        flight_data["all_flight_options"] = _filter_flights_to_civil_hours(
                            filtered, keep_per_direction=3,
                            required_origin_iata=forced_iata,
                        )
                        flight_data["origin_mismatch"] = False
                        print(f"[Xiinbal] Edita fallback merged {len(flight_data['all_flight_options'])} legs ({len(ida)} ida / {len(vuelta)} vuelta raw)", flush=True)
                    else:
                        print("[Xiinbal] Edita fallback returned no flights", flush=True)
                except Exception as e:
                    import traceback
                    print(f"[Xiinbal] Edita fallback crashed: {e}\n{traceback.format_exc()}", flush=True)

            origin_mismatch = bool(flight_data.get('origin_mismatch'))
            if origin_mismatch:
                print("[Xiinbal] Origin mismatch: client wanted MEX, portal had no MEX flights", flush=True)

            # Per-hotel rate commit loop is OFF by default — session-
            # dependent Xiinbal quoting made those per-rate totals
            # drift from the agent's portal view. Every hotel now
            # carries the accommodation-list total against the
            # committed MEX combo base (what Xiinbal serves on the
            # list itself). XIINBAL_PER_HOTEL_RATES=1 re-enables the
            # advanced flow if we want to revisit.
            hotel_rate_options = {}
            fd_picker_landed = bool(flight_data.get('picker_landed_on_hotels'))
            per_hotel_rates_enabled = os.getenv("XIINBAL_PER_HOTEL_RATES", "").strip().lower() in ("1", "true", "yes")
            if fd_picker_landed and per_hotel_rates_enabled:
                top_n = min(3, len(raw))
                print(f"[Xiinbal] Fetching rate options per hotel (top {top_n})...", flush=True)
                for hi in range(top_n):
                    hname = raw[hi].get("hotel_name", "")
                    if not hname:
                        continue
                    try:
                        rates = _fetch_hotel_rate_options(page, hname)
                        if rates:
                            hotel_rate_options[hname] = rates
                            print(f"[Xiinbal]   ✓ {hname[:40]}: {len(rates)} rates — cheapest total ${rates[0].get('price_total', 0):,.0f}", flush=True)
                        else:
                            print(f"[Xiinbal]   × {hname[:40]}: no rates scraped", flush=True)
                    except Exception as e:
                        print(f"[Xiinbal]   × {hname[:40]}: rate scrape exception: {e}", flush=True)

            for i, h in enumerate(raw):
                price_total = h.get("price_total", 0)

                # Convert delta prices to absolute for flight+hotel mode.
                # data-hotel-totalprice on each accommodation card is a
                # DELTA against the base flight package when the card
                # carries data-hotel-showdifferenceinprices=true.
                if h.get("price_delta"):
                    if base_pkg > 0:
                        price_total = base_pkg + price_total
                        if price_total < 0:
                            price_total = 0
                    else:
                        # Delta mode without a known base would emit a
                        # price ~30x too low (the delta passes through
                        # as if it were the total). Drop the result —
                        # better to show fewer hotels than to quote
                        # $1,066 for a 5★ AI Cancún package that's
                        # actually ~$31,000. If you hit this log a lot,
                        # the regexes in _read_vmash_total
                        # (providers/xiinbal_scraper.py:1554) and the
                        # post-picker fallback near line 2673 stopped
                        # matching — Xiinbal probably changed the
                        # sidebar DOM and they need widening.
                        print(
                            f"[Xiinbal] DROP {h.get('hotel_name', '?')}: "
                            f"delta price ${price_total:,.0f} but base_pkg=0 "
                            f"— would emit absurdly low total. Fix base_pkg "
                            f"extraction.",
                            flush=True,
                        )
                        continue

                # Prefer the cheapest-rate committed total when
                # available (portal-exact per rate). `price_total`
                # on each rate dict is already the full party total
                # read from the summary page — no multiplication.
                hname = h.get("hotel_name", "")
                rate_options = hotel_rate_options.get(hname) or []
                review_exact = None
                if rate_options:
                    cheapest_total = rate_options[0].get("price_total") or 0
                    if cheapest_total > 0:
                        review_exact = cheapest_total
                        price_total = review_exact

                # Skip hotels with invalid prices
                if price_total <= 0:
                    continue

                # Sanity floor: any package quote under $500 MXN total is
                # mathematically impossible (the cheapest hostel + a one-way
                # bus exceeds that). When we see one it means the absolute-
                # mode path mis-read the data-hotel-totalprice attribute —
                # either the portal switched to a per-night/per-person/
                # score field, or the regex on line 2526 grabbed a leading
                # digit fragment. Drop these instead of shipping $69 MXN
                # cotizaciones to the agent. Log the raw price string so
                # we can fix the parse later.
                if not h.get("price_delta") and price_total < 500:
                    print(
                        f"[Xiinbal] DROP {h.get('hotel_name', '?')}: "
                        f"absolute price ${price_total} below sanity floor "
                        f"($500 MXN). Raw priceStr likely a non-price field "
                        f"on data-hotel-totalprice. Consider re-inspecting "
                        f"the card markup with MCP.",
                        flush=True,
                    )
                    continue

                price_per_night = round(price_total / nights, 2) if nights > 0 and price_total > 0 else 0

                # If the picker path ran AND we didn't successfully
                # fetch a review-page total for this hotel, the listed
                # total is approximate. Clear the flag when review
                # gave us the portal-exact number.
                price_approximate = bool(fd_picker_landed) and not (review_exact and review_exact > 0)

                # Convert scraped rate options into the shared
                # ProviderRoom shape the frontend already renders.
                # price_total on each rate is already the full party
                # total from the committed summary page — pass through
                # as-is (frontend divides by totalTravelers for p/p).
                rooms_list = []
                for rate in rate_options:
                    rooms_list.append({
                        "room_type": rate.get("room_type", ""),
                        "board": rate.get("board", "") or h.get("board", ""),
                        "price_total": int(round(rate.get("price_total") or 0)),
                        "cancellation": rate.get("cancellation", ""),
                        "badge": ", ".join(rate.get("badges") or []),
                    })

                # Per-hotel flight list: one ida + one vuelta (the
                # committed default). Strip alternatives so the UI
                # dropdown only shows the single chosen combo.
                default_flights = flight_data.get('flight_details', [])
                if not default_flights:
                    # Fallback to the selected legs inside
                    # all_flight_options if flight_details wasn't
                    # populated (non-AICM path).
                    default_flights = [
                        f for f in flight_data.get('all_flight_options', []) or []
                        if f.get("selected")
                    ]
                    if not default_flights:
                        # Last resort: first ida + first vuelta.
                        all_f = flight_data.get('all_flight_options', []) or []
                        ida_first = next((f for f in all_f if not (f.get("direction") or "").startswith("vuelta")), None)
                        vuelta_first = next((f for f in all_f if (f.get("direction") or "").startswith("vuelta")), None)
                        default_flights = [x for x in (ida_first, vuelta_first) if x]

                # Pre-dawn return warning: a vuelta whose departure is
                # before 11:00 requires the traveler to leave the
                # hotel in the early morning (e.g. 7:03 departure =
                # check-out around 4:30 AM). Aligns with flight_filter's
                # VUELTA_DEPARTURE_MIN (11:00) so the scraper picker
                # and the pill agree on what counts as "civil hours".
                def _is_uncivil_return(t):
                    if not t or ":" not in t: return False
                    try:
                        h_, m_ = t.split(":")[:2]
                        total = int(h_) * 60 + int(m_)
                        return total < 11 * 60 or total > 22 * 60  # civil window 11:00-22:00
                    except Exception:
                        return False
                return_predawn = False
                for leg in default_flights:
                    d = (leg.get("direction") or "").lower()
                    if d.startswith("vuelta") or d.startswith("regreso"):
                        if _is_uncivil_return(leg.get("departure_time")):
                            return_predawn = True
                        break

                all_results.append({
                    "hotel_name": h.get("hotel_name", ""),
                    "supplier": "Xiinbal",
                    "stars": h.get("stars", 0),
                    "zone": h.get("zone", ""),
                    "board": h.get("board", ""),
                    "nights": nights,
                    "origin_mismatch": origin_mismatch,
                    "return_predawn": return_predawn,
                    "price_approximate": price_approximate,
                    "price_per_person": price_total,
                    "price_per_night": price_per_night,
                    "price_total": price_total,
                    "price_currency": h.get("price_currency", "MXN"),
                    "badge": "",
                    "highlights": "",
                    "rooms": rooms_list,
                    "recommended_room": rooms_list[0] if rooms_list else (
                        {"room_type": h.get("room_type", "")} if h.get("room_type") else {}
                    ),
                    "flight_details": default_flights,
                    # Only the committed pair — no alternatives to
                    # swap. One flight combo per Xiinbal option.
                    "all_flight_options": default_flights,
                    "cheapest_combo": {},
                    "flight_included": used_flights,
                    "free_cancellation": bool(h.get("free_cancellation")),
                    "rating": h.get("rating", ""),
                    "option_id": f"xiinbal_{i}",
                })

            if read_exact and all_results:
                # The exact commission of the hotels that came out in the three options (provider_results.with_exact_commission): the list page is still open and each hotel is read in a page of its own.
                try:
                    all_results = read_exact(all_results, lambda name: _xiinbal_read_commission(page, name)) or all_results
                except Exception as e:
                    print(f"[Xiinbal] Reading the exact commissions failed: {e}", flush=True)

        except Exception as e:
            print(f"[Xiinbal] Error: {e}", flush=True)
            errors.append(str(e)[:200])
            try:
                page.screenshot(path="static/debug_xiinbal_error.png")
            except Exception:
                pass
        finally:
            browser.close()

    deterministic_result = {
        "source": "xiinbal",
        "results": all_results,
        "errors": errors,
        "search_time_seconds": round(time.time() - t0, 1),
        "meal_filter_applied": MEAL_APPLIED["v"],
        "currency_is_peso": CURRENCY["peso"],
    }

    # Tier-2 vision fallback. Only runs when XIINBAL_AGENT_FALLBACK=1
    # AND the deterministic scraper produced nothing usable — i.e. zero
    # results OR every result tagged origin_mismatch (means we forced
    # an airport the portal couldn't honour and the deterministic pass
    # gave up). Single-attempt, errors-on-fallback don't blow up the
    # whole call; the deterministic result still ships if the agent
    # also fails. Costs ~$0.05-0.30 per fallback run vs ~$0 for the
    # deterministic path, so we only pay it when we need to.
    if os.getenv("XIINBAL_AGENT_FALLBACK", "").strip().lower() in ("1", "true", "yes"):
        no_useful_results = (
            not all_results
            or all((r.get("origin_mismatch") for r in all_results))
        )
        if no_useful_results:
            print(f"[Xiinbal] Tier-2 fallback: deterministic returned {len(all_results)} useful — invoking agent", flush=True)
            try:
                from providers.xiinbal_agent import search_xiinbal_agent
                agent_result = search_xiinbal_agent(quote_request, max_results=max_results)
                if agent_result.get("results"):
                    agent_result["fallback_used"] = True
                    agent_result["deterministic_errors"] = errors
                    return agent_result
                print(f"[Xiinbal] Tier-2 fallback also returned 0 results — keeping deterministic empty result", flush=True)
            except Exception as e:
                print(f"[Xiinbal] Tier-2 fallback raised: {type(e).__name__}: {e}", flush=True)

    return deterministic_result
