# -*- coding: utf-8 -*-
"""EXPERIMENT (2026-10-03, Edgar): the "send me a file" request (8) as a small agent instead of the interpret-then-code path of `documents_flow.send_step`. OFF unless `DOCUMENTS_AGENT=1`.

Why: three failures in one day had the same shape (a node that decides from the message without the conversation). The sources opened that day (Anthropic, «Building effective agents»; OpenAI, «A practical guide to
building agents»; Shopify Sidekick) say a single model with tools and the conversation is the simplest design while the tools are few (here: four), and that what is dangerous stays in code. This file tests
that on ONE subgraph, with the same inputs the current path gets, so the comparison measures the structure and not the information.

What it is: a loop of at most `MAX_ROUNDS` steps. Each step the model calls ONE tool (`find_operations`, `list_documents`, `send_document`, `reply`) and sees the result before the next one. The tools are thin
wrappers over code that already exists: the candidate search (`find_operation.list_candidate_operations`), the inventory (`choose_document`), and `documents_flow.deliver_step`, which is where the permission check,
the choice between several documents, the signed link and the delivery record happen. The model never decides a permission, a tenant or an id: it names a NUMBER from a list the code built, and the code maps it.

SAVING (added 2026-10-04, Edgar: "convert everything to an agent that invokes tools; only the riskiest actions go through code"): with `DOCUMENTS_SAVE_AGENT=1` (its own switch: the send agent above measured worse), request 7 is an agent (`agent_save_step`). The file is stored
first, as pending and with no owner; the agent calls ONE tool: `assign(target, kind)` (the person's words say whose it is), `ask(kind)` (the code opens the STORED question with buttons) or `reply`. The targets include the sales and quotes
still being registered (a draft is not an operation, so before this the question «¿De quién es?» could not name the sale whose itinerary had just arrived: real chat, 2026-10-03). A typed answer that no option matches by itself
(«es de la venta que estoy registrando») is read by `interpret_owner_reply`, which only turns the words into the NUMBER of a stored option: the value still comes from the options the code stored. Nothing here writes money or sends anything
outside; giving a file to an owner is reversible, and the permission to SEE a file stays in `check_permission`.

What it is NOT: it does not change any other subgraph. Declared deviation from document 09 (the node `interpret_document_request`, `classify_file` and the fixed path are replaced while the flag is on); to be kept or deleted by the
measurement in document 09, «Experiment: documents as an agent».

Nothing in this file imports `langgraph` or `langchain`.
"""
from __future__ import annotations

import json
import os
from typing import Literal

from pydantic import BaseModel, Field

from staff_bot_v2 import permissions
from staff_bot_v2 import llm, prompts, spend
from staff_bot_v2.contracts import DocumentType, ResultType, User
from staff_bot_v2.documents_flow import (DRAFT_PREFIX, FLOW, _ask_after_saving_pending, _ask_which_operation_to_send, _operation_options, _say, _saved, deliver_step,
                                         draft_options, keep_for_draft)
from staff_bot_v2.nodes.ask_for_data import Option, QuestionKind, Reply, match_option
from staff_bot_v2.nodes.save_document import attach_pending_document, save_document, set_pending_document_type
from staff_bot_v2.nodes.check_permission import can_see_sensitive
from staff_bot_v2.nodes.choose_document import choose_document
from staff_bot_v2.nodes.common import MAX_OUTPUT_TOKENS, Conversation, OpenOperation, conversation_text, focus_first, format_operations
from staff_bot_v2.nodes.find_operation import find_operation, list_candidate_operations

ENV_FLAG = "DOCUMENTS_AGENT"                 # the «send me a file» agent (request 8): measured WORSE than the fixed path (document 09), off
SAVE_ENV_FLAG = "DOCUMENTS_SAVE_AGENT"       # the «whose is this file» agent (request 7): measured better, its own switch
NODE = "documents_agent"
MAX_ROUNDS = 4
MAX_REPLY_CHARS = 600


