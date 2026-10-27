# -*- coding: utf-8 -*-
"""What the panel's CRM screens ask for, answered from the staff bot's database (Edgar, 2026-10-04: «que en la UI se vean nuestros clientes reales»).

The panel (Next.js, `frontend/`) never stores anything: each tab asks a server for its list. Until now that server was the old Flask app, which reads the old CRM tables (`ventas`, `clientes`, ...). The staff bot writes
to ANOTHER database (`operations`, `clients`, ...), so what Gisela and Edgar register by WhatsApp was invisible to the panel. This module answers the same questions, with the SAME shape of data (so the panel does
not change), from the new tables. Seven calls: `/api/crm/ventas`, `clientes`, `comisiones`, `reportes`, `proximos`, the documents of a sale, and one document (download and delete).

**Who may ask:** whoever has a session. The login stays in the old app (it already knows the franchise door and each person's door); this service only READS that session, signed with the same secret
(`PANEL_SESSION_SECRET`, a reference to the old app's `SECRET_KEY`). The tenant ids and the salesperson ids are the same in both databases (`provision.copy_franchises` copies them with their ids), so a session
made by the old app means the same franchise here. Without the secret the routes are not registered at all: off by default.

**Mapping of the old vocabulary** (what the panel knows) to the new one: `vendida` = a sale that is active, `cotizada` = a quote that is active, `perdida` = a quote lost (not sold), `cancelada` = a sale cancelled (2026-10-06: before it was one word, `cancelada`, for both). The reports leave
out what was closed as «Error de captura» (a duplicate was never an opportunity), as the old report did.

**Declared deviations (document 06):** (1) the panel's session is the franchise's, not a person's, so the rule of the bot «a commission is seen only by who registered it or the franchise owner» is NOT applied
here; the old panel did not apply it either. (2) Sums add amounts of different currencies together, as the old panel did. Both are to be decided with Edgar.

Nothing in this file imports `langgraph` or `langchain`.
"""
from __future__ import annotations

import mimetypes
import os
import re
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from functools import wraps

from flask import Response, jsonify, redirect, request, session

from staff_bot_v2 import alternatives, permissions
from staff_bot_v2.contracts import ALTERNATIVE_CHOSEN_REASON
from staff_bot_v2.nodes.change_tools import load_operation
from staff_bot_v2.nodes.write_operation import similar_clients
from staff_bot_v2.panel_create import CreateProblem, choose_option, create_operation
from staff_bot_v2 import panel_commission
from staff_bot_v2.panel_links import LinkProblem, add_link, delete_link, list_links, update_link
from staff_bot_v2.panel_edit import EditProblem, close, edit_operation, edit_view, reactivate, set_client_phone
from staff_bot_v2.panel_reminders import reminders_of, resend_now
from staff_bot_v2.rates import Rates

ESTATUS = ("CASE WHEN o.type = 'sale' AND o.status = 'active' THEN 'vendida' WHEN o.type = 'quote' AND o.status = 'active' THEN 'cotizada' "
           "WHEN o.type = 'quote' THEN 'perdida' ELSE 'cancelada' END")   # 2026-10-06: a quote that was not sold is «perdida», a sale that fell through is «cancelada» (it used to be one word for both)
MOTIVO_ERROR_CAPTURA = "Error de captura"
MOTIVO_OPCION_ELEGIDA = ALTERNATIVE_CHOSEN_REASON   # 2026-10-12: the options of a trip that were not chosen are not lost sales: out of the reports like «Error de captura»
# What the reports leave out: the two reasons above, and every open quote of a trip except its latest (a trip with several options counts ONCE: document 06, «Alternatives of one trip»). Two `%s`: the two reasons.
FUERA_DE_REPORTES = "COALESCE(o.closure_reason, '') NOT IN (%s, %s) AND NOT " + alternatives.HIDDEN_ALTERNATIVE
PAID = "COALESCE((SELECT sum(p.amount) FROM active_payments p WHERE p.operation_id = o.id AND p.tenant_id = o.tenant_id), 0)"
TIPO = {"itinerary": "itinerario", "quote": "cotizacion", "voucher": "voucher", "payment_proof": "comprobante", "id_document": "identificacion", "passport": "pasaporte", "other": "otro"}
MAX_SALES = 500
MAX_CLIENTS = 200
MAX_SUPPLIERS = 500


def _jsonable(value):
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    return value


def _rows(cur) -> list[dict]:
    names = [d[0] for d in cur.description]
    return [{name: _jsonable(value) for name, value in zip(names, row)} for row in cur.fetchall()]


def _sales_rows(conn, tenant_id: int, limit: int = MAX_SALES, person: int | None = None) -> list[dict]:
    """`fecha_cierre` is the BOOKING day of the row: the sale date, and for a quote its quote date (it was only the sale date, so a quote fell to the day it was typed and showed in the month it was registered, not in the month it
    was made: 2026-10-06). The panel groups and filters by it."""
    with conn.cursor() as cur:
        cur.execute(f"""
            SELECT o.id, o.folio_number AS folio, c.name AS cliente_nombre, COALESCE(c.phone_e164, '') AS cliente_telefono, COALESCE(v.nombre, '') AS vendedor_nombre, o.vendedor_id AS vendedor_id,
                   o.destination AS destino, COALESCE(o.hotel, '') AS hotel, o.departure_date AS fecha_ida, o.return_date AS fecha_vuelta,
                   COALESCE(o.sale_price, o.quoted_price) AS precio_venta, o.cost AS costo, o.commission AS comision, COALESCE(o.commission_currency, o.currency) AS moneda_comision, o.currency AS moneda,
                   COALESCE(o.supplier_name, '') AS proveedor, COALESCE(o.booking_number, '') AS numero_reserva, {ESTATUS} AS estatus, COALESCE(o.notes, '') AS notas,
                   o.created_at, COALESCE(o.sale_date, o.quote_date) AS fecha_cierre, o.sale_date_precision AS precision_fecha, {PAID} AS abonado, o.payment_due_date AS fecha_limite_pago, COALESCE(o.closure_reason, '') AS motivo_cancelacion,
                   (o.type = 'sale' AND o.status = 'active' AND o.commission IS NULL) AS falta_comision,
                   (o.type = 'sale' AND o.status = 'active' AND o.supplier_id IS NULL AND COALESCE(o.supplier_name, '') = '') AS falta_proveedor,
                   (COALESCE(o.closure_reason, '') = '{ALTERNATIVE_CHOSEN_REASON}' OR {alternatives.HIDDEN_ALTERNATIVE}) AS opcion_oculta,
                   COALESCE(o.alternative_of, o.id) AS grupo_viaje,
                   COALESCE((SELECT sum(r.amount) FROM active_commission_receipts r WHERE r.operation_id = o.id AND r.tenant_id = o.tenant_id), 0) AS comision_cobrada
            FROM operations o
            JOIN clients c ON c.id = o.client_id AND c.tenant_id = o.tenant_id
            LEFT JOIN vendedores v ON v.id = o.vendedor_id AND v.tenant_id = o.tenant_id
            WHERE o.tenant_id = %s AND (%s::int IS NULL OR o.vendedor_id = %s)
            ORDER BY o.created_at DESC
            LIMIT %s""", (tenant_id, person, person, limit))
        return _rows(cur)


