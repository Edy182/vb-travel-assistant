# -*- coding: utf-8 -*-
"""Tests for respond.py (document 16). Pure functions (limits, queue prompt),
the outbox in Postgres, and the node inside a real LangGraph graph."""
import os

import pytest

from staff_bot_v2 import respond
from staff_bot_v2.contracts import (
    AttachmentMessage, ButtonsMessage, ListMessage, ListRow, MessageButton, Result, ResultType, State, TextMessage,
)
from staff_bot_v2.respond import (
    MAX_MESSAGES_PER_TURN, MAX_TEXT_CHARS, apply_limits, lookup_destination, make_respond, queue_prompt, split_text,
    write_outbox,
)
from staff_bot_v2.tests._factories import make_salesperson, make_tenant

DSN = os.environ.get("STAFF_BOT_DEV_DATABASE_URL")


def T(body):
    return TextMessage(body=body)


# --- splitting long texts (pure) ---

def test_a_short_text_is_left_alone():
    assert split_text("hola") == ["hola"]


def test_a_long_text_is_split_at_paragraphs_without_losing_anything():
    paragraphs = [f"Párrafo {i}: " + "palabra " * 200 for i in range(10)]   # ~1.6 KB each
    pieces = split_text("\n\n".join(paragraphs), limit=4096)
    assert len(pieces) >= 2 and all(len(p) <= 4096 for p in pieces)
    assert "\n\n".join(pieces) == "\n\n".join(paragraphs)                    # cut only BETWEEN paragraphs


def test_a_paragraph_longer_than_the_limit_is_cut_at_a_space_not_mid_word():
    pieces = split_text("uno " * 3000, limit=100)
    assert all(len(p) <= 100 for p in pieces) and all(p.split()[0] == "uno" and p.split()[-1] == "uno" for p in pieces)
    assert " ".join(pieces).split() == ("uno " * 3000).split()


def test_a_block_with_no_spaces_at_all_is_cut_hard_as_a_last_resort():
    pieces = split_text("x" * 250, limit=100)
    assert [len(p) for p in pieces] == [100, 100, 50]


# --- the limits of one turn (pure) ---

def test_adjacent_short_texts_become_one_message():
    assert apply_limits([T("Guardé el voucher."), T("¿Algo más?")]) == [T("Guardé el voucher.\n\n¿Algo más?")]


def test_an_attachment_stays_in_its_own_message_between_texts():
    attachment = AttachmentMessage(url="https://u.test/d/1", name="a.pdf")
    assert apply_limits([T("Aquí está."), attachment, T("Listo.")]) == [T("Aquí está."), attachment, T("Listo.")]


def test_a_text_too_long_for_whatsapp_cannot_even_be_built_so_it_is_split_where_it_is_created():
    with pytest.raises(ValueError):
        TextMessage(body="a " * 3000)                      # the model itself refuses it
    from staff_bot_v2 import wording
    result = wording.text_messages("a " * 3000)
    assert len(result) == 2 and all(len(m.body) <= MAX_TEXT_CHARS for m in result)
    assert len(apply_limits(result)) == 2                  # and they are not merged back together


def test_a_long_free_text_answer_reaches_the_outbox_split(conn, who):
    tenant, person = who
    out = _graph(conn).invoke(_state(tenant, person, "SM20",
                                     result=_result(ResultType.NOT_DONE, reason="palabra " * 900)))
    rows = _outbox(conn, tenant, person)
    assert 2 <= len(rows) <= MAX_MESSAGES_PER_TURN and all(len(r[1]["body"]) <= MAX_TEXT_CHARS for r in rows)


def test_interactive_messages_pass_through_untouched():
    buttons = ButtonsMessage(body="¿Cuál?", buttons=[MessageButton(id="p:1:0", label="Uno")])
    listing = ListMessage(body="¿Cuál?", button="Ver", rows=[ListRow(id="l:1:0", label="Uno")])
    assert apply_limits([buttons, listing]) == [buttons, listing]


