# -*- coding: utf-8 -*-
"""The payment agent (EXPERIMENT, off unless PAYMENT_AGENT=1; document 10): the payments path read by an agent. The model's decisions are scripted: these tests prove the WIRING and the LIMITS (what the code does with a
decision: the checks over the amount's words, the stored question and its answer read alone with it in front, that nothing is written before the tap, that the flag off changes nothing), not what a model decides; that is
measured with the real model in `evals/staff_v2/conversations_real.py --payment-agent`."""
from decimal import Decimal

import pytest

from staff_bot_v2 import payment_agent
from staff_bot_v2.payment_agent import AgentStep, check_step
from staff_bot_v2.tests.test_payment_flow import answers, conn, link_secret, proposal_button, reading, rows, route9, sale, scene, talking, ten_thousand, text_of  # noqa: F401


def step(tool, reading=None, **kw):
    return AgentStep(tool=tool, reading=reading, question=kw.get("question"), text=kw.get("text"))


@pytest.fixture()
def on(monkeypatch):
    monkeypatch.setenv(payment_agent.ENV_FLAG, "1")


# ---- check_step: the model decides, the code checks ----

def test_the_amount_of_a_proposal_still_needs_its_words_in_the_message():
    assert check_step(step("propose", reading(amount_words="5 mil", amount="5000")), "Norma abonó 5 mil").intent.amount == Decimal("5000")
    assert check_step(step("propose", reading(amount_words="5 mil", amount="5000")), "Norma abonó algo").intent.amount is None      # invented: thrown away like the fixed reading does


def test_an_ask_keeps_what_is_clear_and_needs_a_question_and_a_reply_needs_text():
    got = check_step(step("ask", ten_thousand(), question="¿Qué día de septiembre fue?"), "abonó 10 mil en septiembre")
    assert got.ask == "¿Qué día de septiembre fue?" and got.intent.amount == Decimal("10000")
    assert check_step(step("ask", ten_thousand(), question="  "), "abonó 10 mil").ask is None                                    # no question: it is just the reading
    assert check_step(step("reply", text="Eso no es un abono."), "hola").say == "Eso no es un abono."
    assert check_step(step("reply", text=None), "hola").say is None


# ---- whole conversations through the parent graph (the model's decisions scripted) ----

def test_off_by_default_the_fixed_reading_is_used_and_the_agent_never_called(scene):
    a = sale(scene)
    scene.model.will(route9(), ten_thousand())
    sent = scene.say("Norma abonó 10 mil")
    assert "Monto: $10,000 MXN" in text_of(sent) and not payment_agent.enabled()
    assert all("You decide what to do with a message about a payment" not in shown for shown in scene.model.shown)
    scene.say(button=proposal_button(sent, "ok"))
    assert len(rows(scene.conn, a)) == 1


def test_a_plain_payment_proposed_by_the_agent_goes_the_same_way_as_the_fixed_one_and_only_the_tap_writes(on, scene):
    a = sale(scene)
    scene.model.will(route9(), step("propose", ten_thousand()))
    sent = scene.say("Norma abonó 10 mil")
    assert "Monto: $10,000 MXN" in text_of(sent) and "Saldo después: $40,000 MXN" in text_of(sent) and rows(scene.conn, a) == []
    scene.say(button=proposal_button(sent, "ok"))
    assert len(rows(scene.conn, a)) == 1


def test_a_date_with_a_month_and_no_day_is_asked_keeping_the_amount_and_the_answer_is_read_alone_with_the_question_in_front(on, scene):
    a = sale(scene)
    scene.model.will(route9(), step("ask", ten_thousand(), question="¿Qué día de septiembre fue?"))
    asked = text_of(scene.say("Norma abonó 10 mil en septiembre"))
    assert "Abono a la venta de Norma Beltrán Ríos. ¿Qué día de septiembre fue?" in asked and "Monto:" not in asked and rows(scene.conn, a) == []
    scene.model.will(answers(), step("propose", reading(date="2026-09-15")))
    sent = scene.say("el 15")
    shown = scene.model.shown[-1]
    assert "The assistant had asked: \"¿Qué día de septiembre fue?\"" in shown and 'Message: "el 15"' in shown and "10 mil" not in shown      # read ALONE, the question in front
    assert "Monto: $10,000 MXN" in text_of(sent) and "15 sep 2026" in text_of(sent) and rows(scene.conn, a) == []                              # the amount was kept
    scene.say(button=proposal_button(sent, "ok"))
    with scene.conn.cursor() as cur:
        cur.execute("SELECT amount, date FROM payments WHERE operation_id = %s", (a,))
        assert [(amount, str(day)) for amount, day in cur.fetchall()] == [(Decimal("10000.00"), "2026-09-15")]


def test_a_reply_of_the_agent_is_said_and_in_the_middle_of_a_question_it_goes_in_front_of_the_same_question(on, scene):
    sale(scene)
    scene.model.will(route9(), step("reply", text="Eso no parece un abono: dime el monto y la fecha si fue uno."))
    assert text_of(scene.say("¿cuánto debe Norma de su viaje a Cancún?")).startswith("Eso no parece un abono")
    scene.model.will(route9(), step("propose", reading()))
    assert "Me falta el monto del abono" in text_of(scene.say("Norma abonó"))
    scene.model.will(answers(), step("reply", text="No entendí eso."))
    again = text_of(scene.say("jaja no sé"))
    assert "No entendí eso. Me falta el monto del abono" in again


def test_deleting_a_payment_is_still_refused_in_code_whatever_the_agent_proposes(on, scene):
    a = sale(scene)
    scene.model.will(route9(), step("propose", reading(action="delete")))
    assert "no borro abonos" in text_of(scene.say("borra el abono de Norma")) and rows(scene.conn, a) == []


def test_a_correction_the_agent_proposes_goes_through_the_same_checks(on, scene):
    a = sale(scene)
    scene.model.will(route9(), step("propose", ten_thousand()))
    scene.say(button=proposal_button(scene.say("Norma abonó 10 mil"), "ok"))
    scene.model.will(route9(), step("propose", reading(action="correct", amount_words="12 mil", amount="12000")))
    sent = scene.say("el abono de Norma fueron 12 mil")
    assert "12,000" in text_of(sent) and len(rows(scene.conn, a)) == 1                                       # proposed, nothing changed yet
    scene.say(button=proposal_button(sent, "ok"))
    assert [r[1] for r in rows(scene.conn, a) if r[3] == "active"] == [Decimal("12000.00")]                  # the replacement is the active one
