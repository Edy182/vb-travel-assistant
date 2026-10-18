# -*- coding: utf-8 -*-
"""EXPERIMENT (2026-10-05, Edgar): registration (requests 1 to 3) with an agent for what the fixed reading cannot use. OFF unless `REGISTER_AGENT=1`. Fourth experiment after documents, queries and changes.

Why this scope: the real chat showed the same gap in this flow that the change path had: on the summary of a registration, «La fecha de la venta es en septiembre» (a month and no day) got «No pude entender qué cambiar»,
and any answer the reader could not use gets a fixed note («No pude leer ese dato») whose text only fits the cases someone wrote it for. Edgar's decision (2026-10-04): a gap of understanding is not patched with another
rule; the area gets an agent that understands by itself and only the risky part stays in code.

What it is, and what it is NOT. It is a fallback with two terminal tools, called ONLY when the fixed reading (`read_material`) took nothing from the person's message: `ask` (the agent WRITES the question; the code STORES it
with the draft and the person's answer comes back alone with the question in front of it, sheet 3 of document 20: `read_material(question=...)`) and `reply` (it says what it could not do). Everything that already
worked is untouched: the reading of the first message (a chat export, a PDF, a long text), the answers it can read, Corregir when it changes something, the confirmation, the write. Declared deviation from document 06: the
fixed notes («No pude entender qué cambiar», «No pude leer ese dato») are replaced by the agent's words while the flag is on. A FULL agent for registration (it reading the first message and deciding every question) is NOT built:
it would replace the part that works and the measurement to adopt it is large; this is the smallest thing that closes the gap that was seen, and it adds a model call only when the fixed path would have said «no entendí».

What the model never decides: a value (it asks, it never fills), a permission, the draft, whether something is registered, a currency. A value still enters only through `read_material` and its checks (the words
must be in the person's message).

**Declared change of scope (2026-10-10, Edgar, from Gisela's chat: «Si , el proveedor es hotel do» was saved as the supplier, and «Valeria bala» became a second client next to «Valerie Bala Duarte»).** The supplier and the
client are no longer decided by the code alone: when the flag is on, two more steps of the agent decide WHICH ENTRY OF THE FRANCHISE'S OWN LISTS a message means (`decide_supplier`, `decide_client`; document 06, «The register
agent chooses among the franchise's own lists»). The pattern is the one `decide_discard` already uses: the CODE builds the candidate list from the database, the model picks ONE terminal tool and a number of that list, and the
code validates it (a number outside the list is ignored; a NEW supplier's name must be made of words of the person's message). The model never writes an id, a permission or a value that is not in the lists or in the message.

Nothing in this file imports `langgraph` or `langchain`.
"""
from __future__ import annotations

import json
import os
from datetime import date
from typing import Literal

from pydantic import BaseModel, Field

from dataclasses import dataclass

from staff_bot_v2 import prompts, spend
from staff_bot_v2.nodes.common import MAX_OUTPUT_TOKENS
from staff_bot_v2.nodes.resolve_supplier import normalize_supplier_name
from staff_bot_v2.nodes.write_operation import ClientCandidate
from staff_bot_v2.operation_data import OperationData, clean_name

ENV_FLAG = "REGISTER_AGENT"
NODE = "register_agent"
MAX_TEXT_CHARS = 300


def enabled() -> bool:
    return os.environ.get(ENV_FLAG, "").strip() == "1"


class AssistStep(BaseModel):
    tool: Literal["ask", "reply", "upload_link", "discard", "read_file"] = Field(description="The ONE tool to call. read_file: the person says the data is in the FILE they already sent for this registration and the registration has kept files; the code reads the file again for what is still missing. discard: the person clearly asks to throw away THIS registration in progress (the code asks them to confirm first). ask: something is missing or incomplete and only the person can say it. reply: the message is not data of this registration, or there is nothing to ask. upload_link: the person says they will upload or have an exported chat or a zip of a conversation.")
    text: str | None = Field(default=None, description="The question (ask) or the short explanation (reply), in Mexican Spanish, plain text, at most two short sentences. Null with upload_link.")


