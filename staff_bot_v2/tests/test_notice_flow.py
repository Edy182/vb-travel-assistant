# -*- coding: utf-8 -*-
"""The buttons of the payment notices (document 17, request 14; `notice_flow`): "Apuntar abono", "Cancelar venta" and "Entendido", through the parent graph. The taps need no model: the fake model
is only given what the ANSWER to the question that follows needs."""
from datetime import date

import pytest

from staff_bot_v2.tests._factories import make_salesperson
from staff_bot_v2.tests.test_change_flow import answers, reason, values
from staff_bot_v2.tests.test_convert_quote import quote
from staff_bot_v2.tests.test_payment_flow import reading, text_of
from staff_bot_v2.tests.test_payment_tools import rows
from staff_bot_v2.tests.test_register_flow import conn, proposal_button  # noqa: F401
from staff_bot_v2.tests.test_turn import scene  # noqa: F401


def a_sale(scene, **kw):
    return quote(scene.conn, scene.tenant, kw.pop("owner", scene.person), "Norma Beltrán Ríos", "Los Cabos", kind="sale", price="50000", due=date(2026, 9, 30), **kw)


def a_notice(scene, operation, person=None, kind="payment_overdue", status="sent", stage=1):
    row = scene.conn.execute(
        "INSERT INTO notifications (tenant_id, vendedor_id, type, operation_id, expires_at, expires_local, stage, status) VALUES (%s, %s, %s, %s, now(), now()::timestamp, %s, %s) RETURNING id",
        (scene.tenant, person or scene.person, kind, operation, stage, status)).fetchone()
    scene.conn.commit()
    return row[0]


def status_of(scene, notice):
    return scene.conn.execute("SELECT status FROM notifications WHERE id = %s", (notice,)).fetchone()[0]


def test_entendido_closes_the_notice_without_the_model_and_a_second_tap_says_it_is_gone(scene):
    notice = a_notice(scene, a_sale(scene))
    assert text_of(scene.say(button=f"notice:{notice}:understood")) == "Listo." and status_of(scene, notice) == "done" and scene.model.calls == 0
    assert "ya no está vigente" in text_of(scene.say(button=f"notice:{notice}:understood"))


def test_apuntar_abono_asks_the_amount_without_the_model_and_the_answer_makes_the_usual_proposal(scene):
    operation = a_sale(scene)
    notice = a_notice(scene, operation)
    asked = scene.say(button=f"notice:{notice}:log_payment")
    assert "Abono a la venta de Norma Beltrán Ríos. Me falta el monto del abono." in text_of(asked) and scene.model.calls == 0
    scene.model.will(answers(), reading(amount_words="15 mil", amount="15000"))
    sent = scene.say("15 mil")
    assert "Monto: $15,000 MXN" in text_of(sent) and rows(scene.conn, operation) == []                   # a proposal: nothing is written until the tap
    scene.say(button=proposal_button(sent, "ok"))
    assert len(rows(scene.conn, operation)) == 1 and status_of(scene, notice) == "sent"                  # the tap does not close the notice: the person may not have finished


def test_cancelar_venta_asks_the_reason_without_the_model_and_cancels_only_after_the_confirmation(scene):
    operation = a_sale(scene)
    notice = a_notice(scene, operation)
    asked = text_of(scene.say(button=f"notice:{notice}:cancel_sale"))
    assert "¿Por qué se cancela la venta de Norma Beltrán Ríos a Los Cabos?" in asked and scene.model.calls == 0 and values(scene, operation, "status") == ("active",)
    scene.model.will(answers(), reason(reason="Desistió"))
    sent = scene.say("1")
    assert "Motivo: Desistió" in text_of(sent) and values(scene, operation, "status") == ("active",)
    scene.say(button=proposal_button(sent, "ok"))
    assert values(scene, operation, "status", "closure_reason") == ("cancelled", "Desistió")


def test_the_franchise_owner_can_cancel_from_the_copy_of_an_overdue_notice_for_a_sale_that_is_not_theirs(conn, tmp_path):
    from staff_bot_v2.tests.test_turn import Scene
    scene = Scene(conn, tmp_path, owner=True)
    seller = make_salesperson(conn, scene.tenant)
    operation = a_sale(scene, owner=seller)
    notice = a_notice(scene, operation, person=scene.person)
    assert "¿Por qué se cancela" in text_of(scene.say(button=f"notice:{notice}:cancel_sale"))


