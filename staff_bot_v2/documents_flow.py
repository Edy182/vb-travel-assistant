# -*- coding: utf-8 -*-
"""The documents subgraph, wired (document 09, requests 7 and 8): every code node and both
model nodes chained into the two paths the document describes.

    START --(request 8)--> send : interpret -> find_operation -> check_permission -> choose_document
       |                          -> prepare_delivery -> record_delivery      (or asks, or lists)
       +----(request 7)--> save : validate_file -> classify_file -> save_document (or saves it
                                  pending and asks whose it is / what type it is)

And the way BACK in, when the salesperson answers one of those questions (`answer`, called by the
parent graph's `resume_pending`).

DECLARED DECISIONS (each reversible):
- **Questions are answered from the database, not from a paused graph.** A live `interrupt` is
  abandoned the moment a new message arrives on its thread (document 05, section 15), and on WhatsApp
  a person changes topic all the time; the `pending_questions` row survives that. So a question here is
  `ask_for_data.open_question` (a row + the messages) and its answer is `answer_question` (the row
  read back). What the answer needs (which file, which operation) rides in the row's `subject`,
  written by the code, never by the person or the model.
- **Two nodes, not the ten of the diagram.** Like `respond`, the steps are plain functions chained
  inside one node per path: none of them pauses, and each extra node is one more checkpoint write per
  turn (document 26). The functions are what the tests exercise one by one.
- **One file per message.** A message with several files saves the first and SAYS so; saving all of them
  would need one question per file and WhatsApp allows three messages a turn.
- **A file the model can't type is saved anyway**, as pending: the person is asked the type from a
  fixed list (no model), so a model failure never loses a file.
- **The file's bytes are read from `input.files[i].path`**, where intake put them; the state holds a
  path, never the bytes.
- Links (`open_link`) and the transcription of a PDF's text are not wired yet.

Uses `langgraph` (the graph) and our own adapter for the model (no LangChain).
"""
from __future__ import annotations

from staff_bot_v2 import permissions
from staff_bot_v2 import alternatives, download_links, drafts, llm, register_flow, spend, wording
from staff_bot_v2.operation_data import Kind, OperationData
from staff_bot_v2.contracts import DocumentType, Result, ResultType, State, User
from staff_bot_v2.focus import conversation_of, with_focus
from staff_bot_v2.nodes.common import Conversation, focus_first
from staff_bot_v2.documents import MAX_FILE_BYTES, validate_file
from staff_bot_v2.nodes import ask_for_data as afd
from staff_bot_v2.nodes.ask_for_data import AnswerOutcome, Option, QuestionKind
from staff_bot_v2.nodes.check_permission import can_see_sensitive, check_permission
from staff_bot_v2.nodes.choose_document import ChoiceOutcome, choose_document
from staff_bot_v2.nodes.classify_file import classify_file
from staff_bot_v2.nodes.compose_answer import render_detail
from staff_bot_v2.nodes.find_operation import find_operation, list_candidate_operations, statuses_of
from staff_bot_v2.nodes.interpret_document_request import interpret_document_request
from staff_bot_v2.nodes.prepare_delivery import DeliverableDocument, DeliveryMode, prepare_delivery
from staff_bot_v2.nodes.query_tools import operation_detail
from staff_bot_v2.nodes.record_delivery import record_delivery
from staff_bot_v2.nodes.read_context import open_draft_refs
from staff_bot_v2.nodes.save_document import attach_pending_document, save_document, set_pending_document_type

FLOW = "documents"
SAVE_REQUEST, SEND_REQUEST = 7, 8
ACTION_ATTACH = "attach_document"   # a file waiting for its owner is saved into an operation: ALWAYS a proposal with Confirm (Edgar, 2026-10-20; the fixed path above saves directly when it is sure)
ACTIONS = (ACTION_ATTACH,)
NO_PERMISSION_WHO = "el dueño de esa venta o de la franquicia"
DRAFT_PREFIX = "d:"   # the value of an option that is a sale or quote still being registered (a draft is not an operation: no operation id names it)

