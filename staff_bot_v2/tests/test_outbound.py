# -*- coding: utf-8 -*-
"""Tests for outbound.py. Like test_inbound.py, they need a real Postgres and
skip themselves without STAFF_BOT_DEV_DATABASE_URL. They use a FAKE provider,
never real Twilio: automated, they must not cost money or depend on
credentials for a test franchise that doesn't exist."""
import os
import threading
import time

import psycopg
import pytest

from staff_bot_v2 import outbound

DSN = os.environ.get("STAFF_BOT_DEV_DATABASE_URL")
pytestmark = pytest.mark.skipif(not DSN, reason="STAFF_BOT_DEV_DATABASE_URL not configured")


class FakeProvider:
    """Fulfills `outbound.SendProvider`. `fail_on` are texts that, if they
    appear in the message body, make `send` raise an exception -- to test the
    dead-letter queue without touching Twilio."""

    def __init__(self, fail_on=()):
        self.sent = []
        self.fail_on = set(fail_on)

    def send(self, message: dict) -> str:
        text = (message["body"] or {}).get("text", "")
        if text in self.fail_on:
            raise RuntimeError(f"simulated failure for: {text}")
        self.sent.append(text)
        return f"FAKE-{message['id']}"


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


def test_enqueue_message_is_idempotent_by_key(conn, tenant_id):
    salesperson_id = _new_salesperson(conn, tenant_id, "5212000001")
    r1 = outbound.enqueue_message(conn, tenant_id, salesperson_id, "+5215500000000", "text",
                                   {"text": "hi"}, idempotency_key="E1")
    r2 = outbound.enqueue_message(conn, tenant_id, salesperson_id, "+5215500000000", "text",
                                   {"text": "hi"}, idempotency_key="E1")  # retry from whoever wrote it
    assert r1["already_queued"] is False and r1["id"] is not None
    assert r2["already_queued"] is True and r2["id"] is None
    with conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM outbox WHERE tenant_id=%s AND vendedor_id=%s", (tenant_id, salesperson_id))
        assert cur.fetchone()[0] == 1


def test_claim_outbound_batch_takes_everything_in_order_and_does_not_repeat_it(conn, tenant_id):
    salesperson_id = _new_salesperson(conn, tenant_id, "5212000002")
    outbound.enqueue_message(conn, tenant_id, salesperson_id, "+5215500000000", "text", {"text": "second"}, sort_order=2, idempotency_key="O2")
    outbound.enqueue_message(conn, tenant_id, salesperson_id, "+5215500000000", "text", {"text": "first"}, sort_order=1, idempotency_key="O1")
    batch = outbound.claim_outbound_batch(conn, tenant_id, salesperson_id)
    assert [m["body"]["text"] for m in batch] == ["first", "second"]  # by `sort_order`, not arrival
    assert outbound.claim_outbound_batch(conn, tenant_id, salesperson_id) == []  # already moved to 'sending'


def test_mark_send_failed_backs_off_and_marks_failed_past_the_cap(conn, tenant_id):
    salesperson_id = _new_salesperson(conn, tenant_id, "5212000003")
    r = outbound.enqueue_message(conn, tenant_id, salesperson_id, "+5215500000000", "text", {"text": "x"}, idempotency_key="F1")
    message_id = r["id"]
    outbound.claim_outbound_batch(conn, tenant_id, salesperson_id)  # moves to 'sending', as listen_and_send would

    outbound.mark_send_failed(conn, message_id, "test failure")
    with conn.cursor() as cur:
        cur.execute("SELECT status, attempts, available_at > now() AS in_the_future FROM outbox WHERE id=%s", (message_id,))
        status, attempts, in_the_future = cur.fetchone()
    assert (status, attempts, in_the_future) == ("pending", 1, True)  # will be retried, but not right now

    # Global, not just this salesperson -- other tests in this file leave
    # their own pending messages on purpose. What's tested is that THIS pair
    # does not show up as ready while the backoff hasn't expired.
    assert (tenant_id, salesperson_id) not in outbound.destinations_with_pending(conn)

    for _ in range(outbound.MAX_ATTEMPTS - 1):
        outbound.mark_send_failed(conn, message_id, "test failure")
    with conn.cursor() as cur:
        cur.execute("SELECT status, attempts FROM outbox WHERE id=%s", (message_id,))
        status, attempts = cur.fetchone()
    assert status == "failed" and attempts == outbound.MAX_ATTEMPTS


