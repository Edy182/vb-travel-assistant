# -*- coding: utf-8 -*-
"""Registering a quote or a sale from the panel (document 49, Edgar 2026-10-18: «el usuario debería poder agregar nuevos elementos no solo desde WhatsApp sino también directo en la UI»). No model and NO new rule:
the form builds the SAME `OperationData` the chat builds, asks the SAME `missing` / `problems`, and writes with the SAME `write_operation` (client found or created, supplier linked by its compact key, folio from the
franchise's counter, history row), so the panel and the chat cannot disagree about what a valid registration is. What this module adds is only what a form needs:

- every value goes through `change_tools.parse_value`, the parser the panel's edit and the bot's changes already use, so «2026-12-20», «48000» or a name without a last name mean the same everywhere;
- what is missing or wrong comes back FIELD BY FIELD (`errores`), keyed by the form's own names, so the form can mark each input;
- the repeat notice (REG-07: same client, destination and departure) is a 409 the person can overrule with `confirmado: true`: the form IS the confirmation, a registration that is not a repeat is written at once;
- a sale said to be already paid (`pagada`) records its payment of the whole price in the same transaction, as the chat does (`registration._record_settlement`), with a key of its own.

Whoever is logged in registers under THEIR OWN name and franchise, whatever their level (document 44: everyone registers; what they see afterwards is another matter). Declared deviations from the chat, each one
decided with Edgar or stated for him to decide: the form does not ask «¿otra opción del mismo viaje?» (a quote for the same client and destination is a trip of its own, v1), takes no files and no extra passengers, and
the operation date is a field that starts as today instead of a question (the person SEES it, nothing is assumed silently).

Nothing in this file imports `langgraph` or `langchain`.
"""
from __future__ import annotations

from datetime import date, datetime
from zoneinfo import ZoneInfo

from staff_bot_v2 import alternatives
from staff_bot_v2.nodes.change_tools import FIELDS, parse_value
from staff_bot_v2.nodes.convert_operation import ConversionConflict, load_quote
from staff_bot_v2.nodes.payment_tools import record_payment
from staff_bot_v2.nodes.write_operation import NotReadyError, find_repeat, write_operation
from staff_bot_v2.operation_data import CURRENCIES, Field, Kind, OperationData, missing, pesos_only, problems
from staff_bot_v2.panel_edit import INVALID
from staff_bot_v2.registration import convert_and_close_options

# The values a form may send, by the names the panel already uses for them (`change_tools.FIELDS`).
FORM_KEYS = ("client_name", "client_phone", "destination", "departure_date", "return_date", "price", "currency", "commission", "payment_due_date",
             "supplier", "hotel", "departure_city", "booking_number", "adults", "children", "notes", "operation_date")

# Which input of the form answers each thing `missing` or `problems` can name.
FORM_KEY_OF = {Field.PRIMARY_PASSENGER: "client_name", Field.DESTINATION: "destination", Field.DEPARTURE_DATE: "departure_date", Field.RETURN_DATE: "return_date", Field.PRICE: "price",
               Field.CURRENCY: "currency", Field.COMMISSION: "commission", Field.COMMISSION_CURRENCY: "commission", Field.SUPPLIER: "supplier", Field.PAYMENT_DUE_DATE: "payment_due_date",
               Field.OPERATION_DATE: "operation_date", Field.ADULTS: "adults", Field.CHILDREN: "children"}

PROBLEM_TEXT = {
    "return_before_departure": "El regreso no puede ser antes de la salida.",
    "price_not_positive": "El precio tiene que ser mayor que cero.",
    "commission_negative": "La comisión no puede ser negativa.",
    "commission_not_below_price": "La comisión tiene que ser menor que el precio.",
    "currency_unknown": "Solo se manejan pesos (MXN), dólares (USD) y euros (EUR).",
    "due_after_departure": "La fecha límite de pago no puede ser después de la salida.",
    "count_negative": "No puede ser negativo.",
    "departure_before_the_quote": "La salida no puede ser antes del día en que se hizo la cotización.",
    "operation_date_in_the_future": "Esa fecha todavía no llega.",
}


class CreateProblem(Exception):
    """What the panel is told: the HTTP status, a message and, for a form, the problem field by field (`errores`) or the repeat found (`repetida`)."""

    def __init__(self, message: str, status: int = 400, **extra):
        super().__init__(message)
        self.status, self.extra = status, extra


def _asked(label_key: str) -> str:
    return f"Falta {FIELDS[label_key].label}." if label_key in FIELDS else "Falta este dato."


def _label(key: str) -> str:
    spec = FIELDS.get(key)
    return spec.label if spec else key


def _today(conn, tenant_id: int) -> date:
    with conn.cursor() as cur:
        cur.execute("SELECT zona_horaria FROM tenants WHERE id = %s", (tenant_id,))
        row = cur.fetchone()
    conn.rollback()
    return datetime.now(ZoneInfo(row[0] if row and row[0] else "America/Mexico_City")).date()


