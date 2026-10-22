# -*- coding: utf-8 -*-
"""The commission a wholesaler already paid the agency, per sale (document 52, 2026-10-21, Edgar: «por operación»).

A sale carries the commission it is EXPECTED to bring (`operations.commission`). What the wholesaler has actually paid is a separate fact, recorded here: `commission_receipts`, append-only like the payments of a sale
(never edited: a mistaken receipt is VOIDED and a right one is recorded), summed through `active_commission_receipts` so nothing counts a voided one. The commission still to collect is the expected one minus the
received ones; it is computed, never stored (the same decision as the balance of a sale, document 19, decision 6).

The same guarantees as every write of the bot: the sale is locked, the version the person saw is compared when it travels, each person records the commissions of THEIR sales and the franchise owner of any
(`change_tools.can_change`), the history says who recorded what, and a retry with the same key is the same receipt. Rules: only an ACTIVE SALE has a commission to collect; the received total never goes over the
commission (a wholesaler that paid more means the commission recorded was wrong: correct it first); the date is not in the future.

Nothing here imports `langgraph` or `langchain`.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from staff_bot_v2.nodes.change_tools import can_change
from staff_bot_v2.nodes.payment_tools import MAX_AMOUNT, money


class CommissionConflict(Exception):
    """What was asked can no longer be written (the sale was cancelled, the commission is already collected...). The message says why, in the person's words."""


@dataclass(frozen=True)
class ReceiptWritten:
    receipt_id: int
    operation_id: int
    received: Decimal      # the total received for this sale AFTER the write
    expected: Decimal      # the commission the sale was expected to bring
    client: str
    destination: str
    currency: str
    already: bool = False  # a retry: the first try's row is what is returned


def _lock_sale(cur, tenant_id: int, operation_id: int, salesperson_id: int, is_owner: bool, version_read: int | None):
    cur.execute(
        "SELECT o.type, o.status, o.version, o.vendedor_id, COALESCE(o.commission_currency, o.currency), o.commission, c.name, o.destination "
        "FROM operations o JOIN clients c ON c.id = o.client_id AND c.tenant_id = o.tenant_id WHERE o.id = %s AND o.tenant_id = %s FOR UPDATE OF o", (operation_id, tenant_id))
    row = cur.fetchone()
    if row is None:
        raise CommissionConflict("esa venta ya no existe")
    kind, status, version, owner, currency, commission, client, destination = row
    if not can_change(owner, salesperson_id=salesperson_id, is_owner=is_owner):
        raise CommissionConflict("la comisión de una venta la apunta quien la registró o el dueño de la franquicia")
    if kind != "sale" or status != "active":
        raise CommissionConflict("solo una venta abierta tiene comisión por cobrar")
    if commission is None:
        raise CommissionConflict("esa venta no tiene comisión registrada: ponla primero")
    if version_read is not None and version != version_read:
        raise CommissionConflict("esa venta cambió mientras la mirabas")
    return currency, Decimal(commission), client, destination


def _received(cur, tenant_id: int, operation_id: int) -> Decimal:
    cur.execute("SELECT COALESCE(sum(amount), 0) FROM active_commission_receipts WHERE tenant_id = %s AND operation_id = %s", (tenant_id, operation_id))
    return Decimal(cur.fetchone()[0])


