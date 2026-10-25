# -*- coding: utf-8 -*-
"""The franchise's portal links (`panel_links`): what is stored is checked, each franchise has its own list, everyone sees it and only an owner changes it."""
import pytest

from staff_bot_v2.panel_links import MAX_LINKS, LinkProblem, clean_name, clean_url
from staff_bot_v2.schema import READER_ROLE
from staff_bot_v2.tests._factories import make_tenant
from staff_bot_v2.tests.test_panel_api import Panel, panel  # noqa: F401
from staff_bot_v2.tests.test_webhook import conn, link_secret  # noqa: F401


def as_staff(p):
    p.login()
    with p.client.session_transaction() as s:
        s["es_dueno"], s["vendedor_id"] = False, p.person
    return p


def add(p, name, url, expect=201):
    response = p.client.post("/api/crm/portales", json={"nombre": name, "url": url})
    assert response.status_code == expect, response.get_json()
    return response.get_json()


# ---- the address: a link other people click ----

@pytest.mark.parametrize("raw, stored", [
    ("https://es-hoteldo.e-agencias.com/", "https://es-hoteldo.e-agencias.com/"),
    ("  https://portal.azabache.travel/login  ", "https://portal.azabache.travel/login"),
    ("http://agencias.imacoponline.com/", "http://agencias.imacoponline.com/"),
    ("www.salonnefertaritravel.com/#/login", "https://www.salonnefertaritravel.com/#/login"),            # copied from a spreadsheet, without the scheme
    ("https://www.euromundoonlineamx.com.mx/login/?returnURL=%2Fdefault.aspx", "https://www.euromundoonlineamx.com.mx/login/?returnURL=%2Fdefault.aspx"),
])
def test_an_address_is_kept_and_a_missing_scheme_is_added(raw, stored):
    assert clean_url(raw) == stored


@pytest.mark.parametrize("raw", [
    "javascript:alert(1)", "JaVaScRiPt://x.com/%0aalert(1)", "data:text/html,<script>alert(1)</script>", "vbscript:msgbox(1)", "file:///etc/passwd", "ftp://files.example.com/x",
    "Compranet", "localhost", "https://", "https://.com", "https://example.", "",  "   ",
    "https://usuario:clave@portal.example.com/", "https://portal.example.com/ con espacio", "https://portal.example.com/\nsegunda linea",
    "https://" + "a" * 600 + ".com",
])
def test_what_is_not_a_web_page_is_refused_before_it_is_stored(raw):
    with pytest.raises(LinkProblem):
        clean_url(raw)


def test_the_name_is_trimmed_and_limited():
    assert clean_name("  Hotel   Do ") == "Hotel Do"
    for bad in ("", "   ", "x" * 61):
        with pytest.raises(LinkProblem):
            clean_name(bad)


# ---- who sees and who changes ----

def test_without_a_session_nothing_answers(panel):
    assert panel.client.get("/api/crm/portales").status_code == 401
    assert panel.client.post("/api/crm/portales", json={"nombre": "A", "url": "https://a.example.com"}).status_code == 401
    assert panel.client.patch("/api/crm/portales/1", json={"nombre": "B"}).status_code == 401
    assert panel.client.delete("/api/crm/portales/1").status_code == 401


def test_an_owner_adds_changes_and_removes_and_the_list_keeps_the_order_they_were_added(panel):
    panel.login()
    first = add(panel, "TRAVEL INN", "https://www.priceagencies.com.mx/")["portal"]
    add(panel, "HOTEL DO", "https://es-hoteldo.e-agencias.com/")
    add(panel, "Xiinbal", "xiinbal.paquetedinamico.com")
    names = [row["nombre"] for row in panel.client.get("/api/crm/portales").get_json()["portales"]]
    assert names == ["TRAVEL INN", "HOTEL DO", "Xiinbal"]
    changed = panel.client.patch(f"/api/crm/portales/{first['id']}", json={"url": "https://www.priceagencies.com.mx/login"})
    assert changed.status_code == 200 and changed.get_json()["portal"] == {"id": first["id"], "nombre": "TRAVEL INN", "url": "https://www.priceagencies.com.mx/login"}
    renamed = panel.client.patch(f"/api/crm/portales/{first['id']}", json={"nombre": "Travel Inn"})
    assert renamed.get_json()["portal"]["nombre"] == "Travel Inn"
    assert panel.client.delete(f"/api/crm/portales/{first['id']}").status_code == 200
    names = [row["nombre"] for row in panel.client.get("/api/crm/portales").get_json()["portales"]]
    assert names == ["HOTEL DO", "Xiinbal"]
    assert [row["url"] for row in panel.client.get("/api/crm/portales").get_json()["portales"]][1] == "https://xiinbal.paquetedinamico.com"


def test_staff_sees_the_buttons_but_cannot_change_them(panel):
    panel.login()
    link = add(panel, "HOTEL DO", "https://es-hoteldo.e-agencias.com/")["portal"]
    as_staff(panel)
    assert [row["nombre"] for row in panel.client.get("/api/crm/portales").get_json()["portales"]] == ["HOTEL DO"]
    assert panel.client.post("/api/crm/portales", json={"nombre": "Otro", "url": "https://otro.example.com"}).status_code == 403
    assert panel.client.patch(f"/api/crm/portales/{link['id']}", json={"nombre": "X"}).status_code == 403
    assert panel.client.delete(f"/api/crm/portales/{link['id']}").status_code == 403
    assert len(panel.login().client.get("/api/crm/portales").get_json()["portales"]) == 1


