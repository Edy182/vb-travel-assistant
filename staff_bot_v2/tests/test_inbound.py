# -*- coding: utf-8 -*-
"""Tests for inbound.py. Like test_schema.py, they need a real Postgres and
skip themselves without STAFF_BOT_DEV_DATABASE_URL. The last two use real
timing (windows of 1 to 2 seconds): they are the slowest in the suite, but
it's the only way to really prove the clock resets on every message."""
import os
import threading
import time

import psycopg
import pytest

from staff_bot_v2 import inbound

DSN = os.environ.get("STAFF_BOT_DEV_DATABASE_URL")
pytestmark = pytest.mark.skipif(not DSN, reason="STAFF_BOT_DEV_DATABASE_URL not configured")


@pytest.fixture(scope="module")
def conn():
    from staff_bot_v2.dev import prepare_test_database
    c = prepare_test_database(DSN)
    yield c


@pytest.fixture(scope="module")
def tenant_id(conn):
    with conn.cursor() as cur:
        cur.execute("SELECT id FROM tenants ORDER BY id LIMIT 1")
        return cur.fetchone()[0]


def _new_salesperson(conn, tenant_id, whatsapp) -> int:
    with conn.cursor() as cur:
        cur.execute(
            "INSERT INTO vendedores (tenant_id, nombre, whatsapp) VALUES (%s, 'Test salesperson', %s) RETURNING id",
            (tenant_id, whatsapp),
        )
        salesperson_id = cur.fetchone()[0]
    conn.commit()
    return salesperson_id


def test_receive_message_is_idempotent_by_sid(conn, tenant_id):
    salesperson_id = _new_salesperson(conn, tenant_id, "5211000001")
    r1 = inbound.receive_message(conn, tenant_id, salesperson_id, sid="X1", text="hi")
    r2 = inbound.receive_message(conn, tenant_id, salesperson_id, sid="X1", text="hi")  # provider retry
    assert r1["already_received"] is False and r1["id"] is not None
    assert r2["already_received"] is True and r2["id"] is None
    with conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM inbox WHERE tenant_id=%s AND vendedor_id=%s", (tenant_id, salesperson_id))
        assert cur.fetchone()[0] == 1  # not duplicated


def test_a_just_arrived_burst_is_not_claimed(conn, tenant_id):
    salesperson_id = _new_salesperson(conn, tenant_id, "5211000002")
    inbound.receive_message(conn, tenant_id, salesperson_id, sid="Y1", text="hi", window_seconds=30)
    expired = inbound.claim_expired_bursts(conn)
    assert (tenant_id, salesperson_id) not in expired


def test_claim_batch_takes_everything_in_order_and_does_not_repeat_it(conn, tenant_id):
    salesperson_id = _new_salesperson(conn, tenant_id, "5211000003")
    inbound.receive_message(conn, tenant_id, salesperson_id, sid="Z1", text="first", window_seconds=-1)
    inbound.receive_message(conn, tenant_id, salesperson_id, sid="Z2", text="second", window_seconds=-1)
    batch = inbound.claim_batch(conn, tenant_id, salesperson_id)
    assert [m["text"] for m in batch] == ["first", "second"]
    assert inbound.claim_batch(conn, tenant_id, salesperson_id) == []  # nothing left


def test_mark_failed_increments_attempts_and_marks_failed_past_the_cap(conn, tenant_id):
    salesperson_id = _new_salesperson(conn, tenant_id, "5211000004")
    r = inbound.receive_message(conn, tenant_id, salesperson_id, sid="W1", text="x", window_seconds=-1)
    message_id = r["id"]
    for _ in range(inbound.MAX_ATTEMPTS - 1):
        inbound.mark_failed(conn, message_id, "test failure")
    with conn.cursor() as cur:
        cur.execute("SELECT attempts, failed_at FROM inbox WHERE id=%s", (message_id,))
        attempts, failed_at = cur.fetchone()
    assert attempts == inbound.MAX_ATTEMPTS - 1 and failed_at is None  # not at the cap yet

    inbound.mark_failed(conn, message_id, "test failure")
    with conn.cursor() as cur:
        cur.execute("SELECT attempts, failed_at FROM inbox WHERE id=%s", (message_id,))
        attempts, failed_at = cur.fetchone()
    assert attempts == inbound.MAX_ATTEMPTS and failed_at is not None
    inbound.claim_expired_bursts(conn)  # don't leave an expired, unclaimed burst for the next test


