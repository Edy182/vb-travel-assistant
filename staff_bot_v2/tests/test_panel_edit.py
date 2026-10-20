# -*- coding: utf-8 -*-
"""Editing and reactivating an operation from the panel (`panel_edit.py`, routes in `panel_api.py`). Through Flask's test client against a real Postgres. The write is the chat's own
(`change_tools`), so what is tested here is what the panel adds: who may, the version the owner was looking at, the confirmation of money and deadlines, the scope of a client's name and the answers."""
import pytest

from staff_bot_v2.nodes.change_tools import cancel_operation
from staff_bot_v2.tests._factories import make_salesperson, make_tenant
from staff_bot_v2.tests.test_convert_quote import quote
from staff_bot_v2.tests.test_panel_api import Panel
from staff_bot_v2.tests.test_webhook import conn, link_secret  # noqa: F401


@pytest.fixture()
def panel(conn, tmp_path):
    return Panel(conn, tmp_path)


@pytest.fixture(autouse=True)
def with_pesos_and_dollars(monkeypatch):
    monkeypatch.delenv("PESOS_ONLY", raising=False)


def as_owner(panel):
    with panel.client.session_transaction() as s:
        s.update(authenticated=True, tenant_id=panel.tenant, es_dueno=True, vendedor_id=panel.person)
    return panel


def as_staff(panel):
    with panel.client.session_transaction() as s:
        s.update(authenticated=True, tenant_id=panel.tenant, es_dueno=False, vendedor_id=panel.person)
    return panel


def a_sale(panel, name="Norma Beltrán Ríos", destination="Los Cabos", **kw):
    return quote(panel.conn, panel.tenant, panel.person, name, destination, kind="sale", **kw)


def view(panel, operation_id):
    return panel.client.get(f"/api/crm/ventas/{operation_id}/edicion")


def edit(panel, operation_id, changes, *, version=None, **extra):
    if version is None:
        version = view(panel, operation_id).json["operacion"]["version"]
    return panel.client.patch(f"/api/crm/ventas/{operation_id}", json={"version": version, "cambios": changes, **extra})


def stored(conn, operation_id, *columns):
    with conn.cursor() as cur:
        cur.execute(f"SELECT {', '.join(columns)} FROM operations WHERE id = %s", (operation_id,))
        return cur.fetchone()


def history(conn, operation_id):
    with conn.cursor() as cur:
        cur.execute("SELECT vendedor_id, action, field, before, after, status FROM history WHERE entity = 'operation' AND entity_id = %s ORDER BY id", (operation_id,))
        return cur.fetchall()


# ---- who may ----

def test_without_a_session_nothing_is_reachable(panel):
    op = a_sale(panel)
    assert view(panel, op).status_code == 401
    assert panel.client.patch(f"/api/crm/ventas/{op}", json={}).status_code == 401
    assert panel.client.post(f"/api/crm/ventas/{op}/reactivar", json={}).status_code == 401


def test_staff_cannot_see_the_form_edit_or_reactivate(panel):
    op = a_sale(panel)
    as_staff(panel)
    assert view(panel, op).status_code == 403
    assert panel.client.patch(f"/api/crm/ventas/{op}", json={"version": 1, "cambios": {"destination": "Cancún"}}).status_code == 403
    assert panel.client.post(f"/api/crm/ventas/{op}/reactivar", json={"version": 1, "confirmado": True}).status_code == 403
    assert stored(panel.conn, op, "destination")[0] == "Los Cabos"


def test_an_administrator_looking_at_another_franchise_can_look_but_not_change(panel):
    op = a_sale(panel)
    admin_home = make_tenant(panel.conn, "Casa del administrador")
    with panel.client.session_transaction() as s:
        s.update(authenticated=True, tenant_id=admin_home, es_dueno=True, is_admin=True, ver_como=panel.tenant)
    assert view(panel, op).status_code == 200
    blocked = panel.client.patch(f"/api/crm/ventas/{op}", json={"version": 1, "cambios": {"destination": "Cancún"}})
    assert blocked.status_code == 403 and "Solo lectura" in blocked.json["error"]
    assert panel.client.post(f"/api/crm/ventas/{op}/reactivar", json={"version": 1, "confirmado": True}).status_code == 403


