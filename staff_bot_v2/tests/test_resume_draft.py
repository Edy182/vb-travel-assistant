# -*- coding: utf-8 -*-
"""Resuming a draft by name (REG-04, PED-06: "sigue lo de Julián") and the 24-hour window in which a question of a draft captures typed replies. The data outlives the
question (Lex, Dialogflow CX and Rasa keep the collected data apart from the session and restore it on purpose, document 06), so a late answer finds its draft by resuming it."""
import os

import pytest

from staff_bot_v2 import drafts
from staff_bot_v2.contracts import AnswersPending as AP
from staff_bot_v2.nodes import ask_for_data as afd
from staff_bot_v2.nodes.ask_for_data import Option, QuestionKind
from staff_bot_v2.nodes.read_context import open_draft_refs, read_context
from staff_bot_v2.nodes.shortcuts import Shortcut, resume_shortcut
from staff_bot_v2.operation_data import Kind, OperationData
from staff_bot_v2.tests._factories import make_salesperson, make_tenant
from staff_bot_v2.tests.test_register_flow import (FULL, MESSAGE, NONE, bodies, conn, got, link_secret, operations, proposal_button, reading,  # noqa: F401
                                                   scene, supplier)
from staff_bot_v2.tests.test_turn import route

DSN = os.environ.get("STAFF_BOT_DEV_DATABASE_URL")
JULIAN = {"id": 1, "client": "Julián Rivas Carmona", "destination": "Cancún"}
ANA = {"id": 2, "client": "Ana Duarte Ruiz", "destination": "Oaxaca"}


# --- the phrase (pure) ---

@pytest.mark.parametrize("text, expected", [
    ("sigue lo de Julián", [1]), ("Sigue con la de Cancún", [1]), ("retoma la cotización de Ana", [2]), ("continúa con lo de Julián Rivas", [1]),
    ("sigamos con Oaxaca", [2]), ("sigue con eso", [1, 2]), ("sigue", [1, 2]), ("retoma mi borrador por favor", [1, 2])])
def test_a_short_phrase_that_starts_with_a_resume_verb_picks_the_drafts_it_names(text, expected):
    assert resume_shortcut(text, [JULIAN, ANA]) == Shortcut("resume_draft", {"draft_ids": expected, "text": ""})


@pytest.mark.parametrize("text", [
    "sigue con el itinerario de Julián",          # a document: another request
    "continúa con el pago de Ana",                # a payment
    "retoma el recordatorio de Julián",           # a reminder
    "sigue lo de Marisol",                        # names nobody who has a draft: the model decides
    "julián sigue con lo de cancún",              # does not START with the verb
    "hola", "", "la de Julián"])
def test_anything_else_is_left_to_the_model(text):
    assert resume_shortcut(text, [JULIAN, ANA]) is None


@pytest.mark.parametrize("text, expected, data", [
    ("sigue lo de Julián, regresan el 5 de enero", [1], "regresan el 5 de enero"),
    ("Sigue con Ana: salen el 20 de diciembre, 40 mil en total", [2], "salen el 20 de diciembre, 40 mil en total"),
    ("retoma la de Ana; es con Mayoreo Sol", [2], "es con Mayoreo Sol"),
    ("lo de Ana: salen el 20 de diciembre y regresan el 27", [2], "salen el 20 de diciembre y regresan el 27"),   # no verb, but a reference and data
    ("la de Cancún, 55 mil en total", [1], "55 mil en total"),
    ("sigue, regresan el 5 de enero", [1, 2], "regresan el 5 de enero"),                                          # no name: every draft, the next step asks which
    ("sigue lo de Julián. Son 55 mil - con Mayoreo Sol", [1], "Son 55 mil - con Mayoreo Sol")])                  # only the FIRST separator cuts
def test_a_reference_followed_by_data_carries_the_data_with_it(text, expected, data):
    assert resume_shortcut(text, [JULIAN, ANA]) == Shortcut("resume_draft", {"draft_ids": expected, "text": data})


@pytest.mark.parametrize("text, expected, data", [
    ("sigue lo de Ana regresan el 5 de enero", [2], "regresan el 5 de enero"),
    ("sigue con Julián salen el 20 de diciembre 40 mil en total", [1], "salen el 20 de diciembre 40 mil en total"),
    ("retoma la de Ana es con Mayoreo Sol", [2], "es con Mayoreo Sol"),
    ("sigue lo de Ana Oaxaca 40 mil", [2], "40 mil"),                                    # a draft word that follows the name belongs to the reference
    ("continúa con lo de Julián Rivas el 5 de enero", [1], "5 de enero"),                # a filler word that follows the name is dropped
    ("sigue con la cotización de Julián para Cancún quedamos el lunes", [1], "quedamos el lunes"),
    ("sigue lo de Julián pago límite el 30 de noviembre", [1], "pago límite el 30 de noviembre")])  # "pago" is data here (a sale's deadline), not a payment request
