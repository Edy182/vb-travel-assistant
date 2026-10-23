# -*- coding: utf-8 -*-
"""Changing and cancelling an operation, the database half (document 08, requests 5 and 6; rules CMB-01 to CMB-10 and CAN-01 to CAN-08). No model in this file.

**A closed list of editable fields** (`FIELDS`): the model only PICKS one and says the value (`interpret_change`); what is editable, what is required, what asks for confirmation
(`risky`) and how a value is parsed are decided here. The folio, the type and the status are not on the list (CMB-03); the sale date is (`operation_date`).

**Validate, then revalidate at the write** (document 14, decision 5): permission (the operation's owner or the franchise owner, CMB-05 / CAN-04), a cancelled or lost operation is not
edited except its closure reason (CMB-06), a required field is never emptied (CMB-02), and the result must not introduce a problem `operation_data.problems` finds (return before
departure, a commission not below the price, a due date after the departure...; one the operation already had does not block an unrelated change). The same checks run again inside
the write's transaction.

**One transaction, the row locked, the version compared** (Fowler's Optimistic Offline Lock, as in `convert_operation`): if the operation moved while the person was confirming, nothing
is written (`ChangeConflict`), CMB-09. The history keeps who, when and the previous value of EVERY field (CMB-04) and, as document 08 decision 3 asks, the INTENT before and the result
after: `record_intent` commits an intent row when the proposal is made, the write adds the `ok` rows, and a refused write leaves the intent with no `ok` (the proposal's own row says why).

**The client's data** (CMB-07): a client's name or phone live in `clients`, shared by every operation of that client. A name can apply to the whole client or to this operation only (a new
client row); a phone belongs to the client (it is unique per franchise) and is never split.

Nothing in this file imports `langgraph` or `langchain`.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation

import psycopg

from staff_bot_v2.contracts import ClosureReason
from staff_bot_v2.nodes.write_operation import find_or_create_supplier
from staff_bot_v2.nodes.resolve_supplier import directory_entry
from staff_bot_v2.operation_data import CURRENCIES, Kind, OperationData, clean_name, has_last_name, pesos_only, problems, proper_name
from staff_bot_v2.summaries import format_date
from staff_bot_v2.wording import closed_word

MAX_TEXT = 200
MAX_NOTES = 500
MAX_AMOUNT = Decimal("100000000")
OPEN_NOTIFICATION_STATES = ("pending", "claimed", "postponed")


class ChangeConflict(Exception):
    """What was proposed can no longer be written (the operation moved, was cancelled, was already cancelled). The message is the reason in the person's words; nothing was written."""


@dataclass(frozen=True)
class FieldSpec:
    key: str
    label: str            # how it is named to the person
    kind: str             # name | phone | text | date | money | currency | int | supplier | reason
    risky: bool = False   # money and deadlines ask for confirmation (CMB-01)
    required_in: tuple[str, ...] = ()   # the types that cannot have it empty (CMB-02)


_QUOTE_AND_SALE = ("quote", "sale")
FIELDS: dict[str, FieldSpec] = {s.key: s for s in (
    FieldSpec("client_name", "el nombre del cliente", "name", required_in=_QUOTE_AND_SALE),
    FieldSpec("client_phone", "el teléfono del cliente", "phone"),
    FieldSpec("destination", "el destino", "text", required_in=_QUOTE_AND_SALE),
    FieldSpec("departure_date", "la fecha de salida", "date", risky=True, required_in=_QUOTE_AND_SALE),
    FieldSpec("return_date", "la fecha de regreso", "date", required_in=_QUOTE_AND_SALE),
    FieldSpec("price", "el precio", "money", risky=True, required_in=_QUOTE_AND_SALE),
    FieldSpec("currency", "la moneda", "currency", risky=True, required_in=("sale",)),
    FieldSpec("commission", "la comisión", "money", risky=True, required_in=_QUOTE_AND_SALE),   # 2026-10-18: a quote needs it too
    FieldSpec("payment_due_date", "la fecha límite de pago", "date", risky=True, required_in=("sale",)),
    FieldSpec("supplier", "el proveedor", "supplier", required_in=_QUOTE_AND_SALE),
    FieldSpec("hotel", "el hotel", "text"),
    FieldSpec("hotel_category", "la categoría del hotel", "text"),
    FieldSpec("departure_city", "la ciudad de salida", "text"),
    FieldSpec("booking_number", "el número de reserva", "text"),
    FieldSpec("adults", "los adultos", "int"),
    FieldSpec("children", "los niños", "int"),
    FieldSpec("notes", "las notas", "text"),
    FieldSpec("operation_date", "la fecha de la operación", "date", required_in=_QUOTE_AND_SALE),
    FieldSpec("closure_reason", "el motivo de cierre", "reason"),
)}
RISKY_REASON = ClosureReason.DATA_ENTRY_ERROR.value   # changing a reason to or from this one changes the reports (CMB-10)


