# -*- coding: utf-8 -*-
"""Message intake: idempotency by `sid`, burst with a trailing debounce window
(no Redis), and a dead-letter queue. Slice 0, document 21, task 4.

This is PLUMBING, not the graph: it runs before any LangGraph `State` or node
exists (document 05, section 14, point 1 -- "the graph never sees audio", the
burst is joined before that). Nothing in this file imports `langgraph` or
`langchain`.

Burst, in one sentence: every new message from a salesperson pushes
`expires_at` in `pending_bursts` forward; once some time passes without new
messages, EVERYTHING accumulated in `inbox` is claimed at once. It's a
trailing debounce window (the clock resets on every message), not the fixed
window `db.py::encolar_mensaje` used (slept a fixed time from the first
message, which can split a long burst into two deliveries). Pattern verified
2026-09-28 against a third-party article on debouncing with Postgres, no
Redis.

Everything in this file uses `psycopg` (v3), not `psycopg2` (2026-09-28:
staff_bot_v2 is no longer justified by staying compatible with the old bot's
connections -- see `staff_bot_v2/dev.py`). Functions that take a `conn` from
their caller don't open their own connection, but DO assume that connection
is psycopg3.
"""
import logging
import threading
import time
from typing import Callable, Optional

import psycopg
from psycopg.types.json import Jsonb

from staff_bot_v2 import alerts, heartbeat

log = logging.getLogger(__name__)

TEXT_WINDOW_SECONDS = 4  # same values the current bot already proved out (app.py)
FILE_WINDOW_SECONDS = 12
POLL_FALLBACK_SECONDS = 5  # backup in case the Postgres notification is lost
MAX_ATTEMPTS = 3
# How long a claimed burst may stay unfinished before its process is presumed dead. Queue systems say to set it from the MAXIMUM processing time, not the average
# (Amazon SQS visibility timeout: "do not set the timeout equal to average handler latency"), and pg-boss defaults to 15 minutes, River to 1 hour.
# Ours is DERIVED: a turn makes at most 6 model calls (the router, `transcribe_document` for the images of the message and `read_material`, each with one retry for an invalid answer; 4 before
# document 34) and each call is bounded by `llm.CALL_TIMEOUT_SECONDS * (1 + llm.CALL_MAX_RETRIES)` = 60 s, so 360 s is the longest a turn can take on the model; 420 s adds the database and the file.
# (A test keeps the two in step.) Too short: a slow turn is handled twice (the outbox keys stop a double SEND, not a double model call).
# Too long: after a crash the person waits this long for an answer.
#
# Document 35 adds, per link of the message (at most `links.MAX_LINKS`): one call to the page reader (`links.CALL_TIMEOUT_SECONDS`, 60 s) and one `read_page_brand` call (60 s with its retry): 360 + 2 * 60 + 2 * 60 = 600 s on the
# slowest turn; 720 s leaves the same 120 s for the database and the files.
# 2026-10-05: the transcription of files is bounded by `llm.FILE_CALL_TIMEOUT_SECONDS * (1 + llm.FILE_CALL_MAX_RETRIES)` = 180 s per attempt, and it has two attempts: 360 s, not 120. The model's 600 s plus the links' 240 s is 840 s; 960 s with the same 120 s.
LEASE_SECONDS = 960
NOTIFY_CHANNEL = "burst_ready"
# How long a burst whose person is busy in another worker waits before this one looks again (the `enqueue` strategy of document 25). Heuristic, unmeasured: short enough that the
# person does not notice it after the other turn ends, long enough not to spin; what would replace it is the measured delay between a turn ending and the next one starting.
PERSON_BUSY_RETRY_SECONDS = 2

# A ceiling per person (security audit, 2026-10-23): without one, a registered person (or a stolen phone) can send hundreds of messages and spend the whole franchise's AI budget,
# which then answers «no disponible» to everyone in it. 30 stored messages in 10 minutes is far above a real conversation (a PDF and a few texts is about 5) and is counted in stored rows, so a
# message with several files counts once per file. HEURISTIC, unmeasured: what would replace it is the measured p99 of messages per person per 10 minutes once several franchises work.
MESSAGE_LIMIT = 30
MESSAGE_LIMIT_WINDOW_SECONDS = 600


