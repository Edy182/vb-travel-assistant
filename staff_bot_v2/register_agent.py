# -*- coding: utf-8 -*-
"""EXPERIMENT (2026-10-05, Edgar): registration (requests 1 to 3) with an agent for what the fixed reading cannot use. OFF unless `REGISTER_AGENT=1`. Fourth experiment after documents, queries and changes.

Why this scope: the real chat showed the same gap in this flow that the change path had: on the summary of a registration, «La fecha de la venta es en septiembre» (a month and no day) got «No pude entender qué cambiar»,
and any answer the reader could not use gets a fixed note («No pude leer ese dato») whose text only fits the cases someone wrote it for. Edgar's decision (2026-10-04): a gap of understanding is not patched with another
rule; the area gets an agent that understands by itself and only the risky part stays in code.

What it is, and what it is NOT. It is a fallback with two terminal tools, called ONLY when the fixed reading (`read_material`) took nothing from the person's message: `ask` (the agent WRITES the question; the code STORES it
with the draft and the person's answer comes back alone with the question in front of it, sheet 3 of document 20: `read_material(question=...)`) and `reply` (it says what it could not do). Everything that already
worked is untouched: the reading of the first message (a chat export, a PDF, a long text), the answers it can read, Corregir when it changes something, the confirmation, the write. Declared deviation from document 06: the
fixed notes («No pude entender qué cambiar», «No pude leer ese dato») are replaced by the agent's words while the flag is on. A FULL agent for registration (it reading the first message and deciding every question) is NOT built:
it would replace the part that works and the measurement to adopt it is large; this is the smallest thing that closes the gap that was seen, and it adds a model call only when the fixed path would have said «no entendí».

What the model never decides: a value (it asks, it never fills), a permission, the draft, whether something is registered, a currency, the supplier. A value still enters only through `read_material` and its checks (the words
must be in the person's message).

Nothing in this file imports `langgraph` or `langchain`.
"""
from __future__ import annotations

import json
import os
from datetime import date
from typing import Literal

from pydantic import BaseModel, Field

from staff_bot_v2 import prompts, spend
from staff_bot_v2.nodes.common import MAX_OUTPUT_TOKENS
from staff_bot_v2.operation_data import OperationData

ENV_FLAG = "REGISTER_AGENT"
NODE = "register_agent"
MAX_TEXT_CHARS = 300


def enabled() -> bool:
    return os.environ.get(ENV_FLAG, "").strip() == "1"


class AssistStep(BaseModel):
    tool: Literal["ask", "reply", "upload_link", "discard"] = Field(description="The ONE tool to call. discard: the person clearly asks to throw away THIS registration in progress (the code asks them to confirm first). ask: something is missing or incomplete and only the person can say it. reply: the message is not data of this registration, or there is nothing to ask. upload_link: the person says they will upload or have an exported chat or a zip of a conversation.")
    text: str | None = Field(default=None, description="The question (ask) or the short explanation (reply), in Mexican Spanish, plain text, at most two short sentences. Null with upload_link.")


SYSTEM_PROMPT = f"""<role>
A salesperson at a Mexican travel agency is registering a quote or a sale over WhatsApp. The bot's fixed reader could not use their last message: nothing in it fit what the bot was asking for or correcting. You decide what the bot says next, calling exactly ONE tool. You change nothing and invent nothing.
</role>

<inputs>
You are given today's date, the data the registration already has, what the bot had asked (or that the person was correcting the summary), what the fixed reader threw away and why, and the message.
</inputs>

<definitions>
Tools:
- ask(text): ONE short question that asks only for what is missing or incomplete (the DAY when only a month was given, or which of two things they mean). The person's answer comes back to you alone, read with your question in front of it.
- reply(text): the message is not data of this registration (a question, a greeting, another request) or there is nothing to ask: say in one or two short sentences what you could not do and what you need (the data of the operation: dates, price, commission...).
- discard(): the person clearly asks, in any words, to throw away THIS registration in progress. The code asks them to confirm before anything is lost; it takes no text. It is not for a sale or quote that is already saved: asking to cancel one of those is another request, and then you reply.
- upload_link(): the person says they are going to upload or send, or have sent, an EXPORTED chat or a .zip or .txt file of a conversation (WhatsApp does not let the bot receive those as attachments). The code gives them the link; it takes no text.

A date is complete with a day and a month (the year is the next such date after today when it is not said). A month alone, a fuzzy period of the month or a week that is not named are incomplete: ask the day.
</definitions>

<rules>
- Ask only for what is missing; never ask for what the message already said, and never ask two things.
- Never say that something was changed or registered and never give a value of your own: the person confirms a summary the code builds.
- Do not ask whether a price is the total or per person: the system asks that on its own.
- When there is no registration yet (the person's first message) you cannot ask: use reply, or upload_link.
- Speak as a colleague, without internal words (draft, field names, JSON).
</rules>

<examples>
<example>
The registration has a departure but the person answers the return question with just a month: ask for the day of that month, in one short question.
</example>
<example>
The first message is a greeting with no trip data: reply, saying you register quotes and sales and what data you need.
</example>
<example>
The person says they will send the exported chat of the conversation with the client: upload_link.
</example>
<example>
The person says, in their own words, to forget this registration: discard.
</example>
<example>
The person asks to cancel the sale of a named client that is already saved: reply, saying that is another request and that this chat is for registering.
</example>
</examples>

{prompts.untrusted("decide what the bot says next")}"""


