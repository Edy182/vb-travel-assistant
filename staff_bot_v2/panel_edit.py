# -*- coding: utf-8 -*-
"""Editing a sale or a quote from the panel, for the franchise's owners (document 08, «From the panel», 2026-10-06, Edgar). No model and NO new rule: the write is the bot's
own (`change_tools.apply_changes` and `reactivate_operation`: the row locked, the version compared, the history of every field, the closed list of editable fields, `refusal`'s checks
again inside the transaction), so the panel and the chat cannot disagree about what a valid change is. What this module adds is only what a form needs:

- the **version the owner was looking at** travels back with the change; if the operation moved meanwhile nothing is written (CMB-09, the same optimistic lock as the chat);
- **money and deadlines ask for confirmation** (CMB-01): the form asks, and the server does not trust the form: a risky change without `confirmado: true` is refused (409);
- a **client's name** that other operations share asks whether it changes in all of them or only in this one (CMB-07): `alcance`;
- the intent is recorded before the write, as in the chat (document 08, decision 3).

Open operations are edited (all the fields of `FIELDS` but the closure reason); a closed one is only REACTIVATED, by an owner, with confirmation (CAN-05). The closure reason is still corrected
over WhatsApp. Declared deviation: the history does not say the change came from the panel (the table has no source column).

Nothing in this file imports `langgraph` or `langchain`.
"""
from __future__ import annotations

import re
from decimal import Decimal

from staff_bot_v2.contracts import ClosureReason
from staff_bot_v2.nodes.change_tools import (FIELDS, Change, ChangeConflict, OperationForChange, apply_changes, cancel_operation, is_risky, load_operation, parse_value, reactivate_operation,
                                             record_cancel_intent, record_intent, refusal)
from staff_bot_v2.operation_data import pesos_only
from staff_bot_v2.wording import closed_word

EDITABLE = tuple(key for key in FIELDS if key != "closure_reason")   # the closure reason is corrected over WhatsApp (CMB-06); the panel edits what is open

INVALID = {
    "name_needs_last_name": "El nombre del cliente debe llevar nombre y apellido.",
    "phone_invalid": "Ese teléfono no parece completo: escríbelo con lada.",
    "amount_invalid": "No se pudo leer {label}: revisa que sea un monto.",
    "date_invalid": "No se pudo leer {label}: revisa que sea una fecha.",
    "currency_unknown": "Solo se manejan pesos (MXN), dólares (USD) y euros (EUR).",
    "count_invalid": "No se pudo leer {label}: escribe un número entero.",
}


class EditProblem(Exception):
    """What the panel is told: a message in the person's words, the HTTP status and, sometimes, a flag the form reacts to (`necesita_confirmacion`, `necesita_alcance`)."""

    def __init__(self, message: str, status: int = 400, **extra):
        super().__init__(message)
        self.status, self.extra = status, extra


def _sentence(text: str) -> str:
    return text[:1].upper() + text[1:]


def _plain(value) -> str:
    """What the form shows: dates as ISO, amounts without trailing zeros, empty as an empty string."""
    if value is None:
        return ""
    if isinstance(value, Decimal):
        text = format(value, "f")
        return text.rstrip("0").rstrip(".") if "." in text else text
    return value.isoformat() if hasattr(value, "isoformat") else str(value)


def _form_label(label: str) -> str:
    """«el nombre del cliente» -> «Nombre del cliente»: the fields are named with their article for a sentence; a form names them bare."""
    return _sentence(re.sub(r"^(el|la|los|las) ", "", label))


def _label_of(operation: OperationForChange, key: str) -> str:
    """The date of the operation is the day the sale was closed or the quote was made: the form says which (it said «Fecha de la operación», which says neither)."""
    if key == "operation_date":
        return "Fecha de venta" if operation.type == "sale" else "Fecha de la cotización"
    return _form_label(FIELDS[key].label)


def _fields_of(operation: OperationForChange) -> list[str]:
    """What the form offers for THIS operation: the currency only in a sale and only when the bot handles more than pesos."""
    if not operation.open:
        return []
    return [key for key in EDITABLE if not (key == "currency" and (operation.type != "sale" or pesos_only()))]


