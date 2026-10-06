# -*- coding: utf-8 -*-
"""Tests for nodes/read_context.py against a real Postgres. Every source is
checked for isolation: another salesperson's or another franchise's rows never
show up."""
import os

import pytest
from psycopg.types.json import Jsonb

from staff_bot_v2 import outbound
from staff_bot_v2.nodes import ask_for_data as afd
from staff_bot_v2.nodes.ask_for_data import Option, QuestionKind
from staff_bot_v2.nodes.read_context import (
    LAST_BOT_MAX_AGE_MINUTES, MAX_LAST_BOT_CHARS, default_draft_summary, read_context,
)
from staff_bot_v2.tests._factories import make_salesperson, make_tenant

DSN = os.environ.get("STAFF_BOT_DEV_DATABASE_URL")
OPS = [Option("101", "Marisol Ruiz", "Cancún"), Option("205", "Julián Rivas Carmona", "Japón")]
SUBJECT = {"file_name": "itinerario_japon.pdf"}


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


def _ask(conn, who, kind=QuestionKind.WHICH_OPERATION, subject=SUBJECT, options=OPS):
    tenant, person = who
    return afd.save_pending_question(conn, tenant, person, kind, subject, options)


def _say(conn, who, body, message_type="text", key=None, minutes_ago=0):
    tenant, person = who
    queued = outbound.enqueue_message(conn, tenant, person, "5215500000000", message_type, body,
                                      idempotency_key=key or f"k-{os.urandom(4).hex()}")
    if minutes_ago:
        with conn.cursor() as cur:
            cur.execute("UPDATE outbox SET created_at = now() - make_interval(mins => %s) WHERE id = %s",
                        (minutes_ago, queued["id"]))
        conn.commit()
    return queued["id"]


def _draft(conn, who, goal="sale", payload=None, status="open", expires="NULL"):
    tenant, person = who
    with conn.cursor() as cur:
        cur.execute(f"INSERT INTO drafts (tenant_id, vendedor_id, goal, payload, status, expires_at) "
                    f"VALUES (%s, %s, %s, %s, %s, {expires}) RETURNING id",
                    (tenant, person, goal, Jsonb(payload or {}), status))
        draft_id = cur.fetchone()[0]
    conn.commit()
    return draft_id


def _read(conn, who, **kw):
    return read_context(conn, *who, **kw)


# --- nothing yet ---

def test_a_salesperson_with_nothing_pending_gets_an_empty_context(conn, who):
    ctx = _read(conn, who)
    assert ctx.pending is None and ctx.open_questions == 0
    assert (ctx.router.pending_question, ctx.router.last_bot, ctx.router.open_drafts) == (None, None, ())
    assert (ctx.router.channel_source, ctx.router.file_names) == ("text", ())


def test_the_channel_and_the_file_names_pass_through(conn, who):
    ctx = _read(conn, who, channel_source="audio", file_names=("a.pdf", "b.jpg"))
    assert ctx.router.channel_source == "audio" and ctx.router.file_names == ("a.pdf", "b.jpg")


# --- the pending question ---

def test_the_pending_question_is_rendered_exactly_as_the_person_saw_it(conn, who):
    qid = _ask(conn, who)
    ctx = _read(conn, who)
    shown = afd.build_question(QuestionKind.WHICH_OPERATION, SUBJECT, OPS, question_id=qid)[0].body
    assert ctx.pending.id == qid and ctx.pending.text == shown == ctx.router.pending_question
    assert ctx.pending.kind == QuestionKind.WHICH_OPERATION and ctx.pending.options == tuple(OPS)


def test_the_latest_open_question_wins_and_all_are_counted(conn, who):
    _ask(conn, who)
    latest = _ask(conn, who, kind=QuestionKind.DOCUMENT_TYPE, subject={"file_name": "b.jpg"}, options=[])
    ctx = _read(conn, who)
    assert ctx.pending.id == latest and ctx.open_questions == 2


def test_questions_on_hold_resolved_or_expired_never_capture_a_reply(conn, who):
    tenant, person = who
    on_hold, resolved, expired = _ask(conn, who), _ask(conn, who), _ask(conn, who)
    afd.put_question_on_hold(conn, tenant, on_hold)
    afd.resolve_question(conn, tenant, resolved)
    with conn.cursor() as cur:
        cur.execute("UPDATE pending_questions SET expires_at = now() - interval '1 minute' WHERE id = %s", (expired,))
    conn.commit()
    ctx = _read(conn, who)
    assert ctx.pending is None and ctx.open_questions == 0


