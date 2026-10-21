# -*- coding: utf-8 -*-
"""The change and cancel subgraph, wired (document 08, requests 5 and 6): change a field of a sale or quote, and cancel one.

    START --(request 5)--> change : identify -> interpret_change (model) -> validate (code) -> [scope?] -> risky? -> proposal (shared confirmation) | apply and report
       +----(request 6)--> cancel : identify -> check cancellable -> interpret_reason (model) -> [ask the reason] -> payments -> proposal (always) -> cancel

And the way back in: a reply to one of its questions (`answer`), the proposal's buttons (the parent graph's `proposal` node, with `change_executor` and `correct_proposal` here).

DECLARED DECISIONS (each reversible; reasons and practice in document 06, "Built: the change and cancel subgraph"):
- **The two paths stay separate** (document 08; CLAUDE.md rule): the router's request number decides the path, a question's `path` is kept by every continuation (an answer, Corregir), and the
  model's reading never decides it again. Only a reading of "delete" or "reactivate" inside the cancel path changes what is said, never what is done.
- **Money and deadlines ask for confirmation; the rest is applied and reported** (CMB-01), both with the intent in the history first (document 08, decision 3) and the version compared at the write.
  Cancelling ALWAYS asks (CAN-02). The confirmation is the shared piece: a fingerprinted proposal, 24 hours, buttons or a typed yes.
- **Questions are answered from the database, not from a paused graph** (document 05, section 15); what an answer needs rides in the question's `subject`.
- **Steps are functions inside one node** (document 26).
- **Extensions of sheets 9 and 10** (document 20): `interpret_change` also returns the scope and a `relative` flag; `interpret_reason` also reads the intent on the first message (cancel, delete,
  reactivate). So the model understands what is said and the code only protects: no keyword rules.
- **An operation that is already cancelled** is told so in one message that covers both "cancel it again" and "reactivate it": reactivating is the owner's, from the panel (CAN-05). The
  offer to notify the owner is NOT made: there is no notification channel yet (slice 6, Meta templates), and the bot does not offer what it cannot do. "Delete" is explained and the
  reason is asked (CAN-08).
- **Deleting a payment's proof, a client's phone split and other cases** are not here: a phone belongs to the client; a name can be split (CMB-07).

Uses `langgraph` (the graph) and our own adapter for the model (no LangChain).
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal

from staff_bot_v2 import permissions
from staff_bot_v2 import alternatives, cancel_agent, change_agent, confirm, llm, register_agent, spend, wording
from staff_bot_v2.contracts import ResultType, State, User
from staff_bot_v2.focus import in_focus, with_focus
from staff_bot_v2.nodes import ask_for_data as afd
from staff_bot_v2.nodes.ask_for_data import AnswerOutcome, Option, QuestionKind
from staff_bot_v2.nodes.change_tools import (trip_mates, FIELDS, Change, ChangeConflict, OperationForChange, apply_changes, cancel_operation, can_change, is_risky, load_operation, parse_value, settle_year,
                                             move_operation_to_client, payments_of, reactivate_operation, record_cancel_intent, record_intent, record_move_intent, refusal, text_of)
from staff_bot_v2.nodes.interpret_change import ChangeItem, check_items, interpret_change
from staff_bot_v2.nodes.interpret_reason import CheckedReason, interpret_reason
from staff_bot_v2.nodes.find_operation import folio_in
from staff_bot_v2.nodes.payment_tools import find_operations, recent_operations
from staff_bot_v2.nodes.write_operation import candidates_for_move
from staff_bot_v2.summaries import cancel_many_summary, cancel_summary, change_summary, format_date, format_money, move_client_summary, reactivate_summary

FLOW = "change"
CHANGE_REQUEST, CANCEL_REQUEST = 5, 6
ACTION_CHANGE = "change_operation"
ACTION_CANCEL = "cancel_operation"
ACTION_REACTIVATE = "reactivate_operation"
ACTION_MOVE_CLIENT = "move_client"   # an operation saved under one client is attached to ANOTHER existing client (document 06, 2026-10-10)
ACTION_CANCEL_MANY = "cancel_operations"   # several operations closed with ONE confirmation (document 50, step 11)
ACTIONS = (ACTION_CHANGE, ACTION_CANCEL, ACTION_REACTIVATE, ACTION_MOVE_CLIENT, ACTION_CANCEL_MANY)
MAX_CLOSED_TOGETHER = 5
NO_PERMISSION_WHO = "el dueño de esa operación o de la franquicia"
WHAT_CAN_BE_CHANGED = ("Puedo cambiar el precio, la comisión, las fechas, el destino, el hotel, el nombre o el teléfono del cliente, el proveedor, la moneda y otros datos de la operación. "
                       "Dime cuál y el valor nuevo, por ejemplo «el precio es 52,000».")
DELETE_NOTE = "No borro operaciones para que quede el historial. Sí puedo cancelarla con un motivo."
ALREADY_CLOSED = ("esa operación ya está {word}. Reactivarla lo hace el dueño de la franquicia (desde el panel o por aquí); si solo quieres corregir el motivo, dime «el motivo es …».")
ALREADY_CLOSED_FOR_THE_OWNER = ("esa operación ya está {word}. Si quieres que vuelva a estar activa dime «reactívala»; si solo quieres corregir el motivo, dime «el motivo es …».")
NOT_CANCELLED = "esa operación no está {word}, así que no hay nada que reactivar."   # `{word}` is «cancelada» for a sale and «perdida» for a quote


def _result(result_type: ResultType, **data) -> dict:
    return {"type": result_type.value, "data": data}   # not `kind`: results carry a `kind` of their own (sale or quote)


def _say(result_type: ResultType, **data) -> dict:
    return {"result": _result(result_type, **data)}


def _not_done(reason: str, operation_id: int | None = None) -> dict:
    return with_focus(_say(ResultType.NOT_DONE, reason=reason), operation_id)


def _ask(messages, operation_id: int | None = None) -> dict:
    return with_focus({"output": [m.model_dump() if hasattr(m, "model_dump") else m for m in messages]}, operation_id)


def display(key: str, value: object, currency: str) -> str:
    """A value as the person reads it (money with its currency, dates as "20 dic 2026", nothing as "sin dato")."""
    if value is None or value == "":
        return "sin dato"
    kind = FIELDS[key].kind
    if kind == "money":
        return format_money(Decimal(str(value)), currency)
    if kind == "date":
        return format_date(value if isinstance(value, date) else date.fromisoformat(str(value)))
    return str(value)


def _serialize(changes) -> list[dict]:
    return [{"field": c.field, "value": text_of(c.field, c.value)} for c in changes]


def _parse(items: list[dict]) -> list[Change]:
    return [Change(item["field"], parse_value(item["field"], item["value"])) for item in items]


def _what(operation: OperationForChange) -> str:
    return f"{'la venta' if operation.type == 'sale' else 'la cotización'} de {operation.client} a {operation.destination}".strip()


# ---- identifying the operation ----

def _option(match) -> Option:
    kind = "" if match.type == "sale" else " · cotización"
    state = {"active": "", "cancelled": " · cancelada", "lost": " · perdida"}[match.status]   # a sale is cancelled, a quote is lost
    return Option(str(match.id), match.client, f"{match.destination}{f' · referencia {match.folio}' if match.folio else ''}{kind}{state}")


def _ask_which(conn, user: User, matches, text: str, path: str) -> dict:
    subject = {"flow": FLOW, "purpose": f"{path}_op", "text": text}
    _, messages = afd.open_question(conn, user["tenant_id"], user["salesperson_id"], QuestionKind.WHICH_OPERATION, subject, [_option(m) for m in matches])
    return _ask(messages)


def pick_operation(conn, user: User, reference: str | None, focus: tuple[int, str, str] | None, text: str, path: str) -> tuple[int | None, dict | None]:
    """(the operation, None) or (None, what to say). The one the router named (every word must match; the active ones first), else the one being talked about, else the person picks
    among the latest."""
    tenant_id = user["tenant_id"]
    folio = folio_in(reference) or folio_in(text)             # "folio 3" names one operation, even when the router gave no reference (document 36)
    if reference or folio:
        matches = find_operations(conn, tenant_id, reference or "", text=text, only_person=permissions.only_person(user))
        if not matches:
            return None, _say(ResultType.NOT_FOUND, folio=folio)
        active = [m for m in matches if m.status == "active"]
        chosen = matches[0] if len(matches) == 1 else active[0] if len(active) == 1 else matches[0] if not active else None
        return (chosen.id, None) if chosen else (None, _ask_which(conn, user, matches, text, path))
    if focus:
        return focus[0], None
    latest = recent_operations(conn, tenant_id, only_person=permissions.only_person(user))
    return (None, _ask_which(conn, user, latest, text, path)) if latest else (None, _say(ResultType.NOT_FOUND))


# ---- request 5: change ----

def _ask_data(conn, user: User, operation: OperationForChange, text: str, ask: str, lead: str | None = None, *, changes: list[Change] = (), pending: str | None = None,
              rest: tuple = (), scope: str | None = None) -> dict:
    """The question rides with what was already read (`changes`, the valid entries), the field it is about (`pending`), the entries still to ask (`rest`) and the scope: the answer is read alone and
    fills that slot (`change_step`)."""
    subject = {"flow": FLOW, "purpose": "data", "path": "change", "operation_id": operation.id, "text": text, "lead": lead or f"Cambio en {_what(operation)}.", "ask": ask,
               "changes": _serialize(changes), "pending": pending, "rest": list(rest), "scope": scope}
    _, messages = afd.open_question(conn, user["tenant_id"], user["salesperson_id"], QuestionKind.CHANGE_DATA, subject, [], operation_id=operation.id)
    return _ask(messages, operation.id)


def _read(conn, adapter: llm.ProviderAdapter, agent_adapter: llm.ProviderAdapter | None, tenant_id: int, **reading):
    """The reading of a message about a change: `interpret_change`, or the change agent while `CHANGE_AGENT=1` (EXPERIMENT, off by default: document 06). Both return `CheckedChanges`."""
    if change_agent.enabled():
        return change_agent.agent_read(conn, tenant_id, agent_adapter or adapter, **reading)
    return interpret_change(conn, tenant_id, adapter, **reading)


def change_step(conn, adapter: llm.ProviderAdapter, user: User, operation_id: int, text: str, *, today: date, scope: str | None = None, known: list[dict] | None = None,
                asked: dict | None = None, answer: str | None = None, agent_adapter: llm.ProviderAdapter | None = None) -> dict:
    """From an operation and a message to: a proposal, the change applied and reported, a question, or the reason nothing was done.

    A flow that CONTINUES fills slots, it does not read again. `known` are the changes already read (the valid entries of the first reading, or the proposal being corrected): with no `answer`
    (the answer to the scope question) the model is not read at all. With an `answer`, it is read ALONE, shown the question it answers (`asked`: `{"field", "ask", "rest"}` for a value that
    was asked, `{"fix": True}` for a Corregir), and only what it says goes over `known`. Reading the first message and the answer together, as this did before, failed in real chats
    (2026-10-01 and 02: payments and suppliers, the same cause)."""
    tenant_id, person = user["tenant_id"], user["salesperson_id"]
    operation = load_operation(conn, tenant_id, operation_id)
    if operation is None:
        return _say(ResultType.NOT_FOUND)
    if known is None or answer is not None:
        try:
            checked = _read(conn, adapter, agent_adapter, tenant_id, message_text=text if answer is None else answer, operation=operation, today=today, salesperson_id=person,
                            asked=None if answer is None else {k: v for k, v in (asked or {}).items() if k in ("field", "ask", "fix")})
        except llm.InvalidOutputError:
            return _say(ResultType.UNCLEAR)   # never guess a change
        if answer is None:
            if checked.unclear:
                if (moved := _maybe_move_to_client(conn, agent_adapter or adapter, user, operation, text)) is not None:   # the fixed reading found nothing: is it «attach it to the client that already exists»? (register agent, flag on)
                    return moved
                if checked.say:   # the change agent's own words: it is not a change, or it cannot tell which one (nothing is written)
                    return with_focus(_say(ResultType.GENERAL_ANSWER, text=checked.say), operation.id)
                return _not_done(WHAT_CAN_BE_CHANGED, operation.id)
            changes, scope, ask, pending, rest = list(checked.changes), scope or checked.scope, checked.ask, checked.pending, checked.rest
        else:
            changes, scope, ask, pending, rest = _fill(checked, _parse(known or []), asked or {}, text, scope, operation)
            if changes is None:
                return _not_done(WHAT_CAN_BE_CHANGED, operation.id)
        if ask:
            return _ask_data(conn, user, operation, text, ask, changes=changes, pending=pending, rest=rest, scope=scope)
    else:
        changes = _parse(known)
    changes = settle_year(operation, changes, text)
    why = refusal(operation, changes, salesperson_id=person, is_owner=user["role"] == "owner")
    if why:
        return _not_done(why, operation.id)
    if any(c.field == "client_name" for c in changes) and operation.other_operations and scope is None:   # CMB-07
        subject = {"flow": FLOW, "purpose": "scope", "path": "change", "operation_id": operation.id, "text": text, "changes": _serialize(changes), "client": operation.client}
        options = [Option("operation", "Solo esta operación"), Option("client", f"Todas las de {operation.client}"[:60])]
        _, messages = afd.open_question(conn, tenant_id, person, QuestionKind.WHICH_SCOPE, subject, options, operation_id=operation.id)
        return _ask(messages, operation.id)
    if is_risky(operation, changes):
        return _propose_change(conn, user, operation, changes, scope, text)
    record_intent(conn, tenant_id, person, operation.id, changes)
    try:
        written = apply_changes(conn, tenant_id, person, user["role"] == "owner", operation_id=operation.id, changes=changes, scope=scope, version_read=operation.version)
    except ChangeConflict as error:
        return _not_done(f"{error}. Dime otra vez el cambio.", operation.id)
    return done(_changed_data(written), already=False)


def write_changes(conn, user: User, operation: OperationForChange, changes: list[Change], *, text: str, confirm_first: bool = False) -> dict:
    """CHANGES ALREADY KNOWN (a code step read them, no model: the shared contact card, `contact_flow`) to the same ending as `change_step`: refused by CMB-05, proposed when they are risky or `confirm_first`
    (the usual Confirmar / Corregir / Descartar), else written with its intent first and the version compared, and said. It skips the scope question of a rename (CMB-07): these callers never rename."""
    tenant_id, person = user["tenant_id"], user["salesperson_id"]
    why = refusal(operation, changes, salesperson_id=person, is_owner=user["role"] == "owner")
    if why:
        return _not_done(why, operation.id)
    if confirm_first or is_risky(operation, changes):
        return _propose_change(conn, user, operation, changes, None, text)
    record_intent(conn, tenant_id, person, operation.id, changes)
    try:
        written = apply_changes(conn, tenant_id, person, user["role"] == "owner", operation_id=operation.id, changes=changes, scope=None, version_read=operation.version)
    except ChangeConflict as error:
        return _not_done(f"{error}.", operation.id)
    return done(_changed_data(written), already=False)


def _fill(checked, base: list[Change], asked: dict, text: str, scope: str | None, operation: OperationForChange):
    """(the changes, the scope, what is still asked, its field, the entries still to ask), from the reading of an ANSWER and what was already read; the changes are None when the answer says
    nothing usable. A value asked is filled only in the field the question was about; a correction replaces the fields it says and keeps the others; the entries that were waiting to be asked
    are checked against the ORIGINAL message and asked one at a time."""
    scope = scope or checked.scope
    if asked.get("fix"):
        if checked.unclear and not checked.changes and not checked.ask:
            return None, scope, None, None, ()
        by_field = {c.field: c for c in base}
        by_field.update({c.field: c for c in checked.changes})
        return list(by_field.values()), scope, checked.ask, checked.pending, checked.rest
    field = asked.get("field")
    new = [c for c in checked.changes if c.field == field]
    if not new:   # the answer did not give the value asked (or gave one for another field): the same question, with what was already read kept
        return base, scope, checked.ask if checked.pending == field and checked.ask else asked.get("ask") or "No me quedó claro. ¿Me lo dices otra vez?", field, tuple(asked.get("rest") or ())
    changes = [*[c for c in base if c.field != field], *new]
    if asked.get("rest"):
        later = check_items([ChangeItem(**raw) for raw in asked["rest"]], text)
        return [*changes, *later.changes], scope, later.ask, later.pending, later.rest
    return changes, scope, None, None, ()


def _changed_data(written) -> dict:
    return {"change": True, "operation_id": written.operation_id, "kind": written.type, "client": written.client, "destination": written.destination, "folio": written.folio,
            "changes": [{"label": FIELDS[a.field].label, "before": display(a.field, a.before, written.currency), "after": display(a.field, a.after, written.currency)} for a in written.applied]}


def _propose_change(conn, user: User, operation: OperationForChange, changes: list[Change], scope: str | None, text: str) -> dict:
    tenant_id, person = user["tenant_id"], user["salesperson_id"]
    data = {"operation_id": operation.id, "changes": _serialize(changes), "scope": scope, "source_text": text[-500:]}
    proposal = confirm.create_proposal(conn, tenant_id, person, ACTION_CHANGE, data, version_read=operation.version, before={"operation_id": operation.id, "version": operation.version})
    record_intent(conn, tenant_id, person, operation.id, changes, proposal.id)
    rows = [(FIELDS[c.field].label, display(c.field, operation.values.get(c.field), operation.currency), display(c.field, c.value, operation.currency)) for c in changes]
    note = None
    if any(c.field == "client_name" for c in changes) and operation.other_operations:
        note = ("Solo en esta operación: las demás del cliente conservan el nombre actual." if scope == "operation" else "Se cambia en todas las operaciones de ese cliente.")
    summary = change_summary(kind=operation.type, client=operation.client, destination=operation.destination, folio=operation.folio, rows=rows, scope_note=note)
    return _ask(confirm.proposal_messages(proposal.id, summary), operation.id)


# ---- request 6: cancel ----

def _ask_reason(conn, user: User, operation: OperationForChange, text: str, note: str | None = None, *, trip: bool = False) -> dict:
    subject = {"flow": FLOW, "purpose": "reason", "path": "cancel", "operation_id": operation.id, "text": text, "what": _what(operation), "note": note, **({"trip": True} if trip else {})}
    _, messages = afd.open_question(conn, user["tenant_id"], user["salesperson_id"], QuestionKind.CLOSURE_REASON, subject, [], operation_id=operation.id)
    return _ask(messages, operation.id)


def cancel_step(conn, adapter: llm.ProviderAdapter, user: User, operation_id: int, text: str, *, asked: bool = False, note: str | None = None,
                agent_adapter: llm.ProviderAdapter | None = None, trip: bool = False) -> dict:
    """From an operation and a message to: the confirmation of the cancellation, the question of why, or the reason nothing was done. `asked`: the text is the answer to "why?"."""
    tenant_id, person = user["tenant_id"], user["salesperson_id"]
    operation = load_operation(conn, tenant_id, operation_id)
    if operation is None:
        return _say(ResultType.NOT_FOUND)
    if not can_change(operation.owner_id, salesperson_id=person, is_owner=user["role"] == "owner"):
        return _say(ResultType.NO_PERMISSION, who=NO_PERMISSION_WHO)
    if not operation.open:
        if user["role"] != "owner":
            return _not_done(ALREADY_CLOSED.format(word=wording.closed_word(operation.type)), operation.id)   # no reading needed: one message covers cancelling again and reactivating
        try:
            wants = interpret_reason(conn, tenant_id, adapter, message_text=text, asked=False, salesperson_id=person).intent == "reactivate"   # the owner may: the model says whether they want it
        except llm.InvalidOutputError:
            wants = False
        return _propose_reactivate(conn, user, operation, text) if wants else _not_done(ALREADY_CLOSED_FOR_THE_OWNER.format(word=wording.closed_word(operation.type)), operation.id)
    agent_read = None
    try:
        if cancel_agent.enabled():   # EXPERIMENT (CANCEL_AGENT, document 08): the agent reads, and may ask or reply in its own words
            agent_read = cancel_agent.agent_read(conn, tenant_id, agent_adapter or adapter, message_text=text, asked=asked, salesperson_id=person)
            if agent_read.reason is None and not agent_read.ask and not agent_read.say:
                return _ask_reason(conn, user, operation, text, "No me quedó claro.", trip=trip)
            reading = agent_read.reason or CheckedReason("other")
        else:
            reading = interpret_reason(conn, tenant_id, adapter, message_text=text, asked=asked, salesperson_id=person)
    except llm.InvalidOutputError:
        return _ask_reason(conn, user, operation, text, "No me quedó claro.", trip=trip)   # a model failure never loses the cancellation: the list is shown again
    if agent_read is not None and agent_read.say:   # its own words: nothing is cancelled; in the middle of the question of why they go in front of the list
        return _ask_reason(conn, user, operation, text, agent_read.say, trip=trip) if asked else with_focus(_say(ResultType.GENERAL_ANSWER, text=agent_read.say), operation.id)
    if agent_read is not None and agent_read.ask:   # its question in front of the same numbered list
        return _ask_reason(conn, user, operation, text, agent_read.ask, trip=trip)
    if reading.intent == "reactivate":
        return _not_done(NOT_CANCELLED.format(word=wording.closed_word(operation.type)), operation.id)
    if reading.intent == "delete":
        note = f"{note + ' ' if note else ''}{DELETE_NOTE}"
    if reading.reason is None:
        if reading.overruled:
            note = f"{note + ' ' if note else ''}¿Fue un error de captura? Dime «error de captura» si es eso, o elige otro motivo."
        return _ask_reason(conn, user, operation, text, note, trip=trip)
    return (_propose_cancel_trip if trip else _propose_cancel)(conn, user, operation, reading.reason, reading.detail, text)


def start_cancel(conn, user: User, operation_id: int, *, trip: bool = False) -> dict:
    """"Cancelar venta" on an overdue-payment notice (document 17): no model, the button says the intent. The same checks as `cancel_step`, then the reason is asked and the usual confirmation follows.
    `trip`: the tap of «Se cayó» or «Sí, cerrarla» on a quote's follow-up, which is about the TRIP (document 17, «A trip is followed once»): the closing then covers its other open options."""
    operation = load_operation(conn, user["tenant_id"], operation_id)
    if operation is None:
        return _say(ResultType.NOT_FOUND)
    if not can_change(operation.owner_id, salesperson_id=user["salesperson_id"], is_owner=user["role"] == "owner"):
        return _say(ResultType.NO_PERMISSION, who=NO_PERMISSION_WHO)
    if not operation.open:
        return _not_done(ALREADY_CLOSED.format(word=wording.closed_word(operation.type)), operation.id)
    return _ask_reason(conn, user, operation, "", trip=trip)


