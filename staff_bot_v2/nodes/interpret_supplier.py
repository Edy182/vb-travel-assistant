# -*- coding: utf-8 -*-
"""`interpret_supplier`: the model node of request 11 (document 12, sheet 13 of document 20): "agrega a Mayoreo Sol, contacto Pedro 55 1234 5678", "cambia el teléfono de Pedro", "borra a Mayoreo Sol".

It sees the message only, never another supplier (sheet 13). It says what the person wants (`action`: add, change, delete), which supplier, the contact people with the phone and the email as
written, and, for a change or a delete, what is affected (`target`) and the new value. The model understands what is said; the code protects (Edgar, 2026-10-01).

Two layers, as every model node here: `SupplierReading` is what the model fills; `SupplierIntent` is what leaves this node after OUR code has checked it (check 7 of document 20: a phone in
E.164 and an email with its shape, never invented):
- **Every name and every phone or email must literally appear in the message** (the rule of `read_material`: the previous bot invented values). One whose words are not there is thrown away
  and the person is asked.
- **A phone is stored only if it is a valid number** (`supplier_tools.normalize_phone`); one that is not valid is never guessed.
- **A contact needs a name and a phone or an email** (rule 2): what is missing is a problem the flow asks about, not something to fill in.
- The permission and the confirmation are other steps: this node only reads.

Nothing in this file imports `langgraph` or `langchain`.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, Field

from staff_bot_v2 import llm, prompts, spend
from staff_bot_v2.nodes.ask_for_data import normalize
from staff_bot_v2.nodes.common import MAX_OUTPUT_TOKENS, Conversation, conversation_text, known_text
from staff_bot_v2.nodes.supplier_tools import normalize_phone, valid_email

MAX_CONTACTS = 5


class ContactReading(BaseModel):
    name: str | None = Field(description="The person's name EXACTLY as written ('Pedro Ruiz'), or null if the message gives none.")
    phone: str | None = Field(description="Their phone EXACTLY as written ('55 1234 5678', '+1 305 555 0100'), or null.")
    email: str | None = Field(description="Their email EXACTLY as written, or null.")


class SupplierReading(BaseModel):
    action: Literal["add", "change", "delete", "unclear"] = Field(
        description="add: a new supplier, or new contact people for one. change: rename a supplier or change a contact's name, phone or email. delete: remove a supplier or a contact. unclear: anything else.")
    supplier_name: str | None = Field(description="The supplier's name EXACTLY as written in the message, or null if it gives none.")
    contacts: list[ContactReading] = Field(description="Only for add: the contact people the message gives, each with what was written. Empty if none.")
    target: Literal["supplier", "contact"] | None = Field(description="Only for change and delete: what is affected, the supplier itself or one of its contact people. Null if the message does not say.")
    contact_name: str | None = Field(description="Only for change and delete of a contact: that person's name as written ('Pedro'), or null.")
    field: Literal["name", "phone", "email"] | None = Field(description="Only for change: what changes (name of the supplier or of the contact, phone, email). Null if the message does not say.")
    new_value: str | None = Field(description="Only for change: the new value EXACTLY as written, or null.")


@dataclass(frozen=True)
class ContactIntent:
    name: str | None
    phone: str | None = None        # E.164, valid
    email: str | None = None
    problem: str | None = None      # name | method | phone_invalid | email_invalid: what the flow must ask
    dropped: str | None = None      # a phone or an email that was said, is not valid, and was left out because the contact has another way (said to the person)


@dataclass(frozen=True)
class SupplierIntent:
    action: str
    supplier_name: str | None = None
    contacts: tuple[ContactIntent, ...] = ()
    target: str | None = None
    contact_name: str | None = None
    field: str | None = None
    new_value: str | None = None        # normalized by field (E.164, an email, a name)
    new_value_problem: str | None = None   # phone_invalid | email_invalid | missing

    def to_row(self) -> dict:
        return {"action": self.action, "supplier_name": self.supplier_name, "target": self.target, "contact_name": self.contact_name, "field": self.field, "new_value": self.new_value,
                "new_value_problem": self.new_value_problem,
                "contacts": [{"name": c.name, "phone": c.phone, "email": c.email, "problem": c.problem, "dropped": c.dropped} for c in self.contacts]}

    @classmethod
    def from_row(cls, row: dict) -> "SupplierIntent":
        return cls(row["action"], row["supplier_name"], tuple(ContactIntent(**c) for c in row["contacts"]), row["target"], row["contact_name"], row["field"], row["new_value"],
                   row["new_value_problem"])


SYSTEM_PROMPT = f"""<role>
You read what a salesperson at a Mexican travel agency says over WhatsApp about the franchise's directory of suppliers (wholesalers and services) and their contact people. You do not change anything: the code validates every name, phone and email you copy and decides what to do; what the message does not say stays null and the code asks.
</role>

