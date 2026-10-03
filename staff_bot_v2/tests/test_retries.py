# -*- coding: utf-8 -*-
"""LangGraph's RetryPolicy on the nodes where a re-run is safe (document 20, section 6), and the connection that heals itself.

The point is what is NOT retried as much as what is: a spent budget must never be retried (TRA-07), and a node with a model call must not be (a re-run would
repeat the call and could stretch a turn past the inbox lease)."""
import os

import psycopg
import pytest

from staff_bot_v2 import register_flow, respond, spend, turn
from staff_bot_v2.contracts import AnswersPending as AP
from staff_bot_v2.nodes import which_pending
from staff_bot_v2.tests.test_register_flow import FULL, MESSAGE, NONE, conn, link_secret, proposal_button, reading, scene, supplier  # noqa: F401
from staff_bot_v2.tests.test_turn import bodies, route

DSN = os.environ.get("STAFF_BOT_DEV_DATABASE_URL")


class Flaky:
    """Fails `times` times with `error`, then works like the real function."""

    def __init__(self, real, error, times):
        self.real, self.error, self.times, self.calls = real, error, times, 0

    def __call__(self, *args, **kwargs):
        self.calls += 1
        if self.calls <= self.times:
            raise self.error
        return self.real(*args, **kwargs)


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch):
    """The backoff is real (0.5 s, then 1 s); tests don't wait for it."""
    monkeypatch.setattr("time.sleep", lambda seconds: None)
    monkeypatch.setattr("asyncio.sleep", _instant, raising=False)


async def _instant(seconds, *args, **kwargs):
    return None


def test_the_policy_retries_only_dropped_or_refused_database_connections_and_never_more_than_three_times():
    assert turn.DB_RETRY.max_attempts == 3
    assert turn.TRANSIENT_DB_ERRORS == (psycopg.OperationalError, psycopg.InterfaceError)
    retry_on = turn.DB_RETRY.retry_on
    assert retry_on == turn.TRANSIENT_DB_ERRORS  # not LangGraph's default, which would retry almost any exception
    for never in (spend.BudgetExceeded("cap"), ValueError("bug"), KeyError("bug"), psycopg.errors.UniqueViolation("dup")):
        assert not isinstance(never, turn.TRANSIENT_DB_ERRORS), never


def test_respond_survives_a_dropped_connection_and_writes_the_message_once(scene, monkeypatch):
    flaky = Flaky(respond.lookup_destination, psycopg.OperationalError("server closed the connection unexpectedly"), times=2)
    monkeypatch.setattr(respond, "lookup_destination", flaky)
    sent = scene.say("Hola")
    assert flaky.calls == 3 and len(sent) == 1 and "soy Voyage" in bodies(sent)[0]  # two failures, a third attempt, ONE message


def test_respond_gives_up_after_three_attempts_and_the_turn_fails_loudly(scene, monkeypatch):
    flaky = Flaky(respond.lookup_destination, psycopg.OperationalError("down"), times=99)
    monkeypatch.setattr(respond, "lookup_destination", flaky)
    with pytest.raises(psycopg.OperationalError):
        scene.say("Hola")
    assert flaky.calls == 3  # the runner's failure path (dead letter, brief message) takes over from here


def test_a_bug_is_not_retried_it_surfaces_at_once(scene, monkeypatch):
    flaky = Flaky(respond.lookup_destination, ValueError("a bug"), times=99)
    monkeypatch.setattr(respond, "lookup_destination", flaky)
    with pytest.raises(ValueError):
        scene.say("Hola")
    assert flaky.calls == 1


def test_a_spent_budget_is_never_retried(scene, monkeypatch):
    flaky = Flaky(respond.lookup_destination, spend.BudgetExceeded("daily cap"), times=99)
    monkeypatch.setattr(respond, "lookup_destination", flaky)
    with pytest.raises(spend.BudgetExceeded):
        scene.say("Hola")
    assert flaky.calls == 1


def test_confirming_survives_a_dropped_connection_and_registers_once(scene, monkeypatch):
    supplier(scene, "Mayoreo Sol")
    scene.model.will(route(1), reading(**FULL))
    proposed = scene.say(MESSAGE)
    flaky = Flaky(register_flow.handle_proposal, psycopg.OperationalError("connection reset"), times=1)
    monkeypatch.setattr(register_flow, "handle_proposal", flaky)
    confirmed = scene.say(button=proposal_button(proposed, "ok"))
    assert flaky.calls == 2 and "Listo, registré" in bodies(confirmed)[0]
    assert scene.rows("SELECT count(*) FROM operations WHERE tenant_id = %s") == [(1,)]


def test_asking_which_survives_a_dropped_connection_and_leaves_one_question(scene, monkeypatch):
    supplier(scene, "Mayoreo Sol")
    for name in ("Julián Rivas Carmona", "Marisol Ruiz Vega"):
        scene.model.will(route(1), reading(**dict(FULL, client_name=type(FULL["client_name"])(value=name, quote=name, unsure=False), price=NONE, price_basis="unknown")))
        scene.say(MESSAGE.replace("Julián Rivas Carmona", name))
    flaky = Flaky(which_pending.open_which_pending, psycopg.OperationalError("connection reset"), times=1)
    monkeypatch.setattr(which_pending, "open_which_pending", flaky)
    scene.model.will(route(answers=AP.UNSURE))
    asked = scene.say("48 mil en total")
    assert flaky.calls == 2 and "¿A cuál te refieres?" in bodies(asked)[0]
    assert scene.rows("SELECT count(*) FROM pending_questions WHERE tenant_id = %s AND status = 'open' AND data->>'kind' = 'which_pending'") == [(1,)]


def test_the_nodes_with_a_model_call_have_no_retry_policy_on_purpose():
    """A re-run would repeat the call (cost) and could stretch the turn past the inbox lease, which is derived from the calls a turn can make."""
    from langgraph.graph import StateGraph
    from staff_bot_v2.tests.test_turn import Script
    graph = turn.make_turn_graph(lambda: None, Script(), None, base_url="https://x.test")
    assert isinstance(graph, StateGraph)
    policies = {name: node.retry_policy for name, node in graph.nodes.items()}
    assert {n for n, p in policies.items() if p} == {"proposal", "ask_which", "chat_uploaded", "respond"}, policies   # chat_uploaded opens one question (idempotent by content) and calls no model


# --- the connection heals itself ---

@pytest.fixture()
def healing():
    if not DSN:
        pytest.skip("STAFF_BOT_DEV_DATABASE_URL not configured")
    from staff_bot_v2 import service
    connection = service.Connection(DSN)
    yield connection
    connection().close()


def test_a_connection_left_in_a_failed_transaction_is_rolled_back_on_the_next_use(healing):
    first = healing()
    with pytest.raises(psycopg.errors.UndefinedTable):
        first.execute("SELECT * FROM a_table_that_does_not_exist")
    assert first.info.transaction_status == psycopg.pq.TransactionStatus.INERROR
    again = healing()  # the nodes' get_conn
    assert again is first  # the same connection, healed, not a new one
    assert again.execute("SELECT 1").fetchone() == (1,)


def test_a_dropped_connection_is_opened_again_and_a_healthy_one_is_left_alone(healing):
    first = healing()
    assert healing() is first
    first.close()
    second = healing()
    assert second is not first and second.execute("SELECT 1").fetchone() == (1,)
