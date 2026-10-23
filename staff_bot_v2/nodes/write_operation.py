# -*- coding: utf-8 -*-
"""The database half of registering (document 06): find or create the client, notice a repeated operation, and write the
quote or sale. No model. Rules REG-01/02 (only complete data is written), REG-07 (repeat notice), CNV-01 in the write side.

- `find_or_create_client`: by phone if the material gives one (the database's unique key on (franchise, phone) settles a race),
  otherwise by the exact name (accents and case ignored) ONLY if exactly one client has it; two clients with the same name, or none,
  creates a new one. Merging two different people because they share a name is the worse mistake, so on doubt it creates.
- `similar_clients` (register agent, 2026-10-10): the existing clients of the franchise whose name is SIMILAR (not the one that `find_or_create_client` would link) to a name about to be registered, so the person is asked whether it is
  the same one before a duplicate is created. It only lists: nothing is linked or merged here. `write_operation` accepts a `client_id` the person confirmed and checks it belongs to the franchise.
- `find_repeat`: the same client (by phone, or by that exact name), the same destination and the same departure date, among
  operations that are still alive (REG-07). It only INFORMS: warning once is the confirmation piece's job.
- **Nothing the person said is thrown away**: a quote that mentions a commission, a supplier or a payment date keeps them (the
  table allows it; only a SALE requires them). What is never invented is what wasn't said.
- `write_operation`: inside ONE transaction, holding the franchise's folio counter row: the next folio, the operation, the
  passengers and a `history` row. The data must already be complete and valid (`operation_data.ready_to_confirm`): it raises
  otherwise, because "half-written data" is exactly what the design forbids (document 05), and the table's own CHECK
  constraints are a second wall behind this one. The caller (the confirmation) makes it idempotent by proposal.

The franchise and the salesperson always come from the session, never from the data.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from staff_bot_v2.nodes.resolve_supplier import directory_entry, normalize_supplier_name
from staff_bot_v2.operation_data import Kind, OperationData, clean_name, closed_history, missing, problems, proper_name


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


def next_folio(cur, tenant_id: int) -> int:
    """The franchise's next folio, from its counter row (`folio_counters`): sequential, no gaps (the increment is undone with the transaction) and never reused.
    The row is created on first use starting from the highest folio that already exists (0 if none), so a franchise that had operations before the counter keeps counting.

    It is taken at the START of the registration, although the community advice is to take it as late as possible (throughput): here it also serialises the client
    lookup-or-create, so two registrations of the same new client can't create it twice. At a few registrations a day that costs nothing."""
    cur.execute(
        "INSERT INTO folio_counters (tenant_id, last_number) "
        "SELECT %s, COALESCE(max(folio_number), 0) FROM operations WHERE tenant_id = %s ON CONFLICT (tenant_id) DO NOTHING",
        (tenant_id, tenant_id))
    cur.execute("UPDATE folio_counters SET last_number = last_number + 1 WHERE tenant_id = %s RETURNING last_number", (tenant_id,))
    return cur.fetchone()[0]


def find_or_create_client(cur, tenant_id: int, name: str, phone: str | None) -> tuple[int, bool]:
    """(client id, created). Works on an open cursor: it is part of the caller's transaction."""
    name = proper_name(name)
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


SIMILAR_CLIENT_THRESHOLD = 0.45   # pg_trgm similarity of the names; OUR starting point, no source. Measured on pairs (2026-10-10): «Valeria bala» ~ «Valerie Bala Duarte» 0.50, «Juan Perez» ~ «Juan Perez Lopez» 0.69, «Pedro Sanchez» ~ «Pablo Sanchez» 0.47 (asked: one tap to say no), «Ana Garcia» ~ «Juan Garcia» 0.44 and «Edgar Duarte» ~ «Valerie Bala Duarte» 0.27 (not asked). Replace it with what real corrections say.
MAX_SIMILAR_CLIENTS = 3


@dataclass(frozen=True)
class ClientCandidate:
    id: int
    name: str
    operations: int
    last_destination: str


