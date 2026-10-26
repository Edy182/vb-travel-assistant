# -*- coding: utf-8 -*-
"""«¿Te redacto el mensaje para el cliente?» (2026-10-25, Edgar): after the person answers an automatic notice that is about a CLIENT, the assistant offers to write the message they would send to that
client, and writes it when they say yes. The first notice that offers it is the quote follow-up («Sigue interesado»); the check-in before a leg of the trip (`checkin`, 2026-10-25) is the second; the coming payment and the overdue payment are the next.

**Why the offer comes after the tap and not inside the notice.** The notice is a template Meta approved with its own buttons; changing a button means a new template and a new approval (and Meta already
reclassified three of the six as MARKETING, which costs more). The person's tap opens WhatsApp's 24-hour window, so the question goes as a normal message with its own two buttons, with no template. The
cost is one more tap.

**What the model sees and does not see** (document 20, the sheet of `draft_client_message`): the client's FIRST name, the destination, the dates, how many travelers, the first name of the person and the name of
the franchise, and how many days the quote has gone without an answer. It never sees prices, commission, cost, phones, other clients or the history; what it writes is checked by code (`acceptable`): no link, no
amount, no number that is not in the facts, no word about commission or cost, and a length a message can have. A text that does not pass, or a model that fails, gives a fixed answer: the person is told it could
not be written and nothing is invented. The person receives the message as a text of its own to copy, edit and send THEMSELVES: the assistant never writes to a client (declared in documents 02 and 17).

**The button ids** carry the case, not a notice: `draft:<kind>:<operation>:yes|no` (document 20 lists them). The notice is already closed when the question is asked (the tap that opened it closed it), so the id
holds what is needed and the answer checks it again: the operation belongs to the franchise, it is the person's own (or they may see the franchise's), and the quote is still open.

Nothing in this file imports `langgraph` or `langchain`.
"""
from __future__ import annotations

import json
import re
from datetime import date

from pydantic import BaseModel, Field

from staff_bot_v2 import llm, permissions, prompts, spend
from staff_bot_v2.contracts import ButtonsMessage, MessageButton, ResultType, TextMessage, User
from staff_bot_v2.summaries import format_date

KINDS = ("quote_followup", "checkin")
ID_KINDS = ("quote_followup",)   # the kinds asked through `draft:<kind>:<operation>:yes|no` (the quote follow-up closes its notice before asking); the check-in is asked by the buttons of its own notice
NODE = "draft_client_message"
MAX_CHARS = 700
YES_LABEL, NO_LABEL = "Sí, redáctalo", "No, gracias"
COULD_NOT = "No pude redactarlo ahora. Intenta de nuevo en un momento."
NOT_ALLOWED = "esa cotización no es tuya, así que no puedo redactar el mensaje."
GONE = "esa cotización ya no está abierta, así que ya no aplica."
GONE_SALE = "esa venta ya no está activa, así que ya no aplica."
LEG_WORD = {1: "ida", 2: "regreso"}   # the check-in notice's stage: which leg of the trip


def button_id(kind: str, operation_id: int, answer: str) -> str:
    return f"draft:{kind}:{operation_id}:{answer}"


def offer(kind: str, operation_id: int, lead: str, client: str) -> ButtonsMessage:
    """The message that closes an answered notice with the question and its two buttons. `lead` is what the assistant already says about the answer («Anotado: sigue interesado...»)."""
    first = first_name(client)
    return ButtonsMessage(body=f"{lead}\n\n¿Te redacto un mensaje para {first}?",
                          buttons=[MessageButton(id=button_id(kind, operation_id, "yes"), label=YES_LABEL),
                                   MessageButton(id=button_id(kind, operation_id, "no"), label=NO_LABEL)])


def first_name(client: str) -> str:
    words = (client or "").split()
    return words[0] if words else "tu cliente"


class MessageText(BaseModel):
    text: str = Field(description="The message the salesperson would send to their client, in Mexican Spanish, plain WhatsApp text.")