def test_data_with_no_separator_at_all_is_cut_after_the_longest_reference(text, expected, data):
    """On WhatsApp nobody types the comma."""
    assert resume_shortcut(text, [JULIAN, ANA]) == Shortcut("resume_draft", {"draft_ids": expected, "text": data})


@pytest.mark.parametrize("text", [
    "sigue con el itinerario de Julián",              # a document request: nothing names a draft before "itinerario"
    "sigue con la cotización de Marisol",              # nobody has that draft: "Marisol" must not become data for every draft
    "sigue con eso regresan el 5 de enero",            # no word names a draft: too loose without a separator
    "sigue lo de Julián mándame el itinerario",        # data that asks for something else
    "sigue con Ana mándale el voucher",
    "sigue con Ana, mándale el voucher",               # the same, with a separator
    "sigue con Julián abonó 5 mil",                    # a payment
    "sigue lo de Julián Duarte regresan el 5",         # no draft is both
    "Ana regresan el 5 de enero", "lo de Ana regresan el 5 de enero"])  # no resume verb and no separator
def test_the_same_guards_hold_without_a_separator(text):
    assert resume_shortcut(text, [JULIAN, ANA]) is None


@pytest.mark.parametrize("text", [
    "lo de Ana", "la de Cancún", "el de Julián",                # a reference with no verb and no data is not enough to act
    "lo de: 40 mil", "la de, regresan el 5",                     # "lo de" naming nobody is not a reference either
    "Ana, regresan el 5 de enero", "Julián: salen el 20",        # a name alone is not a reference
    "lo de Marisol: salen el 20", "sigue lo de Marisol, 40 mil",  # names nobody who has a draft
    "el itinerario de Julián: mándamelo",                          # a document is not "lo de"
    "sigue lo de Julián Duarte, 40 mil"])                          # no draft is both
def test_a_reference_that_is_not_one_is_left_to_the_router(text):
    assert resume_shortcut(text, [JULIAN, ANA]) is None


def test_with_no_draft_there_is_nothing_to_resume():
    assert resume_shortcut("sigue lo de Julián", []) is None and resume_shortcut("sigue", []) is None


def test_every_word_it_names_must_be_in_the_draft_not_just_one():
    assert resume_shortcut("sigue lo de Julián Duarte", [JULIAN, ANA]) is None  # Julián is one draft, Duarte is the other: no draft is both


# --- the context ---

def draft(conn, who, client, destination="Cancún", *, age_days=0, status="open"):
    made = drafts.create_draft(conn, *who, OperationData(kind=Kind.QUOTE, primary_passenger=client, destination=destination))
    with conn.cursor() as cur:
        cur.execute("UPDATE drafts SET status = %s, updated_at = updated_at - make_interval(days => %s) WHERE id = %s", (status, age_days, made.id))
    conn.commit()
    return made.id


@pytest.fixture()
def who(conn):
    tenant = make_tenant(conn)
    return tenant, make_salesperson(conn, tenant)


def test_the_open_drafts_come_as_data_most_recently_touched_first_and_only_the_persons_own(conn, who):
    older, newer = draft(conn, who, "Ana Duarte Ruiz", "Oaxaca", age_days=2), draft(conn, who, "Julián Rivas Carmona")
    draft(conn, who, "Cerrada Cerrada", status="discarded")
    draft(conn, (who[0], make_salesperson(conn, who[0])), "De Otro Vendedor")
    refs = open_draft_refs(conn, *who)
    assert [(r.id, r.client, r.destination) for r in refs] == [(newer, "Julián Rivas Carmona", "Cancún"), (older, "Ana Duarte Ruiz", "Oaxaca")]
    assert read_context(conn, *who).drafts == refs


# --- the 24-hour window ---

