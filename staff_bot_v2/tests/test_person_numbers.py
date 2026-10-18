# -*- coding: utf-8 -*-
"""Several WhatsApp numbers for one person (document 48): any active number is that person, the answer goes to the number that wrote, a number belongs to ONE person in the whole system, and the platform
administrator adds and removes them (and deactivates people) from Administración. Against a real Postgres. Every number here is made fresh: numbers are unique across franchises."""
import random

import pytest

from staff_bot_v2 import person_numbers
from staff_bot_v2.person_numbers import NumberProblem
from staff_bot_v2.respond import lookup_destination
from staff_bot_v2.tests._factories import make_salesperson, make_tenant
from staff_bot_v2.tests.test_panel_api import Panel
from staff_bot_v2.tests.test_webhook import conn, link_secret  # noqa: F401
from staff_bot_v2.webhook import find_salesperson


def fresh():
    """A Mexican mobile nobody used: `+521` and ten digits (the prefix 57 keeps clear of the other tests' numbers)."""
    return "+521" + "57" + "".join(random.choice("0123456789") for _ in range(8))


@pytest.fixture()
def scene(conn):
    tenant = make_tenant(conn)
    primary = fresh()
    person = make_salesperson(conn, tenant, whatsapp=primary)
    return tenant, person, primary


def cursor_do(conn, fn):
    with conn.cursor() as cur:
        result = fn(cur)
    conn.commit()
    return result


def test_an_extra_number_is_the_same_person_in_the_inbound_lookup(conn, scene):
    tenant, person, primary = scene
    extra = fresh()
    cursor_do(conn, lambda cur: person_numbers.add_number(cur, tenant, person, extra))
    assert find_salesperson(conn, f"whatsapp:{primary}") == (tenant, person)
    assert find_salesperson(conn, f"whatsapp:{extra}") == (tenant, person)          # the second number is the same Adriana
    assert find_salesperson(conn, "whatsapp:" + fresh()) is None


def test_an_extra_number_of_a_deactivated_person_or_a_removed_number_matches_nobody(conn, scene):
    tenant, person, _ = scene
    extra = fresh()
    number_id = cursor_do(conn, lambda cur: person_numbers.add_number(cur, tenant, person, extra))
    cursor_do(conn, lambda cur: person_numbers.remove_number(cur, tenant, person, number_id))
    assert find_salesperson(conn, f"whatsapp:{extra}") is None
    other = fresh()
    cursor_do(conn, lambda cur: person_numbers.add_number(cur, tenant, person, other))
    cursor_do(conn, lambda cur: cur.execute("UPDATE vendedores SET activo = FALSE WHERE id = %s", (person,)))
    assert find_salesperson(conn, f"whatsapp:{other}") is None


def test_a_number_belongs_to_one_active_person_primary_or_extra(conn, scene):
    tenant, person, primary = scene
    other_tenant = make_tenant(conn)
    stranger = make_salesperson(conn, other_tenant, whatsapp=fresh())
    taken_extra = fresh()
    cursor_do(conn, lambda cur: person_numbers.add_number(cur, tenant, person, taken_extra))
    with pytest.raises(NumberProblem, match="otra persona"):
        cursor_do(conn, lambda cur: person_numbers.add_number(cur, other_tenant, stranger, primary))             # somebody's primary
    conn.rollback()
    with pytest.raises(NumberProblem, match="otra persona"):
        cursor_do(conn, lambda cur: person_numbers.add_number(cur, other_tenant, stranger, taken_extra))         # somebody's extra, in another franchise
    conn.rollback()
    with pytest.raises(NumberProblem, match="ya es de esa persona"):
        cursor_do(conn, lambda cur: person_numbers.add_number(cur, tenant, person, primary))                     # her own
    conn.rollback()


def test_a_number_freed_by_removing_it_can_be_taken_by_another_person(conn, scene):
    tenant, person, _ = scene
    other = make_salesperson(conn, make_tenant(conn), whatsapp=fresh())
    extra = fresh()
    number_id = cursor_do(conn, lambda cur: person_numbers.add_number(cur, tenant, person, extra))
    cursor_do(conn, lambda cur: person_numbers.remove_number(cur, tenant, person, number_id))
    other_tenant = cursor_do(conn, lambda cur: (cur.execute("SELECT tenant_id FROM vendedores WHERE id = %s", (other,)), cur.fetchone()[0])[1])
    cursor_do(conn, lambda cur: person_numbers.add_number(cur, other_tenant, other, extra))
    assert find_salesperson(conn, f"whatsapp:{extra}") == (other_tenant, other)


