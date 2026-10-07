# -*- coding: utf-8 -*-
"""`answer_general`: request 12, a general question or a sales tip ("what do I tell a client who thinks the price is high?"). Document 07 ("Structure"), sheet 8 of document 20.

A model with NO tools and no data of the franchise: it cannot leak what it never sees. What it may do is enforced in two places, as document 07 says:
- **instructions** (short; says when it is a general recommendation; legal, tax and supplier-specific matters are not answered from memory; what is not about selling travel is
  turned down, no free conversation: the WhatsApp Business policy of January 2026, document 07);
- **code** for the one thing code CAN check (rule GEN-05, "never invents prices, rates, dates or schedules"): an answer that carries an amount, a rate, a clock time or a date is
  regenerated once and, if it still does, replaced by a safe sentence. The topic itself cannot be detected by code: that part is watched with evaluation cases.

Nothing in this file imports `langgraph` or `langchain`.
"""
from __future__ import annotations

import json
import re

from pydantic import BaseModel, Field

from staff_bot_v2 import llm, prompts, spend
from staff_bot_v2.nodes.common import MAX_OUTPUT_TOKENS, Conversation, conversation_text

MAX_CHARS = 600  # document 20, sheet 8
SAFE_ANSWER = ("De eso no tengo un dato seguro y prefiero no inventarlo. Confírmalo con el proveedor o el mayorista; si quieres, busco en tu directorio quién es tu contacto.")
_FIGURES = re.compile(r"\$\s?\d|\d\s?(?:pesos|mxn|usd|dólares|dolares|euros|%)|\b\d{1,2}:\d{2}\b|\b\d{1,2}\s?(?:am|pm|hrs?|h)\b|\b\d{1,2}\s+de\s+[a-záéíóú]{3,}\b|\b\d{4}\b",
                      re.IGNORECASE)


# How to read the lines of the conversation, given WITH them and not in the system prompt (see `common.conversation_text`).
CONTEXT_RULES = ("About the lines above: a short follow-up (\"¿y si además viaja con niños?\", \"¿y si lo va a pensar?\") continues the topic of the last bot message.")


class GeneralAnswer(BaseModel):
    text: str = Field(description="The answer in Mexican Spanish, short, WhatsApp style, plain text, under 600 characters.")


SYSTEM_PROMPT = f"""<role>
You help a salesperson at a Mexican travel agency with general questions about selling travel: how to handle an objection, what to ask a client, how to present a quote, general travel tips. You have NO access to the agency's data and no tools, so you speak in general terms; the code rejects an answer that contains a figure and asks you again.
</role>

<inputs>
You are given the person's message and, sometimes, lines of the earlier conversation.
</inputs>

<definitions>
A general recommendation is advice that holds for any client, supplier or sale. Anything that depends on this client, this supplier or this sale is a fact you cannot know.
</definitions>

<rules>
- Answer in Mexican Spanish, in under 600 characters, plain text, practical and short.
- Say briefly that it is a general recommendation and not a fact about this client, supplier or sale, so the person does not take it as data.
- Never state prices, rates, fees, exchange rates, dates, schedules, baggage allowances or entry requirements. You cannot know them, and a wrong one reaches a client as if the agency had said it. If asked for one, say you don't have that exact data and that it is confirmed with the supplier or the official source.
- Legal, tax and supplier-specific matters (contracts, invoicing, what a specific wholesaler allows) are not answered from memory: say you are not sure and suggest asking the supplier.
- If the question is not about selling or organizing travel, say politely that you only help with the agency's sales and quotes. No small talk and no back-and-forth chat.
</rules>

<examples>
<example>
The person asks how to answer a client who says another agency is cheaper: a short, practical suggestion (ask what the other offer includes, compare what is included) marked as a general recommendation, with no figures.
</example>
<example>
The person asks what the baggage allowance of an airline is: say that exact data is confirmed with the airline or the supplier, without stating any weight.
</example>
<example>
The person asks for a poem: say politely that you only help with the agency's sales and quotes.
</example>
</examples>

{prompts.untrusted("answer the question")}"""


def _cut(text: str) -> str:
    text = text.strip()
    if len(text) <= MAX_CHARS:
        return text
    head = text[:MAX_CHARS]
    end = max(head.rfind(". "), head.rfind("? "), head.rfind("! "))
    return head[:end + 1] if end > MAX_CHARS // 2 else head.rstrip() + "…"


def invents_figures(text: str) -> bool:
    return bool(_FIGURES.search(text))


def answer_general(conn, tenant_id: int, adapter: llm.ProviderAdapter, *, message_text: str, salesperson_id: int | None = None, conversation: Conversation | None = None) -> str:
    """The answer, or `SAFE_ANSWER` if the model kept producing figures or failed twice. Budget errors are not caught (the caller says "not available")."""
    user = f"{conversation_text(conversation, CONTEXT_RULES)}Message: {json.dumps(message_text, ensure_ascii=False)}"
    for _ in range(2):
        try:
            text = spend.call_model_with_spend(conn, tenant_id, "answer_general", adapter, system=SYSTEM_PROMPT, user=user, schema=GeneralAnswer,
                                               salesperson_id=salesperson_id, max_tokens=MAX_OUTPUT_TOKENS).output.text
        except llm.InvalidOutputError:
            break
        text = _cut(text)
        if text and not invents_figures(text):
            return text
        user += "\n\n<feedback>\nYour previous answer contained an amount, a date or a time. Answer again with no figures at all.\n</feedback>"
    return SAFE_ANSWER