def test_process_outbound_batch_does_not_send_out_of_order_if_one_fails(conn, tenant_id):
    salesperson_id = _new_salesperson(conn, tenant_id, "5212000004")
    outbound.enqueue_message(conn, tenant_id, salesperson_id, "+5215500000000", "text", {"text": "one"}, sort_order=1, idempotency_key="P1")
    outbound.enqueue_message(conn, tenant_id, salesperson_id, "+5215500000000", "text", {"text": "two"}, sort_order=2, idempotency_key="P2")
    outbound.enqueue_message(conn, tenant_id, salesperson_id, "+5215500000000", "text", {"text": "three"}, sort_order=3, idempotency_key="P3")
    batch = outbound.claim_outbound_batch(conn, tenant_id, salesperson_id)

    provider = FakeProvider(fail_on={"two"})
    outbound.process_outbound_batch(tenant_id, salesperson_id, batch, provider, conn)

    assert provider.sent == ["one"]  # "three" is NEVER sent before "two" is resolved
    with conn.cursor() as cur:
        cur.execute(
            "SELECT body->>'text', status FROM outbox WHERE tenant_id=%s AND vendedor_id=%s ORDER BY sort_order",
            (tenant_id, salesperson_id),
        )
        rows = dict(cur.fetchall())
    assert rows["one"] == "sent"
    assert rows["two"] == "pending"  # backed off, will be retried
    assert rows["three"] == "pending"  # did NOT stay stuck in 'sending'


def test_listen_and_send_processes_via_notify_not_the_backup(conn, tenant_id):
    salesperson_id = _new_salesperson(conn, tenant_id, "5212000005")
    provider = FakeProvider()
    ready = threading.Event()
    stop = threading.Event()
    thread = threading.Thread(
        target=outbound.listen_and_send,
        args=(DSN, provider),
        kwargs={"poll_fallback_seconds": 30, "once": False, "ready_signal": ready, "stop": stop},
        daemon=True,
    )
    thread.start()
    try:
        assert ready.wait(timeout=10), "LISTEN did not arm in time"

        msg_conn = psycopg.connect(DSN)
        t0 = time.perf_counter()
        outbound.enqueue_message(msg_conn, tenant_id, salesperson_id, "+5215500000000", "text",
                                  {"text": "ping-outbound"}, idempotency_key="N1")

        for _ in range(100):
            if "ping-outbound" in provider.sent:
                break
            time.sleep(0.05)

        assert "ping-outbound" in provider.sent, "not processed within 5s"
        elapsed = time.perf_counter() - t0
        assert elapsed < 3, f"took {elapsed:.2f}s -- suspiciously close to the 30s backup, maybe it fell back to polling"
    finally:
        stop.set()
        thread.join(timeout=2)


@pytest.mark.slow
def test_listen_and_send_reconnects_if_the_connection_drops(conn, tenant_id):
    salesperson_id = _new_salesperson(conn, tenant_id, "5212000006")
    provider = FakeProvider()
    ready = threading.Event()
    stop = threading.Event()
    thread = threading.Thread(
        target=outbound.listen_and_send,
        args=(DSN, provider),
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
                (f"LISTEN {outbound.NOTIFY_CHANNEL}",),
            )
            killed = cur.rowcount
        conn.commit()
        assert killed >= 1, "could not find the listening connection to kill"

        time.sleep(2.0)

        msg_conn = psycopg.connect(DSN)
        outbound.enqueue_message(msg_conn, tenant_id, salesperson_id, "+5215500000000", "text",
                                  {"text": "after-the-drop"}, idempotency_key="R1")

        for _ in range(100):
            if "after-the-drop" in provider.sent:
                break
            time.sleep(0.1)
        assert "after-the-drop" in provider.sent, "did not reconnect or process it after the drop"
    finally:
        stop.set()
        thread.join(timeout=3)


