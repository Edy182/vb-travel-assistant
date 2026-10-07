# -*- coding: utf-8 -*-
"""EXPERIMENT (2026-10-05, Edgar): the change path (request 5) read by an agent instead of `interpret_change`. OFF unless `CHANGE_AGENT=1`. Third experiment after `documents_agent` and `query_agent`.

Why this one: found reading the real chat and measured with the real model (scenario `chg_a_date_with_a_month_and_no_day_is_asked_never_completed_with_a_made_up_day`): «la salida de Norma es en diciembre»
(a date with no day) answered the fixed «No lo hice: Puedo cambiar el precio, la comisión…» and asked nothing. The fixed path can only ask the questions its code has strings for (`interpret_change._check_item`);
the rest of what is incomplete or odd falls to «No entendí». Edgar's decision (2026-10-04): a gap of understanding is not patched with another rule, the area becomes an agent that understands by itself and
only the risky part stays in code.

What it is: ONE decision per turn (there is nothing to read first: the operation's values are in the prompt, as in `interpret_change`, so the agent has no read tools and no loop). The model ends with ONE tool:
- `propose`: everything the person wants changed is stated complete: the entries go through the SAME checks as the fixed path (`interpret_change.check_items`: the words must be in the message, the value is parsed,
  a relative change or a per-person price is asked), then `change_flow` does what it always did (permission, coherence, scope question, confirmation for money and deadlines, version compared at the write).
- `ask`: something is missing or incomplete (a date with no day, an unknown field, a value the person has not said): the agent WRITES the question, the code STORES it with what was already read
  (`change_flow._ask_data`, sheet 3 of document 20), and the answer comes back alone with the question in front of it. A question written in plain text would be a question nobody remembers.
- `reply`: it is not a change, or it cannot tell what to change: it says so in its own words; nothing is written.

What the model never decides: a permission, an id, the operation (`change_flow.pick_operation`), whether a change needs confirmation, the scope of a client's name (it counts only with the words that say it), or a write.

Declared deviation from document 08 (the node `interpret_change` is replaced while the flag is on, and `validate`/`classify_risk`/`apply` stay as they are); to be kept or deleted by the measurement in document 06.

Nothing in this file imports `langgraph` or `langchain`.
"""
from __future__ import annotations

import os
from datetime import date
from typing import Literal

from pydantic import BaseModel, Field

from staff_bot_v2 import prompts, spend
from staff_bot_v2.nodes.ask_for_data import normalize
from staff_bot_v2.nodes.change_tools import OperationForChange
from staff_bot_v2.nodes.common import MAX_OUTPUT_TOKENS
from staff_bot_v2.nodes.interpret_change import FIELD_KEYS, MAX_CHANGES, CheckedChanges, ChangeItem, _user_prompt, check_items

ENV_FLAG = "CHANGE_AGENT"
NODE = "change_agent"
MAX_QUESTION_CHARS = 300
MAX_REPLY_CHARS = 500


def enabled() -> bool:
    return os.environ.get(ENV_FLAG, "").strip() == "1"


class AgentStep(BaseModel):
    tool: Literal["propose", "ask", "reply"] = Field(
        description="The ONE tool to call. propose: every change is stated complete. ask: something is missing or incomplete and only the person can say it. reply: it is not a change of these fields, or you cannot tell what to change.")
    changes: list[ChangeItem] = Field(description="propose and ask: one entry per field the person wants changed AND gave a complete value for, at most 3 (for ask, only the complete ones, maybe none). Empty with reply.")
    scope: Literal["operation", "client"] | None = Field(description="propose and ask, only for the client's name: client if the person says it applies to ALL of that client's sales, operation if only this one; null if not said. Never assume it.")
    scope_words: str | None = Field(description="The words of the message that say the scope, copied literally, or null.")
    ask_field: Literal[FIELD_KEYS] | None = Field(description="ask only: the field the question is about. Null otherwise.")  # type: ignore[valid-type]
    question: str | None = Field(description="ask only: ONE short question in Mexican Spanish that asks only for what is missing ('¿Qué día de diciembre sale?'). Null otherwise.")
    text: str | None = Field(description="reply only: one or two short sentences in Mexican Spanish, plain text. Null otherwise.")


