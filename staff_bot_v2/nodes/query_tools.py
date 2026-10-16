# -*- coding: utf-8 -*-
"""The read-only tools of the query subgraph (document 07, "Tools"; document 20, section 4). No model in this file.

**Custom tools with fixed parameters, not free access to the database** (document 07, decision 2). The model only PICKS a tool and fills its parameters (`plan_query`); everything
below is code: the franchise and who is asking come from the session, never from the model; at most `MAX_ROWS` rows; each person's commission is shown only to them and to the
franchise's owner (rule CST-05). Free text-to-SQL is what the practice warns about (injection through the question, wrong joins, no tenant wall), and the only thing a question
can make these functions do is read.

**Two walls for the franchise** (document 07, decision 3; document 19, adjustment 4): every statement filters `tenant_id`, AND it runs inside `as_reader`, a READ ONLY transaction
that switches to the `staff_bot_reader` role (SELECT on a few tables, row-level security on `app.tenant_id`, see `schema._create_reader_role`). If the role could not be created,
the read-only transaction and the filter still hold, and `as_reader` logs it once.

**Money is never added across currencies**: totals come grouped by currency. **Nothing is computed by the model**: counts, totals, balances and rates are computed here, because
`verify_figures` will only let the answer say a figure that is in these results.

Nothing in this file imports `langgraph` or `langchain`.
"""
from __future__ import annotations

import logging
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

import psycopg

from staff_bot_v2 import alternatives, permissions
from staff_bot_v2.contracts import ALTERNATIVE_CHOSEN_REASON, Role, User
from staff_bot_v2.nodes.find_operation import MATCH_THRESHOLD
from staff_bot_v2.schema import READER_ROLE

log = logging.getLogger(__name__)

MAX_ROWS = 5                 # document 07: "at most 5 rows", document 02 CST-04: lists show at most 5
STATEMENT_TIMEOUT = "5s"     # a read that takes longer than this is a bug, not a query
DEFAULT_WINDOW_DAYS = 30
OWN_ONLY = "solo la ve quien registró la operación o el dueño de la franquicia"

_warned_no_role = False


@contextmanager
def as_reader(conn, tenant_id: int):
    """A READ ONLY transaction as the reader role with the franchise set, rolled back on exit (there is nothing to keep). The caller's pending work is committed first: this
    code base commits after each operation, and `SET TRANSACTION` has to be the first statement of a transaction."""
    global _warned_no_role
    conn.commit()
    with conn.cursor() as cur:
        cur.execute("SET TRANSACTION READ ONLY")
        cur.execute(f"SET LOCAL statement_timeout = '{STATEMENT_TIMEOUT}'")
        cur.execute("SAVEPOINT reader")
        try:
            cur.execute(f"SET LOCAL ROLE {READER_ROLE}")
        except psycopg.Error as error:
            cur.execute("ROLLBACK TO SAVEPOINT reader")
            if not _warned_no_role:
                log.warning("query reads without the reader role (%s): read-only transaction and the code filter only", error)
                _warned_no_role = True
        cur.execute("SELECT set_config('app.tenant_id', %s, true)", (str(int(tenant_id)),))
    try:
        yield conn
    finally:
        conn.rollback()


def _name_match(expression: str, parameter: str) -> str:
    """SQL for "EVERY word of the reference looks like a word of `expression`" (pg_trgm `word_similarity`, accents and case ignored, words of 3+ letters), as the WORST of the
    words' best scores: "Marisol Ortega" must not find Marisol Ruiz. Same threshold as `find_operation` (`MATCH_THRESHOLD`)."""
    return f"""(SELECT COALESCE(min(best), 0) FROM (
        SELECT COALESCE((SELECT max(word_similarity(r, w)) FROM unnest(regexp_split_to_array(unaccent(lower({expression})), '\\s+')) AS w WHERE length(w) >= 3), 0) AS best
        FROM unnest(regexp_split_to_array(unaccent(lower(%({parameter})s)), '\\s+')) AS r WHERE length(r) >= 3) per_word)"""


def _money(value) -> str | None:
    return None if value is None else str(Decimal(value).quantize(Decimal("0.01")))