SYSTEM_PROMPT = f"""<role>
A salesperson at a Mexican travel agency is registering a quote or a sale over WhatsApp. The bot's fixed reader could not use their last message: nothing in it fit what the bot was asking for or correcting. You decide what the bot says next, calling exactly ONE tool. You change nothing and invent nothing.
</role>

<inputs>
You are given today's date, the data the registration already has, what the bot had asked (or that the person was correcting the summary), what the fixed reader threw away and why, and the message.
</inputs>

<definitions>
Tools:
- ask(text): ONE short question that asks only for what is missing or incomplete (the DAY when only a month was given, or which of two things they mean). The person's answer comes back to you alone, read with your question in front of it.
- reply(text): the message is not data of this registration (a question, a greeting, another request) or there is nothing to ask: say in one or two short sentences what you could not do and what you need (the data of the operation: dates, price, commission...).
- discard(): the person clearly asks, in any words, to throw away THIS registration in progress. The code asks them to confirm before anything is lost; it takes no text. It is not for a sale or quote that is already saved: asking to cancel one of those is another request, and then you reply.
- read_file(): the person says the data you need (a price, a supplier, a date...) is in the FILE or document they already sent for this registration. Use it ONLY when the line «Files kept with this registration» says there is at least one. The code reads the file again for what is still missing and goes on; it takes no text. If there is no file kept, do not use it: reply that you have no file for this registration and ask for the data.
- upload_link(): the person says they are going to upload or send, or have sent, an EXPORTED chat or a .zip or .txt file of a conversation (WhatsApp does not let the bot receive those as attachments). The code gives them the link; it takes no text.

A date is complete with a day and a month (the year is the next such date after today when it is not said). A month alone, a fuzzy period of the month or a week that is not named are incomplete: ask the day.
</definitions>

<rules>
- Ask only for what is missing; never ask for what the message already said, and never ask two things.
- Never say that something was changed or registered and never give a value of your own: the person confirms a summary the code builds.
- Do not ask whether a price is the total or per person: the system asks that on its own.
- When there is no registration yet (the person's first message) you cannot ask: use reply, or upload_link.
- Speak as a colleague, without internal words (draft, field names, JSON).
</rules>

<examples>
<example>
The registration has a departure but the person answers the return question with just a month: ask for the day of that month, in one short question.
</example>
<example>
The first message is a greeting with no trip data: reply, saying you register quotes and sales and what data you need.
</example>
<example>
The person says they will send the exported chat of the conversation with the client: upload_link.
</example>
<example>
The person says, in their own words, to forget this registration: discard.
</example>
<example>
The person asks to cancel the sale of a named client that is already saved: reply, saying that is another request and that this chat is for registering.
</example>
</examples>

{prompts.untrusted("decide what the bot says next")}"""


def _facts(data: OperationData) -> dict:
    """The data the registration already has, as the model reads it (empty values left out)."""
    raw = {"kind": data.kind.value, "client": data.primary_passenger, "destination": data.destination, "departure_date": data.departure_date, "return_date": data.return_date,
           "price": data.price, "currency": data.currency, "commission": data.commission, "supplier": data.supplier_name, "payment_due_date": data.payment_due_date,
           "sale_date": data.operation_date, "adults": data.adults, "children": data.children, "hotel": data.hotel}
    return {key: (value.isoformat() if isinstance(value, date) else str(value)) for key, value in raw.items() if value not in (None, "", ())}


def _prompt(data: OperationData, message: str, today: date, *, asked: list[str] | None, fixing: bool, dropped: dict, question: str | None, first_message: bool = False, kept_files: int = 0) -> str:
    if first_message:
        what = "There is no registration yet: this is the person's first message and the fixed reader found no trip data in it."
    elif fixing:
        what = "The person pressed Corregir on the summary of the registration and was asked what to correct."
    elif asked:
        what = f"The bot had asked for: {json.dumps(asked, ensure_ascii=False)}."
    else:
        what = "The bot was asking for the data of the registration."
    if question:
        what += f" Its question was written by you earlier: {json.dumps(question, ensure_ascii=False)}. The message is the ANSWER to it."
    thrown = f"\nThe fixed reader threw away: {json.dumps(dropped, ensure_ascii=False)}" if dropped else ""
    return (f"Today is {today.isoformat()}.\nThe registration has: {json.dumps(_facts(data), ensure_ascii=False)}\nFiles kept with this registration (already read once): {kept_files}.\n{what}{thrown}\nMessage: {json.dumps(message, ensure_ascii=False)}")


