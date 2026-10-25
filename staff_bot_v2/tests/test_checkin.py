# -*- coding: utf-8 -*-
"""The check-in notice (document 17 addendum 2026-10-25, rules CHK-01 to CHK-06): one day before each leg of a sale's trip the owner of the sale is asked whether to write the message for the traveler; the clock makes it
only when its template is configured, sends it with the approved template, and the two buttons close it and, on yes, write the message (`client_message`, kind `checkin`)."""
from datetime import date

import pytest

from staff_bot_v2 import client_message, notify
from staff_bot_v2.client_message import COULD_NOT, GONE_SALE, MessageText
from staff_bot_v2.tests._factories import make_salesperson
from staff_bot_v2.tests.test_convert_quote import quote
from staff_bot_v2.tests.test_notice_flow import a_notice, status_of
from staff_bot_v2.tests.test_notify import a_trip, an_empty_clock, local, outbox, utc_of, world  # noqa: F401
from staff_bot_v2.tests.test_payment_flow import text_of
from staff_bot_v2.tests.test_register_flow import conn  # noqa: F401
from staff_bot_v2.tests.test_turn import scene  # noqa: F401

GOOD = "Hola Norma, mañana 20 de diciembre sales a Los Cabos. Si vas en avión, hoy puedes hacer tu check-in en línea desde la app de tu aerolínea. Lleva tu identificación oficial. ¡Buen viaje! Test, Other franchise"


def a_round_trip(world, departure=date(2026, 10, 5), back=date(2026, 10, 12), client="Julián Rivas", **kw):
    operation = a_trip(world, departure, client=client, **kw)
    world.conn.execute("UPDATE operations SET return_date = %s WHERE id = %s", (back, operation))
    world.conn.commit()
    return operation


def checkins(world):
    with world.conn.cursor() as cur:
        cur.execute("SELECT vendedor_id, stage, status, expires_local FROM notifications WHERE tenant_id = %s AND type = 'checkin' ORDER BY id", (world.tenant,))
        return cur.fetchall()


# ---- the clock makes it: one per leg, the day before, for the owner of the sale ----

@pytest.mark.parametrize("today, stages", [(3, []), (4, [1]), (5, []), (10, []), (11, [2]), (12, [])])
def test_the_check_in_notice_is_made_only_on_the_day_before_each_leg(world, today, stages):
    a_round_trip(world)
    notify.generate_checkin_notices(world.conn, now_utc=utc_of(local(today, 6, 0)))
    assert [stage for _, stage, _, _ in checkins(world)] == stages


def test_it_is_for_nine_in_the_morning_for_the_owner_of_the_sale_and_never_made_twice(world):
    boss = make_salesperson(world.conn, world.tenant, owner=True)
    a_round_trip(world)
    assert notify.generate_checkin_notices(world.conn, now_utc=utc_of(local(4, 6, 0))) == 1
    assert notify.generate_checkin_notices(world.conn, now_utc=utc_of(local(4, 6, 1))) == 0
    assert checkins(world) == [(world.person, 1, "pending", local(4, 9, 0))] and boss != world.person


def test_a_quote_a_cancelled_sale_and_one_with_no_dates_get_none(world):
    a_round_trip(world, client="Ana Duarte")
    cancelled = a_round_trip(world, client="Luis Duarte")
    world.conn.execute("UPDATE operations SET status = 'cancelled', closure_reason = 'Desistió' WHERE id = %s", (cancelled,))
    world.conn.execute("UPDATE operations SET departure_date = NULL, return_date = NULL WHERE client_id IN (SELECT id FROM clients WHERE tenant_id = %s AND name = 'Ana Duarte')", (world.tenant,))
    quoted = quote(world.conn, world.tenant, world.person, "Pedro Ruiz", "Los Cabos", kind="quote")
    world.conn.execute("UPDATE operations SET departure_date = %s, return_date = %s WHERE id = %s", (date(2026, 10, 5), date(2026, 10, 12), quoted))
    world.conn.commit()
    notify.generate_checkin_notices(world.conn, now_utc=utc_of(local(4, 6, 0)))
    notify.generate_checkin_notices(world.conn, now_utc=utc_of(local(11, 6, 0)))
    assert checkins(world) == []


