# -*- coding: utf-8 -*-
"""The reminders subgraph (document 11, request 10): the reading's checks, the data layer and whole conversations with a fake model and a fake Duckling.

In these conversations "now" is Tuesday 2026-09-29 06:00 in Mexico City (the message arrives at 12:00 UTC), so tomorrow is Wednesday the 30th and the next Friday is October 2nd."""
from __future__ import annotations

from datetime import datetime

import pytest

from staff_bot_v2 import reminder_flow
from staff_bot_v2.contracts import AnswersPending as AP
from staff_bot_v2.nodes.classify_request import ClassifyRequestOutput
from staff_bot_v2.nodes.duckling import Reading
from staff_bot_v2.nodes.interpret_reminder import ReminderIntent, ReminderReading, check_reading, merge
from staff_bot_v2.nodes.reminder_tools import ReminderConflict, change_text, close_reminder, create_reminder, get_reminder, list_reminders, reschedule
from staff_bot_v2.tests._factories import make_salesperson, make_tenant
from staff_bot_v2.tests.test_register_flow import conn, proposal_button  # noqa: F401
from staff_bot_v2.tests.test_turn import TWICE, link_secret, scene  # noqa: F401

FRIDAY = datetime(2026, 10, 2, 9, 0)
ZONE = "America/Mexico_City"


def reading(proposed_when=None, time_only=False, **kw) -> ReminderReading:
    """A model's answer: `proposed_when` ("YYYY-MM-DDTHH:MM") is split into the day and the time the schema asks for; `time_only` leaves the day empty, as the model does for a time alone."""
    day, clock = (proposed_when.split("T") if proposed_when and "T" in proposed_when else (proposed_when, None))
    base = dict(action="create", text=None, literal_when=None, day=None if time_only else day, time=clock, operation_ref=None, which=None)
    return ReminderReading(**{**base, **kw})


def route10(reference=None):
    return ClassifyRequestOutput(answers_pending=AP.NOT_APPLICABLE, requests=[10], special=None, operation_reference=reference)


def answers():
    return ClassifyRequestOutput(answers_pending=AP.YES, requests=[], special=None, operation_reference=None)


def text_of(sent):
    return " / ".join(body.get("body", "") for _, body in sent)


@pytest.fixture
def duck(monkeypatch):
    """A fake Duckling: what it reads for each literal; a literal it does not know is "no time"; `None` for the whole service means it is down."""
    table: dict = {}

    def fake(literal, now, tz_name, **_):
        return table.get(literal, []) if table.get("__down__") is None else None
    monkeypatch.setattr(reminder_flow, "parse_times", fake)
    return table


def rows_of(scene, person=None):
    return scene.rows("SELECT text, expires_local, status FROM notifications WHERE tenant_id = %s AND vendedor_id = " + str(int(person or scene.person)) + " ORDER BY id")


def set_reminder(scene, duck, text="cobrarle a Javier", when=FRIDAY, literal="el viernes"):
    """A confirmed reminder for the scene's person, through the real conversation."""
    duck[literal] = [Reading(datetime(when.year, when.month, when.day, 0, 0), "day")]
    scene.model.will(route10(), reading(text=text, literal_when=literal, proposed_when=when.isoformat(timespec="minutes")))
    sent = scene.say(f"recuérdame {literal} {text}")
    scene.say(button=proposal_button(sent, "ok"))


# ---- check_reading: the model proposes, the code decides ----

def test_the_words_of_the_when_the_sale_and_which_must_be_in_the_message_or_they_are_thrown_away():
    said = "recuérdame el viernes cobrarle a Javier"
    got = check_reading(reading(text="cobrarle a Javier", literal_when="el viernes", proposed_when="2026-10-02T09:00", operation_ref="Javier"), said)
    assert got.literal_when == "el viernes" and got.proposed == FRIDAY and got.operation_ref == "Javier"
    made_up = check_reading(reading(text="cobrar", literal_when="el lunes", proposed_when="2026-10-05T09:00", operation_ref="Marisol"), said)
    assert made_up.literal_when is None and made_up.proposed is None and made_up.operation_ref is None            # a date with no words behind it is not kept
    assert check_reading(reading(action="remove", which="el de Javier"), "quita el de Javier").which == "el de Javier"
    assert check_reading(reading(action="remove", which="el de Ana"), "quita el de Javier").which is None


