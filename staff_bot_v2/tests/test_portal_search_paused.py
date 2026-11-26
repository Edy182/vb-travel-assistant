# -*- coding: utf-8 -*-
"""The price search at the portals is paused (2026-11-26, Edgar): the feature is in development. The tools that START a search refuse before they read anything, so no job, no link and no browser session are created; no database is needed."""
import pathlib

from staff_bot_v2 import portal_quotes
from staff_bot_v2.agent_tools import AgentTools


def _tools():
    return AgentTools.__new__(AgentTools)   # the pause answers before any state of the tools is read


def test_a_search_is_refused_while_the_pause_is_on(monkeypatch):
    monkeypatch.setattr(portal_quotes, "SEARCH_PAUSED", True)
    for mode in ("hotels", "packages", "flights"):
        assert _tools().request_portal_quote(mode, "Cancún", "2026-12-12", "2026-12-17", 2, origin="Ciudad de México") == {"error": portal_quotes.SEARCH_PAUSED_ERROR}


def test_the_fares_of_a_flight_are_refused_too_because_they_open_a_new_search(monkeypatch):
    monkeypatch.setattr(portal_quotes, "SEARCH_PAUSED", True)
    assert _tools().request_flight_fares(1) == {"error": portal_quotes.SEARCH_PAUSED_ERROR}


def test_the_refusal_tells_the_agent_to_say_it_and_not_to_improvise():
    text = portal_quotes.SEARCH_PAUSED_ERROR
    assert "paused" in text and "ONE short line" in text and "do not offer it again" in text and "state any" in text   # it says so, once, and invents no price


def test_the_code_ships_with_the_search_paused():
    """The conftest turns the pause off for the other tests, so this reads the module's own source: turning the search back on is a deliberate change (and this test changes with it)."""
    source = pathlib.Path(portal_quotes.__file__).read_text(encoding="utf-8")
    assert source.count("SEARCH_PAUSED = True") == 1
