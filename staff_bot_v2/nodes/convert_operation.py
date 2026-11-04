# -*- coding: utf-8 -*-
"""Converting a quote into a sale, the database half (document 06 node `convert_to_sale`, rules CNV-01 to CNV-03 and REG-02; documents 02 and 19). No model.

**The same record changes type** (CNV-01): one `UPDATE` of the quote's row. The folio, the documents, the passengers, the client, `quoted_price` and `quote_date` stay where they are; the
sale is what is WRITTEN: `sale_price`, `sale_date` (the booking date, which drives the reports: CNV-03 "stored when it was a quote and when it became a sale"), the commission, the
currency, the supplier and the payment deadline. Since `type` is now `'sale'` it stops counting as an open quote, which is what a conversion rate measures.

**Concurrency** (document 14, decision 5). Between the summary and the tap the quote can change or be converted by someone else. Two guards, as the practice has them: the row is locked for
the rest of the transaction (`FOR UPDATE`, [PostgreSQL explicit locking]) and the version the summary was built on must still be the row's (Fowler's Optimistic Offline Lock: a business
transaction spans several system transactions, so a version stamp is compared on write and the write is refused if it moved). Either refusal is a `ConversionConflict`: nothing is written.

**What converting asks** (CNV-02): `load_quote` hands over the quote as the data of a SALE, so `operation_data.missing` says what the sale still lacks, and only that is asked. The currency is
ALWAYS asked unless the message states it: a quote's currency column defaults to MXN, so a stored "MXN" cannot be told from one the person said.

**Who** (the rule of documents 02 and 08 for changing things): the salesperson who owns the quote, or the franchise owner. Finding a quote that is someone else's is reported apart, never
silently skipped.

Nothing in this file imports `langgraph` or `langchain`.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from staff_bot_v2.nodes.find_operation import MATCH_THRESHOLD, folio_in, significant_words
from staff_bot_v2.nodes.write_operation import NotReadyError, find_or_create_supplier
from staff_bot_v2.operation_data import Kind, OperationData, clean_name, closed_history, missing, problems

MAX_QUOTES_OFFERED = 5


class ConversionConflict(Exception):
    """The quote is no longer what the summary said (converted, lost, changed). The message says why; nothing was written."""


@dataclass(frozen=True)
class QuoteMatch:
    id: int
    client: str
    destination: str
    owner_id: int | None
    owner_name: str | None
    folio_number: int | None = None   # what tells apart two open quotes of the same client and place (options of one trip): the question «¿cuál convierto?» shows it
    supplier_name: str = ""


@dataclass(frozen=True)
class QuoteToConvert:
    id: int
    folio_number: int | None
    owner_id: int | None
    version: int
    data: OperationData             # the quote as the data of a SALE: what the sale still lacks is `missing(data)`
    snapshot: dict                  # what the conversion will change, as it is now (goes to the proposal's `before` and to the history)


@dataclass(frozen=True)
class ConvertedOperation:
    operation_id: int
    folio_number: int | None
    client: str
    destination: str


def can_convert(owner_id: int | None, *, salesperson_id: int, is_owner: bool) -> bool:
    return is_owner or owner_id == salesperson_id


def find_convertible_quotes(conn, tenant_id: int, reference: str, *, limit: int = MAX_QUOTES_OFFERED, text: str = "", only_person: int | None = None) -> list[QuoteMatch]:
    """The ACTIVE quotes of the franchise whose client or destination has a word like EVERY word of `reference` (same similarity and threshold as `find_operation`), best first.
    Every word, not one: "Marisol Ortega" must not pick Marisol Ruiz's quote, because here the quote changes type. No filling up with "the most recent" either: a conversion must be
    about a quote the person named. Words that name no one ("la cotización de") are not required to match, and a reference made only of them finds nothing. **A folio ("folio 3", in the
    reference or in the message `text`) names ONE quote of the franchise, exactly**: that open quote or nothing (a folio that is already a sale or lost is not offered; document 36).
    `only_person`: only that person's quotes (document 44)."""
    folio = folio_in(reference) or folio_in(text)
    if folio is not None:
        with conn.cursor() as cur:
            cur.execute("SELECT o.id, c.name, o.destination, o.vendedor_id, v.nombre, o.folio_number, COALESCE(o.supplier_name, '') FROM operations o JOIN clients c ON c.id = o.client_id LEFT JOIN vendedores v ON v.id = o.vendedor_id "
                        "WHERE o.tenant_id = %s AND o.folio_number = %s AND o.type = 'quote' AND o.status = 'active' AND (%s::int IS NULL OR o.vendedor_id = %s)",
                        (tenant_id, folio, only_person, only_person))
            rows = cur.fetchall()
        conn.commit()
        return [QuoteMatch(*row) for row in rows]
    reference = significant_words(reference)
    if not reference:
        return []
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT o.id, c.name, o.destination, o.vendedor_id, v.nombre, o.folio_number, COALESCE(o.supplier_name, '')
            FROM operations o
            JOIN clients c ON c.id = o.client_id
            LEFT JOIN vendedores v ON v.id = o.vendedor_id
            CROSS JOIN LATERAL (
                SELECT COALESCE(min(best), 0) AS score
                FROM (
                    SELECT COALESCE((SELECT max(word_similarity(r, w))
                                     FROM unnest(regexp_split_to_array(unaccent(lower(c.name || ' ' || o.destination)), '\\s+')) AS w
                                     WHERE length(w) >= 3), 0) AS best
                    FROM unnest(regexp_split_to_array(unaccent(lower(%(reference)s)), '\\s+')) AS r
                    WHERE length(r) >= 3
                ) per_word
            ) m
            WHERE o.tenant_id = %(tenant)s AND o.type = 'quote' AND o.status = 'active' AND m.score >= %(threshold)s AND (%(only)s::int IS NULL OR o.vendedor_id = %(only)s)
            ORDER BY m.score DESC, o.updated_at DESC, o.id DESC
            LIMIT %(limit)s
            """, {"reference": reference, "tenant": tenant_id, "threshold": MATCH_THRESHOLD, "limit": limit, "only": only_person})
        rows = cur.fetchall()
    conn.commit()
    return [QuoteMatch(*row) for row in rows]


def load_quote(conn, tenant_id: int, operation_id: int, *, include_lost: bool = False) -> QuoteToConvert | None:
    """The quote as the data of a sale, or None if it is not an ACTIVE quote of this franchise (another franchise's, already a sale, lost). With `include_lost`, a LOST quote too (its conversion reactivates it)."""
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT o.id, o.folio_number, o.vendedor_id, o.version, c.name, c.phone_e164, o.destination, o.departure_city, o.hotel, o.hotel_category,
                   o.departure_date, o.return_date, o.payment_due_date, o.adults, o.children, o.children_ages, o.quoted_price, o.commission,
                   o.supplier_id, o.supplier_name, o.booking_number, o.notes, o.currency, o.commission_currency, o.quote_date, o.status, o.closure_reason
            FROM operations o JOIN clients c ON c.id = o.client_id
            WHERE o.id = %s AND o.tenant_id = %s AND o.type = 'quote' AND (o.status = 'active' OR (%s AND o.status = 'lost'))
            """, (operation_id, tenant_id, include_lost))
        row = cur.fetchone()
    conn.commit()
    if row is None:
        return None
    (op_id, folio, owner, version, client, phone, destination, city, hotel, category, departure, return_date, due, adults, children, ages, quoted, commission,
     supplier_id, supplier_name, booking, notes, currency, commission_currency, quote_date, status, closure_reason) = row
    data = OperationData(
        kind=Kind.SALE, primary_passenger=client, client_phone=phone, destination=destination, departure_date=departure, return_date=return_date,
        price=quoted, currency=None,  # asked: the stored currency cannot be told from the column's default
        commission=commission, commission_currency=commission_currency, supplier_id=supplier_id, supplier_name=supplier_name or None, payment_due_date=due, adults=adults or None, children=children or None,
        children_ages=tuple(ages or ()), hotel=hotel or None, hotel_category=category or None, departure_city=city or None, booking_number=booking or None, notes=notes or None)
    snapshot = {"operation_id": op_id, "type": "quote", "quoted_price": None if quoted is None else str(quoted), "currency": currency, "quote_date": None if quote_date is None else quote_date.isoformat(),
                "commission": None if commission is None else str(commission), "supplier_id": supplier_id,
                "payment_due_date": due.isoformat() if due else None, "status": status, "closure_reason": closure_reason,
                "destination": destination, "departure_date": departure.isoformat() if departure else None, "return_date": return_date.isoformat() if return_date else None}
    return QuoteToConvert(op_id, folio, owner, version, data, snapshot)


def convert_quote(conn, tenant_id: int, salesperson_id: int, is_owner: bool, data: OperationData, *, operation_id: int, version_read: int, today: date,
                  proposal_id: int | None = None, commit: bool = True, reactivate: bool = False) -> ConvertedOperation:
    """Writes the conversion. `commit=False` leaves the transaction to the caller (the confirmation writes this and marks its proposal executed in ONE transaction).
    `reactivate`: the quote is LOST and the person said the sale is that quote coming back (Adriana, 2026-11-01): only the franchise's owner reactivates (CAN-05), the closure is cleared, and the sale takes the destination
    and the dates the person just gave (the quote's were the old trip's)."""
    absent, wrong = missing(data, today), problems(data, today)
    if data.kind != Kind.SALE or absent or wrong:
        raise NotReadyError(f"not ready to convert: missing {[f.value for f in absent]}, problems {[p.code for p in wrong]}")
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT o.type, o.status, o.version, o.vendedor_id, o.folio_number, o.quoted_price, c.name, o.destination, o.closure_reason, o.departure_date, o.return_date "
                "FROM operations o JOIN clients c ON c.id = o.client_id WHERE o.id = %s AND o.tenant_id = %s FOR UPDATE", (operation_id, tenant_id))
            row = cur.fetchone()
            if row is None:
                raise NotReadyError(f"operation {operation_id} does not exist in this franchise")
            kind, status, version, owner, folio, quoted, client, destination, closure, old_departure, old_return = row
            if kind != "quote" or not (status == "active" or (reactivate and status == "lost")):
                raise ConversionConflict("esa cotización ya no está abierta")
            if status == "lost" and not is_owner:
                raise NotReadyError("reactivar una cotización perdida lo hace el dueño de la franquicia")
            if not can_convert(owner, salesperson_id=salesperson_id, is_owner=is_owner):
                raise NotReadyError("only the owner of the quote or the franchise owner may convert it")
            if version != version_read:
                raise ConversionConflict("esa cotización cambió mientras confirmabas")
            supplier_id = data.supplier_id
            if supplier_id is not None:
                cur.execute("SELECT 1 FROM suppliers WHERE id = %s AND tenant_id = %s AND deleted_at IS NULL", (supplier_id, tenant_id))
                if cur.fetchone() is None:
                    raise ConversionConflict("el proveedor ya no está en tu directorio")
            elif clean_name(data.supplier_name) or not (closed_history(data, today) and "supplier" in data.unknown_fields):   # a quote may keep just the supplier's name; a sale needs the entry (the table's CHECK), so it is added in this same transaction
                supplier_id = find_or_create_supplier(cur, tenant_id, salesperson_id, data.supplier_name, proposal_id)
            cur.execute(
                "UPDATE operations SET type = 'sale', sale_price = %s, sale_date = %s, commission = %s, commission_currency = %s, currency = %s, supplier_id = %s, supplier_name = %s, "
                "payment_due_date = %s, booking_number = COALESCE(NULLIF(%s, ''), booking_number), sale_date_precision = %s, settled_on_registration = %s, "
                "status = 'active', closure_reason = NULL, closure_detail = '', version = version + 1, updated_at = now() "
                "WHERE id = %s AND tenant_id = %s AND version = %s",
                (data.price, data.operation_date or today, data.commission, data.commission_currency, data.currency or "MXN", supplier_id, data.supplier_name or "", data.payment_due_date,
                 data.booking_number or "", "month" if data.operation_date and data.operation_date_precision == "month" else "day",
                 bool(data.paid_in_full) and (data.commission is None or supplier_id is None or data.payment_due_date is None), operation_id, tenant_id, version_read))
            if cur.rowcount != 1:  # cannot happen under the lock; if it ever does it is a refusal, not a silent no-op
                raise ConversionConflict("esa cotización cambió mientras confirmabas")
            if status == "lost":   # the sale is the lost quote coming back: its new trip replaces the old one's (the person said so), and the history says the quote was reactivated
                for field, before, after in (("status", "lost", "active"), ("closure_reason", closure, None)):
                    cur.execute("INSERT INTO history (tenant_id, vendedor_id, entity, entity_id, action, field, before, after, proposal_id, status) VALUES (%s, %s, 'operation', %s, 'reactivated', %s, %s, %s, %s, 'ok')",
                                (tenant_id, salesperson_id, operation_id, field, before, after, proposal_id))
                cur.execute("UPDATE operations SET destination = COALESCE(NULLIF(%s, ''), destination), departure_date = COALESCE(%s, departure_date), return_date = COALESCE(%s, return_date) WHERE id = %s AND tenant_id = %s",
                            (data.destination or "", data.departure_date, data.return_date, operation_id, tenant_id))
                for field, before, after in (("destination", destination, data.destination), ("departure_date", old_departure, data.departure_date), ("return_date", old_return, data.return_date)):
                    if after is not None and str(before) != str(after):
                        cur.execute("INSERT INTO history (tenant_id, vendedor_id, entity, entity_id, action, field, before, after, proposal_id, status) VALUES (%s, %s, 'operation', %s, 'converted', %s, %s, %s, %s, 'ok')",
                                    (tenant_id, salesperson_id, operation_id, field, None if before is None else str(before), str(after), proposal_id))
            for field, before, after in (("type", "quote", "sale"), ("sale_price", None if quoted is None else str(quoted), str(data.price))):
                cur.execute(
                    "INSERT INTO history (tenant_id, vendedor_id, entity, entity_id, action, field, before, after, proposal_id, status) "
                    "VALUES (%s, %s, 'operation', %s, 'converted', %s, %s, %s, %s, 'ok')", (tenant_id, salesperson_id, operation_id, field, before, after, proposal_id))
        if commit:
            conn.commit()
    except Exception:
        conn.rollback()
        raise
    return ConvertedOperation(operation_id, folio, client, destination)


__all__ = ["ConversionConflict", "ConvertedOperation", "QuoteMatch", "QuoteToConvert", "can_convert", "convert_quote", "find_convertible_quotes", "load_quote"]
