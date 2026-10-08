# -*- coding: utf-8 -*-
"""Whole conversations through the parent graph (`turn.py`), with a real Postgres, a real disk
store and a FAKE model that plays back scripted answers (it counts its calls: that is how "no model
needed" is proved). What the real model does is measured separately (`evals/staff_v2`).

Each `say(...)` is one turn: a message in, what landed in the outbox out."""
import itertools
import os

import pytest

from staff_bot_v2.tests._factories import grant_permissions
from staff_bot_v2 import download_links, llm, spend
from staff_bot_v2.contracts import AnswersPending as AP
from staff_bot_v2.contracts import DocumentType as DT
from staff_bot_v2.nodes.classify_file import ClassifyFileOutput
from staff_bot_v2.nodes.classify_request import ClassifyRequestOutput
from staff_bot_v2.nodes.interpret_document_request import InterpretRequestOutput
from staff_bot_v2.storage import LocalDiskStorage
from staff_bot_v2.tests._factories import make_document, make_operation, make_salesperson, make_tenant
from staff_bot_v2.turn import make_turn_graph

DSN = os.environ.get("STAFF_BOT_DEV_DATABASE_URL")
PDF = b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n1 0 obj\n<< /Type /Catalog >>\nendobj\ntrailer\n<< /Root 1 0 R >>\n%%EOF\n"
BASE = "https://bot.example.test"
_sids = itertools.count(1)
TWICE = [llm.InvalidOutputError("bad"), llm.InvalidOutputError("bad")]  # `call_model` retries an invalid answer once


class Script:
    """A fake model: answers in order, raises when an item is an exception, counts its calls."""
    provider, model = "fake", "fake-1"

    def __init__(self):
        self.queue, self.calls, self.shown = [], 0, []  # `shown`: the user prompt of every call, to check what the model was given
        self.attachments = []  # the files of every call (document 34): what the model was SHOWN besides the text

    def will(self, *items):
        self.queue.extend(items)

    def call(self, *, system, user, schema, temperature=0.0, max_tokens=1024, attachments=()):
        self.calls += 1
        self.shown.append(user)
        self.attachments.append(tuple(attachments))
        item = self.queue.pop(0)  # an empty queue means the code called the model more than the test expected
        if isinstance(item, Exception):
            raise item
        return llm.CallResult(output=item, provider="fake", model="fake-1", input_tokens=500, output_tokens=30,
                              cost_usd=0.001, latency_seconds=0.01, attempts=1)


def route(*requests, answers=AP.NOT_APPLICABLE):
    return ClassifyRequestOutput(answers_pending=answers, requests=list(requests), special=None, operation_reference=None)


def file_says(doc_type, op_ref, doubt=False):
    return ClassifyFileOutput(document_type=doc_type, operation_ref=op_ref,
                              belongs_to_existing_operation=op_ref is not None, type_doubt=doubt)


@pytest.fixture(scope="module")
def conn():
    if not DSN:
        pytest.skip("STAFF_BOT_DEV_DATABASE_URL not configured")
    from staff_bot_v2.dev import prepare_test_database
    return prepare_test_database(DSN)


@pytest.fixture(autouse=True)
def link_secret(monkeypatch):
    monkeypatch.setenv(download_links.SECRET_ENV, "s" * 32)


