# -*- coding: utf-8 -*-
"""`interpret_reminder`: the model node of request 10 (document 11, sheet 12 of document 20): "recuérdame el viernes cobrarle a Javier", "qué recordatorios tengo", "pospón el de Javier para el lunes".

It sees the message, today's date and weekday and the zone, never anything else (sheet 12). It says what the person wants (`action`), what to remind (`text`), WHEN as they wrote it (`literal_when`)
and the moment it understood (`proposed_when`, local time), the sale it names if it names one, and which of their reminders they mean when they change one.

Two layers, as every model node here: `ReminderReading` is what the model fills; `ReminderIntent` is what leaves after OUR code checked it. The model proposes, the code decides:
- **The words of the "when", of the sale and of "which" must literally appear in the message** (the rule of `read_material`); words that are not there are thrown away and the person is asked.
- **The date is NOT trusted**: `resolve_when` computes it again with Duckling and compares (REC-09); this node only reads.
- The reminder's text is kept short (200 characters), never empty.

A continuation (the answer to a question) is read ALONE, shown the question (`asked`), and merged over what was already read (CLAUDE.md, "Una pregunta y su respuesta son la hoja 3").

Nothing in this file imports `langgraph` or `langchain`.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date, datetime, time
from typing import Literal

from pydantic import BaseModel, Field

from staff_bot_v2 import llm, prompts, spend
from staff_bot_v2.nodes.ask_for_data import normalize
from staff_bot_v2.nodes.common import MAX_OUTPUT_TOKENS, Conversation, conversation_text, known_text
from staff_bot_v2.nodes.reminder_tools import MAX_TEXT
from staff_bot_v2.nodes.resolve_when import parse_iso

WEEKDAYS = ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo")


class ReminderReading(BaseModel):
    action: Literal["create", "view", "change", "postpone", "remove", "unclear"] = Field(
        description="create: a new reminder. view: list the reminders. change: change what one says or when. postpone: move one to later. "
                    "remove: delete one. unclear: anything else.")
    text: str | None = Field(description="What to remind, short and in the person's words ('cobrarle a Javier'), without the time. For create and change; null if the message gives none.")
    literal_when: str | None = Field(description="The words that say WHEN, EXACTLY as written (a day, a time of day or a span of time), or null if the message says none.")
    day: str | None = Field(description="The DAY you understood from those words, as YYYY-MM-DD, resolved from today's date ('el viernes' is the NEXT Friday). Null if the message says no day.")
    time: str | None = Field(description="The TIME of day you understood, as HH:MM in 24 hours (an afternoon or evening hour is 12 to 23). Null if the message says no time.")
    operation_ref: str | None = Field(description="The words that name a sale or quote this is about (a client or a destination), as written, or null.")
    which: str | None = Field(description="Only for change, postpone and remove: the words that say WHICH reminder (a client, an ordinal or a pointer), as written, or null.")
    scope: Literal["mine", "assigned", "all"] = Field(default="all", description="Only for view, which list is asked for. mine: only what the person themselves has to do. assigned: only what was given to OTHER people of the team. all: both, which is also the answer when the message does not say whose.")
    for_person: str | None = Field(default=None, description="Only for create: the words that name ANOTHER PERSON of the team the reminder is FOR («recuérdale a Ramón…», «ponle un recordatorio a Paola…»), as written, or null when it is for the person who writes (the usual case).")


@dataclass(frozen=True)
class ReminderIntent:
    action: str
    text: str | None = None
    literal_when: str | None = None
    proposed: datetime | None = None   # the day with its time (9:00 if only a day was said), when a day is known
    operation_ref: str | None = None
    which: str | None = None
    time_only: bool = False     # the answer gave a time and no day: `proposed` is that time on the day the reminder already had (set by `merge`, never by the model)
    at: time | None = None      # a time said with NO day: it waits for the day the reminder already has
    for_person: str | None = None       # the words that name the team member it is for (an owner only; 2026-10-12, Edgar)
    for_person_id: int | None = None    # who that is, found by the CODE in the franchise's own team (never by the model)
    for_person_name: str | None = None
    scope: str = "all"                  # only for a view: «mine», «assigned» (what was set for OTHERS) or «all»: the reading says which list is asked for (2026-10-13, Edgar: «que recordatorios he asignado» / «que recordatorios tengo»), the code decides who may see the assigned ones

    def to_row(self) -> dict:
        return {"action": self.action, "text": self.text, "literal_when": self.literal_when, "proposed": self.proposed.isoformat(timespec="minutes") if self.proposed else None,
                "operation_ref": self.operation_ref, "which": self.which, "time_only": self.time_only, "at": self.at.strftime("%H:%M") if self.at else None,
                "for_person": self.for_person, "for_person_id": self.for_person_id, "for_person_name": self.for_person_name, "scope": self.scope}

    @classmethod
    def from_row(cls, row: dict) -> "ReminderIntent":
        return cls(row["action"], row.get("text"), row.get("literal_when"), parse_iso(row.get("proposed")), row.get("operation_ref"), row.get("which"), bool(row.get("time_only")),
                   _clock(row.get("at")), row.get("for_person"), row.get("for_person_id"), row.get("for_person_name"), row.get("scope") or "all")


SYSTEM_PROMPT = f"""<role>
You read what a salesperson at a Mexican travel agency says over WhatsApp about reminders: their own, or, when they are the owner, one for another person of their team. You do not set, move or delete anything: the code checks the words you copy against the message, confirms the moment with the person and writes it.
</role>

