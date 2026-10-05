# -*- coding: utf-8 -*-
"""The change agent (EXPERIMENT, off unless CHANGE_AGENT=1; document 06). The model's decision is scripted: these tests prove the WIRING and the LIMITS (what the code does with a decision: the checks over the
words, the stored question, the confirmation, the scope), not what a model decides; that is measured with the real model in `evals/staff_v2/conversations_real.py --change-agent`."""
import pytest

from staff_bot_v2 import change_agent
from staff_bot_v2.change_agent import AgentStep, check_step
from staff_bot_v2.tests.test_change_flow import answers, item, reading, routes, sale, text_of, values  # noqa: F401
from staff_bot_v2.tests.test_change_flow import conn, link_secret, proposal_button, scene, talking  # noqa: F401


def step(tool, *changes, **kw):
    base = dict(scope=None, scope_words=None, ask_field=None, question=None, text=None)
    return AgentStep(tool=tool, changes=list(changes), **{**base, **kw})


@pytest.fixture()
def on(monkeypatch):
    monkeypatch.setenv(change_agent.ENV_FLAG, "1")


# ---- check_step: the model decides, the code checks ----

def test_off_by_default_the_agent_is_never_called(scene):
    a = sale(scene)
    assert not change_agent.enabled()
    scene.model.will(routes(5), reading(item("hotel", "Riu Palace", "Riu Palace")))
    assert "Hecho" in text_of(scene.say("cambia el hotel de Norma a Riu Palace")) and values(scene, a, "hotel") == ("Riu Palace",)
    assert all("call exactly ONE tool" not in shown for shown in scene.model.shown)


def test_a_value_whose_words_are_not_in_the_message_is_asked_even_when_the_agent_proposes_it():
    checked = check_step(step("propose", item("price", "52 mil", "52000")), "cambia el precio")
    assert checked.ask and "nuevo valor" in checked.ask and not checked.changes


def test_a_relative_change_is_asked_for_the_final_value_whatever_the_agent_says():
    checked = check_step(step("propose", item("price", "súbele 500", "50500")), "súbele 500")
    assert "valor final" in checked.ask


def test_a_scope_counts_only_with_the_words_that_say_it():
    said = check_step(step("propose", item("client_name", "Norma Rojas Vega", "Norma Rojas Vega"), scope="client", scope_words="en todas sus ventas"), "ponle Norma Rojas Vega en todas sus ventas")
    assert said.scope == "client"
    assumed = check_step(step("propose", item("client_name", "Norma Rojas Vega", "Norma Rojas Vega"), scope="operation", scope_words="solo en esta"), "ponle Norma Rojas Vega")
    assert assumed.scope is None


def test_an_ask_keeps_the_complete_entries_and_stores_the_question_for_the_field():
    checked = check_step(step("ask", item("hotel", "Riu Palace", "Riu Palace"), ask_field="departure_date", question="¿Qué día de diciembre sale?"),
                         "el hotel es Riu Palace y sale en diciembre")
    assert [c.field for c in checked.changes] == ["hotel"] and checked.ask == "¿Qué día de diciembre sale?" and checked.pending == "departure_date"


def test_the_entry_of_the_field_being_asked_is_never_complete_so_the_agents_question_is_not_replaced_by_the_codes_generic_one():
    checked = check_step(step("ask", item("price", "50 mil", None), ask_field="price", question="¿Cuánto es el precio total?"), "el precio de Lorena es 50 mil")
    assert checked.ask == "¿Cuánto es el precio total?" and checked.pending == "price" and not checked.changes


def test_a_guard_of_the_code_beats_the_agents_own_question():
    checked = check_step(step("ask", item("price", None, None, relative=True), ask_field="hotel", question="¿Cuál hotel?"), "súbele 500 y cambia el hotel")
    assert "valor final" in checked.ask and checked.pending == "price"


def test_an_ask_with_no_question_or_no_field_is_not_a_question_and_a_reply_with_no_text_falls_back_to_the_fixed_words():
    assert check_step(step("ask", ask_field="departure_date", question=None), "algo").unclear
    assert check_step(step("ask", question="¿Cuál?"), "algo").unclear
    nothing = check_step(step("reply", text=None), "hola")
    assert nothing.unclear and nothing.say is None
    assert check_step(step("reply", text="Eso es una pregunta, no un cambio."), "hola").say == "Eso es una pregunta, no un cambio."
    assert check_step(step("propose"), "algo").unclear


def test_the_month_of_the_agents_own_question_counts_for_the_answer_el_15_and_the_fixed_path_gets_no_such_help():
    asked = {"field": "departure_date", "ask": "¿Qué día de diciembre sale?"}
    assert check_step(step("propose", item("departure_date", "el 15", "2026-12-15")), "el 15", asked).changes
    from staff_bot_v2.nodes.interpret_change import check_items
    assert "¿De qué mes" in check_items([item("departure_date", "el 15", "2026-12-15")], "el 15").ask     # no context: the old rule, unchanged


# ---- whole conversations through the parent graph (the model's steps scripted) ----

def test_a_date_with_a_month_and_no_day_is_asked_then_the_answer_is_proposed_and_only_the_tap_writes(on, scene):
    a = sale(scene)
    scene.model.will(routes(5), step("ask", ask_field="departure_date", question="¿Qué día de diciembre sale Norma?"))
    asked = text_of(scene.say("la salida de Norma es en diciembre"))
    assert "¿Qué día de diciembre sale Norma?" in asked and values(scene, a, "departure_date")[0].isoformat() == "2026-12-20"
    scene.model.will(answers(), step("propose", item("departure_date", "el 15", "2026-12-15")))
    sent = scene.say("el 15")
    assert "La fecha de salida: de 20 dic 2026 a 15 dic 2026" in text_of(sent) and values(scene, a, "departure_date")[0].isoformat() == "2026-12-20"   # a deadline: it asks first
    assert "ANSWER" in scene.model.shown[-1] and "¿Qué día de diciembre sale Norma?" in scene.model.shown[-1]     # the answer is read ALONE, with the question in front
    scene.say(button=proposal_button(sent, "ok"))
    assert values(scene, a, "departure_date")[0].isoformat() == "2026-12-15"


def test_a_message_that_is_not_a_change_gets_the_agents_own_words_and_writes_nothing(on, scene):
    a = sale(scene)
    scene.model.will(routes(5), step("reply", text="Eso suena a una pregunta, no a un cambio. Puedo cambiar el precio, las fechas, el hotel…"))
    said = text_of(scene.say("cuándo sale Norma, cámbialo"))
    assert said.startswith("Eso suena a una pregunta") and "No lo hice" not in said and values(scene, a, "departure_date")[0].isoformat() == "2026-12-20"


def test_a_complete_plain_change_is_applied_and_reported_exactly_like_the_fixed_path(on, scene):
    a = sale(scene)
    scene.model.will(routes(5), step("propose", item("hotel", "Riu Palace", "Riu Palace")))
    assert "Hecho" in text_of(scene.say("cambia el hotel de Norma a Riu Palace")) and values(scene, a, "hotel") == ("Riu Palace",)
