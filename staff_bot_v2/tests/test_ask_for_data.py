# -*- coding: utf-8 -*-
"""Tests for nodes/ask_for_data.py (rules PED-01, 02, 04, 07, 08, 11). Three
layers: pure functions (messages and answer matching), the pending question in
Postgres, and the whole LangGraph piece with a REAL pause and resume. The graph
tests use LangGraph's in-memory checkpointer for speed; the slow ones use
Postgres and a fresh process."""
import os
import subprocess
import sys
import textwrap

import pytest
from pydantic import ValidationError

from staff_bot_v2.contracts import ButtonsMessage, ListMessage, TextMessage
from staff_bot_v2.nodes import ask_for_data as afd
from staff_bot_v2.nodes.ask_for_data import (
    MAX_REASKS, Option, QuestionKind, Reply, build_question, fit, make_ask_for_data, match_option, normalize,
)
from staff_bot_v2.tests._factories import make_salesperson, make_tenant

DSN = os.environ.get("STAFF_BOT_DEV_DATABASE_URL")
OPS = [Option("101", "Marisol Ruiz", "Cancún"), Option("205", "Julián Rivas Carmona", "Japón"),
       Option("310", "Fernando Zapata Burgos", "Punta Cana")]
KIND = QuestionKind.WHICH_OPERATION
SUBJECT = {"file_name": "itinerario_completo_japon.pdf"}


# --- messages (pure) ---

def test_no_options_is_a_plain_question():
    [message] = build_question(KIND, SUBJECT, [], question_id=1)
    assert isinstance(message, TextMessage) and "itinerario_completo_japon.pdf" in message.body


def test_up_to_three_options_are_buttons_whose_ids_carry_the_question():
    [message] = build_question(KIND, SUBJECT, OPS, question_id=42)
    assert isinstance(message, ButtonsMessage)
    assert [b.id for b in message.buttons] == ["p:42:0", "p:42:1", "p:42:2"]
    assert all(len(b.label) <= 20 for b in message.buttons)


def test_buttons_carry_the_full_names_in_the_message_because_a_label_holds_only_20_characters():
    [message] = build_question(KIND, SUBJECT, OPS, question_id=1)
    assert "3. Fernando Zapata Burgos — Punta Cana" in message.body      # whole name, numbered
    # ...and each option on its own LINE (an earlier version collapsed the line breaks into spaces)
    assert message.body.split("\n")[-3:] == ["1. Marisol Ruiz — Cancún", "2. Julián Rivas Carmona — Japón",
                                           "3. Fernando Zapata Burgos — Punta Cana"]
    assert "1. Marisol Ruiz — Cancún" in message.body and "2. Julián Rivas Carmona — Japón" in message.body
    assert message.buttons[2].label == "Fernando Zapata Bur…"           # the button itself is still cut


def test_a_list_row_whose_label_is_cut_carries_the_full_name_in_its_description():
    options = [Option(str(i), f"Cliente número {i}", f"Destino {i}") for i in range(3)]
    options.append(Option("9", "Fernando Zapata Burgos de la Vega", "Punta Cana"))
    row = build_question(KIND, SUBJECT, options, question_id=1)[0].rows[3]
    assert row.label.endswith("…") and row.description == "Fernando Zapata Burgos de la Vega — Punta Cana"
    assert build_question(KIND, SUBJECT, options, question_id=1)[0].rows[0].description == "Destino 0"  # not cut: unchanged


def test_a_list_reask_asks_for_the_name_because_a_list_shows_no_numbers():
    options = [Option(str(i), f"Cliente {i}", "") for i in range(5)]
    body = build_question(KIND, SUBJECT, options, question_id=1, attempt=1)[0].body
    assert "escribe el nombre" in body and "número" not in body
    assert "escribe su número" in build_question(KIND, SUBJECT, OPS, question_id=1, attempt=1)[0].body


def test_the_message_body_never_exceeds_whatsapps_limit_however_long_the_names():
    huge = [Option(str(i), "Nombre larguísimo " * 20, "Destino larguísimo " * 20) for i in range(3)]
    [message] = build_question(KIND, {"file_name": "x" * 5000}, huge, question_id=1)
    assert len(message.body) <= 1024


