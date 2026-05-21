"""
HotelDO hand-coded Playwright scraper.

Portal: https://ag00098279-hoteldo.e-agencias.com
Login: reCAPTCHA — uses saved cookies from manual login.
Cookies: hoteldo_cookies.json (Playwright format).

Search modes:
  - Alojamientos (hotel-only): /accommodations/results/{CIT_code}/{dates}/{occ}
  - Paquetes (hotel+flight): /trip/start/FH/{CIT_origin}/{CIT_dest}/{dates}/{CIT_dest}/{dates}/{occ}
  - Vuelos (flights-only): /shop/flights/results/roundtrip/{IATA_origin}/{IATA_dest}/{dates}/{adults}/{children}/{infants}
"""

import json
import os
import re
import random
import time
import urllib.parse
from datetime import datetime
from pathlib import Path

from playwright.sync_api import sync_playwright

PROJECT_ROOT = Path(__file__).resolve().parent.parent
HOTELDO_URL = "https://ag00098279-hoteldo.e-agencias.com"
COOKIES_PATH = PROJECT_ROOT / "hoteldo_cookies.json"
# On the Mexican VPS we log into HotelDO via a real Chrome (through VNC) so
# cookies are bound to the VPS IP + Chrome fingerprint. Playwright then
# launches the same Chrome binary on the same profile → DataDome/Cloudflare
# see a consistent session and don't invalidate. If this dir exists at
# scraper runtime, we prefer it over COOKIES_PATH.
CHROME_PROFILE_DIR = PROJECT_ROOT / "chrome_profile" / "hoteldo"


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
        # Normalize cookie format (Chrome extension → Playwright)
        for c in cookies:
            ss = c.get("sameSite")
            if ss == "no_restriction":
                c["sameSite"] = "None"
            elif ss == "lax":
                c["sameSite"] = "Lax"
            elif ss == "strict":
                c["sameSite"] = "Strict"
            elif ss not in ("Strict", "Lax", "None"):
                c["sameSite"] = "Lax"
            if "expirationDate" in c:
                c["expires"] = c.pop("expirationDate")
            for key in ("hostOnly", "session", "storeId"):
                c.pop(key, None)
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


def _detect_search_mode(quote_request):
    """Determine search mode: 'hotels', 'packages', or 'flights'.

    Returns one of: 'hotels', 'packages', 'flights'
    """
    tipo = (quote_request.get("tipo") or "").lower()
    ciudad_salida = (quote_request.get("ciudad_salida") or "").strip()

    # Flights-only: explicit "solo vuelo" / "only flight"
    if any(k in tipo for k in ("solo vuelo", "only flight")):
        return "flights"
    if "vuelo" in tipo and not any(k in tipo for k in ("hotel", "paquete", "todo incluido", "hospedaje", "alojamiento")):
        return "flights"

    # Packages: ciudad_salida provided or tipo mentions paquete/vuelo+hotel
    if ciudad_salida or any(k in tipo for k in ("paquete", "vuelo", "flight", "transporte")):
        return "packages"

    return "hotels"


def _resolve_city(page, destino, profile="sbox-hotels-facet", prefer_iata=""):
    """Call suggestions API. Returns {code, iata, display} or None.

    When `prefer_iata` is given, prefer an AIRPORT-type suggestion whose
    IATA matches (so the caller can force e.g. MEX/Benito Juárez over
    the default city-level suggestion which resolves to the cheapest
    metro airport — often NLU/AIFA).
    """
    hint = urllib.parse.quote(destino)
    result = page.evaluate(f"""async () => {{
        try {{
            const resp = await fetch('/suggestions?locale=es_MX&profile={profile}&hint={hint}');
            const data = await resp.json();
            const groups = data.items || data.groups || [];
            const prefer = {repr(prefer_iata or "")}.toUpperCase();
            if (prefer) {{
                for (const g of groups) {{
                    for (const item of (g.items || [])) {{
                        const t = item.target || {{}};
                        if (t.type === 'AIRPORT' && (t.code || '').toUpperCase() === prefer) {{
                            return {{code: t.gid || t.id, iata: t.code || '', display: item.display, matched: 'airport'}};
                        }}
                    }}
                }}
            }}
            for (const g of groups) {{
                for (const item of (g.items || [])) {{
                    const t = item.target || {{}};
                    if (t.type === 'CITY' || t.type === 'DESTINATION' || t.type === 'AIRPORT') {{
                        return {{code: t.gid || t.id, iata: t.code || '', display: item.display, matched: 'first'}};
                    }}
                }}
            }}
            for (const g of groups) {{
                for (const item of (g.items || [])) {{
                    const parents = (item.target || {{}}).parents || {{}};
                    if (parents.city) {{
                        const t = item.target || {{}};
                        return {{code: parents.city, iata: t.code || '', display: item.display, matched: 'parent'}};
                    }}
                }}
            }}
            return null;
        }} catch(e) {{ return null; }}
    }}""")
    if result:
        tag = f" [force {prefer_iata}]" if prefer_iata else ""
        print(f"[HotelDO] Resolved '{destino}' -> {result['code']} / {result.get('iata','')} ({result.get('display','')}){tag}", flush=True)
    return result


def _is_aicm_request(raw):
    """Did the client explicitly ask for the AICM/Benito Juárez airport?"""
    v = (raw or "").strip().lower()
    return v in ("ciudad de mexico", "ciudad de méxico", "cdmx", "aicm", "mex")


# HotelDO's /trip/start/FH package URL only renders the flight+hotel
# wizard when the origin is a CITY-level code (CIT_XXXX). If the
# autocomplete returns an AIRPORT-level code (AIR_XXXX for inputs like
# "AIFA"/"NLU"), the page comes back with hotels but no .FLIGHT step,
# so we extract hotels without flight legs. Map common airport-name
# inputs to their parent city BEFORE resolving, so the autocomplete
# returns CITY for packages mode.
_AIRPORT_TO_CITY_HINT = {
    "aifa": "Ciudad de Mexico",
    "nlu": "Ciudad de Mexico",
    "mex": "Ciudad de Mexico",
    "aicm": "Ciudad de Mexico",
    "tlc": "Toluca",
    "gdl": "Guadalajara",
    "mty": "Monterrey",
    "cun": "Cancun",
    "sjd": "Los Cabos",
    "pvr": "Puerto Vallarta",
    "hux": "Huatulco",
    "mzt": "Mazatlan",
    "bjx": "Leon",
}


def _package_origin_hint(ciudad_salida):
    """Return a city-level hint for package-URL construction. Maps
    airport codes/names to the city; otherwise returns the input
    unchanged. See _AIRPORT_TO_CITY_HINT."""
    if not ciudad_salida:
        return "Ciudad de Mexico"
    key = ciudad_salida.strip().lower()
    return _AIRPORT_TO_CITY_HINT.get(key, ciudad_salida)


def _build_occ_str(adultos, ninos, edades_ninos):
    """Build occupancy string: adults[-childage1[-childage2...]]"""
    parts = [str(adultos)]
    if ninos > 0:
        edades = edades_ninos or []
        for i in range(ninos):
            age = edades[i] if i < len(edades) else 8
            parts.append(str(age))
    return "-".join(parts)


def _search(page, quote_request, force_airport: bool = True):
    """Navigate to results URL based on search mode.

    Returns: (mode, flight_data) where mode is 'hotels'/'packages'/'flights'
    and flight_data is a list of extracted flights (for flights mode).

    `force_airport=False` skips the force-MEX/NLU airport filter loop
    (including its fallback "restore unfiltered results" nav). The
    agent path uses this — force-airport logic breaks more often than
    it helps, and the agent handles airport rules in its prompt instead.
    """
    destino = quote_request.get("destino", "Cancun")
    fecha_ida = quote_request.get("fecha_ida", "")
    fecha_vuelta = quote_request.get("fecha_vuelta", "")
    adultos = quote_request.get("adultos", 2)
    ninos = quote_request.get("ninos", 0)
    edades_ninos = quote_request.get("edades_ninos", [])
    ciudad_salida = (quote_request.get("ciudad_salida") or "").strip()

    mode = _detect_search_mode(quote_request)
    occ_str = _build_occ_str(adultos, ninos, edades_ninos)

    force_aicm = _is_aicm_request(ciudad_salida)
    prefer_origin = "MEX" if force_aicm else ""

    if mode == "flights":
        # Resolve IATA codes via flights suggestions
        origin = _resolve_city(page, ciudad_salida or "Ciudad de Mexico", profile="sbox-flights", prefer_iata=prefer_origin)
        dest = _resolve_city(page, destino, profile="sbox-flights")
        if not origin or not dest:
            print("[HotelDO] Could not resolve airport codes for flights", flush=True)
            return mode, []

        # Flights URL takes IATA directly — override to MEX when forced,
        # even if suggestions fell back to the city default.
        origin_iata = prefer_origin or origin.get("iata") or "MEX"
        dest_iata = dest.get("iata") or "CUN"

        url = (
            f"{HOTELDO_URL}/shop/flights/results/roundtrip"
            f"/{origin_iata}/{dest_iata}/{fecha_ida}/{fecha_vuelta}"
            f"/{adultos}/{ninos}/0?from=SB&di=1&reSearch=true"
        )
        print(f"[HotelDO] Flights search: {url}", flush=True)
        page.goto(url, wait_until="domcontentloaded", timeout=60000)

        time.sleep(8)
        try:
            page.wait_for_selector('[class*=cluster], [class*=flight-card], [class*=itinerary]', timeout=30000)
            print("[HotelDO] Flight results loaded", flush=True)
        except Exception:
            time.sleep(10)
            print("[HotelDO] Flight results wait extended", flush=True)

        return mode, []

    elif mode == "packages":
        # Resolve CIT codes for origin + destination. For packages the
        # origin MUST resolve to a city-level (CIT_) code — if we pass
        # an airport code (AIR_), HotelDO's /trip/start/FH page comes
        # back with hotels but no flight wizard, so extracted combos
        # are flight-less. Map airport names/codes (AIFA, NLU, MEX,
        # TLC, ...) to the parent city BEFORE autocomplete so we get
        # a CIT_ result. The airport preference (if any) is still
        # honored later via `_apply_outbound_airport_filter`.
        origin_hint = _package_origin_hint(ciudad_salida)
        origin = _resolve_city(page, origin_hint, profile="sbox-flights", prefer_iata=prefer_origin)
        # Defensive: if the autocomplete still returned an AIR_ code
        # (possible for ambiguous inputs), drop back to the safe CDMX
        # default so at least we render packages rather than flightless
        # hotel rows.
        if origin and (origin.get("code") or "").startswith("AIR_"):
            print(
                f"[HotelDO] Autocomplete returned airport code {origin['code']} for "
                f"origin hint {origin_hint!r}; swapping to CIT_4474 so the packages "
                f"wizard renders with flight legs",
                flush=True,
            )
            origin = {"code": "CIT_4474", "iata": origin.get("iata") or "MEX", "display": "Ciudad de México"}
        dest = _resolve_city(page, destino, profile="sbox-hotels-facet")
        if not dest:
            print(f"[HotelDO] Could not resolve city for '{destino}'", flush=True)
            return mode, []

        origin_code = origin["code"] if origin else "CIT_4474"
        dest_code = dest["code"]

        url = (
            f"{HOTELDO_URL}/trip/start/FH"
            f"/{origin_code}/{dest_code}/{fecha_ida}/{fecha_vuelta}"
            f"/{dest_code}/{fecha_ida}/{fecha_vuelta}/{occ_str}"
            f"?from=PSB&nw=true&reSearch=true"
        )
        print(f"[HotelDO] Packages search: {url}", flush=True)

        # Human-like warm-up before hitting the search URL. HotelDO's
        # bot-detection serves a degraded (blank) page to sessions that
        # land cold on a deep search URL — verified 2026-04-27 (your
        # normal browser saw 20 hotels for the same URL while Steel saw
        # blank). Mouse-moves alone didn't help (verified later same
        # day). Now also walks home → /paquetes → deep URL so the
        # eventual page.goto has a real internal Referer header
        # (https://.../paquetes) instead of an empty referer that
        # screams "bot script". /paquetes also primes any session-
        # bound search tokens HotelDO injects on the package landing
        # page that the deep URL might otherwise be missing.
        try:
            print("[HotelDO] Warm-up: home → mouse moves → scroll → /paquetes → wait", flush=True)
            page.goto(f"{HOTELDO_URL}/", wait_until="domcontentloaded", timeout=30000)
            time.sleep(2 + random.uniform(0, 1))
            for x, y in [(420, 250), (680, 380), (520, 510), (300, 200)]:
                try:
                    page.mouse.move(x, y, steps=8 + int(random.uniform(0, 6)))
                except Exception:
                    pass
                time.sleep(0.3 + random.uniform(0, 0.4))
            try:
                page.mouse.wheel(0, 350)
                time.sleep(0.6 + random.uniform(0, 0.5))
                page.mouse.wheel(0, -150)
            except Exception:
                pass
            time.sleep(1.0 + random.uniform(0, 0.5))
            # Navigate to the package landing — this becomes the
            # Referer for the deep search URL below.
            page.goto(f"{HOTELDO_URL}/paquetes", wait_until="domcontentloaded", timeout=30000)
            time.sleep(2 + random.uniform(0, 1))
            for x, y in [(500, 350), (680, 250)]:
                try:
                    page.mouse.move(x, y, steps=10 + int(random.uniform(0, 4)))
                except Exception:
                    pass
                time.sleep(0.4 + random.uniform(0, 0.3))
        except Exception as _warm_e:
            print(f"[HotelDO] Warm-up failed (continuing): {_warm_e}", flush=True)

        page.goto(url, wait_until="domcontentloaded", timeout=60000)

        time.sleep(8)
        print(f"[HotelDO] After-goto URL: {page.url}", flush=True)
        try:
            body_text = (page.evaluate("() => document.body.innerText") or "")[:400]
            print(f"[HotelDO] Body preview: {body_text!r}", flush=True)
            try:
                Path("static").mkdir(exist_ok=True)
                Path("static/debug_hoteldo_packages.html").write_text(page.content(), encoding="utf-8")
            except Exception:
                pass
        except Exception as _e:
            print(f"[HotelDO] Body preview failed: {_e}", flush=True)
        try:
            page.wait_for_selector('.accommodation-cluster, .results-cluster-container, [class*=cluster]', timeout=30000)
            print("[HotelDO] Package results loaded", flush=True)
        except Exception:
            time.sleep(10)
            print("[HotelDO] Package results wait extended", flush=True)

        # HotelDO sometimes renders "No hay paquetes" as a banner on the
        # packages page when there's no flight+hotel combo for these
        # dates/route. PROBLEM: the same string can also appear when
        # HotelDO's bot-detection serves a degraded page to our Steel/
        # IPRoyal session even though packages exist (verified 2026-04-27:
        # the user's browser saw 20 hotels for the same URL while our
        # scraper saw "No hay paquetes"). False positive triggered the
        # broken hotel-only fallback URL and burned ~$0.14/search on a
        # confused agent thrashing on a blank page.
        # Until we add human-like warm-up or rotate to a less-flagged
        # proxy, treat "No hay paquetes" as advisory only — let the agent
        # see whatever HotelDO actually serves and report no_inventory
        # honestly instead of redirecting to a broken fallback.
        no_package_available = False
        if no_package_available:
            print("[HotelDO] Portal says 'No hay paquetes' — downgrading to hotel-only with warning pill", flush=True)
            page._hd_no_package_available = True  # type: ignore[attr-defined]
            # If the page didn't render clusters, bounce to the hotel-only
            # URL so we still return something useful to the agent.
            cluster_count = 0
            try:
                cluster_count = page.evaluate(
                    "() => document.querySelectorAll('.accommodation-cluster, .results-cluster-container').length"
                ) or 0
            except Exception:
                pass
            if cluster_count == 0:
                hotel_only_url = (
                    f"{HOTELDO_URL}/accommodations/results/{dest_code}"
                    f"/{fecha_ida}/{fecha_vuelta}/{occ_str}"
                    f"?from=SB2&facet=city&reSearch=true"
                )
                try:
                    page.goto(hotel_only_url, wait_until="domcontentloaded", timeout=60000)
                    time.sleep(5)
                    try:
                        page.wait_for_selector(
                            ".accommodation-cluster, .results-cluster-container",
                            timeout=30000,
                        )
                    except Exception:
                        pass
                    print("[HotelDO] Fallback hotel-only URL loaded", flush=True)
                except Exception as e:
                    print(f"[HotelDO] Hotel-only fallback failed: {e}", flush=True)

        # Force the outbound airport when the client asked for a specific
        # one (e.g. AICM). HotelDO's city-level codes (CIT_4474) let it
        # pick any airport in the metro; this step narrows the package
        # combos to the requested airport via the flight picker.
        #
        # Success path: we land on /trips/xs/PC<NEW> (single-combo
        # checkout). The featured combo there has a MEX-origin flight.
        # We signal this to the caller via a page-level attribute so the
        # extractor knows to emit just one result from the wizard (the
        # /trips/xs/ page has no 20-hotel list).
        #
        # Failure path (filter not offered, Siguiente doesn't navigate,
        # etc.): restore the original unfiltered packages URL so the
        # normal 20-hotel extraction still returns something. The UI's
        # "Vuelo no sale de AICM" pill communicates the mismatch.
        # Airport fallback policy: when the client asked for AICM (MEX),
        # try MEX first. If the portal genuinely has no MEX combos for
        # these dates/hotels, fall back to NLU (AIFA) — still Mexico
        # City metro. Never fall back to TLC (Toluca): it's a different
        # city entirely and shipping those quotes under a "CDMX" ask has
        # burned agents. The loop records which airport actually stuck
        # so downstream code can tell MEX from an AIFA fallback.
        page._hd_forced_airport_ok = False  # type: ignore[attr-defined]
        page._hd_forced_airport = None  # type: ignore[attr-defined]
        # Always remember the original results URL — the extraction step
        # uses it to navigate back after force-airport so we can extract
        # the full N-hotel list while still applying the MEX-locked flight
        # info captured on /trips/xs/.
        page._hd_original_results_url = page.url  # type: ignore[attr-defined]
        if prefer_origin and force_airport:
            original_results_url = page.url
            # MEX requested → try MEX, then NLU. Any other explicit
            # airport → try only that one.
            if prefer_origin.upper() == "MEX":
                fallback_chain = ["MEX", "NLU"]
            else:
                fallback_chain = [prefer_origin.upper()]
            applied_code: str | None = None
            for candidate in fallback_chain:
                try:
                    ok = _apply_outbound_airport_filter(page, candidate)
                except Exception as e:
                    print(f"[HotelDO] Outbound filter error ({candidate}): {e}", flush=True)
                    ok = False
                if ok:
                    applied_code = candidate
                    break
                # Restore the results page before the next attempt so we
                # re-enter the filter UI from a known state.
                try:
                    page.goto(original_results_url, wait_until="domcontentloaded", timeout=60000)
                    page.wait_for_selector(
                        ".accommodation-cluster, .results-cluster-container, [class*=cluster]",
                        timeout=30000,
                    )
                except Exception:
                    pass
            if applied_code:
                page._hd_forced_airport_ok = True  # type: ignore[attr-defined]
                page._hd_forced_airport = applied_code  # type: ignore[attr-defined]
                if applied_code != prefer_origin.upper():
                    print(
                        f"[HotelDO] No {prefer_origin.upper()} inventory — fell back to {applied_code}",
                        flush=True,
                    )
            else:
                try:
                    page.goto(original_results_url, wait_until="domcontentloaded", timeout=60000)
                    page.wait_for_selector(
                        ".accommodation-cluster, .results-cluster-container, [class*=cluster]",
                        timeout=30000,
                    )
                    print(
                        f"[HotelDO] Neither {'/'.join(fallback_chain)} worked — restored unfiltered results (UI will flag mismatch)",
                        flush=True,
                    )
                except Exception as re:
                    print(f"[HotelDO] Could not restore unfiltered results: {re}", flush=True)

        return mode, []

    else:
        # Hotel-only
        city = _resolve_city(page, destino)
        if not city:
            print(f"[HotelDO] Could not resolve city for '{destino}'", flush=True)
            return mode, []

        url = (
            f"{HOTELDO_URL}/accommodations/results/{city['code']}"
            f"/{fecha_ida}/{fecha_vuelta}/{occ_str}"
            f"?from=SB2&facet=city&reSearch=true"
        )
        print(f"[HotelDO] Hotel search: {url}", flush=True)
        page.goto(url, wait_until="domcontentloaded", timeout=60000)

        time.sleep(5)
        try:
            page.wait_for_selector('.accommodation-cluster, .results-cluster-container', timeout=30000)
            print("[HotelDO] Results loaded", flush=True)
        except Exception:
            time.sleep(10)
            print("[HotelDO] Results wait extended", flush=True)

        return mode, []


