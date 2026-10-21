# -*- coding: utf-8 -*-
"""Adding another option to a trip and choosing an option, from the panel (document 49, update of 2026-10-21; `panel_create._option_of` and `panel_create.choose_option`). The write is the chat's own
(`write_operation` with `alternative_of`, `registration.convert_and_close_options`): here is what the PANEL adds: who may, the answers field by field, the trip's client kept, the repeat that is exactly
one the trip already has, and that choosing one closes the others in the same transaction."""
import pytest

from staff_bot_v2.nodes.change_tools import ChangeConflict  # noqa: F401
from staff_bot_v2.panel_create import CreateProblem, choose_option
from staff_bot_v2.tests._factories import make_salesperson
from staff_bot_v2.tests.test_panel_create import URL, as_person, quote_body, row, unique
from staff_bot_v2.tests.test_panel_api import Panel
from staff_bot_v2.tests.test_webhook import conn, link_secret  # noqa: F401


@pytest.fixture()
def panel(conn, tmp_path, monkeypatch):
    monkeypatch.setenv("QUOTE_ALTERNATIVES", "1")   # production runs with the options of a trip on
    return Panel(conn, tmp_path)


def a_trip(panel, name=None, **kw):
    name = name or unique("Viaje")
    made = panel.client.post(URL, json=quote_body(client_name=name, **kw)).get_json()["operacion"]
    return name, made["id"]


def option_body(root, **kw):
    return {"tipo": "cotizacion", "opcion_de": root, "destination": "Cancún", "departure_date": "2026-12-20", "return_date": "2026-12-27", "price": "41000", "commission": "2500", "supplier": "Hotel Do", **kw}


def clients_named(conn, tenant, name):
    return conn.execute("SELECT count(*) FROM clients WHERE tenant_id = %s AND name = %s", (tenant, name)).fetchone()[0]


# ---- another option of a trip

def test_an_option_keeps_the_trips_client_links_to_its_root_and_leaves_the_answer_on_record(panel, conn):
    as_person(panel)
    name, root = a_trip(panel)
    answer = panel.client.post(URL, json=option_body(root))
    assert answer.status_code == 201
    option = answer.get_json()["operacion"]["id"]
    assert row(conn, option, "type", "alternative_of", "quoted_price", "supplier_name", "vendedor_id") == ("quote", root, 41000, "Hotel Do", panel.person)
    assert row(conn, option, "client_id") == row(conn, root, "client_id") and clients_named(conn, panel.tenant, name) == 1     # the same client, never a second one
    assert conn.execute("SELECT after FROM history WHERE entity = 'operation' AND entity_id = %s AND action = 'alternative_answer'", (option,)).fetchone() == ("alternative",)


def test_an_option_added_from_another_option_links_to_the_root_not_to_a_chain(panel, conn):
    as_person(panel)
    _, root = a_trip(panel)
    first = panel.client.post(URL, json=option_body(root)).get_json()["operacion"]["id"]
    second = panel.client.post(URL, json=option_body(first, price="39000")).get_json()["operacion"]["id"]
    assert row(conn, second, "alternative_of") == (root,)


def test_what_the_form_leaves_out_is_the_trips_own_client_destination_and_dates(panel, conn):
    as_person(panel)
    name, root = a_trip(panel, adults="2")
    answer = panel.client.post(URL, json={"tipo": "cotizacion", "opcion_de": root, "price": "39500", "commission": "2000", "supplier": "Hotel Do"})   # only what differs between options
    assert answer.status_code == 201
    option = answer.get_json()["operacion"]["id"]
    columns = ("destination", "departure_date", "return_date", "adults", "client_id")
    assert row(conn, option, *columns) == row(conn, root, *columns) and clients_named(conn, panel.tenant, name) == 1


@pytest.mark.parametrize("root_of", ["a sale", "nothing", "a string"])
def test_a_trip_that_is_not_an_open_quote_of_the_franchise_is_not_found_and_nothing_is_written(panel, conn, root_of):
    as_person(panel)
    sold = panel.client.post(URL, json={**quote_body(), "tipo": "venta", "payment_due_date": "2026-11-30", "currency": "MXN"}).get_json()["operacion"]["id"]
    before = conn.execute("SELECT count(*) FROM operations WHERE tenant_id = %s", (panel.tenant,)).fetchone()[0]
    root = {"a sale": sold, "nothing": 99999999, "a string": "uno"}[root_of]
    answer = panel.client.post(URL, json=option_body(root))
    assert answer.status_code == 404 and conn.execute("SELECT count(*) FROM operations WHERE tenant_id = %s", (panel.tenant,)).fetchone()[0] == before


def test_a_trip_of_another_franchise_is_not_found(panel, conn, tmp_path):
    as_person(panel)
    _, root = a_trip(panel)
    other = Panel(conn, tmp_path)
    as_person(other)
    assert other.client.post(URL, json=option_body(root)).status_code == 404


def test_a_restricted_staff_member_cannot_add_an_option_to_a_trip_that_is_not_theirs(panel, conn):
    as_person(panel)
    _, root = a_trip(panel)
    colleague = make_salesperson(conn, panel.tenant)
    as_person(panel, colleague, owner=False)
    assert panel.client.post(URL, json=option_body(root)).status_code == 404                       # without «see all»: not the owner's trips


def test_an_option_is_a_quote_and_needs_the_flag(panel, monkeypatch):
    as_person(panel)
    _, root = a_trip(panel)
    assert panel.client.post(URL, json={**option_body(root), "tipo": "venta"}).status_code == 400
    monkeypatch.delenv("QUOTE_ALTERNATIVES")
    assert panel.client.post(URL, json=option_body(root)).status_code == 400


