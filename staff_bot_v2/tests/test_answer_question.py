# -*- coding: utf-8 -*-
"""Tests for `answer_question` (nodes/ask_for_data.py): the reply applied from the database
row, with no pause. It must behave exactly like the graph piece (same rules PED-02, PED-04,
PED-11), and it must never answer a question that is not the person's own or is not open."""
import os

import pytest

from staff_bot_v2.contracts import ButtonsMessage, TextMessage
from staff_bot_v2.nodes import ask_for_data as afd
from staff_bot_v2.nodes.ask_for_data import (
    MAX_REASKS, AnswerStatus, Option, QuestionKind, Reply, answer_question,
)
from staff_bot_v2.tests._factories import make_salesperson, make_tenant

DSN = os.environ.get("STAFF_BOT_DEV_DATABASE_URL")
OPS = [Option("101", "Marisol Ruiz", "Cancún"), Option("205", "Julián Rivas Carmona", "Japón")]
SUBJECT = {"file_name": "itinerario_japon.pdf", "document_id": 77}


@pytest.fixture(scope="module")
def conn():
    if not DSN:
        pytest.skip("STAFF_BOT_DEV_DATABASE_URL not configured")
    from staff_bot_v2.dev import prepare_test_database
    return prepare_test_database(DSN)


@pytest.fixture()
def who(conn):
    tenant = make_tenant(conn)
    return tenant, make_salesperson(conn, tenant)


def _ask(conn, who, kind=QuestionKind.WHICH_OPERATION, options=OPS, subject=SUBJECT):
    tenant, person = who
    return afd.save_pending_question(conn, tenant, person, kind, subject, options)


def _answer(conn, who, qid, text="", button=None):
    return answer_question(conn, *who, qid, Reply(text=text, button_id=button))


def _row(conn, qid):
    with conn.cursor() as cur:
        cur.execute("SELECT status, attempts FROM pending_questions WHERE id = %s", (qid,))
        return cur.fetchone()


def test_a_tap_answers_and_closes_the_question_and_carries_what_it_was_about(conn, who):
    qid = _ask(conn, who)
    out = _answer(conn, who, qid, button=f"p:{qid}:1")
    assert out.status == AnswerStatus.ANSWERED and out.answer["value"] == "205"
    assert (out.kind, out.subject["document_id"], out.question_id) == (QuestionKind.WHICH_OPERATION, 77, qid)
    assert _row(conn, qid) == ("resolved", 0)


@pytest.mark.parametrize("text, value", [("2", "205"), ("rivas", "205"), ("Marisol Ruiz", "101")])
def test_a_typed_answer_is_matched_like_in_the_graph(conn, who, text, value):
    qid = _ask(conn, who)
    assert _answer(conn, who, qid, text).answer["value"] == value


def test_a_free_text_question_returns_the_raw_text(conn, who):
    qid = _ask(conn, who, QuestionKind.DOCUMENT_TYPE, [])
    out = _answer(conn, who, qid, "  es un comprobante ")
    assert out.status == AnswerStatus.ANSWERED and out.answer == {"text": "es un comprobante"}


def test_not_understood_asks_again_with_new_words_and_counts_the_attempt(conn, who):
    qid = _ask(conn, who)
    first = _answer(conn, who, qid, "el otro")
    assert first.status == AnswerStatus.NOT_UNDERSTOOD and _row(conn, qid) == ("open", 1)
    assert isinstance(first.messages[0], ButtonsMessage)
    assert first.messages[0].body != afd.build_question(QuestionKind.WHICH_OPERATION, SUBJECT, OPS, question_id=qid)[0].body


def test_after_the_second_reask_the_question_is_put_on_hold_not_discarded(conn, who):
    qid = _ask(conn, who)
    statuses = [_answer(conn, who, qid, "no sé").status for _ in range(MAX_REASKS + 1)]
    assert statuses == [AnswerStatus.NOT_UNDERSTOOD] * MAX_REASKS + [AnswerStatus.ON_HOLD]
    assert _row(conn, qid)[0] == "waiting"
    last = _answer(conn, who, qid, "2")  # a question on hold no longer captures replies
    assert last.status == AnswerStatus.GONE


def test_a_clear_answer_after_a_reask_still_answers(conn, who):
    qid = _ask(conn, who)
    _answer(conn, who, qid, "no sé")
    assert _answer(conn, who, qid, "2").status == AnswerStatus.ANSWERED


def test_a_tap_from_an_older_question_is_not_understood_and_answers_nothing(conn, who):
    old = _ask(conn, who, subject={**SUBJECT, "file_name": "a.pdf"})  # two DIFFERENT open questions (an identical one is reused, not repeated)
    new = _ask(conn, who, subject={**SUBJECT, "file_name": "b.pdf"})
    out = _answer(conn, who, new, button=f"p:{old}:0")
    assert out.status == AnswerStatus.NOT_UNDERSTOOD and _row(conn, old)[0] == "open"


def test_an_answered_question_cannot_be_answered_twice(conn, who):
    qid = _ask(conn, who)
    _answer(conn, who, qid, "1")
    assert _answer(conn, who, qid, "2").status == AnswerStatus.GONE


def test_another_salespersons_or_franchises_question_is_gone_and_untouched(conn, who):
    tenant, person = who
    qid = _ask(conn, who)
    same_tenant_other_person = (tenant, make_salesperson(conn, tenant))
    stranger = make_tenant(conn)
    # the last one is the case only the tenant check catches: the right person id under the wrong franchise
    for intruder in (same_tenant_other_person, (stranger, make_salesperson(conn, stranger)), (stranger, person)):
        assert answer_question(conn, *intruder, qid, Reply(text="1")).status == AnswerStatus.GONE
    assert _row(conn, qid) == ("open", 0)


def test_an_expired_question_is_gone(conn, who):
    qid = _ask(conn, who)
    with conn.cursor() as cur:
        cur.execute("UPDATE pending_questions SET expires_at = now() - interval '1 minute' WHERE id = %s", (qid,))
    conn.commit()
    assert _answer(conn, who, qid, "1").status == AnswerStatus.GONE


def test_a_question_that_does_not_exist_is_gone(conn, who):
    assert _answer(conn, who, 999999, "1").status == AnswerStatus.GONE


def test_an_empty_free_text_reply_is_reasked(conn, who):
    qid = _ask(conn, who, QuestionKind.DOCUMENT_TYPE, [])
    out = _answer(conn, who, qid, "   ")
    assert out.status == AnswerStatus.NOT_UNDERSTOOD and isinstance(out.messages[0], TextMessage)


# --- open_question: the question and its messages, with no pause ---

def test_open_question_saves_the_row_and_returns_the_messages_that_ask_it(conn, who):
    tenant, person = who
    qid, messages = afd.open_question(conn, tenant, person, QuestionKind.WHICH_OPERATION, SUBJECT, OPS)
    assert _row(conn, qid) == ("open", 0)
    assert messages[0]["type"] == "buttons" and messages[0]["buttons"][0]["id"] == f"p:{qid}:0"


def test_a_question_to_pick_the_sale_of_a_file_to_send_does_not_talk_about_a_file_without_owner(conn, who):
    tenant, person = who
    _, [message] = afd.open_question(conn, tenant, person, QuestionKind.WHICH_OPERATION,
                                     {"purpose": "send", "type_label": "el itinerario"}, OPS)
    assert "¿De cuál operación quieres el itinerario?" in message["body"] and "sin dueño" not in message["body"]
    _, [message] = afd.open_question(conn, tenant, person, QuestionKind.WHICH_OPERATION, {"purpose": "send"}, OPS)
    assert "el documento" in message["body"]