@pytest.mark.slow
def test_listen_and_claim_processes_via_notify_not_the_backup(conn, tenant_id):
    salesperson_id = _new_salesperson(conn, tenant_id, "5211000005")
    received = []
    ready = threading.Event()
    stop = threading.Event()
    thread = threading.Thread(
        target=inbound.listen_and_claim,
        # `l: received.append(...)` also stores `v` (salesperson_id): the real
        # process serves ANY salesperson, so the test looks for its own by id
        # instead of assuming whatever arrives first is always its own (an
        # old, unclaimed burst from another test can sneak in first).
        args=(DSN, lambda t, v, l: received.append((time.perf_counter(), v, [m["text"] for m in l]))),
        kwargs={"poll_fallback_seconds": 30, "once": False, "ready_signal": ready, "stop": stop},
        daemon=True,
    )
    thread.start()
    try:
        assert ready.wait(timeout=10), "LISTEN did not arm in time"

        msg_conn = psycopg.connect(DSN)
        t_sent = time.perf_counter()
        inbound.receive_message(msg_conn, tenant_id, salesperson_id, sid="N1", text="ping", window_seconds=1)

        mine = None
        for _ in range(100):
            mine = next((r for r in received if r[1] == salesperson_id), None)
            if mine:
                break
            time.sleep(0.05)

        assert mine, "did not process this salesperson's message within 5s"
        elapsed = mine[0] - t_sent
        assert mine[2] == ["ping"]
        assert elapsed < 3, f"took {elapsed:.2f}s -- suspiciously close to the 30s backup, maybe it fell back to polling"
    finally:
        stop.set()
        thread.join(timeout=2)


@pytest.mark.slow
def test_listen_and_claim_joins_two_messages_within_the_window(conn, tenant_id):
    # The TRAILING window: the second message resets the clock and both
    # arrive together, not split into two deliveries (unlike a fixed window).
    salesperson_id = _new_salesperson(conn, tenant_id, "5211000006")
    received = []
    ready = threading.Event()
    stop = threading.Event()
    thread = threading.Thread(
        target=inbound.listen_and_claim,
        args=(DSN, lambda t, v, l: received.append((time.perf_counter(), v, [m["text"] for m in l]))),
        kwargs={"poll_fallback_seconds": 30, "once": False, "ready_signal": ready, "stop": stop},
        daemon=True,
    )
    thread.start()
    try:
        assert ready.wait(timeout=10)

        msg_conn = psycopg.connect(DSN)
        t0 = time.perf_counter()
        inbound.receive_message(msg_conn, tenant_id, salesperson_id, sid="D1", text="first", window_seconds=2)
        time.sleep(1.0)
        inbound.receive_message(msg_conn, tenant_id, salesperson_id, sid="D2", text="second", window_seconds=2)

        mine = None
        for _ in range(100):
            mine = next((r for r in received if r[1] == salesperson_id), None)
            if mine:
                break
            time.sleep(0.05)

        assert mine and mine[2] == ["first", "second"]
        assert (mine[0] - t0) > 2.5  # if it arrives sooner, it didn't wait for the second message
    finally:
        stop.set()
        thread.join(timeout=2)


