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
import os
import pathlib
import re
import time
import uuid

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

    def search(self, request: dict) -> dict:
        """The payload the extension would post for this search request (`ok`, `hotels`, `flight`, `flight_options`, `base_hotel`, or `flights`), or `{"ok": False, "reason": ...}`."""
        url = self._search_address(request)
        if url is None:
            return {"ok": False, "reason": "error", "detail": "the portal did not recognise a city"}
        self.goto(url)
        mode = request["mode"]
        if mode == "flights":
            self.wait_path("/shop/flights/results/")
            self.inject()
            out = self.call("(f) => VoyagePage.waitAndExtractFlights(40000, { expect: '^/shop/flights/results/', filters: f })", request.get("portal_query") or {})
            if not out.get("ok"):
                return {"ok": False, "reason": out.get("reason") if out.get("reason") in ("challenge", "wrong_page", "no_results") else "error"}
            self._fares(out["flights"], request)
            return {"ok": True, "hotels": [], "flight": [], "flights": out["flights"]}
        self.wait_path("/accommodations/results/")
        self.inject()
        out = self.call("(w) => VoyagePage.waitAndExtract(40000, { expect: '^/(trip/)?accommodations/results/', wantFlight: w })", mode == "packages")
        if not out.get("ok"):
            return {"ok": False, "reason": out.get("reason") if out.get("reason") in ("challenge", "wrong_page", "no_results") else "error", "detail": out.get("hint", "")}
        hotels = sorted(out["hotels"], key=lambda h: h["price_client"])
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
            picked = self.call("(f) => VoyagePage.waitAndExtractFlights(40000, { expect: '^/trip/flight/', filters: f })", request.get("flight_query") or {})
            if picked.get("ok"):
                if not flight and picked.get("selected"):
                    payload["flight"] = picked["selected"]["legs"]
                self._fares(picked["flights"], request)
                payload["flight_options"], payload["base_hotel"] = picked["flights"], out["hotels"][0]["hotel_name"]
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