def enabled() -> bool:
    return os.environ.get(ENV_FLAG, "").strip() == "1"


def save_enabled() -> bool:
    return os.environ.get(SAVE_ENV_FLAG, "").strip() == "1"


class AgentStep(BaseModel):
    tool: Literal["find_operations", "list_documents", "send_document", "ask_which", "reply"] = Field(
        description="The ONE tool to call now. find_operations: look for operations. list_documents: see what is saved for one. send_document: hand over the file (ends your work). ask_which: you cannot tell which operation it is, the code asks the person with buttons (ends your work). reply: say something that is not a question about which operation (ends your work).")
    words: str | None = Field(description="find_operations only: the client, destination or referencia (folio) number to look for, as the person wrote it. Null otherwise.")
    operation_number: int | None = Field(description="list_documents and send_document: the NUMBER of the operation in the latest numbered list. Null otherwise.")
    document_type: DocumentType | None = Field(description="send_document and ask_which: the kind of document the person asked for; null if they named none. Null otherwise.")
    text: str | None = Field(description="reply only: what to tell the person, in Mexican Spanish, short, plain text (a question must be ONE short question). Null otherwise.")


_TYPES = prompts.DOCUMENT_TYPES

SYSTEM_PROMPT = f"""<role>
You help a salesperson at a Mexican travel agency over WhatsApp with ONE thing: handing them a file that was saved for one of their operations (a sale or a quote). You work in steps: at each step you call exactly ONE tool and you see its result before the next step.
</role>

<inputs>
You are given a first numbered list of operations, sometimes the operation in focus and the bot's last messages, and the message. Messages are short, informal Spanish.
</inputs>

<definitions>
{_TYPES}

Tools:
- find_operations(words): look for operations by client name, destination or referencia (folio) number. The result is a numbered list.
- list_documents(operation_number): what kinds of documents are saved for that operation (only counts).
- send_document(operation_number, document_type): hand over the file; if there are several it asks which, and if there is none it says so. This ENDS your work. document_type is null if the person named no kind.
- ask_which(document_type): you cannot tell WHICH operation the person means (the numbered list has several that could fit, or none does): the code asks them with buttons built from the list. This ENDS your work. document_type is null if the person named no kind.
- reply(text): tell the person something that is not a question about which operation (for example, that what they ask is not a file). This ENDS your work.
</definitions>

<rules>
- The operation in focus and the bot's last messages tell what is being talked about: a short message that only points at a kind of file or at "it" refers to that operation, and a bare yes answers the bot's last message. When the message names a client, a place or a referencia (folio) number, it is about what it names, whatever is in focus.
- Never choose between operations that could both fit: use ask_which and not a question written with reply (an answer to a written question is not remembered; an answer to ask_which is).
- Use only the numbers of the latest list: an invented number hands a file to the wrong customer.
- If the person asks for something that is not a file, say so with reply.
</rules>

<examples>
<example>
The message asks for the itinerary of a client who is exactly one operation of the list: send_document with that number and the kind itinerary.
</example>
<example>
The message asks for a voucher and the list has two operations that fit: ask_which with document_type voucher.
</example>
<example>
The message asks for the documents of a client without naming a kind: list_documents, then send or ask as the counts say.
</example>
</examples>

{prompts.untrusted("do what the person asked about getting a file")}"""


def _inventory(conn, user: User, operation_id: int) -> str:
    op = find_operation(conn, user["tenant_id"], operation_id)
    if op is None:
        return "no such operation"
    choice = choose_document(conn, user["tenant_id"], op.id, None, include_sensitive=can_see_sensitive(user, op))
    return ", ".join(f"{kind.value}: {count}" for kind, count in choice.available) or "nothing saved"