@dataclass(frozen=True)
class Change:
    field: str
    value: object          # parsed: Decimal, date, int, str or None (cleared)


@dataclass(frozen=True)
class OperationForChange:
    id: int
    folio: int | None
    type: str
    status: str
    owner_id: int | None
    version: int
    client_id: int
    client: str
    destination: str
    values: dict            # field key -> its parsed value now
    other_operations: int   # how many OTHER operations the same client has (CMB-07)
    today: date | None = None   # today in the franchise's own time zone, from the database: a sale or a quote cannot be dated after it (document 39)

    @property
    def currency(self) -> str:
        return self.values["currency"]

    @property
    def open(self) -> bool:
        return self.status == "active"


def can_change(owner_id: int | None, *, salesperson_id: int, is_owner: bool) -> bool:
    """CMB-05 and CAN-04: each person changes and cancels their own; the franchise owner anyone's."""
    return is_owner or owner_id == salesperson_id


def is_risky(operation: OperationForChange, changes: list[Change]) -> bool:
    """CMB-01 and CMB-10: money and deadlines ask for confirmation; a closure reason does only if it goes to or from "data entry error"."""
    for change in changes:
        if FIELDS[change.field].risky:
            return True
        if change.field == "closure_reason" and RISKY_REASON in (change.value, operation.values.get("closure_reason")):
            return True
    return False


# ---- parsing a value (the model gives text; the code decides what it is) ----

def parse_value(key: str, raw: str | None) -> object:
    """The typed value, or None for "empty". Raises `ValueError(code)` for a value that is not valid for the field (the codes are stable: tests and wording)."""
    spec = FIELDS[key]
    text = clean_name(raw)
    if text is None:
        return None
    if spec.kind in ("name", "text", "supplier", "phone", "reason"):
        if spec.kind == "reason":
            if text not in {r.value for r in ClosureReason}:
                raise ValueError("reason_unknown")
            return text
        if spec.kind == "phone":
            digits = re.sub(r"\D", "", text)
            if not 10 <= len(digits) <= 15:
                raise ValueError("phone_invalid")
            return "+" + (digits if text.startswith("+") or len(digits) > 10 else "52" + digits)   # ten digits alone are a Mexican number
        if spec.kind == "name" and not has_last_name(text):
            raise ValueError("name_needs_last_name")
        if spec.kind in ("name", "supplier"):   # a name of a person or a business is written as a proper name (operation_data.proper_name)
            text = proper_name(text)
        return text[:MAX_NOTES if key == "notes" else MAX_TEXT]
    if spec.kind == "date":
        try:
            return date.fromisoformat(text)
        except ValueError:
            raise ValueError("date_invalid") from None
    if spec.kind == "currency":
        if text.upper() not in CURRENCIES:
            raise ValueError("currency_unknown")
        return text.upper()
    if spec.kind == "money":
        try:
            amount = Decimal(text.replace(",", ""))
        except InvalidOperation:
            raise ValueError("amount_invalid") from None
        if not (Decimal(0) <= amount <= MAX_AMOUNT) or (key == "price" and amount <= 0):
            raise ValueError("amount_invalid")
        return amount.quantize(Decimal("0.01"))
    if spec.kind == "int":
        if not re.fullmatch(r"\d{1,2}", text):
            raise ValueError("count_invalid")
        return int(text)
    raise ValueError("unknown_kind")


def text_of(key: str, value: object) -> str | None:
    """A stored, comparable text for the history (ISO dates, plain amounts)."""
    if value is None:
        return None
    return value.isoformat() if isinstance(value, date) else str(value)


TEXT_COLUMNS = ("destination", "departure_city", "hotel", "hotel_category", "booking_number", "notes")   # NOT NULL with an empty default: "cleared" is ''


