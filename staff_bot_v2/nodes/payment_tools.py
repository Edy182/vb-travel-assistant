# -*- coding: utf-8 -*-
"""Payments, the database half (document 10, requests 9; rules PAG-01 to PAG-09). No model in this file.

**The balance is computed, never stored** (document 10, decision 2): the sale's price minus the sum of `active_payments` (the view that leaves out the corrected ones). A correction
cannot make it drift because there is nothing to keep in step.

**A payment is never edited or deleted** (decision 3; PAG-08): correcting marks the original `corrected` and adds a new row whose `corrects_payment_id` points at it, with history rows
for what changed. Deleting is not done over WhatsApp. The practice: a ledger is append-only and an error is fixed with a new entry (Modern Treasury, "How to scale a ledger": entries are
immutable and a change creates new entries).

**Idempotency** (decision 4): every write carries an `idempotency_key` (the proposal it confirms), unique per franchise in the database. A retry finds the row the first try wrote and
returns it instead of writing another; the practice is Stripe's (the result of the first request is what every retry with the same key gets back). `INSERT ... ON CONFLICT DO NOTHING`
does not return the skipped row (PostgreSQL docs), so the retry reads the row by its key.

**One transaction, one lock** (as in `convert_operation`): the operation's row is locked `FOR UPDATE` while the payment is written, so two payments at the same instant cannot both be
judged against a stale state, and a sale cancelled in between refuses the write.

**Who**: anyone of the franchise may log or correct a payment (decided by Edgar, 2026-09-30; document 10 was silent). The franchise wall is what holds: a sale of another franchise does not exist here.

**The proof of payment** (PAG-04; document 10, decision 5): a file sent with the payment is kept as a PENDING document while the summary waits and is attached to the payment, in the same transaction that writes it, only when the person confirms (`attach_proof`).

Nothing in this file imports `langgraph` or `langchain`.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

import psycopg

from staff_bot_v2.nodes.find_operation import MATCH_THRESHOLD, folio_in, significant_words

MAX_OPTIONS = 5
CENT = Decimal("0.01")
MAX_AMOUNT = Decimal("100000000")


class PaymentConflict(Exception):
    """What was proposed can no longer be written (the sale was cancelled, the payment was already corrected...). The message says why, in the person's words; nothing was written."""


@dataclass(frozen=True)
class OperationMatch:
    id: int
    folio: int | None
    client: str
    destination: str
    type: str
    status: str


@dataclass(frozen=True)
class SaleForPayment:
    id: int
    folio: int | None
    owner_id: int | None
    client: str
    destination: str
    type: str
    status: str
    currency: str
    price: Decimal | None
    paid: Decimal
    version: int

    @property
    def balance(self) -> Decimal:
        return (self.price or Decimal(0)) - self.paid


@dataclass(frozen=True)
class PaymentRow:
    id: int
    amount: Decimal
    currency: str
    original_amount: Decimal | None
    original_currency: str | None
    date: date


@dataclass(frozen=True)
class PaymentWritten:
    payment_id: int
    operation_id: int
    balance: Decimal     # what the sale still owes AFTER this write (negative: a credit in favour of the client)
    already: bool        # a retry: the first try's row is what is returned
    client: str
    destination: str
    currency: str
    before_amount: Decimal | None = None   # a correction: what the payment was


def money(value) -> Decimal:
    return Decimal(value).quantize(CENT)


