# -*- coding: utf-8 -*-
"""A typed "1" answers the NEWEST thing the bot said. First real use (2026-09-30): a question left unanswered from the test before stayed open (7 days), so the "1" that
confirms a fresh summary went to the router, which doubted and asked "¿a cuál te refieres?". The text channel sends the buttons as "Responde: 1) Confirmar ...", so a typed
digit is how a proposal is confirmed today."""
import os

import pytest

from staff_bot_v2 import confirm
from staff_bot_v2.contracts import AnswersPending as AP
from staff_bot_v2.nodes import ask_for_data as afd
from staff_bot_v2.nodes.ask_for_data import Option, QuestionKind
from staff_bot_v2.nodes.read_context import read_context
from staff_bot_v2.tests._factories import make_salesperson, make_tenant
from staff_bot_v2.tests.test_register_flow import FULL, MESSAGE, NONE, bodies, conn, got, link_secret, operations, reading, scene, supplier  # noqa: F401
from staff_bot_v2.tests.test_turn import route

DSN = os.environ.get("STAFF_BOT_DEV_DATABASE_URL")


def age(scene, table, **where):
    """Makes every row of the franchise in `table` a day older (what a question left over from yesterday looks like)."""
    with scene.conn.cursor() as cur:
        cur.execute(f"UPDATE {table} SET created_at = created_at - interval '1 day' WHERE tenant_id = %s", (scene.tenant,))
    scene.conn.commit()


def stale_question_from_yesterday(scene):
    """A registration that stopped asking for its price, answered never, a day ago."""
    scene.model.will(route(1), reading(**dict(FULL, client_name=got("Marisol Ruiz Vega"), price=NONE, price_basis="unknown")))
    asked = scene.say(MESSAGE.replace("Julián Rivas Carmona", "Marisol Ruiz Vega"))
    age(scene, "pending_questions")
    return asked


def test_an_old_unanswered_question_does_not_steal_the_one_that_confirms_todays_summary(scene):
    supplier(scene, "Mayoreo Sol")
    stale_question_from_yesterday(scene)
    scene.model.will(route(1), reading(**FULL))
    proposed = scene.say(MESSAGE)
    assert proposed[0][0] == "buttons"  # the summary with its three buttons (sent as "Responde: 1) Confirmar ..." on the text channel)
    calls = scene.model.calls
    confirmed = scene.say("1")  # exactly what the person typed
    assert scene.model.calls == calls  # no router, no model: the digit is the confirmation
    assert "Listo, registré la cotización de Julián Rivas Carmona" in bodies(confirmed)[0] and len(operations(scene)) == 1


def test_a_typed_yes_fix_and_discard_work_too_with_an_old_question_open(scene):
    supplier(scene, "Mayoreo Sol")
    stale_question_from_yesterday(scene)
    scene.model.will(route(1), reading(**FULL))
    scene.say(MESSAGE)
    assert "¿Qué quieres corregir?" in bodies(scene.say("2"))[0]
    scene.model.will(route(answers=AP.YES), reading(price=got("52000", "52 mil"), price_basis="total"))
    scene.say("el precio total es 52 mil")
    assert "la descarté" in bodies(scene.say("3"))[0] and operations(scene) == []


def test_a_question_asked_AFTER_the_summary_is_what_a_typed_one_answers_and_it_confirms_nothing(scene):
    supplier(scene, "Mayoreo Sol")
    scene.model.will(route(1), reading(**FULL))
    scene.say(MESSAGE)  # the summary, still waiting
    scene.model.will(route(1), reading(**dict(FULL, client_name=got("Marisol Ruiz Vega"), price=NONE, price_basis="unknown")))
    scene.say(MESSAGE.replace("Julián Rivas Carmona", "Marisol Ruiz Vega"))  # a NEWER thing: a question about Marisol's price
    scene.model.will(route(answers=AP.YES), reading())
    said = scene.say("1")  # it answers the question (nothing readable in it), it does NOT confirm Julián's summary
    assert operations(scene) == [] and "No pude leer" in bodies(said)[0]


def test_the_summary_can_still_be_confirmed_by_its_button_after_a_newer_question(scene):
    supplier(scene, "Mayoreo Sol")
    scene.model.will(route(1), reading(**FULL))
    proposed = scene.say(MESSAGE)
    scene.model.will(route(1), reading(**dict(FULL, client_name=got("Marisol Ruiz Vega"), price=NONE, price_basis="unknown")))
    scene.say(MESSAGE.replace("Julián Rivas Carmona", "Marisol Ruiz Vega"))
    button = next(b["id"] for b in proposed[0][1]["buttons"] if b["label"] == "Confirmar")
    assert "Listo, registré" in bodies(scene.say(button=button))[0] and len(operations(scene)) == 1


def test_an_answer_that_is_not_a_yes_still_reaches_the_older_question(scene):
    """With a fresh summary open AND an older question with options, "rivas" is not a yes / fix / discard: it is the question's option."""
    tenant = make_tenant(scene.conn)
    person = make_salesperson(scene.conn, tenant)
    afd.open_question(scene.conn, tenant, person, QuestionKind.WHICH_OPERATION, {"file_name": "a.pdf"}, [Option("1", "Marisol Ruiz", "Cancún"), Option("2", "Julián Rivas", "Japón")])
    with scene.conn.cursor() as cur:
        cur.execute("UPDATE pending_questions SET created_at = created_at - interval '1 day' WHERE tenant_id = %s", (tenant,))
    scene.conn.commit()
    confirm.create_proposal(scene.conn, tenant, person, "register_operation", {"a": 1})
    found = read_context(scene.conn, tenant, person)
    assert found.open_proposal is not None and found.pending is not None  # both open: the summary is the newest
    from staff_bot_v2.nodes.shortcuts import resolve_shortcut
    from staff_bot_v2.understand import _pending_to_dict  # noqa: F401
    shortcut = resolve_shortcut(text="rivas", button_id=None, pending=found.pending, queue=[], has_files=False, open_proposal=found.open_proposal)
    assert shortcut.route == "resume_pending"
    assert resolve_shortcut(text="1", button_id=None, pending=found.pending, queue=[], has_files=False, open_proposal=found.open_proposal).route == "confirm_proposal"


# --- read_context: which one is the newest ---

def test_read_context_reports_the_proposal_only_when_no_question_came_after_it(conn):
    tenant = make_tenant(conn)
    person = make_salesperson(conn, tenant)

    def shift(table, seconds):
        with conn.cursor() as cur:
            cur.execute(f"UPDATE {table} SET created_at = created_at + make_interval(secs => %s) WHERE tenant_id = %s", (seconds, tenant))
        conn.commit()

    afd.open_question(conn, tenant, person, QuestionKind.DOCUMENT_TYPE, {"file_name": "a.pdf"}, [Option("x", "X")])
    proposal = confirm.create_proposal(conn, tenant, person, "register_operation", {"a": 1})
    shift("pending_questions", -3600)  # the question is OLDER than the summary
    assert read_context(conn, tenant, person).open_proposal == proposal.id
    shift("pending_questions", 7200)   # now the question is NEWER
    assert read_context(conn, tenant, person).open_proposal is None
    assert read_context(conn, tenant, person).pending is not None  # it is still the pending question
