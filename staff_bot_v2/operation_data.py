# -*- coding: utf-8 -*-
"""What a quote or a sale is, before it is written, and the rules about it (rules REG-01, REG-02, REG-08, REG-11;
documents 03, 06 and 19). Pure: no database, no model.

`OperationData` is the plain, already-typed content that a confirmation approves and `write_operation` stores. It is
NOT what the model returns (that is a schema of loose strings, checked and converted elsewhere): here every value is
either its final type or None, so the rules below are simple and cannot be fooled by a string like "no sé".

Two functions decide everything that happens BEFORE writing:
- `problems(data)`: values that are wrong whatever else is present (a return date before the departure, a commission larger
  than the price, a negative amount...). Never guessed away: the person is told and asked.
- `missing(data)`: what is still needed for its kind, in the order the bot asks, each with a stable key. A quote needs a primary passenger with a
  last name, a destination, both dates, a price and a supplier from the directory (REG-01, supplier added by Edgar on 2026-09-29);
  a sale also needs currency, commission and a payment due date (REG-02). Nothing is invented to fill a gap (Edgar's rule: what doesn't appear stays empty).
  **The supplier may be a directory entry (`supplier_id`) or, for now, just the name the person typed** (Edgar, 2026-09-29: it doesn't have to be in the directory yet).

`display_name` and `has_last_name` exist because "a primary passenger with only a first name" left orphaned sales that were
never found again (document 03, real history): a single word is not enough.
"""
from __future__ import annotations

import os
import re
from dataclasses import asdict, dataclass, field, fields, replace
from datetime import date
from decimal import Decimal
from enum import StrEnum


class Kind(StrEnum):
    QUOTE = "quote"
    SALE = "sale"


class Field(StrEnum):
    """The keys `missing` and `problems` speak in; they are also what a question is about."""
    PRIMARY_PASSENGER = "primary_passenger"
    DESTINATION = "destination"
    DEPARTURE_DATE = "departure_date"
    RETURN_DATE = "return_date"
    PRICE = "price"
    CURRENCY = "currency"
    COMMISSION = "commission"
    OPERATION_DATE = "operation_date"            # the day a QUOTE was made or a SALE was closed: asked always when not said, by `register_flow.advance` (it needs no `today`, but it is not in `missing`: see there)
    COMMISSION_CURRENCY = "commission_currency"   # asked only when the sale is not in pesos and a commission is given: it may be in the sale's currency or in pesos
    SUPPLIER = "supplier"
    PAYMENT_DUE_DATE = "payment_due_date"
    ADULTS = "adults"
    CHILDREN = "children"


CURRENCIES = ("MXN", "USD", "EUR")

# What a quote needs (REG-01) and what a sale adds (REG-02), in the order the person is asked.
# Decided by Edgar (2026-09-29): a quote ALSO needs its supplier (a directory entry or, for now, just a name).
QUOTE_REQUIRED = (Field.PRIMARY_PASSENGER, Field.DESTINATION, Field.DEPARTURE_DATE, Field.RETURN_DATE, Field.PRICE,
                  Field.SUPPLIER)
SALE_EXTRA = (Field.CURRENCY, Field.COMMISSION, Field.COMMISSION_CURRENCY, Field.PAYMENT_DUE_DATE)
# Edgar, 2026-10-18: a quote ALSO needs its commission. When it becomes a sale the agent would have to look for it later, from wherever it came; at quoting time it is at hand. A sale already carries it
# (`SALE_EXTRA`), so a quote asks for the same two and nothing else of the sale's.
QUOTE_EXTRA = (Field.COMMISSION, Field.COMMISSION_CURRENCY)


def required_fields(kind: Kind) -> tuple[Field, ...]:
    """What an operation of this kind needs before it can be written, in asking order: the one place that says it."""
    return QUOTE_REQUIRED + (SALE_EXTRA if kind == Kind.SALE else QUOTE_EXTRA)


