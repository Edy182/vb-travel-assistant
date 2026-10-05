# -*- coding: utf-8 -*-
"""What the panel's CRM screens ask for, answered from the staff bot's database (Edgar, 2026-10-04: «que en la UI se vean nuestros clientes reales»).

The panel (Next.js, `frontend/`) never stores anything: each tab asks a server for its list. Until now that server was the old Flask app, which reads the old CRM tables (`ventas`, `clientes`, ...). The staff bot writes
to ANOTHER database (`operations`, `clients`, ...), so what Gisela and Edgar register by WhatsApp was invisible to the panel. This module answers the same questions, with the SAME shape of data (so the panel does
not change), from the new tables. Seven calls: `/api/crm/ventas`, `clientes`, `comisiones`, `reportes`, `proximos`, the documents of a sale, and one document (download and delete).

**Who may ask:** whoever has a session. The login stays in the old app (it already knows the franchise door and each person's door); this service only READS that session, signed with the same secret
(`PANEL_SESSION_SECRET`, a reference to the old app's `SECRET_KEY`). The tenant ids and the salesperson ids are the same in both databases (`provision.copy_franchises` copies them with their ids), so a session
made by the old app means the same franchise here. Without the secret the routes are not registered at all: off by default.

**Mapping of the old vocabulary** (what the panel knows) to the new one: `vendida` = a sale that is active, `cotizada` = a quote that is active, `cancelada` = a sale cancelled or a quote lost. The reports leave
out what was closed as «Error de captura» (a duplicate was never an opportunity), as the old report did.

**Declared deviations (document 06):** (1) the panel's session is the franchise's, not a person's, so the rule of the bot «a commission is seen only by who registered it or the franchise owner» is NOT applied
here; the old panel did not apply it either. (2) Sums add amounts of different currencies together, as the old panel did. Both are to be decided with Edgar.

Nothing in this file imports `langgraph` or `langchain`.
"""
from __future__ import annotations

import mimetypes
from datetime import date, datetime
from decimal import Decimal
from functools import wraps

from flask import Response, jsonify, redirect, session

ESTATUS = ("CASE WHEN o.type = 'sale' AND o.status = 'active' THEN 'vendida' WHEN o.type = 'quote' AND o.status = 'active' THEN 'cotizada' ELSE 'cancelada' END")
MOTIVO_ERROR_CAPTURA = "Error de captura"
PAID = "COALESCE((SELECT sum(p.amount) FROM active_payments p WHERE p.operation_id = o.id AND p.tenant_id = o.tenant_id), 0)"
TIPO = {"itinerary": "itinerario", "quote": "cotizacion", "voucher": "voucher", "payment_proof": "comprobante", "id_document": "identificacion", "passport": "pasaporte", "other": "otro"}
MAX_SALES = 500
MAX_CLIENTS = 200


def _jsonable(value):
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    return value


def _rows(cur) -> list[dict]:
    names = [d[0] for d in cur.description]
    return [{name: _jsonable(value) for name, value in zip(names, row)} for row in cur.fetchall()]


def sales(conn, tenant_id: int, limit: int = MAX_SALES) -> list[dict]:
    with conn.cursor() as cur:
        cur.execute(f"""
            SELECT o.id, o.folio_number AS folio, c.name AS cliente_nombre, COALESCE(c.phone_e164, '') AS cliente_telefono, COALESCE(v.nombre, '') AS vendedor_nombre,
                   o.destination AS destino, COALESCE(o.hotel, '') AS hotel, o.departure_date AS fecha_ida, o.return_date AS fecha_vuelta,
                   COALESCE(o.sale_price, o.quoted_price) AS precio_venta, o.cost AS costo, o.commission AS comision, COALESCE(o.commission_currency, o.currency) AS moneda_comision, o.currency AS moneda,
                   COALESCE(o.supplier_name, '') AS proveedor, COALESCE(o.booking_number, '') AS numero_reserva, {ESTATUS} AS estatus, COALESCE(o.notes, '') AS notas,
                   o.created_at, o.sale_date AS fecha_cierre, {PAID} AS abonado, o.payment_due_date AS fecha_limite_pago, COALESCE(o.closure_reason, '') AS motivo_cancelacion
            FROM operations o
            JOIN clients c ON c.id = o.client_id AND c.tenant_id = o.tenant_id
            LEFT JOIN vendedores v ON v.id = o.vendedor_id AND v.tenant_id = o.tenant_id
            WHERE o.tenant_id = %s
            ORDER BY o.created_at DESC
            LIMIT %s""", (tenant_id, limit))
        return _rows(cur)


