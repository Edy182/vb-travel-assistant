# -*- coding: utf-8 -*-
"""What the panel's CRM screens ask for, answered from the staff bot's tables (`panel_api.py`). Through Flask's test client against a real Postgres. The SHAPE of each answer is the panel's own
(`frontend/src/components/tabla/*.tsx`, `reportes/page.tsx`): the keys are checked against what the screens read, because a missing key is a blank column in front of Gisela."""
from datetime import date, timedelta

import pytest
from flask import Flask, session

from staff_bot_v2.storage import LocalDiskStorage
from staff_bot_v2.tests._factories import make_document, make_salesperson, make_tenant
from staff_bot_v2.tests.test_convert_quote import quote
from staff_bot_v2.tests.test_query_tools import pay, set_dates
from staff_bot_v2.tests.test_turn import PDF
from staff_bot_v2.tests.test_webhook import BASE, TOKEN, conn, link_secret  # noqa: F401
from staff_bot_v2.webhook import create_app

SECRET = "the-old-apps-session-secret"
SALE_KEYS = {"id", "folio", "cliente_nombre", "cliente_telefono", "vendedor_nombre", "destino", "hotel", "fecha_ida", "fecha_vuelta", "precio_venta", "costo", "comision", "moneda_comision", "tipo_cambio", "tipo_cambio_comision", "tipo_cambio_hoy", "pesos_pagados", "cubierto_en_pesos", "moneda", "proveedor",
             "numero_reserva", "estatus", "notas", "created_at", "fecha_cierre", "abonado", "fecha_limite_pago", "motivo_cancelacion", "falta_comision", "falta_proveedor", "opcion_oculta", "grupo_viaje", "precision_fecha", "vendedor_id"}   # `Viaje` in columnas-viajes.tsx; `vendedor_id` lets the server hide the commission of somebody else's trip (document 44)
ROUTES = ["/api/crm/ventas", "/api/crm/clientes", "/api/crm/comisiones", "/api/crm/reportes", "/api/crm/reportes/cierre", "/api/crm/proximos", "/api/crm/ventas/1/documentos", "/api/crm/documentos/1"]


class Panel:
    def __init__(self, conn, tmp_path, *, secret=SECRET, rates_fetch=None):
        self.conn, self.storage = conn, LocalDiskStorage(tmp_path / "bucket")
        self.app = create_app(get_conn=lambda: conn, storage=self.storage, auth_token=TOKEN, public_base_url=BASE, panel_secret=secret, rates_fetch=rates_fetch)
        self.client = self.app.test_client()
        self.tenant = make_tenant(conn)
        self.person = make_salesperson(conn, self.tenant)

    def login(self, tenant=None):
        with self.client.session_transaction() as s:
            s["authenticated"], s["tenant_id"] = True, tenant or self.tenant
        return self

    def get(self, path):
        return self.client.get(path)


@pytest.fixture()
def panel(conn, tmp_path):
    return Panel(conn, tmp_path)


def sale(p, name, destination, **kw):
    return quote(p.conn, p.tenant, p.person, name, destination, kind="sale", **kw)


# ---- who may ask ----

def test_without_the_session_secret_the_routes_do_not_exist(conn, tmp_path):
    off = Panel(conn, tmp_path, secret="")
    assert off.get("/api/crm/ventas").status_code == 404


@pytest.mark.parametrize("path", ROUTES)
def test_without_a_session_every_route_answers_401(panel, path):
    assert panel.get(path).status_code == 401 and panel.client.delete("/api/crm/documentos/1").status_code == 401


def test_a_session_made_by_ANOTHER_app_with_the_same_secret_is_read(panel):
    """The login stays in the old app: it creates the cookie, this one only reads it."""
    old = Flask("old-panel")
    old.secret_key = SECRET

    @old.post("/login")
    def login():
        session["authenticated"], session["tenant_id"], session["vendedor_id"] = True, panel.tenant, panel.person
        return {"success": True}

    cookie = old.test_client()
    cookie.post("/login")
    jar = cookie.get_cookie("session")
    panel.client.set_cookie("session", jar.value)
    sale(panel, "Norma Beltrán Ríos", "Los Cabos")
    assert panel.get("/api/crm/ventas").status_code == 200 and len(panel.get("/api/crm/ventas").json["ventas"]) == 1


def test_the_session_cookie_is_httponly_samesite_and_secure_only_where_the_panel_is_reached_through_https(conn, tmp_path, monkeypatch):
    """Document 42: HttpOnly and SameSite=Lax always; Secure when `PANEL_COOKIE_SECURE=1` (production), off by default so development over http keeps working."""
    off = Panel(conn, tmp_path).app.config
    assert off["SESSION_COOKIE_HTTPONLY"] is True and off["SESSION_COOKIE_SAMESITE"] == "Lax" and off["SESSION_COOKIE_SECURE"] is False
    monkeypatch.setenv("PANEL_COOKIE_SECURE", "1")
    assert Panel(conn, tmp_path).app.config["SESSION_COOKIE_SECURE"] is True


