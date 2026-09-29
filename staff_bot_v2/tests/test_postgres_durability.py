# -*- coding: utf-8 -*-
"""Slice 0, task 1 (document 21): the first file in the repo that really
imports `langgraph`. Decisions and sources in
`docs/staff-bot/26-postgres-durability.md`.

Two groups of tests:
- `STRICT_MSGPACK` (the first two): don't need Postgres, always run. They
  test a real security finding (CVE-2026-28277), not a design decision of
  ours.
- The rest: need `STAFF_BOT_DEV_DATABASE_URL`, like test_schema.py and
  test_inbound.py. They test pause/resume, `delete_thread`, the dedicated
  schema attempt, and latency per durability mode -- against real Postgres,
  not assumptions about how the checkpointer behaves.
"""
import os
import subprocess
import sys
import time
from typing import TypedDict

import pytest

DSN = os.environ.get("STAFF_BOT_DEV_DATABASE_URL")
pytestmark_db = pytest.mark.skipif(not DSN, reason="STAFF_BOT_DEV_DATABASE_URL not configured")


# ---------------------------------------------------------------------------
# STRICT_MSGPACK: no Postgres, always run.
# ---------------------------------------------------------------------------

def test_strict_msgpack_blocks_reconstruction_of_an_unregistered_type():
    """CVE-2026-28277 (GHSA-g48c-2wqr-h844): by default, LangGraph's
    deserializer reconstructs ANY Python type it finds in a checkpoint --
    `importlib.import_module(module)` + `Class(**kwargs)` with the module and
    class the SAVED BYTES say, not a fixed list. If someone with write access
    to the checkpoints table puts in a module/class that does something on
    construction, it runs on its own. `LANGGRAPH_STRICT_MSGPACK=true` blocks
    it: instead of reconstructing, it returns the raw dict.

    Real test, not assumed: an instance of `_unsafe_object.UnsafeObject` is
    serialized (a dataclass, so `_msgpack_default` treats it as reconstructible
    -- jsonplus.py line 489) and deserialized twice with the same bytes:
    permissive (the library's default) DOES reconstruct it; strict does NOT.
    """
    from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer

    from staff_bot_v2.tests._unsafe_object import UnsafeObject

    permissive = JsonPlusSerializer(allowed_msgpack_modules=True)  # the library's default if STRICT isn't on
    type_tag, data = permissive.dumps_typed(UnsafeObject("original"))

    reconstructed = permissive.loads_typed((type_tag, data))
    assert isinstance(reconstructed, UnsafeObject)  # the gap: the module was imported and the class built

    strict = JsonPlusSerializer(allowed_msgpack_modules=None)  # what LANGGRAPH_STRICT_MSGPACK=true turns on
    blocked = strict.loads_typed((type_tag, data))
    assert not isinstance(blocked, UnsafeObject)  # the module was never imported nor the constructor called
    assert blocked == {"mark": "original"}  # stayed as a raw dict


def test_strict_msgpack_must_be_set_before_any_import():
    """Real gotcha, not from this project (open issue,
    langchain-ai/langgraph#7847, 2026-09-28): `STRICT_MSGPACK_ENABLED` is read
    ONCE, at module level, in `langgraph/checkpoint/serde/_msgpack.py`:
        STRICT_MSGPACK_ENABLED = os.getenv("LANGGRAPH_STRICT_MSGPACK", "false")...
    If anything in the process imports that module (directly or transitively,
    e.g. by importing `langgraph.checkpoint.postgres`) BEFORE the app sets the
    environment variable, the protection stays off for the rest of the
    process even if the variable is set afterward. That's why Railway must
    bring `LANGGRAPH_STRICT_MSGPACK=true` as the SERVICE's environment
    variable, not set inside staff_bot_v2's code (which is imported after
    other dependencies may have already touched that module).

    Tested with TWO clean subprocesses (this can't be tested in this same
    pytest process: langgraph may have already been imported by another test
    file before this one, which would poison the result).
    """
    late_code = (
        "import langgraph.checkpoint.serde._msgpack as m\n"  # import FIRST
        "import os; os.environ['LANGGRAPH_STRICT_MSGPACK'] = 'true'\n"  # variable AFTER: too late
        "print(m.STRICT_MSGPACK_ENABLED)\n"
    )
    on_time_code = (
        "import os; os.environ['LANGGRAPH_STRICT_MSGPACK'] = 'true'\n"  # variable FIRST
        "import langgraph.checkpoint.serde._msgpack as m\n"  # import AFTER: on time
        "print(m.STRICT_MSGPACK_ENABLED)\n"
    )
    r_late = subprocess.run([sys.executable, "-c", late_code], capture_output=True, text=True, timeout=30)
    r_on_time = subprocess.run([sys.executable, "-c", on_time_code], capture_output=True, text=True, timeout=30)

    assert r_late.stdout.strip() == "False", "if this is no longer False, langgraph#7847 got fixed -- review document 26"
    assert r_on_time.stdout.strip() == "True"


