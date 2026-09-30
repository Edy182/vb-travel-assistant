# -*- coding: utf-8 -*-
"""Pruning the checkpoints (LangGraph writes one per step and never deletes them; `PostgresSaver.prune` is NOT implemented, so the job is ours: SQL over LangGraph's
tables). Against the real PostgresSaver and the real parent graph: what must survive is the LATEST checkpoint of every thread, because the next turn reads it (the waiting
request lives there). If a LangGraph upgrade changes its tables, these tests fail before the job touches production."""
import itertools
import os

import pytest

from staff_bot_v2 import runner, service
from staff_bot_v2.contracts import AnswersPending as AP
from staff_bot_v2.storage import LocalDiskStorage
from staff_bot_v2.tests._factories import make_salesperson, make_tenant
from staff_bot_v2.tests.test_register_flow import FULL, MESSAGE, NONE, reading
from staff_bot_v2.tests.test_turn import Script, route
from staff_bot_v2.turn import make_turn_graph

DSN = os.environ.get("STAFF_BOT_DEV_DATABASE_URL")
pytestmark = pytest.mark.skipif(not DSN, reason="STAFF_BOT_DEV_DATABASE_URL not configured")
_sids = itertools.count(1)


@pytest.fixture(scope="module")
def conn():
    from staff_bot_v2.dev import prepare_test_database
    return prepare_test_database(DSN)


@pytest.fixture()
def world(conn, tmp_path):
    from langgraph.checkpoint.postgres import PostgresSaver
    with PostgresSaver.from_conn_string(DSN) as saver:
        saver.setup()
        model = Script()
        graph = make_turn_graph(lambda: conn, model, LocalDiskStorage(tmp_path / "bucket"), base_url="https://x.test").compile(checkpointer=saver)
        yield type("World", (), {"saver": saver, "graph": graph, "model": model, "conn": conn, "tenant": make_tenant(conn)})()


def say(world, person, text):
    config = {"configurable": {"thread_id": f"{world.tenant}:{person}"}}
    world.graph.invoke({"user": {"tenant_id": world.tenant, "salesperson_id": person, "name": "x", "role": "salesperson", "timezone": "America/Mexico_City"},
                        "input": {"sid": f"SMP{next(_sids)}", "text": text, "channel_source": "text", "received_at": "2026-09-29T12:00:00Z"},
                        "control": {"trace_id": "t", "errors": [], "retries": 0}}, config)
    return config


def rows(conn, table, thread):
    with conn.cursor() as cur:
        cur.execute(f"SELECT count(*) FROM {table} WHERE thread_id = %s", (thread,))
        n = cur.fetchone()[0]
    conn.commit()
    return n


def test_every_thread_keeps_only_its_latest_checkpoint_and_the_next_turn_still_works(world):
    conn = world.conn
    ana, luis = make_salesperson(conn, world.tenant), make_salesperson(conn, world.tenant)
    for person in (ana, luis):
        for _ in range(3):
            say(world, person, "Hola")
    ta, tl = f"{world.tenant}:{ana}", f"{world.tenant}:{luis}"
    before = {t: (rows(conn, "checkpoints", t), rows(conn, "checkpoint_writes", t), rows(conn, "checkpoint_blobs", t)) for t in (ta, tl)}
    assert before[ta][0] > 1 and before[tl][0] > 1  # one per step, and LangGraph never deletes them

    assert service.prune_checkpoints(conn) >= before[ta][0] + before[tl][0] - 2
    for t in (ta, tl):
        assert rows(conn, "checkpoints", t) == 1
        assert rows(conn, "checkpoint_writes", t) <= before[t][1] and rows(conn, "checkpoint_blobs", t) <= before[t][2]
    assert service.prune_checkpoints(conn) == 0  # idempotent: nothing left to delete

    say(world, ana, "Hola")  # the next turn reads the survivor...
    assert rows(conn, "checkpoints", ta) > 1 and rows(conn, "checkpoints", tl) == 1  # ...and writes again; the other thread is untouched