def test_a_session_signed_with_another_secret_is_not_believed(panel):
    forged = Flask("forger")
    forged.secret_key = "someone-elses-secret"

    @forged.post("/x")
    def make():
        session["authenticated"], session["tenant_id"] = True, panel.tenant
        return {}

    c = forged.test_client()
    c.post("/x")
    panel.client.set_cookie("session", c.get_cookie("session").value)
    assert panel.get("/api/crm/ventas").status_code == 401


def test_a_franchise_never_sees_another_franchises_data(panel, conn, tmp_path):
    sale(panel, "Norma Beltrán Ríos", "Los Cabos")
    other = Panel(conn, tmp_path).login()
    assert other.get("/api/crm/ventas").json["ventas"] == [] and other.get("/api/crm/clientes").json["clientes"] == []
    document = make_document(conn, panel.tenant, sale(panel, "Ana Luna", "Roma"), "voucher")
    assert other.get(f"/api/crm/documentos/{document}").status_code == 404 and other.client.delete(f"/api/crm/documentos/{document}").status_code == 404


# ---- ventas (the «Viajes» table) ----

def test_the_sales_have_exactly_the_keys_the_trips_table_reads(panel):
    operation = sale(panel, "Norma Beltrán Ríos", "Los Cabos", price="52500", commission="3000", phone="+525512345678")
    pay(panel.conn, panel.tenant, operation, "20000")
    [row] = panel.login().get("/api/crm/ventas").json["ventas"]
    assert set(row) == SALE_KEYS
    assert row["estatus"] == "vendida" and row["precio_venta"] == 52500.0 and row["comision"] == 3000.0 and row["abonado"] == 20000.0
    assert row["cliente_telefono"] == "+525512345678" and row["moneda"] == "MXN" and row["fecha_ida"] == "2026-12-20" and row["vendedor_nombre"] == "Test person"


def test_the_status_words_are_the_panels_vendida_cotizada_perdida_cancelada(panel):
    sale(panel, "Venta Activa", "A")
    quote(panel.conn, panel.tenant, panel.person, "Cotizacion Activa", "B")
    sale(panel, "Venta Cancelada", "C", status="cancelled")
    quote(panel.conn, panel.tenant, panel.person, "Cotizacion Perdida", "D", status="lost")
    by_client = {r["cliente_nombre"]: r["estatus"] for r in panel.login().get("/api/crm/ventas").json["ventas"]}
    assert by_client == {"Venta Activa": "vendida", "Cotizacion Activa": "cotizada", "Venta Cancelada": "cancelada", "Cotizacion Perdida": "perdida"}                # a quote that was not sold is «perdida», a sale that fell through «cancelada»


def test_what_is_paid_counts_only_active_payments_a_corrected_one_is_not_added_twice(panel):
    operation = sale(panel, "Norma Beltrán Ríos", "Los Cabos", price="50000")
    pay(panel.conn, panel.tenant, operation, "10000")
    pay(panel.conn, panel.tenant, operation, "99999", status="corrected")
    assert panel.login().get("/api/crm/ventas").json["ventas"][0]["abonado"] == 10000.0


# ---- clientes ----

def test_a_client_counts_every_trip_but_sells_only_what_is_an_active_sale(panel):
    sale(panel, "Norma Beltrán Ríos", "Los Cabos", price="50000")
    sale(panel, "Norma Beltrán Ríos", "Oaxaca", price="30000", status="cancelled")
    rows = [c for c in panel.login().get("/api/crm/clientes").json["clientes"] if c["nombre"] == "Norma Beltrán Ríos"]
    assert len(rows) == 2 and all(set(r) == {"id", "nombre", "telefono", "email", "viajes", "vendidos", "vendido_por_moneda", "vendido_mxn_estimado", "ultimo"} for r in rows)   # each `quote()` makes its own client row: one trip each
    assert sorted(((r["viajes"], r["vendidos"], r["vendido_por_moneda"]) for r in rows), key=lambda t: t[1]) == [(1, 0, {}), (1, 1, {"MXN": 50000.0})]


def test_the_last_operation_of_a_client_is_its_booking_day_not_the_day_it_was_registered(panel):
    """A past sale loaded today must not look recent: «Última operación» is the sale date (else the quote date), and the list is ordered by it."""
    loaded_today = sale(panel, "Norma Beltrán Ríos", "Los Cabos")
    older_load = sale(panel, "Julián Rivas Carmona", "Oaxaca")
    a_quote = quote(panel.conn, panel.tenant, panel.person, "Marisol Vega Ruiz", "Cancún")
    with panel.conn.cursor() as cur:
        cur.execute("UPDATE operations SET sale_date = '2026-01-15', created_at = now() WHERE id = %s", (loaded_today,))          # bought in January, typed in today
        cur.execute("UPDATE operations SET sale_date = '2026-03-10', created_at = now() - interval '90 days' WHERE id = %s", (older_load,))   # bought in March, typed long ago
        cur.execute("UPDATE operations SET quote_date = '2026-05-02' WHERE id = %s", (a_quote,))
    panel.conn.commit()
    rows = {c["nombre"]: c["ultimo"] for c in panel.login().get("/api/crm/clientes").json["clientes"] if c["nombre"] in ("Norma Beltrán Ríos", "Julián Rivas Carmona", "Marisol Vega Ruiz")}
    assert rows == {"Norma Beltrán Ríos": "2026-01-15", "Julián Rivas Carmona": "2026-03-10", "Marisol Vega Ruiz": "2026-05-02"}
    order = [c["nombre"] for c in panel.get("/api/crm/clientes").json["clientes"] if c["nombre"] in rows]
    assert order == ["Marisol Vega Ruiz", "Julián Rivas Carmona", "Norma Beltrán Ríos"]      # by booking day, newest first: not by when each was typed


