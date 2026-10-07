# -*- coding: utf-8 -*-
"""`interpret_change`: the model node that understands "ponle 52 mil al precio" (request 5, document 08, sheet 9 of document 20).

It sees the message, the editable fields (a closed list) and the operation's CURRENT values, never another operation (sheet 9). It says which fields the person wants changed
(up to `MAX_CHANGES`), the new value of each and what it was read from.

Two layers, as every model node here: `ChangeReading` is what the model fills; `CheckedChanges` is what leaves after OUR code checked it. The model proposes, the code decides:
- the field is from the closed list of `change_tools.FIELDS` (the schema says so and it is checked again);
- **a value must come with the words it was read from, and those words must literally appear in the message** (the rule of `read_material`); a value without them is thrown away and asked;
- the value is PARSED by `change_tools.parse_value` (a number, a date, a currency of the list...): one that is not valid is asked, never guessed;
- **a relative change** ("súbele 500", "un día antes") is not a value: the model flags it and the person is asked for the final one; so is **an ambiguous date** ("el 20" with no month),
  decided by code (CMB-08), not left to the model's say-so;
- **a price "por persona"** is not the total (the rule REG-08 of registration): asked.

Nothing in this file imports `langgraph` or `langchain`.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import date
from typing import Literal

from pydantic import BaseModel, Field

from staff_bot_v2 import llm, prompts, spend
from staff_bot_v2.nodes.ask_for_data import normalize
from staff_bot_v2.nodes.change_tools import FIELDS, Change, OperationForChange, parse_value
from staff_bot_v2.nodes.common import MAX_OUTPUT_TOKENS

MAX_CHANGES = 3
WEEKDAYS = ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo")
FIELD_KEYS = tuple(key for key in FIELDS if key != "closure_reason") + ("closure_reason",)
MONTHS = r"ene|feb|mar|abr|may|jun|jul|ago|sep|sept|oct|nov|dic|enero|febrero|marzo|abril|mayo|junio|julio|agosto|septiembre|octubre|noviembre|diciembre"
_HAS_MONTH = re.compile(rf"\b({MONTHS})\b|\d{{1,2}}\s*[/-]\s*\d{{1,2}}|\d{{4}}-\d{{2}}-\d{{2}}", re.IGNORECASE)
_RELATIVE = re.compile(r"\b(sube|subele|súbele|bajale|bájale|baja|aumenta|aumentale|auméntale|reduce|redúcele|quita|quitale|quítale|suma|sumale|súmale|mas|más|menos|antes|despues|después|adelanta|atrasa|pospon)\b",
                       re.IGNORECASE)
_PER_PERSON = re.compile(r"\b(por persona|por pasajero|c/u|cada uno|cada quien|por cabeza|p/p)\b", re.IGNORECASE)


class ChangeItem(BaseModel):
    field: Literal[FIELD_KEYS] = Field(description="The field to change, from the fixed list. client_name is the client's name, price is the total price of the operation.")  # type: ignore[valid-type]
    value_words: str | None = Field(description="The new value EXACTLY as written in the message ('52 mil', 'Riu Palace', 'el 24 de diciembre'), or null if the message gives none. Copy it literally.")
    value: str | None = Field(description="The new value as plain text: a number with digits ('52000'), a date as YYYY-MM-DD resolved from today's date, a currency as MXN/USD/EUR, or the text itself. Null if none.")
    clear: bool = Field(description="true only if the person wants the field emptied ('quítale el hotel', 'sin notas').")
    relative: bool = Field(description="true if the new value depends on the old one ('súbele 500', 'un día antes') instead of being stated.")


class ChangeReading(BaseModel):
    changes: list[ChangeItem] = Field(description="The fields the person wants changed, at most 3. Empty if you cannot tell which field.")
    scope: Literal["operation", "client"] | None = Field(description="Only for the client's name: client if the person says it applies to ALL of that client's sales, operation if only this one; null if not said. Never assume it.")
    scope_words: str | None = Field(description="The words of the message that say the scope ('en todas sus ventas', 'solo en esta'), copied literally, or null if the message does not say it.")
    not_a_change: bool = Field(description="true if the message is not a request to change data of the operation at all.")


@dataclass(frozen=True)
class CheckedChanges:
    changes: tuple[Change, ...] = ()   # the entries that are valid (kept while another one is asked)
    scope: str | None = None
    ask: str | None = None        # what must be asked before anything is changed (CMB-08), in the person's words
    pending: str | None = None    # the field `ask` is about: the slot the person's answer fills
    rest: tuple[dict, ...] = ()   # entries read after the first problem that have a problem of their own: asked one at a time, never dropped
    unclear: bool = False         # nothing usable: say what can be changed
    say: str | None = None        # the change agent's own words for "nothing usable" (it is not a change, or it cannot tell which): said as they are, instead of the fixed list


SYSTEM_PROMPT = f"""<role>
You read what a salesperson at a Mexican travel agency asks over WhatsApp to CHANGE in a sale or a quote that is already registered. You change nothing: the code validates each value you copy, asks about anything unclear and applies the change only after the person confirms.
</role>