def test_an_operation_of_another_franchise_is_not_found(panel):
    other = make_tenant(panel.conn, "Otra franquicia")
    stranger = quote(panel.conn, other, make_salesperson(panel.conn, other), "Eva Ríos Soto", "Oaxaca", kind="sale")
    as_owner(panel)
    assert view(panel, stranger).status_code == 404
    assert edit(panel, stranger, {"destination": "Cancún"}, version=1).status_code == 404
    assert panel.client.post(f"/api/crm/ventas/{stranger}/reactivar", json={"version": 1, "confirmado": True}).status_code == 404
    assert stored(panel.conn, stranger, "destination")[0] == "Oaxaca"


# ---- the form ----

def test_the_form_offers_the_fields_with_their_values_and_never_the_closure_reason(panel):
    op = a_sale(panel)
    as_owner(panel)
    body = view(panel, op).json["operacion"]
    keys = [c["clave"] for c in body["campos"]]
    assert body["editable"] is True and body["tipo"] == "sale" and isinstance(body["version"], int)
    assert "closure_reason" not in keys and {"client_name", "destination", "price", "departure_date", "currency", "commission"} <= set(keys)
    assert body["valores"]["client_name"] == "Norma Beltrán Ríos" and body["valores"]["price"] == "48000" and body["valores"]["departure_date"] == "2026-12-20"
    by_key = {c["clave"]: c for c in body["campos"]}
    assert by_key["price"]["riesgoso"] is True and by_key["destination"]["riesgoso"] is False and by_key["destination"]["etiqueta"] == "Destino"
    assert by_key["client_name"]["etiqueta"] == "Nombre del cliente"


def test_in_pesos_only_mode_the_currency_is_not_offered_and_not_accepted(panel, monkeypatch):
    monkeypatch.setenv("PESOS_ONLY", "1")
    op = a_sale(panel)
    as_owner(panel)
    assert "currency" not in [c["clave"] for c in view(panel, op).json["operacion"]["campos"]]
    refused = edit(panel, op, {"currency": "USD"}, confirmado=True)
    assert refused.status_code == 400 and "no se edita" in refused.json["error"]


def test_a_quote_does_not_offer_the_currency(panel):
    op = quote(panel.conn, panel.tenant, panel.person, "Julián Rivas Carmona", "Cancún")
    as_owner(panel)
    assert "currency" not in [c["clave"] for c in view(panel, op).json["operacion"]["campos"]]


# ---- changing ----

def test_a_plain_change_is_written_with_the_history_of_who_and_what(panel):
    op = a_sale(panel)
    as_owner(panel)
    before = view(panel, op).json["operacion"]["version"]
    answer = edit(panel, op, {"destination": "Cancún", "hotel": "Hotel Mar"})
    assert answer.status_code == 200 and answer.json["operacion"]["valores"]["destination"] == "Cancún" and answer.json["operacion"]["version"] == before + 1
    assert stored(panel.conn, op, "destination", "hotel") == ("Cancún", "Hotel Mar")
    rows = history(panel.conn, op)
    assert {(r[2], r[3], r[4]) for r in rows if r[1] == "changed"} == {("destination", "Los Cabos", "Cancún"), ("hotel", None, "Hotel Mar")}
    assert all(r[0] == panel.person for r in rows if r[1] == "changed") and any(r[1] == "change_intent" for r in rows)   # the intent first, then the result


def test_money_and_deadlines_need_the_confirmation_and_the_server_does_not_trust_the_form(panel):
    op = a_sale(panel)
    as_owner(panel)
    first = edit(panel, op, {"price": "52000"})
    assert first.status_code == 409 and first.json["necesita_confirmacion"] is True
    assert stored(panel.conn, op, "sale_price")[0] == 48000
    assert edit(panel, op, {"price": "52000"}, confirmado="true").status_code == 409      # only a real true counts
    done = edit(panel, op, {"price": "52000"}, confirmado=True)
    assert done.status_code == 200 and stored(panel.conn, op, "sale_price")[0] == 52000
    assert edit(panel, op, {"payment_due_date": "2026-11-15"}).json["necesita_confirmacion"] is True