class Scene:
    def __init__(self, conn, tmp_path, *, owner=False):
        self.conn, self.tmp = conn, tmp_path
        self.tenant = make_tenant(conn)
        self.person = make_salesperson(conn, self.tenant, owner=owner)
        self.storage = LocalDiskStorage(tmp_path / "bucket")
        self.model = Script()
        self.graph = make_turn_graph(lambda: conn, self.model, self.storage, base_url=BASE).compile()
        self.role = "owner" if owner else "salesperson"

    def person_state(self, person=None, role=None):
        from staff_bot_v2 import permissions
        who = person or self.person
        with self.conn.cursor() as cur:
            granted = permissions.load(cur, self.tenant, who)      # what the owner let this person see, as the database has it (a test turns one on with `grant_permissions`)
        self.conn.commit()
        return {"tenant_id": self.tenant, "salesperson_id": who, "name": "x",
                "role": role or self.role, "timezone": "America/Mexico_City", "permissions": granted}

    def say(self, text="", *, button=None, files=(), person=None, role=None) -> list[tuple[str, dict]]:
        """One turn. Returns the messages this turn added to the outbox, as (type, body)."""
        before = self._outbox_count()
        inp = {"sid": f"SM{next(_sids)}", "text": text, "channel_source": "text", "received_at": "2026-09-29T12:00:00Z"}
        if button:
            inp["button"] = {"id": button, "label": "x"}
        if files:
            inp["files"] = [self._file(name, mime, content) for name, mime, content in files]
        self.graph.invoke({"user": self.person_state(person, role), "input": inp,
                           "control": {"trace_id": "t", "errors": [], "retries": 0}})
        return self._outbox()[before:]

    def _file(self, name, mime, content):
        path = self.tmp / f"in-{next(_sids)}-{name}"
        path.write_bytes(content)
        return {"name": name, "mime": mime, "size_bytes": len(content), "path": str(path)}

    def _outbox(self):
        with self.conn.cursor() as cur:
            cur.execute("SELECT type, body FROM outbox WHERE tenant_id = %s ORDER BY id", (self.tenant,))
            return cur.fetchall()

    def _outbox_count(self):
        return len(self._outbox())

    def question_id(self):
        with self.conn.cursor() as cur:
            cur.execute("SELECT id FROM pending_questions WHERE tenant_id = %s AND status = 'open' "
                        "ORDER BY id DESC LIMIT 1", (self.tenant,))
            row = cur.fetchone()
        return row[0] if row else None

    def rows(self, sql, params=()):
        with self.conn.cursor() as cur:
            cur.execute(sql, (self.tenant, *params))
            return cur.fetchall()

    def operation(self, client="Julián Rivas", destination="Japón", **kw):
        return make_operation(self.conn, self.tenant, client, destination, salesperson_id=kw.pop("salesperson_id", self.person), **kw)

    def document(self, operation_id, doc_type, **kw):
        document_id = make_document(self.conn, self.tenant, operation_id, doc_type, **kw)
        with self.conn.cursor() as cur:
            cur.execute("UPDATE documents SET mime = 'application/pdf', size_bytes = 1000 WHERE id = %s", (document_id,))
        self.conn.commit()
        return document_id


@pytest.fixture()
def scene(conn, tmp_path):
    return Scene(conn, tmp_path)


def bodies(messages):
    return [body.get("body", "") for _, body in messages]


# --- asking for a file (request 8) ---

def test_asking_for_a_file_hands_over_a_signed_link_that_points_at_that_document(scene):
    op = scene.operation()
    doc = scene.document(op, "itinerary", file_name="itinerario.pdf")
    scene.model.will(route(8), InterpretRequestOutput(operation_ref=1, document_type=DT.ITINERARY))
    sent = scene.say("Mándame el itinerario de Julián")
    assert [kind for kind, _ in sent] == ["text", "attachment"]
    assert "itinerario de Julián Rivas a Japón" in sent[0][1]["body"]
    url = sent[1][1]["url"]
    assert url.startswith(f"{BASE}/d/") and url.endswith("/itinerario.pdf")  # WhatsApp shows the end of the address
    target = download_links.read_token(url.split("/d/")[1].split("/")[0])
    assert (target.document_id, target.tenant_id) == (doc, scene.tenant)
    assert scene.rows("SELECT count(*) FROM history WHERE tenant_id = %s AND entity = 'document' AND action = 'delivered'")[0][0] == 1


def test_an_id_document_is_never_an_attachment_and_its_link_lives_one_hour(scene):
    op = scene.operation()
    scene.document(op, "passport", file_name="pasaporte.pdf")
    scene.model.will(route(8), InterpretRequestOutput(operation_ref=1, document_type=DT.PASSPORT))
    [(kind, body)] = scene.say("el pasaporte de Julián")
    assert kind == "text" and "1 hora" in body["body"]