def question(conn, who, kind=QuestionKind.COMPLETE_DRAFT, *, hours_old, draft_id=None, subject=None):
    subject = subject or {"flow": "register", "purpose": "field", "field": "price", "fields": ["price"], "draft_id": draft_id, "operation_kind": "quote",
                          "have": "Julián a Cancún", "note": None}
    qid, _ = afd.open_question(conn, *who, kind, subject, [], draft_id=draft_id)
    with conn.cursor() as cur:
        cur.execute("UPDATE pending_questions SET created_at = created_at - make_interval(hours => %s) WHERE id = %s", (hours_old, qid))
    conn.commit()
    return qid


def test_a_question_of_a_draft_captures_replies_for_24_hours_and_then_no_more_but_the_row_stays_open(conn, who):
    fresh = question(conn, who, hours_old=23)
    assert read_context(conn, *who).pending.id == fresh
    with conn.cursor() as cur:
        cur.execute("UPDATE pending_questions SET created_at = created_at - interval '2 hours' WHERE id = %s", (fresh,))
    conn.commit()
    assert read_context(conn, *who).pending is None and read_context(conn, *who).open_questions == 0
    with conn.cursor() as cur:
        cur.execute("SELECT status FROM pending_questions WHERE id = %s", (fresh,))
        assert cur.fetchone()[0] == "open"  # dormant, not discarded: the 7-day life (and the notices of PED-07) still hang from it


@pytest.mark.parametrize("kind", [QuestionKind.COMPLETE_DRAFT, QuestionKind.WHICH_CURRENCY, QuestionKind.FIX_WHAT, QuestionKind.WHICH_DRAFT])
def test_every_kind_of_a_registration_is_bounded(conn, who, kind):
    question(conn, who, kind, hours_old=30)
    assert read_context(conn, *who).pending is None


@pytest.mark.parametrize("kind", [QuestionKind.WHICH_OPERATION, QuestionKind.DOCUMENT_TYPE, QuestionKind.WHICH_DOCUMENT])
def test_the_questions_of_documents_keep_their_seven_days_they_have_no_way_back_yet(conn, who, kind):
    qid = question(conn, who, kind, hours_old=30, subject={"file_name": "a.pdf", "flow": "documents"})
    assert read_context(conn, *who).pending.id == qid


SUBJECT = {"lead": "Lead.", "ask": "¿Pregunta?", "amount": "$1", "change": "$2", "current": "$3", "target": "$4", "client": "Ana Duarte", "supplier": "Mayoreo Sol", "note": None}   # enough for any question to be written again


@pytest.mark.parametrize("kind", [QuestionKind.REMINDER_DATA, QuestionKind.WHICH_WHEN, QuestionKind.WHICH_REMINDER, QuestionKind.POSTPONE_WHEN, QuestionKind.REMINDER_FIELD,
                                  QuestionKind.SUPPLIER_DATA, QuestionKind.SUPPLIER_CHOICE, QuestionKind.WHICH_SUPPLIER, QuestionKind.WHICH_CONTACT])
def test_the_questions_of_reminders_and_suppliers_capture_for_three_hours_and_then_no_more_but_the_row_stays_open(conn, who, kind):
    fresh = question(conn, who, kind, hours_old=2, subject=SUBJECT)
    assert read_context(conn, *who).pending.id == fresh
    with conn.cursor() as cur:
        cur.execute("UPDATE pending_questions SET created_at = created_at - interval '2 hours' WHERE id = %s", (fresh,))
    conn.commit()
    assert read_context(conn, *who).pending is None and read_context(conn, *who).open_questions == 0
    with conn.cursor() as cur:
        cur.execute("SELECT status FROM pending_questions WHERE id = %s", (fresh,))
        assert cur.fetchone()[0] == "open"


@pytest.mark.parametrize("kind", [QuestionKind.AMOUNT_SCOPE, QuestionKind.WHICH_PAYMENT, QuestionKind.WHICH_FOR_TOTAL, QuestionKind.WHICH_SCOPE])
def test_the_questions_that_clarify_one_action_of_a_payment_or_a_change_capture_for_an_hour_not_for_a_day(conn, who, kind):
    """Changed on 2026-10-05 (they were bounded to 24 hours with their siblings): the question about a sale's date, left open from 14:07, was still capturing at 17:34. The question of a registration keeps
    its 24 hours (a draft is work in progress that waits); these clarify ONE action and a late answer applied to them is the costly mistake."""
    assert read_context(conn, *who).pending is None
    young = afd_question_minutes(conn, who, kind, minutes_old=40, subject=SUBJECT)
    assert read_context(conn, *who).pending.id == young
    afd_question_minutes(conn, who, kind, minutes_old=90, subject={**SUBJECT, "again": True})
    assert read_context(conn, *who).pending.id == young                       # the 90-minute-old one is not the pending question: only the young one captures