def db_value(key: str, value: object) -> object:
    """What goes to the column: a cleared text is an empty string and a cleared count is 0 (the columns are NOT NULL); the rest keep None."""
    if value is not None:
        return value
    if key in TEXT_COLUMNS:
        return ""
    return 0 if key in ("adults", "children") else None


# ---- loading ----

_LOAD = """
    SELECT o.id, o.folio_number, o.type, o.status, o.vendedor_id, o.version, o.client_id, c.name, c.phone_e164, o.destination, o.departure_city, o.hotel, o.hotel_category,
           o.booking_number, o.notes, o.departure_date, o.return_date, o.payment_due_date, o.quoted_price, o.sale_price, o.currency, o.commission, o.commission_currency, o.supplier_name,
           o.adults, o.children, o.quote_date, o.sale_date, o.closure_reason,
           (SELECT count(*) FROM operations x WHERE x.client_id = o.client_id AND x.id <> o.id AND x.tenant_id = o.tenant_id),
           (SELECT (now() AT TIME ZONE t.zona_horaria)::date FROM tenants t WHERE t.id = o.tenant_id)
    FROM operations o JOIN clients c ON c.id = o.client_id WHERE o.id = %s AND o.tenant_id = %s"""


def _row_to_operation(row) -> OperationForChange:
    (op_id, folio, kind, status, owner, version, client_id, client, phone, destination, city, hotel, category, booking, notes, departure, back, due, quoted, sold_price, currency,
     commission, commission_currency, supplier, adults, children, quote_date, sale_date, reason, others, today) = row
    sale = kind == "sale"
    values = {"client_name": client, "client_phone": phone, "destination": destination or None, "departure_city": city or None, "hotel": hotel or None,
              "hotel_category": category or None, "booking_number": booking or None, "notes": notes or None, "departure_date": departure, "return_date": back,
              "payment_due_date": due, "price": sold_price if sale else quoted, "currency": currency, "commission": commission, "commission_currency": commission_currency, "supplier": supplier or None,
              "adults": adults or None, "children": children or None, "operation_date": sale_date if sale else quote_date, "closure_reason": reason}
    return OperationForChange(op_id, folio, kind, status, owner, version, client_id, client, destination, values, others, today)


def load_operation(conn, tenant_id: int, operation_id: int) -> OperationForChange | None:
    with conn.cursor() as cur:
        cur.execute(_LOAD, (operation_id, tenant_id))
        row = cur.fetchone()
    conn.commit()
    return _row_to_operation(row) if row else None


def _as_data(operation: OperationForChange, values: dict) -> OperationData:
    return OperationData(kind=Kind.SALE if operation.type == "sale" else Kind.QUOTE, primary_passenger=values["client_name"], destination=values["destination"],
                         departure_date=values["departure_date"], return_date=values["return_date"], price=values["price"], currency=values["currency"],
                         commission=values["commission"], commission_currency=values.get("commission_currency") or values["currency"], payment_due_date=values["payment_due_date"], adults=values["adults"], children=values["children"])


PROBLEM_TEXT = {"return_before_departure": "la fecha de regreso quedaría antes de la de salida", "price_not_positive": "el precio tiene que ser mayor a cero",
                "commission_negative": "la comisión no puede ser negativa", "commission_not_below_price": "la comisión tiene que ser menor al precio",
                "due_after_departure": "la fecha límite de pago quedaría después de la salida", "currency_unknown": "esa moneda no la manejo",
                "count_negative": "ese número no puede ser negativo", "departure_before_the_quote": "la salida quedaría antes del día en que se hizo la cotización",
                "operation_date_in_the_future": "esa fecha todavía no llega"}


def settle_year(operation: OperationForChange, changes: list[Change], said: str) -> list[Change]:
    """«El 6 de enero» for the date of a sale or a quote, said with no year, is the latest such day that is NOT in the future: a sale already happened, and the readers resolve a day with no year to the NEXT
    one (right for a departure, wrong here). Real chat, 2026-10-07: it became 6 ene 2027 and the sale left «este año». Only one year back, and only when the person did not say a year: a date farther in the
    future, or one said with its year, is left to `refusal`."""
    if operation.today is None or re.search(r"\b(19|20)\d{2}\b", said or ""):
        return changes
    settled = []
    for change in changes:
        value = change.value
        if change.field == "operation_date" and isinstance(value, date) and value > operation.today:
            try:
                earlier = value.replace(year=value.year - 1)
            except ValueError:    # 29 of February
                earlier = value.replace(year=value.year - 1, day=28)
            if earlier <= operation.today:
                change = Change(change.field, earlier)
        settled.append(change)
    return settled


