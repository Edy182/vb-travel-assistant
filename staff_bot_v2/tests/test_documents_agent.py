# -*- coding: utf-8 -*-
"""The documents agent (EXPERIMENT, off unless DOCUMENTS_AGENT=1; document 09). The model's steps are scripted: these tests prove the WIRING and the LIMITS (what the code does with a step), not what a model decides;
that is measured with the real model in `evals/staff_v2/conversations_real.py --agent`."""
import pytest

from staff_bot_v2 import documents_agent as agent
from staff_bot_v2.contracts import DocumentType as DT
from staff_bot_v2.documents_agent import AgentStep
from staff_bot_v2.tests.test_query_flow import talking  # noqa: F401
from staff_bot_v2.tests.test_register_flow import conn  # noqa: F401
from staff_bot_v2.tests.test_turn import link_secret, route, scene  # noqa: F401


def step(tool, **kw):
    base = dict(words=None, operation_number=None, document_type=None, text=None)
    return AgentStep(tool=tool, **{**base, **kw})


@pytest.fixture()
def on(monkeypatch):
    monkeypatch.setenv(agent.ENV_FLAG, "1")


def test_off_by_default_the_agent_is_never_called(talking):
    operation = talking.operation("Julián Rivas", "Japón")
    talking.document(operation, "itinerary", file_name="a.pdf")
    from staff_bot_v2.nodes.interpret_document_request import InterpretRequestOutput
    talking.model.will(route(8), InterpretRequestOutput(operation_ref=1, document_type=DT.ITINERARY))
    talking.say("el itinerario de Julián")
    assert "Operations (numbered)" not in talking.model.shown[-1] and not agent.enabled()


def test_one_step_send_hands_the_file_through_the_same_delivery_code(on, talking):
    operation = talking.operation("Julián Rivas", "Japón")
    talking.document(operation, "itinerary", file_name="a.pdf")
    talking.model.will(route(8), step("send_document", operation_number=1, document_type=DT.ITINERARY))
    sent = talking.say("el itinerario de Julián")
    assert any("/d/" in (body.get("url") or body.get("body") or "") for _, body in sent)          # the signed link: `deliver_step` ran
    assert talking.state_of()["active_operation"] == operation and "Operations (numbered)" in talking.model.shown[-1]


def test_a_search_then_a_send_sees_the_result_of_the_first_step(on, talking):
    talking.operation("Julián Rivas", "Japón")
    valerie = talking.operation("Valerie Bala", "Cancún")
    talking.document(valerie, "voucher", file_name="v.pdf")
    talking.model.will(route(8), step("find_operations", words="Valerie"), step("list_documents", operation_number=1), step("send_document", operation_number=1, document_type=DT.VOUCHER))
    sent = talking.say("el voucher de la de Cancún")
    assert "Step 1: find_operations" in talking.model.shown[-2] and "voucher: 1" in talking.model.shown[-1]
    assert any("/d/" in (body.get("url") or body.get("body") or "") for _, body in sent)


def test_a_number_outside_the_list_is_refused_and_the_model_gets_another_try(on, talking):
    operation = talking.operation("Julián Rivas", "Japón")
    talking.document(operation, "itinerary", file_name="a.pdf")
    talking.model.will(route(8), step("send_document", operation_number=9, document_type=DT.ITINERARY), step("send_document", operation_number=1, document_type=DT.ITINERARY))
    sent = talking.say("el itinerario")
    assert "invalid operation number" in talking.model.shown[-1]
    assert any("/d/" in (body.get("url") or body.get("body") or "") for _, body in sent)


def test_a_reply_ends_the_turn_with_the_models_words_cut_to_the_limit(on, talking):
    talking.operation("Julián Rivas", "Japón")
    talking.model.will(route(8), step("reply", text="¿De cuál cliente? " + "x" * 900))
    [(kind, body)] = talking.say("mándame el archivo")
    assert kind == "text" and body["body"].startswith("¿De cuál cliente?") and len(body["body"]) <= agent.MAX_REPLY_CHARS


def test_out_of_steps_ends_asking_never_guessing(on, talking):
    talking.operation("Julián Rivas", "Japón")
    talking.model.will(route(8), *[step("find_operations", words="Julián") for _ in range(agent.MAX_ROUNDS)])
    [(kind, body)] = talking.say("mándame algo")
    assert "No estoy seguro" in body["body"] and talking.model.calls == 1 + agent.MAX_ROUNDS


def test_permission_still_lives_in_code_a_passport_is_refused_to_a_non_owner(on, talking):
    operation = talking.operation("Julián Rivas", "Japón", owner=False) if "owner" in talking.operation.__code__.co_varnames else talking.operation("Julián Rivas", "Japón")
    talking.document(operation, "passport", file_name="p.pdf")
    other = __import__("staff_bot_v2.tests._factories", fromlist=["x"]).make_salesperson(talking.conn, talking.tenant)
    with talking.conn.cursor() as cur:
        cur.execute("UPDATE operations SET vendedor_id = %s WHERE id = %s", (other, operation))
    talking.conn.commit()
    talking.model.will(route(8), step("send_document", operation_number=1, document_type=DT.PASSPORT))
    [(kind, body)] = talking.say("el pasaporte de Julián")
    assert "/d/" not in body["body"] and "solo lo puede hacer" in body["body"].lower()