def assist(conn, tenant_id: int, adapter, *, data: OperationData, message: str, today: date, asked: list[str] | None = None, fixing: bool = False, dropped: dict | None = None,
           question: str | None = None, first_message: bool = False, salesperson_id: int | None = None, kept_files: int = 0) -> AssistStep | None:
    """The agent's turn for a message the fixed reading could not use: an `AssistStep`, or None when it said nothing usable (the caller keeps its fixed note). Raises `llm.InvalidOutputError` if the model
    cannot fill the schema twice: the caller keeps its fixed note too."""
    step = spend.call_model_with_spend(conn, tenant_id, NODE, adapter, system=SYSTEM_PROMPT,
                                       user=_prompt(data, message, today, asked=asked, fixing=fixing, dropped=dropped or {}, question=question, first_message=first_message, kept_files=kept_files),
                                       schema=AssistStep, salesperson_id=salesperson_id, max_tokens=MAX_OUTPUT_TOKENS).output
    if step.tool == "read_file" and kept_files == 0:   # there is nothing to read: the claim is corrected here, never trusted
        return AssistStep(tool="reply", text="No tengo ningún archivo guardado con este registro. Dime el dato y lo apunto.")
    if step.tool in ("upload_link", "discard", "read_file"):   # no text: the code builds the link / asks the confirmation / reads the file (the agent never sees a token, deletes anything or opens a file itself)
        return AssistStep(tool=step.tool, text=None)
    text = " ".join((step.text or "").split())[:MAX_TEXT_CHARS]
    tool = "reply" if first_message and step.tool == "ask" else step.tool   # there is no draft yet to store a question with: it is said, not stored
    return AssistStep(tool=tool, text=text) if text else None


# ---- a message the router could not place, while the person has registrations in progress ----

class DiscardStep(BaseModel):
    tool: Literal["discard", "keep"] = Field(description="discard: the person clearly asks to throw away one of the registrations in progress. keep: anything else.")
    draft_number: int | None = Field(default=None, description="discard only: the NUMBER of that registration in the list. Null with keep.")


DISCARD_PROMPT = f"""<role>
A salesperson at a Mexican travel agency has registrations (quotes or sales) IN PROGRESS: started, not saved yet. They wrote a message that the bot could not place in any of its requests. You decide ONE thing: whether they clearly ask, in any words, to throw away one of those registrations in progress. The code asks them to confirm before anything is lost.
</role>

<inputs>
You are given the numbered list of registrations in progress and the message.
</inputs>

<definitions>
discard(draft_number): the message is clearly about throwing away one registration in progress. keep(): anything else.

Only registrations IN PROGRESS can be discarded. A message about a sale or quote that is already SAVED is another request: keep. A question, a greeting, a payment, a doubt, a comment about the bot, or a message with data for the registration: keep.
</definitions>

<rules>
- With one registration in the list, discard means that one. With several, discard only if the message says or makes clear which one (a name, a destination); otherwise keep.
- Use only the numbers of the list. When in doubt, keep: a confirmation question that was not needed is noise, and a discard that was not wanted loses work.
</rules>

<examples>
<example>
One registration in the list and the message says to drop it: discard that number.
</example>
<example>
Two registrations in the list and the message says to drop the one to a destination that only one of them has: discard that number.
</example>
<example>
Two registrations in the list and the message only says to drop it: keep, because it does not say which.
</example>
<example>
The message asks to delete a saved sale of a named client: keep.
</example>
</examples>

{prompts.untrusted("decide this")}"""


def decide_discard(conn, tenant_id: int, adapter, *, message: str, drafts: list[str], salesperson_id: int | None = None) -> int | None:
    """The 1-based position (in `drafts`) of the registration the person asks to throw away, or None. A model failure is None too: the fixed message stays, nothing is asked."""
    listed = " | ".join(f"{i}. {name}" for i, name in enumerate(drafts, start=1))
    step = spend.call_model_with_spend(conn, tenant_id, NODE, adapter, system=DISCARD_PROMPT, schema=DiscardStep, salesperson_id=salesperson_id, max_tokens=MAX_OUTPUT_TOKENS,
                                       user=f"Registrations in progress: {listed}. Message: {json.dumps(message, ensure_ascii=False)}").output
    if step.tool == "discard" and step.draft_number is not None and 1 <= step.draft_number <= len(drafts):
        return step.draft_number
    return None


# ---- the supplier a message means: one entry of the franchise's directory, or a new name ----

MAX_NAME_CHARS = 100