def test_a_quote_is_dated_by_the_day_it_was_made_not_by_the_day_it_was_typed(panel):
    """Edgar, 2026-10-06: filtering Viajes by October showed a quote made in August (it was registered in October): the month of a row comes from `fecha_cierre`, which was only the sale date."""
    typed_late = quote(panel.conn, panel.tenant, panel.person, "Valerie Bala Ruiz", "Cancún")
    a_sale = sale(panel, "Norma Beltrán Ríos", "Los Cabos")
    with panel.conn.cursor() as cur:
        cur.execute("UPDATE operations SET quote_date = '2026-08-12', created_at = now() WHERE id = %s", (typed_late,))
        cur.execute("UPDATE operations SET sale_date = '2026-09-10', created_at = now() WHERE id = %s", (a_sale,))
    panel.conn.commit()
    rows = {r["id"]: r["fecha_cierre"] for r in panel.login().get("/api/crm/ventas").json["ventas"]}
    assert rows[typed_late] == "2026-08-12" and rows[a_sale] == "2026-09-10"


# ---- comisiones ----

def test_commissions_count_only_active_sales_by_month_and_person(panel):
    sale(panel, "Norma Beltrán Ríos", "Los Cabos", price="50000", commission="3000")
    sale(panel, "Pedro Luna Soto", "Oaxaca", price="40000", commission="2000")
    sale(panel, "Cancelada Total", "Roma", price="90000", commission="9000", status="cancelled")
    quote(panel.conn, panel.tenant, panel.person, "Solo Cotizacion", "Paris", price="70000")
    [row] = panel.login().get("/api/crm/comisiones").json["comisiones"]
    assert set(row) == {"mes", "staff", "moneda", "moneda_comision", "viajes", "vendido", "comision", "vendido_mxn_estimado", "vendido_mxn_exacto", "comision_mxn_estimado"} and row["viajes"] == 2 and row["vendido"] == 90000.0 and row["comision"] == 5000.0 and row["staff"] == "Test person"


def settled_without_commission_or_supplier(panel, name="Marisol Vega Ruiz", destination="Cancún", *, status="active"):
    """A past sale saved as already settled with «sin dato» in the commission and the supplier (how the bot leaves it): the table allows it only with `settled_on_registration`."""
    op = sale(panel, name, destination, status=status)
    with panel.conn.cursor() as cur:
        cur.execute("UPDATE operations SET commission = NULL, supplier_id = NULL, supplier_name = '', settled_on_registration = TRUE WHERE id = %s", (op,))
    panel.conn.commit()
    return op


def test_a_sale_saved_without_commission_or_supplier_is_marked_and_counted_where_its_total_is_missing(panel):
    complete = sale(panel, "Norma Beltrán Ríos", "Los Cabos", price="50000", commission="3000")
    open_gap = settled_without_commission_or_supplier(panel)
    settled_gap_cancelled = settled_without_commission_or_supplier(panel, "Cancelada Sin Dato", "Roma", status="cancelled")
    panel.login()
    rows = {r["id"]: r for r in panel.get("/api/crm/ventas").json["ventas"]}
    assert (rows[complete]["falta_comision"], rows[complete]["falta_proveedor"]) == (False, False)
    assert (rows[open_gap]["falta_comision"], rows[open_gap]["falta_proveedor"]) == (True, True)
    assert (rows[settled_gap_cancelled]["falta_comision"], rows[settled_gap_cancelled]["falta_proveedor"]) == (False, False)      # a closed sale is nobody's pending work
    answer = panel.get("/api/crm/comisiones").json
    assert answer["ventas_sin_comision"] == 1
    assert sum(r["viajes"] for r in answer["comisiones"]) == 2 and sum(r["comision"] for r in answer["comisiones"]) == 3000      # both are trips and both are sold; only the commission of one is missing from the sum


# ---- reportes ----

