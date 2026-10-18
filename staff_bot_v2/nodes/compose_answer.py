# -*- coding: utf-8 -*-
"""`compose_answer`: writes the reply to a question from the tools' results, and never sends a figure the results do not contain (document 07, decision 4; rules CST-03, CST-06).

1. The model writes a short WhatsApp answer from the results (`AnswerText`). It is given NO database access, no ids and no permissions: what it may say is what the code put in `results`.
2. `verify_figures.unverified_figures` checks every amount, count and date. Wrong: ONE regeneration that tells the model which figures were not in the data.
3. Still wrong, or the model failed twice: the answer is RENDERED BY CODE from the results (`render`), plain but faithful. Determinism first: a question is never left unanswered because a
   model misbehaved, and a figure is never sent unchecked.

Nothing in this file imports `langgraph` or `langchain`.
"""
from __future__ import annotations

import json
from datetime import date
from decimal import Decimal

from pydantic import BaseModel, Field

from staff_bot_v2 import llm, prompts, spend
from staff_bot_v2.nodes.common import MAX_OUTPUT_TOKENS
from staff_bot_v2.nodes.query_tools import MAX_ROWS
from staff_bot_v2.nodes.verify_figures import unverified_figures
from staff_bot_v2.summaries import format_date, format_money, format_month
from staff_bot_v2.wording import CANCELLED_STATUSES

MAX_ANSWER_CHARS = 700
NOTHING_FOUND = "No encontré nada con esos datos. ¿Me dices el nombre del cliente o el destino y lo busco otra vez?"


class AnswerText(BaseModel):
    text: str = Field(description="The answer in Mexican Spanish, short, WhatsApp style, plain text.")


# How an answer is WORDED. One source for the two paths that write one: this composer and the query agent's `answer` (document 07: the agent's text carried «28000.00 MXN» and
# «2026-11-01» because it never saw these rules, and it also lacked the hidden-commission and cancelled rules, which are permissions and wording of the franchise, not style).
ANSWER_RULES = """- Every amount, count and date you write must be copied from the RESULTS exactly. Never add, subtract, multiply, average, convert or round anything: if a total is not in the RESULTS, don't say it. The reason: the person acts on these figures with a client, and a figure the tools did not give is invented.
- Money always with its currency (MXN, USD, EUR), written like $40,000 MXN (thousands commas, no decimals when they are .00). Never put amounts of different currencies together, because adding pesos and dollars gives a number that means nothing.
- Write dates the way people say them: 20 dic 2026 (day, three-letter month, year), never as 2026-12-20. Times as 8:30.
- A field that is null or missing was not recorded: say you don't have it registered, and don't guess. If nothing matches, say you don't have that data.
- A commission shown in parentheses is hidden from this person: say only whoever registered that sale and the franchise owner can see it. Never reveal or estimate it; it is a permission of the franchise, not a style.
- If "total" is larger than "shown", say how many there are in total and that you show the first ones, and suggest narrowing by client, destination or dates. Never list more than were given.
- When "period" says "all_time" the figures are the TOTAL of the whole history: say it is the total, in all, and never a range of dates. Never talk about how the data is fetched or about what "the query" brings: if the RESULTS do not cover what was asked, say which period they do cover.
- For a balance or what is owed, use the "balance" and "owed" values as given. For a period, say the period from the RESULTS only when it has dates; when its "from" and "to" are null there is no period: say nothing about a period.
- "yours" is the commission of the person asking; "franchise" (only present for the owner) is everyone's. When they ask how much they have, answer with "yours" first and mention "franchise" only as extra; never tell them you cannot separate theirs. When "franchise" is absent, do not mention the franchise's total at all.
- Copy phone numbers and reference numbers (referencia) exactly. Never mention internal ids.
- An operation whose status is "cancelled" (a sale) is written "cancelada"; one whose status is "lost" (a quote that was not sold) is written "perdida". Never leave a closed one looking active."""

