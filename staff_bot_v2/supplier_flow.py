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
- **Every question is a slot or a choice** (CLAUDE.md, sheet 3 of document 20): only the FIRST message is read by the model. A question carries the reading so far; a value is put in its slot by code
  (the name, a new name, a phone or an email, a contact's name) and a choice between alternatives (what to change, which field, what to delete) is a question with buttons. Nothing is joined to the
  first message and read again, so the path (add, change, delete) is the question's by construction.
- **A similar supplier is never taken silently for a change or a delete** (it would rename or delete the wrong one): the person chooses among the candidates, or says none.
- **Steps are functions inside one node** (document 26). Questions live in Postgres rows, not interrupts (document 05, section 15).
- The initial load (rule 7) and offering to add from a sale (rule 8, `REG-13`) are not here: see document 06.

Uses `langgraph` (the graph) and our own adapter for the model (no LangChain).
"""
from __future__ import annotations

import dataclasses

from staff_bot_v2 import confirm, llm, spend, supplier_agent
from staff_bot_v2.contracts import ResultType, State, User
from staff_bot_v2.focus import conversation_of
from staff_bot_v2.nodes.common import Conversation
from staff_bot_v2.nodes import ask_for_data as afd
from staff_bot_v2.nodes.ask_for_data import AnswerOutcome, Option, QuestionKind
from staff_bot_v2.nodes.interpret_supplier import ContactIntent, SupplierIntent, complete_contact, interpret_supplier, parse_contact_answer
from staff_bot_v2.nodes.resolve_supplier import Outcome, resolve_supplier
from staff_bot_v2.nodes.supplier_tools import (ContactRow, NewContact, Saved, SupplierConflict, SupplierRow, add_contacts, change_contact, create_supplier, delete_supplier, find_contacts,
                                               load_supplier, normalize_phone, rename_supplier, usage_count, valid_email)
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

def _ask_data(conn, user: User, path: str, text: str, lead: str, ask: str, *, intent: SupplierIntent, asks: str, supplier_id: int | None = None, contact_id: int | None = None) -> dict:
    """A question about ONE value. It rides with the reading so far (`intent`) and says which slot the answer fills (`asks`): the supplier's name, its new name, a contact's new value, or what a
    contact lacks. The answer is put in that slot by code: nothing is joined to the first message and read again (that failed in the real chats of 2026-10-02: the same question came back)."""
    subject = {"flow": FLOW, "purpose": "data", "path": path, "text": text, "lead": lead, "ask": ask, "supplier_id": supplier_id, "contact_id": contact_id, "asks": asks, "intent": intent.to_row()}
    _, messages = afd.open_question(conn, user["tenant_id"], user["salesperson_id"], QuestionKind.SUPPLIER_DATA, subject, [])
    return _ask(messages)


def _ask_choice(conn, user: User, what: str, text: str, intent: SupplierIntent, ask: str, options: list[Option], *, supplier_id: int | None, contact_id: int | None = None) -> dict:
    """A choice between alternatives (what to change, which field, what to delete) is a question with BUTTONS, not free text: a typed "Cuándo" or "el proveedor completo" names an option, it is not a value."""
    subject = {"flow": FLOW, "purpose": "choice", "what": what, "text": text, "intent": intent.to_row(), "ask": ask, "supplier_id": supplier_id, "contact_id": contact_id}
    _, messages = afd.open_question(conn, user["tenant_id"], user["salesperson_id"], QuestionKind.SUPPLIER_CHOICE, subject, options)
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

def supplier_step(conn, adapter: llm.ProviderAdapter, user: User, text: str, conversation: Conversation | None = None, agent_adapter: llm.ProviderAdapter | None = None) -> dict:
    """From the FIRST message of a request to: a write reported, a question, the proposal of a delete, or the reason nothing was done. A continuation never comes back here: its answer fills a slot of
    the reading the question carries (`answer`)."""
    try:
        if supplier_agent.enabled():   # EXPERIMENT (SUPPLIER_AGENT, document 12): the agent reads, and may reply in its own words (it has no `ask`: see its docstring)
            agent_read = supplier_agent.agent_read(conn, user["tenant_id"], agent_adapter or adapter, message_text=text, salesperson_id=user["salesperson_id"], conversation=conversation)
            if agent_read.say:
                return _say(ResultType.GENERAL_ANSWER, text=agent_read.say)
            if agent_read.intent is None:
                return _say(ResultType.UNCLEAR)   # it read nothing and said nothing: never guess a change to the directory
            intent = agent_read.intent
        else:
            intent = interpret_supplier(conn, user["tenant_id"], adapter, message_text=text, salesperson_id=user["salesperson_id"], conversation=conversation)
    except llm.InvalidOutputError:
        return _say(ResultType.UNCLEAR)   # never guess a change to the directory
    return route(conn, user, intent, text)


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
                                  intent=intent, asks="supplier_name")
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
        return _ask_data(conn, user, "add", text, "Para el directorio de proveedores.", "¿Cómo se llama el proveedor?", intent=intent, asks="supplier_name")
    incomplete = next((c for c in intent.contacts if c.problem), None)   # rule 2: a contact is a name and a phone or an email
    if incomplete:
        who = incomplete.name or "esa persona"
        return _ask_data(conn, user, "add", text, f"Contacto de {intent.supplier_name or 'ese proveedor'}.", CONTACT_ASK[incomplete.problem].format(name=who), intent=intent, asks="contact_fix",
                         supplier_id=supplier_id)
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
        return _ask_choice(conn, user, "change_target", text, intent, f"Cambio en {supplier.name}. ¿Qué cambio?", [Option("supplier", "Su nombre"), Option("contact", "Un contacto")], supplier_id=supplier.id)
    if intent.target == "supplier":
        if intent.field in ("phone", "email"):
            return _not_done("el teléfono y el correo son de las personas de contacto, no del proveedor. Dime de cuál persona.")
        if intent.field != "name" or intent.new_value is None:
            return _ask_data(conn, user, "change", text, f"Cambio en {supplier.name}.", "¿Cuál es el nombre nuevo?", intent=intent, asks="new_name", supplier_id=supplier.id)
        before, after = rename_supplier(conn, tenant_id, person, supplier.id, intent.new_value)
        return _say(ResultType.SUPPLIER_SAVED, kind="renamed", supplier=after, before=before, after=after)
    contact, said = _pick_contact(conn, user, intent, text, "change", supplier, contact_id)
    if contact is None:
        return said
    if intent.field is None:
        return _ask_choice(conn, user, "contact_field", text, intent, f"Cambio en {contact.name}, de {supplier.name}. ¿Qué dato?",
                           [Option("name", "Su nombre"), Option("phone", "Su teléfono"), Option("email", "Su correo")], supplier_id=supplier.id, contact_id=contact.id)
    if intent.new_value is None:
        ask = {"phone_invalid": f"Ese teléfono no parece válido. Mándame el de {contact.name} completo (10 dígitos).", "email_invalid": f"Ese correo no parece válido. Mándame el de {contact.name} otra vez."
               }.get(intent.new_value_problem) or {"name": f"¿Cómo se llama ahora {contact.name}?", "phone": f"¿Cuál es el teléfono nuevo de {contact.name}?",
                                                   "email": f"¿Cuál es el correo nuevo de {contact.name}?"}[intent.field]
        return _ask_data(conn, user, "change", text, f"Cambio en {contact.name}, de {supplier.name}.", ask, intent=intent, asks="contact_value", supplier_id=supplier.id, contact_id=contact.id)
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
        return _ask_choice(conn, user, "delete_target", text, intent, f"Sobre {supplier.name}. ¿Qué borro?", [Option("supplier", "Todo el proveedor"), Option("contact", "Una persona")], supplier_id=supplier.id)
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

def _fill(intent: SupplierIntent, asks: str, said: str) -> SupplierIntent:
    """The answer put in the slot the question asked about (code: the person answers about ONE value). A value that is not valid leaves the slot empty with its problem, and the flow asks again."""
    if asks == "supplier_name":
        return dataclasses.replace(intent, supplier_name=said[:MAX_NAME_ANSWER])
    if asks == "new_name":
        return dataclasses.replace(intent, target="supplier", field="name", new_value=said[:MAX_NAME_ANSWER], new_value_problem=None)
    if asks == "contact_value":
        value, problem = {"name": (said[:MAX_NAME_ANSWER] or None, "missing"), "phone": (normalize_phone(said), "phone_invalid"), "email": (valid_email(said), "email_invalid")}[intent.field]
        return dataclasses.replace(intent, new_value=value, new_value_problem=None if value else problem)
    if asks == "contact_fix":
        contacts = list(intent.contacts)
        index = next(i for i, c in enumerate(contacts) if c.problem)
        phone_text, email_text = parse_contact_answer(said)
        contacts[index] = complete_contact(contacts[index], name=said if contacts[index].problem == "name" else None, phone_text=phone_text, email_text=email_text)
        return dataclasses.replace(intent, contacts=tuple(contacts))
    raise ValueError(f"a supplier question that asks for {asks!r}")


def answer(conn, adapter: llm.ProviderAdapter, user: User, outcome: AnswerOutcome) -> dict:
    """What an answered question leads to. A chosen id comes from the options WE stored, never from the person's words; a typed answer is read together with the original message, in the path the
    question belongs to."""
    subject, chosen = outcome.subject, outcome.answer
    purpose = subject.get("purpose")
    if purpose == "data":   # the answer fills the slot the question was about; no model reads it and nothing is joined to the first message
        if "intent" not in subject or not subject.get("asks"):   # a question stored before this existed: it cannot be continued
            return _not_done("esa pregunta ya no está vigente. Dime otra vez qué necesitas del directorio.")
        return route(conn, user, _fill(SupplierIntent.from_row(subject["intent"]), subject["asks"], " ".join(chosen["text"].split())), subject["text"], supplier_id=subject.get("supplier_id"),
                     contact_id=subject.get("contact_id"))
    if purpose == "choice":
        intent = SupplierIntent.from_row(subject["intent"])
        field_of = {"change_target": "target", "delete_target": "target", "contact_field": "field"}[subject["what"]]
        return route(conn, user, dataclasses.replace(intent, **{field_of: chosen["value"]}), subject["text"], supplier_id=subject.get("supplier_id"), contact_id=subject.get("contact_id"))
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

def make_suppliers(get_conn, adapter: llm.ProviderAdapter, agent_adapter: llm.ProviderAdapter | None = None):
    """The (uncompiled) `StateGraph` of the subgraph. The connection is never in the state."""
    from langgraph.graph import END, START, StateGraph

    def suppliers(state: State) -> dict:
        first = (state.get("requests") or [None])[0]
        if first != REQUEST:
            raise ValueError(f"the suppliers subgraph got request {first!r}; it handles {REQUEST}")
        text = (state.get("context") or {}).get("queued_text") or state["input"].get("text", "")
        try:
            return supplier_step(get_conn(), adapter, state["user"], text, conversation_of(get_conn(), state["user"], state, with_operation=False), agent_adapter)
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