def _maybe_move_to_client(conn, adapter: llm.ProviderAdapter, user: User, operation: OperationForChange, text: str) -> dict | None:
    """«Adjúntala al cliente que ya existe»: the message the fixed reading could not use is read by the register agent against the clients that could be the one (`candidates_for_move`, built from the database and limited to
    what this person may see), and a clear request becomes a proposal to move the operation, confirmed like every change. None when the flag is off, there is nobody to move it to, or it is not that: the caller keeps
    its fixed note. A model failure is None too. A question of the agent is said as plain text and the operation stays in focus, so the answer finds it again."""
    if not register_agent.enabled() or not operation.open:
        return None
    if not can_change(operation.owner_id, salesperson_id=user["salesperson_id"], is_owner=user["role"] == "owner"):
        return None
    candidates = candidates_for_move(conn, user["tenant_id"], text, operation.client_id, operation.client, only_person=permissions.only_person(user))
    if not candidates:
        return None
    try:
        decision = register_agent.decide_move(conn, user["tenant_id"], adapter, message=text, operation=f"{'sale' if operation.type == 'sale' else 'quote'} of «{operation.client}» to {operation.destination} (folio {operation.folio})",
                                              candidates=candidates, salesperson_id=user["salesperson_id"])
    except llm.InvalidOutputError:
        return None
    if decision is None:
        return None
    if decision.kind == "ask":
        return with_focus(_say(ResultType.GENERAL_ANSWER, text=decision.text), operation.id)
    return _propose_move(conn, user, operation, decision.client_id, decision.name, decision.operations, text)


