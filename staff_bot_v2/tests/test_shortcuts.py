# -*- coding: utf-8 -*-
"""Tests for nodes/shortcuts.py. Pure. The button cases come straight from the
router's evaluation set (`router_cases.json`, `shortcuts`), so the evaluation
data and the code can't drift apart."""
import json
import os

import pytest

from staff_bot_v2.nodes.ask_for_data import Option, QuestionKind
from staff_bot_v2.nodes.read_context import PendingQuestionInfo
from staff_bot_v2.nodes.shortcuts import Shortcut, is_greeting, resolve_shortcut

CASES = os.path.join(os.path.dirname(__file__), "..", "..", "evals", "staff_v2", "router_cases.json")
OPTIONS = (Option("101", "Marisol Ruiz", "Cancún"), Option("205", "Julián Rivas Carmona", "Japón"),
           Option("310", "Fernando Zapata Burgos", "Punta Cana"))
PENDING = PendingQuestionInfo(7, QuestionKind.WHICH_OPERATION, {"file_name": "a.pdf"}, OPTIONS, 0, None, None, "¿De quién?")
FREE_TEXT = PendingQuestionInfo(8, QuestionKind.DOCUMENT_TYPE, {}, (), 0, None, None, "¿Cuánto te quedó?")


def _resolve(text="", button=None, pending=None, queue=(), files=False):
    return resolve_shortcut(text=text, button_id=button, pending=pending, queue=list(queue), has_files=files)


# --- buttons ---

def _evaluation_shortcuts():
    with open(CASES, encoding="utf-8") as f:
        return json.load(f)["shortcuts"]


@pytest.mark.parametrize("case", _evaluation_shortcuts(), ids=lambda c: c["id"])
def test_every_button_of_the_evaluation_set_goes_where_it_says(case):
    assert _resolve(button=case["button"]).route == case["expected"]


def test_a_confirmation_button_carries_its_proposal():
    assert _resolve(button="c:42:ok") == Shortcut("confirm_proposal", {"proposal_id": 42})
    assert _resolve(button="c:42:fix").route == "correct_proposal" and _resolve(button="c:42:no").route == "discard_proposal"


def test_a_notice_button_carries_its_notice_and_action():
    assert _resolve(button="notice:9:log_payment") == Shortcut("notices", {"notice_id": 9, "action": "log_payment"})
    assert _resolve(button="notice:9:cancel_sale") == Shortcut("notices", {"notice_id": 9, "action": "cancel_sale"})
    assert _resolve(button="notice:9:understood") == Shortcut("notices", {"notice_id": 9, "action": "understood"})


def test_a_tap_on_this_questions_option_resumes_it_with_the_tap_as_the_reply():
    assert _resolve(button="p:7:1", pending=PENDING) == Shortcut("resume_pending", {"reply": {"text": "", "button_id": "p:7:1"}})
    assert _resolve(button="l:7:2", pending=PENDING).route == "resume_pending"


@pytest.mark.parametrize("button, pending", [
    ("p:6:1", PENDING),          # an older question
    ("p:7:9", PENDING),          # an option that doesn't exist
    ("p:7:0", None),             # nothing is pending any more
    ("l:8:0", FREE_TEXT),        # a question with no options
])
def test_a_tap_that_belongs_to_nothing_open_is_stale(button, pending):
    assert _resolve(button=button, pending=pending).route == "stale_button"


def test_queue_buttons_work_only_while_something_waits():
    assert _resolve(button="q:SM1:go", queue=[{"request": 9}]).route == "queue_go"
    assert _resolve(button="q:SM1:drop", queue=[{"request": 9}]).route == "queue_drop"
    assert _resolve(button="q:SM1:go", queue=[]).route == "stale_button"


@pytest.mark.parametrize("button", ["x", "c:1:maybe", "c::ok", "notice:a:done", "p:7", "l:7:-1", "q:SM1:later", "notice:1:done:extra"])
def test_an_unknown_button_id_is_stale_never_an_error(button):
    assert _resolve(button=button, queue=[{"request": 9}]).route == "stale_button"


def test_a_button_wins_over_any_text_that_came_with_it():
    assert _resolve(text="hola", button="c:1:ok").route == "confirm_proposal"


# --- a typed answer to a question with options ---

@pytest.mark.parametrize("text", ["2", "rivas", "Julián", "japon", "Marisol Ruiz"])
def test_text_that_is_just_one_of_the_options_resumes_the_question(text):
    result = _resolve(text=text, pending=PENDING)
    assert result.route == "resume_pending" and result.data["reply"] == {"text": text, "button_id": None}


@pytest.mark.parametrize("text", ["el de Japón", "la de Julián", "el segundo", "el de Cancún"])
def test_a_natural_way_of_naming_an_option_resumes_the_question(text):
    assert _resolve(text=text, pending=PENDING).route == "resume_pending"


@pytest.mark.parametrize("text", ["Julián aceptó", "cancela la de Fernando", "4", "no sé", "cancun y japon", ""])
def test_text_that_is_more_than_an_option_goes_to_the_model(text):
    assert _resolve(text=text, pending=PENDING) is None


def test_a_question_without_options_never_shortcuts_a_text_answer():
    assert _resolve(text="2 mil", pending=FREE_TEXT) is None


def test_a_file_with_the_text_goes_to_the_model_even_if_the_text_is_an_option():
    assert _resolve(text="2", pending=PENDING, files=True) is None


