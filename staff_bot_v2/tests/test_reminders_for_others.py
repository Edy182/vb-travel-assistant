# -*- coding: utf-8 -*-
"""An OWNER sets a reminder for someone of their team (2026-10-12, Edgar; document 11, «a reminder for someone else»). The reading only says WHO the words name (`for_person`); the code decides the rest: only an owner, the person
is found in THIS franchise's active team, one match is taken, several are asked, none is said; the reminder is the recipient's (REC-05) with `created_by` the owner; the notice says who set it. The model is scripted here: these tests
prove the checks and the wiring, not what a model reads (that is measured with the real model)."""
from __future__ import annotations

from datetime import datetime

import pytest

from staff_bot_v2 import confirm, reminder_flow
from staff_bot_v2.nodes.duckling import Reading
from staff_bot_v2.nodes.interpret_reminder import ReminderIntent, ReminderReading, check_reading, merge
from staff_bot_v2.nodes.reminder_tools import ReminderConflict, create_reminder, team_matches
from staff_bot_v2.notify import reminder_message
from staff_bot_v2.tests._factories import make_salesperson, make_tenant
from staff_bot_v2.reminder_agent import PersonStep
from staff_bot_v2.nodes.choose_option import OptionChoice
from staff_bot_v2.tests.test_reminder_flow import FRIDAY, ZONE, answers, duck, reading, route10, text_of  # noqa: F401
from staff_bot_v2.tests.test_register_flow import conn, proposal_button  # noqa: F401
from staff_bot_v2.tests.test_turn import Scene, link_secret, scene  # noqa: F401

# The generic option reader (`choose_option`, always on since 2026-10-18) runs first on a typed reply to a question with options and no option matches; it declines a name it cannot place, and the question's own agent
# (`PersonStep`) reads it. The scripted model needs that decline in the queue: these tests were written when the reader was off.
DECLINE = OptionChoice(option_number=None, decisive_words=None)


def named(conn, person, name, *, whatsapp=None):
    with conn.cursor() as cur:
        cur.execute("UPDATE vendedores SET nombre = %s" + (", whatsapp = %s" if whatsapp is not None else "") + " WHERE id = %s", (name, *((whatsapp,) if whatsapp is not None else ()), person))
    conn.commit()


@pytest.fixture()
def owner_scene(conn, tmp_path):
    scene = Scene(conn, tmp_path, owner=True)
    named(conn, scene.person, "Edgar Duarte Mena")
    return scene


def for_gisela(duck, **more):
    duck["el viernes"] = [Reading(datetime(2026, 10, 2, 0, 0), "day")]
    return reading(text="llamar a Valerie", literal_when="el viernes", proposed_when=FRIDAY.isoformat(timespec="minutes"), for_person="Gisela", **more)


def rows_for(scene, person):
    return scene.rows("SELECT text, status, created_by, vendedor_id FROM notifications WHERE tenant_id = %s AND vendedor_id = " + str(int(person)) + " ORDER BY id")


# ---- the reading ----

def test_the_name_must_be_in_the_message_and_only_a_new_reminder_keeps_it():
    said = "recuérdale a Gisela el viernes que llame a Valerie"
    got = check_reading(ReminderReading(action="create", text="llamar a Valerie", literal_when="el viernes", day="2026-10-02", time=None, operation_ref=None, which=None, for_person="Gisela"), said)
    assert got.for_person == "Gisela"
    made_up = check_reading(ReminderReading(action="create", text="llamar", literal_when=None, day=None, time=None, operation_ref=None, which=None, for_person="Zoraida"), said)
    assert made_up.for_person is None                                                              # a name that is not in the message was made up
    other = check_reading(ReminderReading(action="postpone", text=None, literal_when=None, day=None, time=None, operation_ref=None, which=None, for_person="Gisela"), said)
    assert other.for_person is None                                                                # only a NEW reminder is for someone else


