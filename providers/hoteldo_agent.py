"""HotelDO via Claude Computer Use agent — replaces the hand-rolled
DOM scraper when HOTELDO_USE_AGENT=1.

The agent runs inside a Steel (or local CDP) browser already
authenticated via HOTELDO_STEEL_CONTEXT_B64. Its job is just the
session-specific navigation + extraction — the authentication,
proxy, and stealth layers are not its concern.

Business rules live in the prompt (single source of truth — same rule
applies across edge cases without code branches).
"""

from __future__ import annotations

import os
import time
from typing import Any, Optional

from providers.computer_use_agent import ComputerUseAgent, AgentResult

HOTELDO_URL = "https://ag00098279-hoteldo.e-agencias.com"


_BASE_SYSTEM = """You are a travel agent's automation assistant. You are looking at
HotelDO's package-search RESULTS page — the navigation and search have
already been executed by deterministic code. Your job is to inspect
the current page and extract the top matching hotel packages.

Strict business rules (do not violate):
  1. AIRPORTS: When the client asked for CDMX / AICM / MEX, the
     PREFERRED origin airports are MEX or NLU (both Mexico City metro).
     If HotelDO's locked flight uses TLC (Toluca) instead — common when
     HotelDO's package partner is TLC-only for that route+date — STILL
     return the packages, but set `origin_mismatch: true` on every
     hotel so the advisor can surface the TLC departure to the client.
     The advisor will decide whether the TLC option is acceptable. Do
     NOT drop the inventory; the only thing worse than a TLC option is
     no option at all.
  2. RETURN LEG: HotelDO auto-pairs the return; if it lands at a
     different airport than origin (e.g. forced MEX → returns to NLU),
     include the option but flag `return_mismatch: true`.
  3. CIVIL HOURS: Mark `return_predawn: true` if the return leg departs
     before 05:00 or arrives after 23:30.
  4. NO INVENTORY: If HotelDO shows no matching packages, return an
     empty list with a short explanation in `no_inventory_reason`.
     Do not invent results.
  5. FLIGHTS INCLUDED: Only return "package" style results (hotel + flight).
  6. RANKING: Order by best value (price vs. star rating).

How to work on this page:
  - You should already be on the results page when you start. The
    "Alojamientos" list / accommodation cards should be visible. If
    you are NOT on the results page (e.g. you see a login screen or
    an empty search form), do NOT try to navigate there — report
    `authentication_failed: true` or `no_inventory_reason="unexpected page state"`
    and stop.
  - HOTELDO QUIRK — top-of-page flight is locked: HotelDO selects ONE
    outbound flight at the top of the results page (with airline / IATA
    / time visible in a colored bar) and pairs ALL hotel cards below
    with that same flight. Scrolling NEVER changes the flight. If the
    top-of-page flight shows the wrong origin airport (e.g. TLC when
    the client asked for AICM/MEX), click the "Cambiar vuelo" button
    in that top bar — it opens a flight picker. Pick a MEX or NLU
    departure if any are listed, then click "Siguiente" / "Confirmar"
    to return to the hotels list paired with the new flight. If the
    flight picker shows no MEX/NLU options, return to the hotels
    list as-is and extract with `origin_mismatch: true` flagged.
  - SIDEBAR FILTERS are applied for you BEFORE you start (deterministic
    code clicks the star + meal-plan checkboxes the client requested).
    You don't need to click filter checkboxes yourself — just trust the
    list shown and extract from it.
  - Scroll the results list to see ALL hotel options. The page often
    has 15-30 cards; scroll until you've seen the full list, then
    extract every card visible.
  - FLIGHT INFO LOCATION — the top-of-page bar shows the LOCKED flight
    that pairs with every hotel card on this page. It looks like:
    "TLC ✕ PVR  12:35 → 13:57  Volaris  Directo" for ida and the same
    structure for vuelta. Read those values once from the top bar and
    apply them to EVERY hotel you extract — they all share the same
    flight. Look for: IATA airport codes (3-letter caps), HH:MM times,
    airline name (Volaris / Aeromexico / Viva / Magnicharters / etc),
    and stops (Directo = 0, "1 escala" = 1).
  - For each hotel you return: extract name, stars, board, price per
    person, price total, AND flight details from the top-of-page flight
    bar (NOT empty strings — the times and airline are right there).
  - DATA EXTRACTION: do NOT read hotel names, prices, stars, or flight
    times from the screenshot — call the `dom_query` tool instead. The
    DOM is authoritative; screenshots can be partially-rendered or
    contain skeletons that look like real cards. If dom_query returns
    [] or null for a field, that field is NOT on the page — leave it
    empty in return_results, do NOT invent it.

    Useful HotelDO selectors (verified 2026-04-28):
      .accommodation-cluster, .results-cluster-container  → hotel cards
      Per cluster, sub-selectors typically include:
        .cluster-name h3, [class*=hotel-name]    → hotel name
        .stars-count, .stars                     → star rating
        [class*=price-tag] strong, .total-price  → price
        [class*=board], [class*=meal]            → board (Todo Incluido / Desayuno)
      Top-of-page flight bar:
        [class*=flight-summary], [class*=transport-summary]
    Suggested first call:
      dom_query(selector='.accommodation-cluster',
                fields={'name': '.cluster-name', 'price': '[class*=price-tag] strong',
                        'stars': '.stars-count', 'board': '[class*=board]',
                        'preview': 'self.text'},
                limit=20)
    Call dom_query first with no fields ({}) to see the innerText preview
    and pick correct sub-selectors. Then re-query with refined fields.

  - When you have 3-5 solid options, call the `return_results` tool.
    Don't keep navigating once you have the data.

STOP CONDITIONS (apply strictly — failing these wastes turns and money):
  - On turn 1 you take ONE screenshot. By turn 2 you must EITHER apply a
    sidebar filter OR call return_results. No other actions.
  - If even ONE hotel card with a name + price is visible, that is enough
    to call return_results. You do not need 3+ hotels — extract whatever
    is visible. HotelDO often shows a single "featured combo" package
    with flight + hotel — that single package IS the result.
  - Maximum 2 scrolls in the entire run. If after 2 scrolls you have not
    found more cards, call return_results with what you have seen so far.
  - Maximum 1 sidebar filter click per run (only if the client preference
    clearly matches a filter). Don't get lost in filter exploration.
  - Hard ceiling: by turn 8 you MUST have called return_results, even if
    the data is partial. Set unknown fields to empty string / 0. The
    `notes` field is where you flag any extraction limitations.
  - If the page shows only flight options (no hotel cards anywhere),
    return empty hotels list with no_inventory_reason explaining why.
"""