def test_more_than_three_messages_in_one_turn_is_a_bug_that_raises_instead_of_dropping():
    attachments = [AttachmentMessage(url=f"https://u.test/d/{i}", name=f"{i}.pdf") for i in range(MAX_MESSAGES_PER_TURN + 1)]
    with pytest.raises(ValueError, match="limit is 3"):
        apply_limits(attachments)


# --- the queue (pure) ---

def test_no_queue_no_prompt():
    assert queue_prompt([], "SM1") is None


def test_a_waiting_request_gets_a_yes_no_question_tied_to_its_turn():
    prompt = queue_prompt([{"type": "payments", "text": "ya pagó Valentina"}], "SM123")
    assert isinstance(prompt, ButtonsMessage) and "«ya pagó Valentina»" in prompt.body
    assert [(b.id, b.label) for b in prompt.buttons] == [("q:SM123:go", "Sí, sigue"), ("q:SM123:drop", "Ya no")]


# --- the outbox (Postgres) ---

@pytest.fixture(scope="module")
def conn():
    if not DSN:
        pytest.skip("STAFF_BOT_DEV_DATABASE_URL not configured")
    from staff_bot_v2.dev import prepare_test_database
    return prepare_test_database(DSN)


@pytest.fixture()
def who(conn):
    tenant = make_tenant(conn)
    return tenant, make_salesperson(conn, tenant, whatsapp="5215511112222")


def _outbox(conn, tenant, person):
    with conn.cursor() as cur:
        cur.execute("SELECT type, body, sort_order, destination, idempotency_key, status FROM outbox "
                    "WHERE tenant_id = %s AND vendedor_id = %s ORDER BY sort_order", (tenant, person))
        return cur.fetchall()


def test_messages_are_written_in_order_with_a_key_per_position(conn, who):
    tenant, person = who
    attachment = AttachmentMessage(url="https://u.test/d/1", name="a.pdf")
    ids = write_outbox(conn, tenant, person, "5215511112222", [T("Aquí está."), attachment], "SM1")
    rows = _outbox(conn, tenant, person)
    assert all(i is not None for i in ids)
    assert [r[0] for r in rows] == ["text", "attachment"] and [r[2] for r in rows] == [0, 1]
    assert [r[4] for r in rows] == ["SM1:0", "SM1:1"] and all(r[3] == "5215511112222" and r[5] == "pending" for r in rows)
    assert rows[1][1]["url"] == "https://u.test/d/1" and rows[0][1]["body"] == "Aquí está."


def test_writing_the_same_turn_twice_queues_nothing_new(conn, who):
    tenant, person = who
    write_outbox(conn, tenant, person, "5215511112222", [T("uno"), T("dos")], "SM2")
    again = write_outbox(conn, tenant, person, "5215511112222", [T("uno"), T("dos")], "SM2")
    assert again == [None, None] and len(_outbox(conn, tenant, person)) == 2


def test_the_destination_is_the_salespersons_own_number_within_their_franchise(conn, who):
    tenant, person = who
    assert lookup_destination(conn, tenant, person) == "5215511112222"
    with pytest.raises(ValueError, match="no WhatsApp number"):
        lookup_destination(conn, make_tenant(conn), person)                       # someone else's franchise
    with pytest.raises(ValueError, match="no WhatsApp number"):
        lookup_destination(conn, tenant, make_salesperson(conn, tenant, whatsapp=""))  # no number on file


# --- the node inside a real graph ---

def _graph(conn):
    from langgraph.graph import END, START, StateGraph
    builder = StateGraph(State)
    builder.add_node("respond", make_respond(lambda: conn))
    builder.add_edge(START, "respond")
    builder.add_edge("respond", END)
    return builder.compile()


def _state(tenant, person, sid, **extra):
    return {"user": {"tenant_id": tenant, "salesperson_id": person, "name": "x", "role": "salesperson",
                     "timezone": "America/Mexico_City"},
            "input": {"sid": sid, "text": "hola", "channel_source": "text", "received_at": "2026-09-28T12:00:00Z"},
            "control": {"trace_id": "t", "errors": [], "retries": 0}, **extra}