def test_an_answer_about_the_day_keeps_who_it_is_for():
    prior = ReminderIntent("create", "llamar a Valerie", None, None, None, None, False, None, "Gisela", 7, "Gisela Alvarado")
    got = check_reading(ReminderReading(action="create", text=None, literal_when="el viernes", day="2026-10-02", time=None, operation_ref=None, which=None), "el viernes")
    merged = merge(prior, got)
    assert (merged.for_person, merged.for_person_id, merged.for_person_name) == ("Gisela", 7, "Gisela Alvarado")


# ---- the conversation ----

def test_an_owner_sets_a_reminder_for_a_person_of_the_team_and_it_is_the_recipients(owner_scene, duck):
    scene = owner_scene
    gisela = make_salesperson(scene.conn, scene.tenant)
    named(scene.conn, gisela, "Gisela Alvarado")
    scene.model.will(route10(), for_gisela(duck))
    sent = scene.say("recuérdale a Gisela el viernes que llame a Valerie")
    assert "Esto entendí del recordatorio para Gisela Alvarado:" in text_of(sent) and "llamar a Valerie" in text_of(sent)
    assert rows_for(scene, gisela) == [] and rows_for(scene, scene.person) == []                  # nothing is written before the tap
    done = scene.say(button=proposal_button(sent, "ok"))
    assert "Listo, le aviso a Gisela Alvarado: llamar a Valerie" in text_of(done)
    assert rows_for(scene, gisela) == [("llamar a Valerie", "pending", scene.person, gisela)]       # hers, created by the owner
    assert rows_for(scene, scene.person) == []                                                    # not in the owner's own list


def test_someone_who_is_not_an_owner_is_told_it_is_for_owners_and_nothing_is_written(scene, duck):
    gisela = make_salesperson(scene.conn, scene.tenant)
    named(scene.conn, gisela, "Gisela Alvarado")
    scene.model.will(route10(), for_gisela(duck))
    sent = scene.say("recuérdale a Gisela el viernes que llame a Valerie")
    assert "solo el dueño de la franquicia puede ponerle recordatorios a otra persona" in text_of(sent)
    assert rows_for(scene, gisela) == []


def test_a_name_that_is_not_in_the_team_is_said_and_another_franchises_people_do_not_exist(owner_scene, duck, conn):
    scene = owner_scene
    foreign_tenant = make_tenant(conn)
    foreign = make_salesperson(conn, foreign_tenant)
    named(conn, foreign, "Gisela Alvarado")                                                         # a Gisela, but of ANOTHER franchise
    scene.model.will(route10(), for_gisela(duck))
    sent = scene.say("recuérdale a Gisela el viernes que llame a Valerie")
    assert "no encontré a «Gisela» en tu equipo" in text_of(sent) and rows_for(scene, foreign) == []


def test_two_people_that_fit_are_asked_and_the_tap_decides(owner_scene, duck):
    scene = owner_scene
    first, second = make_salesperson(scene.conn, scene.tenant), make_salesperson(scene.conn, scene.tenant)
    named(scene.conn, first, "Gisela Alvarado")
    named(scene.conn, second, "Gisela Núñez")
    scene.model.will(route10(), for_gisela(duck))
    asked = scene.say("recuérdale a Gisela el viernes que llame a Valerie")
    assert "Hay varias personas que se parecen a «Gisela»" in text_of(asked)
    buttons = [b for _, body in asked for b in [*(body.get("buttons") or []), *(body.get("rows") or [])]]
    pick = next(b["id"] for b in buttons if b["label"] == "Gisela Núñez")
    proposed = scene.say(button=pick)
    assert "para Gisela Núñez" in text_of(proposed)
    scene.say(button=proposal_button(proposed, "ok"))
    assert rows_for(scene, second) and rows_for(scene, first) == []


def test_the_owners_own_name_is_just_their_own_reminder(owner_scene, duck):
    scene = owner_scene
    duck["el viernes"] = [Reading(datetime(2026, 10, 2, 0, 0), "day")]
    scene.model.will(route10(), reading(text="llamar a Valerie", literal_when="el viernes", proposed_when=FRIDAY.isoformat(timespec="minutes"), for_person="Edgar"))
    sent = scene.say("recuérdale a Edgar el viernes que llame a Valerie")
    assert "Esto entendí del recordatorio:" in text_of(sent) and " para " not in text_of(sent).split("\n")[0]
    scene.say(button=proposal_button(sent, "ok"))
    assert rows_for(scene, scene.person) == [("llamar a Valerie", "pending", None, scene.person)]    # no `created_by`: it is their own