_EXTRACTION_SCHEMA = {
    "hotels": [
        {
            "hotel_name": "string — hotel commercial name",
            "stars": "int — star rating (1-5)",
            "board": "string — 'Todo Incluido' / 'Desayuno' / 'Solo Hospedaje' etc.",
            "price_per_person_mxn": "number — price per person in MXN",
            "price_total_mxn": "number — total for the whole party in MXN",
            "nights": "int",
            "zone": "string — neighborhood / area if visible, else empty",
            "flight_ida": {
                "departure_airport": "string — IATA (e.g. MEX)",
                "arrival_airport": "string — IATA",
                "departure_time": "string — HH:MM",
                "arrival_time": "string — HH:MM",
                "airline": "string",
                "stops": "int — 0 for direct",
            },
            "flight_vuelta": {
                "departure_airport": "string — IATA",
                "arrival_airport": "string — IATA",
                "departure_time": "string — HH:MM",
                "arrival_time": "string — HH:MM",
                "airline": "string",
                "stops": "int",
            },
            "origin_mismatch": "bool — true if ida.departure_airport is not what client asked",
            "return_mismatch": "bool",
            "return_predawn": "bool",
            "agency_commission_mxn": "number — 'Tu ganancia' value if shown, else 0. This is the commission the travel agency earns on this booking.",
            "final_price_with_taxes_mxn": "number — 'Final X personas' total including taxes/fees if shown, else same as price_total_mxn",
            "units_left": "int — if HotelDO shows 'Solo quedan N' urgency badge, the N value. 0 if not shown.",
            "flexible_booking": "bool — true if 'Reserva flexible' / 'Cancelación gratis' badge is shown",
            "installment_payment": "bool — true if 'Paga a meses' / 'Meses sin intereses' is shown",
            "notes": "string — anything noteworthy for the agent",
        }
    ],
    "no_inventory_reason": "string — empty if hotels list is non-empty",
    "authentication_failed": "bool — true if we got bounced to login",
}