def test_the_answer_goes_to_the_number_that_wrote_and_to_the_primary_when_none_did(conn, scene):
    tenant, person, primary = scene
    extra = fresh()
    cursor_do(conn, lambda cur: person_numbers.add_number(cur, tenant, person, extra))
    assert lookup_destination(conn, tenant, person) == primary                                    # nobody wrote yet
    cursor_do(conn, lambda cur: person_numbers.remember_reply_number(cur, tenant, person, extra))
    assert lookup_destination(conn, tenant, person) == extra                                      # she wrote from the second
    cursor_do(conn, lambda cur: person_numbers.remember_reply_number(cur, tenant, person, primary))
    assert lookup_destination(conn, tenant, person) == primary


def test_a_reply_number_that_is_no_longer_hers_is_not_used(conn, scene):
    tenant, person, primary = scene
    extra = fresh()
    number_id = cursor_do(conn, lambda cur: person_numbers.add_number(cur, tenant, person, extra))
    cursor_do(conn, lambda cur: person_numbers.remember_reply_number(cur, tenant, person, extra))
    cursor_do(conn, lambda cur: person_numbers.remove_number(cur, tenant, person, number_id))
    assert lookup_destination(conn, tenant, person) == primary


def test_removing_the_primary_promotes_the_oldest_extra_and_the_last_number_cannot_be_removed(conn, scene):
    tenant, person, primary = scene
    first, second = fresh(), fresh()
    cursor_do(conn, lambda cur: person_numbers.add_number(cur, tenant, person, first))
    cursor_do(conn, lambda cur: person_numbers.add_number(cur, tenant, person, second))
    cursor_do(conn, lambda cur: person_numbers.remove_number(cur, tenant, person, None))
    listed = cursor_do(conn, lambda cur: person_numbers.numbers_of(cur, tenant, person))
    assert [n["whatsapp"] for n in listed] == [first, second] and listed[0]["principal"]
    assert find_salesperson(conn, f"whatsapp:{primary}") is None and find_salesperson(conn, f"whatsapp:{first}") == (tenant, person)
    cursor_do(conn, lambda cur: person_numbers.remove_number(cur, tenant, person, listed[1]["id"]))
    with pytest.raises(NumberProblem, match="único"):
        cursor_do(conn, lambda cur: person_numbers.remove_number(cur, tenant, person, None))
    conn.rollback()


def test_the_database_itself_refuses_one_extra_number_held_by_two_people(conn, scene):
    tenant, person, _ = scene
    colleague = make_salesperson(conn, tenant, whatsapp=fresh())
    shared = fresh()
    cursor_do(conn, lambda cur: cur.execute("INSERT INTO vendedor_numeros (tenant_id, vendedor_id, whatsapp) VALUES (%s, %s, %s)", (tenant, person, shared)))
    import psycopg
    with pytest.raises(psycopg.errors.UniqueViolation):
        cursor_do(conn, lambda cur: cur.execute("INSERT INTO vendedor_numeros (tenant_id, vendedor_id, whatsapp) VALUES (%s, %s, %s)", (tenant, colleague, shared)))
    conn.rollback()


# ---- the administrator's routes ----

@pytest.fixture()
def panel(conn, tmp_path):
    return Panel(conn, tmp_path)


def as_admin(panel):
    with panel.client.session_transaction() as s:
        s.update(authenticated=True, tenant_id=panel.tenant, es_dueno=True, is_admin=True)
    return panel


def test_only_the_platform_administrator_manages_numbers(panel):
    url = f"/api/crm/franquicias/{panel.tenant}/personas/{panel.person}"
    assert panel.client.get(f"/api/crm/franquicias/{panel.tenant}/personas").status_code == 401
    with panel.client.session_transaction() as s:
        s.update(authenticated=True, tenant_id=panel.tenant, es_dueno=True)           # an owner is not the administrator
    assert panel.client.get(f"/api/crm/franquicias/{panel.tenant}/personas").status_code == 403
    assert panel.client.post(f"{url}/numeros", json={"whatsapp": "5574087603"}).status_code == 403
    assert panel.client.delete(f"{url}/numeros/principal").status_code == 403
    assert panel.client.post(f"{url}/activo", json={"activo": False}).status_code == 403


