# -*- coding: utf-8 -*-
"""What a person may see, beyond the two roles (staff_bot_v2/permissions.py, document 44).

A staff member has three switches, all off unless the franchise owner turns them on: `see_all` (the franchise's trips and clients), `see_commissions` (the franchise's commissions) and
`see_sensitive_documents` (ID documents and passports of any operation). The tests are in four layers: the rule itself, the bot's finders and queries, the panel's endpoints, and the team screen that
sets the switches. The franchise owner always has all three."""
from datetime import date

import pytest

from staff_bot_v2 import permissions, runner
from staff_bot_v2.contracts import DocumentType
from staff_bot_v2.nodes import check_permission, convert_operation, find_operation, payment_tools, query_tools, read_context
from staff_bot_v2.nodes.find_operation import OperationRecord
from staff_bot_v2.tests._factories import grant_permissions, make_document, make_salesperson, make_tenant
from staff_bot_v2.tests.test_convert_quote import quote
from staff_bot_v2.tests.test_panel_api import Panel
from staff_bot_v2.tests.test_webhook import conn, link_secret  # noqa: F401


def user_of(tenant, person, *, owner=False, **granted):
    return {"tenant_id": tenant, "salesperson_id": person, "name": "Test", "role": "owner" if owner else "salesperson", "timezone": "America/Mexico_City",
            "permissions": {permissions.SEE_ALL: False, permissions.SEE_COMMISSIONS: False, permissions.SEE_SENSITIVE_DOCUMENTS: False, **granted}}


grant = grant_permissions


class Franchise:
    """An owner and two staff members (Ana, Beto), each with a sale and Beto with a quote too."""

    def __init__(self, conn):
        self.conn = conn
        self.tenant = make_tenant(conn)
        self.owner = make_salesperson(conn, self.tenant, owner=True)
        self.ana, self.beto = make_salesperson(conn, self.tenant), make_salesperson(conn, self.tenant)
        self.ana_sale = quote(conn, self.tenant, self.ana, "Cliente de Ana", "Cancún", kind="sale", price="30000", commission="2000")
        self.beto_sale = quote(conn, self.tenant, self.beto, "Cliente de Beto", "Oaxaca", kind="sale", price="50000", commission="4000")
        self.beto_quote = quote(conn, self.tenant, self.beto, "Prospecto de Beto", "Mérida")
        with conn.cursor() as cur:
            cur.execute("SELECT folio_number FROM operations WHERE id = %s", (self.beto_sale,))
            self.beto_folio = cur.fetchone()[0]
        conn.commit()


@pytest.fixture()
def world(conn):
    return Franchise(conn)


# ---------------------------------------------------------------- the rule

def test_an_owner_has_every_permission_and_a_person_only_the_ones_granted():
    assert all(permissions.has(user_of(1, 2, owner=True), p) for p in permissions.PERMISSIONS)
    assert not any(permissions.has(user_of(1, 2), p) for p in permissions.PERMISSIONS)
    assert permissions.has(user_of(1, 2, see_all=True), permissions.SEE_ALL) and not permissions.has(user_of(1, 2, see_all=True), permissions.SEE_COMMISSIONS)
    assert not permissions.has({"role": "salesperson", "salesperson_id": 2}, permissions.SEE_ALL)          # a user built without permissions has none: the safe side
    assert permissions.only_person(user_of(1, 2)) == 2 and permissions.only_person(user_of(1, 2, see_all=True)) is None and permissions.only_person(user_of(1, 2, owner=True)) is None


def test_the_switches_are_off_for_everybody_by_default_and_travel_with_the_user_loaded_for_a_turn(conn, world):
    for person in (world.ana, world.beto):
        assert runner.load_user(conn, world.tenant, person)["permissions"] == {"see_all": False, "see_commissions": False, "see_sensitive_documents": False}
    grant(conn, world.ana, see_all=True, see_commissions=True)
    assert runner.load_user(conn, world.tenant, world.ana)["permissions"] == {"see_all": True, "see_commissions": True, "see_sensitive_documents": False}


# ---------------------------------------------------------------- the bot: what it finds, lists and answers

