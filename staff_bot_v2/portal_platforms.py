# -*- coding: utf-8 -*-
"""The platforms besides HotelDO a search can also be made in (Edgar, 2026-11-02): Travel Inn and Xiinbal, through their legacy scrapers (`providers/`), run from the worker in a Steel browser (`SCRAPER_BROWSER=steel`).

A platform takes part only when its login is in the worker's environment (`TRAVELINN_USER`/`TRAVELINN_PASS`, `XIINBAL_USER`/`XIINBAL_PASS`: copied by Edgar from the project's .env, never printed). Each one runs after HotelDO's
search, one at a time (Steel's plan), with a time limit; a platform that fails or is late is left out and the answer goes out without it. The scrapers' dictionaries are turned into the shape the bot knows by
`provider_results.hotels_result`. HEURISTIC (named): `PLATFORM_SECONDS` is not measured. NOT verified live yet: this module was written against the scrapers' code and tests with fake scrapers."""
from __future__ import annotations

import logging
import os
import random
import threading
import time

from staff_bot_v2 import provider_results, scraper_health

log = logging.getLogger(__name__)
PLATFORMS = {"Travel Inn": ("TRAVELINN_USER", "TRAVELINN_PASS"), "Xiinbal": ("XIINBAL_USER", "XIINBAL_PASS")}
PLATFORM_SECONDS = 240   # per platform: past this it is left out of the answer
SECONDS_OF = {"Travel Inn": 900, "Xiinbal": 420}   # Travel Inn waits for the code from the person (portal_verification.WAIT_SECONDS, 10 minutes: Edgar, 2026-11-03, «que sí se espere al código») and then searches
ROUNDS = 3                          # a platform that answered nothing is searched up to this many times...
RETRY_ONLY_IF_FASTER_THAN = 300     # ...when each failed attempt was quick (seconds): one that used up its time (Travel Inn waiting for a code that never came) is not asked again
ROUNDS_BUDGET = 900                 # and never past this long since it started
BACKOFF_BASE, BACKOFF_CAP = 3.0, 20.0   # seconds: before another try of the same platform, base * 2**n with jitter (audit 2026-11-04: the tries came back to back, against a Steel session or a portal that had just failed). HEURISTIC: not measured.
TRIES = {"Xiinbal": 2}             # its page sometimes reloads in the middle of the search («Execution context was destroyed», seen live): one more try
TRAVELINN_HOST = "res.priceagencies.com.mx"


MODES = {"Travel Inn": ("hotels", "packages", "flights"), "Xiinbal": ("hotels", "packages")}   # what each platform can search (Xiinbal has no flight-only search)


def available(mode: str | None = None) -> list[str]:
    """The platforms whose login is set in this environment, in a fixed order; with `mode`, only the ones that can make that kind of search."""
    return [name for name, keys in PLATFORMS.items() if all(os.environ.get(key) for key in keys) and (mode is None or mode in MODES[name])]


def legacy_request(request: dict) -> dict:
    """The dictionary the legacy scrapers read (`destino`, `fecha_ida`...), from a cleaned search request."""
    filters = request.get("filters") or {}
    package = request["mode"] == "packages"
    kind = "solo vuelo" if request["mode"] == "flights" else ("todo incluido + vuelo" if filters.get("all_inclusive") else "hotel + vuelo") if package else ("todo incluido" if filters.get("all_inclusive") else "hotel")
    if filters.get("meal_plan") == "breakfast":
        kind += " desayuno"   # the scrapers click the portal's own meal-plan filter by the words of `tipo` (Travel Inn `#mealplans_L`, Xiinbal «con desayuno»); only «todo incluido» used to reach them, so a breakfast search was never filtered in the portal
    legacy = {"destino": request["destination"], "fecha_ida": request["checkIn"], "fecha_vuelta": request["checkOut"], "adultos": request["adults"], "ninos": len(request["childAges"]), "edades_ninos": list(request["childAges"]),
              "tipo": kind, "ciudad_salida": request.get("origin") or "", "preferencias": "ninguna", "nombre_cliente": "Voyage"}
    if filters.get("min_stars"):
        legacy["categoria_hotel"] = f"{filters['min_stars']} estrellas"
    if filters.get("baggage") in ("carry_on", "checked"):
        legacy["equipaje"] = filters["baggage"]   # Travel Inn's package flight is then changed to the cheapest fare that has it (`browser_agent._tinn_package_fare`)
    return legacy