def test_the_state_that_lives_between_turns_survives_a_prune_and_the_bot_keeps_answering(world):
    """The waiting request is the one thing kept in the checkpoint (`request_queue`): pruning must never lose it, nor the `user` of the thread."""
    conn = world.conn
    supplier_owner = make_salesperson(conn, world.tenant)
    conn.execute("INSERT INTO suppliers (tenant_id, name, normalized_name) VALUES (%s, 'Mayoreo Sol', 'mayoreo sol')", (world.tenant,))
    conn.commit()
    world.model.will(route(1, 8), reading(**dict(FULL, price=NONE, price_basis="unknown")))  # two requests: the second waits in the state
    config = say(world, supplier_owner, MESSAGE + " Y mándame el itinerario de Marisol")
    state_before = world.graph.get_state(config).values
    assert state_before["request_queue"] and state_before["request_queue"][0]["request"] == 8

    service.prune_checkpoints(conn)
    state_after = world.graph.get_state(config).values
    assert state_after["request_queue"] == state_before["request_queue"] and state_after["user"] == state_before["user"]
    assert rows(conn, "checkpoints", f"{world.tenant}:{supplier_owner}") == 1

    world.model.will(route(answers=AP.NOT_APPLICABLE))
    say(world, supplier_owner, "no entiendo")  # a whole turn on the pruned thread (a question is open, so the router reads it)


def test_blobs_the_survivor_needs_are_kept_and_the_ones_it_no_longer_references_go(world):
    conn = world.conn
    person = make_salesperson(conn, world.tenant)
    for _ in range(4):
        config = say(world, person, "Hola")
    thread = f"{world.tenant}:{person}"
    blobs_before = rows(conn, "checkpoint_blobs", thread)
    service.prune_checkpoints(conn)
    blobs_after = rows(conn, "checkpoint_blobs", thread)
    assert 0 < blobs_after < blobs_before  # old versions of the channels are gone, the survivor's are not
    assert world.graph.get_state(config).values["user"]["salesperson_id"] == person  # still readable: nothing it needs was deleted


def test_pruning_an_empty_database_does_nothing(world, conn):
    with conn.cursor() as cur:
        cur.execute("DELETE FROM checkpoint_writes")
        cur.execute("DELETE FROM checkpoint_blobs")
        cur.execute("DELETE FROM checkpoints")
    conn.commit()
    assert service.prune_checkpoints(conn) == 0


# --- when it runs ---

def pruner(every=100.0, fail=False):
    now, calls = [0.0], []

    def prune(_conn):
        calls.append(now[0])
        if fail:
            raise RuntimeError("the database said no")
        return 7

    return service.Pruner(lambda: None, every=every, clock=lambda: now[0], prune=prune), calls, now


def test_the_pruner_runs_on_the_first_call_and_then_at_most_once_per_interval():
    p, calls, now = pruner()
    assert p.maybe() == 7 and len(calls) == 1          # the first message after a start
    now[0] = 99.0
    assert p.maybe() is None and len(calls) == 1       # not again inside the interval
    now[0] = 100.0
    assert p.maybe() == 7 and len(calls) == 2          # and again once it has passed


def test_a_failing_prune_is_not_retried_on_every_message():
    p, calls, now = pruner(fail=True)
    with pytest.raises(RuntimeError):
        p.maybe()
    now[0] = 1.0
    assert p.maybe() is None and len(calls) == 1       # the next interval, not the next message


def test_housekeeping_that_fails_never_stops_the_turn(monkeypatch):
    ran = []
    monkeypatch.setattr(runner, "run_turn", lambda *a, **k: ran.append("turn"))

    def broken():
        raise RuntimeError("housekeeping broke")

    runner.make_process_batch(lambda: None, None, fetch=None, between_turns=broken)(1, 2, [])
    assert ran == ["turn"]


def test_housekeeping_runs_before_each_turn_in_order(monkeypatch):
    order = []
    monkeypatch.setattr(runner, "run_turn", lambda *a, **k: order.append("turn"))
    process = runner.make_process_batch(lambda: None, None, fetch=None, between_turns=lambda: order.append("prune"))
    process(1, 2, [])
    process(1, 2, [])
    assert order == ["prune", "turn", "prune", "turn"]
