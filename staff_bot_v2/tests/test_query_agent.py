# -*- coding: utf-8 -*-
"""The query agent (EXPERIMENT, off unless QUERY_AGENT=1; document 07). The model's steps are scripted: these tests prove the WIRING and the LIMITS (what the code does with a step: the figure check, the
numbers, the number of rounds), not what a model decides; that is measured with the real model in `evals/staff_v2/conversations_real.py --query-agent`."""
import pytest

from staff_bot_v2 import query_agent as agent
from staff_bot_v2.query_agent import AgentStep
from staff_bot_v2.tests.test_query_flow import sale, talking  # noqa: F401
from staff_bot_v2.tests.test_register_flow import conn  # noqa: F401
from staff_bot_v2.tests.test_turn import link_secret, route, scene  # noqa: F401

FIELDS = ("operation_number", "client", "destination", "operation_type", "status", "folio_number", "booking_number", "date_field", "date_from", "date_to", "metric", "whose", "supplier", "person", "whole_record", "text")


def step(tool, **kw):
    return AgentStep(tool=tool, **{**{name: None for name in FIELDS}, **kw})


@pytest.fixture()
def on(monkeypatch):
    monkeypatch.setenv(agent.ENV_FLAG, "1")


def test_off_by_default_the_agent_is_never_called(talking):
    from staff_bot_v2.nodes.plan_query import QueryPlan
    assert not agent.enabled()
    sale(talking, "Norma Beltrán Ríos", "Los Cabos", commission="2000")
    from staff_bot_v2.tests.test_query_flow import plan, said
    talking.model.will(route(4), plan(tool="aggregate_summary", metric="commissions"), said("Llevas $2,000 MXN de comisión."))
    talking.say("cuánto llevo de comisión")
    assert all("Known operations" not in shown for shown in talking.model.shown) and QueryPlan


def test_a_search_then_show_list_gives_the_list_built_by_code_with_no_model_text(on, talking):
    sale(talking, "Norma Beltrán Ríos", "Los Cabos", commission="2000")
    sale(talking, "Pedro Luna Soto", "Oaxaca", commission="1000")
    talking.model.will(route(4), step("search_operations", operation_type="sale"), step("show_list"))
    [(kind, body)] = talking.say("qué ventas tengo")
    assert kind == "text" and body["body"].startswith("*Tienes 2 ventas*") and "*Referencia" in body["body"]
    assert "Step 1: search_operations" in talking.model.shown[-1]


def test_show_card_gives_the_card_and_leaves_that_operation_in_focus(on, talking):
    norma = sale(talking, "Norma Beltrán Ríos", "Los Cabos", commission="2000")
    talking.model.will(route(4), step("search_operations", client="Norma"), step("show_card", operation_number=1))
    [(kind, body)] = talking.say("dime de Norma")
    assert body["body"].startswith("*Referencia") and "Norma Beltrán Ríos" in body["body"] and talking.state_of()["active_operation"] == norma


def test_an_answer_whose_figures_are_all_in_the_results_is_sent(on, talking):
    sale(talking, "Norma Beltrán Ríos", "Los Cabos", commission="2000")
    talking.model.will(route(4), step("aggregate_summary", metric="commissions"), step("answer", text="Llevas $2,000 MXN de comisión."))
    [(kind, body)] = talking.say("cuánto llevo de comisión")
    assert body["body"] == "Llevas $2,000 MXN de comisión."


def test_an_answer_with_an_invented_figure_is_refused_and_the_model_may_try_again(on, talking):
    sale(talking, "Norma Beltrán Ríos", "Los Cabos", commission="2000")
    talking.model.will(route(4), step("aggregate_summary", metric="commissions"), step("answer", text="Llevas $9,999 MXN."), step("answer", text="Llevas $2,000 MXN de comisión."))
    [(kind, body)] = talking.say("cuánto llevo de comisión")
    assert "answer refused" in talking.model.shown[-1] and "9,999" in talking.model.shown[-1] and body["body"] == "Llevas $2,000 MXN de comisión."


def test_two_answers_with_invented_figures_end_unclear_never_sending_the_figure(on, talking):
    sale(talking, "Norma Beltrán Ríos", "Los Cabos", commission="2000")
    talking.model.will(route(4), step("aggregate_summary", metric="commissions"), step("answer", text="Llevas $9,999 MXN."), step("answer", text="Llevas $8,888 MXN."))
    [(kind, body)] = talking.say("cuánto llevo de comisión")
    assert "9,999" not in body["body"] and "8,888" not in body["body"] and "No estoy seguro" in body["body"]


