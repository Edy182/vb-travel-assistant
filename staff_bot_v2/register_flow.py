# -*- coding: utf-8 -*-
"""The register subgraph, wired (document 06, requests 1 and 2), and the way back in: the answers to its questions and the
three buttons of its proposal (`Confirmar` / `Corregir` / `Descartar`).

    START --(request 1 or 2)--> register : read_material -> draft -> [ask what is missing | propose]
       +----(request 3)-------> convert  : not built yet, said honestly

    a reply to a question of a draft (`answer`)  ->  fill the field -> the same step again
    a tap or a typed yes/fix/discard (`handle_proposal`) -> confirm (writes, once) | fix (asks what) | discard

DECLARED DECISIONS (each reversible):
- **One field per question.** WhatsApp is a conversation: "¿cuál es el precio?" gets a short answer, and each answer is read for THAT
  field. Currency is asked with options (no model); names, destinations and suppliers are taken as typed; dates, price, commission and children
  go through `read_material` on the labelled reply ("Precio total: 48 mil"), so they keep every check of the reading (quote in
  the material, total not per person, no percentages as amounts). Cost: ~0.010 USD per such answer; a deterministic date parser is
  a later optimisation, not needed to be correct.
- **The draft lives until the operation is written or discarded**, also while its proposal is waiting: `Corregir` reopens it, `Confirmar`
  closes it in the same transaction that writes the operation (`registration.registration_executor`), `Descartar` closes it.
- **A reply that could not be read asks again**, with a note saying why; it never fills a guess. Model failures (spend cap, an invalid
  answer twice) ask the same field again instead of losing the person's answer: the question row is already closed when the answer arrives.
- **The supplier need not be in the directory** (Edgar, 2026-09-29): an exact name is linked to its entry, a single similar one is linked and marked "(con duda)", anything else stays as the
  typed text. A QUOTE keeps just the text; a SALE (the table requires a directory supplier) adds the entry when it is written, and the summary says "(nuevo: se agrega a tu directorio)".
- **The material is text**: the message, or an attached `.txt` (an exported chat). A PDF, an image or a zip is said not to be read yet.

Uses `langgraph` for the graph and our own adapter for the model (no LangChain).
"""
from __future__ import annotations

import os
import tempfile
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from staff_bot_v2 import permissions
from staff_bot_v2 import alternatives, chat_upload, confirm, download_links, drafts, links, llm, register_agent, registration, spend, summaries, wording
from staff_bot_v2.contracts import DocumentType, Result, ResultType, State, User
from staff_bot_v2.documents import MAX_FILE_BYTES, validate_file
from staff_bot_v2.nodes.save_document import save_document
from staff_bot_v2.focus import in_focus, with_focus
from staff_bot_v2.nodes import ask_for_data as afd
from staff_bot_v2.nodes.ask_for_data import FIELD_PHRASE, AnswerOutcome, Option, QuestionKind
from staff_bot_v2.nodes.read_context import open_draft_refs
from staff_bot_v2.nodes.read_material import Extraction, read_material
from staff_bot_v2.nodes.read_page_brand import read_page_brand
from staff_bot_v2.nodes.prepare_material import ID_NOTE, ModelFile, prepare_material
from staff_bot_v2.nodes.transcribe_document import transcribe_documents
from staff_bot_v2.nodes.convert_operation import can_convert, find_convertible_quotes, load_quote
from staff_bot_v2.nodes.resolve_supplier import Outcome as SupplierOutcome
from staff_bot_v2.nodes.resolve_supplier import directory_by_use, resolve_supplier
from staff_bot_v2.nodes.write_operation import clients_by_id, similar_clients
from staff_bot_v2.operation_data import (
    CURRENCIES, Field, Kind, OperationData, clean_name, closed_history, clear_stale_unknown_date, has_last_name, missing, problems, proper_name, required_fields,
)

FLOW = "register"
QUOTE_REQUEST, SALE_REQUEST, CONVERT_REQUEST = 1, 2, 3
KIND_OF_REQUEST = {QUOTE_REQUEST: Kind.QUOTE, SALE_REQUEST: Kind.SALE}
MAX_NAME_CHARS = 100        # a name or a place typed as an answer; longer is not a name
GENERIC_MISREAD = "No pude leer ese dato."
MAX_CARRIED_TEXT = 1000     # the data that came with a resume and waits for the choice of which draft
MAX_COMBINED = 3           # pieces of data in one question (document 15, decision 1: "up to three", the cap is its own judgement)
MONEY_FIELDS = (Field.PRICE, Field.COMMISSION)
MAX_PROBLEMS = 12           # a draft has fewer kinds of problem than this: more means the settling does not settle

# How a labelled reply is written for `read_material`, per field: "Precio total: 48 mil" reads as the price of a trip.
FIELD_LABEL = {Field.DEPARTURE_DATE: "Fecha de salida", Field.RETURN_DATE: "Fecha de regreso", Field.PRICE: "Precio total del viaje",
               Field.COMMISSION: "Comisión (monto)", Field.PAYMENT_DUE_DATE: "Fecha límite de pago",
               Field.CHILDREN: "Menores que viajan y sus edades", Field.OPERATION_DATE: "Fecha en que se vendió"}
# `read_material` speaks in its own field names (`MaterialOutput`); these are the ones a labelled answer may fill.
MATERIAL_KEYS = {Field.DEPARTURE_DATE: "departure_date", Field.RETURN_DATE: "return_date", Field.PRICE: "price",
                 Field.COMMISSION: "commission", Field.PAYMENT_DUE_DATE: "payment_due_date", Field.CHILDREN: "children", Field.OPERATION_DATE: "operation_date"}
# The key `summaries` looks for in `doubts` for each attribute of the data (a corrected value is no longer doubted).
DOUBT_KEY = {"primary_passenger": "client_name", "destination": "destination", "departure_date": "departure_date",
             "return_date": "return_date", "price": "price", "currency": "currency", "commission": "commission",
             "supplier_name": "supplier", "payment_due_date": "payment_due_date", "operation_date": "operation_date", "adults": "adults", "children": "children",
             "children_ages": "children_ages", "hotel": "hotel", "hotel_category": "hotel_category"}

# What a wrong value is told to the person as, by the `problems` code, and which attributes are emptied so it can be asked again.
PROBLEM_NOTE = {
    "return_before_departure": "La fecha de regreso quedó antes de la de salida.",
    "price_not_positive": "El precio tiene que ser mayor que cero.",
    "commission_negative": "La comisión no puede ser negativa.",
    "commission_not_below_price": "La comisión no puede ser igual o mayor que el precio.",
    "due_after_departure": "La fecha límite de pago quedó después de la salida.",
    "ages_do_not_match_children": "Las edades no coinciden con el número de menores.",
    "child_age_out_of_range": "Las edades de los menores deben estar entre 0 y 17 años.",
    "count_negative": "Un número de viajeros salió negativo.",
    "currency_unknown": "No reconozco esa moneda.",
    "departure_before_the_quote": "La salida quedó antes del día en que se hizo la cotización. ¿Es del año siguiente? Dime las fechas con su año.",
    "operation_date_in_the_future": "Esa fecha todavía no llega.",
}
# What is emptied when a value is wrong (a tuple's empty value is `()`, everything else None).
CLEARED_BY = {Field.DEPARTURE_DATE: ("departure_date", "return_date"), Field.OPERATION_DATE: ("operation_date", "operation_date_precision"), Field.RETURN_DATE: ("return_date",), Field.PRICE: ("price",), Field.COMMISSION: ("commission",),
              Field.PAYMENT_DUE_DATE: ("payment_due_date",), Field.CHILDREN: ("children", "children_ages"),
              Field.CURRENCY: ("currency",), Field.ADULTS: ("adults",)}
EMPTY_TUPLES = ("children_ages",)

NO_FILE_READ = "no pude leer el archivo. Pásame el texto (puedes copiar y pegar los datos del viaje)."
SEND_THE_TEXT = " Pásame el texto (puedes copiar y pegar los datos del viaje)."
NOTHING_TO_READ = "no vi datos de un viaje en tu mensaje. Mándame el nombre del cliente, el destino, las fechas y el precio."
NO_OPEN_QUOTE = "no encontré una cotización abierta de eso. Mándame otra vez lo que necesitas con el nombre del cliente o el destino, por ejemplo «Marisol aceptó»."
QUOTE_NOT_OPEN = "esa cotización ya no está abierta (¿ya es venta, o se perdió?)."
TRIP_NOT_CHANGED = "Al convertir no cambio el cliente, el destino ni las fechas: eso se cambia aparte."
# What the message that asks for the conversion may state ("Julián aceptó en 45 mil, comisión de 3 mil"): the sale's own fields. The client, destination and dates are the quote's.
CONVERT_FIELDS = ("price", "currency", "commission", "supplier_name", "payment_due_date", "booking_number", "operation_date", "paid_in_full")
TRIP_FIELDS = ("primary_passenger", "client_phone", "destination", "departure_date", "return_date", "adults", "children", "children_ages", "hotel", "hotel_category",
               "departure_city")
CURRENCY_WORDS = frozenset({"pesos", "peso", "dolares", "dolar", "euros", "euro", "usd", "mxn", "eur"})


def _say(result_type: ResultType, **data) -> dict:
    """`data` may itself carry a `kind` (quote or sale), so the type's parameter is not called that."""
    return {"result": {"type": result_type.value, "data": data}}


def _not_done(reason: str) -> dict:
    return _say(ResultType.NOT_DONE, reason=reason)


def local_now(state: State) -> datetime:
    """The wall-clock time it is for the salesperson (no zone attached): the message's instant in the franchise's time zone. What a reminder's "mañana" and "a las 5" are measured from."""
    received = state["input"].get("received_at")
    moment = datetime.fromisoformat(received.replace("Z", "+00:00")) if received else datetime.now(timezone.utc)
    try:
        zone = ZoneInfo(state["user"].get("timezone") or "America/Mexico_City")
    except (ZoneInfoNotFoundError, ValueError):
        zone = timezone(timedelta(hours=-6))
    return moment.astimezone(zone).replace(tzinfo=None, second=0, microsecond=0)


def local_today(state: State) -> date:
    """The day it is for the salesperson: the message's instant in the franchise's time zone (not the server's, which is UTC)."""
    received = state["input"].get("received_at")
    moment = datetime.fromisoformat(received.replace("Z", "+00:00")) if received else datetime.now(timezone.utc)
    try:
        zone = ZoneInfo(state["user"].get("timezone") or "America/Mexico_City")
    except (ZoneInfoNotFoundError, ValueError):
        zone = timezone(timedelta(hours=-6))  # Mexico City, no daylight saving since 2022
    return moment.astimezone(zone).date()


def _guarded(state: State, run) -> dict:
    """The spend limits are an answer, not a crash (same as the documents flow): "algo falló", and the error is recorded."""
    try:
        return run()
    except (spend.BudgetExceeded, spend.ProviderCapError) as error:
        control = dict(state.get("control") or {})
        control["errors"] = [*control.get("errors", []), f"register: {type(error).__name__}"]
        return {**_say(ResultType.NOT_AVAILABLE), "control": control}


# --- the step: from the data of a draft to the next thing the person sees ---

def _describe(data: OperationData) -> str | None:
    if not data.primary_passenger:
        return None
    return wording.describe_operation(data.primary_passenger, data.destination or "")