SYSTEM_PROMPT = f"""<role>
You write ONE WhatsApp message that a travel-agency salesperson in Mexico will send to their own client. The salesperson reads it, edits it and sends it themselves: you never send anything.
</role>

<inputs>
Each turn you get the kind of message and the facts you may use, as JSON: the client's first name, the destination, the dates, how many travelers, the salesperson's first name, the name of the agency, (for a quote follow-up) how many days the quote has gone without an answer and (for a check-in) which leg it is and its date. Nothing else is known to you.
</inputs>

<definitions>
checkin: the client travels TOMORROW (the leg is `ida`, the trip's departure, or `regreso`, the way back) and the salesperson wants to remind them. The salesperson answered yes to a notice that asked whether the client flies, so the message says it plainly (no «si vas en avión»): online check-in is usually open the day before, and the message tells them to do it today on the airline's own site or app, to bring their official ID and to leave for the airport with time. The reason it matters: a traveler who is reminded the day before arrives with the check-in done; one who is not may queue at the counter or pay for it.
quote_followup: the salesperson sent their client a quote and the client has not answered for some days. The message picks the conversation up again, lightly. The reason it matters: a follow-up that pushes, or that repeats the whole quote, makes the client feel chased and is answered less; a short one that offers help is answered more.
</definitions>

<rules>
1. Use ONLY the facts you are given. Never write a price, an amount, a discount, a deadline, a promise of availability, a flight number or a hotel: you do not have them, and a wrong one reaches a client under the salesperson's name. Why: the salesperson trusts what you write enough to send it.
2. Never mention a commission, a cost or a margin. Why: they are the agency's, not the client's.
3. Address the client by their first name, in informal «tú», and sign with the salesperson's first name and the agency's name. Why: the message goes out as the salesperson's own.
4. Two to four short sentences, warm and plain, no list, no bold, no links, at most one emoji. Why: it is read on a phone between other messages.
5. For quote_followup: mention the destination (and the dates when you have them), ask whether they had a chance to look at the quote and offer to answer questions or adjust it. Do not say how many days have passed unless it is natural; never reproach silence.
6. If a fact is missing, write without it. Do not ask the salesperson for it and do not leave placeholders such as [fecha].
7. For checkin: say it is tomorrow (with the date when you have it), say plainly that they can do their check-in online today on the airline's site or app (never «si vas en avión»: the salesperson already confirmed they fly by asking for this message), remind them to carry their official ID and wish them a good trip; for `regreso` it is the flight back from the destination. Never state an airline, a flight number, a time or how many hours before the check-in opens (the airlines differ and you do not have them). Why: a wrong airline or hour sent under the salesperson's name makes the client miss the check-in.
</rules>

<examples>
<example>
Facts: first name Julián, destination Cancún, departs 20 dic 2026, returns 27 dic 2026, 2 travelers, salesperson Gisela, agency Viajes Bumeran Polaris, 4 days without an answer. Message: «Hola Julián, ¿cómo estás? Quería saber si pudiste revisar la cotización de Cancún del 20 al 27 de diciembre. Si tienes dudas o quieres ajustar algo, con gusto lo vemos. Gisela, Viajes Bumeran Polaris».
</example>
<example>
Facts: first name Norma, destination Los Cabos, no dates, salesperson Edgar, agency Viajes Bumeran Polaris. Message: «Hola Norma, ¿qué tal? ¿Pudiste ver la cotización a Los Cabos que te mandé? Cualquier duda o cambio que quieras, aquí estoy. Edgar, Viajes Bumeran Polaris».
</example>
<example>
Kind checkin, facts: first name Julián, destination Cancún, leg ida, date 20 dic 2026, salesperson Gisela, agency Viajes Bumeran Polaris. Message: «Hola Julián, mañana 20 de diciembre sales a Cancún. Hoy puedes hacer tu check-in en línea desde la página o la app de tu aerolínea. Lleva tu identificación oficial y sal con tiempo al aeropuerto. ¡Buen viaje! Gisela, Viajes Bumeran Polaris».
</example>
<example>
Kind checkin, facts: first name Norma, destination Los Cabos, leg regreso, no date, salesperson Edgar, agency Viajes Bumeran Polaris. Message: «Hola Norma, mañana es tu regreso de Los Cabos. Hoy puedes hacer tu check-in en línea desde la página o la app de tu aerolínea. No olvides tu identificación oficial. ¡Buen regreso! Edgar, Viajes Bumeran Polaris».
</example>
</examples>

{prompts.untrusted("write the message")}"""