def _clients_rows(conn, tenant_id: int, limit: int = MAX_CLIENTS) -> list[dict]:
    """`ultimo`: the booking day of the client's latest operation (the sale date, else the quote date, else the day it was registered: the same «booking day» the reports use). It was the day it was
    REGISTERED, which for a past sale loaded later is the day of the loading and not when the client bought (2026-10-06, Edgar). Any operation counts, a quote and a closed one too.
    `viajes` counts a trip ONCE, like the reports do (2026-10-17): what they leave out (a data entry error, the options of a trip that were not chosen, every open option but the latest) is not a trip of the client.
    `ultima_compra`: the booking day of the latest ACTIVE sale, for the stage. `abiertas`: its open quotes, for the stage (it is taken out of the row before the API sends it)."""
    with conn.cursor() as cur:
        cur.execute(f"""
            SELECT c.id, c.name AS nombre, COALESCE(c.phone_e164, '') AS telefono, COALESCE(c.email, '') AS email,
                   count(o.id) AS viajes,
                   count(o.id) FILTER (WHERE o.type = 'sale' AND o.status = 'active') AS vendidos,
                   count(o.id) FILTER (WHERE o.type = 'quote' AND o.status = 'active') AS abiertas,
                   (SELECT COALESCE(jsonb_object_agg(t.moneda, t.total), '{{}}'::jsonb)
                      FROM (SELECT x.currency AS moneda, sum(x.sale_price) AS total FROM operations x
                            WHERE x.client_id = c.id AND x.tenant_id = c.tenant_id AND x.type = 'sale' AND x.status = 'active' GROUP BY 1) t) AS vendido_por_moneda,
                   max(COALESCE(o.sale_date, o.quote_date, o.created_at::date)) AS ultimo,
                   max(COALESCE(o.sale_date, o.created_at::date)) FILTER (WHERE o.type = 'sale' AND o.status = 'active') AS ultima_compra
            FROM clients c
            LEFT JOIN operations o ON o.client_id = c.id AND o.tenant_id = c.tenant_id AND {FUERA_DE_REPORTES}
            WHERE c.tenant_id = %s
            GROUP BY c.id, c.name, c.phone_e164, c.email
            ORDER BY max(COALESCE(o.sale_date, o.quote_date, o.created_at::date)) DESC NULLS LAST, c.name
            LIMIT %s""", (MOTIVO_ERROR_CAPTURA, MOTIVO_OPCION_ELEGIDA, tenant_id, limit))
        return _rows(cur)


def _commission_rows(conn, tenant_id: int, months: int = 12) -> list[dict]:
    """What was earned by month and by person: only sales that are active (a quote is not a commission yet and a cancelled sale stopped being one)."""
    with conn.cursor() as cur:
        cur.execute("""
            SELECT to_char(date_trunc('month', COALESCE(o.sale_date, o.created_at::date)), 'YYYY-MM') AS mes, COALESCE(s.nombre, 'Sin asignar') AS staff,
                   o.currency AS moneda, COALESCE(o.commission_currency, o.currency) AS moneda_comision, count(*) AS viajes, COALESCE(sum(o.sale_price), 0) AS vendido, COALESCE(sum(o.commission), 0) AS comision,
                   COALESCE(sum((SELECT COALESCE(sum(r.amount), 0) FROM active_commission_receipts r WHERE r.operation_id = o.id AND r.tenant_id = o.tenant_id)), 0) AS cobrada
            FROM operations o
            LEFT JOIN vendedores s ON s.id = o.vendedor_id AND s.tenant_id = o.tenant_id
            WHERE o.tenant_id = %s AND o.type = 'sale' AND o.status = 'active'
              AND COALESCE(o.sale_date, o.created_at::date) >= (date_trunc('month', now()) - (%s || ' months')::interval)::date
            GROUP BY 1, 2, 3, 4
            ORDER BY 1 DESC, comision DESC""", (tenant_id, months))
        return _rows(cur)


BOOKED_DAY = "COALESCE(o.sale_date, o.quote_date, o.created_at::date)"
REPORT_MONTHS = (3, 6, 12)


def _since(months: int | None = None, start: date | None = None, end: date | None = None) -> tuple[str, tuple]:
    """The filter of the report by the booking day of the operation: the last `months` CALENDAR months (this one and the ones before it), or an explicit range `start`..`end` (either end may be missing); nothing, no
    filter (all the history). The same filter goes to EVERY number of the screen: before, only the table by month was cut and the cards, the bar and the reasons stayed whole."""
    clause, args = "", []
    if months:
        clause, args = f" AND {BOOKED_DAY} >= (date_trunc('month', CURRENT_DATE) - make_interval(months => %s))::date", [months - 1]
    if start:
        clause, args = clause + f" AND {BOOKED_DAY} >= %s", [*args, start]
    if end:
        clause, args = clause + f" AND {BOOKED_DAY} <= %s", [*args, end]
    return clause, tuple(args)


def _report_rows(conn, tenant_id: int, months: int | None = None, start: date | None = None, end: date | None = None) -> dict:
    """How many were quoted, how many closed and why they fell. What was closed as a data-entry error is in none of the three counts and is returned apart. `months` or `start`..`end`: only that period."""
    since, since_args = _since(months, start, end)
    with conn.cursor() as cur:
        cur.execute(f"""
            SELECT {ESTATUS} AS estatus, count(*) AS n
            FROM operations o WHERE o.tenant_id = %s AND {FUERA_DE_REPORTES}{since}
            GROUP BY 1""", (tenant_id, MOTIVO_ERROR_CAPTURA, MOTIVO_OPCION_ELEGIDA, *since_args))
        by_status = _rows(cur)
        cur.execute(f"""
            SELECT {ESTATUS} AS estatus, o.currency AS moneda, COALESCE(sum(COALESCE(o.sale_price, o.quoted_price)), 0) AS monto
            FROM operations o WHERE o.tenant_id = %s AND {FUERA_DE_REPORTES}{since}
            GROUP BY 1, 2""", (tenant_id, MOTIVO_ERROR_CAPTURA, MOTIVO_OPCION_ELEGIDA, *since_args))
        amounts: dict[str, dict[str, float]] = {}
        for row in _rows(cur):   # an amount is never added across currencies: each status carries one total per currency
            amounts.setdefault(row["estatus"], {})[row["moneda"]] = row["monto"]
        for row in by_status:
            row["monto_por_moneda"] = amounts.get(row["estatus"], {})
        cur.execute(f"""
            SELECT COALESCE(NULLIF(o.closure_reason, ''), 'Sin motivo') AS motivo, count(*) AS n
            FROM operations o WHERE o.tenant_id = %s AND o.status IN ('cancelled', 'lost') AND {FUERA_DE_REPORTES}{since}
            GROUP BY 1 ORDER BY n DESC""", (tenant_id, MOTIVO_ERROR_CAPTURA, MOTIVO_OPCION_ELEGIDA, *since_args))
        reasons = _rows(cur)
        cur.execute(f"SELECT count(*) FROM operations o WHERE o.tenant_id = %s AND o.closure_reason = %s{since}", (tenant_id, MOTIVO_ERROR_CAPTURA, *since_args))
        entry_errors = cur.fetchone()[0]
        cur.execute(f"""
            SELECT to_char(date_trunc('month', COALESCE(o.sale_date, o.quote_date, o.created_at::date)), 'YYYY-MM') AS mes,
                   count(*) FILTER (WHERE {ESTATUS} = 'vendida') AS vendidas,
                   count(*) FILTER (WHERE {ESTATUS} = 'cotizada') AS cotizadas,
                   count(*) FILTER (WHERE {ESTATUS} = 'perdida') AS perdidas,
                   count(*) FILTER (WHERE {ESTATUS} = 'cancelada') AS canceladas
            FROM operations o WHERE o.tenant_id = %s AND {FUERA_DE_REPORTES}{since}
            GROUP BY 1 ORDER BY 1 DESC LIMIT 60""", (tenant_id, MOTIVO_ERROR_CAPTURA, MOTIVO_OPCION_ELEGIDA, *since_args))
        by_month = _rows(cur)
    return {"por_estatus": by_status, "motivos": reasons, "por_mes": by_month, "errores_captura": entry_errors}