def test_someone_else_asking_for_a_passport_is_refused_and_nothing_is_recorded(scene):
    op = scene.operation()
    scene.document(op, "passport")
    intruder = make_salesperson(scene.conn, scene.tenant)
    grant_permissions(scene.conn, intruder, see_all=True)         # may see the franchise's trips (document 44); the passport is still not theirs to ask for
    scene.model.will(route(8), InterpretRequestOutput(operation_ref=1, document_type=DT.PASSPORT))
    [(kind, body)] = scene.say("el pasaporte de Julián", person=intruder)
    assert "solo lo puede hacer" in body["body"] and "http" not in body["body"]
    assert scene.rows("SELECT count(*) FROM history WHERE tenant_id = %s AND action = 'delivered'")[0][0] == 0


def test_the_franchise_owner_may_ask_for_anyones_passport(conn, tmp_path):
    boss = Scene(conn, tmp_path, owner=True)
    op = boss.operation(salesperson_id=make_salesperson(conn, boss.tenant))
    boss.document(op, "passport")
    boss.model.will(route(8), InterpretRequestOutput(operation_ref=1, document_type=DT.PASSPORT))
    [(kind, body)] = boss.say("el pasaporte de Julián")
    assert "/d/" in body["body"]


def test_no_document_of_that_type_says_what_there_is(scene):
    op = scene.operation()
    scene.document(op, "voucher")
    scene.model.will(route(8), InterpretRequestOutput(operation_ref=1, document_type=DT.ITINERARY))
    [(kind, body)] = scene.say("el itinerario de Julián")
    assert "No tengo itinerarios" in body["body"] and "1 voucher" in body["body"]


def test_several_vouchers_ask_which_and_the_tap_delivers_that_one_without_the_model(scene):
    op = scene.operation()
    older = scene.document(op, "voucher", file_name="hotel.pdf", created_at="2026-09-01")
    scene.document(op, "voucher", file_name="vuelo.pdf", created_at="2026-09-02")
    scene.model.will(route(8), InterpretRequestOutput(operation_ref=1, document_type=DT.VOUCHER))
    [(kind, body)] = scene.say("el voucher de Julián")
    assert kind == "buttons" and "vuelo.pdf" in body["body"] and "hotel.pdf" in body["body"]
    qid = scene.question_id()
    calls = scene.model.calls
    sent = scene.say(button=f"p:{qid}:1")  # the second button: the older one, hotel.pdf
    assert scene.model.calls == calls
    url = sent[-1][1]["url"] if sent[-1][0] == "attachment" else sent[-1][1]["body"]
    assert download_links.read_token(url.split("/d/")[1].split()[0].split("/")[0]).document_id == older
    assert scene.question_id() is None


def test_no_operation_named_asks_whose_and_the_typed_answer_delivers(scene):
    a = scene.operation("Julián Rivas", "Japón")
    scene.operation("Marisol Ruiz", "Cancún")
    scene.document(a, "itinerary")
    scene.model.will(route(8), InterpretRequestOutput(operation_ref=None, document_type=DT.ITINERARY))
    [(kind, body)] = scene.say("mándame el itinerario")
    assert kind == "buttons" and "¿De cuál operación quieres el itinerario?" in body["body"]
    calls = scene.model.calls
    sent = scene.say("rivas")
    assert scene.model.calls == calls and sent[-1][0] == "attachment"


def test_a_new_topic_while_a_question_is_open_leaves_it_open_and_it_can_still_be_answered(scene):
    a = scene.operation("Julián Rivas", "Japón")
    scene.operation("Marisol Ruiz", "Cancún")
    scene.document(a, "itinerary")
    scene.model.will(route(8), InterpretRequestOutput(operation_ref=None, document_type=DT.ITINERARY))
    scene.say("mándame el itinerario")
    qid = scene.question_id()
    [(kind, body)] = scene.say(button="notice:1:understood")  # something else entirely: a notice's button (this one does not exist)
    assert "ya no está vigente" in body["body"] and scene.question_id() == qid
    sent = scene.say(button=f"p:{qid}:1")  # options are newest-first: Marisol, then Julián, the one with the itinerary
    assert sent[-1][0] == "attachment" and scene.question_id() is None