# What the person picks from when the type is unclear: every type, in a fixed order, no model.
TYPE_OPTIONS = [Option(t.value, wording.TYPE_LABEL[t].capitalize()) for t in DocumentType]


def _result(kind: ResultType, **data) -> dict:
    return {"type": kind.value, "data": data}


def _say(kind: ResultType, **data) -> dict:
    return {"result": _result(kind, **data)}


def _ask(messages: list[dict]) -> dict:
    return {"output": messages}


def _operation_options(conn, tenant_id: int, operations) -> list[Option]:
    status = statuses_of(conn, tenant_id, [op.id for op in operations])
    return [Option(str(op.id), op.client, f"{op.destination}{wording.status_tag(status.get(op.id))}".strip()) for op in operations]


def draft_options(conn, tenant_id: int, person: int) -> list[Option]:
    """The sales and quotes the person is registering right now, as owners a file can be given to. Declared deviation from document 09 (a file's owner is an operation): the
    itinerary of a sale that is still being registered has no operation yet, and a «¿De quién es?» that cannot name it left the file without an owner (real chat, 2026-10-03)."""
    return [Option(f"{DRAFT_PREFIX}{d.id}", d.client or "Sin nombre", f"{d.destination or 'sin destino'} · {'cotización' if d.goal == 'quote' else 'venta'} en registro")
            for d in open_draft_refs(conn, tenant_id, person) if d.goal in ("sale", "quote")]


def kept_reader(conn, adapter, storage, user: User, today):
    """What `keep_for_draft` calls after keeping a file: the file read into the draft (`register_flow.read_kept_file_into_draft`)."""
    return lambda draft_id, document_id: register_flow.read_kept_file_into_draft(conn, adapter, storage, user, draft_id, document_id, today=today)


def keep_for_draft(conn, user: User, document_id: int, draft_id: int, doc_type: DocumentType, reader=None) -> dict:
    """A pending file goes to the draft's source files (`drafts.keep_files`, document 34 D10): it becomes a document of the operation when the draft is confirmed, and is dropped with it if it is discarded."""
    tenant_id, person = user["tenant_id"], user["salesperson_id"]
    draft = drafts.load_draft(conn, tenant_id, person, draft_id)
    if draft is None:
        return _say(ResultType.NOT_DONE, reason="esa venta ya no está en registro.")
    set_pending_document_type(conn, tenant_id, document_id, doc_type, changed_by=person)
    kept = drafts.file_ids(conn, tenant_id, draft_id)
    if document_id not in kept:
        kept.append(document_id)
    if not drafts.keep_files(conn, tenant_id, person, draft_id, kept):
        return _say(ResultType.NOT_DONE, reason="esa venta ya no está en registro.")
    kept_say = _say(ResultType.DOCUMENT_KEPT, document_type=doc_type.value, client=draft.data.primary_passenger, destination=draft.data.destination, goal=draft.goal)
    if reader is None or doc_type.sensitive:
        return kept_say
    notice = [m.model_dump() for m in wording.result_messages(Result(**kept_say["result"]))]
    try:
        update = reader(draft_id, document_id)   # the person sent it to complete this sale: what the file says fills what is empty, and the draft goes on (document 34 D10, extended)
    except (llm.InvalidOutputError, spend.BudgetExceeded, spend.ProviderCapError):   # the file IS kept; the reading is said not to have happened, never silently skipped
        return {"output": [*notice, *[m.model_dump() for m in wording.text_messages("No alcancé a leer el archivo ahora. Dime las fechas que falten, o mándalo otra vez.")]]}
    if not update or not update.get("output"):
        return kept_say
    return {**update, "output": [*notice, *update["output"]]}