def test_a_person_with_no_whatsapp_number_cannot_be_told(owner_scene, duck):
    scene = owner_scene
    gisela = make_salesperson(scene.conn, scene.tenant, whatsapp="")
    named(scene.conn, gisela, "Gisela Alvarado")
    scene.model.will(route10(), for_gisela(duck))
    sent = scene.say("recuérdale a Gisela el viernes que llame a Valerie")
    assert "Gisela Alvarado no tiene número de WhatsApp registrado" in text_of(sent) and rows_for(scene, gisela) == []


# ---- a name that fits nobody: the team is offered, typed words are read by the agent among the team (2026-10-13) ----

def typo_scene(owner_scene, duck, *names):
    """The owner says «Gisela» for a team where nobody has that name: the team comes back as buttons."""
    scene = owner_scene
    people = []
    for name in names:
        person = make_salesperson(scene.conn, scene.tenant)
        named(scene.conn, person, name)
        people.append(person)
    scene.model.will(route10(), for_gisela(duck))
    asked = scene.say("recuérdale a Gisela el viernes que llame a Valerie")
    return scene, people, asked


def labels_of(sent):
    return [b["label"] for _, body in sent for b in [*(body.get("buttons") or []), *(body.get("rows") or [])]]


def test_a_name_that_fits_nobody_offers_the_team_and_a_tap_decides(owner_scene, duck):
    scene, (gabriela, ramon), asked = typo_scene(owner_scene, duck, "Gabriela Ruiz", "Ramón Ortega")
    assert "No encontré a «Gisela» en tu equipo" in text_of(asked) and labels_of(asked) == ["Gabriela Ruiz", "Ramón Ortega"]
    buttons = [b for _, body in asked for b in [*(body.get("buttons") or []), *(body.get("rows") or [])]]
    proposed = scene.say(button=next(b["id"] for b in buttons if b["label"] == "Ramón Ortega"))
    assert "para Ramón Ortega" in text_of(proposed)
    scene.say(button=proposal_button(proposed, "ok"))
    assert rows_for(scene, ramon) and rows_for(scene, gabriela) == []


def test_typed_words_that_match_by_spelling_need_no_model(owner_scene, duck):
    scene = owner_scene
    gisela = make_salesperson(scene.conn, scene.tenant)
    named(scene.conn, gisela, "Gisela Alva")
    duck["el viernes"] = [Reading(datetime(2026, 10, 2, 0, 0), "day")]
    scene.model.will(route10(), reading(text="llamar a Valerie", literal_when="el viernes", proposed_when=FRIDAY.isoformat(timespec="minutes"), for_person="Zoraida"))
    asked = scene.say("recuérdale a Zoraida el viernes que llame a Valerie")
    assert "No encontré a «Zoraida»" in text_of(asked)
    scene.model.will(answers())                                                                    # only the router: no person step is scripted, a call to it would fail
    proposed = scene.say("Gisela Alva")
    assert "para Gisela Alva" in text_of(proposed)


def test_typed_words_read_by_the_agent_pick_the_person_of_the_list(owner_scene, duck):
    scene, (gabriela, ramon), asked = typo_scene(owner_scene, duck, "Gabriela Ruiz", "Ramón Ortega")
    scene.model.will(answers(), DECLINE, PersonStep(tool="use", number=2))
    proposed = scene.say("el compa Ortega")
    assert "2. Ramón Ortega" in scene.model.shown[-1] and "para Ramón Ortega" in text_of(proposed)
    scene.say(button=proposal_button(proposed, "ok"))
    assert rows_for(scene, ramon) == [("llamar a Valerie", "pending", scene.person, ramon)] and rows_for(scene, gabriela) == []


