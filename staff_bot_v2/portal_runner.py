# -*- coding: utf-8 -*-
"""Runs the portal's searches and quotations in a SERVER browser instead of the person's phone (Edgar, 2026-11-01).

Why: a search that runs in the phone's browser stops when the person leaves it (measured: Firefox shows «La conexión ha expirado» even with the background tone on). A browser in a server (Steel.dev, driven over CDP) carrying
the person's saved session (`portal_session`, encrypted) does not depend on the phone. Measured on 2026-11-01 with Edgar's session and no proxy: a package search with its flight picker in 31 s, the fares of all ten flights
(every kind of luggage) in 23 s, a real quotation of a package in about 40 s; no captcha, no sign-in page. NOT measured: many searches in a row, how long a session lasts, the cost at real use.

The page is read and driven by the extension's OWN scripts (`browser_assistant/lib.js`, `page_scripts.js`), injected into the page: one implementation of what is read and which buttons may be pressed (the closed list `VoyageLib.CLICKS`
is the same). What this module adds is the orchestration `autorun.js` does in the phone (which address, which page next, retries) and what it returns: the SAME payload the extension posts, so the server's downstream code
(`portal_quotes.receive_result`: cleaning, the answer with its photos, the quotations made ahead, the buttons) is shared. Nothing here buys anything: the form's own «Comprar» is on no list.

The browser layer is injected (a Playwright `page`): production gives it a Steel session (`steel_page`), the tests a local Chromium against a fake portal."""
from __future__ import annotations

import contextlib
import logging
import os
import pathlib
import re
import time
import uuid

from staff_bot_v2 import flight_hours, hoteldo_flights, hoteldo_json, scraper_health

log = logging.getLogger(__name__)
ROOT = pathlib.Path(__file__).resolve().parent.parent
SCRIPTS_DIR = ROOT / "browser_assistant"
STEEL_SESSIONS = "https://api.steel.dev/v1/sessions"
STEEL_CONNECT = "wss://connect.steel.dev"
FARE_CANDIDATES = 8   # the same bound as the extension: the cheapest flights that do not already have the luggage asked for
QUOTE_MAX_STEPS = 16
RESULTS_TIMEOUT_MS = 40000
LUGGAGE_NAME = {"carry_on": "Equipaje de mano", "checked": "Equipaje documentado"}


class RunnerError(RuntimeError):
    """Something the runner could not do (no session, no key, Steel refused): the caller falls back to the extension's link."""


def load_scripts() -> tuple[str, str]:
    """The extension's page scripts, from the repository (the image carries `browser_assistant/`)."""
    return (SCRIPTS_DIR / "lib.js").read_text(encoding="utf-8"), (SCRIPTS_DIR / "page_scripts.js").read_text(encoding="utf-8")


def _steel_cookies(cookies: list[dict]) -> list[dict]:
    return [{k: v for k, v in c.items() if k in ("name", "value", "domain", "path", "expires", "httpOnly", "secure", "sameSite")} for c in cookies]


@contextlib.contextmanager
def steel_page(cookies: list[dict], *, timeout_ms: int = 840_000):
    """A Playwright page in a Steel session that carries the person's cookies; the session is released when the block ends. Raises `RunnerError` without a key or when Steel refuses."""
    import requests
    key = os.environ.get("STEEL_API_KEY", "")
    if not key:
        raise RunnerError("STEEL_API_KEY is not set")
    from playwright.sync_api import sync_playwright
    response = requests.post(STEEL_SESSIONS, headers={"steel-api-key": key, "Content-Type": "application/json"}, json={"sessionContext": {"cookies": _steel_cookies(cookies)}, "timeout": timeout_ms}, timeout=60)
    if response.status_code >= 400:
        raise RunnerError(f"Steel refused the session ({response.status_code})")
    session_id = response.json()["id"]
    try:
        with sync_playwright() as p:
            browser = p.chromium.connect_over_cdp(f"{STEEL_CONNECT}?apiKey={key}&sessionId={session_id}")
            context = browser.contexts[0]
            page = context.pages[0] if context.pages else context.new_page()
            try:
                yield page
            finally:
                browser.close()
    finally:
        try:
            requests.post(f"{STEEL_SESSIONS}/{session_id}/release", headers={"steel-api-key": key}, timeout=30)
        except Exception:   # noqa: BLE001  the session also ends by its own timeout
            pass


