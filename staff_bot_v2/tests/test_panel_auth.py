# -*- coding: utf-8 -*-
"""The panel's login and the franchise team, served by the staff bot (`panel_auth.py`). Through Flask's test client against a real Postgres, like `test_panel_api.py`.
The test database keeps what earlier runs wrote, and emails and numbers are unique across franchises: every email and number here is made fresh."""
import random
import uuid

import pytest
from psycopg.types.json import Jsonb
from werkzeug.security import generate_password_hash

from staff_bot_v2 import login_throttle, panel_auth
from staff_bot_v2.tests._factories import make_salesperson, make_tenant
from staff_bot_v2.tests.test_convert_quote import quote
from staff_bot_v2.tests.test_panel_api import Panel
from staff_bot_v2.tests.test_webhook import conn, link_secret  # noqa: F401
from staff_bot_v2.webhook import find_salesperson

PASSWORD = "una-contraseña-larga"


@pytest.fixture(autouse=True)
def forget_failures(conn, monkeypatch):
    monkeypatch.delenv("PANEL_PROXY_SECRET", raising=False)   # the address counter is off unless a test turns it on
    with conn.cursor() as cur:
        cur.execute("DELETE FROM login_failures")
    conn.commit()


@pytest.fixture()
def panel(conn, tmp_path):
    return Panel(conn, tmp_path)


def mail(label="x"):
    return f"{label}-{uuid.uuid4().hex[:10]}@example.test"


def number():
    """Ten digits nobody used (the prefix 56 keeps clear of the factories' numbers)."""
    return "56" + "".join(random.choice("0123456789") for _ in range(8))


def door(conn, email=None, password=PASSWORD, *, admin=False):
    """A franchise with its own door. Returns (tenant id, email)."""
    email = email or mail("agencia")
    with conn.cursor() as cur:
        cur.execute("INSERT INTO tenants (slug, name, email, password_hash, is_admin) VALUES (%s, 'Agencia de prueba', %s, %s, %s) RETURNING id",
                    (f"slug-{email}", email, generate_password_hash(password), admin))
        (tenant,) = cur.fetchone()
    conn.commit()
    return tenant, email


def person(conn, tenant, email=None, password=PASSWORD, *, owner=False, platform=False, active=True):
    """A salesperson with panel access. Returns (id, email)."""
    email = email or mail("persona")
    who = make_salesperson(conn, tenant, owner=owner)
    with conn.cursor() as cur:
        cur.execute("UPDATE vendedores SET email = %s, password_hash = %s, es_plataforma = %s, activo = %s WHERE id = %s", (email, generate_password_hash(password), platform, active, who))
    conn.commit()
    return who, email


def login(panel, email, password=PASSWORD):
    return panel.client.post("/login", json={"email": email, "password": password})


def as_owner(panel, tenant=None, *, owner=True):
    with panel.client.session_transaction() as s:
        s.update(authenticated=True, tenant_id=tenant or panel.tenant, es_dueno=owner)
    return panel


def add_person(panel, tenant=None, **body):
    """Adds a person the only way that exists now: as the platform administrator, on a client of their own (the test's own session is left alone)."""
    admin = panel.app.test_client()
    with admin.session_transaction() as s:
        s.update(authenticated=True, tenant_id=panel.tenant, es_dueno=True, is_admin=True)
    return admin.post(f"/api/crm/franquicias/{tenant or panel.tenant}/personas", json=body)


# ---- the two doors ----

def test_the_franchises_own_door_works_with_the_copied_hash_and_keeps_the_shape_the_panel_reads(panel):
    tenant, email = door(panel.conn)
    answer = login(panel, email.upper())                                            # the email is not case sensitive
    assert answer.status_code == 200 and answer.get_json() == {"success": True, "tenant_name": "Agencia de prueba", "is_admin": False}
    check = panel.client.get("/api/auth/check")
    assert check.status_code == 200 and check.get_json()["tenant_id"] == tenant and check.get_json()["authenticated"] is True and check.get_json()["es_dueno"] is True


def test_a_person_enters_with_their_own_email_and_password_and_the_platform_flag_makes_the_administrator(panel):
    tenant, _ = door(panel.conn)
    owner, owner_email = person(panel.conn, tenant, owner=True, platform=True)
    seller, seller_email = person(panel.conn, tenant)
    assert login(panel, owner_email).get_json()["is_admin"] is True
    check = panel.client.get("/api/auth/check").get_json()
    assert check["es_dueno"] is True and check["tenant_id"] == tenant and owner
    assert login(panel, seller_email).get_json()["is_admin"] is False
    assert panel.client.get("/api/auth/check").get_json()["es_dueno"] is False and seller
    assert panel.client.get("/api/auth/check").get_json()["vendedor_id"] == seller                     # the panel knows which sales are theirs