def find_operations(conn, tenant_id: int, reference: str, *, limit: int = MAX_OPTIONS, text: str = "", only_person: int | None = None) -> list[OperationMatch]:
    """Operations of the franchise (any type, any status: a quote or a cancelled sale is FOUND and then refused with its own reason, PAG-05) whose client or destination has a word like
    EVERY word of `reference` (same similarity and threshold as `find_operation`), active sales first, then the most recently touched. Words that name no one ("la venta de") are not
    required to match, and a reference made only of them finds nothing. **A folio ("folio 3", in the reference or in the message `text`) names ONE operation of the franchise, exactly**: it
    is that one or nothing, never the similar ones (document 36). `only_person`: only that person's operations (document 44)."""
    folio = folio_in(reference) or folio_in(text)
    if folio is not None:
        with conn.cursor() as cur:
            cur.execute("SELECT o.id, o.folio_number, c.name, o.destination, o.type, o.status FROM operations o JOIN clients c ON c.id = o.client_id WHERE o.tenant_id = %s AND o.folio_number = %s "
                        "AND (%s::int IS NULL OR o.vendedor_id = %s)", (tenant_id, folio, only_person, only_person))
            rows = cur.fetchall()
        conn.commit()
        return [OperationMatch(*row) for row in rows]
    reference = significant_words(reference)
    if not reference:
        return []
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT o.id, o.folio_number, c.name, o.destination, o.type, o.status
            FROM operations o JOIN clients c ON c.id = o.client_id
            CROSS JOIN LATERAL (
                SELECT COALESCE(min(best), 0) AS score FROM (
                    SELECT COALESCE((SELECT max(word_similarity(r, w)) FROM unnest(regexp_split_to_array(unaccent(lower(c.name || ' ' || o.destination)), '\\s+')) AS w
                                     WHERE length(w) >= 3), 0) AS best
                    FROM unnest(regexp_split_to_array(unaccent(lower(%(reference)s)), '\\s+')) AS r WHERE length(r) >= 3) per_word
            ) m
            WHERE o.tenant_id = %(tenant)s AND m.score >= %(threshold)s AND (%(only)s::int IS NULL OR o.vendedor_id = %(only)s)
            ORDER BY (o.type = 'sale' AND o.status = 'active') DESC, m.score DESC, o.updated_at DESC, o.id DESC
            LIMIT %(limit)s
            """, {"reference": reference, "tenant": tenant_id, "threshold": MATCH_THRESHOLD, "limit": limit, "only": only_person})
        rows = cur.fetchall()
    conn.commit()
    return [OperationMatch(*row) for row in rows]


def recent_sales(conn, tenant_id: int, *, limit: int = MAX_OPTIONS, only_person: int | None = None) -> list[OperationMatch]:
    """The franchise's active sales, most recently touched first: what the person picks from when they said no name at all."""
    with conn.cursor() as cur:
        cur.execute(
            "SELECT o.id, o.folio_number, c.name, o.destination, o.type, o.status FROM operations o JOIN clients c ON c.id = o.client_id "
            "WHERE o.tenant_id = %s AND o.type = 'sale' AND o.status = 'active' AND (%s::int IS NULL OR o.vendedor_id = %s) ORDER BY o.updated_at DESC, o.id DESC LIMIT %s",
            (tenant_id, only_person, only_person, limit))
        rows = cur.fetchall()
    conn.commit()
    return [OperationMatch(*row) for row in rows]


def recent_operations(conn, tenant_id: int, *, limit: int = MAX_OPTIONS, only_person: int | None = None) -> list[OperationMatch]:
    """The franchise's OPEN operations (sales and quotes), most recently touched first: what the person picks from when a change or a cancellation names nobody."""
    with conn.cursor() as cur:
        cur.execute(
            "SELECT o.id, o.folio_number, c.name, o.destination, o.type, o.status FROM operations o JOIN clients c ON c.id = o.client_id "
            "WHERE o.tenant_id = %s AND o.status = 'active' AND (%s::int IS NULL OR o.vendedor_id = %s) ORDER BY o.updated_at DESC, o.id DESC LIMIT %s",
            (tenant_id, only_person, only_person, limit))
        rows = cur.fetchall()
    conn.commit()
    return [OperationMatch(*row) for row in rows]


def load_sale(conn, tenant_id: int, operation_id: int) -> SaleForPayment | None:
    """The operation with what it has been paid (from `active_payments`), or None if it is not in this franchise."""
    with conn.cursor() as cur:
        cur.execute(
            "SELECT o.id, o.folio_number, o.vendedor_id, c.name, o.destination, o.type, o.status, o.currency, o.sale_price, o.version, "
            "COALESCE((SELECT sum(p.amount) FROM active_payments p WHERE p.operation_id = o.id AND p.tenant_id = o.tenant_id), 0) "
            "FROM operations o JOIN clients c ON c.id = o.client_id WHERE o.id = %s AND o.tenant_id = %s", (operation_id, tenant_id))
        row = cur.fetchone()
    conn.commit()
    if row is None:
        return None
    op_id, folio, owner, client, destination, kind, status, currency, price, version, paid = row
    return SaleForPayment(op_id, folio, owner, client, destination, kind, status, currency, price, Decimal(paid), version)