@pytest.mark.slow
def test_listen_and_claim_reconnects_if_the_connection_drops(conn, tenant_id):
    # Looking resilient in the code is not enough: the connection is really
    # killed from the outside (pg_terminate_backend, simulating a network
    # drop) and it's confirmed the process starts listening again on its own,
    # without manually restarting it.
    salesperson_id = _new_salesperson(conn, tenant_id, "5211000007")
    received = []
    ready = threading.Event()
    stop = threading.Event()
    thread = threading.Thread(
        target=inbound.listen_and_claim,
        args=(DSN, lambda t, v, l: received.append((time.perf_counter(), v, [m["text"] for m in l]))),
        kwargs={"poll_fallback_seconds": 3, "once": False, "ready_signal": ready, "stop": stop},
        daemon=True,
    )
    thread.start()
    try:
        assert ready.wait(timeout=10)
        time.sleep(0.3)

        with conn.cursor() as cur:
            cur.execute(
                "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
                "WHERE state = 'idle' AND query ILIKE %s AND pid <> pg_backend_pid()",
                (f"LISTEN {inbound.NOTIFY_CHANNEL}",),
            )
            killed = cur.rowcount
        conn.commit()
        assert killed >= 1, "could not find the listening connection to kill"

        time.sleep(2.0)  # the reconnect backoff starts at 1s

        msg_conn = psycopg.connect(DSN)
        inbound.receive_message(msg_conn, tenant_id, salesperson_id, sid="R1", text="after the drop", window_seconds=1)

        mine = None
        for _ in range(100):
            mine = next((r for r in received if r[1] == salesperson_id), None)
            if mine:
                break
            time.sleep(0.1)
        assert mine, "did not reconnect or process the message after the drop"
        assert mine[2] == ["after the drop"]
    finally:
        stop.set()
        thread.join(timeout=3)


def test_two_simultaneous_deliveries_of_the_same_sid_store_one_message(conn, tenant_id):
    # TRA-01 under a race: the provider retries while the first delivery is
    # still in flight, so both inserts run at the same time on separate
    # connections. The unique key on `sid` -- not a prior SELECT -- must decide.
    salesperson_id = _new_salesperson(conn, tenant_id, "5211000010")
    barrier = threading.Barrier(2)
    results = []

    def deliver():
        c = psycopg.connect(DSN)
        try:
            barrier.wait(timeout=5)
            results.append(inbound.receive_message(c, tenant_id, salesperson_id, sid="RACE1", text="hi"))
        finally:
            c.close()

    threads = [threading.Thread(target=deliver) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=10)

    assert sorted(r["already_received"] for r in results) == [False, True]
    with conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM inbox WHERE tenant_id=%s AND vendedor_id=%s", (tenant_id, salesperson_id))
        assert cur.fetchone()[0] == 1


# --- the lease: a burst is only "processed" when its turn ended (closes the gap declared in runner.py) ---

def _row(conn, message_id):
    with conn.cursor() as cur:
        cur.execute("SELECT claimed_at IS NOT NULL, processed_at IS NOT NULL, attempts, failed_at IS NOT NULL "
                    "FROM inbox WHERE id = %s", (message_id,))
        return cur.fetchone()  # (claimed, processed, attempts, failed)


def _age_the_claim(conn, message_id, seconds=inbound.LEASE_SECONDS + 5):
    with conn.cursor() as cur:
        cur.execute("UPDATE inbox SET claimed_at = now() - make_interval(secs => %s) WHERE id = %s",
                    (seconds, message_id))
    conn.commit()


def _drain(conn):
    """The listener claims EVERY expired burst in the database, so a test that counts what it handled starts from
    nothing else waiting (earlier tests in this module leave unfinished messages on purpose)."""
    with conn.cursor() as cur:
        cur.execute("UPDATE inbox SET processed_at = now() WHERE processed_at IS NULL")
        cur.execute("DELETE FROM pending_bursts")
    conn.commit()


def _one_claimed_message(conn, tenant_id, whatsapp, sid, text="hi"):
    salesperson_id = _new_salesperson(conn, tenant_id, whatsapp)
    inbound.receive_message(conn, tenant_id, salesperson_id, sid=sid, text=text, window_seconds=-1)
    [message] = inbound.claim_batch(conn, tenant_id, salesperson_id)
    return salesperson_id, message["id"]