def _dismiss_banner(page):
    """Dismiss the LGPD cookie banner that blocks filter clicks."""
    page.evaluate("""() => {
        const banner = document.querySelector('#lgpd-banner, [class*=lgpd], [class*=cookie-banner]');
        if (banner) banner.style.display = 'none';
        document.querySelectorAll('[class*=modal] .close, [aria-label=Close]').forEach(el => {
            if (el.offsetParent !== null) el.click();
        });
    }""")


def _apply_filters(page, quote_request):
    """Apply star and meal plan filters using proper checkbox IDs."""
    tipo = (quote_request.get("tipo") or "").lower()
    categoria = (quote_request.get("categoria_hotel") or "").lower()

    _dismiss_banner(page)

    # Wait for filter checkboxes to appear
    try:
        page.wait_for_selector('#label_checkbox_stars_0, [id*=label_checkbox_stars]', timeout=10000)
    except Exception:
        print("[HotelDO] Filter checkboxes not found — skipping", flush=True)
        return

    time.sleep(1)
    _dismiss_banner(page)

    # Star filter: #label_checkbox_stars_0 = 5*, _1 = 4*, _2 = 3*, _3 = 2*
    target_stars = 0
    if "5" in categoria or "lujo" in categoria:
        target_stars = 5
    elif "4" in categoria:
        target_stars = 4
    elif "3" in categoria:
        target_stars = 3

    star_id_map = {5: 0, 4: 1, 3: 2, 2: 3}
    if target_stars > 0:
        for s in range(target_stars, 6):
            idx = star_id_map.get(s)
            if idx is not None:
                clicked = page.evaluate(f"""() => {{
                    const label = document.querySelector('#label_checkbox_stars_{idx}');
                    if (label) {{ label.click(); return true; }}
                    return false;
                }}""")
                if clicked:
                    time.sleep(0.5)
        print(f"[HotelDO] Applied star filter: {target_stars}+", flush=True)
        time.sleep(3)

    # Meal plan filter: _0 = All inclusive, _1 = Desayuno, _2 = Pension completa, _3 = Solo hospedaje
    meal_id_map = {
        "todo incluido": 0, "all inclusive": 0,
        "desayuno": 1, "breakfast": 1,
        "pension completa": 2, "full board": 2,
        "sin alimentos": 3, "solo hospedaje": 3, "solo habitacion": 3,
        "media pension": None,
    }
    target_meal_idx = None
    for keyword, idx in meal_id_map.items():
        if keyword in tipo:
            target_meal_idx = idx
            break

    if target_meal_idx is not None:
        clicked = page.evaluate(f"""() => {{
            const label = document.querySelector('#label_checkbox_meal_plans_{target_meal_idx}');
            if (label) {{ label.click(); return true; }}
            return false;
        }}""")
        if clicked:
            print(f"[HotelDO] Applied meal filter (index {target_meal_idx})", flush=True)
            time.sleep(3)