class SupplierStep(BaseModel):
    tool: Literal["choose", "new", "forgot", "ask"] = Field(description="The ONE tool to call. choose: the message names a supplier of the list. new: it names one that is NOT in the list. forgot: the person does not remember (only when allowed). ask: no supplier is named, or it could be two of the list.")
    number: int | None = Field(default=None, description="choose only: the NUMBER of the supplier in the list. Null with the other tools.")
    name: str | None = Field(default=None, description="new only: the name of the supplier alone, copied from the words of the message. Null with the other tools.")
    text: str | None = Field(default=None, description="ask only: ONE short question in Mexican Spanish, plain text. Null with the other tools.")


SUPPLIER_PROMPT = f"""<role>
A salesperson at a Mexican travel agency is registering a quote or a sale over WhatsApp and was asked which supplier (wholesaler) it is with. You decide which supplier their message means, calling exactly ONE tool.
</role>

<inputs>
You are given the franchise's directory of suppliers as a numbered list, whether the person may say they do not remember, the question the bot asked (when you wrote it earlier) and the person's message.
</inputs>

<definitions>
Tools:
- choose(number): the message names, in any words, ONE supplier of the list: another spelling, spacing or accents, a sentence around the name, or its position in the list. Give the number of the list.
- new(name): the message names a supplier that is NOT in the list. `name` is only the name of the supplier, copied from the words of the message, without the words around it.
- forgot(): the person says they do not remember or do not know the supplier. Only when the inputs say they may.
- ask(text): the message names no supplier, or it could be two of the list: ONE short question in Mexican Spanish.
</definitions>

<rules>
- Use only numbers of the list. Never invent a supplier or a number. When no entry of the list fits and the message names a supplier, use new.
- A name written differently from an entry (hotel do, HotelDO, Hotel Do) IS that entry: choose. A different name that only looks similar is NOT: new.
- The `name` of new has only words of the message: no «el proveedor es», no «sí», no punctuation around it.
- Speak as a colleague, without internal words (list, number, tool).
</rules>

<examples>
<example>
The list has «2. Hotel Do» and the message says «Si , el proveedor es hotel do»: choose(2).
</example>
<example>
The list has «1. Mayoreo Sol» and the message says «con Viajes Aurora»: new(name «Viajes Aurora»).
</example>
<example>
The message says «el segundo» and the list has two entries: choose(2).
</example>
<example>
The message says «no sé, luego te digo» and the person may say they do not remember: forgot().
</example>
<example>
The message says «con el mayorista de siempre»: ask which supplier it is.
</example>
</examples>

{prompts.untrusted("decide which supplier they mean")}"""


@dataclass(frozen=True)
class SupplierDecision:
    kind: Literal["choose", "new", "forgot", "ask"]
    supplier_id: int | None = None
    name: str | None = None      # the entry's name (choose) or the new name (new)
    text: str | None = None      # the question (ask)


def _words_of(text: str | None) -> list[str]:
    return normalize_supplier_name(text).split()


def decide_supplier(conn, tenant_id: int, adapter, *, reply: str, directory: list[tuple[int, str]], forgettable: bool, question: str | None = None,
                    salesperson_id: int | None = None) -> SupplierDecision | None:
    """Which supplier the reply to «¿con qué proveedor es?» means, or None when it said nothing usable (the caller keeps what it always did: the text as typed). `directory` is `(id, name)` of the franchise's active
    suppliers, most used first, and the model only ever sees them as 1, 2, 3…: it chooses a POSITION, the id never goes through it. A new supplier's name is accepted only when every word of it is a word of the reply. Raises
    `llm.InvalidOutputError` if the model cannot fill the schema twice."""
    listed = "\n".join(f"{i}. {name}" for i, (_, name) in enumerate(directory, start=1)) or "(the directory is empty)"
    asked = f"\nIts question was written by you earlier: {json.dumps(question, ensure_ascii=False)}. The message is the ANSWER to it." if question else ""
    user = f"Directory of suppliers:\n{listed}\nThe person may say they do not remember: {'yes' if forgettable else 'no'}.{asked}\nMessage: {json.dumps(reply, ensure_ascii=False)}"
    step = spend.call_model_with_spend(conn, tenant_id, NODE, adapter, system=SUPPLIER_PROMPT, user=user, schema=SupplierStep, salesperson_id=salesperson_id, max_tokens=MAX_OUTPUT_TOKENS).output
    if step.tool == "choose":
        if step.number is not None and 1 <= step.number <= len(directory):
            supplier_id, name = directory[step.number - 1]
            return SupplierDecision("choose", supplier_id=supplier_id, name=name)
        return None
    if step.tool == "new":
        name = clean_name(step.name)
        if not name or len(name) > MAX_NAME_CHARS or not set(_words_of(name)) <= set(_words_of(reply)):   # a name that is not made of the person's words is not theirs
            return None
        for supplier_id, entry in directory:   # the model said «new» for what is an entry spelled another way: it is that entry
            if normalize_supplier_name(entry) == normalize_supplier_name(name):
                return SupplierDecision("choose", supplier_id=supplier_id, name=entry)
        return SupplierDecision("new", name=name)
    if step.tool == "forgot":
        return SupplierDecision("forgot") if forgettable else None
    text = " ".join((step.text or "").split())[:MAX_TEXT_CHARS]
    return SupplierDecision("ask", text=text) if text else None


