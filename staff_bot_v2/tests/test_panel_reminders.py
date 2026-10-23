# -*- coding: utf-8 -*-
"""«Recordatorios que puse» (`panel_reminders.py`, route `/api/crm/recordatorios`): what an owner set for someone of their team, with how many times it was postponed. Through Flask's test client against a real Postgres."""
from datetime import datetime

import pytest

from staff_bot_v2.nodes.reminder_tools import close_reminder, create_reminder, reschedule
from staff_bot_v2.tests._factories import make_salesperson, make_tenant
from staff_bot_v2.tests.test_panel_api import Panel
from staff_bot_v2.tests.test_webhook import conn, link_secret  # noqa: F401

ZONE = "America/Mexico_City"
WHEN = datetime(2026, 10, 13, 13, 0)


@pytest.fixture()
def panel(conn, tmp_path):
    return Panel(conn, tmp_path)


def as_owner(panel, person=None):
    with panel.client.session_transaction() as s:
        s.update(authenticated=True, tenant_id=panel.tenant, es_dueno=True, vendedor_id=person if person is not None else panel.person)
    return panel


def as_staff(panel):
    with panel.client.session_transaction() as s:
        s.update(authenticated=True, tenant_id=panel.tenant, es_dueno=False, vendedor_id=panel.person)
    return panel


def set_for(panel, recipient, text="sobre la cotización de Valerie", by=None):
    row, _ = create_reminder(panel.conn, panel.tenant, recipient, text, WHEN, ZONE, created_by=by if by is not None else panel.person)
    return row


def listed(panel):
    return panel.client.get("/api/crm/recordatorios")


def test_without_a_session_nothing_is_reachable_and_staff_has_a_list_of_their_own(panel):
    assert listed(panel).status_code == 401
    as_staff_answer = listed(as_staff(panel))
    assert as_staff_answer.status_code == 200 and as_staff_answer.json["recordatorios"] == []        # staff has the screen too: it is their own reminders (2026-10-22)


def test_the_owner_sees_what_they_set_for_others_with_its_state_and_due_time(panel):
    gisela = make_salesperson(panel.conn, panel.tenant)
    reminder = set_for(panel, gisela)
    as_owner(panel)
    (row,) = listed(panel).json["recordatorios"]
    assert (row["id"], row["para_id"], row["texto"], row["vence"], row["estado"], row["estado_texto"], row["veces_pospuesto"]) == (
        reminder.id, gisela, "sobre la cotización de Valerie", "2026-10-13T13:00", "pending", "Programado", 0)


def test_each_postponement_is_counted_and_the_reminder_goes_back_to_programmed(panel):
    gisela = make_salesperson(panel.conn, panel.tenant)
    reminder = set_for(panel, gisela)
    for day in (14, 18):                                                                                  # Gisela postponed it twice
        reschedule(panel.conn, panel.tenant, gisela, reminder.id, datetime(2026, 10, day, 9, 0))
    as_owner(panel)
    (row,) = listed(panel).json["recordatorios"]
    assert row["veces_pospuesto"] == 2 and row["ultimo_pospuesto"] and row["vence"] == "2026-10-18T09:00" and row["estado"] == "pending"


def test_a_done_reminder_says_done_and_open_ones_come_first(panel):
    gisela = make_salesperson(panel.conn, panel.tenant)
    finished = set_for(panel, gisela, "primero")
    close_reminder(panel.conn, panel.tenant, gisela, finished.id, "done")
    open_one = set_for(panel, gisela, "segundo")
    as_owner(panel)
    rows = listed(panel).json["recordatorios"]
    assert [(r["id"], r["estado_texto"]) for r in rows] == [(open_one.id, "Programado"), (finished.id, "Hecho")]


