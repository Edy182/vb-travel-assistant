# -*- coding: utf-8 -*-
"""Tests for runner.py: from messages received to the outbox, through the real intake (`inbound`), the
real graph with a checkpointer, a real Postgres, a disk store and a scripted model.

`burst(...)` plays what the webhook will do: store each message with `receive_message` and claim the
burst with `claim_batch`; then `run_turn` runs it."""
import itertools
import logging
import os

import pytest
from langgraph.checkpoint.memory import InMemorySaver

from staff_bot_v2 import download_links, inbound, runner
from staff_bot_v2.contracts import DocumentType as DT
from staff_bot_v2.nodes.interpret_document_request import InterpretRequestOutput
from staff_bot_v2.storage import LocalDiskStorage
from staff_bot_v2.tests._factories import make_document, make_operation, make_salesperson, make_tenant
from staff_bot_v2.tests.test_turn import BASE, PDF, Script, file_says, route
from staff_bot_v2.turn import make_turn_graph

DSN = os.environ.get("STAFF_BOT_DEV_DATABASE_URL")
_sids = itertools.count(1)


class Spy(Script):
    """The scripted model, remembering what it was shown."""

    def __init__(self):
        super().__init__()
        self.shown = []

    def call(self, *, system, user, schema, **kw):
        self.shown.append(user)
        if self.queue and isinstance(self.queue[0], BaseException) and not isinstance(self.queue[0], Exception):
            raise self.queue.pop(0)  # `Script` only raises Exceptions; a KeyboardInterrupt must be raised too
        return super().call(system=system, user=user, schema=schema, **kw)


@pytest.fixture(scope="module")
def conn():
    if not DSN:
        pytest.skip("STAFF_BOT_DEV_DATABASE_URL not configured")
    from staff_bot_v2.dev import prepare_test_database
    return prepare_test_database(DSN)


@pytest.fixture(autouse=True)
def link_secret(monkeypatch):
    monkeypatch.setenv(download_links.SECRET_ENV, "s" * 32)


class World:
    def __init__(self, conn, tmp_path):
        self.conn, self.tmp = conn, tmp_path
        self.tenant = make_tenant(conn)
        self.person = make_salesperson(conn, self.tenant)
        self.model = Spy()
        self.storage = LocalDiskStorage(tmp_path / "bucket")
        self.stage = tmp_path / "stage"
        self.stage.mkdir()
        self.graph = make_turn_graph(lambda: conn, self.model, self.storage, base_url=BASE).compile(
            checkpointer=InMemorySaver())
        self.files = {}
        self.fetched = []

    def fetch(self, attachment):
        self.fetched.append(attachment["url"])
        return self.files[attachment["url"]]

    def burst(self, *messages, person=None):
        """Stores the messages and claims them as one burst. A message is a text or a dict
        {text, attachment, source}."""
        person = person or self.person
        for message in messages:
            fields = {"text": message} if isinstance(message, str) else message
            inbound.receive_message(self.conn, self.tenant, person, f"SM{next(_sids)}", fields.get("text", ""),
                                    source=fields.get("source", "text"), attachment=fields.get("attachment"),
                                    window_seconds=0)
        return inbound.claim_batch(self.conn, self.tenant, person)

    def run(self, batch, person=None):
        return runner.run_turn(self.conn, self.graph, self.tenant, person or self.person, batch,
                               fetch=self.fetch, staging_root=str(self.stage))

    def say(self, *messages, person=None):
        """One burst, one turn; returns what this turn added to the outbox, as (type, body)."""
        before = len(self.outbox(person))
        assert self.run(self.burst(*messages, person=person), person) == "ok"
        return self.outbox(person)[before:]

    def outbox(self, person=None):
        with self.conn.cursor() as cur:
            cur.execute("SELECT type, body FROM outbox WHERE tenant_id = %s AND vendedor_id = %s ORDER BY id",
                        (self.tenant, person or self.person))
            return cur.fetchall()

    def rows(self, sql, params=()):
        with self.conn.cursor() as cur:
            cur.execute(sql, (self.tenant, *params))
            return cur.fetchall()


@pytest.fixture()
def world(conn, tmp_path):
    return World(conn, tmp_path)


def text_of(sent):
    return "\n".join(body.get("body", "") for _, body in sent)


# --- a burst becomes one turn ---

def test_a_greeting_runs_the_whole_graph_and_lands_in_the_outbox(world):
    sent = world.say("Hola")
    assert "soy Voyage" in text_of(sent) and world.model.calls == 0


def test_a_burst_of_messages_is_one_turn_with_the_texts_joined_in_order(world):
    op = make_operation(world.conn, world.tenant, "Julián Rivas", "Japón", salesperson_id=world.person)
    make_document(world.conn, world.tenant, op, "itinerary")
    world.model.will(route(8), InterpretRequestOutput(operation_ref=1, document_type=DT.ITINERARY))
    world.say("mándame el itinerario", "de Julián")
    assert world.model.calls == 2  # the router and the interpreter, once each: not once per message
    assert "mándame el itinerario\\nde Julián" in world.model.shown[0]  # shown to the router quoted, newline escaped