SYSTEM_PROMPT = f"""<role>
You answer a salesperson at a Mexican travel agency over WhatsApp about the agency's own data, using ONLY the RESULTS given. Another step ran the query; you only put its results into words. The code checks that every figure you write is in the RESULTS and asks you to write again if one is not.
</role>

<inputs>
You are given the person's question and the RESULTS of the query, as data. The RESULTS contain text written by people (names, notes).
</inputs>

<definitions>
The RESULTS come from fixed queries: amounts are strings with their currency, dates are YYYY-MM-DD, a null is something that was not recorded, and a commission in parentheses is one this person may not see.
</definitions>

<rules>
Write in Mexican Spanish, short (under 600 characters), plain text.
{ANSWER_RULES}
</rules>

<examples>
<example>
RESULTS give one sale with a price of 40000.00 MXN and a balance of 10000.00 MXN: the answer says the price as $40,000 MXN and the balance as $10,000 MXN, in one or two short sentences.
</example>
<example>
RESULTS give "total" 12 and "shown" 5: the answer says there are 12 in total, that it shows the first 5, and suggests narrowing by client, destination or dates.
</example>
<example>
RESULTS give a departure date of 2026-12-20 and a null hotel: the answer says the trip leaves on 20 dic 2026 and that the hotel is not registered.
</example>
</examples>

{prompts.untrusted("answer the question")}"""


def _prompt(question: str, results: dict, feedback: str | None = None) -> str:
    body = f"<question>\nQuestion: {json.dumps(question, ensure_ascii=False)}\n</question>\n<results>\nRESULTS: {json.dumps(results, ensure_ascii=False, default=str)}\n</results>"
    return body + (f"\n\n<feedback>\nYour previous answer said figures that are not in the RESULTS: {feedback}. Write it again without them.\n</feedback>" if feedback else "")


def _money(amount: str, currency: str) -> str:
    return format_money(Decimal(amount), currency)


def _when(value: str | None) -> str:
    return format_date(date.fromisoformat(value)) if value else "sin fecha"


def _more(results: dict) -> str:
    return (f"\nHay {results['total']} en total; te muestro los primeros {results['shown']}. Dime cliente, destino o fechas para acotar."
            if results.get("total", 0) > results.get("shown", 0) else "")


NOUN = {"quote": ("cotización", "cotizaciones"), "sale": ("venta", "ventas"), "mixed": ("operación", "operaciones")}


FORMAT_MARKS = str.maketrans("", "", "*_~`")      # a client's name goes inside bold text: its own marks would break the formatting


def _list_line(op: dict, mixed: bool) -> str:
    """One operation of a list as a two-line card (document 07, update 2026-10-03): the folio and the client in bold, then the detail separated by commas, always the same fields in the same order: destination,
    departure date, price and, for an active sale, the balance. The folio carries its type when the list mixes quotes and sales. What is not recorded is said ("sin precio"), never left out and never the word None.
    No separator characters between the fields (Edgar: "no me gustan los puntos"): the line reads as a sentence. Whether it is cancelled is said by the group it is under, not by a tag on every card (CAN-09)."""
    folio = f"Referencia {op['folio']}" if op.get("folio") is not None else "Sin referencia"
    kind = ("Venta " if op["type"] == "sale" else "Cotización ") if mixed else ""
    detail = [op["destination"], f"sale {_when(op['departure_date'])}" if op.get("departure_date") else "sin fecha", _money(op["price"], op["currency"]) if op.get("price") else "sin precio"]
    if op.get("balance"):
        detail.append(f"saldo {_money(op['balance'], op['currency'])}")
    return f"*{kind}{folio}: {op['client'].translate(FORMAT_MARKS)}*\n" + ", ".join(detail)


def _list(results: dict) -> str:
    """The list of operations, built by code (Edgar, 2026-10-03: "una lista bien ordenada"): the same shape every time, in the order the tool returned them (active first, the newest folio on top), with no
    comment of its own. A header that says how many, the cards separated by a blank line, the cancelled sales under their own title "Canceladas" and the lost quotes under "Perdidas" (and the others under "Activas" when there is a closed one; a green and
    a red circle, the only decoration), one footer. The query picks the NEWEST (a cap of 5 must never hide the last one registered) and the list SHOWS them from the smallest folio to the largest. Every figure in it IS
    a figure of the results, so it needs no check."""
    operations = results["operations"][:MAX_ROWS]
    kinds = {op["type"] for op in operations}
    mixed = len(kinds) > 1
    noun = NOUN["mixed" if mixed else next(iter(kinds))]
    total, shown = results.get("total", len(operations)), len(operations)
    word = noun[0] if total == 1 else noun[1]
    head = f"*Tienes {total} {word}*" if total <= shown else f"*Tienes {total} {word}; te muestro las {shown} más recientes*"
    folios = [op["folio"] for op in operations if op.get("folio") is not None]
    how = f"escribe por ejemplo «referencia {max(folios)}»" if folios else "escribe «referencia» y su número"      # an example that IS in the list: a phrase that was measured with the real router right after a list
    foot = (f"Para acotar, dime el cliente, el destino o las fechas. Para ver todos los datos de una, {how}." if total > shown else f"Para ver todos los datos de una, {how}.")

    def in_order(group):
        """The operations of a group from the smallest folio to the largest (Edgar: "deberian salir en orden"); one with no folio goes last. WHICH operations are shown is decided by the query (the newest), not here."""
        return sorted(group, key=lambda op: (op.get("folio") is None, op.get("folio") or 0))

    cancelled = in_order([op for op in operations if op["status"] == "cancelled"])
    lost = in_order([op for op in operations if op["status"] == "lost"])
    active = in_order([op for op in operations if op["status"] not in CANCELLED_STATUSES])
    groups = [("🟢", "Activas", active), ("🔴", "Canceladas", cancelled), ("🔴", "Perdidas", lost)] if (cancelled or lost) else [(None, None, active)]
    blocks = []
    for icon, title, group in groups:
        if not group:
            continue
        cards = "\n\n".join(_list_line(op, mixed) for op in group)
        blocks.append(f"{icon} *{title}*\n{cards}" if title else cards)
    return head + "\n\n" + "\n\n".join(blocks) + "\n\n" + foot