def test_a_person_without_see_all_is_offered_only_the_operations_they_registered(conn, world):
    mine = world.ana
    assert [m.id for m in payment_tools.find_operations(conn, world.tenant, "Ana", only_person=mine)] == [world.ana_sale]
    assert payment_tools.find_operations(conn, world.tenant, "Beto", only_person=mine) == []                                                  # a colleague's client is not found
    assert {m.id for m in payment_tools.find_operations(conn, world.tenant, "Beto")} == {world.beto_sale, world.beto_quote}                  # nobody restricted: the franchise's
    assert payment_tools.find_operations(conn, world.tenant, f"folio {world.beto_folio}", only_person=mine) == []                             # a colleague's folio is not found either
    assert [m.id for m in payment_tools.find_operations(conn, world.tenant, f"folio {world.beto_folio}", only_person=world.beto)] == [world.beto_sale]
    assert [m.id for m in payment_tools.recent_sales(conn, world.tenant, only_person=mine)] == [world.ana_sale]
    assert {m.id for m in payment_tools.recent_operations(conn, world.tenant, only_person=world.beto)} == {world.beto_sale, world.beto_quote}
    assert [c.id for c in find_operation.list_candidate_operations(conn, world.tenant, "Ana", only_person=mine)] == [world.ana_sale]
    assert world.beto_sale not in [c.id for c in find_operation.list_candidate_operations(conn, world.tenant, "Beto", only_person=mine)]
    assert world.beto_sale in [c.id for c in find_operation.list_candidate_operations(conn, world.tenant, "Beto")]
    assert find_operation.named_operations(conn, world.tenant, "Beto Oaxaca", only_person=mine) == []
    assert set(find_operation.named_operations(conn, world.tenant, "Beto Oaxaca", only_person=world.beto)) == {world.beto_sale, world.beto_quote}      # both of Beto's name «Beto»


def test_a_quote_of_a_colleague_is_not_offered_for_conversion_to_a_person_without_see_all(conn, world):
    assert convert_operation.find_convertible_quotes(conn, world.tenant, "Prospecto Beto", only_person=world.ana) == []
    assert [q.id for q in convert_operation.find_convertible_quotes(conn, world.tenant, "Prospecto Beto", only_person=world.beto)] == [world.beto_quote]
    assert [q.id for q in convert_operation.find_convertible_quotes(conn, world.tenant, "Prospecto Beto")] == [world.beto_quote]


def test_the_router_is_shown_only_what_the_person_may_see(conn, world):
    lines = read_context._recent_operations(conn, world.tenant, "", only_person=world.ana)
    assert any("Cliente de Ana" in line for line in lines) and not any("Beto" in line for line in lines)
    everything = read_context._recent_operations(conn, world.tenant, "")
    assert any("Cliente de Beto" in line for line in everything)
    with conn.cursor() as cur:
        assert permissions.visible_scope(cur, world.tenant, world.ana) == world.ana
        assert permissions.visible_scope(cur, world.tenant, world.owner) is None
    grant(conn, world.ana, see_all=True)
    with conn.cursor() as cur:
        assert permissions.visible_scope(cur, world.tenant, world.ana) is None
    assert permissions.visible_scope(conn.cursor(), world.tenant, 99999999) == 99999999            # someone who does not exist matches nothing


def test_the_query_tools_list_only_the_persons_operations_unless_they_may_see_all(conn, world):
    ana = user_of(world.tenant, world.ana)
    assert [r["client"] for r in query_tools.search_operations(conn, ana)["operations"]] == ["Cliente de Ana"]
    assert [r["client"] for r in query_tools.search_operations(conn, ana, client="Beto")["operations"]] == []
    wide = user_of(world.tenant, world.ana, see_all=True)
    assert {r["client"] for r in query_tools.search_operations(conn, wide)["operations"]} == {"Cliente de Ana", "Cliente de Beto", "Prospecto de Beto"}
    boss = user_of(world.tenant, world.owner, owner=True)
    assert len(query_tools.search_operations(conn, boss)["operations"]) == 3


