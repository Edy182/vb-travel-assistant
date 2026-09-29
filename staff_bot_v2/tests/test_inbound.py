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