KIND_WORD = {"sale": "Venta", "quote": "Cotización"}
STATUS_WORD = {"active": "activa", "cancelled": "cancelada", "lost": "perdida"}      # a sale is cancelled, a quote is lost (2026-10-06)
LEG_WORD = {"outbound": "Ida", "return": "Vuelta", "other": "Vuelo"}
PASSENGER_WORD = {"adult": "adulto", "child": "menor"}
NOTES_MAX = 300
# What a franchise expects to find in a record, in the order it is named when it is missing; the ones that only mean something for a sale are marked.
EXPECTED = (("departure_date", "fecha de salida", False), ("return_date", "fecha de regreso", False), ("price", "precio", False), ("client_phone", "teléfono del cliente", False), ("hotel", "hotel", False),
            ("departure_city", "ciudad de salida", False), ("supplier", "proveedor", False), ("booking_number", "número de reserva", True), ("payment_due_date", "fecha límite de pago", True))


def _clean(value) -> str:
    """A value from the database inside a message: one line, and without the marks that would turn part of it into bold or italics."""
    return " ".join(str(value).translate(FORMAT_MARKS).split())


def _amount(value, currency: str | None) -> str:
    return _money(value, currency) if currency else f"${Decimal(value):,.2f}"


def _moment(value: str) -> str:
    """"2026-12-20 17:45" as "20 dic 2026 17:45"."""
    return f"{_when(value[:10])} {value[11:16]}"