def refusal(operation: OperationForChange, changes: list[Change], *, salesperson_id: int, is_owner: bool) -> str | None:
    """Why these changes cannot be made, in the person's words, or None. Everything but the model's reading is checked here (document 08, `validate_change`)."""
    if not can_change(operation.owner_id, salesperson_id=salesperson_id, is_owner=is_owner):
        return "solo quien registró esa operación o el dueño de la franquicia puede cambiarla."
    if not operation.open:
        if any(change.field != "closure_reason" for change in changes):
            return f"esa operación está {closed_word(operation.type)} y ya no se edita. Lo único que sí puedo corregir es el motivo de cierre."
        if any(change.value is None for change in changes):
            return "el motivo de cierre es obligatorio: dime cuál es el correcto."
    elif any(change.field == "closure_reason" for change in changes):
        return "esa operación sigue abierta y no tiene motivo de cierre."
    seen: set[str] = set()
    for change in changes:
        spec = FIELDS[change.field]
        if change.field in seen:
            return f"me pediste cambiar {spec.label} dos veces: dime cuál valor es el bueno."
        seen.add(change.field)
        if change.value is None and operation.type in spec.required_in:
            return f"{spec.label[0].upper() + spec.label[1:]} es obligatorio y no se puede dejar vacío: dime el nuevo valor."
        if change.field == "operation_date" and change.value is not None and operation.today is not None and change.value > operation.today:
            return (f"la fecha de {'una venta' if operation.type == 'sale' else 'una cotización'} no puede ser futura ({format_date(change.value)}). "
                    "Dime el día que fue, con su año si no es de este año.")
        if change.field == "currency" and operation.type != "sale":
            return "la moneda solo se cambia en una venta."
        if change.field == "currency" and pesos_only() and change.value not in (None, "MXN"):
            return "por ahora solo manejo pesos. Dime el monto en pesos."
        if change.field in ("commission", "payment_due_date") and operation.type != "sale" and change.value is None:
            continue
    after = {**operation.values, **{change.field: change.value for change in changes}}
    before_problems = {(p.field, p.code) for p in problems(_as_data(operation, operation.values))}
    for problem in problems(_as_data(operation, after)):
        if (problem.field, problem.code) not in before_problems:
            return f"{PROBLEM_TEXT.get(problem.code, 'ese cambio deja datos incoherentes')}."
    return None


# ---- the history ----

def record_intent(conn, tenant_id: int, salesperson_id: int, operation_id: int, changes: list[Change], proposal_id: int | None = None) -> None:
    """Document 08, decision 3: the INTENT is recorded before the write, with its arguments, and committed on its own. The result is recorded by the write."""
    with conn.cursor() as cur:
        for change in changes:
            cur.execute("INSERT INTO history (tenant_id, vendedor_id, entity, entity_id, action, field, after, proposal_id, status) VALUES (%s, %s, 'operation', %s, 'change_intent', %s, %s, %s, 'intent')",
                        (tenant_id, salesperson_id, operation_id, change.field, text_of(change.field, change.value), proposal_id))
    conn.commit()


# ---- writing ----

@dataclass(frozen=True)
class Applied:
    field: str
    before: object
    after: object


@dataclass(frozen=True)
class ChangeWritten:
    operation_id: int
    folio: int | None
    client: str
    destination: str
    type: str
    currency: str
    applied: tuple[Applied, ...]
    version: int


def _lock(cur, tenant_id: int, operation_id: int, version_read: int | None) -> OperationForChange:
    cur.execute(_LOAD + " FOR UPDATE OF o", (operation_id, tenant_id))
    row = cur.fetchone()
    if row is None:
        raise ChangeConflict("esa operación ya no existe")
    operation = _row_to_operation(row)
    if version_read is not None and operation.version != version_read:
        raise ChangeConflict("esa operación cambió mientras confirmabas")
    return operation