class Runner:
    """Drives one page. `scripts` are the extension's (lib, page); `origin` is the portal's address (`https://<host>`)."""

    def __init__(self, page, origin: str, scripts: tuple[str, str] | None = None):
        self.page, self.origin = page, origin.rstrip("/")
        self.lib, self.page_js = scripts or load_scripts()
        self._trips = []   # the flight service's answers the picker asked (`hoteldo_flights`): (address, body)
        self._listing = None   # the portal's own list of the results page (`hoteldo_json`): the last one the page asked for
        try:
            page.on("response", self._on_response)
        except Exception:   # noqa: BLE001  a page that cannot listen only loses the completion: the extension's read goes on
            pass

    def _on_response(self, response):
        try:
            if hoteldo_json.ACCOMMODATIONS in response.url and response.status == 200:
                body = response.json()
                if isinstance(body, dict) and isinstance(body.get("availability"), list):
                    self._listing = (response.url, body)
            elif hoteldo_flights.SEARCH_TRIPS in response.url and response.status == 200 and len(self._trips) < 12:
                body = response.json()
                if isinstance(body, dict) and isinstance(body.get("items"), list):
                    self._trips.append((response.url, body))
        except Exception:   # noqa: BLE001
            pass

    def _flight_options_from_service(self, reference: list[dict], request: dict) -> list[dict]:
        """The flight options of the picker from the portal's own service (`hoteldo_flights`), when the page's markup gave none: the distinct flights of every answer the picker asked, plus the next pages of the last (most filtered) one. The answer to the server takes at most
        `MAX_FLIGHTS` (the portal shows ten per page): the cheapest that meet the flight filters and the hours rule, and the page's reference flight, which every difference is measured against (a first version sent 40 and the server refused the whole answer, 2026-11-06). [] on any failure."""
        try:
            if not self._trips:
                return []
            from staff_bot_v2 import portal_quotes as pq
            url, last = self._trips[-1]
            bodies = [body for _, body in self._trips]
            for offset in hoteldo_flights.offsets_missing(last):
                out = self.page.evaluate("async (u) => { try { const r = await fetch(u); return r.ok ? await r.json() : null; } catch (e) { return null; } }", hoteldo_flights.page_url(url, offset))
                if not isinstance(out, dict) or not out.get("items"):
                    break
                bodies.append(out)
            options = hoteldo_flights.options_of(bodies)
            filters = {k: v for k, v in (request.get("filters") or {}).items() if k in pq.FLIGHT_FILTER_KEYS}
            fitting = [o for o in (pq.apply_flight_filters(options, filters) if filters else options) if flight_hours.humane(o["legs"])]
            chosen = fitting[:pq.MAX_FLIGHTS - 1] or options[:pq.MAX_FLIGHTS - 1]   # none fits: the cheapest ones stay, so the answer can say no flight meets what was asked
            same = lambda a, b: [(l["from"], l["depart"], l["to"], l["arrive"]) for l in a] == [(l["from"], l["depart"], l["to"], l["arrive"]) for l in b]   # noqa: E731
            ref = next((o for o in options if reference and same(o["legs"], reference)), None)
            if ref is not None and not any(same(o["legs"], reference) for o in chosen):
                chosen.append(ref)
            chosen = sorted(chosen, key=lambda o: o["price_total"])
            log.info("HotelDO flights: %s options from the service, %s kept (the page's markup gave none)", len(options), len(chosen))
            return chosen
        except Exception:   # noqa: BLE001
            log.exception("HotelDO: reading the flights from the service failed")
            return []

    def _complete(self, hotels: list[dict], request: dict) -> list[dict]:
        """What the extension's read lacks, from the portal's own list (`hoteldo_json`): the commission of each hotel, the charges on arrival, and, in a package search, the hotels the page's first page did not show. Only adds; on any failure the hotels stay as read."""
        try:
            if self._listing is None:
                return hotels
            url, data = self._listing
            availability = list(data["availability"])
            package = request["mode"] == "packages"
            for number in hoteldo_json.pages_missing(data) if package else []:
                out = self.page.evaluate("async (u) => { try { const r = await fetch(u); return r.ok ? await r.json() : null; } catch (e) { return null; } }", hoteldo_json.page_url(url, number))
                more = (out or {}).get("availability") if isinstance(out, dict) else None
                if not more:
                    break
                availability += [a for a in more if isinstance(a, dict)]
            party = request["adults"] + len(request["childAges"])
            filled = hoteldo_json.enrich(hotels, availability, party=party, package=package)
            added = hoteldo_json.extra_rows(hotels, availability, party=party, all_inclusive=bool((request.get("filters") or {}).get("all_inclusive"))) if package else []
            log.info("HotelDO list: %s read from the page, %s added from the service, commission filled in %s", len(hotels), len(added), filled)
            return sorted(hotels + added, key=lambda h: h["price_client"])
        except Exception:   # noqa: BLE001
            log.exception("HotelDO: completing from the portal's list failed; the page's read stays")
            return hotels

    # -- the page ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------
    def inject(self):
        if self.page.evaluate("typeof VoyagePage === 'undefined'"):
            self.page.add_script_tag(content=self.lib)
            self.page.add_script_tag(content=self.page_js)

    def goto(self, url: str):
        self.page.goto(url, wait_until="domcontentloaded", timeout=60000)

    def wait_path(self, fragment: str, seconds: int = 60) -> bool:
        end = time.time() + seconds
        while time.time() < end:
            if fragment in self.page.url.split("?")[0]:
                return True
            self.page.wait_for_timeout(500)
        return fragment in self.page.url.split("?")[0]

    def on_login_page(self) -> bool:
        """The portal sent this browser to its sign-in page: the session it carries is no good any more."""
        return "/login" in self.page.url.split("?")[0]

    def call(self, expression: str, arg=None):
        return self.page.evaluate(expression, arg) if arg is not None else self.page.evaluate(expression)

    # -- the flight picker's «Horarios» sliders -----------------------------------------------------------------------------------------------------------------------------------------------------
    def _slider_times(self, name: str):
        """The two hours a «Horarios» slider shows now (left and right handle), as `(left, right)` in minutes, or None when it is not on the page."""
        text = self.page.evaluate("(sel) => { const e = document.querySelector(sel); return e ? e.textContent : ''; }", f"slider-filter.{name}") or ""
        found = re.findall(r"(?<!\d)(\d{1,2}):(\d{2})(?!\d)", text)
        if len(found) < 2:
            return None
        return int(found[0][0]) * 60 + int(found[0][1]), int(found[-1][0]) * 60 + int(found[-1][1])

    def _wait_redraw(self, seconds: int = 30):
        """After a handle is let go the page asks the portal again: its loader shows and goes. Waits for that (the loader's selector is the extension's own), then lets the list settle."""
        loader = self.call("() => VoyageLib.sel('loader')")
        self.page.wait_for_timeout(1500)
        end = time.time() + seconds
        while time.time() < end and self.page.evaluate("(s) => !!document.querySelector(s)", loader):
            self.page.wait_for_timeout(500)
        self.page.wait_for_timeout(1000)

    def _drag_handle(self, name: str, side: str, position: float) -> bool:
        """Drags one handle of a slider with the mouse to `position` (0..1 along its bar). The handle is first brought to the middle of the screen: the page's sticky header covers it near the edges and the drag does
        nothing there (found live, 2026-11-02)."""
        root = f"slider-filter.{name}"
        handle, bar = self.page.query_selector(f"{root} .slider-handler.-{side}"), self.page.query_selector(f"{root} .slider-bar")
        if handle is None or bar is None:
            return False
        handle.evaluate("(e) => e.scrollIntoView({ block: 'center' })")
        self.page.wait_for_timeout(300)
        box, track = handle.bounding_box(), bar.bounding_box()
        if not box or not track:
            return False
        x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
        self.page.mouse.move(x, y)
        self.page.mouse.down()
        self.page.wait_for_timeout(150)
        self.page.mouse.move(x + (track["x"] + track["width"] * position - x) * 0.5, y, steps=6)
        self.page.mouse.move(track["x"] + track["width"] * position, y, steps=8)
        self.page.mouse.up()
        self._wait_redraw()
        return True

    def set_time_windows(self) -> dict:
        """Narrows the picker's «Horarios» sliders to the hours of `flight_hours` (the flight to the destination, and the flight back), so the ten options the portal lists are the ones a person would take. Opens the
        group when it is closed, moves each handle that is not already inside its window and checks the hour the slider shows afterwards (up to three nudges). Returns what each slider ended at (minutes), None for a
        slider that is not there. NEVER raises: a page without the sliders leaves the list as it was."""
        report = {"outboundTimeRange": None, "inboundTimeRange": None}
        try:
            self.page.evaluate("""() => { const g = document.querySelector('filter-group[data-sfa-id="time"]'); const h = g && document.querySelector('slider-filter.outboundTimeRange .slider-handler.-left');
                                          if (g && h && !(h.offsetWidth || h.offsetHeight)) (g.querySelector('[class*=header], [class*=title], button, li > *') || g.firstElementChild || g).click(); }""")
            self.page.wait_for_timeout(1200)
            mm = lambda t: int(t[:2]) * 60 + int(t[3:])   # noqa: E731
            for name, (start, end) in (("outboundTimeRange", flight_hours.OUTBOUND), ("inboundTimeRange", flight_hours.INBOUND)):
                full = self._slider_times(name)
                if full is None or full[1] <= full[0]:
                    continue
                low, high = full
                span = high - low
                if mm(start) > low:   # the left handle: nothing earlier than `start`
                    position = (mm(start) - low) / span + 0.005
                    for _ in range(3):
                        if not self._drag_handle(name, "left", min(position, 0.95)):
                            break
                        now = self._slider_times(name)
                        if now is None or now[0] >= mm(start) - 5:
                            break
                        position += (mm(start) - now[0]) / span + 0.005
                if mm(end) < high:   # the right handle: nothing later than `end`
                    position = (mm(end) - low) / span - 0.005
                    for _ in range(3):
                        if not self._drag_handle(name, "right", max(position, 0.05)):
                            break
                        now = self._slider_times(name)
                        if now is None or now[1] <= mm(end) + 5:
                            break
                        position -= (now[1] - mm(end)) / span + 0.005
                report[name] = self._slider_times(name)
        except Exception:   # noqa: BLE001  the list stays as the portal gave it
            pass
        return report

    # -- the search ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------
    def _search_address(self, request: dict) -> str | None:
        """The results address, as `autorun.js` builds it: the destination (and origin) resolved by the portal's own suggestions, then `VoyageLib.searchUrl`. None when a city is not found."""
        self.goto(f"{self.origin}/")
        self.inject()
        flights = request["mode"] == "flights" or (request["mode"] == "quote" and bool((request.get("quote") or {}).get("flightOnly")))
        destination = self.call("([hint, profile]) => VoyagePage.resolveCity(hint, profile)", [request["destination"], "sbox-flights" if flights else "sbox-hotels-facet"])
        if not destination.get("code"):
            return None
        origin = None
        needs_origin = request["mode"] in ("packages", "flights") or (request["mode"] == "quote" and not (request.get("quote") or {}).get("hotelOnly"))
        if needs_origin:
            origin = self.call("([hint, profile]) => VoyagePage.resolveCity(hint, profile)", [request["origin"], "sbox-flights"])
            if not origin.get("code"):
                return None
        shape = {k: request.get(k) for k in ("mode", "checkIn", "checkOut", "adults", "childAges", "quote")}
        shape["query"] = request.get("portal_query") or {}
        return self.call("([o, r, d, f]) => VoyageLib.searchUrl(o, r, d, f)", [self.origin, shape, destination, origin])

    def _fares(self, options: list[dict], request: dict):
        """The fares of the flights that do not already have the luggage asked for (the cheapest few), as `attachFares` does in the extension."""
        kind = ((request.get("flight_query") or request.get("portal_query") or {}).get("baggage") or [None])[0] if isinstance(request.get("flight_query") or request.get("portal_query"), dict) else None
        name = LUGGAGE_NAME.get(kind)
        if not name or not options:
            return
        party = request["adults"] + len([a for a in (request.get("childAges") or []) if a >= 2])
        wanting = sorted([o for o in options if not all(name in (leg.get("baggage") or []) for leg in o["legs"])], key=lambda o: o["price_total"])[:FARE_CANDIDATES]
        for o in wanting:
            target = {"price_total": o["price_total"], "currency": o.get("currency", "MXN"), "legs": [{k: leg[k] for k in ("from", "to", "depart", "arrive")} for leg in o["legs"]]}
            read = {"ok": False}
            for attempt in range(2):
                if attempt:
                    self.page.wait_for_timeout(1500)
                try:
                    read = self.call("(t) => VoyagePage.readFares(t, 8000, true)", target)
                except Exception:   # noqa: BLE001
                    read = {"ok": False}
                if read.get("ok"):
                    break
            if read.get("ok"):
                o["fares"] = [{"extra": f["extra"] * party if f.get("perPerson") else f["extra"], "baggage": f["baggage"]} for f in read["fares"]["items"]]

    @staticmethod
    def _why(out: dict) -> str:
        """The reason of a failed read. HotelDO answers a search it has no inventory for with its «alternatives» page (`/trip/start/alternatives`, seen on 2026-11-03 for stays 355 and 380 days ahead): that is «no availability», not a wrong page."""
        reason = out.get("reason")
        if reason == "wrong_page" and "/alternatives" in str(out.get("url") or ""):
            return "no_availability"
        return reason if reason in ("challenge", "wrong_page", "no_results") else "error"

    def search(self, request: dict) -> dict:
        """The payload the extension would post for this search request (`ok`, `hotels`, `flight`, `flight_options`, `base_hotel`, or `flights`), or `{"ok": False, "reason": ...}`."""
        url = self._search_address(request)
        if url is None:
            return {"ok": False, "reason": "error", "detail": "the portal did not recognise a city"}
        self.goto(url)
        mode = request["mode"]
        began = time.time()
        if mode == "flights":
            self.wait_path("/shop/flights/results/")
            self.inject()
            read = "(f) => VoyagePage.waitAndExtractFlights(40000, { expect: '^/shop/flights/results/', filters: f })"
            out = self.call(read, request.get("portal_query") or {})
            if not out.get("ok"):
                return {"ok": False, "reason": self._why(out)}
            # The first ten are the cheapest, and the cheapest leave and return at night: the page's «Horarios» sliders are narrowed to the hours of `flight_hours` and the list is read again (as in the package
            # picker). If the narrowed list is empty or cannot be read, the first one stays: `portal_flights` offers what exists. NOT verified on the live flight-only page (the markup is assumed to be the picker's).
            if any(self.set_time_windows().values()):
                again = self.call(read, request.get("portal_query") or {})
                if again.get("ok") and again.get("flights"):
                    out = again
            self._fares(out["flights"], request)
            return {"ok": True, "hotels": [], "flight": [], "flights": out["flights"]}
        self.wait_path("/accommodations/results/")
        self.inject()
        out = self.call("(w) => VoyagePage.waitAndExtract(40000, { expect: '^/(trip/)?accommodations/results/', wantFlight: w })", mode == "packages")
        if not out.get("ok"):
            reason = self._why(out)
            scraper_health.record("HotelDO", mode, ok=False, seconds=time.time() - began, reason=reason)   # `challenge` here is the block rate the audit found nobody counting
            return {"ok": False, "reason": reason, "detail": out.get("hint", "")}
        hotels = self._complete(sorted(out["hotels"], key=lambda h: h["price_client"]), request)
        scraper_health.record("HotelDO", mode, ok=True, seconds=time.time() - began, hotels=hotels)
        if mode == "hotels":
            return {"ok": True, "hotels": hotels, "flight": out.get("flight") or []}
        # a package: the flight picker of the same search gives the alternatives, each with the package's total
        flight = out.get("flight") or []
        picker = self.call("(id) => VoyageLib.flightPickerUrl(location.href, id)", str(uuid.uuid4()))
        payload = {"ok": True, "hotels": hotels, "flight": flight}
        if picker:
            self.goto(picker)
            self.wait_path("/trip/flight/", 40)
            self.inject()
            read = "(f) => VoyagePage.waitAndExtractFlights(40000, { expect: '^/trip/flight/', filters: f })"
            picked = self.call(read, request.get("flight_query") or {})
            if picked.get("ok"):
                if not flight and picked.get("selected"):
                    payload["flight"] = picked["selected"]["legs"]
                reference = payload["flight"]
                # The ten the portal lists first are the cheapest, and the cheapest leave and return at night: the hours are narrowed in the picker and the list is read again. The reference flight (the one every hotel's
                # price includes) keeps its place among the options only to measure the others against it: `portal_packages` never offers it when it is outside the hours.
                narrowed = self.set_time_windows()
                again = self.call(read, request.get("flight_query") or {}) if any(narrowed.values()) else None
                listed = list(again["flights"]) if again and again.get("ok") else list(picked["flights"])
                self._fares(listed, request)   # the fares are read on the page as it is now: the reference flight, when it is outside the hours, is not on it and is not offered anyway
                same = lambda a, b: bool(a) and [(l["from"], l["depart"], l["to"], l["arrive"]) for l in a] == [(l["from"], l["depart"], l["to"], l["arrive"]) for l in b]   # noqa: E731
                options = listed + ([o for o in picked["flights"] if same(o["legs"], reference)] if reference and not any(same(o["legs"], reference) for o in listed) else [])
                payload["flight_options"], payload["base_hotel"] = options, out["hotels"][0]["hotel_name"]
        if not payload.get("flight_options"):   # the picker's markup gave nothing (seen on 2026-11-05): its own service has the options
            options = self._flight_options_from_service(payload.get("flight") or [], request)
            if options:
                payload["flight_options"], payload["base_hotel"] = options, out["hotels"][0]["hotel_name"]
        return payload

    # -- the quotation ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------
    def quote(self, request: dict) -> dict:
        """HotelDO's own quotation of the package/hotel/flight in `request["quote"]`: the walk of `quoteStep` page by page (the portal's closed list of buttons, never the form's «Comprar»). The extension's payload: `ok` and
        `quote_url` and `total`, or `ok: False` with the reason `quoteStep` gave."""
        url = self._search_address(request)
        if url is None:
            return {"ok": False, "reason": "error", "detail": "the portal did not recognise a city"}
        self.goto(url)
        # The search address first shows a loading page (`/trip/start/…` for a package) and only later the list: the walk waits for the list, as `autorun.js` does (it answered «wrong_page» in 3 s for every quotation
        # of Edgar's first server search, 2026-11-01, because this wait was missing).
        flight_only = bool((request.get("quote") or {}).get("flightOnly"))
        hotel_only = bool((request.get("quote") or {}).get("hotelOnly"))
        self.wait_path("/shop/flights/results/" if flight_only else "/accommodations/results/" if hotel_only else "/trip/accommodations/results/", 90)
        context = self.page.context
        quote, total = request["quote"], None
        windows_done = False
        if request.get("flight_query"):   # the flight boxes the search ticked: a hotel's own picker needs them to list the package's flight
            quote = {**quote, "flightQuery": request["flight_query"]}
        for _ in range(QUOTE_MAX_STEPS):
            if len(context.pages) > 1:   # the desktop layout opens the next page in a new tab: follow it
                self.page = context.pages[-1]
                self.page.bring_to_front()
                self.page.wait_for_load_state("domcontentloaded")
            self.inject()
            before, tabs = self.page.url.split("?")[0], len(context.pages)
            try:
                step = self.call("(q) => VoyagePage.quoteStep(q, 30000)", quote)
            except Exception as error:   # noqa: BLE001
                return {"ok": False, "reason": "quote_stuck", "detail": str(error)[:200]}
            if not step.get("ok") and step.get("reason") == "quote_flight_not_found" and not windows_done and "/trip/flight/" in self.page.url.split("?")[0]:
                windows_done = True   # the package's flight was found with the hours narrowed: the hotel's own picker lists only ten, so it needs them narrowed too
                if any(self.set_time_windows().values()):
                    continue
            if not step.get("ok"):
                return {"ok": False, "reason": step.get("reason") or "quote_stuck", "detail": str(step.get("hint") or "")[:700]}
            if step.get("step") in ("summary", "fare"):
                total = step.get("total")
            if step.get("done"):
                return {"ok": True, "quote_url": step["quote_url"], "total": total}
            end = time.time() + 30
            while time.time() < end and self.page.url.split("?")[0] == before and len(context.pages) == tabs:
                self.page.wait_for_timeout(400)
            self.page.wait_for_timeout(1200)
        return {"ok": False, "reason": "quote_stuck"}