def _build_package_url(page, quote_request: dict) -> Optional[str]:
    """Construct HotelDO's direct package-search URL without going
    through the SPA form. Returns None if we can't resolve a city code
    (caller falls back to letting the agent drive the form visually).

    Shape: {base}/trip/start/FH/{origin_cit}/{dest_cit}/{ida}/{vuelta}/
           {dest_cit}/{ida}/{vuelta}/{pax_spec}?from=PSB&nw=true&reSearch=true
    """
    try:
        from providers.hoteldo_scraper import (
            _resolve_city, _package_origin_hint, _is_aicm_request, _occupancy_string,
        )
    except Exception:
        return None

    dest = (quote_request.get("destino") or "").strip()
    origin_raw = (quote_request.get("ciudad_salida") or "").strip()
    fecha_ida = (quote_request.get("fecha_ida") or "").strip()
    fecha_vuelta = (quote_request.get("fecha_vuelta") or "").strip()
    if not (dest and origin_raw and fecha_ida and fecha_vuelta):
        return None

    origin_hint = _package_origin_hint(origin_raw) if _is_aicm_request(origin_raw) else origin_raw
    try:
        origin = _resolve_city(page, origin_hint)
        destination = _resolve_city(page, dest)
    except Exception as e:
        print(f"[HotelDO agent] City resolve failed: {e}", flush=True)
        return None
    if not (origin and destination):
        return None

    occ = _occupancy_string(quote_request)
    base = HOTELDO_URL
    return (
        f"{base}/trip/start/FH/"
        f"{origin['code']}/{destination['code']}/{fecha_ida}/{fecha_vuelta}/"
        f"{destination['code']}/{fecha_ida}/{fecha_vuelta}/{occ}"
        f"?from=PSB&nw=true&reSearch=true"
    )


def _build_task(quote_request: dict) -> str:
    """Provide the search context as a task prompt. The navigation has
    already been executed by deterministic code; the agent's job is to
    READ this results page and return matching packages."""
    q = quote_request
    dest = q.get("destino") or ""
    origin = q.get("ciudad_salida") or ""
    adults = q.get("adultos") or 2
    kids = q.get("ninos") or 0
    fecha_ida = q.get("fecha_ida") or ""
    fecha_vuelta = q.get("fecha_vuelta") or ""
    categoria = q.get("categoria_hotel") or ""
    prefs = q.get("preferencias") or ""
    tipo = q.get("tipo") or "paquete"

    lines = [
        f"The page below shows HotelDO results for a {tipo} search.",
        f"Client context:",
        f"  Destination: {dest}",
        f"  Origin: {origin}",
        f"  Dates: {fecha_ida} → {fecha_vuelta}",
        f"  Party: {adults} adults" + (f", {kids} children" if kids else ""),
    ]
    if categoria:
        lines.append(f"  Preferred category: {categoria}")
    if prefs:
        lines.append(f"  Client notes: {prefs}")
    lines.append("")
    lines.append(
        "Read the hotels shown on this page, click any cards needed to see "
        "flight details, and return the top 3-5 matching packages via the "
        "return_results tool. Respect the business rules above — especially "
        "the airport rule (no TLC under an AICM ask)."
    )
    return "\n".join(lines)


