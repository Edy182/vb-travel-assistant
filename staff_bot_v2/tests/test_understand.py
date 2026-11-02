# -*- coding: utf-8 -*-
"""Tests for understand.py: the whole front door as a LangGraph graph, with a real
Postgres and a FAKE model (scripted answers; it counts its calls, which is how
"no model needed" is proved). What the real model does is measured separately
(document 13, `evals/staff_v2/run_node_cases.py --node classify_request`)."""
import json
import os

import pytest

from staff_bot_v2 import llm, outbound, spend
from staff_bot_v2.contracts import AnswersPending as AP
from staff_bot_v2.nodes import ask_for_data as afd
from staff_bot_v2.nodes.ask_for_data import Option, QuestionKind
from staff_bot_v2.nodes.classify_request import ClassifyRequestOutput
from staff_bot_v2.tests._factories import make_salesperson, make_tenant
from staff_bot_v2.understand import make_understand

DSN = os.environ.get("STAFF_BOT_DEV_DATABASE_URL")
OPS = [Option("101", "Marisol Ruiz", "Cancún"), Option("205", "Julián Rivas Carmona", "Japón")]


class FakeModel:
    provider, model = "fake", "fake-1"

    def __init__(self, *outputs, error=None):
        self._outputs, self._error, self.received = list(outputs), error, []

    def call(self, *, system, user, schema, temperature=0.0, max_tokens=1024):
        self.received.append(user)
        if self._error:
            raise self._error
        return llm.CallResult(output=self._outputs.pop(0), provider="fake", model="fake-1", input_tokens=900,
                              output_tokens=40, cost_usd=0.001, latency_seconds=0.01, attempts=1)


def out(requests=(), special=None, answers=AP.NOT_APPLICABLE, reference=None):
    return ClassifyRequestOutput(answers_pending=answers, requests=list(requests), special=special,
                                 operation_reference=reference)


@pytest.fixture(scope="module")
def conn():
    if not DSN:
        pytest.skip("STAFF_BOT_DEV_DATABASE_URL not configured")
    from staff_bot_v2.dev import prepare_test_database
    return prepare_test_database(DSN)


@pytest.fixture()
def who(conn):
    tenant = make_tenant(conn)
    return tenant, make_salesperson(conn, tenant)


def _state(who, text="", *, button=None, files=(), channel="text", queue=None):
    tenant, person = who
    inp = {"sid": "SM1", "text": text, "channel_source": channel, "received_at": "2026-09-29T12:00:00Z"}
    if button:
        inp["button"] = {"id": button, "label": "x"}
    if files:
        inp["files"] = [{"name": n, "mime": "application/pdf", "size_bytes": 10} for n in files]
    state = {"user": {"tenant_id": tenant, "salesperson_id": person, "name": "x", "role": "salesperson",
                      "timezone": "America/Mexico_City"},
             "input": inp, "control": {"trace_id": "t", "errors": [], "retries": 0}}
    if queue:
        state["request_queue"] = queue
    return state


def _run(conn, model, state):
    return make_understand(lambda: conn, model).compile().invoke(state)


def _ask(conn, who, options=OPS):
    tenant, person = who
    return afd.save_pending_question(conn, tenant, person, QuestionKind.WHICH_OPERATION,
                                     {"file_name": "itinerario_japon.pdf"}, options)


# --- shortcuts: the model is never called ---

@pytest.mark.parametrize("button, route", [("c:5:ok", "confirm_proposal"), ("c:5:fix", "correct_proposal"),
                                           ("c:5:no", "discard_proposal"), ("notice:3:understood", "notices"), ("notice:3:cancel_sale", "notices"),
                                           ("notice:3:done", "reminders"), ("notice:3:log_payment", "notices")])
def test_a_button_routes_without_the_model(conn, who, button, route):
    model = FakeModel()
    result = _run(conn, model, _state(who, "", button=button))
    assert result["route"] == route and model.received == []


def test_a_greeting_is_answered_without_the_model(conn, who):
    model = FakeModel()
    result = _run(conn, model, _state(who, "Hola"))
    assert (result["route"], result["result"]["type"]) == ("respond", "greeting") and model.received == []


def test_a_typed_option_resumes_the_pending_question_without_the_model(conn, who):
    qid = _ask(conn, who)
    model = FakeModel()
    result = _run(conn, model, _state(who, "rivas"))
    assert result["route"] == "resume_pending" and model.received == []
    assert result["context"]["reply"] == {"text": "rivas", "button_id": None}
    assert result["pending_question"]["id"] == qid


