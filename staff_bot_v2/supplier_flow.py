# -*- coding: utf-8 -*-
"""The suppliers subgraph, wired (document 12, request 11): add a supplier or its contact people, change them, delete them. Looking the directory up is NOT here: it is request 4
(`look_up_supplier`, document 05, section 14, decision 7).

    START --> suppliers : read (model) -> action? -> [permission] -> add | change | delete
        add    : name? -> contacts complete? -> same supplier? (exact / similar / none) -> create or add the contacts            (no confirmation: decision 8)
        change : supplier? -> what? -> rename or change a contact's name, phone, email                                         (owner only, applied and reported)
        delete : supplier? -> supplier or contact? -> proposal (how many operations mention it) -> soft delete                (owner only, ALWAYS confirmed)

And the way back in: a reply to one of its questions (`answer`), the proposal's buttons (the parent graph's `proposal` node, with `supplier_executor` and `correct_proposal` here).

DECLARED DECISIONS (each reversible; reasons and practice in document 06, "Built: the suppliers subgraph"):
- **Add never asks for confirmation except for a similar name** (document 12, decision 8, as designed): an identical name says it exists and offers the contact; a similar one asks whether it is
  the same; none creates it. Uniqueness is the database's partial index.
- **Change and delete are the franchise owner's** (rule 6), checked before anything is asked. Whoever else is told it is the owner's; the OFFER to notify the owner is NOT made (there is no
  notification channel yet: slice 6), the same limit as the change and cancel subgraph.
- **Change is applied and reported, delete is confirmed** (decision 8): the confirmation says how many operations mention it and that they keep the names (rule 5).
- **The path is kept**: the reading decides the action on the first message; every continuation (the answer to a question) keeps it, and the model's reading of the combined text never
  decides it again (CLAUDE.md, "caminos del subgrafo").
- **A similar supplier is never taken silently for a change or a delete** (it would rename or delete the wrong one): the person chooses among the candidates, or says none.
- **Steps are functions inside one node** (document 26). Questions live in Postgres rows, not interrupts (document 05, section 15).
- The initial load (rule 7) and offering to add from a sale (rule 8, `REG-13`) are not here: see document 06.

Uses `langgraph` (the graph) and our own adapter for the model (no LangChain).
"""
from __future__ import annotations

import dataclasses

from staff_bot_v2 import confirm, llm, spend
from staff_bot_v2.contracts import ResultType, State, User
from staff_bot_v2.nodes import ask_for_data as afd
from staff_bot_v2.nodes.ask_for_data import AnswerOutcome, Option, QuestionKind
from staff_bot_v2.nodes.interpret_supplier import ContactIntent, SupplierIntent, interpret_supplier
from staff_bot_v2.nodes.resolve_supplier import Outcome, resolve_supplier
from staff_bot_v2.nodes.supplier_tools import (ContactRow, NewContact, Saved, SupplierConflict, SupplierRow, add_contacts, change_contact, create_supplier, delete_supplier, find_contacts,
                                               load_supplier, rename_supplier, usage_count)
from staff_bot_v2.summaries import supplier_delete_summary

FLOW = "suppliers"
REQUEST = 11
ACTION_DELETE = "delete_supplier"
ACTIONS = (ACTION_DELETE,)
NO_PERMISSION_WHO = "el dueño de la franquicia"
WHAT_I_DO = ("no entendí qué hacer con el directorio. Puedo agregar un proveedor o un contacto, cambiar sus datos o borrarlos. Dime cuál y los datos, por ejemplo «agrega a Mayoreo Sol, contacto Pedro 55 1234 5678».")
GONE = "ese proveedor ya no está en el directorio."
MAX_NAME_ANSWER = 120
FIELD_LABEL = {"name": "el nombre", "phone": "el teléfono", "email": "el correo"}


def _result(result_type: ResultType, **data) -> dict:
    return {"type": result_type.value, "data": data}


def _say(result_type: ResultType, **data) -> dict:
    return {"result": _result(result_type, **data)}


def _not_done(reason: str) -> dict:
    return _say(ResultType.NOT_DONE, reason=reason)


def _ask(messages) -> dict:
    return {"output": [m.model_dump() if hasattr(m, "model_dump") else m for m in messages]}