def test_only_an_option_that_is_exactly_one_the_trip_has_is_a_repeat(panel, conn):
    as_person(panel)
    _, root = a_trip(panel, supplier="Hotel Do", price="41000")
    different = panel.client.post(URL, json=option_body(root, price="39000"))                       # same client, destination and dates are expected of an option
    assert different.status_code == 201
    identical = panel.client.post(URL, json=option_body(root, price="41000"))
    assert identical.status_code == 409 and identical.get_json()["repetida"]["tipo"] == "quote"
    assert panel.client.post(URL, json={**option_body(root, price="41000"), "confirmado": True}).status_code == 201


# ---- choosing an option

def sale_form(**kw):
    return {"commission": "2500", "supplier": "Mayoreo Sol", "payment_due_date": "2026-11-30", "currency": "MXN", **kw}


def a_trip_of_two(panel):
    name, root = a_trip(panel)
    option = panel.client.post(URL, json=option_body(root)).get_json()["operacion"]["id"]
    return name, root, option


def test_choosing_an_option_makes_it_the_sale_and_closes_the_others_in_one_step(panel, conn):
    as_person(panel)
    name, root, option = a_trip_of_two(panel)
    answer = panel.client.post(f"/api/crm/ventas/{option}/elegir", json=sale_form())
    assert answer.status_code == 200 and answer.get_json()["operacion"]["cerradas"] == 1
    assert row(conn, option, "type", "status", "sale_price", "commission") == ("sale", "active", 41000, 2500)
    assert row(conn, root, "type", "status", "closure_reason") == ("quote", "lost", "Eligió otra opción")


def payments_of(conn, operation_id):
    return conn.execute("SELECT amount FROM active_payments WHERE operation_id = %s", (operation_id,)).fetchall()


def test_a_sale_said_to_be_paid_logs_the_whole_price_at_once_and_needs_no_due_date(panel, conn):
    as_person(panel)
    _, root, option = a_trip_of_two(panel)
    form = sale_form(pagada=True)
    del form["payment_due_date"]
    answer = panel.client.post(f"/api/crm/ventas/{option}/elegir", json=form)
    assert answer.status_code == 200
    assert [float(a) for (a,) in payments_of(conn, option)] == [41000.0] and row(conn, option, "type") == ("sale",) and row(conn, root, "status") == ("lost",)


def test_without_the_paid_box_no_payment_is_logged(panel, conn):
    as_person(panel)
    _, _, option = a_trip_of_two(panel)
    assert panel.client.post(f"/api/crm/ventas/{option}/elegir", json=sale_form()).status_code == 200
    assert payments_of(conn, option) == []


def test_what_the_sale_lacks_comes_back_by_field_and_nothing_changes(panel, conn):
    as_person(panel)
    _, root, option = a_trip_of_two(panel)
    answer = panel.client.post(f"/api/crm/ventas/{option}/elegir", json={})
    assert answer.status_code == 422 and "payment_due_date" in answer.get_json()["errores"]
    assert row(conn, option, "type") == ("quote",) and row(conn, root, "status") == ("active",)


def test_a_version_that_moved_is_refused_and_nothing_is_closed(panel, conn):
    as_person(panel)
    _, root, option = a_trip_of_two(panel)
    answer = panel.client.post(f"/api/crm/ventas/{option}/elegir", json=sale_form(version=99))
    assert answer.status_code == 409 and row(conn, option, "type") == ("quote",) and row(conn, root, "status") == ("active",)


def test_a_staff_member_cannot_choose_and_a_closed_or_missing_quote_is_not_found(panel, conn):
    as_person(panel)
    _, root, option = a_trip_of_two(panel)
    colleague = make_salesperson(conn, panel.tenant)
    as_person(panel, colleague, owner=False)
    assert panel.client.post(f"/api/crm/ventas/{option}/elegir", json=sale_form()).status_code == 403
    as_person(panel)
    assert panel.client.post(f"/api/crm/ventas/{option}/elegir", json=sale_form()).status_code == 200
    assert panel.client.post(f"/api/crm/ventas/{option}/elegir", json=sale_form()).status_code == 404       # it is a sale now
    assert panel.client.post(f"/api/crm/ventas/{root}/elegir", json=sale_form()).status_code == 404         # it was closed by the choice
    assert panel.client.post("/api/crm/ventas/99999999/elegir", json=sale_form()).status_code == 404


def test_the_option_of_somebody_else_stays_open_when_the_person_cannot_close_it(panel, conn):
    as_person(panel)
    _, root, option = a_trip_of_two(panel)
    seller = make_salesperson(conn, panel.tenant)
    conn.execute("UPDATE operations SET vendedor_id = %s WHERE id = %s", (seller, option))        # the seller chooses their own option; the other one is the first person's
    conn.commit()
    result = choose_option(conn, panel.tenant, seller, False, option, sale_form())
    assert result["cerradas"] == 0 and result["abiertas_de_otros"] == 1
    assert row(conn, root, "status") == ("active",) and row(conn, option, "type") == ("sale",)


def test_choosing_in_a_franchise_without_the_flag_closes_nothing_else(panel, conn, monkeypatch):
    as_person(panel)
    _, root, option = a_trip_of_two(panel)
    monkeypatch.delenv("QUOTE_ALTERNATIVES")
    answer = panel.client.post(f"/api/crm/ventas/{option}/elegir", json=sale_form())
    assert answer.status_code == 200 and answer.get_json()["operacion"]["cerradas"] == 0 and row(conn, root, "status") == ("active",)