def test_a_button_tap_is_a_button_and_never_reaches_the_model(world):
    sent = world.say({"attachment": {"button": {"id": "c:5:ok", "label": "Sí"}}})
    assert world.model.calls == 0 and "ya no está vigente" in text_of(sent)  # no such proposal: said, nothing written


def test_the_audio_channel_and_its_confidence_reach_the_graph(world):
    batch = world.burst({"text": "hola", "source": "audio"})
    with world.conn.cursor() as cur:
        cur.execute("UPDATE inbox SET stt_confidence = 0.42 WHERE id = %s", (batch[0]["id"],))
    batch[0]["stt_confidence"] = 0.42
    built = runner.build_input(batch, world.fetch, str(world.stage))
    assert (built["channel_source"], built["stt_confidence"], built["sid"]) == ("audio", 0.42, batch[0]["sid"])


def test_the_turn_key_is_the_first_messages_sid_so_a_replayed_burst_sends_nothing_twice(world):
    batch = world.burst("Hola", "buenas")
    assert runner.turn_key(batch) == batch[0]["sid"]
    assert world.run(batch) == "ok"
    once = len(world.outbox())
    assert world.run(batch) == "ok"
    assert len(world.outbox()) == once


# --- files ---

def test_a_file_is_fetched_put_on_disk_saved_and_the_staging_is_deleted(world):
    op = make_operation(world.conn, world.tenant, "Julián Rivas", "Japón", salesperson_id=world.person)
    world.files["https://media.test/1"] = PDF
    world.model.will(route(7), file_says(DT.VOUCHER, 1))
    sent = world.say({"text": "voucher de Julián", "attachment": {"url": "https://media.test/1", "mime": "application/pdf",
                                                                  "name": "hotel.pdf"}})
    assert "Guardé el voucher" in text_of(sent) and world.fetched == ["https://media.test/1"]
    assert world.rows("SELECT status, operation_id FROM documents WHERE tenant_id = %s") == [("attached", op)]
    assert list(world.stage.iterdir()) == []


def test_a_hostile_file_name_cannot_write_outside_the_staging_folder(world):
    world.files["https://media.test/2"] = PDF
    batch = world.burst({"text": "x", "attachment": {"url": "https://media.test/2", "mime": "application/pdf",
                                                     "name": "../../../etc/passwd"}})
    built = runner.build_input(batch, world.fetch, str(world.stage))
    assert os.path.dirname(built["files"][0]["path"]) == str(world.stage)


# --- failure (TRA-03) ---

def test_an_unexpected_failure_leaves_a_trace_a_dead_letter_entry_and_a_brief_message(world, caplog):
    world.files["https://media.test/3"] = PDF
    world.model.will(RuntimeError("boom"))
    batch = world.burst("hola, cancela la de Julián", {"attachment": {"url": "https://media.test/3",
                                                                       "mime": "application/pdf", "name": "a.pdf"}})
    with caplog.at_level(logging.ERROR, logger="staff_bot_v2.runner"):
        assert world.run(batch) == "failed"
    assert any("turn failed" in r.message and r.exc_info for r in caplog.records)
    attempts = world.rows("SELECT attempts, error FROM inbox WHERE tenant_id = %s ORDER BY id")
    assert [a for a, _ in attempts] == [1, 1] and all("boom" in e for _, e in attempts)
    assert "Algo falló" in text_of(world.outbox())
    assert list(world.stage.iterdir()) == []  # the staged file is gone even though the turn broke


def test_a_dead_letter_entry_says_where_the_code_failed_so_the_next_bug_can_be_found(world):
    """2026-10-16: an `IndexError: list index out of range` was stored with no line and the logs were gone three days later. The entry carries the file, the line and the function of the last frame of our code."""
    world.model.will(RuntimeError("boom"))
    world.run(world.burst("hola, cancela la de Julián"))
    (_, error), *_ = world.rows("SELECT attempts, error FROM inbox WHERE tenant_id = %s ORDER BY id")
    assert error.startswith("RuntimeError @ ") and ".py:" in error and error.endswith(": boom")


def test_a_message_that_keeps_failing_goes_to_manual_review_after_three_attempts(world):
    batch = world.burst("hola, cancela la de Julián")
    for _ in range(3):
        world.model.will(RuntimeError("boom"))
        assert world.run(batch) == "failed"
    [(failed_at,)] = world.rows("SELECT failed_at FROM inbox WHERE tenant_id = %s")
    assert failed_at is not None


@pytest.fixture()
def slack():
    """The failure alerts, switched on with a sender that only remembers (document 43); switched off again afterwards."""
    from staff_bot_v2 import alerts
    sent = []
    alerts.configure(alerts.Alerts(type("Sender", (), {"send": lambda self, text: sent.append(text)})()))
    yield sent
    alerts.configure(None)


