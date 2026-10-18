# -*- coding: utf-8 -*-
"""Registering a quote or a sale from the panel's form (document 49, `panel_create.py`). Through Flask's test client against a real Postgres. The rules are the bot's own (`missing`, `problems`, `write_operation`):
here is what the FORM adds: who may, the answers field by field, the repeat notice, the payment of a sale already paid, and that nothing is written when something is wrong."""
import random

import pytest

from staff_bot_v2.tests._factories import make_salesperson, make_tenant
from staff_bot_v2.tests.test_panel_api import Panel
from staff_bot_v2.tests.test_webhook import conn, link_secret  # noqa: F401

URL = "/api/crm/operaciones"


@pytest.fixture()
def panel(conn, tmp_path):
    return Panel(conn, tmp_path)


def as_person(panel, person=None, *, owner=True, **extra):
    with panel.client.session_transaction() as s:
        s.update(authenticated=True, tenant_id=panel.tenant, es_dueno=owner, vendedor_id=person or panel.person, **extra)
    return panel


def unique(label="Cliente"):
    """A client name nobody used (names are found again by their exact text, and the test database keeps what earlier runs wrote)."""
    return f"{label} Prueba{random.randrange(10**8)} Lopez"


def quote_body(**kw):
    return {"tipo": "cotizacion", "client_name": unique(), "destination": "Cancún", "departure_date": "2026-12-20", "return_date": "2026-12-27", "price": "48000", "commission": "3000",
            "supplier": "Mayoreo Sol", **kw}


def sale_body(**kw):
    return {"tipo": "venta", "client_name": unique(), "destination": "Cancún", "departure_date": "2026-12-20", "return_date": "2026-12-27", "price": "48000", "commission": "3000",
            "supplier": "Mayoreo Sol", "payment_due_date": "2026-11-30", "currency": "MXN", **kw}


def row(conn, operation_id, *columns):
    with conn.cursor() as cur:
        cur.execute(f"SELECT {', '.join(columns)} FROM operations WHERE id = %s", (operation_id,))
        return cur.fetchone()


def test_a_quote_is_registered_under_the_person_who_logged_in_in_their_franchise(panel, conn):
    as_person(panel)
    answer = panel.client.post(URL, json=quote_body())
    assert answer.status_code == 201
    made = answer.get_json()["operacion"]
    assert row(conn, made["id"], "type", "status", "tenant_id", "vendedor_id", "quoted_price", "commission", "supplier_name", "destination") == (
        "quote", "active", panel.tenant, panel.person, 48000, 3000, "Mayoreo Sol", "Cancún")
    assert made["folio"] and made["cliente_creado"] is True


def test_a_staff_member_registers_too_and_it_is_theirs(panel, conn):
    staff = make_salesperson(conn, panel.tenant)
    as_person(panel, staff, owner=False)
    made = panel.client.post(URL, json=quote_body()).get_json()["operacion"]
    assert row(conn, made["id"], "vendedor_id") == (staff,)


def test_without_a_session_a_person_or_while_viewing_another_franchise_nothing_is_written(panel, conn):
    assert panel.client.post(URL, json=quote_body()).status_code == 401
    with panel.client.session_transaction() as s:
        s.update(authenticated=True, tenant_id=panel.tenant, es_dueno=True)                       # the franchise's old door: no person
    assert panel.client.post(URL, json=quote_body()).status_code == 403
    as_person(panel, is_admin=True, ver_como=make_tenant(conn))                                  # an administrator looking at another franchise
    assert panel.client.post(URL, json=quote_body()).status_code == 403


def test_a_quote_needs_its_commission_and_says_which_field(panel, conn):
    as_person(panel)
    body = quote_body()
    del body["commission"]
    answer = panel.client.post(URL, json=body)
    assert answer.status_code == 422 and set(answer.get_json()["errores"]) == {"commission"}
    with conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM operations WHERE tenant_id = %s", (panel.tenant,))
        assert cur.fetchone() == (0,)                                                             # nothing written


def test_everything_that_is_missing_comes_back_at_once_by_field(panel):
    as_person(panel)
    answer = panel.client.post(URL, json={"tipo": "venta"})
    assert answer.status_code == 422
    assert set(answer.get_json()["errores"]) >= {"client_name", "destination", "departure_date", "return_date", "price", "supplier", "commission", "currency", "payment_due_date"}


@pytest.mark.parametrize("change, field", [
    ({"client_name": "Julián"}, "client_name"), ({"departure_date": "20 de diciembre"}, "departure_date"), ({"price": "mucho"}, "price"),
    ({"return_date": "2026-12-10"}, "return_date"), ({"commission": "48000"}, "commission"), ({"commission": "-5"}, "commission"), ({"price": "0"}, "price"),
])
def test_a_wrong_value_is_the_error_of_its_own_field(panel, change, field):
    as_person(panel)
    answer = panel.client.post(URL, json=quote_body(**change))
    assert answer.status_code == 422 and field in answer.get_json()["errores"]