def _commit_via_popup(page, origin_iata):
    """Real-browser-popup commit path. Drives HotelDO's flight picker the
    way a human does and commits the round-trip iata↔CUN↔iata cluster.

    Why this exists: the legacy URL-build path (below) lands on a picker
    where Angular Zone.js does not register our cluster-promotion clicks.
    Investigation (2026-05-11) traced this to two stacked problems:
      1. We were navigating to a hand-built /trip/flight/ URL missing the
         params the real flow includes — real_traffic=true, pageviewId,
         searchId, currency=MXN, flow=FH, stepNum=1 — so the backend
         rendered the picker in a degraded view-only mode where clicks
         did not commit.
      2. Even with all those params spliced in, Chrome severed the
         popup's window.opener because our trigger click was JS-dispatched
         (no user-gesture flag). HotelDO's picker checks window.opener
         and silently ignores selection events when it is null.
    Both have to be fixed together. This function:
      a. Hijacks window.open on the parent so we can CAPTURE the exact
         URL HotelDO's Cambiar-vuelo handler would call window.open with
         (real_traffic, pageviewId, searchId, all included).
      b. Restores window.open + injects a real <button> on the parent
         with onclick=window.open(captured_url).
      c. Triggers that button via Playwright's native click — that is a
         real user gesture, so the resulting popup has window.opener set.
      d. In the popup, finds the iata↔CUN↔iata cluster, then finds THAT
         cluster's own Siguiente button by DOM containment (each cluster
         card has its own ghost-style Siguiente — clicking it IS the
         commit, no separate route-choice tick required).
      e. Waits for the popup to navigate to /trips/xs/ — that is the
         commit confirmation; without that nav the parent's reload would
         show stale state.
      f. Closes popup, reloads parent so accommodation cards reflect the
         new flight binding.

    Returns True on confirmed commit; False on any failure so the caller
    can fall back to the legacy URL-build flow.
    """
    iata = origin_iata.upper()
    ctx = page.context

    # Snapshot the parent's results URL up front. The JS Cambiar-vuelo
    # click will also navigate the parent same-tab (HotelDO's handler
    # does both window.open and a tab nav). If we let the parent stay
    # on /trip/flight/ when we open the popup, two windows fight for
    # picker render and the popup's clusters never finish (verified
    # empirically: clusters stuck in skeleton state). So we restore the
    # parent to its original results URL BEFORE clicking the injected
    # button.
    original_results_url = page.url

    # Hijack window.open so the Cambiar-vuelo JS click captures the URL
    # without actually opening a popup (we want to control the trigger
    # ourselves).
    try:
        page.evaluate(r"""() => {
            if (!window.__hd_hijacked) {
                window.__hd_hijacked = true;
                window.__hd_captured_url = null;
                window.__hd_orig_open = window.open;
                window.open = function(url) {
                    window.__hd_captured_url = url;
                    return null;
                };
            }
        }""")
    except Exception as e:
        print(f"[HotelDO] popup-path: hijack failed: {e}", flush=True)
        return False

    # Wait for Cambiar vuelo to render, then JS-click it. The hijacked
    # window.open captures the URL; we discard whatever same-tab nav also
    # happens because we will reload the parent at the end anyway.
    try:
        present = False
        for _ in range(12):
            if page.evaluate(r"""() => {
                const norm = s => (s || '').trim().replace(/\s+/g, ' ').toLowerCase();
                return Array.from(document.querySelectorAll('*'))
                    .some(el => el.children.length === 0 && norm(el.textContent) === 'cambiar vuelo');
            }"""):
                present = True
                break
            time.sleep(1)
        if not present:
            print("[HotelDO] popup-path: Cambiar vuelo never rendered", flush=True)
            return False
        page.evaluate(r"""() => {
            const norm = s => (s || '').trim().replace(/\s+/g, ' ').toLowerCase();
            const t = Array.from(document.querySelectorAll('*'))
                .find(el => el.children.length === 0 && norm(el.textContent) === 'cambiar vuelo');
            if (t) t.click();
        }""")
        time.sleep(3)
    except Exception as e:
        print(f"[HotelDO] popup-path: Cambiar vuelo click failed: {e}", flush=True)
        return False

    intercepted = None
    try:
        intercepted = page.evaluate("() => window.__hd_captured_url || null")
    except Exception:
        pass
    if not intercepted:
        print("[HotelDO] popup-path: no URL captured", flush=True)
        return False
    if intercepted.startswith("/"):
        intercepted = f"{HOTELDO_URL}{intercepted}"
    print(f"[HotelDO] popup-path: captured picker URL ({len(intercepted)} chars)",
          flush=True)

    # Restore window.open + inject a near-invisible button (off-screen
    # opacity would fail Playwright's actionability checks, so opacity
    # 0.001 in the visible area). Stay on whatever URL the parent ended
    # up at after the Cambiar-vuelo synthetic click — restoring to
    # results introduces its own flakiness (popup refuses to open).
    try:
        page.evaluate(r"""(url) => {
            if (window.__hd_orig_open) window.open = window.__hd_orig_open;
            let b = document.getElementById('__hd_popup_btn');
            if (b) b.remove();
            b = document.createElement('button');
            b.id = '__hd_popup_btn';
            b.style.cssText = (
                'position:fixed;top:10px;right:10px;width:160px;height:40px;' +
                'z-index:2147483647;opacity:0.001;pointer-events:auto;'
            );
            b.addEventListener('click', () => window.open(url, '_blank'));
            document.body.appendChild(b);
        }""", intercepted)
    except Exception as e:
        print(f"[HotelDO] popup-path: button inject failed: {e}", flush=True)
        return False

    popup = None
    try:
        with ctx.expect_page(timeout=20000) as popup_info:
            page.locator("#__hd_popup_btn").click(timeout=10000, force=True)
        popup = popup_info.value
    except Exception as e:
        print(f"[HotelDO] popup-path: no popup ({type(e).__name__})", flush=True)
        return False
    print(f"[HotelDO] popup-path: popup opened with valid opener", flush=True)

    # Wait for real clusters (with route-choice children) to render.
    try:
        popup.wait_for_load_state("domcontentloaded", timeout=30000)
    except Exception:
        pass
    # 120s ceiling. The MEX picker variant occasionally takes 90s+ to
    # finish rendering in headless (a lot of inventory + 11 clusters).
    # NLU variant resolves in ~5s. Use the generous bound so we do not
    # bail on a slow render that would otherwise succeed.
    cluster_count = 0
    for _ in range(120):
        try:
            cluster_count = popup.evaluate(r"""() => {
                const all = Array.from(document.querySelectorAll('.cluster-content.cluster'));
                return all.filter(c => c.querySelectorAll('route-choice').length > 0).length;
            }""")
            if cluster_count > 0:
                break
        except Exception:
            pass
        time.sleep(1)
    if cluster_count == 0:
        # Diagnostic dump so we can tell apart "popup landed on login",
        # "skeleton stuck forever", "DataDome challenge", etc. This
        # failure mode keeps reappearing — log enough to identify it
        # next time without re-running the experiment harness.
        try:
            diag = popup.evaluate(r"""() => ({
                url: location.href.slice(0, 250),
                title: document.title,
                body_first_300: (document.body.innerText || '').slice(0, 300),
                skeleton_count: document.querySelectorAll('[class*=skeleton]').length,
                cluster_wrapper_count: document.querySelectorAll('.cluster-content.cluster').length,
                any_cluster_class: document.querySelectorAll('[class*=cluster]').length,
                has_opener: !!window.opener,
            })""")
            print(f"[HotelDO] popup-path: clusters never rendered. Popup state: "
                  f"url={diag.get('url')!r} title={diag.get('title')!r} "
                  f"opener={diag.get('has_opener')} skel={diag.get('skeleton_count')} "
                  f"cluster_wrappers={diag.get('cluster_wrapper_count')} "
                  f"any_cluster_class={diag.get('any_cluster_class')}", flush=True)
            print(f"[HotelDO] popup-path: body excerpt: {diag.get('body_first_300')!r}",
                  flush=True)
        except Exception as e:
            print(f"[HotelDO] popup-path: clusters never rendered (diag failed: {e})",
                  flush=True)
        try: popup.close()
        except Exception: pass
        return False

    # The picker lazy-loads additional clusters as the user scrolls
    # toward the bottom. Without this, our extraction only sees the
    # first ~11 clusters and misses ~10 more containing flight times
    # we don't surface anywhere else (verified live 2026-05-15: scroll
    # took the cluster count from 11 → 21, adding 12 new ida times the
    # agent had been losing). Scroll repeatedly until the count is
    # stable across two checks, then bail. Cap at 12 iterations so a
    # truly endless infinite-scroll page can't hang us forever.
    try:
        scroll_diag = popup.evaluate(r"""async () => {
            const sleep = (ms) => new Promise(r => setTimeout(r, ms));
            const count = () => document.querySelectorAll('.cluster-content.cluster').length;
            const before = count();
            let prev = before;
            let stable = 0;
            for (let i = 0; i < 12; i++) {
                window.scrollTo(0, document.body.scrollHeight);
                await sleep(1500);
                const now = count();
                if (now === prev) {
                    stable += 1;
                    if (stable >= 2) break;
                } else {
                    stable = 0;
                    prev = now;
                }
            }
            // Scroll back to top so subsequent click logic finds
            // elements in the viewport coordinate space it expects.
            window.scrollTo(0, 0);
            await sleep(300);
            return { before, after: count() };
        }""")
        if isinstance(scroll_diag, dict):
            print(f"[HotelDO] popup-path: scroll loaded {scroll_diag.get('before')}→"
                  f"{scroll_diag.get('after')} clusters", flush=True)
            cluster_count = scroll_diag.get("after") or cluster_count
    except Exception as e:
        print(f"[HotelDO] popup-path: scroll-to-load failed (continuing): {e}",
              flush=True)

    # Diagnostic: count every itinerary DOM element + how many are
    # visible vs hidden. Lets us tell apart "extraction logic missed
    # items" from "agency genuinely has limited inventory".
    try:
        itin_diag = popup.evaluate(r"""() => {
            const all = Array.from(document.querySelectorAll('itinerary'));
            const visible = all.filter(el => {
                const r = el.getBoundingClientRect();
                const style = window.getComputedStyle(el);
                return r.width > 0 && r.height > 0
                    && style.display !== 'none'
                    && style.visibility !== 'hidden';
            });
            // Also count by hidden-state ancestors
            const inHiddenAncestor = all.filter(el => {
                let n = el;
                while (n) {
                    if (n.classList && (n.classList.contains('-hidden') || n.classList.contains('hidden') || n.classList.contains('-collapsed'))) return true;
                    n = n.parentElement;
                }
                return false;
            });
            return {
                total_itinerary_elements: all.length,
                visible: visible.length,
                in_hidden_ancestor: inHiddenAncestor.length,
                popup_url: location.href.slice(0, 250),
            };
        }""")
        print(f"[HotelDO] popup-path: itinerary DOM diag = {itin_diag}",
              flush=True)
    except Exception as e:
        print(f"[HotelDO] popup-path: itinerary diag failed: {e}", flush=True)

    # Expand every "Ver más vuelos" button so hidden time options become
    # part of the DOM before we extract. By default HotelDO collapses
    # all but the first few itineraries per cluster. The button class
    # varies — try several known variants, plus a text-match fallback.
    try:
        expanded = popup.evaluate(r"""() => {
            // Try class-based selectors first (any of these have been
            // observed at different times).
            let btns = Array.from(document.querySelectorAll(
                'button.button-show-itineraries, .button-show-itineraries, ' +
                'button[class*=show-itineraries], button[class*=show-flights]'
            ));
            // Text-match fallback: any button whose text starts with
            // "Ver más vuelos".
            if (btns.length === 0) {
                btns = Array.from(document.querySelectorAll('button, a'))
                    .filter(b => /ver m[aá]s vuelos/i.test((b.innerText || '').trim()));
            }
            // Diagnostic: also count buttons whose text matches a few
            // patterns so we can see if the button name shifted.
            const counts = {
                'button.button-show-itineraries': document.querySelectorAll('button.button-show-itineraries').length,
                'class*=show-itineraries': document.querySelectorAll('[class*=show-itineraries]').length,
                'text Ver más vuelos': Array.from(document.querySelectorAll('button, a')).filter(b => /ver m[aá]s vuelos/i.test((b.innerText || '').trim())).length,
                'text Ver más': Array.from(document.querySelectorAll('button, a')).filter(b => /ver m[aá]s/i.test((b.innerText || '').trim())).length,
                'text más opciones': Array.from(document.querySelectorAll('button, a')).filter(b => /m[aá]s opciones/i.test((b.innerText || '').trim())).length,
                'all buttons': document.querySelectorAll('button').length,
            };
            let n = 0;
            for (const b of btns) {
                try { b.scrollIntoView({block: 'center'}); b.click(); n++; } catch (e) {}
            }
            return {clicked: n, counts};
        }""")
        print(f"[HotelDO] popup-path: 'Ver más' button scan = {expanded}",
              flush=True)
        if expanded.get("clicked", 0) > 0:
            time.sleep(2)
    except Exception as e:
        print(f"[HotelDO] popup-path: 'Ver más vuelos' expand failed: {e}",
              flush=True)

    # Extract every flight option from every cluster BEFORE clicking
    # Siguiente. The popup at /trip/flight/ is the only place that
    # exposes the full alternative-flights list; the post-commit
    # /trips/xs/ page only shows the one we picked. We stash the list
    # so the result builder can attach it to every hotel row (each
    # hotel in a HotelDO package binds to the same flight, so the
    # alternatives list is identical for every hotel in this search).
    # Validated offline against audit/cluster_dom_1778524915.html: 41
    # legs extracted across 11 clusters with correct times, airlines,
    # IATAs, and durations.
    all_flight_options = []
    try:
        all_flight_options = popup.evaluate(r"""() => {
            const readLegAirports = (choice) => {
                const codes = Array.from(choice.querySelectorAll('airport-item span.eva-3-body-2'))
                    .map(el => (el.textContent || '').trim());
                return codes.filter(c => /^[A-Z]{3}$/.test(c));
            };
            const grabHHMM = (el) => {
                if (!el) return '';
                const m = (el.innerText || '').match(/(\d{2}:\d{2})/);
                return m ? m[1] : '';
            };
            // Price markup is in <fare>/<main-fare>/<item-fare> blocks
            // siblings to cluster-content but inside the same
            // .cluster-container wrapper. Each cluster shows multiple
            // amounts (per-person / total / "Vuelo + Alojamiento" /
            // discount). The agent's mental model is "total package
            // price" — what they quote the client — which lives in
            // the .item-fare block whose .item-detail label reads
            // "Final N personas". Anchor on THAT label to avoid
            // grabbing whichever amount happens to be first in DOM
            // order (it varies between selected vs non-selected
            // cluster cards).
            const grabClusterPrice = (cluster) => {
                const wrapper = cluster.closest('.cluster-container') || cluster.parentElement;
                if (!wrapper) return null;
                const itemFares = Array.from(wrapper.querySelectorAll('.item-fare, .item-fare-trips'));
                for (const fare of itemFares) {
                    const detail = fare.querySelector('.item-detail');
                    if (!detail || !/Final\s+\d+\s+personas?/i.test(detail.textContent || '')) continue;
                    const amt = fare.querySelector('.amount.price-amount');
                    if (!amt) continue;
                    const raw = (amt.textContent || '').trim().replace(/[^\d.,]/g, '').replace(/,/g, '');
                    const n = parseFloat(raw);
                    if (isFinite(n)) return n;
                }
                return null;
            };
            const grabClusterCurrency = (cluster) => {
                const wrapper = cluster.closest('.cluster-container') || cluster.parentElement;
                if (!wrapper) return 'MXN';
                const cur = wrapper.querySelector('.currency.price-mask, .price-currency .currency');
                if (!cur) return 'MXN';
                const t = (cur.textContent || '').trim();
                return t.replace(/[^A-Z]/g, '').slice(0, 3) || 'MXN';
            };
            const out = [];
            const allClusters = Array.from(document.querySelectorAll(
                '.cluster-content.cluster, .eva-3-cluster-basic [class*=cluster-content]'
            ));
            allClusters.forEach((cluster, cluster_idx) => {
                const isSelectedCluster = !!cluster.closest('.flightHotelSelectedCluster');
                const cluster_price = grabClusterPrice(cluster);
                const cluster_currency = grabClusterCurrency(cluster);
                const choices = cluster.querySelectorAll('route-choice');
                choices.forEach((choice, choice_idx) => {
                    const direction = choice_idx === 0 ? 'ida' : 'vuelta';
                    const airports = readLegAirports(choice);
                    const dep_airport = airports[0] || '';
                    const arr_airport = airports[airports.length - 1] || '';
                    const itins = choice.querySelectorAll('itinerary');
                    itins.forEach((itin) => {
                        const leaveEl = itin.querySelector('itinerary-element.leave');
                        const arriveEl = itin.querySelector('itinerary-element.arrive');
                        const timeEl = itin.querySelector('itinerary-element.time');
                        const durSrc = timeEl ? (timeEl.innerText || '') : (itin.innerText || '');
                        const durMatch = durSrc.match(/(\d+\s*h(?:\s*\d+\s*m)?)/i);
                        const airlineEl = itin.querySelector('itinerary-element.airlines');
                        let airline = '';
                        if (airlineEl) {
                            airline = (airlineEl.innerText || '').trim().split('\n')[0].trim();
                        }
                        const radio = itin.querySelector('input[type="radio"]');
                        out.push({
                            cluster_idx,
                            direction,
                            departure_airport: dep_airport,
                            arrival_airport: arr_airport,
                            departure_time: grabHHMM(leaveEl),
                            arrival_time: grabHHMM(arriveEl),
                            duration: durMatch ? durMatch[1].replace(/\s+/g, ' ') : '',
                            airline: airline,
                            selected: isSelectedCluster && (radio ? radio.checked : false),
                            cluster_price,
                            cluster_currency,
                        });
                    });
                });
            });
            return out;
        }""")
        n_with_price = sum(
            1 for leg in all_flight_options if leg.get("cluster_price") is not None
        )
        print(f"[HotelDO] popup-path: extracted {len(all_flight_options)} flight "
              f"options across {cluster_count} clusters "
              f"({n_with_price} with cluster_price)", flush=True)
    except Exception as e:
        print(f"[HotelDO] popup-path: all_flight_options extract failed: {e}",
              flush=True)
        # soft failure — still attempt the commit; just no alternatives surfaced

    # Find the round-trip iata↔CUN↔iata cluster; fall back to outbound-
    # only match if no round-trip exists. Then locate its Siguiente by
    # DOM containment — the cluster's own ghost-style Siguiente is the
    # one that commits THAT cluster (each cluster card has its own).
    analysis = popup.evaluate(r"""(iata) => {
        const readLegAirports = (choice) => {
            const codes = Array.from(choice.querySelectorAll('airport-item span.eva-3-body-2'))
                .map(el => (el.textContent || '').trim());
            return codes.filter(c => /^[A-Z]{3}$/.test(c));
        };
        const all = Array.from(document.querySelectorAll(
            '.cluster-content.cluster, .eva-3-cluster-basic [class*=cluster-content]'
        ));
        const ns = all.filter(c => !c.closest('.flightHotelSelectedCluster'));
        let target = ns.find(c => {
            const ch = c.querySelectorAll('route-choice');
            if (ch.length < 2) return false;
            const out = readLegAirports(ch[0]);
            const ret = readLegAirports(ch[ch.length - 1]);
            return out[0] === iata && ret[ret.length - 1] === iata;
        });
        let mode = 'round_trip';
        if (!target) {
            target = ns.find(c => {
                const ch = c.querySelectorAll('route-choice');
                if (!ch.length) return false;
                const out = readLegAirports(ch[0]);
                return out[0] === iata;
            });
            mode = 'outbound_only';
        }
        if (!target) return {found: false};
        target.setAttribute('data-hd-target', '1');
        const allGhosts = Array.from(document.querySelectorAll('a.eva-3-btn-ghost'))
            .filter(a => /siguiente/i.test((a.innerText || '').trim()));
        let ghost = null;
        let n = target;
        for (let i = 0; i < 20 && n; i++) {
            const hits = allGhosts.filter(g => n.contains(g));
            if (hits.length === 1) { ghost = hits[0]; break; }
            n = n.parentElement;
        }
        if (ghost) ghost.setAttribute('data-hd-commit', '1');
        // target_cluster_idx is the position of `target` in the FULL
        // cluster list (not the non-selected subset). It matches the
        // cluster_idx stamped on each leg in all_flight_options, so the
        // caller can scope the `selected` re-stamp to just this cluster.
        const target_cluster_idx = all.indexOf(target);
        return {
            found: true,
            mode,
            ghost_found: !!ghost,
            target_legs: Array.from(target.querySelectorAll('route-choice')).map(rc => readLegAirports(rc)),
            target_cluster_idx,
        };
    }""", iata)

    if not analysis.get("found"):
        print(f"[HotelDO] popup-path: no {iata}-eligible cluster in popup",
              flush=True)
        try: popup.close()
        except Exception: pass
        return False
    if not analysis.get("ghost_found"):
        print(f"[HotelDO] popup-path: target cluster found but no Siguiente "
              f"matched by containment", flush=True)
        try: popup.close()
        except Exception: pass
        return False
    print(f"[HotelDO] popup-path: target legs={analysis['target_legs']} "
          f"mode={analysis['mode']}", flush=True)

    # Re-stamp `selected` on all_flight_options so only legs in the
    # target cluster (the one we're about to commit) are marked. Match
    # by cluster_idx, not by IATA — matching by IATA marks every leg
    # with departure=MEX as selected, which over-counts across all
    # MEX-out clusters.
    target_cluster_idx = analysis.get("target_cluster_idx")
    # Baseline price = the committed cluster's price. cluster_price_delta
    # on each leg is the per-person price change vs baseline if the agent
    # were to pick that flight instead. Lets the frontend preview "this
    # alternative would cost +$500/p.p." without re-running the picker.
    baseline_price = None
    if target_cluster_idx is not None and all_flight_options:
        for leg in all_flight_options:
            if (leg.get("cluster_idx") == target_cluster_idx
                    and leg.get("cluster_price") is not None):
                baseline_price = leg["cluster_price"]
                break
    if all_flight_options:
        for leg in all_flight_options:
            leg["selected"] = (
                target_cluster_idx is not None
                and leg.get("cluster_idx") == target_cluster_idx
            )
            cp = leg.get("cluster_price")
            leg["cluster_price_delta"] = (
                (cp - baseline_price)
                if (cp is not None and baseline_price is not None)
                else None
            )
    if baseline_price is not None:
        print(f"[HotelDO] popup-path: baseline cluster price={baseline_price} "
              f"(cluster #{target_cluster_idx})", flush=True)

    # Click the target cluster's Siguiente. Scroll into view first;
    # fall back to mouse-coord click if the normal click times out.
    try:
        sig = popup.locator("[data-hd-commit='1']")
        sig.scroll_into_view_if_needed(timeout=5000)
        time.sleep(1)
        sig.click(timeout=15000, force=True)
    except Exception:
        try:
            box = popup.locator("[data-hd-commit='1']").bounding_box()
            if not box:
                print("[HotelDO] popup-path: no bounding box on Siguiente",
                      flush=True)
                try: popup.close()
                except Exception: pass
                return False
            popup.mouse.click(box["x"] + box["width"]/2,
                              box["y"] + box["height"]/2)
        except Exception as e:
            print(f"[HotelDO] popup-path: Siguiente click failed: {e}",
                  flush=True)
            try: popup.close()
            except Exception: pass
            return False

    # The /trips/xs/ nav is the commit ack. Without it we cannot trust
    # that the parent's reload will reflect the new binding.
    try:
        popup.wait_for_url("**/trips/xs/**", timeout=20000)
        print(f"[HotelDO] popup-path: commit confirmed via /trips/xs/ nav",
              flush=True)
    except Exception:
        print(f"[HotelDO] popup-path: popup did NOT navigate to /trips/xs/ "
              f"(stayed at {popup.url[:140]}) — aborting", flush=True)
        try: popup.close()
        except Exception: pass
        return False

    # Critical: extract featured_combo from the POPUP (at /trips/xs/PC_Y)
    # BEFORE closing it. The popup committed at PC_Y, but the parent
    # is still at /trip/accommodations/results/PC_X — a different PC
    # token. Reloading parent's PC_X gives the OLD flight binding back.
    # The /trips/xs/ page in the popup is the only place where the new
    # MEX-MEX flight legs live. We stash them as
    # `_hd_featured_combo_override` so the downstream extraction at line
    # ~2310 uses these instead of re-extracting from the (stale) parent.
    try:
        fc = _extract_featured_combo(popup)
        page._hd_featured_combo_override = fc  # type: ignore[attr-defined]
        legs = fc.get("flight_legs") or []
        legs_summary = [(l.get("direction"), l.get("departure_airport"),
                         l.get("arrival_airport")) for l in legs]
        print(f"[HotelDO] popup-path: captured featured_combo from /trips/xs/ — "
              f"legs={legs_summary}", flush=True)
    except Exception as e:
        print(f"[HotelDO] popup-path: featured_combo extract from popup failed: {e}",
              flush=True)
        # Soft failure: still return True; downstream will fall back to
        # extracting from the parent (which will show NLU, but at least
        # we did not break the search outright).

    try: popup.close()
    except Exception: pass

    # Reload parent so the hotel LIST re-renders. The flight legs we
    # need are already stashed in _hd_featured_combo_override above.
    # Without this reload, the parent's hotel cards may still reflect
    # whatever state they had before the popup opened, and the result-
    # shaping code expects a settled DOM.
    try:
        page.reload(wait_until="domcontentloaded", timeout=60000)
        page.wait_for_selector(
            ".accommodation-cluster, .results-cluster-container, [class*=cluster]",
            timeout=45000,
        )
        time.sleep(5)
    except Exception as e:
        print(f"[HotelDO] popup-path: parent reload failed: {e}", flush=True)
        return False

    print(f"[HotelDO] popup-path: parent reloaded; {analysis['mode']} commit "
          f"complete (origin={iata})", flush=True)
    page._hd_popup_commit_mode = analysis["mode"]  # type: ignore[attr-defined]
    page._hd_all_flight_options = all_flight_options  # type: ignore[attr-defined]
    return True


