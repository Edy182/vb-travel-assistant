# -*- coding: utf-8 -*-
"""`ask_which_pending` (rule PED-03): with several open questions, a reply the router can't place is never guessed: the person is asked WHICH one
it answers. Whole conversations through the parent graph, real Postgres, fake model (it counts its calls)."""
import pytest

from staff_bot_v2.contracts import AnswersPending as AP
from staff_bot_v2.nodes.ask_for_data import Option, QuestionKind
from staff_bot_v2.nodes.read_context import PendingQuestionInfo
from staff_bot_v2.nodes.which_pending import NEW_TOPIC, describe
from staff_bot_v2.tests.test_register_flow import (FULL, MESSAGE, NONE, conn, got, link_secret, operations, proposal_button, reading,  # noqa: F401
                                                   scene, supplier)
from staff_bot_v2.tests.test_turn import bodies, route

NO_PRICE = dict(price=NONE, price_basis="unknown")


def two_open_drafts(scene):
    """Julián's and Marisol's quotes, each waiting for its price (Marisol's is the newest question)."""
    supplier(scene, "Mayoreo Sol")
    scene.model.will(route(1), reading(**dict(FULL, **NO_PRICE)))
    scene.say(MESSAGE)
    scene.model.will(route(1), reading(**dict(FULL, client_name=got("Marisol Ruiz Vega"), **NO_PRICE)))
    scene.say(MESSAGE.replace("Julián Rivas Carmona", "Marisol Ruiz Vega"))


def open_questions(scene):
    return scene.rows("SELECT data->>'kind' FROM pending_questions WHERE tenant_id = %s AND status = 'open' ORDER BY id")


def test_an_ambiguous_reply_asks_which_question_it_answers_never_says_it_cannot(scene):
    two_open_drafts(scene)
    scene.model.will(route(answers=AP.UNSURE))
    asked = scene.say("48 mil en total")
    text = bodies(asked)[0]
    assert "no sé a cuál responde eso" in text and "todavía no lo sé hacer" not in text
    assert len(asked[0][1]["buttons"]) == 3 and asked[0][1]["buttons"][-1]["label"] == "Otra cosa"
    assert "Marisol Ruiz Vega" in text and "Julián Rivas Carmona" in text and "Otra cosa" in text
    assert operations(scene) == []


def test_the_chosen_question_gets_the_original_reply_without_the_person_repeating_it(scene):
    two_open_drafts(scene)
    scene.model.will(route(answers=AP.UNSURE))
    asked = scene.say("48 mil en total")
    julian = next(b["id"] for b in asked[0][1]["buttons"] if b["label"].startswith("Julián"))  # a tap: no router call
    calls = scene.model.calls
    scene.model.will(reading(price=got("48000", "48 mil en total"), price_basis="total"))  # only the reading of the stored reply
    proposed = scene.say(button=julian)
    assert scene.model.calls == calls + 1
    assert "Julián Rivas Carmona" in proposed[0][1]["body"] and "Precio: $48,000 MXN" in proposed[0][1]["body"]
    rows = scene.rows("SELECT payload->>'primary_passenger', payload->>'price' FROM drafts WHERE tenant_id = %s ORDER BY id")
    assert rows == [("Julián Rivas Carmona", "48000"), ("Marisol Ruiz Vega", None)]  # the OTHER draft is untouched


def test_other_thing_drops_the_message_and_touches_no_question(scene):
    two_open_drafts(scene)
    scene.model.will(route(answers=AP.UNSURE))
    asked = scene.say("48 mil en total")
    other = next(b["id"] for b in asked[0][1]["buttons"] if b["label"] == "Otra cosa")
    said = scene.say(button=other)
    assert "Dime qué necesitas" in bodies(said)[0]
    assert open_questions(scene).count(("complete_draft",)) == 2  # both real questions are still open
    assert scene.rows("SELECT count(*) FROM drafts WHERE tenant_id = %s AND payload->>'price' IS NOT NULL") == [(0,)]


def test_a_typed_number_picks_the_question_too(scene):
    two_open_drafts(scene)
    scene.model.will(route(answers=AP.UNSURE))
    scene.say("48 mil en total")
    scene.model.will(reading(price=got("48000", "48 mil en total"), price_basis="total"))
    proposed = scene.say("1")  # the first option is the newest question: Marisol's
    assert "Marisol Ruiz Vega" in proposed[0][1]["body"]