@pytest.mark.parametrize("action", ["understood", "log_payment", "cancel_sale"])
def test_a_notice_of_someone_else_a_closed_one_and_one_that_is_not_a_payment_notice_are_gone(scene, action):
    operation = a_sale(scene)
    other = make_salesperson(scene.conn, scene.tenant)
    theirs, closed, reminder = a_notice(scene, operation, person=other), a_notice(scene, operation, status="dismissed"), a_notice(scene, operation, kind="requested_reminder")
    for notice in (theirs, closed, reminder):
        assert "ya no está vigente" in text_of(scene.say(button=f"notice:{notice}:{action}"))
    assert scene.question_id() is None and values(scene, operation, "status") == ("active",) and status_of(scene, theirs) == "sent"


def test_a_sale_paid_or_cancelled_since_the_notice_was_sent_is_not_given_a_payment_or_a_second_cancellation(scene):
    operation = a_sale(scene)
    notice = a_notice(scene, operation)
    scene.conn.execute("UPDATE operations SET status = 'cancelled', closure_reason = 'Desistió' WHERE id = %s", (operation,))
    scene.conn.commit()
    assert "ya no acepta abonos" in text_of(scene.say(button=f"notice:{notice}:log_payment"))
    assert "ya está cancelada" in text_of(scene.say(button=f"notice:{notice}:cancel_sale")) and scene.question_id() is None


def test_a_trip_notice_has_only_entendido_and_the_payment_buttons_do_nothing_on_it(scene):
    operation = a_sale(scene)
    notice = a_notice(scene, operation, kind="upcoming_trip")
    for action in ("log_payment", "cancel_sale"):
        assert "ya no está vigente" in text_of(scene.say(button=f"notice:{notice}:{action}"))
    assert scene.question_id() is None and values(scene, operation, "status") == ("active",) and status_of(scene, notice) == "sent"
    assert text_of(scene.say(button=f"notice:{notice}:understood")) == "Listo." and status_of(scene, notice) == "done"


def test_a_coming_payment_notice_has_no_cancel_button(scene):
    operation = a_sale(scene)
    notice = a_notice(scene, operation, kind="payment_due_soon")
    assert "ya no está vigente" in text_of(scene.say(button=f"notice:{notice}:cancel_sale")) and scene.question_id() is None


# ---- the quote follow-up's three buttons (CNV-04 to CNV-06) ----

def a_quote_op(scene, **kw):
    return quote(scene.conn, scene.tenant, kw.pop("owner", scene.person), "Norma Beltrán Ríos", "Los Cabos", kind="quote", price="50000", **kw)


def reply_rows(scene, operation):
    return scene.conn.execute("SELECT vendedor_id, before, after, status FROM history WHERE tenant_id = %s AND entity = 'operation' AND entity_id = %s AND action = 'followup' ORDER BY id",
                              (scene.tenant, operation)).fetchall()


def test_still_interested_keeps_the_quote_writes_the_dated_answer_and_says_when_it_will_ask_again(scene):
    operation = a_quote_op(scene)
    notice = a_notice(scene, operation, kind="quote_followup")
    assert text_of(scene.say(button=f"notice:{notice}:still_interested")).startswith("Anotado: sigue interesado. Te vuelvo a avisar en 3 días.")   # and asks whether to write the message (test_client_message)
    assert reply_rows(scene, operation) == [(scene.person, str(notice), "still_interested", "ok")] and status_of(scene, notice) == "done" and scene.model.calls == 0
    assert values(scene, operation, "type", "status") == ("quote", "active")


def test_the_third_notice_says_the_question_of_closing_comes_next(scene):
    notice = a_notice(scene, a_quote_op(scene), kind="quote_followup", stage=3)
    assert text_of(scene.say(button=f"notice:{notice}:still_interested")).startswith("Anotado: sigue interesado. En 3 días te pregunto si la cierro.")