def afd_question_minutes(conn, who, kind, *, minutes_old, subject):
    qid, _ = afd.open_question(conn, *who, kind, subject, [])
    with conn.cursor() as cur:
        cur.execute("UPDATE pending_questions SET created_at = created_at - make_interval(mins => %s) WHERE id = %s", (minutes_old, qid))
    conn.commit()
    return qid


def test_the_question_of_an_uploaded_chat_keeps_its_seven_days_like_a_file_waiting_for_its_owner(conn, who):
    qid = question(conn, who, QuestionKind.MATERIAL_KIND, hours_old=30, subject={"flow": "register", "purpose": "chat_kind", "document_id": 1})
    assert read_context(conn, *who).pending.id == qid


# --- whole conversations ---

def dormant(scene, client="Julián Rivas Carmona"):
    """A registration that stopped at its question, two days ago."""
    scene.model.will(route(1), reading(**dict(FULL, client_name=got(client), return_date=NONE, price=NONE, price_basis="unknown", supplier=NONE)))
    scene.say(MESSAGE.replace("Julián Rivas Carmona", client))
    with scene.conn.cursor() as cur:
        cur.execute("UPDATE pending_questions SET created_at = created_at - interval '2 days' WHERE tenant_id = %s", (scene.tenant,))
        cur.execute("UPDATE drafts SET updated_at = updated_at - interval '2 days' WHERE tenant_id = %s", (scene.tenant,))
    scene.conn.commit()


def test_a_hello_after_a_reminder_question_nobody_answered_for_hours_is_greeted_like_any_hello(scene):
    """The real chat of 2026-10-02: a reminder question left at 15:13 and a "Hola" at 23:05 that got "No estoy seguro de lo que necesitas"."""
    afd.open_question(scene.conn, scene.tenant, scene.person, QuestionKind.REMINDER_DATA, {"flow": "reminders", "purpose": "data", "ask": "¿Para cuándo?", "lead": "Recordatorio", "text": "x", "intent": {}},
                      [])
    scene.conn.execute("UPDATE pending_questions SET created_at = created_at - interval '8 hours' WHERE tenant_id = %s", (scene.tenant,))
    scene.conn.commit()
    [(kind, body)] = scene.say("Hola")
    assert kind == "buttons" and "soy Voyage" in body["body"] and scene.model.calls == 0


def test_a_late_answer_is_no_longer_captured_and_resuming_brings_the_draft_back_without_the_model(scene):
    supplier(scene, "Mayoreo Sol")
    dormant(scene)
    calls = scene.model.calls
    asked = scene.say("Sigue lo de Julián")
    assert scene.model.calls == calls  # a shortcut: no router, no reading
    assert "Ya tengo la cotización de Julián Rivas Carmona a Cancún. Me falta la fecha de regreso" in bodies(asked)[0]
    assert scene.rows("SELECT count(*) FROM pending_questions WHERE tenant_id = %s AND status = 'open'") == [(1,)]  # the old one is closed, a fresh one asked

    scene.model.will(route(answers=AP.YES), reading(return_date=got("2027-01-01", "1 de enero"), price=got("55000", "55 mil"), price_basis="total",
                                                    supplier=got("Mayoreo Sol", "Mayoreo Sol")))
    proposed = scene.say("1 de enero, 55 mil, Mayoreo Sol")
    assert "Regreso: 1 ene 2027" in proposed[0][1]["body"] and "Precio: $55,000 MXN" in proposed[0][1]["body"]
    scene.say(button=proposal_button(proposed, "ok"))
    assert len(operations(scene)) == 1 and scene.rows("SELECT status FROM drafts WHERE tenant_id = %s") == [("confirmed",)]


def test_a_reply_to_a_question_older_than_the_window_does_not_attach_to_it(scene):
    dormant(scene)
    scene.model.will(route(answers=AP.NOT_APPLICABLE))  # no pending question any more: the router has nothing to answer
    scene.say("55 mil en total")
    assert scene.rows("SELECT payload->>'price' FROM drafts WHERE tenant_id = %s") == [(None,)]