def _parse(body: dict) -> tuple[dict, dict]:
    """`(values, errores)`: each value the form sent, parsed by the parser of the edit and the changes; one that does not parse is an error of ITS field."""
    values: dict = {}
    errors: dict = {}
    for key in FORM_KEYS:
        raw = body.get(key)
        if raw is None or (isinstance(raw, str) and not raw.strip()):
            continue
        try:
            value = parse_value(key, str(raw))
        except ValueError as error:
            errors[key] = INVALID.get(str(error), "Ese dato no es válido.").format(label=_label(key))
            continue
        if value is not None:
            values[key] = value
    return values, errors


def build(body: dict, *, today: date) -> tuple[OperationData, dict]:
    """The `OperationData` the form describes and the errors of what did not parse or is not allowed."""
    kind = {"cotizacion": Kind.QUOTE, "venta": Kind.SALE}.get(str(body.get("tipo") or ""))
    if kind is None:
        raise CreateProblem("Elige si es una cotización o una venta.", 400)
    values, errors = _parse(body)
    currency = values.get("currency")
    if pesos_only() and currency not in (None, "MXN"):
        errors["currency"] = "Por ahora solo se manejan pesos (MXN)."
    if currency is None and (pesos_only() or kind == Kind.QUOTE):
        currency = "MXN"   # the chat's own default: a quote has no currency question, and with pesos only a sale has none either
    client_id = body.get("cliente_id")
    data = OperationData(
        kind=kind,
        primary_passenger=values.get("client_name"), client_phone=values.get("client_phone"), destination=values.get("destination"),
        departure_date=values.get("departure_date"), return_date=values.get("return_date"), price=values.get("price"),
        currency=currency if currency in CURRENCIES else None, commission=values.get("commission"),
        commission_currency=currency if currency in CURRENCIES else None,   # the form has one currency: the commission is in it
        paid_in_full=True if (kind == Kind.SALE and body.get("pagada") is True) else None,
        supplier_name=values.get("supplier"), payment_due_date=values.get("payment_due_date"),
        adults=values.get("adults"), children=values.get("children"), hotel=values.get("hotel"), departure_city=values.get("departure_city"),
        booking_number=values.get("booking_number"), notes=values.get("notes"),
        operation_date=values.get("operation_date") or today,
        client_id=int(client_id) if isinstance(client_id, int) and client_id > 0 else None,
    )
    return data, errors


def _option_of(conn, tenant_id: int, root_id, only_person: int | None, data: OperationData) -> OperationData:
    """«+ Agregar opción» (2026-10-21): the new quote is another option of the trip of quote `root_id` (any quote of that trip): same client, linked to the trip's ROOT, the answer on record as «alternative» like
    the chat's question. A person who sees only their own operations can only add to a trip of their own."""
    if not alternatives.enabled():
        raise CreateProblem("Las opciones de un viaje no están activas.", 400)
    if data.kind != Kind.QUOTE:
        raise CreateProblem("Solo una cotización puede ser otra opción de un viaje.", 400)
    with conn.cursor() as cur:
        cur.execute("SELECT o.client_id, c.name, o.vendedor_id, o.type, o.destination, o.departure_date, o.return_date, o.adults, o.children, o.departure_city "
                    "FROM operations o JOIN clients c ON c.id = o.client_id WHERE o.id = %s AND o.tenant_id = %s", (root_id if isinstance(root_id, int) else -1, tenant_id))
        row = cur.fetchone()
    conn.rollback()
    if row is None or row[3] != "quote" or (only_person is not None and row[2] != only_person):
        raise CreateProblem("Esa cotización no existe.", 404)
    inherited = {"destination": row[4] or None, "departure_date": row[5], "return_date": row[6], "adults": row[7] or None, "children": row[8] or None, "departure_city": row[9] or None}   # what the form does not say is the trip's own
    return data.with_(client_id=row[0], primary_passenger=data.primary_passenger or row[1], alternative_of=root_id, alternative_answer="alternative",
                      **{key: value for key, value in inherited.items() if getattr(data, key) in (None, "") and value is not None})


