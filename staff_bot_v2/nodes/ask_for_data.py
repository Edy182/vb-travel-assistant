# -*- coding: utf-8 -*-
"""`ask_for_data`, the shared piece that asks the salesperson for something the
bot needs and waits for the answer (document 15). No model: questions come from
templates and answers are matched by rules. THE FIRST REAL USE OF `langgraph`
IN THIS PROJECT's graph code (the pause).

How a question travels (rules PED-01 to PED-04, PED-08, PED-11):

    build_question -> save_pending_question -> ask (PAUSE) -> read_reply
                                                  ^              |
                                                  +-- re_ask <---+ (not understood, at most twice)
                                                                 |
                                                            put_on_hold (after the second re-ask)

- `ask` calls `interrupt()`: the graph stops, its state is saved by the
  checkpointer, and the value handed to `interrupt` goes out to whoever ran the
  graph. Here that value is the messages to send, so the runner writes them to
  the outbox (`respond`, document 16). When the answer arrives the graph is
  resumed with `Command(resume=...)` and `interrupt()` returns that answer.
- On resuming, LangGraph re-runs ONLY the node that paused (verified 2026-09-27,
  document 05, section 15), never the ones before it. That is why saving the
  question is its own node BEFORE `ask`.
- Re-asking is an edge back to `ask`, not a loop inside it: a loop with the pause
  inside would repeat every earlier iteration on resume (document 15, decision 3).
- The state holds only plain dicts, lists, strings and numbers: with
  `LANGGRAPH_STRICT_MSGPACK` on (document 26) a custom type in the state is
  refused when it is restored. The database connection never travels in the
  state either: nodes get it from `get_conn`, given to `make_ask_for_data`.

Options: up to 3 become buttons, 4 to 10 a list, more than 10 a plain question
that asks to narrow down (WhatsApp's limits, document 28). The salesperson can
tap, write the number, or write (part of) the label; anything else is "not
understood". Free-text questions (no options, like "how much was the
commission?") come back as the raw text: interpreting it belongs to the model
node of the subgraph that asked (document 15).

This piece is entered only when `understand` decided the message is the reply to
the pending question; a new topic never reaches it (document 13).

`[NEEDS CLARIFICATION]` the Spanish wording below is a first draft for Edgar and
Gisela to correct.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from enum import StrEnum
from typing import Optional, TypedDict

from staff_bot_v2.contracts import (
    ButtonsMessage, ListMessage, ListRow, MessageButton, OutputMessage, TextMessage,
)
from staff_bot_v2.operation_data import Field as DataField

MAX_BUTTONS = 3
MAX_LIST_ROWS = 10
MAX_REASKS = 2  # rule PED-11: after two re-asks the question is put on hold
QUESTION_LIFETIME_DAYS = 7  # rule PED-07: discard notice at 7 days (numbers proposed, to confirm in use)
# How long a question of a DRAFT captures the person's typed replies. The row lives 7 days (the draft's data does, and the notices of PED-07 hang from it), but the
# capture is bounded: Amazon Lex V2 sessions last 5 minutes by default and 24 hours at most, Dialogflow CX 30 minutes up to 24 hours, Rasa 60 minutes, and all of them keep the
# collected data apart and restore it on purpose (document 06). After it a late answer finds its draft by asking to resume it ("sigue lo de Julián"). Only the questions of a
# registration: the documents' have no resume path yet, so theirs keep the 7 days.
CAPTURE_WINDOW_HOURS = 24
# The questions of a REMINDER or a SUPPLIER capture for much less: they are cheap to ask again ("recuérdame el viernes cobrarle a Javier") and have no draft to bring back, so a question the person walked away from
# must not keep swallowing their messages, a hello included, for the rest of its seven days. Found in a real chat (2026-10-02): a reminder question left at 15:13 made the "Hola" of 23:05 answer "No estoy seguro de
# lo que necesitas". Three hours is a heuristic of ours, generous next to the session lengths of Lex (5 minutes by default), Dialogflow CX (30) and Rasa (60); a measured number would replace it.
SHORT_CAPTURE_HOURS = 3
# The questions that clarify ONE action (a change of a data, a payment, the reason of a cancellation): 60 minutes. They have nothing to resume (the action is asked again in a sentence) and a late answer applied to
# them is the costly mistake: found in a real chat (2026-10-05), the question about a sale's date left open from 14:07 was still capturing at 17:34, hours after the person had moved on. Sources
# (document 15): the replies to a message come fast and with a long tail (about 70% of the WhatsApp messages of a published study were answered in 5 minutes, 0.22% took more than a week), pending approvals
# should expire and fail closed (Cloudflare), the references' sessions last 30 to 60 minutes (Dialogflow CX, Rasa) and at most 24 hours. 60 minutes is OUR heuristic, not a measured number: the time
# between a question and its answer in real use replaces it. A late answer is not lost silently: the question stays open until its seven days end, it only stops capturing typed replies.
ONE_SHOT_CAPTURE_MINUTES = 60


class QuestionKind(StrEnum):
    WHICH_OPERATION = "which_operation"    # whose is this file?
    DOCUMENT_TYPE = "document_type"        # what kind of document is it?
    WHICH_DOCUMENT = "which_document"      # which of several documents to send
    COMPLETE_DRAFT = "complete_draft"      # one missing (or wrong) field of a quote or sale being registered; free text
    WHICH_CURRENCY = "which_currency"      # MXN, USD or EUR
    FIX_WHAT = "fix_what"                  # "Corregir": what to change in the proposal; free text
    WHICH_PENDING = "which_pending"        # a reply that could answer one of several open questions: which one? (PED-03)
    WHICH_DRAFT = "which_draft"            # "sigue" with several drafts open: which one to resume? (REG-04)
    PAYMENT_DATA = "payment_data"          # what a payment still lacks (amount, equivalent, date); free text (document 10, rules 2 and 3)
    WHICH_PAYMENT = "which_payment"        # which of a sale's payments to correct (PAG-08)
    AMOUNT_SCOPE = "amount_scope"          # an amount to correct on a sale with several payments: the total paid, or one payment? (PAG-10)
    WHICH_FOR_TOTAL = "which_for_total"    # the total paid is to become X: which payment takes the difference, or is it a new one? (PAG-10)
    CHANGE_DATA = "change_data"            # what a change still lacks (an ambiguous or relative value, CMB-08); free text, read together with the first message
    WHICH_SCOPE = "which_scope"            # a client's data: this operation only, or every operation of the client (CMB-07)
    REMINDER_DATA = "reminder_data"        # what a reminder still lacks (what, or when); free text, read ALONE and merged over the first reading (document 11)
    WHICH_WHEN = "which_when"              # the two readings of the date disagree and both are ahead: which one (REC-09)
    WHICH_REMINDER = "which_reminder"      # which of the person's reminders to change, postpone or remove
    POSTPONE_WHEN = "postpone_when"        # the three taps of "Posponer"
    REMINDER_FIELD = "reminder_field"      # changing a reminder with no value said: what does the person change, what it says or when (two buttons)
    SUPPLIER_CHOICE = "supplier_choice"    # a choice between alternatives about a supplier or a contact, with buttons (what to change, which field, what to delete)
    SUPPLIER_DATA = "supplier_data"        # what a supplier request still lacks (a name, a phone, what to change); free text, read together with the first message (document 12)
    WHICH_SUPPLIER = "which_supplier"      # a name that is similar to, or could be, several suppliers: which one, or a new one (PRV-01)
    WHICH_CONTACT = "which_contact"        # which of a supplier's contact people
    MATERIAL_KIND = "material_kind"        # an uploaded chat arrived: is it a quote or a sale? two buttons (document 34 D9)
    CLOSURE_REASON = "closure_reason"      # why it is cancelled: the numbered list of document 08, free text read by `interpret_reason` (CAN-01)
    WAS_SETTLED = "was_settled"            # a sale of a trip that already happened: is it already paid? two buttons (Edgar, 2026-10-05); the answer changes which questions follow
    DISCARD_DRAFT = "discard_draft"        # the person said, in their own words, to throw away the registration in progress: two buttons, nothing is discarded before the tap


@dataclass(frozen=True)
class Option:
    value: str        # what the asking subgraph gets back (an id, a type name...)
    label: str        # what the person sees (shortened to fit WhatsApp)
    description: str = ""


def fit(text: str, limit: int) -> str:
    """Shortens to WhatsApp's limit with an ellipsis, never above it."""
    text = " ".join((text or "").split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def normalize(text: str) -> str:
    """Lower case, no accents, punctuation as spaces, single spaces."""
    plain = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode("ascii").lower()
    return " ".join(re.sub(r"[^a-z0-9]+", " ", plain).split())


# How people really answer "¿De cuál venta?": "el de Cancún", "la de Julián", "el segundo". Found 2026-09-29 by
# running the whole flow on the real model: the model knew it was an answer, the matcher didn't.
_FILLER = {"el", "la", "los", "las", "de", "del", "es", "ese", "esa", "este", "esta", "para", "pues", "ah", "si", "sí"}
_ORDINALS = {"primero": 1, "primera": 1, "segundo": 2, "segunda": 2, "tercero": 3, "tercera": 3,
             "cuarto": 4, "cuarta": 4, "quinto": 5, "quinta": 5}


def _drop_filler(typed: str) -> str:
    """"el de cancun" -> "cancun", "el segundo" -> "2". Only leading filler words go, and never the last word."""
    words = typed.split()
    while len(words) > 1 and words[0] in _FILLER:
        words.pop(0)
    if len(words) == 1 and words[0] in _ORDINALS:
        return str(_ORDINALS[words[0]])
    return " ".join(words)


# --- the questions (Spanish: the salesperson reads these) ---

# One question per field of a quote or sale that can be missing. Currency and supplier are asked with options (`WHICH_*`), not here.
FIELD_QUESTION = {
    DataField.PRIMARY_PASSENGER.value: "¿Cómo se llama el pasajero principal? Necesito nombre y apellido.",
    DataField.DESTINATION.value: "¿A dónde viajan?",
    DataField.DEPARTURE_DATE.value: "¿Qué día salen? (por ejemplo: 20 de diciembre de 2026)",
    DataField.RETURN_DATE.value: "¿Qué día regresan?",
    DataField.PRICE.value: "¿Cuál es el precio total del viaje, para todos los pasajeros?",
    DataField.COMMISSION.value: "¿De cuánto es tu comisión? Dime el monto, no el porcentaje.",
    DataField.PAYMENT_DUE_DATE.value: "¿Cuál es la fecha límite de pago?",
    DataField.CHILDREN.value: "¿Cuántos menores viajan y qué edades tienen?",
    DataField.SUPPLIER.value: "¿Con qué proveedor es? Dime su nombre.",
    DataField.OPERATION_DATE.value: "¿Qué día se vendió? (por ejemplo: 10 de septiembre de 2026)",   # the fallback: the question of this date is built by `_date_question`
}


DATE_HOW = " Dime el día (por ejemplo «hoy», «ayer» o «10 de septiembre»). Si no te acuerdas del día, dime al menos el mes."


def _date_question(subject: dict) -> str:
    """The day a quote was made, a sale was closed or a quote was accepted (REG-21): always asked when it was not said, and at least the MONTH is required. After a «no me acuerdo» only the month is asked."""
    if subject.get("month_only"):
        return "¿En qué mes fue? Dime el mes (por ejemplo «septiembre»)."
    if subject.get("conversion"):
        return "¿Qué día aceptó el cliente?" + DATE_HOW
    return ("¿Qué día se vendió?" if subject.get("operation_kind") == "sale" else "¿Qué día se hizo la cotización?") + DATE_HOW


# How each field is named INSIDE a combined question ("Me falta: el precio total del viaje y el proveedor").
FIELD_PHRASE = {
    DataField.PRIMARY_PASSENGER.value: "el nombre y apellido del pasajero principal",
    DataField.DESTINATION.value: "el destino",
    DataField.DEPARTURE_DATE.value: "la fecha de salida",
    DataField.RETURN_DATE.value: "la fecha de regreso",
    DataField.PRICE.value: "el precio total del viaje, para todos",
    DataField.COMMISSION.value: "tu comisión (el monto)",
    DataField.PAYMENT_DUE_DATE.value: "la fecha límite de pago",
    DataField.SUPPLIER.value: "el proveedor",
    DataField.CHILDREN.value: "cuántos menores viajan y sus edades",
    DataField.OPERATION_DATE.value: "el día que se vendió",
}


def _register_lead(subject: dict) -> str:
    """What is said before the question of a draft (PED-02: it always says WHICH one it is about): the note the code wrote (a problem,
    a misread answer), or what is already known, or, when nothing is known yet, that it is the one being registered."""
    if subject.get("note"):
        return subject["note"]
    what = "la venta" if subject.get("operation_kind") == "sale" else "la cotización"
    if subject.get("conversion") and subject.get("have"):
        return f"Convierto la cotización de {subject['have']} en venta."
    if subject.get("have"):
        return f"Ya tengo {what} de {subject['have']}."
    return f"Sobre {what} que estás registrando."


SETTLED_HINT = " Si ya está liquidada, dímelo y no la necesito."
FORGETTABLE_HINT = " Si no te acuerdas, dímelo."   # a commission or a supplier of a sale already settled (Edgar, 2026-10-05): the person may not remember; it is saved «sin dato"


def _combined(fields: list[str]) -> str:
    """"Me falta: A, B y C." (PED-04: one question that combines what is missing, up to three pieces of data)."""
    names = [FIELD_PHRASE[f] for f in fields]
    listed = names[0] if len(names) == 1 else ", ".join(names[:-1]) + " y " + names[-1]
    return f"Me falta {listed}. Mándamelo en un solo mensaje."


def _first_line(kind: QuestionKind, subject: dict) -> str:
    if kind == QuestionKind.COMPLETE_DRAFT and subject.get("purpose") in ("client_match", "alternative", "price_basis"):   # «Ya tengo a… ¿es la misma persona?» and «¿otra opción del mismo viaje?»: the code writes them (the model reads the answer, not the question)
        return subject["ask"]
    if kind == QuestionKind.COMPLETE_DRAFT:
        fields = subject.get("fields") or [subject["field"]]
        ask = subject.get("agent_question") or (_date_question(subject) if fields == [DataField.OPERATION_DATE.value] else FIELD_QUESTION[fields[0]] if len(fields) == 1 else _combined(fields))   # the register agent wrote its own question (document 06)
        if not subject.get("agent_question") and DataField.PAYMENT_DUE_DATE.value in fields and subject.get("operation_kind") == "sale":
            ask += SETTLED_HINT
        if not subject.get("agent_question") and subject.get("forgettable") and ({DataField.COMMISSION.value, DataField.SUPPLIER.value} & set(fields)):
            ask += FORGETTABLE_HINT   # the way out of the question is IN the question: the person sees it and the router reads «ya está liquidada» as its answer (real model, 2026-10-05: without it, «¿a cuál te refieres?»)
        return f"{_register_lead(subject)} {ask}".strip()
    if kind == QuestionKind.WHICH_CURRENCY and subject.get("purpose") == "commission_currency":
        return f"{_register_lead(subject)} ¿En qué moneda es tu comisión?".strip()
    if kind == QuestionKind.WHICH_CURRENCY:
        return f"{_register_lead(subject)} ¿En qué moneda es?".strip()
    if kind == QuestionKind.MATERIAL_KIND:
        return "Recibí la conversación. ¿Es una cotización o una venta?"
    if kind == QuestionKind.WAS_SETTLED:
        return f"{_register_lead(subject)} El viaje ya ocurrió: ¿la venta ya está liquidada?".strip()
    if kind == QuestionKind.DISCARD_DRAFT:
        return f"¿Descarto {subject.get('what') or 'el registro que llevas'}? No registraré nada y se pierde lo que llevo."
    if kind == QuestionKind.WHICH_DRAFT:
        return "Tienes varios borradores sin terminar. ¿Cuál retomo?"
    if kind == QuestionKind.WHICH_PENDING:
        return "Tengo varias cosas pendientes contigo y no sé a cuál responde eso. ¿A cuál te refieres?"
    if kind == QuestionKind.PAYMENT_DATA:
        return f"{subject['lead']} {subject['ask']}".strip()
    if kind == QuestionKind.WHICH_PAYMENT:
        return f"La venta de {subject.get('client', 'esa venta')} tiene varios abonos. ¿Cuál corrijo?"
    if kind == QuestionKind.AMOUNT_SCOPE:
        return f"En la venta de {subject.get('client', 'esa venta')} hay varios abonos. ¿{subject['amount']} es el total pagado o el monto de un abono?"
    if kind == QuestionKind.WHICH_FOR_TOTAL:
        change = (f"Hay que subir {subject['change']}. ¿Registro un abono nuevo o a cuál abono se lo sumo?" if subject.get("raise")
                  else f"Hay que bajar {subject['change']}. ¿A cuál abono se lo quito?")
        return f"Los abonos de {subject.get('client', 'esa venta')} suman {subject['current']} y quieres que sean {subject['target']}. {change}"
    if kind in (QuestionKind.SUPPLIER_DATA, QuestionKind.REMINDER_DATA):
        return f"{subject['lead']} {subject['ask']}".strip()
    if kind in (QuestionKind.WHICH_WHEN, QuestionKind.WHICH_REMINDER, QuestionKind.POSTPONE_WHEN, QuestionKind.REMINDER_FIELD, QuestionKind.SUPPLIER_CHOICE):
        return subject["ask"]
    if kind == QuestionKind.WHICH_SUPPLIER:
        return subject["ask"]
    if kind == QuestionKind.WHICH_CONTACT:
        return f"{subject.get('supplier', 'Ese proveedor')} tiene varios contactos que podrían ser. ¿A cuál te refieres?"
    if kind == QuestionKind.CHANGE_DATA:
        return f"{subject['lead']} {subject['ask']}".strip()
    if kind == QuestionKind.WHICH_SCOPE:
        return f"Cambio el nombre de {subject.get('client', 'ese cliente')}. ¿Solo en esta operación o en todas las suyas?"
    if kind == QuestionKind.CLOSURE_REASON:
        from staff_bot_v2.contracts import ClosureReason
        listed = "\n".join(f"{i}. {r.value}" for i, r in enumerate(ClosureReason, start=1))
        return f"{(subject.get('note') + ' ') if subject.get('note') else ''}¿Por qué se cancela {subject.get('what', 'esta operación')}?\n\n{listed}\n\nDime el número o con tus palabras."
    if kind == QuestionKind.FIX_WHAT and subject.get("flow") == "change":
        return ((f"{subject['note']} " if subject.get("note") else "") + "¿Qué quieres corregir? Dime el dato correcto, por ejemplo: «el precio es 52,000» o «el hotel es Riu».")
    if kind == QuestionKind.FIX_WHAT and subject.get("flow") == "reminders":
        return ((f"{subject['note']} " if subject.get("note") else "") + subject["ask"])
    if kind == QuestionKind.FIX_WHAT and subject.get("flow") == "payments":
        return ((f"{subject['note']} " if subject.get("note") else "") +
                "¿Qué quieres corregir? Dime el dato correcto, por ejemplo: «fueron 4,500» o «fue el 3 de octubre».")
    if kind == QuestionKind.FIX_WHAT and subject.get("agent_question"):   # the register agent wrote the whole question (document 06)
        return subject["agent_question"]
    if kind == QuestionKind.FIX_WHAT:
        return ((f"{subject['note']} " if subject.get("note") else "") +
                "¿Qué quieres corregir? Dime el dato correcto completo, por ejemplo: «el precio total es 52,000» "
                "o «regresan el 28 de diciembre».")
    if kind == QuestionKind.WHICH_OPERATION and subject.get("purpose") == "convert":
        return "Tengo varias cotizaciones abiertas que podrían ser. ¿Cuál convierto?"
    if kind == QuestionKind.WHICH_OPERATION and subject.get("purpose") in ("change_op", "cancel_op"):
        return f"¿Cuál {'cambio' if subject['purpose'] == 'change_op' else 'cancelo'}? Tengo varias que podrían ser."
    if kind == QuestionKind.WHICH_OPERATION and subject.get("purpose") == "payment_sale":
        return "¿A cuál venta le apunto el abono?"
    if kind == QuestionKind.WHICH_OPERATION and subject.get("purpose") == "which":
        return "Tengo varias ventas o cotizaciones que podrían ser. ¿De cuál hablas?"
    if kind == QuestionKind.WHICH_OPERATION and subject.get("purpose") in ("sale", "person", "contact_phone"):   # the sale a reminder is about (REC-04), the person it is for (an owner's reminder for the team), or the operation a shared contact's phone goes to: the question carries its own words
        return subject["ask"]
    if kind == QuestionKind.WHICH_OPERATION and subject.get("purpose") == "quote_kind":   # a quote file nobody owns: new quote or the document of one that exists (QUOTE_ALTERNATIVES)
        return f"Me llegó {subject.get('file_name', 'el archivo')}. ¿Es una cotización nueva para registrar, o es el documento de una que ya tienes?"
    if kind == QuestionKind.WHICH_OPERATION and subject.get("purpose") == "send":
        return f"¿De cuál operación quieres {subject.get('type_label') or 'el documento'}?"
    if kind == QuestionKind.WHICH_OPERATION:
        return f"¿De quién es este archivo? Lo tengo guardado sin dueño: {subject.get('file_name', 'el archivo')}."
    if kind == QuestionKind.DOCUMENT_TYPE:
        return f"¿Qué tipo de documento es {subject.get('file_name', 'este archivo')}?"
    if kind == QuestionKind.WHICH_DOCUMENT:
        return (f"Tengo varios {subject.get('type_label', 'documentos')} de {subject.get('client', 'esa venta')}. "
                "¿Cuál te mando?")
    raise ValueError(kind)


def _reask_line(attempt: int, *, is_list: bool) -> str:
    """Different wording from the first time (rule: a re-ask that repeats
    itself gets the same non-answer), and it never repeats the summary (PED-08).
    Numbers are only visible when the options are buttons: a WhatsApp list
    doesn't show them, so for a list it asks for the name instead."""
    lead = "No te entendí." if attempt == 1 else "Sigo sin poder ubicarlo."
    how = "Toca una opción de la lista o escribe el nombre." if is_list else "Toca una opción o escribe su número."
    return f"{lead} {how}"


def _numbered(options: list[Option]) -> str:
    """The options in full, one per line. A button label is capped at 20 characters
    (Twilio, document 28), so the message body is where the whole name fits."""
    return "\n".join(
        fit(f"{i}. {o.label}" + (f" — {o.description}" if o.description else ""), 150)
        for i, o in enumerate(options, start=1))


def build_question(kind: QuestionKind, subject: dict, options: list[Option], *,
                   question_id: int, attempt: int = 0) -> list[OutputMessage]:
    """The messages for one question. `attempt` 0 is the first ask, 1 and 2 the re-asks."""
    is_list = MAX_BUTTONS < len(options) <= MAX_LIST_ROWS
    lead = _first_line(kind, subject) if attempt == 0 else _reask_line(attempt, is_list=is_list)
    if not options:
        return [TextMessage(body=fit(lead, 1024))]
    if len(options) > MAX_LIST_ROWS:
        # Too many to list: ask to narrow down instead of showing a truncated, misleading list.
        return [TextMessage(body=fit(lead + f" Son {len(options)} opciones: dime el nombre o parte del nombre.", 1024))]
    if not is_list:
        buttons = [MessageButton(id=f"p:{question_id}:{i}", label=fit(o.label, 20)) for i, o in enumerate(options)]
        # No `fit` over the whole body: it would collapse the line breaks into spaces. The size is
        # guaranteed by construction instead: the question is at most 500 characters and each of the
        # (at most 3) option lines at most 150, so the body is at most 500 + 2 + 3*150 + 2 = 954 < 1024.
        return [ButtonsMessage(body=f"{fit(lead, 500)}\n\n{_numbered(options)}", buttons=buttons)]
    rows = []
    for i, o in enumerate(options):
        cut = len(" ".join(o.label.split())) > 24  # the label doesn't fit the row: the description carries it whole
        detail = f"{o.label} — {o.description}" if cut and o.description else (o.label if cut else o.description)
        rows.append(ListRow(id=f"l:{question_id}:{i}", label=fit(o.label, 24), description=fit(detail, 72)))
    return [ListMessage(body=fit(lead, 1024), button="Ver opciones", rows=rows)]


def hold_message(subject: dict) -> TextMessage:
    what = subject.get("file_name") or subject.get("client") or subject.get("have") or "esto"
    return TextMessage(body=fit(f"Lo dejo pendiente ({what}). Cuando quieras retomarlo, dímelo y seguimos.", 1024))


# --- reading the answer ---

@dataclass(frozen=True)
class Reply:
    """What arrived while a question was open. `button_id` is the id of a tapped
    button or list row (`p:<question>:<n>` or `l:<question>:<n>`)."""
    text: str = ""
    button_id: str | None = None


def match_option(reply: Reply, options: list[Option], question_id: int) -> Option | None:
    """The option the person chose, or None if that can't be told (then: not understood).

    In order: a tap on a button or list row of THIS question; a number ("2", "el segundo");
    the exact label or value; a part of exactly one label. A tap from another
    (older) question never matches: the ids carry the question they belong to.
    """
    if reply.button_id:
        match = re.fullmatch(r"[pl]:(\d+):(\d+)", reply.button_id)
        if match and int(match.group(1)) == question_id and int(match.group(2)) < len(options):
            return options[int(match.group(2))]
        return None
    typed = _drop_filler(normalize(reply.text))
    if not typed:
        return None
    if typed.isdigit():
        n = int(typed)
        return options[n - 1] if 1 <= n <= len(options) else None
    exact = [o for o in options if typed in (normalize(o.label), normalize(o.value))]
    if len(exact) == 1:
        return exact[0]
    if len(typed) >= 3:
        contained = [o for o in options if typed in normalize(o.label) or typed in normalize(o.description)]
        if len(contained) == 1:
            return contained[0]
    return None


# --- the pending question in the database (document 19, `pending_questions`) ---

def turn_key(conn, tenant_id: int, salesperson_id: int) -> int | None:
    """The message this turn is answering: the newest inbox row of the person that is claimed and not yet processed (a burst is one turn: the newest of its messages). A turn that runs again after the
    process died finds the same rows (`requeue_stale_claims` gives them back unchanged), hence the same key. None when nothing is in flight (outside a turn)."""
    with conn.cursor() as cur:
        cur.execute("SELECT max(id) FROM inbox WHERE tenant_id = %s AND vendedor_id = %s AND claimed_at IS NOT NULL AND processed_at IS NULL AND failed_at IS NULL", (tenant_id, salesperson_id))
        (key,) = cur.fetchone()
    return key


def save_pending_question(conn, tenant_id: int, salesperson_id: int, kind: QuestionKind, subject: dict,
                          options: list[Option], *, draft_id: int | None = None,
                          operation_id: int | None = None, lifetime_seconds: int | None = None) -> int:
    """Every question stays tied to what it is about (rule PED-01), so a short
    reply can be read against it later, even after days or a restart.

    **Idempotent by the KEY OF THE MESSAGE that is being answered, not by content** (constitution 4; the idempotent consumer pattern, microservices.io, and Stripe's idempotency keys, Brandur's
    «Implementing Stripe-like Idempotency Keys in Postgres»: a unique key per operation, scoped to who asks). The key (`turn_key`) is stored in the question's data. A turn that runs again (the process died,
    the lease requeued it) finds its question by that key and gets the same one: no second question with the buttons of the first pointing at the second's id. The SAME question asked in ANOTHER turn is
    a new question: the old open copy is closed and the fresh one is the newest. Found in a real chat (2026-10-05): comparing by content, the question about a sale's date, asked at 14:07 and
    left open, was handed back at 17:33 with its OLD id, below the id of a registration's question of 17:31, and «13 de enero» answered the registration. **Limit, on record:** the lookup is a SELECT and
    then an INSERT, safe because the worker is ONE process on purpose (Dockerfile); with several workers a unique index on (person, key, content) would be needed (the sources use one), which asks a
    migration of production."""
    import psycopg.types.json as pj
    from staff_bot_v2.tenancy import require_own_operation
    with conn.cursor() as cur:
        require_own_operation(cur, tenant_id, operation_id)
    key = turn_key(conn, tenant_id, salesperson_id)
    body = {"kind": kind.value, "subject": subject}
    data = pj.Jsonb({**body, "turn": key} if key is not None else body)
    stored_options = pj.Jsonb([o.__dict__ for o in options])
    with conn.cursor() as cur:
        if key is not None:
            cur.execute(
                """SELECT id FROM pending_questions
                   WHERE tenant_id = %s AND vendedor_id = %s AND status = 'open' AND (expires_at IS NULL OR expires_at > now())
                     AND draft_id IS NOT DISTINCT FROM %s AND operation_id IS NOT DISTINCT FROM %s AND data = %s AND options IS NOT DISTINCT FROM %s
                   ORDER BY id DESC LIMIT 1""",
                (tenant_id, salesperson_id, draft_id, operation_id, data, stored_options))
            same = cur.fetchone()
            if same:   # the same message, the same question: this turn ran before
                conn.commit()
                return same[0]
        # the same question left open by an EARLIER message is replaced by this one (it becomes the newest)
        cur.execute(
            """UPDATE pending_questions SET status = 'discarded'
               WHERE tenant_id = %s AND vendedor_id = %s AND status = 'open'
                 AND draft_id IS NOT DISTINCT FROM %s AND operation_id IS NOT DISTINCT FROM %s AND (data - 'turn') = %s::jsonb AND options IS NOT DISTINCT FROM %s""",
            (tenant_id, salesperson_id, draft_id, operation_id, pj.Jsonb(body), stored_options))
        cur.execute(
            """
            INSERT INTO pending_questions (tenant_id, vendedor_id, draft_id, operation_id, data, options,
                                           expires_at, status)
            VALUES (%s, %s, %s, %s, %s, %s, now() + make_interval(secs => %s), 'open') RETURNING id
            """,
            (tenant_id, salesperson_id, draft_id, operation_id, data, stored_options, lifetime_seconds or QUESTION_LIFETIME_DAYS * 86400),
        )
        question_id = cur.fetchone()[0]
    conn.commit()
    return question_id


def open_question(conn, tenant_id: int, salesperson_id: int, kind: QuestionKind, subject: dict,
                  options: list[Option], *, draft_id: int | None = None,
                  operation_id: int | None = None, lifetime_seconds: int | None = None) -> tuple[int, list[dict]]:
    """Saves the question and returns it with the messages that ask it: what a node needs to
    ask WITHOUT a pause (the answer comes back through `answer_question`, from the row)."""
    question_id = save_pending_question(conn, tenant_id, salesperson_id, kind, subject, options,
                                        draft_id=draft_id, operation_id=operation_id, lifetime_seconds=lifetime_seconds)
    messages = build_question(kind, subject, options, question_id=question_id, attempt=0)
    return question_id, [m.model_dump() for m in messages]


def _set_status(conn, tenant_id: int, question_id: int, status: str) -> None:
    with conn.cursor() as cur:
        cur.execute("UPDATE pending_questions SET status = %s WHERE id = %s AND tenant_id = %s",
                    (status, question_id, tenant_id))
        found = cur.rowcount == 1
    if not found:  # a wrong id must fail loudly, never quietly do nothing
        conn.rollback()
        raise ValueError(f"pending question {question_id} does not exist for tenant {tenant_id}")
    conn.commit()


def resolve_question(conn, tenant_id: int, question_id: int) -> None:
    _set_status(conn, tenant_id, question_id, "resolved")


def put_question_on_hold(conn, tenant_id: int, question_id: int) -> None:
    """Not discarded: the clock (`notify`) reminds at 1 and 3 days and warns of the
    discard at 7 (rule PED-07)."""
    _set_status(conn, tenant_id, question_id, "waiting")


def record_attempt(conn, tenant_id: int, question_id: int) -> int:
    with conn.cursor() as cur:
        cur.execute("UPDATE pending_questions SET attempts = attempts + 1 WHERE id = %s AND tenant_id = %s "
                    "RETURNING attempts", (question_id, tenant_id))
        row = cur.fetchone()
    if row is None:
        conn.rollback()
        raise ValueError(f"pending question {question_id} does not exist for tenant {tenant_id}")
    conn.commit()
    return row[0]


# --- the same piece with no pause: the answer applied from the database row ---

class AnswerStatus(StrEnum):
    ANSWERED = "answered"
    NOT_UNDERSTOOD = "not_understood"   # asked again, with the question rebuilt
    ON_HOLD = "on_hold"                 # asked twice already: left pending, nothing is lost
    GONE = "gone"                       # closed, expired or never existed: nothing to answer


@dataclass(frozen=True)
class AnswerOutcome:
    status: AnswerStatus
    question_id: int
    kind: QuestionKind | None = None
    subject: dict | None = None
    operation_id: int | None = None
    draft_id: int | None = None
    answer: dict | None = None          # the chosen option, or {"text": ...} for a free-text question
    messages: tuple[OutputMessage, ...] = ()


def answer_question(conn, tenant_id: int, salesperson_id: int, question_id: int, reply: Reply) -> AnswerOutcome:
    """Applies a reply to an open question using ONLY the database row (document 05, section 15: a
    live `interrupt` is abandoned when a new message arrives on its thread, but this row is not).
    Same rules as the graph piece: tap, number, label or part of one; at most MAX_REASKS re-asks,
    then on hold. Tenant AND salesperson scoped: another person's question is `GONE`, never answered."""
    with conn.cursor() as cur:
        cur.execute(
            """SELECT draft_id, operation_id, data, options, attempts FROM pending_questions
               WHERE id = %s AND tenant_id = %s AND vendedor_id = %s AND status = 'open'
                 AND (expires_at IS NULL OR expires_at > now())""",
            (question_id, tenant_id, salesperson_id))
        row = cur.fetchone()
    if row is None:
        return AnswerOutcome(AnswerStatus.GONE, question_id)
    draft_id, operation_id, data, raw_options, attempts = row
    kind, subject = QuestionKind(data["kind"]), data.get("subject", {})
    options = [Option(**o) for o in (raw_options or [])]
    known = dict(question_id=question_id, kind=kind, subject=subject, operation_id=operation_id, draft_id=draft_id)

    if options:
        chosen = match_option(reply, options, question_id)
        answer = chosen.__dict__ if chosen else None
        if chosen is None and subject.get("free_text_ok") and not reply.button_id and reply.text.strip():
            answer = {"text": reply.text.strip()}   # a question with buttons that ALSO takes words (the client question): a tap is a shortcut, typed words go to the model that reads them
    else:
        answer = {"text": reply.text.strip()} if reply.text.strip() else None
    if answer is not None:
        resolve_question(conn, tenant_id, question_id)
        return AnswerOutcome(AnswerStatus.ANSWERED, answer=answer, **known)
    if attempts >= MAX_REASKS:
        put_question_on_hold(conn, tenant_id, question_id)
        return AnswerOutcome(AnswerStatus.ON_HOLD, messages=(hold_message(subject),), **known)
    attempt = record_attempt(conn, tenant_id, question_id)
    return AnswerOutcome(AnswerStatus.NOT_UNDERSTOOD,
                         messages=tuple(build_question(kind, subject, options, question_id=question_id, attempt=attempt)),
                         **known)


# --- the piece as a LangGraph subgraph ---

class AskState(TypedDict, total=False):
    """The state of this piece. Only plain values (dicts, lists, strings, numbers): see the
    module docstring. Defined at module level, with its imports at the top, because LangGraph
    resolves the annotations by name in this module."""
    tenant_id: int
    salesperson_id: int
    kind: str
    subject: dict
    options: list           # [{"value", "label", "description"}]
    draft_id: Optional[int]
    operation_id: Optional[int]
    question_id: int
    attempt: int
    messages: list          # what to send: the pause's payload, or the last messages when it ends
    reply: dict             # {"text", "button_id"}
    outcome: str            # "answered" or "on_hold"
    answer: Optional[dict]  # the chosen option, or {"text": ...} for a free-text question


def make_ask_for_data(get_conn):
    """Returns the (uncompiled) `StateGraph` of this piece. `get_conn` gives a
    database connection when a node needs one. The caller compiles it, with a
    checkpointer, or adds it to a parent graph as a node."""
    from langgraph.graph import END, START, StateGraph
    from langgraph.types import interrupt

    def _options(state) -> list[Option]:
        return [Option(**o) for o in state.get("options", [])]

    def save_question(state: AskState) -> dict:
        kind = QuestionKind(state["kind"])
        options = _options(state)
        question_id = save_pending_question(
            get_conn(), state["tenant_id"], state["salesperson_id"], kind, state.get("subject", {}), options,
            draft_id=state.get("draft_id"), operation_id=state.get("operation_id"))
        messages = build_question(kind, state.get("subject", {}), options, question_id=question_id, attempt=0)
        return {"question_id": question_id, "attempt": 0, "messages": [m.model_dump() for m in messages]}

    def ask(state: AskState) -> dict:
        # The ONLY pause of this piece, alone in its node, with nothing before it that has an effect:
        # on resuming, LangGraph runs this node again from its first line.
        reply = interrupt({"question_id": state["question_id"], "messages": state["messages"]})
        return {"reply": reply}

    def read_reply(state: AskState) -> dict:
        reply = Reply(text=(state.get("reply") or {}).get("text") or "",
                      button_id=(state.get("reply") or {}).get("button_id"))
        options = _options(state)
        if options:
            chosen = match_option(reply, options, state["question_id"])
            answer = chosen.__dict__ if chosen else None
        else:
            answer = {"text": reply.text.strip()} if reply.text.strip() else None
        if answer is None:
            return {"outcome": "unclear", "answer": None}
        resolve_question(get_conn(), state["tenant_id"], state["question_id"])
        return {"outcome": "answered", "answer": answer}

    def route_after_reply(state: AskState) -> str:
        if state["outcome"] == "answered":
            return END
        return "re_ask" if state["attempt"] < MAX_REASKS else "put_on_hold"

    def re_ask(state: AskState) -> dict:
        attempt = record_attempt(get_conn(), state["tenant_id"], state["question_id"])
        messages = build_question(QuestionKind(state["kind"]), state.get("subject", {}), _options(state),
                                  question_id=state["question_id"], attempt=attempt)
        return {"attempt": attempt, "messages": [m.model_dump() for m in messages]}

    def put_on_hold(state: AskState) -> dict:
        put_question_on_hold(get_conn(), state["tenant_id"], state["question_id"])
        message = hold_message(state.get("subject", {}))
        return {"outcome": "on_hold", "answer": None, "messages": [message.model_dump()]}

    graph = StateGraph(AskState)
    graph.add_node("save_question", save_question)
    graph.add_node("ask", ask)
    graph.add_node("read_reply", read_reply)
    graph.add_node("re_ask", re_ask)
    graph.add_node("put_on_hold", put_on_hold)
    graph.add_edge(START, "save_question")
    graph.add_edge("save_question", "ask")
    graph.add_edge("ask", "read_reply")
    graph.add_conditional_edges("read_reply", route_after_reply, ["re_ask", "put_on_hold", END])
    graph.add_edge("re_ask", "ask")       # re-asking is an edge back, not a loop inside `ask`
    graph.add_edge("put_on_hold", END)
    return graph