def _ask_field(conn, user: User, draft_id: int, data: OperationData, field: Field, *, note: str | None = None,
               fields: list[Field] | None = None, agent_question: str | None = None, forgettable: bool = False, month_only: bool = False) -> dict:
    """One question (`COMPLETE_DRAFT`, free text) about `fields` (PED-04: up to three, combined; `field` is the first)."""
    group = fields or [field]
    subject = {"flow": FLOW, "purpose": "field", "field": group[0].value, "fields": [f.value for f in group], "draft_id": draft_id,
               "operation_kind": data.kind.value, "have": _describe(data), "note": note, "agent_question": agent_question, "forgettable": forgettable, "month_only": month_only,
               "conversion": drafts.draft_operation_id(conn, user["tenant_id"], user["salesperson_id"], draft_id) is not None}
    _, messages = afd.open_question(conn, user["tenant_id"], user["salesperson_id"], QuestionKind.COMPLETE_DRAFT, subject, [],
                                    draft_id=draft_id)
    return {"output": messages}


def _decide_supplier_reply(conn, adapter, user: User, draft, text: str, today: date, question: str | None) -> dict | None:
    """The reply to «¿con qué proveedor es?», read by the register agent against the franchise's directory (flag on): the entry it means, a new name, «no me acuerdo» or one more question. None when it said nothing usable or the
    model failed: the caller keeps what it always did (the text as typed). A second unclear answer is not asked a third time by the agent: the plain question comes back."""
    data, doubts, draft_id = draft.data, dict(draft.doubts), draft.id
    forgettable = closed_history(data, today)
    try:
        decision = register_agent.decide_supplier(conn, user["tenant_id"], adapter, reply=text, directory=directory_by_use(conn, user["tenant_id"]), forgettable=forgettable, question=question,
                                                  salesperson_id=user["salesperson_id"])
    except llm.InvalidOutputError:
        return None
    if decision is None:
        return None
    if decision.kind == "choose":
        return advance(conn, user, draft_id, data.with_(supplier_id=decision.supplier_id, supplier_name=decision.name), _without(doubts, "supplier"), today=today)
    if decision.kind == "new":
        return advance(conn, user, draft_id, data.with_(supplier_id=None, supplier_name=decision.name), _without(doubts, "supplier"), today=today)
    if decision.kind == "forgot":
        return advance(conn, user, draft_id, data.with_(unknown_fields=(*data.unknown_fields, "supplier")), doubts, today=today)
    if question:   # it already asked once and the answer is still not a supplier: the plain question, with a note
        return _ask_field(conn, user, draft_id, data, Field.SUPPLIER, note="No pude ubicar el proveedor. Dime solo su nombre.", forgettable=forgettable)
    return _ask_field(conn, user, draft_id, data, Field.SUPPLIER, agent_question=decision.text, forgettable=forgettable)


def _operations_phrase(c) -> str:
    return f"{c.operations} operación" + ("" if c.operations == 1 else "es") + (f", la última a {c.last_destination}" if c.last_destination else "")


def _ask_if_same_client(conn, user: User, draft_id: int, data: OperationData, doubts: dict) -> dict | None:
    """Before a NEW registration is proposed: when the name is similar to the name of a client the franchise already has (and no phone or exact name would link it), ask whether it is the same person, once per name. Only with the register agent on:
    the person's words are read by it. Returns the question as a state update, or None when there is nothing to ask."""
    if not register_agent.enabled() or not data.primary_passenger or data.client_id is not None:
        return None
    if doubts.get("client_checked") == afd.normalize(data.primary_passenger):
        return None
    candidates = similar_clients(conn, user["tenant_id"], data.primary_passenger, data.client_phone, only_person=permissions.only_person(user))   # a person who sees only their own is offered only their own clients (document 44)
    return _ask_client(conn, user, draft_id, data, candidates) if candidates else None


def _ask_client(conn, user: User, draft_id: int, data: OperationData, candidates, *, ask_text: str | None = None) -> dict:
    """«Ya tengo a X (n operaciones). ¿Es la misma persona?» with buttons (a tap is the shortcut) that also takes typed words (`free_text_ok`: the agent reads them). The text is written by the code; `ask_text` is the agent's own
    question when the person's answer did not say."""
    typed = data.primary_passenger or ""
    if len(candidates) == 1:
        c = candidates[0]
        ask = ask_text or f"Ya tengo a «{c.name}» ({_operations_phrase(c)}). ¿«{typed}» es la misma persona?"
        options = [Option(f"c:{c.id}", "Sí, es la misma"), Option("new", "No, es otra persona")]
    else:
        ask = ask_text or f"Ya tengo clientes con un nombre parecido a «{typed}». ¿Es alguno de ellos?"
        options = [Option(f"c:{c.id}", c.name, _operations_phrase(c)) for c in candidates] + [Option("new", "Es otra persona")]
    subject = {"flow": FLOW, "purpose": "client_match", "field": Field.PRIMARY_PASSENGER.value, "fields": [Field.PRIMARY_PASSENGER.value], "draft_id": draft_id, "operation_kind": data.kind.value,
               "have": _describe(data), "note": None, "ask": ask, "typed": typed, "candidates": [c.id for c in candidates], "free_text_ok": True, "conversion": False}
    _, messages = afd.open_question(conn, user["tenant_id"], user["salesperson_id"], QuestionKind.COMPLETE_DRAFT, subject, options, draft_id=draft_id)
    return {"output": messages}


def _answer_client_match(conn, adapter, user: User, draft, subject: dict, chosen: dict, today: date) -> dict:
    """The answer to «¿es la misma persona?»: a tap (the id comes from the buttons WE stored) or words (read by the agent against the candidates as they are NOW). «Sí» attaches the registration to the existing client
    (`client_id` and its name); «No» keeps the name as it was and does not ask again for it; an unclear answer is asked once more, in the agent's words."""
    data, doubts = draft.data, dict(draft.doubts)
    tenant = user["tenant_id"]
    candidates = clients_by_id(conn, tenant, [int(i) for i in subject.get("candidates", [])], only_person=permissions.only_person(user))
    typed = subject.get("typed") or data.primary_passenger or ""
    if "value" in chosen:
        if chosen["value"] == "new":
            return advance(conn, user, draft.id, data, {**doubts, "client_checked": afd.normalize(data.primary_passenger or "")}, today=today)
        picked = [c for c in candidates if f"c:{c.id}" == chosen["value"]]
        if not picked:   # the client is gone: nothing to attach to, the registration goes on as a new one
            return advance(conn, user, draft.id, data, {**doubts, "client_checked": afd.normalize(data.primary_passenger or "")}, today=today)
        return advance(conn, user, draft.id, data.with_(client_id=picked[0].id, primary_passenger=picked[0].name), {**doubts, "client_checked": afd.normalize(picked[0].name)}, today=today)
    try:
        decision = register_agent.decide_client(conn, tenant, adapter, reply=chosen["text"], typed_name=typed, candidates=candidates, question=subject.get("ask"), salesperson_id=user["salesperson_id"]) if candidates else None
    except llm.InvalidOutputError:
        decision = None
    if decision is not None and decision.kind == "use":
        return advance(conn, user, draft.id, data.with_(client_id=decision.client_id, primary_passenger=decision.name), {**doubts, "client_checked": afd.normalize(decision.name)}, today=today)
    if decision is not None and decision.kind == "new" or not candidates:
        return advance(conn, user, draft.id, data, {**doubts, "client_checked": afd.normalize(data.primary_passenger or "")}, today=today)
    return _ask_client(conn, user, draft.id, data, candidates, ask_text=(decision.text if decision is not None else None))


def _alternative_key(data: OperationData) -> str:
    """What the answer to «¿otra opción o viaje aparte?» was about: the client and the destination. If either changes, the answer no longer applies."""
    return f"{afd.normalize(data.primary_passenger or '')}|{afd.normalize(data.destination or '')}"


def _ask_if_alternative(conn, user: User, draft_id: int, data: OperationData, doubts: dict) -> dict | None:
    """Before a NEW QUOTE is proposed: when the same client already has an open quote to the same destination (any date: the dates may have changed), ask whether the new one is ANOTHER OPTION of that trip or a trip of its own, once
    per client and destination. The person decides (nothing is linked on a guess); the question and its two buttons are written by the code, no model reads or decides anything (QUOTE_ALTERNATIVES, document 06, 2026-10-12)."""
    if not alternatives.enabled() or data.kind != Kind.QUOTE or doubts.get("alternative_checked") == _alternative_key(data):
        return None
    found = alternatives.find_alternatives(conn, user["tenant_id"], data, only_person=permissions.only_person(user))   # a person who sees only their own is offered only their own quotes (document 44)
    if not found:
        return None
    first = found[0]
    when = f" con salida el {summaries.format_date(first.departure_date)}" if first.departure_date else ""
    folio = f" (referencia {first.folio_number})" if first.folio_number else ""
    ask = f"Ya tienes una cotización de {first.client} a {first.destination}{when}{folio}. ¿La nueva es para ese mismo viaje, como otra opción más, o es otro viaje distinto?"
    options = [Option("alt", "Sí, mismo viaje"), Option("apart", "No, otro viaje")]   # a yes/no to the question (Edgar, 2026-10-12: «otra opción» and «viaje aparte» did not explain themselves); a label is cut at 20 characters
    subject = {"flow": FLOW, "purpose": "alternative", "field": Field.DESTINATION.value, "fields": [Field.DESTINATION.value], "draft_id": draft_id, "operation_kind": data.kind.value,
               "have": _describe(data), "note": None, "ask": ask, "group_id": first.group_id, "free_text_ok": False, "conversion": False}
    _, messages = afd.open_question(conn, user["tenant_id"], user["salesperson_id"], QuestionKind.COMPLETE_DRAFT, subject, options, draft_id=draft_id)
    return {"output": messages}


def _answer_alternative(conn, user: User, draft, subject: dict, chosen: dict, today: date) -> dict:
    """The tap on «Otra opción del mismo viaje» (the quote points to the root of that trip) or «Es un viaje aparte» (it stands alone). Either way the answer is remembered, so the question is not asked again for this client and destination,
    and it is written to the history with the operation."""
    data, doubts = draft.data, {**draft.doubts, "alternative_checked": _alternative_key(draft.data)}
    if chosen.get("value") == "alt":
        data = data.with_(alternative_of=int(subject["group_id"]), alternative_answer="alternative")
    else:
        data = data.with_(alternative_of=None, alternative_answer="separate")
    return advance(conn, user, draft.id, data, doubts, today=today)


def _read_price(read: dict, data: OperationData) -> str:
    return summaries.format_money(Decimal(read["amount"]), data.currency)


def _ask_price_basis(conn, user: User, draft_id: int, data: OperationData, doubts: dict) -> dict:
    """The price WAS read but the material does not say if it is the total or per person: it is not guessed (REG-08), and it is not asked blind either: «Leí $28,540. ¿Es el total del viaje, o es por persona?» with two buttons. The
    code writes it and reads the tap; no model (real chat 2026-10-12: the bot said it had read a price and then asked for it as if it had not)."""
    read = doubts["price_read"]
    ask = f"Leí {_read_price(read, data)}. ¿Es el total del viaje, o es por persona?"
    subject = {"flow": FLOW, "purpose": "price_basis", "field": Field.PRICE.value, "fields": [Field.PRICE.value], "draft_id": draft_id, "operation_kind": data.kind.value,
               "have": _describe(data), "note": None, "ask": ask, "amount": read["amount"], "free_text_ok": True, "conversion": False}   # a typed answer («96,400 es el total para los dos») is read like any answer about the price
    _, messages = afd.open_question(conn, user["tenant_id"], user["salesperson_id"], QuestionKind.COMPLETE_DRAFT, subject, [Option("total", "Es el total"), Option("each", "Es por persona")], draft_id=draft_id)
    return {"output": messages}


