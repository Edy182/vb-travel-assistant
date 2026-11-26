# -*- coding: utf-8 -*-
import pytest


@pytest.fixture(autouse=True)
def portal_search_on(monkeypatch):
    """The price search is paused in production (`portal_quotes.SEARCH_PAUSED`, 2026-11-26). The tests of its tools and filters test the search itself, so it is on for them; `test_portal_search_paused.py` turns the pause back on for its own checks."""
    from staff_bot_v2 import portal_quotes
    monkeypatch.setattr(portal_quotes, "SEARCH_PAUSED", False)


@pytest.fixture(autouse=True)
def no_platform_backoff(monkeypatch):
    """The waits between tries of a platform (`portal_platforms.backoff`) are real seconds in production and would only slow the tests down; the test of the wait itself sets its own value."""
    from staff_bot_v2 import portal_platforms
    monkeypatch.setattr(portal_platforms, "BACKOFF_BASE", 0.0)