def over_message_limit(conn, tenant_id: int, salesperson_id: int, limit: int = MESSAGE_LIMIT, window_seconds: int = MESSAGE_LIMIT_WINDOW_SECONDS) -> bool:
    """Whether this person already has `limit` messages stored in the last `window_seconds`: the webhook then drops the new one (logged, never answered), before anything is stored or read."""
    with conn.cursor() as cur:
        cur.execute(
            "SELECT count(*) FROM inbox WHERE tenant_id = %s AND vendedor_id = %s AND created_at > now() - make_interval(secs => %s)",
            (tenant_id, salesperson_id, window_seconds))
        return cur.fetchone()[0] >= limit



def receive_message(
    conn,
    tenant_id: int,
    salesperson_id: int,
    sid: Optional[str],
    text: str = "",
    source: str = "text",
    attachment: Optional[dict] = None,
    stt_confidence: Optional[float] = None,
    window_seconds: Optional[int] = None,
) -> dict:
    """Stores a message and pushes the burst window forward. Idempotent by
    `sid` (constitution, principle 4): a retry with the same `sid` neither
    duplicates the message nor resets the window again.

    Returns {"id": int|None, "already_received": bool}. `id` is None only
    when `already_received` is True AND the original message is already gone
    (rare case: it got claimed and removed from `pending_bursts` in the
    intervening instant); for the caller this means the same thing: do
    nothing else.
    """
    if window_seconds is None:
        window_seconds = FILE_WINDOW_SECONDS if attachment else TEXT_WINDOW_SECONDS

    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO inbox
                (tenant_id, vendedor_id, sid, source, text, stt_confidence, attachment)
            VALUES (%s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (tenant_id, sid) WHERE sid IS NOT NULL DO NOTHING
            RETURNING id
            """,
            (tenant_id, salesperson_id, sid, source, text, stt_confidence,
             Jsonb(attachment) if attachment else None),
        )
        row = cur.fetchone()
        if row is None:
            # Already existed: same sid, a provider retry. The window is not
            # touched -- it was already pushed the first time this message
            # arrived.
            conn.commit()
            return {"id": None, "already_received": True}
        message_id = row[0]

        # Pushes `expires_at`: this salesperson's row is created the first
        # time and updated on every following message (the `debounce_key` +
        # `scheduled_at` pattern verified 2026-09-28).
        cur.execute(
            """
            INSERT INTO pending_bursts (tenant_id, vendedor_id, expires_at)
            VALUES (%s, %s, now() + (%s || ' seconds')::interval)
            ON CONFLICT (tenant_id, vendedor_id)
            DO UPDATE SET expires_at = EXCLUDED.expires_at
            """,
            (tenant_id, salesperson_id, window_seconds),
        )
        # Instant notification, without pretending it always arrives
        # (official docs: NOTIFY is lost if nobody is listening at that
        # instant; the real backup is `claim_expired_bursts` via polling).
        cur.execute("SELECT pg_notify(%s, %s)", (NOTIFY_CHANNEL, str(salesperson_id)))

    conn.commit()
    return {"id": message_id, "already_received": False}


def claim_expired_bursts(conn) -> list[tuple[int, int]]:
    """Takes the already-expired windows, atomically (two processes cannot
    claim the same one). Returns [(tenant_id, salesperson_id), ...]."""
    with conn.cursor() as cur:
        cur.execute("""
            DELETE FROM pending_bursts
            WHERE (tenant_id, vendedor_id) IN (
                SELECT tenant_id, vendedor_id FROM pending_bursts
                WHERE expires_at <= now()
                FOR UPDATE SKIP LOCKED
            )
            RETURNING tenant_id, vendedor_id
        """)
        expired = cur.fetchall()
    conn.commit()
    return expired


def try_lock_person(conn, tenant_id: int, salesperson_id: int) -> bool:
    """One turn at a time per person, across workers (document 25, «a lock per person»; LangGraph's `enqueue` for double texting, which its open source framework leaves to the application).
    A SESSION advisory lock in its two-integer form, `(tenant, person)`: no hash, no collision between people, and none with `schema.MIGRATION_LOCK` (one bigint). It lives as long as
    the connection, so a worker that dies releases it by itself. `conn` must be dedicated and outside a transaction pooler, as the listener's `work_conn` is."""
    with conn.cursor() as cur:
        cur.execute("SELECT pg_try_advisory_lock(%s, %s)", (tenant_id, salesperson_id))
        return cur.fetchone()[0]


def unlock_person(conn, tenant_id: int, salesperson_id: int) -> None:
    with conn.cursor() as cur:
        cur.execute("SELECT pg_advisory_unlock(%s, %s)", (tenant_id, salesperson_id))


def put_burst_back(conn, tenant_id: int, salesperson_id: int, seconds: float = PERSON_BUSY_RETRY_SECONDS) -> None:
    """The person is busy in another worker: the burst we just took goes back with a short window, so the next sweep (ours or another's) tries again. The messages stay unclaimed in `inbox`.
    If the person wrote again in the meantime the row already exists and keeps the EARLIER expiry: the new message joins the batch that is claimed next."""
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO pending_bursts (tenant_id, vendedor_id, expires_at) VALUES (%s, %s, now() + (%s || ' seconds')::interval)
            ON CONFLICT (tenant_id, vendedor_id) DO UPDATE SET expires_at = LEAST(pending_bursts.expires_at, EXCLUDED.expires_at)
            """, (tenant_id, salesperson_id, seconds))
    conn.commit()


def claim_batch(conn, tenant_id: int, salesperson_id: int) -> list[dict]:
    """Takes all of that salesperson's messages nobody has claimed, in order. Same
    pattern as `db.py::reclamar_lote`, over `inbox`.

    It takes a LEASE (`claimed_at`), not the message: `processed_at` is set by `mark_processed` only
    once the turn is over. A process that dies in between leaves the message claimed and unprocessed,
    and `requeue_stale_claims` gives it back after `LEASE_SECONDS`."""
    with conn.cursor() as cur:
        cur.execute("""
            UPDATE inbox
            SET claimed_at = now()
            WHERE id IN (
                SELECT id FROM inbox
                WHERE tenant_id = %s AND vendedor_id = %s
                  AND processed_at IS NULL AND failed_at IS NULL AND claimed_at IS NULL
                ORDER BY created_at
                FOR UPDATE SKIP LOCKED
            )
            RETURNING id, sid, source, text, stt_confidence, attachment, created_at
        """, (tenant_id, salesperson_id))
        columns = [d[0] for d in cur.description]
        rows = [dict(zip(columns, row)) for row in cur.fetchall()]
    conn.commit()
    return sorted(rows, key=lambda r: r["created_at"])


def mark_processed(conn, message_ids: list[int]) -> None:
    """The turn for these messages is over (answered, or failed and answered with the brief message).
    Idempotent: a message already processed keeps its first time."""
    with conn.cursor() as cur:
        cur.execute("UPDATE inbox SET processed_at = now(), status = 'processed' WHERE id = ANY(%s) AND processed_at IS NULL",
                    (list(message_ids),))
    conn.commit()


def requeue_stale_claims(conn, lease_seconds: int = LEASE_SECONDS, max_attempts: int = MAX_ATTEMPTS) -> list[tuple[int, int]]:
    """Gives back messages whose process died: claimed more than `lease_seconds` ago and never finished.
    Each one counts an attempt; at `max_attempts` it goes to the dead-letter queue (`failed_at`, for
    manual review) instead of being retried forever, so a message that KILLS the process can't loop.
    The others get a window that is already expired, so the listener claims them on its next sweep.
    Returns [(tenant_id, salesperson_id), ...] with something requeued."""
    with conn.cursor() as cur:
        cur.execute("""
            WITH stale AS (
                SELECT id FROM inbox
                WHERE processed_at IS NULL AND failed_at IS NULL
                  AND claimed_at < now() - make_interval(secs => %(lease)s)
                FOR UPDATE SKIP LOCKED
            )
            UPDATE inbox i
            SET attempts = i.attempts + 1,
                claimed_at = NULL,
                error = 'claimed but never finished: the process handling it died or hung',
                failed_at = CASE WHEN i.attempts + 1 >= %(max)s THEN now() END,
                status = CASE WHEN i.attempts + 1 >= %(max)s THEN 'failed' ELSE i.status END
            FROM stale
            WHERE i.id = stale.id
            RETURNING i.tenant_id, i.vendedor_id, i.failed_at IS NOT NULL
        """, {"lease": lease_seconds, "max": max_attempts})
        rows = cur.fetchall()
        for tenant in sorted({tenant for tenant, _, dead in rows if dead}):
            alerts.notify("dead_letter", conn, tenant)
        requeued = sorted({(tenant, person) for tenant, person, dead in rows if not dead})
        for tenant, person in requeued:
            cur.execute(
                """
                INSERT INTO pending_bursts (tenant_id, vendedor_id, expires_at) VALUES (%s, %s, now())
                ON CONFLICT (tenant_id, vendedor_id) DO UPDATE SET expires_at = LEAST(pending_bursts.expires_at, now())
                """, (tenant, person))
    conn.commit()
    dead = sum(1 for _, _, is_dead in rows if is_dead)
    if dead:
        log.error("%d message(s) went to manual review: claimed %d times and never finished", dead, max_attempts)
    return requeued


def mark_failed(conn, message_id: int, error: str, max_attempts: int = MAX_ATTEMPTS) -> bool:
    """Dead-letter queue: adds one attempt and, past `max_attempts`, sets
    `failed_at` for manual review (it doesn't disappear, document 05). Returns whether this attempt sent the message to manual review."""
    with conn.cursor() as cur:
        cur.execute("""
            UPDATE inbox
            SET attempts = attempts + 1,
                error = %s,
                failed_at = CASE WHEN attempts + 1 >= %s THEN now() ELSE failed_at END,
                status = CASE WHEN attempts + 1 >= %s THEN 'failed' ELSE status END
            WHERE id = %s
            RETURNING failed_at IS NOT NULL
        """, (error, max_attempts, max_attempts, message_id))
        row = cur.fetchone()
    conn.commit()
    return bool(row and row[0])


def _seconds_until_next_expiry(conn, cap_seconds: int) -> float:
    """How long until the nearest pending window expires, capped at
    `cap_seconds`. Without this, after a NOTIFY that arrives right as a
    message comes in (the window hasn't expired yet), the process would go
    back to sleeping the FULL backup interval instead of waking up exactly
    when that window does expire."""
    with conn.cursor() as cur:
        cur.execute(
            "SELECT LEAST(%s, GREATEST(0, EXTRACT(EPOCH FROM (MIN(expires_at) - now())))) "
            "FROM pending_bursts",
            (cap_seconds,),
        )
        (wait,) = cur.fetchone()
    return float(wait) if wait is not None else float(cap_seconds)


def listen_and_claim(
    dsn: str,
    process_batch: Callable[[int, int, list[dict]], None],
    poll_fallback_seconds: int = POLL_FALLBACK_SECONDS,
    once: bool = False,
    ready_signal: Optional[threading.Event] = None,
    stop: Optional[threading.Event] = None,
) -> None:
    """The process that replaces the old bot's per-message `time.sleep()`.

    DEDICATED connection for listening (not from the shared pool: PgBouncer in
    transaction mode breaks LISTEN, per psycopg2's docs). Every time
    `select()` wakes up -- from a notification or from the polling backup --
    ALL already-expired windows are claimed (there can be more than one), and
    for each one, its batch is claimed and `process_batch` is called.

    `once=True` runs a single cycle and returns, for tests: without it, this
    function never returns (it's the background process). `ready_signal`, if
    passed, is set right after LISTEN is armed -- connecting and arming it
    takes a variable amount of time (measured: sometimes over 1s on Windows
    against Postgres in Docker), so a test should not guess how long to sleep
    before sending a message: it should wait on this signal. `stop`, if set,
    makes the function return after the current cycle -- without this, a test
    thread with `once=False` stays alive forever and competes to claim the
    NEXT test's messages (a real bug in the first version of this file: a
    message from an old test showed up mixed into a later test).

    Only reconnects if the connection drops (`OperationalError`: network
    loss, Postgres restarts), with a growing backoff up to 15s -- source: "the
    most common LISTEN/NOTIFY mistake in production is not reconnecting," and
    LISTEN has to be requested again from scratch because the subscription
    lives in that session and is forgotten on its own. An error that is NOT a
    connection error (a real bug in `process_batch`, for example) is left to
    propagate: reconnecting forever would hide the real error (constitution,
    "symptom vs. cause"). `once=True` also does not reconnect -- in a test, a
    connection error should fail the test, not retry silently.

    Opens two OWN connections (`listen_conn`, `work_conn`), dedicated, not a
    shared pool -- psycopg2's docs (applies the same in v3): PgBouncer in
    transaction mode breaks LISTEN. Uses `Connection.notifies()`, v3's native
    generator, instead of the manual `select()` v2 requires. Version pinned
    to `>=3.2.10`: 3.2.4 fixed notifications getting lost between LISTEN and
    the first `notifies()`, but that fix introduced a memory leak, fixed only
    as of 3.2.10.
    """
    reconnect_delay = 1.0
    RECONNECT_CAP_SECONDS = 15.0

    while True:
        if stop is not None and stop.is_set():
            return
        try:
            with psycopg.connect(dsn, autocommit=True) as listen_conn, \
                 psycopg.connect(dsn, autocommit=True) as work_conn:
                listen_conn.execute(f"LISTEN {NOTIFY_CHANNEL}")
                if ready_signal is not None:
                    ready_signal.set()
                reconnect_delay = 1.0  # the connection is healthy: reset the backoff

                while True:
                    wait = _seconds_until_next_expiry(work_conn, poll_fallback_seconds)
                    if stop is not None:
                        wait = min(wait, 0.5)  # check `stop` often, not just up to the backup interval

                    # At most ONE notification is consumed per round -- it
                    # doesn't matter how many arrived, any one of them
                    # triggers the same sweep via `claim_expired_bursts` below.
                    next(listen_conn.notifies(timeout=wait), None)
                    heartbeat.touch()                                  # the loop is alive: the external monitor is told so (document 43)

                    if stop is not None and stop.is_set():
                        return

                    requeue_stale_claims(work_conn)  # bursts whose process died come back before we claim
                    for tenant_id, salesperson_id in claim_expired_bursts(work_conn):
                        # One turn at a time per person, across workers: if another worker is in this person's turn, the burst goes back and the next person is served (document 25).
                        if not try_lock_person(work_conn, tenant_id, salesperson_id):
                            put_burst_back(work_conn, tenant_id, salesperson_id)
                            log.info("person %s/%s is busy in another worker: the burst waits", tenant_id, salesperson_id)
                            continue
                        try:
                            batch = claim_batch(work_conn, tenant_id, salesperson_id)
                            if batch:  # could be empty if another process already took it
                                process_batch(tenant_id, salesperson_id, batch)
                                # Only now is the turn over. If `process_batch` raised, the messages stay claimed
                                # and `requeue_stale_claims` hands them back after the lease (a bug is retried,
                                # counted, and after MAX_ATTEMPTS goes to manual review).
                                mark_processed(work_conn, [m["id"] for m in batch])
                        finally:
                            try:
                                unlock_person(work_conn, tenant_id, salesperson_id)
                            except psycopg.Error:   # the connection died: the server already released the lock with the session, and the original error is the one to see
                                pass

                    if once:
                        return
        except psycopg.OperationalError:
            if once:
                raise
            time.sleep(reconnect_delay)
            reconnect_delay = min(reconnect_delay * 2, RECONNECT_CAP_SECONDS)