def test_an_ignored_question_expires_soon_and_does_not_capture_the_replies_to_the_real_ones(scene):
    two_open_drafts(scene)
    scene.model.will(route(answers=AP.UNSURE))
    scene.say("48 mil en total")
    lifetime = scene.rows("SELECT extract(epoch FROM expires_at - created_at) FROM pending_questions "
                          "WHERE tenant_id = %s AND data->>'kind' = 'which_pending'")[0][0]
    assert lifetime == pytest.approx(30 * 60, abs=5)  # not the 7 days of an ordinary question
    with scene.conn.cursor() as cur:
        cur.execute("UPDATE pending_questions SET expires_at = now() - interval '1 minute' WHERE tenant_id = %s AND data->>'kind' = 'which_pending'",
                    (scene.tenant,))
    scene.conn.commit()
    scene.model.will(route(answers=AP.YES), reading(price=got("48000", "48 mil en total"), price_basis="total"))
    proposed = scene.say("48 mil en total")  # read against Marisol's question again, the newest real one
    assert "Marisol Ruiz Vega" in proposed[0][1]["body"]


def test_a_stale_which_question_says_it_is_no_longer_current(scene):
    two_open_drafts(scene)
    scene.model.will(route(answers=AP.UNSURE))
    asked = scene.say("48 mil en total")
    with scene.conn.cursor() as cur:
        cur.execute("UPDATE pending_questions SET expires_at = now() - interval '1 minute' WHERE tenant_id = %s AND data->>'kind' = 'which_pending'",
                    (scene.tenant,))
    scene.conn.commit()
    tapped = scene.say(button=asked[0][1]["buttons"][0]["id"])
    assert "ya no está vigente" in bodies(tapped)[0]


def test_only_the_newest_four_questions_are_offered_plus_other_thing(scene):
    supplier(scene, "Mayoreo Sol")
    for i in range(5):
        scene.model.will(route(1), reading(**dict(FULL, client_name=got(f"Cliente Numero{'abcde'[i]}"), **NO_PRICE)))
        scene.say(MESSAGE.replace("Julián Rivas Carmona", f"Cliente Numero{'abcde'[i]}"))
    scene.model.will(route(answers=AP.UNSURE))
    asked = scene.say("48 mil en total")
    assert asked[0][0] == "list" and len(asked[0][1]["rows"]) == 5 and asked[0][1]["rows"][-1]["label"] == "Otra cosa"
    assert "Numeroe" in asked[0][1]["rows"][0]["label"] and not any("Numeroa" in r["label"] for r in asked[0][1]["rows"])


def test_a_question_is_described_by_what_the_person_recognises_it_by():
    def info(kind, subject):
        return PendingQuestionInfo(7, kind, subject, (), 0, None, None, "")
    assert describe(info(QuestionKind.COMPLETE_DRAFT, {"have": "Julián Rivas a Cancún", "fields": ["price", "supplier"]})) == Option(
        "7", "Julián Rivas a Cancún", "el precio total del viaje, para todos, el proveedor")
    assert describe(info(QuestionKind.COMPLETE_DRAFT, {"field": "price", "operation_kind": "sale"})).label == "la venta en curso"
    assert describe(info(QuestionKind.DOCUMENT_TYPE, {"file_name": "a.pdf"})) == Option("7", "a.pdf", "qué tipo de documento es")
    assert describe(info(QuestionKind.WHICH_DOCUMENT, {"client": "Ana Duarte"})).label == "Ana Duarte"
    assert describe(info(QuestionKind.WHICH_CURRENCY, {})).label == "algo pendiente"
    assert NEW_TOPIC == "new"


def test_a_question_about_the_data_that_matched_several_operations_is_recognised_by_what_the_person_asked():
    """Found in the first real use: the menu called it "algo pendiente — de cuál venta es", which tells the person nothing."""
    question = PendingQuestionInfo(9, QuestionKind.WHICH_OPERATION, {"flow": "query", "purpose": "which", "question": "de que vendedor es"}, (), 0, None, None, "¿De cuál hablas?")
    option = describe(question)
    assert option.label == "Tu pregunta" and "de que vendedor es" in option.description and option.description.endswith("de cuál venta")
    legacy = PendingQuestionInfo(9, QuestionKind.WHICH_OPERATION, {"flow": "documents", "purpose": "send"}, (), 0, None, None, "¿De cuál operación quieres el itinerario?")
    assert describe(legacy).label == "algo pendiente"                                      # the documents' own question is described as it always was