def _apply_outbound_airport_filter(page, origin_iata):
    """On the packages results page, navigate to the flight picker
    (/trip/flight/{PC_TOKEN}?searchParams=...), apply the outboundAirports
    filter for the given IATA, commit the top remaining flight to land
    back on /trip/accommodations/results/PC... with MEX-locked combos.

    HotelDO has no inbound airport filter — it auto-pairs the return
    leg. If that lands on a different airport (e.g. SJD→NLU when user
    forced MEX), the caller should annotate the card.

    Returns True if the filter was applied and we're back on a results
    page; False if HotelDO doesn't offer the requested IATA or the
    filter couldn't be applied, in which case the caller falls back to
    the default unfiltered combo.
    """
    import re as _re

    # Primary path: real-popup commit. See _commit_via_popup docstring
    # for the full rationale — short version: this is the only path that
    # actually commits round-trip iata↔CUN↔iata when HotelDO has it. The
    # legacy URL-build path below remains as a fallback because the
    # popup path can fail for many small reasons (Cambiar vuelo doesn't
    # render, popup doesn't open, /trips/xs/ never arrives, etc.) and in
    # those cases we are no worse off than before the fix.
    # Empirically the picker render is flaky in headless: skeletons can
    # stick forever on first try but resolve on retry, so we attempt up
    # to 2 popup commits before falling through. Each retry re-navigates
    # the parent to the original search URL so we start from a clean state.
    original_search_url = page.url
    popup_attempts = 2
    for attempt in range(1, popup_attempts + 1):
        try:
            if _commit_via_popup(page, origin_iata):
                if attempt > 1:
                    print(f"[HotelDO] popup-path: committed on attempt {attempt}/{popup_attempts}",
                          flush=True)
                return True
        except Exception as e:
            print(f"[HotelDO] popup-path attempt {attempt} raised: {e}", flush=True)
        if attempt < popup_attempts:
            try:
                print(f"[HotelDO] popup-path attempt {attempt}/{popup_attempts} failed, "
                      f"retrying after navigating back to results", flush=True)
                page.goto(original_search_url, wait_until="domcontentloaded",
                          timeout=60000)
                page.wait_for_selector(
                    ".accommodation-cluster, .results-cluster-container, [class*=cluster]",
                    timeout=30000,
                )
                time.sleep(3)
            except Exception as re:
                print(f"[HotelDO] popup-path: pre-retry restore failed: {re}",
                      flush=True)
                break
    print(f"[HotelDO] popup-path did not commit after {popup_attempts} attempts — "
          f"using legacy URL-build flow", flush=True)

    # Prior implementation built the flight-picker URL by hand from the
    # current PC token. That landed us on the TLC-partner picker which
    # has only NLU-return inventory for AICM↔Cancún, regardless of which
    # cluster we ticked. The user-correct path is the "Cambiar vuelo"
    # link on the package-summary page — clicking it lets HotelDO
    # regenerate a fresh PC token AND append `tripItem=F1` plus
    # `abcv=YWJjdi1mb3JjZWRHRFM9dHJ1ZQ` (base64 of `forcedGDS=true`)
    # which routes to the GDS Aeroméxico picker that DOES have bookable
    # MEX↔CUN↔MEX flights. Fall back to the URL-build path only if the
    # link isn't found.
    # The 'Cambiar vuelo' link approach was abandoned after testing showed
    # it doesn't render on the default /trip/accommodations/results/ page
    # (verified against debug_hoteldo_pre_cambiar_*.html — 0 occurrences,
    # text only appears inside i18n JSON blobs, not in DOM elements).
    #
    # Instead we append the GDS-forcing query params to the picker URL
    # ourselves. The user's working URL had:
    #   &tripItem=F1
    #   &abcv=YWJjdi1mb3JjZWRHRFM9dHJ1ZQ   (base64 of 'abcv-forcedGDS=true')
    # These route to the Aeroméxico-direct picker that HAS bookable
    # MEX↔CUN↔MEX flights, instead of the default TLC-partner picker
    # (NLU-only inventory).
    # CAMBIAR-VUELO PATH: First-iteration verified live: the click is found
    # (span.action with text 'Cambiar vuelo'), and HotelDO navigates the
    # SAME tab to /trip/flight/PC<NEW>?searchParams=... — not a new tab as
    # initially assumed. (Real browsers open a new tab; Steel headless
    # treats target=_blank as same-tab nav.) Either way we end up on the
    # picker with a fresh server-generated PC token, which is what we need.
    # Drop the ctx.expect_page() approach; just wait for same-tab nav.
    original_page = page
    new_tab = None  # kept for downstream new_tab path even though unused now
    try:
        # Give Angular up to 12s to render the Cambiar vuelo span.
        for _wait in range(12):
            cand_count = page.evaluate(r"""() => {
                const norm = s => (s || '').trim().replace(/\s+/g, ' ').toLowerCase();
                return Array.from(document.querySelectorAll('*'))
                    .filter(el => el.children.length === 0 && norm(el.textContent) === 'cambiar vuelo')
                    .length;
            }""")
            if cand_count > 0:
                break
            time.sleep(1)
        if cand_count == 0:
            raise RuntimeError("'Cambiar vuelo' element never appeared in DOM "
                               "(waited 12s)")
        clicked = page.evaluate(r"""() => {
            const norm = s => (s || '').trim().replace(/\s+/g, ' ').toLowerCase();
            const all = Array.from(document.querySelectorAll('*'));
            let target = all.find(el =>
                el.children.length === 0 && norm(el.textContent) === 'cambiar vuelo');
            if (!target) {
                target = all.find(el =>
                    el.tagName === 'SPAN' &&
                    /^action(\s|$)/.test(el.className || '') &&
                    norm(el.textContent) === 'cambiar vuelo');
            }
            if (!target) {
                target = all.find(el =>
                    ['A', 'BUTTON'].includes(el.tagName) &&
                    norm(el.textContent || el.innerText || '') === 'cambiar vuelo');
            }
            if (!target) return { ok: false };
            target.scrollIntoView({block: 'center'});
            target.click();
            return { ok: true, tag: target.tagName, cls: (target.className || '').slice(0, 80) };
        }""")
        if not (clicked or {}).get("ok"):
            raise RuntimeError("'Cambiar vuelo' click target not found")
        print(f"[HotelDO] Clicked Cambiar vuelo target "
              f"(tag={clicked.get('tag')!r}, cls={clicked.get('cls')!r}) "
              f"— waiting for same-tab nav to /trip/flight/", flush=True)
        try:
            page.wait_for_url("**/trip/flight/**", timeout=30000)
        except Exception:
            raise RuntimeError(f"Click didn't navigate to /trip/flight/ in 30s "
                               f"(current url: {page.url[:140]})")
        page.wait_for_load_state("domcontentloaded", timeout=15000)
        print(f"[HotelDO] On picker via Cambiar-vuelo click: {page.url[:160]}",
              flush=True)
        # Save artifact of the picker page right after it loads
        try:
            from pathlib import Path as _P
            _ts = int(time.time())
            _P("static").mkdir(exist_ok=True)
            page.screenshot(path=f"static/debug_hoteldo_picker_post_click_{_ts}.png",
                            full_page=True)
            _P(f"static/debug_hoteldo_picker_post_click_{_ts}.html").write_text(
                page.content(), encoding="utf-8")
            print(f"[HotelDO] Post-click artifact: "
                  f"debug_hoteldo_picker_post_click_{_ts}.{{png,html}}", flush=True)
        except Exception:
            pass
        new_tab = page  # signal "we're now on the picker via the click path"
    except Exception as e:
        print(f"[HotelDO] Cambiar-vuelo click path failed ({e}); "
              f"falling back to URL-build path", flush=True)
        new_tab = None

    print(f"[HotelDO] Building flight-picker URL with forcedGDS=true "
          f"(force {origin_iata})", flush=True)
    m = _re.search(r"/trip/accommodations/results/([A-Za-z0-9]+)", page.url)
    sp = _re.search(r"searchParams=([^&]+)", page.url)
    # If we ALREADY landed on /trip/flight/ via the new tab, no need to
    # navigate again — skip the URL-build + page.goto.
    already_on_picker = "/trip/flight/" in page.url
    if not already_on_picker and not (m and sp):
        print(f"[HotelDO] Cannot extract PC token from URL: {page.url[:120]}",
              flush=True)
        return False
    if not already_on_picker:
        pc_token, search_params = m.group(1), sp.group(1)
    else:
        pc_token = search_params = None  # unused

    # The searchParams blob is URL-safe base64. Inside, the selection-state
    # tail looks like 'H0:H,F0:F,XS:XS' — F0 means TLC partner slot, F1
    # means GDS Aeroméxico slot. Just appending &tripItem=F1 to the URL
    # is NOT enough — HotelDO reads the encoded selection state from
    # searchParams. We have to decode, flip F0→F1 (and F0:H to F1:H if
    # that variant appears), re-encode, then append the abcv flag.
    import base64 as _b64
    import urllib.parse as _up
    if not already_on_picker:
        forced_search_params = search_params  # default: leave unchanged
        try:
            raw = _b64.urlsafe_b64decode(_up.unquote(search_params) + "==").decode("utf-8")
            if "F0:F" in raw or "F0:H" in raw:
                patched = raw.replace("F0:F", "F1:F").replace("F0:H", "F1:H")
                patched_b64 = _b64.urlsafe_b64encode(patched.encode("utf-8")).rstrip(b"=").decode("ascii")
                forced_search_params = _up.quote(patched_b64, safe="")
                print(f"[HotelDO] Patched searchParams: F0→F1 ({raw[-40:]!r} → {patched[-40:]!r})",
                      flush=True)
            else:
                print(f"[HotelDO] searchParams already has no F0 marker (tail: {raw[-40:]!r}) "
                      f"— leaving unchanged", flush=True)
        except Exception as _b64e:
            print(f"[HotelDO] Could not decode/patch searchParams ({_b64e}); "
                  f"using as-is", flush=True)

        # YWJjdi1mb3JjZWRHRFM9dHJ1ZQ == base64 of 'abcv-forcedGDS=true'
        flight_url = (
            f"{HOTELDO_URL}/trip/flight/{pc_token}"
            f"?searchParams={forced_search_params}"
            f"&tripItem=F1"
            f"&abcv=YWJjdi1mb3JjZWRHRFM9dHJ1ZQ"
        )
        try:
            page.goto(flight_url, wait_until="domcontentloaded", timeout=60000)
        except Exception as e:
            print(f"[HotelDO] Flight picker nav failed: {e}", flush=True)
            return False
        print(f"[HotelDO] Picker landed (nav_via=gds_forced_url); url={page.url[:160]}",
              flush=True)
    else:
        print(f"[HotelDO] Already on picker via new-tab path; url={page.url[:160]}",
              flush=True)
    # Snapshot the picker page so we can verify the GDS variant rendered
    # (shows different inventory than the TLC default).
    try:
        from pathlib import Path as _P
        import time as _t
        _ts = int(_t.time())
        _P("static").mkdir(exist_ok=True)
        page.screenshot(
            path=f"static/debug_hoteldo_picker_gds_{_ts}.png",
            full_page=True,
        )
        _P(f"static/debug_hoteldo_picker_gds_{_ts}.html").write_text(
            page.content(), encoding="utf-8"
        )
    except Exception:
        pass
    # Wait for either the airport filter (TLC picker) OR cluster content
    # (GDS picker via Cambiar-vuelo) — whichever appears first. The Cambiar-
    # vuelo path lands on a picker variant where the outboundAirports filter
    # may not render at all (the picker is already MEX-filtered server-side
    # via the searchParams F1:F flag); in that case we can skip the filter
    # step and go straight to cluster picking.
    has_filter = False
    try:
        page.wait_for_selector("li.outboundAirports, .cluster-content.cluster",
                               timeout=40000)
        has_filter = page.evaluate(r"""() =>
            !!document.querySelector('li.outboundAirports')
        """)
    except Exception:
        print("[HotelDO] Neither airport filter nor clusters rendered "
              "after 40s — picker page failed to load", flush=True)
        return False
    print(f"[HotelDO] Picker rendered; outboundAirports_filter_present={has_filter}",
          flush=True)
    time.sleep(2)

    if has_filter:
        # Expand the filter section (it's usually collapsed by default).
        page.evaluate(r"""() => {
            const title = document.querySelector('li.outboundAirports .dropdown-item-container');
            if (title) title.click();
        }""")
        time.sleep(1)

        # Uncheck "Todos los aeropuertos" (NA) and check the target IATA.
        ok = page.evaluate(
            "(iata) => {"
            "  const na = document.querySelector('input[name=\"inline-filters-outboundAirports\"][value=\"NA\"]');"
            "  const tgt = document.querySelector('input[name=\"inline-filters-outboundAirports\"][value=\"' + iata + '\"]');"
            "  if (!tgt) return false;"
            "  if (na && na.checked) { const lbl = na.closest('label'); (lbl || na).click(); }"
            "  if (!tgt.checked) { const lbl = tgt.closest('label'); (lbl || tgt).click(); }"
            "  return true;"
            "}",
            origin_iata,
        )
    else:
        # GDS picker: no airport filter, list is already pre-filtered.
        # Skip directly to cluster pick.
        print(f"[HotelDO] Skipping airport filter (GDS picker has no "
              f"outboundAirports control); proceeding to cluster pick "
              f"with {origin_iata} preference", flush=True)
        ok = True

    if not ok:
        print(f"[HotelDO] IATA {origin_iata} not offered for this route — falling back", flush=True)
        return False
    print(f"[HotelDO] Filter {origin_iata} applied; waiting for flight list to refresh", flush=True)
    time.sleep(5)

    # First: is the already-selected cluster ALREADY a round-trip
    # iata↔CUN↔iata? HotelDO has no inbound-airport filter; it auto-pairs
    # a return leg, and the default pairing often lands on a different
    # airport (NLU/TLC) even when the outbound is MEX. We must check BOTH
    # the outbound departure AND the return arrival before short-circuiting
    # the cluster search. The previous implementation only checked outbound,
    # which is why MEX-out / NLU-in pairings slipped through and showed up
    # as return_mismatch=true on every result.
    # HotelDO's flight picker is Angular-rendered. Each cluster holds N
    # <route-choice> components (first = Ida / outbound, last = Regreso /
    # vuelta), and the airport codes live in <airport-item><span
    # class="eva-3-body-2">XXX</span></airport-item> pairs (first span =
    # departure airport, last span = arrival airport for that leg). The
    # legacy ".route, [class*=flight-data]" selectors don't exist in this
    # DOM — verified against the captured picker artifact at
    # static/debug_hoteldo_picker_no*.html. That mismatch is why the
    # filter previously reported "no MEX-origin flights" even when MEX
    # round-trips were clearly present in the picker.
    sel_legs = page.evaluate(r"""() => {
        const readLegAirports = (choice) => {
            const codes = Array.from(
                choice.querySelectorAll('airport-item span.eva-3-body-2')
            ).map(el => (el.textContent || '').trim());
            return codes.filter(c => /^[A-Z]{3}$/.test(c));
        };
        const sel = document.querySelector('.flightHotelSelectedCluster');
        if (!sel) return null;
        const choices = sel.querySelectorAll('route-choice');
        if (!choices.length) return null;
        const out_codes = readLegAirports(choices[0]);
        const ret_codes = choices.length > 1
            ? readLegAirports(choices[choices.length - 1])
            : [];
        return {
            out_first: out_codes[0] || null,
            ret_last:  ret_codes.length ? ret_codes[ret_codes.length - 1] : null,
        };
    }""")
    sel_out = (sel_legs or {}).get("out_first")
    sel_in  = (sel_legs or {}).get("ret_last")
    default_is_round_trip = (sel_out == origin_iata) and (sel_in == origin_iata)

    if default_is_round_trip:
        print(f"[HotelDO] Default-selected flight is already round-trip "
              f"{origin_iata}↔CUN↔{origin_iata} — committing directly", flush=True)
    else:
        # Walk clusters and pick the best one. Two-tier preference:
        #   tier A — round-trip iata↔CUN↔iata (outbound first IATA AND return
        #            last IATA both equal `iata`). User-correct when available.
        #   tier B — outbound-only match (legacy behavior). Used only when no
        #            round-trip option exists in the filtered list. Caller
        #            still annotates return_mismatch=true downstream.
        # The portal renders both legs inside each cluster so we can read
        # them without an extra click. Pre-filter for ineligible clusters
        # (already-selected wrappers) before the tier check.
        result = page.evaluate(r"""(iata) => {
            // Angular-component-aware cluster walk. See sel_legs comment
            // above for DOM structure. We use cluster-content directly
            // because each .eva-3-cluster-basic wraps exactly one
            // cluster-content but we want the unselected ones whose
            // route-choice elements carry the leg data.
            const all = Array.from(document.querySelectorAll(
                '.cluster-content.cluster, .eva-3-cluster-basic [class*=cluster-content]'
            ));
            const clusters = all.filter(c => {
                // Skip the highlighted "Vuelo seleccionado" wrapper and
                // anything inside it.
                let n = c;
                while (n && n.tagName) {
                    if (n.classList && n.classList.contains('flightHotelSelectedCluster')) return false;
                    n = n.parentElement;
                }
                return true;
            });
            const readLegAirports = (choice) => {
                const codes = Array.from(
                    choice.querySelectorAll('airport-item span.eva-3-body-2')
                ).map(el => (el.textContent || '').trim());
                return codes.filter(c => /^[A-Z]{3}$/.test(c));
            };
            const matchesOut = (c) => {
                const choices = c.querySelectorAll('route-choice');
                if (!choices.length) return false;
                const codes = readLegAirports(choices[0]);
                return codes.length > 0 && codes[0] === iata;
            };
            const matchesReturn = (c) => {
                const choices = c.querySelectorAll('route-choice');
                if (choices.length < 2) return false;
                const codes = readLegAirports(choices[choices.length - 1]);
                return codes.length > 0 && codes[codes.length - 1] === iata;
            };
            // HotelDO's flight cluster has 6 radio inputs (3 outbound time
            // options × 3 return time options, name attribute groups them
            // by leg). Plain cluster.click() does NOT select any specific
            // pairing — HotelDO falls back to its default (cheapest), which
            // for AICM↔Cancún routes turns out to be a TLC partner with
            // CUN→NLU return. To commit the MEX↔CUN↔MEX option that's
            // visible in the route-choice headers, we have to actively
            // tick a radio in each leg group. We click the FIRST radio of
            // each group — same as a user picking the visible-by-default
            // top option of each leg.
            const click = (c) => {
                const radios = Array.from(c.querySelectorAll('input[type="radio"], input.radio-tag'));
                if (radios.length) {
                    const byGroup = {};
                    for (const r of radios) {
                        const k = r.name || r.id || '';
                        if (!byGroup[k]) byGroup[k] = [];
                        byGroup[k].push(r);
                    }
                    let clicked = 0;
                    for (const k of Object.keys(byGroup)) {
                        const r = byGroup[k][0];
                        // Prefer clicking the label so any associated change
                        // handlers fire; fall back to the input itself.
                        const lbl = r.closest('label') || (r.id ? document.querySelector(`label[for="${r.id}"]`) : null);
                        const target = lbl || r;
                        target.scrollIntoView({block: 'center'});
                        target.click();
                        clicked++;
                    }
                    return 'radios:' + clicked;
                }
                // Fallback for clusters that have an explicit CTA button.
                const cta = Array.from(c.querySelectorAll('a, button')).find(el =>
                    /elegir|seleccionar|elige|selecciona/i.test((el.innerText || '').trim())
                );
                if (cta) { cta.scrollIntoView(); cta.click(); return 'cta'; }
                c.scrollIntoView();
                c.click();
                return 'self';
            };
            // Diagnostic: dump every eligible cluster's full leg breakdown
            // so we can tell whether matchesReturn over-counts ('round-trip'
            // detected but committed return is actually NLU — case A in our
            // post-mortem) vs HotelDO backend silently overriding the
            // return airport regardless of what was picked (case B).
            const eligible = clusters.filter(matchesOut);
            const round_trip = eligible.filter(matchesReturn);
            const cluster_legs_dump = eligible.slice(0, 10).map((c, i) => {
                const choices = c.querySelectorAll('route-choice');
                return {
                    idx: i,
                    n_choices: choices.length,
                    legs: Array.from(choices).map(rc => readLegAirports(rc)),
                    is_round_trip: matchesReturn(c),
                };
            });
            const target = round_trip[0] || eligible[0] || null;
            if (!target) {
                return {
                    picked: false,
                    n_clusters: clusters.length,
                    n_eligible: 0,
                    n_round_trip: 0,
                    cluster_legs_dump,
                };
            }
            const target_idx = eligible.indexOf(target);
            const target_legs = Array.from(target.querySelectorAll('route-choice'))
                .map(rc => readLegAirports(rc));
            const click_via = click(target);
            return {
                picked: true,
                mode: round_trip.length > 0 ? "round_trip" : "outbound_only",
                n_clusters: clusters.length,
                n_eligible: eligible.length,
                n_round_trip: round_trip.length,
                click_via,
                target_idx,
                target_legs,
                cluster_legs_dump,
            };
        }""", origin_iata)
        if not (result or {}).get("picked"):
            print(f"[HotelDO] No {origin_iata}-origin flight available "
                  f"(default was out={sel_out!r}/in={sel_in!r}, "
                  f"clusters_seen={result.get('n_clusters', 0)}, 0 alternatives match) — "
                  f"HotelDO can't serve this route from that airport", flush=True)
            # Diagnostic dump: when the picker reports no eligible flights,
            # capture the page so we can verify offline whether (a) the DOM
            # genuinely has no MEX clusters or (b) our selector is missing
            # them (different cluster class, lazy-loaded content, popup
            # blocker, etc). User reports MEX↔CUN↔MEX is always available
            # for Cancún routes — if the artifact shows MEX flights present,
            # the regex/selector needs work.
            try:
                from pathlib import Path as _P
                import time as _t
                _ts = int(_t.time())
                _P("static").mkdir(exist_ok=True)
                page.screenshot(
                    path=f"static/debug_hoteldo_picker_no{origin_iata}_{_ts}.png",
                    full_page=True,
                )
                _P(f"static/debug_hoteldo_picker_no{origin_iata}_{_ts}.html").write_text(
                    page.content(), encoding="utf-8"
                )
                print(
                    f"[HotelDO] Saved picker debug artifacts: "
                    f"static/debug_hoteldo_picker_no{origin_iata}_{_ts}.{{png,html}}",
                    flush=True,
                )
            except Exception as _dbg_e:
                print(f"[HotelDO] Picker debug-capture failed: {_dbg_e}", flush=True)
            return False
        print(f"[HotelDO] Picked {result.get('mode')} flight "
              f"({result.get('n_round_trip')} round-trip / {result.get('n_eligible')} outbound-match "
              f"of {result.get('n_clusters')} clusters, click_via={result.get('click_via')!r}) "
              f"— was out={sel_out!r}/in={sel_in!r}; waiting for picker to update",
              flush=True)
        # Diagnostic: dump per-cluster legs and the chosen target so we can
        # confirm whether matchesReturn lied about round-trip clusters (case
        # A) or HotelDO backend overrode the return airport post-commit
        # (case B). Look for these lines in Railway logs the next time a
        # search reports CUN→NLU on a hotel that came from a 'round_trip'
        # picker outcome.
        target_legs = result.get("target_legs") or []
        target_idx = result.get("target_idx")
        if target_legs:
            print(f"[HotelDO] PICKER DIAG: target cluster idx={target_idx} legs={target_legs}",
                  flush=True)
        for entry in (result.get("cluster_legs_dump") or [])[:6]:
            print(
                f"[HotelDO] PICKER DIAG: cluster[{entry['idx']}] "
                f"choices={entry['n_choices']} legs={entry['legs']} "
                f"is_round_trip={entry['is_round_trip']}",
                flush=True,
            )
        time.sleep(5)

    # Now the .flightHotelSelectedCluster shows our MEX flight. Click
    # its Siguiente to commit. HotelDO navigates to /trips/xs/PC<NEW>
    # which is the single-combo checkout page — that's fine, we'll
    # extract the featured combo from there (same wizard structure).
    clicked = page.evaluate(r"""() => {
        const sel = document.querySelector('.flightHotelSelectedCluster');
        const scope = sel || document;
        const next = Array.from(scope.querySelectorAll('a, button')).find(el =>
            /^\s*siguiente\s*$/i.test((el.innerText || '').trim())
        );
        if (!next) return false;
        next.scrollIntoView();
        next.click();
        return true;
    }""")
    if not clicked:
        print("[HotelDO] Siguiente button not found after selecting flight", flush=True)
        return False
    try:
        page.wait_for_url("**/trips/xs/**", timeout=30000)
    except Exception:
        print(f"[HotelDO] Did not navigate to /trips/xs/ after Siguiente; current URL: {page.url[:120]}", flush=True)
        return False
    time.sleep(3)
    print(f"[HotelDO] Committed {origin_iata} flight; on {page.url[:120]}", flush=True)
    # Dump HTML of /trips/xs/ for debugging — lets us tune the extractor
    # without needing the tab to stay open.
    try:
        Path("static").mkdir(exist_ok=True)
        Path("static/debug_hoteldo_xs.html").write_text(page.content(), encoding="utf-8")
    except Exception:
        pass

    # If we drove the picker via a new tab, the /trips/xs/ data lives there
    # — not on the original page. Extract featured_combo NOW from this tab
    # and stash it on original_page so the caller's extraction step can
    # use it without needing a reference to the new tab.
    if new_tab is not None:
        try:
            fc = _extract_featured_combo(page)  # `page` is the new_tab here
            original_page._hd_featured_combo_override = fc  # type: ignore[attr-defined]
            legs_summary = [
                (lg.get("direction"), lg.get("departure_airport"), lg.get("arrival_airport"))
                for lg in (fc.get("flight_legs") or [])
            ]
            print(f"[HotelDO] new-tab featured_combo captured; "
                  f"flight_legs={legs_summary}", flush=True)
        except Exception as _fce:
            print(f"[HotelDO] Could not capture featured_combo from new tab: {_fce}",
                  flush=True)
        try:
            new_tab.close()
            print("[HotelDO] New tab closed", flush=True)
        except Exception:
            pass

    return True