def agent_send_step(conn, adapter: llm.ProviderAdapter, user: User, text: str, base_url: str, conversation: Conversation | None = None) -> dict:
    """The request, as a loop. Returns the same kind of update `documents_flow.send_step` does."""
    tenant_id = user["tenant_id"]
    operations: list[OpenOperation] = focus_first(list_candidate_operations(conn, tenant_id, text, only_person=permissions.only_person(user)), conversation)
    trace: list[str] = []
    for round_number in range(1, MAX_ROUNDS + 1):
        prompt = (f"Operations (numbered):\n{format_operations(operations)}\n\n{conversation_text(conversation)}Message: {json.dumps(text, ensure_ascii=False)}"
                  + (("\n\nSteps so far:\n" + "\n".join(trace)) if trace else ""))
        try:
            step = spend.call_model_with_spend(conn, tenant_id, NODE, adapter, system=SYSTEM_PROMPT, user=prompt, schema=AgentStep,
                                               salesperson_id=user["salesperson_id"], max_tokens=MAX_OUTPUT_TOKENS).output
        except llm.InvalidOutputError:
            return _say(ResultType.UNCLEAR)   # never guess a file to hand over
        number = step.operation_number
        chosen = operations[number - 1] if number is not None and 1 <= number <= len(operations) else None

        if step.tool == "reply":
            said = " ".join((step.text or "").split())[:MAX_REPLY_CHARS]
            return _say(ResultType.GENERAL_ANSWER, text=said) if said else _say(ResultType.UNCLEAR)
        if step.tool == "ask_which":
            return _ask_which_operation_to_send(conn, user, operations, step.document_type)   # the stored question with buttons: its answer is resolved by code (`documents_flow.answer`)
        if step.tool == "send_document":
            if chosen is None:
                trace.append(f"Step {round_number}: send_document({number}) -> invalid operation number; use a number of the latest list.")
                continue
            return deliver_step(conn, user, chosen.id, step.document_type, base_url)
        if step.tool == "list_documents":
            result = "invalid operation number; use a number of the latest list." if chosen is None else _inventory(conn, user, chosen.id)
            trace.append(f"Step {round_number}: list_documents({number}) -> {json.dumps(result, ensure_ascii=False)}")
            continue
        words = " ".join((step.words or "").split())[:200]
        operations = focus_first(list_candidate_operations(conn, tenant_id, words, only_person=permissions.only_person(user)), conversation) if words else operations
        trace.append(f"Step {round_number}: find_operations({json.dumps(words, ensure_ascii=False)}) -> the numbered list is now:\n{format_operations(operations)}")
    return _say(ResultType.UNCLEAR)   # out of steps: ask the person, never guess


# --- request 7: whose is this file (the file arrives; the owner may be a sale that is still being registered) ---

MAX_OWNER_ROUNDS = 2


class OwnerStep(BaseModel):
    tool: Literal["assign", "ask", "reply"] = Field(
        description="The ONE tool to call now. assign: the person's words say whose the file is, and the code gives it to that target. ask: the owner is not stated, the code asks with buttons. reply: the message is not about a file.")
    target_number: int | None = Field(description="assign only: the NUMBER of the target in the list. Null otherwise.")
    document_type: DocumentType | None = Field(description="assign and ask: the kind of document, or null if you cannot tell. Null with reply.")
    text: str | None = Field(description="reply only: what to tell the person, in Mexican Spanish, short, plain text. Null otherwise.")


