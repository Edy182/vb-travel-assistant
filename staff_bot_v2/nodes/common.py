# -*- coding: utf-8 -*-
"""Pieces shared by the model nodes of the documents subgraph
(`classify_file`, `interpret_document_request`). Kept in one place so the two
nodes can't drift apart on how operations are shown to the model or on the
limits."""
from __future__ import annotations

import json
from dataclasses import dataclass


@dataclass(frozen=True)
class OpenOperation:
    """One open operation, as a node shows it to the model: just enough to
    recognize it by client name or destination. `id` never goes to the model."""
    id: int
    client: str
    destination: str


MAX_OPERATIONS = 10  # document 20, sheets 5 and 6: "up to 10"

# A ceiling, not a spend: the model is only billed for what it generates. It is
# generous on purpose because reasoning models spend output tokens THINKING
# before they answer: at 200, gpt-5-nano used 192 of them thinking and returned
# an empty answer (measured 2026-09-28); with 1000 it used 640 of 703.
MAX_OUTPUT_TOKENS = 2048


def format_operations(operations: list[OpenOperation]) -> str:
    """The numbered list the model sees. The model answers with the NUMBER
    (starting at 1), never with a database id. Text from the database goes
    through `json.dumps`, which puts it inside quotes and escapes quotes and
    newlines: a client name can't pass itself off as an instruction."""
    if not operations:
        return "(none)"
    return "\n".join(
        f"{i}. client: {json.dumps(op.client, ensure_ascii=False)}, "
        f"destination: {json.dumps(op.destination, ensure_ascii=False)}"
        for i, op in enumerate(operations, start=1)
    )


def operation_id_for(ref: int | None, operations: list[OpenOperation]) -> int | None:
    """Turns the model's number into our database id, or None if there is no
    number or it points outside the list we showed. Out of range is ignored,
    not trusted and not turned into an error."""
    if ref is not None and 1 <= ref <= len(operations):
        return operations[ref - 1].id
    return None