# ---------------------------------------------------------------------------
# With real Postgres.
# ---------------------------------------------------------------------------

class _State(TypedDict):
    text: str
    confirmed: bool


def _graph_with_subgraph_and_pause():
    from langgraph.graph import END, START, StateGraph
    from langgraph.types import interrupt

    def ask_for_confirmation(state: _State) -> dict:
        answer = interrupt({"question": "confirm", "text": state["text"]})
        return {"confirmed": answer == "yes"}

    sub = StateGraph(_State)
    sub.add_node("ask_for_confirmation", ask_for_confirmation)
    sub.add_edge(START, "ask_for_confirmation")
    sub.add_edge("ask_for_confirmation", END)
    subgraph = sub.compile()

    parent = StateGraph(_State)
    parent.add_node("confirm", subgraph)  # subgraph as a node (document 05)
    parent.add_edge(START, "confirm")
    parent.add_edge("confirm", END)
    return parent


@pytestmark_db
@pytest.mark.slow
def test_pause_inside_a_subgraph_resumes_after_a_process_restart():
    """The exact scenario from document 21's task 1: a message leaves the bot
    paused INSIDE a subgraph (e.g. `confirm_before_writing`, document 14), the
    process restarts (deploy, crash, whatever), and the salesperson's next
    message has to resume right where it left off -- without losing the
    `interrupt` nor repeating the node that already ran.

    "Process restart" is simulated with a NEW connection and a NEW compiled
    graph (nothing in Python survives), same `thread_id`: it's the closest
    thing to a different process without actually killing and starting one.
    """
    from langgraph.checkpoint.postgres import PostgresSaver
    from langgraph.types import Command

    config = {"configurable": {"thread_id": "test-pause-restart"}}
    parent = _graph_with_subgraph_and_pause()

    with PostgresSaver.from_conn_string(DSN) as saver:
        saver.setup()
        graph = parent.compile(checkpointer=saver)
        paused = graph.invoke({"text": "flight to cancun", "confirmed": False}, config)
    assert "__interrupt__" in paused, "did not stop at the subgraph's interrupt"

    # NEW connection and graph: nothing from the block above survives.
    with PostgresSaver.from_conn_string(DSN) as saver2:
        graph2 = parent.compile(checkpointer=saver2)
        resumed = graph2.invoke(Command(resume="yes"), config)
    assert resumed["confirmed"] is True
    assert "__interrupt__" not in resumed


@pytestmark_db
def test_delete_thread_deletes_only_that_thread_not_the_others():
    """`delete_thread` (official method, `BaseCheckpointSaver`) is task 1's
    "pruning method": deletes ALL of a thread's checkpoints at once. There is
    no partial pruning by age in the library (confirmed in the official docs:
    it suggests your own cron job if it's ever needed) -- that's out of slice
    0's scope, with no demonstrated need yet (constitution, principle 1)."""
    from langgraph.checkpoint.postgres import PostgresSaver

    from staff_bot_v2 import schema

    with PostgresSaver.from_conn_string(DSN) as saver:
        saver.setup()

        def _count(thread_id):
            with saver.conn.cursor() as cur:
                cur.execute("SELECT count(*) FROM checkpoints WHERE thread_id = %s", (thread_id,))
                return cur.fetchone()["count"]

        graph = _graph_with_subgraph_and_pause().compile(checkpointer=saver)
        graph.invoke({"text": "a", "confirmed": False}, {"configurable": {"thread_id": "delete-this-one"}})
        graph.invoke({"text": "b", "confirmed": False}, {"configurable": {"thread_id": "keep-this-one"}})
        assert _count("delete-this-one") > 0
        assert _count("keep-this-one") > 0

        saver.delete_thread("delete-this-one")

        assert _count("delete-this-one") == 0
        assert _count("keep-this-one") > 0  # did not take the other thread down with it