def _upcoming_rows(conn, tenant_id: int, days: int = 30) -> dict:
    """What needs attention: payments that fall due and trips that leave. Only sales that are active."""
    with conn.cursor() as cur:
        cur.execute(f"""
            SELECT o.id, o.folio_number AS folio, c.name AS cliente_nombre, o.destination AS destino, o.sale_price AS precio_venta, o.currency AS moneda,
                   o.payment_due_date AS fecha_limite_pago, {PAID} AS abonado
            FROM operations o JOIN clients c ON c.id = o.client_id AND c.tenant_id = o.tenant_id
            WHERE o.tenant_id = %s AND o.type = 'sale' AND o.status = 'active' AND o.payment_due_date IS NOT NULL
              AND o.payment_due_date <= CURRENT_DATE + %s AND {PAID} < COALESCE(o.sale_price, 0)
            ORDER BY o.payment_due_date""", (tenant_id, days))
        to_settle = _rows(cur)
        cur.execute("""
            SELECT o.id, o.folio_number AS folio, c.name AS cliente_nombre, o.destination AS destino, o.departure_date AS fecha_ida, o.sale_price AS precio_venta,
                   o.commission AS comision, COALESCE(o.commission_currency, o.currency) AS moneda_comision, o.currency AS moneda, o.vendedor_id AS vendedor_id
            FROM operations o JOIN clients c ON c.id = o.client_id AND c.tenant_id = o.tenant_id
            WHERE o.tenant_id = %s AND o.type = 'sale' AND o.status = 'active' AND o.departure_date IS NOT NULL AND o.departure_date >= CURRENT_DATE
            ORDER BY o.departure_date""", (tenant_id,))
        leaving = _rows(cur)
    return {"por_liquidar": to_settle, "por_salir": leaving}


# ---- the estimated equivalent in pesos (Edgar, 2026-10-04): next to every amount in another currency, marked as an estimate by the panel ----

def _iso_day(value: str | None) -> date | None:
    """A date from the query string (YYYY-MM-DD); an invalid one is no filter, never an error."""
    try:
        return date.fromisoformat(value) if value else None
    except ValueError:
        return None


def _day(value) -> date | None:
    return date.fromisoformat(str(value)[:10]) if value else None


def _factor(rates: Rates | None, currency: str | None, day) -> float | None:
    """MXN per unit of `currency` on the booking day, for the panel to show «≈ … MXN est.»; None for pesos (nothing to convert) and when there is no rate."""
    if rates is None or currency in (None, "MXN"):
        return None
    found = rates.mxn_per(currency, _day(day))
    return None if found is None else float(found)


def _total_mxn(rates: Rates | None, parts) -> float | None:
    """The sum in pesos of (amount, currency, day) parts, or None when ANY of them has no rate: a total in pesos is shown only when every amount in it has one."""
    if rates is None:
        return None
    total = Decimal(0)
    for amount, currency, day in parts:
        if amount is None:
            continue
        estimate = rates.estimate(amount, currency, _day(day))
        if estimate is None:
            return None
        total += estimate
    return float(total)


def _real_pesos(conn, tenant_id: int) -> dict[int, tuple[Decimal, Decimal]]:
    """operation id -> (the pesos REALLY paid, what those payments covered in the sale's currency). A payment that came in pesos says it itself (`original_amount`, `original_currency`), so that part of a
    sale is exact; only what is left to pay is estimated (Edgar, 2026-10-04: telling the bot the pesos of a payment turns «est.» into a real figure)."""
    with conn.cursor() as cur:
        cur.execute("SELECT operation_id, sum(original_amount), sum(amount) FROM active_payments WHERE tenant_id = %s AND original_currency = 'MXN' GROUP BY operation_id", (tenant_id,))
        return {op: (pesos, covered) for op, pesos, covered in cur.fetchall()}


def _price_mxn(rates: Rates | None, price, currency: str | None, day, real: tuple[Decimal, Decimal]) -> tuple[Decimal | None, Decimal]:
    """(the price in pesos, the exact part of it). The pesos really paid count as they are; the rest of the price is estimated at the rate of the booking day. None when that rest has no rate."""
    if price is None:
        return Decimal(0), Decimal(0)
    price = Decimal(str(price))
    if currency in (None, "MXN"):
        return price, price
    pesos, covered = real
    rest = max(price - covered, Decimal(0))
    if rest == 0:
        return pesos, pesos
    estimate = rates.estimate(rest, currency, _day(day)) if rates is not None else None
    return (None if estimate is None else pesos + estimate), pesos


def _prices_mxn(rates: Rates | None, parts) -> tuple[float | None, float]:
    """The sum of `_price_mxn` over (price, currency, day, real) parts: (total in pesos or None if any rest has no rate, the exact part)."""
    total, exact = Decimal(0), Decimal(0)
    for price, currency, day, real in parts:
        part, sure = _price_mxn(rates, price, currency, day, real)
        exact += sure
        if part is None:
            return None, float(exact)
        total += part
    return float(total), float(exact)


def _booking_days(conn, tenant_id: int, ids: list[int]) -> dict[int, date]:
    with conn.cursor() as cur:
        cur.execute("SELECT id, COALESCE(sale_date, quote_date, created_at::date) FROM operations WHERE tenant_id = %s AND id = ANY(%s)", (tenant_id, ids))
        return dict(cur.fetchall())


def sales(conn, tenant_id: int, limit: int = MAX_SALES, rates: Rates | None = None, person: int | None = None) -> list[dict]:
    """`person`: a staff member's own id: only the operations THEY registered (2026-10-06). None: the whole franchise."""
    rows = _sales_rows(conn, tenant_id, limit, person)
    real = _real_pesos(conn, tenant_id)
    for row in rows:
        row["pesos_pagados"], row["cubierto_en_pesos"] = (float(n) for n in real.get(row["id"], (0, 0)))
        day = row["fecha_cierre"] or row["created_at"]
        row["tipo_cambio"] = _factor(rates, row["moneda"], day)
        row["tipo_cambio_comision"] = _factor(rates, row["moneda_comision"], day)
        row["tipo_cambio_hoy"] = _factor(rates, row["moneda"], date.today())   # what is still to be paid is worth today's rate, not the rate of the day it was sold
    return rows


def upcoming(conn, tenant_id: int, days: int = 30, rates: Rates | None = None) -> dict:
    data = _upcoming_rows(conn, tenant_id, days)
    every = [*data["por_liquidar"], *data["por_salir"]]
    booked = _booking_days(conn, tenant_id, [row["id"] for row in every]) if every else {}
    for row in every:
        row["tipo_cambio"] = _factor(rates, row["moneda"], booked.get(row["id"]))
        row["tipo_cambio_comision"] = _factor(rates, row.get("moneda_comision"), booked.get(row["id"]))
        row["tipo_cambio_hoy"] = _factor(rates, row["moneda"], date.today())
    return data


def sales_without_commission(conn, tenant_id: int, months: int = 12) -> int:
    """How many active sales of the same window as `commissions` have NO commission recorded (a past sale saved with «sin dato»): they are in no total of that screen, so the screen says how many they are."""
    with conn.cursor() as cur:
        cur.execute("""SELECT count(*) FROM operations o WHERE o.tenant_id = %s AND o.type = 'sale' AND o.status = 'active' AND o.commission IS NULL
                       AND COALESCE(o.sale_date, o.created_at::date) >= (date_trunc('month', now()) - (%s || ' months')::interval)::date""", (tenant_id, months))
        return cur.fetchone()[0]