def _extract_featured_combo(page):
    """Extract the 'Alojamiento seleccionado' featured hotel+flight combo.

    On the paquetes page HotelDO shows two related sections:
      1. `.package-wizard-wrapper` — sticky top bar with hotel name, flight
         times/airports, and combo price (per-person + total).
      2. `.chosen-cluster` — highlighted card with stars, rating, meal plan,
         zone, and commission.

    Returns a dict with all featured-combo fields, or {} if not found.
    """
    data = page.evaluate(r"""() => {
        const out = {};

        // ── 1. Wizard bar (hotel name, flight legs, combo price) ──
        // On /trip/accommodations/results/ the wizard is wrapped in
        // `.package-wizard-wrapper`. On /trips/xs/ (single-combo
        // checkout reached via force-airport) the wrapper class is
        // missing but `.wizard-step-container.HOTEL|FLIGHT` are still
        // at document root. Fall back to document scope so we can
        // extract on both page types.
        const wizard = document.querySelector('.package-wizard-wrapper')
                    || (document.querySelector('.wizard-step-container.HOTEL') ? document : null);
        if (wizard) {
            // Hotel info from HOTEL step
            // Lines follow a fixed pattern:
            //   [0] "Alojamiento"  [1] "Cambiar alojamiento"
            //   [2?] meal plan (optional: "All inclusive", etc.)
            //   [N] hotel name  [N+1] rating  [N+2] "5 noches"  [N+3] "Ver detalle"
            const hotelStep = wizard.querySelector('.wizard-step-container.HOTEL');
            if (hotelStep) {
                const text = hotelStep.innerText || '';
                const lines = text.split('\n').map(l => l.trim()).filter(Boolean);
                // 'Cambiar' (no suffix) is the new HotelDO change-selection
                // button text — was leaking into hotel_name as a 1-row result
                // when the force-airport flow lands on /trips/xs/. Both forms
                // skipped now to handle UI variants.
                const skip = new Set([
                    'Alojamiento','Cambiar','Cambiar alojamiento','Ver detalle',
                    'Cambiar vuelo','Vuelo','Total','Final','Precio',
                ]);
                const mealSet = new Set(['all inclusive','desayuno','media pension','pension completa',
                                         'solo hospedaje','breakfast','half board','full board']);
                for (const l of lines) {
                    if (skip.has(l)) continue;
                    if (mealSet.has(l.toLowerCase())) { out.board_raw = l; continue; }
                    if (l.match(/^\d+\.\d+$/) || l.match(/^\d+$/)) {
                        if (!out.hotel_name) continue; // skip if no name yet
                        out.rating = l; continue;
                    }
                    if (l.match(/\d+\s*noche/)) {
                        const nm = l.match(/(\d+)\s*noche/);
                        if (nm) out.nights = parseInt(nm[1]);
                        continue;
                    }
                    // First remaining line with length > 5 is the hotel name
                    if (!out.hotel_name && l.length > 5) {
                        out.hotel_name = l;
                    } else if (out.hotel_name && !out.room_type
                               && /Habitaci[óo]n|Suite|Standard|Deluxe|Junior|Master|Premium|King|Queen|Double|Twin|Estudio|Ocean|Vista|Estandar|Est[áa]ndar/i.test(l)
                               && l.length >= 3 && l.length < 100) {
                        // The XS wizard renders the chosen room name AFTER
                        // the hotel name. Common patterns include
                        // "Habitacion Estandar", "Junior Suite Ocean View",
                        // "Standard Room - King Bed". Capture the first
                        // matching line as recommended_room.
                        out.room_type = l;
                    }
                }
            }
            // Also try a dedicated room selector inside the wizard, in
            // case HotelDO surfaces it in a structured element instead
            // of as a plain text line.
            if (!out.room_type && wizard.querySelector !== undefined) {
                const roomEl = wizard.querySelector(
                    '[class*="room"], [class*="habitacion"], [class*="tipologia"]'
                );
                if (roomEl) {
                    const rt = (roomEl.textContent || '').trim();
                    if (rt && rt.length >= 3 && rt.length < 100) {
                        out.room_type = rt;
                    }
                }
            }

            // Flight info from FLIGHT step — use .route divs for reliability
            const flightStep = wizard.querySelector('.wizard-step-container.FLIGHT');
            if (flightStep) {
                out.flight_legs = [];
                const routes = flightStep.querySelectorAll('.route');
                let legIdx = 0;
                routes.forEach(route => {
                    const text = route.innerText || '';
                    const airports = text.match(/\b[A-Z]{3}\b/g) || [];
                    const times = text.match(/\d{2}:\d{2}/g) || [];
                    const isDirecto = /[Dd]irecto/.test(text);
                    const img = route.querySelector('img.airline-icon');
                    const airline = img ? img.alt : '';
                    if (airports.length >= 2 && times.length >= 2) {
                        out.flight_legs.push({
                            direction: legIdx === 0 ? 'ida' : 'vuelta',
                            departure_airport: airports[0],
                            departure_time: times[0],
                            arrival_airport: airports[1],
                            arrival_time: times[1],
                            stops: isDirecto ? 0 : 1,
                            airline: airline,
                        });
                    }
                    legIdx++;
                });
            }

            // Combo price from wizard price area. When `wizard` is
            // the document (fallback for /trips/xs/), .innerText is
            // undefined so use document.body.innerText.
            const wizText = (wizard === document ? document.body.innerText : wizard.innerText) || '';
            // Per-person: "MXN$ 24,649" after "Precio final por persona"
            const ppm = wizText.match(/Precio final por persona[\s\S]*?(MXN|USD)\$?\s*([\d,.]+)/);
            if (ppm) {
                out.price_currency = ppm[1];
                out.price_per_person = parseFloat(ppm[2].replace(/,/g, '')) || 0;
            }
            // Total: "Final 3 personas MXN$73,948"
            const totm = wizText.match(/Final\s+\d+\s+personas\s*(MXN|USD)\$?\s*([\d,.]+)/);
            if (totm) {
                out.price_total = parseFloat(totm[2].replace(/,/g, '')) || 0;
                if (!out.price_currency) out.price_currency = totm[1];
            }
        }

        // ── 2. Chosen-cluster card (stars, zone, commission) ──
        const chosen = document.querySelector('.chosen-cluster');
        if (chosen) {
            const nameEl = chosen.querySelector('h2.accommodation-name, [class*=accommodation-name]');
            if (nameEl && !out.hotel_name) out.hotel_name = nameEl.textContent.trim();

            const starEls = chosen.querySelectorAll('i.eva-3-icon-star-filled, [class*=icon-star-filled]');
            out.stars = starEls.length;
        }

        // Stars fallback. When HotelDO renders only the wizard (no
        // .chosen-cluster), the block above sets out.stars to nothing,
        // which left the promoted-featured-combo row at stars=0. Haiku
        // then dings the row in ranking ("no cumple 5 estrellas") even
        // when the hotel is visibly 5-star. Sweep up by:
        //   (a) reading star icons from the wizard's HOTEL step if any
        //   (b) failing that, finding any visible cluster card whose
        //       name matches the captured hotel name and copying its
        //       star count
        if (!out.stars) {
            let stars = 0;
            const wizardHotelStep = document.querySelector('.wizard-step-container.HOTEL');
            if (wizardHotelStep) {
                stars = wizardHotelStep.querySelectorAll('i.eva-3-icon-star-filled, [class*=icon-star-filled]').length;
            }
            if (!stars && out.hotel_name) {
                const cards = document.querySelectorAll('.accommodation-cluster, .results-cluster-container');
                for (const c of cards) {
                    const nm = c.querySelector('h2.accommodation-name, [class*=accommodation-name]');
                    if (nm && nm.textContent.trim() === out.hotel_name) {
                        stars = c.querySelectorAll('i.eva-3-icon-star-filled, [class*=icon-star-filled]').length;
                        break;
                    }
                }
            }
            if (stars) out.stars = stars;
        }

        if (chosen) {
            const ratingEl = chosen.querySelector('.rating-text, [class*=rating-text]');
            if (ratingEl) out.rating = ratingEl.textContent.trim();

            const mealEl = chosen.querySelector('[class*=mealplan], [class*=meal]');
            if (mealEl && !out.board_raw) out.board_raw = mealEl.textContent.trim();

            const locEl = chosen.querySelector('[class*=location], [class*=address]');
            if (locEl) out.zone = locEl.textContent.trim();

            const commEl = chosen.querySelector('[class*=agency-revenue], [class*=commission]');
            if (commEl) out.commission = commEl.textContent.trim();

            // Price fallback from chosen card
            if (!out.price_per_person) {
                const ppEl = chosen.querySelector('.price-info-wrapper, [class*=price-info]');
                if (ppEl) {
                    const m = ppEl.textContent.match(/(MXN|USD)[\s$]*([\d,.]+)/);
                    if (m) {
                        out.price_currency = m[1];
                        out.price_per_person = parseFloat(m[2].replace(/,/g, '')) || 0;
                    }
                }
            }
            if (!out.price_total) {
                const totalEl = chosen.querySelector('.tertiary-price, [class*=tertiary-price]');
                if (totalEl) {
                    const m = totalEl.textContent.match(/(MXN|USD)[\s$]*([\d,.]+)/);
                    if (m) {
                        out.price_total = parseFloat(m[2].replace(/,/g, '')) || 0;
                        if (!out.price_currency) out.price_currency = m[1];
                    }
                }
            }
        }

        return out;
    }""")

    if not data or not data.get("hotel_name"):
        print("[HotelDO] No featured combo found", flush=True)
        return {}

    # Normalize board label
    board_raw = (data.get("board_raw") or "").lower()
    if "all inclusive" in board_raw:
        board = "Todo Incluido"
    elif "desayuno" in board_raw or "breakfast" in board_raw:
        board = "Desayuno"
    elif "media pension" in board_raw or "half board" in board_raw:
        board = "Media Pension"
    elif "pension completa" in board_raw or "full board" in board_raw:
        board = "Pension Completa"
    else:
        board = data.get("board_raw", "")

    combo = {
        "hotel_name": data.get("hotel_name", ""),
        "stars": data.get("stars", 0),
        "rating": data.get("rating", ""),
        "board": board,
        "zone": data.get("zone", ""),
        "nights": data.get("nights", 0),
        "flight_legs": data.get("flight_legs", []),
        "price_per_person": data.get("price_per_person", 0),
        "price_total": data.get("price_total", 0),
        "price_currency": data.get("price_currency", "MXN"),
        "commission": data.get("commission", ""),
        "is_featured": True,
    }

    print(
        f"[HotelDO] Featured combo: {combo['hotel_name']} "
        f"{'*' * combo['stars']} {combo['board']} "
        f"${combo['price_per_person']:,.0f}pp / ${combo['price_total']:,.0f} total "
        f"({len(combo['flight_legs'])} flight legs)",
        flush=True,
    )
    return combo