def test_a_persons_own_reminders_are_theirs_and_nobody_elses(panel):
    gisela = make_salesperson(panel.conn, panel.tenant)
    create_reminder(panel.conn, panel.tenant, panel.person, "mío", WHEN, ZONE)                      # the owner's own
    create_reminder(panel.conn, panel.tenant, gisela, "de Gisela", WHEN, ZONE)                      # Gisela's own agenda
    as_owner(panel)
    (mine,) = listed(panel).json["recordatorios"]
    assert (mine["texto"], mine["relacion"], mine["para_id"]) == ("mío", "propio", panel.person)    # the owner sees theirs, never Gisela's own
    with panel.client.session_transaction() as s:
        s.update(authenticated=True, tenant_id=panel.tenant, es_dueno=False, vendedor_id=gisela)
    (hers,) = listed(panel).json["recordatorios"]
    assert (hers["texto"], hers["relacion"]) == ("de Gisela", "propio")                              # and Gisela sees hers, not the owner's


def test_what_an_owner_assigned_is_seen_by_the_one_who_gets_it_as_assigned_and_by_the_owner_as_set(panel):
    gisela = make_salesperson(panel.conn, panel.tenant)
    reminder = set_for(panel, gisela, "llamar a Valerie")                                           # the owner sets it for Gisela
    with panel.client.session_transaction() as s:
        s.update(authenticated=True, tenant_id=panel.tenant, es_dueno=False, vendedor_id=gisela)
    (row,) = listed(panel).json["recordatorios"]
    assert (row["id"], row["relacion"], row["para_id"], row["puesto_por"] != "") == (reminder.id, "asignado", gisela, True)   # Gisela: it is hers, assigned
    assert panel.client.post(f"/api/crm/recordatorios/{reminder.id}/reenviar").status_code == 403    # and staff cannot push it again
    as_owner(panel)
    (row,) = listed(panel).json["recordatorios"]
    assert (row["id"], row["relacion"]) == (reminder.id, "puse")                                    # the owner: the one he set for someone else


def test_a_reminder_assigned_to_an_owner_by_another_owner_is_assigned_and_cannot_be_pushed_by_the_one_who_gets_it(panel):
    other_owner = make_salesperson(panel.conn, panel.tenant, owner=True)
    reminder = set_for(panel, panel.person, "revisar el cierre", by=other_owner)                    # another owner sets it for THIS owner
    as_owner(panel)
    (row,) = listed(panel).json["recordatorios"]
    assert (row["id"], row["relacion"]) == (reminder.id, "asignado")
    assert panel.client.post(f"/api/crm/recordatorios/{reminder.id}/reenviar").status_code == 404   # only whoever set it can push it


def test_an_owner_sees_only_what_they_set_and_never_another_franchises(panel, conn):
    gisela = make_salesperson(panel.conn, panel.tenant)
    other_owner = make_salesperson(panel.conn, panel.tenant, owner=True)
    mine, theirs = set_for(panel, gisela, "mío"), set_for(panel, gisela, "del otro dueño", by=other_owner)
    stranger_tenant = make_tenant(conn)
    stranger = make_salesperson(conn, stranger_tenant)
    stranger_owner = make_salesperson(conn, stranger_tenant, owner=True)
    create_reminder(conn, stranger_tenant, stranger, "de otra franquicia", WHEN, ZONE, created_by=stranger_owner)
    as_owner(panel)
    assert [r["id"] for r in listed(panel).json["recordatorios"]] == [mine.id]
    as_owner(panel, person=other_owner)
    assert [r["id"] for r in listed(panel).json["recordatorios"]] == [theirs.id]


def test_the_franchise_door_with_no_person_sees_every_owners_reminders(panel):
    gisela = make_salesperson(panel.conn, panel.tenant)
    other_owner = make_salesperson(panel.conn, panel.tenant, owner=True)
    a, b = set_for(panel, gisela, "uno"), set_for(panel, gisela, "dos", by=other_owner)
    with panel.client.session_transaction() as s:
        s.update(authenticated=True, tenant_id=panel.tenant, es_dueno=True)
        s.pop("vendedor_id", None)
    assert sorted(r["id"] for r in listed(panel).json["recordatorios"]) == sorted([a.id, b.id])