def _facts(data: OperationData) -> dict:
    """The data the registration already has, as the model reads it (empty values left out)."""
    raw = {"kind": data.kind.value, "client": data.primary_passenger, "destination": data.destination, "departure_date": data.departure_date, "return_date": data.return_date,
           "price": data.price, "currency": data.currency, "commission": data.commission, "supplier": data.supplier_name, "payment_due_date": data.payment_due_date,
           "sale_date": data.operation_date, "adults": data.adults, "children": data.children, "hotel": data.hotel}
    return {key: (value.isoformat() if isinstance(value, date) else str(value)) for key, value in raw.items() if value not in (None, "", ())}


def _prompt(data: OperationData, message: str, today: date, *, asked: list[str] | None, fixing: bool, dropped: dict, question: str | None, first_message: bool = False) -> str:
    if first_message:
        what = "There is no registration yet: this is the person's first message and the fixed reader found no trip data in it."
    elif fixing:
        what = "The person pressed Corregir on the summary of the registration and was asked what to correct."
    elif asked:
        what = f"The bot had asked for: {json.dumps(asked, ensure_ascii=False)}."
    else:
        what = "The bot was asking for the data of the registration."
    if question:
        what += f" Its question was written by you earlier: {json.dumps(question, ensure_ascii=False)}. The message is the ANSWER to it."
    thrown = f"\nThe fixed reader threw away: {json.dumps(dropped, ensure_ascii=False)}" if dropped else ""
    return (f"Today is {today.isoformat()}.\nThe registration has: {json.dumps(_facts(data), ensure_ascii=False)}\n{what}{thrown}\nMessage: {json.dumps(message, ensure_ascii=False)}")


def assist(conn, tenant_id: int, adapter, *, data: OperationData, message: str, today: date, asked: list[str] | None = None, fixing: bool = False, dropped: dict | None = None,
           question: str | None = None, first_message: bool = False, salesperson_id: int | None = None) -> AssistStep | None:
    """The agent's turn for a message the fixed reading could not use: an `AssistStep`, or None when it said nothing usable (the caller keeps its fixed note). Raises `llm.InvalidOutputError` if the model
    cannot fill the schema twice: the caller keeps its fixed note too."""
    step = spend.call_model_with_spend(conn, tenant_id, NODE, adapter, system=SYSTEM_PROMPT,
                                       user=_prompt(data, message, today, asked=asked, fixing=fixing, dropped=dropped or {}, question=question, first_message=first_message),
                                       schema=AssistStep, salesperson_id=salesperson_id, max_tokens=MAX_OUTPUT_TOKENS).output
    if step.tool in ("upload_link", "discard"):   # no text: the code builds the link / asks the confirmation (the agent never sees a token or deletes anything)
        return AssistStep(tool=step.tool, text=None)
    text = " ".join((step.text or "").split())[:MAX_TEXT_CHARS]
    tool = "reply" if first_message and step.tool == "ask" else step.tool   # there is no draft yet to store a question with: it is said, not stored
    return AssistStep(tool=tool, text=text) if text else None


# ---- a message the router could not place, while the person has registrations in progress ----

class DiscardStep(BaseModel):
    tool: Literal["discard", "keep"] = Field(description="discard: the person clearly asks to throw away one of the registrations in progress. keep: anything else.")
    draft_number: int | None = Field(default=None, description="discard only: the NUMBER of that registration in the list. Null with keep.")


DISCARD_PROMPT = f"""<role>
A salesperson at a Mexican travel agency has registrations (quotes or sales) IN PROGRESS: started, not saved yet. They wrote a message that the bot could not place in any of its requests. You decide ONE thing: whether they clearly ask, in any words, to throw away one of those registrations in progress. The code asks them to confirm before anything is lost.
</role>

<inputs>
You are given the numbered list of registrations in progress and the message.
</inputs>

<definitions>
discard(draft_number): the message is clearly about throwing away one registration in progress. keep(): anything else.

Only registrations IN PROGRESS can be discarded. A message about a sale or quote that is already SAVED is another request: keep. A question, a greeting, a payment, a doubt, a comment about the bot, or a message with data for the registration: keep.
</definitions>

<rules>
- With one registration in the list, discard means that one. With several, discard only if the message says or makes clear which one (a name, a destination); otherwise keep.
- Use only the numbers of the list. When in doubt, keep: a confirmation question that was not needed is noise, and a discard that was not wanted loses work.
</rules>

<examples>
<example>
One registration in the list and the message says to drop it: discard that number.
</example>
<example>
Two registrations in the list and the message says to drop the one to a destination that only one of them has: discard that number.
</example>
<example>
Two registrations in the list and the message only says to drop it: keep, because it does not say which.
</example>
<example>
The message asks to delete a saved sale of a named client: keep.
</example>
</examples>

{prompts.untrusted("decide this")}"""


def decide_discard(conn, tenant_id: int, adapter, *, message: str, drafts: list[str], salesperson_id: int | None = None) -> int | None:
    """The 1-based position (in `drafts`) of the registration the person asks to throw away, or None. A model failure is None too: the fixed message stays, nothing is asked."""
    listed = " | ".join(f"{i}. {name}" for i, name in enumerate(drafts, start=1))
    step = spend.call_model_with_spend(conn, tenant_id, NODE, adapter, system=DISCARD_PROMPT, schema=DiscardStep, salesperson_id=salesperson_id, max_tokens=MAX_OUTPUT_TOKENS,
                                       user=f"Registrations in progress: {listed}. Message: {json.dumps(message, ensure_ascii=False)}").output
    if step.tool == "discard" and step.draft_number is not None and 1 <= step.draft_number <= len(drafts):
        return step.draft_number
    return None
