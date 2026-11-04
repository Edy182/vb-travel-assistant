# -*- coding: utf-8 -*-
"""The summary the salesperson reads before anything is written (document 14, decision 8: numbers and names are set by code).
No model: a template per kind of operation, with money and dates formatted here. Spanish, because that is what the
salesperson reads (`[NEEDS CLARIFICATION]` the wording is a first draft for Edgar and Gisela to correct).

Every free-text value is cut to a fixed size, so the whole summary always fits WhatsApp's 1024 characters for a message
with buttons, however long a name or a note is: `ButtonsMessage` refuses a longer body, so a summary that didn't fit would
be a crash at the worst moment (`MAX_SUMMARY_CHARS` and a test with absurd inputs guard it).
"""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from staff_bot_v2.operation_data import Kind, OperationData

MONTHS = ("ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic")
MAX_SUMMARY_CHARS = 1000  # below the 1024 of a message with buttons
DOUBT_MARK = " (con duda)"
NEW_SUPPLIER_MARK = " (nuevo: se agrega a tu directorio)"
# which fields of `read_material` (its `doubts` keys) each row of the summary depends on
DOUBT_KEYS = {"Cliente": ("client_name",), "Destino": ("destination",), "Salida": ("departure_date",), "Regreso": ("return_date",),
              "Viajan": ("adults", "children", "children_ages"), "Precio": ("price", "currency"), "Comisión": ("commission",),
              "Proveedor": ("supplier",), "Pago límite": ("payment_due_date",), "Pago": ("paid_in_full",), "Hotel": ("hotel", "hotel_category")}
CAPS = {"name": 70, "place": 50, "notes": 100}


def format_date(value: date) -> str:
    return f"{value.day} {MONTHS[value.month - 1]} {value.year}"


NO_DATA = "sin dato"   # a commission or a supplier the person does not remember in a sale already settled (Edgar, 2026-10-05); Corregir adds it


def format_month(value: date) -> str:
    return f"{MONTHS[value.month - 1]} {value.year}"


def format_money(amount: Decimal, currency: str | None) -> str:
    text = f"{amount:,.2f}"
    if text.endswith(".00"):
        text = text[:-3]
    return f"${text} {currency or 'MXN'}"


