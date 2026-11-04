# -*- coding: utf-8 -*-
"""Quotes that are OPTIONS of the same trip (document 06, «Alternatives of one trip», 2026-10-12, Edgar: two quotes for Valerie's same trip had nothing that tied them together).

A trip with several quotes is a GROUP: the first quote is its root, and every other option points to it (`operations.alternative_of`; the root has none). The group key of any row is
`COALESCE(alternative_of, id)`. Four pieces, all deterministic (no model reads or decides anything here: the client has already been resolved by the register agent):

1. `find_alternatives`: when a QUOTE is about to be proposed, the open quotes of the same client and a SIMILAR destination (the same text, or trigram similarity of at least 0.6: «Vancouver» and «Vancouver, Canadá»), any date (the person may have changed the dates). A candidate that
   repeats the new quote in everything (date, supplier and price) is a repeat, not an option: REG-07 warns about it as before.
2. The question «¿es otra opción del mismo viaje o un viaje aparte?» (register_flow): the PERSON decides. The answer is stored in the history (`alternative_answer`), so the rule can be measured later.
3. `close_other_options`: when one option is converted into a sale, the open options of its group are closed as «Eligió otra opción» (never a reason the person or the model can pick: it is not a lost sale).
4. `HIDDEN_ALTERNATIVE`: the reports count a trip ONCE: of the open quotes of a group only the latest one counts, and the options closed with that reason are out of every report, like «Error de captura».

Everything is behind the flag `QUOTE_ALTERNATIVES=1`; with it off no row ever gets `alternative_of` and the SQL below changes nothing (a row with no `alternative_of` is its own group).

Practice this follows (sources in document 06): a trip (opportunity) holds several quotes and one is chosen (HubSpot, Conga); when the client accepts one the rest are closed automatically and are NOT lost sales (IBM Sterling
«Abandoned»; TripLoft archives them); win rate is counted per trip, not per quote (quote-to-close: do not count every version); duplicates are warned about and the PERSON decides, nothing is merged on weak signals
(Microsoft, Atender); rules first, a model only for what the rules miss (Anthropic, «Building effective agents»).
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from staff_bot_v2.contracts import ALTERNATIVE_CHOSEN_REASON
from staff_bot_v2.nodes.change_tools import OPEN_NOTIFICATION_STATES
from staff_bot_v2.nodes.resolve_supplier import normalize_supplier_name
from staff_bot_v2.operation_data import OperationData, clean_name

ENV_FLAG = "QUOTE_ALTERNATIVES"
MAX_CANDIDATES = 5
DESTINATION_SIMILARITY = 0.6   # 2026-10-12: a supplier's PDF says «Vancouver, Canadá» where the chat said «Vancouver» (Edgar's real case, measured with the real model). A HEURISTIC with no measured threshold: the answers of the persons (`alternative_answer`) are what will say if it is right

# An ACTIVE quote that has a newer ACTIVE quote in its group is hidden from the counts and the amounts: the trip counts once (the latest option, like HubSpot's primary quote). `o` is the operations alias of the query.
HIDDEN_ALTERNATIVE = ("(o.type = 'quote' AND o.status = 'active' AND EXISTS (SELECT 1 FROM operations alt WHERE alt.tenant_id = o.tenant_id AND alt.type = 'quote' AND alt.status = 'active' "
                      "AND alt.id > o.id AND COALESCE(alt.alternative_of, alt.id) = COALESCE(o.alternative_of, o.id)))")


def enabled() -> bool:
    return os.environ.get(ENV_FLAG, "").strip().lower() in ("1", "true", "yes", "on")


@dataclass(frozen=True)
class Alternative:
    operation_id: int
    folio_number: int | None
    client: str
    destination: str
    departure_date: date | None
    supplier_name: str
    price: Decimal | None
    group_id: int            # the root of its group (the id of the first quote)
    closure_reason: str | None = None   # only for a LOST quote (`find_lost_quotes`)


def _repeats(candidate: Alternative, data: OperationData) -> bool:
    """The same quote said twice (same date, supplier and price) is a repeat to warn about, not another option."""
    return (candidate.departure_date is not None and candidate.departure_date == data.departure_date
            and normalize_supplier_name(candidate.supplier_name) == normalize_supplier_name(data.supplier_name)
            and candidate.price is not None and candidate.price == data.price)


def _open_quotes_of(conn, tenant_id: int, data: OperationData, only_person: int | None) -> list[Alternative]:
    """The open quotes of the franchise for the same client and destination as `data`, newest first, plain repeats included."""
    if data.kind.value != "quote" or not clean_name(data.destination):
        return []
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT o.id, o.folio_number, c.name, o.destination, o.departure_date, COALESCE(o.supplier_name, ''), o.quoted_price, COALESCE(o.alternative_of, o.id)
            FROM operations o JOIN clients c ON c.id = o.client_id
            WHERE o.tenant_id = %(t)s AND o.type = 'quote' AND o.status = 'active'
              AND (unaccent(lower(o.destination)) = unaccent(lower(%(dest)s))
                   OR GREATEST(word_similarity(unaccent(lower(%(dest)s)), unaccent(lower(o.destination))),
                               word_similarity(unaccent(lower(o.destination)), unaccent(lower(%(dest)s)))) >= %(sim)s)
              AND (
                    (%(cid)s::int IS NOT NULL AND o.client_id = %(cid)s)
                 OR (%(phone)s::text IS NOT NULL AND c.phone_e164 = %(phone)s)
                 OR unaccent(lower(c.name)) = unaccent(lower(%(name)s))
              )
              AND (%(p)s::int IS NULL OR o.vendedor_id = %(p)s)
            ORDER BY o.created_at DESC, o.id DESC LIMIT %(limit)s
            """,
            {"t": tenant_id, "dest": clean_name(data.destination), "cid": data.client_id, "phone": data.client_phone, "name": clean_name(data.primary_passenger) or "",
             "p": only_person, "limit": MAX_CANDIDATES, "sim": DESTINATION_SIMILARITY})
        found = [Alternative(*row) for row in cur.fetchall()]
    conn.commit()
    return found