<inputs>
You are given today's date and weekday, the operation with its current values, the message and, when the message answers a question, that question. Messages are short, informal Spanish.
</inputs>

<definitions>
The fields that can change: client_name (the client's name), client_phone, destination, departure_date, return_date, price (the TOTAL price of the operation), currency, commission, payment_due_date, supplier, hotel, hotel_category, departure_city, booking_number, adults, children, notes, operation_date (the date of the sale or quote), closure_reason (why it was cancelled or lost).

One entry per field the person wants changed, at most 3. value_words is the new value exactly as written and value is the same as plain text: digits for numbers, YYYY-MM-DD for dates counted from today's date, MXN, USD or EUR for a currency.
relative is true when the new value depends on the old one (raise it, move it a day earlier, half of it); then value is null, because the code asks for the final value instead of computing it.
clear is true only when the person wants the field emptied.
scope applies only to the client's name: client when the person SAYS the change is for all of that client's sales, operation when they SAY only this one, copied in scope_words; null when the message does not say.
not_a_change is true when the message asks for something other than changing these fields: a question, a cancellation, a payment.
</definitions>

<rules>
- Copy the new value from the message; a value you cannot read is null. The reason: a guessed value is applied to a real sale as if the person had said it.
- A price stated per person is copied as stated and is not relative: the code asks for the total.
- A date with a day but no month is resolved to the next such date; the code asks to confirm the month.
- Decide the scope only from words that say it. Assuming that a name change applies to every sale of the client rewrites sales the person did not mean.
- When the message answers a question about one field, give ONE entry for that field with the value said. When it corrects the changes just proposed, give one entry for each field whose value is now said. The rest of the request was already read.
</rules>

<examples>
<example>
"Cámbiale el hotel a Fiesta Americana y que salgan de Monterrey": two entries, hotel and departure_city, each with its words.
</example>
<example>
"El precio es de 18 mil": one entry, price, value_words "18 mil", value 18000, relative false.
</example>
<example>
"Rebájale 1,000 al precio": one entry, price, relative true, value null.
</example>
<example>
"Quítale las notas": one entry, notes, clear true.
</example>
<example>
"El apellido de la clienta es Ibarra, aplícalo a todo lo que tiene con nosotros": one entry, client_name, scope client, scope_words "a todo lo que tiene con nosotros".
</example>
<example>
"¿Cuánto falta por pagar?": changes empty, not_a_change true.
</example>
</examples>

{prompts.untrusted("read what they want changed")}"""


def _user_prompt(message_text: str, operation: OperationForChange, today: date, asked: dict | None = None) -> str:
    """`asked`: the question the message answers, `{"field": ..., "ask": ...}` for a value that was asked, or `{"fix": True}` for a correction of the changes just proposed."""
    current = {key: (value.isoformat() if isinstance(value, date) else None if value is None else str(value)) for key, value in operation.values.items()}
    if asked and asked.get("field"):
        question = f"The assistant had asked about the field {asked['field']}: {json.dumps(asked.get('ask') or '', ensure_ascii=False)}. The message is the person's ANSWER to that.\n"
    elif asked:
        question = "The assistant had shown the changes it was going to make and asked what to correct. The message is the person's ANSWER to that.\n"
    else:
        question = ""
    return (f"<context>\nToday is {WEEKDAYS[today.weekday()]} {today.isoformat()}.\nThe operation is a {operation.type} of {json.dumps(operation.client, ensure_ascii=False)}. Current values: "
            f"{json.dumps(current, ensure_ascii=False)}\n{question}</context>\nMessage: {json.dumps(message_text, ensure_ascii=False)}")


def _says_amount_per_person(words: str, message: str) -> bool:
    return bool(_PER_PERSON.search(words) or _PER_PERSON.search(message))


def _check_item(item: ChangeItem, message: str, plain: str, context: str = "") -> Change | str:
    """One entry of the reading: the valid `Change`, or what must be asked about it. `context`: the question the message answers when the change AGENT wrote it («¿Qué día de diciembre sale?»):
    its month counts for the answer «el 15». The fixed path passes none, because its own questions carry a month only as an example."""
    spec = FIELDS[item.field]
    if item.relative or (not item.clear and _RELATIVE.search(item.value_words or "") and spec.kind in ("money", "date")):
        return f"¿En cuánto queda {spec.label.removeprefix('el ').removeprefix('la ').removeprefix('los ')}? Dime el valor final, no cuánto sube o baja."
    if item.clear:
        return Change(item.field, None)
    if not item.value_words or not item.value or normalize(item.value_words) not in plain:
        return f"No me quedó claro cuál es el nuevo valor de {spec.label}. ¿Cuál es?"
    if spec.kind == "date" and not _HAS_MONTH.search(item.value_words) and not _HAS_MONTH.search(context):
        return f"¿De qué mes es {spec.label}? Dime la fecha completa, por ejemplo «el 24 de diciembre»."
    if spec.kind == "money" and item.field == "price" and _says_amount_per_person(item.value_words, message):
        return "Ese precio parece por persona. ¿Cuál es el precio TOTAL del viaje, para todos?"
    try:
        return Change(item.field, parse_value(item.field, item.value))
    except ValueError as error:
        return _INVALID.get(str(error), f"No pude leer el nuevo valor de {spec.label}. ¿Me lo dices otra vez?").format(label=spec.label)


def check_items(items: list[ChangeItem], message: str, scope: str | None = None, context: str = "") -> CheckedChanges:
    """Every entry is checked: the valid ones are kept, the first with a problem is the one asked (`pending`), and the others with a problem wait in `rest` to be asked after it."""
    plain = normalize(message)
    valid: list[Change] = []
    ask, pending, rest = None, None, []
    for item in items:
        result = _check_item(item, message, plain, context)
        if isinstance(result, Change):
            valid.append(result)
        elif ask is None:
            ask, pending = result, item.field
        else:
            rest.append(item.model_dump())
    return CheckedChanges(changes=tuple(valid), scope=scope, ask=ask, pending=pending, rest=tuple(rest))


def check_reading(reading: ChangeReading, message: str, operation: OperationForChange) -> CheckedChanges:
    """Our own rules over the model's answer."""
    if reading.not_a_change or not reading.changes:
        return CheckedChanges(unclear=True)
    # The scope counts only with the words that say it, written in the message (the rule of the amounts): found in the first measurement, the model chose "only this one" on its own for a
    # message that said nothing, which would have skipped the question of CMB-07 and split the client in silence.
    scope = reading.scope if reading.scope and reading.scope_words and normalize(reading.scope_words) in normalize(message) else None
    return check_items(reading.changes[:MAX_CHANGES], message, scope)


_INVALID = {"name_needs_last_name": "El nombre del cliente lleva nombre y apellido. ¿Cómo queda completo?", "phone_invalid": "Ese teléfono no parece completo. ¿Me lo dices con lada?",
            "amount_invalid": "No pude leer ese monto para {label}. ¿Cuánto es?", "date_invalid": "No pude leer esa fecha para {label}. ¿Me la dices completa?",
            "currency_unknown": "Solo manejo pesos (MXN), dólares (USD) y euros (EUR). ¿Cuál es?", "count_invalid": "No pude leer ese número para {label}. ¿Cuántos son?",
            "reason_unknown": "Ese motivo no está en la lista. ¿Cuál es?"}


def interpret_change(conn, tenant_id: int, adapter: llm.ProviderAdapter, *, message_text: str, operation: OperationForChange, today: date, salesperson_id: int | None = None,
                     asked: dict | None = None) -> CheckedChanges:
    """Rules CMB-02 (a required field is changed, not emptied: decided by `change_tools.refusal`), CMB-08 (an ambiguous value is asked) and the closed list of fields. Only decides what
    was SAID; permission, coherence, confirmation and the write are other steps. Raises `llm.InvalidOutputError` if the model cannot fill the schema twice: the caller asks."""
    result = spend.call_model_with_spend(
        conn, tenant_id, "interpret_change", adapter, system=SYSTEM_PROMPT, user=_user_prompt(message_text, operation, today, asked), schema=ChangeReading,
        salesperson_id=salesperson_id, max_tokens=MAX_OUTPUT_TOKENS)
    return check_reading(result.output, message_text, operation)
