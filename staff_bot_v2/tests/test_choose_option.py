# -*- coding: utf-8 -*-
"""`OPTION_REPLY_AGENT=1` (2026-10-18): a typed reply that no option matches («la clienta de Cancún») is read by the model against the options the code stored, and the answer goes on as if that option had been tapped.
The model returns a POSITION in the list, with the words that decided it: the code checks that the position exists and that the words are in the reply; anything else leaves the old behaviour (the question is asked again)."""
import pytest

from staff_bot_v2 import alternatives, spend
from staff_bot_v2.contracts import AnswersPending as AP, DocumentType as DT
from staff_bot_v2.nodes import choose_option
from staff_bot_v2.nodes.ask_for_data import Option
from staff_bot_v2.tests.test_turn import PDF, bodies, conn, file_says, link_secret, route, scene  # noqa: F401


@pytest.fixture()
def on(monkeypatch):
    monkeypatch.setenv(choose_option.ENV_FLAG, "1")


@pytest.fixture()
def quote_question(monkeypatch):
    monkeypatch.setenv(alternatives.ENV_FLAG, "1")      # the open question of the set-up below exists only with this on


@pytest.fixture()
def asked_whose(quote_question, scene):
    """The question «¿De quién es este archivo?» is open, with one operation to choose (the file nobody owns: the same set-up as the quote-file tests)."""
    scene.operation("Marisol Ruiz", "Cancún")
    scene.model.will(route(7), file_says(DT.QUOTE, None))
    sent = scene.say("", files=[("Cotizacion boletos.pdf", "application/pdf", PDF)])
    button = next(b["id"] for _, m in sent for b in m.get("buttons", []) if b["label"].startswith("De una que ya tengo"))
    asked = scene.say(button=button)
    assert "¿De quién es este archivo?" in bodies(asked)[0]
    return scene


def answers():
    """The router reads a typed reply no option matches before anything else: it says the message answers the open question."""
    return route(answers=AP.YES)


def pick(number, words):
    return choose_option.OptionChoice(option_number=number, decisive_words=words)


REPLY = "la clienta de Cancún"          # no label contains it: the plain matching cannot place it


def test_off_by_default_a_reply_no_option_matches_is_asked_again_and_the_model_is_not_called(asked_whose):
    asked_whose.model.will(answers())
    before = asked_whose.model.calls
    assert "No te entendí" in bodies(asked_whose.say(REPLY))[0] and asked_whose.model.calls == before + 1      # only the router read it


def test_a_reply_no_option_matches_is_read_by_the_model_and_goes_on_as_that_option(on, asked_whose):
    asked_whose.model.will(answers(), pick(1, "Cancún"))
    saved = asked_whose.say(REPLY)
    assert "Guardé la cotización en la cotización de Marisol Ruiz" in bodies(saved)[0]
    assert asked_whose.rows("SELECT status, type FROM documents WHERE tenant_id = %s") == [("attached", "quote")]


def test_the_plain_matching_goes_first_and_the_model_is_not_called(on, asked_whose):
    before = asked_whose.model.calls
    saved = asked_whose.say("marisol")
    assert "Guardé la cotización" in bodies(saved)[0] and asked_whose.model.calls == before


@pytest.mark.parametrize("choice", [pick(None, None), pick(9, "Cancún"), pick(0, "Cancún"), pick(1, "Punta Cana"), pick(1, None), pick(1, "")])
def test_a_choice_the_code_cannot_verify_is_ignored_and_the_question_is_asked_again(on, asked_whose, choice):
    asked_whose.model.will(answers(), choice)
    asked = asked_whose.say(REPLY)
    assert "No te entendí" in bodies(asked)[0]
    assert asked_whose.rows("SELECT status FROM documents WHERE tenant_id = %s") == [("pending",)]      # nothing was attached


def test_a_spent_budget_leaves_the_old_behaviour(on, asked_whose):
    asked_whose.model.will(answers(), spend.BudgetExceeded("daily cap"))
    assert "No te entendí" in bodies(asked_whose.say(REPLY))[0]


def test_a_tap_is_never_second_guessed(on, asked_whose):
    before = asked_whose.model.calls
    saved = asked_whose.say(button="p:999:0")          # a tap of another question: it never matches, and it is not the model's business
    assert asked_whose.model.calls == before and "Guardé la cotización" not in bodies(saved)[0]


def test_what_the_code_requires_of_a_choice():
    options = [Option("a", "Julián Rivas", "Cancún"), Option("b", "Marisol Ruiz", "Punta Cana")]
    assert choose_option.checked(pick(2, "Punta Cana"), "la de punta cana", options) == 2          # case and accents do not matter
    assert choose_option.checked(pick(2, "Tulum"), "la de punta cana", options) is None          # the words are not in the reply
    assert choose_option.checked(pick(3, "Punta Cana"), "la de Punta Cana", options) is None      # no third option
    assert choose_option.checked(pick(None, None), "la de Punta Cana", options) is None