def test_wrong_password_unknown_email_and_a_deactivated_person_are_refused_the_same_way(panel):
    tenant, agency = door(panel.conn)
    _, gone = person(panel.conn, tenant, active=False)
    for email, password in ((agency, "otra"), (mail("nadie"), PASSWORD), (gone, PASSWORD), ("", ""), (agency, "")):
        answer = login(panel, email, password)
        assert answer.status_code == 401 and answer.get_json() == {"success": False, "error": "Invalid credentials"}
    assert panel.client.get("/api/auth/check").status_code == 401


def test_five_failures_lock_that_email_for_a_while_and_a_good_login_clears_the_count(panel):
    _, agency = door(panel.conn)
    for _ in range(panel_auth.MAX_FAILS - 1):
        assert login(panel, agency, "mal").status_code == 401
    assert login(panel, agency).status_code == 200                                  # under the limit: it enters and the count is gone
    for _ in range(panel_auth.MAX_FAILS):
        login(panel, agency, "mal")
    assert login(panel, agency).status_code == 429                                  # locked, even with the right password
    assert login(panel, mail("otra"), "mal").status_code == 401                     # another email is not locked


def test_logout_closes_the_session(panel):
    _, agency = door(panel.conn)
    login(panel, agency)
    panel.client.get("/logout")
    assert panel.client.get("/api/auth/check").status_code == 401


# ---- the team ----

def test_only_an_owner_of_the_franchise_reaches_the_team(panel):
    assert panel.client.get("/api/crm/equipo").status_code == 401
    as_owner(panel, owner=False)
    assert panel.client.get("/api/crm/equipo").status_code == 403 and panel.client.post("/api/crm/equipo", json={}).status_code == 403
    as_owner(panel)
    assert panel.client.get("/api/crm/equipo").status_code == 200


def test_adding_someone_saves_their_number_for_sending_and_the_bot_finds_them_by_their_last_ten_digits(panel):
    as_owner(panel)
    digits = number()
    added = add_person(panel, **{"nombre": "  María   López ", "whatsapp": f"{digits[:2]} {digits[2:6]} {digits[6:]}"})
    assert added.status_code == 201
    saved = added.get_json()["persona"]
    assert saved["nombre"] == "María López" and saved["whatsapp"] == "+521" + digits and saved["es_dueno"] is False and saved["activo"] is True and saved["acceso_panel"] is False
    assert find_salesperson(panel.conn, "whatsapp:+521" + digits) == (panel.tenant, saved["id"])
    assert any(row["nombre"] == "María López" for row in panel.client.get("/api/crm/equipo").get_json()["equipo"])


def test_a_number_that_belongs_to_anyone_is_refused_without_saying_whose(panel):
    other = make_tenant(panel.conn, "Otra franquicia")
    digits = number()
    make_salesperson(panel.conn, other, whatsapp="521" + digits)
    as_owner(panel)
    answer = add_person(panel, **{"nombre": "Ana Pérez", "whatsapp": f"+52 1 {digits}"})
    assert answer.status_code == 409 and "otra persona" in answer.get_json()["error"] and "Otra franquicia" not in str(answer.get_json())


@pytest.mark.parametrize("body", [{"nombre": "A", "whatsapp": "5612345678"}, {"nombre": "Ana Pérez", "whatsapp": "123"}, {"nombre": "Ana Pérez"},
                                  {"nombre": "Ana Pérez", "whatsapp": "5612345678", "email": "ana@example.test", "password": "corta1"},
                                  {"nombre": "Ana Pérez", "whatsapp": "5612345678", "password": PASSWORD},
                                  {"nombre": "Ana Pérez", "whatsapp": "5612345678", "email": "no-es-correo"}])
def test_bad_data_is_refused_with_a_reason_and_nothing_is_saved(panel, body):
    as_owner(panel)
    before = len(panel.client.get("/api/crm/equipo").get_json()["equipo"])
    answer = add_person(panel, **body)
    assert answer.status_code == 400 and answer.get_json()["error"]
    assert len(panel.client.get("/api/crm/equipo").get_json()["equipo"]) == before


def test_panel_access_needs_an_email_that_no_one_else_uses_and_then_the_person_can_log_in(panel):
    _, agency = door(panel.conn)
    ana = mail("ana")
    as_owner(panel)
    added = add_person(panel, **{"nombre": "Ana Pérez", "whatsapp": number(), "email": ana, "password": PASSWORD})
    assert added.status_code == 201 and added.get_json()["persona"]["acceso_panel"] is True
    assert add_person(panel, **{"nombre": "Luis Soto", "whatsapp": number(), "email": ana.upper()}).status_code == 409        # the same email
    assert add_person(panel, **{"nombre": "Luis Soto", "whatsapp": number(), "email": agency}).status_code == 409             # an agency's door
    assert login(panel, ana).status_code == 200