def test_with_several_drafts_sigue_asks_which_and_a_tap_resumes_that_one(scene):
    supplier(scene, "Mayoreo Sol")
    dormant(scene, "Julián Rivas Carmona")
    dormant(scene, "Ana Duarte Ruiz")
    asked = scene.say("sigue")
    text = bodies(asked)[0]
    assert "Tienes varios borradores sin terminar. ¿Cuál retomo?" in text and "Julián Rivas Carmona a Cancún" in text and "Ana Duarte Ruiz a Cancún" in text
    assert "falta regreso, precio, proveedor" in text
    button = next(b["id"] for b in asked[0][1]["buttons"] if b["label"].startswith("Ana"))
    resumed = scene.say(button=button)
    assert "Ya tengo la cotización de Ana Duarte Ruiz a Cancún" in bodies(resumed)[0]
    assert scene.rows("SELECT count(*) FROM pending_questions WHERE tenant_id = %s AND status = 'open' AND data->'subject'->>'have' LIKE 'Ana%%'") == [(1,)]


def test_a_name_that_matches_one_of_several_drafts_resumes_it_directly(scene):
    dormant(scene, "Julián Rivas Carmona")
    dormant(scene, "Ana Duarte Ruiz")
    resumed = scene.say("retoma la de Ana")
    assert "Ya tengo la cotización de Ana Duarte Ruiz a Cancún" in bodies(resumed)[0] and "Tienes varios" not in bodies(resumed)[0]


def test_resuming_a_draft_that_is_complete_shows_its_summary_again(scene):
    supplier(scene, "Mayoreo Sol")
    scene.model.will(route(1), reading(**FULL))
    scene.say(MESSAGE)
    with scene.conn.cursor() as cur:
        cur.execute("UPDATE proposals SET expires_at = now() - interval '1 hour' WHERE tenant_id = %s", (scene.tenant,))  # the summary lapsed (24 h)
    scene.conn.commit()
    shown = scene.say("sigue con la de Julián")
    assert shown[0][0] == "buttons" and "Julián Rivas Carmona" in shown[0][1]["body"] and "¿La registro así?" in shown[0][1]["body"]


def test_there_is_nothing_to_resume_for_a_closed_or_expired_draft_and_the_shortcut_does_not_fire(scene):
    dormant(scene)
    with scene.conn.cursor() as cur:
        cur.execute("UPDATE drafts SET status = 'discarded' WHERE tenant_id = %s", (scene.tenant,))
    scene.conn.commit()
    scene.model.will(route(answers=AP.NOT_APPLICABLE))
    said = scene.say("sigue lo de Julián")  # no draft: the model reads it (here: nothing to act on)
    assert "Ya tengo la cotización" not in bodies(said)[0]


def test_another_salespersons_draft_is_never_offered(scene):
    other = make_salesperson(scene.conn, scene.tenant)
    drafts.create_draft(scene.conn, scene.tenant, other, OperationData(kind=Kind.QUOTE, primary_passenger="Julián Rivas Carmona", destination="Cancún"))
    scene.model.will(route(answers=AP.NOT_APPLICABLE))
    said = scene.say("sigue lo de Julián")
    assert "Ya tengo la cotización" not in bodies(said)[0] and "borradores" not in bodies(said)[0]


def test_the_choice_question_is_a_normal_question_a_typed_number_picks_the_option_in_the_order_shown(scene):
    dormant(scene, "Julián Rivas Carmona")
    dormant(scene, "Ana Duarte Ruiz")  # the most recently touched is listed first
    asked = scene.say("sigue")
    assert bodies(asked)[0].index("1. Ana Duarte Ruiz") < bodies(asked)[0].index("2. Julián Rivas Carmona")
    resumed = scene.say("2")
    assert "Ya tengo la cotización de Julián Rivas Carmona" in bodies(resumed)[0]


# --- a resume that carries data: it goes INTO the draft that was referred to (the real router sent it to a new one) ---

def draft_count(scene):
    return scene.rows("SELECT count(*) FROM drafts WHERE tenant_id = %s")[0][0]


def test_data_that_comes_with_the_reference_goes_into_that_draft_and_no_second_draft_is_made(scene):
    supplier(scene, "Mayoreo Sol")
    dormant(scene)
    calls = scene.model.calls
    scene.model.will(reading(return_date=got("2027-01-05", "regresan el 5 de enero")))  # the ONLY model call: the reading of the data (no router)
    asked = scene.say("Sigue lo de Julián, regresan el 5 de enero")
    assert scene.model.calls == calls + 1
    assert draft_count(scene) == 1 and scene.rows("SELECT payload->>'return_date' FROM drafts WHERE tenant_id = %s") == [("2027-01-05",)]
    assert "Ya tengo la cotización de Julián Rivas Carmona a Cancún. Me falta el precio total del viaje, para todos y el proveedor." in bodies(asked)[0]
    shown = scene.model.shown[-1]
    assert "Context: the text is the salesperson's REPLY" in shown and '"la fecha de regreso"' in shown and shown.endswith('Text: "regresan el 5 de enero"')