@pytestmark_db
def test_dedicated_schema_via_search_path_in_the_dsn():
    """The Python package does NOT expose a `schema=` parameter (unlike the
    JS one -- open issue langchain-ai/langgraph#7345). The only way is
    `options=-c search_path=...` in the DSN. It DOES work here because
    `PostgresSaver.from_conn_string` opens its own dedicated connection, with
    no pool involved. `[NEEDS CLARIFICATION]`, same as document 25 point 4: if
    Railway puts PgBouncer in transaction mode in front of this connection, a
    startup parameter like `options` might not arrive or might not survive a
    physical connection swap -- not verified on Railway. So, until that's
    confirmed, the decision (document 26) is to leave checkpoints in
    `public`, together with everything else: there is no demonstrated need to
    isolate them yet (constitution, principle 1). This test leaves it on
    record that the mechanism DOES exist and DOES work without a pool, for
    the day it's needed."""
    from langgraph.checkpoint.postgres import PostgresSaver

    dsn_with_schema = DSN + ("&" if "?" in DSN else "?") + "options=-c%20search_path%3Dlg_checkpoints_test%2Cpublic"

    with PostgresSaver.from_conn_string(DSN) as cleanup:
        cleanup.conn.execute("DROP SCHEMA IF EXISTS lg_checkpoints_test CASCADE")
        cleanup.conn.commit()

    with PostgresSaver.from_conn_string(dsn_with_schema) as saver:
        saver.conn.execute("CREATE SCHEMA IF NOT EXISTS lg_checkpoints_test")
        saver.conn.commit()
        saver.setup()
        graph = _graph_with_subgraph_and_pause().compile(checkpointer=saver)
        graph.invoke({"text": "x", "confirmed": False}, {"configurable": {"thread_id": "t-dedicated-schema"}})

        with saver.conn.cursor() as cur:
            # Checking whether the 'checkpoints' table exists in public isn't
            # enough -- it already does, other tests in this file left it
            # there with their own threads. What proves isolation is whether
            # THIS thread_id landed there.
            cur.execute("SELECT count(*) FROM public.checkpoints WHERE thread_id = 't-dedicated-schema'")
            in_public = cur.fetchone()["count"]
            cur.execute("SELECT count(*) FROM lg_checkpoints_test.checkpoints WHERE thread_id = 't-dedicated-schema'")
            in_dedicated = cur.fetchone()["count"]

    assert in_public == 0, "the DSN's search_path did not isolate the checkpoint tables from 'public'"
    assert in_dedicated > 0


@pytestmark_db
@pytest.mark.slow
def test_latency_per_durability_mode():
    """Measures, doesn't assume. The first run (with no simulated work in the
    nodes) gave 'async' and 'sync' practically equal -- misleading: 'async'
    only wins when the NEXT step takes long enough to overlap the checkpoint
    write with, and in production that step is almost always a model call
    (tens to hundreds of ms), not an in-memory subtraction. That's why every
    node here sleeps 80ms -- the real order of magnitude of a turn with
    Haiku, not a number made up to look nice.

    Only hard assertion: 'exit' is the fastest (it writes less). The
    'async' <= 'sync' ordering is printed so it's on record, but not enforced
    with an assert: with only 15 turns per mode, Docker noise on Windows can
    flip some run, and this test isn't worth making flaky over that -- the
    number is meant to decide with Edgar, not to block CI.
    """
    from langgraph.checkpoint.postgres import PostgresSaver
    from langgraph.graph import END, START, StateGraph

    class _E(TypedDict):
        x: int

    def _slow_node(e):
        time.sleep(0.08)
        return {"x": e["x"] + 1}

    g = StateGraph(_E)
    g.add_node("a", _slow_node)
    g.add_node("b", _slow_node)
    g.add_edge(START, "a")
    g.add_edge("a", "b")
    g.add_edge("b", END)

    N = 15
    times = {}
    with PostgresSaver.from_conn_string(DSN) as saver:
        saver.setup()
        graph = g.compile(checkpointer=saver)
        for mode in ("exit", "async", "sync"):
            t0 = time.perf_counter()
            for i in range(N):
                graph.invoke({"x": 0}, {"configurable": {"thread_id": f"t-lat-{mode}-{i}"}}, durability=mode)
            times[mode] = (time.perf_counter() - t0) / N

    print("\nlatency per turn (2 nodes, 80ms simulated each):")
    for mode, seconds in times.items():
        print(f"  {mode}: {seconds * 1000:.1f} ms")

    assert times["exit"] < times["sync"], "exit should be the cheapest mode; check if something changed in the library"