def test_a_trip_with_only_a_departure_gets_the_departure_notice_and_the_day_is_the_franchises_own(world):
    from datetime import datetime, timezone
    world.conn.execute("UPDATE tenants SET zona_horaria = 'America/Tijuana' WHERE id = %s", (world.tenant,))
    world.conn.commit()
    a_trip(world, date(2026, 10, 5))
    # 06:30 UTC of the 5th is 23:30 of the 4th in Tijuana (the day before the departure) and already the 5th in Mexico City
    assert notify.generate_checkin_notices(world.conn, now_utc=datetime(2026, 10, 5, 6, 30, tzinfo=timezone.utc)) == 1
    assert [stage for _, stage, _, _ in checkins(world)] == [1]


# ---- the clock sends it: only with its template configured, as the approved template, and checks again ----

def test_nothing_is_made_or_sent_until_the_template_is_among_the_ones_the_worker_has(world):
    a_round_trip(world)
    assert notify.tick(world.conn, now_utc=utc_of(local(4, 9, 1)), templates={"recordatorio_v1"}) == 0
    assert checkins(world) == [] and outbox(world.conn, world.tenant) == []
    assert notify.tick(world.conn, now_utc=utc_of(local(4, 9, 2)), templates={"recordatorio_v1", "checkin_vuelo_v1"}) == 1


def test_the_departure_notice_is_sent_with_the_client_what_happens_and_the_id_of_the_notice(world):
    a_round_trip(world)
    assert notify.tick(world.conn, now_utc=utc_of(local(4, 8, 30))) == 0
    assert notify.tick(world.conn, now_utc=utc_of(local(4, 9, 1))) == 1
    [(kind, template, variables, _, _)] = outbox(world.conn, world.tenant)
    notice = world.conn.execute("SELECT id FROM notifications WHERE tenant_id = %s AND type = 'checkin'", (world.tenant,)).fetchone()[0]
    assert (kind, template) == ("template", "checkin_vuelo_v1") and variables == {"1": "Julián Rivas viaja a Cancún", "2": str(notice)}


def test_the_return_notice_says_the_client_comes_back_from_the_destination(world):
    a_round_trip(world)
    notify.tick(world.conn, now_utc=utc_of(local(11, 9, 1)))
    [(_, template, variables, _, _)] = outbox(world.conn, world.tenant)
    assert template == "checkin_vuelo_v1" and variables["1"] == "Julián Rivas regresa de Cancún"


def test_a_sale_cancelled_or_with_the_leg_moved_since_is_not_notified_and_a_late_notice_is_dropped(world):
    cancelled = a_round_trip(world, client="Ana Duarte")
    moved = a_round_trip(world, client="Luis Duarte")
    notify.generate_checkin_notices(world.conn, now_utc=utc_of(local(4, 6, 0)))
    world.conn.execute("UPDATE operations SET status = 'cancelled', closure_reason = 'Desistió' WHERE id = %s", (cancelled,))
    world.conn.execute("UPDATE operations SET departure_date = %s WHERE id = %s", (date(2026, 10, 9), moved))
    world.conn.commit()
    assert notify.tick(world.conn, now_utc=utc_of(local(4, 9, 1))) == 0 and outbox(world.conn, world.tenant) == []
    assert [status for _, _, status, _ in checkins(world)] == ["dismissed", "dismissed"]


def test_an_outage_that_keeps_the_notice_past_the_day_does_not_send_a_tomorrow_that_already_came(world):
    a_round_trip(world)
    notify.generate_checkin_notices(world.conn, now_utc=utc_of(local(4, 6, 0)))
    assert notify.tick(world.conn, now_utc=utc_of(local(5, 10, 0))) == 0 and outbox(world.conn, world.tenant) == []
    assert [status for _, _, status, _ in checkins(world)] == ["dismissed"]


