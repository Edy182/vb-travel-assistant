# -*- coding: utf-8 -*-
"""EXPERIMENT (2026-10-05, Edgar): the reminders path (request 10) read by an agent instead of `interpret_reminder`. OFF unless `REMINDER_AGENT=1`. Built like the change and payment agents.

What it is: ONE decision per turn, three terminal tools, no read tools:
- `propose(reading)`: the message says what it says about the reminders. The normal case. The code does what it always did: the words of the «when», of the sale and of «which» must be in the message, the date is NOT trusted
  (`resolve_when` computes it again with Duckling and compares, REC-09), a past or vague moment is asked, the choice of a sale is asked, the confirmation is shown and the write happens on the tap.
- `ask(reading, question)`: something the code CANNOT ask for by itself is unclear (what the person wants to do with their reminders). The agent WRITES the question; the code STORES it with what was already read
  (`reminder_flow._ask_data`) and the answer comes back alone with the question in front of it (sheet 3 of document 20).
- `reply(text)`: it is not about reminders, or it cannot tell: its own words instead of the fixed «no entendí qué hacer con tus recordatorios». Nothing is set.

What the model never decides: the moment (it only reads the words; the code settles it), a permission, a sale, that a reminder is saved, or a write.

Nothing in this file imports `langgraph` or `langchain`.
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from staff_bot_v2 import prompts, spend
from staff_bot_v2.nodes import interpret_reminder as reader
from staff_bot_v2.nodes.common import MAX_OUTPUT_TOKENS, Conversation, known_text
from staff_bot_v2.nodes.interpret_reminder import ReminderIntent, ReminderReading, check_reading

ENV_FLAG = "REMINDER_AGENT"
NODE = "reminder_agent"
MAX_TEXT_CHARS = 300


def enabled() -> bool:
    return os.environ.get(ENV_FLAG, "").strip() == "1"


class AgentStep(BaseModel):
    tool: Literal["propose", "ask", "reply"] = Field(
        description="The ONE tool to call. propose: the message says what it says about the reminders. ask: something the system cannot ask by itself is unclear. reply: it is not about reminders, or you cannot tell.")
    reading: ReminderReading | None = Field(default=None, description="propose and ask: what the message says about the reminders, by the reading rules (for ask, only what IS clear). Null with reply, or with ask when nothing is clear.")
    question: str | None = Field(default=None, description="ask only: ONE short question in Mexican Spanish that asks only for what is missing. Null otherwise.")
    text: str | None = Field(default=None, description="reply only: one or two short sentences in Mexican Spanish, plain text. Null otherwise.")


TOOLS = """Tools (call exactly ONE):
- propose(reading): the message says what it says about the reminders: fill `reading` by the reading rules. This is the normal case: a missing day, a vague time or the choice of a sale are asked by the system itself, so propose with what was said.
- ask(reading, question): something the system CANNOT ask by itself is unclear: you cannot tell what the person wants to do with their reminders (whether they want a new one or to change one). `reading` has what IS clear (or null); question is ONE short question that asks only for what is missing. The answer comes back to you alone, with your question in front of it.
- reply(text): the message is not about reminders, or you cannot tell what they want: say so in one or two short sentences and what you can do (set one, show them, change, postpone or remove one). Nothing is set."""

SYSTEM_PROMPT = f"""<role>
You decide what to do with a message about the salesperson's own reminders, calling exactly ONE tool. You set nothing: the code checks what you give it, settles the date with its own parser, asks for what a reminder still lacks (a missing, past or vague moment, which sale, which reminder), proposes it for the person to confirm and writes only when they tap.
</role>

<inputs>
You are given today's date, weekday, time and time zone, the message and, when the message answers your own question, that question. The reading rules below are the ones of the fixed reader; they say how to fill `reading`.
</inputs>

<definitions>
{TOOLS}
</definitions>

<rules>
- Never invent a day or a time: a null is asked about by the system, an invented moment is set.
- When your question is given, the message is the ANSWER to it: read only what it says.
</rules>

<examples>
<example>
The message asks to be reminded of a task on a named weekday: propose, with the words that say when.
</example>
<example>
The message only says to do something about "it" with no hint whether it is new or an existing reminder: ask one short question.
</example>
<example>
The message asks about a sale's balance: reply, saying what you can do with reminders.
</example>
</examples>