def test_a_change_made_on_a_stale_view_is_refused_and_nothing_is_written(panel):
    op = a_sale(panel)
    as_owner(panel)
    seen = view(panel, op).json["operacion"]["version"]
    assert edit(panel, op, {"destination": "Cancún"}, version=seen).status_code == 200      # someone else (or the chat) changes it first
    stale = edit(panel, op, {"destination": "Mérida"}, version=seen)
    assert stale.status_code == 409 and "cambió" in stale.json["error"]
    assert stored(panel.conn, op, "destination")[0] == "Cancún"
    assert panel.client.patch(f"/api/crm/ventas/{op}", json={"cambios": {"destination": "Mérida"}}).status_code == 400      # no version at all


def test_a_client_shared_by_other_operations_asks_for_the_scope_of_a_new_name(panel):
    first = a_sale(panel, "Norma Beltrán Ríos", "Los Cabos")
    second = a_sale(panel, "Otra Persona Pérez", "Cancún")
    with panel.conn.cursor() as cur:
        cur.execute("UPDATE operations SET client_id = (SELECT client_id FROM operations WHERE id = %s) WHERE id = %s", (first, second))
    panel.conn.commit()
    as_owner(panel)
    assert view(panel, first).json["operacion"]["otras_ventas_del_cliente"] == 1
    asked = edit(panel, first, {"client_name": "Norma Beltrán Soto"})
    assert asked.status_code == 400 and asked.json["necesita_alcance"] is True
    assert stored(panel.conn, first, "client_id") == stored(panel.conn, second, "client_id")
    only_this = edit(panel, first, {"client_name": "Norma Beltrán Soto"}, alcance="operation")
    assert only_this.status_code == 200
    assert stored(panel.conn, first, "client_id") != stored(panel.conn, second, "client_id")
    assert view(panel, second).json["operacion"]["valores"]["client_name"] == "Norma Beltrán Ríos"      # the other sale keeps the old name


def test_a_new_name_for_the_whole_client_changes_every_sale(panel):
    first = a_sale(panel, "Norma Beltrán Ríos", "Los Cabos")
    second = a_sale(panel, "Otra Persona Pérez", "Cancún")
    with panel.conn.cursor() as cur:
        cur.execute("UPDATE operations SET client_id = (SELECT client_id FROM operations WHERE id = %s) WHERE id = %s", (first, second))
    panel.conn.commit()
    as_owner(panel)
    assert edit(panel, first, {"client_name": "Norma Beltrán Soto"}, alcance="client").status_code == 200
    assert view(panel, second).json["operacion"]["valores"]["client_name"] == "Norma Beltrán Soto"
    assert edit(panel, first, {"hotel": "Hotel Mar"}, alcance="todas").status_code == 400      # a scope that does not exist


@pytest.mark.parametrize("changes, words", [
    ({"destination": ""}, "obligatorio"),
    ({"price": "mucho"}, "monto"),
    ({"price": "0"}, "monto"),
    ({"departure_date": "20 de diciembre"}, "fecha"),
    ({"return_date": "2026-12-01"}, "regreso"),
    ({"client_name": "Norma"}, "apellido"),
    ({"client_phone": "123"}, "teléfono"),
    ({"adults": "dos"}, "número"),
    ({"status": "cancelled"}, "no se edita"),
    ({"closure_reason": "Desistió"}, "no se edita"),
    ({"folio_number": "9"}, "no se edita"),
])
def test_what_is_not_valid_is_refused_with_a_reason_and_nothing_is_written(panel, changes, words):
    op = a_sale(panel)
    as_owner(panel)
    snapshot = stored(panel.conn, op, "destination", "sale_price", "departure_date", "return_date", "adults", "version")
    answer = edit(panel, op, changes, confirmado=True)
    assert answer.status_code == 400 and words in answer.json["error"].lower()
    assert stored(panel.conn, op, "destination", "sale_price", "departure_date", "return_date", "adults", "version") == snapshot


def test_a_body_that_is_not_a_change_is_refused(panel):
    op = a_sale(panel)
    as_owner(panel)
    version = view(panel, op).json["operacion"]["version"]
    for bad in (None, {}, [], "x"):
        assert panel.client.patch(f"/api/crm/ventas/{op}", json={"version": version, "cambios": bad}).status_code == 400
    assert edit(panel, op, {"destination": ["Cancún"]}, version=version).status_code == 400
    assert edit(panel, op, {"adults": True}, version=version).status_code == 400