def _answer_price_basis(conn, adapter, user: User, draft, subject: dict, chosen: dict, today: date, storage=None) -> dict:
    """«Es el total»: that amount is the price. «Es por persona»: it is not the total, so the total is asked, saying that. Either way what was read stops waiting. Words instead of a tap are the answer about the price and
    are read like any other (`_fill_fields`): «96,400 es el total para los dos» gives the price (and whatever else the reply says)."""
    data, doubts = draft.data, {k: v for k, v in draft.doubts.items() if k != "price_read"}
    if "text" in chosen:
        return _fill_fields(conn, adapter, user, drafts.load_draft(conn, user["tenant_id"], user["salesperson_id"], draft.id) or draft, [Field.PRICE], chosen["text"], today, subject.get("ask"), storage)
    if chosen.get("value") == "total":
        return advance(conn, user, draft.id, data.with_(price=Decimal(subject["amount"])), doubts, today=today)
    return advance(conn, user, draft.id, data, {**doubts, "price_each": {"amount": subject["amount"]}}, today=today)


def _ask_if_settled(conn, user: User, draft_id: int, data: OperationData) -> dict:
    """A sale of a trip that already happened: is it already paid? Two buttons (Edgar, 2026-10-05). «Sí» marks it paid (`paid_in_full`): the due date is not asked, the commission and the supplier may be «sin dato», and the payment of the
    whole price is written with the sale; «No» goes on as any sale."""
    options = [Option("yes", "Sí, liquidada"), Option("no", "No, aún se debe")]
    subject = {"flow": FLOW, "purpose": "settled", "draft_id": draft_id, "operation_kind": data.kind.value, "have": _describe(data), "note": None,
               "conversion": drafts.draft_operation_id(conn, user["tenant_id"], user["salesperson_id"], draft_id) is not None}
    _, messages = afd.open_question(conn, user["tenant_id"], user["salesperson_id"], QuestionKind.WAS_SETTLED, subject, options, draft_id=draft_id)
    return {"output": messages}


def _should_ask_if_settled(data: OperationData, today: date) -> bool:
    """Not said yet whether it is paid, a sale, the trip already happened, and the basics of the trip are known (the question comes after them and BEFORE the commission, the supplier and the due date)."""
    if data.kind != Kind.SALE or data.paid_in_full is not None or not data.departure_date or data.departure_date >= today:
        return False
    return not {Field.PRIMARY_PASSENGER, Field.DESTINATION, Field.DEPARTURE_DATE, Field.RETURN_DATE} & set(missing(data, today))


def _ask_currency(conn, user: User, draft_id: int, data: OperationData, *, note: str | None = None) -> dict:
    options = [Option("MXN", "Pesos (MXN)"), Option("USD", "Dólares (USD)"), Option("EUR", "Euros (EUR)")]
    assert [o.value for o in options] == list(CURRENCIES)
    subject = {"flow": FLOW, "purpose": "currency", "draft_id": draft_id, "operation_kind": data.kind.value,
               "have": _describe(data), "note": note,
               "conversion": drafts.draft_operation_id(conn, user["tenant_id"], user["salesperson_id"], draft_id) is not None}
    _, messages = afd.open_question(conn, user["tenant_id"], user["salesperson_id"], QuestionKind.WHICH_CURRENCY, subject, options,
                                    draft_id=draft_id)
    return {"output": messages}


def _ask_commission_currency(conn, user: User, draft_id: int, data: OperationData, *, note: str | None = None) -> dict:
    """The commission is in pesos or in the sale's currency: two buttons, never guessed (a sale in USD with a commission of 20,500 is almost surely pesos, but only the person knows)."""
    names = {"MXN": "Pesos (MXN)", "USD": "Dólares (USD)", "EUR": "Euros (EUR)"}
    options = [Option("MXN", names["MXN"]), Option(data.currency, names[data.currency])]
    subject = {"flow": FLOW, "purpose": "commission_currency", "draft_id": draft_id, "operation_kind": data.kind.value, "have": _describe(data), "note": note,
               "conversion": drafts.draft_operation_id(conn, user["tenant_id"], user["salesperson_id"], draft_id) is not None}
    _, messages = afd.open_question(conn, user["tenant_id"], user["salesperson_id"], QuestionKind.WHICH_CURRENCY, subject, options, draft_id=draft_id)
    return {"output": messages}


def _adopt_supplier(conn, tenant_id: int, data: OperationData, doubts: dict) -> tuple[OperationData, dict]:
    """A supplier NAME becomes a directory entry when it is one (exact) or clearly one (a single similar, marked as a doubt). Several similar, or none,
    leave it as the text it was: the directory is not required (Edgar, 2026-09-29), and a sale adds it when it is written."""
    if data.supplier_id is not None or not data.supplier_name:
        return data, doubts
    match = resolve_supplier(conn, tenant_id, data.supplier_name)
    if match.outcome in (SupplierOutcome.EXACT, SupplierOutcome.ONE_SIMILAR):
        if match.outcome == SupplierOutcome.ONE_SIMILAR:
            doubts = {**doubts, "supplier": f"read «{data.supplier_name}», taken as «{match.chosen.name}»"}
        data = data.with_(supplier_id=match.chosen.id, supplier_name=match.chosen.name)
    return data, doubts


def _first_problem(data: OperationData, today: date | None = None):
    found = problems(data, today)
    return found[0] if found else None


def _settle_problems(data: OperationData, today: date | None = None) -> tuple[OperationData, Field | None, str | None, list[str]]:
    """Empties every wrong value. One that the operation REQUIRES is asked again (the first such, with the reason); one it does not
    (a payment date on a quote, the children) is removed and the person is told so, instead of being asked for something optional
    with no way to say "there is none"."""
    required = set(required_fields(data.kind))
    notices: list[str] = []
    for _ in range(MAX_PROBLEMS):
        problem = _first_problem(data, today)
        if problem is None:
            return data, None, None, notices
        names = CLEARED_BY[problem.field]  # a problem always has its entry: a test walks every code `problems` can return
        data = data.with_(**{name: () if name in EMPTY_TUPLES else None for name in names})
        reason = PROBLEM_NOTE.get(problem.code, "Un dato salió mal.")
        if problem.field in required:
            return data, problem.field, reason, notices
        notices.append(f"{reason} Quité ese dato.")
    raise RuntimeError("the problems of a draft did not go away after emptying them: `CLEARED_BY` does not match `operation_data.problems`")


def _group(absent: list[Field]) -> list[Field]:
    """What to ask in ONE question (PED-04, document 15 decision 1): the first missing fields in asking order, up to `MAX_COMBINED`. The currency is asked
    with options, so it ends the group; and never two amounts together (document 20, validation 3: "2 mil" would not say if it is the price or the commission)."""
    group: list[Field] = []
    for field in absent:
        if field in (Field.CURRENCY, Field.COMMISSION_CURRENCY) or (field in MONEY_FIELDS and any(f in MONEY_FIELDS for f in group)):
            break
        group.append(field)
        if len(group) == MAX_COMBINED:
            break
    return group or absent[:1]


def advance(conn, user: User, draft_id: int, data: OperationData, doubts: dict, *, today: date, price_unclear: bool = False, price_read: dict | None = None) -> dict:
    """Saves the draft and takes it one step: settle the supplier, empty a wrong value, ask the next missing field or, when nothing is
    missing, propose the registration. Returns a state update."""
    tenant_id, person = user["tenant_id"], user["salesperson_id"]
    month_only = False
    if price_read and data.price is None and not doubts.get("price_each"):   # a price was READ but not as a total: it is kept to be asked with its amount in front (REG-08 still holds: nothing is guessed)
        doubts = {**doubts, "price_read": price_read}
    if data.client_id is not None and doubts.get("client_checked") != afd.normalize(data.primary_passenger or ""):   # the name was corrected after the person confirmed an existing client: that confirmation was about the other name
        data = data.with_(client_id=None)
    if (data.alternative_of is not None or data.alternative_answer) and doubts.get("alternative_checked") != _alternative_key(data):   # the client or the destination was corrected after the answer: it was about something else
        data = data.with_(alternative_of=None, alternative_answer=None)
    data, doubts = _adopt_supplier(conn, tenant_id, data, doubts)
    data = clear_stale_unknown_date(data)   # «no me acuerdo» is only a mark while there is no date: a day or a month that arrives replaces it
    data, asked, note, notices = _settle_problems(data, today)  # REG-11: a wrong value is never kept nor guessed
    if not drafts.update_draft(conn, tenant_id, person, draft_id, data, doubts):
        return _not_done("ese borrador ya no está vigente. Mándame los datos otra vez.")

    if asked is None and _should_ask_if_settled(data, today):
        return _ask_if_settled(conn, user, draft_id, data)
    group: list[Field] | None = None
    if asked is None and (absent := missing(data, today)):  # REG-01, REG-02, REG-03: without a required field nothing is registered: it stays a draft and the bot asks
        asked = absent[0]
        group = _group(absent)
        if Field.PRICE in group and doubts.get("price_read") and data.price is None:   # «Leí $28,540. ¿Es el total del viaje, o es por persona?»: two buttons, no model (REG-08, Edgar 2026-10-12)
            return _ask_price_basis(conn, user, draft_id, data, doubts)
        if Field.PRICE in group and doubts.get("price_each"):   # the person said what was read is PER PERSON: the total is asked, with that said
            note = f"Ese precio es por persona ({_read_price(doubts['price_each'], data)}). Dime el total del viaje, para todos los pasajeros."
        elif Field.PRICE in group and price_unclear:  # REG-08: a price that is not stated as a total is asked, never guessed; say why
            note = "El precio que leí no dice si es el total del viaje o por persona."
        elif Field.PRICE in group and doubts.get("currency_foreign"):   # PESOS_ONLY: the amount came in dollars or euros
            note = f"Por ahora solo manejo pesos: el precio que mandaste está en {'dólares' if doubts['currency_foreign'] == 'USD' else 'euros'}. Dime el precio total en pesos."
    if asked is None and data.operation_date is None:
        # REG-21 (Edgar, 2026-10-06): the day a quote was made or a sale was closed is ALWAYS asked when it was not said, for a quote, a sale and a conversion, whether the trip is past or future: the sale date drives
        # «how much was sold each month», and «today» assumed is wrong whenever the person registers late. At least the MONTH is required: «no me acuerdo» is not accepted, the bot asks for the month.
        asked, group = Field.OPERATION_DATE, [Field.OPERATION_DATE]
        month_only = data.operation_date_precision == "unknown"
        note = "Necesito al menos el mes para registrarla." if month_only else None
    if asked is None:
        operation_id = drafts.draft_operation_id(conn, tenant_id, person, draft_id)
        if operation_id is None:
            if (same := _ask_if_same_client(conn, user, draft_id, data, doubts)) is not None:   # a similar client exists: ask before a duplicate is created (register agent, flag on)
                return same
            if (option := _ask_if_alternative(conn, user, draft_id, data, doubts)) is not None:   # the client already has an open quote to that destination: another option of the trip, or a trip of its own? (QUOTE_ALTERNATIVES)
                return option
            _, messages = registration.propose_registration(conn, tenant_id, person, data, today=today, doubts=doubts, draft_id=draft_id)
        else:  # the draft converts a quote: the proposal holds the quote's VERSION as it is now, and the write is refused if it moved
            quote = load_quote(conn, tenant_id, operation_id)
            if quote is None:
                return _not_done(QUOTE_NOT_OPEN)
            _, messages = registration.propose_conversion(conn, tenant_id, person, data, quote=quote, today=today, doubts=doubts, draft_id=draft_id, is_owner=user["role"] == "owner")
        update = {"output": [m.model_dump() for m in messages]}
    elif asked == Field.CURRENCY:
        update = _ask_currency(conn, user, draft_id, data, note=note)
    elif asked == Field.COMMISSION_CURRENCY:
        update = _ask_commission_currency(conn, user, draft_id, data, note=note)
    else:
        update = _ask_field(conn, user, draft_id, data, asked, note=note, fields=group, forgettable=closed_history(data, today), month_only=month_only)
    if notices and update.get("output"):
        update["output"] = [*[m.model_dump() for m in wording.text_messages(" ".join(notices))], *update["output"]]
    return update