def test_what_belongs_to_another_action_is_dropped_and_the_text_is_kept_short():
    assert check_reading(reading(action="view", text="algo", literal_when="mañana"), "qué recordatorios tengo mañana").text is None
    assert len(check_reading(reading(text="x" * 500), "recuérdame x").text) == 200
    assert check_reading(reading(text="   "), "recuérdame").text is None
    assert check_reading(reading(day="mañana", time="cinco", literal_when="mañana"), "recuérdame mañana").proposed is None        # not a date


def test_an_answer_fills_the_slots_over_what_was_read_and_the_path_stays():
    prior = ReminderIntent("create", "cobrarle a Javier", None, None, "Javier")
    got = merge(prior, ReminderIntent("view", None, "el viernes", FRIDAY))
    assert got.action == "create" and got.text == "cobrarle a Javier" and got.proposed == FRIDAY and got.literal_when == "el viernes" and got.operation_ref == "Javier"
    assert merge(got, ReminderIntent("create", "llamarle", None, None)).proposed == FRIDAY                 # a text only keeps the moment


def test_a_time_alone_keeps_the_day_the_reminder_had_and_only_counts_with_words_behind_it():
    prior = ReminderIntent("create", "cobrar", "el viernes", FRIDAY, None)
    got = merge(prior, check_reading(reading(literal_when="a las 10", proposed_when="2026-09-29T10:00", time_only=True), "a las 10"))
    assert got.proposed == datetime(2026, 10, 2, 10, 0) and got.time_only and got.literal_when == "a las 10"      # the model gave a time and no day: the day is the reminder's
    assert check_reading(reading(proposed_when="2026-09-29T10:00", time_only=True), "algo").at is None                 # no words behind it, nothing is kept
    assert not merge(prior, check_reading(reading(literal_when="el lunes a las 10", proposed_when="2026-10-05T10:00"), "el lunes a las 10")).time_only
    assert check_reading(reading(literal_when="el lunes", day="2026-10-05"), "el lunes").proposed == datetime(2026, 10, 5, 9, 0)   # a day with no time is nine in the morning


# ---- the data layer ----

def test_a_reminder_is_stored_in_utc_and_in_local_time_with_its_zone_and_the_same_key_twice_is_the_same_reminder(conn):
    tenant = make_tenant(conn)
    me = make_salesperson(conn, tenant)
    first, existed = create_reminder(conn, tenant, me, "cobrarle a Javier", FRIDAY, ZONE, idempotency_key="proposal:1")
    again, existed_again = create_reminder(conn, tenant, me, "otra cosa", FRIDAY, ZONE, idempotency_key="proposal:1")
    assert not existed and existed_again and first.id == again.id and first.when == FRIDAY and first.timezone == ZONE
    with conn.cursor() as cur:
        cur.execute("SELECT expires_at AT TIME ZONE 'UTC', status, type FROM notifications WHERE id = %s", (first.id,))
        utc, status, kind = cur.fetchone()
    assert utc == datetime(2026, 10, 2, 15, 0) and status == "pending" and kind == "requested_reminder"          # 9:00 in Mexico City is 15:00 UTC


def test_a_reminder_is_the_persons_own_and_another_person_or_franchise_never_sees_it(conn):
    tenant, other = make_tenant(conn), make_tenant(conn)
    me, colleague = make_salesperson(conn, tenant), make_salesperson(conn, tenant)
    mine, _ = create_reminder(conn, tenant, me, "mío", FRIDAY, ZONE)
    assert [r.text for r in list_reminders(conn, tenant, me)[0]] == ["mío"]
    assert list_reminders(conn, tenant, colleague) == ([], 0) and list_reminders(conn, other, me) == ([], 0)
    assert get_reminder(conn, tenant, colleague, mine.id) is None and get_reminder(conn, other, me, mine.id) is None
    with pytest.raises(ReminderConflict):
        close_reminder(conn, tenant, colleague, mine.id, "dismissed")
    assert get_reminder(conn, tenant, me, mine.id) is not None


