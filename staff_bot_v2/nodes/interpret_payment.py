# -*- coding: utf-8 -*-
"""`interpret_payment`: the model node that reads "Julián abonó 5 mil" (request 9, document 10, sheet 11 of document 20).

It sees the message, the sale's currency and balance and today's date, never another operation (sheet 11). It answers what the person said about a payment: the amount, its currency, the
date, what it is worth in the sale's currency when it came in another, and whether it was the whole balance ("liquidó").

Two layers, as every model node here: `PaymentReading` is what the model fills; `PaymentIntent` is what leaves this node after OUR code has checked it. The model proposes, the code decides:
- **An amount must come with the words it was read from, and those words must literally appear in the message** (the rule of `read_material`: the previous bot invented a figure). An
  amount whose words are not in the message is thrown away and the person is asked.
- "Paid the whole balance" is a FLAG, not a number: the code takes the amount from the stored balance (numbers are set by code, document 14, decision 8). Declared extension of sheet 11.
- `action` (log, correct, delete) is asked of the model too: the router sends both to request 9 and something has to tell them apart. Declared extension of sheet 11; deleting is
  never done over WhatsApp (PAG-08), it is only recognised so it can be said.
- Dates are parsed and ordered here; one that is not a date is no date.

Nothing in this file imports `langgraph` or `langchain`.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Literal

from pydantic import BaseModel, Field

from staff_bot_v2 import llm, prompts, spend
from staff_bot_v2.nodes.ask_for_data import normalize
from staff_bot_v2.nodes.common import MAX_OUTPUT_TOKENS
from staff_bot_v2.nodes.payment_tools import MAX_AMOUNT

CURRENCIES = ("MXN", "USD", "EUR")
WEEKDAYS = ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo")


class PaymentReading(BaseModel):
    action: Literal["log", "correct", "delete"] = Field(
        description="log: a new payment was made ('abonó', 'pagó', 'depositó'). correct: the person fixes the amount or date of a payment already recorded ('el abono de ayer fueron 4 mil'). "
                    "delete: they want a payment removed.")
    amount_words: str | None = Field(description="The amount EXACTLY as written in the message ('5 mil', '$2,500', '3500 dólares'), or null if the message gives none. Copy it literally.")
    amount: str | None = Field(description="That amount as a plain number with digits and at most a decimal point ('5000', '2500.50'), or null. 'mil' is thousand: '5 mil' is '5000'.")
    currency: Literal["MXN", "USD", "EUR"] | None = Field(description="The currency of the amount if the message says it (pesos = MXN, dólares = USD, euros = EUR), else null.")
    date: str | None = Field(description="The date of the payment as YYYY-MM-DD if the message says it ('ayer', 'el lunes', 'el 15'; resolve from today's date), else null.")
    equivalent_words: str | None = Field(description="Only if the payment came in a currency other than the sale's and the message says what it is worth in the sale's currency: those words, literally. Else null.")
    equivalent: str | None = Field(description="That equivalent as a plain number, or null.")
    settles_balance: bool = Field(description="true if the message says the whole balance was paid ('liquidó', 'pagó todo', 'ya terminó de pagar') with no amount given.")
    refers_to_date: str | None = Field(description="Only for correct: the date (YYYY-MM-DD) of the payment being corrected if the message says which one ('el de ayer'), else null.")
    scope: Literal["total", "payment"] | None = Field(description="Only for correct with an amount: total if the person means the whole sum paid on the sale ('que el total pagado quede en 24 mil', 'en total van 24 mil'); payment if they mean ONE payment ('el abono de ayer', 'ese abono'); null if the message does not say ('que quede en 24 mil', 'pagado 35 mil'). When unsure, null.")
    relative: bool = Field(description="true if the amount depends on the old one instead of being the new value ('quítale 2 mil', 'súmale 500', 'que sean 2 mil menos'). false for a stated amount.")


@dataclass(frozen=True)
class PaymentIntent:
    """What the rest of the system gets, already checked by code."""
    action: str
    amount: Decimal | None = None
    currency: str | None = None
    pay_date: date | None = None
    equivalent: Decimal | None = None
    settles_balance: bool = False
    refers_to_date: date | None = None
    relative: bool = False
    scope: str | None = None   # correct only: "total" (the sum of all the sale's payments), "payment" (one of them) or None (not said: the person is asked)


SYSTEM_PROMPT = f"""<role>
You read what a salesperson at a Mexican travel agency says over WhatsApp about a payment (an "abono") that a client made on a sale. You do not record anything: the code checks that every amount you give is written in the message, takes numbers from the database when a balance is settled, and asks the person about whatever you leave null.
</role>

<inputs>
You are given today's date and weekday, the sale's currency, what is still owed on it, the message and, when the message answers a question, that question. Messages are short, informal Spanish.
</inputs>

<definitions>
action, by what the person says happened to the payments:
- log: somebody paid something now or lately; it is a new payment.
- correct: the person fixes an amount or a date of a payment that is already recorded, or the sum paid on the sale. A message that asks to modify what was paid is a correction even when it gives no amount.
- delete: the person wants a payment removed ENTIRELY. Subtracting or adding to what was paid is a correction, never a deletion.

How to tell a new payment from a correction: a message that says what an already recorded payment really was (an earlier date, "the payment of yesterday was X", "it was X, not Y", "I was wrong") is a correction; a message that says somebody paid something is a new payment.