@dataclass(frozen=True)
class OperationData:
    kind: Kind
    primary_passenger: str | None = None      # full name: at least a first name and a last name
    client_phone: str | None = None           # E.164, only if the material gives it
    destination: str | None = None
    departure_date: date | None = None
    return_date: date | None = None
    price: Decimal | None = None              # the quoted price of a quote, the sale price of a sale
    currency: str | None = None               # None = not said; the bot doesn't assume for a sale (REG-02)
    commission: Decimal | None = None
    commission_currency: str | None = None    # None = the sale's own currency; a sale in USD can have its commission in MXN
    paid_in_full: bool | None = None          # the person said the sale is ALREADY fully paid («ya está liquidado»): once it is confirmed, the payment of the whole price is proposed (a payment is not a field of the sale)
    supplier_id: int | None = None            # an entry of the directory, when the name matched one (or a sale created it)
    supplier_name: str | None = None          # what was said or typed; a copy at registration time (survives a deleted supplier)
    payment_due_date: date | None = None
    adults: int | None = None
    children: int | None = None
    children_ages: tuple[int, ...] = ()
    hotel: str | None = None
    hotel_category: str | None = None
    departure_city: str | None = None
    booking_number: str | None = None
    notes: str | None = None
    extra_passengers: tuple[str, ...] = field(default=())
    operation_date: date | None = None        # the day a QUOTE was made or a SALE was closed (the day the client said yes): always asked, never assumed (REG-21, 2026-10-06)
    unknown_fields: tuple[str, ...] = ()      # «commission» and/or «supplier»: the person does not remember them. Only honored for a sale already settled whose trip already happened (`closed_history`): it is saved without them (2026-10-05)
    operation_date_precision: str | None = None   # None = a real day. "month" = only the month is known: `operation_date` is the first of it. "unknown" = the person said they do not remember: it is NOT a date, the bot asks for at least the month (REG-21)
    alternative_of: int | None = None         # the ROOT quote of the trip this quote is another option of (the person answered «otra opción», QUOTE_ALTERNATIVES, 2026-10-12); None = a trip of its own
    alternative_answer: str | None = None     # what the person answered to «¿otra opción o viaje aparte?»: "alternative" or "separate"; written to the history so the rule can be measured
    client_id: int | None = None              # an EXISTING client the person confirmed is the one (register agent, 2026-10-10): the write uses it instead of looking the client up by phone or exact name, and checks it belongs to the franchise

    def with_(self, **changes) -> "OperationData":
        return replace(self, **changes)

    def to_dict(self) -> dict:
        """JSON-safe (dates as ISO text, money as text): what a proposal stores and the graph state may hold."""
        out = {}
        for key, value in asdict(self).items():
            if isinstance(value, (date, Decimal)):
                value = value.isoformat() if isinstance(value, date) else str(value)
            elif isinstance(value, tuple):
                value = list(value)
            elif isinstance(value, Kind):
                value = value.value
            out[key] = value
        return out

    @classmethod
    def from_dict(cls, raw: dict) -> "OperationData":
        """The inverse of `to_dict`. Unknown keys are refused: a stored proposal must mean exactly what it said."""
        known = {f.name for f in fields(cls)}
        extra = set(raw) - known
        if extra:
            raise ValueError(f"unknown fields in a stored operation: {sorted(extra)}")
        values = dict(raw)
        values["kind"] = Kind(values["kind"])
        for key in ("departure_date", "return_date", "payment_due_date", "operation_date"):
            if values.get(key):
                values[key] = date.fromisoformat(values[key])
        for key in ("price", "commission"):
            if values.get(key) is not None:
                values[key] = Decimal(values[key])
        for key in ("children_ages", "extra_passengers", "unknown_fields"):
            values[key] = tuple(values.get(key) or ())
        return cls(**values)


def clear_stale_unknown_date(data: OperationData) -> OperationData:
    """«No me acuerdo» is kept as a mark (precision "unknown") only while there is NO date: it makes the bot ask for at least the month. Once a day or a month arrives the mark goes away. It used to be
    settled to the trip's month (REG-20); a month that is not the person's is a made-up date that flows into the reports (the trip is always the same month or later than the sale), so it is not done any more (REG-21)."""
    if data.operation_date_precision == "unknown" and data.operation_date is not None:
        return data.with_(operation_date_precision=None)
    return data


@dataclass(frozen=True)
class Problem:
    field: Field
    code: str        # stable, for tests and for the wording layer
    detail: str = ""


