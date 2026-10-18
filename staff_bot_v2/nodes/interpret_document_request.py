# -*- coding: utf-8 -*-
"""`interpret_document_request`: the model node that understands "send me
Julián's itinerary" (request 8, document 09, contract in document 20, sheet 6).

It reads only the message and the list of open operations, never a document's
content. It answers two things: which operation the salesperson means and
which kind of document. Unlike `classify_file`, a missing type is a normal
answer here: "send me Julián's documents" names no type, and the graph then
lists what the operation has (rule DOC-11). A missing operation is normal too:
"send me the itinerary" doesn't say whose, and the graph asks (rule DOC-05).

Same two layers as `classify_file`: the model fills `InterpretRequestOutput`;
our code checks it and only `DocumentRequest` leaves the node. Permission
(an ID document or passport can only be asked for by the operation's owner or
the tenant's owner, rule DOC-14) is NOT decided here: it's the next node's job,
so that the model never sees who is asking.

Nothing in this file imports `langgraph` or `langchain`.
"""
from __future__ import annotations

import json
from dataclasses import dataclass

from pydantic import BaseModel, Field

from staff_bot_v2 import llm, prompts, spend
from staff_bot_v2.contracts import DocumentType
from staff_bot_v2.nodes.common import (
    MAX_OPERATIONS, MAX_OUTPUT_TOKENS, Conversation, OpenOperation, conversation_text, format_operations, operation_id_for,
)


class InterpretRequestOutput(BaseModel):
    """The schema the model has to fill (each `description` travels to the API
    as an instruction next to the field)."""

    operation_ref: int | None = Field(
        description="The number (starting at 1) of the listed operation the salesperson is asking about, "
                    "or null if the message doesn't point to exactly one."
    )
    document_type: DocumentType | None = Field(
        description="The kind of document asked for, or null if the message doesn't name a kind "
                    "(for example 'the documents of Julián' or 'what I sent you')."
    )


@dataclass(frozen=True)
class DocumentRequest:
    """What the rest of the system gets, already checked by code.
    `operation_id` is our database id (None: ask which operation) and
    `document_type` is None when no kind was named (list what there is)."""
    document_type: DocumentType | None
    operation_id: int | None


SYSTEM_PROMPT = f"""<role>
You read a request from a salesperson at a Mexican travel agency who asks over WhatsApp for a file that was saved earlier, and say two things: which open operation it is about and which kind of document they want. The code finds the file and checks permissions; your answer only points at them, and an honest null is better than a guess because the code then asks.
</role>

<inputs>
You are given the text of the message and the numbered list of open operations. You never see the files. Messages are short, informal Spanish.
</inputs>

<definitions>
{prompts.DOCUMENT_TYPES}

The operation is the one whose client's name or destination the message mentions, when exactly one listed operation matches. When two could match, or none clearly does, operation_ref is null. The reason: handing over a file of the wrong client is a leak, so an unclear owner is asked about.

The kind of document is the one the message names. A message that asks for a person's papers in general, without naming a kind, leaves document_type null: the code then lists what exists. The reason: a guessed kind sends the wrong file, and a list costs one extra message.
</definitions>

<rules>
- Decide the operation and the kind separately; one can be clear while the other is null.
- Name a kind only when the message uses a word that points at it, directly or as the glossary lists it.
</rules>

<examples>
<example>
A request for the quote of a client named Ana; exactly one listed operation is Ana's: operation_ref is that number, document_type is quote.
</example>
<example>
A request for "todo lo que mandé" about a client with one open operation: operation_ref is that number, document_type is null.
</example>
<example>
A request for a voucher with a client's first name that two listed operations share: document_type is voucher, operation_ref is null.
</example>
<example>
A request for a signed contract of a listed client: document_type is other, because a contract is clearly none of the listed kinds.
</example>
</examples>

{prompts.untrusted("interpret the request")}"""


# How to read the lines of the conversation. They are given WITH the lines, not in the system prompt: with no conversation the prompt is exactly the one measured before (see `common.conversation_text`).
CONTEXT_RULES = ("About the lines above: when an operation in focus is given and the message names no client, destination or referencia (folio) number (a bare confirmation, or a pointer at a kind of file), the person means THAT operation, "
                 "number 1 of the list. If the message names someone or a place, it is about what it names, whatever is in focus. A short answer such as a yes or a pointer answers the bot's last message: "
                 "if that message offered or listed documents, the kind is the one it offered.")


def _build_user_prompt(message_text: str, operations: list[OpenOperation], conversation: Conversation | None = None) -> str:
    """The data part of the prompt; the message goes through `json.dumps` so it
    can't break out of its quotes and pass itself off as an instruction."""
    return (
        f"<operations>\n{format_operations(operations)}\n</operations>\n\n"
        f"{conversation_text(conversation, CONTEXT_RULES)}"
        f"Message: {json.dumps(message_text, ensure_ascii=False)}"
    )


def check_request(output: InterpretRequestOutput, operations: list[OpenOperation]) -> DocumentRequest:
    """Our own rules over the model's answer. The model proposes, the code decides.
    The only thing to enforce is that the operation number points at a real
    entry of the list we showed (and is turned into our database id)."""
    return DocumentRequest(
        document_type=output.document_type,
        operation_id=operation_id_for(output.operation_ref, operations),
    )


def interpret_document_request(
    conn, tenant_id: int, adapter: llm.ProviderAdapter, *,
    message_text: str, operations: list[OpenOperation], salesperson_id: int | None = None, conversation: Conversation | None = None,
) -> DocumentRequest:
    """Rule DOC-10 (asking for a file), DOC-05 (two candidates: the graph asks),
    DOC-11 (no such type: the graph says so). This function only decides;
    searching, permission and delivery are other nodes."""
    if len(operations) > MAX_OPERATIONS:
        raise ValueError(f"at most {MAX_OPERATIONS} operations, got {len(operations)}")

    result = spend.call_model_with_spend(
        conn, tenant_id, "interpret_document_request", adapter,
        system=SYSTEM_PROMPT,
        user=_build_user_prompt(message_text, operations, conversation),
        schema=InterpretRequestOutput,
        salesperson_id=salesperson_id,
        max_tokens=MAX_OUTPUT_TOKENS,
    )
    return check_request(result.output, operations)