def active_payments(conn, tenant_id: int, operation_id: int, *, limit: int = 20) -> list[PaymentRow]:
    """The sale's current payments, newest first."""
    with conn.cursor() as cur:
        cur.execute(
            "SELECT id, amount, currency, original_amount, original_currency, date FROM active_payments WHERE tenant_id = %s AND operation_id = %s "
            "ORDER BY date DESC, id DESC LIMIT %s", (tenant_id, operation_id, limit))
        rows = cur.fetchall()
    conn.commit()
    return [PaymentRow(*row) for row in rows]


def find_identical_payment(conn, tenant_id: int, operation_id: int, amount: Decimal, pay_date: date) -> PaymentRow | None:
    """PAG-07: an active payment of the same sale with the same amount on the same day."""
    for payment in active_payments(conn, tenant_id, operation_id):
        if payment.amount == money(amount) and payment.date == pay_date:
            return payment
    return None


def _lock_sale(cur, tenant_id: int, operation_id: int, *, version_read: int | None):
    cur.execute("SELECT o.type, o.status, o.version, o.vendedor_id, o.currency, o.sale_price, c.name, o.destination FROM operations o JOIN clients c ON c.id = o.client_id "
                "WHERE o.id = %s AND o.tenant_id = %s FOR UPDATE OF o", (operation_id, tenant_id))
    row = cur.fetchone()
    if row is None:
        raise PaymentConflict("esa venta ya no existe")
    kind, status, version, _owner, currency, price, client, destination = row
    if kind != "sale" or status != "active":
        raise PaymentConflict("esa venta ya no acepta abonos")
    if version_read is not None and version != version_read:
        raise PaymentConflict("esa venta cambió mientras confirmabas")
    return currency, price, client, destination


def _balance(cur, tenant_id: int, operation_id: int, price) -> Decimal:
    cur.execute("SELECT COALESCE(sum(amount), 0) FROM active_payments WHERE tenant_id = %s AND operation_id = %s", (tenant_id, operation_id))
    return Decimal(price or 0) - Decimal(cur.fetchone()[0])


def _validate_amounts(amount: Decimal, original_amount: Decimal | None) -> None:
    for value in (amount, original_amount):
        if value is not None and not (Decimal(0) < value <= MAX_AMOUNT):
            raise PaymentConflict("el monto del abono no es válido")


def record_payment(conn, tenant_id: int, salesperson_id: int, *, operation_id: int, amount: Decimal, original_amount: Decimal | None = None,
                   original_currency: str | None = None, pay_date: date, idempotency_key: str, version_read: int | None = None, proposal_id: int | None = None,
                   commit: bool = True) -> PaymentWritten:
    """Writes one payment of the sale. `commit=False` leaves the transaction to the caller (the confirmation writes this and marks its proposal executed in ONE transaction)."""
    _validate_amounts(amount, original_amount)
    try:
        with conn.cursor() as cur:
            currency, price, client, destination = _lock_sale(cur, tenant_id, operation_id, version_read=version_read)
            cur.execute("SELECT id FROM payments WHERE tenant_id = %s AND idempotency_key = %s", (tenant_id, idempotency_key))
            same = cur.fetchone()
            if same:  # a retry: the first try's row is the answer
                written = PaymentWritten(same[0], operation_id, _balance(cur, tenant_id, operation_id, price), True, client, destination, currency)
            else:
                cur.execute(
                    "INSERT INTO payments (tenant_id, operation_id, amount, currency, original_amount, original_currency, date, recorded_by, idempotency_key) "
                    "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s) ON CONFLICT (tenant_id, idempotency_key) WHERE idempotency_key IS NOT NULL DO NOTHING RETURNING id",
                    (tenant_id, operation_id, money(amount), currency, None if original_amount is None else money(original_amount), original_currency, pay_date,
                     salesperson_id, idempotency_key))
                row = cur.fetchone()
                if row is None:  # lost a race on the key: the row is there now
                    cur.execute("SELECT id FROM payments WHERE tenant_id = %s AND idempotency_key = %s", (tenant_id, idempotency_key))
                    written = PaymentWritten(cur.fetchone()[0], operation_id, _balance(cur, tenant_id, operation_id, price), True, client, destination, currency)
                else:
                    cur.execute("INSERT INTO history (tenant_id, vendedor_id, entity, entity_id, action, field, after, proposal_id, status) "
                                "VALUES (%s, %s, 'payment', %s, 'created', 'amount', %s, %s, 'ok')", (tenant_id, salesperson_id, row[0], str(money(amount)), proposal_id))
                    written = PaymentWritten(row[0], operation_id, _balance(cur, tenant_id, operation_id, price), False, client, destination, currency)
        if commit:
            conn.commit()
    except Exception:
        conn.rollback()
        raise
    return written


