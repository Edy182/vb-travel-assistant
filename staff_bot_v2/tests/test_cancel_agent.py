# -*- coding: utf-8 -*-
"""The cancel agent (EXPERIMENT, off unless CANCEL_AGENT=1; document 08): the cancel path read by an agent. The model's decisions are scripted: these tests prove the WIRING and the LIMITS (what the code does with a
decision: «Error de captura» only if said, the confirmation that always comes, nothing cancelled before the tap, the flag off changing nothing), not what a model decides; that is measured with the real model in
`evals/staff_v2/conversations_real.py --cancel-agent`."""
import pytest

from staff_bot_v2 import cancel_agent
from staff_bot_v2.cancel_agent import AgentStep, check_step
from staff_bot_v2.tests.test_change_flow import answers, conn, link_secret, proposal_button, reason, routes, sale, scene, talking, text_of, values  # noqa: F401


def step(tool, reading=None, **kw):
    return AgentStep(tool=tool, reading=reading, question=kw.get("question"), text=kw.get("text"))


@pytest.fixture()
def on(monkeypatch):
    monkeypatch.setenv(cancel_agent.ENV_FLAG, "1")


# ---- check_step: the model decides, the code checks ----

def test_data_entry_error_still_needs_the_person_to_say_it_even_when_the_agent_proposes_it():
    assert check_step(step("propose", reason(reason="Error de captura")), "cancela la de Norma, ya no va a viajar").reason.overruled
    assert check_step(step("propose", reason(reason="Error de captura")), "fue un error de captura").reason.reason == "Error de captura"


def test_an_ask_keeps_what_is_clear_and_a_reply_needs_text():
    got = check_step(step("ask", reason(reason="Desistió"), question="¿Cuál de las de Norma?"), "ya no")
    assert got.ask == "¿Cuál de las de Norma?" and got.reason.reason == "Desistió"
    assert check_step(step("ask", reason(), question="  "), "ya no").ask is None
    assert check_step(step("reply", text="Eso no es una cancelación."), "hola").say == "Eso no es una cancelación."
    assert check_step(step("reply", text=None), "hola").say is None


# ---- whole conversations ----

def test_off_by_default_the_fixed_reading_is_used_and_the_agent_never_called(scene):
    a = sale(scene)
    scene.model.will(routes(6), reason(reason="Desistió", detail="desistió"))
    sent = scene.say("cancela la venta de Norma, desistió")
    assert "¿La cancelo así?" in text_of(sent) and not cancel_agent.enabled() and values(scene, a, "status") == ("active",)
    assert all("You decide what to do with a message about cancelling" not in shown for shown in scene.model.shown)


def test_a_cancellation_proposed_by_the_agent_always_asks_for_confirmation_and_cancels_only_on_the_tap(on, scene):
    a = sale(scene)
    scene.model.will(routes(6), step("propose", reason(reason="Desistió", detail="desistió")))
    sent = scene.say("cancela la venta de Norma, desistió")
    assert "Esto entendí: cancelar la venta:" in text_of(sent) and "Motivo: Desistió" in text_of(sent) and sent[-1][0] == "buttons" and values(scene, a, "status") == ("active",)
    done = scene.say(button=proposal_button(sent, "ok"))
    assert text_of(done) == "Cancelé la venta de Norma Beltrán Ríos a Los Cabos. Motivo: Desistió." and values(scene, a, "status") == ("cancelled",)


def test_without_a_reason_the_code_still_shows_the_numbered_list_and_the_answer_is_read_with_it(on, scene):
    a = sale(scene)
    scene.model.will(routes(6), step("propose", reason()))
    asked = text_of(scene.say("cancela la de Norma"))
    assert "¿Por qué se cancela la venta de Norma Beltrán Ríos a Los Cabos?" in asked and "1. Desistió" in asked and values(scene, a, "status") == ("active",)
    scene.model.will(answers(), step("propose", reason(reason="Sin disponibilidad")))
    sent = scene.say("3")
    assert "Motivo: Sin disponibilidad" in text_of(sent) and values(scene, a, "status") == ("active",)


def test_a_question_of_the_agent_goes_in_front_of_the_same_numbered_list(on, scene):
    sale(scene)
    scene.model.will(routes(6), step("ask", reason(), question="¿Quieres cancelarla o solo cambiar algo?"))
    asked = text_of(scene.say("lo de Norma ya no"))
    assert "¿Quieres cancelarla o solo cambiar algo?" in asked and "¿Por qué se cancela" in asked and "1. Desistió" in asked


def test_a_reply_of_the_agent_is_said_and_in_the_middle_of_the_question_of_why_it_goes_in_front_of_the_list(on, scene):
    a = sale(scene)
    scene.model.will(routes(6), step("reply", text="Eso no es una cancelación. Dime cuál quieres cancelar."))
    assert text_of(scene.say("cancela cuánto me debe Norma")).startswith("Eso no es una cancelación.")
    scene.model.will(routes(6), step("propose", reason()))
    scene.say("cancela la de Norma")
    scene.model.will(answers(), step("reply", text="No entendí ese motivo."))
    again = text_of(scene.say("jeje"))
    assert "No entendí ese motivo." in again and "¿Por qué se cancela" in again and values(scene, a, "status") == ("active",)


def test_data_entry_error_is_never_chosen_for_the_person_even_with_the_agent(on, scene):
    a = sale(scene)
    scene.model.will(routes(6), step("propose", reason(reason="Error de captura")))
    asked = text_of(scene.say("cancela la de Norma, ya no va a viajar"))
    assert "¿Fue un error de captura?" in asked and "¿Por qué se cancela" in asked and values(scene, a, "status") == ("active",)