def test_an_unexpected_failure_alerts_the_administrator_with_the_franchise_and_never_what_the_person_wrote(world, slack):
    world.model.will(RuntimeError("boom"))
    assert world.run(world.burst("hola, cancela la de Julián Rivas")) == "failed"
    [text] = slack
    assert "RuntimeError" in text and ".py:" in text
    assert "Julián" not in text and "cancela" not in text and "boom" not in text


def test_a_message_that_reaches_manual_review_alerts_once_more(world, slack):
    batch = world.burst("hola, cancela la de Julián")
    for _ in range(3):
        world.model.will(RuntimeError("boom"))
        assert world.run(batch) == "failed"
    assert any("revisión manual" in text for text in slack)


def test_a_sender_that_is_down_changes_nothing_in_the_turn_or_in_what_the_person_receives(world):
    from staff_bot_v2 import alerts

    class Down:
        def send(self, text):
            raise ConnectionError("Slack is down")
    alerts.configure(alerts.Alerts(Down()))
    try:
        world.model.will(RuntimeError("boom"))
        assert world.run(world.burst("hola, cancela la de Julián")) == "failed"
        assert "Algo falló" in text_of(world.outbox())          # the brief message to the person is still written
    finally:
        alerts.configure(None)


def test_a_failure_answers_once_even_if_the_same_burst_is_run_again(world):
    batch = world.burst("hola, cancela la de Julián")
    for _ in range(2):
        world.model.will(RuntimeError("boom"))
        world.run(batch)
    assert text_of(world.outbox()).count("Algo falló") == 1


def test_a_keyboard_interrupt_is_not_swallowed(world):
    world.model.will(KeyboardInterrupt())
    with pytest.raises(KeyboardInterrupt):
        world.run(world.burst("hola, cancela la de Julián"))


# --- what lives between turns ---

def test_the_waiting_second_request_survives_to_the_next_turn(world):
    from staff_bot_v2.nodes.interpret_reminder import ReminderReading
    world.model.will(route(3, 10))
    first = world.say("Julián aceptó y ya abonó 5 mil")
    [prompt] = [body for kind, body in first if kind == "buttons"]
    go = next(b["id"] for b in prompt["buttons"] if b["id"].endswith(":go"))
    world.model.will(ReminderReading(action="view", text=None, literal_when=None, day=None, time=None, operation_ref=None, which=None))
    second = world.say({"attachment": {"button": {"id": go, "label": "Sí, sigue"}}})
    assert world.model.calls == 2  # the tap is a shortcut (no model to route it); the one call is the waiting request's own reading
    assert "No tienes recordatorios pendientes" in text_of(second)  # the request that was waiting was handed on to its subgraph


def test_each_salesperson_has_their_own_thread_and_their_own_queue(world):
    other = make_salesperson(world.conn, world.tenant)
    world.model.will(route(3, 10))
    first = world.say("Julián aceptó y ya abonó 5 mil")
    go = next(b["id"] for kind, body in first if kind == "buttons" for b in body["buttons"] if b["id"].endswith(":go"))
    stranger = world.say({"attachment": {"button": {"id": go, "label": "Sí, sigue"}}}, person=other)
    assert "ya no está vigente" in text_of(stranger)


# --- who is writing ---

def test_the_user_comes_from_the_database(conn):
    tenant = make_tenant(conn)
    boss, seller = make_salesperson(conn, tenant, owner=True), make_salesperson(conn, tenant)
    assert runner.load_user(conn, tenant, boss)["role"] == "owner"
    user = runner.load_user(conn, tenant, seller)
    assert (user["role"], user["timezone"], user["tenant_id"]) == ("salesperson", "America/Mexico_City", tenant)


def test_a_salesperson_of_another_franchise_is_refused(conn):
    tenant, stranger = make_tenant(conn), make_tenant(conn)
    with pytest.raises(ValueError, match="does not belong"):
        runner.load_user(conn, tenant, make_salesperson(conn, stranger))


# --- driven by the real listener ---

def test_the_listener_claims_the_burst_and_the_runner_answers_it(world):
    inbound.receive_message(world.conn, world.tenant, world.person, f"SM{next(_sids)}", "Hola", window_seconds=0)
    process = runner.make_process_batch(lambda: world.conn, world.graph, fetch=world.fetch,
                                        staging_root=str(world.stage))
    inbound.listen_and_claim(DSN, process, once=True, poll_fallback_seconds=1)
    assert "soy Voyage" in text_of(world.outbox())


def test_a_database_error_inside_the_turn_still_leaves_the_failure_trace(world):
    """The turn breaks the connection itself (a real SQL error leaves it in a failed transaction). Without a rollback
    the failure path would die on the same connection and the person would get silence."""
    def bad_sql(**kwargs):
        world.conn.execute("SELECT 1/0")

    world.model.call = lambda **kwargs: bad_sql()
    batch = world.burst("hola, cancela la de Julián")
    assert world.run(batch) == "failed"
    assert "Algo falló" in text_of(world.outbox())
    assert [a for a, in world.rows("SELECT attempts FROM inbox WHERE tenant_id = %s")] == [1]