def test_the_report_leaves_out_a_data_entry_error_and_returns_it_apart(panel):
    sale(panel, "Venta Real", "A")
    quote(panel.conn, panel.tenant, panel.person, "Abierta", "B")
    duplicated = quote(panel.conn, panel.tenant, panel.person, "Duplicada", "C", status="lost")
    lost = quote(panel.conn, panel.tenant, panel.person, "Perdida", "D", status="lost")
    with panel.conn.cursor() as cur:
        cur.execute("UPDATE operations SET closure_reason = 'Error de captura' WHERE id = %s", (duplicated,))
        cur.execute("UPDATE operations SET closure_reason = 'Mejor precio afuera' WHERE id = %s", (lost,))
    panel.conn.commit()
    data = panel.login().get("/api/crm/reportes").json
    assert set(data) == {"por_estatus", "motivos", "por_mes", "errores_captura"}
    assert {r["estatus"]: r["n"] for r in data["por_estatus"]} == {"vendida": 1, "cotizada": 1, "perdida": 1}
    assert data["motivos"] == [{"motivo": "Mejor precio afuera", "n": 1}] and data["errores_captura"] == 1
    assert sum(m["vendidas"] + m["cotizadas"] + m["perdidas"] + m["canceladas"] for m in data["por_mes"]) == 3