def _connect():
    import psycopg
    return psycopg.connect(os.environ.get("DATABASE_URL") or os.environ["DATABASE_PUBLIC_URL"])


def exact_commission_reader(request: dict):
    """The `read_exact` hook of the legacy scrapers: once they have their list, they hand it here with a function that reads ONE hotel's exact commission in the portal; this asks it only for the hotels that make the
    packages (or hotels) and puts what it read in their rows (`provider_results.with_exact_commission`). Xiinbal's package commission is not known until the summary is opened: without this it is 0."""
    def read_exact(results, read_one):
        import sys
        agent = sys.modules.get("browser_agent")   # Travel Inn's scraper needs the package's flight to find it in the flight list
        if agent is not None and results:
            agent.PACKAGE_FARE["flight"] = results[0].get("flight_details")
        _, exact = provider_results.with_exact_commission({"results": results}, request, read_one)
        return [{**row, **{k: v for k, v in (exact.get(row.get("hotel_name")) or {}).items() if k in ("commission_pct", "commission_amount", "photos", "flight_baggage", "flight_fare")}} for row in results]
    return read_exact


def _real_scraper(name: str, context: dict | None = None, request: dict | None = None):
    os.environ.setdefault("SCRAPER_BROWSER", "steel")   # the worker has no Chromium: the scrapers open a Steel session
    if name == "Xiinbal":
        import providers.xiinbal_scraper as xiinbal
        from staff_bot_v2 import xiinbal_fares

        def run_xiinbal(legacy):
            seen: dict = {}

            def read_once(page):   # the first flight page: the fare families of the flight the portal has selected
                if not seen.get("fares"):   # only a read that found fares is kept: an empty one is tried again on the next flight page (the search is tried twice)
                    seen["fares"] = xiinbal_fares.read(page)
            xiinbal.FARES_HOOK = read_once
            try:
                raw = xiinbal.search_xiinbal(legacy, max_results=15, read_exact=exact_commission_reader(request) if request else None)
            finally:
                xiinbal.FARES_HOOK = None
            if isinstance(raw, dict) and seen.get("fares"):
                raw["fares"] = seen["fares"]   # `provider_results` chooses the fare that has the luggage that was asked for
            return raw
        return run_xiinbal
    import browser_agent
    from staff_bot_v2 import portal_session, portal_verification
    ctx = context or {}

    def run(legacy):
        if ctx.get("tenant_id") and ctx.get("person_id"):   # Travel Inn's login asks a code e-mailed to the owner: it is asked from the person on WhatsApp, and the signed-in session is kept (encrypted) for the next search
            def load():
                with _connect() as conn, conn.cursor() as cur:
                    return portal_session.load(cur, ctx["tenant_id"], ctx["person_id"], TRAVELINN_HOST)

            def save(cookies):
                with _connect() as conn, conn.cursor() as cur:
                    portal_session.store(cur, ctx["tenant_id"], ctx["person_id"], TRAVELINN_HOST, cookies)
                    conn.commit()
            browser_agent.COOKIES_LOADER, browser_agent.COOKIES_SAVER = load, save
            browser_agent.VERIFICATION_CODE_PROVIDER = lambda: portal_verification.ask(_connect, ctx["tenant_id"], ctx["person_id"], "Travel Inn", number=ctx.get("number"))
        try:
            return browser_agent.search_travelinn(legacy, max_results=15, read_exact=exact_commission_reader(request) if request else None)
        finally:
            browser_agent.COOKIES_LOADER = browser_agent.COOKIES_SAVER = browser_agent.VERIFICATION_CODE_PROVIDER = None
    return run


def backoff(attempt: int) -> float:
    """Seconds to wait before try number `attempt + 2`: exponential with jitter, so two platforms that failed together do not come back together."""
    return min(BACKOFF_CAP, BACKOFF_BASE * 2 ** attempt) * random.uniform(0.5, 1.0)


