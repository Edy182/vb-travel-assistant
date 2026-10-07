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


@dataclass(frozen=True)
class Conversation:
    """What was JUST said, for a node that reads the person's words (Edgar, 2026-10-03: «sí, el itinerario» after the bot offered one was not understood because this node saw only the message).
    `recent_bot` and `previous_user` are newest first and come from `read_context` (the same window as the router's); `focus` is (client, destination) of the operation the bot's last message
    was about and `focus_id` its id (`focus.in_focus`). Everything in it is shown to the model as DATA, inside quotes."""
    recent_bot: tuple[str, ...] = ()
    previous_user: tuple[str, ...] = ()
    focus: tuple[str, str] | None = None
    focus_id: int | None = None


def conversation_text(conversation: "Conversation | None", rules: str = "") -> str:
    """The lines a prompt gets, or "" when there is nothing recent: without a conversation the prompt is exactly what it was before, SYSTEM prompt included. That is why `rules` (how this node reads the
    lines) travel here, in the user part and only when there is something to read, and not in the node's system prompt: a sentence about «the operation in focus» that is always there made the documents reader
    pick the first operation of the list when nothing was in focus (measured 2026-10-03: `send_no_name_asks_then_delivers` went from 3 of 3 to 0 of 3). The wording is the planner's own (`plan_query`), so every node says it the same way."""
    if conversation is None:
        return ""
    text = ""
    if conversation.recent_bot:
        text += f"The bot's last messages, newest first: {json.dumps(list(conversation.recent_bot), ensure_ascii=False)}\n"
    if conversation.previous_user:
        text += f"The person's previous messages, newest first: {json.dumps(list(conversation.previous_user), ensure_ascii=False)}\n"
    if conversation.focus:
        text += f"Operation in focus (the one being talked about): client {json.dumps(conversation.focus[0], ensure_ascii=False)}, destination {json.dumps(conversation.focus[1], ensure_ascii=False)}\n"
    if not text:
        return ""
    block = f"<conversation>\n{text}</conversation>\n"      # tagged like every block of data of a turn (document 40)
    return f"{block}<how_to_read_the_conversation>\n{rules}\n</how_to_read_the_conversation>\n" if rules else block


def known_text(conversation: "Conversation | None") -> str:
    """The words of the conversation a REFERENT (a supplier, an operation) may be copied from when the message names none: what the bot said and the operation in focus. Never used for a phone, an email
    or a value: those must be in the message itself."""
    if conversation is None:
        return ""
    return " ".join([*conversation.recent_bot, *(conversation.focus or ())])


def focus_first(operations: "list[OpenOperation]", conversation: "Conversation | None") -> "list[OpenOperation]":
    """The operation in focus first in the list a node shows (added if the name search left it out), the rest as they were, never more than `MAX_OPERATIONS`."""
    if conversation is None or conversation.focus_id is None or conversation.focus is None:
        return operations
    first = OpenOperation(conversation.focus_id, conversation.focus[0], conversation.focus[1])
    return [first, *[op for op in operations if op.id != conversation.focus_id]][:MAX_OPERATIONS]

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