# ---- questions ----

def _ask_data(conn, user: User, path: str, text: str, lead: str, ask: str, *, supplier_id: int | None = None, intent: SupplierIntent | None = None, asks_name: bool = False) -> dict:
    """`asks_name`: the question is "which supplier?", so the answer IS the name: the first reading rides in the question and the answer fills the name, with no second reading (the
    combined text "borra los 2 proveedores. Zeta Uno" was read with no name, and the same question came back)."""
    subject = {"flow": FLOW, "purpose": "data", "path": path, "text": text, "lead": lead, "ask": ask, "supplier_id": supplier_id,
               "asks": "supplier_name" if asks_name else None, "intent": intent.to_row() if intent else None}
    _, messages = afd.open_question(conn, user["tenant_id"], user["salesperson_id"], QuestionKind.SUPPLIER_DATA, subject, [])
    return _ask(messages)


def _ask_which_supplier(conn, user: User, path: str, intent: SupplierIntent, text: str, candidates, *, ask: str, new_option: bool) -> dict:
    options = [Option(str(c.id), c.name) for c in candidates]
    options.append(Option("new", "Es uno nuevo") if new_option else Option("none", "Ninguno"))
    subject = {"flow": FLOW, "purpose": "supplier", "path": path, "text": text, "intent": intent.to_row(), "ask": ask}
    _, messages = afd.open_question(conn, user["tenant_id"], user["salesperson_id"], QuestionKind.WHICH_SUPPLIER, subject, options)
    return _ask(messages)


def _ask_which_contact(conn, user: User, path: str, intent: SupplierIntent, text: str, supplier: SupplierRow, contacts) -> dict:
    options = [Option(str(c.id), c.name, c.phone or c.email or "") for c in contacts[:6]]
    subject = {"flow": FLOW, "purpose": "contact", "path": path, "text": text, "intent": intent.to_row(), "supplier_id": supplier.id, "supplier": supplier.name}
    _, messages = afd.open_question(conn, user["tenant_id"], user["salesperson_id"], QuestionKind.WHICH_CONTACT, subject, options)
    return _ask(messages)


# ---- reading ----

def supplier_step(conn, adapter: llm.ProviderAdapter, user: User, text: str, *, path: str | None = None, supplier_id: int | None = None) -> dict:
    """From a message to: a write reported, a question, the proposal of a delete, or the reason nothing was done. `path` is what the flow was already doing when this is the continuation of a
    question: the reading of the combined text must not change it."""
    try:
        intent = interpret_supplier(conn, user["tenant_id"], adapter, message_text=text, salesperson_id=user["salesperson_id"], action=path)
    except llm.InvalidOutputError:
        return _say(ResultType.UNCLEAR)   # never guess a change to the directory
    return route(conn, user, intent, text, supplier_id=supplier_id)


def route(conn, user: User, intent: SupplierIntent, text: str, *, supplier_id: int | None = None, contact_id: int | None = None, new: bool = False) -> dict:
    if intent.action == "unclear":
        return _not_done(WHAT_I_DO)
    if intent.action in ("change", "delete") and user["role"] != "owner":   # rule 6, before anything is asked
        return _say(ResultType.NO_PERMISSION, who=NO_PERMISSION_WHO)
    try:
        if intent.action == "add":
            return add_step(conn, user, intent, text, supplier_id=supplier_id, new=new)
        if intent.action == "change":
            return change_step(conn, user, intent, text, supplier_id=supplier_id, contact_id=contact_id)
        return delete_step(conn, user, intent, text, supplier_id=supplier_id, contact_id=contact_id)
    except SupplierConflict as error:
        return _not_done(f"{error}.")


# ---- shared: which supplier, which contact ----