def apply_changes(conn, tenant_id: int, salesperson_id: int, is_owner: bool, *, operation_id: int, changes: list[Change], scope: str | None = None, version_read: int | None = None,
                  proposal_id: int | None = None, commit: bool = True) -> ChangeWritten:
    """Writes the changes in one transaction, the operation locked and its version compared. `scope` ("operation" or "client") says what a new client name applies to."""
    try:
        with conn.cursor() as cur:
            operation = _lock(cur, tenant_id, operation_id, version_read)
            why = refusal(operation, changes, salesperson_id=salesperson_id, is_owner=is_owner)   # revalidated at the write (document 14, decision 5)
            if why:
                raise ChangeConflict(why)
            sets, params, applied = [], [], []
            for change in changes:
                before = operation.values.get(change.field)
                if before == change.value:
                    continue
                key, value = change.field, change.value
                if key == "client_name":
                    if scope == "operation" and operation.other_operations:
                        cur.execute("INSERT INTO clients (tenant_id, name) VALUES (%s, %s) RETURNING id", (tenant_id, value))
                        sets.append("client_id = %s")
                        params.append(cur.fetchone()[0])
                    else:
                        cur.execute("UPDATE clients SET name = %s, updated_at = now() WHERE id = %s AND tenant_id = %s", (value, operation.client_id, tenant_id))
                elif key == "client_phone":
                    cur.execute("SAVEPOINT phone")
                    try:
                        cur.execute("UPDATE clients SET phone_e164 = %s, updated_at = now() WHERE id = %s AND tenant_id = %s", (value, operation.client_id, tenant_id))
                        cur.execute("RELEASE SAVEPOINT phone")
                    except psycopg.errors.UniqueViolation:
                        cur.execute("ROLLBACK TO SAVEPOINT phone")
                        raise ChangeConflict("ese teléfono ya es de otro cliente de tu franquicia") from None
                elif key == "supplier":
                    entry = directory_entry(cur, tenant_id, value) if value else None   # «HotelDO» typed over «Hotel Do» IS that entry: the operation keeps the directory's name
                    if entry is None and operation.type == "sale" and value:
                        find_or_create_supplier(cur, tenant_id, salesperson_id, value, proposal_id)
                        entry = directory_entry(cur, tenant_id, value)
                    supplier_id = entry[0] if entry else None
                    sets += ["supplier_name = %s", "supplier_id = %s"]
                    params += [entry[1] if entry else (value or ""), supplier_id]
                else:
                    column = {"price": "sale_price" if operation.type == "sale" else "quoted_price", "operation_date": "sale_date" if operation.type == "sale" else "quote_date"}.get(key, key)
                    sets.append(f"{column} = %s")
                    params.append(db_value(key, value))
                    if key == "operation_date" and operation.type == "sale":
                        sets.append("sale_date_precision = 'day'")   # a date typed in a change is a day (a month-only sale date is only born at registration)
                applied.append(Applied(key, before, value))
            if not applied:
                raise ChangeConflict("eso ya está así: no hay nada que cambiar")
            cur.execute(f"UPDATE operations SET {', '.join(sets + ['version = version + 1', 'updated_at = now()'])} WHERE id = %s AND tenant_id = %s", (*params, operation_id, tenant_id))
            for item in applied:
                cur.execute("INSERT INTO history (tenant_id, vendedor_id, entity, entity_id, action, field, before, after, proposal_id, status) VALUES (%s, %s, 'operation', %s, 'changed', %s, %s, %s, %s, 'ok')",
                            (tenant_id, salesperson_id, operation_id, item.field, text_of(item.field, item.before), text_of(item.field, item.after), proposal_id))
            cur.execute("SELECT c.name FROM clients c JOIN operations o ON o.client_id = c.id AND o.tenant_id = c.tenant_id WHERE o.id = %s AND o.tenant_id = %s", (operation_id, tenant_id))
            client = cur.fetchone()[0]
            destination = next((str(a.after) for a in applied if a.field == "destination"), operation.destination)
            result = ChangeWritten(operation_id, operation.folio, client, destination, operation.type, operation.currency, tuple(applied), operation.version + 1)
        if commit:
            conn.commit()
    except Exception:
        conn.rollback()
        raise
    return result


# ---- cancelling ----

@dataclass(frozen=True)
class Payments:
    count: int
    total: Decimal