def search(name: str, request: dict, *, scraper=None, seconds: float | None = None, context: dict | None = None) -> dict | None:
    """One platform's answer in the bot's shape, or None when it cannot be had (not set up, failed, late, nothing found). Never raises. `scraper` is injected by the tests."""
    if name not in PLATFORMS or request.get("mode") not in MODES[name]:
        return None
    box: dict = {}
    began = time.time()

    limit = seconds if seconds is not None else SECONDS_OF.get(name, PLATFORM_SECONDS)

    def work():
        started = time.time()
        tries = TRIES.get(name, 1)
        for attempt in range(tries):
            try:
                run = scraper or _real_scraper(name, context, request)
                box["raw"] = run(legacy_request(request))
            except Exception:   # noqa: BLE001  a legacy scraper can fail in many ways: the answer goes out without it
                box["error"] = True
                log.exception("platform %s failed (try %s)", name, attempt + 1)
            if (box.get("raw") or {}).get("results") or time.time() - started > limit / 2:
                return
            if attempt + 1 < tries:
                time.sleep(backoff(attempt))

    thread = threading.Thread(target=work, daemon=True, name=f"platform-{name}")
    thread.start()
    thread.join(limit)
    raw = box.get("raw")
    mode, seconds_taken = request["mode"], time.time() - began
    if not raw or not raw.get("results"):
        late = thread.is_alive()
        if late:
            log.warning("platform %s took more than %s seconds: left out", name, limit)
        scraper_health.record(name, mode, ok=False, seconds=seconds_taken, reason="late" if late else ("exception" if box.get("error") else "empty"))
        return None
    try:
        result = provider_results.flights_result(raw, request) if mode == "flights" else provider_results.hotels_result(raw, request)
    except Exception:   # noqa: BLE001
        log.exception("platform %s: its answer could not be converted", name)
        scraper_health.record(name, mode, ok=False, seconds=seconds_taken, reason="conversion")
        return None
    scraper_health.record(name, mode, ok=bool(result.get("ok")), seconds=seconds_taken, hotels=result.get("hotels") if mode != "flights" else None, reason="" if result.get("ok") else "not_ok")
    return result if result.get("ok") else None


class OthersRun:
    """The platforms searching AT THE SAME TIME as HotelDO's own search (Edgar, 2026-11-03: 13 minutes one after the other were too many): each in its own thread and Steel session. `result()` waits for all of them
    (each has its own time limit) and gives `{name: answer}` for the ones that answered, in the platforms' order."""

    def __init__(self, request: dict, names: list[str], scraper_for, seconds, context):
        self._names, self._answers, self._threads = names, {}, []
        for name in names:
            thread = threading.Thread(target=self._work, args=(name, request, scraper_for, seconds, context), daemon=True, name=f"others-{name}")
            thread.start()
            self._threads.append(thread)

    def _work(self, name, request, scraper_for, seconds, context):
        started = time.time()
        for round_ in range(ROUNDS):   # Edgar, 2026-11-03: a multi-platform search is made in ALL the platforms, HotelDO alone is not the fallback: a platform that failed fast is tried again
            began = time.time()
            try:
                self._answers[name] = search(name, request, scraper=scraper_for(name) if scraper_for else None, seconds=seconds, context=context)
            except Exception:   # noqa: BLE001
                log.exception("platform %s: the run failed", name)
            took = time.time() - began
            if self._answers.get(name) or took > RETRY_ONLY_IF_FASTER_THAN or time.time() - started > ROUNDS_BUDGET:
                return
            if round_ + 1 < ROUNDS:
                time.sleep(backoff(round_))

    def result(self) -> dict:
        for thread in self._threads:
            thread.join()
        return {name: self._answers[name] for name in self._names if self._answers.get(name)}

    def missing(self) -> list[str]:
        """The platforms that were searched and gave nothing even after the retries: the answer says so."""
        return [name for name in self._names if not self._answers.get(name)]


def start_others(request: dict, *, names: list[str] | None = None, scraper_for=None, seconds: float | None = None, context: dict | None = None) -> OthersRun | None:
    """Starts the platforms that are set up (or in `names`) for a hotel or package search and returns the run, or None when there is none to start."""
    chosen = [name for name in (names if names is not None else available(request.get("mode"))) if request.get("mode") in MODES.get(name, ())]   # only the platforms that can make this kind of search
    if request.get("mode") not in ("hotels", "packages", "flights") or not chosen:
        return None
    return OthersRun(request, list(chosen), scraper_for, seconds, context)


def search_others(request: dict, *, names: list[str] | None = None, scraper_for=None, seconds: float | None = None, context: dict | None = None) -> dict:
    """`{name: answer}` for every platform that is set up (or in `names`) and gave something: what goes in `payload["others"]`."""
    run = start_others(request, names=names, scraper_for=scraper_for, seconds=seconds, context=context)
    return run.result() if run else {}