def commissions(conn, tenant_id: int, months: int = 12, rates: Rates | None = None) -> list[dict]:
    rows = _commission_rows(conn, tenant_id, months)
    with conn.cursor() as cur:
        cur.execute("""
            SELECT to_char(date_trunc('month', COALESCE(o.sale_date, o.created_at::date)), 'YYYY-MM'), COALESCE(s.nombre, 'Sin asignar'), o.currency,
                   COALESCE(o.commission_currency, o.currency), o.sale_price, o.commission, COALESCE(o.sale_date, o.created_at::date), o.id
            FROM operations o LEFT JOIN vendedores s ON s.id = o.vendedor_id AND s.tenant_id = o.tenant_id
            WHERE o.tenant_id = %s AND o.type = 'sale' AND o.status = 'active'
              AND COALESCE(o.sale_date, o.created_at::date) >= (date_trunc('month', now()) - (%s || ' months')::interval)::date""", (tenant_id, months))
        ops = cur.fetchall()
    real = _real_pesos(conn, tenant_id)
    for row in rows:
        mine = [o for o in ops if (o[0], o[1], o[2], o[3]) == (row["mes"], row["staff"], row["moneda"], row["moneda_comision"])]
        row["vendido_mxn_estimado"], row["vendido_mxn_exacto"] = _prices_mxn(rates, [(o[4], o[2], o[6], real.get(o[7], (Decimal(0), Decimal(0)))) for o in mine])
        row["comision_mxn_estimado"] = _total_mxn(rates, [(o[5], o[3], o[6]) for o in mine])
    return rows


# The stages of a client, the lifecycle of the travel CRM guides (prospect, first-time booker, repeat client, lapsed: https://atlasperk.com/guides/crm-automation-for-travel/segmentation/), from
# the ACTIVE sales and, for who has bought nothing, the open quotes. «Inactivo» is a client whose latest purchase is older than this; a year because a trip is bought about once a year. Heuristic, unmeasured: what would replace it is the
# gap between the first and the second purchase of the clients of the franchises.
INACTIVE_AFTER_DAYS = 365
MIN_SALES_FOR_RATE = 5


def client_stage(sold: int, last_purchase: str | None, today: date, *, open_quotes: int = 0, trips: int = 0) -> str:
    """Who has bought nothing is a prospect while something of theirs is open; once everything they had is closed without a sale (a lost quote, a cancelled sale) they are a LOST prospect, the way Zendesk Sell moves a contact
    to «Lost Prospect» when its deal is lost and back to «Current Prospect» when a new deal is opened (2026-10-21, Edgar: a client whose quotes were all lost still showed as prospect). A client with no operations at all
    stays a prospect."""
    if not sold:
        return "prospecto_perdido" if trips and not open_quotes else "prospecto"
    if last_purchase and (today - date.fromisoformat(last_purchase)).days > INACTIVE_AFTER_DAYS:
        return "inactivo"
    return "primera_compra" if sold == 1 else "recurrente"


def clients(conn, tenant_id: int, limit: int = MAX_CLIENTS, rates: Rates | None = None, today: date | None = None) -> list[dict]:
    rows = _clients_rows(conn, tenant_id, limit)
    today = today or date.today()
    for row in rows:
        row["etapa"] = client_stage(row["vendidos"], row["ultima_compra"], today, open_quotes=row.pop("abiertas"), trips=row["viajes"])
    with conn.cursor() as cur:
        cur.execute("SELECT client_id, currency, sale_price, COALESCE(sale_date, created_at::date), id FROM operations WHERE tenant_id = %s AND type = 'sale' AND status = 'active'", (tenant_id,))
        ops = cur.fetchall()
    real = _real_pesos(conn, tenant_id)
    for row in rows:
        row["vendido_mxn_estimado"], _ = _prices_mxn(rates, [(o[2], o[1], o[3], real.get(o[4], (Decimal(0), Decimal(0)))) for o in ops if o[0] == row["id"]])
    # What the franchise earns is the COMMISSION, not the sale (Edgar, 2026-10-17: the rest is not ours): each client's commission on its active sales, and, of its open quotes, the commission they would bring IF closed at the franchise's
    # average rate. Quotes carry no commission of their own (production 2026-10-17: 1 of 6 does), so that is an ESTIMATE, and it is given only with enough closed sales to take a rate from: with two it would be a number nobody can trust
    # (`MIN_SALES_FOR_RATE`, heuristic, unmeasured; what would replace it is how many sales it takes for the average to stop moving).
    with conn.cursor() as cur:
        cur.execute("""
            SELECT o.client_id, o.commission, COALESCE(o.commission_currency, o.currency), COALESCE(o.sale_date, o.created_at::date), o.sale_price, o.currency
            FROM operations o WHERE o.tenant_id = %s AND o.type = 'sale' AND o.status = 'active'""", (tenant_id,))
        closed = cur.fetchall()
        cur.execute(f"""
            SELECT o.client_id, o.currency, o.quoted_price, COALESCE(o.quote_date, o.created_at::date)
            FROM operations o
            WHERE o.tenant_id = %s AND o.type = 'quote' AND o.status = 'active' AND o.quoted_price IS NOT NULL AND {FUERA_DE_REPORTES}""", (tenant_id, MOTIVO_ERROR_CAPTURA, MOTIVO_OPCION_ELEGIDA))
        open_quotes = cur.fetchall()
    ratios = [float(c) / float(price) for _, c, cc, _, price, cur_ in closed if c is not None and price and cc == cur_]   # commission over price, only where both are in the same currency
    rate = sum(ratios) / len(ratios) if ratios else None
    enough = rate is not None and len(ratios) >= MIN_SALES_FOR_RATE
    for row in rows:
        mine = [o for o in closed if o[0] == row["id"]]
        by_currency: dict[str, float] = defaultdict(float)
        for _, commission, currency, _day, _price, _cur in mine:
            if commission is not None:
                by_currency[currency] += float(commission)
        row["comision_por_moneda"] = dict(by_currency)
        row["comision_mxn_estimado"] = _total_mxn(rates, [(c, cc, day) for _, c, cc, day, _p, _u in mine if c is not None])
        row["ventas_sin_comision"] = sum(1 for o in mine if o[1] is None)
        quotes = [q for q in open_quotes if q[0] == row["id"]]
        row["cotizaciones_abiertas"] = len(quotes)
        in_pesos = _total_mxn(rates, [(price, currency, day) for _, currency, price, day in quotes]) if enough else None
        row["comision_abierta_mxn_estimada"] = round(in_pesos * rate, 2) if in_pesos is not None else (0.0 if not quotes and enough else None)
        row["tasa_comision"], row["ventas_para_tasa"] = rate, len(ratios)
    return rows


def suppliers(conn, tenant_id: int, limit: int = MAX_SUPPLIERS) -> list[dict]:
    """The franchise's supplier directory as the bot keeps it (document 12): each active supplier with its active contacts, by name. Plain reference information: no operations, no figures. Everyone in the franchise may read it
    (document 02: the bot answers it to anyone), so the route asks for a session only."""
    with conn.cursor() as cur:
        cur.execute("SELECT id, name FROM suppliers WHERE tenant_id = %s AND deleted_at IS NULL ORDER BY name, id LIMIT %s", (tenant_id, limit))
        found = cur.fetchall()
        cur.execute("SELECT supplier_id, name, phone_e164, email FROM supplier_contacts WHERE tenant_id = %s AND deleted_at IS NULL ORDER BY id", (tenant_id,))
        contacts: dict[int, list[dict]] = defaultdict(list)
        for supplier_id, name, phone, email in cur.fetchall():
            contacts[supplier_id].append({"nombre": name, "telefono": phone, "correo": email})
    conn.rollback()
    return [{"id": supplier_id, "nombre": name, "contactos": contacts.get(supplier_id, [])} for supplier_id, name in found]


def report(conn, tenant_id: int, rates: Rates | None = None, months: int | None = None, start: date | None = None, end: date | None = None) -> dict:
    data = _report_rows(conn, tenant_id, months, start, end)
    since, since_args = _since(months, start, end)
    with conn.cursor() as cur:
        cur.execute(f"""
            SELECT {ESTATUS}, o.currency, COALESCE(o.sale_price, o.quoted_price), {BOOKED_DAY}, o.id
            FROM operations o WHERE o.tenant_id = %s AND {FUERA_DE_REPORTES}{since}""", (tenant_id, MOTIVO_ERROR_CAPTURA, MOTIVO_OPCION_ELEGIDA, *since_args))
        ops = cur.fetchall()
    real = _real_pesos(conn, tenant_id)
    for row in data["por_estatus"]:
        row["monto_mxn_estimado"], _ = _prices_mxn(rates, [(o[2], o[1], o[3], real.get(o[4], (Decimal(0), Decimal(0)))) for o in ops if o[0] == row["estatus"]])
    return data