def test_every_figure_of_a_person_without_see_all_is_of_their_own_operations(conn, world):
    month = dict(date_from=date(2026, 9, 1), date_to=date(2026, 9, 30), today=date(2026, 9, 20))
    ana, wide = user_of(world.tenant, world.ana), user_of(world.tenant, world.ana, see_all=True)
    mine = query_tools.aggregate_summary(conn, ana, "sales_by_period", **month)
    everyone = query_tools.aggregate_summary(conn, wide, "sales_by_period", **month)
    assert mine["sales"][0]["count"] == 1 and everyone["sales"][0]["count"] == 2
    assert query_tools.aggregate_summary(conn, ana, "conversion", **month)["quotes_made"] <= query_tools.aggregate_summary(conn, wide, "conversion", **month)["quotes_made"]
    owing = dict(date_from=None, date_to=None, today=date(2026, 9, 20))
    assert [o["client"] for o in query_tools.aggregate_summary(conn, ana, "payments_due", **owing)["operations"]] == ["Cliente de Ana"]
    assert {o["client"] for o in query_tools.aggregate_summary(conn, wide, "payments_due", **owing)["operations"]} == {"Cliente de Ana", "Cliente de Beto"}
    trips = dict(date_from=date(2026, 12, 1), date_to=date(2026, 12, 31), today=date(2026, 9, 20))
    assert [t["client"] for t in query_tools.aggregate_summary(conn, ana, "upcoming_trips", **trips)["operations"]] == ["Cliente de Ana"]


def test_the_commissions_of_the_others_are_for_the_owner_or_whoever_the_owner_allowed(conn, world):
    month = dict(date_from=date(2026, 9, 1), date_to=date(2026, 9, 30), today=date(2026, 9, 20))
    plain = query_tools.aggregate_summary(conn, user_of(world.tenant, world.ana), "commissions", **month)
    assert "franchise" not in plain and "2000" in str(plain["yours"]) and "6000" not in str(plain)                                              # only their own
    allowed = query_tools.aggregate_summary(conn, user_of(world.tenant, world.ana, see_commissions=True), "commissions", whose="franchise", **month)
    assert "6000" in str(allowed["franchise"]) and "by_salesperson" in allowed                                                                  # the franchise's, by person
    assert "6000" in str(query_tools.aggregate_summary(conn, user_of(world.tenant, world.owner, owner=True), "commissions", whose="franchise", **month)["franchise"])
    # the commission of one operation, in a list: own always, the others' only with the switch
    shown = {r["client"]: r["commission"] for r in query_tools.search_operations(conn, user_of(world.tenant, world.ana, see_all=True))["operations"]}
    assert shown["Cliente de Beto"] != "4000.00" and "4000" not in str(shown["Cliente de Beto"]) and "2000" in str(shown["Cliente de Ana"])
    both = {r["client"]: r["commission"] for r in query_tools.search_operations(conn, user_of(world.tenant, world.ana, see_all=True, see_commissions=True))["operations"]}
    assert "4000" in str(both["Cliente de Beto"])


def test_the_sensitive_documents_of_any_operation_need_the_switch_the_owner_or_being_the_operations_owner(conn, world):
    passport = DocumentType.PASSPORT
    other = OperationRecord(id=world.beto_sale, salesperson_id=world.beto, client="Cliente de Beto", destination="Oaxaca", status="active", type="sale")
    own = OperationRecord(id=world.ana_sale, salesperson_id=world.ana, client="Cliente de Ana", destination="Cancún", status="active", type="sale")
    ana = user_of(world.tenant, world.ana)
    assert not check_permission.check_permission(ana, other, passport).allowed
    assert check_permission.check_permission(ana, own, passport).allowed
    assert check_permission.check_permission(user_of(world.tenant, world.ana, see_sensitive_documents=True), other, passport).allowed
    assert check_permission.check_permission(user_of(world.tenant, world.owner, owner=True), other, passport).allowed
    assert not check_permission.check_permission(user_of(world.tenant, world.ana, see_all=True, see_commissions=True), other, passport).allowed        # the other switches do not open it


# ---------------------------------------------------------------- the panel

@pytest.fixture()
def panel(conn, tmp_path):
    return Panel(conn, tmp_path)


