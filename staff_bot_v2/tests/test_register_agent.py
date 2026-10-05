# -*- coding: utf-8 -*-
"""The register agent (EXPERIMENT, off unless REGISTER_AGENT=1; document 06): the fallback that writes its own question when the fixed reading took nothing from a message. The model's decisions are scripted:
these tests prove the WIRING (when it is called, that its question is stored and its answer is read alone with it in front, that nothing is written by it, that the flag off changes nothing), not what a model decides;
that is measured with the real model in `evals/staff_v2/conversations_real.py --register-agent`."""
from datetime import date

import pytest

from staff_bot_v2 import register_agent
from staff_bot_v2.contracts import AnswersPending as AP
from staff_bot_v2.register_agent import AssistStep
from staff_bot_v2.tests.test_register_flow import FULL, MESSAGE, NONE, conn, draft_status, got, link_secret, operations, proposal_status, reading, scene, supplier  # noqa: F401
from staff_bot_v2.tests.test_turn import bodies, route


@pytest.fixture()
def on(monkeypatch):
    monkeypatch.setenv(register_agent.ENV_FLAG, "1")


def say_something_unreadable(scene, text="no sé, algo está mal"):
    scene.model.will(route(answers=AP.YES), reading())
    return scene.say(text)


def test_off_by_default_the_fixed_note_is_what_it_always_was_and_the_agent_is_never_called(scene):
    supplier(scene, "Mayoreo Sol")
    scene.model.will(route(1), reading(**FULL))
    scene.say(MESSAGE)
    scene.say("corregir")
    again = say_something_unreadable(scene)
    assert not register_agent.enabled() and "No pude entender qué cambiar" in bodies(again)[0]
    assert all("The registration has:" not in shown for shown in scene.model.shown)


def test_a_correction_that_changes_nothing_gets_the_agents_question_stored_and_its_answer_is_read_alone_with_it_in_front(on, scene):
    supplier(scene, "Mayoreo Sol")
    scene.model.will(route(1), reading(**FULL))
    scene.say(MESSAGE)
    scene.say("corregir")
    scene.model.will(route(answers=AP.YES), reading(), AssistStep(tool="ask", text="¿Qué día de enero regresan?"))
    asked = scene.say("el regreso es en enero")
    assert bodies(asked)[0] == "¿Qué día de enero regresan?" and operations(scene) == []                  # its own words, nothing is written
    assert "pressed Corregir" in scene.model.shown[-1] and "el regreso es en enero" in scene.model.shown[-1]
    scene.model.will(route(answers=AP.YES), reading(return_date=got("2027-01-08", "el 8")))
    proposed = scene.say("el 8")
    shown = scene.model.shown[-1]
    assert "had just asked the salesperson" in shown and "¿Qué día de enero regresan?" in shown and "ANSWER" in shown     # read ALONE, the question in front (sheet 3)
    assert "8 ene 2027" in bodies(proposed)[0] and proposal_status(scene) == ["discarded", "pending"] and operations(scene) == []


def test_a_reply_of_the_agent_is_said_with_the_standard_question_and_stores_no_agent_question(on, scene):
    supplier(scene, "Mayoreo Sol")
    scene.model.will(route(1), reading(**FULL))
    scene.say(MESSAGE)
    scene.say("corregir")
    scene.model.will(route(answers=AP.YES), reading(), AssistStep(tool="reply", text="Eso no es un dato del registro."))
    said = scene.say("cuánto cuesta un vuelo a Cancún")
    assert bodies(said)[0].startswith("Eso no es un dato del registro.") and "¿Qué quieres corregir?" in bodies(said)[0]
    scene.model.will(route(answers=AP.YES), reading(price=got("52000", "52,000"), price_basis="total"))
    scene.say("el precio total es 52,000")
    assert "had just asked the salesperson" not in scene.model.shown[-1]                                          # a reply is not a question the next answer must be read against


def test_an_answer_to_a_missing_field_that_cannot_be_read_gets_the_agents_question_then_fills_the_field(on, scene):
    supplier(scene, "Mayoreo Sol")
    scene.model.will(route(1), reading(**{**FULL, "return_date": NONE}))
    asked = scene.say(MESSAGE)
    assert "regresan" in bodies(asked)[0].lower()
    scene.model.will(route(answers=AP.YES), reading(), AssistStep(tool="ask", text="¿Qué día de enero es el regreso?"))
    again = scene.say("en enero")
    assert "¿Qué día de enero es el regreso?" in bodies(again)[0] and draft_status(scene) == ["open"]
    scene.model.will(route(answers=AP.YES), reading(return_date=got("2027-01-08", "el 8")))
    proposed = scene.say("el 8")
    assert "¿Qué día de enero es el regreso?" in scene.model.shown[-1] and "8 ene 2027" in bodies(proposed)[0]


