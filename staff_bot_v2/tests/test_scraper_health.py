# -*- coding: utf-8 -*-
"""Scraper watching on real searches (`scraper_health`) and the wait between a platform's tries (`portal_platforms.backoff`)."""
import logging

from staff_bot_v2 import alerts, portal_platforms, scraper_health


def hotels(count, *, board=True, price=True):
    return [{"price_client": 1000.0 if price else 0, "board": "Todo Incluido" if board else ""} for _ in range(count)]


class Box:
    def __init__(self):
        self.sent = []

    def send(self, text):
        self.sent.append(text)


def test_coverage_and_verdict():
    assert scraper_health.coverage([]) == {"hotels": 0, "price": 0.0, "board": 0.0}
    assert scraper_health.degraded(scraper_health.coverage(hotels(10))) is None
    assert "plan de alimentos" in scraper_health.degraded(scraper_health.coverage(hotels(10, board=False)))
    both = scraper_health.degraded(scraper_health.coverage(hotels(10, board=False, price=False)))
    assert "precio" in both and "plan de alimentos" in both


def test_few_hotels_say_nothing_about_coverage():
    assert scraper_health.degraded(scraper_health.coverage(hotels(scraper_health.MIN_HOTELS - 1, board=False))) is None


def test_record_logs_one_line_and_alerts_once_when_the_data_is_poor(caplog):
    box = Box()
    alerts.configure(alerts.Alerts(box))
    try:
        with caplog.at_level(logging.INFO, logger="staff_bot_v2.scraper_health"):
            scraper_health.record("Travel Inn", "packages", ok=True, seconds=12, hotels=hotels(28, board=False))
            scraper_health.record("Travel Inn", "packages", ok=True, seconds=14, hotels=hotels(20, board=False))   # same problem, other counts: quiet period
        lines = [r.getMessage() for r in caplog.records if r.getMessage().startswith("PLATFORM_RUN")]
        assert len(lines) == 2 and "platform=Travel Inn" in lines[0] and "hotels=28" in lines[0] and "board=0.00" in lines[0]
        assert len(box.sent) == 1 and "plan de alimentos" in box.sent[0] and "Travel Inn" in box.sent[0]
    finally:
        alerts.configure(None)


def test_a_failed_run_is_logged_with_its_reason_and_never_alerts(caplog):
    box = Box()
    alerts.configure(alerts.Alerts(box))
    try:
        with caplog.at_level(logging.INFO, logger="staff_bot_v2.scraper_health"):
            scraper_health.record("Xiinbal", "hotels", ok=False, seconds=300, reason="empty")
        assert any("reason=empty" in r.getMessage() and "ok=0" in r.getMessage() for r in caplog.records)
        assert box.sent == []   # zero hotels is «sold out» or «broken»: counted, not alerted
    finally:
        alerts.configure(None)


def test_record_never_raises():
    scraper_health.record("Xiinbal", "hotels", ok=True, seconds=1, hotels=[None])   # a malformed row


def test_backoff_grows_with_jitter_and_is_capped(monkeypatch):
    monkeypatch.setattr(portal_platforms, "BACKOFF_BASE", 3.0)
    first = [portal_platforms.backoff(0) for _ in range(50)]
    assert all(1.5 <= x <= 3.0 for x in first) and len(set(first)) > 1
    assert all(portal_platforms.backoff(10) <= portal_platforms.BACKOFF_CAP for _ in range(20))
    assert max(portal_platforms.backoff(2) for _ in range(50)) > 3.0


def test_search_waits_between_tries_and_reports_the_empty_run(monkeypatch, caplog):
    waits = []
    monkeypatch.setattr(portal_platforms.time, "sleep", lambda s: waits.append(s))
    monkeypatch.setattr(portal_platforms, "BACKOFF_BASE", 3.0)
    request = {"mode": "hotels", "destination": "Cancún", "checkIn": "2026-12-15", "checkOut": "2026-12-20", "adults": 2, "childAges": [], "filters": {}}
    with caplog.at_level(logging.INFO, logger="staff_bot_v2.scraper_health"):
        assert portal_platforms.search("Xiinbal", request, scraper=lambda legacy: {"results": []}, seconds=60) is None
    assert len(waits) == 1 and 1.5 <= waits[0] <= 3.0   # Xiinbal has two tries: one wait between them
    assert any("reason=empty" in r.getMessage() for r in caplog.records)