def test_deactivating_closes_both_doors_and_reactivating_brings_them_back_but_an_owner_is_not_deactivated_here(panel):
    tenant = panel.tenant
    owner = make_salesperson(panel.conn, tenant, owner=True)
    as_owner(panel)
    ana, digits = mail("ana"), number()
    added = add_person(panel, **{"nombre": "Ana Pérez", "whatsapp": digits, "email": ana, "password": PASSWORD}).get_json()["persona"]
    off = panel.client.patch(f"/api/crm/equipo/{added['id']}", json={"activo": False})
    assert off.status_code == 200 and off.get_json()["persona"]["activo"] is False
    assert find_salesperson(panel.conn, "521" + digits) is None                        # the bot ignores a deactivated number
    assert login(panel, ana).status_code == 401
    as_owner(panel)
    refused = panel.client.patch(f"/api/crm/equipo/{added['id']}", json={"activo": True})
    assert refused.status_code == 403 and "administrador" in refused.get_json()["error"]          # an owner does not bring people back: it is adding them again
    assert find_salesperson(panel.conn, "521" + digits) is None
    as_platform_admin(panel)
    assert panel.client.patch(f"/api/crm/equipo/{added['id']}", json={"activo": True}).status_code == 200
    assert find_salesperson(panel.conn, "521" + digits) == (tenant, added["id"])
    assert panel.client.patch(f"/api/crm/equipo/{owner}", json={"activo": False}).status_code == 409


def test_a_person_of_another_franchise_cannot_be_read_or_changed_from_this_one(panel):
    other = make_tenant(panel.conn, "Otra franquicia")
    stranger = make_salesperson(panel.conn, other)
    as_owner(panel)
    assert panel.client.patch(f"/api/crm/equipo/{stranger}", json={"activo": False}).status_code == 404
    assert all(row["id"] != stranger for row in panel.client.get("/api/crm/equipo").get_json()["equipo"])


def test_changing_a_password_or_a_name_and_asking_for_nothing(panel):
    as_owner(panel)
    added = add_person(panel, **{"nombre": "Ana Pérez", "whatsapp": number(), "email": mail("ana")}).get_json()["persona"]
    assert panel.client.patch(f"/api/crm/equipo/{added['id']}", json={}).status_code == 400
    assert panel.client.patch(f"/api/crm/equipo/{added['id']}", json={"password": "corta"}).status_code == 400
    changed = panel.client.patch(f"/api/crm/equipo/{added['id']}", json={"password": PASSWORD, "nombre": "Ana P. López"})
    assert changed.status_code == 200 and changed.get_json()["persona"]["acceso_panel"] is True and changed.get_json()["persona"]["nombre"] == "Ana P. López"


def test_someone_can_be_added_as_owner_or_as_plain_staff_and_the_default_is_staff(panel):
    as_owner(panel)
    staff = add_person(panel, **{"nombre": "Ana Pérez", "whatsapp": number()}).get_json()["persona"]
    boss = add_person(panel, **{"nombre": "Luis Soto", "whatsapp": number(), "es_dueno": True}).get_json()["persona"]
    assert staff["es_dueno"] is False and boss["es_dueno"] is True
    assert add_person(panel, **{"nombre": "Eva Ríos", "whatsapp": number(), "es_dueno": "true"}).get_json()["persona"]["es_dueno"] is False    # only a real true counts


def test_an_owner_does_not_make_or_unmake_owners_and_nobody_is_added_by_an_owner(panel):
    tenant, _ = door(panel.conn)
    me, my_email = person(panel.conn, tenant, owner=True)
    login(panel, my_email)                                                            # a real session of an owner
    other = add_person(panel, tenant, **{"nombre": "Luis Soto", "whatsapp": number()}).get_json()["persona"]
    promote = panel.client.patch(f"/api/crm/equipo/{other['id']}", json={"es_dueno": True})
    assert promote.status_code == 403 and "dueños" in promote.get_json()["error"]
    assert panel.client.patch(f"/api/crm/equipo/{me}", json={"es_dueno": False}).status_code == 403
    assert panel.client.post("/api/crm/equipo", json={"nombre": "Eva Ríos", "whatsapp": number(), "es_dueno": True}).status_code == 403
    assert [row["es_dueno"] for row in panel.client.get("/api/crm/equipo").get_json()["equipo"] if row["id"] == other["id"]] == [False]