OWNER_SYSTEM_PROMPT = f"""<role>
A file arrived from a salesperson at a Mexican travel agency over WhatsApp, and the code must know WHAT KIND of document it is and WHOSE it is. You call exactly ONE tool; the code gives the file to the target you name or asks the person with buttons.
</role>

<inputs>
You are given the numbered list of targets, the message and the file name, and sometimes lines of the earlier conversation. A target marked «en registro» is a sale or quote the person is still registering: it is not saved yet and has no referencia number. The others are saved operations. Messages are short, informal Spanish.
</inputs>

<definitions>
{prompts.DOCUMENT_TYPES}

Tools (call exactly ONE):
- assign(target_number, document_type): the person's words already say whose the file is.
- ask(document_type): the owner is NOT stated; the code asks. document_type is your reading of the kind, or null if you cannot tell.
- reply(text): only when the message is not about a file at all. Short, plain Spanish.

The owner is STATED only when the message or the file name names the client, the destination or a referencia (folio) number, or says the file is for the sale or quote being registered. The operation in focus, the bot's last message and who the file is "probably" about never state an owner.
</definitions>

<rules>
- When two targets could both fit, ask; guessing attaches a document to the wrong customer.
- Use only the numbers of the list.
- The kind is what the message or the file name state; null when neither does.
</rules>

<examples>
<example>
The message and the file name name a client who is exactly one target: assign that number with the kind they state.
</example>
<example>
The message only says "te mando esto" and the file name is a number: ask, document_type null.
</example>
<example>
Two targets share the client's first name and the message gives only that name: ask.
</example>
<example>
The message says the file is for the sale being registered and exactly one target is marked «en registro»: assign that number.
</example>
</examples>

{prompts.untrusted("decide whose the file is and what kind it is")}"""


def _numbered(options: list[Option]) -> str:
    return "\n".join(f"{i}. {o.label} — {o.description}" if o.description else f"{i}. {o.label}" for i, o in enumerate(options, start=1))


def agent_save_step(conn, storage, adapter: llm.ProviderAdapter, user: User, text: str, file: dict, content: bytes, mime: str, conversation: Conversation | None = None, reader=None) -> dict:
    """The file is stored first, as pending and with no owner (so a model failure never loses it), then the agent says whose it is. `assign` goes through the same code as an answered question
    (`attach_pending_document`, or `keep_for_draft` when the owner is a sale being registered); `ask` opens the stored question with buttons, and its options include the drafts."""
    tenant_id, person = user["tenant_id"], user["salesperson_id"]
    saved = save_document(conn, storage, tenant_id, operation_id=None, doc_type=DocumentType.OTHER, file_name=file["name"], uploaded_by=person, content=content, mime=mime)
    candidates = focus_first(list_candidate_operations(conn, tenant_id, f"{text} {file['name']}", only_person=permissions.only_person(user)), conversation)
    options = [*draft_options(conn, tenant_id, person), *_operation_options(conn, tenant_id, candidates)]
    trace: list[str] = []
    for round_number in range(1, MAX_OWNER_ROUNDS + 1):
        prompt = (f"Targets (numbered):\n{_numbered(options) or '(none)'}\n\n{conversation_text(conversation)}Message: {json.dumps(text, ensure_ascii=False)}\nFile name: {json.dumps(file['name'], ensure_ascii=False)}"
                  + (("\n\nSteps so far:\n" + "\n".join(trace)) if trace else ""))
        try:
            step = spend.call_model_with_spend(conn, tenant_id, NODE, adapter, system=OWNER_SYSTEM_PROMPT, user=prompt, schema=OwnerStep,
                                               salesperson_id=person, max_tokens=MAX_OUTPUT_TOKENS).output
        except llm.InvalidOutputError:
            break   # the file is kept and the person is asked: never a guessed owner
        if step.tool == "reply":
            said = " ".join((step.text or "").split())[:MAX_REPLY_CHARS]
            return _say(ResultType.GENERAL_ANSWER, text=said) if said else _say(ResultType.UNCLEAR)
        if step.tool == "assign":
            number = step.target_number
            if number is None or not 1 <= number <= len(options):
                trace.append(f"Step {round_number}: assign({number}) -> invalid target number; use a number of the list.")
                continue
            if step.document_type is None:
                break   # an owner without a kind: the person is asked the kind (stored question, fixed list)
            chosen = options[number - 1].value
            if chosen.startswith(DRAFT_PREFIX):
                return keep_for_draft(conn, user, saved.id, int(chosen[len(DRAFT_PREFIX):]), step.document_type, reader)
            set_pending_document_type(conn, tenant_id, saved.id, step.document_type, changed_by=person)
            attached = attach_pending_document(conn, storage, tenant_id, saved.id, int(chosen), attached_by=person)
            return _saved(conn, tenant_id, step.document_type, int(chosen), attached.already_had_it)
        if step.document_type is not None:
            set_pending_document_type(conn, tenant_id, saved.id, step.document_type, changed_by=person)   # the kind it read is kept with the waiting file
        return _ask_after_saving_pending(conn, user, saved.id, file["name"], step.document_type, None, candidates)
    return _ask_after_saving_pending(conn, user, saved.id, file["name"], None, None, candidates)