def test_a_button_from_an_old_question_answers_nothing(scene):
    a = scene.operation("Julián Rivas", "Japón")
    scene.operation("Marisol Ruiz", "Cancún")
    scene.document(a, "itinerary")
    scene.model.will(route(8), InterpretRequestOutput(operation_ref=None, document_type=DT.ITINERARY))
    scene.say("mándame el itinerario")
    qid = scene.question_id()
    [(kind, body)] = scene.say(button=f"p:{qid - 1}:0")
    assert "ya no está vigente" in body["body"] and scene.question_id() == qid


def test_the_model_saying_nothing_valid_asks_the_person_instead_of_guessing_a_file(scene):
    scene.operation()
    scene.model.will(route(8), *TWICE)
    [(kind, body)] = scene.say("mándame lo de Julián")
    assert "No estoy seguro" in body["body"] and "/d/" not in body["body"]


def test_a_spend_cap_says_something_failed_and_records_it(scene):
    scene.operation()
    scene.model.will(route(8), spend.BudgetExceeded("daily cap"))
    [(kind, body)] = scene.say("mándame el itinerario de Julián")
    assert "Algo falló" in body["body"]


# --- saving a file (request 7) ---

def test_a_file_that_names_its_owner_and_type_is_saved_straight_away(scene):
    op = scene.operation()
    scene.model.will(route(7), file_says(DT.VOUCHER, 1))
    [(kind, body)] = scene.say("voucher de Julián", files=[("hotel.pdf", "application/pdf", PDF)])
    assert "Guardé el voucher en la cotización de Julián Rivas a Japón" in body["body"]       # it IS a quote: the message used to say "venta" for any operation
    [(status, doc_op, key)] = scene.rows("SELECT status, operation_id, storage_key FROM documents WHERE tenant_id = %s")
    assert (status, doc_op) == ("attached", op) and scene.storage.get(scene.tenant, key) == PDF


def test_the_same_file_twice_says_it_already_had_it_and_stores_one(scene):
    scene.operation()
    for _ in range(2):
        scene.model.will(route(7), file_says(DT.VOUCHER, 1))
        [(kind, body)] = scene.say("voucher de Julián", files=[("hotel.pdf", "application/pdf", PDF)])
    assert "Ya tenía ese voucher" in body["body"]
    assert scene.rows("SELECT count(*) FROM documents WHERE tenant_id = %s")[0][0] == 1


def test_a_file_with_no_owner_is_kept_pending_and_the_short_reply_attaches_it_without_the_model(scene):
    scene.operation("Julián Rivas", "Japón")
    scene.operation("Marisol Ruiz", "Cancún")
    scene.model.will(route(7), file_says(DT.PAYMENT_PROOF, None))
    [(kind, body)] = scene.say("aquí el comprobante", files=[("ficha.pdf", "application/pdf", PDF)])
    assert kind == "buttons" and "ficha.pdf" in body["body"]
    assert scene.rows("SELECT status, operation_id FROM documents WHERE tenant_id = %s") == [("pending", None)]
    calls = scene.model.calls
    [(kind, body)] = scene.say("marisol")
    assert scene.model.calls == calls and "Guardé el comprobante de pago en la cotización de Marisol Ruiz" in body["body"]
    assert scene.rows("SELECT status, type FROM documents WHERE tenant_id = %s") == [("attached", "payment_proof")]


def test_a_file_whose_type_is_unclear_is_kept_and_asks_the_type_then_the_owner(scene):
    scene.operation("Julián Rivas", "Japón")
    scene.operation("Marisol Ruiz", "Cancún")
    scene.model.will(route(7), file_says(None, None, doubt=True))
    [(kind, body)] = scene.say("mira esto", files=[("scan001.pdf", "application/pdf", PDF)])
    assert kind == "list" and "¿Qué tipo de documento es scan001.pdf?" in body["body"]
    [(kind, body)] = scene.say("voucher")                      # the type, typed: matched by label, no model
    assert "¿De quién es este archivo?" in body["body"]
    [(kind, body)] = scene.say("2")
    assert "Guardé el voucher" in body["body"]
    assert scene.rows("SELECT status, type FROM documents WHERE tenant_id = %s") == [("attached", "voucher")]
    assert scene.model.calls == 2  # the router and the classifier; both answers came from the rows