def payments_of(conn, tenant_id: int, operation_id: int) -> Payments:
    """CAN-03: what the operation has been paid, only to MENTION it: refunds are not computed."""
    with conn.cursor() as cur:
        cur.execute("SELECT count(*), COALESCE(sum(amount), 0) FROM active_payments WHERE tenant_id = %s AND operation_id = %s", (tenant_id, operation_id))
        count, total = cur.fetchone()
    conn.commit()
    return Payments(count, Decimal(total))


@dataclass(frozen=True)
class Cancelled:
    operation_id: int
    folio: int | None
    client: str
    destination: str
    type: str
    new_status: str
    reason: str
    payments: Payments
    currency: str
    notifications_dismissed: int


def cancel_operation(conn, tenant_id: int, salesperson_id: int, is_owner: bool, *, operation_id: int, reason: str, detail: str | None = None, version_read: int | None = None,
                     proposal_id: int | None = None, commit: bool = True) -> Cancelled:
    """A sale becomes `cancelled`, a quote `lost`, with its reason (CAN-01, document 08). Reminders and followups of it are turned off and its documents stay (CAN-06). Nothing is deleted."""
    if reason not in {r.value for r in ClosureReason}:
        raise ChangeConflict("el motivo no es uno de la lista")
    try:
        with conn.cursor() as cur:
            operation = _lock(cur, tenant_id, operation_id, version_read)
            if not can_change(operation.owner_id, salesperson_id=salesperson_id, is_owner=is_owner):
                raise ChangeConflict("solo quien registró esa operación o el dueño de la franquicia puede cancelarla")
            if not operation.open:
                raise ChangeConflict(f"esa operación ya está {closed_word(operation.type)}")
            new_status = "cancelled" if operation.type == "sale" else "lost"
            cur.execute("UPDATE operations SET status = %s, closure_reason = %s, closure_detail = %s, version = version + 1, updated_at = now() WHERE id = %s AND tenant_id = %s",
                        (new_status, reason, (detail or "")[:MAX_TEXT], operation_id, tenant_id))
            cur.execute("UPDATE notifications SET status = 'dismissed' WHERE tenant_id = %s AND operation_id = %s AND status = ANY(%s)", (tenant_id, operation_id, list(OPEN_NOTIFICATION_STATES)))
            dismissed = cur.rowcount
            for field, before, after in (("status", "active", new_status), ("closure_reason", None, reason)):
                cur.execute("INSERT INTO history (tenant_id, vendedor_id, entity, entity_id, action, field, before, after, proposal_id, status) VALUES (%s, %s, 'operation', %s, 'cancelled', %s, %s, %s, %s, 'ok')",
                            (tenant_id, salesperson_id, operation_id, field, before, after, proposal_id))
            cur.execute("SELECT count(*), COALESCE(sum(amount), 0) FROM active_payments WHERE tenant_id = %s AND operation_id = %s", (tenant_id, operation_id))
            count, total = cur.fetchone()
            result = Cancelled(operation_id, operation.folio, operation.client, operation.destination, operation.type, new_status, reason, Payments(count, Decimal(total)),
                               operation.currency, dismissed)
        if commit:
            conn.commit()
    except Exception:
        conn.rollback()
        raise
    return result


@dataclass(frozen=True)
class Reactivated:
    operation_id: int
    folio: int | None
    client: str
    destination: str
    type: str
    previous_status: str
    previous_reason: str | None


