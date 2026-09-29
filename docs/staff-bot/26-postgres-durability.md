# Postgres durability: checkpointer, security and latency (2026-09-28)

Document 21, slice 0, task 1. First file in the repo that really imports `langgraph`
(`staff_bot_v2/tests/test_postgres_durability.py`). Decisions marked as proposed
were resolved by Claude on Edgar's delegation; they can be reverted.

## What needed deciding
Task 1 asked for four things against real Postgres: pausing inside a subgraph and resuming
after restarting the process, measuring latency per durability mode, trying a dedicated `search_path`
and trying `LANGGRAPH_STRICT_MSGPACK`. All four were tested against the Docker Postgres,
not just read from the docs.

## Security finding (not a design decision of ours)
`LANGGRAPH_STRICT_MSGPACK` isn't a tuning knob: it's the mitigation for a real
vulnerability, [CVE-2026-28277 / GHSA-g48c-2wqr-h844](https://github.com/langchain-ai/langgraph/security/advisories/GHSA-g48c-2wqr-h844).
By default, LangGraph's checkpoint deserializer reconstructs **any** Python type
it finds in the saved bytes: `importlib.import_module(module)` followed by
`Class(**kwargs)`, with the module and class the data says, not a fixed list of expected
types (confirmed by reading `jsonplus.py` from the installed version, line 489 onward).
Anyone with write access to the `checkpoints` table can make the process import
and build whatever they want.

- **Fixed in LangGraph 1.0.10.** The protection **doesn't turn itself on** even in the fixed
  version: you have to set `LANGGRAPH_STRICT_MSGPACK=true` (or pass an explicit `allowed_msgpack_modules`).
  Tested in this repo (`test_strict_msgpack_blocks_reconstruction_of_an_unregistered_type`):
  with the flag off, a test class really does get reconstructed; with the flag on,
  the deserializer returns the raw dict and never imports the module.
- **Real gotcha, still unfixed** ([issue #7847](https://github.com/langchain-ai/langgraph/issues/7847),
  open as of 2026-09-28): the flag is read **only once, at module level**, in
  `langgraph/checkpoint/serde/_msgpack.py` (`STRICT_MSGPACK_ENABLED = os.getenv(...)`, verified
  by reading the installed file). If anything in the process imports that module -- directly or
  transitively, for example by importing `langgraph.checkpoint.postgres` -- before the app
  sets the variable, the protection stays off for the rest of the process even if the variable gets
  set afterward. Tested with two clean subprocesses
  (`test_strict_msgpack_must_be_set_before_any_import`): import-before-variable gives
  `False`; variable-before-import gives `True`.
  **Practical consequence:** `LANGGRAPH_STRICT_MSGPACK=true` goes as an environment variable of the
  **service on Railway**, not set inside `staff_bot_v2`'s code -- by the time the app's code
  gets imported, another dependency may already have touched that module first.

## Pause inside a subgraph, resume after "restarting" the process
Tested (`test_pause_inside_a_subgraph_resumes_after_a_process_restart`): a subgraph
compiled as a node of the parent graph, with an `interrupt()` inside (the pattern of
`confirm_before_writing`, document 14). It's invoked, pauses, the connection is closed and the
graph object is thrown away. With a connection and a graph compiled **from scratch** (the closest thing to
a different process without actually killing one) and the same `thread_id`, `Command(resume=...)`
picks up exactly where it left off, inside the subgraph. It works because the state lives in
Postgres per `thread_id`, not in the process's memory -- it's the guarantee that needed confirming,
not just assuming.

## Durability mode
Three official modes: `exit` (only writes when leaving the graph -- by error, by completion, or
by an `interrupt`), `async` (writes in parallel with the next step), `sync` (writes before
continuing). Measured with real Postgres, 15 turns per mode, two nodes per turn:

| Mode | Instant nodes | Nodes with 80ms simulated (real order of magnitude of a Haiku call) |
|---|---|---|
| `exit` | 49.6 ms/turn | 211.3 ms/turn |
| `async` | 326.7 ms/turn | 323.8 ms/turn |
| `sync` | 327.8 ms/turn | 486.9 ms/turn |

The first run (instant nodes) gave `async` and `sync` practically equal -- **misleading**:
`async` only wins when the next step takes long enough to overlap the checkpoint write with,
and without that work there's nothing to overlap. With 80ms simulated per node (a real model call,
not an in-memory subtraction) the real difference shows: `async` saves ~163ms/turn over `sync`.

**Decision (proposed):** `durability="async"` by default on every node -- it's the officially documented
production default and here it measures cheap against `sync`. `exit` is reserved
for read-only nodes with no risk if lost (e.g. `query`, document 07): there's nothing
to lose if the process dies midway through a query. `sync` isn't used in slice 0: there's no
node yet whose cost of losing an intermediate step (not the whole turn, one step) justifies
paying double the latency over `async` -- revisited if some money node (confirming a payment,
for example) asks for it with data, not out of generic caution.

## Dedicated `search_path`: it works, but isn't used yet
The **Python** package doesn't expose a `schema=` parameter like the JS one (open issue,
[langchain-ai/langgraph#7345](https://github.com/langchain-ai/langgraph/issues/7345)). The only
way is `options=-c search_path=...` in the DSN. Tested
(`test_dedicated_schema_via_search_path_in_the_dsn`): it works cleanly -- the checkpoint tables
end up only in the dedicated schema, nothing leaks into `public`.

It works **because `PostgresSaver.from_conn_string` opens its own dedicated connection, with no pool**.
**Confirmed 2026-09-28** (same point as document 25, already closed): there's no PgBouncer in this
project's Railway Postgres (`DATABASE_URL` points straight at `postgres.railway.internal:5432`,
with no `DATABASE_UNPOOLED_URL`), so the risk that motivated waiting doesn't exist. Even so, **the decision
doesn't change**: checkpoints stay in `public`, together with everything else. There's no demonstrated
need to isolate them (constitution, principle 1) -- before it was "we don't do it because we don't know if it's
safe," now it's "we don't do it because it isn't needed." The test (`test_dedicated_schema_via_search_path_in_the_dsn`)
stays for the day it is needed, and with Railway confirmed to have no PgBouncer, on that day `options=` in the
DSN is enough -- nothing else would need resolving first.

## Pruning method
`delete_thread(thread_id)` / `adelete_thread(thread_id)` (official, `BaseCheckpointSaver`): deletes
ALL of a thread's checkpoints at once. Tested
(`test_delete_thread_deletes_only_that_thread_not_the_others`): deletes the requested thread and touches no others.
There's no partial pruning by age in the library -- the official docs suggest a cron job of your own
if it's ever needed. Out of slice 0: no demonstrated need yet
(constitution, principle 1); revisited if the checkpoint table's size becomes a
measured problem, not before.

## Versions
`langgraph>=1.0.10` (floor of the CVE fix, tested with 1.2.12),
`langgraph-checkpoint-postgres>=3.0.0` (tested with 3.1.2).

## Where it comes from
Official: GitHub's security advisory (CVE-2026-28277), the installed source code of
`langgraph-checkpoint` (`jsonplus.py`, `_msgpack.py` -- read directly, not just the docs),
LangGraph's docs on durability modes and checkpointers, and `langgraph-checkpoint`'s README.
Third parties: open issue #7847 (the import-order gotcha) and open issue #7345
(missing `schema=` in the Python package), both from `langchain-ai/langgraph`.
My own judgment: which durability mode to use by default, the 80ms simulated per node in the benchmark,
and the decision not to isolate the schema yet.

**Verified 2026-09-28** (no longer pending): there's no PgBouncer on Railway (same point
as document 25, already closed there).