def _extract_results(page, max_results=10):
    """Extract hotels from HotelDO results page."""
    time.sleep(3)
    # Scroll deeper so the virtualized list renders more cards. Out of
    # ~20 extracted with 5 scrolls, only ~4 typically match 5★ + All
    # Inclusive for Cabo/Cancún; 12 scrolls usually surfaces 40+ cards
    # so the filter has enough signal to hit max_results.
    for _ in range(12):
        page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
        time.sleep(1.2)
    # Also click any "Ver más / Load more" button once visible, in
    # case HotelDO gates the next batch behind an explicit action.
    try:
        page.evaluate(r"""() => {
            const btns = Array.from(document.querySelectorAll('button, a, [role=button]'));
            const more = btns.find(b => /ver m[aá]s|load more|cargar m[aá]s|mostrar m[aá]s/i.test((b.innerText || '').trim()));
            if (more && more.offsetParent) { more.scrollIntoView(); more.click(); }
        }""")
        time.sleep(3)
    except Exception:
        pass

    results = page.evaluate("""() => {
        const results = [];
        const seen = new Set();
        const cards = document.querySelectorAll('.accommodation-cluster, .results-cluster-container');

        cards.forEach(card => {
            const nameEl = card.querySelector('h2.accommodation-name, [class*=accommodation-name]');
            const name = nameEl ? nameEl.textContent.trim() : '';
            if (!name || seen.has(name)) return;
            seen.add(name);

            const starEls = card.querySelectorAll('i.eva-3-icon-star-filled, [class*=icon-star-filled]');
            const stars = starEls.length;

            const ratingEl = card.querySelector('.rating-text, [class*=rating-text]');
            const rating = ratingEl ? ratingEl.textContent.trim() : '';

            const mealEl = card.querySelector('[class*=mealplan], [class*=meal]');
            let board = mealEl ? mealEl.textContent.trim() : '';
            const fullText = (name + ' ' + (card.innerText || '')).toLowerCase();
            const bl = board.toLowerCase();
            // "Optional All Inclusive" means AI is available but requires upgrade
            const optionalAI = fullText.includes('optional all inclusive') || fullText.includes('all inclusive opcional');
            if (optionalAI) board = 'Todo Incluido (opcional)';
            else if (bl.includes('all inclusive') || fullText.includes('all inclusive') || fullText.includes('todo incluido')) board = 'Todo Incluido';
            else if (bl.includes('desayuno') || bl.includes('breakfast')) board = 'Desayuno';
            else if (bl.includes('media pension') || bl.includes('half board')) board = 'Media Pension';
            else if (bl.includes('pension completa') || bl.includes('full board')) board = 'Pension Completa';

            let priceTotal = 0;
            let pricePerPerson = 0;
            let currency = 'MXN';
            // Total price: "Final 3 personas MXN$ 29,945"
            const totalEl = card.querySelector('.tertiary-price, [class*=tertiary-price]');
            if (totalEl) {
                const m = totalEl.textContent.match(/(MXN|USD)[\\s$]*(\\d[\\d,.]+)/);
                if (m) {
                    currency = m[1];
                    priceTotal = parseFloat(m[2].replace(/,/g, '')) || 0;
                }
            }
            // Per-person price fallback
            const ppEl = card.querySelector('.price-info-wrapper, [class*=price-info]');
            if (ppEl) {
                const m = ppEl.textContent.match(/(MXN|USD)[\\s$]*(\\d[\\d,.]+)/);
                if (m) {
                    pricePerPerson = parseFloat(m[2].replace(/,/g, '')) || 0;
                    if (!priceTotal) {
                        currency = m[1];
                        priceTotal = pricePerPerson;
                    }
                }
            }

            let nights = 0;
            const stayEl = card.querySelector('[class*=pricebox-value-container], [class*=stay-info]');
            if (stayEl) {
                const stayText = stayEl.textContent || '';
                const nm = stayText.match(/(\\d+)\\s*noche/);
                if (nm) nights = parseInt(nm[1]);
            }

            const locEl = card.querySelector('[class*=location], [class*=address]');
            const zone = locEl ? locEl.textContent.trim() : '';

            const commEl = card.querySelector('[class*=agency-revenue], [class*=commission]');
            const commission = commEl ? commEl.textContent.trim() : '';

            // Recommended room: HotelDO's cluster card inlines the
            // chosen room type when the user already drilled into the
            // hotel (default pick for "AI + 1 cuarto"). It lives under
            // a handful of selectors depending on the layout variant.
            // We try the structural ones first, then fall back to a
            // text-pattern search across card.innerText.
            let roomType = '';
            const roomCandidates = card.querySelectorAll(
                '.room-type, [class*=room-type], [class*=roomType],'
                + ' .accommodation-room, [class*=room-name],'
                + ' [class*=category-name], [class*=tipologia],'
                + ' [class*=habitacion]'
            );
            for (const el of roomCandidates) {
                if (el.offsetParent === null) continue;
                const t = (el.textContent || '').trim();
                if (t.length >= 3 && t.length < 80 && !/\\d\\s*noche/i.test(t)) {
                    roomType = t;
                    break;
                }
            }
            // Text-pattern fallback when structural selectors miss.
            // Looks for common room-type lead-ins in the card text.
            if (!roomType) {
                const cardText = (card.innerText || '').replace(/\\s+/g, ' ');
                const m = cardText.match(
                    /\\b(Habitaci[óo]n|Suite|Junior Suite|Standard Room|Deluxe|Estudio|Estancia|Studio|Master Suite|Premium Room|Estandar|Est[áa]ndar|Vista al mar|Ocean View)\\b[^.,;|]{0,60}/i
                );
                if (m) roomType = m[0].trim().slice(0, 80);
            }
            // Diagnostic when we still couldn't extract a room — dump
            // a 200-char card-text snippet on the first 3 misses so a
            // later iteration can find a new selector without re-
            // probing the portal.
            const roomDiag = !roomType ? ((card.innerText || '').replace(/\\s+/g, ' ').slice(0, 200)) : null;

            results.push({
                hotel_name: name, stars, rating, board,
                price_total: priceTotal, price_per_person: pricePerPerson,
                price_currency: currency, nights, zone, commission,
                room_type: roomType,
                room_diag: roomDiag,
            });
        });
        return results;
    }""")
    # Log any cards where room extraction failed so the next iteration
    # has real markup to design a better selector against. Only the
    # first 3 misses are logged to avoid flooding the deploy log.
    misses = [r for r in (results or []) if not r.get("room_type") and r.get("room_diag")][:3]
    for r in misses:
        print(f"[HotelDO]   no room_type extracted for {r.get('hotel_name','?')[:40]}: snippet={r['room_diag']!r}", flush=True)
    # Strip the diagnostic field from the shipped result regardless of
    # whether we logged it.
    for r in (results or []):
        r.pop("room_diag", None)
    return results[:max_results]