def _propose_move(conn, user: User, operation: OperationForChange, client_id: int, client_name: str, client_operations: int, text: str) -> dict:
    tenant_id, person = user["tenant_id"], user["salesperson_id"]
    mates = [m for m in trip_mates(conn, tenant_id, operation.id)]   # the other options of the trip move with it
    if any(not can_change(owner, salesperson_id=person, is_owner=user["role"] == "owner") for _id, _folio, owner, _client, _name in mates):
        return _not_done("ese viaje tiene otras opciones de otra persona: solo el dueño de la franquicia puede pasarlo completo.", operation.id)
    data = {"operation_id": operation.id, "client_id": client_id, "client": client_name, "source_text": text[-500:]}
    proposal = confirm.create_proposal(conn, tenant_id, person, ACTION_MOVE_CLIENT, data, version_read=operation.version,
                                       before={"operation_id": operation.id, "version": operation.version, "client_id": operation.client_id, "client": operation.client})
    record_move_intent(conn, tenant_id, person, operation.id, client_name, proposal.id)
    staying_with_old = operation.other_operations - sum(1 for m in mates if m[3] == operation.client_id)   # what the client it leaves keeps once the trip's other options go too
    summary = move_client_summary(kind=operation.type, client=operation.client, destination=operation.destination, folio=operation.folio, to_client=client_name, to_operations=client_operations,
                                  alone=staying_with_old == 0, with_options=[m[1] for m in mates if m[3] != client_id])
    return _ask(confirm.proposal_messages(proposal.id, summary), operation.id)