def _describe(conn, tenant_id: int, operation_id: int) -> dict:
    op = find_operation(conn, tenant_id, operation_id)
    return {"client": op.client, "destination": op.destination, "status": op.status, "type": op.type}


# --- saving a file into an operation, as a proposal (document 50, step 8b) ---

def propose_attach(conn, user: User, document_id: int, operation_id: int) -> dict:
    """The file (already stored as PENDING, so it survives until the person decides) and the operation are looked up again here, franchise-scoped, and the summary is built by code. Nothing is attached before the tap."""
    from staff_bot_v2 import confirm
    from staff_bot_v2.summaries import attach_document_summary
    tenant_id, person = user["tenant_id"], user["salesperson_id"]
    operation = find_operation(conn, tenant_id, operation_id)
    with conn.cursor() as cur:
        cur.execute("SELECT type, file_name FROM documents WHERE id = %s AND tenant_id = %s AND status = 'pending' AND operation_id IS NULL AND uploaded_by = %s", (document_id, tenant_id, person))
        row = cur.fetchone()
    conn.commit()
    if operation is None or row is None:
        return _say(ResultType.NOT_FOUND)
    doc_type = DocumentType(row[0])
    data = {"document_id": document_id, "operation_id": operation.id, "document_type": doc_type.value, "file_name": row[1], "client": operation.client, "destination": operation.destination, "kind": operation.type}
    proposal = confirm.create_proposal(conn, tenant_id, person, ACTION_ATTACH, data)
    summary = attach_document_summary(kind=operation.type, client=operation.client, destination=operation.destination, folio=None, document=wording.type_label(doc_type), file_name=row[1])
    return with_focus(_ask(confirm.proposal_messages(proposal.id, summary)), operation.id)


def document_executor(tenant_id: int, salesperson_id: int, *, storage):
    """The `execute` of the shared confirmation for `attach_document`. `attach_pending_document` commits by itself (it also deletes the object of a duplicate), so a tap that is repeated after a crash between the two
    commits finds the file already attached to THAT operation and answers the same, instead of refusing."""
    from staff_bot_v2 import confirm

    def execute(conn, proposal) -> dict:
        data = proposal.data
        document_id, operation_id = int(data["document_id"]), int(data["operation_id"])
        try:
            saved = attach_pending_document(conn, storage, tenant_id, document_id, operation_id, attached_by=salesperson_id)
            already = saved.already_had_it
        except ValueError as error:
            with conn.cursor() as cur:
                cur.execute("SELECT 1 FROM documents WHERE id = %s AND tenant_id = %s AND operation_id = %s AND status = 'attached'", (document_id, tenant_id, operation_id))
                done_before = cur.fetchone() is not None
            conn.commit()
            if not done_before:
                raise confirm.ConflictError(str(error), say="Ese archivo ya no está esperando dueño, o la operación ya no existe. Mándamelo otra vez.") from error
            already = False
        operation = find_operation(conn, tenant_id, operation_id)
        return {"document_attached": True, "document_type": data["document_type"], "already_had_it": already, "operation_id": operation_id, "client": operation.client if operation else data["client"],
                "destination": operation.destination if operation else data["destination"], "status": operation.status if operation else None, "type": operation.type if operation else data["kind"]}
    return execute


def done(result: dict, *, already: bool) -> dict:
    return with_focus(_say(ResultType.DOCUMENT_SAVED, document_type=result["document_type"], already_had_it=already or result.get("already_had_it", False), client=result["client"],
                           destination=result.get("destination", ""), status=result.get("status"), type=result.get("type")), result["operation_id"])


def drop_pending_document(conn, storage, tenant_id: int, proposal) -> None:
    """A discarded proposal leaves no file behind: the pending copy is deleted with its object."""
    document_id = proposal.data.get("document_id")
    if not document_id:
        return
    with conn.cursor() as cur:
        cur.execute("DELETE FROM documents WHERE id = %s AND tenant_id = %s AND status = 'pending' RETURNING storage_key", (document_id, tenant_id))
        row = cur.fetchone()
    conn.commit()
    if row and row[0] and storage is not None:
        storage.delete(tenant_id, row[0])


