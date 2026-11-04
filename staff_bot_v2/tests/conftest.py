# -*- coding: utf-8 -*-
import pytest


@pytest.fixture(autouse=True)
def no_platform_backoff(monkeypatch):
    """The waits between tries of a platform (`portal_platforms.backoff`) are real seconds in production and would only slow the tests down; the test of the wait itself sets its own value."""
    from staff_bot_v2 import portal_platforms
    monkeypatch.setattr(portal_platforms, "BACKOFF_BASE", 0.0)
