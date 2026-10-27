# -*- coding: utf-8 -*-
"""«¿Te redacto el mensaje para el cliente?» (`client_message`, document 17): the offer that follows «Sigue interesado», the message the model writes when the person says yes, and what the code refuses to let through."""
import pytest

from staff_bot_v2 import client_message, llm, spend
from staff_bot_v2.client_message import COULD_NOT, GONE, MessageText, NOT_ALLOWED, acceptable, button_id
from staff_bot_v2.nodes.shortcuts import DRAFT_ID
from staff_bot_v2.tests._factories import make_salesperson, make_tenant
from staff_bot_v2.tests.test_convert_quote import quote
from staff_bot_v2.tests.test_notice_flow import a_notice, a_quote_op, reply_rows, status_of
from staff_bot_v2.tests.test_payment_flow import text_of
from staff_bot_v2.tests.test_register_flow import conn  # noqa: F401
from staff_bot_v2.tests.test_turn import scene  # noqa: F401

GOOD = "Hola Norma, ¿cómo estás? ¿Pudiste ver la cotización a Los Cabos que te mandé? Cualquier duda o cambio que quieras, aquí estoy. Test, Other franchise"


def offered(scene, **kw):
    operation = a_quote_op(scene, **kw)
    notice = a_notice(scene, operation, kind="quote_followup")
    sent = scene.say(button=f"notice:{notice}:still_interested")
    return operation, notice, sent


def tap(scene, operation, answer, **kw):
    return scene.say(button=button_id("quote_followup", operation, answer), **kw)


# ---- the offer ----

def test_still_interested_closes_the_notice_as_before_and_asks_whether_to_write_the_message(scene):
    operation, notice, sent = offered(scene)
    [(kind, body)] = sent
    assert kind == "buttons" and body["body"] == "Anotado: sigue interesado. Te vuelvo a avisar en 3 días.\n\n¿Te redacto un mensaje para Norma?"
    assert [(b["id"], b["label"]) for b in body["buttons"]] == [(f"draft:quote_followup:{operation}:yes", "Sí, redáctalo"), (f"draft:quote_followup:{operation}:no", "No, gracias")]
    assert all(len(b["label"]) <= 20 and len(b["id"]) <= 200 for b in body["buttons"])
    assert reply_rows(scene, operation) == [(scene.person, str(notice), "still_interested", "ok")] and status_of(scene, notice) == "done" and scene.model.calls == 0


def test_the_third_notice_keeps_its_own_sentence_before_the_question(scene):
    notice = a_notice(scene, a_quote_op(scene), kind="quote_followup", stage=3)
    assert "Anotado: sigue interesado. En 3 días te pregunto si la cierro.\n\n¿Te redacto un mensaje para Norma?" in text_of(scene.say(button=f"notice:{notice}:still_interested"))


# ---- yes: the message ----

def test_yes_sends_the_message_alone_so_it_can_be_copied_and_the_sale_is_untouched(scene):
    operation, _, _ = offered(scene)
    scene.model.will(MessageText(text=GOOD))
    sent = tap(scene, operation, "yes")
    assert [(kind, body["body"]) for kind, body in sent] == [("text", GOOD)] and scene.model.calls == 1
    assert scene.conn.execute("SELECT type, status, quoted_price FROM operations WHERE id = %s", (operation,)).fetchone()[:2] == ("quote", "active")


def test_the_model_sees_the_first_name_the_destination_and_the_agency_and_never_the_price_the_commission_or_the_phone(scene):
    operation, _, _ = offered(scene, commission="3000", phone="+525512345678")
    scene.model.will(MessageText(text=GOOD))
    tap(scene, operation, "yes")
    shown = scene.model.shown[-1]
    assert '"first_name": "Norma"' in shown and '"destination": "Los Cabos"' in shown and "Other franchise" in shown
    for secret in ("50000", "50,000", "3000", "3,000", "5512345678", "Beltrán"):
        assert secret not in shown


@pytest.mark.parametrize("text", [
    "Hola Norma, mira la cotización en https://ejemplo.com/cotizacion y dime.",             # a link
    "Hola Norma, la cotización a Los Cabos queda en $50,000.",                              # an amount
    "Hola Norma, te la dejo en 50000 pesos.",                                               # a number the facts do not have
    "Hola Norma, tengo una comisión especial para ti.",                                     # the agency's, not the client's
    "Hola Norma, te hago un descuento si decides hoy.",                                     # a promise nobody gave
    "*Hola* Norma, ¿cómo vas con la cotización?",                                           # bold
    "- Hola Norma\n- ¿cómo vas?",                                                           # a list
    "Hola Norma. " * 80,                                                                    # longer than a message
    "",
])
def test_a_text_that_does_not_pass_the_checks_is_never_sent_and_the_person_is_told_it_could_not_be_written(scene, text):
    operation, _, _ = offered(scene)
    scene.model.will(MessageText(text=text))
    assert text_of(tap(scene, operation, "yes")) == COULD_NOT