def test_postponing_puts_a_sent_reminder_back_to_pending_and_a_done_one_cannot_be_touched(conn):
    tenant = make_tenant(conn)
    me = make_salesperson(conn, tenant)
    row, _ = create_reminder(conn, tenant, me, "cobrar", FRIDAY, ZONE)
    with conn.cursor() as cur:
        cur.execute("UPDATE notifications SET status = 'sent', sent_at = now() WHERE id = %s", (row.id,))
    conn.commit()
    assert get_reminder(conn, tenant, me, row.id).status == "sent" and list_reminders(conn, tenant, me)[0] == []   # sent: not "next", but alive
    reschedule(conn, tenant, me, row.id, datetime(2026, 10, 5, 9, 0))
    assert get_reminder(conn, tenant, me, row.id).status == "pending" and [r.id for r in list_reminders(conn, tenant, me)[0]] == [row.id]
    assert change_text(conn, tenant, me, row.id, "cobrar el resto") == "cobrar"
    close_reminder(conn, tenant, me, row.id, "done")
    with pytest.raises(ReminderConflict):
        reschedule(conn, tenant, me, row.id, FRIDAY)
    with conn.cursor() as cur:
        cur.execute("SELECT action FROM history WHERE entity = 'notification' AND entity_id = %s ORDER BY id", (row.id,))
        assert [a for (a,) in cur.fetchall()] == ["reminder_created", "reminder_postponed", "reminder_text_changed", "reminder_done"]


# ---- creating ----

def test_a_reminder_always_confirms_how_the_when_was_understood_and_is_written_only_on_the_tap(scene, duck):
    duck["el viernes"] = [Reading(datetime(2026, 10, 2, 0, 0), "day")]
    scene.model.will(route10(), reading(text="cobrarle a Javier", literal_when="el viernes", proposed_when="2026-10-02T09:00"))
    sent = scene.say("recuérdame el viernes cobrarle a Javier")
    shown = text_of(sent)
    assert "Esto entendí del recordatorio:" in shown and "Qué: cobrarle a Javier" in shown and "Cuándo: vie 2 oct 2026, 9:00" in shown and "¿Lo programo así?" in shown
    assert rows_of(scene) == []                                                                              # nothing is written until the tap
    done = text_of(scene.say(button=proposal_button(sent, "ok")))
    assert done == "Listo, te recuerdo cobrarle a Javier el vie 2 oct 2026, 9:00." and rows_of(scene) == [("cobrarle a Javier", datetime(2026, 10, 2, 9, 0), "pending")]


def test_the_second_tap_does_not_duplicate_the_reminder(scene, duck):
    duck["mañana"] = [Reading(datetime(2026, 9, 30, 0, 0), "day")]
    scene.model.will(route10(), reading(text="llamar a Ana", literal_when="mañana", proposed_when="2026-09-30T09:00"))
    sent = scene.say("recuérdame mañana llamar a Ana")
    scene.say(button=proposal_button(sent, "ok"))
    assert "ya estaba programado" in text_of(scene.say(button=proposal_button(sent, "ok"))) and len(rows_of(scene)) == 1


def test_a_time_said_by_the_person_is_kept_and_a_day_alone_gets_nine(scene, duck):
    duck["el viernes a las 10"] = [Reading(datetime(2026, 10, 2, 10, 0), "hour")]
    scene.model.will(route10(), reading(text="la junta", literal_when="el viernes a las 10", proposed_when="2026-10-02T10:00"))
    assert "Cuándo: vie 2 oct 2026, 10:00" in text_of(scene.say("recuérdame el viernes a las 10 la junta"))


def test_the_two_dates_that_disagree_are_asked_with_duckling_first_and_the_choice_is_not_read_again(scene, duck):
    duck["el viernes"] = [Reading(datetime(2026, 10, 2, 0, 0), "day")]
    scene.model.will(route10(), reading(text="cobrar", literal_when="el viernes", proposed_when="2026-10-09T09:00"))
    asked = scene.say("recuérdame el viernes cobrar")
    assert "Entendí dos fechas distintas" in text_of(asked) and [b["label"] for b in asked[-1][1]["buttons"]] == ["vie 2 oct 2026, 9:00", "vie 9 oct 2026, 9:00"]
    calls = scene.model.calls
    sent = scene.say(button=next(b["id"] for b in asked[-1][1]["buttons"] if "9 oct" in b["label"]))
    assert "Cuándo: vie 9 oct 2026, 9:00" in text_of(sent) and scene.model.calls == calls