def correct_proposal(conn, user: User, proposal) -> dict:
    """`Corregir` on «guardar en esta venta»: the proposal is set aside, the file stays waiting and the person is asked WHOSE it is, with the operations that could be (the old question, whose option is itself the choice)."""
    from staff_bot_v2 import confirm
    data = proposal.data
    confirm.discard(conn, user["tenant_id"], user["salesperson_id"], proposal.id)
    candidates = list_candidate_operations(conn, user["tenant_id"], data.get("file_name", ""), only_person=permissions.only_person(user))
    return _ask_after_saving_pending(conn, user, int(data["document_id"]), data.get("file_name", ""), DocumentType(data["document_type"]), None, candidates, ask_kind=False)


# --- request 8: send a file back ---

def send_document(conn, user: User, operation_id: int, document_id: int, *, has_more: bool, base_url: str) -> dict:
    """One stored document to the person: an attachment, or a signed link, or the web link it was
    saved as (`prepare_delivery` decides). Permission is checked HERE too, not only before choosing:
    this is also where an answered question lands, and a stored question is not a permission."""
    tenant_id = user["tenant_id"]
    op = find_operation(conn, tenant_id, operation_id)
    with conn.cursor() as cur:
        cur.execute(
            "SELECT type, file_name, mime, size_bytes, url FROM documents "
            "WHERE id = %s AND tenant_id = %s AND operation_id = %s AND status = 'attached'",
            (document_id, tenant_id, operation_id))
        row = cur.fetchone()
    if op is None or row is None:
        return _say(ResultType.NOT_FOUND)
    doc_type, file_name, mime, size_bytes, web_url = DocumentType(row[0]), row[1], row[2], row[3], row[4]
    if not check_permission(user, op, doc_type).allowed:
        return _say(ResultType.NO_PERMISSION, who=NO_PERMISSION_WHO)

    plan = prepare_delivery(DeliverableDocument(doc_type, mime, size_bytes, is_web_link=web_url is not None))
    if plan.mode == DeliveryMode.WEB_LINK:
        delivery = {"mode": plan.mode.value, "url": web_url, "valid_seconds": None}
    else:
        token = download_links.create_token(document_id, tenant_id, plan.link_valid_seconds)
        delivery = {"mode": plan.mode.value, "url": download_links.download_url(token, base_url, file_name),
                    "valid_seconds": plan.link_valid_seconds}
    record_delivery(conn, tenant_id, user["salesperson_id"], document_id)
    return with_focus(_say(ResultType.DOCUMENT_DELIVERED, document_type=doc_type.value, client=op.client,
                           destination=op.destination, status=op.status, type=op.type, file_name=file_name, has_more=has_more, delivery=delivery), op.id)


def deliver_step(conn, user: User, operation_id: int, doc_type: DocumentType | None, base_url: str) -> dict:
    """From an operation and (maybe) a type to: the file, or a question, or what there is."""
    tenant_id = user["tenant_id"]
    op = find_operation(conn, tenant_id, operation_id)
    if op is None:
        return _say(ResultType.NOT_FOUND)
    if not check_permission(user, op, doc_type).allowed:
        return _say(ResultType.NO_PERMISSION, who=NO_PERMISSION_WHO)

    choice = choose_document(conn, tenant_id, op.id, doc_type, include_sensitive=can_see_sensitive(user, op))
    if choice.outcome == ChoiceOutcome.DELIVER:
        return send_document(conn, user, op.id, choice.documents[0].id, has_more=choice.has_more, base_url=base_url)
    if choice.outcome == ChoiceOutcome.CHOOSE:
        options = [Option(str(d.id), d.file_name, f"{d.created_at:%d/%m/%Y}") for d in choice.documents]
        subject = {"flow": FLOW, "purpose": "send", "operation_id": op.id, "client": op.client,
                   "type_label": wording.TYPE_LABEL_PLURAL[doc_type]}
        _, messages = afd.open_question(conn, tenant_id, user["salesperson_id"], QuestionKind.WHICH_DOCUMENT,
                                        subject, options, operation_id=op.id)
        return with_focus(_ask(messages), op.id)
    card = None
    if not choice.available:   # nothing stored for this operation at all: say so, and give what IS in the record instead of a dead end (Edgar, 2026-10-03; Google: no dead ends). Built by code from the record, as the query does.
        detail = operation_detail(conn, user, op.id)
        card = render_detail(detail["operations"][0]) if detail else None
    return with_focus(_say(ResultType.DOCUMENTS_LISTED, card=card, client=op.client, destination=op.destination, status=op.status, type=op.type,
                requested_type=doc_type.value if choice.outcome == ChoiceOutcome.NONE_OF_TYPE else None,
                available=[{"type": t.value, "count": n} for t, n in choice.available]), op.id)