def clean_name(name: str | None) -> str | None:
    """Single spaces, no surrounding blanks; None if nothing is left."""
    text = " ".join((name or "").split())
    return text or None


_NAME_PARTICLES = frozenset({"de", "del", "la", "las", "los", "y", "e", "van", "von", "da", "di", "du", "le"})


def proper_name(name: str | None) -> str | None:
    """A name of a person or a business written the way it is written, WORD BY WORD: a word that starts in lower case gets its initial («julian rivas» -> «Julian Rivas», «Abril osiris Vázquez» -> «Abril Osiris Vázquez»;
    Edgar, 2026-10-17 and 18: people type names in lower case, and a real chat kept «osiris»), except the particles («de», «del», «la», «y»…) after the first word. A piece of a word that has ANY capital letter is left as it is: whoever wrote
    «McDonald», «DuArte» or «JULIAN» chose it, and a lower-case initial in a name is almost never a choice. Deterministic, no model. The accents it cannot restore (julian -> Julián) are not guessed here."""
    text = clean_name(name)
    if not text:
        return text
    def word(index: int, w: str) -> str:
        if index and w in _NAME_PARTICLES:
            return w
        pieces = re.split(r"([-'’])", w)   # «juan-carlos» and «o'brien» are two pieces each: a piece that starts in lower case gets its initial
        return "".join(piece[:1].upper() + piece[1:] if piece == piece.lower() and piece[:1].isalpha() else piece for piece in pieces)
    return " ".join(word(i, w) for i, w in enumerate(text.split(" ")))


def has_last_name(name: str | None) -> bool:
    """At least two words made of letters: 'Julián Rivas' yes, 'Julián' no, 'J.' no, '1234' no. **'Familia Zapata Burgos' is not a passenger**
    (Edgar, 2026-09-29: the bot asks for the full name of the primary passenger): a family has no first name to file the sale under."""
    words = [w for w in (clean_name(name) or "").split() if re.search(r"[^\W\d_]{2,}", w)]
    if words and words[0].lower().rstrip(".") in ("familia", "fam"):
        return False
    return len(words) >= 2


def commission_in_the_price_currency(data: OperationData) -> bool:
    """Whether the commission and the price can be compared as numbers: they are in the same currency (said, or pesos by default). For a draft, a commission whose currency is not settled yet (a sale in dollars, nobody said) is NOT
    compared: the person is asked first, and it is compared on what they answer."""
    return data.commission_currency == data.currency or (data.commission_currency is None and data.currency in (None, "MXN"))


def commission_currency_settled(data: OperationData) -> bool:
    """False only when the commission's currency has to be ASKED: a commission was given, the sale is in a currency that is not pesos, and nobody said which one the commission is in. Before the commission or the sale's currency are
    known there is nothing to ask yet; for a sale in pesos the commission is in pesos. (Real chat, 2026-10-04: a sale in USD and a commission of 20,500 pesos were compared as the same currency and refused.)"""
    return (data.commission is None or data.currency not in CURRENCIES or data.currency == "MXN" or data.commission_currency in CURRENCIES)


def closed_history(data: OperationData, today: date | None) -> bool:
    """A sale of a trip that already happened and is already paid (said by the person): the case in which the commission and the supplier may be «sin dato» if the person does not remember them (Edgar, 2026-10-05). Without
    `today` nothing is closed history: the caller that cannot say keeps the strict rules."""
    return bool(today and data.kind == Kind.SALE and data.paid_in_full is True and data.departure_date and data.departure_date < today)


def pesos_only() -> bool:
    """`PESOS_ONLY=1` (Edgar, 2026-10-06): for now the bot handles pesos only. It stops asking the currency (a sale with none said is in pesos), and a message in dollars or euros is answered «por ahora solo manejo pesos» with its
    amount NOT taken (15,988 dollars must never become 15,988 pesos). Off by default; the dollars code stays asleep, and turning the variable off brings the currency question back."""
    return os.environ.get("PESOS_ONLY", "").strip() == "1"