def similar_clients(conn, tenant_id: int, name: str, phone: str | None, *, only_person: int | None = None) -> list[ClientCandidate]:
    """Existing clients with a name similar to `name`, most similar first, or [] when there is nothing to ask: the phone already names one (it links by phone), the exact name names exactly one
    (it links by name), or two clients already share the exact name (that is a cleaning for the owner, not a question for each registration). `only_person` (document 44): a person who may see only their own
    operations is offered only the clients they have operations with, and the counts and the last destination are THEIRS: another person's client is never named to them."""
    name = clean_name(name)
    if not name:
        return []
    with conn.cursor() as cur:
        if phone:
            cur.execute("SELECT 1 FROM clients WHERE tenant_id = %s AND phone_e164 = %s", (tenant_id, phone))
            if cur.fetchone():
                return []
        cur.execute("SELECT count(*) FROM clients WHERE tenant_id = %s AND unaccent(lower(name)) = unaccent(lower(%s))", (tenant_id, name))
        if cur.fetchone()[0] >= 1:
            return []
        cur.execute(
            """
            SELECT c.id, c.name,
                   (SELECT count(*) FROM operations o WHERE o.client_id = c.id AND o.tenant_id = c.tenant_id AND (%(p)s::int IS NULL OR o.vendedor_id = %(p)s)),
                   COALESCE((SELECT o.destination FROM operations o WHERE o.client_id = c.id AND o.tenant_id = c.tenant_id AND (%(p)s::int IS NULL OR o.vendedor_id = %(p)s) ORDER BY o.id DESC LIMIT 1), '')
            FROM clients c
            WHERE c.tenant_id = %(t)s AND similarity(unaccent(lower(c.name)), unaccent(lower(%(n)s))) >= %(threshold)s
              AND (%(p)s::int IS NULL OR EXISTS (SELECT 1 FROM operations x WHERE x.client_id = c.id AND x.tenant_id = c.tenant_id AND x.vendedor_id = %(p)s))
            ORDER BY similarity(unaccent(lower(c.name)), unaccent(lower(%(n)s))) DESC, c.id
            LIMIT %(limit)s
            """,
            {"t": tenant_id, "n": name, "threshold": SIMILAR_CLIENT_THRESHOLD, "limit": MAX_SIMILAR_CLIENTS, "p": only_person})
        return [ClientCandidate(*row) for row in cur.fetchall()]


def clients_by_id(conn, tenant_id: int, ids: list[int], *, only_person: int | None = None) -> list[ClientCandidate]:
    """The clients of the franchise with these ids, in the order given (an id that is not the franchise's, or is gone, is left out): a stored question carries ids and the answer is read against what is there now.
    `only_person`: the counts and the last destination are that person's own (document 44)."""
    if not ids:
        return []
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT c.id, c.name,
                   (SELECT count(*) FROM operations o WHERE o.client_id = c.id AND o.tenant_id = c.tenant_id AND (%(p)s::int IS NULL OR o.vendedor_id = %(p)s)),
                   COALESCE((SELECT o.destination FROM operations o WHERE o.client_id = c.id AND o.tenant_id = c.tenant_id AND (%(p)s::int IS NULL OR o.vendedor_id = %(p)s) ORDER BY o.id DESC LIMIT 1), '')
            FROM clients c WHERE c.tenant_id = %(t)s AND c.id = ANY(%(ids)s)
            """, {"t": tenant_id, "ids": ids, "p": only_person})
        found = {row[0]: ClientCandidate(*row) for row in cur.fetchall()}
    return [found[i] for i in ids if i in found]


MAX_MOVE_CANDIDATES = 6


def candidates_for_move(conn, tenant_id: int, text: str, current_client_id: int, current_name: str, *, only_person: int | None = None) -> list[ClientCandidate]:
    """The existing clients an operation might be moved to (document 06, «The register agent chooses among the franchise's own lists»): those whose name is similar to the operation's own client's name (the same person
    written another way) or whose name appears in the person's message (`word_similarity`: the name inside the text). The operation's own client is never offered. Most likely first. `only_person` (document 44): a person
    who sees only their own is offered only the clients they have operations with, counted by their own operations."""
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT id, name, operations, last_destination FROM (
              SELECT c.id, c.name,
                     (SELECT count(*) FROM operations o WHERE o.client_id = c.id AND o.tenant_id = c.tenant_id AND (%(p)s::int IS NULL OR o.vendedor_id = %(p)s)) AS operations,
                     COALESCE((SELECT o.destination FROM operations o WHERE o.client_id = c.id AND o.tenant_id = c.tenant_id AND (%(p)s::int IS NULL OR o.vendedor_id = %(p)s) ORDER BY o.id DESC LIMIT 1), '') AS last_destination,
                     GREATEST(similarity(unaccent(lower(c.name)), unaccent(lower(%(cur)s))), word_similarity(unaccent(lower(c.name)), unaccent(lower(%(text)s)))) AS score
              FROM clients c
              WHERE c.tenant_id = %(t)s AND c.id <> %(cid)s
                AND (%(p)s::int IS NULL OR EXISTS (SELECT 1 FROM operations x WHERE x.client_id = c.id AND x.tenant_id = c.tenant_id AND x.vendedor_id = %(p)s))
            ) ranked
            WHERE score >= %(threshold)s
            ORDER BY score DESC, id
            LIMIT %(limit)s
            """,
            {"t": tenant_id, "cid": current_client_id, "cur": clean_name(current_name), "text": " ".join((text or "").split())[:500], "p": only_person,
             "threshold": SIMILAR_CLIENT_THRESHOLD, "limit": MAX_MOVE_CANDIDATES})
        return [ClientCandidate(*row) for row in cur.fetchall()]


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


