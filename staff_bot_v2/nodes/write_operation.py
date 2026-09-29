# -*- coding: utf-8 -*-
"""The database half of registering (document 06): find or create the client, notice a repeated operation, and write the
quote or sale. No model. Rules REG-01/02 (only complete data is written), REG-07 (repeat notice), CNV-01 in the write side.

- `find_or_create_client`: by phone if the material gives one (the database's unique key on (franchise, phone) settles a race),
  otherwise by the exact name (accents and case ignored) ONLY if exactly one client has it; two clients with the same name, or none,
  creates a new one. Merging two different people because they share a name is the worse mistake, so on doubt it creates.
- `find_repeat`: the same client (by phone, or by that exact name), the same destination and the same departure date, among
  operations that are still alive (REG-07). It only INFORMS: warning once is the confirmation piece's job.
- **Nothing the person said is thrown away**: a quote that mentions a commission, a supplier or a payment date keeps them (the
  table allows it; only a SALE requires them). What is never invented is what wasn't said.
- `write_operation`: inside ONE transaction and under a per-franchise advisory lock: the next folio, the operation, the
  passengers and a `history` row. The data must already be complete and valid (`operation_data.ready_to_confirm`): it raises
  otherwise, because "half-written data" is exactly what the design forbids (document 05), and the table's own CHECK
  constraints are a second wall behind this one. The caller (the confirmation) makes it idempotent by proposal.

The franchise and the salesperson always come from the session, never from the data.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from staff_bot_v2.operation_data import Kind, OperationData, clean_name, missing, problems


# The two-integer form of `pg_advisory_xact_lock` has its own key space (PostgreSQL docs, "Advisory Lock Functions": the 64-bit and the two 32-bit key spaces do not
# overlap), so the folio lock can't collide with any future use of the single-key form. First key: a fixed namespace ("foli"); second: the franchise.
FOLIO_LOCK_NAMESPACE = 0x666F6C69


class NotReadyError(ValueError):
    """The data isn't complete or valid; the message lists why."""


@dataclass(frozen=True)
class WrittenOperation:
    operation_id: int
    folio_number: int
    client_id: int
    created_client: bool


@dataclass(frozen=True)
class RepeatOperation:
    operation_id: int
    folio_number: int | None
    client: str
    destination: str
    kind: str
    status: str


def find_or_create_client(cur, tenant_id: int, name: str, phone: str | None) -> tuple[int, bool]:
    """(client id, created). Works on an open cursor: it is part of the caller's transaction."""
    name = clean_name(name)
    if not name:
        raise ValueError("a client needs a name")
    if phone:
        cur.execute("SELECT id FROM clients WHERE tenant_id = %s AND phone_e164 = %s", (tenant_id, phone))
        row = cur.fetchone()
        if row:
            return row[0], False
    else:
        cur.execute(
            "SELECT id FROM clients WHERE tenant_id = %s AND unaccent(lower(name)) = unaccent(lower(%s))", (tenant_id, name))
        rows = cur.fetchall()
        if len(rows) == 1:
            return rows[0][0], False
    cur.execute(
        "INSERT INTO clients (tenant_id, name, phone_e164) VALUES (%s, %s, %s) "
        "ON CONFLICT (tenant_id, phone_e164) WHERE phone_e164 IS NOT NULL DO NOTHING RETURNING id", (tenant_id, name, phone))
    row = cur.fetchone()
    if row:
        return row[0], True
    # Someone created that phone between our look and our insert: theirs is the client.
    cur.execute("SELECT id FROM clients WHERE tenant_id = %s AND phone_e164 = %s", (tenant_id, phone))
    return cur.fetchone()[0], False