def _day(value) -> str | None:
    return value.isoformat() if value else None


def _can_see_commission(user: User, owner_id: int | None) -> bool:
    return permissions.has(user, permissions.SEE_COMMISSIONS) or owner_id == user["salesperson_id"]      # the owner has it always; a person, the commissions of their own operations or all if the owner allowed it


# ---- search_operations ----

DATE_COLUMN = {"booked": "COALESCE(o.sale_date, o.quote_date)", "departure": "o.departure_date", "payment_due": "o.payment_due_date"}

_OPERATION_COLUMNS = """
    o.id, o.folio_number, o.type, o.status, c.name, c.phone_e164, o.destination, o.departure_city, o.hotel, o.hotel_category, o.departure_date, o.return_date,
    o.payment_due_date, o.sale_date, o.quote_date, o.adults, o.children, o.quoted_price, o.sale_price, o.currency, o.commission, o.commission_currency, o.vendedor_id, v.nombre, o.supplier_name,
    o.booking_number, o.closure_reason, o.notes,
    COALESCE((SELECT sum(p.amount) FROM active_payments p WHERE p.operation_id = o.id), 0), o.sale_date_precision"""


def _operation_row(user: User, row) -> tuple[int, dict]:
    (op_id, folio, kind, status, client, phone, destination, city, hotel, category, departure, back, due, sold, quoted_on, adults, children, quoted, sale_price, currency,
     commission, commission_currency, owner_id, owner_name, supplier, booking, reason, notes, paid, sold_precision) = row
    sale = kind == "sale"
    shown = {
        "folio": folio, "type": kind, "status": status, "client": client, "client_phone": phone, "destination": destination, "departure_city": city or None,
        "hotel": hotel or None, "hotel_category": category or None, "departure_date": _day(departure), "return_date": _day(back),
        "payment_due_date": _day(due), "booked_on" if sale else "quoted_on": _day(sold if sale else quoted_on), "adults": adults, "children": children,
        "price": _money(sale_price if sale else quoted), "currency": currency, "supplier": supplier or None, "booking_number": booking or None,
        "salesperson": owner_name, "closure_reason": reason, "notes": notes or None,
    }
    if sale and sold_precision == "month":
        shown["booked_on_is_month"] = True   # only the month is known: said as a month, never as the first of it
    if sale and quoted is not None and quoted != sale_price:
        shown["quoted_price"] = _money(quoted)
    if sale and status == "active":
        shown["paid"], shown["balance"] = _money(paid), _money(Decimal(sale_price or 0) - Decimal(paid))
    shown["commission"] = _money(commission) if _can_see_commission(user, owner_id) else f"({OWN_ONLY})"
    if commission is not None and _can_see_commission(user, owner_id):
        shown["commission_currency"] = commission_currency or currency    # a commission in pesos on a sale in dollars is said in pesos
    return op_id, shown