def _propose_reactivate(conn, user: User, operation: OperationForChange, text: str) -> dict:
    tenant_id, person = user["tenant_id"], user["salesperson_id"]
    reason = operation.values.get("closure_reason")
    data = {"operation_id": operation.id, "source_text": text[-500:]}
    proposal = confirm.create_proposal(conn, tenant_id, person, ACTION_REACTIVATE, data, version_read=operation.version,
                                       before={"operation_id": operation.id, "version": operation.version, "status": operation.status, "reason": reason})
    summary = reactivate_summary(kind=operation.type, client=operation.client, destination=operation.destination, folio=operation.folio, previous_status=operation.status, reason=reason)
    return _ask(confirm.proposal_messages(proposal.id, summary), operation.id)


def _propose_cancel(conn, user: User, operation: OperationForChange, reason: str, detail: str | None, text: str) -> dict:
    tenant_id, person = user["tenant_id"], user["salesperson_id"]
    paid = payments_of(conn, tenant_id, operation.id)
    data = {"operation_id": operation.id, "reason": reason, "detail": detail, "source_text": text[-500:]}
    proposal = confirm.create_proposal(conn, tenant_id, person, ACTION_CANCEL, data, version_read=operation.version, before={"operation_id": operation.id, "version": operation.version})
    record_cancel_intent(conn, tenant_id, person, operation.id, reason, proposal.id)
    mention = (f"Tiene {paid.count} abono{'s' if paid.count != 1 else ''} por {format_money(paid.total, operation.currency)}: los dejo registrados, no calculo reembolsos." if paid.count else None)
    summary = cancel_summary(kind=operation.type, client=operation.client, destination=operation.destination, folio=operation.folio, reason=reason, payments=mention, detail=detail)
    return _ask(confirm.proposal_messages(proposal.id, summary), operation.id)