def test_the_administrator_makes_and_unmakes_owners_but_one_always_remains_and_nobody_unmakes_themselves(panel):
    tenant, _ = door(panel.conn)
    me, _ = person(panel.conn, tenant, owner=True)
    with panel.client.session_transaction() as s:                                     # the administrator who is also an owner here: the session knows who is asking
        s.update(authenticated=True, tenant_id=tenant, vendedor_id=me, es_dueno=True, is_admin=True)
    boss = add_person(panel, tenant, **{"nombre": "Luis Soto", "whatsapp": number()}).get_json()["persona"]
    promoted = panel.client.patch(f"/api/crm/equipo/{boss['id']}", json={"es_dueno": True})
    assert promoted.status_code == 200 and promoted.get_json()["persona"]["es_dueno"] is True
    assert panel.client.patch(f"/api/crm/equipo/{me}", json={"es_dueno": False}).status_code == 409                        # not yourself
    demoted = panel.client.patch(f"/api/crm/equipo/{boss['id']}", json={"es_dueno": False})
    assert demoted.status_code == 200 and demoted.get_json()["persona"]["es_dueno"] is False
    assert panel.client.patch(f"/api/crm/equipo/{boss['id']}", json={"es_dueno": "no"}).status_code == 400


def test_the_last_owner_cannot_be_demoted_by_another_session_and_an_owner_is_deactivated_only_after_losing_the_role(panel):
    tenant = panel.tenant
    only = make_salesperson(panel.conn, tenant, owner=True)
    as_platform_admin(panel)                                                           # no person behind this session: it cannot be «yourself»
    assert panel.client.patch(f"/api/crm/equipo/{only}", json={"es_dueno": False}).status_code == 409                       # it would leave none
    second = add_person(panel, **{"nombre": "Luis Soto", "whatsapp": number(), "es_dueno": True}).get_json()["persona"]
    assert panel.client.patch(f"/api/crm/equipo/{second['id']}", json={"activo": False}).status_code == 409                # an owner: first lose the role
    assert panel.client.patch(f"/api/crm/equipo/{second['id']}", json={"es_dueno": False}).status_code == 200
    assert panel.client.patch(f"/api/crm/equipo/{second['id']}", json={"activo": False}).status_code == 200


# ---- the franchises ----

def as_platform_admin(panel):
    with panel.client.session_transaction() as s:
        s.update(authenticated=True, tenant_id=panel.tenant, es_dueno=True, is_admin=True)
    return panel


def new_franchise(**change):
    token = uuid.uuid4().hex[:10]
    return {"franquicia": f"Bumeran Polaris {token}", "email": mail("agencia"), "password": PASSWORD, "dueno": "Socia Prueba", "whatsapp": number(), "slug": f"polaris-{token}", **change}


def test_only_the_platform_administrator_reaches_the_franchises(panel):
    assert panel.client.get("/api/crm/franquicias").status_code == 401
    as_owner(panel)                                                                    # an owner of a franchise is not the platform's administrator
    assert panel.client.get("/api/crm/franquicias").status_code == 403 and panel.client.post("/api/crm/franquicias", json=new_franchise()).status_code == 403
    as_platform_admin(panel)
    assert panel.client.get("/api/crm/franquicias").status_code == 200


def test_a_franchise_is_created_from_the_form_with_its_owner_who_enters_with_their_own_email_and_writes_to_the_bot(panel):
    as_platform_admin(panel)
    data = new_franchise()
    made = panel.client.post("/api/crm/franquicias", json=data)
    assert made.status_code == 201 and "password" not in str(made.get_json())
    listed = {row["slug"]: row for row in panel.client.get("/api/crm/franquicias").get_json()["franquicias"]}
    row = listed[data["slug"]]
    assert row["nombre"] == data["franquicia"] and row["personas"] == 1 and row["duenos"] == 1 and "email" not in row                  # a franchise has no email of its own to show
    assert [(d["nombre"], d["email"], d["acceso_panel"]) for d in row["lista_duenos"]] == [("Socia Prueba", data["email"], True)]
    assert find_salesperson(panel.conn, "521" + data["whatsapp"]) == (made.get_json()["id"], made.get_json()["dueno_id"])
    panel.client.get("/logout")
    entered = login(panel, data["email"], PASSWORD)
    assert entered.status_code == 200
    check = panel.client.get("/api/auth/check").get_json()
    assert check["tenant_id"] == made.get_json()["id"] and check["es_dueno"] is True and check["restringido"] is False


def test_a_repeated_slug_email_or_number_is_told_in_spanish_and_a_bad_form_is_refused(panel):
    as_platform_admin(panel)
    first = new_franchise()
    assert panel.client.post("/api/crm/franquicias", json=first).status_code == 201
    for clash, words in (({"slug": first["slug"]}, "identificador"), ({"email": first["email"]}, "correo"), ({"whatsapp": first["whatsapp"]}, "número")):
        answer = panel.client.post("/api/crm/franquicias", json=new_franchise(**clash))
        assert answer.status_code == 409 and words in answer.get_json()["error"]
    for bad in ({"password": "corta"}, {"email": "no-es-correo"}, {"whatsapp": "123"}, {"dueno": "A"}, {"franquicia": ""}):
        assert panel.client.post("/api/crm/franquicias", json=new_franchise(**bad)).status_code == 400