def _pick_supplier(conn, user: User, intent: SupplierIntent, text: str, path: str, supplier_id: int | None) -> tuple[SupplierRow | None, dict | None]:
    """(the supplier, None) or (None, what to say). For a change or a delete a similar name is never taken: the person chooses (or says none)."""
    tenant_id = user["tenant_id"]
    if supplier_id is not None:
        supplier = load_supplier(conn, tenant_id, supplier_id)
        return (supplier, None) if supplier else (None, _not_done(GONE))
    if not intent.supplier_name:
        return None, _ask_data(conn, user, path, text, "Sobre el directorio de proveedores.", "¿De cuál proveedor hablas? Si son varios, los hago de uno en uno: dime el primero.",
                                  intent=intent, asks_name=True)
    match = resolve_supplier(conn, tenant_id, intent.supplier_name)
    if match.outcome == Outcome.EXACT:
        return load_supplier(conn, tenant_id, match.chosen.id), None
    if match.outcome == Outcome.NONE:
        return None, _not_done(f"no encontré un proveedor que se llame «{intent.supplier_name}».")
    return None, _ask_which_supplier(conn, user, path, intent, text, match.candidates, ask=f"No encontré «{intent.supplier_name}» tal cual. ¿Es alguno de estos?", new_option=False)


def _pick_contact(conn, user: User, intent: SupplierIntent, text: str, path: str, supplier: SupplierRow, contact_id: int | None) -> tuple[ContactRow | None, dict | None]:
    if contact_id is not None:
        found = next((c for c in supplier.contacts if c.id == contact_id), None)
        return (found, None) if found else (None, _not_done("ese contacto ya no está en el directorio."))
    if not supplier.contacts:
        return None, _not_done(f"{supplier.name} no tiene contactos.")
    if intent.contact_name:
        found = find_contacts(supplier, intent.contact_name)
        if not found:
            return None, _not_done(f"{supplier.name} no tiene un contacto que se llame «{intent.contact_name}».")
    else:
        found = list(supplier.contacts)
    if len(found) == 1:
        return found[0], None
    return None, _ask_which_contact(conn, user, path, intent, text, supplier, found)


# ---- add ----

CONTACT_ASK = {"name": "Me falta el nombre de la persona de contacto.", "method": "Me falta el teléfono o el correo de {name}.",
               "phone_invalid": "El teléfono de {name} no parece válido. Mándamelo completo (10 dígitos) o dame su correo.",
               "email_invalid": "El correo de {name} no parece válido. Mándamelo otra vez o dame su teléfono."}


def _new_contacts(contacts: tuple[ContactIntent, ...]) -> list[NewContact]:
    return [NewContact(c.name, c.phone, c.email) for c in contacts]


def _saved(kind: str, saved: Saved, intent: SupplierIntent) -> dict:
    notes = [c.dropped for c in intent.contacts if c.dropped]
    return _say(ResultType.SUPPLIER_SAVED, kind=kind, supplier=saved.supplier, added=saved.added, skipped=saved.skipped, dropped=notes)


def add_step(conn, user: User, intent: SupplierIntent, text: str, *, supplier_id: int | None = None, new: bool = False) -> dict:
    tenant_id, person = user["tenant_id"], user["salesperson_id"]
    if not intent.supplier_name and supplier_id is None:
        return _ask_data(conn, user, "add", text, "Para el directorio de proveedores.", "¿Cómo se llama el proveedor?", intent=intent, asks_name=True)
    incomplete = next((c for c in intent.contacts if c.problem), None)   # rule 2: a contact is a name and a phone or an email
    if incomplete:
        who = incomplete.name or "esa persona"
        return _ask_data(conn, user, "add", text, f"Contacto de {intent.supplier_name or 'ese proveedor'}.", CONTACT_ASK[incomplete.problem].format(name=who), supplier_id=supplier_id)
    supplier = None
    if supplier_id is not None:
        supplier = load_supplier(conn, tenant_id, supplier_id)
        if supplier is None:
            return _not_done(GONE)
    elif not new:
        match = resolve_supplier(conn, tenant_id, intent.supplier_name)
        if match.outcome == Outcome.EXACT:
            supplier = load_supplier(conn, tenant_id, match.chosen.id)
        elif match.outcome in (Outcome.ONE_SIMILAR, Outcome.SEVERAL):   # rule 1: a similar name asks whether it is the same
            return _ask_which_supplier(conn, user, "add", intent, text, match.candidates, ask=f"Ya hay proveedores parecidos a «{intent.supplier_name}». ¿Es alguno de estos o es uno nuevo?", new_option=True)
    if supplier is not None:
        if not intent.contacts:   # rule 1: an identical one exists; the contact is offered
            return _not_done(f"{supplier.name} ya está en el directorio. Si quieres agregarle un contacto, dime su nombre y su teléfono o correo.")
        return _saved("contacts_added", add_contacts(conn, tenant_id, person, supplier.id, _new_contacts(intent.contacts)), intent)
    return _saved("created", create_supplier(conn, tenant_id, person, intent.supplier_name, _new_contacts(intent.contacts)), intent)