def _cut(text: str | None, limit: int) -> str:
    text = " ".join((text or "").split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _travellers(data: OperationData) -> str | None:
    parts = []
    if data.adults:
        parts.append(f"{data.adults} adulto" + ("s" if data.adults != 1 else ""))
    if data.children:
        ages = f" ({', '.join(str(a) for a in data.children_ages)} años)" if data.children_ages else ""
        parts.append(f"{data.children} menor" + ("es" if data.children != 1 else "") + ages)
    return ", ".join(parts) or None


def _folios(folios: list[int]) -> str:
    return "referencia " + str(folios[0]) if len(folios) == 1 else "referencias " + ", ".join(str(f) for f in folios[:-1]) + " y " + str(folios[-1])


PRICE_MAY_HAVE_CHANGED_DAYS = 1   # a heuristic (Edgar, 2026-10-21: «1 día»), unmeasured: quotes have no validity date, so the age is the only signal; Gisela decides whether it should be higher


def operation_summary(data: OperationData, *, today: date, repeat: dict | None = None, doubts: dict | None = None, conversion: dict | None = None, alternative: dict | None = None) -> str:
    """`repeat` is what `find_repeat` found (`client`, `destination`, `folio_number`, `kind`, `departure`): shown once, as a warning. `alternative` (`folio_number` of the root quote): the person said this quote is another OPTION of
    that trip. A conversion carries `closing` and `staying` (the folios of the other options of the trip that this conversion closes, and the ones that belong to someone else and stay open).
    `doubts` are the fields `read_material` was unsure of (REG-10): each such row is marked, and a line says to check them."""
    doubts = doubts or {}
    is_sale = data.kind == Kind.SALE
    lines = [f"Esto entendí de la {'venta' if is_sale else 'cotización'}:"]
    if conversion:  # `folio_number` of the quote and what it was quoted at
        folio = f" (referencia {conversion['folio_number']})" if conversion.get("folio_number") else ""
        lines = [f"Esto entendí: convertir la cotización{folio} en venta:"]
        if conversion.get("reactivating"):   # the lost quote comes back as this sale (the person said so)
            lines = [f"Esto entendí: reactivar la cotización{folio} (estaba perdida: {conversion['reactivating']}) y convertirla en venta con estos datos:"]
    supplier = _cut(data.supplier_name, CAPS["place"]) or (f"proveedor #{data.supplier_id}" if data.supplier_id else None)
    if supplier and is_sale and data.supplier_id is None:  # a sale needs a directory supplier: registering it adds this one, and the person is told
        supplier += NEW_SUPPLIER_MARK
    rows = [
        ("Cliente", _cut(data.primary_passenger, CAPS["name"])),
        ("Destino", _cut(data.destination, CAPS["place"])),
        ("Salida", format_date(data.departure_date) if data.departure_date else None),
        ("Regreso", format_date(data.return_date) if data.return_date else None),
        ("Viajan", _travellers(data)),
        ("Precio", format_money(data.price, data.currency) if data.price is not None else None),
        ("Cotizado", format_money(conversion["quoted_price"], data.currency) if conversion and conversion.get("quoted_price") not in (None, data.price) else None),
        ("Comisión", format_money(data.commission, data.commission_currency or data.currency) if data.commission is not None else (NO_DATA if "commission" in data.unknown_fields else None)),
        ("Proveedor", supplier or (NO_DATA if "supplier" in data.unknown_fields else None)),
        ("Pago límite", format_date(data.payment_due_date) if data.payment_due_date else None),
        ("Pago", f"Liquidado ({format_money(data.price, data.currency)})" if data.paid_in_full and is_sale and data.price is not None else ("Liquidado" if data.paid_in_full and is_sale else None)),
        ("Hotel", _cut(" ".join(x for x in (data.hotel, data.hotel_category) if x), CAPS["place"]) or None),
        # no «Notas» row (Edgar, 2026-10-05: the person does not care to read them in the summary)
        ("Fecha", f"{format_month(data.operation_date)} (solo el mes)" if data.operation_date and data.operation_date_precision == "month" else format_date(data.operation_date or today)),  # REG-21: the date was said by the person (asked when not), shown as said; a month is shown as one
    ]
    marked = 0
    for label, value in rows:
        if not value:
            continue
        doubtful = any(key in doubts for key in DOUBT_KEYS.get(label, ()))
        marked += doubtful
        lines.append(f"• {label}: {value}{DOUBT_MARK if doubtful else ''}")
    if marked:
        lines.append("Revisa lo marcado con duda.")
    if repeat:
        what = "una venta" if repeat.get("kind") == "sale" else "una cotización"
        folio = f" (referencia {repeat['folio_number']})" if repeat.get("folio_number") else ""
        if repeat.get("identical"):
            lines.append(f"Ojo: ya tienes esta misma cotización{folio}, con el mismo proveedor, precio y salida. Si es la misma, descártala.")
        else:
            lines.append(f"Ojo: ya hay {what} de {_cut(repeat.get('client'), CAPS['name'])} a "
                         f"{_cut(repeat.get('destination'), CAPS['place'])} con esa salida{folio}.")
    if alternative:
        of = f" de la referencia {alternative['folio_number']}" if alternative.get("folio_number") else ""
        lines.append(f"Se guarda como otra opción del mismo viaje{of}.")
    if conversion and conversion.get("closing"):
        lines.append(f"Al convertirla se cierran las otras opciones del viaje ({_folios(conversion['closing'])}): se eligió esta.")
    if conversion and conversion.get("staying"):
        lines.append(f"Quedan abiertas {_folios(conversion['staying'])}: son de otra persona.")
    if conversion and conversion.get("quote_date"):   # the price of a supplier's quote can change at any moment (Gisela, 2026-10-21): say how old it is so the person reconfirms it before selling
        age = (today - date.fromisoformat(conversion["quote_date"])).days
        if age >= PRICE_MAY_HAVE_CHANGED_DAYS:
            lines.append(f"Cotizada hace {age} {'día' if age == 1 else 'días'}: confirma con el proveedor que el precio sigue igual.")
    lines.append("¿La convierto así?" if conversion else "¿La registro así?")
    text = "\n".join(lines)
    if len(text) > MAX_SUMMARY_CHARS:  # cannot happen with the caps; if it does it is a bug to see, not to hide
        raise ValueError(f"the summary has {len(text)} characters; the limit is {MAX_SUMMARY_CHARS}")
    return text


def payment_summary(*, client: str, destination: str, folio: int | None, currency: str, amount: Decimal, pay_date: date, balance_after: Decimal,
                    original_amount: Decimal | None = None, original_currency: str | None = None, before: dict | None = None, identical: dict | None = None,
                    proof: str | None = None, proof_already: bool = False) -> str:
    """The summary of a payment (document 10, rules 1, 2, 3, 6 and 7; document 14, decision 8: built by code). `before` (a correction) says what it was; `identical` warns that the same
    payment is already there (PAG-07: a question, not a block); a balance below zero is shown as a credit (PAG-06)."""
    where = f"{_cut(client, CAPS['name'])} a {_cut(destination, CAPS['place'])}" + (f" (referencia {folio})" if folio else "")
    lines = ["Esto entendí de la corrección de un abono:" if before else "Esto entendí del abono:", f"• Venta: {where}"]
    paid = format_money(amount, currency)
    if original_amount is not None and original_currency and original_currency != currency:
        paid = f"{format_money(original_amount, original_currency)} (equivale a {paid})"
    lines.append(f"• Monto: {paid}")
    if before:
        lines.append(f"• Antes: {format_money(before['amount'], currency)} del {format_date(before['date'])}")
    lines.append(f"• Fecha: {format_date(pay_date)}")
    if proof:
        lines.append(f"• Comprobante: {_cut(proof, CAPS['name'])} (se guarda al confirmar)")
    if balance_after < 0:
        lines.append(f"• Saldo a favor del cliente: {format_money(-balance_after, currency)} (el abono es mayor a lo que debía)")
    elif balance_after == 0:
        lines.append("• Con esto la venta queda liquidada")
    else:
        lines.append(f"• Saldo después: {format_money(balance_after, currency)}")
    if identical:
        lines.append(f"Ojo: ya hay un abono igual de {format_money(identical['amount'], currency)} el {format_date(identical['date'])}. Si es otro, confírmalo.")
    if proof_already:
        lines.append("Ojo: ese comprobante ya está guardado en esta venta; no lo guardo otra vez.")
    lines.append("¿Lo corrijo así?" if before else "¿Lo registro así?")
    text = "\n".join(lines)
    if len(text) > MAX_SUMMARY_CHARS:
        raise ValueError(f"the summary has {len(text)} characters; the limit is {MAX_SUMMARY_CHARS}")
    return text


def _where(client: str, destination: str, folio: int | None) -> str:
    return f"{_cut(client, CAPS['name'])} a {_cut(destination, CAPS['place'])}" + (f" (referencia {folio})" if folio else "")


def change_summary(*, kind: str, client: str, destination: str, folio: int | None, rows: list[tuple[str, str, str]], scope_note: str | None = None) -> str:
    """The summary of a change (document 08, decision 2: it shows BEFORE and AFTER; document 14, decision 8: built by code). `rows` are (what, before, after), already formatted."""
    lines = [f"Esto entendí del cambio en la {'venta' if kind == 'sale' else 'cotización'}:", f"• {_where(client, destination, folio)}"]
    for label, before, after in rows:
        lines.append(f"• {label[0].upper() + label[1:]}: de {_cut(before, CAPS['name'])} a {_cut(after, CAPS['name'])}")
    if scope_note:
        lines.append(scope_note)
    lines.append("¿Lo cambio así?")
    text = "\n".join(lines)
    if len(text) > MAX_SUMMARY_CHARS:
        raise ValueError(f"the summary has {len(text)} characters; the limit is {MAX_SUMMARY_CHARS}")
    return text


def cancel_summary(*, kind: str, client: str, destination: str, folio: int | None, reason: str, payments: str | None = None, detail: str | None = None) -> str:
    """The summary of a cancellation (CAN-02, CAN-03: it mentions the payments and only records them, no refund is computed)."""
    what = "la venta" if kind == "sale" else "la cotización (se marca como perdida)"
    lines = [f"Esto entendí: cancelar {what}:", f"• {_where(client, destination, folio)}", f"• Motivo: {reason}"]
    if detail:
        lines.append(f"• Detalle: {_cut(detail, CAPS['notes'])}")
    if payments:
        lines.append(f"• {payments}")
    lines.append("¿La cancelo así?")
    text = "\n".join(lines)
    if len(text) > MAX_SUMMARY_CHARS:
        raise ValueError(f"the summary has {len(text)} characters; the limit is {MAX_SUMMARY_CHARS}")
    return text


def cancel_many_summary(*, rows: list[tuple[str, str, str, int | None, str | None]], reason: str, detail: str | None = None, same_trip: bool = False) -> str:
    """The summary of closing SEVERAL operations with one confirmation (document 50, step 11): one line per operation WITH its reference (two quotes to the same place are told apart only by it),
    the reason once. `rows` are (kind, client, destination, folio, payments note)."""
    kinds = {kind for kind, *_ in rows}
    if kinds == {"quote"}:
        what = f"cerrar las {len(rows)} opciones de este viaje (se marcan como perdidas)" if same_trip else f"cerrar las {len(rows)} cotizaciones (se marcan como perdidas)"
    elif kinds == {"sale"}:
        what = f"cancelar las {len(rows)} ventas"
    else:
        what = f"cerrar {len(rows)} operaciones (las ventas se cancelan, las cotizaciones se marcan como perdidas)"
    lines = [f"Esto entendí: {what}:"]
    for kind, client, destination, folio, payments in rows:
        lines.append(f"• {'Venta' if kind == 'sale' else 'Cotización'}: {_where(client, destination, folio)}" + (f". {payments}" if payments else ""))
    lines.append(f"• Motivo: {reason}")
    if detail:
        lines.append(f"• Detalle: {_cut(detail, CAPS['notes'])}")
    lines.append("¿Las cierro así?")
    text = "\n".join(lines)
    if len(text) > MAX_SUMMARY_CHARS:
        raise ValueError(f"the summary has {len(text)} characters; the limit is {MAX_SUMMARY_CHARS}")
    return text


WEEKDAYS = ("lun", "mar", "mié", "jue", "vie", "sáb", "dom")


def format_moment(moment: datetime) -> str:
    """"vie 9 oct 2026, 9:00": a reminder's moment as the person reads it (no seconds, 24 hours)."""
    return f"{WEEKDAYS[moment.weekday()]} {format_date(moment.date())}, {moment.hour}:{moment.minute:02d}"


def reminder_summary(*, text: str, when: datetime, operation: str | None, moved_from: datetime | None, unlinked_ref: str | None, for_name: str | None = None) -> str:
    """The summary of a new reminder (REC-01: it always says how the WHEN was understood; REC-04: with a sale it says which; REC-07: it says when it moved a time off the night)."""
    lines = [f"Esto entendí del recordatorio para {_cut(for_name, CAPS['name'])}:" if for_name else "Esto entendí del recordatorio:", f"• Qué: {_cut(text, 100)}", f"• Cuándo: {format_moment(when)}"]
    if moved_from:
        lines.append(f"• Pediste las {moved_from.hour}:{moved_from.minute:02d}; no aviso de noche, te aviso a las {when.hour}:{when.minute:02d}")
    if operation:
        lines.append(f"• Venta: {_cut(operation, CAPS['name'])}")
    elif unlinked_ref:
        lines.append(f"• Venta: ninguna (no encontré una sola que se parezca a «{_cut(unlinked_ref, 40)}»)")
    lines.append("¿Lo programo así?")
    text_out = "\n".join(lines)
    if len(text_out) > MAX_SUMMARY_CHARS:
        raise ValueError(f"the summary has {len(text_out)} characters; the limit is {MAX_SUMMARY_CHARS}")
    return text_out


def supplier_delete_summary(*, supplier: str, contact: str | None, contacts: int, operations: int) -> str:
    """The summary of deleting a supplier or one of its contact people (PRV-05): what goes, and what stays (the operations keep the names)."""
    mention = (f"• {operations} operación{'es' if operations != 1 else ''} lo mencionan y conservan su nombre" if operations else "• Ninguna operación lo menciona")
    if contact:
        lines = ["Esto entendí: quitar a una persona de contacto del directorio:", f"• {_cut(contact, CAPS['name'])}, de {_cut(supplier, CAPS['name'])}", mention, "¿La quito así?"]
    else:
        lines = ["Esto entendí: borrar un proveedor del directorio:", f"• {_cut(supplier, CAPS['name'])}"]
        if contacts:
            lines.append(f"• Sus {contacts} contactos dejan de aparecer" if contacts != 1 else "• Su contacto deja de aparecer")
        lines += [mention, "¿Lo borro así?"]
    text = "\n".join(lines)
    if len(text) > MAX_SUMMARY_CHARS:
        raise ValueError(f"the summary has {len(text)} characters; the limit is {MAX_SUMMARY_CHARS}")
    return text


def attach_document_summary(*, kind: str, client: str, destination: str, folio: int | None, document: str, file_name: str) -> str:
    """The summary of saving a file into an operation (document 50, step 8b; Edgar: a document is always saved with a Confirm button): which file, which kind, which operation."""
    what = "la venta" if kind == "sale" else "la cotización"
    text = "\n".join([f"Esto entendí: guardar un archivo en {what}:", f"• {_where(client, destination, folio)}", f"• Archivo: {_cut(file_name, CAPS['name'])}", f"• Tipo: {document}", "¿Lo guardo así?"])
    if len(text) > MAX_SUMMARY_CHARS:
        raise ValueError(f"the summary has {len(text)} characters; the limit is {MAX_SUMMARY_CHARS}")
    return text


def move_client_summary(*, kind: str, client: str, destination: str, folio: int | None, to_client: str, to_operations: int, alone: bool, with_options: list | None = None) -> str:
    """The summary of moving an operation to another existing client: both names and what the other client already has, and when the first one is left with nothing."""
    what = "la venta" if kind == "sale" else "la cotización"
    has = f"tiene {to_operations} operación" + ("" if to_operations == 1 else "es")
    lines = [f"Esto entendí: pasar {what} a otro cliente que ya tienes:", f"• {_where(client, destination, folio)}", f"• Cliente: «{client}» → «{to_client}» ({has})"]
    if with_options:
        lines.append(f"• Pasan también las otras opciones del mismo viaje ({_folios(with_options)}): el viaje se mueve completo.")
    if alone:
        lines.append(f"• «{client}» se queda sin operaciones y se borra.")
    lines.append("¿La paso así?")
    text = "\n".join(lines)
    if len(text) > MAX_SUMMARY_CHARS:
        raise ValueError(f"the summary has {len(text)} characters; the limit is {MAX_SUMMARY_CHARS}")
    return text


def reactivate_summary(*, kind: str, client: str, destination: str, folio: int | None, previous_status: str, reason: str | None) -> str:
    """The summary of a reactivation (CAN-05): what comes back, why it had been closed, and the one thing that does not come back."""
    what = "la venta" if kind == "sale" else "la cotización"
    was = {"cancelled": "cancelada", "lost": "perdida"}.get(previous_status, previous_status)
    lines = [f"Esto entendí: reactivar {what}:", f"• {_where(client, destination, folio)}", f"• Estaba {was}" + (f" por: {reason}" if reason else ""),
             "• Los recordatorios que se apagaron al cancelar no se vuelven a prender.", "¿La reactivo así?"]
    text = "\n".join(lines)
    if len(text) > MAX_SUMMARY_CHARS:
        raise ValueError(f"the summary has {len(text)} characters; the limit is {MAX_SUMMARY_CHARS}")
    return text