def _propose_cancel_trip(conn, user: User, operation: OperationForChange, reason: str, detail: str | None, text: str) -> dict:
    """The closing of a TRIP (document 17, step 11): a quote's follow-up asks about the trip and the group counts once, so «Se cayó» closes the other open options this person may close, with ONE confirmation. The
    ones that belong to somebody else (and this person is not the franchise owner) stay open and their owner is asked on their own, as before. One option, or a sale: the single closing."""
    tenant_id, person, is_owner = user["tenant_id"], user["salesperson_id"], user["role"] == "owner"
    group = [operation]
    if operation.type == "quote":
        for option_id, _folio, owner in alternatives.open_options(conn, tenant_id, operation.id):
            sibling = load_operation(conn, tenant_id, option_id) if can_change(owner, salesperson_id=person, is_owner=is_owner) else None
            if sibling is not None and sibling.open:
                group.append(sibling)
    if len(group) == 1:
        return _propose_cancel(conn, user, operation, reason, detail, text)
    return _propose_cancel_many(conn, user, sorted(group, key=lambda o: o.id)[:MAX_CLOSED_TOGETHER], reason, detail, text, same_trip=True)


def _propose_cancel_many(conn, user: User, operations: list[OperationForChange], reason: str, detail: str | None, text: str, *, same_trip: bool = False) -> dict:
    """ONE proposal that closes several operations (document 50, step 11). The system keeps one open proposal per person, so a second `_propose_cancel` in the same turn REPLACED the first and
    the agent said two were closed when one was (found 2026-10-20 in a real chat). Each operation keeps its own version for the optimistic lock; all are closed in one transaction or none."""
    tenant_id, person = user["tenant_id"], user["salesperson_id"]
    items = [{"operation_id": o.id, "version": o.version, "folio": o.folio} for o in operations]
    data = {"items": items, "reason": reason, "detail": detail, "source_text": text[-500:]}
    proposal = confirm.create_proposal(conn, tenant_id, person, ACTION_CANCEL_MANY, data, before={"items": items})
    rows = []
    for o in operations:
        record_cancel_intent(conn, tenant_id, person, o.id, reason, proposal.id)
        paid = payments_of(conn, tenant_id, o.id)
        rows.append((o.type, o.client, o.destination, o.folio,
                     (f"Tiene {paid.count} abono{'s' if paid.count != 1 else ''} por {format_money(paid.total, o.currency)}: los dejo registrados, no calculo reembolsos." if paid.count else None)))
    return _ask(confirm.proposal_messages(proposal.id, cancel_many_summary(rows=rows, reason=reason, detail=detail, same_trip=same_trip)), operations[0].id)


