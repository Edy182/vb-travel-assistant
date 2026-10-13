# -*- coding: utf-8 -*-
"""`ask_which_pending` (rule PED-03, documents 13 and 15): the router could not tell WHICH of several open questions a reply answers (or whether
it answers one at all). It is never guessed: the person is asked, with the open questions as options and "Otra cosa" as the way out. No model.

The message that caused the doubt is kept in the question's `subject` and applied to the chosen question when it is answered, so the person
never has to say it twice. This question lives `LIFETIME_SECONDS` (not the 7 days of the others): if it is ignored it must not stay the
"latest question" and capture the replies to the real ones, which the router would then read against the wrong text.

Nothing in this file imports `langgraph` or `langchain`.
"""
from __future__ import annotations

from staff_bot_v2.nodes import ask_for_data as afd
from staff_bot_v2.nodes.ask_for_data import FIELD_PHRASE, Option, QuestionKind, fit
from staff_bot_v2.nodes.read_context import PendingQuestionInfo, pending_questions

FLOW = "which_pending"
NEW_TOPIC = "new"
MAX_LISTED = 4                 # plus "Otra cosa": at most 5 options (a list holds 10; more would ask the person to narrow down, which makes no sense here)
LIFETIME_SECONDS = 30 * 60


def describe(question: PendingQuestionInfo) -> Option:
    """What the person recognises the question by (the operation or the file it is about) and what it is asking."""
    subject, kind = question.subject, question.kind
    about = subject.get("have") or subject.get("file_name") or subject.get("client")
    if kind == QuestionKind.COMPLETE_DRAFT:
        fields = subject.get("fields") or [subject.get("field")]
        asks = {"client_match": "si es la misma persona", "alternative": "si es otra opción del mismo viaje", "price_basis": "si el precio es el total o por persona"}.get(subject.get("purpose")) or ", ".join(FIELD_PHRASE.get(f, "un dato") for f in fields)   # the question about a similar client is not about the passenger's name
        about = about or ("la venta en curso" if subject.get("operation_kind") == "sale" else "la cotización en curso")
    elif kind == QuestionKind.WHICH_OPERATION and subject.get("purpose") == "quote_kind":   # a quote file nobody owns: the person knows it by its name
        about, asks = subject.get("file_name") or "Un archivo", "si es una cotización nueva o el documento de una que ya tienes"
    elif kind == QuestionKind.WHICH_OPERATION and subject.get("purpose") == "which":  # a question about the data that matched several operations: the person knows it by what they asked
        about, asks = "Tu pregunta", f"«{fit(subject.get('question', ''), 40)}»: de cuál venta"
    else:
        asks = {QuestionKind.MATERIAL_KIND: "si la conversación es una cotización o una venta", QuestionKind.DISCARD_DRAFT: "si descarto el registro", QuestionKind.WAS_SETTLED: "si la venta ya está liquidada", QuestionKind.WHICH_CURRENCY: "la moneda", QuestionKind.FIX_WHAT: "qué corregir", QuestionKind.PAYMENT_DATA: "un dato del abono",
                QuestionKind.WHICH_PAYMENT: "cuál abono corregir", QuestionKind.AMOUNT_SCOPE: "si es el total o un abono",
                QuestionKind.WHICH_FOR_TOTAL: "a cuál abono se ajusta el total", QuestionKind.SUPPLIER_DATA: "un dato del proveedor", QuestionKind.SUPPLIER_CHOICE: "una elección sobre el proveedor",
                QuestionKind.REMINDER_DATA: "un dato del recordatorio", QuestionKind.WHICH_WHEN: "cuál fecha es", QuestionKind.WHICH_REMINDER: "cuál recordatorio es",
                QuestionKind.POSTPONE_WHEN: "hasta cuándo posponer", QuestionKind.REMINDER_FIELD: "qué cambiar del recordatorio",
                QuestionKind.WHICH_SUPPLIER: "cuál proveedor es", QuestionKind.WHICH_CONTACT: "cuál contacto es", QuestionKind.CHANGE_DATA: "un dato del cambio",
                QuestionKind.WHICH_SCOPE: "si aplica a todas las del cliente", QuestionKind.CLOSURE_REASON: "el motivo de la cancelación",
                QuestionKind.WHICH_OPERATION: "de cuál venta es", QuestionKind.DOCUMENT_TYPE: "qué tipo de documento es",
                QuestionKind.WHICH_DOCUMENT: "cuál documento mandar"}.get(kind, "una respuesta")
        about = about or "algo pendiente"
    return Option(str(question.id), about, asks)


def open_which_pending(conn, tenant_id: int, salesperson_id: int, reply: dict) -> list[dict]:
    """The messages asking which one. `reply` is `{"text", "button_id"}` of the message that could belong to several."""
    listed = [describe(q) for q in pending_questions(conn, tenant_id, salesperson_id)[:MAX_LISTED]]
    options = [*listed, Option(NEW_TOPIC, "Otra cosa", "es un tema nuevo")]
    subject = {"flow": FLOW, "reply": {"text": reply.get("text", ""), "button_id": reply.get("button_id")}}
    _, messages = afd.open_question(conn, tenant_id, salesperson_id, QuestionKind.WHICH_PENDING, subject, options,
                                    lifetime_seconds=LIFETIME_SECONDS)
    return messages