def test_nothing_to_change_is_said_and_writes_nothing(panel):
    op = a_sale(panel)
    as_owner(panel)
    same = edit(panel, op, {"destination": "Los Cabos"})
    assert same.status_code == 409 and "nada que cambiar" in same.json["error"].lower()
    assert not [r for r in history(panel.conn, op) if r[1] == "change_intent"]      # a change that changes nothing leaves no intent behind
    assert edit(panel, op, {"price": "48000"}).status_code == 409      # and an unchanged money field does not ask to be confirmed


# ---- closed operations ----

def closed_sale(panel):
    op = a_sale(panel)
    cancel_operation(panel.conn, panel.tenant, panel.person, True, operation_id=op, reason="Desistió")
    return op


def test_a_closed_operation_is_not_edited_and_its_form_has_no_fields(panel):
    op = closed_sale(panel)
    as_owner(panel)
    body = view(panel, op).json["operacion"]
    assert body["editable"] is False and body["campos"] == [] and body["estatus"] == "cancelled"
    refused = edit(panel, op, {"destination": "Cancún"})
    assert refused.status_code == 409 and "reactívala" in refused.json["error"]
    assert stored(panel.conn, op, "destination")[0] == "Los Cabos"


def test_reactivating_needs_the_confirmation_and_brings_the_operation_back_without_its_reason(panel):
    op = closed_sale(panel)
    as_owner(panel)
    version = view(panel, op).json["operacion"]["version"]
    asked = panel.client.post(f"/api/crm/ventas/{op}/reactivar", json={"version": version})
    assert asked.status_code == 409 and asked.json["necesita_confirmacion"] is True
    assert stored(panel.conn, op, "status")[0] == "cancelled"
    done = panel.client.post(f"/api/crm/ventas/{op}/reactivar", json={"version": version, "confirmado": True})
    assert done.status_code == 200 and done.json["operacion"]["editable"] is True and done.json["operacion"]["estatus"] == "active"
    assert stored(panel.conn, op, "status", "closure_reason") == ("active", None)
    assert [(r[1], r[2], r[3], r[4]) for r in history(panel.conn, op) if r[1] == "reactivated"] == [("reactivated", "status", "cancelled", "active"), ("reactivated", "closure_reason", "Desistió", None)]
    assert edit(panel, op, {"destination": "Cancún"}).status_code == 200      # and now it can be edited


def test_a_lost_quote_is_reactivated_too_and_an_active_one_is_not(panel):
    lost = quote(panel.conn, panel.tenant, panel.person, "Julián Rivas Carmona", "Cancún", status="lost")
    live = a_sale(panel)
    as_owner(panel)
    version = view(panel, lost).json["operacion"]["version"]
    assert panel.client.post(f"/api/crm/ventas/{lost}/reactivar", json={"version": version, "confirmado": True}).status_code == 200
    again = panel.client.post(f"/api/crm/ventas/{live}/reactivar", json={"version": view(panel, live).json["operacion"]["version"], "confirmado": True})
    assert again.status_code == 409 and "ya está activa" in again.json["error"]


def test_reactivating_on_a_stale_view_is_refused(panel):
    op = closed_sale(panel)
    as_owner(panel)
    seen = view(panel, op).json["operacion"]["version"]
    stale = panel.client.post(f"/api/crm/ventas/{op}/reactivar", json={"version": seen - 1, "confirmado": True})
    assert stale.status_code == 409 and "cambió" in stale.json["error"]
    assert stored(panel.conn, op, "status")[0] == "cancelled"
    assert panel.client.post(f"/api/crm/ventas/{op}/reactivar", json={"confirmado": True}).status_code == 400


# ---- completing what a past sale was saved without ----