def session_of(panel, tenant, person, *, owner=False):
    """A panel session of a person of a franchise (staff unless `owner`), the way the login leaves it."""
    client = panel.app.test_client()
    with client.session_transaction() as s:
        s.update(authenticated=True, tenant_id=tenant, es_dueno=owner, vendedor_id=person)
    return client


def test_a_staff_member_without_see_all_gets_only_their_trips_and_none_of_the_franchise_screens(conn, panel, world):
    ana = session_of(panel, world.tenant, world.ana)
    assert [v["cliente_nombre"] for v in ana.get("/api/crm/ventas").json["ventas"]] == ["Cliente de Ana"]
    for path in ("/api/crm/clientes", "/api/crm/reportes", "/api/crm/proximos", "/api/crm/comisiones"):
        assert ana.get(path).status_code == 403, path


def test_see_all_opens_the_franchise_trips_clients_reports_and_what_is_due_but_not_the_commissions(conn, panel, world):
    grant(conn, world.ana, see_all=True)
    ana = session_of(panel, world.tenant, world.ana)
    sold = {v["cliente_nombre"]: v for v in ana.get("/api/crm/ventas").json["ventas"]}
    assert {"Cliente de Ana", "Cliente de Beto", "Prospecto de Beto"} == set(sold)
    assert sold["Cliente de Ana"]["comision"] == 2000 and "comision_oculta" not in sold["Cliente de Ana"]                                   # her own commission is hers
    beto = sold["Cliente de Beto"]
    assert beto["comision"] is None and beto["comision_oculta"] is True and beto["falta_comision"] is False                              # removed, not just hidden by the screen
    assert ana.get("/api/crm/clientes").status_code == 200 and ana.get("/api/crm/reportes").status_code == 200 and ana.get("/api/crm/proximos").status_code == 200
    rows = ana.get("/api/crm/comisiones").json
    assert rows["comisiones_ocultas"] is True and all(r["comision"] == 0 for r in rows["comisiones"]) and sum(r["viajes"] for r in rows["comisiones"]) == 2        # trips and sales yes, commissions no
    leaving = {p["cliente_nombre"]: p for p in ana.get("/api/crm/proximos").json["por_salir"]}
    assert leaving["Cliente de Ana"]["comision"] == 2000 and leaving["Cliente de Beto"]["comision"] is None                                    # her own stays, the colleague's is removed


def test_see_commissions_gives_the_franchises_commissions_and_the_commission_of_the_trips_they_may_see(conn, panel, world):
    grant(conn, world.ana, see_all=True, see_commissions=True)
    ana = session_of(panel, world.tenant, world.ana)
    sold = {v["cliente_nombre"]: v for v in ana.get("/api/crm/ventas").json["ventas"]}
    assert sold["Cliente de Beto"]["comision"] == 4000 and "comision_oculta" not in sold["Cliente de Beto"]
    rows = ana.get("/api/crm/comisiones").json
    assert sum(r["comision"] for r in rows["comisiones"]) == 6000 and "comisiones_ocultas" not in rows
    only = session_of(panel, world.tenant, world.beto)
    grant(conn, world.beto, see_commissions=True)                                       # commissions without see_all: the franchise's figures, still only their own trips listed
    assert {v["cliente_nombre"] for v in only.get("/api/crm/ventas").json["ventas"]} == {"Cliente de Beto", "Prospecto de Beto"}
    assert only.get("/api/crm/comisiones").status_code == 200 and only.get("/api/crm/clientes").status_code == 403


def test_the_switches_are_read_on_every_request_so_taking_one_away_is_immediate(conn, panel, world):
    grant(conn, world.ana, see_all=True)
    ana = session_of(panel, world.tenant, world.ana)
    assert ana.get("/api/crm/clientes").status_code == 200
    grant(conn, world.ana, see_all=False)                                               # the same session, nothing re-read at login
    assert ana.get("/api/crm/clientes").status_code == 403
    assert [v["cliente_nombre"] for v in ana.get("/api/crm/ventas").json["ventas"]] == ["Cliente de Ana"]