# ---- the confirmation ----

def change_executor(tenant_id: int, salesperson_id: int, *, is_owner: bool):
    """The `execute` for `confirm.confirm`, for the two actions: writes WITHOUT committing (`confirm` commits together with marking the proposal executed)."""
    def execute(conn, proposal: confirm.Proposal) -> dict:
        data = proposal.data
        try:
            if proposal.action == ACTION_REACTIVATE:
                back = reactivate_operation(conn, tenant_id, salesperson_id, is_owner, operation_id=int(data["operation_id"]), version_read=proposal.version_read, proposal_id=proposal.id,
                                            commit=False)
                was = {"cancelled": "cancelada", "lost": "perdida"}.get(back.previous_status, back.previous_status)
                return {"change": True, "operation_id": back.operation_id, "kind": back.type, "client": back.client, "destination": back.destination, "folio": back.folio,
                        "changes": [{"label": "el estado", "before": was, "after": "activa"}]}   # said as a change of state: no new wording
            if proposal.action == ACTION_MOVE_CLIENT:
                moved = move_operation_to_client(conn, tenant_id, salesperson_id, is_owner, operation_id=int(data["operation_id"]), client_id=int(data["client_id"]),
                                                 version_read=proposal.version_read, proposal_id=proposal.id, commit=False)
                return {"change": True, "operation_id": moved.operation_id, "kind": moved.type, "client": moved.client_after, "destination": moved.destination, "folio": moved.folio, "also_moved": list(moved.also_moved),
                        "changes": [{"label": "el cliente", "before": moved.client_before, "after": moved.client_after}]}   # said as a change of a data: no new wording
            if proposal.action == ACTION_CANCEL_MANY:
                closed = []
                for item in data["items"]:
                    try:
                        closed.append(cancel_operation(conn, tenant_id, salesperson_id, is_owner, operation_id=int(item["operation_id"]), reason=data["reason"], detail=data.get("detail"),
                                                       version_read=item["version"], proposal_id=proposal.id, commit=False))
                    except ChangeConflict as error:   # all or none: the first failure rolls back the ones already closed in this transaction, and the person is told which one
                        raise ChangeConflict(f"En la referencia {item.get('folio') or item['operation_id']}: {error}. No cerré ninguna de las {len(data['items'])}") from error
                return {"cancel": True, "operation_id": closed[0].operation_id, "reason": data["reason"],
                        "items": [{"kind": c.type, "client": c.client, "destination": c.destination, "folio": c.folio, "payments_count": c.payments.count, "payments_total": str(c.payments.total),
                                   "currency": c.currency} for c in closed]}
            if proposal.action == ACTION_CANCEL:
                cancelled = cancel_operation(conn, tenant_id, salesperson_id, is_owner, operation_id=int(data["operation_id"]), reason=data["reason"], detail=data.get("detail"),
                                             version_read=proposal.version_read, proposal_id=proposal.id, commit=False)
                return {"cancel": True, "operation_id": cancelled.operation_id, "kind": cancelled.type, "client": cancelled.client, "destination": cancelled.destination,
                        "reason": cancelled.reason, "payments_count": cancelled.payments.count, "payments_total": str(cancelled.payments.total), "currency": cancelled.currency}
            written = apply_changes(conn, tenant_id, salesperson_id, is_owner, operation_id=int(data["operation_id"]), changes=_parse(data["changes"]), scope=data.get("scope"),
                                    version_read=proposal.version_read, proposal_id=proposal.id, commit=False)
        except ChangeConflict as error:
            raise confirm.ConflictError(str(error), say=f"{error}. Dime otra vez lo que necesitas y lo preparo de nuevo.") from error
        return _changed_data(written)
    return execute