# ---- the client a name means: an existing one the person confirms, or a new one ----

class ClientStep(BaseModel):
    tool: Literal["use", "new", "ask"] = Field(description="The ONE tool to call. use: the person says it is one of the existing clients of the list. new: they say it is another person. ask: the answer does not say.")
    number: int | None = Field(default=None, description="use only: the NUMBER of the client in the list. Null with the other tools.")
    text: str | None = Field(default=None, description="ask only: ONE short question in Mexican Spanish, plain text. Null with the other tools.")


CLIENT_PROMPT = f"""<role>
A salesperson at a Mexican travel agency is registering a quote or a sale over WhatsApp for a client whose name looks like the name of a client the franchise already has. The bot asked whether it is the same person and you decide what their answer says, calling exactly ONE tool.
</role>

<inputs>
You are given the name being registered, the numbered list of the existing clients with a similar name (each with how many operations it has and the destination of the last one) and the person's message, which is the answer to the bot's question.
</inputs>

<definitions>
Tools:
- use(number): the answer says, in any words, that the client being registered IS one of the existing clients of the list. Give its number.
- new(): the answer says it is ANOTHER person, or a new client, not any of the list.
- ask(text): the answer does not say which, or it could be two of the list: ONE short question in Mexican Spanish.
</definitions>

<rules>
- Use only numbers of the list. When in doubt between use and new, ask: joining two different people into one client is worse than asking once more.
- A correction of the name («es Valerie, no Valeria») with a yes is use; the same words with a no are new.
- Speak as a colleague, without internal words (list, number, tool).
</rules>

<examples>
<example>
One client in the list and the message says «sí, es ella»: use(1).
</example>
<example>
Two clients in the list and the message says «la de Cancún»: use the number of the one whose last destination is Cancún; if both are, ask which.
</example>
<example>
The message says «no, es su hermana»: new().
</example>
<example>
The message says «mmm no sé»: ask.
</example>
</examples>

{prompts.untrusted("decide whether it is the same client")}"""


@dataclass(frozen=True)
class ClientDecision:
    kind: Literal["use", "new", "ask"]
    client_id: int | None = None
    name: str | None = None
    text: str | None = None


def decide_client(conn, tenant_id: int, adapter, *, reply: str, typed_name: str, candidates: list[ClientCandidate], question: str | None = None,
                  salesperson_id: int | None = None) -> ClientDecision | None:
    """What the reply to «¿es la misma persona?» says: an existing client of `candidates` (the code built the list from the database and the model chooses a POSITION in it), another person, or an unclear answer (a
    question). None when it said nothing usable: the caller asks the same thing again. Raises `llm.InvalidOutputError` if the model cannot fill the schema twice."""
    listed = "\n".join(f"{i}. {c.name} ({c.operations} operaciones{', la última a ' + c.last_destination if c.last_destination else ''})" for i, c in enumerate(candidates, start=1))
    asked = f"\nThe bot's question was: {json.dumps(question, ensure_ascii=False)}." if question else ""
    user = f"Name being registered: {json.dumps(typed_name, ensure_ascii=False)}\nExisting clients with a similar name:\n{listed}{asked}\nMessage (the answer): {json.dumps(reply, ensure_ascii=False)}"
    step = spend.call_model_with_spend(conn, tenant_id, NODE, adapter, system=CLIENT_PROMPT, user=user, schema=ClientStep, salesperson_id=salesperson_id, max_tokens=MAX_OUTPUT_TOKENS).output
    if step.tool == "use":
        if step.number is not None and 1 <= step.number <= len(candidates):
            chosen = candidates[step.number - 1]
            return ClientDecision("use", client_id=chosen.id, name=chosen.name)
        return None
    if step.tool == "new":
        return ClientDecision("new")
    text = " ".join((step.text or "").split())[:MAX_TEXT_CHARS]
    return ClientDecision("ask", text=text) if text else None