def edit_view(operation: OperationForChange) -> dict:
    return {
        "id": operation.id, "folio": operation.folio, "tipo": operation.type, "estatus": operation.status, "version": operation.version, "editable": operation.open,
        "otras_ventas_del_cliente": operation.other_operations,
        "valores": {key: _plain(operation.values.get(key)) for key in EDITABLE},
        "campos": [{"clave": key, "etiqueta": _label_of(operation, key), "tipo": FIELDS[key].kind, "riesgoso": FIELDS[key].risky, "obligatorio": operation.type in FIELDS[key].required_in}
                   for key in _fields_of(operation)],
        "motivos": [reason.value for reason in ClosureReason],      # what an open operation can be closed with (the list the bot shows)
    }


def _version_of(body: dict, operation: OperationForChange) -> int:
    version = body.get("version")
    if not isinstance(version, int) or isinstance(version, bool):
        raise EditProblem("Falta la versión de la operación que estabas viendo: ábrela de nuevo.")
    if version != operation.version:
        raise EditProblem("Esa operación cambió mientras la editabas. Ábrela de nuevo para ver los datos actuales.", 409)
    return version


def _parse(raw: object, operation: OperationForChange) -> list[Change]:
    if not isinstance(raw, dict) or not raw:
        raise EditProblem("No hay nada que cambiar.")
    offered = set(_fields_of(operation))
    changes = []
    for key, value in raw.items():
        if key not in offered:
            raise EditProblem("Ese dato no se edita desde aquí.")
        if value is not None and (isinstance(value, bool) or not isinstance(value, (str, int, float))):
            raise EditProblem("Dato no válido.")
        spec = FIELDS[key]
        try:
            parsed = parse_value(key, None if value is None else str(value))
        except ValueError as error:
            raise EditProblem(INVALID.get(str(error), "Ese dato no es válido.").format(label=spec.label)) from None
        if parsed is None and operation.type in spec.required_in:
            raise EditProblem(f"{_form_label(spec.label)} es obligatorio y no se puede dejar vacío.")
        changes.append(Change(key, parsed))
    return changes


def edit_operation(conn, tenant_id: int, person_id: int | None, operation_id: int, body: dict) -> dict:
    """The owner's changes to an OPEN operation, written the way the chat writes them. `person_id` is who is signed in (None for a franchise's own door: the history then has no person)."""
    operation = load_operation(conn, tenant_id, operation_id)
    if operation is None:
        raise EditProblem("No encontrado.", 404)
    if not operation.open:
        raise EditProblem(f"Esa operación está {closed_word(operation.type)} y ya no se edita. Para cambiarla, primero reactívala.", 409)
    version = _version_of(body, operation)
    changes = [change for change in _parse(body.get("cambios"), operation) if operation.values.get(change.field) != change.value]
    if not changes:
        raise EditProblem("No hay nada que cambiar: esos datos ya estaban así.", 409)   # nothing is recorded, nothing asks for confirmation
    scope = body.get("alcance")
    if scope not in (None, "operation", "client"):
        raise EditProblem("Dato no válido.")
    if any(change.field == "client_name" for change in changes) and operation.other_operations and scope is None:
        raise EditProblem("Ese cliente tiene otras ventas: indica si el nombre cambia en todas o solo en esta.", necesita_alcance=True)
    why = refusal(operation, changes, salesperson_id=person_id, is_owner=True)
    if why:
        raise EditProblem(_sentence(why))
    if is_risky(operation, changes) and body.get("confirmado") is not True:
        raise EditProblem("Este cambio toca dinero o una fecha límite: hay que confirmarlo.", 409, necesita_confirmacion=True)
    record_intent(conn, tenant_id, person_id, operation_id, changes)
    try:
        apply_changes(conn, tenant_id, person_id, True, operation_id=operation_id, changes=changes, scope=scope, version_read=version)
    except ChangeConflict as conflict:
        raise EditProblem(_sentence(str(conflict)), 409) from None
    return edit_view(load_operation(conn, tenant_id, operation_id))