def record_receipt(conn, tenant_id: int, salesperson_id: int, is_owner: bool, *, operation_id: int, amount: Decimal, received_on: date | None, today: date, note: str = "",
                   idempotency_key: str | None = None, version_read: int | None = None, commit: bool = True) -> ReceiptWritten:
    if not (Decimal(0) < amount <= MAX_AMOUNT):
        raise CommissionConflict("el monto cobrado no es válido")
    if received_on is not None and received_on > today:   # no day at all is allowed (the person does not remember it); a future one is not
        raise CommissionConflict("la fecha de cobro no puede ser futura")
    try:
        with conn.cursor() as cur:
            currency, commission, client, destination = _lock_sale(cur, tenant_id, operation_id, salesperson_id, is_owner, version_read)
            if idempotency_key:
                cur.execute("SELECT id FROM commission_receipts WHERE tenant_id = %s AND idempotency_key = %s", (tenant_id, idempotency_key))
                same = cur.fetchone()
                if same:
                    written = ReceiptWritten(same[0], operation_id, _received(cur, tenant_id, operation_id), commission, client, destination, currency, True)
                    if commit:
                        conn.commit()
                    return written
            received = _received(cur, tenant_id, operation_id)
            if received + money(amount) > commission:
                left = commission - received
                raise CommissionConflict(f"con eso se cobraría más que la comisión de la venta: faltan por cobrar {money(left)} de {money(commission)}. Si el mayorista pagó más, corrige primero la comisión de la venta")
            cur.execute("INSERT INTO commission_receipts (tenant_id, operation_id, amount, currency, received_on, note, recorded_by, idempotency_key) VALUES (%s, %s, %s, %s, %s, %s, %s, %s) RETURNING id",
                        (tenant_id, operation_id, money(amount), currency, received_on, (note or "")[:300], salesperson_id, idempotency_key))
            (receipt_id,) = cur.fetchone()
            cur.execute("INSERT INTO history (tenant_id, vendedor_id, entity, entity_id, action, field, after, status) VALUES (%s, %s, 'operation', %s, 'commission_received', 'commission_received', %s, 'ok')",
                        (tenant_id, salesperson_id, operation_id, str(money(amount))))
            written = ReceiptWritten(receipt_id, operation_id, received + money(amount), commission, client, destination, currency)
        if commit:
            conn.commit()
    except Exception:
        conn.rollback()
        raise
    return written


def void_receipt(conn, tenant_id: int, salesperson_id: int, is_owner: bool, *, receipt_id: int, commit: bool = True) -> ReceiptWritten:
    """A mistaken receipt is voided (the row stays, out of every sum) and the history says it; the right amount is recorded again with `record_receipt`."""
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT operation_id, amount, status FROM commission_receipts WHERE id = %s AND tenant_id = %s FOR UPDATE", (receipt_id, tenant_id))
            row = cur.fetchone()
            if row is None:
                raise CommissionConflict("ese cobro ya no existe")
            operation_id, amount, status = row
            if status != "active":
                raise CommissionConflict("ese cobro ya estaba anulado")
            currency, commission, client, destination = _lock_sale_any(cur, tenant_id, operation_id, salesperson_id, is_owner)
            cur.execute("UPDATE commission_receipts SET status = 'voided', voided_at = now() WHERE id = %s AND tenant_id = %s", (receipt_id, tenant_id))
            cur.execute("INSERT INTO history (tenant_id, vendedor_id, entity, entity_id, action, field, before, status) VALUES (%s, %s, 'operation', %s, 'commission_receipt_voided', 'commission_received', %s, 'ok')",
                        (tenant_id, salesperson_id, operation_id, str(money(amount))))
            written = ReceiptWritten(receipt_id, operation_id, _received(cur, tenant_id, operation_id), commission or Decimal(0), client, destination, currency)
        if commit:
            conn.commit()
    except Exception:
        conn.rollback()
        raise
    return written


def _lock_sale_any(cur, tenant_id: int, operation_id: int, salesperson_id: int, is_owner: bool):
    """Voiding a receipt is allowed whatever the sale's state is now (a sale cancelled after the wholesaler paid still needs its mistaken receipt corrected): only the ownership is checked."""
    cur.execute("SELECT o.vendedor_id, COALESCE(o.commission_currency, o.currency), o.commission, c.name, o.destination FROM operations o JOIN clients c ON c.id = o.client_id AND c.tenant_id = o.tenant_id "
                "WHERE o.id = %s AND o.tenant_id = %s FOR UPDATE OF o", (operation_id, tenant_id))
    owner, currency, commission, client, destination = cur.fetchone()
    if not can_change(owner, salesperson_id=salesperson_id, is_owner=is_owner):
        raise CommissionConflict("la comisión de una venta la apunta quien la registró o el dueño de la franquicia")
    return currency, None if commission is None else Decimal(commission), client, destination


def receipts_of(conn, tenant_id: int, operation_id: int) -> list[dict]:
    """The active receipts of a sale, oldest first, for the drawer."""
    with conn.cursor() as cur:
        cur.execute("SELECT id, amount, currency, received_on, note FROM active_commission_receipts WHERE tenant_id = %s AND operation_id = %s ORDER BY received_on NULLS LAST, id", (tenant_id, operation_id))
        rows = cur.fetchall()
    conn.rollback()
    return [{"id": r[0], "monto": float(r[1]), "moneda": r[2], "fecha": r[3].isoformat() if r[3] else None, "nota": r[4] or ""} for r in rows]


__all__ = ["CommissionConflict", "ReceiptWritten", "receipts_of", "record_receipt", "void_receipt"]
