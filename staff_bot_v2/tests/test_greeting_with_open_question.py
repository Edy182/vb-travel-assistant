# -*- coding: utf-8 -*-
"""A hello while a question is open (document 13, declared addition PED-12): it is not an answer, so it is greeted WITHOUT the model, the question is shown again and it stays open. Found in a real chat (2026-10-03): a hello at 00:28, with the
price question of a registration open since 23:07, got "No estoy seguro de lo que necesitas"."""
import pytest

from staff_bot_v2.contracts import AnswersPending as AP
from staff_bot_v2.nodes.ask_for_data import QuestionKind
from staff_bot_v2.nodes.read_context import PendingQuestionInfo
from staff_bot_v2.nodes.shortcuts import resolve_shortcut
from staff_bot_v2.tests.test_register_flow import FULL, MESSAGE, NONE, conn, got, reading, route, supplier  # noqa: F401
from staff_bot_v2.tests.test_turn import scene  # noqa: F401


def pending(options=()):
    return PendingQuestionInfo(1, QuestionKind.COMPLETE_DRAFT, {}, tuple(options), 0, None, None, "¿Cuál es el precio total?")


@pytest.mark.parametrize("text", ["Hola", "hola!", "Buenas tardes", "buenos dias", "hey"])
def test_a_hello_with_a_question_open_is_its_own_shortcut_and_with_nothing_open_the_old_one(text):
    kw = dict(text=text, button_id=None, queue=[], has_files=False)
    assert resolve_shortcut(pending=pending(), **kw).route == "greeting_pending"
    assert resolve_shortcut(pending=None, **kw).route == "greeting"


def test_a_hello_with_a_file_is_not_a_greeting_either_way():
    kw = dict(text="Hola", button_id=None, queue=[], has_files=True)
    assert resolve_shortcut(pending=pending(), **kw) is None and resolve_shortcut(pending=None, **kw) is None          # a file goes to the model that reads it


def test_a_hello_while_the_price_question_is_open_says_hello_shows_the_question_again_and_costs_no_model_call(scene):
    supplier(scene, "Mayoreo Sol")
    scene.model.will(route(1), reading(**dict(FULL, price=NONE, price_basis="unknown", supplier=NONE)))
    scene.say(MESSAGE.replace("Precio total $48,000 MXN. Mayorista: Mayoreo Sol.", ""))
    calls, question = scene.model.calls, scene.question_id()
    [(kind, said)] = scene.say("Hola")
    assert scene.model.calls == calls                                                           # no model: a shortcut
    assert said["body"].startswith("Hola. Dejamos algo pendiente:") and "precio total" in said["body"] and said["body"].endswith("Si necesitas otra cosa, dime.")
    assert "También puedo" not in said["body"] and scene.question_id() == question  # one idea; and the question is still the open one


def test_the_question_that_was_shown_again_still_takes_its_answer(scene):
    supplier(scene, "Mayoreo Sol")
    scene.model.will(route(1), reading(**dict(FULL, price=NONE, price_basis="unknown", supplier=NONE)))
    scene.say(MESSAGE.replace("Precio total $48,000 MXN. Mayorista: Mayoreo Sol.", ""))
    scene.say("Hola")
    scene.model.will(route(answers=AP.YES), reading(price=got("48000", "48 mil en total"), price_basis="total"))
    asked = scene.say("48 mil en total")
    assert "¿Con qué proveedor es?" in asked[0][1]["body"]


def test_a_long_question_is_cut_so_the_hello_stays_a_message(scene):
    from staff_bot_v2 import wording
    from staff_bot_v2.contracts import Result, ResultType
    [message] = wording.result_messages(Result(type=ResultType.GREETING, data={"pending_text": "x" * 5000}))
    assert len(message.body) < wording.MAX_PENDING_SHOWN + 120


def test_every_time_the_bot_says_what_it_can_do_it_is_the_same_list():
    """Edgar, 2026-10-03: "es nuestra carta de presentación". The greeting and "no entendí" both carry the list, one renglón per thing, and it is the same one."""
    from staff_bot_v2 import wording
    from staff_bot_v2.contracts import Result, ResultType
    [unclear] = wording.result_messages(Result(type=ResultType.UNCLEAR, data={}))
    assert wording.CAPABILITIES in unclear.body and wording.CAPABILITIES in wording.GREETING_TEXT
    assert wording.CAPABILITIES.count("\n") == 7 and all(line.startswith("• ") for line in wording.CAPABILITIES.split("\n"))     # eight items, one per line
    assert "HotelDO" not in wording.CAPABILITIES and "HotelDO" not in wording.GREETING_TEXT and "HotelDO" not in unclear.body    # the portal price search is in development: the bot does not offer it on its own (2026-11-26, Edgar)
    assert "Puedo registrar una venta o cotización, consultar" not in unclear.body                                                # no second, prose version of it


def test_a_hello_with_nothing_open_is_still_the_list_of_what_the_bot_does(scene):
    from staff_bot_v2 import wording
    [(kind, said)] = scene.say("Hola")
    assert kind == "buttons" and "También puedo" in said["body"] and wording.WAYS_IN in said["body"]