def test_a_position_outside_the_list_or_none_writes_nothing_and_says_so(owner_scene, duck):
    scene, (gabriela, ramon), asked = typo_scene(owner_scene, duck, "Gabriela Ruiz", "Ramón Ortega")
    scene.model.will(answers(), DECLINE, PersonStep(tool="use", number=9))
    said = scene.say("Zoraida")
    assert "no encontré a «Zoraida» en tu equipo" in text_of(said)
    assert rows_for(scene, gabriela) == [] and rows_for(scene, ramon) == []


def test_the_agent_saying_none_is_said_and_a_doubt_is_asked_with_the_team_again(owner_scene, duck):
    scene, (gabriela, ramon), asked = typo_scene(owner_scene, duck, "Gabriela Ruiz", "Ramón Ortega")
    scene.model.will(answers(), DECLINE, PersonStep(tool="ask", text="¿Gabriela o Ramón?"))
    again = scene.say("el de ventas")
    assert "¿Gabriela o Ramón?" in text_of(again) and labels_of(again) == ["Gabriela Ruiz", "Ramón Ortega"]
    scene.model.will(answers(), DECLINE, PersonStep(tool="none"))
    said = scene.say("Zoraida")
    assert "no encontré a «Zoraida» en tu equipo" in text_of(said)


def test_the_owner_saying_it_is_for_themselves_makes_it_their_own_reminder(owner_scene, duck):
    scene, (gabriela,), asked = typo_scene(owner_scene, duck, "Gabriela Ruiz")
    scene.model.will(answers(), DECLINE, PersonStep(tool="me"))
    proposed = scene.say("mejor para mí")
    assert " para " not in text_of(proposed).split(chr(10))[0]
    scene.say(button=proposal_button(proposed, "ok"))
    assert rows_for(scene, scene.person) == [("llamar a Valerie", "pending", None, scene.person)] and rows_for(scene, gabriela) == []


def test_the_team_offered_never_includes_the_owner_inactive_people_or_those_without_whatsapp(owner_scene, duck, conn):
    scene = owner_scene
    inactive, silent, ok = (make_salesperson(conn, scene.tenant) for _ in range(3))
    named(conn, inactive, "Inés Inactiva")
    named(conn, silent, "Sin Whatsapp", whatsapp="")
    named(conn, ok, "Gabriela Ruiz")
    with conn.cursor() as cur:
        cur.execute("UPDATE vendedores SET activo = false WHERE id = %s", (inactive,))
    conn.commit()
    scene.model.will(route10(), for_gisela(duck))
    asked = scene.say("recuérdale a Gisela el viernes que llame a Valerie")
    assert labels_of(asked) == ["Gabriela Ruiz"]


# ---- «qué recordatorios he asignado»: what was set for OTHERS, by any owner (2026-10-13) ----

def assigned_scene(owner_scene, duck):
    """Two reminders set for others (one by this owner, one by another owner) and the owner's own reminder, which must not be listed."""
    scene = owner_scene
    gisela, ramon, other_owner = (make_salesperson(scene.conn, scene.tenant) for _ in range(3))
    named(scene.conn, gisela, "Gisela Alvarado")
    named(scene.conn, ramon, "Ramón Ortega")
    named(scene.conn, other_owner, "Adriana Cruz")
    for who, by, text, day in ((gisela, scene.person, "llamar a Valerie", 2), (ramon, other_owner, "cobrar el abono", 3), (scene.person, None, "mi propio pendiente", 4)):
        create_reminder(scene.conn, scene.tenant, who, text, datetime(2026, 10, day, 10, 0), ZONE, created_by=by)
    return scene


def test_the_owner_sees_what_was_set_for_others_by_any_owner_and_not_their_own_agenda(owner_scene, duck):
    scene = assigned_scene(owner_scene, duck)
    scene.model.will(route10(), reading(action="view", scope="assigned"))
    shown = text_of(scene.say("qué recordatorios he asignado"))
    assert "Hay 2 recordatorios puestos a otras personas del equipo sin cerrar" in shown
    assert "Edgar Duarte Mena → Gisela Alvarado: llamar a Valerie" in shown and "Adriana Cruz → Ramón Ortega: cobrar el abono" in shown
    assert "mi propio pendiente" not in shown