def find_or_create_supplier(cur, tenant_id: int, salesperson_id: int, name: str | None, proposal_id: int | None) -> int:
    """The directory entry of this franchise with that name (accents, case, punctuation and spaces ignored: `directory_entry`), created if there is none, written as a proper name. Runs inside the
    registration's transaction, so a registration that fails leaves no supplier behind; two at once find the same one (the partial unique index)."""
    normalized = normalize_supplier_name(name)
    if not normalized:
        raise NotReadyError("a supplier name with no letters or digits can't become a directory entry")
    entry = directory_entry(cur, tenant_id, name)
    if entry is not None:
        return entry[0]
    cur.execute("INSERT INTO suppliers (tenant_id, name, normalized_name) VALUES (%s, %s, %s) "
                "ON CONFLICT (tenant_id, normalized_name) WHERE deleted_at IS NULL DO NOTHING RETURNING id",
                (tenant_id, proper_name(name), normalized))
    row = cur.fetchone()
    if row is not None:
        cur.execute("INSERT INTO history (tenant_id, vendedor_id, entity, entity_id, action, proposal_id, status) "
                    "VALUES (%s, %s, 'supplier', %s, 'created', %s, 'ok')", (tenant_id, salesperson_id, row[0], proposal_id))
        return row[0]
    cur.execute("SELECT id FROM suppliers WHERE tenant_id = %s AND normalized_name = %s AND deleted_at IS NULL", (tenant_id, normalized))
    return cur.fetchone()[0]