# --- request 1 and 2: the first message ---

def _read_with_vision(conn, adapter, user: User, files: tuple[ModelFile, ...]) -> tuple[str, list[str], list[ModelFile]]:
    """The images and scanned PDFs of the message, transcribed by ONE model call (`transcribe_document`): (the text of those that could be read, a note for each one that could not). A sensitive file (an
    identity document the name did not give away) is dropped without a word of its content (document 34 D4); an answer that does not cover the files reads none of them. The third value is the files that WERE read."""
    attachments = []
    for item in files:
        with open(item.path, "rb") as handle:
            attachments.append(llm.Attachment(item.kind, item.media_type, handle.read()))
    try:
        transcripts = transcribe_documents(conn, user["tenant_id"], adapter, attachments, salesperson_id=user["salesperson_id"])
    except llm.InvalidOutputError:
        return "", [f"No leí «{item.name}»: no pude leerlo." for item in files], []
    parts, notes, read = [], [], []
    for item, transcript in zip(files, transcripts):
        if transcript.sensitive:
            notes.append(f"No leí «{item.name}»: {ID_NOTE}.")
        elif not transcript.readable or not transcript.text:
            notes.append(f"No leí «{item.name}»: no se alcanza a leer; mándalo más claro o pásame el texto.")
        else:
            parts.append(f"[Archivo: {item.name} (leído de una imagen)]\n{transcript.text}")
            read.append(item)
    return "\n\n".join(parts), notes, read


def _brand_of(conn, adapter, user: User, page: links.Page) -> str | None:
    """The brand the logo of an opened page shows (`read_page_brand`, document 35), or None: no picture, or the model's answer did not meet the schema. In that case nothing is added and the bot asks for the supplier like it does for any text without one."""
    if page.picture is None:
        return None
    try:
        return read_page_brand(conn, user["tenant_id"], adapter, page.picture, salesperson_id=user["salesperson_id"])
    except llm.InvalidOutputError:
        return None


def _pages_of(conn, adapter, user: User, reply: str) -> tuple[str, list[str]]:
    """The pages of the allowed links of an ANSWER to a question (document 35, L8): ("\n\n" + their text, or "" when there are none; a note for each link that could not be opened). The page is read only to FILL what the question
    asked for (the callers fill only what was empty), never to overwrite: `Corregir` does not open links."""
    opened, notes = links.open_links(reply)
    pages = "\n\n".join(links.as_material(page, _brand_of(conn, adapter, user, page)) for page in opened)
    return ("\n\n" + pages if pages else ""), notes


def _with_notes(update: dict, notes: list[str]) -> dict:
    """The notes about links that could not be opened, FIRST (so they merge with the texts before the question: `respond` allows 3 messages a turn)."""
    if notes and update.get("output"):
        update["output"] = [*[m.model_dump() for m in wording.text_messages(" ".join(notes))], *update["output"]]
    return update


def _keep_source_files(conn, storage, user: User, draft_id: int, files: list[ModelFile]) -> int:
    """Document 34 D10: the PDFs and pictures that were READ are kept as pending documents of the franchise (not yet anyone's operation); the draft records their ids, and the confirmation attaches them to the
    operation. Nothing is kept without storage (tests, a worker without a bucket), for a file that cannot be validated, or for an exported chat (never)."""
    if storage is None or not files:
        return 0
    ids = []
    for item in files:
        with open(item.path, "rb") as handle:
            content = handle.read(MAX_FILE_BYTES + 1)
        if not validate_file(item.media_type, content).ok:
            continue
        saved = save_document(conn, storage, user["tenant_id"], operation_id=None, doc_type=DocumentType.QUOTE, file_name=item.name, uploaded_by=user["salesperson_id"], content=content, mime=item.media_type)
        if saved.status == "pending" and not saved.already_had_it:
            ids.append(saved.id)
    if ids:
        drafts.keep_files(conn, user["tenant_id"], user["salesperson_id"], draft_id, ids)
    return len(ids)


def _unread_reason(note: str | None) -> str:
    """What `No lo hice:` says when nothing could be read and a file was sent: the reason of each file that was not read (`prepare_material`), then what to do."""
    return (note[0].lower() + note[1:] + SEND_THE_TEXT) if note else NO_FILE_READ


def _nothing_read(extraction: Extraction) -> bool:
    data = extraction.data
    return not any((data.primary_passenger, data.destination, data.departure_date, data.return_date, data.price,
                    data.supplier_name, data.client_phone))


LOOKED_AT_A_PICTURE = "Leí el archivo de una imagen: revisa las cifras contra el original."


def _first_message_reply(user: User, step, base_url: str | None) -> dict:
    """What the register agent said about a first message with no trip data: its own words, or the upload link of an exported chat (the code builds it: the agent only decides that this is what the person wants)."""
    if step.tool == "upload_link":
        if not base_url:
            return _say(ResultType.GENERAL_ANSWER, text=UPLOAD_HINT)
        try:
            token = chat_upload.create_token(user["tenant_id"], user["salesperson_id"])
        except download_links.MissingSecretError:
            return _say(ResultType.NOT_AVAILABLE)
        return _say(ResultType.GENERAL_ANSWER, text=chat_upload.link_reply(token, base_url))
    return _say(ResultType.GENERAL_ANSWER, text=step.text)


def register_step(conn, adapter, user: User, text: str, files: list[dict], kind: Kind, *, today: date, turn_key: str | None = None, storage=None, open_links: bool = True,
                  base_url: str | None = None) -> dict:
    """`open_links` is False when `text` is not what the person wrote (an uploaded chat): a link inside someone else's conversation is plain text, never opened (document 35)."""
    prepared = prepare_material(text, files)
    if not prepared.text.strip() and not prepared.for_model:
        return _not_done(_unread_reason(" ".join(prepared.notes) or None) if files else NOTHING_TO_READ)
    made = drafts.find_by_turn(conn, user["tenant_id"], user["salesperson_id"], turn_key)
    if made is not None:  # this turn ran before and died: same draft, no second reading (it costs, and a model may answer differently), and no second look at the pictures
        draft, status = made
        if status != "open":
            return _not_done("ese borrador ya no está vigente. Mándame los datos otra vez.")
        return advance(conn, user, draft.id, draft.data, draft.doubts, today=today)
    seen, vision_notes, read_by_model = _read_with_vision(conn, adapter, user, prepared.for_model) if prepared.for_model else ("", [], [])
    opened, link_notes = links.open_links(text) if open_links else ([], [])
    if link_notes and not opened and not links.without_urls(text) and not seen.strip():  # only a link, and it could not be opened: no model call for a bare address
        return _not_done(_unread_reason(" ".join(link_notes)))
    pages = "\n\n".join(links.as_material(page, _brand_of(conn, adapter, user, page)) for page in opened)
    material = "\n\n".join(part for part in (prepared.text, pages, seen) if part.strip())
    file_note = " ".join([*prepared.notes, *vision_notes, *link_notes]) or None
    if not material.strip():
        return _not_done(_unread_reason(file_note))
    try:
        extraction = read_material(conn, user["tenant_id"], adapter, material=material, kind=kind, today=today,
                                   salesperson_id=user["salesperson_id"])
    except llm.InvalidOutputError:
        return _not_done("no pude leer ese texto. Mándalo otra vez, o dame los datos uno por uno.")
    if _nothing_read(extraction):
        if not file_note and (step := _assist(conn, adapter, user, OperationData(kind=kind), text, today, first_message=True, dropped=extraction.dropped)):   # EXPERIMENT (REGISTER_AGENT)
            return _first_message_reply(user, step, base_url)
        return _not_done(_unread_reason(file_note) if file_note else NOTHING_TO_READ)  # the data was probably in the file that was not read
    draft = drafts.create_draft(conn, user["tenant_id"], user["salesperson_id"], extraction.data, doubts=extraction.doubts,
                                material=material, model=adapter.model, turn_key=turn_key)
    update = advance(conn, user, draft.id, extraction.data, extraction.doubts, today=today, price_unclear=extraction.price_unit_unclear, price_read=extraction.price_read)
    kept = _keep_source_files(conn, storage, user, draft.id, [*prepared.read_locally, *read_by_model])
    notice = " ".join(part for part in (file_note, LOOKED_AT_A_PICTURE if seen.strip() else None,
                                        None if not kept else "Guardaré el archivo en su expediente cuando confirmes." if kept == 1 else f"Guardaré los {kept} archivos en su expediente cuando confirmes.") if part)
    if notice:  # FIRST, so it merges with the texts before the question: `respond` allows 3 messages a turn and refuses more
        update["output"] = [*[m.model_dump() for m in wording.text_messages(notice)], *(update.get("output") or [])]
    return update


# --- the way back in: an answered question ---

def _read_labelled(conn, adapter, user: User, field: Field, reply: str, kind: Kind, today: date, pages: str = "", question: str | None = None) -> Extraction:
    label = "Fecha en que se hizo la cotización" if field == Field.OPERATION_DATE and kind == Kind.QUOTE else FIELD_LABEL[field]
    return read_material(conn, user["tenant_id"], adapter, material=f"{label}: {reply}{pages}", kind=kind, today=today,
                         salesperson_id=user["salesperson_id"], question=question)


def _misread_note(field: Field, extraction: Extraction) -> str:
    key = MATERIAL_KEYS[field]
    if field == Field.PRICE and extraction.price_unit_unclear:
        return "Ese precio no me dice si es el total del viaje. Dime el total para todos."
    if field == Field.COMMISSION and str(extraction.dropped.get(key, "")).startswith("a percentage"):
        return "Necesito el monto de la comisión, no el porcentaje."
    return GENERIC_MISREAD


def _filled(field: Field, data: OperationData) -> bool:
    value = {Field.DEPARTURE_DATE: data.departure_date, Field.RETURN_DATE: data.return_date, Field.PRICE: data.price,
             Field.COMMISSION: data.commission, Field.PAYMENT_DUE_DATE: data.payment_due_date, Field.CHILDREN: data.children, Field.OPERATION_DATE: data.operation_date}[field]
    return value is not None or (field == Field.PAYMENT_DUE_DATE and bool(data.paid_in_full))   # «ya está liquidada» answers the due-date question: a settled sale has none (same rule as `missing`)


