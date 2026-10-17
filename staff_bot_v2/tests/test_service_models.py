"""`service.model_from_env`: the variables that move the router and the query path to another model (2026-10-15, the cost sweep).

Unset is Sonnet, so removing the variable is the way back; an unknown model stops the start instead of failing at the cost line of the first real message.
"""
import pytest

from staff_bot_v2 import llm, service
from staff_bot_v2.nodes.classify_request import ROUTER_MODEL


def test_unset_or_empty_is_the_default():
    assert service.model_from_env("ROUTER_MODEL", ROUTER_MODEL, {}) == ROUTER_MODEL
    assert service.model_from_env("ROUTER_MODEL", ROUTER_MODEL, {"ROUTER_MODEL": "  "}) == ROUTER_MODEL


def test_a_priced_model_is_taken():
    assert service.model_from_env("ROUTER_MODEL", ROUTER_MODEL, {"ROUTER_MODEL": " claude-haiku-5-5 "}) == "claude-haiku-5-5"


def test_a_model_without_price_stops_the_start():
    with pytest.raises(RuntimeError, match="QUERY_MODEL"):
        service.model_from_env("QUERY_MODEL", ROUTER_MODEL, {"QUERY_MODEL": "claude-made-up-9"})


def test_the_default_model_has_a_price():
    assert ("anthropic", ROUTER_MODEL) in llm.USD_PRICE_PER_MILLION


def test_make_graph_gives_the_query_path_its_own_adapter(monkeypatch):
    seen = {}

    def fake_turn_graph(get_conn, adapter, store, **kwargs):
        seen.update(kwargs)

        class Graph:
            def compile(self, checkpointer=None):
                return "compiled"
        return Graph()

    monkeypatch.setattr("staff_bot_v2.turn.make_turn_graph", fake_turn_graph)
    router, query = object(), object()
    assert service.make_graph(None, object(), router, None, None, "https://x.test", query_adapter=query) == "compiled"
    assert seen["router_adapter"] is router and seen["query_adapter"] is query


def test_the_reminder_reader_variable_defaults_to_the_small_model_and_takes_a_priced_one():
    assert service.model_from_env("INTERPRET_REMINDER_MODEL", service.SMALL_MODEL, {}) == service.SMALL_MODEL
    assert service.model_from_env("INTERPRET_REMINDER_MODEL", service.SMALL_MODEL, {"INTERPRET_REMINDER_MODEL": "claude-haiku-5-5"}) == "claude-haiku-5-5"
    assert ("anthropic", service.SMALL_MODEL) in llm.USD_PRICE_PER_MILLION
