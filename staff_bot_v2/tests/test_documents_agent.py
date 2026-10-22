# -*- coding: utf-8 -*-
"""The documents agent (EXPERIMENT, off unless DOCUMENTS_AGENT=1; document 09). The model's steps are scripted: these tests prove the WIRING and the LIMITS (what the code does with a step), not what a model decides;
that is measured with the real model in `evals/staff_v2/conversations_real.py --agent`."""
import pytest

from staff_bot_v2.tests._factories import grant_permissions
from staff_bot_v2 import documents_agent as agent
from staff_bot_v2.contracts import DocumentType as DT
from staff_bot_v2.documents_agent import AgentStep
from staff_bot_v2.tests.test_query_flow import talking  # noqa: F401
from staff_bot_v2.tests.test_register_flow import conn  # noqa: F401
from staff_bot_v2.tests.test_turn import link_secret, route, scene  # noqa: F401


def step(tool, **kw):
    base = dict(words=None, operation_number=None, document_type=None, text=None)
    return AgentStep(tool=tool, **{**base, **kw})


@pytest.fixture()
def on(monkeypatch):
    monkeypatch.setenv(agent.ENV_FLAG, "1")


@pytest.fixture()
def save_on(monkeypatch):
    monkeypatch.setenv(agent.SAVE_ENV_FLAG, "1")


def test_off_by_default_the_agent_is_never_called(talking):
    operation = talking.operation("Julián Rivas", "Japón")
    talking.document(operation, "itinerary", file_name="a.pdf")
    from staff_bot_v2.nodes.interpret_document_request import InterpretRequestOutput
    talking.model.will(route(8), InterpretRequestOutput(operation_ref=1, document_type=DT.ITINERARY))
    talking.say("el itinerario de Julián")
    assert "Operations (numbered)" not in talking.model.shown[-1] and not agent.enabled()


def test_one_step_send_hands_the_file_through_the_same_delivery_code(on, talking):
    operation = talking.operation("Julián Rivas", "Japón")
    talking.document(operation, "itinerary", file_name="a.pdf")
    talking.model.will(route(8), step("send_document", operation_number=1, document_type=DT.ITINERARY))
    sent = talking.say("el itinerario de Julián")
    assert any("/d/" in (body.get("url") or body.get("body") or "") for _, body in sent)          # the signed link: `deliver_step` ran
    assert talking.state_of()["active_operation"] == operation and "Operations (numbered)" in talking.model.shown[-1]


def test_a_search_then_a_send_sees_the_result_of_the_first_step(on, talking):
    talking.operation("Julián Rivas", "Japón")
    valerie = talking.operation("Valerie Bala", "Cancún")
    talking.document(valerie, "voucher", file_name="v.pdf")
    talking.model.will(route(8), step("find_operations", words="Valerie"), step("list_documents", operation_number=1), step("send_document", operation_number=1, document_type=DT.VOUCHER))
    sent = talking.say("el voucher de la de Cancún")
    assert "Step 1: find_operations" in talking.model.shown[-2] and "voucher: 1" in talking.model.shown[-1]
    assert any("/d/" in (body.get("url") or body.get("body") or "") for _, body in sent)


def test_a_number_outside_the_list_is_refused_and_the_model_gets_another_try(on, talking):
    operation = talking.operation("Julián Rivas", "Japón")
    talking.document(operation, "itinerary", file_name="a.pdf")
    talking.model.will(route(8), step("send_document", operation_number=9, document_type=DT.ITINERARY), step("send_document", operation_number=1, document_type=DT.ITINERARY))
    sent = talking.say("el itinerario")
    assert "invalid operation number" in talking.model.shown[-1]
    assert any("/d/" in (body.get("url") or body.get("body") or "") for _, body in sent)


def test_a_reply_ends_the_turn_with_the_models_words_cut_to_the_limit(on, talking):
    talking.operation("Julián Rivas", "Japón")
    talking.model.will(route(8), step("reply", text="¿De cuál cliente? " + "x" * 900))
    [(kind, body)] = talking.say("mándame el archivo")
    assert kind == "text" and body["body"].startswith("¿De cuál cliente?") and len(body["body"]) <= agent.MAX_REPLY_CHARS


def test_out_of_steps_ends_asking_never_guessing(on, talking):
    talking.operation("Julián Rivas", "Japón")
    talking.model.will(route(8), *[step("find_operations", words="Julián") for _ in range(agent.MAX_ROUNDS)])
    [(kind, body)] = talking.say("mándame algo")
    assert "No estoy seguro" in body["body"] and talking.model.calls == 1 + agent.MAX_ROUNDS


