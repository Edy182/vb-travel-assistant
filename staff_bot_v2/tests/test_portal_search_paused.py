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


def test_the_portal_tool_names_are_real_tools():
    """Guards a typo in `PORTAL_TOOL_NAMES`: a name that is not a tool would silently leave a search tool visible."""
    from staff_bot_v2 import agent_tools
    assert agent_tools.PORTAL_TOOL_NAMES <= {t["name"] for t in agent_tools.TOOLS}


def test_while_paused_the_model_is_not_shown_the_search_nor_its_tools(monkeypatch):
    """2026-11-26: the line was out of the capabilities list and the agent still offered the search, from its tool descriptions and the prompt's paragraph. A model that cannot see them cannot offer them."""
    from staff_bot_v2 import agent, agent_tools
    monkeypatch.setattr(portal_quotes, "SEARCH_PAUSED", True)
    names = {t["name"] for t in agent_tools.visible_tools()}
    assert not (names & agent_tools.PORTAL_TOOL_NAMES)
    assert {"search_operations", "propose_registration", "reminders", "send_document", "hand_off"} <= names   # everything else is still there
    prompt = agent.system_prompt()
    assert "HotelDO" not in prompt and "A SEARCH of prices" not in prompt and "request_portal_quote with what" not in prompt
    assert "<what_you_can_do>" in prompt and "Registrar cotizaciones y ventas" in prompt                       # and the list of what it does is intact


def test_with_the_search_on_the_model_sees_everything_as_before():
    """The conftest has the search on: nothing is hidden, so turning it back on needs no other change."""
    from staff_bot_v2 import agent, agent_tools
    assert agent_tools.visible_tools() is agent_tools.TOOLS
    assert "A SEARCH of prices at HotelDO" in agent.system_prompt()
    assert "16. After request_portal_quote, request_flight_fares," in agent.system_prompt()


def test_while_paused_no_name_of_a_hidden_tool_is_left_in_the_prompt(monkeypatch):
    """2026-11-26: rule 16 listed the hidden tools by name («request_portal_quote», «hoteldo_quote_link»…), a trace of the search the model could still read."""
    from staff_bot_v2 import agent, agent_tools
    monkeypatch.setattr(portal_quotes, "SEARCH_PAUSED", True)
    prompt = agent.system_prompt()
    assert not [name for name in agent_tools.PORTAL_TOOL_NAMES if name in prompt]
    assert "hoteldo" not in prompt.lower() and "portal_quote" not in prompt
    assert "16. After send_document, " in prompt   # the rule is still there, without the hidden names


def test_while_paused_the_history_does_not_go_back_before_the_pause(monkeypatch):
    """The model reads the bot's own earlier answers; the ones from before the pause offered the search and the model copied them."""
    from datetime import timedelta
    from staff_bot_v2 import agent
    monkeypatch.setattr(portal_quotes, "SEARCH_PAUSED", True)
    cut = agent.HISTORY_NOT_BEFORE_WHILE_PAUSED
    assert agent.history_start(cut + timedelta(hours=1)) == cut                                              # the usual 12 hours would reach before the cut: it stops at the cut
    later = cut + timedelta(hours=20)
    assert agent.history_start(later) == later - timedelta(hours=agent.HISTORY_HOURS)                      # long after it, the usual window


def test_with_the_search_on_the_history_window_is_the_usual_one():
    from datetime import datetime, timedelta, timezone
    from staff_bot_v2 import agent
    now = datetime(2026, 11, 26, 22, 0, tzinfo=timezone.utc)
    assert agent.history_start(now) == now - timedelta(hours=agent.HISTORY_HOURS)