def test_an_owner_a_franchises_own_door_and_an_administrator_viewing_are_never_restricted(conn, panel, world):
    for client in (session_of(panel, world.tenant, world.owner, owner=True), panel.login(world.tenant).client):
        assert len(client.get("/api/crm/ventas").json["ventas"]) == 3
        assert client.get("/api/crm/clientes").status_code == 200 and client.get("/api/crm/comisiones").status_code == 200


def test_the_auth_check_tells_the_screen_what_the_person_may_open(conn, panel, world):
    ana = session_of(panel, world.tenant, world.ana)
    assert ana.get("/api/auth/check").json["permisos"] == {"ver_todo": False, "ver_comisiones": False, "ver_documentos_sensibles": False}
    grant(conn, world.ana, see_all=True, see_sensitive_documents=True)
    assert ana.get("/api/auth/check").json["permisos"] == {"ver_todo": True, "ver_comisiones": False, "ver_documentos_sensibles": True}
    assert session_of(panel, world.tenant, world.owner, owner=True).get("/api/auth/check").json["permisos"] == {"ver_todo": True, "ver_comisiones": True, "ver_documentos_sensibles": True}


def test_the_sensitive_documents_of_a_colleagues_trip_are_listed_and_served_only_with_the_switch(conn, panel, world):
    passport = make_document(conn, world.tenant, world.beto_sale, "passport", file_name="pasaporte.pdf")
    voucher = make_document(conn, world.tenant, world.beto_sale, "voucher", file_name="voucher.pdf")
    grant(conn, world.ana, see_all=True)
    ana = session_of(panel, world.tenant, world.ana)
    listed = {d["id"] for d in ana.get(f"/api/crm/ventas/{world.beto_sale}/documentos").json["documentos"]}
    assert listed == {voucher} and ana.get(f"/api/crm/documentos/{passport}").status_code == 404 and ana.get(f"/api/crm/documentos/{voucher}").status_code in (200, 410)
    grant(conn, world.ana, see_sensitive_documents=True)
    assert {d["id"] for d in ana.get(f"/api/crm/ventas/{world.beto_sale}/documentos").json["documentos"]} == {voucher, passport}
    owner_of_it = session_of(panel, world.tenant, world.beto)                            # the person who registered the trip always sees its documents
    assert {d["id"] for d in owner_of_it.get(f"/api/crm/ventas/{world.beto_sale}/documentos").json["documentos"]} == {voucher, passport}


# ---------------------------------------------------------------- the team screen that sets them

def test_the_owner_sets_the_switches_of_their_staff_and_the_team_list_shows_them(conn, panel, world):
    boss = session_of(panel, world.tenant, world.owner, owner=True)
    answer = boss.patch(f"/api/crm/equipo/{world.ana}", json={"permisos": {"ver_todo": True, "ver_comisiones": True}})
    assert answer.status_code == 200 and answer.json["persona"]["permisos"] == {"ver_todo": True, "ver_comisiones": True, "ver_documentos_sensibles": False}
    listed = {p["id"]: p for p in boss.get("/api/crm/equipo").json["equipo"]}
    assert listed[world.ana]["permisos"]["ver_todo"] is True and listed[world.beto]["permisos"] == {"ver_todo": False, "ver_comisiones": False, "ver_documentos_sensibles": False}
    assert listed[world.owner]["permisos"] == {"ver_todo": True, "ver_comisiones": True, "ver_documentos_sensibles": True}                     # an owner has all three
    assert boss.patch(f"/api/crm/equipo/{world.ana}", json={"permisos": {"ver_todo": False}}).json["persona"]["permisos"]["ver_comisiones"] is True      # one switch does not touch the others