UPLOAD_HINT = "Si tienes el chat exportado, escríbeme «chat» y te mando el enlace para subirlo."


def _assist(conn, adapter, user: User, data: OperationData, message: str, today: date, *, draft=None, **context):
    """The register agent's words for a message the fixed reading could not use (`register_agent`, EXPERIMENT, off unless REGISTER_AGENT=1), or None: the flag is off, it said nothing usable or the model failed,
    and the caller keeps the fixed note it always had. A spend limit is NOT caught here: the caller's handler says it."""
    if not register_agent.enabled():
        return None
    try:
        kept_files = len(drafts.file_ids(conn, user["tenant_id"], draft.id)) if draft is not None else 0   # the agent is told whether there is a file it can ask the code to read again
        step = register_agent.assist(conn, user["tenant_id"], adapter, data=data, message=message, today=today, salesperson_id=user["salesperson_id"], kept_files=kept_files, **context)
    except llm.InvalidOutputError:
        return None
    if step is not None and step.tool == "upload_link" and not context.get("first_message"):   # in the middle of a registration the link is not built here (no public address): it teaches the word that gives it
        return register_agent.AssistStep(tool="reply", text=UPLOAD_HINT)
    return step


def _fill_field(conn, adapter, user: User, draft, field: Field, reply: str, today: date, pages: str = "", question: str | None = None, storage=None) -> dict:
    """The reply to "¿<field>?" applied to the draft; asks the same thing again, with a note, when it could not be read."""
    data, doubts, draft_id = draft.data, dict(draft.doubts), draft.id
    text = " ".join(reply.split())

    if field == Field.PRIMARY_PASSENGER:
        if not has_last_name(text) or len(text) > MAX_NAME_CHARS:
            return _ask_field(conn, user, draft_id, data, field, note="Necesito nombre y apellido del pasajero principal.")
        return advance(conn, user, draft_id, data.with_(primary_passenger=proper_name(text)), _without(doubts, "primary_passenger"), today=today)
    if field == Field.DESTINATION:
        if not clean_name(text) or len(text) > MAX_NAME_CHARS:
            return _ask_field(conn, user, draft_id, data, field, note="No pude leer el destino.")
        return advance(conn, user, draft_id, data.with_(destination=clean_name(text)), _without(doubts, "destination"), today=today)
    if field == Field.SUPPLIER and register_agent.enabled() and (settled := _decide_supplier_reply(conn, adapter, user, draft, text, today, question)) is not None:   # the agent reads it against the directory (flag on)
        return settled
    if field == Field.SUPPLIER and closed_history(data, today):   # read, not taken as typed: it may be «no me acuerdo»
        said = read_material(conn, user["tenant_id"], adapter, material=f"Proveedor: {text}", kind=data.kind, today=today, salesperson_id=user["salesperson_id"], question=question)
        if clean_name(said.data.supplier_name):
            return advance(conn, user, draft_id, data.with_(supplier_id=None, supplier_name=clean_name(said.data.supplier_name)), _without(doubts, "supplier"), today=today)
        if said.forgot("supplier"):
            return advance(conn, user, draft_id, data.with_(unknown_fields=(*data.unknown_fields, "supplier")), doubts, today=today)
    if field == Field.SUPPLIER:
        if not clean_name(text) or len(text) > MAX_NAME_CHARS:
            return _ask_field(conn, user, draft_id, data, field, note="No pude leer el proveedor.")
        return advance(conn, user, draft_id, data.with_(supplier_id=None, supplier_name=clean_name(text)), _without(doubts, "supplier"), today=today)

    extraction = _read_labelled(conn, adapter, user, field, reply, data.kind, today, pages, question)
    merged = clear_stale_unknown_date(drafts.merge_reading(data, extraction.data))
    if field == Field.COMMISSION and extraction.forgot("commission") and not _filled(field, merged) and closed_history(merged, today):   # «no me acuerdo»: saved without it
        return advance(conn, user, draft_id, merged.with_(unknown_fields=(*merged.unknown_fields, "commission")), doubts, today=today)
    if field == Field.OPERATION_DATE and not _filled(field, merged) and merged.operation_date_precision == "unknown":   # «no me acuerdo» to the question of the date: not a misread, it is answered by asking for at least the month (REG-21)
        return advance(conn, user, draft_id, merged, doubts, today=today)
    if not _filled(field, merged):
        note = _misread_note(field, extraction)
        if note == GENERIC_MISREAD and (step := _assist(conn, adapter, user, draft.data, reply, today, draft=draft, asked=[FIELD_LABEL[field]], dropped=extraction.dropped, question=question)):
            if step.tool == "discard":   # in their own words they asked to throw it away: asked to confirm, never discarded here
                return ask_to_discard(conn, user, draft_id)
            if step.tool == "read_file":   # «ahí viene en el documento»: the kept file is read again for what is missing
                return _reread_kept_files(conn, adapter, storage, user, draft, today) or _ask_field(conn, user, draft_id, data, field, note=NOT_IN_THE_FILE)
            if step.tool == "ask":   # its own question, stored with the draft: the answer is read alone with it in front
                return _ask_field(conn, user, draft_id, data, field, agent_question=step.text)
            note = step.text
        return _ask_field(conn, user, draft_id, data, field, note=note)
    return advance(conn, user, draft_id, merged, {**_without(doubts, MATERIAL_KEYS[field]), **extraction.doubts}, today=today)


def _empty(value) -> bool:
    return value in (None, ())


def _fill_fields(conn, adapter, user: User, draft, fields: list[Field], reply: str, today: date, question: str | None = None, storage=None) -> dict:
    """The reply to a question about several fields (PED-04). Read as material by `read_material`: it keeps every check of the reading (the words
    must be in the reply, a price only as a total, no percentage as an amount). Only what was EMPTY is filled, and what is still missing is asked
    again by `advance`: a half answer is progress, not a failure."""
    if len(fields) == 1:
        if fields[0] not in MATERIAL_KEYS:  # a name, a destination, a supplier: taken as typed, a link is not one
            return _fill_field(conn, adapter, user, draft, fields[0], reply, today, question=question, storage=storage)
        pages, notes = _pages_of(conn, adapter, user, reply)
        return _with_notes(_fill_field(conn, adapter, user, draft, fields[0], reply, today, pages, question, storage), notes)
    return _read_into(conn, adapter, user, draft, fields, reply, today, question=question)


def _read_into(conn, adapter, user: User, draft, fields: list[Field], reply: str, today: date, *, say_unread: bool = True, question: str | None = None) -> dict:
    """`reply` (and the pages of its allowed links, document 35 L8) read next to what was missing: see `_read_material_into`."""
    pages, notes = _pages_of(conn, adapter, user, reply)
    return _with_notes(_read_material_into(conn, adapter, user, draft, fields, reply + pages, today, say_unread=say_unread, question=question), notes)


def _read_material_into(conn, adapter, user: User, draft, fields: list[Field], reply: str, today: date, *, say_unread: bool = True, question: str | None = None) -> dict:
    """`reply` read next to what was missing (`fields`) and merged into `draft`: it fills only what was empty, and `advance` asks again for what is still missing. When nothing
    could be read: a note and the same group again (`say_unread`), or just the plain question (a resume whose "data" turned out to be nothing)."""
    data, doubts = draft.data, dict(draft.doubts)
    extraction = read_material(conn, user["tenant_id"], adapter, material=reply, kind=data.kind, today=today, salesperson_id=user["salesperson_id"],
                               asked=[FIELD_PHRASE[f.value] for f in fields], question=question)
    merged = drafts.merge_reading(data, extraction.data)
    newly = [name for name in DOUBT_KEY if _empty(getattr(data, name)) and not _empty(getattr(merged, name))]
    if extraction.not_remembered and closed_history(merged, today):   # «no me acuerdo» to a question about a commission and/or a supplier of a sale already settled: ONLY the pieces the person said
        forgotten = tuple(f.value for f in fields if extraction.forgot(f.value) and ((f == Field.COMMISSION and merged.commission is None) or (f == Field.SUPPLIER and not (merged.supplier_id or merged.supplier_name))))
        if forgotten:
            return advance(conn, user, draft.id, merged.with_(unknown_fields=(*merged.unknown_fields, *(f for f in forgotten if f not in merged.unknown_fields))), doubts, today=today)
    if not newly and not say_unread:
        return advance(conn, user, draft.id, data, doubts, today=today)
    if not newly:
        specific = [n for f in fields if f in MATERIAL_KEYS and (n := _misread_note(f, extraction)) != GENERIC_MISREAD]  # a price without a unit, a percentage
        note = specific[0] if specific else "No pude leer esos datos."
        if not specific and (step := _assist(conn, adapter, user, draft.data, reply, today, draft=draft, asked=[FIELD_PHRASE[f.value] for f in fields], dropped=extraction.dropped, question=question)):
            if step.tool == "discard":
                return ask_to_discard(conn, user, draft.id)
            if step.tool == "read_file":
                return _reread_kept_files(conn, adapter, storage, user, draft, today) or _ask_field(conn, user, draft.id, data, fields[0], note=NOT_IN_THE_FILE, fields=fields)
            if step.tool == "ask":
                return _ask_field(conn, user, draft.id, data, fields[0], fields=fields, agent_question=step.text)
            note = step.text
        return _ask_field(conn, user, draft.id, data, fields[0], note=note, fields=fields)
    taken = {DOUBT_KEY[name] for name in newly}
    kept = {key: why for key, why in doubts.items() if key not in taken}
    kept.update({key: why for key, why in extraction.doubts.items() if key in taken})  # a doubt is kept only for what was just filled in
    return advance(conn, user, draft.id, merged, kept, today=today, price_unclear=extraction.price_unit_unclear, price_read=extraction.price_read)


def read_kept_file_into_draft(conn, adapter, storage, user: User, draft_id: int, document_id: int, *, today: date) -> dict | None:
    """The file kept with an open draft, read like any other material (`prepare_material`, the model for a scan) and merged over what the draft already has: it fills only what was empty, and `advance` goes on
    (asks what is still missing, or proposes the registration for confirming). Real chat, 2026-10-04: the itinerary arrived AFTER «Venta» was chosen and the person asked «lee de ahí las fechas»: the file was
    kept for the draft but nothing read it again. A file whose type is sensitive is never read (document 34 D4). None when there is nothing to read or to fill: the caller keeps its own message."""
    tenant_id, person = user["tenant_id"], user["salesperson_id"]
    draft = drafts.load_draft(conn, tenant_id, person, draft_id)
    absent = [f for f in missing(draft.data, today) if f.value in FIELD_PHRASE] if draft else []
    if draft is None or storage is None or not absent:
        return None
    with conn.cursor() as cur:
        cur.execute("SELECT file_name, mime, storage_key, type FROM documents WHERE id = %s AND tenant_id = %s AND status = 'pending' AND operation_id IS NULL", (document_id, tenant_id))
        row = cur.fetchone()
    conn.commit()
    if row is None or not row[2] or DocumentType(row[3]).sensitive:
        return None
    name, mime, key, _ = row
    content = storage.get(tenant_id, key)
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "kept")
        with open(path, "wb") as handle:
            handle.write(content)
        prepared = prepare_material("", [{"name": name, "mime": mime, "path": path, "size_bytes": len(content)}])
        seen = _read_with_vision(conn, adapter, user, prepared.for_model)[0] if prepared.for_model else ""
    material = "\n\n".join(part for part in (prepared.text, seen) if part.strip())
    if not material.strip():
        return None
    return _read_material_into(conn, adapter, user, draft, absent, material, today, say_unread=False)


