# -*- coding: utf-8 -*-
"""EXPERIMENT (2026-10-05, Edgar): the cancel path (request 6) read by an agent instead of `interpret_reason`. OFF unless `CANCEL_AGENT=1`. Built like the change, payment and reminder agents.

What it is: ONE decision per turn, three terminal tools, no read tools:
- `propose(reading)`: what the person wants (cancel, delete, reactivate, or an answer to «why») and the reason if the message gives one. The normal case. The code does what it always did: the reason comes from the closed
  list, «Error de captura» counts only if the person said it (CAN-07), cancelling ALWAYS asks for confirmation (CAN-02), deleting is explained and not done (CAN-08), reactivating is the owner's (CAN-05), the version is compared
  at the write.
- `ask(reading, question)`: the person's words do not say what they want or why. The agent WRITES one short question; the code puts it in front of the same numbered list of reasons (`change_flow._ask_reason`, a stored
  question), so the answer is read alone with the list in front.
- `reply(text)`: the message is not about cancelling, or it cannot tell: its own words. Nothing is cancelled.

What the model never decides: that something is cancelled (the confirmation does), a reason outside the list, a permission, the operation. Nothing here writes.

Nothing in this file imports `langgraph` or `langchain`.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, Field

from staff_bot_v2 import spend
from staff_bot_v2.nodes import interpret_reason as reader
from staff_bot_v2.nodes.common import MAX_OUTPUT_TOKENS
from staff_bot_v2.nodes.interpret_reason import CheckedReason, ReasonReading, check_reading

ENV_FLAG = "CANCEL_AGENT"
NODE = "cancel_agent"
MAX_TEXT_CHARS = 300


def enabled() -> bool:
    return os.environ.get(ENV_FLAG, "").strip() == "1"


class AgentStep(BaseModel):
    tool: Literal["propose", "ask", "reply"] = Field(
        description="The ONE tool to call. propose: the message says what the person wants about cancelling and, maybe, why. ask: their words do not say what they want or why. reply: it is not about cancelling, or you cannot tell.")
    reading: ReasonReading | None = Field(default=None, description="propose and ask: what the message says, by the reading rules (for ask, only what IS clear). Null with reply.")
    question: str | None = Field(default=None, description="ask only: ONE short question in Mexican Spanish. Null otherwise.")
    text: str | None = Field(default=None, description="reply only: one or two short sentences in Mexican Spanish, plain text. Null otherwise.")


TOOLS = """Tools (call exactly ONE):
- propose(reading): the message says what they want (cancel, delete, reactivate, or it just answers why) and, maybe, the reason: fill `reading` by the reading rules. This is the normal case: a missing reason is asked by the system itself with its list, so propose with what was said.
- ask(reading, question): their words do not say what they want or why and the system's list would not help (a bare «ya no» with no clue what is meant). `reading` has what IS clear (or null); question is ONE short question.
- reply(text): the message is not about cancelling, or you cannot tell what they want: say so in one or two short sentences. Nothing is cancelled."""

SYSTEM_PROMPT = f"""<role>
You decide what to do with a message about cancelling a sale or a quote, calling exactly ONE tool. You cancel nothing: the code asks for the reason from a numbered list when it is missing, asks the person to confirm every cancellation, and writes only when they tap.
</role>

<inputs>
You are given the message and whether the bot just asked why it is being cancelled. The reading rules below are the ones of the fixed reader; they say how to fill `reading`.
</inputs>

<definitions>
{TOOLS}
</definitions>

<rules>
- Choose the reason Error de captura only when the person says the operation was registered by mistake; it removes the operation from the reports, so it needs their own word.
- Never say that something was cancelled: only the person's tap does it.
</rules>

<examples>
<example>
The message cancels a named sale and says the client gave up: propose, with the intent cancel and that reason.
</example>
<example>
The message is a bare refusal with no object: ask one short question about what they mean.
</example>
<example>
The message is a question about a payment: reply, saying this chat step is for cancelling.
</example>
</examples>

<reading_rules>
{reader.SYSTEM_PROMPT}
</reading_rules>"""


@dataclass(frozen=True)
class AgentRead:
    """What the agent decided, after OUR code checked it. `reason` is the checked reading (None when nothing was read); `ask` its question; `say` its own words (nothing is cancelled)."""
    reason: CheckedReason | None = None
    ask: str | None = None
    say: str | None = None


def _plain(text: str | None) -> str:
    return " ".join((text or "").split())[:MAX_TEXT_CHARS]


def check_step(step: AgentStep, message: str) -> AgentRead:
    """The same rules as `interpret_reason.check_reading` over the reading («Error de captura» only if said, the reason from the list), and a question or a reply only when it has text."""
    if step.tool == "reply":
        return AgentRead(say=_plain(step.text) or None)
    reason = check_reading(step.reading, message) if step.reading is not None else None
    if step.tool == "ask" and _plain(step.question):
        return AgentRead(reason=reason, ask=_plain(step.question))
    return AgentRead(reason=reason)


def agent_read(conn, tenant_id: int, adapter, *, message_text: str, asked: bool = False, salesperson_id: int | None = None) -> AgentRead:
    """The agent's turn. Raises `llm.InvalidOutputError` if the model cannot fill the schema twice: the caller shows the list again, a model failure never loses the cancellation."""
    step = spend.call_model_with_spend(conn, tenant_id, NODE, adapter, system=SYSTEM_PROMPT, user=reader._user_prompt(message_text, asked), schema=AgentStep, salesperson_id=salesperson_id,
                                       max_tokens=MAX_OUTPUT_TOKENS * 2).output
    return check_step(step, message_text)