def search_operations(conn, user: User, *, client: str | None = None, destination: str | None = None, type: str | None = None, status: str | None = None,
                      folio_number: int | None = None, booking_number: str | None = None, date_field: str | None = None, date_from: date | None = None,
                      date_to: date | None = None, operation_id: int | None = None) -> dict:
    """Up to `MAX_ROWS` operations of the franchise, best match first, with how many there were in total (`total`). `operation_id` (used when the person chose one from a
    list) pins the search to that record. Every filter is optional and only ever a bound parameter."""
    tenant_id = user["tenant_id"]
    where, params = ["o.tenant_id = %(tenant)s"], {"tenant": tenant_id, "threshold": MATCH_THRESHOLD, "limit": MAX_ROWS}
    if permissions.only_person(user) is not None:        # without `see_all` a person reads only the operations they registered (document 44)
        where.append("o.vendedor_id = %(only)s")
        params["only"] = user["salesperson_id"]
    score = "0::numeric"
    if operation_id is not None:
        where.append("o.id = %(operation_id)s")
        params["operation_id"] = operation_id
    if client:
        where.append(f"{_name_match('c.name', 'client')} >= %(threshold)s")
        params["client"] = client
        score = _name_match("c.name", "client")
    if destination:
        where.append(f"{_name_match('o.destination', 'destination')} >= %(threshold)s")
        params["destination"] = destination
    if type in ("quote", "sale"):
        where.append("o.type = %(type)s")
        params["type"] = type
    if status in ("active", "cancelled", "lost"):
        where.append("o.status = %(status)s")
        params["status"] = status
    if folio_number is not None:
        where.append("o.folio_number = %(folio)s")
        params["folio"] = folio_number
    if booking_number:
        where.append("lower(o.booking_number) = lower(%(booking)s)")
        params["booking"] = booking_number
    column = DATE_COLUMN.get(date_field or "", None)
    if column and date_from:
        where.append(f"{column} >= %(date_from)s")
        params["date_from"] = date_from
    if column and date_to:
        where.append(f"{column} <= %(date_to)s")
        params["date_to"] = date_to
    sql = (f"SELECT {_OPERATION_COLUMNS}, count(*) OVER () FROM operations o JOIN clients c ON c.id = o.client_id LEFT JOIN vendedores v ON v.id = o.vendedor_id "
           f"WHERE {' AND '.join(where)} ORDER BY {score} DESC, (o.status = 'active') DESC, o.folio_number DESC NULLS LAST, o.id DESC LIMIT %(limit)s")   # the order of the list the person reads (document 07, update 2026-10-03)
    with as_reader(conn, tenant_id) as reader, reader.cursor() as cur:
        cur.execute(sql, params)
        found = cur.fetchall()
    rows = [_operation_row(user, row[:-1]) for row in found]
    total = found[0][-1] if found else 0
    searched = {key: value for key, value in {"type": type if type in ("quote", "sale") else None, "status": status if status in ("active", "cancelled", "lost") else None, "client": client or None,
                "destination": destination or None, "folio": folio_number, "booking_number": booking_number or None}.items() if value is not None}   # what was asked, so an EMPTY answer can say it (2026-10-16)
    found_period = {"from": date_from.isoformat() if date_from else None, "to": date_to.isoformat() if date_to else None} if column and (date_from or date_to) else None
    return {"tool": "search_operations", "total": total, "shown": len(rows), "operations": [shown for _, shown in rows], "ids": [op_id for op_id, _ in rows],
            "searched": searched, **({"period": found_period} if found_period else {})}


def operation_detail(conn, user: User, operation_id: int) -> dict | None:
    """One operation with its flights, passengers and payments (what "what time does Javier leave?" and "what payments does Julian have?" need), or None if it is not in the franchise.
    The payments come from `active_payments`, never from `payments` (a corrected one would be counted with its replacement); the balance is still `search_operations`' own figure."""
    found = search_operations(conn, user, operation_id=operation_id)
    if not found["operations"]:
        return None
    zone = ZoneInfo(user["timezone"])
    with as_reader(conn, user["tenant_id"]) as reader, reader.cursor() as cur:
        cur.execute("SELECT leg, airline, number, origin, destination, departs_at, arrives_at FROM flights WHERE operation_id = %s AND tenant_id = %s "
                    "ORDER BY departs_at NULLS LAST, id LIMIT 10", (operation_id, user["tenant_id"]))
        flights = cur.fetchall()
        cur.execute("SELECT name, type, age, is_primary FROM passengers WHERE operation_id = %s AND tenant_id = %s ORDER BY is_primary DESC, id LIMIT 10",
                    (operation_id, user["tenant_id"]))
        passengers = cur.fetchall()
        cur.execute("SELECT amount, currency, original_amount, original_currency, date FROM active_payments WHERE operation_id = %s AND tenant_id = %s ORDER BY date, id LIMIT 20",
                    (operation_id, user["tenant_id"]))
        payments = cur.fetchall()

    def local(moment: datetime | None) -> str | None:
        return moment.astimezone(zone).strftime("%Y-%m-%d %H:%M") if moment else None

    operation = found["operations"][0]
    operation["flights"] = [{"leg": leg, "airline": airline or None, "number": number or None, "from": origin or None, "to": to or None, "departs": local(departs),
                             "arrives": local(arrives)} for leg, airline, number, origin, to, departs, arrives in flights]
    operation["passengers"] = [{"name": name, "type": kind, "age": age, "primary": primary} for name, kind, age, primary in passengers]
    operation["payments"] = [{"amount": _money(amount), "currency": currency, "paid_in": _money(original) if original is not None else None, "paid_currency": original_currency,
                              "date": _day(when)} for amount, currency, original, original_currency, when in payments]
    return {"tool": "search_operations", "total": 1, "shown": 1, "operations": [operation], "ids": [operation_id]}