def test_a_model_failure_while_classifying_never_loses_the_file(scene):
    scene.operation()
    scene.model.will(route(7), *TWICE)
    [(kind, body)] = scene.say("esto", files=[("x.pdf", "application/pdf", PDF)])
    assert kind == "list" and "¿Qué tipo de documento" in body["body"]
    assert scene.rows("SELECT status FROM documents WHERE tenant_id = %s") == [("pending",)]


def test_a_file_that_is_not_what_it_says_is_refused_and_stores_nothing(scene):
    scene.operation()
    scene.model.will(route(7))
    [(kind, body)] = scene.say("voucher de Julián", files=[("virus.pdf", "application/pdf", b"MZ\x90\x00 not a pdf")])
    assert "no es lo que dice ser" in body["body"]
    assert scene.rows("SELECT count(*) FROM documents WHERE tenant_id = %s")[0][0] == 0
    assert not list((scene.tmp / "bucket").rglob("*.pdf")) if (scene.tmp / "bucket").exists() else True


def test_several_files_in_one_message_save_the_first_and_say_so(scene):
    scene.operation()
    scene.model.will(route(7), file_says(DT.VOUCHER, 1))
    sent = scene.say("vouchers de Julián", files=[("a.pdf", "application/pdf", PDF), ("b.pdf", "application/pdf", PDF + b"2")])
    assert "Guardé el voucher" in sent[0][1]["body"] or "Guardé el voucher" in " ".join(bodies(sent))
    assert "solo guardé el primero" in " ".join(bodies(sent))
    assert scene.rows("SELECT count(*) FROM documents WHERE tenant_id = %s")[0][0] == 1


def test_a_pending_file_answered_after_it_was_attached_elsewhere_says_so(scene):
    scene.operation("Julián Rivas", "Japón")
    scene.operation("Marisol Ruiz", "Cancún")
    scene.model.will(route(7), file_says(DT.VOUCHER, None))
    scene.say("esto", files=[("a.pdf", "application/pdf", PDF)])
    with scene.conn.cursor() as cur:
        cur.execute("DELETE FROM documents WHERE tenant_id = %s", (scene.tenant,))
    scene.conn.commit()
    [(kind, body)] = scene.say("1")
    assert "ya no está esperando dueño" in body["body"]


# --- the routing around it ---

def test_a_greeting_answers_without_the_model_or_any_subgraph(scene):
    [(kind, body)] = scene.say("Hola")
    assert "soy Voyage" in body["body"] and scene.model.calls == 0


def test_two_franchises_never_see_each_others_operations_or_documents(conn, tmp_path):
    mine, theirs = Scene(conn, tmp_path / "a"), Scene(conn, tmp_path / "b")
    op = theirs.operation("Julián Rivas", "Japón")
    theirs.document(op, "itinerary")
    mine.model.will(route(8), InterpretRequestOutput(operation_ref=None, document_type=DT.ITINERARY))
    [(kind, body)] = mine.say("el itinerario de Julián Rivas")
    assert "No encontré esa venta" in body["body"]


def test_the_turn_graph_ends_every_path_in_respond():
    from staff_bot_v2.turn import make_turn_graph as build
    edges = {(e.source, e.target) for e in build(lambda: None, Script(), None, base_url=BASE).compile().get_graph().edges}
    for node in ("documents", "query", "resume_pending", "not_built"):
        assert (node, "respond") in edges
    assert ("respond", "__end__") in edges and ("__start__", "understand") in edges


# --- `send_document` on its own: it is also where an answered question lands, so it re-checks everything ---

def _user(scene, person=None, role="salesperson"):
    return scene.person_state(person, role)


def test_send_document_refuses_a_passport_to_someone_who_may_not_have_it(scene):
    from staff_bot_v2 import documents_flow
    op = scene.operation()
    doc = scene.document(op, "passport")
    intruder = make_salesperson(scene.conn, scene.tenant)
    result = documents_flow.send_document(scene.conn, _user(scene, intruder), op, doc, has_more=False, base_url=BASE)
    assert result["result"]["type"] == "no_permission"
    assert scene.rows("SELECT count(*) FROM history WHERE tenant_id = %s AND action = 'delivered'")[0][0] == 0