def done(result: dict, *, already: bool) -> dict:
    """What a confirmed (or directly applied) proposal says."""
    if result.get("cancel") and result.get("items"):
        return with_focus(_say(ResultType.CANCELLED, already=already, items=result["items"], reason=result["reason"]), result.get("operation_id"))
    if result.get("cancel"):
        fields = {k: result[k] for k in ("kind", "client", "destination", "reason", "payments_count", "payments_total", "currency")}
        return with_focus(_say(ResultType.CANCELLED, already=already, **fields), result.get("operation_id"))
    fields = {k: result[k] for k in ("kind", "client", "destination", "changes")}
    if result.get("also_moved"):
        fields["also_moved"] = result["also_moved"]
    return with_focus(_say(ResultType.CHANGED, already=already, **fields), result.get("operation_id"))


def correct_proposal(conn, user: User, proposal: confirm.Proposal) -> dict:
    """`Corregir`: the proposal is set aside (nothing is written) and the person is asked what is wrong, KEEPING the path: a cancellation asks the reason again, a change asks what to fix."""
    tenant_id, person = user["tenant_id"], user["salesperson_id"]
    confirm.discard(conn, tenant_id, person, proposal.id)
    if proposal.action == ACTION_CANCEL_MANY:   # nothing in a group closing can be corrected one by one: it is set aside and nothing is written (a declared simplification, document 50)
        return with_focus(_say(ResultType.GENERAL_ANSWER, text="Va, no las cierro. Dime cuáles quieres cerrar y el motivo, y lo preparo de nuevo."), proposal.data["items"][0]["operation_id"])
    operation_id = int(proposal.data["operation_id"])
    text = proposal.data.get("source_text", "")
    if proposal.action == ACTION_REACTIVATE:   # nothing in a reactivation can be corrected: it is set aside and nothing is written
        return _say(ResultType.GENERAL_ANSWER, text="Va, no la reactivo. Si quieres otra cosa dime qué necesitas.")
    if proposal.action == ACTION_MOVE_CLIENT:   # nothing in a move can be corrected: it is set aside and nothing is written
        return with_focus(_say(ResultType.GENERAL_ANSWER, text="Va, no la paso. Si quieres otra cosa dime qué necesitas."), operation_id)
    if proposal.action == ACTION_CANCEL:
        operation = load_operation(conn, tenant_id, operation_id)
        if operation is None:
            return _say(ResultType.NOT_FOUND)
        return _ask_reason(conn, user, operation, text, "Va, la corrijo.")
    subject = {"flow": FLOW, "purpose": "fix", "path": "change", "operation_id": operation_id, "text": text, "note": "Va, la corrijo.", "changes": proposal.data["changes"],
               "scope": proposal.data.get("scope")}
    _, messages = afd.open_question(conn, tenant_id, person, QuestionKind.FIX_WHAT, subject, [], operation_id=operation_id)
    return _ask(messages, operation_id)