def test_a_number_outside_the_list_is_refused_and_the_model_gets_another_try(on, talking):
    sale(talking, "Norma Beltrán Ríos", "Los Cabos", commission="2000")
    talking.model.will(route(4), step("search_operations", client="Norma"), step("show_card", operation_number=7), step("show_card", operation_number=1))
    [(kind, body)] = talking.say("dime de Norma")
    assert "invalid operation number" in talking.model.shown[-1] and body["body"].startswith("*Referencia")


def test_out_of_rounds_ends_asking_never_guessing(on, talking):
    sale(talking, "Norma Beltrán Ríos", "Los Cabos", commission="2000")
    talking.model.will(route(4), *[step("search_operations", client="Norma") for _ in range(agent.MAX_ROUNDS)])
    [(kind, body)] = talking.say("dime algo")
    assert "No estoy seguro" in body["body"] and talking.model.calls == 1 + agent.MAX_ROUNDS


def test_a_figure_can_come_from_any_of_the_results_seen_not_only_the_last(on, talking):
    sale(talking, "Norma Beltrán Ríos", "Los Cabos", commission="2000")
    sale(talking, "Pedro Luna Soto", "Oaxaca", commission="1000")
    # 96,000 is the SUM the summary computed: no single row of the later search carries it
    talking.model.will(route(4), step("aggregate_summary", metric="sales_by_period", date_from="2026-09-01", date_to="2026-09-30"), step("search_operations", client="Norma"),
                       step("answer", text="Vendiste $96,000 MXN en septiembre."))
    [(kind, body)] = talking.say("cuánto vendí en septiembre")
    assert "$96,000" in body["body"]


def test_the_operation_in_focus_is_the_first_known_operation_of_the_next_question(on, talking):
    sale(talking, "Norma Beltrán Ríos", "Los Cabos", commission="2000")
    sale(talking, "Pedro Luna Soto", "Oaxaca", commission="1000")
    talking.model.will(route(4), step("search_operations", client="Norma"), step("show_card", operation_number=1))
    talking.say("dime de Norma")
    talking.model.will(route(4), step("answer", text="Es de Los Cabos."))
    talking.say("y a dónde va")
    shown = talking.model.shown[-1]
    assert 'Operation in focus' in shown and '"client": "Norma Beltrán Ríos"' in shown and "Known operations (numbered): [" in shown


def test_ask_which_opens_the_stored_question_from_the_latest_search_and_the_tap_gets_the_card(on, talking):
    sale(talking, "Norma Beltrán Ríos", "Los Cabos")
    sale(talking, "Norma Cruz Soto", "Oaxaca")
    talking.model.will(route(4), step("search_operations", client="Norma"), step("ask_which", whole_record=True))
    sent = talking.say("dime de Norma")
    button = next(b for _, body in sent for b in (body.get("buttons") or []) if "Cruz" in b["label"])      # a stored question: its buttons carry the question's id
    calls = talking.model.calls
    [(kind, body)] = talking.say(button=button["id"])
    assert talking.model.calls == calls and body["body"].startswith("*Referencia") and "Norma Cruz Soto" in body["body"]        # resolved in code from the stored options, no model


def test_ask_which_without_several_results_is_refused_and_the_model_gets_another_try(on, talking):
    sale(talking, "Pedro Luna Soto", "Oaxaca")
    talking.model.will(route(4), step("search_operations", client="Pedro"), step("ask_which", whole_record=True), step("show_card", operation_number=1))
    [(kind, body)] = talking.say("dime de Pedro")
    assert "did not find several operations" in talking.model.shown[-1] and body["body"].startswith("*Referencia")



def test_the_agent_is_told_to_word_an_answer_with_the_same_rules_as_the_fixed_path():
    from staff_bot_v2.nodes import compose_answer
    assert compose_answer.ANSWER_RULES in agent.SYSTEM_PROMPT and compose_answer.ANSWER_RULES in compose_answer.SYSTEM_PROMPT
    for rule in ("$40,000 MXN", "never as 2026-12-20", "hidden from this person", "is written \"perdida\""):   # money, dates, the permission rule, the cancelled rule
        assert rule in agent.SYSTEM_PROMPT