def test_a_model_that_cannot_fill_the_answer_gets_the_same_fixed_reply(scene):
    operation, _, _ = offered(scene)
    scene.model.will(llm.InvalidOutputError("no"), llm.InvalidOutputError("no"))
    assert text_of(tap(scene, operation, "yes")) == COULD_NOT


def test_a_date_that_is_in_the_facts_may_appear_in_the_message(scene):
    operation, _, _ = offered(scene)                  # the helper's quote departs on 20 dic 2026 and returns on 27 dic 2026
    scene.model.will(MessageText(text="Hola Norma, ¿pudiste ver la cotización a Los Cabos del 20 al 27 de diciembre? Con gusto la ajustamos. Test, Other franchise"))
    assert "del 20 al 27 de diciembre" in text_of(tap(scene, operation, "yes"))


def test_acceptable_wants_every_number_to_be_one_of_the_facts():
    facts = {"departs": "20 dic 2026", "days_without_an_answer": 4}
    assert acceptable("Hola, ¿viste lo del 20 de diciembre de 2026?", facts)
    assert not acceptable("Hola, ¿viste lo del 21 de diciembre?", facts)


# ---- no ----

def test_no_says_va_and_never_calls_the_model(scene):
    operation, _, _ = offered(scene)
    assert text_of(tap(scene, operation, "no")) == "Va." and scene.model.calls == 0


# ---- who may ask and when ----

def test_someone_who_may_only_see_their_own_cannot_have_a_message_written_for_somebody_elses_quote(scene):
    other = make_salesperson(scene.conn, scene.tenant)
    operation = a_quote_op(scene, owner=other)
    assert NOT_ALLOWED in text_of(tap(scene, operation, "yes")) and scene.model.calls == 0


def test_the_franchise_owner_may_have_a_message_written_for_anyones_quote(conn, tmp_path):
    from staff_bot_v2.tests.test_turn import Scene
    scene = Scene(conn, tmp_path, owner=True)
    operation = a_quote_op(scene, owner=make_salesperson(conn, scene.tenant))
    scene.model.will(MessageText(text=GOOD))
    assert text_of(tap(scene, operation, "yes")) == GOOD


def test_a_quote_that_is_closed_or_already_a_sale_gets_no_message(scene):
    closed = a_quote_op(scene)
    scene.conn.execute("UPDATE operations SET status = 'lost', closure_reason = 'Desistió' WHERE id = %s", (closed,))
    sale = quote(scene.conn, scene.tenant, scene.person, "Norma Beltrán Ríos", "Los Cabos", kind="sale", price="50000")   # a quote that became a sale keeps no quote to follow up
    scene.conn.commit()
    for operation in (closed, sale):
        assert GONE in text_of(tap(scene, operation, "yes"))
    assert scene.model.calls == 0


def test_an_operation_of_another_franchise_is_not_found_and_says_nothing_about_it(scene, conn):
    other = make_tenant(conn)
    stranger = make_salesperson(conn, other)
    foreign = quote(conn, other, stranger, "Cliente Ajeno", "Cancún", kind="quote", price="1000")
    sent = text_of(tap(scene, foreign, "yes"))
    assert GONE in sent and "Ajeno" not in sent and scene.model.calls == 0


def test_a_spent_budget_says_the_service_is_not_available_and_nothing_is_invented(scene, monkeypatch):
    operation, _, _ = offered(scene)

    def over(*args, **kwargs):
        raise spend.BudgetExceeded("tope")
    monkeypatch.setattr(client_message.spend, "call_model_with_spend", over)
    sent = text_of(tap(scene, operation, "yes"))
    assert "Hola Norma" not in sent and sent


# ---- the id ----

@pytest.mark.parametrize("button", ["draft:quote_followup:12:yes", "draft:quote_followup:12:no"])
def test_the_ids_of_the_question_are_the_ones_the_router_of_taps_reads(button):
    assert DRAFT_ID.fullmatch(button)


@pytest.mark.parametrize("button", ["draft:other:12:yes", "draft:quote_followup:x:yes", "draft:quote_followup:12:maybe", "draft:quote_followup:12", "draft:quote_followup:12:yes:extra"])
def test_a_made_up_id_is_a_stale_button_and_reaches_nothing(scene, button):
    assert "ya no" in text_of(scene.say(button=button)).lower() and scene.model.calls == 0


def test_the_kinds_asked_by_id_are_the_kinds_the_router_of_taps_matches_and_the_check_in_is_asked_by_its_notice():
    for kind in client_message.ID_KINDS:
        assert DRAFT_ID.fullmatch(button_id(kind, 1, "yes"))
    import re
    assert set(re.search(r"draft:\(([a-z_|]+)\)", DRAFT_ID.pattern).group(1).split("|")) == set(client_message.ID_KINDS)
    assert set(client_message.KINDS) == set(client_message.ID_KINDS) | {"checkin"}