def test_four_to_ten_options_are_a_list():
    options = [Option(str(i), f"Cliente {i}", f"Destino {i}") for i in range(10)]
    [message] = build_question(KIND, SUBJECT, options, question_id=5)
    assert isinstance(message, ListMessage) and len(message.rows) == 10
    assert message.rows[3].id == "l:5:3"
    assert build_question(KIND, SUBJECT, options[:4], question_id=5)[0].type == "list"


def test_more_than_ten_options_ask_to_narrow_down_instead_of_listing_a_cut_off_list():
    options = [Option(str(i), f"Cliente {i}", "") for i in range(11)]
    [message] = build_question(KIND, SUBJECT, options, question_id=1)
    assert isinstance(message, TextMessage) and "11 opciones" in message.body


def test_long_labels_are_shortened_to_whatsapps_limits_and_never_rejected():
    long = Option("1", "Fernando Zapata Burgos de la Vega", "Un destino con un nombre larguísimo " * 4)
    buttons = build_question(KIND, SUBJECT, [long], question_id=1)[0]
    assert len(buttons.buttons[0].label) <= 20 and buttons.buttons[0].label.endswith("…")
    rows = build_question(KIND, SUBJECT, [long] * 4, question_id=1)[0].rows
    assert len(rows[0].label) <= 24 and len(rows[0].description) <= 72
    build_question(KIND, {"file_name": "x" * 5000}, OPS, question_id=1)  # a huge file name must not raise


def test_a_reask_uses_different_words_each_time_and_does_not_repeat_the_summary():
    first, second, third = (build_question(KIND, SUBJECT, OPS, question_id=1, attempt=a)[0].body for a in (0, 1, 2))
    assert len({first, second, third}) == 3
    assert "itinerario_completo_japon.pdf" not in second and "itinerario_completo_japon.pdf" not in third


@pytest.mark.parametrize("kind, subject", [
    (QuestionKind.WHICH_OPERATION, {"file_name": "a.pdf"}), (QuestionKind.DOCUMENT_TYPE, {"file_name": "a.pdf"}),
    (QuestionKind.WHICH_DOCUMENT, {"type_label": "vouchers", "client": "Julián Rivas"}),
])
def test_every_kind_of_question_builds(kind, subject):
    assert build_question(kind, subject, OPS, question_id=1)


def test_fit_and_normalize():
    assert fit("abcdef", 4) == "abc…" and fit("abc", 4) == "abc" and fit("  a   b ", 10) == "a b"
    assert normalize("  Julián,  RIVAS-Carmona! ") == "julian rivas carmona"


# --- reading the answer (pure) ---

def test_a_tap_on_this_questions_button_picks_that_option():
    assert match_option(Reply(button_id="p:7:1"), OPS, 7) == OPS[1]
    assert match_option(Reply(button_id="l:7:2"), OPS, 7) == OPS[2]


def test_a_tap_from_another_or_older_question_never_matches():
    assert match_option(Reply(button_id="p:6:1"), OPS, 7) is None
    assert match_option(Reply(button_id="p:7:9"), OPS, 7) is None
    assert match_option(Reply(button_id="c:7:ok"), OPS, 7) is None
    assert match_option(Reply(text="1", button_id="p:6:0"), OPS, 7) is None  # the tap decides, not the text


@pytest.mark.parametrize("text, expected", [
    ("2", 1), (" 1 ", 0), ("3", 2),
    ("Marisol Ruiz", 0), ("marisol ruiz", 0), ("JULIAN RIVAS CARMONA", 1),
    ("rivas", 1), ("zapata", 2), ("japon", 1), ("punta cana", 2), ("Julián", 1),
])
def test_written_answers_are_matched_by_number_label_or_a_unique_part(text, expected):
    assert match_option(Reply(text=text), OPS, 1) == OPS[expected]


@pytest.mark.parametrize("text, expected", [
    ("el de Japón", 1), ("la de Julián", 1), ("es el de Punta Cana", 2), ("pues la de zapata", 2),
    ("el segundo", 1), ("la primera", 0), ("Tercero", 2), ("el 2", 1), ("la 3", 2),
])
def test_the_way_people_really_answer_is_understood(text, expected):
    assert match_option(Reply(text=text), OPS, 1) == OPS[expected]


@pytest.mark.parametrize("text", ["el cuarto", "de", "el de", "la", "el segundo de ayer", "la de fernando cancelala"])
def test_filler_words_never_turn_a_non_answer_into_an_answer(text):
    assert match_option(Reply(text=text), OPS, 1) is None