def create_operation(conn, tenant_id: int, salesperson_id: int, body: dict, *, only_person: int | None = None) -> dict:
    """Registers what the form describes, under the person's own name. Returns `{id, folio, cliente_creado}`; raises `CreateProblem` (422 with `errores`, 409 with `repetida`). With `opcion_de` (the id of a quote of
    a trip) the quote is registered as another option of that trip."""
    today = _today(conn, tenant_id)
    data, errors = build(body, today=today)
    if body.get("opcion_de") is not None and not errors:
        data = _option_of(conn, tenant_id, body.get("opcion_de"), only_person, data)
    if not errors:
        for field in missing(data, today):
            errors.setdefault(FORM_KEY_OF.get(field, str(field.value)), _asked(FORM_KEY_OF.get(field, "")))
        for problem in problems(data, today):
            errors.setdefault(FORM_KEY_OF.get(problem.field, str(problem.field.value)), PROBLEM_TEXT.get(problem.code, "Un dato salió mal."))
    if errors:
        raise CreateProblem("Revisa los datos marcados.", 422, errores=errors)
    if body.get("confirmado") is not True:
        again = None
        if data.alternative_of is not None:   # another option of the trip: the same client, destination and dates are EXPECTED; only a quote that is exactly one the trip already has is a repeat (as in the chat)
            identical = alternatives.find_identical(conn, tenant_id, data, only_person=only_person)
            again = None if identical is None else type("Again", (), {"operation_id": identical.operation_id, "folio_number": identical.folio_number, "client": identical.client, "destination": identical.destination, "kind": "quote", "status": "active"})()
        else:
            again = find_repeat(conn, tenant_id, client_name=data.primary_passenger or "", client_phone=data.client_phone, destination=data.destination, departure_date=data.departure_date)
        if again is not None:
            raise CreateProblem("Ya hay una igual: mismo cliente, destino y salida.", 409,
                                repetida={"id": again.operation_id, "folio": again.folio_number, "cliente": again.client, "destino": again.destination, "tipo": again.kind, "estatus": again.status})
    try:
        written = write_operation(conn, tenant_id, salesperson_id, data, today=today, commit=False)
        if data.kind == Kind.SALE and data.paid_in_full and data.price is not None:   # already paid: the payment of the whole price, in the same transaction (key of its own: the operation)
            record_payment(conn, tenant_id, salesperson_id, operation_id=written.operation_id, amount=data.price, pay_date=data.operation_date or today,
                           idempotency_key=f"panel-create:{written.operation_id}", commit=False)
        conn.commit()
    except NotReadyError as error:
        conn.rollback()
        raise CreateProblem(str(error), 422) from error
    except Exception:
        conn.rollback()
        raise
    return {"id": written.operation_id, "folio": written.folio_number, "cliente_creado": written.created_client}


def choose_option(conn, tenant_id: int, salesperson_id: int, is_owner: bool, operation_id: int, body: dict) -> dict:
    """«Elegir esta opción» (2026-10-21): the quote becomes the sale, with what a sale still lacks typed in the form (the form IS the confirmation, P4), and the trip's other open options are closed as «Eligió otra
    opción» in the same transaction: the chat's own write (`registration.convert_and_close_options`). The version the person was looking at travels back and is checked. Returns `{id, folio, cerradas, abiertas_de_otros}`."""
    today = _today(conn, tenant_id)
    loaded = load_quote(conn, tenant_id, operation_id)
    if loaded is None:
        raise CreateProblem("Esa cotización ya no está abierta.", 404)
    values, errors = _parse(body)
    currency = values.get("currency") or ("MXN" if pesos_only() else None)
    if pesos_only() and values.get("currency") not in (None, "MXN"):
        errors["currency"] = "Por ahora solo se manejan pesos (MXN)."
    overrides = {"price": values.get("price"), "commission": values.get("commission"), "payment_due_date": values.get("payment_due_date"), "operation_date": values.get("operation_date") or today}
    data = loaded.data.with_(**{k: v for k, v in overrides.items() if v is not None}, currency=currency if currency in CURRENCIES else None,
                             commission_currency=currency if currency in CURRENCIES else loaded.data.commission_currency,
                             supplier_name=values.get("supplier") or loaded.data.supplier_name, supplier_id=None if values.get("supplier") else loaded.data.supplier_id,
                             paid_in_full=True if body.get("pagada") is True else None)   # «ya está pagada»: no due date is asked and the payment of the whole price is logged below, as in the chat and the new-sale form
    if not errors:
        for field in missing(data, today):
            errors.setdefault(FORM_KEY_OF.get(field, str(field.value)), _asked(FORM_KEY_OF.get(field, "")))
        for problem in problems(data, today):
            errors.setdefault(FORM_KEY_OF.get(problem.field, str(problem.field.value)), PROBLEM_TEXT.get(problem.code, "Un dato salió mal."))
    if errors:
        raise CreateProblem("Revisa los datos marcados.", 422, errores=errors)
    version = body.get("version") if isinstance(body.get("version"), int) and not isinstance(body.get("version"), bool) else loaded.version
    try:
        done, closed, kept = convert_and_close_options(conn, tenant_id, salesperson_id, is_owner, data, operation_id=operation_id, version_read=version, today=today)
        if data.paid_in_full and data.price is not None:   # the payment of the whole price in the SAME transaction, with a key of its own: the operation
            record_payment(conn, tenant_id, salesperson_id, operation_id=done.operation_id, amount=data.price, pay_date=data.operation_date or today,
                           idempotency_key=f"panel-choose:{done.operation_id}", commit=False)
        conn.commit()
    except ConversionConflict as error:
        conn.rollback()
        raise CreateProblem(str(error), 409) from error
    except NotReadyError as error:
        conn.rollback()
        raise CreateProblem(str(error), 422) from error
    except Exception:
        conn.rollback()
        raise
    return {"id": done.operation_id, "folio": done.folio_number, "cerradas": len(closed), "abiertas_de_otros": len(kept)}


__all__ = ["CreateProblem", "FORM_KEYS", "build", "choose_option", "create_operation"]