def find_repeat(conn, tenant_id: int, *, client_name: str, client_phone: str | None, destination: str | None,
                departure_date: date | None) -> RepeatOperation | None:
    """An alive operation of the same client to the same place on the same date (REG-07), or None. Needs all three:
    without a destination or a date there is nothing to compare, and guessing would raise false alarms."""
    if not clean_name(destination) or departure_date is None:
        return None
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT o.id, o.folio_number, c.name, o.destination, o.type, o.status
            FROM operations o JOIN clients c ON c.id = o.client_id
            WHERE o.tenant_id = %(t)s AND o.status = 'active'
              AND unaccent(lower(o.destination)) = unaccent(lower(%(dest)s))
              AND o.departure_date = %(dep)s
              AND (
                    (%(phone)s::text IS NOT NULL AND c.phone_e164 = %(phone)s)
                 OR unaccent(lower(c.name)) = unaccent(lower(%(name)s))
              )
            ORDER BY o.created_at DESC LIMIT 1
            """,
            {"t": tenant_id, "dest": clean_name(destination), "dep": departure_date, "phone": client_phone,
             "name": clean_name(client_name) or ""})
        row = cur.fetchone()
    return RepeatOperation(*row) if row else None


def write_operation(conn, tenant_id: int, salesperson_id: int, data: OperationData, *, today: date,
                    proposal_id: int | None = None, commit: bool = True) -> WrittenOperation:
    """`commit=False` leaves the transaction open for the caller (the confirmation writes the operation and marks its
    proposal executed in ONE transaction, so a crash between the two can't leave a written operation with a proposal that
    still looks pending, and a second tap can't write it again)."""
    absent, wrong = missing(data), problems(data)
    if absent or wrong:
        raise NotReadyError(f"not ready to write: missing {[f.value for f in absent]}, problems {[p.code for p in wrong]}")
    is_sale = data.kind == Kind.SALE
    when = data.operation_date or today
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT pg_advisory_xact_lock(%s, %s)", (FOLIO_LOCK_NAMESPACE, tenant_id))  # one folio at a time per franchise
            if data.supplier_id is not None:  # the foreign key doesn't tie a supplier to the franchise: this does
                cur.execute("SELECT 1 FROM suppliers WHERE id = %s AND tenant_id = %s AND deleted_at IS NULL",
                            (data.supplier_id, tenant_id))
                if cur.fetchone() is None:
                    raise NotReadyError(f"supplier {data.supplier_id} is not an active supplier of this franchise")
            client_id, created_client = find_or_create_client(cur, tenant_id, data.primary_passenger, data.client_phone)
            cur.execute("SELECT COALESCE(max(folio_number), 0) + 1 FROM operations WHERE tenant_id = %s", (tenant_id,))
            (folio,) = cur.fetchone()
            cur.execute(
                """
                INSERT INTO operations (
                    tenant_id, folio_number, type, client_id, vendedor_id, destination, departure_city, hotel, hotel_category,
                    quote_date, sale_date, departure_date, return_date, payment_due_date, adults, children, children_ages,
                    quoted_price, sale_price, commission, currency, supplier_id, supplier_name, booking_number, notes)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                RETURNING id
                """,
                (tenant_id, folio, data.kind.value, client_id, salesperson_id, clean_name(data.destination) or "",
                 data.departure_city or "", data.hotel or "", data.hotel_category or "",
                 None if is_sale else when, when if is_sale else None, data.departure_date, data.return_date,
                 data.payment_due_date, data.adults or 0, data.children or 0, list(data.children_ages),
                 None if is_sale else data.price, data.price if is_sale else None, data.commission,
                 data.currency or "MXN", data.supplier_id, data.supplier_name or "",
                 data.booking_number or "", data.notes or ""))
            (operation_id,) = cur.fetchone()
            cur.execute("INSERT INTO passengers (tenant_id, operation_id, name, type, is_primary) VALUES (%s, %s, %s, 'adult', TRUE)",
                        (tenant_id, operation_id, clean_name(data.primary_passenger)))
            for extra in data.extra_passengers:
                if clean_name(extra):
                    cur.execute("INSERT INTO passengers (tenant_id, operation_id, name, type) VALUES (%s, %s, %s, 'adult')",
                                (tenant_id, operation_id, clean_name(extra)))
            cur.execute(
                "INSERT INTO history (tenant_id, vendedor_id, entity, entity_id, action, proposal_id, status) "
                "VALUES (%s, %s, 'operation', %s, 'created', %s, 'ok')",
                (tenant_id, salesperson_id, operation_id, proposal_id))
        if commit:
            conn.commit()
    except Exception:
        conn.rollback()
        raise
    return WrittenOperation(operation_id, folio, client_id, created_client)