def _result(kind, **data):
    return Result(type=kind, data=data).model_dump(mode="json")


def test_a_result_is_turned_into_messages_and_the_turns_leftovers_are_cleared(conn, who):
    tenant, person = who
    out = _graph(conn).invoke(_state(
        tenant, person, "SM10",
        result=_result(ResultType.DOCUMENT_SAVED, document_type="voucher", client="Julián Rivas", destination="Japón"),
        requests=[{"type": "documents"}], operation_reference="Julián", work={"draft_id": 3}, output=[]))
    [row] = _outbox(conn, tenant, person)
    assert row[1]["body"] == "Guardé el voucher en la venta de Julián Rivas a Japón."
    assert out["result"] is None and out["output"] == [] and out["requests"] == [] and out["work"] == {}
    assert out["operation_reference"] is None and out["answers_pending"] == "not_applicable"


def test_a_question_already_built_by_another_piece_is_sent_ahead_of_the_result_text(conn, who):
    tenant, person = who
    question = ButtonsMessage(body="¿De quién es?", buttons=[MessageButton(id="p:1:0", label="Uno")]).model_dump()
    _graph(conn).invoke(_state(
        tenant, person, "SM11", output=[question],
        result=_result(ResultType.DOCUMENT_PENDING, file_name="a.pdf")))
    assert [r[0] for r in _outbox(conn, tenant, person)] == ["buttons", "text"]


def test_an_empty_turn_never_leaves_the_person_in_silence_and_records_the_error(conn, who):
    tenant, person = who
    out = _graph(conn).invoke(_state(tenant, person, "SM12"))
    [row] = _outbox(conn, tenant, person)
    assert "Algo falló de mi lado" in row[1]["body"]
    assert out["control"]["errors"] == ["respond: the turn ended with nothing to say"]


def test_existing_errors_are_kept_when_the_node_adds_its_own(conn, who):
    tenant, person = who
    state = _state(tenant, person, "SM13")
    state["control"]["errors"] = ["earlier problem"]
    out = _graph(conn).invoke(state)
    assert out["control"]["errors"][0] == "earlier problem" and len(out["control"]["errors"]) == 2


def test_a_waiting_request_adds_the_yes_no_question_last_and_the_queue_is_kept(conn, who):
    tenant, person = who
    queue = [{"type": "payments", "text": "ya pagó Valentina"}]
    out = _graph(conn).invoke(_state(tenant, person, "SM14", request_queue=queue,
                                     result=_result(ResultType.NOT_FOUND)))
    rows = _outbox(conn, tenant, person)
    assert [r[0] for r in rows] == ["text", "buttons"]
    assert rows[-1][1]["buttons"][0]["id"] == "q:SM14:go"
    assert out["request_queue"] == queue  # still waiting until the person answers


def test_running_the_node_again_for_the_same_turn_duplicates_nothing(conn, who):
    # What a resume after a crash does: the node runs again with the same input.
    tenant, person = who
    state = _state(tenant, person, "SM15", result=_result(ResultType.NOT_FOUND))
    _graph(conn).invoke(state)
    _graph(conn).invoke(state)
    assert len(_outbox(conn, tenant, person)) == 1


def test_a_salesperson_with_no_number_fails_loudly_and_writes_nothing(conn, who):
    tenant, _ = who
    nobody = make_salesperson(conn, tenant, whatsapp="")
    with pytest.raises(ValueError, match="no WhatsApp number"):
        _graph(conn).invoke(_state(tenant, nobody, "SM16", result=_result(ResultType.NOT_FOUND)))
    assert _outbox(conn, tenant, nobody) == []


def test_a_result_type_the_contract_does_not_know_fails_loudly_and_writes_nothing(conn, who):
    tenant, person = who
    with pytest.raises(Exception):   # every type of the contract has its template now (reminders were the last): an unknown one is refused by the contract itself
        _graph(conn).invoke(_state(tenant, person, "SM17", result={"type": "no_such_type", "data": {}}))
    assert _outbox(conn, tenant, person) == []