def test_another_salespersons_or_franchises_questions_are_invisible(conn, who):
    tenant, person = who
    _ask(conn, (tenant, make_salesperson(conn, tenant)))
    stranger = make_tenant(conn)
    _ask(conn, (stranger, make_salesperson(conn, stranger)))
    assert _read(conn, who).pending is None


# --- the bot's last message ---

def test_the_last_message_is_shown_when_it_is_recent(conn, who):
    _say(conn, who, {"body": "Listo, cambié a Marisol el nombre de la venta."})
    assert _read(conn, who).router.last_bot == "Listo, cambié a Marisol el nombre de la venta."


def test_only_the_most_recent_text_message_counts_and_attachments_are_skipped(conn, who):
    _say(conn, who, {"body": "primero"}, key="a")
    _say(conn, who, {"body": "segundo"}, key="b")
    _say(conn, who, {"url": "https://u.test/d/1", "name": "a.pdf"}, message_type="attachment", key="c")
    assert _read(conn, who).router.last_bot == "segundo"


def test_the_three_messages_before_the_last_one_come_too_newest_first_and_only_the_recent_ones(conn, who):
    """Document 20, sheet 1: the router sees "the last four lines" (the last one and up to three before it)."""
    _say(conn, who, {"body": "hace una hora"}, key="old", minutes_ago=90)        # outside the window: never shown
    for index, text in enumerate(("uno", "dos", "tres", "cuatro", "cinco")):
        _say(conn, who, {"body": text}, key=f"n{index}")
    router = _read(conn, who).router
    assert router.last_bot == "cinco" and router.earlier_bot == ("cuatro", "tres", "dos")


def test_with_one_message_only_there_are_no_earlier_ones_so_the_prompt_is_what_it_always_was(conn, who):
    _say(conn, who, {"body": "solo uno"})
    router = _read(conn, who).router
    assert router.earlier_bot == ()
    from staff_bot_v2.nodes.classify_request import build_user_prompt
    assert "earlier" not in build_user_prompt("y la franquicia", router)


def test_when_the_last_thing_said_is_the_pending_question_no_earlier_lines_are_shown_either(conn, who):
    _say(conn, who, {"body": "antes"}, key="before")
    qid = _ask(conn, who)
    _say(conn, who, {"body": "¿De quién es?", "buttons": [{"id": f"p:{qid}:0", "label": "Uno"}]}, message_type="buttons", key="q")
    router = _read(conn, who).router
    assert router.last_bot is None and router.earlier_bot == ()


def test_buttons_and_lists_count_by_their_body(conn, who):
    _say(conn, who, {"body": "¿Cuál te mando?", "buttons": [{"id": "x", "label": "Uno"}]}, message_type="buttons")
    assert _read(conn, who).router.last_bot == "¿Cuál te mando?"


def test_an_old_message_is_immediate_context_no_more(conn, who):
    _say(conn, who, {"body": "de hace un rato"}, minutes_ago=LAST_BOT_MAX_AGE_MINUTES + 5)
    assert _read(conn, who).router.last_bot is None
    _say(conn, who, {"body": "de hace poco"}, key="fresh", minutes_ago=LAST_BOT_MAX_AGE_MINUTES - 5)
    assert _read(conn, who).router.last_bot == "de hace poco"


def test_a_long_message_is_cut_and_whitespace_collapsed(conn, who):
    _say(conn, who, {"body": "palabra   \n " * 200})
    last = _read(conn, who).router.last_bot
    assert len(last) == MAX_LAST_BOT_CHARS and "\n" not in last and "  " not in last


def test_the_last_message_is_not_repeated_when_it_is_the_pending_question(conn, who):
    qid = _ask(conn, who)
    buttons = afd.build_question(QuestionKind.WHICH_OPERATION, SUBJECT, OPS, question_id=qid)[0]
    _say(conn, who, buttons.model_dump(), message_type="buttons")
    ctx = _read(conn, who)
    assert ctx.router.pending_question is not None and ctx.router.last_bot is None


def test_an_unrelated_last_message_is_still_shown_next_to_a_pending_question(conn, who):
    _ask(conn, who)
    _say(conn, who, {"body": "Listo, guardé el voucher."})
    ctx = _read(conn, who)
    assert ctx.router.pending_question is not None and ctx.router.last_bot == "Listo, guardé el voucher."