def write_operation(conn, tenant_id: int, salesperson_id: int, data: OperationData, *, today: date,
                    proposal_id: int | None = None, commit: bool = True) -> WrittenOperation:
    """`commit=False` leaves the transaction open for the caller (the confirmation writes the operation and marks its
    proposal executed in ONE transaction, so a crash between the two can't leave a written operation with a proposal that
    still looks pending, and a second tap can't write it again)."""
    absent, wrong = missing(data, today), problems(data, today)
    if absent or wrong:
        raise NotReadyError(f"not ready to write: missing {[f.value for f in absent]}, problems {[p.code for p in wrong]}")
    is_sale = data.kind == Kind.SALE
    settled = is_sale and bool(data.paid_in_full) and (data.commission is None or not (data.supplier_id or data.supplier_name) or data.payment_due_date is None)   # the marks the table lets lack (migration of 2026-10-05)
    when = data.operation_date or today
    try:
        with conn.cursor() as cur:
            folio = next_folio(cur, tenant_id)  # FIRST, on purpose: its row lock serialises the whole registration of this franchise until the commit
            supplier_id = data.supplier_id
            supplier_text = data.supplier_name
            if supplier_id is not None:  # the foreign key doesn't tie a supplier to the franchise: this does
                cur.execute("SELECT name FROM suppliers WHERE id = %s AND tenant_id = %s AND deleted_at IS NULL", (supplier_id, tenant_id))
                entry = cur.fetchone()
                if entry is None:
                    raise NotReadyError(f"supplier {supplier_id} is not an active supplier of this franchise")
                supplier_text = entry[0]
            elif clean_name(data.supplier_name):  # a name that was typed is the directory entry it IS (found by its compact key); a sale needs one, so it becomes an entry when there is none (the summary said so)
                found = directory_entry(cur, tenant_id, data.supplier_name)
                if found is not None:
                    supplier_id, supplier_text = found
                elif is_sale:
                    supplier_id = find_or_create_supplier(cur, tenant_id, salesperson_id, data.supplier_name, proposal_id)
                    supplier_text = directory_entry(cur, tenant_id, data.supplier_name)[1]
                else:
                    supplier_text = proper_name(data.supplier_name)
            elif is_sale and not (closed_history(data, today) and "supplier" in data.unknown_fields):
                raise NotReadyError("a sale needs a supplier")   # `missing` already says it; this keeps the write from relying on it
            if data.client_id is not None:  # a client the person confirmed is the one: the foreign key does not tie it to the franchise, this does
                cur.execute("SELECT 1 FROM clients WHERE id = %s AND tenant_id = %s", (data.client_id, tenant_id))
                if cur.fetchone() is None:
                    raise NotReadyError(f"client {data.client_id} is not a client of this franchise")
                client_id, created_client = data.client_id, False
            else:
                client_id, created_client = find_or_create_client(cur, tenant_id, data.primary_passenger, data.client_phone)
            alternative_of = None
            if data.alternative_of is not None and not is_sale:   # another option of a trip: the ROOT of its group (the foreign key does not tie it to the franchise, this does)
                cur.execute("SELECT COALESCE(alternative_of, id) FROM operations WHERE id = %s AND tenant_id = %s", (data.alternative_of, tenant_id))
                row = cur.fetchone()
                if row is None:
                    raise NotReadyError(f"operation {data.alternative_of} is not an operation of this franchise")
                alternative_of = row[0]
            cur.execute(
                """
                INSERT INTO operations (
                    tenant_id, folio_number, type, client_id, vendedor_id, destination, departure_city, hotel, hotel_category,
                    quote_date, sale_date, departure_date, return_date, payment_due_date, adults, children, children_ages,
                    quoted_price, sale_price, commission, commission_currency, currency, supplier_id, supplier_name, booking_number, notes, sale_date_precision, settled_on_registration, alternative_of)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                RETURNING id
                """,
                (tenant_id, folio, data.kind.value, client_id, salesperson_id, clean_name(data.destination) or "",
                 data.departure_city or "", data.hotel or "", data.hotel_category or "",
                 None if is_sale else when, when if is_sale else None, data.departure_date, data.return_date,
                 data.payment_due_date, data.adults or 0, data.children or 0, list(data.children_ages),
                 None if is_sale else data.price, data.price if is_sale else None, data.commission, data.commission_currency,
                 data.currency or "MXN", supplier_id, supplier_text or "",
                 data.booking_number or "", data.notes or "", "month" if data.operation_date_precision == "month" else "day", settled, alternative_of))
            (operation_id,) = cur.fetchone()
            if data.alternative_answer in ("alternative", "separate"):   # what the person decided stays on record (the base to measure the rule with)
                cur.execute("INSERT INTO history (tenant_id, vendedor_id, entity, entity_id, action, field, after, proposal_id, status) VALUES (%s, %s, 'operation', %s, 'alternative_answer', 'alternative_of', %s, %s, 'ok')",
                            (tenant_id, salesperson_id, operation_id, data.alternative_answer, proposal_id))
            cur.execute("INSERT INTO passengers (tenant_id, operation_id, name, type, is_primary) VALUES (%s, %s, %s, 'adult', TRUE)",
                        (tenant_id, operation_id, proper_name(data.primary_passenger)))
            for extra in data.extra_passengers:
                if clean_name(extra):
                    cur.execute("INSERT INTO passengers (tenant_id, operation_id, name, type) VALUES (%s, %s, %s, 'adult')",
                                (tenant_id, operation_id, proper_name(extra)))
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
