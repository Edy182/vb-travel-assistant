# -*- coding: utf-8 -*-
"""The commission a wholesaler paid, from the panel (document 52, 2026-10-21). The write is `nodes/commission_tools` (the same rules whoever records it); this module is only what a form needs: the values parsed with
the parser of the panel's edit (`change_tools.parse_value`), the answers in the person's words and who may even LOOK (a person without the commissions switch sees the receipts of their own sales only). The
form is the confirmation: a receipt is written at once, and a mistaken one is voided, never edited.

Nothing in this file imports `langgraph` or `langchain`.
"""
from __future__ import annotations

from datetime import date, datetime
from zoneinfo import ZoneInfo

from staff_bot_v2.nodes.change_tools import parse_value
from staff_bot_v2.nodes.commission_tools import CommissionConflict, receipts_of, record_receipt, void_receipt
from staff_bot_v2.panel_edit import INVALID, EditProblem


def _today(conn, tenant_id: int) -> date:
    with conn.cursor() as cur:
        cur.execute("SELECT zona_horaria FROM tenants WHERE id = %s", (tenant_id,))
        row = cur.fetchone()
    conn.rollback()
    return datetime.now(ZoneInfo(row[0] if row and row[0] else "America/Mexico_City")).date()


def _may_see(conn, tenant_id: int, operation_id: int, person: int | None, sees_commissions: bool) -> bool:
    """The commissions of a sale are seen by whoever registered it and by whoever the owner let see the franchise's commissions (`mask_commissions`)."""
    if sees_commissions:
        return True
    with conn.cursor() as cur:
        cur.execute("SELECT vendedor_id FROM operations WHERE id = %s AND tenant_id = %s", (operation_id, tenant_id))
        row = cur.fetchone()
    conn.rollback()
    return row is not None and row[0] == person


def listing(conn, tenant_id: int, person: int | None, sees_commissions: bool, operation_id: int) -> list[dict]:
    if not _may_see(conn, tenant_id, operation_id, person, sees_commissions):
        raise EditProblem("No encontrado.", 404)
    return receipts_of(conn, tenant_id, operation_id)


def record(conn, tenant_id: int, person: int | None, is_owner: bool, operation_id: int, body: dict) -> dict:
    if not person:
        raise EditProblem("Entra con tu usuario de persona: un cobro siempre lo apunta alguien.", 403)
    today = _today(conn, tenant_id)
    try:
        amount = parse_value("commission", str(body.get("monto") or ""))
        raw_day = str(body.get("fecha") or "").strip()
        received_on = parse_value("operation_date", raw_day) if raw_day else None   # empty is «I do not remember»: it is kept empty, never filled with today
    except ValueError as error:
        raise EditProblem(INVALID.get(str(error), "Ese dato no es válido.").format(label="el dato"), 422) from error
    if amount is None:
        raise EditProblem("Falta cuánto cobraste.", 422, errores={"monto": "Falta el monto."})
    version = body.get("version") if isinstance(body.get("version"), int) and not isinstance(body.get("version"), bool) else None
    try:
        written = record_receipt(conn, tenant_id, person, is_owner, operation_id=operation_id, amount=amount, received_on=received_on, today=today, note=str(body.get("nota") or ""), version_read=version)
    except CommissionConflict as error:
        raise EditProblem(str(error), 409) from error
    return {"id": written.receipt_id, "cobrado": float(written.received), "comision": float(written.expected), "por_cobrar": float(written.expected - written.received)}


def void(conn, tenant_id: int, person: int | None, is_owner: bool, receipt_id: int) -> dict:
    if not person:
        raise EditProblem("Entra con tu usuario de persona: un cobro siempre lo apunta alguien.", 403)
    try:
        written = void_receipt(conn, tenant_id, person, is_owner, receipt_id=receipt_id)
    except CommissionConflict as error:
        raise EditProblem(str(error), 409) from error
    return {"cobrado": float(written.received), "comision": float(written.expected), "por_cobrar": float(written.expected - written.received)}


__all__ = ["listing", "record", "void"]