def reactivate(conn, tenant_id: int, person_id: int | None, operation_id: int, body: dict) -> dict:
    """The owner brings a cancelled sale or a lost quote back to active (CAN-05). The closure reason is cleared; what cancelling turned off (reminders, followups) is NOT turned back on."""
    operation = load_operation(conn, tenant_id, operation_id)
    if operation is None:
        raise EditProblem("No encontrado.", 404)
    if operation.open:
        raise EditProblem("Esa operación ya está activa.", 409)
    version = _version_of(body, operation)
    if body.get("confirmado") is not True:
        raise EditProblem("Reactivar una operación hay que confirmarlo.", 409, necesita_confirmacion=True)
    try:
        reactivate_operation(conn, tenant_id, person_id, True, operation_id=operation_id, version_read=version)
    except ChangeConflict as conflict:
        raise EditProblem(_sentence(str(conflict)), 409) from None
    return edit_view(load_operation(conn, tenant_id, operation_id))


MAX_DETAIL = 200


def close(conn, tenant_id: int, person_id: int | None, operation_id: int, body: dict) -> dict:
    """The owner closes an OPEN operation: a sale becomes cancelled, a quote lost, with a reason from the same closed list the bot asks (CAN-01); reminders and followups of it are turned off and its documents stay (CAN-06).
    The same write as the chat (`change_tools.cancel_operation`), with its intent recorded first and the version the owner was looking at. Always confirmed: a closed operation leaves the figures of the month."""
    operation = load_operation(conn, tenant_id, operation_id)
    if operation is None:
        raise EditProblem("No encontrado.", 404)
    if not operation.open:
        raise EditProblem(f"Esa operación ya está {closed_word(operation.type)}.", 409)
    version = _version_of(body, operation)
    reason = body.get("motivo")
    if reason not in {r.value for r in ClosureReason}:
        raise EditProblem("Elige un motivo de la lista.")
    detail = body.get("detalle")
    if detail is not None and (not isinstance(detail, str) or len(detail) > MAX_DETAIL):
        raise EditProblem(f"El detalle puede tener hasta {MAX_DETAIL} caracteres.")
    if body.get("confirmado") is not True:
        raise EditProblem("Cerrar una operación hay que confirmarlo.", 409, necesita_confirmacion=True)
    record_cancel_intent(conn, tenant_id, person_id, operation_id, reason)
    try:
        cancel_operation(conn, tenant_id, person_id, True, operation_id=operation_id, reason=reason, detail=" ".join((detail or "").split()) or None, version_read=version)
    except ChangeConflict as conflict:
        raise EditProblem(_sentence(str(conflict)), 409) from None
    return edit_view(load_operation(conn, tenant_id, operation_id))

def set_client_phone(conn, tenant_id: int, person_id: int | None, is_owner: bool, operation_id: int, body: dict) -> dict:
    """The client's phone of an OPEN operation, by whoever may change that operation: the salesperson who registered it or an owner (CMB-05, the chat's own rule, `refusal`). The rest of the edit form stays
    owners-only because it holds money and deadlines; a phone is the least risky field and the one the person who knows the client has (the follow-up's WhatsApp button needs it). Declared deviation from
    document 08 («From the panel»: owners edit): decided by Edgar (2026-10-19). The write is the chat's own (`apply_changes`: E.164, history, the franchise's unique phone), and it needs no confirmation (the field is not risky).
    `person_id` None is a franchise's own door, which is an owner."""
    if person_id is None and not is_owner:
        raise EditProblem("Entra con tu usuario de persona para cambiar un dato.", 403)
    operation = load_operation(conn, tenant_id, operation_id)
    if operation is None:
        raise EditProblem("No encontrado.", 404)
    if not operation.open:
        raise EditProblem(f"Esa operación está {closed_word(operation.type)} y ya no se edita.", 409)
    raw = body.get("telefono")
    if not isinstance(raw, str) or not raw.strip():
        raise EditProblem("Escribe el teléfono del cliente.")
    changes = [change for change in _parse({"client_phone": raw}, operation) if operation.values.get(change.field) != change.value]
    if not changes:
        raise EditProblem("Ese teléfono ya estaba guardado.", 409)
    why = refusal(operation, changes, salesperson_id=person_id, is_owner=is_owner)
    if why:
        raise EditProblem(_sentence(why), 403)
    record_intent(conn, tenant_id, person_id, operation_id, changes)
    try:
        apply_changes(conn, tenant_id, person_id, is_owner, operation_id=operation_id, changes=changes, version_read=operation.version)
    except ChangeConflict as conflict:
        raise EditProblem(_sentence(str(conflict)), 409) from None
    return {"operacion_id": operation_id, "cliente_telefono": load_operation(conn, tenant_id, operation_id).values.get("client_phone")}