def test_claiming_takes_a_lease_and_does_not_mark_the_message_processed(conn, tenant_id):
    _, message_id = _one_claimed_message(conn, tenant_id, "5211000020", "L1")
    assert _row(conn, message_id) == (True, False, 0, False)


def test_mark_processed_ends_it_and_is_idempotent(conn, tenant_id):
    _, message_id = _one_claimed_message(conn, tenant_id, "5211000021", "L2")
    inbound.mark_processed(conn, [message_id])
    with conn.cursor() as cur:
        cur.execute("SELECT processed_at FROM inbox WHERE id = %s", (message_id,))
        first = cur.fetchone()[0]
    inbound.mark_processed(conn, [message_id])
    with conn.cursor() as cur:
        cur.execute("SELECT processed_at FROM inbox WHERE id = %s", (message_id,))
        assert cur.fetchone()[0] == first  # keeps its first time
    assert _row(conn, message_id)[1] is True


def test_a_fresh_claim_is_left_alone_and_nobody_else_can_claim_it(conn, tenant_id):
    salesperson_id, message_id = _one_claimed_message(conn, tenant_id, "5211000022", "L3")
    assert (tenant_id, salesperson_id) not in inbound.requeue_stale_claims(conn)
    assert inbound.claim_batch(conn, tenant_id, salesperson_id) == []
    assert _row(conn, message_id) == (True, False, 0, False)


def test_a_claim_older_than_the_lease_comes_back_with_an_attempt_counted(conn, tenant_id):
    salesperson_id, message_id = _one_claimed_message(conn, tenant_id, "5211000023", "L4", text="lost")
    _age_the_claim(conn, message_id)
    assert (tenant_id, salesperson_id) in inbound.requeue_stale_claims(conn)
    assert _row(conn, message_id) == (False, False, 1, False)
    with conn.cursor() as cur:  # and its window is already expired, so the listener claims it at once
        cur.execute("SELECT expires_at <= now() FROM pending_bursts WHERE tenant_id = %s AND vendedor_id = %s",
                    (tenant_id, salesperson_id))
        assert cur.fetchone()[0] is True
    assert [m["text"] for m in inbound.claim_batch(conn, tenant_id, salesperson_id)] == ["lost"]


def test_a_processed_message_is_never_requeued(conn, tenant_id):
    salesperson_id, message_id = _one_claimed_message(conn, tenant_id, "5211000024", "L5")
    inbound.mark_processed(conn, [message_id])
    _age_the_claim(conn, message_id)
    assert (tenant_id, salesperson_id) not in inbound.requeue_stale_claims(conn)
    assert _row(conn, message_id) == (True, True, 0, False)


def test_a_message_that_keeps_killing_its_process_goes_to_manual_review_not_a_loop(conn, tenant_id):
    salesperson_id, message_id = _one_claimed_message(conn, tenant_id, "5211000025", "L6")
    for round_number in range(1, inbound.MAX_ATTEMPTS + 1):
        _age_the_claim(conn, message_id)
        requeued = inbound.requeue_stale_claims(conn)
        if round_number < inbound.MAX_ATTEMPTS:
            assert (tenant_id, salesperson_id) in requeued
            inbound.claim_batch(conn, tenant_id, salesperson_id)  # taken again, and the process dies again
    assert _row(conn, message_id)[2:] == (inbound.MAX_ATTEMPTS, True)
    assert (tenant_id, salesperson_id) not in requeued
    assert inbound.claim_batch(conn, tenant_id, salesperson_id) == []


def test_requeueing_one_person_does_not_touch_anothers_claims(conn, tenant_id):
    stale_person, stale_id = _one_claimed_message(conn, tenant_id, "5211000026", "L7")
    other_person, other_id = _one_claimed_message(conn, tenant_id, "5211000027", "L8")
    _age_the_claim(conn, stale_id)
    inbound.requeue_stale_claims(conn)
    assert _row(conn, stale_id)[0] is False and _row(conn, other_id) == (True, False, 0, False)


