# -*- coding: utf-8 -*-
"""`interpret_reason`: the model node of request 6 (document 08, sheet 10 of document 20): what the person wants when they talk about cancelling, and why.

Sheet 10 reads ONE thing: the answer to "why?" (a number or free text) as a reason of the fixed list. Two declared extensions, so the model understands what is said instead of keyword
rules in code (Edgar, 2026-10-01: the code protects, the model understands):
- on the FIRST message it also says what the person wants (`intent`): cancel, delete ("bórrala", "elimínala": document 08, `explain_no_deletion`, CAN-08) or reactivate ("reábrela",
  "que vuelva a estar activa": `explain_reactivation`, CAN-05), and the reason if the message already gives one ("cancela la de Julián, desistió");
- the reason it returns is from the list or null, with a `detail` of up to 200 characters.

The code decides (the model proposes): **"Error de captura" only counts if the person said it** (the words "captura" or "error de captura", or the number of that option as listed): a model
that picks it because the cancellation "sounds like a mistake" is overruled and the person is asked, because it removes the operation from the reports (CAN-07, document 20 check 4).

Nothing in this file imports `langgraph` or `langchain`.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, Field

from staff_bot_v2 import llm, prompts, spend
from staff_bot_v2.contracts import ClosureReason
from staff_bot_v2.nodes.ask_for_data import normalize
from staff_bot_v2.nodes.common import MAX_OUTPUT_TOKENS

REASONS = tuple(r.value for r in ClosureReason)
MAX_DETAIL = 200


class ReasonReading(BaseModel):
    intent: Literal["cancel", "delete", "reactivate", "other"] = Field(
        description="What the person wants: cancel (a sale or quote that falls through), delete (erase it: 'bórrala', 'elimínala'), reactivate (bring a cancelled one back), other (anything else, or an answer to a question).")
    reason: Literal[REASONS] | None = Field(description="The reason, from the list, if the message gives one or answers 'why' (a number or words). Null if it does not say or it is not one of the list.")  # type: ignore[valid-type]
    detail: str | None = Field(description="Up to 200 characters of what the person said about why, in their words, or null.")


@dataclass(frozen=True)
class CheckedReason:
    intent: str
    reason: str | None = None
    detail: str | None = None
    overruled: bool = False     # the model chose "Error de captura" and the person did not say it


SYSTEM_PROMPT = f"""<role>
You read what a salesperson at a Mexican travel agency says over WhatsApp about ending a sale or a quote: what they want done with it and, if they say it, why. You do not cancel anything; the code does, and it checks your reading first.
</role>

<inputs>
You are given the message and whether the bot has just asked "why is it being cancelled?" (then the message answers that question) or this is the first message about it. Messages are short, informal Spanish.
</inputs>

<definitions>
intent, by what the person wants to happen to the operation:
- cancel: the operation falls through and should be closed.
- delete: the operation should be erased from the system, as if it had never been registered.
- reactivate: an operation that was closed should be open again.
- other: anything else, or a message that only answers the question of why.

reason, the numbered list the person was shown. Choose the option whose meaning matches what the person says; a bare number is that option.
1 Desistió: the client gave up.
2 Sin respuesta: the client stopped answering.
3 Sin disponibilidad: there was no availability.
4 Falta de pago: the client did not pay.
5 Mejor precio afuera: the client found a better price elsewhere.
6 Pospuesto: the trip was postponed.
7 Error de captura: the operation was registered by mistake.
8 Compró por su cuenta: the client bought it on their own, for example directly from the supplier, without the agency.
9 Otro: a reason that fits none of the above.

detail is what the person said about why, in their own words, up to 200 characters.
</definitions>

<rules>
- Leave reason null when the message gives no reason or the reason fits no option; the code then shows the list again. A forced match records a wrong reason in the reports.
- Choose 7 only when the person says the operation was registered by mistake or names that option. A cancellation that merely sounds like a slip is not an error of registration: the code removes such an operation from the reports, so it needs the person's own word.
- Read intent from what is asked of the operation, whatever words are used, and read reason from what is said about why; one message can carry both.
</rules>

<examples>
<example>
"Cancela la venta de Ernesto, cambió de opinión": intent cancel, reason 1, detail "cambió de opinión".
</example>
<example>
"Ya no contestó nunca": the bot had asked why. intent other, reason 2.
</example>
<example>
"Borra esa cotización de prueba": intent delete, reason null.
</example>
<example>
"Vuelve a abrir la de Lourdes": intent reactivate, reason null.
</example>
<example>
"Se la llevaron más barata en otra agencia": the bot had asked why. intent other, reason 5, detail with those words.
</example>
</examples>

{prompts.untrusted("read what they want and why")}"""


def _user_prompt(message_text: str, asked: bool) -> str:
    return f"<context>\n{'The bot just asked the person why it is being cancelled.' if asked else 'This is the first message about it.'}\n</context>\nMessage: {json.dumps(message_text, ensure_ascii=False)}"


def _said_data_entry_error(message: str) -> bool:
    plain = normalize(message)
    return "captura" in plain or bool(re.fullmatch(r"\s*(7|siete)\s*[.!]?\s*", plain))


def check_reading(reading: ReasonReading, message: str) -> CheckedReason:
    """Our own rules over the model's answer."""
    reason, overruled = reading.reason if reading.reason in REASONS else None, False
    if reason == ClosureReason.DATA_ENTRY_ERROR.value and not _said_data_entry_error(message):
        reason, overruled = None, True
    detail = " ".join((reading.detail or "").split())[:MAX_DETAIL] or None
    return CheckedReason(reading.intent, reason if reading.intent in ("cancel", "other") else None, detail, overruled)


def interpret_reason(conn, tenant_id: int, adapter: llm.ProviderAdapter, *, message_text: str, asked: bool = False, salesperson_id: int | None = None) -> CheckedReason:
    """Rules CAN-01 (the reason is chosen from the list), CAN-05 and CAN-08 (reactivate and delete are recognised so they can be explained). Raises `llm.InvalidOutputError` if the
    model cannot fill the schema twice: the caller shows the list again."""
    result = spend.call_model_with_spend(
        conn, tenant_id, "interpret_reason", adapter, system=SYSTEM_PROMPT, user=_user_prompt(message_text, asked), schema=ReasonReading, salesperson_id=salesperson_id,
        max_tokens=MAX_OUTPUT_TOKENS)
    return check_reading(result.output, message_text)
