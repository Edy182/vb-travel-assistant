# -*- coding: utf-8 -*-
"""Is a platform's scraper still reading what it used to? Measured on the REAL searches, not on a night run of our own (Edgar, 2026-11-04, from the scraper audit).

Why not a nightly canary: Travel Inn asks for an e-mailed code over WhatsApp when its session is gone, HotelDO needs the person's own cookies, and the single Steel slot (`portal_server_run._SLOTS`) is the plan's whole concurrency: a job at night would
wake Edgar with a code request and compete with a real search. Every real search already runs the scrapers, so this watches those.

What it does, for each platform answer (`portal_platforms.search`): writes ONE structured log line (`PLATFORM_RUN platform=... ok=... hotels=... board=... price=... seconds=... reason=...`) that the block / failure rate can be counted from
in Railway's logs (nothing was measured before: the audit found no rate per platform), and, when hotels came back but a field the bot needs is missing in most of them, sends the administrator ONE alert (`alerts.notify_platform`, quiet for 6 hours).
HEURISTICS, named: the thresholds below were not fitted to a distribution. The one data point: Travel Inn's cards gave a board for 3 of 28 hotels before `providers/travelinn_api` completed them (2026-11-03). What would replace them: the
fraction measured over the logged lines after a few weeks. A zero-hotel answer is NOT alerted: «sold out» and «the scraper broke» look the same from here; it is logged with its reason so it can be counted."""
from __future__ import annotations

import logging

log = logging.getLogger(__name__)

MIN_HOTELS = 5          # fewer hotels than this say nothing about coverage (a small destination, a strict filter)
MIN_FIELD_SHARE = 0.5   # alert when less than this share of the hotels has its price or its board


def coverage(hotels: list[dict]) -> dict:
    """Shares (0..1) of the bot-shaped hotels that carry what the answer needs: a price and a meal plan (photos and exact commission are read later, only for the three options, so they are not expected here)."""
    count = len(hotels or [])
    if not count:
        return {"hotels": 0, "price": 0.0, "board": 0.0}
    return {"hotels": count, "price": sum(1 for h in hotels if (h.get("price_client") or 0) > 0) / count, "board": sum(1 for h in hotels if (h.get("board") or "").strip()) / count}


def degraded(cov: dict) -> str | None:
    """Why the coverage is not acceptable (a sentence written here, with no client data), or None."""
    if cov["hotels"] < MIN_HOTELS:
        return None
    gaps = [name for key, name in (("price", "el precio"), ("board", "el plan de alimentos")) if cov[key] < MIN_FIELD_SHARE]
    return ("trae " + " y ".join(gaps) + " en menos de la mitad de los hoteles") if gaps else None   # no numbers in the text: the alert's quiet period is keyed on it, and a changing count would repeat it


def record(platform: str, mode: str, *, ok: bool, seconds: float, hotels: list[dict] | None = None, reason: str = "") -> None:
    """The log line and, if the coverage is poor, the alert. Never raises: watching a scraper must not break a search."""
    try:
        cov = coverage(hotels or [])
        log.info("PLATFORM_RUN platform=%s mode=%s ok=%s hotels=%s price=%.2f board=%.2f seconds=%.0f reason=%s", platform, mode, int(ok), cov["hotels"], cov["price"], cov["board"], seconds, reason or "-")
        why = degraded(cov) if ok else None
        if why:
            from staff_bot_v2 import alerts
            alerts.notify_platform(platform, f"{platform} ({mode}): {why}")
    except Exception:  # noqa: BLE001
        log.exception("could not record the run of %s", platform)