def test_a_date_that_already_passed_is_asked_and_the_answer_is_read_alone_and_keeps_the_text(scene, duck):
    duck["ayer"] = [Reading(datetime(2026, 9, 28, 0, 0), "day")]
    scene.model.will(route10(), reading(text="cobrar a Javier", literal_when="ayer", proposed_when="2026-09-28T09:00"))
    assert "ya pasó" in text_of(scene.say("recuérdame ayer cobrar a Javier"))
    duck["mañana"] = [Reading(datetime(2026, 9, 30, 0, 0), "day")]
    scene.model.will(answers(), reading(action="view", literal_when="mañana", proposed_when="2026-09-30T09:00"))      # read as another action: the path is the question's
    sent = scene.say("mañana")
    assert "Qué: cobrar a Javier" in text_of(sent) and "Cuándo: mié 30 sep 2026, 9:00" in text_of(sent)
    assert "Mensaje" not in scene.model.shown[-1] and 'Message: "mañana"' in scene.model.shown[-1] and "cobrar a Javier" not in scene.model.shown[-1]


def test_a_time_at_night_is_moved_to_the_morning_and_the_summary_says_so_before_the_yes(scene, duck):
    duck["mañana a las 11 de la noche"] = [Reading(datetime(2026, 9, 30, 23, 0), "hour")]
    scene.model.will(route10(), reading(text="revisar el pago", literal_when="mañana a las 11 de la noche", proposed_when="2026-09-30T23:00"))
    sent = scene.say("recuérdame mañana a las 11 de la noche revisar el pago")
    assert "Pediste las 23:00; no aviso de noche, te aviso a las 8:00" in text_of(sent) and "Cuándo: jue 1 oct 2026, 8:00" in text_of(sent)
    assert "lo moví a la mañana" in text_of(scene.say(button=proposal_button(sent, "ok")))


def test_when_duckling_is_down_the_model_date_stands_and_the_confirmation_is_the_check(scene, duck):
    duck["__down__"] = True
    scene.model.will(route10(), reading(text="cobrar", literal_when="el viernes", proposed_when="2026-10-02T09:00"))
    assert "Cuándo: vie 2 oct 2026, 9:00" in text_of(scene.say("recuérdame el viernes cobrar"))


def test_with_no_when_it_asks_and_with_no_text_it_asks_and_each_answer_is_read_alone(scene, duck):
    scene.model.will(route10(), reading(text="cobrar a Javier"))
    assert "¿Para cuándo lo quieres?" in text_of(scene.say("recuérdame cobrar a Javier"))
    duck["el viernes"] = [Reading(datetime(2026, 10, 2, 0, 0), "day")]
    scene.model.will(answers(), reading(literal_when="el viernes", proposed_when="2026-10-02T09:00"))
    assert "Qué: cobrar a Javier" in text_of(scene.say("el viernes"))
    scene.model.will(route10(), reading(literal_when="mañana", proposed_when="2026-09-30T09:00"))
    duck["mañana"] = [Reading(datetime(2026, 9, 30, 0, 0), "day")]
    assert "¿Qué quieres que te recuerde?" in text_of(scene.say("recuérdame mañana"))
    scene.model.will(answers(), reading(text="llamar a Ana"))
    sent = scene.say("llamar a Ana")
    assert "Qué: llamar a Ana" in text_of(sent) and "Cuándo: mié 30 sep 2026, 9:00" in text_of(sent)