def test_a_view_that_does_not_say_whose_shows_an_owner_their_own_list_and_below_it_what_was_set_for_others(owner_scene, duck):
    scene = assigned_scene(owner_scene, duck)
    scene.model.will(route10(), reading(action="view", scope="all"))
    shown = text_of(scene.say("qué recordatorios tengo"))
    assert "Tienes 1 recordatorio pendiente" in shown and "mi propio pendiente" in shown
    assert shown.index("mi propio pendiente") < shown.index("Hay 2 recordatorios puestos a otras personas") < shown.index("Adriana Cruz → Ramón Ortega")


def test_scope_mine_is_only_the_persons_own_list(owner_scene, duck):
    scene = assigned_scene(owner_scene, duck)
    scene.model.will(route10(), reading(action="view", scope="mine"))
    shown = text_of(scene.say("solo los míos"))
    assert "mi propio pendiente" in shown and "llamar a Valerie" not in shown and "puestos a otras personas" not in shown


def test_a_person_who_is_not_an_owner_asking_for_all_gets_only_their_own_list_with_no_refusal(scene, duck):
    gisela = make_salesperson(scene.conn, scene.tenant)
    create_reminder(scene.conn, scene.tenant, gisela, "llamar a Valerie", datetime(2026, 10, 2, 10, 0), ZONE, created_by=scene.person)
    create_reminder(scene.conn, scene.tenant, scene.person, "mi pendiente", datetime(2026, 10, 3, 10, 0), ZONE)
    scene.model.will(route10(), reading(action="view", scope="all"))
    shown = text_of(scene.say("qué recordatorios tengo"))
    assert "mi pendiente" in shown and "llamar a Valerie" not in shown and "solo el dueño" not in shown


def test_a_reminder_that_already_went_out_stays_in_the_list_until_the_person_closes_it(owner_scene, duck):
    scene = owner_scene
    gisela = make_salesperson(scene.conn, scene.tenant)
    named(scene.conn, gisela, "Gisela Alvarado")
    sent, _ = create_reminder(scene.conn, scene.tenant, gisela, "llamar a Valerie", datetime(2026, 10, 2, 10, 0), ZONE, created_by=scene.person)
    with scene.conn.cursor() as cur:
        cur.execute("UPDATE notifications SET status = 'sent' WHERE id = %s", (sent.id,))
    scene.conn.commit()
    for scope, ask in (("assigned", "qué recordatorios he asignado"), ("all", "qué recordatorios tengo")):
        scene.model.will(route10(), reading(action="view", scope=scope))
        shown = text_of(scene.say(ask))
        assert "Edgar Duarte Mena → Gisela Alvarado: llamar a Valerie" in shown and "ya se le avisó, falta que lo marque" in shown
    for status in ("done", "dismissed"):   # once she closes it, it leaves the list
        with scene.conn.cursor() as cur:
            cur.execute("UPDATE notifications SET status = %s WHERE id = %s", (status, sent.id))
        scene.conn.commit()
        scene.model.will(route10(), reading(action="view", scope="assigned"))
        assert "No hay recordatorios puestos a otras personas del equipo sin cerrar" in text_of(scene.say("qué recordatorios he asignado"))


def test_the_persons_own_list_keeps_a_reminder_that_went_out_until_they_close_it(scene, duck):
    gone, _ = create_reminder(scene.conn, scene.tenant, scene.person, "llamar a Valerie", datetime(2026, 10, 2, 10, 0), ZONE)
    create_reminder(scene.conn, scene.tenant, scene.person, "revisar pagos", datetime(2026, 10, 3, 10, 0), ZONE)
    with scene.conn.cursor() as cur:
        cur.execute("UPDATE notifications SET status = 'sent' WHERE id = %s", (gone.id,))
    scene.conn.commit()
    scene.model.will(route10(), reading(action="view", scope="mine"))
    shown = text_of(scene.say("qué recordatorios tengo"))
    assert "Tienes 2 recordatorios pendientes" in shown and "llamar a Valerie: " in shown and "(ya te avisé, falta que lo marques)" in shown
    assert shown.count("ya te avisé") == 1                                                          # only the one that went out
    with scene.conn.cursor() as cur:
        cur.execute("UPDATE notifications SET status = 'done' WHERE id = %s", (gone.id,))
    scene.conn.commit()
    scene.model.will(route10(), reading(action="view", scope="mine"))
    assert "llamar a Valerie" not in text_of(scene.say("qué recordatorios tengo"))