amount_words are the amount exactly as written; amount is the same as a plain number ("mil" is thousand). With no amount in the message, both are null.
relative is true when the amount depends on the old one (take away, add) instead of being the new value; then the amount said is the difference, never the new value.
settles_balance is true when the message says the whole balance was paid and gives no amount; the code takes the figure from the stored balance.
scope, for a correction with an amount only: total only when the message itself speaks of the total or of the sum of everything paid; payment only when it points at one payment, by its date or by pointing at it; null otherwise. A message that speaks of what was paid in general, without either, is null: the code asks.
currency is set only when the message names it (pesos, dólares, euros, MXN, USD, EUR). A bare "$" or a number does not name a currency, and the sale's currency is for your information only: it is not evidence about the payment.
date is the date of THIS payment, as YYYY-MM-DD, counted from today's date and weekday; a weekday name is the most recent such day up to today. A date that belongs to something else, for example when the rest will be paid, is not the date of this payment. With no date for this payment, date is null and the code proposes today.
refers_to_date, for a correction, is the date of the payment being corrected when the message says which one; date is then the NEW date, if the person gives one.
equivalent_words and equivalent: only when the payment came in another currency than the sale's and the message says what it is worth in the sale's currency. Never convert yourself.
</definitions>

<rules>
- Give only what the message says, and leave the rest null. A figure, a currency or a date that you infer is recorded as if the person had said it, and the money of a client depends on it.
- When scope is in doubt it is null: the code asks, and a wrong guess changes the wrong figure.
- When the message answers a question, read only what it says: a bare amount is the amount asked and a bare date is the date asked. The rest of the payment was already read.
</rules>

<examples>
<example>
"Pagó 3 mil en efectivo": log, amount_words "3 mil", amount 3000, currency null, date null, settles_balance false.
</example>
<example>
"Ya liquidó": log, no amount, settles_balance true.
</example>
<example>
"El abono del lunes fueron 1,800, no 1,500": correct, amount 1800, scope payment, refers_to_date the most recent Monday, relative false.
</example>
<example>
"Súmale 700 a lo que pagó": correct, amount 700, relative true, scope null.
</example>
<example>
"Depositó 400 dólares y son como 7 mil pesos" on a sale in pesos: log, amount 400, currency USD, equivalent_words "7 mil pesos", equivalent 7000.
</example>
<example>
"Ajusta lo pagado a 12 mil": correct, amount 12000, relative false, scope null, because it says neither that it is the total nor which payment.
</example>
<example>
"Elimina el pago de ayer": delete.
</example>
</examples>

{prompts.untrusted("read what it says about the payment")}"""


def _user_prompt(message_text: str, sale_currency: str, balance: Decimal | None, today: date, asked: str | None = None) -> str:
    owed = "unknown" if balance is None else f"{balance:.2f}"
    question = f"The assistant had asked: {json.dumps(asked, ensure_ascii=False)}. The message is the person's ANSWER to that.\n" if asked else ""
    return (f"<context>\nToday is {WEEKDAYS[today.weekday()]} {today.isoformat()}.\nThe sale's currency: {sale_currency}. Still owed on the sale: {owed} {sale_currency}.\n{question}</context>\n"
            f"Message: {json.dumps(message_text, ensure_ascii=False)}")


def _day(value: str | None) -> date | None:
    try:
        return date.fromisoformat((value or "").strip())
    except ValueError:
        return None


def _number(words: str | None, value: str | None, message: str) -> Decimal | None:
    """The amount, only if its words literally appear in the message and it is a positive number within reason."""
    if not words or not value or normalize(words) not in normalize(message):
        return None
    try:
        number = Decimal(value.strip().replace(",", ""))
    except InvalidOperation:
        return None
    return number if Decimal(0) < number <= MAX_AMOUNT else None


# Stems of the ways a person says the whole balance was paid. The model's flag counts only if one of them is in the message: a bare "abonó" read as "paid it all" (seen in the
# first measurement, 2026-09-30) would make the code take the WHOLE balance as the amount. Determinism first: a flag that moves money needs words that can be pointed at.
SETTLED_STEMS = ("liquid", "salda", "saldo", "termin", "todo", "total", "complet", "cubri", "resto", "finiquit", "pagado", "pago final", "ultimo pago")


def _says_settled(message: str) -> bool:
    plain = normalize(message)
    return any(stem in plain for stem in SETTLED_STEMS)


def check_reading(reading: PaymentReading, message: str) -> PaymentIntent:
    """Our own rules over the model's answer."""
    settles = bool(reading.settles_balance) and reading.action == "log" and _says_settled(message)
    amount = _number(reading.amount_words, reading.amount, message)
    if settles and amount is not None:
        settles = False  # an amount WAS said: it wins over "liquidó"
    return PaymentIntent(
        action=reading.action, amount=amount, currency=reading.currency if reading.currency in CURRENCIES else None, pay_date=_day(reading.date),
        equivalent=_number(reading.equivalent_words, reading.equivalent, message), settles_balance=settles, refers_to_date=_day(reading.refers_to_date),
        relative=bool(reading.relative) and reading.action == "correct", scope=reading.scope if reading.action == "correct" and reading.scope in ("total", "payment") else None)


def interpret_payment(conn, tenant_id: int, adapter: llm.ProviderAdapter, *, message_text: str, sale_currency: str, balance: Decimal | None, today: date,
                      salesperson_id: int | None = None, asked: str | None = None) -> PaymentIntent:
    """Rules PAG-02 (currency), PAG-03 (the date is proposed when not said) and PAG-08 (correct, never delete). Only decides what was SAID; finding the sale, permissions,
    the confirmation and the write are other steps. Raises `llm.InvalidOutputError` if the model cannot fill the schema twice: the caller asks the person instead of guessing."""
    result = spend.call_model_with_spend(
        conn, tenant_id, "interpret_payment", adapter, system=SYSTEM_PROMPT, user=_user_prompt(message_text, sale_currency, balance, today, asked), schema=PaymentReading,
        salesperson_id=salesperson_id, max_tokens=MAX_OUTPUT_TOKENS)
    return check_reading(result.output, message_text)