<inputs>
You are given today's date and weekday, the time and time zone now, the message and, when the message answers a question, that question and the moment the reminder currently has. Messages are short, informal Spanish.
</inputs>

<definitions>
action, by what the person wants done with reminders:
- create: a new reminder.
- view: to see the list of their reminders.
- change: to change what a reminder says or when it is.
- postpone: to move a reminder to later.
- remove: to delete a reminder.
- unclear: the message is not about reminders at all (a question about sales, a payment).

A request about reminders that lacks the details, for example a bare "postpone" or "delete one", is still that action; the code asks for the rest. A bare verb with no object (for example "quítalo", "reprográmalo") is also that action. A request to modify, shift or erase a reminder is that action even when it adds no new content and when the lines of the conversation show a reminder that was just set: the message then points at that one, and the code asks what to change. Why: unclear sends the person back to the start, and a question costs one tap. Use unclear only for what is not about reminders.

text is what to remind, short, in the person's words and without the time; null if the message gives none.
literal_when is the words that say WHEN, copied exactly, only when they name a day, a time of day or a span of time; words that merely say "again" or "another time" are not a moment, and then it is null.
day is the date those words mean, as YYYY-MM-DD, counted from today's date and weekday: a weekday name is the next time that day comes, "tomorrow" is the day after today. null if no day is said.
time is the time of day, as HH:MM in 24 hours; null if no time is said. A span such as "in two hours" or "an hour later" is counted from the current time given, and gives both day and time.
scope, only for view, says which list is asked for. all is both lists and the default: a person who asks what they have, or what is pending, wants to know about everything they are responsible for, so «I have» alone does not narrow it. mine is only what the person themselves has to do, and only when the words EXCLUDE the others (only mine, without the team's). assigned is only what was given to OTHER people of the team, said in words about giving or assigning to others. The code decides who may see the assigned ones.
for_person, only for create, is the words that name ANOTHER PERSON of the team the reminder is FOR, as written («recuérdale a Ramón que revise el pago de Lucía»: for_person "Ramón"); null when the reminder is for the person who writes ("recuérdame…", or no one is named). The person's name is not part of text. Who that person is, and whether the writer may set it, is decided by the code.
operation_ref is the words that name a sale or a quote the reminder is about, as written; null if none.
which, only for change, postpone and remove, is the words that say WHICH reminder is meant: a client's name, an ordinal, or a pointer such as "that one"; null if none. A client's name used to point at a reminder goes in which.
</definitions>

<rules>
- Never invent a day or a time the message does not say; a null is asked about, an invented value is written. For a NEW reminder that gives only a time of day, the day is the next time that time happens.
- When the message answers a question, read only what it says: the rest was already read. If the reminder's current moment is given and the answer states only a time of day, day is null because the day does not change; if it states a day, day is that day.
</rules>

<examples>
<example>
"Recuérdame hablarle a Tomás el miércoles a las 4 de la tarde": action create, text "hablarle a Tomás", literal_when "el miércoles a las 4 de la tarde", day the next Wednesday, time 16:00, operation_ref "Tomás".
</example>
<example>
"Recuérdale a Ramón el lunes a las 9 que revise el pago de Lucía": action create, for_person "Ramón", text "revisar el pago de Lucía", literal_when "el lunes a las 9", day the next Monday, time 09:00, operation_ref null.
</example>
<example>
"Qué tengo pendiente": action view, scope all, everything else null. «I have» does not exclude the others, so it is both lists.
</example>
<example>
"Muéstrame los recordatorios que le puse a mi equipo": action view, scope assigned, everything else null. It asks what was given to others.
</example>
<example>
"Solo los que me tocan a mí, sin los de los demás": action view, scope mine, everything else null. It excludes the others on purpose.
</example>
<example>
"Mueve el recordatorio de Renata para mañana": action postpone, which "el recordatorio de Renata", literal_when "mañana", day tomorrow, time null.
</example>
<example>
"Borra el segundo": action remove, which "el segundo".
</example>
<example>
Answer to a question about when, with the reminder's current moment given: "mejor a las 6 de la tarde" gives literal_when "a las 6 de la tarde", time 18:00 and day null, because only the time changes.
</example>
</examples>

{prompts.untrusted("read what they want about their reminders")}"""


# How to read the lines of the conversation, given WITH them and not in the system prompt (see `common.conversation_text`).
CONTEXT_RULES = ("About the lines above: ONLY when an operation in focus is given, and the message is about a reminder for her, for him or for nobody named (to call, to check on a payment), operation_ref is that operation's client as given in focus.")


def _user_prompt(message_text: str, now: datetime, tz_name: str, asked: str | None = None, current: datetime | None = None, conversation: Conversation | None = None) -> str:
    question = f"The assistant had asked: {json.dumps(asked, ensure_ascii=False)}. The message is the person's ANSWER to that.\n" if asked else ""
    if asked and current:
        question += f"The reminder is currently set for {WEEKDAYS[current.weekday()]} {current.strftime('%Y-%m-%d %H:%M')}.\n"
    return (f"<context>\nToday is {WEEKDAYS[now.weekday()]} {now.date().isoformat()}, it is {now.strftime('%H:%M')} in {tz_name}.\n{question}</context>\n{conversation_text(conversation, CONTEXT_RULES)}Message: {json.dumps(message_text, ensure_ascii=False)}")


def _day(value: str | None) -> date | None:
    try:
        return date.fromisoformat((value or "").strip())
    except ValueError:
        return None


def _clock(value: str | None) -> time | None:
    try:
        return time.fromisoformat((value or "").strip()) if value else None
    except ValueError:
        return None


def _said(words: str | None, message: str) -> str | None:
    """The words, cleaned, if they are in the message (compared without capitals, accents or punctuation); else None."""
    if not words or not words.strip():
        return None
    return " ".join(words.split()) if normalize(words) in normalize(message) else None


def check_reading(reading: ReminderReading, message: str, *, action: str | None = None, known: str = "") -> ReminderIntent:
    """Our own rules over the model's answer. `action` is the path a flow was already on (the continuation of a question): it decides what is kept, so that the reading of an answer cannot change the
    path and drop what belongs to it (an answer read as "view" must still give its "when" to the reminder being created)."""
    action = action or reading.action
    text = " ".join((reading.text or "").split())[:MAX_TEXT] or None
    literal = _said(reading.literal_when, message)
    keeps_when = action in ("create", "change", "postpone") and bool(literal)
    day, at = (_day(reading.day), _clock(reading.time)) if keeps_when else (None, None)
    proposed = datetime.combine(day, at or time(9, 0)) if day else None    # a day with no time is nine in the morning (REC-02)
    return ReminderIntent(action, text if action in ("create", "change") else None, literal if keeps_when else None, proposed, _said(reading.operation_ref, f"{message} {known}") if action in ("create", "change") else None,
                          _said(reading.which, message) if action in ("change", "postpone", "remove") else None, False, at if day is None else None,
                          _said(reading.for_person, message) if action == "create" else None, None, None, reading.scope if action == "view" else "all")   # the words of the person must be in the message: a name the model made up is thrown away


def merge(prior: ReminderIntent, got: ReminderIntent) -> ReminderIntent:
    """What the person said in ANSWER, over what was already read. The path is the prior one (a create stays a create); what the answer does not say stays."""
    when_said = got.literal_when is not None
    proposed = got.proposed if when_said else prior.proposed
    time_only = bool(when_said and got.at and got.proposed is None and prior.proposed)
    if time_only:   # a time with no day: the day is the one the reminder already had
        proposed = datetime.combine(prior.proposed.date(), got.at)
    return ReminderIntent(prior.action, got.text or prior.text, got.literal_when if when_said else prior.literal_when, proposed, got.operation_ref or prior.operation_ref, got.which or prior.which,
                          time_only if when_said else prior.time_only, None, prior.for_person, prior.for_person_id, prior.for_person_name)   # who it is for was settled when the reminder was first read: an answer about the day does not change it


def interpret_reminder(conn, tenant_id: int, adapter: llm.ProviderAdapter, *, message_text: str, now: datetime, tz_name: str, salesperson_id: int | None = None,
                       asked: str | None = None, action: str | None = None, current: datetime | None = None, conversation: Conversation | None = None) -> ReminderIntent:
    """Request 10 (document 11). Only decides what was SAID; the moment, the confirmation and the write are other steps. Raises `llm.InvalidOutputError` if the model cannot fill the schema twice."""
    result = spend.call_model_with_spend(conn, tenant_id, "interpret_reminder", adapter, system=SYSTEM_PROMPT, user=_user_prompt(message_text, now, tz_name, asked, current, conversation), schema=ReminderReading,
                                         salesperson_id=salesperson_id, max_tokens=MAX_OUTPUT_TOKENS)
    return check_reading(result.output, message_text, action=action, known=known_text(conversation))


__all__ = ["ReminderIntent", "ReminderReading", "check_reading", "interpret_reminder", "merge"]