# --- greetings ---

@pytest.mark.parametrize("text", ["Hola", "hola!", "Buenas tardes", "buenos días", "hola buenas tardes", "qué tal", "Hey"])
def test_a_greeting_with_nothing_pending_is_answered_without_the_model(text):
    assert _resolve(text=text).route == "greeting" and is_greeting(text)


@pytest.mark.parametrize("text", ["hola, cancela la de Marisol", "hola necesito un abono", "gracias", "ok", "", "buenas tardes a todos los del grupo", "prueba"])
def test_anything_more_than_a_greeting_goes_to_the_model(text):
    assert _resolve(text=text) is None and not is_greeting(text)


def test_a_hello_while_a_question_is_open_is_greeted_with_the_question_shown_again_it_is_never_an_answer():
    """CHANGED 2026-10-03 (PED-12, Edgar's decision after a real chat): this used to say a hello goes to the model "it could be an answer", and the router answered "No estoy seguro de lo que necesitas" to a hello 80 minutes
    after the price question of a registration."""
    assert _resolve(text="hola", pending=FREE_TEXT).route == "greeting_pending"
    assert _resolve(text="hola", pending=PENDING).route == "greeting_pending"


def test_a_hello_with_a_file_is_not_just_a_greeting():
    assert _resolve(text="hola", files=True) is None


# --- the queue question answered by typing (the text version of "Sí, sigue / Ya no") ---

QUEUE = [{"request": 9, "group": "payments", "text": "ya abonó 5 mil"}]


@pytest.mark.parametrize("text", ["1", "sí", "Si", "sigue", "sí, sigue", "dale", "ok"])
def test_typing_yes_to_the_waiting_request_hands_it_on(text):
    assert _resolve(text=text, queue=QUEUE).route == "queue_go"


@pytest.mark.parametrize("text", ["2", "no", "No.", "ya no", "no gracias", "olvídalo"])
def test_typing_no_to_the_waiting_request_drops_it(text):
    assert _resolve(text=text, queue=QUEUE).route == "queue_drop"


@pytest.mark.parametrize("text", ["no, cancela la de Julián", "sí, y cámbiale el nombre", "1 mil", "2 personas", "sigue con lo de Marisol"])
def test_anything_more_than_the_answer_is_a_new_request(text):
    assert _resolve(text=text, queue=QUEUE) is None


def test_the_typed_answer_needs_something_waiting_and_no_open_question_and_no_file():
    assert _resolve(text="sí", queue=[]) is None
    assert _resolve(text="sí", queue=QUEUE, files=True) is None
    assert _resolve(text="2", queue=QUEUE, pending=PENDING).data["reply"]["text"] == "2"  # an open question wins: it is option 2


# --- a typed yes / fix / discard to an open proposal ---

def _with_proposal(text, **kw):
    return resolve_shortcut(text=text, button_id=None, pending=kw.get("pending"), queue=list(kw.get("queue", ())),
                            has_files=kw.get("files", False), open_proposal=kw.get("proposal", 42))


@pytest.mark.parametrize("text, route", [("sí", "confirm_proposal"), ("Dale", "confirm_proposal"), ("1", "confirm_proposal"),
                                         ("corregir", "correct_proposal"), ("2", "correct_proposal"),
                                         ("descartar", "discard_proposal"), ("3", "discard_proposal")])
def test_a_typed_reply_to_an_open_proposal_is_its_button(text, route):
    assert _with_proposal(text) == Shortcut(route, {"proposal_id": 42})


@pytest.mark.parametrize("text", ["ok", "no", "no, está mal el precio", "sí, pero cámbiale el destino", ""])
def test_an_ambiguous_or_longer_message_is_left_to_the_model(text):
    assert _with_proposal(text) is None


def test_a_greeting_is_still_a_greeting_with_a_proposal_open():
    assert _with_proposal("hola") == Shortcut("greeting")


def test_the_summary_given_as_open_is_the_newest_thing_so_it_wins_over_an_older_question():
    """`open_proposal` reaches this function only when `read_context` found no question opened AFTER the summary (first real use, 2026-09-30)."""
    assert _with_proposal("sí", pending=FREE_TEXT) == Shortcut("confirm_proposal", {"proposal_id": 42})
    assert _with_proposal("1", pending=PENDING) == Shortcut("confirm_proposal", {"proposal_id": 42})   # the digit is the confirmation, not the question's first option
    assert _with_proposal("2", pending=PENDING).route == "correct_proposal" and _with_proposal("3", pending=PENDING).route == "discard_proposal"


def test_an_answer_that_is_not_a_yes_fix_or_discard_still_reaches_the_older_question():
    assert _with_proposal("rivas", pending=PENDING) == Shortcut("resume_pending", {"reply": {"text": "rivas", "button_id": None}})
    assert _with_proposal("rivas carmona julián", pending=PENDING) is None  # nothing it can place: the model reads it


def test_a_yes_is_not_a_confirmation_when_a_request_waits_or_a_file_came():
    assert _with_proposal("sí", queue=[{"request": 8, "group": "documents", "text": "x"}]).route == "queue_go"  # the last prompt was the queue's
    assert _with_proposal("sí", files=True) is None


def test_with_no_open_proposal_a_yes_is_left_to_the_model():
    assert _with_proposal("sí", proposal=None) is None
