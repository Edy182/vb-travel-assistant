# -*- coding: utf-8 -*-
"""Tests for service.py: the composition root. The fast ones check what it refuses; the last two run the WHOLE pipe
(webhook -> inbox -> worker -> graph -> outbox -> sender) with a real Postgres checkpointer, a fake model and a fake
Twilio, and prove the graph's state survives the STRICT msgpack serializer in a fresh process (marked `slow`)."""
import itertools
import os
import subprocess
import sys
import textwrap
import threading
import time

import pytest
from twilio.request_validator import RequestValidator

from staff_bot_v2 import download_links, outbound, service
from staff_bot_v2.storage import LocalDiskStorage
from staff_bot_v2.tests._factories import make_salesperson, make_tenant

DSN = os.environ.get("STAFF_BOT_DEV_DATABASE_URL")
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
TOKEN = "twilio-test-auth-token"
BASE = "https://bot.example.test"
_numbers = itertools.count(1)


@pytest.fixture(scope="module")
def conn():
    if not DSN:
        pytest.skip("STAFF_BOT_DEV_DATABASE_URL not configured")
    from staff_bot_v2.dev import prepare_test_database
    return prepare_test_database(DSN)


# --- what it refuses ---

def test_a_missing_variable_is_named_in_the_error(monkeypatch):
    monkeypatch.delenv("SOME_MISSING_A", raising=False)
    monkeypatch.setenv("SOME_PRESENT", "x")
    with pytest.raises(RuntimeError, match="SOME_MISSING_A"):
        service.require_env("SOME_PRESENT", "SOME_MISSING_A")


@pytest.mark.parametrize("value, ok", [("true", True), ("TRUE", True), (" true ", True), ("false", False), ("", False), ("1", False)])
def test_strict_msgpack_must_be_on_in_the_environment(monkeypatch, value, ok):
    monkeypatch.setenv("LANGGRAPH_STRICT_MSGPACK", value)
    if ok:
        service.require_strict_msgpack()
    else:
        with pytest.raises(RuntimeError, match="STRICT_MSGPACK"):
            service.require_strict_msgpack()


