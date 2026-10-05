# -*- coding: utf-8 -*-
"""The payment agent (EXPERIMENT, off unless PAYMENT_AGENT=1; document 10): the fallback for an answer to a payment question that gave the fixed reading nothing to use. The model's decisions are scripted: these tests
prove the WIRING (when it is called, that its question replaces the fixed one and is stored, that the answer to it is read alone with it in front, that a payment is never written by it, that the flag off changes nothing),
not what a model decides; that is measured with the real model in `evals/staff_v2/conversations_real.py --payment-agent`."""
import pytest

from staff_bot_v2 import payment_agent
from staff_bot_v2.payment_agent import AssistStep
from staff_bot_v2.tests.test_payment_flow import answers, conn, link_secret, proposal_button, reading, rows, route9, sale, scene, talking, ten_thousand, text_of  # noqa: F401


@pytest.fixture()
def on(monkeypatch):
    monkeypatch.setenv(payment_agent.ENV_FLAG, "1")


def asking_for_the_amount(scene):
    a = sale(scene)
    scene.model.will(route9(), reading())
    assert "Me falta el monto del abono" in text_of(scene.say("Norma abonó"))
    return a


def test_off_by_default_an_answer_with_nothing_to_use_gets_the_same_fixed_question_and_the_agent_is_never_called(scene):
    asking_for_the_amount(scene)
    scene.model.will(answers(), reading())
    again = text_of(scene.say("pues no sé"))
    assert not payment_agent.enabled() and "Me falta el monto del abono" in again
    assert all("The person's answer:" not in shown for shown in scene.model.shown)


def test_an_answer_with_nothing_to_use_gets_the_agents_question_stored_and_its_answer_is_read_alone_with_it_in_front(on, scene):
    a = asking_for_the_amount(scene)
    scene.model.will(answers(), reading(), AssistStep(tool="ask", text="¿Cuánto fue lo que abonó Norma?"))
    asked = text_of(scene.say("pues no sé"))
    assert "Abono a la venta de Norma Beltrán Ríos. ¿Cuánto fue lo que abonó Norma?" in asked and "Me falta el monto" not in asked and rows(scene.conn, a) == []
    assert "The person's answer:" in scene.model.shown[-1] and "pues no sé" in scene.model.shown[-1]
    scene.model.will(answers(), ten_thousand())
    sent = scene.say("10 mil")
    assert "¿Cuánto fue lo que abonó Norma?" in scene.model.shown[-1] and 'Message: "10 mil"' in scene.model.shown[-1]          # read ALONE, the agent's question in front
    assert "Monto: $10,000 MXN" in text_of(sent) and rows(scene.conn, a) == []                                                        # proposed; only the tap writes
    scene.say(button=proposal_button(sent, "ok"))
    assert len(rows(scene.conn, a)) == 1


def test_a_reply_of_the_agent_goes_in_front_of_the_same_fixed_question(on, scene):
    asking_for_the_amount(scene)
    scene.model.will(answers(), reading(), AssistStep(tool="reply", text="Eso no parece un abono."))
    said = text_of(scene.say("hola de nuevo"))
    assert "Eso no parece un abono. Me falta el monto del abono." in said


def test_an_answer_that_gives_the_amount_never_calls_the_agent_even_with_the_flag_on(on, scene):
    asking_for_the_amount(scene)
    scene.model.will(answers(), ten_thousand())
    sent = scene.say("10 mil")
    assert "Monto: $10,000 MXN" in text_of(sent) and all("The person's answer:" not in shown for shown in scene.model.shown)


def test_the_first_message_of_a_payment_never_calls_the_agent(on, scene):
    sale(scene)
    scene.model.will(route9(), reading())
    assert "Me falta el monto del abono" in text_of(scene.say("Norma abonó"))
    assert all("The person's answer:" not in shown for shown in scene.model.shown)