def reactivate_operation(conn, tenant_id: int, salesperson_id: int, is_owner: bool, *, operation_id: int, version_read: int | None = None, proposal_id: int | None = None,
                         commit: bool = True) -> Reactivated:
    """The FRANCHISE OWNER brings a cancelled sale or a lost quote back to `active` (CAN-05, decided by Edgar 2026-10-01: before, only from the panel). Same guarantees as every write: the
    row locked, the version compared, the history with the previous status and reason. The closure reason is cleared (an open operation has none). What cancelling turned off is NOT turned
    back on: the reminders and followups it had are gone (the reminders subgraph, slice 6, will create new ones)."""
    try:
        with conn.cursor() as cur:
            operation = _lock(cur, tenant_id, operation_id, version_read)
            if not is_owner:
                raise ChangeConflict("reactivar lo hace el dueño de la franquicia")
            if operation.open:
                raise ChangeConflict("esa operación ya está activa")
            reason = operation.values.get("closure_reason")
            cur.execute("UPDATE operations SET status = 'active', closure_reason = NULL, closure_detail = '', version = version + 1, updated_at = now() WHERE id = %s AND tenant_id = %s",
                        (operation_id, tenant_id))
            for field, before, after in (("status", operation.status, "active"), ("closure_reason", reason, None)):
                cur.execute("INSERT INTO history (tenant_id, vendedor_id, entity, entity_id, action, field, before, after, proposal_id, status) VALUES (%s, %s, 'operation', %s, 'reactivated', %s, %s, %s, %s, 'ok')",
                            (tenant_id, salesperson_id, operation_id, field, before, after, proposal_id))
            result = Reactivated(operation_id, operation.folio, operation.client, operation.destination, operation.type, operation.status, reason)
        if commit:
            conn.commit()
    except Exception:
        conn.rollback()
        raise
    return result


@dataclass(frozen=True)
class Moved:
    operation_id: int
    folio: int | None
    type: str
    destination: str
    client_before: str
    client_after: str
    client_id: int
    client_deleted: bool   # the client it was moved from had no operation left and was deleted
    also_moved: tuple = ()   # the folios of the OTHER options of the same trip, moved with it (the options of one trip share their client)


def _trip_mates(cur, tenant_id: int, operation_id: int) -> list[tuple]:
    """(id, folio, owner, client_id, client name) of the OTHER quotes of this operation's trip, any status, oldest first, locked. The trip is the group `COALESCE(alternative_of, id)` (document 06); a sold root is not moved."""
    cur.execute(
        """
        SELECT o.id, o.folio_number, o.vendedor_id, o.client_id, c.name FROM operations o JOIN clients c ON c.id = o.client_id
        WHERE o.tenant_id = %(t)s AND o.type = 'quote' AND o.id <> %(id)s
          AND COALESCE(o.alternative_of, o.id) = (SELECT COALESCE(x.alternative_of, x.id) FROM operations x WHERE x.id = %(id)s AND x.tenant_id = %(t)s)
        ORDER BY o.id FOR UPDATE OF o
        """, {"t": tenant_id, "id": operation_id})
    return cur.fetchall()