def test_a_failed_send_is_retried_and_reaches_the_provider_exactly_once(conn, tenant_id):
    # TRA-06: "without duplicating on retry". The first attempt fails, the
    # backoff expires, the second succeeds; processing again afterwards must
    # find nothing left to send.
    salesperson_id = _new_salesperson(conn, tenant_id, "5212000010")
    r = outbound.enqueue_message(conn, tenant_id, salesperson_id, "+5215500000000", "text",
                                  {"text": "retry me"}, idempotency_key="RETRY1")

    failing = FakeProvider(fail_on={"retry me"})
    batch = outbound.claim_outbound_batch(conn, tenant_id, salesperson_id)
    outbound.process_outbound_batch(tenant_id, salesperson_id, batch, failing, conn)
    assert failing.sent == []

    with conn.cursor() as cur:  # skip the backoff instead of sleeping through it
        cur.execute("UPDATE outbox SET available_at = now() WHERE id=%s", (r["id"],))
    conn.commit()

    working = FakeProvider()
    batch = outbound.claim_outbound_batch(conn, tenant_id, salesperson_id)
    outbound.process_outbound_batch(tenant_id, salesperson_id, batch, working, conn)
    assert working.sent == ["retry me"]

    assert outbound.claim_outbound_batch(conn, tenant_id, salesperson_id) == []
    with conn.cursor() as cur:
        cur.execute("SELECT status FROM outbox WHERE id=%s", (r["id"],))
        assert cur.fetchone()[0] == "sent"


def test_a_message_is_retried_for_minutes_and_only_the_last_failure_raises_the_alert(conn, tenant_id, monkeypatch):
    heard = []

    class Fake:
        def notify(self, kind, *, franchise, tenant_id=None, error=None, scope="", urgent=False):
            heard.append((kind, scope))

    from staff_bot_v2 import alerts
    monkeypatch.setattr(alerts, "_alerts", Fake())
    salesperson_id = _new_salesperson(conn, tenant_id, "5212000091")
    message_id = outbound.enqueue_message(conn, tenant_id, salesperson_id, "+5215500000000", "text", {"text": "x"}, idempotency_key="F-ALERT")["id"]
    assert outbound.MAX_ATTEMPTS >= 6 and outbound.BACKOFF_CAP_SECONDS >= 120                       # minutes of trying, not seconds
    for _ in range(outbound.MAX_ATTEMPTS - 1):
        outbound.mark_send_failed(conn, message_id, "HTTP 503", tenant_id=tenant_id)
    assert heard == []                                                                              # still retrying: nobody is woken
    outbound.mark_send_failed(conn, message_id, "HTTP 503", tenant_id=tenant_id)
    assert heard == [("outbound_failed", "HTTP 503")]
    with conn.cursor() as cur:
        cur.execute("SELECT status FROM outbox WHERE id = %s", (message_id,))
        assert cur.fetchone()[0] == "failed"


def _sent_message(conn, tenant_id, sid, key):
    salesperson_id = _new_salesperson(conn, tenant_id, f"52120{abs(hash(key)) % 10**7:07d}")
    message_id = outbound.enqueue_message(conn, tenant_id, salesperson_id, "+5215500000000", "text", {"text": "x"}, idempotency_key=key)["id"]
    outbound.mark_sent(conn, message_id, sid)
    return message_id


def _delivery(conn, message_id):
    with conn.cursor() as cur:
        cur.execute("SELECT delivery_status, delivery_error FROM outbox WHERE id = %s", (message_id,))
        return cur.fetchone()