def clients(conn, tenant_id: int, limit: int = MAX_CLIENTS) -> list[dict]:
    with conn.cursor() as cur:
        cur.execute("""
            SELECT c.id, c.name AS nombre, COALESCE(c.phone_e164, '') AS telefono, COALESCE(c.email, '') AS email,
                   count(o.id) AS viajes,
                   count(o.id) FILTER (WHERE o.type = 'sale' AND o.status = 'active') AS vendidos,
                   (SELECT COALESCE(jsonb_object_agg(t.moneda, t.total), '{}'::jsonb)
                      FROM (SELECT x.currency AS moneda, sum(x.sale_price) AS total FROM operations x
                            WHERE x.client_id = c.id AND x.tenant_id = c.tenant_id AND x.type = 'sale' AND x.status = 'active' GROUP BY 1) t) AS vendido_por_moneda,
                   max(o.created_at) AS ultimo
            FROM clients c
            LEFT JOIN operations o ON o.client_id = c.id AND o.tenant_id = c.tenant_id
            WHERE c.tenant_id = %s
            GROUP BY c.id, c.name, c.phone_e164, c.email
            ORDER BY max(o.created_at) DESC NULLS LAST, c.name
            LIMIT %s""", (tenant_id, limit))
        return _rows(cur)


def commissions(conn, tenant_id: int, months: int = 12) -> list[dict]:
    """What was earned by month and by person: only sales that are active (a quote is not a commission yet and a cancelled sale stopped being one)."""
    with conn.cursor() as cur:
        cur.execute("""
            SELECT to_char(date_trunc('month', COALESCE(o.sale_date, o.created_at::date)), 'YYYY-MM') AS mes, COALESCE(s.nombre, 'Sin asignar') AS staff,
                   o.currency AS moneda, COALESCE(o.commission_currency, o.currency) AS moneda_comision, count(*) AS viajes, COALESCE(sum(o.sale_price), 0) AS vendido, COALESCE(sum(o.commission), 0) AS comision
            FROM operations o
            LEFT JOIN vendedores s ON s.id = o.vendedor_id AND s.tenant_id = o.tenant_id
            WHERE o.tenant_id = %s AND o.type = 'sale' AND o.status = 'active'
              AND COALESCE(o.sale_date, o.created_at::date) >= (date_trunc('month', now()) - (%s || ' months')::interval)::date
            GROUP BY 1, 2, 3, 4
            ORDER BY 1 DESC, comision DESC""", (tenant_id, months))
        return _rows(cur)


def report(conn, tenant_id: int) -> dict:
    """How many were quoted, how many closed and why they fell. What was closed as a data-entry error is in none of the three counts and is returned apart."""
    with conn.cursor() as cur:
        cur.execute(f"""
            SELECT {ESTATUS} AS estatus, count(*) AS n
            FROM operations o WHERE o.tenant_id = %s AND o.closure_reason IS DISTINCT FROM %s
            GROUP BY 1""", (tenant_id, MOTIVO_ERROR_CAPTURA))
        by_status = _rows(cur)
        cur.execute(f"""
            SELECT {ESTATUS} AS estatus, o.currency AS moneda, COALESCE(sum(COALESCE(o.sale_price, o.quoted_price)), 0) AS monto
            FROM operations o WHERE o.tenant_id = %s AND o.closure_reason IS DISTINCT FROM %s
            GROUP BY 1, 2""", (tenant_id, MOTIVO_ERROR_CAPTURA))
        amounts: dict[str, dict[str, float]] = {}
        for row in _rows(cur):   # an amount is never added across currencies: each status carries one total per currency
            amounts.setdefault(row["estatus"], {})[row["moneda"]] = row["monto"]
        for row in by_status:
            row["monto_por_moneda"] = amounts.get(row["estatus"], {})
        cur.execute("""
            SELECT COALESCE(NULLIF(o.closure_reason, ''), 'Sin motivo') AS motivo, count(*) AS n
            FROM operations o WHERE o.tenant_id = %s AND o.status IN ('cancelled', 'lost') AND o.closure_reason IS DISTINCT FROM %s
            GROUP BY 1 ORDER BY n DESC""", (tenant_id, MOTIVO_ERROR_CAPTURA))
        reasons = _rows(cur)
        cur.execute("SELECT count(*) FROM operations WHERE tenant_id = %s AND closure_reason = %s", (tenant_id, MOTIVO_ERROR_CAPTURA))
        entry_errors = cur.fetchone()[0]
        cur.execute(f"""
            SELECT to_char(date_trunc('month', COALESCE(o.sale_date, o.quote_date, o.created_at::date)), 'YYYY-MM') AS mes,
                   count(*) FILTER (WHERE {ESTATUS} = 'vendida') AS vendidas,
                   count(*) FILTER (WHERE {ESTATUS} = 'cotizada') AS cotizadas,
                   count(*) FILTER (WHERE {ESTATUS} = 'cancelada') AS canceladas
            FROM operations o WHERE o.tenant_id = %s AND o.closure_reason IS DISTINCT FROM %s
            GROUP BY 1 ORDER BY 1 DESC LIMIT 12""", (tenant_id, MOTIVO_ERROR_CAPTURA))
        by_month = _rows(cur)
    return {"por_estatus": by_status, "motivos": reasons, "por_mes": by_month, "errores_captura": entry_errors}


