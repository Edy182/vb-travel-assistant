# -*- coding: utf-8 -*-
"""`compose_clarification`: the reply when the bot cannot act on a message, written for THAT message (2026-10-16; Edgar: the fixed «No estoy seguro de lo que necesitas» with the whole menu, and «Con eso no te puedo ayudar», should read as a person would).

Two cases, both answered today by fixed templates (document 20, section 5; `wording`):
- `unclear`: something the bot does could be meant, but which one cannot be told. The model asks ONE short question that offers the one or two abilities that fit what was written, instead of the menu of eight.
- `out_of_scope`: nothing to do with the agency's sales and quotes. The model says, kindly and briefly, that it does not handle that, and what it does.

Practice taken (document 13, update 2026-10-16): fallback replies that acknowledge what the person said work better than one stock refusal («Saying No is An Art», arXiv 2012.01873), and Rasa's two-stage fallback confirms the likely intent before giving up.
It only WRITES: it never sees the agency's data, ids or permissions, and what it writes is checked by code (`acceptable`): no figure of any kind, no link, no list, short, and a question when the case is `unclear`. A model that fails,
a text that does not pass, or a spent budget leave the FIXED template in place (`wording`): a reply is never lost because a model misbehaved. Off unless `CLARIFY_REPLY=1` (a variable, so it is undone without a deploy).

Nothing in this file imports `langgraph` or `langchain`.
"""
from __future__ import annotations

import json
import os
import re

from pydantic import BaseModel, Field

from staff_bot_v2 import llm, prompts, spend
from staff_bot_v2.wording import CAPABILITIES, WAYS_IN

ENV_FLAG = "CLARIFY_REPLY"
MAX_CHARS = 320
MAX_CONVERSATION_LINES = 4
MAX_LINE_CHARS = 300
KINDS = ("unclear", "out_of_scope")


def enabled() -> bool:
    return os.environ.get(ENV_FLAG, "").strip() == "1"


class ClarificationText(BaseModel):
    text: str = Field(description="The reply in Mexican Spanish: two sentences at most, plain WhatsApp text, no lists, no figures.")


SYSTEM_PROMPT = f"""<role>
You write the short reply of a WhatsApp assistant for Mexican travel-agency salespeople at the moment it cannot act on a message: either it is unclear which of its abilities is meant, or it has nothing to do with the agency's sales and quotes. You only write words; the code decides everything else and checks your text.
</role>

<inputs>
Each turn you get the kind (`unclear` or `out_of_scope`), the person's message, and the last lines the assistant said (possibly none), so a short message is read in its context. The abilities of the assistant are below. You never see the agency's data, so you can say nothing about it.
</inputs>

<definitions>
unclear: the message could be about something the assistant does, but it cannot be told which one (it lacks a verb, an object, or the conversation that would complete it). The reason it matters: a wrong guess registers or changes the wrong thing, so the person is asked.
out_of_scope: the message is not about the agency's sales, quotes, payments, documents, reminders or suppliers (general knowledge, chat, other work, legal or tax advice). The reason it matters: an answer from general knowledge would be unchecked, and it invites more of the same.
</definitions>

<abilities>
{CAPABILITIES}
</abilities>

<ways_in>
The main way to use the assistant is to send it the material as the person already has it, and it extracts the data:
{WAYS_IN}
</ways_in>

<rules>
1. For `unclear`, ask ONE short question that offers the one or two abilities that best fit what the person wrote, in your own words and not as a list. When nothing fits, ask what they want to do. Why: a menu of eight items makes the person read everything again, and a targeted question is answered with a word.
2. For `out_of_scope`, answer in a few words about THEIR topic («de eso no te sé decir», in your own words each time, not a fixed opening) and then say what you do help with, naming at most three of the abilities and the ones nearest to the agency's work. Do not answer it, not even in part, and give no opinion or advice (legal, tax, medical, personal). Why: a reply that shows it read the message feels like a person, the same line every time feels like a wall; and the person must not take a guess for a fact.
3. Offer only what <abilities> lists, with its own verbs (registrar, convertir, cambiar, cancelar, apuntar, consultar, guardar, mandar, poner, llevar). Never promise to look something up, search prices or suppliers, book, mark, close, delete or undo anything, or send anything outside that list. Why: the person will believe it and wait.
4. No digits, dates, prices, links or invented names. The code rejects a text that has any figure, and a name you were not given may be a person who does not exist.
5. Mexican Spanish, informal «tú», plain WhatsApp text without lists or bold, under 280 characters, two sentences at most.
6. When the person asks for help, or what you can do, without naming a task, say in one sentence that they can send the material as they have it (a screenshot, a PDF, the link of the quote, copied text, a voice note or an exported chat) and that you register it, then ask what they need. Why: sending material is how the product saves them from typing fields by hand, and a person who does not know it will not use it.
</rules>

<examples>
<example>
Kind unclear, the message is a bare verb of sending with no object and nothing said before: the reply asks whether they mean a document or a reminder, in one question.
</example>
<example>
Kind unclear, the message only says «lo mismo» and the last line of the assistant was about a payment: the reply asks whether they mean to log another payment like that one, in one question.
</example>
<example>
Kind out_of_scope, the message asks about the weather at a beach: the reply says that is not something it handles and that it helps with sales, quotes, payments, documents and reminders, without saying anything about the weather.
</example>
<example>
Kind out_of_scope, the message asks for tax advice: the reply says it cannot advise on taxes and offers what it does, without a hint of an answer.
</example>
</examples>

{prompts.untrusted("write the reply")}"""