@pytest.mark.parametrize("text", ["", "   ", "0", "4", "99", "ma", "no sé", "el de ayer", "Duarte"])
def test_answers_that_cannot_be_told_are_not_understood(text):
    assert match_option(Reply(text=text), OPS, 1) is None


def test_a_part_shared_by_two_options_is_ambiguous_and_not_guessed():
    twins = [Option("1", "Marisol Ruiz", "Cancún"), Option("2", "Norma Reyes", "Cancún")]
    assert match_option(Reply(text="cancun"), twins, 1) is None
    duplicates = [Option("1", "Ana López", ""), Option("2", "Ana López", "")]
    assert match_option(Reply(text="ana lopez"), duplicates, 1) is None


# --- the pending question in Postgres ---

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


def _row(conn, question_id):
    with conn.cursor() as cur:
        cur.execute("SELECT status, attempts, data, options, expires_at > now() + interval '6 days', "
                    "expires_at < now() + interval '8 days' FROM pending_questions WHERE id = %s", (question_id,))
        return cur.fetchone()


def test_a_question_is_saved_open_with_its_options_and_a_seven_day_life(conn, who):
    tenant, person = who
    qid = afd.save_pending_question(conn, tenant, person, KIND, SUBJECT, OPS)
    status, attempts, data, options, over_six, under_eight = _row(conn, qid)
    assert (status, attempts, over_six, under_eight) == ("open", 0, True, True)
    assert data == {"kind": "which_operation", "subject": SUBJECT}
    assert [o["value"] for o in options] == ["101", "205", "310"]


def test_status_changes_are_scoped_to_the_tenant(conn, who):
    tenant, person = who
    qid = afd.save_pending_question(conn, tenant, person, KIND, SUBJECT, OPS)
    with pytest.raises(ValueError, match="does not exist for tenant"):
        afd.resolve_question(conn, make_tenant(conn), qid)   # someone else's question: fails loudly
    assert _row(conn, qid)[0] == "open"
    afd.put_question_on_hold(conn, tenant, qid)
    assert _row(conn, qid)[0] == "waiting"
    afd.resolve_question(conn, tenant, qid)
    assert _row(conn, qid)[0] == "resolved"


def test_attempts_count_up_and_only_for_the_own_tenant(conn, who):
    tenant, person = who
    qid = afd.save_pending_question(conn, tenant, person, KIND, SUBJECT, OPS)
    assert (afd.record_attempt(conn, tenant, qid), afd.record_attempt(conn, tenant, qid)) == (1, 2)
    with pytest.raises(ValueError, match="does not exist for tenant"):
        afd.record_attempt(conn, make_tenant(conn), qid)
    assert _row(conn, qid)[1] == 2  # untouched


# --- the whole piece, with a real pause ---

def _graph(conn, checkpointer):
    return make_ask_for_data(lambda: conn).compile(checkpointer=checkpointer)


def _start(tenant, person, options=OPS):
    return {"tenant_id": tenant, "salesperson_id": person, "kind": KIND.value, "subject": SUBJECT,
            "options": [o.__dict__ for o in options]}


def _config(name):
    return {"configurable": {"thread_id": name}}


@pytest.fixture()
def memory():
    from langgraph.checkpoint.memory import InMemorySaver
    return InMemorySaver()


def _payload(result):
    [interrupt] = result["__interrupt__"]
    return interrupt.value


def test_the_graph_pauses_with_the_question_as_the_payload_and_the_row_is_open(conn, who, memory):
    tenant, person = who
    result = _graph(conn, memory).invoke(_start(tenant, person), _config("t1"))
    payload = _payload(result)
    assert payload["messages"][0]["type"] == "buttons"
    assert _row(conn, payload["question_id"])[0] == "open"


def test_a_tap_resumes_and_answers_and_the_row_is_resolved(conn, who, memory):
    from langgraph.types import Command
    tenant, person = who
    graph, config = _graph(conn, memory), _config("t2")
    qid = _payload(graph.invoke(_start(tenant, person), config))["question_id"]
    done = graph.invoke(Command(resume={"text": "", "button_id": f"p:{qid}:1"}), config)
    assert done["outcome"] == "answered" and done["answer"]["value"] == "205"
    assert "__interrupt__" not in done and _row(conn, qid)[0] == "resolved"