def test_other_peoples_messages_are_invisible(conn, who):
    tenant, person = who
    _say(conn, (tenant, make_salesperson(conn, tenant)), {"body": "de otro vendedor"})
    stranger = make_tenant(conn)
    _say(conn, (stranger, make_salesperson(conn, stranger)), {"body": "de otra franquicia"})
    assert _read(conn, who).router.last_bot is None


# --- the open drafts ---

def test_open_drafts_are_summarized_newest_first_and_at_most_five(conn, who):
    for i in range(7):
        _draft(conn, who, "quote", {"client_name": f"Cliente {i}", "destination": "Oaxaca"})
    drafts = _read(conn, who).router.open_drafts
    assert len(drafts) == 5 and drafts[0] == "Cotización en curso: Cliente 6, Oaxaca"


def test_confirmed_discarded_and_expired_drafts_are_not_open(conn, who):
    _draft(conn, who, status="confirmed")
    _draft(conn, who, status="discarded")
    _draft(conn, who, expires="now() - interval '1 hour'")
    assert _read(conn, who).router.open_drafts == ()


def test_another_salespersons_drafts_are_invisible(conn, who):
    tenant, _ = who
    _draft(conn, (tenant, make_salesperson(conn, tenant)))
    assert _read(conn, who).router.open_drafts == ()


@pytest.mark.parametrize("goal, payload, expected", [
    ("quote", {}, "Cotización en curso"), ("sale", {"client_name": "Julián"}, "Venta en curso: Julián"),
    ("quote", {"primary_passenger": "Julián Rivas", "destination": "Cancún"}, "Cotización en curso: Julián Rivas, Cancún"),  # what the register flow saves
    ("conversion", {"client": "Marisol", "destination": "Cancún"}, "Conversión a venta en curso: Marisol, Cancún"),
    ("other", {}, "Borrador en curso"),
])
def test_the_default_draft_summary_uses_only_what_is_certain(goal, payload, expected):
    assert default_draft_summary(goal, payload) == expected


def test_the_draft_summary_can_be_replaced(conn, who):
    _draft(conn, who, "sale", {"client_name": "Julián"})
    drafts = _read(conn, who, summarize_draft=lambda goal, payload: f"{goal}!{payload['client_name']}").router.open_drafts
    assert drafts == ("sale!Julián",)


# --- the open proposal ---

def test_the_open_proposal_is_reported_until_it_is_no_longer_pending(conn, who):
    from staff_bot_v2 import confirm
    tenant, person = who
    assert _read(conn, who).open_proposal is None
    proposal = confirm.create_proposal(conn, tenant, person, "register_operation", {"a": 1})
    assert _read(conn, who).open_proposal == proposal.id
    confirm.discard(conn, tenant, person, proposal.id)
    assert _read(conn, who).open_proposal is None


def test_another_salespersons_proposal_is_invisible(conn, who):
    from staff_bot_v2 import confirm
    tenant, _ = who
    confirm.create_proposal(conn, tenant, make_salesperson(conn, tenant), "register_operation", {"a": 2})
    assert _read(conn, who).open_proposal is None


# --- the franchise's latest operations, with what was paid (document 20, sheet 1) ---

def test_the_latest_operations_say_what_was_paid_and_stay_inside_the_franchise(conn):
    from datetime import date
    from decimal import Decimal
    from staff_bot_v2.nodes.payment_tools import record_payment
    from staff_bot_v2.tests.test_convert_quote import quote
    tenant, person = make_tenant(conn), None
    person = make_salesperson(conn, tenant)
    other = make_tenant(conn)
    other_person = make_salesperson(conn, other)
    usd = quote(conn, tenant, person, "Javier Duarte Carmona", "Japón", kind="sale", price="15988")
    conn.execute("UPDATE operations SET currency = 'USD' WHERE id = %s", (usd,))
    conn.commit()
    record_payment(conn, tenant, person, operation_id=usd, amount=Decimal("15988"), pay_date=date(2026, 9, 10), idempotency_key="rc-1")
    quote(conn, tenant, person, "Marisol Ruiz", "Cancún", price="30000")
    quote(conn, other, other_person, "Alguien de Otra", "Roma", price="1")                          # another franchise: never shown
    lines = read_context(conn, tenant, person).router.recent_operations
    assert "Javier Duarte Carmona, Japón: venta 15,988 USD, pagado 15,988 USD" in lines
    assert "Marisol Ruiz, Cancún: cotización 30,000 MXN" in lines and not any("Otra" in line for line in lines)
    assert read_context(conn, make_tenant(conn), make_salesperson(conn, make_tenant(conn))).router.recent_operations == ()