def test_accepted_writes_the_answer_and_starts_converting_the_quote_asking_only_what_a_sale_lacks(scene):
    operation = a_quote_op(scene)
    notice = a_notice(scene, operation, kind="quote_followup")
    asked = text_of(scene.say(button=f"notice:{notice}:accepted"))
    assert "Convierto la cotización de Norma Beltrán Ríos a Los Cabos en venta." in asked and scene.model.calls == 0
    assert reply_rows(scene, operation) == [(scene.person, str(notice), "accepted", "ok")] and status_of(scene, notice) == "done"
    assert values(scene, operation, "type", "status") == ("quote", "active")                                  # nothing is converted by the tap: the questions and the confirmation come first


def test_fell_through_asks_the_reason_and_the_quote_is_lost_only_after_the_confirmation(scene):
    operation = a_quote_op(scene)
    notice = a_notice(scene, operation, kind="quote_followup")
    asked = text_of(scene.say(button=f"notice:{notice}:fell_through"))
    assert "¿Por qué se cancela la cotización de Norma Beltrán Ríos a Los Cabos?" in asked and scene.model.calls == 0 and values(scene, operation, "status") == ("active",)
    assert reply_rows(scene, operation) == [(scene.person, str(notice), "fell_through", "ok")]
    scene.model.will(answers(), reason(reason="Desistió"))
    sent = scene.say("1")
    assert values(scene, operation, "status") == ("active",)
    scene.say(button=proposal_button(sent, "ok"))
    assert values(scene, operation, "type", "status", "closure_reason") == ("quote", "lost", "Desistió")


def test_a_follow_up_notice_answers_once_and_only_its_own_buttons_work(scene):
    operation = a_quote_op(scene)
    notice = a_notice(scene, operation, kind="quote_followup")
    scene.say(button=f"notice:{notice}:still_interested")
    assert "ya no está vigente" in text_of(scene.say(button=f"notice:{notice}:still_interested")) and len(reply_rows(scene, operation)) == 1
    fresh = a_notice(scene, operation, kind="quote_followup")
    for action in ("log_payment", "cancel_sale", "understood"):
        assert "ya no está vigente" in text_of(scene.say(button=f"notice:{fresh}:{action}"))
    paying = a_notice(scene, a_sale(scene), kind="payment_overdue")
    for action in ("still_interested", "accepted", "fell_through"):
        assert "ya no está vigente" in text_of(scene.say(button=f"notice:{paying}:{action}"))
    assert len(reply_rows(scene, operation)) == 1 and scene.question_id() is None


def test_the_follow_up_of_someone_else_cannot_be_answered(scene):
    operation = a_quote_op(scene)
    other = make_salesperson(scene.conn, scene.tenant)
    theirs = a_notice(scene, operation, person=other, kind="quote_followup")
    assert "ya no está vigente" in text_of(scene.say(button=f"notice:{theirs}:fell_through")) and reply_rows(scene, operation) == [] and status_of(scene, theirs) == "sent"


# ---- the fourth message of the follow-up: "¿La cierro?" (CNV-04) ----

def test_close_quote_writes_the_answer_asks_the_reason_and_the_quote_is_lost_only_after_the_confirmation(scene):
    operation = a_quote_op(scene)
    notice = a_notice(scene, operation, kind="quote_followup", stage=4)
    asked = text_of(scene.say(button=f"notice:{notice}:close_quote"))
    assert "¿Por qué se cancela la cotización de Norma Beltrán Ríos a Los Cabos?" in asked and scene.model.calls == 0 and values(scene, operation, "status") == ("active",)
    assert reply_rows(scene, operation) == [(scene.person, str(notice), "close_quote", "ok")] and status_of(scene, notice) == "done"
    scene.model.will(answers(), reason(reason="Sin respuesta"))
    sent = scene.say("2")
    scene.say(button=proposal_button(sent, "ok"))
    assert values(scene, operation, "type", "status", "closure_reason") == ("quote", "lost", "Sin respuesta")