def test_the_listener_marks_the_burst_processed_only_after_the_work_returned(conn, tenant_id):
    _drain(conn)
    salesperson_id = _new_salesperson(conn, tenant_id, "5211000028")
    inbound.receive_message(conn, tenant_id, salesperson_id, sid="L9", text="hi", window_seconds=-1)
    seen = []

    def process(tenant, person, batch):
        seen.append([_row(conn, m["id"]) for m in batch])  # what the row says WHILE the work runs

    inbound.listen_and_claim(DSN, process, once=True, poll_fallback_seconds=1)
    assert seen == [[(True, False, 0, False)]]  # claimed, not processed yet
    with conn.cursor() as cur:
        cur.execute("SELECT processed_at IS NOT NULL FROM inbox WHERE sid = 'L9'")
        assert cur.fetchone()[0] is True


def test_a_crash_while_working_leaves_the_burst_to_be_handled_again_by_the_next_listener(conn, tenant_id):
    """The whole point: the process dies mid-turn (here: process_batch raises, which stops the listener just as a
    kill would), nothing is lost, and a later listener finishes the job with no new message from the person."""
    _drain(conn)
    salesperson_id = _new_salesperson(conn, tenant_id, "5211000029")
    inbound.receive_message(conn, tenant_id, salesperson_id, sid="L10", text="do not lose me", window_seconds=-1)

    def dies(tenant, person, batch):
        raise RuntimeError("the process died")

    with pytest.raises(RuntimeError):
        inbound.listen_and_claim(DSN, dies, once=True, poll_fallback_seconds=1)
    with conn.cursor() as cur:
        cur.execute("SELECT id FROM inbox WHERE sid = 'L10'")
        message_id = cur.fetchone()[0]
    assert _row(conn, message_id) == (True, False, 0, False)  # claimed, unfinished, and the burst row is gone
    _age_the_claim(conn, message_id)

    handled = []
    inbound.listen_and_claim(DSN, lambda t, p, batch: handled.append([m["text"] for m in batch]), once=True,
                             poll_fallback_seconds=1)
    assert handled == [["do not lose me"]]
    assert _row(conn, message_id) == (True, True, 1, False)  # done (its second lease), one attempt counted


def test_the_lease_is_derived_from_the_longest_a_turn_can_take_not_guessed():
    """SQS: set the visibility timeout from the MAXIMUM processing time. A turn makes at most 6 model calls (router, transcription of the images, reading; 4 before document 34), each bounded by the client's timeout and retries."""
    from staff_bot_v2 import llm
    longest_turn_on_the_model = 4 * llm.CALL_TIMEOUT_SECONDS * (1 + llm.CALL_MAX_RETRIES) + 2 * llm.FILE_CALL_TIMEOUT_SECONDS * (1 + llm.FILE_CALL_MAX_RETRIES)   # the router and the reading, and the transcription of files
    assert longest_turn_on_the_model == 600
    from staff_bot_v2 import links
    longest_turn = longest_turn_on_the_model + links.MAX_LINKS * (links.CALL_TIMEOUT_SECONDS + llm.CALL_TIMEOUT_SECONDS * (1 + llm.CALL_MAX_RETRIES))   # per link: the reader, and the brand of its logo
    assert longest_turn == 840
    assert inbound.LEASE_SECONDS >= longest_turn + 120   # with room for the database and the files


# --- One turn at a time per person, across workers (document 25, «a lock per person») ---

def _other_session():
    return psycopg.connect(DSN, autocommit=True)