def upcoming(conn, tenant_id: int, days: int = 30) -> dict:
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
                   o.commission AS comision, COALESCE(o.commission_currency, o.currency) AS moneda_comision, o.currency AS moneda
            FROM operations o JOIN clients c ON c.id = o.client_id AND c.tenant_id = o.tenant_id
            WHERE o.tenant_id = %s AND o.type = 'sale' AND o.status = 'active' AND o.departure_date IS NOT NULL AND o.departure_date >= CURRENT_DATE
            ORDER BY o.departure_date""", (tenant_id,))
        leaving = _rows(cur)
    return {"por_liquidar": to_settle, "por_salir": leaving}


def documents_of(conn, tenant_id: int, operation_id: int) -> list[dict]:
    with conn.cursor() as cur:
        cur.execute("""
            SELECT d.id, d.type, d.file_name, d.created_at FROM documents d
            WHERE d.operation_id = %s AND d.tenant_id = %s AND d.status = 'attached' ORDER BY d.created_at DESC""", (operation_id, tenant_id))
        return [{"id": i, "tipo": TIPO.get(kind, "otro"), "nombre_archivo": name, "created_at": _jsonable(created), "descarga": f"/api/crm/documentos/{i}"} for i, kind, name, created in cur.fetchall()]


def register(app, *, db, storage, secret: str) -> None:
    """Adds the routes to the web app. `db()` gives the request's connection. `secret` is the old app's session secret: with it, this app reads the sessions that app creates."""
    app.secret_key = secret
    app.config.setdefault("SESSION_COOKIE_SAMESITE", "Lax")

    def needs_session(view):
        @wraps(view)
        def guarded(*args, **kwargs):
            if not session.get("authenticated") or not session.get("tenant_id"):
                return jsonify({"error": "Unauthorized"}), 401
            return view(session["tenant_id"], *args, **kwargs)
        return guarded

    @app.get("/api/crm/ventas")
    @needs_session
    def crm_sales(tenant_id):
        return jsonify({"ventas": sales(db(), tenant_id)})

    @app.get("/api/crm/clientes")
    @needs_session
    def crm_clients(tenant_id):
        return jsonify({"clientes": clients(db(), tenant_id)})

    @app.get("/api/crm/comisiones")
    @needs_session
    def crm_commissions(tenant_id):
        return jsonify({"comisiones": commissions(db(), tenant_id)})

    @app.get("/api/crm/reportes")
    @needs_session
    def crm_report(tenant_id):
        return jsonify(report(db(), tenant_id))

    @app.get("/api/crm/proximos")
    @needs_session
    def crm_upcoming(tenant_id):
        return jsonify(upcoming(db(), tenant_id))

    @app.get("/api/crm/ventas/<int:operation_id>/documentos")
    @needs_session
    def crm_documents(tenant_id, operation_id):
        return jsonify({"documentos": documents_of(db(), tenant_id, operation_id)})

    def _document(conn, tenant_id: int, document_id: int):
        with conn.cursor() as cur:
            cur.execute("SELECT id, file_name, mime, url, storage_key FROM documents WHERE id = %s AND tenant_id = %s AND status = 'attached'", (document_id, tenant_id))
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