# ---- change (owner) ----

def change_step(conn, user: User, intent: SupplierIntent, text: str, *, supplier_id: int | None = None, contact_id: int | None = None) -> dict:
    tenant_id, person = user["tenant_id"], user["salesperson_id"]
    supplier, said = _pick_supplier(conn, user, intent, text, "change", supplier_id)
    if supplier is None:
        return said
    if intent.target is None:
        return _ask_data(conn, user, "change", text, f"Cambio en {supplier.name}.", "¿Qué cambio: el nombre del proveedor o un dato de una persona de contacto?", supplier_id=supplier.id)
    if intent.target == "supplier":
        if intent.field in ("phone", "email"):
            return _not_done("el teléfono y el correo son de las personas de contacto, no del proveedor. Dime de cuál persona.")
        if intent.field != "name" or intent.new_value_problem:
            return _ask_data(conn, user, "change", text, f"Cambio en {supplier.name}.", "¿Cuál es el nombre nuevo?", supplier_id=supplier.id)
        before, after = rename_supplier(conn, tenant_id, person, supplier.id, intent.new_value)
        return _say(ResultType.SUPPLIER_SAVED, kind="renamed", supplier=after, before=before, after=after)
    contact, said = _pick_contact(conn, user, intent, text, "change", supplier, contact_id)
    if contact is None:
        return said
    if intent.field is None or intent.new_value_problem:
        ask = {"phone_invalid": f"Ese teléfono no parece válido. Mándame el de {contact.name} completo (10 dígitos).", "email_invalid": f"Ese correo no parece válido. Mándame el de {contact.name} otra vez."
               }.get(intent.new_value_problem, f"¿Qué dato de {contact.name} cambio y a qué valor?")
        return _ask_data(conn, user, "change", text, f"Cambio en {contact.name}, de {supplier.name}.", ask, supplier_id=supplier.id)
    name, before, after = change_contact(conn, tenant_id, person, contact.id, intent.field, intent.new_value)
    return _say(ResultType.SUPPLIER_SAVED, kind="contact_changed", supplier=supplier.name, contact=name, label=FIELD_LABEL[intent.field], before=before, after=after)


# ---- delete (owner, always confirmed) ----

def delete_step(conn, user: User, intent: SupplierIntent, text: str, *, supplier_id: int | None = None, contact_id: int | None = None) -> dict:
    tenant_id, person = user["tenant_id"], user["salesperson_id"]
    supplier, said = _pick_supplier(conn, user, intent, text, "delete", supplier_id)
    if supplier is None:
        return said
    contact = None
    if intent.target == "contact" or contact_id is not None:
        contact, said = _pick_contact(conn, user, intent, text, "delete", supplier, contact_id)
        if contact is None:
            return said
    elif intent.target is None and supplier.contacts:   # with no contacts there is nothing but the supplier to delete: it is not asked
        return _ask_data(conn, user, "delete", text, f"Sobre {supplier.name}.", "¿Borro el proveedor completo o solo a una persona de contacto? Si es una persona, dime cuál.", supplier_id=supplier.id)
    operations = usage_count(conn, tenant_id, contact_id=contact.id) if contact else usage_count(conn, tenant_id, supplier_id=supplier.id)
    data = {"supplier_id": supplier.id, "contact_id": contact.id if contact else None, "source_text": text[-500:]}
    proposal = confirm.create_proposal(conn, tenant_id, person, ACTION_DELETE, data, version_read=supplier.version, before={"supplier_id": supplier.id, "version": supplier.version})
    summary = supplier_delete_summary(supplier=supplier.name, contact=contact.name if contact else None, contacts=len(supplier.contacts), operations=operations)
    return _ask(confirm.proposal_messages(proposal.id, summary))


# ---- the confirmation ----