def test_a_typed_number_or_name_answers_too(conn, who, memory):
    from langgraph.types import Command
    tenant, person = who
    graph = _graph(conn, memory)
    graph.invoke(_start(tenant, person), _config("t3a"))
    assert graph.invoke(Command(resume={"text": "3"}), _config("t3a"))["answer"]["value"] == "310"
    graph.invoke(_start(tenant, person), _config("t3b"))
    assert graph.invoke(Command(resume={"text": "rivas"}), _config("t3b"))["answer"]["value"] == "205"


def test_not_understood_reasks_with_new_words_and_records_the_attempt(conn, who, memory):
    from langgraph.types import Command
    tenant, person = who
    graph, config = _graph(conn, memory), _config("t4")
    first = _payload(graph.invoke(_start(tenant, person), config))
    second = _payload(graph.invoke(Command(resume={"text": "no sé"}), config))
    assert second["question_id"] == first["question_id"]          # the same question, not a new one
    assert second["messages"][0]["body"] != first["messages"][0]["body"]
    assert _row(conn, first["question_id"])[1:2] == (1,) and _row(conn, first["question_id"])[0] == "open"


def test_a_clear_answer_after_a_reask_still_answers(conn, who, memory):
    from langgraph.types import Command
    tenant, person = who
    graph, config = _graph(conn, memory), _config("t5")
    qid = _payload(graph.invoke(_start(tenant, person), config))["question_id"]
    graph.invoke(Command(resume={"text": "hmm"}), config)
    done = graph.invoke(Command(resume={"text": "1"}), config)
    assert (done["outcome"], done["answer"]["value"]) == ("answered", "101")
    assert _row(conn, qid)[:2] == ("resolved", 1)


def test_after_two_reasks_the_question_is_put_on_hold_not_discarded(conn, who, memory):
    from langgraph.types import Command
    tenant, person = who
    graph, config = _graph(conn, memory), _config("t6")
    qid = _payload(graph.invoke(_start(tenant, person), config))["question_id"]
    for _ in range(MAX_REASKS):
        result = graph.invoke(Command(resume={"text": "no sé"}), config)
        assert "__interrupt__" in result  # still asking
    done = graph.invoke(Command(resume={"text": "sigo sin saber"}), config)
    assert done["outcome"] == "on_hold" and done["answer"] is None
    assert "__interrupt__" not in done
    assert done["messages"][0]["type"] == "text" and "pendiente" in done["messages"][0]["body"]
    assert _row(conn, qid)[:2] == ("waiting", MAX_REASKS)


def test_pausing_and_resuming_never_creates_another_pending_question(conn, who, memory):
    # On resuming, LangGraph runs the node that paused AGAIN from its first line. If saving the
    # question lived in that node, every resume (and every re-ask, which re-enters it) would
    # leave one more row behind. It lives in its own node BEFORE the pause, so it never repeats.
    from langgraph.types import Command
    tenant, person = who
    graph, config = _graph(conn, memory), _config("t-rows")

    def rows():
        with conn.cursor() as cur:
            cur.execute("SELECT count(*) FROM pending_questions WHERE tenant_id = %s", (tenant,))
            return cur.fetchone()[0]

    graph.invoke(_start(tenant, person), config)
    assert rows() == 1
    for _ in range(MAX_REASKS):          # two re-asks: `ask` is entered again each time
        graph.invoke(Command(resume={"text": "no sé"}), config)
        assert rows() == 1
    graph.invoke(Command(resume={"text": "sigo sin saber"}), config)   # on hold
    assert rows() == 1


def test_a_tap_from_an_older_question_is_not_understood(conn, who, memory):
    from langgraph.types import Command
    tenant, person = who
    graph, config = _graph(conn, memory), _config("t7")
    qid = _payload(graph.invoke(_start(tenant, person), config))["question_id"]
    result = graph.invoke(Command(resume={"button_id": f"p:{qid - 1}:0"}), config)
    assert "__interrupt__" in result and _row(conn, qid)[0] == "open"


def test_a_free_text_question_returns_the_raw_text_and_an_empty_reply_is_reasked(conn, who, memory):
    from langgraph.types import Command
    tenant, person = who
    graph, config = _graph(conn, memory), _config("t8")
    graph.invoke(_start(tenant, person, options=[]), config)
    assert "__interrupt__" in graph.invoke(Command(resume={"text": "   "}), config)
    done = graph.invoke(Command(resume={"text": " 2 mil quinientos "}), config)
    assert done["answer"] == {"text": "2 mil quinientos"}