def test_someone_who_is_not_an_owner_cannot_see_what_was_assigned(scene, duck):
    gisela = make_salesperson(scene.conn, scene.tenant)
    create_reminder(scene.conn, scene.tenant, gisela, "llamar a Valerie", datetime(2026, 10, 2, 10, 0), ZONE, created_by=scene.person)
    scene.model.will(route10(), reading(action="view", scope="assigned"))
    shown = text_of(scene.say("qué recordatorios he asignado"))
    assert "solo el dueño" in shown and "llamar a Valerie" not in shown


def test_nothing_assigned_is_said_and_another_franchises_reminders_are_not_listed(owner_scene, duck, conn):
    scene = owner_scene
    foreign_tenant = make_tenant(conn)
    foreign_owner, foreign_person = make_salesperson(conn, foreign_tenant), make_salesperson(conn, foreign_tenant)
    create_reminder(conn, foreign_tenant, foreign_person, "de otra franquicia", datetime(2026, 10, 2, 10, 0), ZONE, created_by=foreign_owner)
    scene.model.will(route10(), reading(action="view", scope="assigned"))
    assert "No hay recordatorios puestos a otras personas del equipo sin cerrar" in text_of(scene.say("qué recordatorios he asignado"))


def test_only_a_view_keeps_the_scope():
    said = "qué recordatorios he asignado"
    assert check_reading(reading(action="view", scope="assigned"), said).scope == "assigned"
    assert check_reading(reading(action="create", text="llamar", scope="assigned"), said).scope == "all"   # it belongs to a view only


# ---- the checks that stand on their own ----

def test_the_write_refuses_a_recipient_that_is_not_active_in_the_franchise_and_the_executor_refuses_a_non_owner(conn):
    tenant, other = make_tenant(conn), make_tenant(conn)
    owner, away = make_salesperson(conn, tenant, owner=True), make_salesperson(conn, other)
    when = datetime(2026, 10, 2, 9, 0)
    with pytest.raises(ReminderConflict, match="ya no está en tu equipo"):
        create_reminder(conn, tenant, away, "x", when, ZONE, created_by=owner)                       # a person of another franchise
    proposal = confirm.Proposal(1, "create_reminder", {"text": "x", "when": when.isoformat(timespec="minutes"), "for_person_id": away, "for_person_name": "Otra"}, "pending", None, None, None, None, None)
    with pytest.raises(confirm.ConflictError):
        reminder_flow.reminder_executor(tenant, owner, timezone_name=ZONE, is_owner=False)(conn, proposal)   # not an owner


def test_the_team_search_is_per_franchise_and_per_active_person(conn):
    tenant = make_tenant(conn)
    active, retired = make_salesperson(conn, tenant), make_salesperson(conn, tenant)
    named(conn, active, "Adriana Lozano")
    named(conn, retired, "Adriana Pérez")
    with conn.cursor() as cur:
        cur.execute("UPDATE vendedores SET activo = FALSE WHERE id = %s", (retired,))
    conn.commit()
    assert [m.name for m in team_matches(conn, tenant, "Adriana")] == ["Adriana Lozano"]
    assert team_matches(conn, make_tenant(conn), "Adriana") == []


