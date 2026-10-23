# -*- coding: utf-8 -*-
"""A reminder that was sent and that nobody answered is sent again (2026-10-22, Edgar: the one he set for Gisela went out on 18 October, was never answered and nothing happened after). The clock sends it again the day after
at 9:00, up to three times, and stops; done, removed and postponed ones never come back; «Reenviar ahora» is the owner's own push, on top. Everything here is the clock and the panel against a real Postgres: no model."""
from __future__ import annotations

from datetime import datetime

import pytest

from staff_bot_v2 import notify
from staff_bot_v2.nodes.reminder_tools import close_reminder, reschedule, resend_counts
from staff_bot_v2.tests._factories import make_salesperson
from staff_bot_v2.tests.test_notify import an_empty_clock, local, outbox, remind, utc_of, world  # noqa: F401
from staff_bot_v2.tests.test_panel_api import Panel
from staff_bot_v2.tests.test_panel_reminders import as_owner, as_staff, listed, set_for
from staff_bot_v2.tests.test_register_flow import conn  # noqa: F401
from staff_bot_v2.tests.test_webhook import link_secret  # noqa: F401

ZONE = "America/Mexico_City"


def tick(world, when):
    return notify.tick(world.conn, now_utc=utc_of(when))


def status_of(world, reminder_id):
    with world.conn.cursor() as cur:
        cur.execute("SELECT status FROM notifications WHERE id = %s", (reminder_id,))
        return cur.fetchone()[0]


def sent_once(world, **kw):
    row = remind(world, when=local(2, 9, 0), **kw)
    assert tick(world, local(2, 9, 0)) == 1 and status_of(world, row.id) == "sent"
    return row


def test_it_is_sent_again_the_next_day_at_nine_and_not_before_and_it_says_which_time_it_is(world):
    row = sent_once(world)
    assert tick(world, local(3, 8, 59)) == 0 and len(outbox(world.conn, world.tenant)) == 1     # a minute early: nothing
    assert tick(world, local(3, 9, 0)) == 1 and len(outbox(world.conn, world.tenant)) == 2
    first, again = outbox(world.conn, world.tenant)
    assert "(aviso" not in first[2]["1"] and "(aviso 2)" in again[2]["1"]                        # the first one is plain; the repeat says it is the second
    assert first[4] != again[4]                                                                  # a new idempotency key: the outbox would drop a repeat of the old one
    assert status_of(world, row.id) == "sent" and resend_counts(world.conn.cursor(), world.tenant, row.id) == (1, 0)


def test_it_stops_after_three_resends_and_stays_sent_for_the_owner_to_decide(world):
    row = sent_once(world)
    for day in (3, 4, 5):
        assert tick(world, local(day, 9, 0)) == 1
    assert tick(world, local(6, 9, 0)) == 0 and tick(world, local(9, 9, 0)) == 0               # the fourth day and a week later: nothing more
    assert len(outbox(world.conn, world.tenant)) == 4 and status_of(world, row.id) == "sent"   # the first one and three more
    assert "(aviso 4)" in outbox(world.conn, world.tenant)[-1][2]["1"]


@pytest.mark.parametrize("how", ["done", "dismissed"])
def test_a_reminder_the_person_closed_is_never_sent_again(world, how):
    row = sent_once(world)
    close_reminder(world.conn, world.tenant, world.person, row.id, how)
    assert tick(world, local(3, 9, 0)) == 0 and len(outbox(world.conn, world.tenant)) == 1


def test_postponing_it_starts_the_count_again(world):
    row = sent_once(world)
    for day in (3, 4):
        tick(world, local(day, 9, 0))
    assert resend_counts(world.conn.cursor(), world.tenant, row.id) == (2, 0)
    reschedule(world.conn, world.tenant, world.person, row.id, local(6, 10, 0))                  # the person postponed it: it is a new moment
    assert resend_counts(world.conn.cursor(), world.tenant, row.id) == (0, 0)
    assert tick(world, local(6, 10, 0)) == 1 and status_of(world, row.id) == "sent"
    for day in (7, 8, 9):
        assert tick(world, local(day, 9, 0)) == 1                                                # three again, as at the start
    assert tick(world, local(10, 9, 0)) == 0


def test_a_backlog_is_sent_now_and_not_dated_in_the_past(world):
    row = sent_once(world)
    assert tick(world, local(6, 14, 0)) == 1                                                     # the clock was off (or the rule was just turned on): four days later
    (_, _, _, _, _), (_, _, again, _, _) = outbox(world.conn, world.tenant)
    assert "(era para el" not in again["1"] and "(aviso 2)" in again["1"]
    with world.conn.cursor() as cur:
        cur.execute("SELECT expires_local FROM notifications WHERE id = %s", (row.id,))
        assert cur.fetchone()[0] == local(6, 14, 0)


def test_it_is_never_sent_again_at_night_and_goes_the_next_day(world):
    row = sent_once(world)
    assert tick(world, local(3, 22, 30)) == 0 and status_of(world, row.id) == "sent"            # due since nine, but it is night
    assert tick(world, local(4, 9, 0)) == 1                                                      # in the morning it goes, undated in the past


# ---- the panel: the state in words and «Reenviar ahora» ----

@pytest.fixture()
def panel(conn, tmp_path):
    return Panel(conn, tmp_path)