def facts_of(conn, tenant_id: int, operation_id: int, person_id: int, *, today: date, leg: int | None = None) -> dict | None:
    """The facts the model may see, with the ids the checks need; None when the operation is not the franchise's."""
    with conn.cursor() as cur:
        cur.execute("SELECT o.type, o.status, o.vendedor_id, c.name, o.destination, o.departure_date, o.return_date, o.adults, o.children, o.quote_date, "
                    "(SELECT nombre FROM vendedores WHERE id = %s AND tenant_id = o.tenant_id), (SELECT name FROM tenants WHERE id = o.tenant_id) "
                    "FROM operations o JOIN clients c ON c.id = o.client_id WHERE o.id = %s AND o.tenant_id = %s", (person_id, operation_id, tenant_id))
        row = cur.fetchone()
    conn.commit()
    if row is None:
        return None
    kind, status, owner, client, destination, departure, back, adults, children, quote_date, agent, agency = row
    facts = {"first_name": first_name(client), "destination": destination or "", "departs": format_date(departure) if departure else None,
             "returns": format_date(back) if back else None, "travelers": (adults or 0) + (children or 0) or None, "salesperson": first_name(agent or ""),
             "agency": agency or "", "days_without_an_answer": (today - quote_date).days if quote_date and today >= quote_date else None}
    if leg in LEG_WORD:   # a check-in: which leg and its date (the other fields of the trip stay, they are the same trip)
        day = departure if leg == 1 else back
        facts.update({"leg": LEG_WORD[leg], "date": format_date(day) if day else None})
        facts.pop("days_without_an_answer")
    return {"type": kind, "open": status == "active", "owner": owner, "client": client, "facts": facts}


def prompt_of(kind: str, facts: dict) -> str:
    return f"<kind>{kind}</kind>\n<facts>\n{json.dumps(facts, ensure_ascii=False)}\n</facts>"


_LINK = re.compile(r"https?:|www\.", re.IGNORECASE)
_NOT_THE_CLIENTS = re.compile(r"comisi|costo|margen|descuento|\$", re.IGNORECASE)
_NUMBER = re.compile(r"\d+")


def acceptable(text: str, facts: dict) -> bool:
    """What the code requires of the text, because the model may not be trusted with it: not empty and not longer than a message, no link, no amount and nothing about commission, cost or discount, no bold or
    list, and every number in it (a day, a year) is one of the facts' (a price or a flight number the model made up would be a number that is not). Heuristic, not a proof: a wrong word that is not a number
    gets through, and that is why the person reads the text before sending it."""
    if not text or len(text) > MAX_CHARS or _LINK.search(text) or _NOT_THE_CLIENTS.search(text):
        return False
    if "*" in text or "\n•" in text or text.lstrip().startswith(("•", "-")):
        return False
    allowed = set(_NUMBER.findall(json.dumps(facts, ensure_ascii=False)))
    return all(number in allowed for number in _NUMBER.findall(text))


def write(conn, adapter, user: User, kind: str, operation_id: int, *, today: date, leg: int | None = None) -> dict:
    """The answer to «Sí, redáctalo»: the message as a text of its own, or why it cannot be written. A budget or provider-cap error is NOT caught here: the caller says the service is not available."""
    tenant_id, person = user["tenant_id"], user["salesperson_id"]
    found = facts_of(conn, tenant_id, operation_id, person, today=today, leg=leg)
    if found is None or kind not in KINDS:
        return {"result": {"type": ResultType.NOT_DONE.value, "data": {"reason": GONE}}}
    if permissions.only_person(user) not in (None, found["owner"]):
        return {"result": {"type": ResultType.NOT_DONE.value, "data": {"reason": NOT_ALLOWED}}}
    wanted = "quote" if kind == "quote_followup" else "sale"   # a quote follow-up is about an open quote; a check-in about an active sale
    if found["type"] != wanted or not found["open"]:
        return {"result": {"type": ResultType.NOT_DONE.value, "data": {"reason": GONE if wanted == "quote" else GONE_SALE}}}
    try:
        text = spend.call_model_with_spend(conn, tenant_id, NODE, adapter, system=SYSTEM_PROMPT, user=prompt_of(kind, found["facts"]), schema=MessageText,
                                           salesperson_id=person, temperature=0.3, max_tokens=400).output.text.strip()
    except llm.InvalidOutputError:
        text = ""
    if not acceptable(text, found["facts"]):
        return {"result": {"type": ResultType.GENERAL_ANSWER.value, "data": {"text": COULD_NOT}}}
    # ONE message, the draft alone: `respond` merges adjacent texts, so an introduction would travel glued to it and the person would copy it too. The tap they just made says what it is.
    return {"output": [TextMessage(body=text).model_dump()]}


def decline() -> dict:
    return {"result": {"type": ResultType.GENERAL_ANSWER.value, "data": {"text": "Va."}}}
