# -*- coding: utf-8 -*-
"""A cancelled operation is never named as if it were active, whatever the message is about (CAN-09; Edgar, 2026-10-03: "cada vez que la mencione por cualquier motivo"). One function names an operation for the person
(`wording.describe_operation`, `status_tag`) and every message that names one takes it from there: documents saved, delivered and listed, the which-operation options of documents, reminders and queries. The flows that already
refuse a cancelled operation with their own reason (a payment, a change, a conversion) are not touched. The quote/sale word is the type of the operation (documents said "la venta" for every operation).

What the MODEL is shown is not touched either: the candidate list of documents stays without a status (the label is added to what the person reads)."""
import json

import pytest

from staff_bot_v2 import query_flow, wording
from staff_bot_v2.contracts import AnswersPending as AP
from staff_bot_v2.contracts import DocumentType as DT
from staff_bot_v2.contracts import Result, ResultType
from staff_bot_v2.nodes.interpret_document_request import InterpretRequestOutput
from staff_bot_v2.nodes.classify_request import ClassifyRequestOutput
from staff_bot_v2.tests.test_convert_quote import quote
from staff_bot_v2.tests.test_register_flow import conn  # noqa: F401
from staff_bot_v2.tests.test_reminder_flow import reading as reminder_reading
from staff_bot_v2.tests.test_reminder_flow import route10
from staff_bot_v2.tests.test_turn import PDF, file_says, link_secret, route, scene  # noqa: F401


def everything_said(sent):
    return json.dumps([body for _, body in sent], ensure_ascii=False)


# --- the one function ---

@pytest.mark.parametrize("status, tag", [("cancelled", " (cancelada)"), ("lost", " (perdida)"), ("active", ""), (None, ""), ("", "")])
def test_a_cancelled_sale_reads_cancelada_a_lost_quote_reads_perdida_and_anything_else_reads_as_nothing(status, tag):
    assert wording.status_tag(status) == tag
    assert wording.describe_operation("Valerie Bala", "Cancún", status) == "Valerie Bala a Cancún" + tag
    assert wording.describe_operation("Valerie Bala", "", status) == "Valerie Bala" + tag


def test_the_word_is_the_type_of_the_operation_and_a_sale_when_it_is_not_known():
    assert [wording.operation_word(t) for t in ("quote", "sale", None)] == ["la cotización", "la venta", "la venta"]


# --- the messages of documents ---

def test_a_file_saved_in_a_cancelled_quote_says_cotizacion_and_cancelada_and_in_an_active_one_only_cotizacion(scene):
    lost = scene.operation("Valerie Bala Cano", "Cancún", status="lost")
    scene.model.will(route(7), file_says(DT.VOUCHER, 1))
    [(_, body)] = scene.say("voucher de Valerie", files=[("hotel.pdf", "application/pdf", PDF)])
    assert body["body"] == "Guardé el voucher en la cotización de Valerie Bala Cano a Cancún (perdida)."
    assert lost


def test_a_file_saved_in_an_active_quote_has_no_label(scene):
    scene.operation("Valerie Bala Cano", "Cancún")
    scene.model.will(route(7), file_says(DT.VOUCHER, 1))
    [(_, body)] = scene.say("voucher de Valerie", files=[("hotel.pdf", "application/pdf", PDF)])
    assert body["body"] == "Guardé el voucher en la cotización de Valerie Bala Cano a Cancún."


def test_a_file_saved_in_a_cancelled_sale_says_venta_and_cancelada(scene):
    quote(scene.conn, scene.tenant, scene.person, "Norma Beltrán Ríos", "Los Cabos", kind="sale", status="cancelled")
    scene.model.will(route(7), file_says(DT.VOUCHER, 1))
    [(_, body)] = scene.say("voucher de Norma", files=[("hotel.pdf", "application/pdf", PDF)])
    assert body["body"] == "Guardé el voucher en la venta de Norma Beltrán Ríos a Los Cabos (cancelada)."