def missing(data: OperationData, today: date | None = None) -> list[Field]:
    """What the person still has to give, in asking order. Empty means it can be confirmed. With `today`, a commission or a supplier the person said they do not remember is not missing in a closed-history sale."""
    absent: list[Field] = []
    have = {
        Field.PRIMARY_PASSENGER: has_last_name(data.primary_passenger),
        Field.DESTINATION: bool(clean_name(data.destination)),
        Field.DEPARTURE_DATE: data.departure_date is not None,
        Field.RETURN_DATE: data.return_date is not None,
        Field.PRICE: data.price is not None,
        Field.CURRENCY: data.currency in CURRENCIES or (data.currency is None and pesos_only()),
        Field.COMMISSION: data.commission is not None,
        Field.COMMISSION_CURRENCY: commission_currency_settled(data),
        Field.SUPPLIER: data.supplier_id is not None or bool(clean_name(data.supplier_name)),
        Field.PAYMENT_DUE_DATE: data.payment_due_date is not None or bool(data.paid_in_full),   # a sale said to be already paid has no due date to give (Edgar, 2026-10-05; real chat: «ya está liquidada» to the due-date question)
    }
    wanted = required_fields(data.kind)
    forgotten = {"commission": (Field.COMMISSION, Field.COMMISSION_CURRENCY), "supplier": (Field.SUPPLIER,)} if closed_history(data, today) else {}
    excused = {f for name in data.unknown_fields for f in forgotten.get(name, ())}
    for f in wanted:
        if not have[f] and f not in excused:
            absent.append(f)
    return absent


def problems(data: OperationData, today: date | None = None) -> list[Problem]:
    """Values that are wrong even if nothing is missing (REG-11 and the sanity of amounts). Only looks at what is present. With `today`, a day that has not come yet cannot be the day an operation was made (2026-10-22).

    Two rules about dates found by the personas battery (`evals/staff_v2/agent_personas.py`) and decided by Edgar: (1) «del 5 al 9 de febrero», said in September, was saved as FEBRUARY OF THE SAME YEAR in 4 of 8 runs, with no question: a QUOTE cannot leave
    before the day it was made (`departure_before_the_quote`; the person is asked the dates again, which is how the year gets said). It does not apply to a sale (a trip can be registered after it happened) nor when the day of the operation is
    only a month or unknown (nothing to compare). (2) A quote dated in the future was accepted after the bot's own warning (`operation_date_in_the_future`): a rule of the code, like the date of a commission receipt.
    """
    found: list[Problem] = []
    made_on = data.operation_date if data.operation_date_precision is None else None   # a month alone or «no me acuerdo» is not a day to compare with
    if made_on is not None and today is not None and made_on > today:
        found.append(Problem(Field.OPERATION_DATE, "operation_date_in_the_future"))
    if data.kind == Kind.QUOTE and made_on is not None and data.departure_date and data.departure_date < made_on:
        found.append(Problem(Field.DEPARTURE_DATE, "departure_before_the_quote"))
    if data.departure_date and data.return_date and data.return_date < data.departure_date:
        found.append(Problem(Field.RETURN_DATE, "return_before_departure"))
    if data.price is not None and data.price <= 0:
        found.append(Problem(Field.PRICE, "price_not_positive"))
    if data.commission is not None:
        if data.commission < 0:
            found.append(Problem(Field.COMMISSION, "commission_negative"))
        elif data.price is not None and data.price > 0 and data.commission >= data.price and commission_in_the_price_currency(data):   # amounts in two currencies are not compared
            found.append(Problem(Field.COMMISSION, "commission_not_below_price"))
    if data.currency is not None and data.currency not in CURRENCIES:
        found.append(Problem(Field.CURRENCY, "currency_unknown", data.currency))
    if data.payment_due_date and data.departure_date and data.payment_due_date > data.departure_date:
        found.append(Problem(Field.PAYMENT_DUE_DATE, "due_after_departure"))
    for name, value in ((Field.ADULTS, data.adults), (Field.CHILDREN, data.children)):
        if value is not None and value < 0:
            found.append(Problem(name, "count_negative"))
    if data.children is not None and data.children_ages and len(data.children_ages) != data.children:
        found.append(Problem(Field.CHILDREN, "ages_do_not_match_children"))
    if any(not 0 <= age <= 17 for age in data.children_ages):
        found.append(Problem(Field.CHILDREN, "child_age_out_of_range"))
    return found


def ready_to_confirm(data: OperationData, today: date | None = None) -> bool:
    return not missing(data, today) and not problems(data, today)