NOT_IN_THE_FILE = "Ya leí el archivo y no encontré ese dato. ¿Me lo dices?"


def _reread_kept_files(conn, adapter, storage, user: User, draft, today: date) -> dict | None:
    """The agent's tool `read_file` (2026-10-12, Edgar: «¿no es un agente con acceso a herramientas?»): the person says the data is in the file they sent; the kept files of the draft are read again FOR WHAT IS STILL MISSING (the
    same reader and the same rules as when a file is given to a draft, `read_kept_file_into_draft`; the agent never opens a file itself) and the draft goes on. None when there is nothing to read or nothing new was found."""
    for document_id in drafts.file_ids(conn, user["tenant_id"], draft.id):
        update = read_kept_file_into_draft(conn, adapter, storage, user, draft.id, document_id, today=today)
        if update and update.get("output"):
            return update
    return None


def _without(doubts: dict, key: str) -> dict:
    return {k: v for k, v in doubts.items() if k != key}


def _apply_fix(conn, adapter, user: User, draft, reply: str, today: date, question: str | None = None, storage=None) -> dict:
    """`Corregir`: the person says the right value; it OVERWRITES what the draft had (unlike an answer, which only fills)."""
    data, doubts, draft_id = draft.data, dict(draft.doubts), draft.id
    extraction = read_material(conn, user["tenant_id"], adapter, material=reply, kind=data.kind, today=today,
                               salesperson_id=user["salesperson_id"], correcting=data.kind.value, question=question)
    merged = drafts.merge_reading(data, extraction.data, overwrite=True)
    if extraction.data.supplier_name:  # a corrected supplier is a NAME again: it is settled against the directory
        merged = merged.with_(supplier_id=None, supplier_name=extraction.data.supplier_name)
    ignored = False
    operation_id = drafts.draft_operation_id(conn, user["tenant_id"], user["salesperson_id"], draft_id)
    if operation_id is not None and (quote := load_quote(conn, user["tenant_id"], operation_id)) is not None:  # converting does not change whose trip it is
        kept = merged.with_(**{name: getattr(quote.data, name) for name in TRIP_FIELDS})
        ignored, merged = kept != merged, kept
    changed = [name for name in DOUBT_KEY if getattr(merged, name) != getattr(data, name)]
    if extraction.price_unit_unclear:  # the old price is kept until a clear one arrives; nothing else in the message is applied yet
        return _ask_field(conn, user, draft_id, data, Field.PRICE, note="Ese precio no me dice si es el total del viaje. Dime el total para todos.")
    if not changed:
        if not ignored and (step := _assist(conn, adapter, user, draft.data, reply, today, draft=draft, fixing=True, dropped=extraction.dropped, question=question)):
            if step.tool == "discard":
                return ask_to_discard(conn, user, draft_id)
            if step.tool == "read_file":
                return _reread_kept_files(conn, adapter, storage, user, draft, today) or _fix_again(conn, user, draft_id, data, NOT_IN_THE_FILE)
            return _fix_again(conn, user, draft_id, data, step.text, agent_question=step.text if step.tool == "ask" else None)   # an `ask` is stored: its answer is read alone with it in front
        return _fix_again(conn, user, draft_id, data, TRIP_NOT_CHANGED if ignored else "No pude entender qué cambiar.")
    for name in changed:
        doubts.pop(DOUBT_KEY[name], None)
    update = advance(conn, user, draft_id, merged, {**doubts, **{k: v for k, v in extraction.doubts.items() if k not in doubts}}, today=today)
    if ignored and update.get("output"):
        update["output"] = [*[m.model_dump() for m in wording.text_messages(TRIP_NOT_CHANGED)], *update["output"]]
    return update


def _fix_again(conn, user: User, draft_id: int, data: OperationData, note: str, agent_question: str | None = None) -> dict:
    subject = {"flow": FLOW, "purpose": "fix", "draft_id": draft_id, "operation_kind": data.kind.value, "have": _describe(data), "note": note, "agent_question": agent_question}
    _, messages = afd.open_question(conn, user["tenant_id"], user["salesperson_id"], QuestionKind.FIX_WHAT, subject, [], draft_id=draft_id)
    return {"output": messages}


SHORT_FIELD = {Field.PRIMARY_PASSENGER: "nombre completo", Field.DESTINATION: "destino", Field.DEPARTURE_DATE: "salida", Field.RETURN_DATE: "regreso",
               Field.PRICE: "precio", Field.CURRENCY: "moneda", Field.COMMISSION: "comisión", Field.COMMISSION_CURRENCY: "moneda de la comisión", Field.SUPPLIER: "proveedor", Field.PAYMENT_DUE_DATE: "pago límite", Field.OPERATION_DATE: "fecha de venta"}


def describe_draft(data: OperationData) -> tuple[str, str]:
    """(what it is, what it lacks) in the words of a notice: "la cotización de Julián Rivas", "regreso, precio" ("confirmarla" when only the confirmation is left)."""
    kind = "la venta" if data.kind == Kind.SALE else "la cotización"
    who = data.primary_passenger or data.destination
    absent = ", ".join(SHORT_FIELD[f] for f in missing(data)[:3])
    return (f"{kind} de {who}" if who else f"{kind} que empezaste"), (absent or "confirmarla")


def discard_draft(conn, user: User, draft_id: int, storage=None) -> dict:
    """"Descartar" on a draft's notice: the draft, its open question and its waiting summary are closed, nothing is registered (REG-03). The data is not kept."""
    tenant_id, person = user["tenant_id"], user["salesperson_id"]
    draft = drafts.load_draft(conn, tenant_id, person, draft_id)
    if draft is None:
        return _not_done("ese borrador ya no está vigente.")
    what, _ = describe_draft(draft.data)
    with conn.cursor() as cur:
        cur.execute("UPDATE pending_questions SET status = 'discarded' WHERE tenant_id = %s AND vendedor_id = %s AND draft_id = %s AND status = 'open'", (tenant_id, person, draft_id))
        cur.execute("UPDATE proposals SET status = 'discarded' WHERE tenant_id = %s AND vendedor_id = %s AND draft_id = %s AND status = 'pending'", (tenant_id, person, draft_id))
    conn.commit()
    drafts.release_files(conn, storage, tenant_id, draft_id)
    drafts.close_draft(conn, tenant_id, person, draft_id, "discarded")
    return _say(ResultType.GENERAL_ANSWER, text=f"Descarté {what}. No registré nada.")


def ask_to_discard(conn, user: User, draft_id: int) -> dict:
    """They said, in their own words, to throw away the registration in progress: ask first (two buttons). The words are read by the register agent and may be a misreading («cancela la de Norma» is a sale
    that is already saved), and discarding loses what was gathered, so nothing is discarded before the tap. The draft comes from the code, never from the model's words."""
    draft = drafts.load_draft(conn, user["tenant_id"], user["salesperson_id"], draft_id)
    if draft is None:
        return _not_done("ese registro ya no está vigente.")
    what, _ = describe_draft(draft.data)
    subject = {"flow": FLOW, "purpose": "discard_draft", "draft_id": draft_id, "what": what}
    _, messages = afd.open_question(conn, user["tenant_id"], user["salesperson_id"], QuestionKind.DISCARD_DRAFT, subject, [Option("yes", "Sí, descartar"), Option("no", "No, déjalo")])
    return {"output": messages}


def unclear_step(conn, adapter, user: User, text: str) -> dict | None:
    """A message the router could not place (EXPERIMENT, `REGISTER_AGENT=1`), while the person has registrations in progress: the agent decides ONE thing, whether they ask in their own words to throw one
    away. Found in a real chat (2026-10-05): «Descartar» typed in the middle of a registration got «No estoy seguro»: the buttons of the summary were the only way. Returns the confirmation to say, or None
    (no registration in progress, nothing of the kind, a model failure): the fixed message stays."""
    if not register_agent.enabled():
        return None
    refs = open_draft_refs(conn, user["tenant_id"], user["salesperson_id"])
    if not refs:
        return None
    names = [describe_draft(OperationData(kind=Kind.QUOTE if ref.goal == "quote" else Kind.SALE).with_(primary_passenger=ref.client, destination=ref.destination))[0] for ref in refs]
    try:
        chosen = register_agent.decide_discard(conn, user["tenant_id"], adapter, message=text, drafts=names, salesperson_id=user["salesperson_id"])
    except llm.InvalidOutputError:
        return None
    return ask_to_discard(conn, user, refs[chosen - 1].id) if chosen else None


def resume(conn, user: User, draft_id: int, *, today: date, adapter=None, text: str = "") -> dict:
    """"Sigue lo de Julián" (REG-04): the draft is asked about again from where it was. The data outlives the question (document 06: Lex, Dialogflow CX and Rasa keep the collected
    data apart from the session and restore it on purpose), so the old question is closed and a fresh one is asked: an identical open one would be reused, with its old age."""
    tenant_id, person = user["tenant_id"], user["salesperson_id"]
    draft = drafts.load_draft(conn, tenant_id, person, draft_id)
    if draft is None:
        return _not_done("ese borrador ya no está vigente. Mándame los datos otra vez.")
    with conn.cursor() as cur:
        cur.execute("UPDATE pending_questions SET status = 'discarded' WHERE tenant_id = %s AND vendedor_id = %s AND draft_id = %s AND status = 'open'",
                    (tenant_id, person, draft.id))
    conn.commit()
    absent = [f for f in missing(draft.data, today) if f.value in FIELD_PHRASE][:5]
    if text.strip() and adapter is not None and absent:  # "sigue lo de Ana, regresan el 5 de enero": the data goes INTO this draft, not into a new one
        return _read_into(conn, adapter, user, draft, absent, text, today, say_unread=False)
    return advance(conn, user, draft.id, draft.data, draft.doubts, today=today)


def ask_which_draft(conn, user: User, draft_ids: list[int], text: str = "") -> dict:
    tenant_id, person = user["tenant_id"], user["salesperson_id"]
    found = [d for d in (drafts.load_draft(conn, tenant_id, person, i) for i in draft_ids) if d is not None]
    if not found:
        return _not_done("no tengo borradores abiertos. Mándame los datos de la cotización o la venta.")
    options = []
    for d in found:
        what = "venta" if d.data.kind == Kind.SALE else "cotización"
        absent = ", ".join(SHORT_FIELD[f] for f in missing(d.data)[:3])
        options.append(Option(str(d.id), _describe(d.data) or f"{what.capitalize()} sin cliente", f"falta {absent}" if absent else "lista para confirmar"))
    subject = {"flow": FLOW, "purpose": "which_draft", "text": text[:MAX_CARRIED_TEXT]}  # what came with the reference waits for the choice
    _, messages = afd.open_question(conn, tenant_id, person, QuestionKind.WHICH_DRAFT, subject, options)
    return {"output": messages}


def resume_turn(conn, adapter, user: User, draft_ids: list[int], text: str, *, today: date) -> dict:
    """One draft matches: resume it (with the data that came with it). Several: ask which (never guess), and keep the data for the answer."""
    if len(draft_ids) == 1:
        return resume(conn, user, draft_ids[0], today=today, adapter=adapter, text=text)
    return ask_which_draft(conn, user, draft_ids, text)


