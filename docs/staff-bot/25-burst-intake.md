# Intake: idempotency, burst and dead-letter queue (2026-09-28)

Document 21, slice 0, task 4. This is plumbing: it runs before any LangGraph `State` exists (document 05,
section 14, point 1). Code in `staff_bot_v2/inbound.py`. Decisions marked as proposed were resolved by
Claude on Edgar's delegation; they can be reverted.

## What it does, in one sentence
Every new message from a salesperson is stored in `inbox` (idempotent by `sid`) and pushes `expires_at` in
`pending_bursts` forward. Once a while passes without new messages from that salesperson, everything accumulated
gets claimed at once, in order.

## Why it isn't the old bot's fixed window
`db.py::encolar_mensaje` + the webhook (`app.py`) store the message and sleep a fixed time (4s text, 12s
file) **from when that message arrived**, not from the last one in the burst. A third-party guide on this
problem (discussions from real WhatsApp bot projects) points at exactly that failure: a fixed window can
split a long burst into two deliveries, because the clock doesn't reset with every new message. The
recommended practice is a trailing debounce window: every new message resets the wait.

## The mechanism, with its sources
1. **No Redis.** A specific third-party article ("Debounce messages in queueing systems: how to do it with
   Postgres", Inngest) describes this same problem solved with Postgres alone, and another source confirms that at
   our scale (far below a thousand jobs per minute) `FOR UPDATE SKIP LOCKED` performs almost the same as
   Redis. There is no Redis in the project today; adding it here would have been new infrastructure with no
   demonstrated need (constitution, principle 1).
2. **`expires_at` pushed, not recomputed.** That same Inngest article describes the exact pattern: a row with
   `scheduled_at`, and every new event does `UPDATE ... SET scheduled_at = now() + interval` instead of creating a
   new row, with a unique index guaranteeing a single pending window per key. `pending_bursts` is
   that pattern, with `(tenant_id, vendedor_id)` as the key.
3. **Instant notification with a backup, not just polling.** PostgreSQL's `NOTIFY`/`LISTEN` wakes the process
   immediately; PostgreSQL's official docs explicitly say it is **not a reliable mechanism**: if
   nobody is listening at the exact instant, the notification is lost forever. That's why `listen_and_claim` also
   recomputes, every round, how long until the nearest pending window and uses that as the wait timeout
   (cap: `poll_fallback_seconds`, 5 s by default) -- the real backup that guarantees nothing goes
   unprocessed, not decoration.
4. **Dedicated connection for listening.** `psycopg2`'s docs warn that PgBouncer in transaction mode
   breaks `LISTEN`; that's why `listen_and_claim` opens its own connection for that, separate from the shared
   pool. **Confirmed on 2026-09-28** (real variables of the Postgres service on Railway, not
   general docs): there's no PgBouncer. `DATABASE_URL` points straight at `postgres.railway.internal:5432`
   (standard port, no pooler) and there's no `DATABASE_UNPOOLED_URL` -- the one Railway adds when there is
   pooling. It didn't apply anyway: this connection is its own and dedicated, never from the shared pool.
5. **Reconnection with growing delay, up to 15 s.** A third-party source on this same problem in
   production puts it this way: "the most common LISTEN/NOTIFY error in production is not reconnecting," because the
   subscription lives in the session and a dropped connection forgets it; `LISTEN` has to be requested again from scratch, not
   just the connection reopened. An error that isn't a connection error (a real bug) is left to propagate, so as not to hide the
   real cause behind an infinite retry.
6. **`psycopg` v3 across all of `staff_bot_v2`, not just `listen_and_claim`** (verified 2026-09-28, quote from
   the official docs: "polling with SELECT 1 is out of fashion"). v3 brings `Connection.notifies(timeout=...)`,
   a native generator, instead of setting up `select()` and draining `conn.notifies` by hand. Pinned at `>=3.2.10`:
   3.2.4 fixed notifications arriving between `LISTEN` and the first `notifies()` getting lost, but that fix
   introduced a memory leak, only fixed by 3.2.10 (both confirmed in `psycopg`'s own repository).
   Decision revised 2026-09-28: the first version left `schema.py`/`dev.py`/the rest of this
   file on `psycopg2` "because it shares `db.py`'s connection pool, as long as the old bot is still alive" -- that
   reason stopped applying (Edgar: "I don't care about the old bot, act like it doesn't exist"). `staff_bot_v2` no longer
   borrows connections from `db.py`'s `pool` anywhere: `staff_bot_v2/dev.py` opens its own
   psycopg3 connection for everything except a single call to `db.init_db()`, which stays not for compatibility with the old
   bot, but because that function creates `tenants`/`vendedores` -- franchise identity and billing
   (document 19, scope), a table the new bot also needs and that already exists. That `db.py` pool gets
   closed as soon as it's used; it isn't kept.

## Dead-letter queue
`mark_failed` adds one attempt per message and, on reaching `MAX_ATTEMPTS` (3, same criterion as the rest of the
design), sets `failed_at` for manual review. It doesn't retry on its own nor disappear (document 05, error
strategy).

## What the Postgres test left as a lesson, applied here
Building this turned up three real bugs, none of them in the design:
1. **`db.py::init_db()` wasn't safe to run twice** against a database already migrated to the new schema (an
   `ALTER` from an old migration blows up if the table it touches already changed shape). Fixed in `db.py` (PR
   #217) and `staff_bot_v2/dev.py::prepare_test_database` now resets the whole schema every time it's
   called, so local tests are repeatable with no manual steps.
2. **A listener thread from a previous test was still alive and competed for the next test's messages**,
   because `listen_and_claim` had no way to stop. The `stop` parameter was added.
3. **The first version didn't reconnect if the connection dropped**, and it woke up on the notification but could go back to
   sleeping the full backup interval instead of the pending window (measured with real timings, not assumed). The
   `listen_and_claim` tests really kill a connection with `pg_terminate_backend` from another session, not
   just check that the code "looks" resilient.

## Where it comes from
Official: PostgreSQL's `NOTIFY`/`LISTEN` (official docs), the official docs of `psycopg` v3
(`Connection.notifies()`) and of `psycopg2` (manual `select()` gotchas). Third parties: the trailing-window pattern,
the Inngest article on debouncing with Postgres, and the guide on reconnecting LISTEN/NOTIFY in production.
My own judgment: the window values (4s/12s, inherited from the current bot, already proven in production),
`MAX_ATTEMPTS=3`, the polling backup at 5s, and the reconnect cap at 15s.

**Verified 2026-09-28** (no longer pending): point 4, there's no PgBouncer in this project's Railway
Postgres.

## Built: the turn runner (2026-09-29, `staff_bot_v2/runner.py`)
What sits between `listen_and_claim` and the graph. `make_process_batch(...)` is the `process_batch` the listener calls
for every claimed burst; `run_turn` does the work. 16 tests against a real Postgres, the real intake and the real graph
with a checkpointer; every mutation of the runner (11) is caught.
- **One turn per burst:** texts joined in order, files as a list, the last button tapped, `audio` if any message was
  audio, the lowest speech-to-text confidence. The turn's key is the `sid` of the FIRST message, so a replayed burst
  writes the same outbox keys and nothing is sent twice.
- **The user comes from the database:** `load_user` reads the name, the role (owner or salesperson) and the franchise's
  time zone for the (franchise, salesperson) pair the burst was claimed for; a mismatched pair is an error.
- **Files:** a `fetch(attachment)` function given by the caller returns the bytes; the runner writes them to a
  temporary folder (name sanitised, so a hostile file name can't leave it), puts the path in `InputFile.path`, and
  deletes the folder when the turn ends, also when it fails. How Twilio serves media is not the runner's business.
- **Convention the webhook must follow:** `inbox.attachment` is either `{"button": {"id", "label"}}` for a tap, or
  `{"url", "mime", "name"}` for a file. Nothing decided this before.
- **Failure (TRA-03):** an unexpected exception is logged with its trace, each message of the burst gets one more
  attempt in the dead-letter queue (after three, `failed_at` for manual review), and the person gets ONE short message
  ("algo falló"), once even if the burst is replayed. It never retries on its own. `KeyboardInterrupt` isn't caught.
  The alert to the owner when it happens while writing waits for a write path to exist.
- **What lives between turns:** the graph thread is `tenant:salesperson`; with a checkpointer, the second request
  waiting from a message survives to the next turn (proved: the "Sí, sigue" tap hands it on, with no model call) and
  one salesperson's queue is never another's.
- **The gap declared here earlier is closed (see "Built: the lease" below).**
- **Built afterwards (document 33):** the webhook that calls `receive_message` and validates Twilio's signature, the Twilio
  media download, the Postgres checkpointer wiring and the service. Not deployed.

## Built: the lease, so a burst is never lost when its process dies (2026-09-29, `inbound.py`)
The first version of `claim_batch` marked messages processed at the moment it claimed them, so a process killed between
the claim and the answer lost that burst with no trace: an exception was handled by the runner, a kill was not.
- **`claim_batch` takes a lease** (`inbox.claimed_at`) and no longer sets `processed_at`. **`mark_processed`** does, and
  `listen_and_claim` calls it only after `process_batch` returned (the runner has then answered, or failed and sent its
  brief message). Idempotent.
- **`requeue_stale_claims`** runs on every listener cycle: a message claimed more than `LEASE_SECONDS` (**300 since 2026-09-29, derived; it was 120, a proposal
  with no source: a turn is a few model calls) ago and never finished goes back, with an attempt counted and a window
  that is already expired, so the listener claims it on its next sweep with no new message from the person. At
  `MAX_ATTEMPTS` (3) it goes to the dead-letter queue (`failed_at`, logged as an error) instead of looping: a message that
  KILLS the process every time can't be retried forever.
- **Proved** with the real listener: `process_batch` raising (which stops the listener the way a kill does) leaves the
  burst claimed and unprocessed; a later listener handles it. 10 tests; 10 mutations caught (mark processed at claim,
  attempts not counted, no dead-letter, no window for the requeued, no `mark_processed`, no sweep, a lease that never
  expires, claiming what is already claimed, marking processed twice, requeueing what is already processed).
- **Trade-off, stated:** the lease can hand a SLOW turn to a second process while the first still runs. The outbox keys
  stop a double SEND, not a double model call. Too short a lease costs money, too long makes the person wait after a crash.
- **Still open:** a burst that reaches manual review after crashes gets no message to the person (the graph never
  answered); it shows in the failed queue and the error log only.

### Proposal (2026-10-04), built 2026-10-16: a lock per person before running more than one worker

**What the code does today (read, not run):** claiming is safe with several workers: the expired bursts (`claim_expired_bursts`: `DELETE ... FOR UPDATE SKIP LOCKED`), each person's batch (`claim_batch`), the outbox (`claim_outbound_batch`) and the clock's notices (`notify.tick`) all use `SKIP LOCKED`, and a dead process's messages come back after `LEASE_SECONDS` (720). **What is not safe:** nothing stops two workers from running two turns of the SAME person at once. The window of a text burst is 4 seconds (`TEXT_WINDOW_SECONDS`) and a turn lasts longer, so a second message that arrives during a turn becomes a burst that a second worker would claim and run in parallel, on the same checkpointer thread `tenant:person`. With one worker, which processes one burst at a time (`listen_and_claim` runs `process_batch` in its only thread), nothing shows. That is also the throughput limit: with the cost figures of CLAUDE.md (about 0.2 to 0.6 messages per second at 300 franchises) and a turn of roughly 5 to 15 seconds (my estimate from the latencies seen in the scenarios), between 1 and 9 workers would be busy on average; at 20 franchises one is enough, with queues at the peaks.
**Practice, pages opened:** this is «one message at a time per key, in parallel across keys». [Amazon SQS FIFO, message group ID](https://docs.aws.amazon.com/AWSSimpleQueueService/latest/SQSDeveloperGuide/using-messagegroupid-property.html): «messages within the same message group are always processed one at a time, in strict order, ensuring that no two messages from the same group are processed simultaneously». [LangGraph, double texting](https://docs.langchain.com/langsmith/double-texting) names the problem (a second run on a thread before the first ends), offers `enqueue` (the default: the new input waits and runs after), `reject`, `interrupt` and `rollback`, and says it is a feature of LangSmith Deployment, «not available in the LangGraph open source framework»: we run the open source one, so the application has to do it. [PostgreSQL, advisory locks](https://www.postgresql.org/docs/current/explicit-locking.html): application-defined locks «automatically cleaned up by the server at the end of the session», faster than a table flag and without bloat; the transaction-level ones are released at the end of the transaction (wrong for a turn of 15 seconds with model calls: a long transaction), the session-level ones stay until released or the session ends; the shared lock memory must not be exhausted.
**Proposed design (the `enqueue` strategy):** the worker takes `pg_try_advisory_lock(tenant_id, salesperson_id)` (the two-integer form: no hash, no collision between people) on its dedicated work connection before `claim_batch`, releases it after `mark_processed` (in a `finally`), and if the lock is not obtained it puts the person's burst back with `expires_at = now() + a few seconds` and goes on with the next person. A session lock dies with the connection, so a crashed worker releases it by itself. Our connections are dedicated, not pooled in transaction mode, which is what session locks need. **Verified on 2026-10-04 (dev database, real `inbound.py` functions, two workers as two threads with their own connections; the simulator is `evals/staff_v2/sim_two_workers_one_person.py`):**
- **The problem is real.** One person, two messages 3 seconds apart, a turn of 5 seconds, no lock: the two turns OVERLAP (worker B 1.4 to 6.4 s, worker A 4.4 to 9.4 s, both on the same person).
- **The lock solves it.** With `pg_try_advisory_lock(tenant, person)`: no overlap; the second worker found the lock busy twice and put the burst back (`expires_at = now() + 1 second`), and the second message was processed right after the first (22.7 s, then 23.0 s), 2 of 2 messages processed, in order.
- **Key spaces:** the two-integer form `(tenant, person)` does not collide with `MIGRATION_LOCK` (the single bigint 911002): while it was held, `(0, 911002)`, `(911002, 0)` and `(1, 1)` were free, and the same bigint was not.
- **A crash releases it:** after terminating the holder's session (`pg_terminate_backend`), the other connection got the lock.
- **The clock is safe with several workers:** the four generators (`generate_payment_notices`, `generate_trip_notices`, `generate_followups`, `generate_draft_notices`) insert with `ON CONFLICT (tenant_id, idempotency_key) DO NOTHING` over a unique index, and the key carries kind, operation, date, stage and person. Two clocks do the same work twice and create nothing twice.
**Found while verifying (not proposed before):**
- **Scale by processes, not threads.** `service.Connection` is ONE connection per process ("the worker runs one turn at a time"): putting two turns on threads of one process would share it. More capacity means more replicas, each with the lock.
- **The checkpoint pruner assumes it never overlaps a turn** (its own docstring: «called between turns, in the worker's own thread»). With replicas another worker's turn may be running. Reading the SQL, it deletes only what is older than each thread's NEWEST root checkpoint, and keeps a subgraph checkpoint newer than it, so an in-flight turn should not lose its latest state; this is NOT proven (no test with a turn and a prune at the same time). Proposal: prune only threads idle for a while (heuristic, for example an hour; what would replace it is the longest turn measured), and one pruner at a time under its own advisory lock.
- **An old gap, unrelated to replicas:** `claim_expired_bursts` deletes the burst row and commits BEFORE `claim_batch` claims the messages. A worker that dies in between leaves messages nobody claimed and no burst row: they wait until the person writes again (the next burst claims all the unclaimed ones, in order). `requeue_stale_claims` only gives back messages already claimed. Small window, but it exists today with one worker.
**Decision:** not built yet. **Trigger to build it (heuristic, unmeasured; Edgar asked for it to be written down, 2026-10-04):** the FIRST of (a) about 10 franchises with real daily use, (b) the 95th percentile of the delay between a person's message and the bot's first reply (`inbox.created_at` to the first `outbox.created_at` of that turn) above about 20 seconds over a week, (c) the day a second worker replica is going to be started: the lock is a prerequisite of (c), never optional. Why those numbers: one worker handles one turn at a time and a turn takes roughly 5 to 15 seconds (an estimate), so with about 20 franchises it is already busy 20% to 60% of the time and the peaks queue; 10 leaves a margin to build it with tests. What would replace the numbers: the real delay measured with the first franchises. **Who remembers:** the memory note `project_worker_lock_trigger` of the assistant (read at the start of every session) and this paragraph; nothing fires by itself, so check the franchise count whenever a new one is onboarded.

**Built (2026-10-16, `inbound.py`, `service.py`; Edgar asked for it, branch `feature/concurrent-turns`).** The design above, as written, in processes and not in threads (the finding «scale by processes» stands: `service.Connection`, the checkpointer and the pruner are one per process).
- `listen_and_claim` takes `try_lock_person(tenant, person)` (session lock, two-integer form) after `claim_expired_bursts` and before `claim_batch`; if it is busy, `put_burst_back` re-inserts the burst with a window of `PERSON_BUSY_RETRY_SECONDS` (2 s, heuristic, unmeasured; what would replace it is the measured gap between a turn ending and the next one starting) and the loop goes on with the next person. The lock is released in a `finally` after `mark_processed`. With ONE worker nothing changes: it never finds its own person busy.
- It also closes a hole the lease left: a slow turn handed to a second worker after `LEASE_SECONDS` can no longer overlap the first (the second waits for the lock, and `claim_batch` only takes what is not yet processed).
- The daily maintenance (`make_maintenance`, which includes the checkpoint pruner) runs one worker at a time under its own lock `PRUNE_LOCK` (911_003); the other skips that day's run. NOT done: pruning only threads idle for a while. Reading the SQL, it deletes only what is older than each thread's newest root checkpoint, and an in-flight turn's checkpoints are newer, so it should not hurt a running turn on another worker, but there is no test with a turn and a prune at the same time. It runs once a day; open.
- **Proved** (11 tests in `test_inbound.py` and `test_maintenance.py`, against real Postgres): one session holds a person and another is refused; another person is free; no collision with the migration lock; a terminated session releases it; a busy person's burst is put back, unclaimed and unprocessed, and handled after the other turn ends; a busy person does not hold back the next one; the listener unlocks after the turn while it keeps running; two real listeners and one person writing twice during a turn never overlap and keep the order. Mutations caught: the lock always granted (5 tests fail) and no unlock (1).
- **Still open:** the old gap (`claim_expired_bursts` deletes the burst before `claim_batch` claims; a worker that dies in between leaves the messages until the person writes again). The second replica itself is a Railway setting, not code: its cost and its measured effect on the delay are not in this document yet.

