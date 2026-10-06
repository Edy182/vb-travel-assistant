# -*- coding: utf-8 -*-
"""A turn that runs AGAIN leaves no duplicates (constitution 4; LangGraph re-runs a node on recovery, so its effects must tolerate it). When it happens
here: the worker dies mid-turn and the inbox lease requeues the burst. What must NOT happen: two open questions (the buttons of the message that went out
would point at a question that is no longer the latest), two drafts of one message, a second reading of the model (it costs, and may answer differently)."""
import os

import pytest

from staff_bot_v2 import drafts
from staff_bot_v2.nodes import ask_for_data as afd
from staff_bot_v2.nodes.ask_for_data import Option, QuestionKind
from staff_bot_v2.operation_data import Kind, OperationData
from staff_bot_v2.tests._factories import make_salesperson, make_tenant
from staff_bot_v2.tests.test_register_flow import FULL, MESSAGE, NONE, conn, link_secret, reading, scene, supplier  # noqa: F401
from staff_bot_v2.tests.test_turn import route

DSN = os.environ.get("STAFF_BOT_DEV_DATABASE_URL")
OPS = [Option("1", "Marisol Ruiz", "Cancún"), Option("2", "Julián Rivas", "Japón")]
SUBJECT = {"file_name": "a.pdf"}


@pytest.fixture()
def who(conn):
    tenant = make_tenant(conn)
    return tenant, make_salesperson(conn, tenant)


def open_count(conn, who):
    with conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM pending_questions WHERE tenant_id = %s AND vendedor_id = %s AND status = 'open'", who)
        return cur.fetchone()[0]


def ask(conn, who, subject=SUBJECT, options=OPS, kind=QuestionKind.WHICH_OPERATION):
    return afd.open_question(conn, who[0], who[1], kind, subject, options)


# --- questions: the same open question is THE question ---

def test_asking_the_same_open_question_twice_is_one_row_with_the_same_id_in_the_same_buttons(conn, who):
    """A turn that runs again: the SAME message is in flight both times (the key of the turn), so the second ask finds the first one's question."""
    tenant, person = who
    with conn.cursor() as cur:
        cur.execute("INSERT INTO inbox (tenant_id, vendedor_id, text, claimed_at) VALUES (%s, %s, 'mensaje', now())", (tenant, person))
    conn.commit()
    first, again = ask(conn, who), ask(conn, who)
    assert again == first and open_count(conn, who) == 1


@pytest.mark.parametrize("subject, options, kind", [
    ({"file_name": "b.pdf"}, OPS, QuestionKind.WHICH_OPERATION),
    (SUBJECT, OPS[:1], QuestionKind.WHICH_OPERATION),
    (SUBJECT, OPS, QuestionKind.DOCUMENT_TYPE)])
def test_anything_different_is_another_question(conn, who, subject, options, kind):
    first = ask(conn, who)
    second = ask(conn, who, subject, options, kind)
    assert second[0] != first[0] and open_count(conn, who) == 2


def test_once_answered_the_same_question_can_be_asked_again_as_a_new_one(conn, who):
    first = ask(conn, who)[0]
    afd.resolve_question(conn, who[0], first)
    assert ask(conn, who)[0] != first and open_count(conn, who) == 1


def test_another_persons_or_franchises_identical_question_is_its_own(conn, who):
    tenant, person = who
    mine = ask(conn, who)[0]
    colleague = ask(conn, (tenant, make_salesperson(conn, tenant)))[0]
    other = make_tenant(conn)
    stranger = ask(conn, (other, make_salesperson(conn, other)))[0]
    assert len({mine, colleague, stranger}) == 3


def test_an_expired_question_is_not_reused(conn, who):
    first = ask(conn, who)[0]
    with conn.cursor() as cur:
        cur.execute("UPDATE pending_questions SET expires_at = now() - interval '1 minute' WHERE id = %s", (first,))
    conn.commit()
    assert ask(conn, who)[0] != first


# --- drafts: one per turn, by construction ---

def data(**kw):
    return OperationData(**{**dict(kind=Kind.QUOTE, primary_passenger="Julián Rivas Carmona", destination="Cancún"), **kw})