def _extract_flight_results(page, max_results=10):
    """Extract flights from HotelDO flight results page.

    HotelDO shows airline summary tabs at the top, each with a best price
    and fare tiers. We extract per-airline: name, best price, stops info,
    and baggage (backpack/carry-on/checked from icon classes).
    """
    time.sleep(3)

    results = page.evaluate(r"""() => {
        const results = [];
        const debug = [];

        // Method 1: Individual flight itineraries from .cluster-container cards
        const clusters = document.querySelectorAll('.cluster-container.COMMON');
        debug.push('clusters: ' + clusters.length);
        clusters.forEach(cluster => {
            const legs = [];
            const subClusters = cluster.querySelectorAll('.sub-cluster');
            subClusters.forEach(sub => {
                const senseEl = sub.querySelector('[data-sfa-id="sense"]');
                const direction = senseEl ? senseEl.textContent.trim().toLowerCase() : '';

                const airlineEl = sub.querySelector('[data-sfa-id="airline-container"]');
                const airline = airlineEl ? airlineEl.textContent.trim() : '';

                const stopsEl = sub.querySelector('[data-sfa-id="stops-text"]');
                const stopsText = stopsEl ? stopsEl.textContent.trim() : '';
                let stops = 0;
                if (stopsText.match(/directo/i)) stops = 0;
                else if (stopsText.match(/(\d)/)) stops = parseInt(stopsText.match(/(\d)/)[1]);

                // Extract times and airports from full text via regex
                const text = sub.innerText || '';
                const times = text.match(/\d{2}:\d{2}/g) || [];
                const airports = (text.match(/\b[A-Z]{3}\b/g) || []).filter(a => a.length === 3 && !['IDA','MXN','USD','VER'].includes(a));

                const durMatch = text.match(/(\d+\s*h\s*\d+\s*m)/);

                legs.push({
                    direction: direction.includes('ida') ? 'ida' : 'vuelta',
                    airline,
                    departure_time: times[0] || '',
                    arrival_time: times[1] || '',
                    departure_airport: airports[0] || '',
                    arrival_airport: airports[1] || '',
                    stops,
                    duration: durMatch ? durMatch[1] : '',
                });
            });

            // Total price (final, not per-person)
            const totalEl = cluster.querySelector('[data-sfa-id="total-desglose-desktop"]');
            const ppEl = cluster.querySelector('[data-sfa-id="total-mobile-main-desktop"]');
            let price = 0;
            let currency = 'MXN';
            const priceEl = totalEl || ppEl;
            if (priceEl) {
                const m = priceEl.textContent.match(/(MXN|USD)\$?([\d,.]+)/);
                if (m) {
                    currency = m[1];
                    price = parseFloat(m[2].replace(/,/g, '')) || 0;
                }
            }

            // Baggage per cluster
            const bagIcons = cluster.querySelectorAll('.baggage-icon');
            let baggage = [];
            bagIcons.forEach(icon => {
                const cls = icon.className || '';
                if (cls.includes('backpack') && cls.includes('INCLUDED') && !cls.includes('NOT')) baggage.push('mochila');
                if (cls.includes('handbag') && cls.includes('INCLUDED') && !cls.includes('NOT')) baggage.push('equipaje de mano');
                if (cls.includes('bag-image') && cls.includes('INCLUDED') && !cls.includes('NOT')) baggage.push('equipaje documentado');
            });
            const baggageText = baggage.length > 0 ? [...new Set(baggage)].join(', ') : 'solo mochila';

            if (legs.length > 0 && price > 0) {
                const ida = legs.find(l => l.direction === 'ida') || legs[0];
                results.push({
                    airline: ida.airline,
                    price, currency, tiers: [price],
                    rating: '',
                    legs: legs,
                    baggage: baggageText,
                    departure_time: ida.departure_time,
                    arrival_time: ida.arrival_time,
                    departure_airport: ida.departure_airport,
                    arrival_airport: ida.arrival_airport,
                    stops: ida.stops,
                    duration: ida.duration,
                });
            }
        });

        debug.push('method1_results: ' + results.length);

        // Method 2 fallback: Airline summary tabs (.matrix-airline)
        if (results.length === 0) {
            const airlines = document.querySelectorAll('.matrix-airline');
            airlines.forEach(card => {
                const lines = card.innerText.split('\n').map(l => l.trim()).filter(l => l.length > 1);
                let airline = '';
                let rating = '';
                for (const l of lines) {
                    if (l.length > 2 && !l.match(/^[\d.,]+$/) && !l.match(/^MXN/) && l !== 'logo'
                        && !l.match(/^\d\.\d$/) && !l.match(/^(Muy |Excelente|Bueno|Confortable)/)) {
                        airline = l; break;
                    }
                }
                for (const l of lines) {
                    if (l.match(/^\d\.\d$/)) { rating = l; break; }
                }
                const bestPrice = card.querySelector('.priceItem.price-best') || card.querySelector('.priceItem');
                let price = 0;
                let currency = 'MXN';
                if (bestPrice) {
                    const m = bestPrice.textContent.match(/(MXN|USD)\$?([\d,.]+)/);
                    if (m) { currency = m[1]; price = parseFloat(m[2].replace(/,/g, '')) || 0; }
                }
                const allPrices = card.querySelectorAll('.priceItem');
                const tiers = Array.from(allPrices).map(p => {
                    const m = p.textContent.match(/(MXN|USD)\$?([\d,.]+)/);
                    return m ? parseFloat(m[2].replace(/,/g, '')) : 0;
                }).filter(p => p > 0);

                if (airline && price > 0) {
                    results.push({ airline, price, currency, tiers, rating });
                }
            });
        }

        // Get baggage info from the first visible itinerary
        const baggageIcons = document.querySelectorAll('.baggage-icon, [class*=baggage-icon]');
        const baggage = { backpack: false, carry_on: false, checked: false };
        baggageIcons.forEach(icon => {
            const cls = icon.className || '';
            if (cls.includes('backpack') && !cls.includes('NOT')) baggage.backpack = true;
            if (cls.includes('handbag') && !cls.includes('NOT')) baggage.carry_on = true;
            if (cls.includes('bag-image') && !cls.includes('NOT')) baggage.checked = true;
        });

        // Get the default IDA flight info
        const routeInfos = document.querySelectorAll('.route-info');
        let ida_route = '';
        let vuelta_route = '';
        if (routeInfos.length >= 1) {
            const iatas = routeInfos[0].querySelectorAll('[class*=iata], .airport-code');
            ida_route = Array.from(iatas).map(e => e.textContent.trim()).join(' - ');
        }
        if (routeInfos.length >= 2) {
            const iatas = routeInfos[1].querySelectorAll('[class*=iata], .airport-code');
            vuelta_route = Array.from(iatas).map(e => e.textContent.trim()).join(' - ');
        }

        return { airlines: results, baggage, ida_route, vuelta_route, debug };
    }""")

    debug = results.get("debug", [])
    if debug:
        print(f"[HotelDO] Flight extraction debug: {debug}", flush=True)
    airlines = results.get("airlines", [])
    baggage = results.get("baggage", {})
    ida_route = results.get("ida_route", "")
    vuelta_route = results.get("vuelta_route", "")

    baggage_str = []
    if baggage.get("backpack"):
        baggage_str.append("mochila")
    if baggage.get("carry_on"):
        baggage_str.append("equipaje de mano")
    if baggage.get("checked"):
        baggage_str.append("equipaje documentado")
    baggage_text = ", ".join(baggage_str) if baggage_str else "solo mochila"

    output = []
    for a in airlines[:max_results]:
        tiers_text = " / ".join(f"${t:,.0f}" for t in a.get("tiers", []))
        output.append({
            "airline": a.get("airline", ""),
            "price": a.get("price", 0),
            "price_currency": a.get("currency", "MXN"),
            "tiers": a.get("tiers", []),
            "tiers_text": tiers_text,
            "rating": a.get("rating", ""),
            "baggage": a.get("baggage", baggage_text),
            "legs": a.get("legs", []),
            "ida_route": ida_route,
            "vuelta_route": vuelta_route,
        })
    return output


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
            hotel_name = (r.get("hotel_name") or "").lower()
            # Strict todo incluido: exclude "Optional All Inclusive" hotels whose
            # listed price doesn't include AI — they'd show a misleading low price
            if meal_filter == "todo incluido":
                is_optional_ai = "opcional" in board or "optional all inclusive" in hotel_name
                is_ai = board and "todo incluido" in board and not is_optional_ai
                if not is_ai:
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
    """Main entry point — delegates to a Mexican VPS if configured, else runs locally.

    Set HOTELDO_VPS_URL and HOTELDO_VPS_TOKEN env vars to route searches
    through a VPS with a stable Mexican IP (avoids HotelDO's datacenter
    IP blocks from Railway).

    When HOTELDO_USE_AGENT=1 is set, delegate to the Claude Computer Use
    agent (providers/hoteldo_agent.py) instead of this hand-rolled
    scraper. The agent handles selector drift and business rules in
    prompt form — legacy scraper kept as a fallback.
    """
    if os.getenv("HOTELDO_USE_AGENT", "").strip().lower() in ("1", "true", "yes"):
        try:
            from providers.hoteldo_agent import search_hoteldo_agent
            return search_hoteldo_agent(quote_request, max_results=max_results)
        except Exception as e:
            print(f"[HotelDO] Agent mode failed: {e} — falling through to legacy scraper", flush=True)

    t0 = time.time()

    # Try VPS delegation first. When VPS is configured we DO NOT fall
    # back to a local scraper — Railway has no Chrome installed, so a
    # local attempt just produces a confusing "Chromium distribution
    # 'chrome' is not found" error. Much better to surface the real
    # VPS-call failure and let the UI show HotelDO as unavailable for
    # this search.
    vps_url = os.getenv("HOTELDO_VPS_URL", "").rstrip("/")
    vps_token = os.getenv("HOTELDO_VPS_TOKEN", "")
    # When a cloud-browser override (Steel.dev / Surfsky) is enabled we
    # run the scraper in-process against the cloud browser instead of
    # delegating to the old Mexico-VPS tunnel. Skip the VPS branch so a
    # stale tunnel URL doesn't intercept Steel-bound searches.
    _cloud_browser_enabled = (
        os.getenv("HOTELDO_USE_STEEL", "").strip().lower() in ("1", "true", "yes")
        or (os.getenv("HOTELDO_USE_SURFSKY", "").strip().lower() in ("1", "true", "yes")
            and os.getenv("SURFSKY_API_TOKEN", "").strip())
    )
    if vps_url and vps_token and not _cloud_browser_enabled:
        try:
            import requests
            print(f"[HotelDO] Delegating to VPS: {vps_url}", flush=True)
            resp = requests.post(
                f"{vps_url}/search?max_results={max_results}",
                headers={"Authorization": f"Bearer {vps_token}"},
                json=quote_request,
                timeout=180,
            )
            if resp.status_code == 200:
                data = resp.json()
                print(f"[HotelDO] VPS returned {len(data.get('results', []))} results in {data.get('vps_time', '?')}s", flush=True)
                return data
            msg = f"VPS error {resp.status_code}: {resp.text[:120]}"
            print(f"[HotelDO] {msg}", flush=True)
            return {"source": "hoteldo", "results": [], "errors": [msg]}
        except Exception as e:
            msg = f"VPS call failed ({type(e).__name__}: {e})"
            print(f"[HotelDO] {msg}", flush=True)
            return {"source": "hoteldo", "results": [], "errors": [msg]}

    all_results = []
    errors = []

    # Cookie mode takes priority over Chrome profile when EITHER:
    #   - HOTELDO_FORCE_COOKIES=1, or
    #   - the cookies file was updated in the last 2 hours
    #     (agent just re-pushed from their browser — skip the
    #     stale Chrome profile even if it still exists),
    #   - the profile dir doesn't exist at all (unchanged).
    # This avoids the "Chrome profile not logged in — reconnect VNC"
    # dead-end when fresh cookies are sitting right there.
    force_cookies = os.getenv("HOTELDO_FORCE_COOKIES", "").strip().lower() in ("1", "true", "yes")
    cookies_fresh = False
    try:
        if COOKIES_PATH.exists():
            cookies_age_sec = time.time() - COOKIES_PATH.stat().st_mtime
            cookies_fresh = cookies_age_sec < 2 * 3600  # 2 hours
    except Exception:
        pass
    # CDP attach to the user's already-logged-in Chrome takes highest
    # priority — DataDome trusts that browser instance, so we don't need
    # to replay cookies or manage a Chrome profile at all. Only set when
    # the agent keeps a Chrome running with --remote-debugging-port.
    cdp_url = os.getenv("HOTELDO_CDP_URL", "").strip()
    # Cloud-browser override ladder: try Steel.dev first (cheapest with
    # decent stealth), then Surfsky (more expensive, higher success
    # against DataDome), then local Chrome modes. Any layer's failure
    # silently falls through to the next so a single vendor outage
    # doesn't kill HotelDO.
    _steel_session_id: str | None = None  # set below if Steel session wins; released after
    is_cloud_browser = False  # True when the CDP endpoint is a remote anti-detect service, not our local Chrome. Signals the scraper to inject cookies on a fresh session.
    steel_auth_preloaded = False  # True when Steel session already carries a captured auth context — skip the cookie injection + login check below
    if not cdp_url and os.getenv("HOTELDO_USE_STEEL", "").strip().lower() in ("1", "true", "yes"):
        try:
            from providers.steel_browser import (
                reuse_or_mint_cdp_url as _steel_reuse_or_mint,
                _load_context_from_env,
                SteelUnavailable,
            )
            # Try to load a previously-captured Steel auth context. When
            # present, the session boots already logged-in against
            # HotelDO and we skip the cookie replay entirely.
            _steel_ctx = _load_context_from_env("HOTELDO_STEEL_CONTEXT_B64")
            # reuse_or_mint will attach to the existing live session
            # (HOTELDO_STEEL_SESSION_ID env var) when one is set + not
            # expired, falling back to a fresh mint otherwise. Same
            # fingerprint across bootstrap + runtime keeps DataDome happy.
            cdp_url, _steel_session_id = _steel_reuse_or_mint(session_context=_steel_ctx)
            is_cloud_browser = True
            steel_auth_preloaded = bool(_steel_ctx)
            _auth_tag = " (auth-preloaded)" if steel_auth_preloaded else ""
            print(f"[HotelDO] Steel.dev session ready ({_steel_session_id[:8]}...){_auth_tag}", flush=True)
        except Exception as _st_err:
            print(f"[HotelDO] Steel.dev unavailable ({_st_err}) — trying Surfsky next", flush=True)
    if not cdp_url and os.getenv("HOTELDO_USE_SURFSKY", "").strip().lower() in ("1", "true", "yes"):
        try:
            from providers.surfsky_browser import _create_profile, SurfskyUnavailable
            _sk_token = (os.getenv("SURFSKY_API_TOKEN") or "").strip()
            _sk_proxy = (os.getenv("SURFSKY_PROXY") or "").strip() or None
            if _sk_token:
                _sk_profile = _create_profile(_sk_token, proxy=_sk_proxy)
                cdp_url = (_sk_profile.get("ws_url") or _sk_profile.get("wsUrl") or "").strip()
                if cdp_url:
                    is_cloud_browser = True
                    print(f"[HotelDO] Surfsky cloud profile minted", flush=True)
        except Exception as _sk_err:
            print(f"[HotelDO] Surfsky unavailable ({_sk_err}) — falling back to local modes", flush=True)
    use_cdp = bool(cdp_url)
    use_profile = not use_cdp and CHROME_PROFILE_DIR.exists() and not force_cookies and not cookies_fresh
    if use_cdp:
        print(f"[HotelDO] CDP attach to {cdp_url}", flush=True)
    elif not use_profile and CHROME_PROFILE_DIR.exists():
        reason = "HOTELDO_FORCE_COOKIES" if force_cookies else "recent cookie push"
        print(f"[HotelDO] Skipping Chrome profile ({reason}) — using cookies instead", flush=True)
    with sync_playwright() as p:
        if use_cdp:
            browser = p.chromium.connect_over_cdp(cdp_url)
            context = browser.contexts[0] if browser.contexts else browser.new_context()
            page = context.new_page()
        elif use_profile:
            # VPS mode — reuse the Chrome profile we logged in with via VNC.
            # Same binary, same fingerprint, same IP as the manual login.
            print(f"[HotelDO] Using persistent Chrome profile at {CHROME_PROFILE_DIR}", flush=True)
            context = p.chromium.launch_persistent_context(
                user_data_dir=str(CHROME_PROFILE_DIR),
                channel="chrome",
                headless=True,
                viewport={"width": 1280, "height": 900},
                locale="es-MX",
                args=["--disable-blink-features=AutomationControlled", "--no-sandbox"],
                ignore_default_args=["--enable-automation"],
            )
            context.add_init_script(
                "Object.defineProperty(navigator, 'webdriver', {get: () => undefined});"
            )
            # launch_persistent_context doesn't expose a separate browser;
            # we close context at the end instead of browser.
            browser = None
            page = context.pages[0] if context.pages else context.new_page()
        else:
            # Cookie mode — mirror profile mode's anti-detection so
            # datadome/Cloudflare can't fingerprint us as Playwright
            # (otherwise the /trip/start/FH URL silently redirects to
            # the login screen and returns an empty render).
            browser = p.chromium.launch(
                headless=True,
                channel="chrome",
                args=["--disable-blink-features=AutomationControlled", "--no-sandbox"],
                ignore_default_args=["--enable-automation"],
            )
            context = browser.new_context(
                user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
                viewport={"width": 1280, "height": 900},
                locale="es-MX",
            )
            context.add_init_script(
                "Object.defineProperty(navigator, 'webdriver', {get: () => undefined});"
            )
            page = context.new_page()

        try:
            # In CDP mode we're either attached to a locally-logged-in
            # Chrome (user's real browser on port 9222) OR to a fresh
            # cloud browser session (Steel.dev / Surfsky). The cloud
            # sessions come up empty — no cookies, no auth — so we need
            # to inject cookies from the saved file before the session
            # check. Local CDP skips injection because the user's real
            # Chrome already has the session.
            if use_cdp and is_cloud_browser:
                if steel_auth_preloaded:
                    # Steel session booted with a captured auth context —
                    # we're already logged in, just verify by landing on
                    # the dashboard and proceed. Residential BYOP proxies
                    # add latency, so use `commit` (returns as soon as
                    # the response arrives) and a 60s ceiling instead of
                    # waiting for full domcontentloaded.
                    try:
                        page.goto(HOTELDO_URL, wait_until="commit", timeout=60000)
                        time.sleep(5)  # let JS settle
                        print(f"[HotelDO] Post-goto URL: {page.url}", flush=True)
                        if "login" in page.url.lower():
                            msg = "Steel auth context expired — rerun scripts/bootstrap_hoteldo_steel_auth.py"
                            print(f"[HotelDO] FAIL: {msg}", flush=True)
                            errors.append(msg)
                            try: page.close()
                            except Exception: pass
                            return {"source": "hoteldo", "results": [], "errors": errors}
                        print(f"[HotelDO] Steel auth context valid: {page.url}", flush=True)
                    except Exception as e:
                        msg = f"Steel dashboard check failed: {e}"
                        print(f"[HotelDO] FAIL: {msg}", flush=True)
                        errors.append(msg)
                        try: page.close()
                        except Exception: pass
                        return {"source": "hoteldo", "results": [], "errors": errors}
                elif not _login(page, context):
                    msg = "Cloud CDP login failed — cookies fingerprint-bound to laptop. Run scripts/bootstrap_hoteldo_steel_auth.py to capture a Steel-native auth context."
                    print(f"[HotelDO] FAIL: {msg}", flush=True)
                    errors.append(msg)
                    try: page.close()
                    except Exception: pass
                    return {"source": "hoteldo", "results": [], "errors": errors}
            elif use_cdp or use_profile:
                try:
                    page.goto(HOTELDO_URL, wait_until="domcontentloaded", timeout=30000)
                    time.sleep(2)
                    if "login" in page.url.lower():
                        msg = ("CDP Chrome session expired — log in again in the attached Chrome."
                               if use_cdp
                               else "Chrome profile not logged in — reconnect VNC and re-login in Chrome.")
                        errors.append(msg)
                        if use_cdp:
                            try: page.close()
                            except Exception: pass
                        else:
                            context.close()
                        return {"source": "hoteldo", "results": [], "errors": errors}
                except Exception as e:
                    errors.append(f"Session check failed: {e}")
                    if use_cdp:
                        try: page.close()
                        except Exception: pass
                    else:
                        context.close()
                    return {"source": "hoteldo", "results": [], "errors": errors}
            elif not _login(page, context):
                errors.append("Login failed — run scripts/hoteldo_manual_login.py")
                browser.close()
                return {"source": "hoteldo", "results": [], "errors": errors}

            mode, _ = _search(page, quote_request)

            try:
                d1 = datetime.strptime(quote_request.get("fecha_ida", ""), "%Y-%m-%d")
                d2 = datetime.strptime(quote_request.get("fecha_vuelta", ""), "%Y-%m-%d")
                nights = max((d2 - d1).days, 1)
            except Exception:
                nights = 0

            if mode == "flights":
                try:
                    page.screenshot(path="static/debug_hoteldo_flights.png", full_page=True)
                except Exception:
                    pass

                raw_flights = _extract_flight_results(page, max_results)
                print(f"[HotelDO] Extracted {len(raw_flights)} flight options", flush=True)

                for i, f in enumerate(raw_flights):
                    legs = f.get("legs", [])
                    flight_detail_list = []
                    if legs:
                        for leg in legs:
                            flight_detail_list.append({
                                "direction": leg.get("direction", ""),
                                "airline": leg.get("airline", ""),
                                "departure_time": leg.get("departure_time", ""),
                                "arrival_time": leg.get("arrival_time", ""),
                                "departure_airport": leg.get("departure_airport", ""),
                                "arrival_airport": leg.get("arrival_airport", ""),
                                "duration": leg.get("duration", ""),
                                "stops": leg.get("stops", 0),
                            })
                    else:
                        flight_detail_list.append({
                            "airline": f.get("airline", ""),
                            "baggage": f.get("baggage", ""),
                            "fare_tiers": f.get("tiers_text", ""),
                        })

                    all_results.append({
                        "hotel_name": "",
                        "supplier": "HotelDO",
                        "stars": 0,
                        "zone": "",
                        "board": "",
                        "nights": nights,
                        "price_per_person": f.get("price", 0),
                        "price_per_night": 0,
                        "price_total": f.get("price", 0),
                        "price_currency": f.get("price_currency", "MXN"),
                        "badge": f.get("baggage", ""),
                        "highlights": f.get("rating", ""),
                        "rooms": [],
                        "recommended_room": {},
                        "flight_details": flight_detail_list,
                        "all_flight_options": [{"price": t, "currency": f.get("price_currency", "MXN")} for t in f.get("tiers", [])],
                        "cheapest_combo": {},
                        "flight_included": True,
                        "flight_only": True,
                        "option_id": f"hoteldo_flight_{i}",
                    })

            else:
                # Hotels or packages
                # Extract featured combo FIRST (before filters/scrolling collapse the wizard).
                # If _apply_outbound_airport_filter drove the picker via a new
                # tab, it already captured the featured_combo from /trips/xs/
                # there and stashed it on the page object — prefer that
                # instead of re-extracting from the (different) page state.
                featured_combo = {}
                override = getattr(page, "_hd_featured_combo_override", None)
                if override:
                    featured_combo = override
                    print("[HotelDO] Using new-tab featured_combo override",
                          flush=True)
                elif mode == "packages":
                    try:
                        featured_combo = _extract_featured_combo(page)
                    except Exception as e:
                        print(f"[HotelDO] Featured combo extraction error: {e}", flush=True)

                # Diagnostic: dump featured_combo.flight_legs as actually
                # read from /trips/xs/, before we navigate away. If picker
                # logged "round_trip" but these legs show CUN→NLU return,
                # we know HotelDO's backend overrode the picker's choice
                # (case B). If these match what picker said it picked,
                # then matchesReturn was the liar (case A).
                _fc_legs = (featured_combo or {}).get("flight_legs") or []
                if _fc_legs:
                    _legs_summary = [
                        (lg.get("direction"),
                         lg.get("departure_airport"),
                         lg.get("arrival_airport"))
                        for lg in _fc_legs
                    ]
                    print(f"[HotelDO] XS DIAG: featured_combo.flight_legs = {_legs_summary}",
                          flush=True)

                # If the force-airport step succeeded we're currently on
                # /trips/xs/ (single-combo checkout). That page has only ONE
                # combo — but featured_combo above already captured the
                # MEX-forced flight legs from there. We now navigate BACK
                # to the original /trip/accommodations/results/ URL so we
                # can extract the full N-hotel list, and trust the existing
                # downstream logic at the result-shaping step (line ~1710)
                # to apply featured_combo.flight_legs to ALL extracted
                # hotels. This is the right shape per HotelDO's package
                # model: one flight applies to every hotel in the combo.
                #
                # Earlier behavior emitted a single synthetic row from the
                # /trips/xs/ wizard, which gave us correct MEX flight info
                # but only one hotel. Plus the wizard's "Cambiar" button
                # leaked into hotel_name (separately fixed in the wizard
                # skip set in _extract_featured_combo).
                forced_airport_ok = getattr(page, "_hd_forced_airport_ok", False)
                original_url = getattr(page, "_hd_original_results_url", None)
                navigated_back = False
                if forced_airport_ok and featured_combo and original_url:
                    print(f"[HotelDO] Force-airport ok — navigating back to "
                          f"results list to extract full hotel list with "
                          f"captured MEX flight legs", flush=True)
                    try:
                        page.goto(original_url, wait_until="domcontentloaded", timeout=60000)
                        page.wait_for_selector(
                            ".accommodation-cluster, .results-cluster-container, [class*=cluster]",
                            timeout=30000,
                        )
                        navigated_back = True
                    except Exception as e:
                        print(f"[HotelDO] Could not navigate back to results list "
                              f"after force-airport: {e} — falling back to "
                              f"single-hotel emit", flush=True)

                if forced_airport_ok and featured_combo and not navigated_back:
                    # Fallback: nav back failed, emit the captured single combo
                    # as one synthetic row so we don't lose the search entirely.
                    print("[HotelDO] Force-airport succeeded but list re-extract "
                          "unavailable — emitting single-hotel result as fallback",
                          flush=True)
                    raw = [{
                        "hotel_name": featured_combo.get("hotel_name", ""),
                        "stars": featured_combo.get("stars", 0),
                        "zone": featured_combo.get("zone", ""),
                        "board": featured_combo.get("board_raw", ""),
                        "price_total": featured_combo.get("price_total", 0) or featured_combo.get("price_per_person", 0) * max(adultos, 1),
                        "price_per_person": featured_combo.get("price_per_person", 0),
                        "price_currency": featured_combo.get("price_currency", "MXN"),
                        "nights": featured_combo.get("nights", 0),
                        "rating": featured_combo.get("rating", ""),
                        "commission": "",
                    }]
                else:
                    try:
                        if mode != "flights":
                            _apply_filters(page, quote_request)
                    except Exception as e:
                        print(f"[HotelDO] Filter error: {e}", flush=True)

                    try:
                        page.screenshot(path="static/debug_hoteldo_results.png", full_page=True)
                    except Exception:
                        pass

                    raw = _extract_results(page, max_results=max(max_results * 3, 30))
                    if forced_airport_ok and featured_combo:
                        print(f"[HotelDO] Extracted {len(raw)} hotels from results "
                              f"list; MEX flight legs from featured_combo will be "
                              f"applied to all", flush=True)
                    else:
                        print(f"[HotelDO] Extracted {len(raw)} hotels", flush=True)

                # AI vision fallback if DOM extraction returned nothing
                if len(raw) == 0:
                    print("[HotelDO] DOM returned 0 — trying AI vision fallback", flush=True)
                    try:
                        from providers.ai_vision import extract_hotels_from_screenshot
                        screenshot_path = "static/debug_hoteldo_results.png"
                        page.screenshot(path=screenshot_path, full_page=True)
                        ai_raw = extract_hotels_from_screenshot(screenshot_path, "HotelDO", max_results=max_results)
                        if ai_raw:
                            raw = [{
                                "hotel_name": h.get("hotel_name", ""),
                                "stars": h.get("stars", 0),
                                "zone": h.get("zone", ""),
                                "board": h.get("board", ""),
                                "price_total": h.get("price_total", 0),
                                "price_per_person": 0,
                                "price_currency": h.get("price_currency", "MXN"),
                                "nights": h.get("nights", 0),
                                "rating": "",
                                "commission": "",
                                "ai_fallback": True,
                            } for h in ai_raw]
                            print(f"[HotelDO] AI vision recovered {len(raw)} hotels", flush=True)
                    except Exception as e:
                        print(f"[HotelDO] AI vision fallback failed: {e}", flush=True)

                raw_count_pre_filter = len(raw)
                raw = _filter_results(raw, quote_request)
                raw = raw[:max_results]

                # Per-hotel flight deep-dive. HotelDO's results page only
                # ships flight data for the single "featured" combo at the
                # top; the other 19 hotel cards expose nothing but name,
                # stars and price. Clicking each hotel swaps the wizard
                # banner to that hotel's own combo, so we can read its
                # specific ida/vuelta legs by re-running _extract_featured_combo.
                # Gated by HOTELDO_DEEP_DIVE_TOP (default 3, 0 = disabled).
                deep_n = 0
                try:
                    deep_n = int(os.getenv("HOTELDO_DEEP_DIVE_TOP", "3"))
                except (TypeError, ValueError):
                    deep_n = 3
                if mode == "packages" and deep_n > 0 and raw and not forced_airport_ok:
                    for h in raw[:deep_n]:
                        name = h.get("hotel_name") or ""
                        if not name:
                            continue
                        try:
                            clicked = page.evaluate("""(targetName) => {
                                const cards = document.querySelectorAll('.accommodation-cluster, .results-cluster-container');
                                for (const c of cards) {
                                    const nameEl = c.querySelector('h2.accommodation-name, [class*=accommodation-name]');
                                    if (nameEl && nameEl.textContent.trim() === targetName) {
                                        // Prefer an explicit select/view button, else the card itself.
                                        const btn = c.querySelector('button.select-button, a.select-accommodation, [class*=select]')
                                                 || c.querySelector('a[href]')
                                                 || c;
                                        btn.click();
                                        return true;
                                    }
                                }
                                return false;
                            }""", name)
                            if not clicked:
                                continue
                            # Give the wizard time to refresh against the
                            # picked hotel. Deliberately short — the page
                            # usually rerenders in 1-2s; anything longer
                            # means the click didn't trigger a request.
                            time.sleep(3)
                            combo = _extract_featured_combo(page)
                            legs = combo.get("flight_legs") or []
                            # Only overwrite if the deep-dive returned
                            # *real* legs (not shell entries).
                            real = [
                                l for l in legs
                                if (l.get("airline") or l.get("departure_airport") or l.get("departure_time"))
                            ]
                            if real:
                                h["_deep_flight_legs"] = real
                                print(f"[HotelDO] Deep-dive {name}: {len(real)} leg(s)", flush=True)
                        except Exception as e:
                            print(f"[HotelDO] Deep-dive failed for {name}: {e}", flush=True)

                # Read the 'No hay paquetes' flag set earlier in the
                # search loop so every result row inherits it.
                no_package_this_search = bool(getattr(page, "_hd_no_package_available", False))

                # Promote the featured combo to its own result row when
                # it represents a hotel that isn't already in the raw
                # list. HotelDO uses the sticky "Alojamiento seleccionado"
                # bar at the top of the results page to show a hand-
                # picked featured package — frequently the cheapest combo
                # of the entire result set, with its own hotel + flight
                # binding. Without promotion the featured hotel never
                # gets a card on the dashboard: the previous logic glued
                # it as `cheapest_combo` onto raw[0] (a different,
                # unrelated hotel), so all of its specific flight options
                # — including the 8AM / late-departure idas the agent
                # cares about — were unreachable, and the frontend's
                # "Mejor combo" pill on raw[0] rendered with mismatched
                # price + empty schedule fields.
                if mode == "packages" and featured_combo and not no_package_this_search:
                    fname = (featured_combo.get("hotel_name") or "").strip()
                    if fname:
                        # If the featured hotel is ALREADY in the raw list,
                        # backfill any fields the wizard extracted (esp.
                        # room_type) onto that existing row. The result-list
                        # extractor doesn't see room data; the wizard does.
                        for h in raw:
                            if (h.get("hotel_name") or "").strip().lower() == fname.lower():
                                if not h.get("room_type") and featured_combo.get("room_type"):
                                    h["room_type"] = featured_combo["room_type"]
                                break
                        already = any(
                            (h.get("hotel_name") or "").strip().lower() == fname.lower()
                            for h in raw
                        )
                        if not already:
                            raw.append({
                                "hotel_name": fname,
                                "stars": featured_combo.get("stars", 0),
                                "zone": featured_combo.get("zone", ""),
                                "board": featured_combo.get("board", ""),
                                # Featured combo extractor now also captures
                                # room_type from the wizard, so the promoted
                                # row ships its own recommended_room (other
                                # HotelDO hotels still get empty until the
                                # per-hotel drill-down lands).
                                "room_type": featured_combo.get("room_type", ""),
                                "price_total": featured_combo.get("price_total", 0),
                                # Convention (see comment at line ~2918):
                                # this field carries the PARTY total, not
                                # the per-person amount.
                                "price_per_person": featured_combo.get("price_total", 0),
                                "price_currency": featured_combo.get("price_currency", "MXN"),
                                "nights": featured_combo.get("nights", 0),
                                "rating": featured_combo.get("rating", ""),
                                "commission": featured_combo.get("commission", ""),
                                # Banner legs from the featured combo go
                                # in via the deep-dive slot so the result-
                                # shaping loop renders this row's flight
                                # banner with its own ida/vuelta (instead
                                # of inheriting another hotel's default).
                                "_deep_flight_legs": featured_combo.get("flight_legs", []),
                            })
                            print(
                                f"[HotelDO] Promoted featured combo to "
                                f"standalone result: {fname} "
                                f"(${featured_combo.get('price_total', 0):,.0f} total)",
                                flush=True,
                            )

                for i, h in enumerate(raw):
                    n = h.get("nights") or nights
                    price_total = h.get("price_total", 0)
                    price_per_night = round(price_total / n, 2) if n > 0 and price_total > 0 else 0

                    # Build flight_details from featured combo legs (shared flight for all packages).
                    # Skip legs whose critical fields are all blank — DataDome or
                    # partial-DOM fallbacks occasionally leave a leg dict populated
                    # only with an empty direction. Shipping those to the UI
                    # produced a leg card with empty dashes and no data.
                    flight_details = []
                    # Prefer per-hotel deep-dive legs when we have them;
                    # fall back to the shared featured combo otherwise.
                    source_legs = h.get("_deep_flight_legs") or featured_combo.get("flight_legs") or []
                    if mode == "packages" and source_legs:
                        for leg in source_legs:
                            airline = (leg.get("airline") or "").strip()
                            dep_ap = (leg.get("departure_airport") or "").strip()
                            arr_ap = (leg.get("arrival_airport") or "").strip()
                            dep_t = (leg.get("departure_time") or "").strip()
                            arr_t = (leg.get("arrival_time") or "").strip()
                            if not (airline or dep_ap or arr_ap or dep_t or arr_t):
                                continue
                            flight_details.append({
                                "direction": leg.get("direction", ""),
                                "airline": airline,
                                "departure_airport": dep_ap,
                                "departure_time": dep_t,
                                "arrival_airport": arr_ap,
                                "arrival_time": arr_t,
                                "stops": leg.get("stops", 0),
                            })
                    if mode == "packages" and not flight_details:
                        # No usable legs came back — use the generic placeholder
                        # so the agent still sees "flight included" context on
                        # the card without fake times.
                        flight_details = [{"note": "Vuelo incluido en precio, itinerario se elige al reservar"}]

                    # cheapest_combo is a TravelInn-shaped field ("this
                    # hotel's cheapest variant"). HotelDO's featured combo
                    # is a different *hotel* entirely, not a variant of
                    # raw[0] — gluing it here used to make the frontend
                    # render a "Mejor combo" pill on the wrong card with
                    # mismatched price + empty schedules. The featured
                    # combo is now promoted to its own result row above,
                    # so this field stays empty for HotelDO.
                    combo_data = {}

                    # Flag the result when the client asked for AICM
                    # explicitly but the portal fell back to NLU/TLC on
                    # either the departure (ida) or return (vuelta) leg.
                    # HotelDO's flight picker has no inbound airport
                    # filter, so the return can land at a different
                    # airport than the forced outbound — agent needs
                    # to see both cases.
                    origin_mismatch = False
                    return_mismatch = False
                    if _is_aicm_request((quote_request.get("ciudad_salida") or "").strip()):
                        ida_leg = next(
                            (l for l in flight_details if (l.get("direction") or "").startswith("ida")),
                            None,
                        )
                        vuelta_leg = next(
                            (l for l in flight_details if (l.get("direction") or "").startswith("vuelta")
                             or (l.get("direction") or "").startswith("regreso")),
                            None,
                        )
                        if ida_leg and ida_leg.get("departure_airport") and ida_leg.get("departure_airport") != "MEX":
                            origin_mismatch = True
                        if vuelta_leg and vuelta_leg.get("arrival_airport") and vuelta_leg.get("arrival_airport") != "MEX":
                            return_mismatch = True
                        # Hard policy: when the client asked for AICM, MEX/NLU are
                        # acceptable (same metro), but TLC (Toluca) is not.
                        # Drop the result entirely rather than dressing it up
                        # with a warning pill — the agent asked for CDMX.
                        ida_dep = (ida_leg or {}).get("departure_airport", "")
                        vuelta_arr = (vuelta_leg or {}).get("arrival_airport", "")
                        if ida_dep == "TLC" or vuelta_arr == "TLC":
                            print(
                                f"[HotelDO] Dropping {h.get('hotel_name','?')} — TLC leg "
                                f"({ida_dep}→…/…→{vuelta_arr}); client asked for AICM",
                                flush=True,
                            )
                            continue

                    all_results.append({
                        "hotel_name": h.get("hotel_name", ""),
                        "supplier": "HotelDO",
                        "stars": h.get("stars", 0),
                        "zone": h.get("zone", ""),
                        "board": h.get("board", ""),
                        "nights": n,
                        "origin_mismatch": origin_mismatch,
                        "return_mismatch": return_mismatch,
                        # NOTE: field name is misleading — frontend convention
                        # (set by TravelInn, see quote-card.tsx:155-167) is that
                        # `price_per_person` holds the PARTY PACKAGE TOTAL, and
                        # the card divides by totalTravelers itself. Always pass
                        # the total here, never a pre-divided per-person value.
                        "price_per_person": price_total,
                        "price_per_night": price_per_night,
                        "price_total": price_total,
                        "price_currency": h.get("price_currency", "MXN"),
                        "badge": "Vuelo incluido" if mode == "packages" else h.get("commission", ""),
                        "highlights": h.get("rating", ""),
                        "rooms": [],
                        # recommended_room comes from the cluster card's
                        # inline room marker (added in this PR). When the
                        # extractor finds nothing the field stays empty,
                        # and the frontend keeps its existing "show no
                        # room" behavior — strictly additive change.
                        "recommended_room": (
                            {
                                "room_type": h.get("room_type", ""),
                                "board": h.get("board", ""),
                                "price_total": price_total,
                                "cancellation": "",
                            }
                            if h.get("room_type") else {}
                        ),
                        "flight_details": [] if no_package_this_search else flight_details,
                        # All flight alternatives captured from the picker
                        # popup before commit (set by _commit_via_popup).
                        # Same list applies to every hotel in this search
                        # because HotelDO packages bind one flight to all
                        # hotels in the combo. Downstream `flight_filter.py`
                        # narrows this to civilized-hours alternatives for
                        # the agent UI.
                        "all_flight_options": (
                            [] if no_package_this_search
                            else (getattr(page, "_hd_all_flight_options", None) or [])
                        ),
                        "cheapest_combo": combo_data,
                        "flight_included": (mode == "packages") and not no_package_this_search,
                        "no_package_available": no_package_this_search,
                        "option_id": f"hoteldo_{i}",
                    })

        except Exception as e:
            print(f"[HotelDO] Error: {e}", flush=True)
            errors.append(str(e)[:200])
        finally:
            try:
                if use_cdp:
                    # CDP: detach without touching the user's browser. Close
                    # just the page(s) we opened — never call browser.close()
                    # on a CDP-attached Chrome, that would disturb the user.
                    try: page.close()
                    except Exception: pass
                elif browser is not None:
                    browser.close()
                else:
                    context.close()
            except Exception:
                pass

    # Release the Steel.dev session so we stop being billed. Best-effort
    # — if the API call fails, Steel GCs after its idle timeout anyway.
    if _steel_session_id:
        try:
            from providers.steel_browser import _release_session
            _st_key = (os.getenv("STEEL_API_KEY") or "").strip()
            if _st_key:
                _release_session(_st_key, _steel_session_id)
        except Exception:
            pass

    return {
        "source": "hoteldo",
        "results": all_results,
        "errors": errors,
        "search_time_seconds": round(time.time() - t0, 1),
        "raw_count": locals().get("raw_count_pre_filter"),
    }