def test_a_specific_fixed_note_is_kept_and_the_agent_is_not_asked_when_the_code_already_knows_why(on, scene):
    supplier(scene, "Mayoreo Sol")
    scene.model.will(route(1), reading(**{**FULL, "price": NONE, "price_basis": "unknown"}))
    asked = scene.say(MESSAGE)
    assert "precio" in bodies(asked)[0].lower()
    scene.model.will(route(answers=AP.YES), reading(price=got("30000", "30 mil"), price_basis="unknown"))
    again = scene.say("30 mil")
    assert "no me dice si es el total" in bodies(again)[0] and all("The registration has:" not in shown for shown in scene.model.shown)


def test_the_agents_prompt_carries_what_the_registration_has_and_what_the_reader_threw_away():
    from staff_bot_v2.operation_data import Kind, OperationData
    data = OperationData(kind=Kind.QUOTE).with_(primary_passenger="Valerie Bala", destination="Cancún", departure_date=date(2026, 12, 20))
    prompt = register_agent._prompt(data, "la salida es en enero", date(2026, 10, 5), asked=None, fixing=True, dropped={"departure_date": "not a valid date"}, question=None)
    assert "Valerie Bala" in prompt and "2026-12-20" in prompt and "pressed Corregir" in prompt and "not a valid date" in prompt and "la salida es en enero" in prompt
    assert "price" not in register_agent._facts(data) and "hotel" not in register_agent._facts(data)               # what is empty is left out


# ---- the first message with no trip data: the agent decides, the code builds the upload link ----

def test_a_first_message_that_says_a_chat_will_be_uploaded_gets_the_upload_link_built_by_code_and_no_draft(on, scene):
    scene.model.will(route(1), reading(), AssistStep(tool="upload_link", text=None))
    said = bodies(scene.say("Voy a subir un chat"))[0]
    assert "Súbelo desde aquí" in said and "/subir/" in said and draft_status(scene) == []
    assert "There is no registration yet" in scene.model.shown[-1] and "Voy a subir un chat" in scene.model.shown[-1]
    assert "/subir/" not in scene.model.shown[-1]                                                                     # the agent decides; it never sees a token


def test_a_first_message_with_no_data_gets_the_agents_own_words_and_a_question_is_said_not_stored(on, scene):
    scene.model.will(route(1), reading(), AssistStep(tool="reply", text="Eso es una pregunta, no una cotización. Mándame los datos del viaje."))
    assert bodies(scene.say("¿a qué hora sale el vuelo?"))[0].startswith("Eso es una pregunta, no una cotización.")
    scene.model.will(route(1), reading(), AssistStep(tool="ask", text="¿De qué cliente es?"))
    assert bodies(scene.say("quiero cotizar"))[0] == "¿De qué cliente es?" and draft_status(scene) == []


def test_off_by_default_a_first_message_with_no_data_is_the_fixed_note_and_no_agent_is_called(scene):
    scene.model.will(route(1), reading())
    assert "no vi datos de un viaje" in bodies(scene.say("Voy a subir un chat"))[0]
    assert all("The registration has:" not in shown for shown in scene.model.shown)


def test_in_the_middle_of_a_registration_the_link_is_not_built_but_the_word_that_gives_it_is_taught(on, scene):
    supplier(scene, "Mayoreo Sol")
    scene.model.will(route(1), reading(**FULL))
    scene.say(MESSAGE)
    scene.say("corregir")
    scene.model.will(route(answers=AP.YES), reading(), AssistStep(tool="upload_link", text=None))
    said = bodies(scene.say("voy a subir un chat"))[0]
    assert "escríbeme «chat»" in said and "/subir/" not in said


# ---- «Descartar» in their own words, in the middle of a registration (real chat, 2026-10-05) ----

def unclear():
    from staff_bot_v2.nodes.classify_request import ClassifyRequestOutput
    return ClassifyRequestOutput(answers_pending=AP.NO, requests=[], special="unclear", operation_reference=None)


def keep():
    return register_agent.DiscardStep(tool="keep", draft_number=None)


def discard(number=1):
    return register_agent.DiscardStep(tool="discard", draft_number=number)


def button_of(sent, label):
    return next(b["id"] for _, body in sent for b in (body.get("buttons") or []) if label in b["label"])


def a_registration_in_progress(scene):
    scene.model.will(route(1), reading(**{**FULL, "price": NONE, "price_basis": "unknown"}))
    asked = scene.say(MESSAGE)
    assert "precio" in bodies(asked)[0].lower() and draft_status(scene) == ["open"]


def test_a_message_the_router_cannot_place_asks_whether_to_discard_the_registration_and_discards_only_on_the_tap(on, scene):
    a_registration_in_progress(scene)
    scene.model.will(unclear(), discard(1))
    asked = scene.say("mejor ya no la registres")
    assert "¿Descarto la cotización de Julián Rivas Carmona" in bodies(asked)[0] and "No estoy seguro" not in " ".join(bodies(asked))      # the question REPLACES the router's «no estoy seguro»
    assert draft_status(scene) == ["open"] and operations(scene) == []                                                                       # nothing is lost before the tap
    sent = scene.say(button=button_of(asked, "Sí"))
    assert "Descarté la cotización de Julián Rivas Carmona. No registré nada." in bodies(sent)[0] and draft_status(scene) == ["discarded"] and operations(scene) == []