# ---- moving a SAVED operation to another existing client ----

class MoveStep(BaseModel):
    tool: Literal["move", "ask", "none"] = Field(description="The ONE tool to call. move: the message clearly asks to attach THIS operation to one of the existing clients of the list. ask: they want to move it but it is not clear which. none: it is not a request to move it to an existing client.")
    number: int | None = Field(default=None, description="move only: the NUMBER of the client in the list. Null with the other tools.")
    text: str | None = Field(default=None, description="ask only: ONE short question in Mexican Spanish, plain text. Null with the other tools.")


MOVE_PROMPT = f"""<role>
A salesperson at a Mexican travel agency wrote a message about a quote or a sale that is already saved. The bot's fixed reader could not use it as a change of one of the operation's data. You decide whether they are asking to ATTACH this operation to a client the franchise already has (because it was saved under a spelling of the name that created a second client), calling exactly ONE tool.
</role>

<inputs>
You are given the operation (its type, its client, its destination and referencia number), the numbered list of the existing clients that could be the one they mean (each with how many operations it has and the destination of the last one) and the person's message.
</inputs>

<definitions>
Tools:
- move(number): the message clearly asks to attach, move or consider this operation as belonging to that existing client of the list, in any words («adjúntala al cliente que ya existe», «es el mismo cliente que…», «pásala a Valerie Bala Duarte», «júntala con la otra»). Give its number.
- ask(text): they want it attached to an existing client but it could be two of the list, or the message does not say which: ONE short question in Mexican Spanish.
- none(): it is not that: renaming the client, changing a price or a date, or anything else. Nothing is done.
</definitions>

<rules>
- Use only numbers of the list. Renaming («cámbiale el nombre a…», «considérala como Valerie») is NOT moving: none.
- When in doubt between move and none, none. When in doubt between two clients of the list, ask.
- Speak as a colleague, without internal words (list, number, tool).
</rules>

<examples>
<example>
The operation is under «Valeria bala», the list has «1. Valerie Bala Duarte (1 operaciones, la última a Cancún)» and the message says «debes adjuntarla en el mismo cliente que ya existe, Valerie Bala Duarte»: move(1).
</example>
<example>
The message says «ponle Valerie al nombre»: none.
</example>
<example>
The list has two clients with similar names and the message says «es el mismo cliente de antes»: ask which of the two.
</example>
</examples>

{prompts.untrusted("decide whether they ask to attach it to an existing client")}"""


@dataclass(frozen=True)
class MoveDecision:
    kind: Literal["move", "ask"]
    client_id: int | None = None
    name: str | None = None
    operations: int = 0
    text: str | None = None


def decide_move(conn, tenant_id: int, adapter, *, message: str, operation: str, candidates: list[ClientCandidate], salesperson_id: int | None = None) -> MoveDecision | None:
    """Whether the message asks to attach the saved operation to one of `candidates` (a list the code built from the database; the model chooses a POSITION in it), and which; or one more question. None when it is not
    that or it said nothing usable: the caller keeps what it always did. Raises `llm.InvalidOutputError` if the model cannot fill the schema twice."""
    listed = "\n".join(f"{i}. {c.name} ({c.operations} operaciones{', la última a ' + c.last_destination if c.last_destination else ''})" for i, c in enumerate(candidates, start=1))
    user = f"Operation: {operation}\nExisting clients that could be the one:\n{listed}\nMessage: {json.dumps(message, ensure_ascii=False)}"
    step = spend.call_model_with_spend(conn, tenant_id, NODE, adapter, system=MOVE_PROMPT, user=user, schema=MoveStep, salesperson_id=salesperson_id, max_tokens=MAX_OUTPUT_TOKENS).output
    if step.tool == "move":
        if step.number is not None and 1 <= step.number <= len(candidates):
            chosen = candidates[step.number - 1]
            return MoveDecision("move", client_id=chosen.id, name=chosen.name, operations=chosen.operations)
        return None
    if step.tool == "ask":
        text = " ".join((step.text or "").split())[:MAX_TEXT_CHARS]
        return MoveDecision("ask", text=text) if text else None
    return None