def correct_payment(conn, tenant_id: int, salesperson_id: int, *, payment_id: int, amount: Decimal, original_amount: Decimal | None = None,
                    original_currency: str | None = None, pay_date: date, idempotency_key: str, version_read: int | None = None, proposal_id: int | None = None,
                    commit: bool = True) -> PaymentWritten:
    """PAG-08: the payment is marked `corrected` and a new one is added pointing at it; the history says what changed. Refused if the payment is no longer the current one."""
    _validate_amounts(amount, original_amount)
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT operation_id, amount, date, status FROM payments WHERE id = %s AND tenant_id = %s FOR UPDATE", (payment_id, tenant_id))
            row = cur.fetchone()
            if row is None:
                raise PaymentConflict("ese abono ya no existe")
            operation_id, before_amount, before_date, status = row
            currency, price, client, destination = _lock_sale(cur, tenant_id, operation_id, version_read=version_read)
            cur.execute("SELECT id FROM payments WHERE tenant_id = %s AND idempotency_key = %s", (tenant_id, idempotency_key))
            same = cur.fetchone()
            if same:
                written = PaymentWritten(same[0], operation_id, _balance(cur, tenant_id, operation_id, price), True, client, destination, currency, Decimal(before_amount))
            else:
                if status != "active":
                    raise PaymentConflict("ese abono ya fue corregido")
                cur.execute("UPDATE payments SET status = 'corrected' WHERE id = %s AND tenant_id = %s", (payment_id, tenant_id))
                cur.execute(
                    "INSERT INTO payments (tenant_id, operation_id, amount, currency, original_amount, original_currency, date, corrects_payment_id, recorded_by, idempotency_key) "
                    "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING id",
                    (tenant_id, operation_id, money(amount), currency, None if original_amount is None else money(original_amount), original_currency, pay_date,
                     payment_id, salesperson_id, idempotency_key))
                (new_id,) = cur.fetchone()
                for field, before, after in (("amount", str(before_amount), str(money(amount))), ("date", before_date.isoformat(), pay_date.isoformat())):
                    if before != after:
                        cur.execute("INSERT INTO history (tenant_id, vendedor_id, entity, entity_id, action, field, before, after, proposal_id, status) "
                                    "VALUES (%s, %s, 'payment', %s, 'corrected', %s, %s, %s, %s, 'ok')", (tenant_id, salesperson_id, new_id, field, before, after, proposal_id))
                written = PaymentWritten(new_id, operation_id, _balance(cur, tenant_id, operation_id, price), False, client, destination, currency, Decimal(before_amount))
        if commit:
            conn.commit()
    except Exception:
        conn.rollback()
        raise
    return written


def attach_proof(cur, tenant_id: int, salesperson_id: int, document_id: int, operation_id: int, payment_id: int) -> bool:
    """PAG-04: the pending file becomes the payment's proof, in the caller's transaction. False (and nothing changes) if it is no longer pending (a retry already attached it) or the
    sale already has that same file: the payment never fails because of its proof."""
    cur.execute("SAVEPOINT proof")
    try:
        cur.execute("UPDATE documents SET operation_id = %s, payment_id = %s, status = 'attached', type = 'payment_proof' WHERE id = %s AND tenant_id = %s AND status = 'pending'",
                    (operation_id, payment_id, document_id, tenant_id))
        attached = cur.rowcount == 1
        if attached:
            cur.execute("INSERT INTO history (tenant_id, vendedor_id, entity, entity_id, action, field, after, status) VALUES (%s, %s, 'document', %s, 'attached', 'payment_id', %s, 'ok')",
                        (tenant_id, salesperson_id, document_id, str(payment_id)))
        cur.execute("RELEASE SAVEPOINT proof")
        return attached
    except psycopg.errors.UniqueViolation:  # the same file is already in that sale
        cur.execute("ROLLBACK TO SAVEPOINT proof")
        return False


__all__ = ["CENT", "MAX_OPTIONS", "OperationMatch", "PaymentConflict", "PaymentRow", "PaymentWritten", "SaleForPayment", "active_payments", "attach_proof", "correct_payment",
           "find_identical_payment", "find_operations", "load_sale", "money", "recent_operations", "record_payment", "recent_sales"]