def test_who_may_change_the_switches_and_what_is_refused(conn, panel, world):
    boss = session_of(panel, world.tenant, world.owner, owner=True)
    staff = session_of(panel, world.tenant, world.ana)
    assert staff.patch(f"/api/crm/equipo/{world.beto}", json={"permisos": {"ver_todo": True}}).status_code == 403                      # staff cannot grant themselves or a colleague
    assert staff.patch(f"/api/crm/equipo/{world.ana}", json={"permisos": {"ver_todo": True}}).status_code == 403
    for bad in ({"permisos": {"ver_todo": "yes"}}, {"permisos": {"puede_todo": True}}, {"permisos": {}}, {"permisos": "ver_todo"}):
        assert boss.patch(f"/api/crm/equipo/{world.ana}", json=bad).status_code == 400, bad
    assert boss.patch(f"/api/crm/equipo/{world.owner}", json={"permisos": {"ver_todo": False}}).status_code == 409                       # an owner is not configured
    with conn.cursor() as cur:
        cur.execute("SELECT can_see_all FROM vendedores WHERE id = %s", (world.ana,))
        assert cur.fetchone()[0] is False


def test_an_owner_of_another_franchise_cannot_touch_the_switches_of_this_one(conn, panel, world):
    elsewhere = make_tenant(conn)
    stranger = session_of(panel, elsewhere, make_salesperson(conn, elsewhere, owner=True), owner=True)
    assert stranger.patch(f"/api/crm/equipo/{world.ana}", json={"permisos": {"ver_todo": True}}).status_code == 404
    with conn.cursor() as cur:
        cur.execute("SELECT can_see_all FROM vendedores WHERE id = %s", (world.ana,))
        assert cur.fetchone()[0] is False


# ---------------------------------------------------------------- a guard for the next search somebody writes

SEARCH_EXCEPTIONS = {
    ("nodes/query_tools.py", "SELECT currency, sum(sale_price), count(*) FROM operations o"): "the person's filter is added by the function (`{own}`), see `aggregate_summary`",
    ("nodes/write_operation.py", "SELECT o.id, o.folio_number, c.name, o.destination, o.type, o.status FROM operations o"): "`find_repeat`: the duplicate check of a registration must see the whole franchise, or the same trip is registered twice",
    ("nodes/resolve_supplier.py", "SELECT s.id, s.name FROM suppliers s WHERE s.tenant_id = %s AND s.deleted_at IS NULL ORDER BY (SELECT count(*) FROM operations o"): "`directory_by_use`: it only ORDERS the franchise's supplier directory by how much it is used (the register agent shows the most used first); it returns supplier names, which every person sees (document 12), and no operation",
    ("voice.py", "SELECT destination FROM operations WHERE tenant_id"): "the vocabulary offered to the transcriber (franchise-wide); nothing of it is shown to the person",
}


def test_every_search_of_operations_in_the_bot_names_the_persons_filter_or_is_listed_with_its_reason():
    """A search that lists or finds operations (it ranks, orders or limits them) must be able to be limited to one person, or say why not. The next finder somebody writes fails here until it does (document 44)."""
    import ast
    import pathlib
    import re
    package = pathlib.Path(__file__).resolve().parents[1]
    skipped = {"schema.py", "panel_api.py", "panel_auth.py", "panel_edit.py", "notify.py", "provision.py", "maintenance.py"}
    found = []
    for path in sorted(package.rglob("*.py")):
        if "tests" in path.parts or path.name in skipped:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        parts = {id(v) for n in ast.walk(tree) if isinstance(n, ast.JoinedStr) for v in n.values}
        for node in ast.walk(tree):
            if isinstance(node, ast.JoinedStr):
                text = "".join(v.value if isinstance(v, ast.Constant) else "{}" for v in node.values)
            elif isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in parts:
                text = node.value
            else:
                continue
            text = " ".join(text.split())
            if re.search(r"FROM operations", text) and re.search(r"word_similarity|ORDER BY|LIMIT", text) and "vendedor_id" not in text and "only" not in text:
                found.append((path.relative_to(package).as_posix(), text))
    allowed = lambda file, text: any(file == f and text.startswith(start) for (f, start) in SEARCH_EXCEPTIONS)          # noqa: E731
    loose = [f"{file}: {text[:150]}" for file, text in found if not allowed(file, text)]
    assert not loose, "searches of operations that cannot be limited to a person (add `only_person`, or list them in SEARCH_EXCEPTIONS with the reason):\n" + "\n".join(loose)
    stale = [key for key in SEARCH_EXCEPTIONS if not any(file == key[0] and text.startswith(key[1]) for file, text in found)]
    assert not stale, f"exceptions that no longer apply: {stale}"