def test_a_tap_on_this_questions_option_resumes_it(conn, who):
    qid = _ask(conn, who)
    result = _run(conn, FakeModel(), _state(who, "", button=f"p:{qid}:1"))
    assert result["route"] == "resume_pending" and result["context"]["reply"]["button_id"] == f"p:{qid}:1"


def test_a_stale_tap_is_told_it_no_longer_applies_and_answers_nothing(conn, who):
    qid = _ask(conn, who)
    result = _run(conn, FakeModel(), _state(who, "", button=f"p:{qid - 1}:0"))
    assert result["route"] == "respond" and result["result"]["type"] == "not_done"
    assert "ya no está vigente" in result["result"]["data"]["reason"]


def test_yes_go_on_hands_the_waiting_request_its_original_text(conn, who):
    queue = [{"request": 9, "group": "payments", "text": "ya abonó 5 mil"}]
    result = _run(conn, FakeModel(), _state(who, "", button="q:SM0:go", queue=queue))
    assert (result["route"], result["requests"], result["request_queue"]) == ("payments", [9], [])
    assert result["context"]["queued_text"] == "ya abonó 5 mil"


def test_not_anymore_empties_the_queue_and_says_so(conn, who):
    queue = [{"request": 9, "group": "payments", "text": "ya abonó 5 mil"}]
    result = _run(conn, FakeModel(), _state(who, "", button="q:SM0:drop", queue=queue))
    assert result["request_queue"] == [] and result["route"] == "respond"
    assert result["result"]["data"]["text"].startswith("Listo, lo dejo")


# --- the model decides ---

def test_a_plain_request_goes_to_its_subgraph(conn, who):
    model = FakeModel(out([8], reference="Julián"))
    result = _run(conn, model, _state(who, "Mándame el itinerario de Julián"))
    assert (result["route"], result["requests"], result["operation_reference"]) == ("documents", [8], "Julián")
    assert len(model.received) == 1 and "Mándame el itinerario de Julián" in model.received[0]


def test_two_requests_run_the_first_and_queue_the_second(conn, who):
    result = _run(conn, FakeModel(out([3, 9])), _state(who, "Julián aceptó y ya abonó 5 mil"))
    assert (result["route"], result["requests"]) == ("register_convert", [3])
    assert result["request_queue"] == [{"request": 9, "group": "payments", "text": "Julián aceptó y ya abonó 5 mil"}]


def test_a_new_request_replaces_a_request_still_waiting_from_before(conn, who):
    old = [{"request": 9, "group": "payments", "text": "viejo"}]
    result = _run(conn, FakeModel(out([8])), _state(who, "mándame el itinerario", queue=old))
    assert result["request_queue"] == []


def test_a_reply_to_a_free_text_question_resumes_it_and_the_model_said_so(conn, who):
    tenant, person = who
    afd.save_pending_question(conn, tenant, person, QuestionKind.DOCUMENT_TYPE, {"file_name": "a.jpg"}, [])
    result = _run(conn, FakeModel(out(answers=AP.YES)), _state(who, "es un comprobante"))
    assert result["route"] == "resume_pending" and result["context"]["reply"]["text"] == "es un comprobante"


def test_unsure_asks_which_pending_question(conn, who):
    _ask(conn, who)
    result = _run(conn, FakeModel(out(answers=AP.UNSURE)), _state(who, "y lo de Julián fue 500"))
    assert result["route"] == "ask_which_pending"


def test_a_new_request_while_a_question_is_pending_is_routed_and_the_question_stays_open(conn, who):
    tenant, _ = who
    qid = _ask(conn, who)
    result = _run(conn, FakeModel(out([6], answers=AP.NO)), _state(who, "cancela la de Fernando"))
    assert result["route"] == "change_cancel"
    with conn.cursor() as cur:
        cur.execute("SELECT status FROM pending_questions WHERE id = %s", (qid,))
        assert cur.fetchone()[0] == "open"


@pytest.mark.parametrize("model_says, kind", [(out(special="unclear"), "unclear"), (out(special="out_of_scope"), "out_of_scope")])
def test_unclear_and_out_of_scope_answer_directly(conn, who, model_says, kind):
    result = _run(conn, FakeModel(model_says), _state(who, "algo"))
    assert (result["route"], result["result"]["type"]) == ("respond", kind)