def supplier_executor(tenant_id: int, salesperson_id: int, *, is_owner: bool):
    """The `execute` for `confirm.confirm`: writes WITHOUT committing (`confirm` commits together with marking the proposal executed)."""
    def execute(conn, proposal: confirm.Proposal) -> dict:
        data = proposal.data
        try:
            deleted = delete_supplier(conn, tenant_id, salesperson_id, is_owner, supplier_id=int(data["supplier_id"]), contact_id=data.get("contact_id"), version_read=proposal.version_read,
                                      proposal_id=proposal.id, commit=False)
        except SupplierConflict as error:
            raise confirm.ConflictError(str(error), say=f"{error}. Dime otra vez lo que necesitas y lo preparo de nuevo.") from error
        return {"supplier_deleted": True, "supplier": deleted.supplier, "contact": deleted.contact, "operations": deleted.operations}
    return execute


def done(result: dict, *, already: bool) -> dict:
    """What a confirmed delete says."""
    return _say(ResultType.SUPPLIER_DELETED, already=already, supplier=result["supplier"], contact=result.get("contact"), operations=result["operations"])


def correct_proposal(conn, user: User, proposal: confirm.Proposal) -> dict:
    """`Corregir` on a delete: nothing in it can be corrected, so it is set aside and nothing is written."""
    confirm.discard(conn, user["tenant_id"], user["salesperson_id"], proposal.id)
    return _say(ResultType.GENERAL_ANSWER, text="Va, no lo borro. Si quieres otra cosa dime qué necesitas.")


# ---- the way back in: an answered question ----

def answer(conn, adapter: llm.ProviderAdapter, user: User, outcome: AnswerOutcome) -> dict:
    """What an answered question leads to. A chosen id comes from the options WE stored, never from the person's words; a typed answer is read together with the original message, in the path the
    question belongs to."""
    subject, chosen = outcome.subject, outcome.answer
    purpose = subject.get("purpose")
    if purpose == "data" and subject.get("asks") == "supplier_name":
        name = " ".join(chosen["text"].split())[:MAX_NAME_ANSWER]
        return route(conn, user, dataclasses.replace(SupplierIntent.from_row(subject["intent"]), supplier_name=name), subject["text"], supplier_id=subject.get("supplier_id"))
    if purpose == "data":
        return supplier_step(conn, adapter, user, f"{subject['text']}. {chosen['text']}", path=subject["path"], supplier_id=subject.get("supplier_id"))
    if purpose == "supplier":
        intent = SupplierIntent.from_row(subject["intent"])
        if chosen["value"] == "none":
            return _not_done("dime el nombre exacto del proveedor y lo busco otra vez.")
        if chosen["value"] == "new":
            return route(conn, user, intent, subject["text"], new=True)
        return route(conn, user, intent, subject["text"], supplier_id=int(chosen["value"]))
    if purpose == "contact":
        intent = SupplierIntent.from_row(subject["intent"])
        return route(conn, user, intent, subject["text"], supplier_id=int(subject["supplier_id"]), contact_id=int(chosen["value"]))
    raise ValueError(f"a {FLOW} question with no known purpose: {subject}")


# ---- the graph ----

def make_suppliers(get_conn, adapter: llm.ProviderAdapter):
    """The (uncompiled) `StateGraph` of the subgraph. The connection is never in the state."""
    from langgraph.graph import END, START, StateGraph

    def suppliers(state: State) -> dict:
        first = (state.get("requests") or [None])[0]
        if first != REQUEST:
            raise ValueError(f"the suppliers subgraph got request {first!r}; it handles {REQUEST}")
        text = (state.get("context") or {}).get("queued_text") or state["input"].get("text", "")
        try:
            return supplier_step(get_conn(), adapter, state["user"], text)
        except (spend.BudgetExceeded, spend.ProviderCapError) as error:
            control = dict(state.get("control") or {})
            control["errors"] = [*control.get("errors", []), f"suppliers: {type(error).__name__}"]
            return {**_say(ResultType.NOT_AVAILABLE), "control": control}

    graph = StateGraph(State)
    graph.add_node("suppliers", suppliers)
    graph.add_edge(START, "suppliers")
    graph.add_edge("suppliers", END)
    return graph


__all__ = ["ACTIONS", "FLOW", "answer", "correct_proposal", "done", "make_suppliers", "supplier_executor"]