def render_detail(op: dict) -> str:
    """The whole record of ONE operation as a card (Edgar, 2026-10-03: "el detalle en un formato ordenado de lista"; document 07): the folio and the client in bold, the state, then the groups Viaje, Dinero, Abonos, Reserva and Notas, one
    "label: value" per line and no separator marks; a group with nothing to say is not shown; what is not recorded goes in ONE last line (never an invented value, never the word None). Built by code: every value in it IS a value of the
    record, so it needs no check, and the commission appears only when the tool let this person see it (the tool puts a parenthesised note in its place otherwise)."""
    sale, currency = op["type"] == "sale", op.get("currency")
    folio = f"Referencia {op['folio']}" if op.get("folio") is not None else "Sin referencia"
    reason = f" (motivo: {_clean(op['closure_reason'])})" if op["status"] in CANCELLED_STATUSES and op.get("closure_reason") else ""
    head = [f"*{folio}: {_clean(op['client'])}*", f"{KIND_WORD[op['type']]} {STATUS_WORD[op['status']]}{reason}"]

    trip = [("Destino", op.get("destination")), ("Ciudad de salida", op.get("departure_city")), ("Salida", op.get("departure_date") and _when(op["departure_date"])),
            ("Regreso", op.get("return_date") and _when(op["return_date"])), ("Hotel", op.get("hotel")), ("Categoría", op.get("hotel_category"))]
    for flight in op.get("flights") or []:
        route = " a ".join(part for part in (flight.get("from"), flight.get("to")) if part)
        said = ", ".join(part for part in (" ".join(p for p in (flight.get("airline"), flight.get("number")) if p), route, flight.get("departs") and _moment(flight["departs"])) if part)
        trip.append((LEG_WORD.get(flight["leg"], "Vuelo"), said))
    passengers = op.get("passengers") or []
    if passengers:
        trip.append(("Pasajeros", ", ".join(f"{_clean(p['name'])} ({PASSENGER_WORD.get(p['type'], p['type'])}{f', {p['age']} años' if p.get('age') else ''})" for p in passengers)))
    elif op.get("adults") or op.get("children"):
        counts = [f"{op['adults']} adulto{'s' if op['adults'] != 1 else ''}" if op.get("adults") else None, f"{op['children']} menor{'es' if op['children'] != 1 else ''}" if op.get("children") else None]
        trip.append(("Viajan", ", ".join(c for c in counts if c)))

    visible_commission = op.get("commission") is not None and not str(op["commission"]).startswith("(")
    money = [("Precio", op.get("price") and _amount(op["price"], currency)), ("Cotizado originalmente", op.get("quoted_price") and _amount(op["quoted_price"], currency)),
             ("Pagado", op.get("paid") and _amount(op["paid"], currency)), ("Saldo", op.get("balance") and _amount(op["balance"], currency)),
             ("Fecha límite de pago", op.get("payment_due_date") and _when(op["payment_due_date"])), ("Comisión", _amount(op["commission"], op.get("commission_currency") or currency) if visible_commission else None)]
    payments = [(_when(p["date"]), _amount(p["amount"], p["currency"]) + (f" (pagó {_amount(p['paid_in'], p['paid_currency'])})" if p.get("paid_in") and p.get("paid_currency") and p["paid_currency"] != p["currency"] else ""))
                for p in op.get("payments") or []]
    booking = [("Proveedor", op.get("supplier")), ("Número de reserva", op.get("booking_number")), ("Vendedor", op.get("salesperson")), ("Teléfono del cliente", op.get("client_phone")),
               ("Fecha de venta" if sale else "Fecha de cotización", (op.get("booked_on") if sale else op.get("quoted_on")) and (format_month(date.fromisoformat(op["booked_on"])) if sale and op.get("booked_on_is_month") else _when(op.get("booked_on") if sale else op.get("quoted_on"))))]

    def group(title, rows):
        lines = [f"{label}: {_clean(value)}" for label, value in rows if value]
        return f"*{title}*\n" + "\n".join(lines) if lines else None

    notes = " ".join(str(op["notes"]).split()) if op.get("notes") else ""
    blocks = ["\n".join(head), group("Viaje", trip), group("Dinero", money), group("Abonos", payments), group("Reserva", booking),
              f"*Notas*\n{_clean(notes[:NOTES_MAX])}{'…' if len(notes) > NOTES_MAX else ''}" if notes else None]
    missing = [name for key, name, only_sale in EXPECTED if (sale or not only_sale) and not op.get(key)]
    if sale and not visible_commission and op.get("commission") is None:
        missing.append("comisión")
    if missing:
        blocks.append("Sin registrar: " + ", ".join(missing))
    return "\n\n".join(block for block in blocks if block)


def _money_lines(items: list[dict], label: str) -> str:
    return "\n".join(f"• {label}: {_money(i['total'], i['currency'])} ({i['count']})" for i in items)


def _period(results: dict) -> str:
    period = results.get("period") or {}
    start, end = period.get("from"), period.get("to")
    if start and end:
        return f"del {_when(start)} al {_when(end)}"
    return f"hasta el {_when(end)}" if end else ""


def _nothing_found(results: dict) -> str:
    """An empty search says WHAT it searched (2026-10-16; Edgar asked «qué cotizaciones tuve el mes pasado» and was told to give a client or a destination, when the search was about a period). Built by code from `results["searched"]` and
    `results["period"]`, which are what the plan really asked: the type, the status, the client, the destination, the folio and the dates. It asks for a name only when a name was searched; for a period, it offers another period. With no
    `searched` (a caller that did not say) it is the old generic text."""
    searched = results.get("searched")
    if searched is None:
        return NOTHING_FOUND
    if searched.get("folio") is not None:
        return f"No encontré la referencia {searched['folio']} en tu franquicia. Revisa el número, o dime el nombre del cliente o el destino."
    noun = {"quote": "cotizaciones", "sale": "ventas"}.get(searched.get("type"), "operaciones")
    status = {"cancelled": " canceladas", "lost": " perdidas"}.get(searched.get("status"), "")
    span = _period(results)
    named = [f"de {searched['client'].translate(FORMAT_MARKS)}" if searched.get("client") else "", f"a {searched['destination'].translate(FORMAT_MARKS)}" if searched.get("destination") else ""]
    if not (status or span or searched.get("client") or searched.get("destination") or searched.get("booking_number")):
        return f"Todavía no tienes {noun} registradas."
    text = " ".join(part for part in (f"No encontré {noun}{status}", *named, span) if part) + "."
    if searched.get("client") or searched.get("destination"):
        return text + " ¿Está escrito de otra forma? Dime el nombre completo o el destino y lo busco otra vez."
    return text + (" ¿Quieres que busque en otro periodo?" if span else "")