def documents_of(conn, tenant_id: int, operation_id: int, person: int | None = None, *, sensitive_viewer: int | None = None) -> list[dict]:
    """`person`: only the documents of that person's operations. `sensitive_viewer`: the ID documents and passports are listed only for the operations that person registered (document 44, DOC-14); None lists them all."""
    with conn.cursor() as cur:
        cur.execute("""
            SELECT d.id, d.type, d.file_name, d.created_at FROM documents d
            WHERE d.operation_id = %s AND d.tenant_id = %s AND d.status = 'attached'
              AND (%s::int IS NULL OR EXISTS (SELECT 1 FROM operations o WHERE o.id = d.operation_id AND o.tenant_id = d.tenant_id AND o.vendedor_id = %s))
              AND (%s::int IS NULL OR NOT d.sensitive OR EXISTS (SELECT 1 FROM operations o WHERE o.id = d.operation_id AND o.tenant_id = d.tenant_id AND o.vendedor_id = %s))
            ORDER BY d.created_at DESC""", (operation_id, tenant_id, person, person, sensitive_viewer, sensitive_viewer))
        return [{"id": i, "tipo": TIPO.get(kind, "otro"), "nombre_archivo": name, "created_at": _jsonable(created), "descarga": f"/api/crm/documentos/{i}"} for i, kind, name, created in cur.fetchall()]


# ---- the Staff Bot monitor (Edgar, 2026-10-05): the conversations of the franchises' people with this bot, for the administrator ----

# What the bot says when it did not do what was asked: the count of these is the number that tells whether the understanding is failing in real use (the baseline of 2026-10-05 was counted by hand).
FALLBACK = r"^(No estoy seguro|No lo hice|No pude|No encontr)"
MAX_TEAM_CHATS = 100
MAX_TRANSCRIPT = 300
PREVIEW_LENGTH = 200
# One row per message of either direction. A button tap is shown as «[botón] Confirmar», a file or a voice note as «[audio]»; a bot message that is a button question carries the labels of its buttons.
_MESSAGES = """
    SELECT tenant_id, vendedor_id, created_at, 'user' AS role,
           COALESCE('[botón] ' || (attachment->'button'->>'label'), NULLIF(text, ''), '[' || source || ']') AS content, NULL::jsonb AS buttons, false AS fallback,
           NULL::text AS template, NULL::jsonb AS variables
    FROM inbox WHERE vendedor_id IS NOT NULL
  UNION ALL
    SELECT tenant_id, vendedor_id, created_at, 'bot', COALESCE(body->>'body', body->>'url', type), body->'buttons', COALESCE(body->>'body', '') ~* %(fallback)s, template, variables
    FROM outbox"""


def template_shown(content: str | None, template: str | None, variables: dict | None, buttons: list | None) -> tuple[str, list]:
    """(what the monitor shows, the labels of its buttons). A message that went out as a WhatsApp TEMPLATE has no body of its own in the outbox, only the template's name and its variables: it used to be shown as the bare word
    «template» (2026-10-13, Edgar: the reminder sent to Gisela at one o'clock «no se ve» in her chat). It is shown with the text the template has, the variables filled in, and its buttons; a template we do not have the text of
    (the notices that never went out as free text) is shown as its name and its variables, never as an empty word."""
    if not template:
        return content or "", [b.get("label", "") for b in (buttons or []) if isinstance(b, dict)]
    from staff_bot_v2 import notify   # lazy: the panel does not need the clock unless a chat has a template in it
    values = {str(k): str(v) for k, v in (variables or {}).items()}
    known = notify.FREE_TEXT_IN_WINDOW.get(template)
    if known is None:
        return f"[plantilla {template}] " + " · ".join(values[k] for k in sorted(values)), []
    text = re.sub(r"\{\{(\d+)\}\}", lambda m: values.get(m.group(1), ""), known[0])
    return f"[plantilla] {text}", [label for label, _ in known[1]]


def team_conversations(conn, since: datetime | None = None) -> list[dict]:
    """One entry per person who has talked to the bot, across franchises (the administrator's view): how many messages, how many of the bot's answers were a fallback, when was the last one and the last two lines.
    `since` (the administrator's «contar desde ahora»): `fallos` counts only the fallbacks from that moment on and `fallos_antes` the ones before it, which are still in the chat. Nothing is deleted: a count that
    starts again, with the history behind it, is what lets a fix be measured against what there was."""
    with conn.cursor() as cur:
        cur.execute(f"""
            WITH m AS ({_MESSAGES})
            SELECT t.id, t.name, v.id, v.nombre, COALESCE(v.whatsapp, ''), count(*), count(*) FILTER (WHERE m.role = 'user'),
                   count(*) FILTER (WHERE m.fallback AND (%(since)s::timestamptz IS NULL OR m.created_at >= %(since)s::timestamptz)),
                   count(*) FILTER (WHERE m.fallback AND %(since)s::timestamptz IS NOT NULL AND m.created_at < %(since)s::timestamptz), max(m.created_at)
            FROM m JOIN vendedores v ON v.id = m.vendedor_id AND v.tenant_id = m.tenant_id JOIN tenants t ON t.id = m.tenant_id
            GROUP BY t.id, t.name, v.id, v.nombre, v.whatsapp
            ORDER BY max(m.created_at) DESC LIMIT %(limit)s""", {"fallback": FALLBACK, "since": since, "limit": MAX_TEAM_CHATS})
        chats = cur.fetchall()
        cur.execute(f"""
            WITH m AS ({_MESSAGES}), ranked AS (SELECT m.*, row_number() OVER (PARTITION BY tenant_id, vendedor_id ORDER BY created_at DESC) AS n FROM m)
            SELECT tenant_id, vendedor_id, created_at, role, content, template, variables FROM ranked WHERE n <= 2 ORDER BY created_at""", {"fallback": FALLBACK})
        previews: dict[tuple[int, int], list[dict]] = defaultdict(list)
        for tenant, person, at, role, content, template, variables in cur.fetchall():
            previews[(tenant, person)].append({"role": role, "content": template_shown(content, template, variables, None)[0][:PREVIEW_LENGTH], "ts": at.isoformat()})
    return [{"tenant_id": tenant, "franquicia": franchise, "vendedor_id": person, "nombre": name, "whatsapp_fin": re.sub(r"\D", "", phone)[-4:], "mensajes": total, "mensajes_persona": from_person,
             "fallos": fallbacks, "fallos_antes": before, "ultimo": last.isoformat(), "vista_previa": previews.get((tenant, person), [])}
            for tenant, franchise, person, name, phone, total, from_person, fallbacks, before, last in chats]


REOPEN_WINDOW_MINUTES = 10   # the monitor's screen asks again every few seconds: the same administrator opening the same chat within this time is ONE access
MAX_ACCESS_LOG = 200


def record_monitor_access(conn, admin_id: int | None, admin_name: str, tenant_id: int, salesperson_id: int, person_name: str) -> None:
    """A line of the audit trail: this administrator opened this person's conversation (2026-10-13, Edgar). Called BEFORE the conversation is returned and it is not swallowed: if the access cannot be recorded, the
    conversation is not shown (the point of a trail is that nobody reads without leaving a trace)."""
    with conn.cursor() as cur:
        cur.execute("""
            INSERT INTO monitor_access_log (admin_id, admin_name, tenant_id, vendedor_id, person_name)
            SELECT %(a)s, %(an)s, %(t)s, %(p)s, %(pn)s
            WHERE NOT EXISTS (SELECT 1 FROM monitor_access_log WHERE admin_id IS NOT DISTINCT FROM %(a)s AND admin_name = %(an)s AND tenant_id = %(t)s AND vendedor_id = %(p)s
                              AND opened_at > now() - make_interval(mins => %(w)s))""",
                    {"a": admin_id, "an": admin_name, "t": tenant_id, "p": salesperson_id, "pn": person_name, "w": REOPEN_WINDOW_MINUTES})
    conn.commit()