def test_permission_still_lives_in_code_a_passport_is_refused_to_a_non_owner(on, talking):
    operation = talking.operation("Julián Rivas", "Japón", owner=False) if "owner" in talking.operation.__code__.co_varnames else talking.operation("Julián Rivas", "Japón")
    talking.document(operation, "passport", file_name="p.pdf")
    other = __import__("staff_bot_v2.tests._factories", fromlist=["x"]).make_salesperson(talking.conn, talking.tenant)
    with talking.conn.cursor() as cur:
        cur.execute("UPDATE operations SET vendedor_id = %s WHERE id = %s", (other, operation))
    talking.conn.commit()
    grant_permissions(talking.conn, talking.person, see_all=True)     # may see the colleague's trip (document 44); the passport is still not theirs to ask for
    talking.model.will(route(8), step("send_document", operation_number=1, document_type=DT.PASSPORT))
    [(kind, body)] = talking.say("el pasaporte de Julián")
    assert "/d/" not in body["body"] and "solo lo puede hacer" in body["body"].lower()


# --- request 7: whose is the file, when the owner can be a sale that is still being registered (real chat, 2026-10-03) ---

def owner(tool, **kw):
    return agent.OwnerStep(**{**dict(tool=tool, target_number=None, document_type=None, text=None), **kw})


def _open_sale(talking, client="Valeria Mendoza", destination="Cancún"):
    from staff_bot_v2 import drafts
    from staff_bot_v2.operation_data import Kind, OperationData
    return drafts.create_draft(talking.conn, talking.tenant, talking.person, OperationData(kind=Kind.SALE, primary_passenger=client, destination=destination))


def _file_rows(talking):
    with talking.conn.cursor() as cur:
        cur.execute("SELECT id, type, status, operation_id FROM documents WHERE tenant_id = %s ORDER BY id", (talking.tenant,))
        return cur.fetchall()


def _question(talking):
    with talking.conn.cursor() as cur:
        cur.execute("SELECT data, options FROM pending_questions WHERE tenant_id = %s AND status = 'open' ORDER BY id DESC LIMIT 1", (talking.tenant,))
        return cur.fetchone()


def _save(talking, text="este es el itinerario"):
    from staff_bot_v2.tests.test_turn import PDF
    return talking.say(text, files=[("itinerario.pdf", "application/pdf", PDF)])


def test_a_file_while_a_sale_is_open_asks_whose_it_is_and_the_question_offers_that_sale_and_is_stored(save_on, talking):
    draft = _open_sale(talking)
    talking.operation("Julián Rivas", "Japón")
    talking.model.will(route(7), owner("ask", document_type=DT.ITINERARY))
    sent = _save(talking)
    data, options = _question(talking)
    assert data["subject"]["agent"] is True and data["subject"]["file_name"] == "itinerario.pdf"
    assert options[0]["value"] == f"d:{draft.id}" and options[0]["label"] == "Valeria Mendoza" and "en registro" in options[0]["description"]
    assert len(options) == 2                                                          # the sale being registered first, then the saved operation
    assert _file_rows(talking)[0][1:3] == ("itinerary", "pending")                 # the kind it read stays with the waiting file
    assert any(kind in ("buttons", "list") for kind, _ in sent)


def test_assign_to_the_sale_being_registered_keeps_the_file_with_the_draft_not_with_an_operation(save_on, talking):
    from staff_bot_v2 import drafts
    draft = _open_sale(talking)
    talking.model.will(route(7), owner("assign", target_number=1, document_type=DT.ITINERARY))
    [(kind, body)] = _save(talking, "el itinerario de la venta de Valeria que estoy registrando")
    assert "Guardé el itinerario con la venta de Valeria Mendoza que estás registrando" in body["body"]
    (document_id, doc_type, status, operation_id), = _file_rows(talking)
    assert (doc_type, status, operation_id) == ("itinerary", "pending", None) and drafts.file_ids(talking.conn, talking.tenant, draft.id) == [document_id]


def test_a_tap_on_the_draft_option_keeps_the_file_with_the_draft(save_on, talking):
    from staff_bot_v2 import drafts
    draft = _open_sale(talking)
    talking.operation("Julián Rivas", "Japón")
    talking.model.will(route(7), owner("ask", document_type=DT.ITINERARY))
    sent = _save(talking)
    button = next(b for _, body in sent for b in (body.get("buttons") or []) if "Valeria" in b["label"])
    [(kind, body)] = talking.say(button=button["id"])
    assert "con la venta de Valeria Mendoza que estás registrando" in body["body"]
    assert len(drafts.file_ids(talking.conn, talking.tenant, draft.id)) == 1