def test_two_conversations_do_not_mix(conn, who, memory):
    from langgraph.types import Command
    tenant, person = who
    other_person = make_salesperson(conn, tenant)
    graph = _graph(conn, memory)
    graph.invoke(_start(tenant, person), _config("mine"))
    graph.invoke(_start(tenant, other_person), _config("theirs"))
    assert graph.invoke(Command(resume={"text": "1"}), _config("mine"))["answer"]["value"] == "101"
    assert graph.get_state(_config("theirs")).next == ("ask",)  # theirs is still waiting


# --- a real restart, and the strict serializer (slow) ---

@pytest.mark.slow
def test_the_pause_survives_a_process_restart_with_the_strict_serializer_on(conn, who):
    """The state holds only plain values, so it must survive LANGGRAPH_STRICT_MSGPACK
    (document 26). Two separate Python processes: one pauses, another resumes."""
    tenant, person = who
    script = textwrap.dedent('''
        import json, sys
        from langgraph.checkpoint.postgres import PostgresSaver
        from langgraph.types import Command
        import psycopg
        from staff_bot_v2.nodes.ask_for_data import make_ask_for_data, Option
        dsn, tenant, person, step = sys.argv[1], int(sys.argv[2]), int(sys.argv[3]), sys.argv[4]
        conn = psycopg.connect(dsn)
        config = {"configurable": {"thread_id": "restart-strict"}}
        with PostgresSaver.from_conn_string(dsn) as saver:
            saver.setup()
            graph = make_ask_for_data(lambda: conn).compile(checkpointer=saver)
            if step == "pause":
                options = [Option("101", "Marisol Ruiz", "Cancun"), Option("205", "Julian Rivas", "Japon")]
                result = graph.invoke({"tenant_id": tenant, "salesperson_id": person, "kind": "which_operation",
                                       "subject": {"file_name": "a.pdf"}, "options": [o.__dict__ for o in options]}, config)
                print(json.dumps({"paused": "__interrupt__" in result}))
            else:
                result = graph.invoke(Command(resume={"text": "2"}), config)
                print(json.dumps({"outcome": result["outcome"], "value": result["answer"]["value"]}))
    ''')
    env = dict(os.environ, LANGGRAPH_STRICT_MSGPACK="true", PYTHONIOENCODING="utf-8")

    def run(step):
        done = subprocess.run([sys.executable, "-c", script, DSN, str(tenant), str(person), step],
                              capture_output=True, text=True, env=env, timeout=90,
                              cwd=os.path.dirname(os.path.dirname(os.path.dirname(__file__))))
        assert done.returncode == 0, done.stderr[-800:]
        return done.stdout.strip().splitlines()[-1]

    import json
    assert json.loads(run("pause")) == {"paused": True}
    assert json.loads(run("resume")) == {"outcome": "answered", "value": "205"}  # ONE resume, checked exactly


# ---- a question asked again (real chat, 2026-10-05: «13 de enero» answered the wrong question) ----

CHANGE_QUESTION = {"flow": "change", "purpose": "data", "text": "Cambia la fecha de venta de Javier Duarte", "lead": "Cambio en la venta de Javier Duarte.", "ask": "¿Cuál es la nueva fecha de la venta?"}
DRAFT_QUESTION = {"flow": "register", "purpose": "field", "field": "price", "draft_id": 1}


def _in_flight(conn, tenant, person, text="mensaje"):
    """A message of the person that a worker is processing right now (claimed, not processed): the key of the turn. Returns its id."""
    with conn.cursor() as cur:
        cur.execute("INSERT INTO inbox (tenant_id, vendedor_id, text, claimed_at) VALUES (%s, %s, %s, now()) RETURNING id", (tenant, person, text))
        (inbox_id,) = cur.fetchone()
    conn.commit()
    return inbox_id


def _finish(conn, inbox_id):
    with conn.cursor() as cur:
        cur.execute("UPDATE inbox SET processed_at = now() WHERE id = %s", (inbox_id,))
    conn.commit()


def _newest_open(conn, tenant, person):
    from staff_bot_v2.nodes.read_context import pending_questions
    found = pending_questions(conn, tenant, person)
    return found[0].id if found else None