def test_keep_open_leaves_the_quote_open_writes_the_answer_and_says_nothing_more_will_be_asked(scene):
    operation = a_quote_op(scene)
    notice = a_notice(scene, operation, kind="quote_followup", stage=4)
    assert text_of(scene.say(button=f"notice:{notice}:keep_open")) == "Va, la dejo abierta. Ya no te aviso más de esta cotización."
    assert reply_rows(scene, operation) == [(scene.person, str(notice), "keep_open", "ok")] and status_of(scene, notice) == "done" and values(scene, operation, "type", "status") == ("quote", "active")


def test_the_fourth_message_has_only_its_two_buttons_and_the_first_three_do_not_have_them(scene):
    operation = a_quote_op(scene)
    ask = a_notice(scene, operation, kind="quote_followup", stage=4)
    for action in ("still_interested", "accepted", "fell_through", "understood"):
        assert "ya no está vigente" in text_of(scene.say(button=f"notice:{ask}:{action}"))
    early = a_notice(scene, operation, kind="quote_followup", stage=2)
    for action in ("close_quote", "keep_open"):
        assert "ya no está vigente" in text_of(scene.say(button=f"notice:{early}:{action}"))
    assert reply_rows(scene, operation) == [] and scene.question_id() is None


# ---- the notice of a draft with no reply (PED-07): Retomar and Descartar ----

def a_draft_op(scene, owner=None):
    from staff_bot_v2 import drafts
    from staff_bot_v2.operation_data import Kind, OperationData
    return drafts.create_draft(scene.conn, scene.tenant, owner or scene.person, OperationData(kind=Kind.QUOTE, primary_passenger="Julián Rivas", destination="Cancún")).id


def a_draft_notice(scene, draft, person=None, stage=1, status="sent"):
    row = scene.conn.execute(
        "INSERT INTO notifications (tenant_id, vendedor_id, type, draft_id, expires_at, expires_local, stage, status) VALUES (%s, %s, 'draft_no_response', %s, now(), now()::timestamp, %s, %s) RETURNING id",
        (scene.tenant, person or scene.person, draft, stage, status)).fetchone()
    scene.conn.commit()
    return row[0]


def draft_status(scene, draft):
    return scene.conn.execute("SELECT status FROM drafts WHERE id = %s", (draft,)).fetchone()[0]


@pytest.mark.parametrize("stage", [1, 3, 6])
def test_retomar_asks_about_the_draft_again_from_where_it_was_without_the_model_and_closes_the_notice(scene, stage):
    draft = a_draft_op(scene)
    notice = a_draft_notice(scene, draft, stage=stage)
    asked = text_of(scene.say(button=f"notice:{notice}:resume"))
    assert asked == "Ya tengo la cotización de Julián Rivas a Cancún. Me falta la fecha de salida, la fecha de regreso y el precio total del viaje, para todos. Mándamelo en un solo mensaje." and scene.model.calls == 0
    assert status_of(scene, notice) == "done" and draft_status(scene, draft) == "open" and scene.question_id() is not None


def test_descartar_discards_the_draft_its_question_and_registers_nothing(scene):
    draft = a_draft_op(scene)
    notice = a_draft_notice(scene, draft)
    scene.say(button=f"notice:{notice}:resume")                                                      # a question is open for it
    again = a_draft_notice(scene, draft, stage=3)
    before = scene.conn.execute("SELECT count(*) FROM operations WHERE tenant_id = %s", (scene.tenant,)).fetchone()[0]
    assert text_of(scene.say(button=f"notice:{again}:discard")) == "Descarté la cotización de Julián Rivas. No registré nada."
    assert draft_status(scene, draft) == "discarded" and status_of(scene, again) == "done" and scene.question_id() is None
    assert scene.conn.execute("SELECT count(*) FROM operations WHERE tenant_id = %s", (scene.tenant,)).fetchone()[0] == before and scene.model.calls == 0


def test_descartar_also_discards_the_summary_that_was_waiting_for_its_confirmation(scene):
    draft = a_draft_op(scene)
    proposal = scene.conn.execute("INSERT INTO proposals (tenant_id, vendedor_id, action, data, status, expires_at, draft_id) VALUES (%s, %s, 'register_quote', '{}', 'pending', now() + interval '1 day', %s) RETURNING id",
                                  (scene.tenant, scene.person, draft)).fetchone()[0]
    scene.conn.commit()
    scene.say(button=f"notice:{a_draft_notice(scene, draft)}:discard")
    assert scene.conn.execute("SELECT status FROM proposals WHERE id = %s", (proposal,)).fetchone()[0] == "discarded"


