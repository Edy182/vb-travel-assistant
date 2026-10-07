# -*- coding: utf-8 -*-
"""EXPERIMENT (2026-10-05, Edgar): the suppliers path (request 11) read by an agent instead of `interpret_supplier`. OFF unless `SUPPLIER_AGENT=1`. Built like the other agents, with one declared difference.

What it is: ONE decision per turn, two terminal tools, no read tools:
- `propose(reading)`: what the person wants about the directory (add, change, delete) and the supplier, the contact people, the target and the new value, as written. The normal case. The code does what it always did: every name,
  phone and email must literally be in the message, a phone is stored only if it is valid, a contact needs a name and a phone or an email (what is missing is asked by code), the permission of the owner for change and
  delete, the confirmation of a delete saying how many operations mention it, the write.
- `reply(text)`: the message is not about the directory, or it cannot tell: its own words instead of the fixed «no entendí qué hacer con el directorio». Nothing is changed.

**Declared deviation from the other agents: no `ask`.** The answers of this flow are filled by code (`parse_contact_answer`, `complete_contact`) for the questions the code asks; there is no way to continue a free answer to a question the
agent wrote. What it would ask, the person's NEXT message answers: the first message of a request is read with the bot's last messages (`conversation`, the referent rule of `interpret_supplier`), so a reply to the agent's own
words is read next to them.

What the model never decides: a name, a phone or an email that is not in the message, a permission, that something is changed or deleted, or a write.

Nothing in this file imports `langgraph` or `langchain`.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, Field

from staff_bot_v2 import spend
from staff_bot_v2.nodes import interpret_supplier as reader
from staff_bot_v2.nodes.common import MAX_OUTPUT_TOKENS, Conversation, known_text
from staff_bot_v2.nodes.interpret_supplier import SupplierIntent, SupplierReading, check_reading

ENV_FLAG = "SUPPLIER_AGENT"
NODE = "supplier_agent"
MAX_TEXT_CHARS = 300


def enabled() -> bool:
    return os.environ.get(ENV_FLAG, "").strip() == "1"


class AgentStep(BaseModel):
    tool: Literal["propose", "reply"] = Field(description="The ONE tool to call. propose: the message is about the directory of suppliers. reply: it is not, or you cannot tell what they want.")
    reading: SupplierReading | None = Field(default=None, description="propose: what the message says about the directory, by the reading rules. Null with reply.")
    text: str | None = Field(default=None, description="reply only: one or two short sentences in Mexican Spanish, plain text. Null otherwise.")


TOOLS = """Tools (call exactly ONE):
- propose(reading): the message is about the directory: fill `reading` by the reading rules. This is the normal case, also when details are missing (a request with no supplier named is still that action: the system asks).
- reply(text): the message is not about the directory (a question about sales, a payment, a greeting) or you cannot tell what they want: say so in one or two short sentences and what you can do (add a supplier or a contact, change or delete one). Nothing is changed."""

SYSTEM_PROMPT = f"""<role>
You decide what to do with a message about the franchise's directory of suppliers and their contact people, calling exactly ONE tool. You change nothing: the code checks every name, phone and email against the message, asks for what is missing, asks the owner to confirm a delete and writes only after that.
</role>

<inputs>
You are given the message and, sometimes, lines of the earlier conversation. The reading rules below are the ones of the fixed reader; they say how to fill `reading`.
</inputs>

<definitions>
{TOOLS}
</definitions>

<rules>
- Never invent a name, a phone or an email: a made-up contact enters the directory as if the person had said it.
- Never say that something was added, changed or deleted: only the code's write does it.
</rules>

<examples>
<example>
The message adds a supplier with a contact person and a phone: propose, with the values as written.
</example>
<example>
The message asks to delete a supplier without saying which: propose with the action delete and no name; the system asks which.
</example>
<example>
The message asks for the balance of a client: reply, saying what you can do with the directory.
</example>
</examples>

<reading_rules>
{reader.SYSTEM_PROMPT}
</reading_rules>"""


@dataclass(frozen=True)
class AgentRead:
    """What the agent decided, after OUR code checked it. `intent` is the checked reading (None when nothing was read); `say` its own words (nothing is changed)."""
    intent: SupplierIntent | None = None
    say: str | None = None


def _plain(text: str | None) -> str:
    return " ".join((text or "").split())[:MAX_TEXT_CHARS]


def check_step(step: AgentStep, message: str, known: str = "") -> AgentRead:
    """The same rules as `interpret_supplier.check_reading` over the reading (every name, phone and email must be in the message), and a reply only when it has text."""
    if step.tool == "reply":
        return AgentRead(say=_plain(step.text) or None)
    return AgentRead(intent=check_reading(step.reading, message, known) if step.reading is not None else None)


def agent_read(conn, tenant_id: int, adapter, *, message_text: str, salesperson_id: int | None = None, conversation: Conversation | None = None) -> AgentRead:
    """The agent's turn. Raises `llm.InvalidOutputError` if the model cannot fill the schema twice: the caller says it did not understand, it never guesses a change to the directory."""
    step = spend.call_model_with_spend(conn, tenant_id, NODE, adapter, system=SYSTEM_PROMPT, user=reader._user_prompt(message_text, conversation), schema=AgentStep, salesperson_id=salesperson_id,
                                       max_tokens=MAX_OUTPUT_TOKENS * 2).output
    return check_step(step, message_text, known_text(conversation))