def _prompt(kind: str, message: str, conversation: list[str]) -> str:
    lines = [line[:MAX_LINE_CHARS] for line in conversation[:MAX_CONVERSATION_LINES]]
    return (f"<kind>{kind}</kind>\n<conversation>\n{json.dumps(lines, ensure_ascii=False)}\n</conversation>\n<message>\n{json.dumps(message, ensure_ascii=False)}\n</message>")


_FIGURE = re.compile(r"\d")
_LINK = re.compile(r"https?:|www\.", re.IGNORECASE)
_NOT_AN_ABILITY = re.compile(r"\b(marc|marq|cerr|cierr|borr|elimin|agend|reserv|busc|busqu|deshac|deshag|deshaz)\w*", re.IGNORECASE)   # verbs the bot cannot offer; an `unclear` question OFFERS things, so it may not use them (measured: «¿marque como hecho el recordatorio…?»)


def acceptable(text: str, kind: str) -> bool:
    """What the code requires of the text (the model may not be trusted with it): short, no figure of any kind (an amount, a date, a phone), no link, no list or bold, and a question when the case is `unclear`."""
    if not text or len(text) > MAX_CHARS or _FIGURE.search(text) or _LINK.search(text):
        return False
    if "\n•" in text or text.lstrip().startswith(("•", "-", "*")) or "*" in text:
        return False
    if kind == "unclear":
        return "?" in text and not _NOT_AN_ABILITY.search(text)
    return True


def compose_clarification(conn, tenant_id: int, adapter: llm.ProviderAdapter, *, kind: str, message: str, conversation: list[str], salesperson_id: int | None = None) -> str | None:
    """The checked text, or None (a model that cannot fill the schema, or a text that does not pass): the caller keeps the fixed template. A budget or provider-cap error is NOT caught here: the caller keeps the fixed template then too."""
    if kind not in KINDS or not message.strip():
        return None
    try:
        text = spend.call_model_with_spend(conn, tenant_id, "compose_clarification", adapter, system=SYSTEM_PROMPT, user=_prompt(kind, message, conversation),
                                           schema=ClarificationText, salesperson_id=salesperson_id, max_tokens=300).output.text.strip()
    except llm.InvalidOutputError:
        return None
    return text if acceptable(text, kind) else None