def test_the_notice_says_who_set_it_inside_the_same_template_variable():
    now = datetime(2026, 10, 2, 15, 0).replace(tzinfo=__import__("datetime").timezone.utc)
    base = {"id": 5, "text": "llamar a Valerie", "expires_at": now, "expires_local": datetime(2026, 10, 2, 9, 0), "client": None, "destination": None}
    _, own = reminder_message(base, now)
    _, delegated = reminder_message({**base, "created_by": "Edgar Duarte Mena"}, now)
    assert own["1"] == "llamar a Valerie" and delegated["1"] == "llamar a Valerie, pedido por Edgar"


# ---- the owner is told what happened to it (2026-10-12, Edgar: «debería avisarme») ----

def a_delegated_reminder(owner_scene, duck):
    scene = owner_scene
    gisela = make_salesperson(scene.conn, scene.tenant)
    named(scene.conn, gisela, "Gisela Alvarado")
    scene.model.will(route10(), for_gisela(duck))
    sent = scene.say("recuérdale a Gisela el viernes que llame a Valerie")
    scene.say(button=proposal_button(sent, "ok"))
    [(notice_id,)] = scene.rows("SELECT id FROM notifications WHERE tenant_id = %s AND vendedor_id = " + str(gisela))
    recipient = {**scene.person_state(person=gisela, role="salesperson"), "name": "Gisela Alvarado"}
    return gisela, notice_id, recipient


def told(scene):
    return scene.rows("SELECT type, body->>'body' FROM outbox WHERE tenant_id = %s AND vendedor_id = " + str(int(scene.person)) + " AND type = 'text' AND body->>'body' LIKE 'Gisela %%' ORDER BY id")


def test_when_the_person_marks_it_done_the_owner_who_set_it_is_told_inside_the_window(owner_scene, duck, monkeypatch):
    from staff_bot_v2 import notify
    scene = owner_scene
    monkeypatch.setattr(notify, "window_is_open", lambda *a, **k: True)
    gisela, notice_id, recipient = a_delegated_reminder(scene, duck)
    reminder_flow.button_step(scene.conn, recipient, notice_id, "done", now=datetime(2026, 10, 2, 10, 0))
    assert scene.rows("SELECT status FROM notifications WHERE tenant_id = %s AND id = " + str(notice_id)) == [("done",)]
    assert told(scene) == [("text", "Gisela marcó como hecho el recordatorio: llamar a Valerie")]


def test_outside_the_window_nothing_is_sent_and_the_action_still_stands(owner_scene, duck, monkeypatch):
    from staff_bot_v2 import notify
    scene = owner_scene
    monkeypatch.setattr(notify, "window_is_open", lambda *a, **k: False)
    gisela, notice_id, recipient = a_delegated_reminder(scene, duck)
    reminder_flow.button_step(scene.conn, recipient, notice_id, "done", now=datetime(2026, 10, 2, 10, 0))
    assert told(scene) == [] and scene.rows("SELECT status FROM notifications WHERE tenant_id = %s AND id = " + str(notice_id)) == [("done",)]


SIDS = '{"aviso_equipo_v1": "HX' + "a" * 32 + '"}'


def templated(scene):
    return scene.rows("SELECT template, variables FROM outbox WHERE tenant_id = %s AND vendedor_id = " + str(int(scene.person)) + " AND type = 'template' ORDER BY id")


def test_outside_the_window_the_owner_is_told_with_the_approved_template_once_the_worker_has_it(owner_scene, duck, monkeypatch):
    """2026-10-19, Edgar: «necesito enterarme de todo lo que hizo Gisela»: outside the 24 hours WhatsApp refuses free text, so it goes as `aviso_equipo_v1`."""
    from staff_bot_v2 import notify
    scene = owner_scene
    monkeypatch.setattr(notify, "window_is_open", lambda *a, **k: False)
    monkeypatch.setenv("TWILIO_TEMPLATE_SIDS", SIDS)
    gisela, notice_id, recipient = a_delegated_reminder(scene, duck)
    reminder_flow.button_step(scene.conn, recipient, notice_id, "done", now=datetime(2026, 10, 2, 10, 0))
    assert told(scene) == [] and templated(scene) == [("aviso_equipo_v1", {"1": "Gisela", "2": "lo marcó como hecho", "3": "llamar a Valerie"})]


