# -*- coding: utf-8 -*-
"""`plan_query`: the model node that understands "how much commission do I have so far?" (request 4, document 07, sheet 7 of document 20).

The model PICKS ONE of the read-only tools and fills its parameters; it never sees the database, the session, other people's data or an id. A single call with a typed plan,
not a loop: document 18 and slice 3 of document 21 say to start with one tool call and add the bounded loop only if an evaluation shows a question that needs two
(so `iteration_control` and `cut_off` of document 07 are not built; see document 06 for the reasoning).

Two layers, like every model node here: `QueryPlan` is what the model fills (a strict JSON schema, each `description` travels to the API as an instruction); `CheckedPlan` is what
leaves this node after OUR code has checked it: dates parsed and ordered, the metric from the closed list, text trimmed. The model proposes, the code decides.

Nothing in this file imports `langgraph` or `langchain`.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date
from typing import Literal

from pydantic import BaseModel, Field

from staff_bot_v2 import llm, prompts, spend
from staff_bot_v2.contracts import DocumentType
from staff_bot_v2.nodes.common import MAX_OUTPUT_TOKENS, Conversation, conversation_text
from staff_bot_v2.nodes.query_tools import METRICS

MAX_TEXT = 80
WEEKDAYS = ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo")


class QueryPlan(BaseModel):
    tool: Literal["search_operations", "aggregate_summary", "look_up_supplier", "read_document", "unsupported"] = Field(
        description="search_operations: sales or quotes (one, or a list). aggregate_summary: a figure for a period (commissions, payments due, upcoming trips, conversion, sales). "
                    "look_up_supplier: a supplier or one of its contacts. read_document: what a stored document of a sale or quote SAYS (its text: an itinerary, a voucher, a quote). "
                    "unsupported: the question needs something none of these give.")
    one_operation: bool = Field(description="search_operations only: true if the question is about ONE particular sale or quote (its price, dates, hotel, flight, balance...); false for a list or a count.")
    whole_record: bool = Field(description="search_operations with one_operation true only: true if the person asks for the operation ITSELF, all of its data or its details in general, with no particular fact (for example asking to be told about a client by name, or for the data of a client's quote); "
                                           "false if they ask for one thing (a time, an amount, a date, a phone, a hotel, who sold it, whether it is paid) or for a list, a count or a figure.")
    client: str | None = Field(description="The client's name as the person said it (first name, surname or both), or null.")
    destination: str | None = Field(description="The destination as said, or null.")
    operation_type: Literal["quote", "sale"] | None = Field(description="quote or sale if the question says which, else null. Null when it doesn't say.")
    status: Literal["active", "cancelled", "lost"] | None = Field(description="Only if the question says cancelled, lost or active. Otherwise null.")
    folio_number: int | None = Field(description="The referencia number (or «folio», the old word for it) if the question gives one, else null.")
    booking_number: str | None = Field(description="The booking/reservation number if the question gives one, else null.")
    date_field: Literal["booked", "departure", "payment_due"] | None = Field(
        description="Which date the period refers to: booked (when it was sold or quoted), departure (when the trip starts), payment_due. Null if no period was asked.")
    date_from: str | None = Field(description="Start of the period as YYYY-MM-DD (resolve 'this month', 'last week', 'in December' from today's date), or null.")
    date_to: str | None = Field(description="End of the period as YYYY-MM-DD, or null.")
    metric: Literal["commissions", "payments_due", "upcoming_trips", "conversion", "sales_by_period"] | None = Field(
        description="aggregate_summary only: commissions (how much commission), payments_due (what is owed / which payments are due), upcoming_trips (who travels soon), "
                    "conversion (how many quotes became sales), sales_by_period (how much was sold). Null for other tools.")
    whose: Literal["mine", "franchise"] | None = Field(
        description="commissions only: franchise if the question is about the whole franchise or everyone's commission ('how much does the agency have', 'all commissions'); mine "
                    "if it is about the asker's own ('how much do I have'); null otherwise.")
    all_time: bool = Field(description="aggregate_summary only: true if the person asks for the whole history, with no period (in all, in total, since the start, all time), so that no month is assumed for them; false when a period is said or none is meant (then this month is used). Never true when a period is given.")
    supplier: str | None = Field(description="look_up_supplier only: the supplier's name as said, or null.")
    person: str | None = Field(description="look_up_supplier only: the contact person's name as said, or null.")
    document_type: DocumentType | None = Field(description="read_document only: the kind of document the question is about (itinerary, quote, voucher, payment_proof, other) if the question names it, else null. Never id_document or passport: those are not read.")


@dataclass(frozen=True)
class CheckedPlan:
    """What the rest of the system gets, already checked by code."""
    tool: str
    one_operation: bool = False
    whole_record: bool = False
    client: str | None = None
    destination: str | None = None
    operation_type: str | None = None
    status: str | None = None
    folio_number: int | None = None
    booking_number: str | None = None
    date_field: str | None = None
    date_from: date | None = None
    date_to: date | None = None
    metric: str | None = None
    whose: str | None = None
    supplier: str | None = None
    person: str | None = None
    document_type: str | None = None
    all_time: bool = False


SYSTEM_PROMPT = f"""<role>
You read a question that a salesperson at a Mexican travel agency asks over WhatsApp about the agency's own data (sales and quotes, commissions, payments, trips, suppliers) and choose ONE tool with its parameters. You do not answer: another step runs the tool with fixed queries and writes the answer, so what you leave null is simply not filtered.
</role>