def test_a_draft_notice_answers_once_and_only_for_a_draft_that_is_still_open_and_its_own(scene):
    draft = a_draft_op(scene)
    notice = a_draft_notice(scene, draft)
    scene.say(button=f"notice:{notice}:resume")
    assert "ya no está vigente" in text_of(scene.say(button=f"notice:{notice}:discard")) and draft_status(scene, draft) == "open"
    other = make_salesperson(scene.conn, scene.tenant)
    theirs = a_draft_notice(scene, draft, person=other)
    assert "ya no está vigente" in text_of(scene.say(button=f"notice:{theirs}:discard")) and draft_status(scene, draft) == "open"
    closed = a_draft_op(scene)
    scene.conn.execute("UPDATE drafts SET status = 'confirmed' WHERE id = %s", (closed,))
    scene.conn.commit()
    for action in ("resume", "discard"):
        assert "ya no está vigente" in text_of(scene.say(button=f"notice:{a_draft_notice(scene, closed)}:{action}"))
    assert draft_status(scene, closed) == "confirmed"


def test_a_draft_notice_has_only_its_two_buttons_and_the_other_notices_do_not_have_them(scene):
    draft = a_draft_op(scene)
    notice = a_draft_notice(scene, draft)
    for action in ("understood", "log_payment", "cancel_sale", "still_interested", "accepted", "fell_through", "close_quote", "keep_open"):
        assert "ya no está vigente" in text_of(scene.say(button=f"notice:{notice}:{action}"))
    assert status_of(scene, notice) == "sent" and draft_status(scene, draft) == "open"
    paying = a_notice(scene, a_sale(scene), kind="payment_overdue")
    for action in ("resume", "discard"):
        assert "ya no está vigente" in text_of(scene.say(button=f"notice:{paying}:{action}"))


# ---- «Se cayó» and «Sí, cerrarla» are about the TRIP: they close its other open options too (document 17, «A trip is followed once», step 11) ----

def a_trip_with_two_options(scene, second_owner=None):
    first = a_quote_op(scene)
    second = a_quote_op(scene, owner=second_owner or scene.person)
    scene.conn.execute("UPDATE operations SET alternative_of = %s WHERE id = %s", (first, second))   # the second is another option of the first's trip
    scene.conn.commit()
    return first, second


def test_fell_through_on_a_trip_closes_every_open_option_with_one_confirmation(scene):
    first, second = a_trip_with_two_options(scene)
    older = a_notice(scene, first, kind="quote_followup", status="pending")                          # the older option's own waiting notice goes away with it
    notice = a_notice(scene, second, kind="quote_followup")
    scene.say(button=f"notice:{notice}:fell_through")
    scene.model.will(answers(), reason(reason="Sin respuesta"))
    sent = scene.say("2")
    shown = text_of(sent)
    assert "cerrar las 2 opciones de este viaje" in shown and "¿Las cierro así?" in shown and sent[-1][0] == "buttons"
    assert values(scene, first, "status") == ("active",) and values(scene, second, "status") == ("active",)          # nothing before the tap
    done = text_of(scene.say(button=proposal_button(sent, "ok")))
    assert "Marqué como perdidas las 2 cotizaciones" in done
    assert values(scene, first, "status", "closure_reason") == ("lost", "Sin respuesta") and values(scene, second, "status", "closure_reason") == ("lost", "Sin respuesta")
    assert status_of(scene, older) == "dismissed"


def test_close_quote_of_the_fourth_message_also_closes_the_trip(scene):
    first, second = a_trip_with_two_options(scene)
    notice = a_notice(scene, second, kind="quote_followup", stage=4)
    scene.say(button=f"notice:{notice}:close_quote")
    scene.model.will(answers(), reason(reason="Sin respuesta"))
    sent = scene.say("2")
    scene.say(button=proposal_button(sent, "ok"))
    assert values(scene, first, "status") == ("lost",) and values(scene, second, "status") == ("lost",)