def test_saying_no_keeps_the_registration_open(on, scene):
    a_registration_in_progress(scene)
    scene.model.will(unclear(), discard(1))
    asked = scene.say("descártala")
    sent = scene.say(button=button_of(asked, "No"))
    assert "lo dejo abierto" in bodies(sent)[0] and draft_status(scene) == ["open"]


def test_anything_else_the_router_cannot_place_keeps_the_fixed_message_and_nothing_is_asked(on, scene):
    a_registration_in_progress(scene)
    scene.model.will(unclear(), keep())
    said = bodies(scene.say("cancela la venta de Norma"))
    assert "No estoy seguro" in said[0] and draft_status(scene) == ["open"]


def test_with_no_registration_in_progress_the_agent_is_never_called_and_with_the_flag_off_neither(scene, monkeypatch):
    scene.model.will(unclear())
    said = bodies(scene.say("descártala"))
    assert "No estoy seguro" in said[0] and scene.model.calls == 1                                                                           # only the router (the agent is off by default)
    monkeypatch.setenv(register_agent.ENV_FLAG, "1")
    scene.model.will(unclear())
    assert "No estoy seguro" in bodies(scene.say("descártala"))[0] and scene.model.calls == 2                                                # on, but nothing in progress: no call


def test_a_number_the_agent_invents_is_ignored_and_the_draft_comes_from_the_code(on, scene):
    a_registration_in_progress(scene)
    scene.model.will(unclear(), discard(7))
    assert "No estoy seguro" in bodies(scene.say("descártala"))[0] and draft_status(scene) == ["open"]


def test_inside_a_question_the_agents_discard_also_asks_to_confirm_first(on, scene):
    a_registration_in_progress(scene)
    scene.model.will(route(answers=AP.YES), reading(), AssistStep(tool="discard", text=None))
    asked = scene.say("ya no, olvídalo")
    assert "¿Descarto la cotización de Julián Rivas Carmona" in bodies(asked)[0] and draft_status(scene) == ["open"]
    scene.say(button=button_of(asked, "Sí"))
    assert draft_status(scene) == ["discarded"]


def cancel_with_no_name():
    from staff_bot_v2.nodes.classify_request import ClassifyRequestOutput
    return ClassifyRequestOutput(answers_pending=AP.NO, requests=[6], special=None, operation_reference=None)


def test_a_cancel_with_no_operation_named_while_a_registration_is_open_asks_whether_it_is_the_registration_to_discard(on, scene):
    """With the real model «Descartar» was read as CANCELLING an operation and the bot asked «¿Cuál cancelo?» with a list of operations (2026-10-05)."""
    from staff_bot_v2.tests.test_change_flow import sale
    sale(scene)                                                                                      # a saved sale: the list of «¿Cuál cancelo?» would have something to show
    a_registration_in_progress(scene)
    scene.model.will(cancel_with_no_name(), discard(1))
    asked = scene.say("Descartar")
    assert "¿Descarto la cotización de Julián Rivas Carmona" in bodies(asked)[0] and "¿Cuál cancelo?" not in " ".join(bodies(asked)) and draft_status(scene) == ["open"]
    scene.say(button=button_of(asked, "Sí"))
    assert draft_status(scene) == ["discarded"]


def test_when_the_agent_says_it_is_not_about_the_registration_the_cancel_goes_on_as_it_always_did(on, scene):
    from staff_bot_v2.tests.test_change_flow import sale
    saved = sale(scene)
    a_registration_in_progress(scene)
    scene.model.will(cancel_with_no_name(), keep())
    asked = " ".join(bodies(scene.say("cancela eso")))
    assert "Descarto" not in asked and draft_status(scene) == ["open"] and scene.rows("SELECT status FROM operations WHERE tenant_id = %s AND id = " + str(int(saved))) == [("active",)]


def test_a_cancel_that_names_the_operation_never_goes_through_the_discard_decision(on, scene):
    from staff_bot_v2.nodes.classify_request import ClassifyRequestOutput
    from staff_bot_v2.tests.test_change_flow import reason, sale
    saved = sale(scene)
    a_registration_in_progress(scene)
    named = ClassifyRequestOutput(answers_pending=AP.NO, requests=[6], special=None, operation_reference="Norma")
    scene.model.will(named, reason(reason="Desistió", detail="desistió"))
    sent = bodies(scene.say("cancela la venta de Norma, desistió"))
    assert "cancelar la venta" in sent[0].lower() and "¿Descarto" not in " ".join(sent) and scene.model.calls == 4          # the registration (router, reading), the router and the reading of the reason: no discard decision
    assert draft_status(scene) == ["open"] and saved