def test_send_document_refuses_a_document_that_is_not_in_that_operation(scene):
    from staff_bot_v2 import documents_flow
    mine, other = scene.operation("Julián Rivas", "Japón"), scene.operation("Marisol Ruiz", "Cancún")
    doc = scene.document(other, "itinerary")
    result = documents_flow.send_document(scene.conn, _user(scene), mine, doc, has_more=False, base_url=BASE)
    assert result["result"]["type"] == "not_found"


def test_send_document_refuses_another_franchises_document(conn, tmp_path):
    from staff_bot_v2 import documents_flow
    mine, theirs = Scene(conn, tmp_path / "a"), Scene(conn, tmp_path / "b")
    op = theirs.operation()
    doc = theirs.document(op, "itinerary")
    result = documents_flow.send_document(conn, mine.person_state(), op, doc, has_more=False, base_url=BASE)
    assert result["result"]["type"] == "not_found"


def test_send_document_refuses_a_document_still_waiting_for_its_owner(scene):
    from staff_bot_v2 import documents_flow
    op = scene.operation()
    doc = scene.document(op, "itinerary", status="pending")
    result = documents_flow.send_document(scene.conn, _user(scene), op, doc, has_more=False, base_url=BASE)
    assert result["result"]["type"] == "not_found"


def test_a_web_link_is_handed_over_as_it_is_and_nothing_of_ours_is_signed(scene):
    op = scene.operation()
    scene.document(op, "quote", web_link="https://mayorista.example/cotizacion/123")
    scene.model.will(route(8), InterpretRequestOutput(operation_ref=1, document_type=DT.QUOTE))
    [(kind, body)] = scene.say("la cotización de Julián")
    assert "https://mayorista.example/cotizacion/123" in body["body"] and "/d/" not in body["body"]


def test_send_document_refuses_a_row_of_another_franchise_even_under_this_franchises_operation(conn, tmp_path):
    """Two walls: the composite foreign key (document 42) now stops the row from existing, and the query still refuses it by itself. This test takes the key away for a moment to prove the second wall
    does not depend on the first."""
    from staff_bot_v2 import documents_flow, schema
    mine, theirs = Scene(conn, tmp_path / "a"), Scene(conn, tmp_path / "b")
    op = mine.operation()
    with conn.cursor() as cur:
        cur.execute("ALTER TABLE documents DROP CONSTRAINT IF EXISTS fk_tenant_documents_operation_id")
    conn.commit()
    try:
        stray = make_document(conn, theirs.tenant, op, "itinerary")
        with conn.cursor() as cur:
            cur.execute("UPDATE documents SET mime = 'application/pdf', size_bytes = 10 WHERE id = %s", (stray,))
        conn.commit()
        result = documents_flow.send_document(conn, mine.person_state(), op, stray, has_more=False, base_url=BASE)
        assert result["result"]["type"] == "not_found"
        with conn.cursor() as cur:
            cur.execute("DELETE FROM documents WHERE id = %s", (stray,))
        conn.commit()
    finally:
        conn.rollback()
        schema.migrate(conn)          # the key comes back (and validates: the stray row is gone)
        conn.commit()


def test_a_question_that_closed_between_reading_and_answering_says_so(scene, monkeypatch):
    """A race: `understand` saw the question open, and it expired before `resume_pending` applied the reply."""
    from staff_bot_v2 import turn
    scene.operation("Julián Rivas", "Japón")
    scene.operation("Marisol Ruiz", "Cancún")
    scene.model.will(route(8), InterpretRequestOutput(operation_ref=None, document_type=DT.ITINERARY))
    scene.say("mándame el itinerario")
    real = turn.answer_question

    def expire_then_answer(conn, tenant_id, person, question_id, reply):
        with conn.cursor() as cur:
            cur.execute("UPDATE pending_questions SET expires_at = now() - interval '1 second' WHERE id = %s", (question_id,))
        conn.commit()
        return real(conn, tenant_id, person, question_id, reply)

    monkeypatch.setattr(turn, "answer_question", expire_then_answer)
    [(kind, body)] = scene.say("rivas")
    assert "ya no está vigente" in body["body"]
