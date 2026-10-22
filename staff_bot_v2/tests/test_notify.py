# -*- coding: utf-8 -*-
"""`notify`, the clock (document 17, request 14), for the requested reminders: what is due is written to the outbox as the approved template, once, never at night, and a late one says so."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from staff_bot_v2 import notify, outbound
from staff_bot_v2.nodes.reminder_tools import create_reminder, get_reminder, reschedule, to_utc
from staff_bot_v2.tests._factories import make_salesperson, make_tenant
from datetime import date, timedelta
from staff_bot_v2.tests.test_convert_quote import quote
from staff_bot_v2.tests.test_payment_tools import pay
from staff_bot_v2.tests.test_register_flow import conn  # noqa: F401
from staff_bot_v2 import twilio_content

ZONE = "America/Mexico_City"


def local(day, hour=9, minute=0, month=10):
    return datetime(2026, month, day, hour, minute)


def utc_of(moment: datetime) -> datetime:
    return to_utc(moment, ZONE)


def outbox(conn, tenant):
    with conn.cursor() as cur:
        cur.execute("SELECT type, template, variables, destination, idempotency_key FROM outbox WHERE tenant_id = %s ORDER BY id", (tenant,))
        return cur.fetchall()


@pytest.fixture(autouse=True)
def an_empty_clock(conn):
    """`tick` is global, as the real clock is: it takes every due reminder of every franchise. The database is shared with the other test files, which leave pending reminders behind, so each test
    starts with none (without this a test that makes the Nth enqueue fail was failing somebody else's reminder: a mutation survived until this was found)."""
    conn.execute("UPDATE notifications SET status = 'dismissed' WHERE status = 'pending'")
    conn.execute("UPDATE notifications SET status = 'dismissed' WHERE status = 'sent' AND type = 'requested_reminder'")   # and the reminders other tests left sent and unanswered: the clock sends those again the next day
    # The same goes for the payment notices: the generator looks at every franchise's sales, and the other files leave sales behind whose due dates fall in these tests' days.
    conn.execute("UPDATE operations SET payment_due_date = %s WHERE type = 'sale' AND payment_due_date BETWEEN %s AND %s", (date(2030, 1, 1), date(2026, 9, 20), date(2026, 10, 20)))
    conn.execute("UPDATE operations SET departure_date = NULL WHERE type = 'sale' AND departure_date BETWEEN %s AND %s", (date(2026, 9, 20), date(2026, 10, 20)))   # and the trip notices
    conn.execute("UPDATE operations SET quote_date = %s WHERE type = 'quote' AND quote_date BETWEEN %s AND %s", (date(2026, 1, 1), date(2026, 9, 1), date(2026, 10, 20)))   # and the quote follow-ups
    conn.execute("UPDATE drafts SET status = 'expired' WHERE status = 'open'")                     # and the drafts other files leave open: the draft notices look at every franchise's
    # A quote that an earlier run of these tests left with its follow-up chain would be asked about again on a later day of this one: close those.
    conn.execute("UPDATE operations SET status = 'lost', closure_reason = 'Sin respuesta' WHERE type = 'quote' AND status = 'active' AND id IN (SELECT operation_id FROM notifications WHERE type = 'quote_followup')")
    conn.commit()


@pytest.fixture
def world(conn):
    tenant = make_tenant(conn)
    return SimpleNamespace(conn=conn, tenant=tenant, person=make_salesperson(conn, tenant))


def remind(world, text="cobrarle a Javier", when=None, person=None, operation_id=None):
    row, _ = create_reminder(world.conn, world.tenant, person or world.person, text, when or local(2), ZONE, operation_id=operation_id)
    return row


# ---- the night window (REC-07, AVI-09) ----

@pytest.mark.parametrize("now, scheduled, expected", [
    (local(2, 9, 0), local(2, 9, 0), True),            # in the day: sent
    (local(2, 21, 59), local(2, 9, 0), True),          # the last minute of the day: a late one still goes
    (local(2, 22, 0), local(2, 9, 0), False),          # night
    (local(3, 3, 0), local(2, 23, 30), False),         # night
    (local(3, 7, 30), local(2, 23, 30), False),        # left waiting by the night: it goes at eight, not at seven
    (local(3, 7, 35), local(3, 7, 30), True),          # SET for 7:30 by the person: it goes
    (local(3, 7, 35), local(3, 6, 0), False),          # a moment before seven that waited: at eight
    (local(3, 8, 0), local(2, 23, 30), True),          # eight: it goes
])
def test_nothing_goes_out_at_night_and_what_waited_goes_at_eight(now, scheduled, expected):
    assert notify.may_send(now, scheduled) is expected


# ---- the tick ----

def test_a_due_reminder_is_written_to_the_outbox_as_the_template_with_its_buttons_variable_and_marked_sent(world):
    row = remind(world, "cobrarle a Javier", local(2, 9, 0))
    assert notify.tick(world.conn, now_utc=utc_of(local(2, 9, 2))) == 1
    [(kind, template, variables, destination, key)] = outbox(world.conn, world.tenant)
    assert (kind, template, destination) == ("template", "recordatorio_v1", world.conn.execute("SELECT whatsapp FROM vendedores WHERE id = %s", (world.person,)).fetchone()[0])
    assert variables == {"1": "cobrarle a Javier", "2": "ninguna", "3": str(row.id)} and key == f"notice:{row.id}:2026-10-02T09:00"
    assert get_reminder(world.conn, world.tenant, world.person, row.id).status == "sent"


def test_a_reminder_that_is_not_due_yet_is_left_alone_and_a_second_tick_never_queues_it_twice(world):
    remind(world, "cobrarle a Javier", local(2, 9, 0))
    assert notify.tick(world.conn, now_utc=utc_of(local(2, 8, 59))) == 0 and outbox(world.conn, world.tenant) == []
    assert notify.tick(world.conn, now_utc=utc_of(local(2, 9, 0))) == 1
    assert notify.tick(world.conn, now_utc=utc_of(local(2, 9, 5))) == 0 and len(outbox(world.conn, world.tenant)) == 1


def test_a_late_reminder_is_still_sent_and_says_when_it_was_for(world):
    remind(world, "cobrarle a Javier", local(2, 9, 0))
    notify.tick(world.conn, now_utc=utc_of(local(2, 11, 0)))                                                    # an outage: two hours late
    [(_, _, variables, _, _)] = outbox(world.conn, world.tenant)
    assert variables["1"] == "cobrarle a Javier (era para el vie 2 oct 2026, 9:00)"
    remind(world, "llamar a Ana", local(2, 12, 0))
    notify.tick(world.conn, now_utc=utc_of(local(2, 12, 20)))                                                   # twenty minutes: not late
    assert outbox(world.conn, world.tenant)[1][2]["1"] == "llamar a Ana"


def test_a_reminder_left_waiting_by_the_night_goes_at_eight_with_the_late_note(world):
    remind(world, "revisar el pago", local(2, 23, 30))
    assert notify.tick(world.conn, now_utc=utc_of(local(2, 23, 35))) == 0
    assert notify.tick(world.conn, now_utc=utc_of(local(3, 7, 30))) == 0 and outbox(world.conn, world.tenant) == []
    assert notify.tick(world.conn, now_utc=utc_of(local(3, 8, 0))) == 1
    assert outbox(world.conn, world.tenant)[0][2]["1"].startswith("revisar el pago (era para el")


def test_a_reminder_set_for_half_past_seven_goes_at_half_past_seven(world):
    remind(world, "salir al aeropuerto", local(3, 7, 30))
    assert notify.tick(world.conn, now_utc=utc_of(local(3, 7, 31))) == 1


def test_the_sale_the_reminder_is_about_goes_in_the_message(world):
    sale = quote(world.conn, world.tenant, world.person, "Julián Rivas", "Cancún", kind="sale")
    remind(world, "cobrar el saldo", local(2, 9, 0), operation_id=sale)
    notify.tick(world.conn, now_utc=utc_of(local(2, 9, 1)))
    assert outbox(world.conn, world.tenant)[0][2]["2"] == "Julián Rivas a Cancún"


def test_a_postponed_reminder_is_sent_again_at_its_new_moment_and_not_before(world):
    row = remind(world, "cobrar", local(2, 9, 0))
    notify.tick(world.conn, now_utc=utc_of(local(2, 9, 1)))
    reschedule(world.conn, world.tenant, world.person, row.id, local(3, 9, 0))                                  # the person taps "Posponer"
    assert notify.tick(world.conn, now_utc=utc_of(local(2, 15, 0))) == 0
    assert notify.tick(world.conn, now_utc=utc_of(local(3, 9, 1))) == 1
    keys = [o[4] for o in outbox(world.conn, world.tenant)]
    assert keys == [f"notice:{row.id}:2026-10-02T09:00", f"notice:{row.id}:2026-10-03T09:00"]


def test_a_person_with_no_whatsapp_number_is_not_sent_and_the_reminder_waits(world):
    mute = make_salesperson(world.conn, world.tenant, whatsapp="")
    row = remind(world, "algo", local(2, 9, 0), person=mute)
    assert notify.tick(world.conn, now_utc=utc_of(local(2, 9, 1))) == 0
    assert get_reminder(world.conn, world.tenant, mute, row.id).status == "pending"


def test_each_reminder_goes_to_its_own_person_and_franchise(conn):
    a, b = make_tenant(conn), make_tenant(conn)
    pa, pb = make_salesperson(conn, a), make_salesperson(conn, b)
    create_reminder(conn, a, pa, "de A", local(2, 9, 0), ZONE)
    create_reminder(conn, b, pb, "de B", local(2, 9, 0), ZONE)
    assert notify.tick(conn, now_utc=utc_of(local(2, 9, 1))) >= 2
    assert [o[2]["1"] for o in outbox(conn, a)] == ["de A"] and [o[2]["1"] for o in outbox(conn, b)] == ["de B"]


def test_a_variable_is_one_line_and_a_removed_or_done_reminder_is_never_sent(world):
    remind(world, "cobrar\na   Javier\t hoy", local(2, 9, 0))
    gone = remind(world, "ya no", local(2, 9, 0))
    world.conn.execute("UPDATE notifications SET status = 'dismissed' WHERE id = %s", (gone.id,))
    world.conn.commit()
    notify.tick(world.conn, now_utc=utc_of(local(2, 9, 1)))
    assert [o[2]["1"] for o in outbox(world.conn, world.tenant)] == ["cobrar a Javier hoy"]


def test_a_tick_that_fails_leaves_the_reminder_pending_and_nothing_in_the_outbox(world, monkeypatch):
    row = remind(world, "cobrar", local(2, 9, 0))
    monkeypatch.setattr(outbound, "enqueue_message", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom")))
    with pytest.raises(RuntimeError):
        notify.tick(world.conn, now_utc=utc_of(local(2, 9, 1)))
    assert get_reminder(world.conn, world.tenant, world.person, row.id).status == "pending" and outbox(world.conn, world.tenant) == []


def test_if_the_second_reminder_fails_the_first_is_not_committed_either_one_transaction_for_the_whole_tick(world, monkeypatch):
    first, second = remind(world, "uno", local(2, 9, 0)), remind(world, "dos", local(2, 9, 1))
    real, calls = outbound.enqueue_message, []

    def flaky(*args, **kwargs):
        calls.append(1)
        if len(calls) == 2:
            raise RuntimeError("boom")
        return real(*args, **kwargs)
    monkeypatch.setattr(outbound, "enqueue_message", flaky)
    with pytest.raises(RuntimeError):
        notify.tick(world.conn, now_utc=utc_of(local(2, 9, 5)))
    assert outbox(world.conn, world.tenant) == []
    assert [get_reminder(world.conn, world.tenant, world.person, r.id).status for r in (first, second)] == ["pending", "pending"]


# ---- the payment notices (AVI-01 to AVI-04, AVI-07 to AVI-09) ----

def a_sale(world, due, price="48000", client="Julián Rivas", destination="Cancún", owner=None):
    return quote(world.conn, world.tenant, owner or world.person, client, destination, kind="sale", price=price, due=due)


def notices(conn, tenant):
    with conn.cursor() as cur:
        cur.execute("SELECT type, stage, vendedor_id, status, expires_local FROM notifications WHERE tenant_id = %s AND type <> 'requested_reminder' ORDER BY id", (tenant,))
        return cur.fetchall()


@pytest.mark.parametrize("days, expected", [(7, ("payment_due_soon", 7)), (3, ("payment_due_soon", 3)), (1, ("payment_due_soon", 1)), (8, None), (5, None), (2, None), (0, None),
                                              (-1, ("payment_overdue", 1)), (-2, ("payment_overdue", 2)), (-3, ("payment_overdue", 3)), (-4, None)])
def test_the_days_that_have_a_notice_are_seven_three_and_one_before_and_one_two_three_after(days, expected):
    from datetime import timedelta
    assert notify.stage_of(date(2026, 10, 2) + timedelta(days=days), date(2026, 10, 2)) == expected


def test_todays_stage_is_made_once_for_nine_in_the_morning_and_never_twice(world):
    a_sale(world, date(2026, 10, 9))                                                                           # seven days after the 2nd
    assert notify.generate_payment_notices(world.conn, now_utc=utc_of(local(2, 6, 0))) == 1
    assert notify.generate_payment_notices(world.conn, now_utc=utc_of(local(2, 6, 1))) == 0
    assert notices(world.conn, world.tenant) == [("payment_due_soon", 7, world.person, "pending", local(2, 9, 0))]


def test_only_todays_stage_is_made_so_an_outage_does_not_make_up_the_missed_days(world):
    a_sale(world, date(2026, 10, 9))
    assert notify.generate_payment_notices(world.conn, now_utc=utc_of(local(4, 10, 0))) == 0                   # five days before: not a stage
    assert notify.generate_payment_notices(world.conn, now_utc=utc_of(local(6, 10, 0))) == 1                   # three days before: the one that is today's


def test_a_paid_a_cancelled_a_lost_a_quote_and_a_sale_with_no_due_date_are_never_notified(world):
    due = date(2026, 10, 9)
    paid = a_sale(world, due)
    pay(world.conn, world.tenant, world.person, paid, "48000", "k-paid", pay_date=date(2026, 10, 1))
    cancelled = a_sale(world, due, client="Ana Duarte")
    world.conn.execute("UPDATE operations SET status = 'cancelled', closure_reason = 'Desistió' WHERE id = %s", (cancelled,))
    quote(world.conn, world.tenant, world.person, "Luis Duarte", "Los Cabos", kind="quote")
    world.conn.commit()
    assert notify.generate_payment_notices(world.conn, now_utc=utc_of(local(2, 6, 0))) == 0


def test_an_overdue_payment_also_goes_to_the_franchise_owner_and_a_coming_one_does_not(world):
    boss = make_salesperson(world.conn, world.tenant, owner=True)
    a_sale(world, date(2026, 10, 9))
    a_sale(world, date(2026, 9, 30), client="Ana Duarte")                                                       # two days overdue on the 2nd
    notify.generate_payment_notices(world.conn, now_utc=utc_of(local(2, 6, 0)))
    assert sorted((kind, person) for kind, _, person, _, _ in notices(world.conn, world.tenant)) == sorted([("payment_due_soon", world.person), ("payment_overdue", world.person), ("payment_overdue", boss)])


def test_when_the_owner_of_the_sale_is_the_franchise_owner_there_is_one_notice_not_two(world):
    boss = make_salesperson(world.conn, world.tenant, owner=True)
    a_sale(world, date(2026, 9, 30), owner=boss)
    notify.generate_payment_notices(world.conn, now_utc=utc_of(local(2, 6, 0)))
    assert [person for _, _, person, _, _ in notices(world.conn, world.tenant)] == [boss]


def test_a_coming_payment_is_sent_at_nine_with_what_is_still_owed_and_its_due_date_and_not_before(world):
    sale = a_sale(world, date(2026, 10, 9), price="48000")
    pay(world.conn, world.tenant, world.person, sale, "20000", "k1", pay_date=date(2026, 10, 1))
    assert notify.tick(world.conn, now_utc=utc_of(local(2, 8, 30))) == 0 and outbox(world.conn, world.tenant) == []
    assert notify.tick(world.conn, now_utc=utc_of(local(2, 9, 1))) == 1
    [(kind, template, variables, _, _)] = outbox(world.conn, world.tenant)
    notice_id = world.conn.execute("SELECT id FROM notifications WHERE tenant_id = %s", (world.tenant,)).fetchone()[0]
    assert (kind, template) == ("template", "pago_por_vencer_v1")
    assert variables == {"1": "Julián Rivas", "2": "Cancún", "3": "$28,000 MXN", "4": "9 oct 2026", "5": str(notice_id)}


def test_an_overdue_notice_says_how_many_days_and_goes_to_both(world):
    boss = make_salesperson(world.conn, world.tenant, owner=True)
    a_sale(world, date(2026, 9, 30))
    assert notify.tick(world.conn, now_utc=utc_of(local(2, 9, 5))) == 2
    rows = outbox(world.conn, world.tenant)
    assert {r[1] for r in rows} == {"pago_vencido_v1"} and {r[2]["1"] for r in rows} == {"Julián Rivas"} and {r[2]["3"] for r in rows} == {"2"}
    assert {r[3] for r in rows} == {world.conn.execute("SELECT whatsapp FROM vendedores WHERE id = %s", (p,)).fetchone()[0] for p in (world.person, boss)}


def test_a_notice_is_checked_again_when_it_is_sent_paid_or_cancelled_since_it_was_made_is_not_notified(world):
    paid = a_sale(world, date(2026, 10, 9), client="Ana Duarte")
    gone = a_sale(world, date(2026, 10, 9), client="Luis Duarte")
    notify.generate_payment_notices(world.conn, now_utc=utc_of(local(2, 6, 0)))
    pay(world.conn, world.tenant, world.person, paid, "48000", "k-late", pay_date=date(2026, 10, 2))            # paid before nine
    world.conn.execute("UPDATE operations SET status = 'cancelled', closure_reason = 'Desistió' WHERE id = %s", (gone,))
    world.conn.commit()
    assert notify.tick(world.conn, now_utc=utc_of(local(2, 9, 1))) == 0 and outbox(world.conn, world.tenant) == []
    assert [status for _, _, _, status, _ in notices(world.conn, world.tenant)] == ["dismissed", "dismissed"]


def test_a_due_date_that_was_moved_gets_its_own_notice_of_the_same_stage(world):
    sale = a_sale(world, date(2026, 10, 9))
    notify.generate_payment_notices(world.conn, now_utc=utc_of(local(2, 6, 0)))                                  # seven days before the 9th
    world.conn.execute("UPDATE operations SET payment_due_date = %s WHERE id = %s", (date(2026, 10, 10), sale))   # moved a day: the 3rd is seven days before the new date
    world.conn.commit()
    assert notify.generate_payment_notices(world.conn, now_utc=utc_of(local(3, 6, 0))) == 1
    assert [(kind, stage) for kind, stage, *_ in notices(world.conn, world.tenant)] == [("payment_due_soon", 7), ("payment_due_soon", 7)]


def test_the_stage_is_decided_in_the_franchises_own_zone(world):
    world.conn.execute("UPDATE tenants SET zona_horaria = 'America/Tijuana' WHERE id = %s", (world.tenant,))
    world.conn.commit()
    a_sale(world, date(2026, 10, 9))
    assert notify.generate_payment_notices(world.conn, now_utc=datetime(2026, 10, 3, 5, 0, tzinfo=timezone.utc)) == 1   # 22:00 of the 2nd in Tijuana: still the seventh day before


# ---- the upcoming-trip notice (AVI-01 to AVI-04, AVI-07, AVI-09) ----

def a_trip(world, departure, client="Julián Rivas", owner=None, **kw):
    operation = quote(world.conn, world.tenant, owner or world.person, client, "Cancún", kind="sale", price="48000", **kw)
    world.conn.execute("UPDATE operations SET departure_date = %s, return_date = NULL WHERE id = %s", (departure, operation))
    world.conn.commit()
    return operation


def trip_notices(world):
    with world.conn.cursor() as cur:
        cur.execute("SELECT vendedor_id, stage, status, expires_local FROM notifications WHERE tenant_id = %s AND type = 'upcoming_trip' ORDER BY id", (world.tenant,))
        return cur.fetchall()


@pytest.mark.parametrize("today, made", [(1, 0), (2, 1), (3, 0), (4, 0), (5, 0)])
def test_the_trip_notice_is_made_only_on_the_day_three_days_before_the_departure(world, today, made):
    a_trip(world, date(2026, 10, 5))
    notify.generate_trip_notices(world.conn, now_utc=utc_of(local(today, 6, 0)))
    assert len(trip_notices(world)) == made


def test_the_trip_notice_is_for_nine_in_the_morning_and_never_made_twice(world):
    a_trip(world, date(2026, 10, 5))
    assert notify.generate_trip_notices(world.conn, now_utc=utc_of(local(2, 6, 0))) == 1
    assert notify.generate_trip_notices(world.conn, now_utc=utc_of(local(2, 6, 1))) == 0
    assert trip_notices(world) == [(world.person, 3, "pending", local(2, 9, 0))]


def test_a_quote_a_cancelled_sale_and_one_with_no_departure_are_never_notified_about_a_trip(world):
    a_trip(world, date(2026, 10, 5), client="Ana Duarte")
    cancelled = a_trip(world, date(2026, 10, 5), client="Luis Duarte")
    world.conn.execute("UPDATE operations SET status = 'cancelled', closure_reason = 'Desistió' WHERE id = %s", (cancelled,))
    world.conn.execute("UPDATE operations SET departure_date = NULL WHERE client_id IN (SELECT id FROM clients WHERE tenant_id = %s AND name = 'Ana Duarte')", (world.tenant,))
    quoted = quote(world.conn, world.tenant, world.person, "Pedro Ruiz", "Los Cabos", kind="quote")
    world.conn.execute("UPDATE operations SET departure_date = %s, return_date = NULL WHERE id = %s", (date(2026, 10, 5), quoted))
    world.conn.commit()
    notify.generate_trip_notices(world.conn, now_utc=utc_of(local(2, 6, 0)))
    assert trip_notices(world) == []


def test_the_trip_notice_goes_only_to_the_owner_of_the_sale_not_to_the_franchise_owner(world):
    boss = make_salesperson(world.conn, world.tenant, owner=True)
    a_trip(world, date(2026, 10, 5))
    notify.generate_trip_notices(world.conn, now_utc=utc_of(local(2, 6, 0)))
    assert [person for person, *_ in trip_notices(world)] == [world.person]


def test_a_trip_notice_is_sent_at_nine_with_the_client_the_destination_and_the_date_and_not_before(world):
    a_trip(world, date(2026, 10, 5))
    assert notify.tick(world.conn, now_utc=utc_of(local(2, 8, 30))) == 0 and outbox(world.conn, world.tenant) == []
    assert notify.tick(world.conn, now_utc=utc_of(local(2, 9, 1))) == 1
    [(kind, template, variables, _, _)] = outbox(world.conn, world.tenant)
    notice_id = world.conn.execute("SELECT id FROM notifications WHERE tenant_id = %s", (world.tenant,)).fetchone()[0]
    assert (kind, template) == ("template", "viaje_proximo_v1") and variables == {"1": "Julián Rivas", "2": "Cancún", "3": "5 oct 2026", "4": str(notice_id)}


def test_a_trip_notice_is_checked_again_when_sent_cancelled_or_already_gone_is_not_notified(world):
    cancelled = a_trip(world, date(2026, 10, 5), client="Ana Duarte")
    gone = a_trip(world, date(2026, 10, 5), client="Luis Duarte")
    notify.generate_trip_notices(world.conn, now_utc=utc_of(local(2, 6, 0)))
    world.conn.execute("UPDATE operations SET status = 'cancelled', closure_reason = 'Desistió' WHERE id = %s", (cancelled,))
    world.conn.execute("UPDATE operations SET departure_date = %s WHERE id = %s", (date(2026, 10, 1), gone))               # the departure was moved to the past
    world.conn.commit()
    assert notify.tick(world.conn, now_utc=utc_of(local(2, 9, 1))) == 0 and outbox(world.conn, world.tenant) == []
    assert [status for _, _, status, _ in trip_notices(world)] == ["dismissed", "dismissed"]


def test_a_departure_that_was_moved_gets_its_own_notice(world):
    operation = a_trip(world, date(2026, 10, 5))
    notify.generate_trip_notices(world.conn, now_utc=utc_of(local(2, 6, 0)))
    world.conn.execute("UPDATE operations SET departure_date = %s WHERE id = %s", (date(2026, 10, 6), operation))          # a day later: the 3rd is now three days before
    world.conn.commit()
    assert notify.generate_trip_notices(world.conn, now_utc=utc_of(local(3, 6, 0))) == 1
    assert len(trip_notices(world)) == 2


def test_the_trip_day_is_decided_in_the_franchises_own_zone(world):
    world.conn.execute("UPDATE tenants SET zona_horaria = 'America/Tijuana' WHERE id = %s", (world.tenant,))
    world.conn.commit()
    a_trip(world, date(2026, 10, 5))
    notify.generate_trip_notices(world.conn, now_utc=datetime(2026, 10, 3, 5, 0, tzinfo=timezone.utc))                      # 22:00 of the 2nd in Tijuana: three days before the 5th
    assert len(trip_notices(world)) == 1


# ---- the quote follow-up (CNV-04, CNV-05; AVI-07, AVI-09) ----

def a_quote(world, quote_date, client="Julián Rivas", owner=None, **kw):
    operation = quote(world.conn, world.tenant, owner or world.person, client, "Cancún", kind="quote", **kw)
    world.conn.execute("UPDATE operations SET quote_date = %s WHERE id = %s", (quote_date, operation))
    world.conn.commit()
    return operation


def followups(world):
    with world.conn.cursor() as cur:
        cur.execute("SELECT vendedor_id, stage, status, expires_local FROM notifications WHERE tenant_id = %s AND type = 'quote_followup' ORDER BY id", (world.tenant,))
        return cur.fetchall()


def generate_on(world, day, hour=6):
    return notify.generate_followups(world.conn, now_utc=utc_of(local(day, hour, 0)))


def replied(world, operation, when_utc):
    world.conn.execute("INSERT INTO history (tenant_id, vendedor_id, entity, entity_id, action, field, before, after, status, created_at) VALUES (%s, %s, 'operation', %s, 'followup', 'reply', '1', "
                       "'still_interested', 'ok', %s)", (world.tenant, world.person, operation, when_utc))
    world.conn.commit()


@pytest.mark.parametrize("today, made", [(1, 0), (2, 1), (3, 1)])
def test_the_first_follow_up_is_made_three_days_after_the_quote_and_caught_up_within_one_interval(world, today, made):
    a_quote(world, date(2026, 9, 29))                                                            # due on the 2nd
    generate_on(world, today)
    assert len(followups(world)) == made


def test_the_first_follow_up_is_for_nine_for_the_owner_and_never_made_twice(world):
    a_quote(world, date(2026, 9, 29))
    assert generate_on(world, 2) == 1 and generate_on(world, 2, 7) == 0
    assert followups(world) == [(world.person, 1, "pending", local(2, 9, 0))]


def test_an_old_quote_does_not_flood_the_person_when_the_clock_starts(world):
    a_quote(world, date(2026, 9, 20))                                                            # twelve days old: its day passed long ago
    generate_on(world, 2)
    assert followups(world) == []


def test_an_outage_is_caught_up_for_one_interval_and_not_longer(world):
    a_quote(world, date(2026, 9, 29))                                                            # due on the 2nd
    generate_on(world, 5)                                                                        # a full interval late: too late
    assert followups(world) == []
    other = a_quote(world, date(2026, 9, 30), client="Ana Duarte")                              # due on the 3rd
    generate_on(world, 5)                                                                        # two days late: still caught up
    assert [(person, stage) for person, stage, *_ in followups(world)] == [(world.person, 1)]


def test_the_next_follow_up_comes_one_interval_after_the_last_three_notices_then_the_question_and_nothing_more(world):
    a_quote(world, date(2026, 9, 29))
    for day, expected in [(2, 1), (4, 1), (5, 2), (7, 2), (8, 3), (10, 3), (11, 4), (14, 4), (20, 4)]:
        generate_on(world, day)
        assert len(followups(world)) == expected, day
    assert [stage for _, stage, *_ in followups(world)] == [1, 2, 3, 4]


def test_a_dismissed_follow_up_still_counts_toward_the_four(world):
    a_quote(world, date(2026, 9, 29))
    for day in (2, 5, 8, 11):
        generate_on(world, day)
    world.conn.execute("UPDATE notifications SET status = 'dismissed' WHERE tenant_id = %s", (world.tenant,))
    world.conn.commit()
    generate_on(world, 14)
    assert len(followups(world)) == 4


def test_a_dismissed_follow_up_in_the_middle_is_counted_so_the_next_one_is_the_third_not_a_repeat_of_the_second(world):
    a_quote(world, date(2026, 9, 29))
    generate_on(world, 2)
    generate_on(world, 5)
    world.conn.execute("UPDATE notifications SET status = 'dismissed' WHERE tenant_id = %s AND stage = 2", (world.tenant,))
    world.conn.commit()
    generate_on(world, 8)
    assert [stage for _, stage, *_ in followups(world)] == [1, 2, 3]


def test_a_reply_of_still_interested_moves_the_next_notice_to_one_interval_after_the_reply(world):
    operation = a_quote(world, date(2026, 9, 29))
    generate_on(world, 2)
    replied(world, operation, utc_of(local(3, 15, 0)))                                           # answered on the 3rd: the next is on the 6th, not the 5th
    generate_on(world, 5)
    assert len(followups(world)) == 1
    generate_on(world, 6)
    assert len(followups(world)) == 2


def test_the_interval_is_the_franchises_own_setting(world):
    world.conn.execute("UPDATE tenants SET dias_seguimiento_cotizacion = 5 WHERE id = %s", (world.tenant,))
    world.conn.commit()
    a_quote(world, date(2026, 9, 27))                                                            # five days before the 2nd
    a_quote(world, date(2026, 9, 29), client="Ana Duarte")                                      # only three
    generate_on(world, 2)
    assert len(followups(world)) == 1


def test_only_an_active_quote_gets_a_follow_up_a_sale_a_lost_and_a_cancelled_one_do_not(world):
    a_quote(world, date(2026, 9, 29))
    lost = a_quote(world, date(2026, 9, 29), client="Ana Duarte")
    world.conn.execute("UPDATE operations SET status = 'lost', closure_reason = 'Sin respuesta' WHERE id = %s", (lost,))
    sold = quote(world.conn, world.tenant, world.person, "Luis Duarte", "Los Cabos", kind="sale")
    world.conn.execute("UPDATE operations SET quote_date = %s WHERE id = %s", (date(2026, 9, 29), sold))
    world.conn.commit()
    generate_on(world, 2)
    assert len(followups(world)) == 1


def test_the_follow_up_goes_only_to_the_owner_of_the_quote_not_to_the_franchise_owner(world):
    boss = make_salesperson(world.conn, world.tenant, owner=True)
    a_quote(world, date(2026, 9, 29))
    generate_on(world, 2)
    assert [person for person, *_ in followups(world)] == [world.person] and boss not in [person for person, *_ in followups(world)]


def test_a_follow_up_is_sent_at_nine_with_the_days_since_the_quote_and_not_before(world):
    a_quote(world, date(2026, 9, 29))
    assert notify.tick(world.conn, now_utc=utc_of(local(2, 8, 30))) == 0 and outbox(world.conn, world.tenant) == []
    assert notify.tick(world.conn, now_utc=utc_of(local(2, 9, 1))) == 1
    [(kind, template, variables, _, _)] = outbox(world.conn, world.tenant)
    notice_id = world.conn.execute("SELECT id FROM notifications WHERE tenant_id = %s", (world.tenant,)).fetchone()[0]
    assert (kind, template) == ("template", "seguimiento_cotizacion_v1") and variables == {"1": "Julián Rivas", "2": "Cancún", "3": "3", "4": str(notice_id)}


def test_the_fourth_message_is_the_question_of_closing_with_its_own_template_and_the_same_variables(world):
    a_quote(world, date(2026, 9, 29))
    for day in (2, 5, 8):
        generate_on(world, day)
    world.conn.execute("UPDATE notifications SET status = 'done' WHERE tenant_id = %s", (world.tenant,))
    world.conn.commit()
    assert notify.tick(world.conn, now_utc=utc_of(local(11, 9, 1))) == 1
    [(kind, template, variables, _, _)] = outbox(world.conn, world.tenant)
    notice_id = world.conn.execute("SELECT id FROM notifications WHERE tenant_id = %s AND stage = 4", (world.tenant,)).fetchone()[0]
    assert (kind, template) == ("template", "cierre_cotizacion_v1") and variables == {"1": "Julián Rivas", "2": "Cancún", "3": "12", "4": str(notice_id)}


def option_of(world, root, quote_date, client="Julián Rivas"):
    """A quote that is ANOTHER OPTION of the trip whose first quote is `root` (`alternative_of`: the person answered «mismo viaje»)."""
    operation = a_quote(world, quote_date, client=client)
    world.conn.execute("UPDATE operations SET alternative_of = %s WHERE id = %s", (root, operation))
    world.conn.commit()
    return operation


def followed(world):
    with world.conn.cursor() as cur:
        cur.execute("SELECT operation_id FROM notifications WHERE tenant_id = %s AND type = 'quote_followup' ORDER BY id", (world.tenant,))
        return [row[0] for row in cur.fetchall()]


def test_a_trip_with_several_options_is_followed_once_on_its_latest_option(world):
    """Gisela's chat, 2026-10-18 and 19: two options of the same trip sent two identical notices («Diego Vaca … 3 días sin respuesta») and she answered both. The trip counts once, like in the reports."""
    first = a_quote(world, date(2026, 9, 29))
    second = option_of(world, first, date(2026, 9, 29))
    third = option_of(world, first, date(2026, 9, 29))
    generate_on(world, 2)
    assert followed(world) == [third]


def test_two_trips_of_the_same_client_and_a_quote_alone_are_each_followed(world):
    one = a_quote(world, date(2026, 9, 29))
    other_trip = a_quote(world, date(2026, 9, 29))                                               # «viaje aparte»: no `alternative_of`, its own group
    alone = a_quote(world, date(2026, 9, 29), client="Ana Duarte")
    generate_on(world, 2)
    assert sorted(followed(world)) == sorted([one, other_trip, alone])


def test_an_option_that_was_closed_hands_the_follow_up_back_to_the_one_still_open(world):
    first = a_quote(world, date(2026, 9, 29))
    second = option_of(world, first, date(2026, 9, 29))
    world.conn.execute("UPDATE operations SET status = 'lost', closure_reason = 'Sin respuesta' WHERE id = %s", (second,))
    world.conn.commit()
    generate_on(world, 2)
    assert followed(world) == [first]


def test_a_notice_waiting_for_an_option_that_a_newer_option_replaced_is_not_sent(world):
    first = a_quote(world, date(2026, 9, 29))
    generate_on(world, 2)
    assert followed(world) == [first]
    option_of(world, first, date(2026, 10, 2))                                                   # a newer option arrives before the 9:00 send
    assert notify.tick(world.conn, now_utc=utc_of(local(2, 9, 1))) == 0 and outbox(world.conn, world.tenant) == []
    assert [status for _, _, status, _ in followups(world)] == ["dismissed"]


def test_a_follow_up_is_checked_again_when_sent_a_quote_converted_or_lost_since_is_not_asked_about(world):
    sold = quote(world.conn, world.tenant, world.person, "Ana Duarte", "Cancún", kind="sale")                  # a sale made complete by the factory, shown as a quote while the notice is made
    world.conn.execute("UPDATE operations SET type = 'quote', quote_date = %s WHERE id = %s", (date(2026, 9, 29), sold))
    lost = a_quote(world, date(2026, 9, 29), client="Luis Duarte")
    world.conn.commit()
    generate_on(world, 2)
    assert len(followups(world)) == 2
    world.conn.execute("UPDATE operations SET type = 'sale' WHERE id = %s", (sold,))                            # converted since
    world.conn.execute("UPDATE operations SET status = 'lost', closure_reason = 'Sin respuesta' WHERE id = %s", (lost,))
    world.conn.commit()
    assert notify.tick(world.conn, now_utc=utc_of(local(2, 9, 1))) == 0 and outbox(world.conn, world.tenant) == []
    assert [status for _, _, status, _ in followups(world)] == ["dismissed", "dismissed"]


def test_the_follow_up_day_is_decided_in_the_franchises_own_zone(world):
    world.conn.execute("UPDATE tenants SET zona_horaria = 'America/Tijuana' WHERE id = %s", (world.tenant,))
    world.conn.commit()
    a_quote(world, date(2026, 9, 29))
    notify.generate_followups(world.conn, now_utc=datetime(2026, 10, 3, 5, 0, tzinfo=timezone.utc))      # 22:00 of the 2nd in Tijuana: three days after the 29th
    assert len(followups(world)) == 1 and followups(world)[0][3] == datetime(2026, 10, 2, 9, 0)


# ---- drafts with no reply (PED-07; AVI-07, AVI-09) ----

def a_draft(world, touched, *, kind="quote", full=False, owner=None, **kw):
    """An open draft last changed at `touched` (franchise time), living seven days from then, as `drafts` makes it."""
    from decimal import Decimal
    from staff_bot_v2 import drafts
    from staff_bot_v2.operation_data import Kind, OperationData
    data = OperationData(kind=Kind.SALE if kind == "sale" else Kind.QUOTE, primary_passenger="Julián Rivas", destination="Cancún",
                         **({"departure_date": date(2026, 12, 20), "return_date": date(2026, 12, 27), "price": Decimal("50000"), "currency": "MXN", "supplier_name": "Mayoreo Sol", "commission": Decimal("3000")} if full else {}), **kw)
    draft = drafts.create_draft(world.conn, world.tenant, owner or world.person, data)
    world.conn.execute("UPDATE drafts SET updated_at = %s, expires_at = %s WHERE id = %s", (utc_of(touched), utc_of(touched + timedelta(days=7)), draft.id))
    world.conn.commit()
    return draft.id


def draft_notices(world):
    with world.conn.cursor() as cur:
        cur.execute("SELECT vendedor_id, stage, status, expires_local FROM notifications WHERE tenant_id = %s AND type = 'draft_no_response' ORDER BY id", (world.tenant,))
        return cur.fetchall()


@pytest.mark.parametrize("today, stage", [(1, None), (2, 1), (3, None), (4, 3), (5, None), (6, None), (7, 6), (8, None)])
def test_a_draft_nobody_touches_gets_a_notice_after_one_three_and_six_days(world, today, stage):
    a_draft(world, local(1, 15, 0))
    notify.generate_draft_notices(world.conn, now_utc=utc_of(local(today, 6, 0)))
    assert [s for _, s, *_ in draft_notices(world)] == ([] if stage is None else [stage])


def test_a_draft_of_a_quote_that_is_already_registered_gets_no_notice(world):
    """Diego Vaca, 2026-10-16: an old draft that the same quote had already been registered from got the notice «¿retomas o descartas?», and resuming it registered the quote twice."""
    quote(world.conn, world.tenant, world.person, "Julián Rivas", "Cancún", supplier_name="Mayoreo Sol", price="50000")   # the same client, destination, departure, supplier and price as the draft below
    a_draft(world, local(1, 15, 0), full=True)
    assert notify.generate_draft_notices(world.conn, now_utc=utc_of(local(2, 6, 0))) == 0 and draft_notices(world) == []   # (the drafts of things not registered keep their notice: the parametrized test above)


def test_the_draft_notice_is_for_nine_for_the_owner_and_never_made_twice(world):
    a_draft(world, local(1, 15, 0))
    assert notify.generate_draft_notices(world.conn, now_utc=utc_of(local(2, 6, 0))) == 1 and notify.generate_draft_notices(world.conn, now_utc=utc_of(local(2, 7, 0))) == 0
    assert draft_notices(world) == [(world.person, 1, "pending", local(2, 9, 0))]


def test_a_draft_that_is_touched_starts_counting_again(world):
    draft = a_draft(world, local(1, 15, 0))
    notify.generate_draft_notices(world.conn, now_utc=utc_of(local(2, 6, 0)))
    world.conn.execute("UPDATE drafts SET updated_at = %s, expires_at = %s WHERE id = %s", (utc_of(local(3, 10, 0)), utc_of(local(10, 10, 0)), draft))   # the person worked on it on the 3rd
    world.conn.commit()
    notify.generate_draft_notices(world.conn, now_utc=utc_of(local(4, 6, 0)))                                                                   # one day of silence again, not three
    assert [stage for _, stage, *_ in draft_notices(world)] == [1, 1]


def test_a_confirmed_a_discarded_and_an_expired_draft_get_no_notice_and_neither_does_one_that_ends_before_the_notice(world):
    for status in ("confirmed", "discarded", "expired"):
        draft = a_draft(world, local(1, 15, 0))
        world.conn.execute("UPDATE drafts SET status = %s WHERE id = %s", (status, draft))
    ending = a_draft(world, local(1, 15, 0))
    world.conn.execute("UPDATE drafts SET expires_at = %s WHERE id = %s", (utc_of(local(2, 8, 0)), ending))
    world.conn.commit()
    notify.generate_draft_notices(world.conn, now_utc=utc_of(local(2, 6, 0)))
    assert draft_notices(world) == []


def test_a_draft_notice_is_sent_at_nine_with_what_it_is_and_what_it_lacks_and_not_before(world):
    a_draft(world, local(1, 15, 0))
    assert notify.tick(world.conn, now_utc=utc_of(local(2, 8, 30))) == 0 and outbox(world.conn, world.tenant) == []
    assert notify.tick(world.conn, now_utc=utc_of(local(2, 9, 1))) == 1
    [(kind, template, variables, _, _)] = outbox(world.conn, world.tenant)
    notice_id = world.conn.execute("SELECT id FROM notifications WHERE tenant_id = %s", (world.tenant,)).fetchone()[0]
    assert (kind, template) == ("template", "borrador_pendiente_v2") and variables == {"1": "la cotización de Julián Rivas", "2": "salida, regreso, precio", "3": str(notice_id)}


def test_the_warning_of_the_sixth_day_has_its_own_template_and_says_nothing_is_lacking(world):
    a_draft(world, local(1, 15, 0))
    assert notify.tick(world.conn, now_utc=utc_of(local(7, 9, 1))) == 1
    [(kind, template, variables, _, _)] = outbox(world.conn, world.tenant)
    notice_id = world.conn.execute("SELECT id FROM notifications WHERE tenant_id = %s", (world.tenant,)).fetchone()[0]
    assert (kind, template) == ("template", "borrador_por_descartar_v1") and variables == {"1": "la cotización de Julián Rivas", "2": str(notice_id)}


def test_a_sale_draft_is_called_a_sale_and_a_complete_one_only_lacks_its_confirmation(world):
    a_draft(world, local(1, 15, 0), kind="sale")
    a_draft(world, local(1, 15, 0), full=True)
    notify.tick(world.conn, now_utc=utc_of(local(2, 9, 1)))
    rows = sorted((variables["1"], variables["2"]) for _, _, variables, _, _ in outbox(world.conn, world.tenant))
    assert rows[0] == ("la cotización de Julián Rivas", "confirmarla") and rows[1][0] == "la venta de Julián Rivas" and "salida" in rows[1][1]


def test_a_draft_notice_is_checked_again_when_sent_closed_or_touched_since_is_not_asked_about(world):
    closed = a_draft(world, local(1, 15, 0))
    touched = a_draft(world, local(1, 15, 0))
    notify.generate_draft_notices(world.conn, now_utc=utc_of(local(2, 6, 0)))
    world.conn.execute("UPDATE drafts SET status = 'discarded' WHERE id = %s", (closed,))
    world.conn.execute("UPDATE drafts SET updated_at = %s WHERE id = %s", (utc_of(local(2, 8, 0)), touched))
    world.conn.commit()
    assert notify.tick(world.conn, now_utc=utc_of(local(2, 9, 1))) == 0 and outbox(world.conn, world.tenant) == []
    assert [status for _, _, status, _ in draft_notices(world)] == ["dismissed", "dismissed"]


def test_the_days_of_silence_are_counted_in_the_franchises_own_zone(world):
    world.conn.execute("UPDATE tenants SET zona_horaria = 'America/Tijuana' WHERE id = %s", (world.tenant,))
    world.conn.commit()
    a_draft(world, datetime(2026, 10, 1, 23, 0))                                                    # 23:00 of the 1st in Tijuana (06:00 UTC of the 2nd)
    world.conn.execute("UPDATE drafts SET updated_at = %s WHERE tenant_id = %s", (datetime(2026, 10, 2, 6, 0, tzinfo=timezone.utc), world.tenant))
    world.conn.commit()
    notify.generate_draft_notices(world.conn, now_utc=datetime(2026, 10, 3, 5, 0, tzinfo=timezone.utc))   # 22:00 of the 2nd in Tijuana: one day after the 1st
    assert [stage for _, stage, *_ in draft_notices(world)] == [1]


# ---- the provider and the configuration ----

class FakeClient:
    def __init__(self):
        self.calls = []
        self.messages = SimpleNamespace(create=self._create)

    def _create(self, **kw):
        self.calls.append(kw)
        return SimpleNamespace(sid="SM1")


def test_the_provider_sends_a_template_with_its_content_sid_and_variables_and_refuses_one_it_was_not_given():
    client = FakeClient()
    provider = outbound.TwilioSendProvider("AC", "tok", "+14155238886", client=client, template_sids={"recordatorio_v1": "HX" + "a" * 32})
    sid = provider.send({"type": "template", "destination": "5215512345678", "body": {"template": "recordatorio_v1"}, "template": "recordatorio_v1", "variables": {"1": "cobrar", "2": "ninguna", "3": "7"}})
    [call] = client.calls
    assert sid == "SM1" and call["content_sid"] == "HX" + "a" * 32 and call["to"] == "whatsapp:+5215512345678" and json.loads(call["content_variables"]) == {"1": "cobrar", "2": "ninguna", "3": "7"}
    with pytest.raises(RuntimeError, match="not in TWILIO_TEMPLATE_SIDS"):
        provider.send({"type": "template", "destination": "5215512345678", "body": {}, "template": "pago_vencido_v1", "variables": {}})
    assert len(client.calls) == 1                                                                              # nothing was sent for the one that is not configured


def test_the_template_sids_are_parsed_strictly_and_empty_means_nothing_bot_initiated_is_sent():
    assert twilio_content.parse_template_sids(None) == {} and twilio_content.parse_template_sids(" ") == {}
    good = {"recordatorio_v1": "HX" + "b" * 32}
    assert twilio_content.parse_template_sids(json.dumps(good)) == good
    for bad in ("not json", json.dumps({"otro": "HX" + "b" * 32}), json.dumps({"recordatorio_v1": "nope"}), json.dumps(["recordatorio_v1"])):
        with pytest.raises(RuntimeError):
            twilio_content.parse_template_sids(bad)


# ---- inside the person's 24-hour window (decision 6 of document 17, revised 2026-10-04; AVI-10) ----

_window_sids = __import__("itertools").count(1)
ALLOWED_ACTIONS = {"done", "postpone", "log_payment", "cancel_sale", "understood", "still_interested", "accepted", "fell_through", "close_quote", "keep_open", "resume", "discard"}   # `shortcuts.py`


def wrote(world, hours_before):
    """The person wrote to the bot `hours_before` hours before the moment of the ticks of these tests (2 October, 9:02 in Mexico City)."""
    from staff_bot_v2 import inbound
    sid = f"window-{next(_window_sids)}-{world.person}"
    inbound.receive_message(world.conn, world.tenant, world.person, sid, "hola")
    world.conn.execute("UPDATE inbox SET created_at = %s WHERE tenant_id = %s AND vendedor_id = %s", (utc_of(local(2, 9, 2)) - timedelta(hours=hours_before), world.tenant, world.person))
    world.conn.commit()


def sent_body(world):
    with world.conn.cursor() as cur:
        cur.execute("SELECT type, body, template, variables FROM outbox WHERE tenant_id = %s ORDER BY id", (world.tenant,))
        return cur.fetchall()


def test_a_marketing_notice_inside_the_window_goes_as_a_normal_message_with_the_same_buttons_and_keeps_its_template_for_the_record(world):
    row = remind(world, "cobrarle a Javier", local(2, 9, 0))
    wrote(world, hours_before=2)
    assert notify.tick(world.conn, now_utc=utc_of(local(2, 9, 2))) == 1
    [(kind, body, template, variables)] = sent_body(world)
    assert kind == "buttons" and template == "recordatorio_v1" and variables == {"1": "cobrarle a Javier", "2": "ninguna", "3": str(row.id)}
    assert body["body"] == "Recordatorio de Voyage: cobrarle a Javier. Venta relacionada: ninguna. ¿Ya lo hiciste o lo pospones?"
    assert body["buttons"] == [{"id": f"notice:{row.id}:done", "label": "Hecho"}, {"id": f"notice:{row.id}:postpone", "label": "Posponer"}]
    assert get_reminder(world.conn, world.tenant, world.person, row.id).status == "sent"          # the same transaction as always: marked sent with the message written


@pytest.mark.parametrize("hours_before, goes_as", [(2, "buttons"), (22.5, "buttons"), (23.5, "template"), (25, "template"), (None, "template")])
def test_the_window_is_the_last_message_of_the_person_less_one_hour_of_margin_and_with_none_it_is_a_template(world, hours_before, goes_as):
    remind(world, "cobrarle a Javier", local(2, 9, 0))
    if hours_before is not None:
        wrote(world, hours_before)
    notify.tick(world.conn, now_utc=utc_of(local(2, 9, 2)))
    assert [row[0] for row in sent_body(world)] == [goes_as]


def test_the_window_of_ANOTHER_person_does_not_open_this_ones(world):
    other = make_salesperson(world.conn, world.tenant)
    remind(world, "cobrarle a Javier", local(2, 9, 0))
    world.person, mine = other, world.person
    wrote(world, hours_before=1)
    world.person = mine
    notify.tick(world.conn, now_utc=utc_of(local(2, 9, 2)))
    assert [row[0] for row in sent_body(world)] == ["template"]


def test_a_utility_notice_stays_a_template_inside_the_window_it_is_free_there_either_way(world):
    a_sale(world, date(2026, 10, 5), price="48000")                      # a payment due soon: `pago_por_vencer_v1`
    wrote(world, hours_before=2)
    notify.tick(world.conn, now_utc=utc_of(local(2, 9, 2)))
    assert {(kind, template) for kind, _, template, _ in sent_body(world)} == {("template", "pago_por_vencer_v1")}


@pytest.mark.parametrize("template, variables, text", [
    ("recordatorio_v1", {"1": "cobrarle a Javier", "2": "Julián a Cancún", "3": "9"}, "Recordatorio de Voyage: cobrarle a Javier. Venta relacionada: Julián a Cancún. ¿Ya lo hiciste o lo pospones?"),
    ("seguimiento_cotizacion_v1", {"1": "Julián Rivas", "2": "Cancún", "3": "3", "4": "9"}, "Aviso de Voyage: la cotización de Julián Rivas a Cancún lleva 3 días sin respuesta. Dime cómo va para actualizar su estado."),
    ("cierre_cotizacion_v1", {"1": "Julián Rivas", "2": "Cancún", "3": "12", "4": "9"}, "Aviso de Voyage: la cotización de Julián Rivas a Cancún lleva 12 días sin respuesta y ya te avisé tres veces. ¿La cierro como perdida?"),
    ("borrador_pendiente_v2", {"1": "la cotización de Julián Rivas", "2": "salida, regreso", "3": "9"}, "Aviso de Voyage: tienes sin terminar la cotización de Julián Rivas y le falta salida, regreso. ¿Quieres retomarla o descartarla?"),
    ("borrador_por_descartar_v1", {"1": "la venta de Ana Duarte", "2": "9"}, "Aviso de Voyage: la venta de Ana Duarte lleva varios días sin terminar y se descartará en un día si no la retomas. ¿Quieres retomarla o descartarla ya?"),
])
def test_each_text_is_the_body_of_its_template_filled_and_its_buttons_are_routable_and_fit_whatsapp(template, variables, text):
    message = notify.free_text_message(template, variables, 9)
    assert message["body"] == text and message["type"] == "buttons" and 1 <= len(message["buttons"]) <= 3
    for button in message["buttons"]:
        _, number, action = button["id"].split(":")
        assert number == "9" and action in ALLOWED_ACTIONS and len(button["label"]) <= 20          # a title of 20 characters is WhatsApp's limit (document 28)


def test_a_template_that_is_not_in_the_list_has_no_free_text_version():
    assert notify.free_text_message("pago_por_vencer_v1", {"1": "a", "2": "b", "3": "c", "4": "d", "5": "9"}, 9) is None and set(notify.FREE_TEXT_IN_WINDOW) <= set(notify.TEMPLATE_OF.values()) | {notify.ASK_TEMPLATE, notify.DRAFT_WARN_TEMPLATE}


def test_a_quote_dated_only_by_its_month_is_followed_up_from_the_day_it_was_registered_not_from_the_first_of_the_month(world):
    """REG-21 (2026-10-06): the day of a quote is asked and at least the month is required, so a quote may be dated «october» = the first of it. Counting from there would send the notice on the 4th for a quote registered on
    the 3rd. A quote whose date is a real day is counted from it, as always."""
    exact = a_quote(world, date(2026, 10, 1), client="Ana Duarte")
    by_month = a_quote(world, date(2026, 10, 1), client="Luis Soto")
    world.conn.execute("UPDATE operations SET sale_date_precision = 'month', created_at = %s WHERE id = %s", (utc_of(local(3, 8, 0)), by_month))   # said «octubre», registered on the 3rd
    world.conn.commit()
    assert generate_on(world, 4) == 1 and {row[0] for row in followups(world)} == {world.person}         # only the exact one is due on the 4th
    with world.conn.cursor() as cur:
        cur.execute("SELECT operation_id FROM notifications WHERE tenant_id = %s AND type = 'quote_followup'", (world.tenant,))
        assert [r[0] for r in cur.fetchall()] == [exact]
    assert generate_on(world, 6) == 1 and len(followups(world)) == 2                                      # the by-month one is due three days after its registration