def _ask_which_operation_to_send(conn, user: User, operations, doc_type: DocumentType | None) -> dict:
    if not operations:
        return _say(ResultType.NOT_FOUND)
    subject = {"flow": FLOW, "purpose": "send", "document_type": doc_type.value if doc_type else None,
               "type_label": wording.the(doc_type) if doc_type else None}
    _, messages = afd.open_question(conn, user["tenant_id"], user["salesperson_id"], QuestionKind.WHICH_OPERATION,
                                    subject, _operation_options(conn, user["tenant_id"], operations))
    return _ask(messages)


def send_step(conn, adapter, user: User, text: str, base_url: str, conversation: Conversation | None = None) -> dict:
    """`conversation`: what was just said (document 20, sheet 6). «sí, el itinerario» names no one: the operation in focus goes first in the list and the model is told it is the one being talked about.
    If the person names someone, the name wins (the prompt says so); the code still checks the number against the list shown."""
    tenant_id = user["tenant_id"]
    candidates = focus_first(list_candidate_operations(conn, tenant_id, text, only_person=permissions.only_person(user)), conversation)
    try:
        request = interpret_document_request(conn, tenant_id, adapter, message_text=text, operations=candidates,
                                             salesperson_id=user["salesperson_id"], conversation=conversation)
    except llm.InvalidOutputError:
        return _say(ResultType.UNCLEAR)  # ask the person, never guess a file to hand over
    if request.operation_id is None:
        return _ask_which_operation_to_send(conn, user, candidates, request.document_type)
    return deliver_step(conn, user, request.operation_id, request.document_type, base_url)


# --- request 7: save a file ---

def _read_file(path: str) -> bytes:
    with open(path, "rb") as f:
        return f.read(MAX_FILE_BYTES + 1)  # one byte over the limit is enough for `validate_file` to refuse it


def _saved(conn, tenant_id: int, doc_type: DocumentType, operation_id: int, already_had_it: bool) -> dict:
    return with_focus(_say(ResultType.DOCUMENT_SAVED, document_type=doc_type.value, already_had_it=already_had_it, **_describe(conn, tenant_id, operation_id)), operation_id)