def test_a_typed_answer_that_no_option_matches_is_read_by_the_agent_and_goes_back_as_the_option_number(save_on, talking):
    from staff_bot_v2 import drafts
    from staff_bot_v2.nodes.classify_request import AnswersPending, ClassifyRequestOutput
    draft = _open_sale(talking)
    talking.operation("Julián Rivas", "Japón")
    talking.model.will(route(7), owner("ask", document_type=DT.ITINERARY))
    _save(talking)
    talking.model.will(ClassifyRequestOutput(answers_pending=AnswersPending.YES, requests=[], special=None, operation_reference=None), agent.OwnerChoice(option_number=1))
    [(kind, body)] = talking.say("es de la venta que estoy registrando")
    assert "con la venta de Valeria Mendoza que estás registrando" in body["body"] and "Question: whose is the file" in talking.model.shown[-1]
    assert len(drafts.file_ids(talking.conn, talking.tenant, draft.id)) == 1


def test_a_typed_answer_the_plain_matching_understands_never_reaches_a_model(save_on, talking):
    _open_sale(talking)
    julian = talking.operation("Julián Rivas", "Japón")
    talking.model.will(route(7), owner("ask", document_type=DT.ITINERARY))
    _save(talking)
    calls = talking.model.calls
    talking.say("es de Julián")
    assert talking.model.calls == calls                                                # not the router, not the agent: the shortcut matched the label in code
    assert _file_rows(talking)[0][2:] == ("attached", julian)


def test_a_model_that_cannot_say_leaves_the_plain_re_ask_with_the_options(save_on, talking):
    from staff_bot_v2.nodes.classify_request import AnswersPending, ClassifyRequestOutput
    _open_sale(talking)
    talking.operation("Julián Rivas", "Japón")
    talking.model.will(route(7), owner("ask", document_type=DT.ITINERARY))
    _save(talking)
    from staff_bot_v2.nodes.choose_option import OptionChoice
    talking.model.will(ClassifyRequestOutput(answers_pending=AnswersPending.YES, requests=[], special=None, operation_reference=None), agent.OwnerChoice(option_number=None),
                       OptionChoice(option_number=None, decisive_words=None))   # since the typed-reply option reader is always on (c0fab17) a reply no option matches is read twice: by the documents agent and by this one; both cannot decide
    [(kind, body)] = talking.say("pues de la otra")
    assert "No te entendí" in body["body"] and _file_rows(talking)[0][2] == "pending"


def test_an_invalid_target_number_is_refused_and_two_bad_rounds_end_asking_the_person(save_on, talking):
    _open_sale(talking)
    talking.model.will(route(7), *[owner("assign", target_number=9, document_type=DT.ITINERARY) for _ in range(agent.MAX_OWNER_ROUNDS)])
    sent = _save(talking)
    assert "invalid target number" in talking.model.shown[-1]
    assert any(kind in ("buttons", "list") for kind, _ in sent) and _file_rows(talking)[0][2] == "pending"          # asked with the options: nothing guessed


def test_an_owner_without_a_kind_asks_the_kind_first(save_on, talking):
    _open_sale(talking)
    talking.model.will(route(7), owner("assign", target_number=1, document_type=None))
    sent = _save(talking)
    assert "tipo de documento" in " ".join(body.get("body", "") for _, body in sent).lower()


def test_a_model_that_fails_twice_keeps_the_file_and_asks_its_kind(save_on, talking):
    from staff_bot_v2.tests.test_turn import TWICE
    _open_sale(talking)
    talking.model.will(route(7), *TWICE)
    sent = _save(talking)
    assert _file_rows(talking)[0][2] == "pending" and "tipo de documento" in " ".join(body.get("body", "") for _, body in sent).lower()


def test_a_draft_that_closed_before_the_answer_says_so_and_loses_nothing(save_on, talking):
    from staff_bot_v2 import drafts
    draft = _open_sale(talking)
    talking.operation("Julián Rivas", "Japón")
    talking.model.will(route(7), owner("ask", document_type=DT.ITINERARY))
    sent = _save(talking)
    drafts.close_draft(talking.conn, talking.tenant, talking.person, draft.id, "discarded")
    button = next(b for _, body in sent for b in (body.get("buttons") or []) if "Valeria" in b["label"])
    [(kind, body)] = talking.say(button=button["id"])
    assert "ya no está en registro" in body["body"] and _file_rows(talking)[0][2] == "pending"


