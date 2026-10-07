# -*- coding: utf-8 -*-
"""EXPERIMENT (2026-10-05, Edgar): the payments path (request 9) read by an agent instead of `interpret_payment`. OFF unless `PAYMENT_AGENT=1`. Fifth experiment after documents, queries, changes and registration, built like
the change agent (`change_agent.py`), which measured 8 of 8 on the real model with Sonnet.

A first version of this was a FALLBACK for an answer the fixed reading could not use; with the real model it almost never ran, because the router sends such replies elsewhere (a new payment, or «no entendí») before they
reach payments. The reading is what every payment message passes through, so the agent takes the reading.

What it is: ONE decision per turn, three terminal tools, no read tools (the sale's currency and balance are in the prompt, as in `interpret_payment`):
- `propose(reading)`: the message says what it says about the payment. The normal case. The code does what it always did: the amount's words must be in the message, «liquidó» needs its stems, a payment in another currency
  asks for the equivalent, a future date is asked, the confirmation shows the balance after and the version is compared at the write.
- `ask(reading, question)`: something the code CANNOT ask by itself is incomplete or unclear (a date with a month and no day, what the person means). The agent WRITES the question; the code STORES it with what was already
  read (`payment_flow._ask_data`) and the answer comes back alone with the question in front of it (sheet 3 of document 20).
- `reply(text)`: it is not about this payment, or it cannot tell: its own words, nothing is recorded.

What the model never decides: an amount's value beyond the words it copies (the reading checks), a conversion, the sale, a permission, that a payment is recorded, or a write. Deleting a payment stays refused in code (PAG-08).

Nothing in this file imports `langgraph` or `langchain`.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field

from staff_bot_v2 import spend
from staff_bot_v2.nodes import interpret_payment as reader
from staff_bot_v2.nodes.common import MAX_OUTPUT_TOKENS
from staff_bot_v2.nodes.interpret_payment import PaymentIntent, PaymentReading, check_reading

ENV_FLAG = "PAYMENT_AGENT"
NODE = "payment_agent"
MAX_TEXT_CHARS = 300


def enabled() -> bool:
    return os.environ.get(ENV_FLAG, "").strip() == "1"


class AgentStep(BaseModel):
    tool: Literal["propose", "ask", "reply"] = Field(
        description="The ONE tool to call. propose: the message says what it says about the payment. ask: something the system cannot ask by itself is incomplete or unclear. reply: it is not about this payment, or you cannot tell.")
    reading: PaymentReading | None = Field(default=None, description="propose and ask: what the message says about the payment, by the reading rules (for ask, only what IS clear). Null with reply, or with ask when nothing is clear.")
    question: str | None = Field(default=None, description="ask only: ONE short question in Mexican Spanish that asks only for what is missing. Null otherwise.")
    text: str | None = Field(default=None, description="reply only: one or two short sentences in Mexican Spanish, plain text. Null otherwise.")


TOOLS = """Tools (call exactly ONE):
- propose(reading): the message says what it says about the payment: fill `reading` by the reading rules. This is the normal case. A missing amount, a payment in another currency or a future date are asked by the system itself, so propose with what was said.
- ask(reading, question): something the system CANNOT ask for by itself is incomplete or unclear: a date with a month and no day, a vague time, or you cannot tell what the person means. `reading` has what IS clear (or null if nothing is); question is ONE short question that asks only for what is missing. The answer comes back to you alone, with your question in front of it.
- reply(text): the message is not about this payment, or you cannot tell what they want: say so in one or two short sentences and what you need (the amount, the date). You record nothing."""

SYSTEM_PROMPT = f"""<role>
You decide what to do with a message about a payment (an "abono") on a sale, calling exactly ONE tool. You record nothing: the code checks what you give it, asks for what a payment still lacks, proposes it for the person to confirm and writes only when they tap.
</role>

<inputs>
You are given today's date, the sale's currency and balance, the message and, when the message answers your own question, that question. The reading rules below are the ones of the fixed reader; they say how to fill `reading`.
</inputs>

<definitions>
{TOOLS}
</definitions>

<rules>
- When only a month or a vague time is said, ask and leave `date` null in the reading. The reason: a day you choose is recorded as if the person had said it.
- Never say a payment was recorded: only the person's tap records it.
- When your question is given, the message is the ANSWER to it: it may be as short as a day number, and the month may come from your question; give propose with the date now complete.
</rules>

<examples>
<example>
The message says somebody paid a figure on a named sale: propose, with the amount as written.
</example>
<example>
The message says the payment was made "in a month" with no day: ask which day of that month, one short question, and leave the date null.
</example>
<example>
The message asks for the balance: reply, saying that this step records payments.
</example>
</examples>

<reading_rules>
{reader.SYSTEM_PROMPT}
</reading_rules>"""


@dataclass(frozen=True)
class AgentRead:
    """What the agent decided, after OUR code checked it. `intent` is the checked reading (None when nothing was read); `ask` is its stored question; `say` its own words (nothing is recorded)."""
    intent: PaymentIntent | None = None
    ask: str | None = None
    say: str | None = None


def _plain(text: str | None) -> str:
    return " ".join((text or "").split())[:MAX_TEXT_CHARS]


def check_step(step: AgentStep, message: str) -> AgentRead:
    """The same rules as `interpret_payment.check_reading` over the reading (the amount's words must be in the message, «liquidó» needs its stems...), and a question or a reply only when it has text."""
    if step.tool == "reply":
        return AgentRead(say=_plain(step.text) or None)
    intent = check_reading(step.reading, message) if step.reading is not None else None
    if step.tool == "ask" and _plain(step.question):
        return AgentRead(intent=intent, ask=_plain(step.question))
    return AgentRead(intent=intent)


def agent_read(conn, tenant_id: int, adapter, *, message_text: str, sale_currency: str, balance: Decimal | None, today: date, salesperson_id: int | None = None,
               asked: str | None = None) -> AgentRead:
    """The agent's turn. Raises `llm.InvalidOutputError` if the model cannot fill the schema twice: the caller says it did not understand, it never guesses a payment."""
    step = spend.call_model_with_spend(conn, tenant_id, NODE, adapter, system=SYSTEM_PROMPT, user=reader._user_prompt(message_text, sale_currency, balance, today, asked), schema=AgentStep,
                                       salesperson_id=salesperson_id, max_tokens=MAX_OUTPUT_TOKENS * 2).output
    return check_step(step, message_text)