def test_a_person_lock_is_held_by_one_session_and_released_by_it(conn, tenant_id):
    first, second = _other_session(), _other_session()
    try:
        person = _new_salesperson(conn, tenant_id, "5211000040")
        assert inbound.try_lock_person(first, tenant_id, person) is True
        assert inbound.try_lock_person(second, tenant_id, person) is False   # the same person, another worker: busy
        assert inbound.try_lock_person(second, tenant_id, person + 1) is True   # another person: free
        inbound.unlock_person(first, tenant_id, person)
        assert inbound.try_lock_person(second, tenant_id, person) is True
    finally:
        first.close()
        second.close()


def test_a_person_lock_does_not_collide_with_the_migration_lock(conn, tenant_id):
    from staff_bot_v2 import schema
    holder, other = _other_session(), _other_session()
    try:
        holder.execute("SELECT pg_advisory_lock(%s)", (schema.MIGRATION_LOCK,))
        assert inbound.try_lock_person(other, 0, schema.MIGRATION_LOCK) is True
        assert inbound.try_lock_person(other, schema.MIGRATION_LOCK, 0) is True
    finally:
        holder.close()
        other.close()


def test_a_dead_worker_releases_its_person_lock_with_its_session(conn, tenant_id):
    holder, other = _other_session(), _other_session()
    try:
        person = _new_salesperson(conn, tenant_id, "5211000041")
        assert inbound.try_lock_person(holder, tenant_id, person) is True
        pid = holder.execute("SELECT pg_backend_pid()").fetchone()[0]
        other.execute("SELECT pg_terminate_backend(%s)", (pid,))
        deadline = time.time() + 5
        got = False
        while time.time() < deadline and not got:
            got = inbound.try_lock_person(other, tenant_id, person)
            if not got:
                time.sleep(0.1)
        assert got is True   # the server cleaned the lock up with the dead session
    finally:
        holder.close()
        other.close()


def test_a_burst_whose_person_is_busy_in_another_worker_is_put_back_and_not_processed(conn, tenant_id):
    _drain(conn)
    person = _new_salesperson(conn, tenant_id, "5211000042")
    inbound.receive_message(conn, tenant_id, person, sid="C1", text="busy", window_seconds=-1)
    other_worker = _other_session()
    try:
        assert inbound.try_lock_person(other_worker, tenant_id, person) is True
        handled = []
        inbound.listen_and_claim(DSN, lambda t, p, batch: handled.append(batch), once=True, poll_fallback_seconds=1)
        assert handled == []   # not run while the other worker is in this person's turn
        with conn.cursor() as cur:
            cur.execute("SELECT claimed_at IS NOT NULL, processed_at IS NOT NULL FROM inbox WHERE sid = 'C1'")
            assert cur.fetchone() == (False, False)   # still unclaimed: nothing is lost
            cur.execute("SELECT expires_at > now() FROM pending_bursts WHERE tenant_id = %s AND vendedor_id = %s", (tenant_id, person))
            assert cur.fetchone() == (True,)   # and the burst is back, with a short window
        inbound.unlock_person(other_worker, tenant_id, person)
        with conn.cursor() as cur:
            cur.execute("UPDATE pending_bursts SET expires_at = now() WHERE vendedor_id = %s", (person,))
        conn.commit()
        inbound.listen_and_claim(DSN, lambda t, p, batch: handled.append([m["text"] for m in batch]), once=True, poll_fallback_seconds=1)
        assert handled == [["busy"]]   # once the other turn is over it is handled
    finally:
        other_worker.close()


def test_a_busy_person_does_not_hold_back_the_next_one(conn, tenant_id):
    _drain(conn)
    busy, free = _new_salesperson(conn, tenant_id, "5211000043"), _new_salesperson(conn, tenant_id, "5211000044")
    inbound.receive_message(conn, tenant_id, busy, sid="C2", text="busy", window_seconds=-1)
    inbound.receive_message(conn, tenant_id, free, sid="C3", text="free", window_seconds=-1)
    other_worker = _other_session()
    try:
        assert inbound.try_lock_person(other_worker, tenant_id, busy) is True
        handled = []
        inbound.listen_and_claim(DSN, lambda t, p, batch: handled.append((p, [m["text"] for m in batch])), once=True, poll_fallback_seconds=1)
        assert handled == [(free, ["free"])]
    finally:
        other_worker.close()