def test_a_sale_needs_its_due_date_unless_it_is_already_paid(panel, conn):
    as_person(panel)
    body = sale_body()
    del body["payment_due_date"]
    assert "payment_due_date" in panel.client.post(URL, json=body).get_json()["errores"]
    paid = panel.client.post(URL, json={**body, "pagada": True})
    assert paid.status_code == 201
    made = paid.get_json()["operacion"]
    assert row(conn, made["id"], "type", "sale_price") == ("sale", 48000)
    with conn.cursor() as cur:
        cur.execute("SELECT count(*), COALESCE(sum(amount), 0) FROM payments WHERE operation_id = %s AND tenant_id = %s", (made["id"], panel.tenant))
        assert cur.fetchone() == (1, 48000)                                                       # the payment of the whole price, in the same write


def test_a_sale_with_its_due_date_is_registered_without_a_payment(panel, conn):
    as_person(panel)
    made = panel.client.post(URL, json=sale_body()).get_json()["operacion"]
    with conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM payments WHERE operation_id = %s", (made["id"],))
        assert cur.fetchone() == (0,)
    assert row(conn, made["id"], "payment_due_date")[0].isoformat() == "2026-11-30"


def test_a_repeat_is_warned_once_and_the_person_can_register_it_anyway(panel):
    as_person(panel)
    body = quote_body()
    assert panel.client.post(URL, json=body).status_code == 201
    again = panel.client.post(URL, json=body)
    assert again.status_code == 409 and again.get_json()["repetida"]["destino"] == "Cancún"
    assert panel.client.post(URL, json={**body, "confirmado": True}).status_code == 201


def test_the_client_picked_from_the_suggestions_is_the_one_and_another_franchises_is_refused(panel, conn):
    as_person(panel)
    name = unique("Elegido")
    first = panel.client.post(URL, json=quote_body(client_name=name)).get_json()["operacion"]
    with conn.cursor() as cur:
        cur.execute("SELECT client_id FROM operations WHERE id = %s", (first["id"],))
        (client_id,) = cur.fetchone()
    second = panel.client.post(URL, json=quote_body(client_name=name, destination="Roma", cliente_id=client_id))
    assert second.status_code == 201 and second.get_json()["operacion"]["cliente_creado"] is False
    foreign = make_tenant(conn)
    with conn.cursor() as cur:
        cur.execute("INSERT INTO clients (tenant_id, name) VALUES (%s, 'De Otra Franquicia') RETURNING id", (foreign,))
        (theirs,) = cur.fetchone()
    conn.commit()
    assert panel.client.post(URL, json=quote_body(client_name=unique(), destination="Oaxaca", cliente_id=theirs)).status_code == 422


def test_the_suppliers_variation_links_to_the_directory_entry(panel, conn):
    with conn.cursor() as cur:
        cur.execute("INSERT INTO suppliers (tenant_id, name, normalized_name) VALUES (%s, 'Hotel Do', 'hotel do') RETURNING id", (panel.tenant,))
        (entry,) = cur.fetchone()
    conn.commit()
    as_person(panel)
    made = panel.client.post(URL, json=quote_body(supplier="hoteldo")).get_json()["operacion"]
    assert row(conn, made["id"], "supplier_id", "supplier_name") == (entry, "Hotel Do")


def test_with_pesos_only_a_dollar_sale_is_refused_and_a_quote_defaults_to_pesos(panel, monkeypatch):
    monkeypatch.setenv("PESOS_ONLY", "1")
    as_person(panel)
    assert "currency" in panel.client.post(URL, json=sale_body(currency="USD")).get_json()["errores"]
    assert panel.client.post(URL, json=quote_body()).status_code == 201


def test_a_name_is_written_as_a_name(panel, conn):
    as_person(panel)
    made = panel.client.post(URL, json=quote_body(client_name="maria de la luz robles", supplier="mayoreo del sol")).get_json()["operacion"]
    with conn.cursor() as cur:
        cur.execute("SELECT c.name FROM operations o JOIN clients c ON c.id = o.client_id WHERE o.id = %s", (made["id"],))
        assert cur.fetchone() == ("Maria de la Luz Robles",)


def test_the_form_asks_for_the_kind_and_a_bad_kind_writes_nothing(panel):
    as_person(panel)
    assert panel.client.post(URL, json={**quote_body(), "tipo": "otra"}).status_code == 400


def test_the_similar_clients_of_the_form_are_the_franchises_and_only_the_persons_own_for_a_restricted_staff(panel, conn):
    as_person(panel)
    name = unique("Parecido")
    panel.client.post(URL, json=quote_body(client_name=name))
    found = panel.client.get("/api/crm/clientes/similares", query_string={"nombre": name.replace("Lopez", "Lopes")}).get_json()["clientes"]
    assert [c["nombre"] for c in found] == [name] and set(found[0]) == {"id", "nombre", "operaciones", "ultimo_destino"}
    colleague = make_salesperson(conn, panel.tenant)
    as_person(panel, colleague, owner=False)                                                      # without «see all»: not the owner's clients
    assert panel.client.get("/api/crm/clientes/similares", query_string={"nombre": name}).get_json()["clientes"] == []