def test_corregir_asks_what_is_wrong_and_the_answer_changes_only_what_it_says(scene, duck):
    duck["el viernes"] = [Reading(datetime(2026, 10, 2, 0, 0), "day")]
    scene.model.will(route10(), reading(text="cobrar a Javier", literal_when="el viernes", proposed_when="2026-10-02T09:00"))
    sent = scene.say("recuérdame el viernes cobrar a Javier")
    asked = scene.say(button=proposal_button(sent, "fix"))
    assert "¿Qué quieres corregir?" in text_of(asked) and "«el viernes a las 10»" in text_of(asked) and rows_of(scene) == []
    duck["a las 10"] = [Reading(datetime(2026, 9, 29, 10, 0), "hour")]                                       # Duckling alone: the next 10:00 is today's
    scene.model.will(answers(), reading(literal_when="a las 10", proposed_when="2026-10-02T10:00", time_only=True))   # the model keeps the reminder's Friday: a time alone
    again = scene.say("a las 10")
    assert "Entendí dos fechas" not in text_of(again) and "Qué: cobrar a Javier" in text_of(again) and "Cuándo: vie 2 oct 2026, 10:00" in text_of(again)
    assert "The reminder is currently set for viernes 2026-10-02 09:00" in scene.model.shown[-1]               # the model was told the day the reminder has
    scene.say(button=proposal_button(again, "fix"))
    scene.model.will(answers(), reading(text="cobrarle el saldo a Javier"))
    third = scene.say("mejor que diga cobrarle el saldo a Javier")
    assert "Qué: cobrarle el saldo a Javier" in text_of(third) and "Cuándo: vie 2 oct 2026, 10:00" in text_of(third)


def test_descartar_writes_nothing(scene, duck):
    duck["mañana"] = [Reading(datetime(2026, 9, 30, 0, 0), "day")]
    scene.model.will(route10(), reading(text="llamar a Ana", literal_when="mañana", proposed_when="2026-09-30T09:00"))
    sent = scene.say("recuérdame mañana llamar a Ana")
    assert "descart" in text_of(scene.say(button=proposal_button(sent, "no"))).lower() and rows_of(scene) == []


def test_a_sale_is_linked_only_if_exactly_one_matches_and_the_summary_says_which_or_that_none(scene, duck):
    scene.operation("Javier Mora Díaz", "Cancún")
    duck["mañana"] = [Reading(datetime(2026, 9, 30, 0, 0), "day")]
    scene.model.will(route10("Javier"), reading(text="cobrar", literal_when="mañana", proposed_when="2026-09-30T09:00"))
    assert "Venta: Javier Mora Díaz a Cancún" in text_of(scene.say("recuérdame mañana cobrar a Javier"))
    scene.model.will(route10(), reading(text="cobrar", literal_when="mañana", proposed_when="2026-09-30T09:00", operation_ref="Marisol"))
    assert "Venta: ninguna (no encontré una sola que se parezca a «Marisol»)" in text_of(scene.say("recuérdame mañana cobrar a Marisol"))


# ---- viewing, changing, postponing, removing ----

def test_view_lists_the_persons_next_reminders_soonest_first_and_says_when_there_are_none(scene, duck):
    scene.model.will(route10(), reading(action="view"))
    assert "No tienes recordatorios pendientes." in text_of(scene.say("qué recordatorios tengo"))
    set_reminder(scene, duck, "llamar a Ana", datetime(2026, 10, 5, 9, 0), "el lunes")
    set_reminder(scene, duck, "cobrar a Javier", FRIDAY, "el viernes")
    scene.model.will(route10(), reading(action="view"))
    said = text_of(scene.say("qué recordatorios tengo"))
    assert "Tienes 2 recordatorios pendientes:" in said and said.index("cobrar a Javier") < said.index("llamar a Ana")


def test_remove_finds_the_reminder_by_its_words_or_its_place_and_asks_when_it_cannot_tell(scene, duck):
    set_reminder(scene, duck, "llamar a Ana", datetime(2026, 10, 5, 9, 0), "el lunes")
    set_reminder(scene, duck, "cobrar a Javier", FRIDAY, "el viernes")
    scene.model.will(route10(), reading(action="remove", which="el de Javier"))
    assert text_of(scene.say("quita el de Javier")) == "Quité el recordatorio de cobrar a Javier."
    assert [r[2] for r in rows_of(scene)] == ["pending", "dismissed"][::-1] or {r[2] for r in rows_of(scene)} == {"pending", "dismissed"}
    set_reminder(scene, duck, "revisar boletos", datetime(2026, 10, 6, 9, 0), "el martes")
    scene.model.will(route10(), reading(action="remove"))
    asked = scene.say("quita un recordatorio")
    assert "¿De cuál recordatorio hablas?" in text_of(asked) and len(asked[-1][1]["buttons"]) == 2
    done = text_of(scene.say(button=next(b["id"] for b in asked[-1][1]["buttons"] if "llamar" in b["label"])))
    assert done == "Quité el recordatorio de llamar a Ana."