def monitor_accesses(conn, limit: int = MAX_ACCESS_LOG) -> list[dict]:
    """The last accesses, newest first: who opened whose conversation, of which franchise, and when."""
    with conn.cursor() as cur:
        cur.execute("""
            SELECT l.opened_at, l.admin_name, COALESCE(t.name, ''), l.person_name FROM monitor_access_log l LEFT JOIN tenants t ON t.id = l.tenant_id
            ORDER BY l.opened_at DESC, l.id DESC LIMIT %s""", (limit,))
        rows = cur.fetchall()
    return [{"at": at.isoformat(), "administrador": admin or "(sin nombre)", "franquicia": franchise, "persona": person} for at, admin, franchise, person in rows]


def team_transcript(conn, tenant_id: int, salesperson_id: int) -> dict | None:
    """The last `MAX_TRANSCRIPT` messages of one person with the bot, oldest first, or None when that person does not exist in that franchise."""
    with conn.cursor() as cur:
        cur.execute("SELECT v.nombre, t.name FROM vendedores v JOIN tenants t ON t.id = v.tenant_id WHERE v.id = %s AND v.tenant_id = %s", (salesperson_id, tenant_id))
        who = cur.fetchone()
        if who is None:
            return None
        cur.execute(f"""
            WITH m AS ({_MESSAGES})
            SELECT created_at, role, content, buttons, fallback, template, variables FROM m WHERE tenant_id = %(t)s AND vendedor_id = %(p)s ORDER BY created_at DESC LIMIT %(n)s""",
                    {"fallback": FALLBACK, "t": tenant_id, "p": salesperson_id, "n": MAX_TRANSCRIPT})
        rows = cur.fetchall()
    messages = []
    for at, role, content, buttons, fallback, template, variables in reversed(rows):
        shown, labels = template_shown(content, template, variables, buttons)
        messages.append({"at": at.isoformat(), "role": role, "content": shown, "botones": labels, "fallo": fallback})
    return {"nombre": who[0], "franquicia": who[1], "mensajes": messages}


def effective_tenant() -> tuple[int, bool]:
    """(the franchise the panel answers about, whether it is someone else's). A platform administrator who chose «Ver como» sees THAT franchise, read only (2026-10-06, Edgar); everyone else, their own."""
    viewing = session.get("ver_como") if session.get("is_admin") else None
    return (viewing or session["tenant_id"]), bool(viewing)


READ_ONLY_ERROR = "Solo lectura: estás viendo la franquicia de otra persona."
OWNERS_ONLY_ERROR = "Esto es solo para los dueños de la franquicia."


def staff_person() -> int | None:
    """The id of the STAFF member whose own work is all the panel may show them, or None when nothing is restricted (2026-10-06, Edgar: staff sees only what is theirs). Restricted only when the session says it plainly: a
    person who is not an owner (`es_dueno` is False). An owner, the franchise's own door, a platform administrator viewing another franchise and a session made by the OLD login (it has no such key) are not restricted:
    the last one keeps what it had until it expires. Staff sees their trips (and their documents) and nothing at franchise level: clients, commissions, reports and what is due are for owners."""
    if effective_tenant()[1] or session.get("es_dueno") is not False:
        return None
    return session.get("vendedor_id") or -1


@dataclass(frozen=True)
class Access:
    """What the person behind this panel session may see (document 44). `person` is the id of a RESTRICTED staff member (None for an owner, the franchise's own door, an administrator viewing another franchise: they
    see everything). The three switches are read from the database on every request, never kept in the session, so taking one away takes effect at once."""
    person: int | None
    see_all: bool = True
    see_commissions: bool = True
    see_sensitive_documents: bool = True

    @property
    def only_person(self) -> int | None:
        """The salesperson whose operations are all this session may list, or None."""
        return None if self.see_all else self.person

    @property
    def sensitive_viewer(self) -> int | None:
        return None if self.see_sensitive_documents else self.person


def access(conn, tenant_id: int) -> Access:
    person = staff_person()
    if person is None:
        return Access(None)
    with conn.cursor() as cur:
        granted = permissions.load(cur, tenant_id, person)
    conn.rollback()
    return Access(person, granted[permissions.SEE_ALL], granted[permissions.SEE_COMMISSIONS], granted[permissions.SEE_SENSITIVE_DOCUMENTS])


def mask_commissions(rows: list[dict], who: Access) -> list[dict]:
    """A person without `see_commissions` sees the commission, the cost and the margin of THEIR operations only; on the others' the values are removed (not just hidden by the screen) and `comision_oculta` says why."""
    if who.see_commissions or who.person is None:
        return rows
    for row in rows:
        if row.get("vendedor_id") != who.person:
            for key in ("comision", "moneda_comision", "costo", "tipo_cambio_comision", "comision_cobrada"):
                if key in row:
                    row[key] = None
            row["falta_comision"] = False
            row["comision_oculta"] = True
    return rows