def test_each_franchise_has_its_own_list_and_cannot_touch_another(panel, conn):
    panel.login()
    mine = add(panel, "HOTEL DO", "https://es-hoteldo.e-agencias.com/")["portal"]
    other = make_tenant(conn)
    panel.login(other)
    assert panel.client.get("/api/crm/portales").get_json()["portales"] == []
    theirs = add(panel, "HOTEL DO", "https://ag00000001-hoteldo.e-agencias.com/")["portal"]           # the same name in another franchise is fine
    assert panel.client.patch(f"/api/crm/portales/{mine['id']}", json={"nombre": "Robado"}).status_code == 404
    assert panel.client.delete(f"/api/crm/portales/{mine['id']}").status_code == 404
    panel.login()
    assert [(row["nombre"], row["url"]) for row in panel.client.get("/api/crm/portales").get_json()["portales"]] == [("HOTEL DO", "https://es-hoteldo.e-agencias.com/")]
    assert theirs["id"] != mine["id"]


def test_a_name_is_not_repeated_in_a_franchise_whatever_its_case(panel):
    panel.login()
    add(panel, "HOTEL DO", "https://es-hoteldo.e-agencias.com/")
    assert add(panel, "hotel do", "https://otra.example.com", expect=409)["error"] == "Ya tienes un portal con ese nombre."
    second = add(panel, "Xiinbal", "https://xiinbal.paquetedinamico.com")["portal"]
    assert panel.client.patch(f"/api/crm/portales/{second['id']}", json={"nombre": "Hotel Do"}).status_code == 409
    # two names may share an address (HotelDO and HotelDO + Despegar are the same page)
    add(panel, "HotelDO + Despegar", "https://es-hoteldo.e-agencias.com/")


def test_a_bad_address_or_name_is_refused_with_a_message_and_nothing_is_stored(panel):
    panel.login()
    assert add(panel, "Malo", "javascript:alert(1)", expect=400)["error"] == "Ese enlace no parece una página web."
    add(panel, "", "https://ok.example.com", expect=400)
    assert panel.client.patch("/api/crm/portales/1", json={}).status_code == 400
    assert panel.client.get("/api/crm/portales").get_json()["portales"] == []


def test_a_franchise_cannot_pile_up_links_without_end(panel):
    panel.login()
    for number in range(MAX_LINKS):
        add(panel, f"Portal {number}", f"https://portal{number}.example.com")
    assert "60" in add(panel, "Uno más", "https://uno.example.com", expect=409)["error"]


def test_the_query_agents_read_only_role_has_no_grant_on_the_links(panel):
    with panel.conn.cursor() as cur:
        cur.execute("SELECT has_table_privilege(%s, 'portal_links', 'SELECT')", (READER_ROLE,))
        assert cur.fetchone()[0] is False


# ---- the links a new franchise is born with (Edgar, 2026-10-25) ----

def test_the_default_links_are_valid_and_their_names_do_not_repeat():
    from staff_bot_v2.panel_links import DEFAULT_LINKS
    assert len(DEFAULT_LINKS) == 16
    names = [name.lower() for name, _ in DEFAULT_LINKS]
    assert len(set(names)) == len(names)
    for name, url in DEFAULT_LINKS:
        assert clean_name(name) == name and clean_url(url) == url, (name, url)    # none needs fixing: a typo in the list fails here, not in front of a franchise
    assert not {"saf ventas", "compranet", "hotel do + despegar", "hotell do + despegar", "magnicharters", "aol xcaret"} & set(names)    # left out by Edgar's word


def test_a_new_franchise_is_born_with_the_default_links_in_their_order(conn):
    from staff_bot_v2 import provision
    from staff_bot_v2.panel_links import DEFAULT_LINKS, list_links
    from staff_bot_v2.tests.test_onboarding import PASSWORD, fresh
    tenant, _ = provision.create_franchise(conn, password=PASSWORD, **fresh())
    links = list_links(conn, tenant)
    assert [(row["nombre"], row["url"]) for row in links] == DEFAULT_LINKS
    other, _ = provision.create_franchise(conn, password=PASSWORD, **fresh())
    assert len(list_links(conn, other)) == len(DEFAULT_LINKS)            # each franchise has its own copy: changing one does not touch the other
    with conn.cursor() as cur:
        cur.execute("DELETE FROM portal_links WHERE tenant_id = %s", (tenant,))
    conn.commit()
    assert len(list_links(conn, other)) == len(DEFAULT_LINKS)


def test_a_franchise_that_fails_to_be_created_leaves_no_links_behind(conn):
    from staff_bot_v2 import provision
    from staff_bot_v2.tests.test_onboarding import PASSWORD, fresh
    data = fresh()
    provision.create_franchise(conn, password=PASSWORD, **data)
    with conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM portal_links")
        before = cur.fetchone()[0]
    with pytest.raises(provision.ProvisionError):
        provision.create_franchise(conn, password=PASSWORD, **data)      # the same slug: refused before anything is written
    with conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM portal_links")
        assert cur.fetchone()[0] == before