def set_and_send(panel):
    gisela = make_salesperson(panel.conn, panel.tenant)
    reminder = set_for(panel, gisela)                                                            # due 13 October 13:00
    assert notify.tick(panel.conn, now_utc=utc_of(datetime(2026, 10, 13, 13, 0))) == 1
    return gisela, reminder


def test_the_page_says_how_many_times_it_went_out_and_when_the_clock_gave_up(panel):
    _, reminder = set_and_send(panel)
    as_owner(panel)
    (row,) = listed(panel).json["recordatorios"]
    assert (row["estado"], row["estado_texto"], row["avisos"], row["puede_reenviar"]) == ("sent", "Enviado, sin respuesta", 1, True)
    notify.tick(panel.conn, now_utc=utc_of(datetime(2026, 10, 14, 9, 0)))
    (row,) = listed(panel).json["recordatorios"]
    assert (row["estado_texto"], row["avisos"]) == ("Enviado, sin respuesta (2 avisos)", 2)
    for day in (15, 16):
        notify.tick(panel.conn, now_utc=utc_of(datetime(2026, 10, day, 9, 0)))
    (row,) = listed(panel).json["recordatorios"]
    assert (row["estado_texto"], row["avisos"], row["reenvios_automaticos"], row["puede_reenviar"]) == ("Sin respuesta tras 4 avisos", 4, 3, True)   # the clock stopped, the owner can still push
    assert row["proximo_aviso"] is None                                                           # and the page has nothing to promise


def test_resend_now_queues_it_for_this_minute_and_does_not_count_as_an_automatic_one(panel):
    _, reminder = set_and_send(panel)
    as_owner(panel)
    answer = panel.client.post(f"/api/crm/recordatorios/{reminder.id}/reenviar")
    assert answer.status_code == 200 and answer.json["ok"] is True and "mensaje" in answer.json
    with panel.conn.cursor() as cur:
        cur.execute("SELECT status FROM notifications WHERE id = %s", (reminder.id,))
        assert cur.fetchone()[0] == "pending"
    assert resend_counts(panel.conn.cursor(), panel.tenant, reminder.id) == (0, 1)               # the owner's own push is counted apart: the three of the clock are still there


def test_resend_now_is_only_for_the_owner_who_set_it_and_only_for_one_waiting_for_an_answer(panel, conn):
    gisela, reminder = set_and_send(panel)
    assert panel.client.post(f"/api/crm/recordatorios/{reminder.id}/reenviar").status_code == 401   # no session
    assert panel.client.post(f"/api/crm/recordatorios/{reminder.id}/reenviar", environ_base={}).status_code == 401
    as_staff(panel)
    assert panel.client.post(f"/api/crm/recordatorios/{reminder.id}/reenviar").status_code == 403   # staff
    other_owner = make_salesperson(conn, panel.tenant)
    as_owner(panel, person=other_owner)
    assert panel.client.post(f"/api/crm/recordatorios/{reminder.id}/reenviar").status_code == 404   # another owner's: the same answer as «does not exist»
    as_owner(panel)
    assert panel.client.post("/api/crm/recordatorios/999999/reenviar").status_code == 404
    close_reminder(conn, panel.tenant, gisela, reminder.id, "done")
    again = panel.client.post(f"/api/crm/recordatorios/{reminder.id}/reenviar")
    assert again.status_code == 409 and "ya no está esperando respuesta" in again.json["error"]   # she did it: nothing to send


def test_resend_now_asks_first_when_it_went_out_less_than_a_day_ago(panel):
    _, reminder = set_and_send(panel)
    panel.conn.execute("UPDATE notifications SET sent_at = now() - interval '6 minutes' WHERE id = %s", (reminder.id,))
    panel.conn.commit()
    as_owner(panel)
    url = f"/api/crm/recordatorios/{reminder.id}/reenviar"
    asked = panel.client.post(url)
    assert asked.status_code == 409 and asked.json["necesita_confirmacion"] is True and "Se le mandó hace 6 minutos. ¿Lo mandas otra vez?" == asked.json["error"]
    assert status_of_panel(panel, reminder.id) == "sent"                                          # asking changed nothing
    assert panel.client.post(url, json={"confirmado": False}).status_code == 409
    assert panel.client.post(url, json={"confirmado": True}).status_code == 200 and status_of_panel(panel, reminder.id) == "pending"


def test_after_a_day_resend_now_needs_no_question(panel):
    _, reminder = set_and_send(panel)
    panel.conn.execute("UPDATE notifications SET sent_at = now() - interval '25 hours' WHERE id = %s", (reminder.id,))
    panel.conn.commit()
    as_owner(panel)
    assert panel.client.post(f"/api/crm/recordatorios/{reminder.id}/reenviar").status_code == 200


def test_the_page_says_when_the_clock_will_send_it_again(panel):
    from datetime import timedelta
    from zoneinfo import ZoneInfo
    _, reminder = set_and_send(panel)
    panel.conn.execute("UPDATE notifications SET sent_at = now() WHERE id = %s", (reminder.id,))
    panel.conn.commit()
    as_owner(panel)
    (row,) = listed(panel).json["recordatorios"]
    tomorrow = datetime.now(ZoneInfo(ZONE)).date() + timedelta(days=1)
    assert row["proximo_aviso"] == f"{tomorrow.isoformat()}T09:00"                                 # sent today: the next one is tomorrow at nine


def status_of_panel(panel, reminder_id):
    with panel.conn.cursor() as cur:
        cur.execute("SELECT status FROM notifications WHERE id = %s", (reminder_id,))
        return cur.fetchone()[0]