def register(app, *, db, storage, secret: str, rates_fetch=None) -> None:
    """Adds the routes to the web app. `db()` gives the request's connection. `secret` is the old app's session secret: with it, this app reads the sessions that app creates."""
    app.secret_key = secret
    # `setdefault` did nothing here: Flask already has the key (as None), so the cookie went out WITHOUT SameSite until the test of 2026-10-08 caught it (document 42). Assigned now, unless something set it on purpose.
    if not app.config.get("SESSION_COOKIE_SAMESITE"):
        app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
    # The cookie only travels over https when PANEL_COOKIE_SECURE=1 (set in production, where the browser always reaches the panel through https; off by default so local development over http and the tests
    # keep working). HttpOnly is Flask's default.
    if os.environ.get("PANEL_COOKIE_SECURE") == "1":
        app.config["SESSION_COOKIE_SECURE"] = True

    def needs_session(view):
        @wraps(view)
        def guarded(*args, **kwargs):
            if not session.get("authenticated") or not session.get("tenant_id"):
                return jsonify({"error": "Unauthorized"}), 401
            tenant, viewing = effective_tenant()
            if viewing and request.method not in ("GET", "HEAD"):
                return jsonify({"error": READ_ONLY_ERROR}), 403   # looking is allowed, changing is not
            return view(tenant, *args, **kwargs)
        return guarded

    def owners_only(view):
        """The franchise-level screens (clients, commissions, reports, what is due) are for owners; a staff member has only their own trips."""
        @wraps(view)
        def guarded(*args, **kwargs):
            if staff_person() is not None:
                return jsonify({"error": OWNERS_ONLY_ERROR}), 403
            return view(*args, **kwargs)
        return guarded

    NOT_ALLOWED_ERROR = "No tienes permiso para ver esto. Pídeselo al dueño de la franquicia."

    def needs_all(view):
        """The franchise-level screens (clients, reports, what is due): an owner, or a staff member the owner let see everything (`see_all`)."""
        @wraps(view)
        def guarded(tenant_id, *args, **kwargs):
            if not access(db(), tenant_id).see_all:
                return jsonify({"error": NOT_ALLOWED_ERROR}), 403
            return view(tenant_id, *args, **kwargs)
        return guarded

    def needs_commissions(view):
        """The commissions screen: an owner, or a staff member the owner let see the franchise's commissions (`see_commissions`)."""
        @wraps(view)
        def guarded(tenant_id, *args, **kwargs):
            if not access(db(), tenant_id).see_commissions:
                return jsonify({"error": NOT_ALLOWED_ERROR}), 403
            return view(tenant_id, *args, **kwargs)
        return guarded

    @app.get("/api/crm/ventas")
    @needs_session
    def crm_sales(tenant_id):
        who = access(db(), tenant_id)
        return jsonify({"ventas": mask_commissions(sales(db(), tenant_id, rates=Rates(db(), rates_fetch), person=who.only_person), who)})

    @app.get("/api/crm/clientes")
    @needs_session
    @needs_all
    def crm_clients(tenant_id):
        return jsonify({"clientes": clients(db(), tenant_id, rates=Rates(db(), rates_fetch))})

    @app.get("/api/crm/proveedores")
    @needs_session
    def crm_suppliers(tenant_id):
        return jsonify({"proveedores": suppliers(db(), tenant_id)})

    # ---- the portal links (2026-10-25, Edgar): everyone in the franchise sees the buttons, only an owner changes them (`panel_links`) ----

    def _link_failed(problem: LinkProblem):
        return jsonify({"error": str(problem)}), problem.status

    @app.get("/api/crm/portales")
    @needs_session
    def crm_portals(tenant_id):
        return jsonify({"portales": list_links(db(), tenant_id)})

    @app.post("/api/crm/portales")
    @needs_session
    @owners_only
    def crm_add_portal(tenant_id):
        try:
            return jsonify({"portal": add_link(db(), tenant_id, request.get_json(silent=True) or {})}), 201
        except LinkProblem as problem:
            return _link_failed(problem)

    @app.patch("/api/crm/portales/<int:link_id>")
    @needs_session
    @owners_only
    def crm_change_portal(tenant_id, link_id):
        try:
            return jsonify({"portal": update_link(db(), tenant_id, link_id, request.get_json(silent=True) or {})})
        except LinkProblem as problem:
            return _link_failed(problem)

    @app.delete("/api/crm/portales/<int:link_id>")
    @needs_session
    @owners_only
    def crm_delete_portal(tenant_id, link_id):
        try:
            delete_link(db(), tenant_id, link_id)
        except LinkProblem as problem:
            return _link_failed(problem)
        return jsonify({"ok": True})

    @app.get("/api/crm/comisiones")
    @needs_session
    def crm_commissions(tenant_id):
        """What the franchise sold and earned by month and person. The Summary reads its sales and trips from here, so a person who may see everything (`see_all`) gets the rows too, with the commission amounts
        zeroed when they may not see the franchise's commissions (`see_commissions`); a person with neither gets nothing."""
        who = access(db(), tenant_id)
        if not (who.see_all or who.see_commissions):
            return jsonify({"error": NOT_ALLOWED_ERROR}), 403
        rows = commissions(db(), tenant_id, rates=Rates(db(), rates_fetch))
        if not who.see_commissions:
            for row in rows:
                row["comision"], row["comision_mxn_estimado"], row["cobrada"] = 0, 0, 0
            return jsonify({"comisiones": rows, "ventas_sin_comision": 0, "comisiones_ocultas": True})
        return jsonify({"comisiones": rows, "ventas_sin_comision": sales_without_commission(db(), tenant_id)})

    @app.get("/api/crm/reportes")
    @needs_session
    @needs_all
    def crm_report(tenant_id):
        months = request.args.get("meses", type=int)   # 3, 6 or 12: the last N calendar months
        start, end = (_iso_day(request.args.get("desde")), _iso_day(request.args.get("hasta")))   # or an explicit range; anything else (or nothing) is all the history
        return jsonify(report(db(), tenant_id, rates=Rates(db(), rates_fetch), months=months if months in REPORT_MONTHS else None, start=start, end=end))

    @app.get("/api/crm/recordatorios")
    @needs_session
    def crm_reminders(tenant_id):
        """Recordatorios: each person's own, the ones assigned to them and, for an owner, the ones they set for the team (document 11; `panel_reminders`). Read only: nobody sees another person's own agenda."""
        return jsonify({"recordatorios": reminders_of(db(), tenant_id, session.get("vendedor_id"))})

    @app.post("/api/crm/recordatorios/<int:reminder_id>/reenviar")
    @needs_session
    @owners_only
    def crm_reminder_resend(tenant_id, reminder_id):
        """«Reenviar ahora»: the owner sends again a reminder they set that went out and got no answer (`panel_reminders.resend_now`; the clock sends it within a minute)."""
        try:
            return jsonify(resend_now(db(), tenant_id, session.get("vendedor_id"), reminder_id, confirmed=bool((request.get_json(silent=True) or {}).get("confirmado"))))
        except EditProblem as problem:
            return _edit_failed(problem)

    @app.get("/api/crm/proximos")
    @needs_session
    @needs_all
    def crm_upcoming(tenant_id):
        who = access(db(), tenant_id)
        data = upcoming(db(), tenant_id, rates=Rates(db(), rates_fetch))
        data["por_salir"] = mask_commissions(data["por_salir"], who)
        return jsonify(data)

    @app.get("/api/crm/ventas/<int:operation_id>/documentos")
    @needs_session
    def crm_documents(tenant_id, operation_id):
        who = access(db(), tenant_id)
        return jsonify({"documentos": documents_of(db(), tenant_id, operation_id, who.only_person, sensitive_viewer=who.sensitive_viewer)})

    def _document(conn, tenant_id: int, document_id: int):
        who = access(conn, tenant_id)
        person, viewer = who.only_person, who.sensitive_viewer
        with conn.cursor() as cur:
            cur.execute("SELECT d.id, d.file_name, d.mime, d.url, d.storage_key FROM documents d WHERE d.id = %s AND d.tenant_id = %s AND d.status = 'attached' "
                        "AND (%s::int IS NULL OR EXISTS (SELECT 1 FROM operations o WHERE o.id = d.operation_id AND o.tenant_id = d.tenant_id AND o.vendedor_id = %s)) "
                        "AND (%s::int IS NULL OR NOT d.sensitive OR EXISTS (SELECT 1 FROM operations o WHERE o.id = d.operation_id AND o.tenant_id = d.tenant_id AND o.vendedor_id = %s))",
                        (document_id, tenant_id, person, person, viewer, viewer))
            return cur.fetchone()

    @app.get("/api/crm/documentos/<int:document_id>")
    @needs_session
    def crm_document(tenant_id, document_id):
        """Served through the session and never through a public link: a voucher carries a client's name, phone and sometimes passport data. The query filters by franchise, so a guessed id of another agency finds nothing."""
        found = _document(db(), tenant_id, document_id)
        if found is None:
            return jsonify({"error": "no encontrado"}), 404
        _, name, mime, url, key = found
        if url:
            return redirect(url)
        try:
            data = storage.get(tenant_id, key)
        except Exception:
            return jsonify({"error": "el archivo ya no esta disponible"}), 410
        safe_name = name.replace('"', "").replace("\r", " ").replace("\n", " ")
        return Response(data, mimetype=mime or mimetypes.guess_type(name)[0] or "application/octet-stream", headers={"Content-Disposition": f'inline; filename="{safe_name}"'})   # inline: the panel opens it in a tab to SEE it

    @app.delete("/api/crm/documentos/<int:document_id>")
    @needs_session
    @owners_only
    def crm_delete_document(tenant_id, document_id):
        """A real delete, like the old panel (a document attached by mistake is not a business fact worth keeping). The row first, the file after: if the file was already gone, the row is still cleaned."""
        conn = db()
        found = _document(conn, tenant_id, document_id)
        if found is None:
            return jsonify({"error": "no encontrado"}), 404
        key = found[4]
        try:
            with conn.cursor() as cur:
                cur.execute("DELETE FROM documents WHERE id = %s AND tenant_id = %s", (document_id, tenant_id))
            conn.commit()
        except Exception:
            conn.rollback()
            return jsonify({"error": "este documento está ligado a un abono y no se puede borrar desde aquí"}), 409
        if key:
            try:
                storage.delete(tenant_id, key)
            except Exception:
                pass
        return jsonify({"ok": True})

    # ---- editing from the panel (owners only, 2026-10-06, Edgar): the bot's own write, `panel_edit.py` ----

    def _edit_failed(problem: EditProblem):
        return jsonify({"error": str(problem), **problem.extra}), problem.status

    @app.post("/api/crm/operaciones")
    @needs_session
    def crm_create(tenant_id):
        """Registers a quote or a sale from the form (document 49), under the NAME of the person logged in and in their franchise, at any level: an owner or staff. Whoever has no person (the old franchise door) cannot:
        an operation always belongs to someone. The write is the bot's own (`panel_create`)."""
        person = session.get("vendedor_id")
        if not person:
            return jsonify({"error": "Entra con tu usuario de persona para registrar: una operación siempre es de alguien."}), 403
        try:
            return jsonify({"operacion": create_operation(db(), tenant_id, person, request.get_json(silent=True) or {}, only_person=access(db(), tenant_id).only_person)}), 201
        except CreateProblem as problem:
            return jsonify({"error": str(problem), **problem.extra}), problem.status

    @app.get("/api/crm/clientes/similares")
    @needs_session
    def crm_similar_clients(tenant_id):
        """The existing clients whose name is like the one being typed in the form, so the same one is picked instead of a duplicate created (the bot asks the same). A person who may see only their own operations is
        offered only their own clients (document 44)."""
        who = access(db(), tenant_id)
        found = similar_clients(db(), tenant_id, request.args.get("nombre", ""), request.args.get("telefono") or None, only_person=who.only_person)
        db().rollback()
        return jsonify({"clientes": [{"id": c.id, "nombre": c.name, "operaciones": c.operations, "ultimo_destino": c.last_destination} for c in found]})

    @app.get("/api/crm/ventas/<int:operation_id>/edicion")
    @needs_session
    @owners_only
    def crm_edit_view(tenant_id, operation_id):
        operation = load_operation(db(), tenant_id, operation_id)
        if operation is None:
            return jsonify({"error": "no encontrado"}), 404
        return jsonify({"operacion": edit_view(operation)})

    @app.patch("/api/crm/ventas/<int:operation_id>")
    @needs_session
    @owners_only
    def crm_edit(tenant_id, operation_id):
        try:
            return jsonify({"operacion": edit_operation(db(), tenant_id, session.get("vendedor_id"), operation_id, request.get_json(silent=True) or {})})
        except EditProblem as problem:
            return _edit_failed(problem)

    @app.patch("/api/crm/ventas/<int:operation_id>/telefono")
    @needs_session
    def crm_set_phone(tenant_id, operation_id):
        """The client's phone, by the operation's own salesperson or an owner (document 08, CMB-05): the rest of the edit is owners-only, a phone is not (the follow-up's WhatsApp button needs it)."""
        try:
            return jsonify(set_client_phone(db(), tenant_id, session.get("vendedor_id"), bool(session.get("es_dueno")), operation_id, request.get_json(silent=True) or {}))
        except EditProblem as problem:
            return _edit_failed(problem)

    @app.get("/api/crm/ventas/<int:operation_id>/comisiones-cobradas")
    @needs_session
    def crm_commission_receipts(tenant_id, operation_id):
        """The commission receipts of a sale (document 52): whoever registered it sees them, and so does whoever may see the franchise's commissions."""
        who = access(db(), tenant_id)
        try:
            return jsonify({"cobros": panel_commission.listing(db(), tenant_id, session.get("vendedor_id"), who.see_commissions, operation_id)})
        except EditProblem as problem:
            return _edit_failed(problem)

    @app.post("/api/crm/ventas/<int:operation_id>/comisiones-cobradas")
    @needs_session
    def crm_record_commission_receipt(tenant_id, operation_id):
        """«El mayorista ya me pagó esta comisión» (document 52): who registered the sale or an owner; the form is the confirmation."""
        try:
            return jsonify({"cobro": panel_commission.record(db(), tenant_id, session.get("vendedor_id"), bool(session.get("es_dueno")), operation_id, request.get_json(silent=True) or {})}), 201
        except EditProblem as problem:
            return _edit_failed(problem)

    @app.delete("/api/crm/comisiones-cobradas/<int:receipt_id>")
    @needs_session
    def crm_void_commission_receipt(tenant_id, receipt_id):
        try:
            return jsonify({"cobro": panel_commission.void(db(), tenant_id, session.get("vendedor_id"), bool(session.get("es_dueno")), receipt_id)})
        except EditProblem as problem:
            return _edit_failed(problem)

    @app.post("/api/crm/ventas/<int:operation_id>/elegir")
    @needs_session
    @owners_only
    def crm_choose_option(tenant_id, operation_id):
        """«Elegir esta opción»: the quote becomes the sale and the trip's other open options are closed, in one transaction (the chat's own conversion; `panel_create.choose_option`). Owners only, like editing and closing."""
        person = session.get("vendedor_id")
        if not person:
            return jsonify({"error": "Entra con tu usuario de persona: una venta siempre es de alguien."}), 403
        try:
            return jsonify({"operacion": choose_option(db(), tenant_id, person, bool(session.get("es_dueno")), operation_id, request.get_json(silent=True) or {})})
        except CreateProblem as problem:
            return jsonify({"error": str(problem), **problem.extra}), problem.status

    @app.post("/api/crm/ventas/<int:operation_id>/cerrar")
    @needs_session
    @owners_only
    def crm_close(tenant_id, operation_id):
        try:
            return jsonify({"operacion": close(db(), tenant_id, session.get("vendedor_id"), operation_id, request.get_json(silent=True) or {})})
        except EditProblem as problem:
            return _edit_failed(problem)

    @app.post("/api/crm/ventas/<int:operation_id>/reactivar")
    @needs_session
    @owners_only
    def crm_reactivate(tenant_id, operation_id):
        try:
            return jsonify({"operacion": reactivate(db(), tenant_id, session.get("vendedor_id"), operation_id, request.get_json(silent=True) or {})})
        except EditProblem as problem:
            return _edit_failed(problem)

    def needs_admin(view):
        """The Staff Bot monitor shows what the franchises' people write to the bot (a client's name, a phone, sometimes a passport number): only the platform's administrator, the same flag the old app puts in
        the session (`is_admin`) and that guards the old monitor. Read only: nothing here archives, edits or deletes."""
        @wraps(view)
        def guarded(*args, **kwargs):
            if not session.get("authenticated") or not session.get("tenant_id"):
                return jsonify({"error": "Unauthorized"}), 401
            if not session.get("is_admin"):
                return jsonify({"error": "Forbidden"}), 403
            return view(*args, **kwargs)
        return guarded

    @app.get("/api/crm/monitor")
    @needs_admin
    def crm_monitor():
        since = None
        if request.args.get("desde"):
            try:
                since = datetime.fromisoformat(request.args["desde"].replace("Z", "+00:00"))
            except ValueError:
                since = None   # a date that is not one counts everything, as without it
        return jsonify({"conversaciones": team_conversations(db(), since)})

    @app.get("/api/crm/monitor/<int:tenant_id>/<int:salesperson_id>")
    @needs_admin
    def crm_monitor_chat(tenant_id, salesperson_id):
        conn = db()
        chat = team_transcript(conn, tenant_id, salesperson_id)
        if chat is None:
            return jsonify({"error": "no encontrado"}), 404
        try:
            record_monitor_access(conn, session.get("vendedor_id"), session.get("vendedor_nombre") or "", tenant_id, salesperson_id, chat["nombre"])
        except Exception:   # nobody reads a conversation without leaving a trace: if the trace fails, the conversation is not shown
            conn.rollback()
            return jsonify({"error": "no se pudo registrar el acceso"}), 500
        return jsonify(chat), 200

    @app.get("/api/crm/monitor/accesos")
    @needs_admin
    def crm_monitor_accesses():
        return jsonify({"accesos": monitor_accesses(db())})