def test_a_postponement_and_a_removal_say_what_happened_and_the_new_moment(owner_scene, duck, monkeypatch):
    from staff_bot_v2 import notify
    scene = owner_scene
    monkeypatch.setattr(notify, "window_is_open", lambda *a, **k: False)
    monkeypatch.setenv("TWILIO_TEMPLATE_SIDS", SIDS)
    gisela, notice_id, recipient = a_delegated_reminder(scene, duck)
    reminder_flow._tell_the_creator(scene.conn, recipient, notice_id, "pospuso", "llamar a Valerie", "dom 18 oct 2026, 10:12")
    reminder_flow._tell_the_creator(scene.conn, recipient, notice_id, "quitó", "llamar a Valerie")
    assert [v["2"] for _, v in templated(scene)] == ["lo pospuso para el dom 18 oct 2026, 10:12", "lo quitó"]


def test_inside_the_window_the_free_text_keeps_saying_what_it_said(owner_scene, duck, monkeypatch):
    from staff_bot_v2 import notify
    scene = owner_scene
    monkeypatch.setattr(notify, "window_is_open", lambda *a, **k: True)
    monkeypatch.setenv("TWILIO_TEMPLATE_SIDS", SIDS)
    gisela, notice_id, recipient = a_delegated_reminder(scene, duck)
    reminder_flow._tell_the_creator(scene.conn, recipient, notice_id, "pospuso", "llamar a Valerie", "dom 18 oct 2026, 10:12")
    assert told(scene) == [("text", "Gisela pospuso el recordatorio para el dom 18 oct 2026, 10:12: llamar a Valerie")] and templated(scene) == []


def test_without_the_template_configured_nothing_is_queued_outside_the_window(owner_scene, duck, monkeypatch):
    from staff_bot_v2 import notify
    scene = owner_scene
    monkeypatch.setattr(notify, "window_is_open", lambda *a, **k: False)
    monkeypatch.delenv("TWILIO_TEMPLATE_SIDS", raising=False)
    gisela, notice_id, recipient = a_delegated_reminder(scene, duck)
    reminder_flow._tell_the_creator(scene.conn, recipient, notice_id, "quitó", "llamar a Valerie")
    assert told(scene) == [] and templated(scene) == []


def test_the_owner_not_being_told_never_undoes_what_the_person_did(owner_scene, duck, monkeypatch):
    from staff_bot_v2 import notify, outbound
    scene = owner_scene
    monkeypatch.setattr(notify, "window_is_open", lambda *a, **k: True)
    gisela, notice_id, recipient = a_delegated_reminder(scene, duck)
    def broken(*a, **k):
        raise RuntimeError("the outbox is down")
    monkeypatch.setattr(outbound, "enqueue_message", broken)
    reminder_flow.button_step(scene.conn, recipient, notice_id, "done", now=datetime(2026, 10, 2, 10, 0))
    assert scene.rows("SELECT status FROM notifications WHERE tenant_id = %s AND id = " + str(notice_id)) == [("done",)]


def test_a_persons_own_reminder_tells_nobody(owner_scene, duck, monkeypatch):
    from staff_bot_v2 import notify
    scene = owner_scene
    monkeypatch.setattr(notify, "window_is_open", lambda *a, **k: True)
    duck["el viernes"] = [Reading(datetime(2026, 10, 2, 0, 0), "day")]
    scene.model.will(route10(), reading(text="cobrarle a Javier", literal_when="el viernes", proposed_when=FRIDAY.isoformat(timespec="minutes")))
    sent = scene.say("recuérdame el viernes cobrarle a Javier")
    scene.say(button=proposal_button(sent, "ok"))
    [(notice_id,)] = scene.rows("SELECT id FROM notifications WHERE tenant_id = %s")
    reminder_flow.button_step(scene.conn, scene.person_state(), notice_id, "done", now=datetime(2026, 10, 2, 10, 0))
    assert scene.rows("SELECT count(*) FROM outbox WHERE tenant_id = %s AND body->>'body' LIKE '%%marcó como hecho%%'")[0][0] == 0