def _months_ago(n: int):
    from datetime import date
    today = date.today()
    index = today.year * 12 + today.month - 1 - n
    return date(index // 12, index % 12 + 1, 10)


def _dated_report_panel(panel):
    """A sale this month, one 2 months ago, one 5 months ago, one 14 months ago, and a lost quote (with its reason) 14 months ago."""
    for months_ago, name in ((0, "Ahora"), (2, "Hace dos"), (5, "Hace cinco"), (14, "Hace catorce")):
        op = sale(panel, name, "A", price="1000")
        with panel.conn.cursor() as cur:
            cur.execute("UPDATE operations SET sale_date = %s, quote_date = %s WHERE id = %s", (_months_ago(months_ago), _months_ago(months_ago), op))
    old_lost = quote(panel.conn, panel.tenant, panel.person, "Perdida vieja", "B", status="lost")
    with panel.conn.cursor() as cur:
        cur.execute("UPDATE operations SET quote_date = %s, closure_reason = 'Mejor precio afuera' WHERE id = %s", (_months_ago(14), old_lost))
    panel.conn.commit()


def test_the_report_period_cuts_every_number_of_the_screen_not_only_the_table_by_month(panel):
    _dated_report_panel(panel)
    everything = panel.login().get("/api/crm/reportes").json
    assert {r["estatus"]: r["n"] for r in everything["por_estatus"]} == {"vendida": 4, "perdida": 1} and everything["motivos"] == [{"motivo": "Mejor precio afuera", "n": 1}]
    for months, sold in ((3, 2), (6, 3), (12, 3)):          # the last N CALENDAR months: this one and the ones before it
        data = panel.get(f"/api/crm/reportes?meses={months}").json
        assert {r["estatus"]: r["n"] for r in data["por_estatus"]} == {"vendida": sold}, months
        assert data["motivos"] == [] and sum(m["vendidas"] for m in data["por_mes"]) == sold, months
        [row] = [r for r in data["por_estatus"] if r["estatus"] == "vendida"]
        assert row["monto_por_moneda"] == {"MXN": 1000.0 * sold}, months      # the amounts are cut with the counts


def test_the_report_period_counts_months_of_the_calendar_not_months_with_data(panel):
    _dated_report_panel(panel)         # nothing was booked 1, 3 or 4 months ago: the last 3 months are still this one and the 2 before it, not the 3 months that have data
    months = [m["mes"] for m in panel.login().get("/api/crm/reportes?meses=3").json["por_mes"]]
    assert months == [_months_ago(0).strftime("%Y-%m"), _months_ago(2).strftime("%Y-%m")]


def test_the_report_takes_an_explicit_range_of_dates(panel):
    _dated_report_panel(panel)
    start, end = _months_ago(5).isoformat(), _months_ago(2).isoformat()      # the 10th of both months: the two sales at the ends are in
    data = panel.login().get(f"/api/crm/reportes?desde={start}&hasta={end}").json
    assert {r["estatus"]: r["n"] for r in data["por_estatus"]} == {"vendida": 2} and data["motivos"] == []
    only_from = panel.get(f"/api/crm/reportes?desde={_months_ago(5).isoformat()}").json
    assert {r["estatus"]: r["n"] for r in only_from["por_estatus"]} == {"vendida": 3}
    broken = panel.get("/api/crm/reportes?desde=ayer&hasta=").json
    assert sum(r["n"] for r in broken["por_estatus"]) == 5                  # an invalid date is no filter, not an error


def test_an_unknown_report_period_is_the_whole_history(panel):
    _dated_report_panel(panel)
    for value in ("meses=7", "meses=abc", "meses=0"):
        data = panel.login().get(f"/api/crm/reportes?{value}").json
        assert sum(r["n"] for r in data["por_estatus"]) == 5, value


# ---- proximos ----

def test_upcoming_lists_payments_that_fall_due_and_still_owe_and_trips_that_have_not_left(panel):
    soon = (date.today() + timedelta(days=5)).isoformat()
    far = (date.today() + timedelta(days=90)).isoformat()
    owes = sale(panel, "Debe", "A", price="50000")
    paid = sale(panel, "Pagado", "B", price="50000")
    later = sale(panel, "Despues", "C", price="50000")
    for op, due in ((owes, soon), (paid, soon), (later, far)):
        set_dates(panel.conn, op, payment_due_date=due, departure_date=far, return_date=far)
    pay(panel.conn, panel.tenant, paid, "50000")
    data = panel.login().get("/api/crm/proximos").json
    assert [r["cliente_nombre"] for r in data["por_liquidar"]] == ["Debe"] and data["por_liquidar"][0]["abonado"] == 0.0
    assert {r["cliente_nombre"] for r in data["por_salir"]} == {"Debe", "Pagado", "Despues"}


# ---- documentos ----

def test_the_documents_of_a_sale_are_listed_with_the_panels_names_and_served_inline(panel):
    operation = sale(panel, "Norma Beltrán Ríos", "Los Cabos")
    document = make_document(panel.conn, panel.tenant, operation, "voucher", file_name="voucher.pdf")
    with panel.conn.cursor() as cur:
        cur.execute("SELECT storage_key FROM documents WHERE id = %s", (document,))
        key = cur.fetchone()[0]
    panel.storage.put(panel.tenant, key, PDF, content_type="application/pdf")
    make_document(panel.conn, panel.tenant, operation, "itinerary", status="pending")      # waiting for an owner: not listed
    panel.login()
    [listed] = panel.get(f"/api/crm/ventas/{operation}/documentos").json["documentos"]
    assert set(listed) == {"id", "tipo", "nombre_archivo", "created_at", "descarga"} and listed["tipo"] == "voucher" and listed["descarga"] == f"/api/crm/documentos/{document}"
    served = panel.get(listed["descarga"])
    assert served.status_code == 200 and served.data == PDF and served.headers["Content-Disposition"].startswith("inline") and served.mimetype == "application/pdf"   # bytes, not text


def test_a_web_link_document_redirects_there_and_a_missing_file_says_gone(panel):
    operation = sale(panel, "Norma Beltrán Ríos", "Los Cabos")
    link = make_document(panel.conn, panel.tenant, operation, "itinerary", web_link="https://mayorista.example/itinerario/7")
    missing = make_document(panel.conn, panel.tenant, operation, "voucher")          # the bytes were never stored
    panel.login()
    assert panel.get(f"/api/crm/documentos/{link}").headers["Location"] == "https://mayorista.example/itinerario/7"
    assert panel.get(f"/api/crm/documentos/{missing}").status_code == 410


def test_deleting_a_document_removes_the_row_and_the_file(panel):
    operation = sale(panel, "Norma Beltrán Ríos", "Los Cabos")
    document = make_document(panel.conn, panel.tenant, operation, "voucher")
    with panel.conn.cursor() as cur:
        cur.execute("SELECT storage_key FROM documents WHERE id = %s", (document,))
        key = cur.fetchone()[0]
    panel.storage.put(panel.tenant, key, PDF, content_type="application/pdf")
    panel.login()
    assert panel.client.delete(f"/api/crm/documentos/{document}").json == {"ok": True}
    assert panel.get(f"/api/crm/ventas/{operation}/documentos").json["documentos"] == [] and not panel.storage.exists(panel.tenant, key)


# ---- no total adds two currencies (real chat, 2026-10-04: «Vendido $15,988» had no currency and would have added dollars to pesos) ----

def _in_usd(panel, operation_id):
    panel.conn.execute("UPDATE operations SET currency = 'USD' WHERE id = %s", (operation_id,))
    panel.conn.commit()


def test_what_a_client_bought_comes_one_total_per_currency_never_added(panel):
    usd = sale(panel, "Javier Duarte Carmona", "Japón", price="15988")
    _in_usd(panel, usd)
    pesos = sale(panel, "Otro Nombre", "Cancún", price="20000")
    panel.conn.execute("UPDATE operations SET client_id = (SELECT client_id FROM operations WHERE id = %s) WHERE id = %s", (usd, pesos))   # the same client bought in both
    panel.conn.commit()
    [row] = [r for r in panel.login().get("/api/crm/clientes").json["clientes"] if r["vendidos"] == 2]
    assert row["vendido_por_moneda"] == {"USD": 15988.0, "MXN": 20000.0}


def test_the_report_gives_each_status_one_amount_per_currency(panel):
    usd = sale(panel, "Venta en dolares", "Japón", price="15988")
    _in_usd(panel, usd)
    sale(panel, "Venta en pesos", "Cancún", price="20000")
    data = panel.login().get("/api/crm/reportes").json
    [sold] = [r for r in data["por_estatus"] if r["estatus"] == "vendida"]
    assert sold["n"] == 2 and sold["monto_por_moneda"] == {"USD": 15988.0, "MXN": 20000.0} and "monto" not in sold


def test_the_commissions_of_a_month_keep_the_currency_of_the_sale_and_of_the_commission(panel):
    usd = sale(panel, "Javier Duarte Carmona", "Japón", price="15988", commission="20500")
    _in_usd(panel, usd)
    panel.conn.execute("UPDATE operations SET commission_currency = 'MXN' WHERE id = %s", (usd,))
    panel.conn.commit()
    [row] = panel.login().get("/api/crm/comisiones").json["comisiones"]
    assert (row["moneda"], row["moneda_comision"], row["vendido"], row["comision"]) == ("USD", "MXN", 15988.0, 20500.0)


# ---- the estimated equivalent in pesos (Edgar, 2026-10-04) ----

def _with_rates(conn, tmp_path, value="17.5"):
    conn.execute("DELETE FROM exchange_rates")
    conn.commit()
    from staff_bot_v2.tests.test_rates import Fake
    fake = Fake(value)
    return Panel(conn, tmp_path, rates_fetch=fake), fake


def test_a_sale_in_dollars_carries_the_estimated_rate_of_its_booking_day_and_pesos_carry_none(conn, tmp_path):
    p, fake = _with_rates(conn, tmp_path)
    usd = sale(p, "Javier Duarte Carmona", "Japón", price="15988")
    _in_usd(p, usd)
    sale(p, "Cliente en Pesos", "Cancún", price="20000")
    rows = {r["cliente_nombre"]: r for r in p.login().get("/api/crm/ventas").json["ventas"]}
    assert rows["Javier Duarte Carmona"]["tipo_cambio"] == 17.5 and rows["Javier Duarte Carmona"]["tipo_cambio_comision"] == 17.5
    assert rows["Cliente en Pesos"]["tipo_cambio"] is None and len(fake.calls) == 2               # the rate of the booking day and today's: each asked once, for both rows


def test_the_totals_in_pesos_add_the_estimate_of_the_dollars_and_the_pesos_as_they_are(conn, tmp_path):
    p, _ = _with_rates(conn, tmp_path, "17")
    usd = sale(p, "Javier Duarte Carmona", "Japón", price="1000", commission="100")
    _in_usd(p, usd)
    sale(p, "Cliente en Pesos", "Cancún", price="20000", commission="500")
    rows = p.login().get("/api/crm/comisiones").json["comisiones"]
    assert sorted(r["vendido_mxn_estimado"] for r in rows) == [17000.0, 20000.0] and sorted(r["comision_mxn_estimado"] for r in rows) == [500.0, 1700.0]
    [client] = [r for r in p.login().get("/api/crm/clientes").json["clientes"] if r["nombre"] == "Javier Duarte Carmona"]
    assert client["vendido_mxn_estimado"] == 17000.0
    [sold] = [r for r in p.login().get("/api/crm/reportes").json["por_estatus"] if r["estatus"] == "vendida"]
    assert sold["monto_mxn_estimado"] == 37000.0


def test_a_total_in_pesos_is_not_shown_when_any_amount_in_it_has_no_rate(conn, tmp_path):
    p, _ = _with_rates(conn, tmp_path, None)                                                      # the API fails
    usd = sale(p, "Javier Duarte Carmona", "Japón", price="1000")
    _in_usd(p, usd)
    [row] = p.login().get("/api/crm/comisiones").json["comisiones"]
    assert row["vendido_mxn_estimado"] is None
    [sold] = [r for r in p.login().get("/api/crm/reportes").json["por_estatus"] if r["estatus"] == "vendida"]
    assert sold["monto_mxn_estimado"] is None


def test_without_a_fetch_nothing_is_estimated_and_the_shape_is_the_same(panel):
    usd = sale(panel, "Javier Duarte Carmona", "Japón", price="1000")
    _in_usd(panel, usd)
    [row] = panel.login().get("/api/crm/ventas").json["ventas"]
    assert row["tipo_cambio"] is None and row["tipo_cambio_comision"] is None


# ---- the pesos really paid turn «est.» into a real figure (Edgar, 2026-10-04) ----

def _paid_in_pesos(p, operation_id, pesos, covered):
    from decimal import Decimal
    from staff_bot_v2.nodes.payment_tools import record_payment
    record_payment(p.conn, p.tenant, p.person, operation_id=operation_id, amount=Decimal(covered), original_amount=Decimal(pesos), original_currency="MXN", pay_date=date(2026, 9, 10), idempotency_key=f"k{operation_id}-{pesos}")


def test_the_pesos_really_paid_make_that_part_exact_and_a_fully_paid_sale_needs_no_rate(conn, tmp_path):
    p, fake = _with_rates(conn, tmp_path, None)                                                    # the rates API is down: only what is exact can be said
    usd = sale(p, "Javier Duarte Carmona", "Japon", price="15988")
    _in_usd(p, usd)
    _paid_in_pesos(p, usd, "280000", "15988")
    [row] = p.login().get("/api/crm/ventas").json["ventas"]
    assert (row["pesos_pagados"], row["cubierto_en_pesos"]) == (280000.0, 15988.0)
    [month] = p.login().get("/api/crm/comisiones").json["comisiones"]
    assert month["vendido_mxn_estimado"] == 280000.0 and month["vendido_mxn_exacto"] == 280000.0     # all of it was paid in pesos: exact, no rate needed


def test_only_what_is_left_to_pay_is_estimated_and_the_exact_part_is_reported_apart(conn, tmp_path):
    p, _ = _with_rates(conn, tmp_path, "17")
    usd = sale(p, "Javier Duarte Carmona", "Japon", price="20000")
    _in_usd(p, usd)
    _paid_in_pesos(p, usd, "280000", "15988")                                                      # 15,988 of the 20,000 USD were paid in pesos: 4,012 USD are left
    [month] = p.login().get("/api/crm/comisiones").json["comisiones"]
    assert month["vendido_mxn_exacto"] == 280000.0 and month["vendido_mxn_estimado"] == 280000.0 + 4012 * 17
    [sold] = [r for r in p.login().get("/api/crm/reportes").json["por_estatus"] if r["estatus"] == "vendida"]
    assert sold["monto_mxn_estimado"] == 280000.0 + 4012 * 17


def test_a_payment_in_dollars_is_not_real_pesos(conn, tmp_path):
    from decimal import Decimal
    from staff_bot_v2.nodes.payment_tools import record_payment
    p, _ = _with_rates(conn, tmp_path, "17")
    usd = sale(p, "Javier Duarte Carmona", "Japon", price="1000")
    _in_usd(p, usd)
    record_payment(p.conn, p.tenant, p.person, operation_id=usd, amount=Decimal("1000"), pay_date=date(2026, 9, 10), idempotency_key="k-usd")
    [month] = p.login().get("/api/crm/comisiones").json["comisiones"]
    assert month["vendido_mxn_exacto"] == 0.0 and month["vendido_mxn_estimado"] == 17000.0         # paid in dollars: still an estimate in pesos


def test_what_is_still_to_be_paid_uses_todays_rate_and_what_was_sold_the_rate_of_its_day(conn, tmp_path):
    """Edgar, 2026-10-04: the balance of a sale in dollars would be paid today, so it is worth today's rate; the sale itself is worth the rate of the day it was sold."""
    from decimal import Decimal
    conn.execute("DELETE FROM exchange_rates")
    conn.commit()
    days = {}

    def fetch(currency, day):
        days[day] = days.get(day, 17 + len(days))        # a different rate for each day asked
        return Decimal(str(days[day]))

    p = Panel(conn, tmp_path, rates_fetch=fetch)
    usd = sale(p, "Javier Duarte Carmona", "Japon", price="1000")
    _in_usd(p, usd)
    conn.execute("UPDATE operations SET sale_date = '2026-09-10', payment_due_date = CURRENT_DATE WHERE id = %s", (usd,))
    conn.commit()
    [row] = p.login().get("/api/crm/ventas").json["ventas"]
    assert row["tipo_cambio"] != row["tipo_cambio_hoy"] and row["tipo_cambio"] is not None and row["tipo_cambio_hoy"] is not None
    [due] = p.login().get("/api/crm/proximos").json["por_liquidar"]
    assert due["tipo_cambio_hoy"] == row["tipo_cambio_hoy"]



# ---- reportes: cierre (2026-10-16) ----

def _closing_panel(panel):
    """Supplier A: 2 sales and 1 lost quote (closes 2 of 3). Supplier B: 1 sale and 1 cancelled sale (1 of 2); one of B's sales is in dollars. Plus two open quotes (one with a reminder to follow it) and a data-entry error that is not an opportunity."""
    a1 = sale(panel, "Ana Uno", "Cancún", supplier_name="Mayoreo A", price="10000", commission="1000")
    sale(panel, "Beto Dos", "Cancún", supplier_name="Mayoreo A", price="20000", commission="2000")
    quote(panel.conn, panel.tenant, panel.person, "Carla Perdida", "Oaxaca", status="lost", supplier_name="Mayoreo A")
    b1 = sale(panel, "Dani Tres", "Oaxaca", supplier_name="Mayoreo B", price="1000", commission="100")
    sale(panel, "Eva Cuatro", "Oaxaca", supplier_name="Mayoreo B", price="5000", commission="500", status="cancelled")
    open_with = quote(panel.conn, panel.tenant, panel.person, "Fer Abierta", "Cancún", supplier_name="Mayoreo A")
    other_open = quote(panel.conn, panel.tenant, panel.person, "Gus Abierta", "Cancún", supplier_name="Mayoreo A")
    quote(panel.conn, panel.tenant, panel.person, "Iris Abierta", "Cancún", supplier_name="Mayoreo A")
    error = quote(panel.conn, panel.tenant, panel.person, "Hugo Error", "Cancún", status="lost")
    with panel.conn.cursor() as cur:
        cur.execute("UPDATE operations SET closure_reason = 'Error de captura' WHERE id = %s", (error,))
        cur.execute("UPDATE operations SET currency = 'USD', commission_currency = 'USD' WHERE id = %s", (b1,))
        cur.execute("INSERT INTO notifications (tenant_id, vendedor_id, type, text, operation_id, expires_at, expires_local, status) VALUES (%s, %s, 'requested_reminder', 'llamar', %s, now() + interval '1 day', now() + interval '1 day', 'pending')",
                    (panel.tenant, panel.person, open_with))
        for stage in (1, 2):   # two automatic follow-up notices already sent about the other open quote
            cur.execute("INSERT INTO notifications (tenant_id, vendedor_id, type, operation_id, expires_at, expires_local, status, stage, idempotency_key) VALUES (%s, %s, 'quote_followup', %s, now() - interval '3 day', now() - interval '3 day', 'sent', %s, %s)",
                        (panel.tenant, panel.person, other_open, stage, f"test-followup:{other_open}:{stage}"))
    panel.conn.commit()
    return a1


def test_the_closing_report_gives_the_rate_by_supplier_with_its_base(panel):
    _closing_panel(panel)
    data = panel.login().get("/api/crm/reportes/cierre").json
    by_supplier = {row["grupo"]: row for row in data["por_proveedor"]}
    assert (by_supplier["Mayoreo A"]["vendidas"], by_supplier["Mayoreo A"]["perdidas"], by_supplier["Mayoreo A"]["cerradas"], by_supplier["Mayoreo A"]["cierre_pct"]) == (2, 1, 3, 66.7)
    assert (by_supplier["Mayoreo B"]["vendidas"], by_supplier["Mayoreo B"]["canceladas"], by_supplier["Mayoreo B"]["cierre_pct"]) == (1, 1, 50.0)
    assert data["totales"] == {"vendidas": 3, "perdidas": 1, "canceladas": 1, "abiertas": 3, "cerradas": 5, "cierre_pct": 60.0, "cancelacion_pct": 25.0, "ventas": 4}   # the data-entry error is in none of them


def test_the_closing_report_cuts_by_destination_and_by_salesperson(panel):
    _closing_panel(panel)
    data = panel.login().get("/api/crm/reportes/cierre").json
    assert {row["grupo"]: row["cierre_pct"] for row in data["por_destino"]} == {"Cancún": 100.0, "Oaxaca": 33.3}
    assert [row["vendidas"] for row in data["por_vendedor"]] == [3]


def test_the_days_to_close_come_from_the_quote_and_the_sale_dates(panel):
    _closing_panel(panel)
    data = panel.login().get("/api/crm/reportes/cierre").json
    assert data["dias_hasta_cerrar"] == {"n": 3, "mediana": 9.0, "promedio": 9.0}   # the factory quotes on 2026-09-01 and sells on 2026-09-10


def test_open_quotes_say_how_many_automatic_notices_they_had_and_whether_a_reminder_waits(panel):
    """Edgar, 2026-10-16: a quote that the bot had been reminding him about by itself showed «No tiene». The automatic follow-ups that already went out count, and so does a reminder the person asked for."""
    _closing_panel(panel)
    data = panel.login().get("/api/crm/reportes/cierre").json["abiertas"]
    assert (data["total"], data["sin_avisos_ni_recordatorio"]) == (3, 1)   # Fer has a reminder, Gus two automatic notices, Iris nothing
    assert {row["cliente_nombre"]: (row["avisos"], row["con_recordatorio"]) for row in data["lista"]} == {"Fer Abierta": (0, True), "Gus Abierta": (2, False), "Iris Abierta": (0, False)}
    assert all(row["dias"] > 0 for row in data["lista"])


def test_the_commission_by_supplier_never_adds_two_currencies(panel):
    _closing_panel(panel)
    rows = panel.login().get("/api/crm/reportes/cierre").json["comision_por_proveedor"]
    summary = {(r["proveedor"], r["moneda"], r["moneda_comision"]): (r["ventas"], r["vendido"], r["comision"], r["comision_pct"]) for r in rows}
    assert summary == {("Mayoreo A", "MXN", "MXN"): (2, 30000.0, 3000.0, 10.0), ("Mayoreo B", "USD", "USD"): (1, 1000.0, 100.0, 10.0)}   # the cancelled sale is not a commission


def test_without_commission_permission_the_commission_is_not_sent_at_all(conn, tmp_path):
    from staff_bot_v2.tests._factories import grant_permissions
    p = Panel(conn, tmp_path)
    _closing_panel(p)
    staff = make_salesperson(conn, p.tenant)
    grant_permissions(conn, staff, see_all=True, see_commissions=False)
    with p.client.session_transaction() as s:
        s.update(authenticated=True, tenant_id=p.tenant, es_dueno=False, vendedor_id=staff)
    data = p.get("/api/crm/reportes/cierre").json
    assert data["comisiones_ocultas"] is True and data["comision_por_proveedor"] is None and "por_proveedor" in data
    assert "comision" not in str(data["abiertas"]) and "comision" not in str(data["por_proveedor"])


def test_the_closing_report_uses_the_period_of_the_screen_and_is_for_who_sees_everything(conn, tmp_path):
    from staff_bot_v2.tests._factories import grant_permissions
    p = Panel(conn, tmp_path)
    _closing_panel(p)
    assert p.login().get("/api/crm/reportes/cierre?desde=2030-01-01").json["totales"]["cerradas"] == 0
    staff = make_salesperson(conn, p.tenant)
    grant_permissions(conn, staff, see_all=False)
    with p.client.session_transaction() as s:
        s.update(authenticated=True, tenant_id=p.tenant, es_dueno=False, vendedor_id=staff)
    assert p.get("/api/crm/reportes/cierre").status_code == 403