def render(results: dict) -> str:
    """The answer built by code from the results, with no model. Every figure in it IS a figure of the results, so it needs no check."""
    tool = results["tool"]
    if tool == "search_operations":
        if not results["operations"]:
            return _nothing_found(results)
        return _list(results)
    if tool == "look_up_supplier":
        if not results["suppliers"]:
            return "No tengo ese proveedor en tu directorio."
        lines = []
        for item in results["suppliers"]:
            contacts = "; ".join(" ".join(part for part in (c["name"], c["phone"], c["email"]) if part) for c in item["contacts"]) or "sin contactos registrados"
            lines.append(f"• {item['supplier']}: {contacts}")
        return "\n".join(lines) + _more(results)
    metric, span = results["metric"], _period(results)
    if metric == "sales_by_period":
        body = _money_lines(results["sales"], "Ventas") or "No hay ventas en ese periodo."
        return f"Ventas {span}:\n{body}" + (f"\nCanceladas: {results['cancelled_sales']}" if results["cancelled_sales"] else "")
    if metric == "commissions":
        body = _money_lines(results["yours"], "Tuyas") or "No tienes comisiones en ese periodo."
        franchise = _money_lines(results["franchise"], "De toda la franquicia") if results.get("franchise") else ""
        return f"Comisiones {span}:\n{body}" + (f"\n{franchise}" if franchise else "")
    if metric == "payments_due":
        if not results["operations"]:
            return "No hay pagos pendientes en ese plazo."
        owed = _money_lines(results["owed"], "Por cobrar")
        lines = [f"• {o['client']} a {o['destination']}: {_money(o['balance'], o['currency'])}, " + (f"vence {_when(o['payment_due_date'])}" if o["payment_due_date"] else "sin fecha límite") + (" (vencido)" if o["overdue"] else "")
                 for o in results["operations"]]
        return f"Pagos pendientes{' ' + span if span else ''}:\n{owed}\n" +"\n".join(lines) + _more({**results, "shown": len(results["operations"])})
    if metric == "upcoming_trips":
        if not results["operations"]:
            return f"No hay viajes {span}."
        lines = [f"• {o['client']} a {o['destination']}: sale {_when(o['departure_date'])}" for o in results["operations"]]
        return f"Viajes {span}:\n" + "\n".join(lines) + _more({**results, "shown": len(results["operations"])})
    if metric == "conversion":
        if results["quotes_made"] == 0:
            return f"No hubo cotizaciones {span}."
        rate = (f"Conversión de las cerradas: {results['rate_percent']}%." if results["rate_percent"] is not None
                else "Todavía no hay cotizaciones cerradas para calcular la conversión.")
        return (f"Cotizaciones {span}: {results['quotes_made']}. Ya son venta: {results['converted']}. Perdidas: {results['lost']}. "
                f"Siguen abiertas: {results['still_open']}. {rate}")
    raise ValueError(f"no rendering for {results!r}")


def compose_answer(conn, tenant_id: int, adapter: llm.ProviderAdapter, *, question: str, results: dict, salesperson_id: int | None = None) -> tuple[str, bool]:
    """(text, verified_by_model): the model's answer if its figures are all in the results (one regeneration allowed), else the code's rendering (`False`). A budget or provider-cap
    error is NOT caught here: the caller turns it into "not available", as everywhere else."""
    if results["tool"] == "search_operations" and not results["operations"] or results["tool"] == "look_up_supplier" and not results["suppliers"]:
        return render(results), False
    feedback = None
    for _ in range(2):
        try:
            answer = spend.call_model_with_spend(conn, tenant_id, "compose_answer", adapter, system=SYSTEM_PROMPT, user=_prompt(question, results, feedback),
                                                 schema=AnswerText, salesperson_id=salesperson_id, max_tokens=MAX_OUTPUT_TOKENS).output.text.strip()
        except llm.InvalidOutputError:
            break
        wrong = unverified_figures(answer, results)
        if not wrong and answer and len(answer) <= MAX_ANSWER_CHARS:
            return answer, True
        feedback = ", ".join(wrong) if wrong else "the text was empty or too long"
    return render(results), False