def test_the_same_question_in_the_same_turn_is_the_same_question_a_retried_turn_does_not_leave_two(conn, who):
    tenant, person = who
    _in_flight(conn, tenant, person)
    first = afd.save_pending_question(conn, tenant, person, QuestionKind.CHANGE_DATA, CHANGE_QUESTION, [])
    again = afd.save_pending_question(conn, tenant, person, QuestionKind.CHANGE_DATA, CHANGE_QUESTION, [])      # the turn ran again: same message, same key
    assert again == first and _row(conn, first)[0] == "open"


def test_a_retried_turn_finds_its_question_even_when_the_turn_opened_another_one_after_it(conn, who):
    """What «the newest open question» got wrong: the first question of a turn that opened two is no longer the newest when the turn runs again."""
    tenant, person = who
    _in_flight(conn, tenant, person)
    first = afd.save_pending_question(conn, tenant, person, QuestionKind.CHANGE_DATA, CHANGE_QUESTION, [])
    second = afd.save_pending_question(conn, tenant, person, QuestionKind.COMPLETE_DRAFT, DRAFT_QUESTION, [])
    assert afd.save_pending_question(conn, tenant, person, QuestionKind.CHANGE_DATA, CHANGE_QUESTION, []) == first
    assert afd.save_pending_question(conn, tenant, person, QuestionKind.COMPLETE_DRAFT, DRAFT_QUESTION, []) == second


def test_a_question_asked_again_in_another_message_becomes_the_newest_and_the_old_copy_is_closed(conn, who):
    tenant, person = who
    first_message = _in_flight(conn, tenant, person)
    old = afd.save_pending_question(conn, tenant, person, QuestionKind.CHANGE_DATA, CHANGE_QUESTION, [])        # 14:07, left open
    _finish(conn, first_message)
    second_message = _in_flight(conn, tenant, person)
    draft = afd.save_pending_question(conn, tenant, person, QuestionKind.COMPLETE_DRAFT, DRAFT_QUESTION, [])    # 17:31, a registration asks for its price
    _finish(conn, second_message)
    assert _newest_open(conn, tenant, person) == draft
    _in_flight(conn, tenant, person)
    again = afd.save_pending_question(conn, tenant, person, QuestionKind.CHANGE_DATA, CHANGE_QUESTION, [])      # 17:33, the same question asked again
    assert again not in (old, draft) and _newest_open(conn, tenant, person) == again                          # the reply now goes to THIS one, not to the draft's
    assert _row(conn, old)[0] == "discarded" and _row(conn, draft)[0] == "open"                               # the old copy is closed; the registration's question is untouched


def test_asked_again_in_another_message_with_nothing_in_between_is_still_a_fresh_question(conn, who):
    tenant, person = who
    first_message = _in_flight(conn, tenant, person)
    old = afd.save_pending_question(conn, tenant, person, QuestionKind.CHANGE_DATA, CHANGE_QUESTION, [])
    _finish(conn, first_message)
    _in_flight(conn, tenant, person)
    fresh = afd.save_pending_question(conn, tenant, person, QuestionKind.CHANGE_DATA, CHANGE_QUESTION, [])
    assert fresh != old and _row(conn, old)[0] == "discarded" and _row(conn, fresh)[0] == "open"             # its capture window starts again, like a context that is matched again


def test_a_repeated_question_never_touches_another_persons_questions(conn, who):
    tenant, person = who
    other = make_salesperson(conn, tenant)
    _in_flight(conn, tenant, other)
    theirs = afd.save_pending_question(conn, tenant, other, QuestionKind.CHANGE_DATA, CHANGE_QUESTION, [])
    _in_flight(conn, tenant, person)
    afd.save_pending_question(conn, tenant, person, QuestionKind.COMPLETE_DRAFT, DRAFT_QUESTION, [])
    mine = afd.save_pending_question(conn, tenant, person, QuestionKind.CHANGE_DATA, CHANGE_QUESTION, [])
    assert mine != theirs and _row(conn, theirs)[0] == "open"


def test_outside_a_turn_there_is_no_key_and_the_same_question_is_replaced_never_duplicated(conn, who):
    tenant, person = who
    first = afd.save_pending_question(conn, tenant, person, QuestionKind.CHANGE_DATA, CHANGE_QUESTION, [])
    again = afd.save_pending_question(conn, tenant, person, QuestionKind.CHANGE_DATA, CHANGE_QUESTION, [])
    assert again != first and _row(conn, first)[0] == "discarded" and _row(conn, again)[0] == "open"