<reading_rules>
{reader.SYSTEM_PROMPT}
</reading_rules>"""


@dataclass(frozen=True)
class AgentRead:
    """What the agent decided, after OUR code checked it. `intent` is the checked reading (None when nothing was read); `ask` is its stored question; `say` its own words (nothing is set)."""
    intent: ReminderIntent | None = None
    ask: str | None = None
    say: str | None = None


def _plain(text: str | None) -> str:
    return " ".join((text or "").split())[:MAX_TEXT_CHARS]


def check_step(step: AgentStep, message: str, *, action: str | None = None, known: str = "") -> AgentRead:
    """The same rules as `interpret_reminder.check_reading` over the reading (the words must be in the message), and a question or a reply only when it has text."""
    if step.tool == "reply":
        return AgentRead(say=_plain(step.text) or None)
    intent = check_reading(step.reading, message, action=action, known=known) if step.reading is not None else None
    if step.tool == "ask" and _plain(step.question):
        return AgentRead(intent=intent, ask=_plain(step.question))
    return AgentRead(intent=intent)


def agent_read(conn, tenant_id: int, adapter, *, message_text: str, now: datetime, tz_name: str, salesperson_id: int | None = None, asked: str | None = None, action: str | None = None,
               current: datetime | None = None, conversation: Conversation | None = None) -> AgentRead:
    """The agent's turn. Raises `llm.InvalidOutputError` if the model cannot fill the schema twice: the caller says it did not understand, it never guesses a reminder."""
    step = spend.call_model_with_spend(conn, tenant_id, NODE, adapter, system=SYSTEM_PROMPT, user=reader._user_prompt(message_text, now, tz_name, asked, current, conversation), schema=AgentStep,
                                       salesperson_id=salesperson_id, max_tokens=MAX_OUTPUT_TOKENS * 2).output
    return check_step(step, message_text, action=action, known=known_text(conversation))


# ---- the owner typed a name that fits nobody of the team (2026-10-13) ----

class PersonStep(BaseModel):
    tool: Literal["use", "me", "none", "ask"] = Field(description="The ONE tool to call. use: the words name one person of the list. me: the owner says it is for themselves. none: it names nobody of the list. ask: it could be two of them, or it does not say.")
    number: int | None = Field(default=None, description="use only: the NUMBER of the person in the list. Null with the other tools.")
    text: str | None = Field(default=None, description="ask only: ONE short question in Mexican Spanish, plain text. Null with the other tools.")


PERSON_PROMPT = f"""<role>
The owner of a Mexican travel agency asked the bot to set a reminder for someone of their team. The name they said or typed fits no one by spelling, so the bot offered the team and the owner answered in words. You decide who they mean, calling exactly ONE tool.
</role>

<inputs>
You are given the numbered list of the people of the team (name only) and the owner's words, which answer the question "¿para quién es el recordatorio?".
</inputs>

<definitions>
Tools:
- use(number): the words name, in any spelling, nickname, dictation slip or shortened form, ONE person of the list. Give its number.
- me(): the words say the reminder is for the owner themselves («para mí», «yo»).
- none(): the words name someone who is not in the list.
- ask(text): the words could be two people of the list, or do not say who: ONE short question in Mexican Spanish.
</definitions>

<rules>
- Use only numbers of the list. A misspelled or misheard name («Alba» for «Alva», «Gisela» for «Gizela») is the person it resembles; a different name that merely shares a letter or two is none.
- When two people fit equally, ask: setting a reminder for the wrong person is worse than asking once more.
- Speak as a colleague, without internal words (list, number, tool).
</rules>

{prompts.untrusted("decide who the reminder is for")}"""


@dataclass(frozen=True)
class PersonDecision:
    kind: Literal["use", "me", "none", "ask"]
    person_id: int | None = None
    text: str | None = None


def decide_person(conn, tenant_id: int, adapter, *, words: str, team: list, question: str | None = None, salesperson_id: int | None = None) -> PersonDecision | None:
    """Who the typed words mean among `team` (the code built the list from the database; the model picks a POSITION in it, the same pattern as the client choice of the register agent). None when it said nothing usable.
    Raises `llm.InvalidOutputError` if the model cannot fill the schema twice."""
    listed = "\n".join(f"{i}. {m.name}" for i, m in enumerate(team, start=1))
    asked = f"\nThe bot's question was: {json.dumps(question, ensure_ascii=False)}." if question else ""
    user = f"People of the team:\n{listed}{asked}\nWords (the answer): {json.dumps(words, ensure_ascii=False)}"
    step = spend.call_model_with_spend(conn, tenant_id, "reminder_person", adapter, system=PERSON_PROMPT, user=user, schema=PersonStep, salesperson_id=salesperson_id, max_tokens=MAX_OUTPUT_TOKENS).output
    if step.tool == "use":
        if step.number is not None and 1 <= step.number <= len(team):
            return PersonDecision("use", person_id=team[step.number - 1].id)
        return None
    if step.tool in ("me", "none"):
        return PersonDecision(step.tool)
    text = " ".join((step.text or "").split())[:MAX_TEXT_CHARS]
    return PersonDecision("ask", text=text) if text else None
