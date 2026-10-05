# -*- coding: utf-8 -*-
"""The reminder agent (EXPERIMENT, off unless REMINDER_AGENT=1; document 11): the reminders path read by an agent. The model's decisions are scripted: these tests prove the WIRING and the LIMITS (what the code does with a
decision: the words checks, the stored question and its answer read alone with it in front, the fixed reading when the flag is off), not what a model decides; that is measured with the real model in
`evals/staff_v2/conversations_real.py --reminder-agent`. In these conversations «now» is Tuesday 2026-09-29 06:00 in Mexico City."""
from datetime import datetime

import pytest

from staff_bot_v2 import reminder_agent
from staff_bot_v2.nodes.duckling import Reading
from staff_bot_v2.reminder_agent import AgentStep, check_step
from staff_bot_v2.tests.test_reminder_flow import answers, conn, duck, link_secret, proposal_button, reading, route10, scene, text_of  # noqa: F401


def step(tool, reading=None, **kw):
    return AgentStep(tool=tool, reading=reading, question=kw.get("question"), text=kw.get("text"))


@pytest.fixture()
def on(monkeypatch):
    monkeypatch.setenv(reminder_agent.ENV_FLAG, "1")


# ---- check_step: the model decides, the code checks ----

def test_the_words_of_the_when_must_still_be_in_the_message_for_a_proposal_to_keep_them():
    kept = check_step(step("propose", reading(text="cobrar a Javier", literal_when="mañana", proposed_when="2026-09-30T09:00")), "recuérdame mañana cobrar a Javier")
    assert kept.intent.literal_when == "mañana" and kept.intent.proposed == datetime(2026, 9, 30, 9, 0)
    invented = check_step(step("propose", reading(text="cobrar a Javier", literal_when="el viernes", proposed_when="2026-10-02T09:00")), "recuérdame cobrar a Javier")
    assert invented.intent.literal_when is None and invented.intent.proposed is None            # the words are not there: thrown away, the system asks


def test_an_ask_keeps_what_is_clear_and_needs_a_question_and_a_reply_needs_text():
    got = check_step(step("ask", reading(text="cobrar a Javier"), question="¿Para cuándo?"), "recuérdame cobrar a Javier")
    assert got.ask == "¿Para cuándo?" and got.intent.text == "cobrar a Javier"
    assert check_step(step("ask", reading(), question="  "), "hola").ask is None
    assert check_step(step("reply", text="Eso no es un recordatorio."), "hola").say == "Eso no es un recordatorio."
    assert check_step(step("reply", text=None), "hola").say is None


# ---- whole conversations ----

def test_off_by_default_the_fixed_reading_is_used_and_the_agent_never_called(scene, duck):
    duck["mañana"] = [Reading(datetime(2026, 9, 30, 0, 0), "day")]
    scene.model.will(route10(), reading(text="cobrar a Javier", literal_when="mañana", proposed_when="2026-09-30T09:00"))
    assert "Qué: cobrar a Javier" in text_of(scene.say("recuérdame mañana cobrar a Javier")) and not reminder_agent.enabled()
    assert all("You decide what to do with a message about the salesperson's own reminders" not in shown for shown in scene.model.shown)


def test_a_reminder_proposed_by_the_agent_goes_the_same_way_as_the_fixed_one(on, scene, duck):
    duck["mañana"] = [Reading(datetime(2026, 9, 30, 0, 0), "day")]
    scene.model.will(route10(), step("propose", reading(text="cobrar a Javier", literal_when="mañana", proposed_when="2026-09-30T09:00")))
    sent = scene.say("recuérdame mañana cobrar a Javier")
    assert "Qué: cobrar a Javier" in text_of(sent) and "Cuándo: mié 30 sep 2026, 9:00" in text_of(sent)


def test_an_unclear_request_gets_the_agents_question_stored_and_its_answer_is_read_alone_with_it_in_front(on, scene, duck):
    scene.model.will(route10(), step("ask", reading(), question="¿Quieres un recordatorio nuevo o cambiar uno que ya tienes?"))
    asked = text_of(scene.say("lo del recordatorio de Javier"))
    assert "¿Quieres un recordatorio nuevo o cambiar uno que ya tienes?" in asked and "No entendí" not in asked
    duck["mañana"] = [Reading(datetime(2026, 9, 30, 0, 0), "day")]
    scene.model.will(answers(), step("propose", reading(text="cobrar a Javier", literal_when="mañana", proposed_when="2026-09-30T09:00")))
    sent = scene.say("uno nuevo, mañana cobrar a Javier")
    shown = scene.model.shown[-1]
    assert "¿Quieres un recordatorio nuevo o cambiar uno que ya tienes?" in shown and "lo del recordatorio de Javier" not in shown       # read ALONE, the question in front
    assert "Qué: cobrar a Javier" in text_of(sent)


def test_a_reply_of_the_agent_replaces_the_fixed_no_entendi_and_in_the_middle_of_a_question_goes_in_front_of_it(on, scene, duck):
    scene.model.will(route10(), step("reply", text="Eso no es un recordatorio, pero si quieres apunto uno: dime qué y cuándo."))
    said = text_of(scene.say("qué onda con el clima"))
    assert said.startswith("Eso no es un recordatorio") and "no entendí qué hacer con tus recordatorios" not in said
    scene.model.will(route10(), step("propose", reading(text="cobrar a Javier")))
    assert "¿Para cuándo lo quieres?" in text_of(scene.say("recuérdame cobrar a Javier"))
    scene.model.will(answers(), step("reply", text="No entendí esa fecha."))
    assert "No entendí esa fecha. ¿Para cuándo lo quieres?" in text_of(scene.say("cuando sea"))