def test_an_option_of_somebody_else_stays_open_unless_the_person_is_the_franchise_owner(scene):
    other = make_salesperson(scene.conn, scene.tenant)
    first, second = a_trip_with_two_options(scene, second_owner=scene.person)
    scene.conn.execute("UPDATE operations SET vendedor_id = %s WHERE id = %s", (other, first))
    scene.conn.commit()
    notice = a_notice(scene, second, kind="quote_followup")
    scene.say(button=f"notice:{notice}:fell_through")
    scene.model.will(answers(), reason(reason="Sin respuesta"))
    sent = scene.say("2")
    assert "¿La cancelo así?" in text_of(sent)                                                       # only their own: the single closing
    scene.say(button=proposal_button(sent, "ok"))
    assert values(scene, second, "status") == ("lost",) and values(scene, first, "status") == ("active",)


def test_the_franchise_owner_closes_the_options_of_the_others_too(conn, tmp_path):
    from staff_bot_v2.tests.test_turn import Scene
    scene = Scene(conn, tmp_path, owner=True)
    other = make_salesperson(conn, scene.tenant)
    first, second = a_trip_with_two_options(scene)
    conn.execute("UPDATE operations SET vendedor_id = %s WHERE id = %s", (other, first))
    conn.commit()
    notice = a_notice(scene, second, kind="quote_followup")
    scene.say(button=f"notice:{notice}:fell_through")
    scene.model.will(answers(), reason(reason="Sin respuesta"))
    sent = scene.say("2")
    scene.say(button=proposal_button(sent, "ok"))
    assert values(scene, first, "status") == ("lost",) and values(scene, second, "status") == ("lost",)


def test_corregir_and_descartar_on_a_trip_closing_write_nothing(scene):
    first, second = a_trip_with_two_options(scene)
    notice = a_notice(scene, second, kind="quote_followup")
    scene.say(button=f"notice:{notice}:fell_through")
    scene.model.will(answers(), reason(reason="Sin respuesta"))
    sent = scene.say("2")
    assert "no las cierro" in text_of(scene.say(button=proposal_button(sent, "fix")))
    assert values(scene, first, "status") == ("active",) and values(scene, second, "status") == ("active",)


def test_a_lone_quote_and_an_overdue_sale_keep_the_single_closing(scene):
    operation = a_quote_op(scene)
    notice = a_notice(scene, operation, kind="quote_followup")
    scene.say(button=f"notice:{notice}:fell_through")
    scene.model.will(answers(), reason(reason="Sin respuesta"))
    assert "¿La cancelo así?" in text_of(scene.say("2"))


# ---- an old notice's buttons on a quote that is no longer an open quote (audit of 2026-10-21) ----

def lost(scene, operation):
    scene.conn.execute("UPDATE operations SET status = 'lost', closure_reason = 'Desistió', version = version + 1 WHERE id = %s", (operation,))
    scene.conn.commit()


@pytest.mark.parametrize("action", ["still_interested", "accepted", "fell_through"])
def test_the_buttons_of_a_delivered_follow_up_do_nothing_once_the_quote_is_closed(scene, action):
    operation = a_quote_op(scene)
    notice = a_notice(scene, operation, kind="quote_followup", status="sent")
    lost(scene, operation)
    said = text_of(scene.say(button=f"notice:{notice}:{action}"))
    assert "esa cotización ya está perdida" in said and "Anotado" not in said
    assert reply_rows(scene, operation) == [] and status_of(scene, notice) == "dismissed"            # nothing written on a closed quote, and the notice is gone
    assert "ya no está vigente" in text_of(scene.say(button=f"notice:{notice}:{action}"))            # a second tap says so


def test_the_buttons_of_a_follow_up_say_when_the_quote_became_a_sale(scene):
    operation = a_sale(scene)                                                                              # a converted quote is a sale that is still active
    notice = a_notice(scene, operation, kind="quote_followup", status="sent")
    assert "ya es una venta" in text_of(scene.say(button=f"notice:{notice}:still_interested")) and reply_rows(scene, operation) == []