# ---- «Ver como esta franquicia» ----

def other_franchise_with_a_sale(panel):
    """A second franchise with one sale whose client has a name nobody else has; returns (tenant, client name)."""
    other = make_tenant(panel.conn, "Franquicia de la socia")
    who = make_salesperson(panel.conn, other)
    client = f"Cliente {uuid.uuid4().hex[:8]} Reservado"
    quote(panel.conn, other, who, client, "Cancún", kind="sale")
    return other, client


def test_only_the_platform_administrator_can_start_viewing_another_franchise(panel):
    other, other_client = other_franchise_with_a_sale(panel)
    assert panel.client.post("/api/crm/ver-como", json={"franquicia": other}).status_code == 401
    as_owner(panel)                                                                    # an owner of a franchise is not the platform's administrator
    assert panel.client.post("/api/crm/ver-como", json={"franquicia": other}).status_code == 403
    assert other_client not in str(panel.client.get("/api/crm/ventas").get_json())     # and it never saw hers


def test_while_viewing_the_panel_answers_about_the_other_franchise_and_stopping_brings_back_your_own(panel):
    other, client = other_franchise_with_a_sale(panel)
    with panel.conn.cursor() as cur:
        cur.execute("UPDATE vendedores SET es_dueno = TRUE, nombre = 'Adriana Pérez' WHERE tenant_id = %s", (other,))   # the page greets the owner of the franchise being viewed
    panel.conn.commit()
    as_platform_admin(panel)
    assert client not in str(panel.client.get("/api/crm/ventas").get_json())            # your own franchise does not have it
    started = panel.client.post("/api/crm/ver-como", json={"franquicia": other})
    assert started.status_code == 200 and started.get_json()["nombre"] == "Franquicia de la socia"
    assert client in str(panel.client.get("/api/crm/ventas").get_json())                # now it answers about hers
    assert client in str(panel.client.get("/api/crm/clientes").get_json())
    check = panel.client.get("/api/auth/check").get_json()
    assert check["ver_como"] == {"id": other, "nombre": "Franquicia de la socia", "dueno": "Adriana Pérez"} and check["tenant_id"] == panel.tenant
    assert panel.client.delete("/api/crm/ver-como").status_code == 200
    assert client not in str(panel.client.get("/api/crm/ventas").get_json()) and panel.client.get("/api/auth/check").get_json()["ver_como"] is None


def test_viewing_is_read_only_everywhere_the_panel_changes_something(panel):
    other, _ = other_franchise_with_a_sale(panel)
    as_platform_admin(panel)
    panel.client.post("/api/crm/ver-como", json={"franquicia": other})
    assert panel.client.delete("/api/crm/documentos/1").status_code == 403              # the panel's own write
    assert panel.client.post("/api/crm/equipo", json={"nombre": "Ana Pérez", "whatsapp": number()}).status_code == 403
    assert panel.client.get("/api/crm/equipo").status_code == 200                       # looking at her team is allowed
    with panel.conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM vendedores WHERE tenant_id = %s", (panel.tenant,))
        assert cur.fetchone()[0] == 1                                                   # nothing was added to either franchise by the refused calls
    assert panel.client.post("/api/crm/franquicias", json=new_franchise()).status_code == 201   # the administrator's own tools keep working while viewing


def test_a_bad_or_unknown_franchise_is_refused_and_a_person_who_logs_in_again_is_not_still_viewing(panel):
    other, _ = other_franchise_with_a_sale(panel)
    tenant, _ = door(panel.conn)
    admin, admin_email = person(panel.conn, tenant, owner=True, platform=True)
    login(panel, admin_email)
    assert panel.client.post("/api/crm/ver-como", json={"franquicia": "no"}).status_code == 400
    assert panel.client.post("/api/crm/ver-como", json={"franquicia": 999999999}).status_code == 404
    assert panel.client.post("/api/crm/ver-como", json={"franquicia": other}).status_code == 200
    login(panel, admin_email)                                                           # a new login starts clean
    assert panel.client.get("/api/auth/check").get_json()["ver_como"] is None and admin


# ---- passwords ----

NEW_PASSWORD = "otra-contraseña-larga"