LOST_WINDOW_DAYS = 30   # a lost quote this recent is probably the same sale that came back (Edgar, 2026-11-04, Adriana's case); older ones are history. HEURISTIC, no measured window.


def find_lost_quotes(conn, tenant_id: int, data: OperationData, *, only_person: int | None = None) -> list[Alternative]:
    """The LOST quotes of the franchise for the same client and a similar destination as the SALE `data`, closed in the last `LOST_WINDOW_DAYS`, newest first (any dates: the person may have changed them). A quote closed as
    «Error de captura» or as the option another quote replaced is not a sale that fell through. Used to ask «¿es esa cotización?» before opening a new sale (the answer is the PERSON's)."""
    if data.kind.value != "sale" or not clean_name(data.destination):
        return []
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT o.id, o.folio_number, c.name, o.destination, o.departure_date, COALESCE(o.supplier_name, ''), o.quoted_price, COALESCE(o.alternative_of, o.id), o.closure_reason
            FROM operations o JOIN clients c ON c.id = o.client_id
            WHERE o.tenant_id = %(t)s AND o.type = 'quote' AND o.status = 'lost'
              AND COALESCE(o.closure_reason, '') NOT IN ('Error de captura', %(chosen)s)
              AND o.updated_at > now() - make_interval(days => %(days)s)
              AND (unaccent(lower(o.destination)) = unaccent(lower(%(dest)s))
                   OR GREATEST(word_similarity(unaccent(lower(%(dest)s)), unaccent(lower(o.destination))),
                               word_similarity(unaccent(lower(o.destination)), unaccent(lower(%(dest)s)))) >= %(sim)s)
              AND (
                    (%(cid)s::int IS NOT NULL AND o.client_id = %(cid)s)
                 OR (%(phone)s::text IS NOT NULL AND c.phone_e164 = %(phone)s)
                 OR unaccent(lower(c.name)) = unaccent(lower(%(name)s))
              )
              AND (%(p)s::int IS NULL OR o.vendedor_id = %(p)s)
            ORDER BY o.updated_at DESC, o.id DESC LIMIT %(limit)s
            """,
            {"t": tenant_id, "dest": clean_name(data.destination), "cid": data.client_id, "phone": data.client_phone, "name": clean_name(data.primary_passenger) or "", "p": only_person,
             "limit": MAX_CANDIDATES, "sim": DESTINATION_SIMILARITY, "days": LOST_WINDOW_DAYS, "chosen": ALTERNATIVE_CHOSEN_REASON})
        found = [Alternative(*row) for row in cur.fetchall()]
    conn.commit()
    return found


def find_alternatives(conn, tenant_id: int, data: OperationData, *, only_person: int | None = None) -> list[Alternative]:
    """The open quotes of the franchise for the same client and destination as `data`, newest first, without the ones that are plain repeats. `only_person`: a person who sees only their own (document 44) is offered only their
    own quotes. None when there is no destination to compare."""
    return [c for c in _open_quotes_of(conn, tenant_id, data, only_person) if not _repeats(c, data)]


def find_identical(conn, tenant_id: int, data: OperationData, *, only_person: int | None = None) -> Alternative | None:
    """The open quote that is exactly this one (same client and destination, same departure date, same supplier and same price), or None (2026-10-16, a real case: a quote said twice was linked as «another option» of a DIFFERENT quote
    of the trip and the repeat warning, which is skipped for an option, was never shown: folio 7 and folio 9 of the same client)."""
    return next((c for c in _open_quotes_of(conn, tenant_id, data, only_person) if _repeats(c, data)), None)


def folio_of(conn, tenant_id: int, operation_id: int) -> int | None:
    with conn.cursor() as cur:
        cur.execute("SELECT folio_number FROM operations WHERE id = %s AND tenant_id = %s", (operation_id, tenant_id))
        row = cur.fetchone()
    conn.commit()
    return row[0] if row else None


def open_options(conn, tenant_id: int, operation_id: int) -> list[tuple[int, int | None, int | None]]:
    """(id, folio, owner) of the OTHER open quotes of this operation's trip, oldest first."""
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT o.id, o.folio_number, o.vendedor_id FROM operations o
            WHERE o.tenant_id = %(t)s AND o.type = 'quote' AND o.status = 'active' AND o.id <> %(id)s
              AND COALESCE(o.alternative_of, o.id) = (SELECT COALESCE(x.alternative_of, x.id) FROM operations x WHERE x.id = %(id)s AND x.tenant_id = %(t)s)
            ORDER BY o.id
            """, {"t": tenant_id, "id": operation_id})
        rows = cur.fetchall()
    conn.commit()
    return rows


def other_options(conn, tenant_id: int, operation_id: int, salesperson_id: int, is_owner: bool) -> tuple[list[int], list[int]]:
    """The folios of the OTHER open quotes of this operation's group: (the ones this person may close, the ones that belong to somebody else and stay open). For the conversion summary."""
    rows = open_options(conn, tenant_id, operation_id)
    closable = [folio for _id, folio, owner in rows if is_owner or owner == salesperson_id]
    staying = [folio for _id, folio, owner in rows if not (is_owner or owner == salesperson_id)]
    return closable, staying