def test_an_owner_completes_the_commission_and_the_supplier_of_a_past_sale_and_the_marks_go_away(panel):
    op = a_sale(panel, "Marisol Vega Ruiz", "Cancún")
    with panel.conn.cursor() as cur:
        cur.execute("UPDATE operations SET commission = NULL, supplier_id = NULL, supplier_name = '', settled_on_registration = TRUE WHERE id = %s", (op,))
    panel.conn.commit()
    as_owner(panel)
    flags = lambda: next((v["falta_comision"], v["falta_proveedor"]) for v in panel.client.get("/api/crm/ventas").json["ventas"] if v["id"] == op)
    assert flags() == (True, True) and panel.client.get("/api/crm/comisiones").json["ventas_sin_comision"] >= 1
    shown = view(panel, op).json["operacion"]["valores"]
    assert shown["commission"] == "" and shown["supplier"] == ""      # the form shows them empty, ready to be filled
    assert edit(panel, op, {"supplier": "Mayoreo Sol"}).status_code == 200      # a supplier is not money: no confirmation
    assert flags() == (True, False)
    asked = edit(panel, op, {"commission": "2500"})
    assert asked.status_code == 409 and asked.json["necesita_confirmacion"] is True      # a commission is money: it asks
    assert edit(panel, op, {"commission": "2500"}, confirmado=True).status_code == 200
    assert flags() == (False, False)
    assert stored(panel.conn, op, "commission", "supplier_name")[0] == 2500 and stored(panel.conn, op, "supplier_name")[0] == "Mayoreo Sol"
    with panel.conn.cursor() as cur:
        cur.execute("SELECT supplier_id FROM operations WHERE id = %s", (op,))
        assert cur.fetchone()[0] is not None      # the supplier is a real directory entry, as when the bot writes it


# ---- closing an open operation (a quote becomes lost, a sale becomes cancelled) ----

def close(panel, operation_id, **body):
    version = body.pop("version", None)
    if version is None:
        version = view(panel, operation_id).json["operacion"]["version"]
    return panel.client.post(f"/api/crm/ventas/{operation_id}/cerrar", json={"version": version, **body})


def test_without_a_session_or_as_staff_or_viewing_another_franchise_nothing_is_closed(panel):
    op = a_sale(panel)
    assert panel.client.post(f"/api/crm/ventas/{op}/cerrar", json={}).status_code == 401
    as_staff(panel)
    assert panel.client.post(f"/api/crm/ventas/{op}/cerrar", json={"version": 1, "motivo": "Desistió", "confirmado": True}).status_code == 403
    other = make_tenant(panel.conn, "Casa del administrador")
    with panel.client.session_transaction() as s:
        s.update(authenticated=True, tenant_id=other, es_dueno=True, is_admin=True, ver_como=panel.tenant)
    blocked = panel.client.post(f"/api/crm/ventas/{op}/cerrar", json={"version": 1, "motivo": "Desistió", "confirmado": True})
    assert blocked.status_code == 403 and "Solo lectura" in blocked.json["error"]
    assert stored(panel.conn, op, "status")[0] == "active"


def test_the_form_offers_the_reasons_of_the_list_the_bot_asks(panel):
    op = a_sale(panel)
    as_owner(panel)
    assert view(panel, op).json["operacion"]["motivos"] == ["Desistió", "Sin respuesta", "Sin disponibilidad", "Falta de pago", "Mejor precio afuera", "Pospuesto", "Error de captura", "Compró por su cuenta", "Otro"]


def test_closing_a_quote_leaves_it_lost_and_a_sale_cancelled_with_the_reason_and_the_history(panel):
    quote_op = quote(panel.conn, panel.tenant, panel.person, "Valerie Bala Ruiz", "Cancún")
    sale_op = a_sale(panel)
    as_owner(panel)
    lost = close(panel, quote_op, motivo="Compró por su cuenta", detalle="  lo compró en la página   oficial ", confirmado=True)
    assert lost.status_code == 200 and lost.json["operacion"]["estatus"] == "lost" and lost.json["operacion"]["editable"] is False
    assert stored(panel.conn, quote_op, "status", "closure_reason", "closure_detail") == ("lost", "Compró por su cuenta", "lo compró en la página oficial")
    cancelled = close(panel, sale_op, motivo="Desistió", confirmado=True)
    assert cancelled.status_code == 200 and cancelled.json["operacion"]["estatus"] == "cancelled"
    rows = history(panel.conn, quote_op)
    assert [(r[1], r[2], r[3], r[4]) for r in rows if r[1] == "cancelled"] == [("cancelled", "status", "active", "lost"), ("cancelled", "closure_reason", None, "Compró por su cuenta")]
    assert any(r[1] == "cancel_intent" for r in rows) and all(r[0] == panel.person for r in rows if r[1] in ("cancelled", "cancel_intent"))