def test_the_model_is_given_the_pending_question_the_last_message_and_the_channel(conn, who):
    tenant, person = who
    _ask(conn, who)
    outbound.enqueue_message(conn, tenant, person, "5215500000000", "text", {"body": "Listo, guardé el voucher."},
                             idempotency_key="k-last")
    model = FakeModel(out(answers=AP.NO, requests=[4]))
    _run(conn, model, _state(who, "cuánto es", channel="audio", files=("a.pdf",)))
    prompt = model.received[0]
    assert "De quién es este archivo" in prompt and "Listo, guardé el voucher." in prompt
    assert "Channel: audio" in prompt and '"a.pdf"' in prompt


# --- the model fails ---

def test_an_invalid_answer_twice_asks_the_person_instead_of_guessing(conn, who):
    model = FakeModel(error=llm.InvalidOutputError("bad twice"))
    result = _run(conn, model, _state(who, "algo raro"))
    assert (result["route"], result["result"]["type"]) == ("respond", "unclear")
    assert any("invalid twice" in n for n in result["classification"]["notes"])


@pytest.mark.parametrize("error", [spend.BudgetExceeded("daily cap"), spend.ProviderCapError("anthropic", RuntimeError("cap"))])
def test_a_spend_cap_answers_that_something_failed_and_records_it(conn, who, error):
    result = _run(conn, FakeModel(error=error), _state(who, "cancela la de Julián"))
    assert (result["route"], result["result"]["type"]) == ("respond", "not_available")
    assert result["control"]["errors"] == [f"understand: {type(error).__name__}"]


def test_any_other_error_is_a_real_bug_and_is_not_swallowed(conn, who):
    with pytest.raises(RuntimeError, match="boom"):
        _run(conn, FakeModel(error=RuntimeError("boom")), _state(who, "cancela la de Julián"))


# --- the state ---

def test_everything_left_in_the_state_is_plain_data(conn, who):
    _ask(conn, who)
    result = _run(conn, FakeModel(out([3, 9], reference="Julián")), _state(who, "Julián aceptó y ya abonó 5 mil"))
    json.dumps(result, default=str)  # would raise on a custom object; enums are strings, not members
    assert isinstance(result["answers_pending"], str) and isinstance(result["route"], str)


def test_the_graph_has_the_four_steps_and_both_early_exits():
    edges = make_understand(lambda: None, FakeModel()).compile().get_graph().edges
    names = {(e.source, e.target) for e in edges}
    assert {("__start__", "read_context"), ("read_context", "shortcuts"), ("gate", "__end__")} <= names
    assert ("shortcuts", "classify") in names and ("shortcuts", "__end__") in names
    assert ("classify", "gate") in names and ("classify", "__end__") in names


def test_another_franchises_pending_question_is_never_seen(conn, who):
    stranger = make_tenant(conn)
    afd.save_pending_question(conn, stranger, make_salesperson(conn, stranger), QuestionKind.WHICH_OPERATION,
                              {"file_name": "x.pdf"}, OPS)
    model = FakeModel(out([4]))
    result = _run(conn, model, _state(who, "rivas"))
    assert result["pending_question"] is None and "Pending question: (none)" in model.received[0]


def test_a_code_a_portal_waits_for_is_taken_without_the_model_and_the_same_digits_are_an_ordinary_message_otherwise(conn, who):
    from staff_bot_v2 import portal_verification
    tenant, person = who
    model = FakeModel()
    # nobody is waiting for a code: the digits go the ordinary way (to the model here, which has no answer scripted: the point is that the shortcut did not take them)
    with pytest.raises(Exception):
        _run(conn, model, _state(who, "482913"))
    assert model.received != []
    with conn.cursor() as cur:
        cur.execute("INSERT INTO portal_verifications (tenant_id, vendedor_id, portal, expires_at) VALUES (%s, %s, 'Travel Inn', now() + interval '2 minutes') RETURNING id", (tenant, person))
        row = cur.fetchone()[0]
    conn.commit()
    model = FakeModel()
    result = _run(conn, model, _state(who, "482913"))
    assert (result["route"], result["result"]["type"]) == ("respond", "general_answer") and "ya lo tengo" in result["result"]["data"]["text"] and model.received == []
    with conn.cursor() as cur:
        cur.execute("SELECT status, code FROM portal_verifications WHERE id = %s", (row,))
        assert cur.fetchone() == ("received", "482913")                                          # kept for the waiting scraper, and nothing else read it