def test_a_person_changes_their_own_password_and_only_the_new_one_works_afterwards(panel):
    tenant, _ = door(panel.conn)
    _, email = person(panel.conn, tenant)
    login(panel, email)
    assert panel.client.post("/api/crm/mi-contrasena", json={"actual": "mal", "nueva": NEW_PASSWORD}).status_code == 400          # 400, never 401: the panel sends a 401 to the login
    assert panel.client.post("/api/crm/mi-contrasena", json={"actual": PASSWORD, "nueva": "corta"}).status_code == 400
    assert panel.client.post("/api/crm/mi-contrasena", json={"actual": PASSWORD, "nueva": PASSWORD}).status_code == 400
    assert panel.client.post("/api/crm/mi-contrasena", json={"actual": PASSWORD, "nueva": NEW_PASSWORD}).status_code == 200
    panel.client.get("/logout")
    assert login(panel, email, PASSWORD).status_code == 401 and login(panel, email, NEW_PASSWORD).status_code == 200


def test_the_franchises_own_door_changes_the_franchises_password_not_a_persons(panel):
    tenant, agency = door(panel.conn)
    person(panel.conn, tenant)
    login(panel, agency)
    assert panel.client.post("/api/crm/mi-contrasena", json={"actual": PASSWORD, "nueva": NEW_PASSWORD}).status_code == 200
    panel.client.get("/logout")
    assert login(panel, agency, NEW_PASSWORD).status_code == 200


def test_changing_a_password_needs_a_session_and_a_wrong_current_one_locks_after_five_tries(panel):
    assert panel.client.post("/api/crm/mi-contrasena", json={"actual": PASSWORD, "nueva": NEW_PASSWORD}).status_code == 401
    tenant, _ = door(panel.conn)
    _, email = person(panel.conn, tenant)
    login(panel, email)
    for _ in range(panel_auth.MAX_FAILS):
        assert panel.client.post("/api/crm/mi-contrasena", json={"actual": "mal", "nueva": NEW_PASSWORD}).status_code == 400
    assert panel.client.post("/api/crm/mi-contrasena", json={"actual": PASSWORD, "nueva": NEW_PASSWORD}).status_code == 429       # locked even with the right one


def test_while_viewing_another_franchise_the_own_password_cannot_be_changed(panel):
    other, _ = other_franchise_with_a_sale(panel)
    as_platform_admin(panel)
    panel.client.post("/api/crm/ver-como", json={"franquicia": other})
    assert panel.client.post("/api/crm/mi-contrasena", json={"actual": PASSWORD, "nueva": NEW_PASSWORD}).status_code == 403


def test_the_administrator_resets_an_owners_password_and_nobody_else_can(panel):
    tenant, _ = door(panel.conn)
    owner, owner_email = person(panel.conn, tenant, owner=True)
    staff, _ = person(panel.conn, tenant)
    url = f"/api/crm/franquicias/{tenant}/personas/{owner}"
    assert panel.client.patch(url, json={"password": NEW_PASSWORD}).status_code == 401
    as_owner(panel)
    assert panel.client.patch(url, json={"password": NEW_PASSWORD}).status_code == 403
    as_platform_admin(panel)
    assert panel.client.patch(url, json={"password": "corta"}).status_code == 400
    assert panel.client.patch(f"/api/crm/franquicias/{tenant}/personas/999999999", json={"password": NEW_PASSWORD}).status_code == 404
    assert panel.client.patch(f"/api/crm/franquicias/{tenant}/personas/{staff}", json={"password": NEW_PASSWORD}).status_code == 404      # only an owner
    assert panel.client.patch(f"/api/crm/franquicias/{make_tenant(panel.conn)}/personas/{owner}", json={"password": NEW_PASSWORD}).status_code == 404   # of THAT franchise
    assert panel.client.patch(url, json={"password": NEW_PASSWORD}).status_code == 200
    panel.client.get("/logout")
    assert login(panel, owner_email, PASSWORD).status_code == 401 and login(panel, owner_email, NEW_PASSWORD).status_code == 200


def test_an_owner_with_no_panel_access_gets_it_from_the_administrator_with_a_password_and_an_email(panel):
    tenant = make_tenant(panel.conn)
    owner = make_salesperson(panel.conn, tenant, owner=True)                                    # the factory leaves the owner without an email or a password
    as_platform_admin(panel)
    url = f"/api/crm/franquicias/{tenant}/personas/{owner}"
    assert panel.client.patch(url, json={"password": NEW_PASSWORD}).status_code == 400            # no email yet: it is asked
    mine = mail("duena")
    assert panel.client.patch(url, json={"password": NEW_PASSWORD, "email": mine}).status_code == 200
    panel.client.get("/logout")
    assert login(panel, mine, NEW_PASSWORD).status_code == 200


# ---- staff sees only their own work ----

def staff_session(panel, who, tenant=None):
    with panel.client.session_transaction() as s:
        s.update(authenticated=True, tenant_id=tenant or panel.tenant, vendedor_id=who, es_dueno=False)
    return panel