def test_an_old_operation_the_message_names_is_shown_however_old_it_is(conn):
    """«lo de Javier» must find Javier's sale even when more than the latest five operations came after it (Edgar, 2026-10-04): the router is shown what the message NAMES, not only what is recent."""
    from staff_bot_v2.tests.test_convert_quote import quote
    tenant = make_tenant(conn)
    person = make_salesperson(conn, tenant)
    quote(conn, tenant, person, "Javier Duarte Carmona", "Japón", kind="sale", price="15988")
    for n in range(7):                                                                              # seven newer operations push it out of the latest five
        quote(conn, tenant, person, f"Cliente Nuevo{n} Apellido", f"Destino{n}", price="1000")
    without = read_context(conn, tenant, person).router.recent_operations
    assert not any("Javier" in line for line in without) and len(without) == 5
    named = read_context(conn, tenant, person, message_text="lo de Javier fue en pesos, 280,000").router.recent_operations
    assert named[0].startswith("Javier Duarte Carmona, Japón: venta") and len(named) == 6          # the one named first, then the five latest
    assert len(set(named)) == len(named)


def test_a_message_that_names_nobody_adds_nothing(conn):
    from staff_bot_v2.tests.test_convert_quote import quote
    tenant = make_tenant(conn)
    person = make_salesperson(conn, tenant)
    quote(conn, tenant, person, "Javier Duarte Carmona", "Japón", kind="sale", price="15988")
    assert read_context(conn, tenant, person, message_text="hola, qué tal").router.recent_operations == read_context(conn, tenant, person).router.recent_operations



# --- how long a question captures typed replies (real chat, 2026-10-05) ---

def _aged(conn, who, minutes, kind, subject):
    qid = _ask(conn, who, kind=kind, subject=subject, options=[])
    with conn.cursor() as cur:
        cur.execute("UPDATE pending_questions SET created_at = created_at - make_interval(mins => %s) WHERE id = %s", (minutes, qid))
    conn.commit()
    return qid


CHANGE = {"flow": "change", "purpose": "data", "text": "Cambia la fecha", "lead": "Cambio en la venta de Javier.", "ask": "¿Cuál es la nueva fecha de la venta?"}


def test_a_question_that_clarifies_one_action_captures_for_an_hour_and_not_longer(conn, who):
    """The question about a sale's date, left open from 14:07, was still capturing at 17:34: hours after the person had moved on."""
    _aged(conn, who, 30, QuestionKind.CHANGE_DATA, CHANGE)
    assert _read(conn, who).pending is not None                                                  # 30 minutes: still the answer
    other = (who[0], make_salesperson(conn, who[0]))
    _aged(conn, other, 90, QuestionKind.CHANGE_DATA, CHANGE)
    ctx = _read(conn, other)
    assert ctx.pending is None and ctx.open_questions == 0                                       # 90 minutes: it no longer captures (it stays open until its days end)


def test_the_question_of_a_registration_keeps_its_twenty_four_hours_because_the_draft_waits(conn, who):
    _aged(conn, who, 5 * 60, QuestionKind.COMPLETE_DRAFT, {"flow": "register", "purpose": "field", "field": "price", "fields": ["price"], "draft_id": 1, "operation_kind": "quote"})
    assert _read(conn, who).pending is not None                                                  # 5 hours: a draft is work in progress
    other = (who[0], make_salesperson(conn, who[0]))
    _aged(conn, other, 25 * 60, QuestionKind.COMPLETE_DRAFT, {"flow": "register", "purpose": "field", "field": "price", "fields": ["price"], "draft_id": 1, "operation_kind": "quote"})
    assert _read(conn, other).pending is None                                                    # 25 hours: no


def test_every_kind_of_question_is_in_exactly_one_window_or_in_none_on_purpose():
    from staff_bot_v2.nodes.read_context import CAPTURE_BOUNDED_KINDS, ONE_SHOT_CAPTURE_KINDS, SHORT_CAPTURE_KINDS
    groups = [set(CAPTURE_BOUNDED_KINDS), set(SHORT_CAPTURE_KINDS), set(ONE_SHOT_CAPTURE_KINDS)]
    assert sum(len(g) for g in groups) == len(set().union(*groups))                              # no kind has two windows (the strictest would win silently)