def test_the_administrator_adds_a_number_to_a_person_lists_it_and_removes_it(panel, conn):
    as_admin(panel)
    url = f"/api/crm/franquicias/{panel.tenant}/personas/{panel.person}"
    extra = fresh()[-10:]
    added = panel.client.post(f"{url}/numeros", json={"whatsapp": extra})
    assert added.status_code == 201 and [n["principal"] for n in added.get_json()["numeros"]] == [True, False]
    assert added.get_json()["numeros"][1]["whatsapp"] == "+521" + extra               # ten digits are a Mexican mobile
    assert find_salesperson(conn, "whatsapp:+521" + extra) == (panel.tenant, panel.person)
    listed = panel.client.get(f"/api/crm/franquicias/{panel.tenant}/personas").get_json()["personas"]
    me = next(p for p in listed if p["id"] == panel.person)
    assert len(me["numeros"]) == 2 and set(me) == {"id", "nombre", "es_dueno", "activo", "email", "numeros"}
    removed = panel.client.delete(f"{url}/numeros/{me['numeros'][1]['id']}")
    assert removed.status_code == 200 and len(removed.get_json()["numeros"]) == 1


def test_a_number_that_belongs_to_someone_else_or_is_not_a_number_is_refused(panel, conn):
    as_admin(panel)
    url = f"/api/crm/franquicias/{panel.tenant}/personas/{panel.person}"
    colleague = make_salesperson(conn, make_tenant(conn), whatsapp=fresh())
    with conn.cursor() as cur:
        cur.execute("SELECT whatsapp FROM vendedores WHERE id = %s", (colleague,))
        theirs = cur.fetchone()[0]
    assert panel.client.post(f"{url}/numeros", json={"whatsapp": theirs}).status_code == 409
    assert panel.client.post(f"{url}/numeros", json={"whatsapp": "123"}).status_code == 400
    assert panel.client.post(f"/api/crm/franquicias/{panel.tenant}/personas/999999999/numeros", json={"whatsapp": fresh()}).status_code == 404
    assert panel.client.delete(f"{url}/numeros/principal").status_code == 409        # her only number
    assert panel.client.delete(f"{url}/numeros/abc").status_code == 400


def test_the_administrator_cannot_touch_the_numbers_of_a_person_through_another_franchise(panel, conn):
    as_admin(panel)
    other_tenant = make_tenant(conn)
    assert panel.client.post(f"/api/crm/franquicias/{other_tenant}/personas/{panel.person}/numeros", json={"whatsapp": fresh()}).status_code == 404


def test_the_administrator_deactivates_and_reactivates_a_person_but_keeps_the_last_owner(panel, conn):
    as_admin(panel)
    owner = make_salesperson(conn, panel.tenant, owner=True, whatsapp=fresh())
    staff = make_salesperson(conn, panel.tenant, whatsapp=fresh())
    url = f"/api/crm/franquicias/{panel.tenant}/personas"
    assert panel.client.post(f"{url}/{owner}/activo", json={"activo": False}).status_code == 409           # the only owner
    assert panel.client.post(f"{url}/{staff}/activo", json={"activo": False}).status_code == 200
    with conn.cursor() as cur:
        cur.execute("SELECT activo FROM vendedores WHERE id = %s", (staff,))
        assert cur.fetchone() == (False,)
    assert panel.client.post(f"{url}/{staff}/activo", json={"activo": True}).status_code == 200
    assert panel.client.post(f"{url}/{staff}/activo", json={"activo": "si"}).status_code == 400


def test_a_person_does_not_come_back_if_one_of_her_numbers_was_taken_meanwhile(panel, conn):
    as_admin(panel)
    staff = make_salesperson(conn, panel.tenant, whatsapp=fresh())
    with conn.cursor() as cur:
        cur.execute("SELECT whatsapp FROM vendedores WHERE id = %s", (staff,))
        mine = cur.fetchone()[0]
    url = f"/api/crm/franquicias/{panel.tenant}/personas/{staff}/activo"
    assert panel.client.post(url, json={"activo": False}).status_code == 200
    make_salesperson(conn, make_tenant(conn), whatsapp=mine)               # somebody else now has her number
    assert panel.client.post(url, json={"activo": True}).status_code == 409


def test_adding_a_person_is_refused_when_the_number_is_somebodys_extra(panel, conn):
    as_admin(panel)
    extra = fresh()
    cursor_do(conn, lambda cur: person_numbers.add_number(cur, panel.tenant, panel.person, extra))
    answer = panel.client.post(f"/api/crm/franquicias/{panel.tenant}/personas", json={"nombre": "Otra Persona", "whatsapp": extra})
    assert answer.status_code == 409