# ---- aggregate_summary ----

METRICS = ("commissions", "payments_due", "upcoming_trips", "conversion", "sales_by_period")


def month_bounds(today: date) -> tuple[date, date]:
    first = today.replace(day=1)
    return first, (first.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)


def _by_currency(rows) -> list[dict]:
    return [{"currency": currency, "total": _money(total), "count": count} for currency, total, count in rows]


def _only_operation(cur, from_where: str, params: dict) -> int | None:
    """The id of the operation a figure comes from, if it comes from exactly ONE ("1 venta"); else None. It is what "de qué vendedor es" after "cuánto llevo de comisión" means:
    the operation in focus (document 20, section 1) is the only candidate the figure offers. Never shown to the model (`query_flow` strips `focus_id`)."""
    cur.execute(f"SELECT o.id {from_where} LIMIT 2", params)
    ids = cur.fetchall()
    return ids[0][0] if len(ids) == 1 else None


# A period with no bounds, for the metrics that make sense over the whole history; for the other two (what is owed, what travels soon) «all time» means what it already means.
EVERYTHING = (date(1900, 1, 1), date(2999, 12, 31))
ALL_TIME_METRICS = ("commissions", "sales_by_period", "conversion")


def aggregate_summary(conn, user: User, metric: str, *, date_from: date | None, date_to: date | None, today: date, whose: str | None = None, all_time: bool = False) -> dict:
    """One of the five figures of document 20, section 4, for a period. Defaults when the person named none: this month (commissions, conversion, sales), the next 30 days
    (upcoming trips) and EVERYTHING still owed, overdue first (payments due: "what payments are pending" means all of it, not only what falls in the next days; a period narrows
    it). The period actually used travels in the result so the answer can say it."""
    if metric not in METRICS:
        raise ValueError(f"unknown metric {metric!r}")
    tenant_id, person = user["tenant_id"], user["salesperson_id"]
    month_from, month_to = month_bounds(today)
    all_time = all_time and metric in ALL_TIME_METRICS and not (date_from or date_to)
    if metric == "upcoming_trips":
        date_from, date_to = date_from or today, date_to or today + timedelta(days=DEFAULT_WINDOW_DAYS)
    elif metric == "payments_due":
        pass  # no bounds by default: what is overdue is due, and what is not yet due is still owed
    elif all_time:
        date_from, date_to = EVERYTHING          # the whole history (document 07, 2026-10-08): a question for «todo el tiempo» used to fall back to this month and answer for it
    else:
        date_from, date_to = date_from or month_from, date_to or month_to
    period = {"all_time": True} if all_time and metric in ALL_TIME_METRICS else {"from": _day(date_from), "to": _day(date_to)}
    out: dict = {"tool": "aggregate_summary", "metric": metric, "period": period}
    params = {"tenant": tenant_id, "from": date_from, "to": date_to, "person": person, "limit": MAX_ROWS}
    mine_only = permissions.only_person(user) is not None       # no `see_all`: every figure below is of THEIR operations only (document 44)
    own = " AND o.vendedor_id = %(person)s" if mine_only else ""
    with as_reader(conn, tenant_id) as reader, reader.cursor() as cur:
        if metric == "sales_by_period":
            cur.execute("SELECT currency, sum(sale_price), count(*) FROM operations o WHERE o.tenant_id = %(tenant)s AND o.type = 'sale' AND o.status = 'active' "
                        f"AND o.sale_date BETWEEN %(from)s AND %(to)s{own} GROUP BY currency ORDER BY currency", params)
            out["sales"] = _by_currency(cur.fetchall())
            out["focus_id"] = _only_operation(cur, "FROM operations o WHERE o.tenant_id = %(tenant)s AND o.type = 'sale' AND o.status = 'active' "
                                                   f"AND o.sale_date BETWEEN %(from)s AND %(to)s{own}", params)
            cur.execute("SELECT count(*) FROM operations o WHERE o.tenant_id = %(tenant)s AND o.type = 'sale' AND o.status = 'cancelled' "
                        f"AND o.sale_date BETWEEN %(from)s AND %(to)s{own}", params)
            out["cancelled_sales"] = cur.fetchone()[0]
        elif metric == "commissions":
            # "how much do I have" is the asker's OWN commission, for everyone including the owner; the owner also gets the franchise's (CST-05), kept apart so a question about
            # "mine" is never answered with the franchise's total (found in the first real use: it told the owner it had no separate total for them).
            base = ("FROM operations o WHERE o.tenant_id = %(tenant)s AND o.type = 'sale' AND o.status = 'active' AND o.sale_date BETWEEN %(from)s AND %(to)s")
            cur.execute(f"SELECT COALESCE(o.commission_currency, o.currency) AS cur, sum(o.commission), count(*) {base} AND o.vendedor_id = %(person)s GROUP BY 1 ORDER BY 1", params)
            out["yours"] = _by_currency(cur.fetchall())
            all_commissions = permissions.has(user, permissions.SEE_COMMISSIONS)       # the owner, or a person the owner let see them
            out["focus_id"] = _only_operation(cur, base + ("" if all_commissions and whose == "franchise" else " AND o.vendedor_id = %(person)s"), params)
            if all_commissions:
                cur.execute(f"SELECT COALESCE(o.commission_currency, o.currency) AS cur, sum(o.commission), count(*) {base} GROUP BY 1 ORDER BY 1", params)
                franchise = _by_currency(cur.fetchall())
                # The owner's franchise total is said only when it adds something: they ASKED about the franchise (`whose`), or it differs from their own.
                # A salesperson never gets it.
                if whose == "franchise" or franchise != out["yours"]:
                    out["franchise"] = franchise
                    cur.execute("SELECT v.nombre, o.vendedor_id = %(person)s, o.currency, sum(o.commission) FROM operations o LEFT JOIN vendedores v ON v.id = o.vendedor_id "
                                "WHERE o.tenant_id = %(tenant)s AND o.type = 'sale' AND o.status = 'active' AND o.sale_date BETWEEN %(from)s AND %(to)s "
                                "GROUP BY o.vendedor_id, v.nombre, o.currency ORDER BY sum(o.commission) DESC LIMIT %(limit)s", params)
                    out["by_salesperson"] = [{"salesperson": name, "you": bool(mine), "currency": currency, "total": _money(total)}
                                             for name, mine, currency, total in cur.fetchall()]
        elif metric == "payments_due":
            base = ("FROM operations o JOIN clients c ON c.id = o.client_id CROSS JOIN LATERAL (SELECT COALESCE(sum(p.amount), 0) AS paid FROM active_payments p "
                    "WHERE p.operation_id = o.id) pd WHERE o.tenant_id = %(tenant)s AND o.type = 'sale' AND o.status = 'active' AND o.sale_price > pd.paid "
                    f"AND (%(to)s::date IS NULL OR o.payment_due_date <= %(to)s){own}")
            cur.execute(f"SELECT o.currency, sum(o.sale_price - pd.paid), count(*) {base} GROUP BY o.currency ORDER BY o.currency", params)
            out["owed"] = _by_currency(cur.fetchall())
            cur.execute(f"SELECT o.folio_number, c.name, o.destination, o.payment_due_date, o.currency, o.sale_price - pd.paid {base} ORDER BY o.payment_due_date NULLS LAST, o.id "
                        "LIMIT %(limit)s", params)
            out["operations"] = [{"folio": folio, "client": client, "destination": destination, "payment_due_date": _day(due), "currency": currency,
                                  "balance": _money(balance), "overdue": due is not None and due < today} for folio, client, destination, due, currency, balance in cur.fetchall()]
            out["total"] = sum(item["count"] for item in out["owed"])
            out["focus_id"] = _only_operation(cur, base, params)
        elif metric == "upcoming_trips":
            base = ("FROM operations o JOIN clients c ON c.id = o.client_id WHERE o.tenant_id = %(tenant)s AND o.type = 'sale' AND o.status = 'active' "
                    f"AND o.departure_date BETWEEN %(from)s AND %(to)s{own}")
            cur.execute(f"SELECT o.folio_number, c.name, o.destination, o.departure_date, o.return_date {base} ORDER BY o.departure_date, o.id LIMIT %(limit)s", params)
            out["operations"] = [{"folio": folio, "client": client, "destination": destination, "departure_date": _day(departs), "return_date": _day(back)}
                                 for folio, client, destination, departs, back in cur.fetchall()]
            cur.execute(f"SELECT count(*) {base}", params)
            out["total"] = cur.fetchone()[0]
            out["focus_id"] = _only_operation(cur, base, params)
        else:  # conversion: of the operations that started as a quote in the period and are CLOSED (a sale or lost), how many are sales; the open ones stay out until they close (the usual win rate, 2026-10-06)
            cur.execute("SELECT count(*), count(*) FILTER (WHERE type = 'sale'), count(*) FILTER (WHERE type = 'quote' AND status = 'active'), "
                        "count(*) FILTER (WHERE type = 'quote' AND status = 'lost') FROM operations o WHERE o.tenant_id = %(tenant)s AND o.quote_date BETWEEN %(from)s AND %(to)s "
                        "AND COALESCE(o.closure_reason, '') <> '" + ALTERNATIVE_CHOSEN_REASON + "' AND NOT " + alternatives.HIDDEN_ALTERNATIVE + own,   # a trip with several options counts once (document 06)
                        params)
            quoted, converted, still_open, lost = cur.fetchone()
            out.update({"quotes_made": quoted, "converted": converted, "still_open": still_open, "lost": lost,
                        "rate_percent": None if quoted - still_open == 0 else int((Decimal(converted) * 100 / Decimal(quoted - still_open)).quantize(Decimal("1")))})
    return out