def test_a_staff_member_sees_only_the_trips_they_registered_and_the_owner_sees_all(panel):
    mine = make_salesperson(panel.conn, panel.tenant)
    theirs = make_salesperson(panel.conn, panel.tenant)
    my_client, their_client = f"Mio {uuid.uuid4().hex[:8]} Cliente", f"Ajeno {uuid.uuid4().hex[:8]} Cliente"
    quote(panel.conn, panel.tenant, mine, my_client, "Cancún", kind="sale")
    quote(panel.conn, panel.tenant, theirs, their_client, "Oaxaca", kind="sale")
    as_owner(panel)
    everything = str(panel.client.get("/api/crm/ventas").get_json())
    assert my_client in everything and their_client in everything
    staff_session(panel, mine)
    only_mine = str(panel.client.get("/api/crm/ventas").get_json())
    assert my_client in only_mine and their_client not in only_mine
    assert panel.client.get("/api/auth/check").get_json()["restringido"] is True


def test_the_franchise_level_screens_are_for_owners_and_a_staff_member_gets_403(panel):
    mine = make_salesperson(panel.conn, panel.tenant)
    staff_session(panel, mine)
    for path in ("/api/crm/clientes", "/api/crm/comisiones", "/api/crm/reportes", "/api/crm/proximos"):
        assert panel.client.get(path).status_code == 403, path
    as_owner(panel)
    for path in ("/api/crm/clientes", "/api/crm/comisiones", "/api/crm/reportes", "/api/crm/proximos"):
        assert panel.client.get(path).status_code == 200, path


def test_a_staff_member_gets_only_the_documents_of_their_own_trips_and_cannot_delete_any(panel):
    mine = make_salesperson(panel.conn, panel.tenant)
    theirs = make_salesperson(panel.conn, panel.tenant)
    my_trip = quote(panel.conn, panel.tenant, mine, "Cliente Mío Uno", "Cancún", kind="sale")
    their_trip = quote(panel.conn, panel.tenant, theirs, "Cliente Ajeno Dos", "Oaxaca", kind="sale")
    from staff_bot_v2.tests._factories import make_document
    my_document = make_document(panel.conn, panel.tenant, my_trip, "voucher")
    their_document = make_document(panel.conn, panel.tenant, their_trip, "voucher")
    staff_session(panel, mine)
    assert [d["id"] for d in panel.client.get(f"/api/crm/ventas/{my_trip}/documentos").get_json()["documentos"]] == [my_document]
    assert panel.client.get(f"/api/crm/ventas/{their_trip}/documentos").get_json()["documentos"] == []
    assert panel.client.get(f"/api/crm/documentos/{their_document}").status_code == 404
    assert panel.client.delete(f"/api/crm/documentos/{my_document}").status_code == 403


def test_a_session_from_the_old_login_has_no_role_and_is_not_restricted_until_it_expires(panel):
    with panel.client.session_transaction() as s:
        s.update(authenticated=True, tenant_id=panel.tenant, vendedor_id=make_salesperson(panel.conn, panel.tenant))   # what the old app wrote: no `es_dueno` at all
    assert panel.client.get("/api/crm/clientes").status_code == 200
    assert panel.client.get("/api/auth/check").get_json()["restringido"] is False


def test_only_the_platform_administrator_adds_people_to_a_franchise_and_an_unknown_franchise_is_not_found(panel):
    body = {"nombre": "Ana Pérez", "whatsapp": number()}
    as_owner(panel)
    assert panel.client.post(f"/api/crm/franquicias/{panel.tenant}/personas", json=body).status_code == 403          # an owner is not the administrator
    as_platform_admin(panel)
    assert panel.client.post("/api/crm/franquicias/999999/personas", json=body).status_code == 404
    other = make_tenant(panel.conn, "Otra franquicia")
    added = panel.client.post(f"/api/crm/franquicias/{other}/personas", json=body)                                    # any franchise, not only the session's own
    assert added.status_code == 201 and added.get_json()["persona"]["nombre"] == "Ana Pérez"


# ---- the failed-login counter lives in the database and also counts per address (login_throttle.py) ----

PROXY_SECRET = "s" * 40


def login_from(panel, email, password, *, ip=None, secret=None, forwarded=None):
    headers = {}
    if ip:
        headers["X-Voyage-Client-IP"] = ip
    if secret:
        headers["X-Voyage-Proxy-Secret"] = secret
    if forwarded:
        headers["X-Forwarded-For"] = forwarded
    return panel.client.post("/login", json={"email": email, "password": password}, headers=headers)


def test_the_lock_is_in_the_database_so_a_restart_does_not_forget_it(panel):
    _, agency = door(panel.conn)
    for _ in range(panel_auth.MAX_FAILS):
        login(panel, agency, "mal")
    with panel.conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM login_failures WHERE kind = 'email'")
        assert cur.fetchone()[0] == panel_auth.MAX_FAILS
    assert login(panel, agency).status_code == 429   # what a second process (or the same one after a deploy) would read: the same rows