def test_all_the_data_in_the_phrase_completes_the_draft_and_shows_the_summary(scene):
    supplier(scene, "Mayoreo Sol")
    dormant(scene)
    scene.model.will(reading(return_date=got("2027-01-05", "5 de enero"), price=got("55000", "55 mil en total"), price_basis="total",
                             supplier=got("Mayoreo Sol", "Mayoreo Sol")))
    proposed = scene.say("lo de Julián: 5 de enero, 55 mil en total, con Mayoreo Sol")
    assert proposed[0][0] == "buttons" and "Regreso: 5 ene 2027" in proposed[0][1]["body"] and "Precio: $55,000 MXN" in proposed[0][1]["body"]
    scene.say(button=proposal_button(proposed, "ok"))
    assert len(operations(scene)) == 1 and draft_count(scene) == 1


def test_with_several_drafts_the_data_waits_for_the_choice_and_then_goes_into_the_chosen_one(scene):
    supplier(scene, "Mayoreo Sol")
    dormant(scene, "Julián Rivas Carmona")
    dormant(scene, "Ana Duarte Ruiz")
    calls = scene.model.calls
    asked = scene.say("sigue, regresan el 5 de enero")
    assert "¿Cuál retomo?" in bodies(asked)[0] and scene.model.calls == calls  # nothing is read until it is known whose it is
    button = next(b["id"] for b in asked[0][1]["buttons"] if b["label"].startswith("Julián"))
    scene.model.will(reading(return_date=got("2027-01-05", "regresan el 5 de enero")))
    resumed = scene.say(button=button)
    assert "Ya tengo la cotización de Julián Rivas Carmona" in bodies(resumed)[0]
    assert scene.rows("SELECT payload->>'primary_passenger', payload->>'return_date' FROM drafts WHERE tenant_id = %s ORDER BY id") == [
        ("Julián Rivas Carmona", "2027-01-05"), ("Ana Duarte Ruiz", None)]  # the other draft is untouched


def test_a_reference_with_words_that_turn_out_to_be_no_data_just_asks_again_without_a_note(scene):
    dormant(scene)
    scene.model.will(reading())
    asked = scene.say("sigue lo de Julián, gracias")
    assert "No pude leer" not in bodies(asked)[0] and "Ya tengo la cotización de Julián Rivas Carmona" in bodies(asked)[0]
    assert draft_count(scene) == 1


def test_a_spend_limit_while_reading_the_data_is_said_and_the_draft_is_left_as_it_was(scene):
    from staff_bot_v2 import spend
    dormant(scene)
    scene.model.will(spend.BudgetExceeded("daily cap"))
    said = scene.say("sigue lo de Julián, regresan el 5 de enero")
    assert "Algo falló de mi lado" in bodies(said)[0] and draft_count(scene) == 1
    assert scene.rows("SELECT payload->>'return_date' FROM drafts WHERE tenant_id = %s") == [(None,)]


def test_data_typed_with_no_comma_goes_into_the_referred_draft_without_the_router(scene):
    dormant(scene)
    calls = scene.model.calls
    scene.model.will(reading(return_date=got("2027-01-05", "regresan el 5 de enero")))  # the only model call
    asked = scene.say("sigue lo de Julián regresan el 5 de enero")
    assert scene.model.calls == calls + 1 and draft_count(scene) == 1
    assert scene.rows("SELECT payload->>'return_date' FROM drafts WHERE tenant_id = %s") == [("2027-01-05",)]
    assert scene.model.shown[-1].endswith('Text: "regresan el 5 de enero"')  # the model sees the data, not the reference
    assert "Ya tengo la cotización de Julián Rivas Carmona a Cancún" in bodies(asked)[0]


def test_a_request_about_a_document_is_not_taken_as_a_resume_even_with_a_draft_of_that_client(scene):
    dormant(scene)
    scene.model.will(route(answers=AP.NOT_APPLICABLE))  # the router gets it (nothing to send here: the operation does not exist)
    scene.say("sigue con el itinerario de Julián")
    assert scene.model.calls >= 2 and draft_count(scene) == 1
    assert scene.rows("SELECT payload->>'return_date' FROM drafts WHERE tenant_id = %s") == [(None,)]