def test_remove_by_position_and_the_only_reminder_needs_no_words(scene, duck):
    set_reminder(scene, duck, "llamar a Ana", datetime(2026, 10, 5, 9, 0), "el lunes")
    set_reminder(scene, duck, "cobrar a Javier", FRIDAY, "el viernes")
    scene.model.will(route10(), reading(action="remove", which="el primero"))
    assert "Quité el recordatorio de cobrar a Javier." in text_of(scene.say("quita el primero"))              # the first in the list is the soonest
    scene.model.will(route10(), reading(action="remove"))
    assert "Quité el recordatorio de llamar a Ana." in text_of(scene.say("quítalo"))                         # the only one left


def test_postpone_with_a_when_moves_it_and_without_one_offers_three_taps(scene, duck):
    set_reminder(scene, duck, "cobrar a Javier", FRIDAY, "el viernes")
    duck["el lunes"] = [Reading(datetime(2026, 10, 5, 0, 0), "day")]
    scene.model.will(route10(), reading(action="postpone", literal_when="el lunes", proposed_when="2026-10-05T09:00"))
    assert text_of(scene.say("pospón el de Javier para el lunes")) == "Pospuse el recordatorio de cobrar a Javier para el lun 5 oct 2026, 9:00."
    assert rows_of(scene)[0][1] == datetime(2026, 10, 5, 9, 0)
    scene.model.will(route10(), reading(action="postpone"))
    asked = scene.say("pospónlo")
    assert [b["label"] for b in asked[-1][1]["buttons"]] == ["1 hora después", "Al día siguiente", "3 días después"]
    said = text_of(scene.say(button=next(b["id"] for b in asked[-1][1]["buttons"] if b["label"] == "Al día siguiente")))
    assert "para el mar 6 oct 2026, 9:00" in said and rows_of(scene)[0][1] == datetime(2026, 10, 6, 9, 0)      # the day after ITS moment (Monday 5th), not after today


def test_changing_what_it_says_keeps_its_moment_and_changing_nothing_asks_what(scene, duck):
    set_reminder(scene, duck, "cobrar a Javier", FRIDAY, "el viernes")
    scene.model.will(route10(), reading(action="change", text="cobrarle el saldo a Javier"))
    assert "Cambié el recordatorio: cobrarle el saldo a Javier, el vie 2 oct 2026, 9:00." in text_of(scene.say("cambia el recordatorio: cobrarle el saldo a Javier"))
    scene.model.will(route10(), reading(action="change"))
    asked = scene.say("cambia el recordatorio")
    assert "¿Qué cambio?" in text_of(asked) and [b["label"] for b in asked[-1][1]["buttons"]] == ["Lo que dice", "Cuándo"]


def test_naming_the_field_leads_to_asking_its_value_and_that_answer_is_read_alone_never_the_same_question_again(scene, duck):
    set_reminder(scene, duck, "cobrar a Javier", FRIDAY, "el viernes")
    scene.model.will(route10(), reading(action="change"))
    asked = scene.say("cambia el primero")
    when = scene.say(button=next(b["id"] for b in asked[-1][1]["buttons"] if b["label"] == "Cuándo"))
    assert "¿Para cuándo lo quieres?" in text_of(when) and "¿Qué cambio?" not in text_of(when)
    duck["el lunes"] = [Reading(datetime(2026, 10, 5, 0, 0), "day")]
    scene.model.will(answers(), reading(literal_when="el lunes", proposed_when="2026-10-05T09:00"))
    assert "Cambié el recordatorio: cobrar a Javier, el lun 5 oct 2026, 9:00." in text_of(scene.say("el lunes"))
    scene.model.will(route10(), reading(action="change"))
    asked = scene.say("cambia el recordatorio")
    said = scene.say("lo que dice")                                                                         # typed: it matches the button without a model
    assert "¿Qué debe decir ahora?" in text_of(said)
    scene.model.will(answers(), reading(text="cobrarle el saldo a Javier"))
    assert "Cambié el recordatorio: cobrarle el saldo a Javier, el lun 5 oct 2026, 9:00." in text_of(scene.say("cobrarle el saldo a Javier"))


