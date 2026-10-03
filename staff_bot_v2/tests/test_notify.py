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
from staff_bot_v2.tests.test_convert_quote import quote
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