def draft_count(conn, who):
    with conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM drafts WHERE tenant_id = %s AND vendedor_id = %s", who)
        return cur.fetchone()[0]


def test_the_database_allows_one_draft_per_turn_and_a_second_create_returns_the_first(conn, who):
    first = drafts.create_draft(conn, *who, data(), turn_key="SM1")
    again = drafts.create_draft(conn, *who, data(destination="Otro"), turn_key="SM1")  # a re-run may even read something different
    assert again.id == first.id and again.data.destination == "Cancún" and draft_count(conn, who) == 1


def test_a_draft_with_no_turn_key_is_never_deduplicated_and_two_turns_make_two(conn, who):
    made = [drafts.create_draft(conn, *who, data()), drafts.create_draft(conn, *who, data()),
            drafts.create_draft(conn, *who, data(), turn_key="SM1"), drafts.create_draft(conn, *who, data(), turn_key="SM2")]
    assert len({d.id for d in made}) == 4


def test_the_same_turn_key_of_another_person_or_franchise_is_another_draft(conn, who):
    tenant, person = who
    mine = drafts.create_draft(conn, tenant, person, data(), turn_key="SM9")
    colleague = drafts.create_draft(conn, tenant, make_salesperson(conn, tenant), data(), turn_key="SM9")
    other = make_tenant(conn)
    stranger = drafts.create_draft(conn, other, make_salesperson(conn, other), data(), turn_key="SM9")
    assert len({mine.id, colleague.id, stranger.id}) == 3


def test_find_by_turn_reports_the_status_and_nothing_for_an_unkeyed_or_unknown_turn(conn, who):
    made = drafts.create_draft(conn, *who, data(), turn_key="SM3")
    assert drafts.find_by_turn(conn, *who, "SM3")[1] == "open"
    drafts.close_draft(conn, *who, made.id, "discarded")
    assert drafts.find_by_turn(conn, *who, "SM3")[1] == "discarded"
    assert drafts.find_by_turn(conn, *who, None) is None and drafts.find_by_turn(conn, *who, "SM-none") is None


# --- a whole turn, run twice through the graph ---

def invoke(scene, sid, text):
    scene.graph.invoke({"user": scene.person_state(), "input": {"sid": sid, "text": text, "channel_source": "text", "received_at": "2026-09-29T12:00:00Z"},
                        "control": {"trace_id": "t", "errors": [], "retries": 0}})


def test_a_registration_turn_that_runs_again_leaves_one_draft_one_question_one_message_and_reads_once(scene):
    supplier(scene, "Mayoreo Sol")
    scene.model.will(route(1), reading(**dict(FULL, price=NONE, price_basis="unknown")), route(1))  # the router answers both runs; the READING only once
    invoke(scene, "SM-REPLAY", MESSAGE)
    invoke(scene, "SM-REPLAY", MESSAGE)
    assert scene.rows("SELECT count(*) FROM drafts WHERE tenant_id = %s") == [(1,)]
    assert scene.rows("SELECT count(*) FROM pending_questions WHERE tenant_id = %s AND status = 'open'") == [(1,)]
    assert scene.rows("SELECT count(*) FROM outbox WHERE tenant_id = %s") == [(1,)]  # the turn's outbox key already deduped the message; the question behind it is now the same too
    assert scene.model.calls == 3  # router, reading, router: no second reading


def test_a_replayed_turn_whose_draft_was_closed_meanwhile_makes_nothing_new(scene):
    supplier(scene, "Mayoreo Sol")
    scene.model.will(route(1), reading(**FULL), route(1))
    invoke(scene, "SM-R2", MESSAGE)
    with scene.conn.cursor() as cur:
        cur.execute("UPDATE drafts SET status = 'discarded' WHERE tenant_id = %s", (scene.tenant,))
        cur.execute("UPDATE proposals SET status = 'discarded' WHERE tenant_id = %s", (scene.tenant,))
    scene.conn.commit()
    invoke(scene, "SM-R2", MESSAGE)
    assert scene.rows("SELECT count(*) FROM drafts WHERE tenant_id = %s") == [(1,)]
    assert scene.rows("SELECT count(*) FROM proposals WHERE tenant_id = %s AND status = 'pending'") == [(0,)]