def close_other_options(cur, tenant_id: int, salesperson_id: int, is_owner: bool, *, chosen_id: int, chosen_folio: int | None, proposal_id: int | None) -> tuple[list[int], list[int]]:
    """Inside the conversion's transaction: the open quotes of the chosen one's group become `lost` with the reason «Eligió otra opción» (their follow-ups are turned off like in any closing; nothing is deleted). Only the
    ones this person may close (their own, or any for the franchise owner); the rest stay open. Returns (folios closed, folios that stayed)."""
    cur.execute(
        """
        SELECT o.id, o.folio_number, o.vendedor_id FROM operations o
        WHERE o.tenant_id = %(t)s AND o.type = 'quote' AND o.status = 'active' AND o.id <> %(id)s
          AND COALESCE(o.alternative_of, o.id) = (SELECT COALESCE(x.alternative_of, x.id) FROM operations x WHERE x.id = %(id)s AND x.tenant_id = %(t)s)
        ORDER BY o.id FOR UPDATE
        """, {"t": tenant_id, "id": chosen_id})
    closed, stayed = [], []
    detail = f"Se eligió la opción de la referencia {chosen_folio}" if chosen_folio else "Se eligió otra opción del viaje"
    for op_id, folio, owner in cur.fetchall():
        if not (is_owner or owner == salesperson_id):
            stayed.append(folio)
            continue
        cur.execute("UPDATE operations SET status = 'lost', closure_reason = %s, closure_detail = %s, version = version + 1, updated_at = now() WHERE id = %s AND tenant_id = %s",
                    (ALTERNATIVE_CHOSEN_REASON, detail, op_id, tenant_id))
        cur.execute("UPDATE notifications SET status = 'dismissed' WHERE tenant_id = %s AND operation_id = %s AND status = ANY(%s)", (tenant_id, op_id, list(OPEN_NOTIFICATION_STATES)))
        for field, before, after in (("status", "active", "lost"), ("closure_reason", None, ALTERNATIVE_CHOSEN_REASON)):
            cur.execute("INSERT INTO history (tenant_id, vendedor_id, entity, entity_id, action, field, before, after, proposal_id, status) VALUES (%s, %s, 'operation', %s, 'closed_option', %s, %s, %s, %s, 'ok')",
                        (tenant_id, salesperson_id, op_id, field, before, after, proposal_id))
        closed.append(folio)
    return closed, stayed
