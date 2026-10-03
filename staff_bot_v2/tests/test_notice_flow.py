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


def a_notice(scene, operation, person=None, kind="payment_overdue", status="sent"):
    row = scene.conn.execute(
        "INSERT INTO notifications (tenant_id, vendedor_id, type, operation_id, expires_at, expires_local, stage, status) VALUES (%s, %s, %s, %s, now(), now()::timestamp, 1, %s) RETURNING id",
        (scene.tenant, person or scene.person, kind, operation, status)).fetchone()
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