def test_a_document_handed_over_from_a_cancelled_quote_says_so(scene):
    op = scene.operation("Valerie Bala Cano", "Cancún", status="lost")
    scene.document(op, "itinerary", file_name="itinerario.pdf")
    scene.model.will(route(8), InterpretRequestOutput(operation_ref=1, document_type=DT.ITINERARY))
    sent = scene.say("Mándame el itinerario de Valerie")
    assert "itinerario de Valerie Bala Cano a Cancún (perdida)" in sent[0][1]["body"]


def test_the_inventory_of_a_cancelled_quote_says_cotizacion_and_cancelada_even_when_it_is_empty(scene):
    scene.operation("Valerie Bala Cano", "Cancún", status="lost")
    scene.model.will(route(8), InterpretRequestOutput(operation_ref=1, document_type=DT.ITINERARY))
    [(_, body)] = scene.say("Mándame el itinerario de Valerie")
    assert body["body"].startswith("La cotización de Valerie Bala Cano a Cancún (perdida) no tiene documentos guardados.")
    assert "Cotización perdida" in body["body"]      # and the card of the record follows, not a dead end


def test_the_question_whose_is_this_file_labels_the_cancelled_twin_and_not_the_active_one(scene):
    scene.operation("Valerie Bala Cano", "Cancún")
    scene.operation("Valerie Bala Cano", "Cancún", status="lost")
    scene.model.will(route(7), file_says(DT.VOUCHER, None))
    said = everything_said(scene.say("este voucher", files=[("hotel.pdf", "application/pdf", PDF)]))
    assert said.count("(perdida)") == 1 and "Cancún" in said


def test_the_candidates_the_model_is_shown_carry_no_status_on_purpose(scene):
    from staff_bot_v2.nodes.find_operation import list_candidate_operations
    scene.operation("Valerie Bala Cano", "Cancún", status="lost")
    [candidate] = list_candidate_operations(scene.conn, scene.tenant, "valerie")
    assert not hasattr(candidate, "status") and set(vars(candidate)) == {"id", "client", "destination"}          # nothing the model reads changed: no recording is stale


# --- reminders ---

def test_a_reminder_that_names_several_operations_labels_the_cancelled_one(scene):
    quote(scene.conn, scene.tenant, scene.person, "Valerie Bala Cano", "Cancún")
    quote(scene.conn, scene.tenant, scene.person, "Valerie Bala Cano", "Cancún", status="lost")
    scene.model.will(route10("Valerie"), reminder_reading(text="cobrar", literal_when="mañana", proposed_when="2026-09-30T09:00", operation_ref="Valerie"))
    said = everything_said(scene.say("recuérdame cobrar lo de Valerie mañana"))
    assert said.count("perdida") == 1


def test_a_reminder_linked_to_a_single_cancelled_operation_says_so_in_its_summary(scene):
    quote(scene.conn, scene.tenant, scene.person, "Norma Beltrán Ríos", "Los Cabos", kind="sale", status="cancelled")
    scene.model.will(route10("Norma"), reminder_reading(text="cobrar", literal_when="mañana", proposed_when="2026-09-30T09:00", operation_ref="Norma"))
    said = everything_said(scene.say("recuérdame cobrar lo de Norma mañana"))
    assert "Norma Beltrán Ríos a Los Cabos (cancelada)" in said


# --- queries ---

def test_the_which_one_options_of_a_query_label_a_cancelled_operation():
    results = {"ids": [1, 2], "operations": [
        {"client": "Valerie Bala", "destination": "Cancún", "departure_date": "2026-12-19", "folio": 2, "status": "active"},
        {"client": "Valerie Bala", "destination": "Cancún", "departure_date": "2026-12-19", "folio": 3, "status": "lost"}]}
    first, second = query_flow._options(results)
    assert first.description == "Cancún · 19 dic 2026 · referencia 2" and second.description == "Cancún · 19 dic 2026 · referencia 3 · perdida"