def test_ask_which_opens_the_stored_question_with_buttons_and_its_answer_is_resolved_in_code(on, talking):
    julian = talking.operation("Julián Duarte", "Japón")
    luis = talking.operation("Luis Duarte", "Los Cabos")
    talking.document(julian, "itinerary", file_name="a.pdf")
    talking.document(luis, "itinerary", file_name="b.pdf")
    talking.model.will(route(8), step("ask_which", document_type=DT.ITINERARY))
    sent = talking.say("el itinerario de Duarte")
    button = next(b for _, body in sent for b in (body.get("buttons") or []) if "Luis" in b["label"])      # a stored question: its buttons carry the question's id
    calls = talking.model.calls
    sent = talking.say(button=button["id"])
    assert talking.model.calls == calls and any("/d/" in (body.get("url") or body.get("body") or "") for _, body in sent)   # the tap delivered Luis's file with no model in between


# --- the file kept for a sale that is being registered is READ into it (real chat, 2026-10-04: «lee de ahí las fechas») ---

ITINERARY_TEXT = "Itinerario Cancún para dos adultos\nSalida: 5 de enero de 2027, vuelo desde Ciudad de México\nRegreso: 12 de enero de 2027, vuelo desde Cancún\nHotel todo incluido, traslados redondos"


def _kept_with(talking, doc_type=DT.ITINERARY, pdf=None):
    from staff_bot_v2.tests.test_prepare_material import text_pdf
    return talking.say("el itinerario de la venta de Valeria que estoy registrando", files=[("itinerario.pdf", "application/pdf", pdf or text_pdf(ITINERARY_TEXT))])


def test_a_file_kept_for_the_sale_is_read_and_fills_the_dates_it_says(save_on, talking):
    from datetime import date
    from staff_bot_v2 import drafts
    from staff_bot_v2.tests.test_register_flow import got, reading
    draft = _open_sale(talking)
    talking.model.will(route(7), owner("assign", target_number=1, document_type=DT.ITINERARY),
                       reading(departure_date=got("2027-01-05", "Salida: 5 de enero de 2027"), return_date=got("2027-01-12", "Regreso: 12 de enero de 2027")))
    sent = _kept_with(talking)
    said = " ".join(body.get("body", "") for _, body in sent)
    assert "Guardé el itinerario con la venta de Valeria Mendoza que estás registrando" in said
    now = drafts.load_draft(talking.conn, talking.tenant, talking.person, draft.id).data
    assert (now.departure_date, now.return_date) == (date(2027, 1, 5), date(2027, 1, 12))
    assert "fecha de salida" not in said.split("estás registrando", 1)[1]                  # it no longer asks for what the file said


def test_a_sensitive_kind_is_kept_but_never_read(save_on, talking):
    draft = _open_sale(talking)
    talking.model.will(route(7), owner("assign", target_number=1, document_type=DT.PASSPORT))      # no reading is scripted: a model call would raise
    sent = _kept_with(talking)
    assert "Guardé el pasaporte con la venta de Valeria Mendoza" in " ".join(body.get("body", "") for _, body in sent) and talking.model.calls == 2


def test_a_reading_that_fails_says_so_and_the_file_stays_kept(save_on, talking):
    from staff_bot_v2 import drafts
    from staff_bot_v2.tests.test_turn import TWICE
    draft = _open_sale(talking)
    talking.model.will(route(7), owner("assign", target_number=1, document_type=DT.ITINERARY), *TWICE)
    sent = _kept_with(talking)
    said = " ".join(body.get("body", "") for _, body in sent)
    assert "Guardé el itinerario" in said and "No alcancé a leer el archivo" in said
    assert len(drafts.file_ids(talking.conn, talking.tenant, draft.id)) == 1


def test_a_tap_on_the_sale_also_reads_the_file(save_on, talking):
    from datetime import date
    from staff_bot_v2 import drafts
    from staff_bot_v2.tests.test_prepare_material import text_pdf
    from staff_bot_v2.tests.test_register_flow import got, reading
    draft = _open_sale(talking)
    talking.operation("Julián Rivas", "Japón")
    talking.model.will(route(7), owner("ask", document_type=DT.ITINERARY))
    sent = talking.say("este es el itinerario", files=[("itinerario.pdf", "application/pdf", text_pdf(ITINERARY_TEXT))])
    button = next(b for _, body in sent for b in (body.get("buttons") or []) if "Valeria" in b["label"])
    talking.model.will(reading(departure_date=got("2027-01-05", "Salida: 5 de enero de 2027"), return_date=got("2027-01-12", "Regreso: 12 de enero de 2027")))
    sent = talking.say(button=button["id"])
    assert "Guardé el itinerario con la venta de Valeria Mendoza" in " ".join(body.get("body", "") for _, body in sent)
    assert drafts.load_draft(talking.conn, talking.tenant, talking.person, draft.id).data.departure_date == date(2027, 1, 5)
