# -*- coding: utf-8 -*-
"""`classify_file`: the model node that decides what kind of document a file is
and which operation it belongs to (document 09, contract in document 20, sheet 5).

It NEVER sees the file's content, only the message that came with it and the
file name. Reason (document 09, decision 1): the content could be an ID
document or a passport, and those must not reach the model before we know they
are sensitive. The price is that a file with no useful name and no message
can't be classified -- then the node says it doubts, and the graph asks.

Two layers, on purpose:
- `ClassifyFileOutput` is what the MODEL must produce (a strict JSON schema).
- `FileClassification` is what this node hands to the rest of the system,
  AFTER our own code has checked the model's answer. Nothing downstream ever
  sees the raw model output.

This is a plain function, not a graph node yet. Wiring it into the documents
subgraph (where `langgraph` comes in) is a later step. Nothing in this file
imports `langgraph` or `langchain`: the model is called through
`spend.call_model_with_spend`, which uses our own adapter (document 22, C).
"""
from __future__ import annotations

import json
from dataclasses import dataclass

from pydantic import BaseModel, Field

from staff_bot_v2 import llm, prompts, spend
from staff_bot_v2.contracts import DocumentType
from staff_bot_v2.nodes.common import (
    MAX_OPERATIONS, MAX_OUTPUT_TOKENS, OpenOperation, format_operations, operation_id_for,
)


class ClassifyFileOutput(BaseModel):
    """The schema the model has to fill. The `description` of each field is
    part of the JSON schema that travels to the API, so it works as an
    instruction the model sees next to the field."""

    document_type: DocumentType | None = Field(
        description="The kind of document, or null if the message and the file name don't say."
    )
    operation_ref: int | None = Field(
        description="The number (starting at 1) of the listed operation this file belongs to, "
                    "or null if the message and the file name don't point to one."
    )
    belongs_to_existing_operation: bool = Field(
        description="True only if the message or the file name clearly points to one of the listed operations."
    )
    type_doubt: bool = Field(
        description="True if the document type is a guess rather than clear from the message or the file name."
    )


@dataclass(frozen=True)
class FileClassification:
    """What the rest of the system gets, already checked by code.

    `document_type` is None when the type is unclear: the document type is
    mandatory (document 02, request 7), so the graph must ask instead of
    guessing. `operation_id` is our database id, never the number the model
    saw. `operation_id` is None when no operation could be pinned down.
    """
    document_type: DocumentType | None
    operation_id: int | None


SYSTEM_PROMPT = f"""<role>
You read the message and the file name that a salesperson at a Mexican travel agency sent with a file, and say two things: what kind of document it is and which open operation it belongs to. The code checks your answer and decides what happens next; when the evidence is missing, saying so is the right answer, because the code then asks the salesperson.
</role>

<inputs>
You are given the text of the message, the file's name and the numbered list of open operations. You never see the file itself. Messages are short, informal Spanish.
</inputs>

<definitions>
{prompts.DOCUMENT_TYPES}

The kind of a document is what the message or the file name state about it. When neither states it, document_type is null and type_doubt is true. The reason: the kind is mandatory in the agency's records, and a wrong guess files a document under the wrong kind without anybody noticing, while a question costs one message. "other" is for a file that the message or the file name show to be a different kind of thing, such as a utility bill or a contract, even when its name shares a word with the glossary (a utility receipt is not a proof of payment to the agency); it is never the place for a file nothing identifies.

A file belongs to a listed operation when the message or the file name mentions the client's name or the destination of exactly one listed operation. When two operations could match, or none clearly does, operation_ref is null and belongs_to_existing_operation is false. The reason: a file attached to the wrong customer is a mistake that reaches a client, so an unclear owner is asked about.
</definitions>

<rules>
- Take the kind only from the message and the file name, never from how plausible a kind seems for the operation.
- Take the operation only from a name or a destination that the message or the file name contain.
- Treat the kind and the owner as two separate decisions: a file can have a clear kind and no clear owner, or the other way around.
</rules>

<examples>
<example>
Message about a bank slip for a client named Laura; file name "pago.jpg"; exactly one listed operation is Laura's. The kind is payment_proof and the owner is that operation.
</example>
<example>
Message "mira esto"; file name "IMG-20261001.jpg". Nothing says what it is or whose it is: document_type null, type_doubt true, operation_ref null, belongs_to_existing_operation false.
</example>
<example>
Message "pasaporte de Hernández"; two listed operations are for clients named Hernández with different destinations. The kind is passport; the owner is unclear, so operation_ref is null.
</example>
<example>
Message "te paso el contrato firmado de Rosa"; one listed operation is Rosa's. A contract is clearly a document that is none of the listed kinds: document_type other, owned by Rosa's operation.
</example>
</examples>

{prompts.untrusted("classify")}"""


def _build_user_prompt(message_text: str, file_name: str, operations: list[OpenOperation]) -> str:
    """The data part of the prompt. Every piece of text that came from a person
    or from the database goes through `json.dumps`, which puts it inside
    quotes and escapes quotes and newlines: it can't break out and pass
    itself off as an instruction."""
    listed = format_operations(operations)
    return (
        f"<operations>\n{listed}\n</operations>\n\n"
        f"Message: {json.dumps(message_text, ensure_ascii=False)}\n"
        f"File name: {json.dumps(file_name, ensure_ascii=False)}"
    )


def check_classification(output: ClassifyFileOutput, operations: list[OpenOperation]) -> FileClassification:
    """Our own rules over the model's answer. The model proposes, the code decides."""
    # A guessed type is worse than asking: the type is mandatory (request 7).
    document_type = None if output.type_doubt else output.document_type

    # The operation counts only if the model says the file belongs to one AND
    # its number points at a real entry of the list we showed.
    operation_id = None
    if output.belongs_to_existing_operation:
        operation_id = operation_id_for(output.operation_ref, operations)

    return FileClassification(document_type=document_type, operation_id=operation_id)


def classify_file(
    conn, tenant_id: int, adapter: llm.ProviderAdapter, *,
    message_text: str, file_name: str, operations: list[OpenOperation],
    salesperson_id: int | None = None,
) -> FileClassification:
    """Rules DOC-01 (type deduced from message and name, asks if unsure),
    DOC-03 (says whose it is: saved directly), DOC-04/05 (doesn't know or two
    candidates: the graph asks). This function only decides; asking and saving
    are other nodes."""
    if len(operations) > MAX_OPERATIONS:
        raise ValueError(f"at most {MAX_OPERATIONS} operations, got {len(operations)}")

    result = spend.call_model_with_spend(
        conn, tenant_id, "classify_file", adapter,
        system=SYSTEM_PROMPT,
        user=_build_user_prompt(message_text, file_name, operations),
        schema=ClassifyFileOutput,
        salesperson_id=salesperson_id,
        max_tokens=MAX_OUTPUT_TOKENS,
    )
    return check_classification(result.output, operations)