def trip_mates(conn, tenant_id: int, operation_id: int) -> list[tuple]:
    """For the summary that comes BEFORE the move: the same list, read-only."""
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT o.id, o.folio_number, o.vendedor_id, o.client_id, c.name FROM operations o JOIN clients c ON c.id = o.client_id
            WHERE o.tenant_id = %(t)s AND o.type = 'quote' AND o.id <> %(id)s
              AND COALESCE(o.alternative_of, o.id) = (SELECT COALESCE(x.alternative_of, x.id) FROM operations x WHERE x.id = %(id)s AND x.tenant_id = %(t)s)
            ORDER BY o.id
            """, {"t": tenant_id, "id": operation_id})
        rows = cur.fetchall()
    conn.commit()
    return rows


def move_operation_to_client(conn, tenant_id: int, salesperson_id: int, is_owner: bool, *, operation_id: int, client_id: int, version_read: int | None = None, proposal_id: int | None = None,
                             commit: bool = True) -> Moved:
    """Attaches an OPEN operation to ANOTHER client of the franchise (document 06, 2026-10-10: «Valeria bala» registered as a second client next to «Valerie Bala Duarte»). Same guarantees as every write: the row locked, the
    version compared, the client checked against the franchise HERE (the foreign key does not tie it to the franchise), each person moves their own and the owner anyone's, the history with the before and the after. Nothing
    is deleted but the client it was moved from when it had only this one operation (Edgar, 2026-10-10: it is the duplicate), with its name, phone and email left in the history; the passengers of the operation
    are the trip's people and are not touched."""
    try:
        with conn.cursor() as cur:
            operation = _lock(cur, tenant_id, operation_id, version_read)
            if not can_change(operation.owner_id, salesperson_id=salesperson_id, is_owner=is_owner):
                raise ChangeConflict("eso lo cambia el dueño de la operación o de la franquicia")
            if not operation.open:
                raise ChangeConflict("esa operación ya está cerrada: no se cambia de cliente")
            cur.execute("SELECT name FROM clients WHERE id = %s AND tenant_id = %s", (client_id, tenant_id))
            row = cur.fetchone()
            if row is None:
                raise ChangeConflict("ese cliente ya no existe")
            if client_id == operation.client_id:
                raise ChangeConflict("esa operación ya es de ese cliente")
            mates = _trip_mates(cur, tenant_id, operation_id)   # the other quotes of the same trip move WITH it (found 2026-10-21 by a random sequence: moving one option left the trip split between two clients)
            for mate_id, _folio, mate_owner, _client, _name in mates:
                if not can_change(mate_owner, salesperson_id=salesperson_id, is_owner=is_owner):
                    raise ChangeConflict("ese viaje tiene otras opciones de otra persona: solo el dueño de la franquicia puede pasarlo completo")
            leaving = {operation.client_id}
            for who_id, who_folio, who_name, who_client in [(operation_id, operation.folio, operation.client, operation.client_id), *[(m[0], m[1], m[4], m[3]) for m in mates if m[3] != client_id]]:
                cur.execute("UPDATE operations SET client_id = %s, version = version + 1, updated_at = now() WHERE id = %s AND tenant_id = %s", (client_id, who_id, tenant_id))
                cur.execute("INSERT INTO history (tenant_id, vendedor_id, entity, entity_id, action, field, before, after, proposal_id, status) VALUES (%s, %s, 'operation', %s, 'changed', 'client', %s, %s, %s, 'ok')",
                            (tenant_id, salesperson_id, who_id, who_name, row[0], proposal_id))
                leaving.add(who_client)
            deleted = False
            for old_client in sorted(leaving - {client_id}):
                cur.execute("SELECT count(*) FROM operations WHERE client_id = %s AND tenant_id = %s", (old_client, tenant_id))
                if cur.fetchone()[0] == 0:   # the client it leaves has nothing left (closed operations count): it is the duplicate, and it goes (Edgar, 2026-10-10)
                    deleted = deleted or old_client == operation.client_id
                    cur.execute("DELETE FROM clients WHERE id = %s AND tenant_id = %s RETURNING name, phone_e164, email", (old_client, tenant_id))
                    for field, before in zip(("name", "phone", "email"), cur.fetchone()):   # what it had stays in the history, so the deletion can be undone by hand
                        if before:
                            cur.execute("INSERT INTO history (tenant_id, vendedor_id, entity, entity_id, action, field, before, proposal_id, status) VALUES (%s, %s, 'client', %s, 'deleted', %s, %s, %s, 'ok')",
                                        (tenant_id, salesperson_id, old_client, field, before, proposal_id))
            result = Moved(operation_id, operation.folio, operation.type, operation.destination, operation.client, row[0], client_id, deleted, tuple(m[1] for m in mates))
        if commit:
            conn.commit()
    except Exception:
        conn.rollback()
        raise
    return result


def record_move_intent(conn, tenant_id: int, salesperson_id: int, operation_id: int, client_name: str, proposal_id: int | None = None) -> None:
    """The intent before the write (document 08, decision 3): who asked to move which operation to which client."""
    with conn.cursor() as cur:
        cur.execute("INSERT INTO history (tenant_id, vendedor_id, entity, entity_id, action, field, after, proposal_id, status) VALUES (%s, %s, 'operation', %s, 'move_intent', 'client', %s, %s, 'intent')",
                    (tenant_id, salesperson_id, operation_id, client_name, proposal_id))
    conn.commit()


def record_cancel_intent(conn, tenant_id: int, salesperson_id: int, operation_id: int, reason: str, proposal_id: int | None = None) -> None:
    with conn.cursor() as cur:
        cur.execute("INSERT INTO history (tenant_id, vendedor_id, entity, entity_id, action, field, after, proposal_id, status) VALUES (%s, %s, 'operation', %s, 'cancel_intent', 'closure_reason', %s, %s, 'intent')",
                    (tenant_id, salesperson_id, operation_id, reason, proposal_id))
    conn.commit()


__all__ = ["Applied", "Cancelled", "Change", "ChangeConflict", "ChangeWritten", "FIELDS", "FieldSpec", "OperationForChange", "Payments", "apply_changes", "can_change", "cancel_operation",
           "is_risky", "load_operation", "parse_value", "payments_of", "reactivate_operation", "record_cancel_intent", "record_intent", "refusal", "text_of"]