def test_the_listener_releases_the_person_lock_when_the_turn_ends_while_it_keeps_running(conn, tenant_id):
    """With the listener still alive: a lock that is not released would keep every other worker out of this person until the process dies (the same session can take it again, so only another session shows it)."""
    _drain(conn)
    person = _new_salesperson(conn, tenant_id, "5211000045")
    probe, stop, held_during = _other_session(), threading.Event(), []

    def work(tenant, who, batch):
        held_during.append(inbound.try_lock_person(probe, tenant, who))   # False: the listener holds it while the turn runs

    listener = threading.Thread(target=inbound.listen_and_claim, args=(DSN, work), kwargs={"poll_fallback_seconds": 1, "stop": stop}, daemon=True)
    listener.start()
    try:
        inbound.receive_message(conn, tenant_id, person, sid="C4", text="one", window_seconds=-1)
        deadline = time.time() + 10
        while time.time() < deadline and not held_during:
            time.sleep(0.1)
        assert held_during == [False]
        time.sleep(0.5)   # the listener finishes the turn and unlocks
        assert inbound.try_lock_person(probe, tenant_id, person) is True   # released after the turn, with the listener still running
    finally:
        stop.set()
        listener.join(timeout=5)
        probe.close()


def test_two_workers_never_run_two_turns_of_the_same_person_at_once(conn, tenant_id):
    """The simulator of document 25 as a test: two listeners, one person writes twice while the first turn runs."""
    _drain(conn)
    person = _new_salesperson(conn, tenant_id, "5211000046")
    spans, guard, stop = [], threading.Lock(), threading.Event()

    def process(tenant, who, batch):
        start = time.monotonic()
        time.sleep(3.0)
        with guard:
            spans.append((start, time.monotonic(), [m["text"] for m in batch]))

    workers = [threading.Thread(target=inbound.listen_and_claim, args=(DSN, process), kwargs={"poll_fallback_seconds": 1, "stop": stop}, daemon=True) for _ in range(2)]
    for w in workers:
        w.start()
    try:
        inbound.receive_message(conn, tenant_id, person, sid="C6", text="first", window_seconds=1)
        time.sleep(2.2)   # the first turn is running (it started at about 1 s and lasts 3 s: the second burst expires at about 3.2 s, in the middle of it)
        inbound.receive_message(conn, tenant_id, person, sid="C7", text="second", window_seconds=1)
        deadline = time.time() + 15
        while time.time() < deadline and len(spans) < 2:
            time.sleep(0.2)
    finally:
        stop.set()
        for w in workers:
            w.join(timeout=5)
    spans.sort()
    assert [s[2] for s in spans] == [["first"], ["second"]]   # both handled, in order
    assert spans[0][1] <= spans[1][0]   # and the second began after the first ended


def test_the_status_of_a_message_says_what_happened_to_it(conn, tenant_id):
    salesperson_id = _new_salesperson(conn, tenant_id, "5211000077")
    done = inbound.receive_message(conn, tenant_id, salesperson_id, sid="ST-1", text="x", window_seconds=-1)["id"]
    dead = inbound.receive_message(conn, tenant_id, salesperson_id, sid="ST-2", text="y", window_seconds=-1)["id"]

    def status(message_id):
        with conn.cursor() as cur:
            cur.execute("SELECT status FROM inbox WHERE id = %s", (message_id,))
            return cur.fetchone()[0]
    assert status(done) == "pending"
    inbound.mark_processed(conn, [done])
    for _ in range(inbound.MAX_ATTEMPTS):
        inbound.mark_failed(conn, dead, "boom")
    assert status(done) == "processed" and status(dead) == "failed"
    inbound.claim_expired_bursts(conn)  # don't leave an expired, unclaimed burst for the next test