<inputs>
You are given the message and, sometimes, lines of the earlier conversation. Messages are short, informal Spanish.
</inputs>

<definitions>
action, by what the person wants done to the directory:
- add: a new supplier, or new contact people for a supplier that exists.
- change: a supplier is renamed, or a contact's name, phone or email changes.
- delete: a supplier or one of its contacts is removed.
- unclear: the message is not about changing the directory at all, including a request to look something up.

A request that clearly asks for one of the first three but names no supplier is still that action, with supplier_name null: the code asks which one. unclear is only for what is not about the directory.

supplier_name is the supplier as written; in a rename it is the CURRENT name and the new one goes in new_value.
contacts (add only) lists each person with the name, phone and email as written.
For change and delete, target says whether the supplier itself or one of its people is affected, contact_name is that person, and for a change field and new_value say what becomes what.
</definitions>

<rules>
- Copy names, phones and emails exactly as written, and leave null what the message does not give. The reason: a name or number you complete from memory goes into the directory as if the person had said it, and nobody notices until a call fails.
- When a change or a deletion names a supplier and no person, target is supplier.
- Decide target from what is being changed: a phone or an email always belongs to a person; the name of the supplier belongs to the supplier.
</rules>

<examples>
<example>
Message adds a supplier called Viajes Aurora: action add, supplier_name as written, contacts empty.
</example>
<example>
Message gives Sofía's phone for the supplier Mundo Azul as a new contact: action add, supplier_name Mundo Azul, one contact with that name and phone, email null.
</example>
<example>
Message says the email of Raúl at Mundo Azul is now another one: action change, target contact, contact_name Raúl, field email, new_value the new address.
</example>
<example>
Message tells the bot to remove the supplier from the list without saying which: action delete, supplier_name null.
</example>
<example>
Message asks who the contact at Mundo Azul is: action unclear, because it is a lookup.
</example>
</examples>