def _ask_after_saving_pending(conn, user: User, document_id: int, file_name: str, doc_type: DocumentType | None,
                              operation_id: int | None, candidates, *, ask_kind: bool = True) -> dict:
    """The file is stored waiting for its owner; ask for what is missing (the type first). **Both ways of saving end here** (the fixed one and the documents agent, which is ON in production): a QUOTE nobody owns gets the question
    «¿cotización nueva o documento de una que ya tienes?» first (QUOTE_ALTERNATIVES). `ask_kind=False` when that question was just answered «de una que ya tengo»."""
    tenant_id, person = user["tenant_id"], user["salesperson_id"]
    if ask_kind and alternatives.enabled() and doc_type == DocumentType.QUOTE and operation_id is None and _pending_type(conn, tenant_id, document_id) is not None:
        return _ask_quote_kind(conn, user, document_id, file_name)
    subject = {"flow": FLOW, "purpose": "save", "document_id": document_id, "file_name": file_name,
               "operation_id": operation_id}
    from staff_bot_v2 import documents_agent   # EXPERIMENT, off unless DOCUMENTS_SAVE_AGENT=1
    if doc_type is None:
        _, messages = afd.open_question(conn, tenant_id, person, QuestionKind.DOCUMENT_TYPE, subject, TYPE_OPTIONS)
        return _ask(messages)
    owners = _operation_options(conn, tenant_id, candidates) if candidates else []
    if documents_agent.save_enabled():
        owners = [*draft_options(conn, tenant_id, person), *owners]
        subject = {**subject, "agent": True}   # a typed answer that no option matches is read by the agent (`documents_agent.interpret_owner_reply`)
    if not owners:
        return _say(ResultType.DOCUMENT_PENDING, file_name=file_name)
    _, messages = afd.open_question(conn, tenant_id, person, QuestionKind.WHICH_OPERATION, subject, owners)
    return _ask(messages)


QUOTE_KIND_NEW, QUOTE_KIND_OLD = "new", "old"


def _ask_quote_kind(conn, user: User, document_id: int, file_name: str) -> dict:
    """A QUOTE file that nobody gave an owner to: is it a NEW quote to register, or the document of one the person already has? Asked once, with two buttons, before «¿de quién es?» (QUOTE_ALTERNATIVES, document 06,
    2026-10-12: a bare «Cotizacion boletos.pdf» for a trip already quoted was saved as a document of the old quote, and it was a new option). The code asks; no model decides which it is."""
    subject = {"flow": FLOW, "purpose": "quote_kind", "document_id": document_id, "file_name": file_name, "operation_id": None}
    options = [Option(QUOTE_KIND_NEW, "Cotización nueva"), Option(QUOTE_KIND_OLD, "De una que ya tengo")]
    _, messages = afd.open_question(conn, user["tenant_id"], user["salesperson_id"], QuestionKind.WHICH_OPERATION, subject, options)
    return _ask(messages)


def _answer_quote_kind(conn, storage, user: User, subject: dict, chosen: str, reader) -> dict:
    """«Cotización nueva»: a quote draft is opened and the file is read into it like any file sent for a draft (`keep_for_draft` and `register_flow.read_kept_file_into_draft`), so the normal registration goes on (the missing
    data, the question about another option of the same trip, the summary to confirm). «De una que ya tengo»: the old path, whose owner is asked. The answer is kept in the history."""
    tenant_id, person = user["tenant_id"], user["salesperson_id"]
    document_id = int(subject["document_id"])
    current = _pending_type(conn, tenant_id, document_id)
    if current is None:  # attached or deleted meanwhile
        return _say(ResultType.NOT_DONE, reason="ese archivo ya no está esperando dueño.")
    with conn.cursor() as cur:
        cur.execute("INSERT INTO history (tenant_id, vendedor_id, entity, entity_id, action, field, after, status) VALUES (%s, %s, 'document', %s, 'quote_kind_answer', 'kind', %s, 'ok')",
                    (tenant_id, person, document_id, QUOTE_KIND_NEW if chosen == QUOTE_KIND_NEW else QUOTE_KIND_OLD))
    conn.commit()
    if chosen == QUOTE_KIND_NEW:
        draft = drafts.create_draft(conn, tenant_id, person, OperationData(kind=Kind.QUOTE))
        return keep_for_draft(conn, user, document_id, draft.id, current, reader)
    candidates = list_candidate_operations(conn, tenant_id, subject.get("file_name", ""), only_person=permissions.only_person(user))
    return _ask_after_saving_pending(conn, user, document_id, subject["file_name"], current, None, candidates, ask_kind=False)