def resume_node(state: State, conn, adapter) -> dict:
    """The parent graph's node for the `resume_draft` shortcut. Reading the data can reach a spend limit: said and recorded, like the other nodes."""
    shortcut = state["context"]["shortcut_data"]
    return _guarded(state, lambda: resume_turn(conn, adapter, state["user"], shortcut["draft_ids"], shortcut.get("text") or "", today=local_today(state)))


def ask_chat_kind(conn, user: User, document_id: int, storage) -> dict:
    """The upload page staged a chat for this person and put a tap in their inbox (`chat_upload.stage_chat`): ask whether it is a quote or a sale (document 34 D9). Only THEIR staged chat is asked about."""
    if storage is None or chat_upload.staged_text(conn, storage, user["tenant_id"], user["salesperson_id"], document_id) is None:
        return _not_done(CHAT_GONE)
    subject = {"flow": FLOW, "purpose": "chat_kind", "document_id": document_id}
    _, messages = afd.open_question(conn, user["tenant_id"], user["salesperson_id"], QuestionKind.MATERIAL_KIND, subject, [Option("quote", "Cotización"), Option("sale", "Venta")])
    return {"output": messages}


CHAT_GONE = "esa conversación ya no está disponible. Súbela otra vez (mándame el nombre del archivo y te doy el enlace)."


def _read_uploaded_chat(conn, adapter, user: User, subject: dict, chosen: str, *, today: date, storage) -> dict:
    """The answer to "¿cotización o venta?": the staged chat is read like any text (`register_step`), and it is deleted as soon as it has been read (document 34 D10: an exported chat is never kept). A reading
    that raises (a spent budget) leaves it for the question that is asked again."""
    document_id = int(subject["document_id"])
    text = chat_upload.staged_text(conn, storage, user["tenant_id"], user["salesperson_id"], document_id) if storage is not None else None
    if text is None:
        return _not_done(CHAT_GONE)
    update = register_step(conn, adapter, user, text, [], Kind.SALE if chosen == "sale" else Kind.QUOTE, today=today, turn_key=f"chat-{document_id}", storage=storage, open_links=False)
    drafts.drop_pending(conn, storage, user["tenant_id"], [document_id])
    return update


def answer(conn, adapter, user: User, outcome: AnswerOutcome, *, today: date, storage=None) -> dict:
    """What an answered question of a draft leads to. The value of an option comes from the row WE stored, never from the person's words."""
    tenant_id, person = user["tenant_id"], user["salesperson_id"]
    subject, kind, chosen = outcome.subject, outcome.kind, outcome.answer
    if kind == QuestionKind.DISCARD_DRAFT:   # the value comes from the buttons WE stored
        if chosen["value"] == "yes":
            return discard_draft(conn, user, int(subject["draft_id"]), storage)
        return _say(ResultType.GENERAL_ANSWER, text="Va, lo dejo abierto. Sigo cuando me mandes lo que falta.")
    if kind == QuestionKind.MATERIAL_KIND:
        return _read_uploaded_chat(conn, adapter, user, subject, chosen["value"], today=today, storage=storage)
    if kind == QuestionKind.WHICH_DRAFT:
        return resume(conn, user, int(chosen["value"]), today=today, adapter=adapter, text=subject.get("text") or "")
    if kind == QuestionKind.WHICH_OPERATION and subject.get("purpose") == "convert":
        return start_conversion(conn, adapter, user, int(chosen["value"]), subject.get("text") or "", today=today)
    draft = drafts.load_draft(conn, tenant_id, person, int(subject["draft_id"]))
    if draft is None:
        return _not_done("ese borrador ya no está vigente. Mándame los datos otra vez.")
    data, doubts = draft.data, dict(draft.doubts)

    try:
        if kind == QuestionKind.WAS_SETTLED:   # the value comes from the buttons WE stored
            return advance(conn, user, draft.id, data.with_(paid_in_full=chosen["value"] == "yes"), doubts, today=today)
        if kind == QuestionKind.WHICH_CURRENCY and subject.get("purpose") == "commission_currency":
            return advance(conn, user, draft.id, data.with_(commission_currency=chosen["value"]), doubts, today=today)
        if kind == QuestionKind.WHICH_CURRENCY:
            return advance(conn, user, draft.id, data.with_(currency=chosen["value"]), _without(doubts, "currency"), today=today)
        if kind == QuestionKind.COMPLETE_DRAFT and subject.get("purpose") == "client_match":
            return _answer_client_match(conn, adapter, user, draft, subject, chosen, today)
        if kind == QuestionKind.COMPLETE_DRAFT and subject.get("purpose") == "alternative":
            return _answer_alternative(conn, user, draft, subject, chosen, today)
        if kind == QuestionKind.COMPLETE_DRAFT and subject.get("purpose") == "price_basis":
            return _answer_price_basis(conn, adapter, user, draft, subject, chosen, today, storage)
        if kind == QuestionKind.COMPLETE_DRAFT:
            return _fill_fields(conn, adapter, user, draft, _fields_of(subject), chosen["text"], today, subject.get("agent_question"), storage)
        if kind == QuestionKind.FIX_WHAT:
            return _apply_fix(conn, adapter, user, draft, chosen["text"], today, subject.get("agent_question"), storage)
    except llm.InvalidOutputError:  # the reading failed twice: the same question again, the answer is not lost silently
        return _reopen(conn, user, draft.id, data, kind, subject, "No pude leer eso. Dímelo de otra forma.")
    raise ValueError(f"unexpected question kind for a register draft: {kind}")


def _fields_of(subject: dict) -> list[Field]:
    """The fields a stored question asked about (older rows carry only `field`)."""
    return [Field(name) for name in (subject.get("fields") or [subject["field"]])]


def _reopen(conn, user: User, draft_id: int, data: OperationData, kind: QuestionKind, subject: dict, note: str) -> dict:
    """The question whose answer could not be read, asked again. Only the questions that call a model can end up here."""
    if kind == QuestionKind.FIX_WHAT:
        return _fix_again(conn, user, draft_id, data, note)
    fields = _fields_of(subject)
    return _ask_field(conn, user, draft_id, data, fields[0], note=note, fields=fields)


def answer_turn(state: State, conn, adapter, outcome: AnswerOutcome, storage=None) -> dict:
    """`answer`, for the parent graph: a spend limit is said and recorded, and the question is asked again (its row was closed when the
    answer arrived, so without this the person's answer would simply vanish)."""
    user = state["user"]
    try:
        return answer(conn, adapter, user, outcome, today=local_today(state), storage=storage)
    except (spend.BudgetExceeded, spend.ProviderCapError) as error:
        control = dict(state.get("control") or {})
        control["errors"] = [*control.get("errors", []), f"register: {type(error).__name__}"]
        if outcome.kind == QuestionKind.MATERIAL_KIND:   # the staged chat is still there: the same question again
            return {**ask_chat_kind(conn, user, int(outcome.subject["document_id"]), storage), "control": control}
        draft = drafts.load_draft(conn, user["tenant_id"], user["salesperson_id"], int(outcome.subject["draft_id"]))
        if draft is None or outcome.kind not in (QuestionKind.COMPLETE_DRAFT, QuestionKind.FIX_WHAT):
            return {**_say(ResultType.NOT_AVAILABLE), "control": control}
        update = _reopen(conn, user, draft.id, draft.data, outcome.kind, outcome.subject, "Algo falló de mi lado y no pude leer tu respuesta. ¿Me la repites?")
        return {**update, "control": control}


# --- request 3: convert a quote into a sale (CNV-01 to CNV-03) ---

def _carries_data(text: str) -> bool:
    """Whether the message that asks for the conversion states something worth reading (an amount, a date, a currency): only then does it cost a reading."""
    return any(ch.isdigit() for ch in text) or bool(set(afd.normalize(text).split()) & CURRENCY_WORDS)


def _overlay(conn, adapter, user: User, data: OperationData, text: str, today: date) -> tuple[OperationData, dict, bool]:
    """What the conversion message already states, on top of the quote's data, limited to the SALE's own fields. No context line: "aceptó en 45 mil" does not say it is the
    total (REG-08), so the price is asked again instead of guessed."""
    if not _carries_data(text):
        return data, {}, False
    extraction = read_material(conn, user["tenant_id"], adapter, material=text, kind=Kind.SALE, today=today, salesperson_id=user["salesperson_id"])
    changes = {name: getattr(extraction.data, name) for name in CONVERT_FIELDS if not _empty(getattr(extraction.data, name))}
    if "supplier_name" in changes:
        changes["supplier_id"] = None  # a NEW name is settled against the directory again
    doubts = {DOUBT_KEY[name]: extraction.doubts[DOUBT_KEY[name]] for name in changes if DOUBT_KEY.get(name) in extraction.doubts}
    data = data.with_(**changes)
    if extraction.price_unit_unclear:
        data = data.with_(price=None)
    return data, doubts, extraction.price_unit_unclear


def start_conversion(conn, adapter, user: User, quote_id: int, text: str, *, today: date, turn_key: str | None = None) -> dict:
    """Takes the quote as the data of a sale and asks only for what a sale still lacks (CNV-02). An open conversion of that quote is continued, not duplicated."""
    tenant_id, person = user["tenant_id"], user["salesperson_id"]
    quote = load_quote(conn, tenant_id, quote_id)
    if quote is None:
        return _not_done(QUOTE_NOT_OPEN)
    if not can_convert(quote.owner_id, salesperson_id=person, is_owner=user["role"] == "owner"):
        return _say(ResultType.NO_PERMISSION, who="quien la registró o el dueño de la franquicia")
    existing = drafts.find_open_conversion(conn, tenant_id, person, quote_id)
    base, doubts = (existing.data, dict(existing.doubts)) if existing else (quote.data, {})
    data, stated, price_unclear = _overlay(conn, adapter, user, base, text, today)
    draft = existing or drafts.create_draft(conn, tenant_id, person, data, doubts=stated, model=adapter.model, turn_key=turn_key, operation_id=quote_id)
    return advance(conn, user, draft.id, data, {**doubts, **stated}, today=today, price_unclear=price_unclear)


def ask_which_quote(conn, user: User, quotes, text: str) -> dict:
    options = [Option(str(q.id), q.client, f"{q.destination}{f' · referencia {q.folio_number}' if q.folio_number else ''}{f' · {q.supplier_name}' if q.supplier_name else ''}") for q in quotes]   # the folio and the supplier tell apart the options of one trip
    subject = {"flow": FLOW, "purpose": "convert", "text": text[:MAX_CARRIED_TEXT]}  # what came with the request waits for the choice
    _, messages = afd.open_question(conn, user["tenant_id"], user["salesperson_id"], QuestionKind.WHICH_OPERATION, subject, options)
    return {"output": messages}