def test_a_delivery_report_is_recorded_and_an_older_one_never_replaces_a_more_advanced_one(conn, tenant_id):
    message_id = _sent_message(conn, tenant_id, "SMdlv1", "DLV1")
    assert outbound.record_delivery(conn, "SMdlv1", "sent") is None and _delivery(conn, message_id) == ("sent", None)
    assert outbound.record_delivery(conn, "SMdlv1", "delivered") is None and _delivery(conn, message_id) == ("delivered", None)
    assert outbound.record_delivery(conn, "SMdlv1", "sent") is None and _delivery(conn, message_id) == ("delivered", None)       # the late «sent» does not bring it back
    assert outbound.record_delivery(conn, "SMdlv1", "read") is None and _delivery(conn, message_id) == ("read", None)


def test_a_message_that_did_not_arrive_returns_its_franchise_once_with_the_error_code(conn, tenant_id):
    message_id = _sent_message(conn, tenant_id, "SMdlv2", "DLV2")
    assert outbound.record_delivery(conn, "SMdlv2", "undelivered", 63016) == tenant_id and _delivery(conn, message_id) == ("undelivered", 63016)
    assert outbound.record_delivery(conn, "SMdlv2", "undelivered", 63016) is None                       # the same report again does not raise a second alert


def test_an_unknown_message_and_an_unknown_status_are_ignored(conn, tenant_id):
    message_id = _sent_message(conn, tenant_id, "SMdlv3", "DLV3")
    assert outbound.record_delivery(conn, "SMnobody", "failed", 1) is None
    assert outbound.record_delivery(conn, "SMdlv3", "teleported") is None and _delivery(conn, message_id) == (None, None)


def test_after_each_picture_the_next_message_waits_so_the_answer_keeps_its_order(conn, tenant_id, monkeypatch):
    """Seen on a real phone (2026-10-31): the texts and the closing line arrived before the photos. A picture is slower than a text, so the next message of the batch waits PICTURE_GAP_SECONDS after it."""
    slept = []
    monkeypatch.setattr(outbound.time, "sleep", lambda seconds: slept.append(seconds))
    salesperson_id = _new_salesperson(conn, tenant_id, "5212000099")
    outbound.enqueue_message(conn, tenant_id, salesperson_id, "+5215500000000", "text", {"text": "one"}, sort_order=1, idempotency_key="G1")
    outbound.enqueue_message(conn, tenant_id, salesperson_id, "+5215500000000", "attachment", {"url": "https://x.example/1.jpg", "name": "1.jpg"}, sort_order=2, idempotency_key="G2")
    outbound.enqueue_message(conn, tenant_id, salesperson_id, "+5215500000000", "attachment", {"url": "https://x.example/2.jpg", "name": "2.jpg"}, sort_order=3, idempotency_key="G3")
    outbound.enqueue_message(conn, tenant_id, salesperson_id, "+5215500000000", "text", {"text": "closing"}, sort_order=4, idempotency_key="G4")
    batch = outbound.claim_outbound_batch(conn, tenant_id, salesperson_id)
    outbound.process_outbound_batch(tenant_id, salesperson_id, batch, FakeProvider(), conn)
    assert slept == [outbound.PICTURE_GAP_SECONDS, outbound.PICTURE_GAP_SECONDS]     # after each of the two pictures, never after a text and never after the last message


def test_a_provider_that_can_say_when_a_picture_has_left_is_waited_for_instead_of_a_fixed_time(conn, tenant_id, monkeypatch):
    slept, waited = [], []
    monkeypatch.setattr(outbound.time, "sleep", lambda seconds: slept.append(seconds))

    class Provider(FakeProvider):
        def wait_until_sent(self, sid):
            waited.append(sid)
            return True

    salesperson_id = _new_salesperson(conn, tenant_id, "5212000098")
    for n, (kind, body) in enumerate([("attachment", {"url": "https://x.example/1.jpg", "name": "1.jpg"}), ("text", {"text": "after"})], 1):
        outbound.enqueue_message(conn, tenant_id, salesperson_id, "+5215500000000", kind, body, sort_order=n, idempotency_key=f"W{n}")
    batch = outbound.claim_outbound_batch(conn, tenant_id, salesperson_id)
    outbound.process_outbound_batch(tenant_id, salesperson_id, batch, Provider(), conn)
    assert len(waited) == 1 and slept == []             # it waited for the picture's own status, not a fixed time

