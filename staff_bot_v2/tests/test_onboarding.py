# -*- coding: utf-8 -*-
"""`provision.create_franchise` and `provision.set_panel_access`: how a franchise is born and how a person gets their own panel login now that the old app is retired. Against the shared test database: every email, slug and number is
made fresh because earlier runs leave their rows."""
import random
import uuid

import pytest
from werkzeug.security import check_password_hash

from staff_bot_v2 import provision
from staff_bot_v2.tests._factories import make_salesperson, make_tenant
from staff_bot_v2.tests.test_webhook import conn, link_secret  # noqa: F401
from staff_bot_v2.webhook import find_salesperson

PASSWORD = "una-contraseña-larga"


def fresh():
    token = uuid.uuid4().hex[:10]
    return {"franchise": f"Bumeran Polaris {token}", "email": f"agencia-{token}@example.test", "owner": "Socia Prueba", "whatsapp": "57" + "".join(random.choice("0123456789") for _ in range(8)), "slug": f"polaris-{token}"}


def test_a_franchise_is_born_with_a_ceiling_on_its_ai_spend(conn):
    """A NULL budget is no cap: a franchise of a third party (or a loop) could spend without limit and, with Anthropic's own cap reached, stop the bot for everyone (document 42)."""
    tenant, _ = provision.create_franchise(conn, password=PASSWORD, **fresh())
    with conn.cursor() as cur:
        cur.execute("SELECT presupuesto_diario_usd, presupuesto_mensual_usd FROM tenants WHERE id = %s", (tenant,))
        daily, monthly = cur.fetchone()
    assert float(daily) == provision.DEFAULT_DAILY_BUDGET_USD and float(monthly) == provision.DEFAULT_MONTHLY_BUDGET_USD
    assert 0 < daily < monthly


def test_a_franchise_is_born_without_a_login_and_its_owner_has_one_and_the_bot_recognizes_them(conn):
    data = fresh()
    tenant, owner = provision.create_franchise(conn, password=PASSWORD, **data)
    with conn.cursor() as cur:
        cur.execute("SELECT name, email, password_hash, active FROM tenants WHERE id = %s", (tenant,))
        name, email, hashed, active = cur.fetchone()
        cur.execute("SELECT nombre, whatsapp, es_dueno, activo FROM vendedores WHERE id = %s AND tenant_id = %s", (owner, tenant))
        person = cur.fetchone()
    assert name == data["franchise"] and active
    assert email.endswith("@franquicia.invalid") and not check_password_hash(hashed, PASSWORD) and not check_password_hash(hashed, "")    # the franchise itself cannot log in
    assert person == ("Socia Prueba", "+521" + data["whatsapp"], True, True)
    with conn.cursor() as cur:
        cur.execute("SELECT email, password_hash FROM vendedores WHERE id = %s", (owner,))
        owner_email, owner_hash = cur.fetchone()
    assert owner_email == data["email"] and check_password_hash(owner_hash, PASSWORD)                                                       # the owner does
    assert find_salesperson(conn, "whatsapp:+521" + data["whatsapp"]) == (tenant, owner)


def test_the_same_name_is_fine_but_a_repeated_slug_email_or_number_is_refused(conn):
    data = fresh()
    provision.create_franchise(conn, password=PASSWORD, **data)
    same_name = {**fresh(), "franchise": data["franchise"]}                                     # a second franchise under the same brand name
    provision.create_franchise(conn, password=PASSWORD, **same_name)
    for clash in ({"slug": data["slug"]}, {"email": data["email"].upper()}, {"whatsapp": data["whatsapp"]}):
        with pytest.raises(provision.ProvisionError):
            provision.create_franchise(conn, password=PASSWORD, **{**fresh(), **clash})
    conn.rollback()


@pytest.mark.parametrize("change", [{"email": "no-es-correo"}, {"whatsapp": "123"}, {"owner": "A"}])
def test_bad_data_for_a_franchise_is_refused(conn, change):
    with pytest.raises(provision.ProvisionError):
        provision.create_franchise(conn, password=PASSWORD, **{**fresh(), **change})
    with pytest.raises(provision.ProvisionError):
        provision.create_franchise(conn, password="corta", **fresh())


def test_a_person_gets_their_own_panel_login_and_optionally_the_platform_flag(conn):
    tenant = make_tenant(conn)
    number = "58" + "".join(random.choice("0123456789") for _ in range(8))
    person = make_salesperson(conn, tenant, whatsapp="521" + number)
    email = f"yo-{uuid.uuid4().hex[:10]}@example.test"
    assert provision.set_panel_access(conn, whatsapp="+52 1 " + number, email=email.upper(), password=PASSWORD, platform=True) == person
    with conn.cursor() as cur:
        cur.execute("SELECT email, password_hash, es_plataforma FROM vendedores WHERE id = %s", (person,))
        saved_email, hashed, platform = cur.fetchone()
    assert saved_email == email and check_password_hash(hashed, PASSWORD) and platform is True


def test_panel_access_needs_exactly_one_active_person_and_an_unused_email(conn):
    tenant = make_tenant(conn)
    number = "59" + "".join(random.choice("0123456789") for _ in range(8))
    make_salesperson(conn, tenant, whatsapp="521" + number)
    taken = f"usado-{uuid.uuid4().hex[:10]}@example.test"
    other = make_salesperson(conn, tenant)
    with conn.cursor() as cur:
        cur.execute("UPDATE vendedores SET email = %s WHERE id = %s", (taken, other))
    conn.commit()
    with pytest.raises(provision.ProvisionError, match="matched 0"):
        provision.set_panel_access(conn, whatsapp="5500000000", email=f"x-{uuid.uuid4().hex[:8]}@example.test", password=PASSWORD)
    with pytest.raises(provision.ProvisionError, match="already in use"):
        provision.set_panel_access(conn, whatsapp=number, email=taken, password=PASSWORD)
    with pytest.raises(provision.ProvisionError, match="at least"):
        provision.set_panel_access(conn, whatsapp=number, email=f"x-{uuid.uuid4().hex[:8]}@example.test", password="corta")
    conn.rollback()