def test_the_buttons_of_a_notice_mark_it_done_or_offer_the_three_taps(scene, duck):
    set_reminder(scene, duck, "cobrar a Javier", FRIDAY, "el viernes")
    notice = scene.rows("SELECT id FROM notifications WHERE tenant_id = %s")[0][0]
    with scene.conn.cursor() as cur:
        cur.execute("UPDATE notifications SET status = 'sent', sent_at = now() WHERE id = %s", (notice,))
    scene.conn.commit()
    asked = scene.say(button=f"notice:{notice}:postpone")
    assert "¿Hasta cuándo pospongo «cobrar a Javier»?" in text_of(asked) and scene.model.calls == 2        # the buttons need no model (the two calls are the creation)
    scene.say(button=next(b["id"] for b in asked[-1][1]["buttons"] if b["label"] == "3 días después"))
    assert rows_of(scene)[0] == ("cobrar a Javier", datetime(2026, 10, 5, 9, 0), "pending")                       # three days after its own moment (Friday the 2nd)
    assert text_of(scene.say(button=f"notice:{notice}:done")) == "Listo, marqué como hecho: cobrar a Javier."
    assert rows_of(scene)[0][2] == "done" and "ya no existe" in text_of(scene.say(button=f"notice:{notice}:done"))


def test_the_postpone_question_shows_the_whole_text_of_a_long_reminder_never_cut_in_the_middle_of_a_word(scene, duck):
    """Gisela's chat, 2026-10-15: «¿Hasta cuándo pospongo «sobre la cotización de Valerie Bala y sobre las cortesías pa»?». A reminder is at most 200 characters and a question has room for 1024: nothing needed cutting."""
    long = "sobre la cotización de Valerie Bala y sobre las cortesías para Javier Duarte, que me pasen la lista completa de invitados antes del viernes"
    assert len(long) > 60
    set_reminder(scene, duck, long, FRIDAY, "el viernes")
    notice = scene.rows("SELECT id FROM notifications WHERE tenant_id = %s")[0][0]
    with scene.conn.cursor() as cur:
        cur.execute("UPDATE notifications SET status = 'sent', sent_at = now() WHERE id = %s", (notice,))
    scene.conn.commit()
    assert f"¿Hasta cuándo pospongo «{long}»?" in text_of(scene.say(button=f"notice:{notice}:postpone"))


def test_someone_elses_reminder_cannot_be_touched_by_a_button_or_by_words(scene, duck):
    colleague = make_salesperson(scene.conn, scene.tenant)
    theirs, _ = create_reminder(scene.conn, scene.tenant, colleague, "de otra persona", FRIDAY, ZONE)
    assert "ya no existe" in text_of(scene.say(button=f"notice:{theirs.id}:done"))
    scene.model.will(route10(), reading(action="remove", which="de otra persona"))
    assert "no tienes recordatorios pendientes" in text_of(scene.say("quita el de otra persona")).lower()
    assert get_reminder(scene.conn, scene.tenant, colleague, theirs.id) is not None


def test_a_message_that_is_not_about_reminders_says_what_can_be_done_and_a_failing_model_is_never_guessed(scene):
    scene.model.will(route10(), reading(action="unclear"))
    assert "Puedo apuntar uno, mostrarte los que tienes" in text_of(scene.say("hola recordatorios"))
    scene.model.will(route10(), *TWICE)
    assert "No estoy seguro de lo que necesitas" in text_of(scene.say("recuérdame algo"))


def test_a_pronoun_is_not_a_name_the_only_reminder_is_the_one_meant_but_a_name_that_matches_nothing_is_never_guessed(scene, duck):
    set_reminder(scene, duck, "cobrar a Javier", FRIDAY, "el viernes")
    scene.model.will(route10(), reading(action="remove", which="lo"))
    assert "Quité el recordatorio de cobrar a Javier." in text_of(scene.say("quítalo"))
    set_reminder(scene, duck, "llamar a Ana", datetime(2026, 10, 5, 9, 0), "el lunes")
    scene.model.will(route10(), reading(action="remove", which="el de Marisol"))
    asked = scene.say("quita el de Marisol")                                                                  # one reminder, but not the one named: asked, never removed
    assert "¿De cuál recordatorio hablas?" in text_of(asked) and [r[2] for r in rows_of(scene)][-1] == "pending"