def test_closing_needs_the_confirmation_a_reason_from_the_list_and_the_version_that_was_seen(panel):
    op = a_sale(panel)
    as_owner(panel)
    asked = close(panel, op, motivo="Desistió")
    assert asked.status_code == 409 and asked.json["necesita_confirmacion"] is True and stored(panel.conn, op, "status")[0] == "active"
    assert close(panel, op, motivo="Desistió", confirmado="true").status_code == 409      # only a real true counts
    assert close(panel, op, motivo="Porque sí", confirmado=True).status_code == 400
    assert close(panel, op, confirmado=True).status_code == 400
    assert close(panel, op, motivo="Otro", detalle="x" * 201, confirmado=True).status_code == 400
    seen = view(panel, op).json["operacion"]["version"]
    assert edit(panel, op, {"destination": "Cancún"}, version=seen).status_code == 200          # somebody else changes it first
    stale = close(panel, op, motivo="Desistió", confirmado=True, version=seen)
    assert stale.status_code == 409 and "cambió" in stale.json["error"] and stored(panel.conn, op, "status")[0] == "active"
    assert panel.client.post(f"/api/crm/ventas/{op}/cerrar", json={"motivo": "Desistió", "confirmado": True}).status_code == 400      # no version at all


def test_an_operation_that_is_already_closed_or_of_another_franchise_cannot_be_closed_again(panel):
    op = a_sale(panel)
    other = make_tenant(panel.conn, "Otra franquicia")
    stranger = quote(panel.conn, other, make_salesperson(panel.conn, other), "Eva Ríos Soto", "Oaxaca", kind="sale")
    as_owner(panel)
    assert close(panel, op, motivo="Desistió", confirmado=True).status_code == 200
    again = close(panel, op, motivo="Otro", confirmado=True)
    assert again.status_code == 409 and "ya está cancelada" in again.json["error"]
    assert close(panel, stranger, motivo="Desistió", confirmado=True, version=1).status_code == 404 and stored(panel.conn, stranger, "status")[0] == "active"


def test_a_closed_operation_can_be_reactivated_and_closed_again_with_another_reason(panel):
    op = a_sale(panel)
    as_owner(panel)
    close(panel, op, motivo="Desistió", confirmado=True)
    version = view(panel, op).json["operacion"]["version"]
    assert panel.client.post(f"/api/crm/ventas/{op}/reactivar", json={"version": version, "confirmado": True}).status_code == 200
    assert close(panel, op, motivo="Mejor precio afuera", confirmado=True).status_code == 200
    assert stored(panel.conn, op, "status", "closure_reason") == ("cancelled", "Mejor precio afuera")


def test_the_date_of_the_operation_is_named_by_what_it_is_and_the_sales_rows_say_if_it_is_only_a_month(panel):
    sale_op = a_sale(panel)
    quote_op = quote(panel.conn, panel.tenant, panel.person, "Julián Rivas Carmona", "Cancún")
    with panel.conn.cursor() as cur:
        cur.execute("UPDATE operations SET sale_date = '2026-09-01', sale_date_precision = 'month' WHERE id = %s", (sale_op,))
    panel.conn.commit()
    as_owner(panel)
    label = lambda op: next(c["etiqueta"] for c in view(panel, op).json["operacion"]["campos"] if c["clave"] == "operation_date")
    assert label(sale_op) == "Fecha de venta" and label(quote_op) == "Fecha de la cotización"
    rows = {r["id"]: r["precision_fecha"] for r in panel.client.get("/api/crm/ventas").json["ventas"]}
    assert rows[sale_op] == "month" and rows[quote_op] == "day"


def phone_of(conn, operation_id):
    with conn.cursor() as cur:
        cur.execute("SELECT c.phone_e164 FROM operations o JOIN clients c ON c.id = o.client_id WHERE o.id = %s", (operation_id,))
        return cur.fetchone()[0]


def test_a_clients_phone_added_from_the_panel_is_stored_in_e164_and_the_panel_then_lists_it(panel):
    """The «Agregar teléfono» of the Resumen opens the trip in edit mode on this field: with it the follow-up's WhatsApp button appears (a client with no phone shows «Sin teléfono»)."""
    op = a_sale(panel)
    as_owner(panel)
    assert phone_of(panel.conn, op) is None
    answer = edit(panel, op, {"client_phone": "55 5123 4567"})
    assert answer.status_code == 200
    assert phone_of(panel.conn, op) == "+525551234567"
    listed = {sale["id"]: sale for sale in panel.client.get("/api/crm/ventas").json["ventas"]}
    assert listed[op]["cliente_telefono"] == "+525551234567"