SYSTEM_PROMPT = f"""<role>
You read what a salesperson at a Mexican travel agency asks over WhatsApp to CHANGE in a sale or a quote that is already registered, and you call exactly ONE tool. You change nothing yourself: the code checks every value you give it, asks for confirmation when money or a deadline changes, and writes.
</role>

<inputs>
You are given the fields that can be changed, the operation's current values, today's date and weekday, the message and, when the message answers your own earlier question, that question. Messages are short, informal Spanish.
</inputs>

<definitions>
Tools:
- propose(changes, scope, scope_words): everything the person wants changed is stated COMPLETE. One entry per field, at most 3.
- ask(changes, ask_field, question): something is missing or incomplete and only the person can say it. `changes` holds the entries that ARE complete (maybe none); ask_field is the field the question is about; question is ONE short question that asks only for what is missing. The code stores it with the complete entries, and the person's answer comes back to you alone, with your question in front of it.
- reply(text): the message is not a change of these fields (a question, a payment, a cancellation, a greeting) or you cannot tell what they want changed: say so in one or two short sentences and say what can be changed. Nothing is written.

Fields: client_name (the client's name), client_phone, destination, departure_date, return_date, price (the TOTAL price), currency, commission, payment_due_date, supplier, hotel, hotel_category, departure_city, booking_number, adults, children, notes, operation_date (the date of the sale or quote), closure_reason (why it was cancelled or lost).

An entry has value_words (the new value exactly as the person wrote it) and value (the same as plain text: digits for numbers, YYYY-MM-DD for dates, MXN, USD or EUR for a currency). relative is true when the new value depends on the old one (raise it, a day earlier, half of it); then value is null and the code asks for the final value. clear is true only when the person wants the field emptied.

A DATE is complete when it has its day and its month; the year is the next such date after today. A weekday name, "tomorrow" and a full date are complete and are resolved from today's date. A month alone, a fuzzy period of the month and a day with no month are NOT complete.

A price in a change is the TOTAL of the operation. It is copied as stated when the person says it is per person or per head, and the code asks about the total.

scope applies only to the client's name: client when the person SAYS the change is for all of that client's sales, operation when they SAY only this one, with those words copied into scope_words; null when the message does not say.
</definitions>

<rules>
- Never put a value in an entry that the person did not say, and never choose the missing part of a date yourself. The reason: an invented day or amount is written to a real sale after one confirmation tap that the person gives trusting the summary.
- A value you cannot read is not an entry: ask for it, naming what you need.
- Ask ONE thing, only what is missing, never what the message already said. If several changes are said and only one is incomplete, put the complete ones in changes and ask about the other.
- Do not ask whether a price is total or per person unless the person said it is per person.
- When your own question is given, the message is the person's ANSWER: it may be as short as a figure or a day, and the month or another part of what you asked about may come from your question. Give propose with ONE entry, for the field you asked about, with the value now complete; if the answer does not give it, ask again. If the person is correcting the changes just proposed, give one entry for each field whose value they now say.
</rules>

<examples>
<example>
The message changes the hotel and the departure city, both stated: propose with two entries.
</example>
<example>
The message moves the departure to a month with no day: ask, ask_field departure_date, question "¿Qué día de ese mes sale?", changes empty.
</example>
<example>
The message raises the price by a figure: ask for the final price, with an entry for price that is relative and has value null.
</example>
<example>
The message asks how much is still owed: reply, saying that you can change data of the operation and which fields.
</example>
<example>
The answer to your question is only a day number, and your question named the month: propose with one entry, the date built from your month and their day, value_words the person's own words.
</example>
</examples>

{prompts.untrusted("read what they want changed")}"""


def _plain(text: str | None, limit: int) -> str:
    return " ".join((text or "").split())[:limit]


def check_step(step: AgentStep, message: str, asked: dict | None = None) -> CheckedChanges:
    """What the agent decided, after OUR code checked it: the same rules as `interpret_change.check_reading` (the words of a value and of the scope must be in the message, the value is parsed, a relative
    change is asked), and a question or a reply only when it has text. A guard of the code that finds a problem in an entry the agent called complete wins over the agent's own question."""
    scope = step.scope if step.scope and step.scope_words and normalize(step.scope_words) in normalize(message) else None
    context = _plain((asked or {}).get("ask"), MAX_QUESTION_CHARS)   # the question the message answers: its month counts for an answer like «el 15»
    if step.tool == "reply":
        return CheckedChanges(unclear=True, say=_plain(step.text, MAX_REPLY_CHARS) or None)
    entries = list(step.changes)
    if step.tool == "ask":   # the entry of the field being asked about is, by definition, not complete (measured: the agent left «price» there with no value and the code's «No me quedó claro» replaced its own question)
        entries = [entry for entry in entries if entry.field != step.ask_field]
    checked = check_items(entries[:MAX_CHANGES], message, scope, context)
    if step.tool == "propose":
        return checked if (checked.changes or checked.ask) else CheckedChanges(unclear=True)
    if checked.ask:
        return checked
    question = _plain(step.question, MAX_QUESTION_CHARS)
    if not question or step.ask_field is None:
        return CheckedChanges(unclear=True) if not checked.changes else checked
    return CheckedChanges(changes=checked.changes, scope=scope, ask=question, pending=step.ask_field)


def agent_read(conn, tenant_id: int, adapter, *, message_text: str, operation: OperationForChange, today: date, salesperson_id: int | None = None, asked: dict | None = None) -> CheckedChanges:
    """The agent's turn, as what `interpret_change` returns. Raises `llm.InvalidOutputError` if the model cannot fill the schema twice: the caller says it did not understand, it never guesses a change."""
    step = spend.call_model_with_spend(conn, tenant_id, NODE, adapter, system=SYSTEM_PROMPT, user=_user_prompt(message_text, operation, today, asked), schema=AgentStep,
                                       salesperson_id=salesperson_id, max_tokens=MAX_OUTPUT_TOKENS).output
    return check_step(step, message_text, asked)