class OwnerChoice(BaseModel):
    option_number: int | None = Field(description="The NUMBER of the option the person's message answers, or null if it names none of them, could be two of them, or is not an answer to the question.")


OWNER_REPLY_SYSTEM_PROMPT = f"""<role>
A salesperson at a Mexican travel agency was asked, over WhatsApp, whose a file is. They answered in their own words. You decide which numbered option they mean; the code turns your number into the stored option.
</role>

<inputs>
You are given the question, the numbered options and the message. An option marked «en registro» is the sale or quote they are registering right now.
</inputs>

<definitions>
option_number is the number of the option the message answers. A message that points at what they are doing right now (the registration in progress) means the option marked «en registro» when exactly one option is marked so.
</definitions>

<rules>
- When the answer names none of the options, could fit two of them, or is not an answer to the question, option_number is null. The reason: a guessed owner attaches a document to the wrong customer, and a null only makes the bot ask again.
</rules>

<examples>
<example>
Options 1 Julián a Cancún and 2 Marisol a Cozumel; the message says Marisol: option 2.
</example>
<example>
Options 1 and 2 are both Duarte; the message says Duarte: null.
</example>
<example>
Option 3 is marked «en registro» and the only one so; the message says it is for the one being done now: option 3.
</example>
<example>
The message talks about something unrelated to the file: null.
</example>
</examples>

{prompts.untrusted("pick an option")}"""


def interpret_owner_reply(conn, adapter: llm.ProviderAdapter, user: User, question_id: int, text: str, conversation: Conversation | None = None) -> Reply | None:
    """A typed answer to «¿De quién es este archivo?» that no option matches by itself («es de la venta que estoy registrando»): the model reads the words against the stored options and the answer goes back as the
    NUMBER of that option, so the value still comes from the options the code stored. None when the question is not one of ours, when the plain matching already understands the words, or when the model cannot say."""
    tenant_id, person = user["tenant_id"], user["salesperson_id"]
    with conn.cursor() as cur:
        cur.execute("SELECT data, options FROM pending_questions WHERE id = %s AND tenant_id = %s AND vendedor_id = %s AND status = 'open' AND (expires_at IS NULL OR expires_at > now())", (question_id, tenant_id, person))
        row = cur.fetchone()
    conn.commit()
    if row is None:
        return None
    data, raw_options = row
    subject = data.get("subject", {})
    if data.get("kind") != QuestionKind.WHICH_OPERATION.value or subject.get("flow") != FLOW or subject.get("purpose") != "save" or not subject.get("agent"):
        return None
    options = [Option(**o) for o in (raw_options or [])]
    if not options or match_option(Reply(text=text), options, question_id) is not None:
        return None
    prompt = f"Question: whose is the file «{subject.get('file_name', 'el archivo')}»?\nOptions (numbered):\n{_numbered(options)}\n\n{conversation_text(conversation)}Message: {json.dumps(text, ensure_ascii=False)}"
    try:
        choice = spend.call_model_with_spend(conn, tenant_id, NODE, adapter, system=OWNER_REPLY_SYSTEM_PROMPT, user=prompt, schema=OwnerChoice,
                                             salesperson_id=person, max_tokens=MAX_OUTPUT_TOKENS).output.option_number
    except llm.InvalidOutputError:
        return None
    return Reply(text=str(choice)) if choice is not None and 1 <= choice <= len(options) else None