# ---- the options count from the reminder's own moment; several sales are asked ----

def test_the_three_taps_count_from_the_reminders_moment_when_it_has_not_run_and_say_the_exact_moment(scene, duck):
    set_reminder(scene, duck, "cobrar a Javier", FRIDAY, "el viernes")                       # set for Friday 9:00; now is Tuesday 06:00
    scene.model.will(route10(), reading(action="postpone"))
    asked = scene.say("pospónlo")
    body = text_of(asked)
    assert "Está para el vie 2 oct 2026, 9:00." in body
    assert "1. 1 hora después — vie 2 oct 2026, 10:00" in body and "2. Al día siguiente — sáb 3 oct 2026, 9:00" in body and "3. 3 días después — lun 5 oct 2026, 9:00" in body


def test_the_three_taps_count_from_now_when_the_reminder_already_ran(scene):
    past, _ = create_reminder(scene.conn, scene.tenant, scene.person, "cobrar a Javier", datetime(2026, 9, 25, 9, 0), ZONE)
    with scene.conn.cursor() as cur:
        cur.execute("UPDATE notifications SET status = 'sent', sent_at = now() WHERE id = %s", (past.id,))
    scene.conn.commit()
    body = text_of(scene.say(button=f"notice:{past.id}:postpone"))                                       # now is Tuesday 29 Sep 06:00: an hour from NOW, not from last week
    assert "1. 1 hora después — mar 29 sep 2026, 7:00" in body and "2. Al día siguiente — mié 30 sep 2026, 9:00" in body and "3. 3 días después — vie 2 oct 2026, 9:00" in body


def test_several_sales_that_fit_the_words_are_asked_and_the_moment_already_settled_is_not_worked_out_again(scene, duck):
    scene.operation("Javier Mora Díaz", "Cancún")
    scene.operation("Javier Pérez Roa", "Japón")
    duck["mañana"] = [Reading(datetime(2026, 9, 30, 0, 0), "day")]
    scene.model.will(route10("Javier"), reading(text="cobrar", literal_when="mañana", proposed_when="2026-09-30T09:00"))
    asked = scene.say("recuérdame mañana cobrar a Javier")
    assert "Hay varias ventas que se parecen a «Javier». ¿De cuál es el recordatorio?" in text_of(asked) and "¿De quién es este archivo?" not in text_of(asked)
    assert [b["label"] for b in asked[-1][1]["buttons"]][-1] == "Ninguna venta" and len(asked[-1][1]["buttons"]) == 3
    duck.clear()                                                                                           # a second reading of the date would find nothing: it must not happen
    sent = scene.say(button=next(b["id"] for b in asked[-1][1]["buttons"] if "Mora" in b["label"]))
    assert "Venta: Javier Mora Díaz a Cancún" in text_of(sent) and "Cuándo: mié 30 sep 2026, 9:00" in text_of(sent)
    scene.say(button=proposal_button(sent, "ok"))
    assert scene.rows("SELECT operation_id FROM notifications WHERE tenant_id = %s")[0][0] is not None


def test_none_of_the_sales_is_a_valid_answer_and_the_summary_says_so(scene, duck):
    scene.operation("Javier Mora Díaz", "Cancún")
    scene.operation("Javier Pérez Roa", "Japón")
    duck["mañana"] = [Reading(datetime(2026, 9, 30, 0, 0), "day")]
    scene.model.will(route10("Javier"), reading(text="cobrar", literal_when="mañana", proposed_when="2026-09-30T09:00"))
    asked = scene.say("recuérdame mañana cobrar a Javier")
    sent = scene.say(button=next(b["id"] for b in asked[-1][1]["buttons"] if b["label"] == "Ninguna venta"))
    assert "Venta: ninguna" in text_of(sent) and "Cuándo: mié 30 sep 2026, 9:00" in text_of(sent)