# ---- look_up_supplier ----

def look_up_supplier(conn, user: User, *, supplier: str | None = None, person: str | None = None) -> dict:
    """Suppliers of the franchise (not the deleted ones) with their contacts, by the supplier's name or by a contact's name. Everyone may read the directory (document 02)."""
    tenant_id = user["tenant_id"]
    params = {"tenant": tenant_id, "threshold": MATCH_THRESHOLD, "limit": MAX_ROWS}
    where = ["s.tenant_id = %(tenant)s", "s.deleted_at IS NULL"]
    if supplier:
        where.append(f"{_name_match('s.name', 'supplier')} >= %(threshold)s")
        params["supplier"] = supplier
    if person:
        where.append("EXISTS (SELECT 1 FROM supplier_contacts k WHERE k.supplier_id = s.id AND k.deleted_at IS NULL AND "
                     f"{_name_match('k.name', 'person')} >= %(threshold)s)")
        params["person"] = person
    with as_reader(conn, tenant_id) as reader, reader.cursor() as cur:
        cur.execute(f"SELECT s.id, s.name, count(*) OVER () FROM suppliers s WHERE {' AND '.join(where)} ORDER BY s.name LIMIT %(limit)s", params)
        found = cur.fetchall()
        suppliers = []
        for supplier_id, name, _ in found:
            cur.execute("SELECT name, phone_e164, email FROM supplier_contacts WHERE supplier_id = %s AND tenant_id = %s AND deleted_at IS NULL ORDER BY id LIMIT %s",
                        (supplier_id, tenant_id, MAX_ROWS))
            suppliers.append({"supplier": name, "contacts": [{"name": n, "phone": phone, "email": email} for n, phone, email in cur.fetchall()]})
    return {"tool": "look_up_supplier", "total": found[0][2] if found else 0, "shown": len(suppliers), "suppliers": suppliers}


__all__ = ["MAX_ROWS", "METRICS", "aggregate_summary", "as_reader", "look_up_supplier", "month_bounds", "operation_detail", "search_operations"]