# ---- the way back in: an answered question ----

def answer(conn, adapter: llm.ProviderAdapter, user: User, outcome: AnswerOutcome, *, today: date, agent_adapter: llm.ProviderAdapter | None = None) -> dict:
    """What an answered question leads to. A chosen id or scope comes from the options WE stored, never from the person's words; a typed answer is read together with the original message,
    in the path the question belongs to."""
    subject, chosen = outcome.subject, outcome.answer
    purpose = subject.get("purpose")
    if purpose == "change_op":
        return change_step(conn, adapter, user, int(chosen["value"]), subject["text"], today=today, agent_adapter=agent_adapter)
    if purpose == "cancel_op":
        return cancel_step(conn, adapter, user, int(chosen["value"]), subject["text"], agent_adapter=agent_adapter)
    if purpose in ("data", "fix"):   # the answer is read alone and fills the slots of what was already read: nothing is joined and read again
        if "changes" not in subject:   # a question stored before this existed (it lives 7 days): it cannot be continued, it is asked again
            return _not_done("esa pregunta ya no está vigente. Dime otra vez qué quieres cambiar.", int(subject["operation_id"]))
        asked = {"fix": True} if purpose == "fix" else {"field": subject.get("pending"), "ask": subject.get("ask"), "rest": subject.get("rest")}
        return change_step(conn, adapter, user, int(subject["operation_id"]), subject["text"], today=today, scope=subject.get("scope"), known=subject["changes"], asked=asked,
                           answer=chosen["text"], agent_adapter=agent_adapter)
    if purpose == "scope":
        return change_step(conn, adapter, user, int(subject["operation_id"]), subject["text"], today=today, scope=chosen["value"], known=subject["changes"], agent_adapter=agent_adapter)
    if purpose == "reason":
        return cancel_step(conn, adapter, user, int(subject["operation_id"]), chosen["text"], asked=True, note=None, agent_adapter=agent_adapter, trip=bool(subject.get("trip")))
    raise ValueError(f"a {FLOW} question with no known purpose: {subject}")


# ---- the graph ----

def make_change(get_conn, adapter: llm.ProviderAdapter, agent_adapter: llm.ProviderAdapter | None = None):
    """The (uncompiled) `StateGraph` of the subgraph. The connection is never in the state."""
    from langgraph.graph import END, START, StateGraph

    from staff_bot_v2.register_flow import local_today

    def _text(state: State) -> str:
        return (state.get("context") or {}).get("queued_text") or state["input"].get("text", "")

    def _guarded(state: State, run) -> dict:
        try:
            return run()
        except (spend.BudgetExceeded, spend.ProviderCapError) as error:
            control = dict(state.get("control") or {})
            control["errors"] = [*control.get("errors", []), f"change: {type(error).__name__}"]
            return {**_say(ResultType.NOT_AVAILABLE), "control": control}

    def run(path: str, state: State) -> dict:
        user, text = state["user"], _text(state)

        def go() -> dict:
            conn = get_conn()
            operation_id, said = pick_operation(conn, user, state.get("operation_reference"), in_focus(conn, user, state), text, path)
            if operation_id is None:
                return said
            if path == "change":
                return change_step(conn, adapter, user, operation_id, text, today=local_today(state), agent_adapter=agent_adapter)
            return cancel_step(conn, adapter, user, operation_id, text, agent_adapter=agent_adapter)
        return _guarded(state, go)

    def by_request(state: State) -> str:
        first = (state.get("requests") or [None])[0]
        if first == CHANGE_REQUEST:
            return "change"
        if first == CANCEL_REQUEST:
            return "cancel"
        raise ValueError(f"the change subgraph got request {first!r}; it handles {CHANGE_REQUEST} and {CANCEL_REQUEST}")

    graph = StateGraph(State)
    graph.add_node("change", lambda state: run("change", state))
    graph.add_node("cancel", lambda state: run("cancel", state))
    graph.add_conditional_edges(START, by_request, ["change", "cancel"])
    graph.add_edge("change", END)
    graph.add_edge("cancel", END)
    return graph


__all__ = ["ACTIONS", "FLOW", "answer", "change_executor", "correct_proposal", "done", "make_change", "start_cancel", "write_changes"]