# ---- the buttons ----

def a_sale_notice(scene, stage=1, **kw):
    operation = quote(scene.conn, scene.tenant, kw.pop("owner", scene.person), "Norma Beltrán Ríos", "Los Cabos", kind="sale", price="50000", **kw)
    return operation, a_notice(scene, operation, kind="checkin", stage=stage)


def test_yes_closes_the_notice_and_sends_the_message_for_the_traveler_alone(scene):
    operation, notice = a_sale_notice(scene)
    scene.model.will(MessageText(text=GOOD))
    sent = scene.say(button=f"notice:{notice}:write_message")
    assert [(kind, body["body"]) for kind, body in sent] == [("text", GOOD)] and status_of(scene, notice) == "done" and scene.model.calls == 1
    assert scene.conn.execute("SELECT type, status FROM operations WHERE id = %s", (operation,)).fetchone() == ("sale", "active")


def test_the_model_is_told_the_leg_and_its_date_and_never_the_price_the_commission_or_the_phone(scene):
    operation, notice = a_sale_notice(scene, stage=2, commission="3000", phone="+525512345678")
    scene.model.will(MessageText(text=GOOD.replace("sales a Los Cabos", "regresas de Los Cabos")))
    scene.say(button=f"notice:{notice}:write_message")
    shown = scene.model.shown[-1]
    assert "<kind>checkin</kind>" in shown and '"leg": "regreso"' in shown and '"date": "27 dic 2026"' in shown and '"first_name": "Norma"' in shown
    for secret in ("50000", "50,000", "3000", "3,000", "5512345678", "Beltrán"):
        assert secret not in shown


def test_no_closes_the_notice_says_va_and_never_calls_the_model(scene):
    _, notice = a_sale_notice(scene)
    assert text_of(scene.say(button=f"notice:{notice}:skip_message")) == "Va." and status_of(scene, notice) == "done" and scene.model.calls == 0


def test_a_text_that_does_not_pass_the_checks_is_not_sent_but_the_notice_is_closed(scene):
    _, notice = a_sale_notice(scene)
    scene.model.will(MessageText(text="Hola Norma, tu vuelo sale a las 6:40 y cuesta $5,000."))
    assert text_of(scene.say(button=f"notice:{notice}:write_message")) == COULD_NOT and status_of(scene, notice) == "done"


def test_a_sale_cancelled_after_the_notice_was_sent_gets_no_message(scene):
    operation, notice = a_sale_notice(scene)
    scene.conn.execute("UPDATE operations SET status = 'cancelled', closure_reason = 'Desistió' WHERE id = %s", (operation,))
    scene.conn.commit()
    assert GONE_SALE in text_of(scene.say(button=f"notice:{notice}:write_message")) and scene.model.calls == 0


def test_the_notice_of_someone_else_a_closed_one_and_the_buttons_of_other_notices_are_gone(scene):
    other = make_salesperson(scene.conn, scene.tenant)
    operation, mine = a_sale_notice(scene)
    theirs, closed = a_notice(scene, operation, person=other, kind="checkin"), a_notice(scene, operation, kind="checkin", status="dismissed")
    for notice in (theirs, closed):
        assert "ya no está vigente" in text_of(scene.say(button=f"notice:{notice}:write_message"))
    assert "ya no está vigente" in text_of(scene.say(button=f"notice:{mine}:understood"))       # «Entendido» is not a button of this notice
    assert scene.model.calls == 0 and status_of(scene, theirs) == "sent"


def test_the_two_buttons_the_template_carries_are_the_two_the_code_answers():
    from staff_bot_v2.notice_flow import BUTTONS
    assert BUTTONS["checkin"] == ("write_message", "skip_message") and client_message.KINDS[-1] == "checkin"