def test_nothing_readable_is_stored_neither_the_email_nor_the_address(panel, monkeypatch):
    monkeypatch.setenv("PANEL_PROXY_SECRET", PROXY_SECRET)
    typed = "alguien-con-su-contraseña@example.test"
    login_from(panel, typed, "mal", ip="203.0.113.9", secret=PROXY_SECRET)
    with panel.conn.cursor() as cur:
        cur.execute("SELECT kind, key FROM login_failures")
        rows = cur.fetchall()
    assert {kind for kind, _ in rows} == {"email", "ip"}
    assert all("example" not in key and "203.0.113.9" not in key and len(key) == 40 for _, key in rows)


def test_twenty_failures_from_one_address_lock_that_address_even_for_a_fresh_email_and_a_good_login_does_not_clear_it(panel, monkeypatch):
    monkeypatch.setenv("PANEL_PROXY_SECRET", PROXY_SECRET)
    _, mine = door(panel.conn)
    for _ in range(login_throttle.IP_MAX_FAILS):
        assert login_from(panel, mail("x"), "mal", ip="203.0.113.7", secret=PROXY_SECRET).status_code == 401
    assert login_from(panel, mine, PASSWORD, ip="203.0.113.7", secret=PROXY_SECRET).status_code == 429          # locked even with a correct password and an email never tried
    assert login_from(panel, mine, PASSWORD, ip="203.0.113.8", secret=PROXY_SECRET).status_code == 200          # another address is not


def test_a_good_login_clears_the_email_count_but_never_the_address_count(panel, monkeypatch):
    monkeypatch.setenv("PANEL_PROXY_SECRET", PROXY_SECRET)
    _, mine = door(panel.conn)
    for _ in range(login_throttle.IP_MAX_FAILS - 1):
        login_from(panel, mail("x"), "mal", ip="203.0.113.20", secret=PROXY_SECRET)
    assert login_from(panel, mine, PASSWORD, ip="203.0.113.20", secret=PROXY_SECRET).status_code == 200      # signing in to his own account in between...
    login_from(panel, mail("x"), "mal", ip="203.0.113.20", secret=PROXY_SECRET)
    assert login_from(panel, mine, PASSWORD, ip="203.0.113.20", secret=PROXY_SECRET).status_code == 429      # ...did not reset the address: the 20th failure locks it


def test_the_client_address_header_is_believed_only_with_the_right_secret(panel, monkeypatch):
    """Anyone can write `X-Voyage-Client-IP` on a direct call; without the secret it must not choose which address is counted (it would let an attacker dodge or aim the lock)."""
    monkeypatch.setenv("PANEL_PROXY_SECRET", PROXY_SECRET)
    for n in range(login_throttle.IP_MAX_FAILS):
        login_from(panel, mail("x"), "mal", ip=f"198.51.100.{n}", secret="wrong", forwarded="203.0.113.50")   # a different forged address every time, a wrong secret, one real address behind it
    _, mine = door(panel.conn)
    assert login_from(panel, mine, PASSWORD, ip="198.51.100.250", secret="wrong", forwarded="203.0.113.50").status_code == 429   # counted under the real one, not the forged ones


def test_without_the_proxy_secret_only_the_email_is_counted(panel):
    for _ in range(login_throttle.IP_MAX_FAILS + 5):
        assert login_from(panel, mail("x"), "mal", ip="203.0.113.99").status_code == 401   # never 429: the address counter is off
    _, mine = door(panel.conn)
    assert login_from(panel, mine, PASSWORD, ip="203.0.113.99").status_code == 200


def test_the_team_says_which_version_of_the_extension_each_person_used_last_and_whether_it_is_the_newest(panel):
    from staff_bot_v2 import extension_updates
    as_owner(panel)
    newest = ".".join(str(n) for n in extension_updates.latest_version()[0])
    old, current, never = (make_salesperson(panel.conn, panel.tenant) for _ in range(3))
    with panel.conn.cursor() as cur:
        for who, version in ((old, "0.9.1"), (current, newest)):
            cur.execute("INSERT INTO portal_quote_jobs (tenant_id, vendedor_id, portal, request, token_hash, status, result, expires_at, received_at) VALUES (%s, %s, 'hoteldo', '{}', 'x', 'received', %s, now() + interval '1 day', now())",
                        (panel.tenant, who, Jsonb({"ok": True, "extension": version})))
    panel.conn.commit()
    by_id = {row["id"]: row for row in panel.client.get("/api/crm/equipo").get_json()["equipo"]}
    assert by_id[old]["extension"]["version"] == "0.9.1" and by_id[old]["extension"]["al_dia"] is False
    assert by_id[current]["extension"]["version"] == newest and by_id[current]["extension"]["al_dia"] is True
    assert by_id[never]["extension"] is None