def test_the_database_url_falls_back_to_the_public_one_and_is_required(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("DATABASE_PUBLIC_URL", "postgresql://public")
    assert service.database_url() == "postgresql://public"
    monkeypatch.delenv("DATABASE_PUBLIC_URL")
    with pytest.raises(RuntimeError, match="DATABASE_URL"):
        service.database_url()


def test_the_worker_refuses_to_start_without_strict_msgpack_or_its_variables(monkeypatch):
    monkeypatch.delenv("LANGGRAPH_STRICT_MSGPACK", raising=False)
    with pytest.raises(RuntimeError, match="STRICT_MSGPACK"):
        service.run_worker(threading.Event())
    monkeypatch.setenv("LANGGRAPH_STRICT_MSGPACK", "true")
    for name in ("TWILIO_ACCOUNT_SID", "TWILIO_AUTH_TOKEN", "TWILIO_WHATSAPP_NUMBER", "PUBLIC_BASE_URL", "ANTHROPIC_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    with pytest.raises(RuntimeError, match="TWILIO_ACCOUNT_SID"):
        service.run_worker(threading.Event())


def test_the_connection_opens_again_when_it_has_dropped(conn):
    provider = service.Connection(DSN)
    first = provider()
    assert provider() is first  # reused while healthy
    first.close()
    second = provider()
    assert second is not first and second.execute("SELECT 1").fetchone() == (1,)
    second.close()


def test_the_web_factory_builds_the_app_from_the_environment_and_refuses_without_the_token(conn, tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", DSN)
    monkeypatch.setenv("PUBLIC_BASE_URL", BASE)
    monkeypatch.setenv(download_links.SECRET_ENV, "s" * 32)
    monkeypatch.setattr(service.storage_module, "from_env", lambda: LocalDiskStorage(tmp_path))
    monkeypatch.delenv("TWILIO_AUTH_TOKEN", raising=False)
    with pytest.raises(RuntimeError, match="TWILIO_AUTH_TOKEN"):
        service.make_web_app()
    monkeypatch.setenv("TWILIO_AUTH_TOKEN", TOKEN)
    assert service.make_web_app().test_client().get("/health").get_json() == {"status": "ok"}


def test_the_web_factory_opens_meta_door_with_its_three_settings_and_needs_no_twilio_token(conn, tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", DSN)
    monkeypatch.setenv("PUBLIC_BASE_URL", BASE)
    monkeypatch.setenv(download_links.SECRET_ENV, "s" * 32)
    monkeypatch.setattr(service.storage_module, "from_env", lambda: LocalDiskStorage(tmp_path))
    monkeypatch.delenv("TWILIO_AUTH_TOKEN", raising=False)
    args = {"hub.mode": "subscribe", "hub.verify_token": "v", "hub.challenge": "42"}
    for name, value in {"META_APP_SECRET": "s", "META_WEBHOOK_VERIFY_TOKEN": "v"}.items():
        monkeypatch.setenv(name, value)
    monkeypatch.delenv("META_PHONE_NUMBER_ID", raising=False)
    with pytest.raises(RuntimeError, match="TWILIO_AUTH_TOKEN"):   # two of three is not enough: all three or none
        service.make_web_app()
    monkeypatch.setenv("META_PHONE_NUMBER_ID", "1459703690548897")
    client = service.make_web_app().test_client()
    assert client.get("/webhook/meta", query_string=args).data == b"42" and client.get("/health").get_json() == {"status": "ok"}
    assert client.post("/webhook/whatsapp", data={"MessageSid": "SM1"}).status_code == 404   # no Twilio token: no Twilio door


def test_the_worker_asks_for_twilio_only_when_it_has_no_meta_credentials(monkeypatch):
    monkeypatch.setenv("LANGGRAPH_STRICT_MSGPACK", "true")
    for name in ("TWILIO_ACCOUNT_SID", "TWILIO_AUTH_TOKEN", "TWILIO_WHATSAPP_NUMBER", "PUBLIC_BASE_URL", "ANTHROPIC_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("META_ACCESS_TOKEN", "t")
    monkeypatch.setenv("META_PHONE_NUMBER_ID", "1459703690548897")
    with pytest.raises(RuntimeError) as caught:
        service.run_worker(threading.Event())
    assert "ANTHROPIC_API_KEY" in str(caught.value) and "TWILIO" not in str(caught.value)


# --- the whole pipe ---

class RecordingProvider:
    sent = []

    def __init__(self, *args, **kwargs):
        pass

    def send(self, message):
        RecordingProvider.sent.append(message)
        return f"SM{len(RecordingProvider.sent)}"


def test_a_message_posted_to_the_webhook_is_answered_through_the_worker_and_the_sender(conn, tmp_path, monkeypatch):
    """Twilio POST -> webhook stores -> the worker claims the burst, runs the real graph on a Postgres checkpointer
    -> `respond` queues -> the sender delivers. Only the model (not needed for a greeting) and Twilio are fake."""
    from staff_bot_v2.webhook import create_app
    RecordingProvider.sent = []
    number = f"521551235{next(_numbers):04d}"
    tenant = make_tenant(conn)
    make_salesperson(conn, tenant, whatsapp=number)
    for name, value in {"LANGGRAPH_STRICT_MSGPACK": "true", "DATABASE_URL": DSN, "TWILIO_ACCOUNT_SID": "AC1",
                        "TWILIO_AUTH_TOKEN": TOKEN, "TWILIO_WHATSAPP_NUMBER": "+14155238886", "PUBLIC_BASE_URL": BASE,
                        "ANTHROPIC_API_KEY": "sk-test", download_links.SECRET_ENV: "s" * 32}.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(service.storage_module, "from_env", lambda: LocalDiskStorage(tmp_path))
    monkeypatch.setattr(outbound, "TwilioSendProvider", RecordingProvider)

    stop = threading.Event()
    worker = threading.Thread(target=service.run_worker, args=(stop,), daemon=True)
    worker.start()
    try:
        app = create_app(get_conn=lambda: conn, storage=LocalDiskStorage(tmp_path), auth_token=TOKEN, public_base_url=BASE)
        fields = {"MessageSid": "SMpipe1", "From": f"whatsapp:+{number}", "Body": "Hola"}
        signature = RequestValidator(TOKEN).compute_signature(f"{BASE}/webhook/whatsapp", fields)
        assert app.test_client().post("/webhook/whatsapp", data=fields, headers={"X-Twilio-Signature": signature}).status_code == 200
        deadline = time.time() + 30
        while time.time() < deadline and not RecordingProvider.sent:
            time.sleep(0.2)
    finally:
        stop.set()
        worker.join(timeout=10)
    assert RecordingProvider.sent, "nothing was delivered within 30 s"
    [message] = RecordingProvider.sent
    assert message["type"] == "buttons" and "soy Voyage" in message["body"]["body"]
    assert message["destination"].endswith(number[-10:])


@pytest.mark.slow
def test_the_turn_graph_state_survives_the_strict_serializer_on_postgres_across_two_turns(conn, tmp_path):
    """A fresh process with LANGGRAPH_STRICT_MSGPACK=true (it is read at import, so it can't be tested in this one):
    two turns on a Postgres checkpointer, the second one needing what the first left in the state (the waiting
    request). If anything non-plain sat in the state, the second turn would fail to restore it."""
    tenant = make_tenant(conn)
    person = make_salesperson(conn, tenant)
    script = textwrap.dedent(f"""
        import sys
        sys.path.insert(0, {ROOT!r})
        import psycopg
        from langgraph.checkpoint.postgres import PostgresSaver
        from staff_bot_v2.storage import LocalDiskStorage
        from staff_bot_v2.tests.test_turn import Script, route
        from staff_bot_v2.turn import make_turn_graph
        import os
        os.environ["DOWNLOAD_LINK_SECRET"] = "s" * 32
        conn = psycopg.connect({DSN!r})
        model = Script()
        model.will(route(3, 10))
        with PostgresSaver.from_conn_string({DSN!r}) as saver:
            saver.setup()
            graph = make_turn_graph(lambda: conn, model, LocalDiskStorage({str(tmp_path)!r}), base_url="https://x.test").compile(checkpointer=saver)
            cfg = {{"configurable": {{"thread_id": "strict-{tenant}:{person}"}}}}
            user = {{"tenant_id": {tenant}, "salesperson_id": {person}, "name": "x", "role": "salesperson", "timezone": "America/Mexico_City"}}
            def turn(sid, text, button=None):
                inp = {{"sid": sid, "text": text, "channel_source": "text", "received_at": "2026-09-29T12:00:00Z"}}
                if button:
                    inp["button"] = {{"id": button, "label": "x"}}
                graph.invoke({{"user": user, "input": inp, "control": {{"trace_id": "t", "errors": [], "retries": 0}}}}, config=cfg)
            turn("STRICT1", "Julian acepto y ya abono 5 mil")
            turn("STRICT2", "", button="q:STRICT1:go")
        with conn.cursor() as cur:
            cur.execute("SELECT type, body FROM outbox WHERE tenant_id = %s ORDER BY id", ({tenant},))
            rows = cur.fetchall()
        assert model.calls == 1, model.calls
        assert any("todavía no lo sé hacer" in (b.get("body") or "") for _, b in rows[-1:]), rows
        print("OK", len(rows))
    """)
    env = dict(os.environ, LANGGRAPH_STRICT_MSGPACK="true", PYTHONIOENCODING="utf-8")
    result = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, encoding="utf-8", env=env, timeout=120)
    assert result.returncode == 0 and "OK" in result.stdout, result.stdout + result.stderr
    # Strict mode does not crash on a non-plain value: it LOGS "Blocked deserialization of X" and restores it
    # degraded (measured with a dataclass in the state). Silence in the log is the real check.
    assert "Blocked deserialization" not in result.stdout + result.stderr, result.stderr