def save_step(conn, storage, adapter, user: User, text: str, files: list[dict], conversation: Conversation | None = None, agent_adapter: llm.ProviderAdapter | None = None, reader=None) -> dict:
    """`conversation` only orders the question "¿de quién es?": the operation in focus is offered FIRST, never assumed. Who owns a file is never inferred from the focus (a document saved under the
    wrong client is worse than one more question; document 09, DOC-04), so `classify_file` does not get it."""
    tenant_id, person = user["tenant_id"], user["salesperson_id"]
    file = files[0]
    if not file.get("path"):
        raise ValueError("the file reached the documents flow without a path: intake must put its bytes on disk")
    content = _read_file(file["path"])
    check = validate_file(file["mime"], content)
    if not check.ok:
        return _say(ResultType.NOT_DONE, reason=wording.rejection_reason(check.rejection))

    from staff_bot_v2 import documents_agent   # EXPERIMENT, off unless DOCUMENTS_SAVE_AGENT=1
    if documents_agent.save_enabled():
        return documents_agent.agent_save_step(conn, storage, agent_adapter or adapter, user, text, file, content, check.mime, conversation, reader)

    candidates = list_candidate_operations(conn, tenant_id, f"{text} {file['name']}", only_person=permissions.only_person(user))
    try:
        found = classify_file(conn, tenant_id, adapter, message_text=text, file_name=file["name"],
                              operations=candidates, salesperson_id=person)
        doc_type, operation_id = found.document_type, found.operation_id
    except llm.InvalidOutputError:
        doc_type, operation_id = None, None  # the file is kept and the person is asked

    if doc_type is not None and operation_id is not None:
        saved = save_document(conn, storage, tenant_id, operation_id=operation_id, doc_type=doc_type,
                              file_name=file["name"], uploaded_by=person, content=content, mime=check.mime)
        return _saved(conn, tenant_id, doc_type, operation_id, saved.already_had_it)

    saved = save_document(conn, storage, tenant_id, operation_id=None, doc_type=doc_type or DocumentType.OTHER,
                          file_name=file["name"], uploaded_by=person, content=content, mime=check.mime)
    return _ask_after_saving_pending(conn, user, saved.id, file["name"], doc_type, operation_id, focus_first(candidates, conversation))


# --- the way back in: an answered question ---

def _pending_type(conn, tenant_id: int, document_id: int) -> DocumentType | None:
    with conn.cursor() as cur:
        cur.execute("SELECT type FROM documents WHERE id = %s AND tenant_id = %s AND status = 'pending'",
                    (document_id, tenant_id))
        row = cur.fetchone()
    return None if row is None else DocumentType(row[0])


def answer(conn, storage, user: User, outcome: AnswerOutcome, base_url: str, reader=None) -> dict:
    """What an answered question leads to. The value comes from the options WE stored in the row
    (an operation id, a document id, a type), never from the person's words directly."""
    tenant_id, person = user["tenant_id"], user["salesperson_id"]
    subject, kind, chosen = outcome.subject, outcome.kind, outcome.answer["value"]

    if subject.get("purpose") == "send":
        if kind == QuestionKind.WHICH_OPERATION:
            wanted = DocumentType(subject["document_type"]) if subject.get("document_type") else None
            return deliver_step(conn, user, int(chosen), wanted, base_url)
        if kind == QuestionKind.WHICH_DOCUMENT:
            return send_document(conn, user, int(subject["operation_id"]), int(chosen), has_more=False, base_url=base_url)

    if subject.get("purpose") == "quote_kind":
        return _answer_quote_kind(conn, storage, user, subject, str(chosen), reader)

    if subject.get("purpose") == "save":
        document_id = int(subject["document_id"])
        current = _pending_type(conn, tenant_id, document_id)
        if current is None:  # attached or deleted meanwhile
            return _say(ResultType.NOT_DONE, reason="ese archivo ya no está esperando dueño.")
        if kind == QuestionKind.DOCUMENT_TYPE:
            current = DocumentType(chosen)
            set_pending_document_type(conn, tenant_id, document_id, current, changed_by=person)
            if subject.get("operation_id") is None:
                candidates = list_candidate_operations(conn, tenant_id, subject.get("file_name", ""), only_person=permissions.only_person(user))
                return _ask_after_saving_pending(conn, user, document_id, subject["file_name"], current, None, candidates)
            operation_id = int(subject["operation_id"])
        elif kind == QuestionKind.WHICH_OPERATION:
            if str(chosen).startswith(DRAFT_PREFIX):
                return keep_for_draft(conn, user, document_id, int(str(chosen)[len(DRAFT_PREFIX):]), current, reader)
            operation_id = int(chosen)
        else:
            raise ValueError(f"unexpected question kind for a saved file: {kind}")
        saved = attach_pending_document(conn, storage, tenant_id, document_id, operation_id, attached_by=person)
        return _saved(conn, tenant_id, current, operation_id, saved.already_had_it)

    raise ValueError(f"a {FLOW} question with no known purpose: {subject}")