<inputs>
You are given today's date and weekday, the message and, when there is some, the bot's last messages, the operation in focus and the person's previous messages. Messages are short, informal Spanish.
</inputs>

<definitions>
The tools, by what the person wants to get back:
- search_operations: sales or quotes themselves, one or a list. one_operation is true when the question is about ONE particular trip and asks for something of it (a time, an amount, a hotel, who sold it, whether it is paid); false for a list or a count. Asking to SEE what the person has is a list too: they want to read the operations, not a total.
  whole_record is true, with one_operation, when the person asks for the operation ITSELF, all of its data or its details in general, with no particular fact. A message that only points at ONE trip, by its client or its destination, and asks nothing specific about it (to be told about it, to see it) asks for the whole record, and one_operation is true; false when they ask for one thing, a list, a count or a figure.
- aggregate_summary: a FIGURE for a period, an amount or a count the person asks HOW MUCH or HOW MANY of. metric is one of commissions, payments_due, upcoming_trips, conversion, sales_by_period, and is used only for those totals, never to show the operations themselves. A question about the whole history (a total with no period, in all, since the beginning) sets all_time to true and gives no dates; a question with a period gives its dates, and one with neither means this month.
- look_up_supplier: the directory of suppliers and their contacts.
- read_document: what a stored document of a sale or quote SAYS (a date, a hotel, a flight, an amount written in the file itself), as opposed to the data the agency registered. client, destination, referencia number and document_type identify which document.
- unsupported: any other question about the data that none of these tools gives.

A question about what ONE client's sale has (its commission, price, balance, hotel, flight) is search_operations with one_operation true and the client's name, even when it mentions commission. aggregate_summary is for totals over many sales or over a period.

Periods are resolved from today's date into YYYY-MM-DD, and date_field says which date the period is about: booked when it was sold or quoted, departure when the trip starts, payment_due when a payment is due.
</definitions>

<rules>
- Fill only what the message says. A client, destination, type or period that you guess narrows the search to the wrong rows without anyone noticing; null always means "no filter".
- Names go as the person wrote them; the code matches them against the database. Never complete a surname.
- When the bot's last messages are given, a short follow-up continues the topic of the last one: keep its tool and metric and change only what the follow-up changes.
- When an operation in focus is given and the question refers to it ("it", "that sale") or names nobody, the question is about that operation: one_operation is true and client stays null. A question that names a client or a destination is about what it names, focus or not.
- When the person's previous messages are given and the message only names a client or a place, it completes the previous question about that name; a message that is a complete question is planned on its own.
</rules>

<examples>
<example>
Question: how much did Elena pay. search_operations, one_operation true, whole_record false, client "Elena".
</example>
<example>
Question: tell me everything about Mauricio's quote. search_operations, one_operation true, whole_record true, client "Mauricio", operation_type quote.
</example>
<example>
Question: which sales did I close in August. search_operations, one_operation false, date_field booked, date_from 08-01, date_to 08-31 of the year that today's date points to.
</example>
<example>
Question: how much commission does the whole agency have this month. aggregate_summary, metric commissions, whose franchise, the month as the period.
</example>
<example>
Question: who travels next week. aggregate_summary, metric upcoming_trips, date_field departure, the week as the period.
</example>
<example>
Question: what hotel does the voucher of Daniel say. read_document, client "Daniel", document_type voucher.
</example>
<example>
Question: how many people called the agency yesterday. unsupported.
</example>
</examples>