def search_hoteldo_agent(quote_request: dict, max_results: int = 5) -> dict:
    """Entry point matching the shape of search_hoteldo_scraper so it
    can be swapped in behind a feature flag. Uses the same Steel /
    CDP session-minting path the legacy scraper uses — if that setup
    works, the agent gets a clean authenticated page.
    """
    t0 = time.time()
    errors: list[str] = []

    # Mint browser the same way the legacy scraper does. We import
    # lazily to avoid pulling playwright at module import time.
    from playwright.sync_api import sync_playwright
    from providers.steel_browser import (
        mint_cdp_url, _release_session, SteelUnavailable,
        _load_context_from_env, restore_session_storage,
    )

    steel_sid: Optional[str] = None
    try:
        cdp_url, steel_sid = mint_cdp_url(context_env_var="HOTELDO_STEEL_CONTEXT_B64")
    except SteelUnavailable as e:
        return {"source": "hoteldo", "results": [], "errors": [f"Steel mint failed: {e}"]}
    # Also load the raw blob ourselves so we can replay sessionStorage —
    # mint_cdp_url already uses it for Steel's session_context, but we
    # need the _sessionStorage extension on our side for the init script.
    _ctx_blob = _load_context_from_env("HOTELDO_STEEL_CONTEXT_B64") or {}

    try:
        viewport = (
            int(os.getenv("AGENT_SCREENSHOT_WIDTH", "1280")),
            int(os.getenv("AGENT_SCREENSHOT_HEIGHT", "768")),
        )
        with sync_playwright() as pw:
            browser = pw.chromium.connect_over_cdp(cdp_url)
            ctx = browser.contexts[0] if browser.contexts else browser.new_context()
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            try:
                page.set_viewport_size({"width": viewport[0], "height": viewport[1]})
            except Exception:
                pass
            # Restore sessionStorage BEFORE any navigation so the init
            # script fires on the first page load. Cookies + localStorage
            # come from Steel's session_context path already; this adds
            # the sessionStorage layer that storage_state() doesn't carry.
            try:
                restore_session_storage(page, _ctx_blob)
            except Exception as e:
                print(f"[HotelDO agent] sessionStorage restore error: {e}", flush=True)
            # Hybrid pattern: use _search() with force_airport=True so
            # HotelDO's form picks MEX/NLU as origin. Without this it
            # defaults to TLC — which the agent then has to drop per
            # business rule #1, leaving zero usable results. The
            # force-MEX click logic itself is in _search().
            from providers.hoteldo_scraper import _search, _apply_filters
            try:
                page.goto(HOTELDO_URL, wait_until="commit", timeout=90000)
                time.sleep(5)
                if "login" in page.url.lower():
                    return {"source": "hoteldo", "results": [],
                            "errors": ["Steel auth context expired — rerun bootstrap"]}
                _search(page, quote_request, force_airport=False)
                time.sleep(4)  # let results page settle
                # Deterministic star + meal filters BEFORE the agent runs.
                # Haiku 4.5 ignores complex multi-step prompt instructions
                # ("click these checkboxes"), so we click them directly via
                # known checkbox IDs. Same code the legacy scraper uses.
                try:
                    _apply_filters(page, quote_request)
                    time.sleep(3)
                except Exception as e:
                    print(f"[HotelDO agent] _apply_filters error: {e}", flush=True)
                if "login" in page.url.lower():
                    return {"source": "hoteldo", "results": [],
                            "errors": ["Package search bounced to login — auth incomplete"]}
            except Exception as e:
                browser.close()
                return {"source": "hoteldo", "results": [],
                        "errors": [f"Navigation failed: {type(e).__name__}: {e}"]}
            # Diagnostic: figure out if the page that the agent is about
            # to screenshot actually has hotel content. The previous run
            # had agent reporting "completely blank" while the same Steel
            # session minted right after extracted 20 hotels via DOM —
            # which means either the page is genuinely degraded for this
            # session (H1 bot flagging), the hotels are in DOM but
            # invisible (H2 paint mismatch), or Steel's CDP screenshot
            # is broken under Computer Use (H3 capture bug). These three
            # log lines + the Playwright-side screenshot tell us which.
            try:
                cluster_count = page.evaluate(
                    "() => document.querySelectorAll('.accommodation-cluster, .results-cluster-container').length"
                )
                body_len = page.evaluate("() => (document.body.innerText || '').length")
                viewport_blank = page.evaluate("""() => {
                    const cs = document.querySelectorAll('.accommodation-cluster, .results-cluster-container');
                    let visible = 0;
                    for (const c of cs) {
                        const r = c.getBoundingClientRect();
                        if (r.width > 0 && r.height > 0 && c.offsetParent !== null) visible++;
                    }
                    // Walk up cluster[0]'s parent chain to find the ancestor
                    // that actually hides it. The first ancestor with
                    // computed display:none / visibility:hidden / opacity:0
                    // / height:0 is the culprit we need to unhide.
                    let hider_chain = [];
                    if (cs.length > 0) {
                        let el = cs[0];
                        let depth = 0;
                        while (el && depth < 25) {
                            const cs2 = window.getComputedStyle(el);
                            const r = el.getBoundingClientRect();
                            const summary = {
                                tag: el.tagName,
                                cls: (el.className || '').toString().slice(0, 60),
                                display: cs2.display,
                                visibility: cs2.visibility,
                                opacity: cs2.opacity,
                                w: Math.round(r.width),
                                h: Math.round(r.height),
                            };
                            hider_chain.push(summary);
                            el = el.parentElement;
                            depth++;
                        }
                    }
                    return {total_clusters: cs.length, visible_clusters: visible, hider_chain};
                }""")
                page_url_now = page.url
                print(
                    f"[HotelDO agent] PRE-AGENT diagnostic: "
                    f"clusters={cluster_count} body_text_len={body_len} "
                    f"visible_clusters={viewport_blank.get('visible_clusters')} "
                    f"url={page_url_now[:120]}",
                    flush=True,
                )
                # Print parent chain to identify the ancestor that hides
                # the cluster. First entry is the cluster itself, then
                # each parent. We want to spot display:none / opacity:0 /
                # height:0 — that's the CSS we need to override.
                for i, layer in enumerate(viewport_blank.get("hider_chain") or []):
                    print(
                        f"[HotelDO agent]   chain[{i}] {layer.get('tag')} "
                        f"display={layer.get('display')} vis={layer.get('visibility')} "
                        f"opacity={layer.get('opacity')} {layer.get('w')}x{layer.get('h')} "
                        f"cls={layer.get('cls')!r}",
                        flush=True,
                    )

                # FIX (2026-04-28): HotelDO's Shifu framework starts
                # <body> with display:none and removes it after JS
                # hydration finishes. For our agent session that hydration
                # often doesn't complete in time, leaving body hidden and
                # the agent's first screenshot blank. Force-show body and
                # any related shifu hide-state classes so the agent can
                # actually see the rendered content.
                try:
                    fixed = page.evaluate(r"""() => {
                        const log = [];
                        // Inline-style override is highest specificity
                        if (window.getComputedStyle(document.body).display === 'none') {
                            document.body.style.setProperty('display', 'block', 'important');
                            log.push('forced body display=block');
                        }
                        // Strip any '-shifu-show-loading' / hide classes if present
                        const beforeCls = document.body.className;
                        const newCls = beforeCls
                            .split(/\s+/)
                            .filter(c => !/^-?shifu.*(loading|hide|hidden|skeleton)/i.test(c))
                            .join(' ');
                        if (newCls !== beforeCls) {
                            document.body.className = newCls;
                            log.push('cleaned shifu classes');
                        }
                        // Inject a guard stylesheet so future re-renders
                        // can't re-hide body during the agent's session.
                        if (!document.getElementById('voyage-body-show')) {
                            const s = document.createElement('style');
                            s.id = 'voyage-body-show';
                            s.textContent = 'body{display:block !important;visibility:visible !important;opacity:1 !important;}';
                            document.head.appendChild(s);
                            log.push('injected guard stylesheet');
                        }
                        return log.join('; ');
                    }""")
                    if fixed:
                        print(f"[HotelDO agent] body-fix: {fixed}", flush=True)
                    # Re-screenshot after the fix so the next debug image
                    # confirms the agent's view is now populated.
                    snap2 = f"static/debug_hoteldo_post_fix_{int(time.time())}.png"
                    page.screenshot(path=snap2, full_page=False)
                    print(f"[HotelDO agent] POST-FIX screenshot saved: {snap2}", flush=True)
                    # Re-check visible cluster count after the fix.
                    post_visible = page.evaluate("""() => {
                        const cs = document.querySelectorAll('.accommodation-cluster, .results-cluster-container');
                        let v = 0;
                        for (const c of cs) {
                            const r = c.getBoundingClientRect();
                            if (r.width > 0 && r.height > 0 && c.offsetParent !== null) v++;
                        }
                        return v;
                    }""")
                    print(f"[HotelDO agent] POST-FIX visible_clusters={post_visible}", flush=True)
                except Exception as _fix_e:
                    print(f"[HotelDO agent] body-fix err: {_fix_e}", flush=True)
                # Save a Playwright-side screenshot we can compare against
                # the agent's first-turn screenshot. If this one shows
                # hotels and the agent's is blank → H3 (CDP screenshot
                # bug). If both blank → H1 or H2.
                from pathlib import Path as _P
                _P("static").mkdir(exist_ok=True)
                snap_path = f"static/debug_hoteldo_pre_agent_{int(time.time())}.png"
                page.screenshot(path=snap_path, full_page=False)
                print(f"[HotelDO agent] PRE-AGENT screenshot saved: {snap_path}", flush=True)
            except Exception as _diag_e:
                print(f"[HotelDO agent] diagnostic err: {_diag_e}", flush=True)

            agent = ComputerUseAgent(page, viewport=viewport)
            task = _build_task(quote_request)
            system_full = _BASE_SYSTEM + "\n\n=== TASK ===\n" + task
            # Override the agent's default system with our richer one
            # (business rules + nav tips live there).
            result: AgentResult = agent.run(
                task=task,
                extraction_schema=_EXTRACTION_SCHEMA,
                max_turns=int(os.getenv("AGENT_MAX_TURNS", "25")),
                budget_usd=float(os.getenv("AGENT_PER_RUN_BUDGET_USD", "0.75")),
                # Force a DOM query against hotel card clusters before the
                # extraction turn so the model reads structured JSON rather
                # than guessing names/prices from the screenshot.
                extract_dom_selector=".accommodation-cluster",
            )
            browser.close()
    finally:
        if steel_sid:
            api_key = os.getenv("STEEL_API_KEY", "").strip()
            if api_key:
                _release_session(api_key, steel_sid)

    elapsed = round(time.time() - t0, 1)
    if not result.ok:
        errors.append(result.message)

    data = result.data or {}
    if data.get("authentication_failed"):
        errors.append("Agent reported authentication_failed — refresh Steel auth context")

    hotels = data.get("hotels") or []
    # Shape the agent's output into the scraper-result schema the rest
    # of the app expects. Keep the rich details under the top-level keys
    # that providers/ranker.py reads.
    results = []
    for h in hotels[:max_results]:
        ida = h.get("flight_ida") or {}
        vuelta = h.get("flight_vuelta") or {}
        flight_details = []
        if ida:
            flight_details.append({"direction": "ida", **ida})
        if vuelta:
            flight_details.append({"direction": "vuelta", **vuelta})
        results.append({
            "hotel_name": h.get("hotel_name"),
            "supplier": "HotelDO",
            "stars": h.get("stars"),
            "zone": h.get("zone", ""),
            "board": h.get("board", ""),
            "nights": h.get("nights", 0),
            "price_per_person": h.get("price_per_person_mxn", 0),
            "price_total": h.get("price_total_mxn", 0),
            "price_currency": "MXN",
            "flight_details": flight_details,
            "origin_mismatch": bool(h.get("origin_mismatch")),
            "return_mismatch": bool(h.get("return_mismatch")),
            "return_predawn": bool(h.get("return_predawn")),
            "agency_commission_mxn": h.get("agency_commission_mxn", 0) or 0,
            "final_price_with_taxes_mxn": h.get("final_price_with_taxes_mxn", 0) or 0,
            "units_left": h.get("units_left", 0) or 0,
            "flexible_booking": bool(h.get("flexible_booking")),
            "installment_payment": bool(h.get("installment_payment")),
            "badge": "Vuelo incluido",
            "highlights": h.get("notes", ""),
            "option_id": f"hoteldo_agent_{len(results)}",
        })

    return {
        "source": "hoteldo",
        "results": results,
        "errors": errors,
        "search_time_seconds": elapsed,
        "agent_turns": result.turns_used,
        "agent_cost_usd": round(result.cost_usd, 4),
        "no_inventory_reason": data.get("no_inventory_reason", ""),
    }