# --- the graph ---

def make_documents(get_conn, adapter: llm.ProviderAdapter, storage, *, base_url: str, agent_adapter: llm.ProviderAdapter | None = None, reader_adapter: llm.ProviderAdapter | None = None):
    """The (uncompiled) `StateGraph` of the subgraph. Everything is given by the caller: the
    connection (never in the state), the model, the storage, and the public address the signed
    links are built on."""
    from langgraph.graph import END, START, StateGraph

    from staff_bot_v2 import documents_agent   # EXPERIMENT, off unless DOCUMENTS_AGENT=1 (document 09, «Experiment: documents as an agent»)

    def _wording_text(state: State) -> str:
        return (state.get("context") or {}).get("queued_text") or state["input"].get("text", "")

    def _guarded(state: State, run) -> dict:
        try:
            return run()
        except (spend.BudgetExceeded, spend.ProviderCapError) as error:
            control = dict(state.get("control") or {})
            control["errors"] = [*control.get("errors", []), f"documents: {type(error).__name__}"]
            return {**_say(ResultType.NOT_AVAILABLE), "control": control}

    def send(state: State) -> dict:
        if documents_agent.enabled():
            return _guarded(state, lambda: documents_agent.agent_send_step(get_conn(), agent_adapter or adapter, state["user"], _wording_text(state), base_url,
                                                                           conversation_of(get_conn(), state["user"], state)))
        return _guarded(state, lambda: send_step(get_conn(), adapter, state["user"], _wording_text(state), base_url, conversation_of(get_conn(), state["user"], state)))

    def save(state: State) -> dict:
        files = state["input"].get("files") or []
        update = _guarded(state, lambda: save_step(get_conn(), storage, adapter, state["user"],
                                                   _wording_text(state), files, conversation_of(get_conn(), state["user"], state), agent_adapter,
                                                   kept_reader(get_conn(), reader_adapter, storage, state["user"], register_flow.local_today(state)) if reader_adapter else None))
        if len(files) > 1:  # said, never silently dropped
            note = wording.text_messages(
                f"Recibí {len(files)} archivos y solo guardé el primero. Mándame los demás uno por uno.")
            update["output"] = [*(update.get("output") or []), *[m.model_dump() for m in note]]
        return update

    def by_request(state: State) -> str:
        first = (state.get("requests") or [None])[0]
        if first == SEND_REQUEST:
            return "send"
        if first == SAVE_REQUEST:
            return "save"
        raise ValueError(f"the documents subgraph got request {first!r}; it handles {SAVE_REQUEST} and {SEND_REQUEST}")

    graph = StateGraph(State)
    graph.add_node("send", send)
    graph.add_node("save", save)
    graph.add_conditional_edges(START, by_request, ["send", "save"])
    graph.add_edge("send", END)
    graph.add_edge("save", END)
    return graph