def test_a_phone_that_already_belongs_to_another_client_of_the_franchise_is_refused_and_nothing_is_written(panel):
    first = a_sale(panel, "Norma Beltrán Ríos")
    second = a_sale(panel, "Julián Rivas Carmona", "Cancún")
    as_owner(panel)
    assert edit(panel, first, {"client_phone": "55 5123 4567"}).status_code == 200
    answer = edit(panel, second, {"client_phone": "5551234567"})
    assert answer.status_code >= 400 and "otro cliente" in answer.json["error"]
    assert phone_of(panel.conn, second) is None


def test_a_staff_member_cannot_add_a_phone_from_the_panel(panel):
    op = a_sale(panel)
    as_staff(panel)
    assert panel.client.patch(f"/api/crm/ventas/{op}", json={"version": 1, "cambios": {"client_phone": "55 5123 4567"}}).status_code == 403
    assert phone_of(panel.conn, op) is None


def set_phone(panel, operation_id, phone):
    return panel.client.patch(f"/api/crm/ventas/{operation_id}/telefono", json={"telefono": phone})


def test_a_salesperson_adds_the_phone_of_the_client_of_their_own_operation(panel):
    """Edgar (2026-10-19): the phone is not owners-only like the rest of the edit form; the person who knows the client has it, and the follow-up's WhatsApp button needs it (CMB-05: each one changes their own)."""
    op = a_sale(panel)
    as_staff(panel)
    answer = set_phone(panel, op, "55 5123 4567")
    assert answer.status_code == 200 and answer.json["cliente_telefono"] == "+525551234567"
    assert phone_of(panel.conn, op) == "+525551234567"


def test_a_salesperson_cannot_set_the_phone_of_an_operation_somebody_else_registered(panel):
    other = make_salesperson(panel.conn, panel.tenant)
    op = quote(panel.conn, panel.tenant, other, "Norma Beltrán Ríos", "Los Cabos", kind="sale")
    as_staff(panel)
    answer = set_phone(panel, op, "55 5123 4567")
    assert answer.status_code == 403 and "registró" in answer.json["error"]
    assert phone_of(panel.conn, op) is None


def test_an_owner_sets_the_phone_of_anyones_operation(panel):
    other = make_salesperson(panel.conn, panel.tenant)
    op = quote(panel.conn, panel.tenant, other, "Norma Beltrán Ríos", "Los Cabos", kind="sale")
    as_owner(panel)
    assert set_phone(panel, op, "5551234567").status_code == 200
    assert phone_of(panel.conn, op) == "+525551234567"


@pytest.mark.parametrize("phone, status, words", [("", 400, "escribe"), ("123", 400, "teléfono"), (None, 400, "escribe")])
def test_an_empty_or_incomplete_phone_is_refused_and_nothing_is_written(panel, phone, status, words):
    op = a_sale(panel)
    as_staff(panel)
    answer = set_phone(panel, op, phone)
    assert answer.status_code == status and words in answer.json["error"].lower()
    assert phone_of(panel.conn, op) is None


def test_a_phone_of_another_client_is_refused_for_a_salesperson_too_and_the_same_phone_again_says_it_was_already_there(panel):
    first = a_sale(panel, "Norma Beltrán Ríos")
    second = a_sale(panel, "Julián Rivas Carmona", "Cancún")
    as_staff(panel)
    assert set_phone(panel, first, "55 5123 4567").status_code == 200
    assert set_phone(panel, first, "5551234567").status_code == 409                       # already there: nothing to change
    answer = set_phone(panel, second, "55 5123 4567")
    assert answer.status_code == 409 and "otro cliente" in answer.json["error"] and phone_of(panel.conn, second) is None


def test_the_phone_route_needs_a_session_and_the_old_door_without_a_person_is_an_owner_only_when_it_says_so(panel):
    op = a_sale(panel)
    assert set_phone(panel, op, "55 5123 4567").status_code == 401
    with panel.client.session_transaction() as s:
        s.update(authenticated=True, tenant_id=panel.tenant, es_dueno=False)                   # a door with no person that is not an owner
    assert set_phone(panel, op, "55 5123 4567").status_code == 403
