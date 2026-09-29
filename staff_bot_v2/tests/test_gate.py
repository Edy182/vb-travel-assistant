# -*- coding: utf-8 -*-
"""Tests for nodes/gate.py (rules PED-03, PED-06, PED-10). Pure."""
import pytest

from staff_bot_v2.contracts import AnswersPending as AP
from staff_bot_v2.nodes.ask_for_data import Option, QuestionKind
from staff_bot_v2.nodes.classify_request import Classification
from staff_bot_v2.nodes.gate import decide
from staff_bot_v2.nodes.read_context import PendingQuestionInfo

PENDING = PendingQuestionInfo(7, QuestionKind.WHICH_OPERATION, {}, (Option("1", "Marisol Ruiz"),), 0, None, None, "¿De quién?")


def _c(requests=(), groups=(), answers=AP.NOT_APPLICABLE, special=None, notes=()):
    return Classification(tuple(requests), tuple(groups), answers, None, special, tuple(notes))


def test_an_answer_to_the_pending_question_resumes_it_with_the_text():
    d = decide(_c(answers=AP.YES), text="Marisol", pending=PENDING)
    assert (d.route, d.reply, d.requests, d.queue) == ("resume_pending", {"text": "Marisol", "button_id": None}, (), ())


def test_an_answer_with_no_open_question_is_an_inconsistency_that_asks_not_pretends():
    d = decide(_c(answers=AP.YES), text="Valentina", pending=None)
    assert d.route == "respond" and d.result == {"type": "unclear", "data": {}}
    assert any("no question is open" in n for n in d.notes)


def test_unsure_asks_which_and_never_guesses():
    assert decide(_c(answers=AP.UNSURE), text="y lo de Julián fue 500", pending=PENDING).route == "ask_which_pending"


def test_unsure_with_nothing_open_asks_what_the_person_means():
    d = decide(_c(answers=AP.UNSURE), text="así déjala", pending=None)
    assert d.route == "respond" and d.result["type"] == "unclear"


def test_unclear_and_out_of_scope_answer_directly():
    assert decide(_c(special="unclear", groups=("unclear",)), text="prueba", pending=None).result["type"] == "unclear"
    assert decide(_c(special="out_of_scope", groups=("out_of_scope",)), text="un poema", pending=None).result["type"] == "out_of_scope"


def test_nothing_to_route_to_is_unclear_never_a_dead_end():
    assert decide(_c(), text="?", pending=None).result["type"] == "unclear"


@pytest.mark.parametrize("request_number, group", [
    (1, "register_convert"), (2, "register_convert"), (3, "register_convert"), (4, "query"), (5, "change_cancel"),
    (6, "change_cancel"), (7, "documents"), (8, "documents"), (9, "payments"), (10, "reminders"), (11, "suppliers"),
    (12, "query"),
])
def test_one_request_goes_to_its_subgraph_with_nothing_waiting(request_number, group):
    d = decide(_c([request_number], [group]), text="x", pending=None)
    assert (d.route, d.requests, d.queue, d.result) == (group, (request_number,), (), None)


def test_two_requests_run_the_first_and_queue_the_second_with_its_text():
    d = decide(_c([3, 9], ["register_convert", "payments"]), text="Julián aceptó y ya abonó 5 mil", pending=None)
    assert d.route == "register_convert" and d.requests == (3,)
    assert d.queue == ({"request": 9, "group": "payments", "text": "Julián aceptó y ya abonó 5 mil"},)


def test_two_requests_for_the_same_subgraph_still_go_one_at_a_time():
    d = decide(_c([6, 5], ["change_cancel"]), text="cancela y corrige", pending=None)
    assert d.route == "change_cancel" and d.requests == (6,) and [q["request"] for q in d.queue] == [5]


def test_a_new_request_while_a_question_is_pending_is_handled_and_the_question_is_left_alone():
    d = decide(_c([6], ["change_cancel"], answers=AP.NO), text="cancela la de Fernando", pending=PENDING)
    assert d.route == "change_cancel" and d.result is None and d.reply is None  # nothing here closes the question


def test_the_classifiers_notes_are_kept_for_the_trace():
    d = decide(_c([4], ["query"], notes=("something was corrected",)), text="x", pending=None)
    assert d.notes == ("something was corrected",)