{prompts.untrusted("interpret the question")}"""


def _user_prompt(message_text: str, today: date, recent_bot: tuple[str, ...] = (), focus: tuple[str, str] | None = None, previous_user: tuple[str, ...] = ()) -> str:
    """The data part of the prompt. The conversation's context (document 20, sheet 1) is shown only when there is some: without it the prompt is what it was before."""
    context = conversation_text(Conversation(recent_bot, previous_user, focus))
    return f"<context>\nToday is {WEEKDAYS[today.weekday()]} {today.isoformat()}.\n</context>\n{context}Message: {json.dumps(message_text, ensure_ascii=False)}"


def _text(value: str | None) -> str | None:
    value = " ".join((value or "").split())[:MAX_TEXT]
    return value or None


def _day(value: str | None) -> date | None:
    try:
        return date.fromisoformat((value or "").strip())
    except ValueError:
        return None  # a date the model got wrong is no date: the period falls back to the tool's default, it is never guessed


def check_plan(plan: QueryPlan) -> CheckedPlan:
    """Our own rules over the model's answer. The tool is from the closed list (the schema says so and it is checked again); the period is ordered; a metric only travels with
    `aggregate_summary`; nothing the model says reaches SQL except as a bound parameter of a tool with fixed SQL."""
    date_from, date_to = _day(plan.date_from), _day(plan.date_to)
    if date_from and date_to and date_from > date_to:
        date_from, date_to = date_to, date_from
    if plan.tool == "aggregate_summary":
        metric = plan.metric if plan.metric in METRICS else None
        return CheckedPlan("aggregate_summary" if metric else "unsupported", metric=metric, whose=plan.whose if metric == "commissions" else None, date_from=date_from, date_to=date_to,
                           all_time=bool(plan.all_time) and not (date_from or date_to))     # a period said wins over «all time»: the model proposes, the code decides
    if plan.tool == "look_up_supplier":
        supplier, person = _text(plan.supplier), _text(plan.person)
        return CheckedPlan("look_up_supplier", supplier=supplier, person=person)   # with no name it is the directory itself ("qué proveedores tengo"): the tool lists the first few and says how many there are
    if plan.tool == "read_document":
        kind = plan.document_type if plan.document_type and not plan.document_type.sensitive else None   # an identity document is never read, whatever the model says (document 07, decision 2)
        folio = plan.folio_number if plan.folio_number and plan.folio_number > 0 else None
        return CheckedPlan("read_document", client=_text(plan.client), destination=_text(plan.destination), folio_number=folio, booking_number=_text(plan.booking_number),
                           operation_type=plan.operation_type, document_type=kind.value if kind else None)
    if plan.tool == "search_operations":
        folio = plan.folio_number if plan.folio_number and plan.folio_number > 0 else None
        date_field = plan.date_field if (date_from or date_to) else None
        return CheckedPlan("search_operations", one_operation=bool(plan.one_operation), whole_record=bool(plan.one_operation and plan.whole_record), client=_text(plan.client), destination=_text(plan.destination),
                           operation_type=plan.operation_type, status=plan.status, folio_number=folio, booking_number=_text(plan.booking_number),
                           date_field=date_field, date_from=date_from, date_to=date_to)
    return CheckedPlan("unsupported")


def plan_query(conn, tenant_id: int, adapter: llm.ProviderAdapter, *, message_text: str, today: date, salesperson_id: int | None = None,
               recent_bot: tuple[str, ...] = (), focus: tuple[str, str] | None = None, previous_user: tuple[str, ...] = ()) -> CheckedPlan:
    """Rules CST-01 (the four kinds of question) and CST-08 (the directory is queried here). This function only decides WHAT to read; reading, permissions and the answer are
    other steps. Raises `llm.InvalidOutputError` if the model cannot fill the schema twice: the caller asks the person instead of guessing."""
    result = spend.call_model_with_spend(
        conn, tenant_id, "plan_query", adapter, system=SYSTEM_PROMPT, user=_user_prompt(message_text, today, recent_bot, focus, previous_user), schema=QueryPlan,
        salesperson_id=salesperson_id, max_tokens=MAX_OUTPUT_TOKENS)
    return check_plan(result.output)