{prompts.untrusted("read what it says about the directory")}"""


# How to read the lines of the conversation, given WITH them and not in the system prompt (see `common.conversation_text`).
CONTEXT_RULES = ("About the lines above: when \"The bot's last messages\" are given and the message names no supplier (\"agrégale a Marta, 998 765 4321\", \"cámbiale el teléfono\"), supplier_name is the supplier "
                 "the LAST bot message is about, copied as it appears there; if the last messages mention several suppliers or none, leave it null: the system asks. Names, phones and emails of PEOPLE still come "
                 "only from the message.")


def _user_prompt(message_text: str, conversation: Conversation | None = None) -> str:
    import json
    return f"{conversation_text(conversation, CONTEXT_RULES)}Message: {json.dumps(message_text, ensure_ascii=False)}"


def _digits(text: str | None) -> str:
    return re.sub(r"\D", "", text or "")


def _said(words: str | None, message: str) -> bool:
    """The words are in the message (compared without capitals, accents or punctuation)."""
    return bool(words and words.strip() and normalize(words) in normalize(message))


def _phone_said(raw: str | None, message: str) -> bool:
    digits = _digits(raw)
    return len(digits) >= 7 and digits in _digits(message)


def _clean_name(words: str | None, message: str) -> str | None:
    return " ".join(words.split()) if _said(words, message) else None


EMAIL_IN_TEXT = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")


def _grade(name: str | None, phone: str | None, email: str | None, phone_raw: str | None, email_raw: str | None) -> ContactIntent:
    """The rules of a contact (PRV-02): a name and a valid phone or email; one that was said and is not valid is a problem to ask about (never guessed), or is said as dropped if the other way is good."""
    if name is None:
        return ContactIntent(None, phone, email, problem="name")
    if phone is None and email is None:
        problem = "phone_invalid" if phone_raw else "email_invalid" if email_raw else "method"
        return ContactIntent(name, problem=problem)
    dropped = "el teléfono" if phone_raw and phone is None else "el correo" if email_raw and email is None else None
    return ContactIntent(name, phone, email, dropped=dropped)


def check_contact(item: ContactReading, message: str) -> ContactIntent:
    name = _clean_name(item.name, message)
    phone_raw = item.phone if _phone_said(item.phone, message) else None
    email_raw = item.email if _said(item.email, message) else None
    return _grade(name, normalize_phone(phone_raw), valid_email(email_raw), phone_raw, email_raw)


def parse_contact_answer(answer: str) -> tuple[str | None, str | None]:
    """(a phone, an email) as written in the answer to "me falta el teléfono o el correo": the email is what looks like one, the phone is what is left. Code, not a model: the person answers a
    question about ONE value and there is nothing to understand (the answer used to be joined to the first message and read again)."""
    found = EMAIL_IN_TEXT.search(answer)
    email = found.group(0) if found else None
    rest = (answer[:found.start()] + " " + answer[found.end():]) if found else answer
    return (rest.strip() if len(_digits(rest)) >= 7 else None), email


def complete_contact(contact: ContactIntent, *, name: str | None = None, phone_text: str | None = None, email_text: str | None = None) -> ContactIntent:
    """The contact with what an answer gave over what it had, graded by the same rules as a reading."""
    phone = normalize_phone(phone_text) if phone_text else contact.phone
    email = valid_email(email_text) if email_text else contact.email
    return _grade(" ".join(name.split())[:120] if name else contact.name, phone, email, phone_text, email_text)


def check_reading(reading: SupplierReading, message: str, known: str = "") -> SupplierIntent:
    """Our own rules over the model's answer. `known` is what the bot said just before: the SUPPLIER may be copied from it when the message names none (a referent); nothing else may."""
    action = reading.action
    supplier_name = _clean_name(reading.supplier_name, f"{message} {known}")
    contacts = tuple(check_contact(c, message) for c in (reading.contacts or [])[:MAX_CONTACTS]) if action == "add" else ()
    target = reading.target if action in ("change", "delete") else None
    contact_name = _clean_name(reading.contact_name, message) if target == "contact" else None
    field = reading.field if action == "change" else None
    value, problem = None, None
    if action == "change":
        raw = reading.new_value
        if field == "phone":
            value = normalize_phone(raw) if _phone_said(raw, message) else None
            problem = None if value else ("phone_invalid" if raw and _phone_said(raw, message) else "missing")
        elif field == "email":
            value = valid_email(raw) if _said(raw, message) else None
            problem = None if value else ("email_invalid" if raw and _said(raw, message) else "missing")
        elif field == "name":
            value = _clean_name(raw, message)
            problem = None if value else "missing"
        else:
            problem = "missing"
    return SupplierIntent(action, supplier_name, contacts, target, contact_name, field, value, problem)


def interpret_supplier(conn, tenant_id: int, adapter: llm.ProviderAdapter, *, message_text: str, salesperson_id: int | None = None, conversation: Conversation | None = None) -> SupplierIntent:
    """Request 11 (document 12). Only decides what was SAID; finding the supplier, the permission, the confirmation and the write are other steps. Raises `llm.InvalidOutputError` if the
    model cannot fill the schema twice: the caller says it did not understand instead of guessing."""
    result = spend.call_model_with_spend(conn, tenant_id, "interpret_supplier", adapter, system=SYSTEM_PROMPT, user=_user_prompt(message_text, conversation), schema=SupplierReading,
                                         salesperson_id=salesperson_id, max_tokens=MAX_OUTPUT_TOKENS)
    return check_reading(result.output, message_text, known_text(conversation))