def convert_step(conn, adapter, user: User, text: str, reference: str | None, *, today: date, turn_key: str | None = None, focus: tuple[int, str, str] | None = None) -> dict:
    """"Julián aceptó": find the open quote the person means (by the reference the router read, or the whole message), and start converting it. Several: ask which.
    Someone else's quote is said apart (only its owner or the franchise owner converts), never silently skipped. If the message names nobody ("Conviértela en venta", after the bot
    said a quote cannot take a payment) and an open quote is the operation being talked about (`active_operation`, document 20 section 1), it is that one: found in the first real
    use of payments, where the bot itself had just suggested converting it."""
    tenant_id, person = user["tenant_id"], user["salesperson_id"]
    made = drafts.find_by_turn(conn, tenant_id, person, turn_key)
    if made is not None:  # this turn ran before and died: same draft, no second reading
        draft, status = made
        if status != "open":
            return _not_done(QUOTE_NOT_OPEN)
        return advance(conn, user, draft.id, draft.data, draft.doubts, today=today)
    found = find_convertible_quotes(conn, tenant_id, reference or text, text=text, only_person=permissions.only_person(user))
    if not found and focus and load_quote(conn, tenant_id, focus[0]) is not None:   # nothing named, and the one in focus is an open quote
        return with_focus(start_conversion(conn, adapter, user, focus[0], text, today=today, turn_key=turn_key), focus[0])
    if not found:
        return _not_done(NO_OPEN_QUOTE)
    allowed = [q for q in found if can_convert(q.owner_id, salesperson_id=person, is_owner=user["role"] == "owner")]
    if not allowed:
        return _say(ResultType.NO_PERMISSION, who=f"{found[0].owner_name or 'quien la registró'} o el dueño de la franquicia")
    if len(allowed) == 1:
        return with_focus(start_conversion(conn, adapter, user, allowed[0].id, text, today=today, turn_key=turn_key), allowed[0].id)
    return ask_which_quote(conn, user, allowed, text)


# --- the proposal: Confirmar / Corregir / Descartar ---

def _converted(data: dict, *, already: bool) -> dict:
    return _say(ResultType.CONVERTED, folio_number=data["folio_number"], client=data.get("client"), destination=data.get("destination"), already=already, paid=data.get("paid"),
                closed_options=data.get("closed_options") or [], kept_options=data.get("kept_options") or [])


def _done(result: dict, *, already: bool) -> dict:
    """What a confirmed proposal says: a registration or a conversion."""
    if result.get("document_attached"):  # a confirmed file saved into an operation (document 50, step 8b)
        from staff_bot_v2 import documents_flow
        return documents_flow.done(result, already=already)
    if result.get("payment"):  # a confirmed payment or payment correction (document 10): the same confirmation piece, its own wording
        from staff_bot_v2 import payment_flow
        return payment_flow.done(result, already=already)
    if result.get("reminder"):  # a confirmed reminder (document 11)
        from staff_bot_v2 import reminder_flow
        return reminder_flow.done(result, already=already)
    if result.get("supplier_deleted"):  # a confirmed delete of a supplier or a contact (document 12)
        from staff_bot_v2 import supplier_flow
        return supplier_flow.done(result, already=already)
    if result.get("change") or result.get("cancel"):  # a confirmed change or cancellation (document 08)
        from staff_bot_v2 import change_flow
        return change_flow.done(result, already=already)
    said = _converted(result, already=already) if result.get("converted") else _registered(result, already=already)
    return {**said, "active_operation": result["operation_id"]} if result.get("operation_id") else said  # the operation being talked about (document 20, section 1)


def _registered(data: dict, *, already: bool) -> dict:
    return _say(ResultType.REGISTERED, kind=data["kind"], folio_number=data["folio_number"], client=data.get("client"),
                destination=data.get("destination"), departure_date=data.get("departure_date"), return_date=data.get("return_date"),
                already=already, files=data.get("files", 0), paid=data.get("paid"))


CONFLICT_REASON = ("algo cambió mientras confirmabas (por ejemplo, el proveedor ya no está activo). "
                   "Mándame los datos otra vez y lo preparo de nuevo.")
EXPIRED_REASON = "esa propuesta ya venció (dura 24 horas). Mándame los datos otra vez."
GONE_REASON = "esa propuesta ya no está vigente. Dime qué necesitas."


def handle_proposal(conn, user: User, action: str, proposal_id: int, *, today: date, storage=None) -> dict:
    tenant_id, person = user["tenant_id"], user["salesperson_id"]

    if action == "confirm_proposal":  # TRA-04, TRA-05: expired, discarded or already executed is never executed; a second tap gets the first result
        done = confirm.confirm(conn, tenant_id, person, proposal_id, _executor(tenant_id, person, today=today, is_owner=user["role"] == "owner", timezone_name=user.get("timezone"), storage=storage))
        if done.outcome == confirm.Outcome.EXECUTED:
            return _done(done.result, already=False)   # a settled sale already carries its payment (`registration._record_settlement`)
        if done.outcome == confirm.Outcome.ALREADY_EXECUTED:
            return _done(done.result, already=True)
        if done.outcome == confirm.Outcome.EXPIRED:
            return _not_done(EXPIRED_REASON)
        if done.outcome == confirm.Outcome.CONFLICT:
            return _not_done(done.say or CONFLICT_REASON)
        return _not_done(GONE_REASON)  # discarded, replaced by a newer one, or not this person's

    if action == "discard_proposal":  # REG-03: discarding registers nothing
        from staff_bot_v2 import documents_flow, payment_flow
        open_one = confirm.open_proposal(conn, tenant_id, person)
        done = confirm.discard(conn, tenant_id, person, proposal_id)
        if done.outcome == confirm.Outcome.DISCARDED and open_one is not None and open_one.id == proposal_id and open_one.action in payment_flow.ACTIONS:
            payment_flow.drop_proof(conn, storage, tenant_id, open_one)   # a payment's proof that was kept while the summary waited
        if done.outcome == confirm.Outcome.DISCARDED and open_one is not None and open_one.id == proposal_id and open_one.action in documents_flow.ACTIONS:
            documents_flow.drop_pending_document(conn, storage, tenant_id, open_one)   # a file that was waiting for the person's tap goes with the proposal
        if done.outcome == confirm.Outcome.DISCARDED:
            _close_draft_of(conn, tenant_id, person, proposal_id, "discarded", storage=storage)
            return _say(ResultType.GENERAL_ANSWER, text="Listo, la descarté. No registré nada.")
        if done.outcome == confirm.Outcome.ALREADY_EXECUTED:
            return _done(done.result, already=True)
        return _not_done(GONE_REASON)

    if action == "correct_proposal":
        return _correct(conn, user, proposal_id)
    raise ValueError(f"unknown proposal action {action!r}")


def _executor(tenant_id: int, person: int, *, today: date, is_owner: bool, timezone_name: str | None = None, storage=None):
    """The `execute` of the shared confirmation piece: the action of the proposal says which subgraph's write runs (registration and conversion, or a payment)."""
    from staff_bot_v2 import change_flow, documents_flow, payment_flow, reminder_flow, supplier_flow
    register = registration.registration_executor(tenant_id, person, today=today, is_owner=is_owner)
    pay = payment_flow.payment_executor(tenant_id, person)
    change = change_flow.change_executor(tenant_id, person, is_owner=is_owner)
    suppliers = supplier_flow.supplier_executor(tenant_id, person, is_owner=is_owner)
    reminders = reminder_flow.reminder_executor(tenant_id, person, timezone_name=timezone_name or "America/Mexico_City", is_owner=is_owner)

    documents = documents_flow.document_executor(tenant_id, person, storage=storage)

    def execute(conn, proposal):
        if proposal.action in documents_flow.ACTIONS:
            return documents(conn, proposal)
        if proposal.action in payment_flow.ACTIONS:
            return pay(conn, proposal)
        if proposal.action in supplier_flow.ACTIONS:
            return suppliers(conn, proposal)
        if proposal.action in reminder_flow.ACTIONS:
            return reminders(conn, proposal)
        return (change if proposal.action in change_flow.ACTIONS else register)(conn, proposal)
    return execute


def _close_draft_of(conn, tenant_id: int, person: int, proposal_id: int, status: str, *, storage=None) -> None:
    with conn.cursor() as cur:
        cur.execute("SELECT draft_id FROM proposals WHERE id = %s AND tenant_id = %s AND vendedor_id = %s", (proposal_id, tenant_id, person))
        row = cur.fetchone()
    conn.commit()
    if row and row[0] is not None:
        if status == "discarded":
            drafts.release_files(conn, storage, tenant_id, row[0])   # its source files go with it (document 34 D10)
        drafts.close_draft(conn, tenant_id, person, row[0], status)


def _correct(conn, user: User, proposal_id: int) -> dict:
    """`Corregir`: the proposal is set aside (nothing is written) and the person is asked what to change, on the same draft."""
    tenant_id, person = user["tenant_id"], user["salesperson_id"]
    proposal = confirm.open_proposal(conn, tenant_id, person)
    if proposal is None or proposal.id != proposal_id:
        return _not_done(GONE_REASON)
    from staff_bot_v2 import change_flow, documents_flow, payment_flow, reminder_flow, supplier_flow
    if proposal.action in documents_flow.ACTIONS:
        return documents_flow.correct_proposal(conn, user, proposal)
    if proposal.action in reminder_flow.ACTIONS:
        return reminder_flow.correct_proposal(conn, user, proposal)
    if proposal.action in supplier_flow.ACTIONS:
        return supplier_flow.correct_proposal(conn, user, proposal)
    if proposal.action in payment_flow.ACTIONS:
        return payment_flow.correct_proposal(conn, user, proposal)
    if proposal.action in change_flow.ACTIONS:
        return change_flow.correct_proposal(conn, user, proposal)
    data = OperationData.from_dict(proposal.data)
    draft_id = proposal.draft_id
    if draft_id is None or drafts.load_draft(conn, tenant_id, person, draft_id) is None:  # the draft expired meanwhile: rebuilt from what was proposed
        converting = (proposal.before or {}).get("operation_id") if proposal.action == registration.ACTION_CONVERT else None  # a conversion stays a conversion
        draft_id = drafts.create_draft(conn, tenant_id, person, data, operation_id=converting).id
    confirm.discard(conn, tenant_id, person, proposal_id)
    return _fix_again(conn, user, draft_id, data, "Va, la corrijo.")


# --- the graph ---

def make_register(get_conn, adapter: llm.ProviderAdapter, storage=None, base_url: str | None = None):
    from langgraph.graph import END, START, StateGraph

    def _text(state: State) -> str:
        return (state.get("context") or {}).get("queued_text") or state["input"].get("text", "")

    def register(state: State) -> dict:
        request = state["requests"][0]
        return _guarded(state, lambda: register_step(get_conn(), adapter, state["user"], _text(state),
                                                      state["input"].get("files") or [], KIND_OF_REQUEST[request],
                                                      today=local_today(state), turn_key=state["input"].get("sid"), storage=storage, base_url=base_url))

    def convert(state: State) -> dict:
        return _guarded(state, lambda: convert_step(get_conn(), adapter, state["user"], _text(state), state.get("operation_reference"),
                                                    today=local_today(state), turn_key=state["input"].get("sid"), focus=in_focus(get_conn(), state["user"], state)))

    def by_request(state: State) -> str:
        first = (state.get("requests") or [None])[0]
        if first in KIND_OF_REQUEST:
            return "register"
        if first == CONVERT_REQUEST:
            return "convert"
        raise ValueError(f"the register subgraph got request {first!r}; it handles 1, 2 and 3")

    graph = StateGraph(State)
    graph.add_node("register", register)
    graph.add_node("convert", convert)
    graph.add_conditional_edges(START, by_request, ["register", "convert"])
    graph.add_edge("register", END)
    graph.add_edge("convert", END)
    return graph
