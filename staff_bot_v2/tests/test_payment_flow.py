# -*- coding: utf-8 -*-
"""The payments subgraph (document 10; rules PAG-01 to PAG-09): the checks over the model's reading, and whole conversations through the parent graph with a fake model."""
from datetime import date
from decimal import Decimal

import pytest

from staff_bot_v2.tests._factories import grant_permissions
from staff_bot_v2 import spend
from staff_bot_v2.contracts import AnswersPending as AP
from staff_bot_v2.nodes.classify_request import ClassifyRequestOutput
from staff_bot_v2.nodes.interpret_payment import PaymentReading, check_reading
from staff_bot_v2.tests._factories import make_salesperson
from staff_bot_v2.tests.test_convert_quote import quote
from staff_bot_v2.tests.test_payment_tools import pay, rows
from staff_bot_v2.tests.test_register_flow import conn, proposal_button  # noqa: F401
from staff_bot_v2.tests.test_query_flow import talking  # noqa: F401
from staff_bot_v2.tests.test_turn import PDF, TWICE, link_secret, scene  # noqa: F401


def reading(**kw) -> PaymentReading:
    base = dict(action="log", amount_words=None, amount=None, currency=None, date=None, equivalent_words=None, equivalent=None, settles_balance=False, refers_to_date=None, relative=False, scope=None)
    return PaymentReading(**{**base, **kw})


def route9(reference="Norma", answers=AP.NOT_APPLICABLE):
    return ClassifyRequestOutput(answers_pending=answers, requests=[9], special=None, operation_reference=reference)


def sale(scene, client="Norma Beltrán Ríos", destination="Los Cabos", **kw):
    return quote(scene.conn, scene.tenant, scene.person, client, destination, kind="sale", price=kw.pop("price", "50000"), **kw)


def answers():
    """The router's reading of a typed reply to an open question: it answers it (document 13)."""
    return ClassifyRequestOutput(answers_pending=AP.YES, requests=[], special=None, operation_reference=None)


def text_of(sent):
    return " / ".join(body.get("body", "") for _, body in sent)


def ten_thousand(**kw):
    return reading(amount_words="10 mil", amount="10000", **kw)


# ---- check_reading: the model proposes, the code decides ----

def test_an_amount_whose_words_are_not_in_the_message_is_thrown_away():
    assert check_reading(reading(amount_words="5 mil", amount="5000"), "Norma abonó 5 mil").amount == Decimal("5000")
    assert check_reading(reading(amount_words="5 mil", amount="5000"), "Norma abonó algo").amount is None          # invented: the message does not say it
    assert check_reading(reading(amount_words="$2,500", amount="2500"), "abonó $2,500 ayer").amount == Decimal("2500")


@pytest.mark.parametrize("value", ["0", "-5", "abc", "", "1e400", "999999999999"])
def test_an_amount_that_is_not_a_positive_number_within_reason_is_thrown_away(value):
    assert check_reading(reading(amount_words="5 mil", amount=value), "abonó 5 mil").amount is None


def test_paying_the_whole_balance_is_a_flag_and_an_amount_said_wins_over_it():
    assert check_reading(reading(settles_balance=True), "Norma liquidó").settles_balance is True
    assert check_reading(reading(settles_balance=True, amount_words="5 mil", amount="5000"), "liquidó con 5 mil").settles_balance is False
    assert check_reading(reading(action="correct", settles_balance=True), "x").settles_balance is False


@pytest.mark.parametrize("message,settles", [("Norma liquidó", True), ("ya terminó de pagar", True), ("pagó todo", True), ("cubrió el saldo", True), ("Norma abonó", False),
                                              ("abonó", False), ("depositó Julián", False)])
def test_the_whole_balance_flag_counts_only_when_the_message_says_it_was_paid_off(message, settles):
    """First measurement (2026-09-30): the model read a bare "abonó" as "paid it all", and the code would have taken the whole balance as the amount."""
    assert check_reading(reading(settles_balance=True), message).settles_balance is settles


def test_a_date_that_is_not_a_date_is_no_date_and_the_equivalent_needs_its_words_too():
    intent = check_reading(reading(date="ayer", equivalent_words="5,500 pesos", equivalent="5500", amount_words="300 dólares", amount="300", currency="USD"),
                           "abonó 300 dólares, que son 5,500 pesos")
    assert intent.pay_date is None and intent.equivalent == Decimal("5500") and intent.amount == Decimal("300") and intent.currency == "USD"
    assert check_reading(reading(equivalent_words="5,500", equivalent="5500"), "abonó 300 dólares").equivalent is None


# ---- a new payment (PAG-01 to PAG-03, PAG-09) ----

def test_a_payment_is_proposed_with_the_balance_that_would_remain_and_confirming_writes_it(scene):
    a = sale(scene)
    scene.model.will(route9(), ten_thousand())
    sent = scene.say("Norma abonó 10 mil")
    assert "Esto entendí del abono:" in text_of(sent) and "Monto: $10,000 MXN" in text_of(sent) and "Saldo después: $40,000 MXN" in text_of(sent)
    assert "Fecha: 29 sep 2026" in text_of(sent)                                                      # PAG-03: today is proposed and shown
    assert rows(scene.conn, a) == []                                                                   # PAG-01: nothing is written before the tap
    done = scene.say(button=proposal_button(sent, "ok"))
    assert text_of(done) == "Apunté el abono de $10,000 MXN a la venta de Norma Beltrán Ríos a Los Cabos. Faltan $40,000 MXN."
    assert [(r[1], r[3]) for r in rows(scene.conn, a)] == [(Decimal("10000.00"), "active")] and scene.model.calls == 2


def test_the_date_said_is_the_date_recorded(scene):
    a = sale(scene)
    scene.model.will(route9(), ten_thousand(date="2026-09-25"))
    sent = scene.say("Norma abonó 10 mil el 25")
    assert "Fecha: 25 sep 2026" in text_of(sent)
    scene.say(button=proposal_button(sent, "ok"))
    with scene.conn.cursor() as cur:
        cur.execute("SELECT date FROM payments WHERE operation_id = %s", (a,))
        assert cur.fetchone()[0] == date(2026, 9, 25)


def test_a_date_in_the_future_is_not_a_payment_made_so_it_is_asked(scene):
    sale(scene)
    scene.model.will(route9(), ten_thousand(date="2026-10-20"))
    sent = scene.say("Norma abonó 10 mil el 20 de octubre")
    assert "Me falta la fecha del abono" in text_of(sent) and scene.question_id() is not None


def test_a_payment_larger_than_the_balance_warns_shows_a_credit_and_is_not_blocked(scene):
    a = sale(scene, price="8000")
    scene.model.will(route9(), ten_thousand())
    sent = scene.say("Norma abonó 10 mil")
    assert "Saldo a favor del cliente: $2,000 MXN" in text_of(sent)
    done = scene.say(button=proposal_button(sent, "ok"))
    assert "Queda un saldo a favor de $2,000 MXN." in text_of(done) and len(rows(scene.conn, a)) == 1


def test_a_payment_that_settles_the_balance_says_the_sale_is_paid_off(scene):
    a = sale(scene, price="10000")
    scene.model.will(route9(), ten_thousand())
    sent = scene.say("Norma abonó 10 mil")
    assert "Con esto la venta queda liquidada" in text_of(sent)
    assert "Con eso queda liquidada." in text_of(scene.say(button=proposal_button(sent, "ok"))) and len(rows(scene.conn, a)) == 1


def test_paying_the_whole_balance_takes_the_amount_from_the_stored_balance_not_from_the_model(scene):
    a = sale(scene, price="50000")
    pay(scene.conn, scene.tenant, scene.person, a, "12500")
    scene.model.will(route9(), reading(settles_balance=True))
    sent = scene.say("Norma liquidó")
    assert "Monto: $37,500 MXN" in text_of(sent) and "queda liquidada" in text_of(sent)
    scene.say(button=proposal_button(sent, "ok"))
    assert [r[1] for r in rows(scene.conn, a) if r[3] == "active"] == [Decimal("12500.00"), Decimal("37500.00")]   # the amount is the code's: the model answered with none


def test_an_already_settled_sale_says_so_instead_of_proposing_a_zero_payment(scene):
    a = sale(scene, price="10000")
    pay(scene.conn, scene.tenant, scene.person, a, "10000")
    scene.model.will(route9(), reading(settles_balance=True))
    assert "ya está liquidada" in text_of(scene.say("Norma liquidó"))


def test_an_identical_payment_is_a_question_not_a_block(scene):
    a = sale(scene)
    pay(scene.conn, scene.tenant, scene.person, a, "10000", pay_date=date(2026, 9, 29))
    scene.model.will(route9(), ten_thousand())
    sent = scene.say("Norma abonó 10 mil")
    assert "Ojo: ya hay un abono igual de $10,000 MXN el 29 sep 2026. Si es otro, confírmalo." in text_of(sent) and sent[-1][0] == "buttons"
    scene.say(button=proposal_button(sent, "ok"))
    assert len(rows(scene.conn, a)) == 2                                                               # confirmed: it IS another one


# ---- what is missing is asked, combined (PAG-02, document 15 rule 4) ----

def test_without_an_amount_it_asks_and_the_answer_is_read_alone_and_fills_the_amount(scene):
    a = sale(scene)
    scene.model.will(route9(), reading())
    asked = scene.say("Norma abonó")
    assert "Abono a la venta de Norma Beltrán Ríos. Me falta el monto del abono. Mándamelo en un solo mensaje." in text_of(asked)
    scene.model.will(answers(), ten_thousand())
    sent = scene.say("10 mil")
    assert "Monto: $10,000 MXN" in text_of(sent) and 'Message: "10 mil"' in scene.model.shown[-1] and "Norma abonó" not in scene.model.shown[-1] and scene.model.calls == 4
    scene.say(button=proposal_button(sent, "ok"))
    assert len(rows(scene.conn, a)) == 1


def test_a_payment_in_another_currency_asks_what_it_is_worth_and_keeps_both(scene):
    a = sale(scene)
    scene.model.will(route9(), reading(amount_words="300 dólares", amount="300", currency="USD"))
    asked = scene.say("Norma abonó 300 dólares")
    assert "a cuántos MXN equivale (USD)" in text_of(asked)
    scene.model.will(answers(), reading(amount_words="300 dólares", amount="300", currency="USD", equivalent_words="5,500 pesos", equivalent="5500"))
    sent = scene.say("son 5,500 pesos")
    assert "Monto: $300 USD (equivale a $5,500 MXN)" in text_of(sent) and "Saldo después: $44,500 MXN" in text_of(sent)
    scene.say(button=proposal_button(sent, "ok"))
    row = rows(scene.conn, a)[0]
    assert (row[1], row[2], row[5], row[6]) == (Decimal("5500.00"), "MXN", Decimal("300.00"), "USD")


def test_an_amount_the_model_made_up_is_dropped_and_asked(scene):
    sale(scene)
    scene.model.will(route9(), reading(amount_words="7 mil", amount="7000"))                          # the message never said 7 mil
    assert "Me falta el monto del abono" in text_of(scene.say("Norma abonó algo"))


# ---- which sale (PAG-05) ----

def test_with_no_name_and_nothing_in_focus_it_asks_among_the_latest_sales_and_the_choice_goes_on(scene):
    a = sale(scene)
    sale(scene, "Pedro Luna Soto", "Oaxaca")
    scene.model.will(route9(reference=None))
    asked = scene.say("abonó 10 mil")
    assert "¿A cuál venta le apunto el abono?" in text_of(asked) and scene.model.calls == 1           # nothing read yet: the sale first
    scene.model.will(ten_thousand())
    sent = scene.say(button=next(b["id"] for b in asked[-1][1]["buttons"] if "Norma" in b["label"]))
    assert "Venta: Norma Beltrán Ríos a Los Cabos" in text_of(sent)
    scene.say(button=proposal_button(sent, "ok"))
    assert len(rows(scene.conn, a)) == 1


def test_several_operations_with_that_name_are_asked_about_and_a_quote_is_said_to_be_one(scene):
    sale(scene, "Julián Rivas Carmona", "Cancún")
    sale(scene, "Julián Soto Vega", "Mérida")
    scene.model.will(route9(reference="Julián"))
    asked = scene.say("Julián abonó 10 mil")
    assert "¿A cuál venta le apunto el abono?" in text_of(asked) and "Rivas" in text_of(asked) and "Soto" in text_of(asked)


def test_a_quote_gets_no_payments_and_is_told_to_convert_it_first(scene):
    a = quote(scene.conn, scene.tenant, scene.person, "Marisol Ruiz Vega", "Cancún")
    scene.model.will(route9(reference="Marisol"))
    assert "es una cotización, no una venta. Conviértela en venta primero" in text_of(scene.say("Marisol abonó 10 mil")) and rows(scene.conn, a) == []
    assert scene.model.calls == 1                                                                      # refused before reading anything


def test_a_cancelled_sale_accepts_no_payments(scene):
    a = sale(scene)
    with scene.conn.cursor() as cur:
        cur.execute("UPDATE operations SET status = 'cancelled', closure_reason = 'Otro' WHERE id = %s", (a,))
    scene.conn.commit()
    scene.model.will(route9())
    assert "está cancelada y no acepta abonos" in text_of(scene.say("Norma abonó 10 mil"))


def test_any_salesperson_of_the_franchise_logs_a_payment_on_a_colleagues_sale(scene):
    """Decided by Edgar (2026-09-30). Since the permissions of document 44 «any salesperson» means any who may see the franchise's trips (`see_all`): without it the colleague's sale is not found."""
    colleague = make_salesperson(scene.conn, scene.tenant)
    a = quote(scene.conn, scene.tenant, colleague, "Pedro Luna Soto", "Oaxaca", kind="sale")
    scene.model.will(route9(reference="Pedro"))
    assert "No encontré esa venta" in text_of(scene.say("Pedro abonó 10 mil")) and len(rows(scene.conn, a)) == 0      # no switch: not found, nothing written
    grant_permissions(scene.conn, scene.person, see_all=True)
    scene.model.will(route9(reference="Pedro"), ten_thousand())
    sent = scene.say("Pedro abonó 10 mil")
    scene.say(button=proposal_button(sent, "ok"))
    assert len(rows(scene.conn, a)) == 1


def test_nobody_named_says_it_was_not_found(scene):
    scene.model.will(route9(reference="Marisol Ortega"))
    assert "No encontré esa venta" in text_of(scene.say("Marisol Ortega abonó 10 mil"))


# ---- confirming (document 14) ----

def test_discarding_writes_nothing(scene):
    a = sale(scene)
    scene.model.will(route9(), ten_thousand())
    sent = scene.say("Norma abonó 10 mil")
    assert "la descarté" in text_of(scene.say(button=proposal_button(sent, "no"))) and rows(scene.conn, a) == []


def test_the_second_tap_says_it_was_already_recorded_and_writes_nothing_more(scene):
    a = sale(scene)
    scene.model.will(route9(), ten_thousand())
    sent = scene.say("Norma abonó 10 mil")
    button = proposal_button(sent, "ok")
    scene.say(button=button)
    second = scene.say(button=button)
    assert "ya estaba apuntado. No lo dupliqué." in text_of(second) and len(rows(scene.conn, a)) == 1


def test_a_sale_cancelled_between_the_summary_and_the_tap_is_not_paid_and_the_person_is_told_why(scene):
    a = sale(scene)
    scene.model.will(route9(), ten_thousand())
    sent = scene.say("Norma abonó 10 mil")
    with scene.conn.cursor() as cur:
        cur.execute("UPDATE operations SET status = 'cancelled', closure_reason = 'Otro', version = version + 1 WHERE id = %s", (a,))
    scene.conn.commit()
    assert "esa venta ya no acepta abonos" in text_of(scene.say(button=proposal_button(sent, "ok"))) and rows(scene.conn, a) == []


def test_a_typed_yes_confirms_the_newest_summary(scene):
    a = sale(scene)
    scene.model.will(route9(), ten_thousand())
    scene.say("Norma abonó 10 mil")
    from staff_bot_v2.nodes.classify_request import ClassifyRequestOutput as C
    scene.model.will(C(answers_pending=AP.YES, requests=[], special=None, operation_reference=None))
    scene.say("dale")
    assert len(rows(scene.conn, a)) == 1


def test_corregir_asks_what_is_wrong_and_the_answer_makes_a_new_proposal_without_writing(scene):
    a = sale(scene)
    scene.model.will(route9(), ten_thousand())
    sent = scene.say("Norma abonó 10 mil")
    asked = scene.say(button=proposal_button(sent, "fix"))
    assert "¿Qué quieres corregir?" in text_of(asked) and "fueron 4,500" in text_of(asked) and rows(scene.conn, a) == []
    scene.model.will(answers(), reading(amount_words="4,500", amount="4500"))
    again = scene.say("fueron 4,500")
    assert "Monto: $4,500 MXN" in text_of(again) and 'Message: "fueron 4,500"' in scene.model.shown[-1] and "Norma abonó 10 mil" not in scene.model.shown[-1]
    scene.say(button=proposal_button(again, "ok"))
    assert [r[1] for r in rows(scene.conn, a)] == [Decimal("4500.00")]


# ---- correcting a recorded payment (PAG-08) ----

def test_a_single_payment_is_corrected_with_the_before_and_after_and_the_balance_follows(scene):
    a = sale(scene)
    pay(scene.conn, scene.tenant, scene.person, a, "10000", pay_date=date(2026, 9, 27))
    scene.model.will(route9(), reading(action="correct", amount_words="4 mil", amount="4000"))
    sent = scene.say("el abono de Norma fueron 4 mil")
    assert "Esto entendí de la corrección de un abono:" in text_of(sent) and "Antes: $10,000 MXN del 27 sep 2026" in text_of(sent) and "Saldo después: $46,000 MXN" in text_of(sent)
    assert [r[3] for r in rows(scene.conn, a)] == ["active"]                                           # nothing changed yet
    done = scene.say(button=proposal_button(sent, "ok"))
    assert text_of(done) == "Corregí el abono de Norma Beltrán Ríos a Los Cabos: ahora es de $4,000 MXN (era de $10,000 MXN). Faltan $46,000 MXN."
    assert [(r[3], r[1]) for r in rows(scene.conn, a)] == [("corrected", Decimal("10000.00")), ("active", Decimal("4000.00"))]


def test_with_several_payments_the_one_dated_is_corrected_else_the_person_chooses(scene):
    a = sale(scene)
    pay(scene.conn, scene.tenant, scene.person, a, "10000", "k1", pay_date=date(2026, 9, 20))
    pay(scene.conn, scene.tenant, scene.person, a, "5000", "k2", pay_date=date(2026, 9, 28))
    scene.model.will(route9(), reading(action="correct", amount_words="4 mil", amount="4000", refers_to_date="2026-09-28"))
    sent = scene.say("el abono de ayer de Norma fueron 4 mil")
    assert "Antes: $5,000 MXN del 28 sep 2026" in text_of(sent)                                        # the one dated yesterday
    scene.model.will(route9(), reading(action="correct", amount_words="4 mil", amount="4000", scope="payment"))
    asked = scene.say("el abono de Norma fueron 4 mil")
    assert "tiene varios abonos. ¿Cuál corrijo?" in text_of(asked) and "$10,000 MXN" in text_of(asked) and "$5,000 MXN" in text_of(asked)
    chosen = scene.say(button=next(b["id"] for b in asked[-1][1]["buttons"] if b["label"] == "$10,000 MXN"))
    assert "Antes: $10,000 MXN del 20 sep 2026" in text_of(chosen) and scene.model.calls == 4        # the choice did not read the message again
    scene.say(button=proposal_button(chosen, "ok"))
    assert sorted(r[1] for r in rows(scene.conn, a) if r[3] == "active") == [Decimal("4000.00"), Decimal("5000.00")]


def test_correcting_in_a_sale_with_no_payments_says_so(scene):
    sale(scene)
    scene.model.will(route9(), reading(action="correct", amount_words="4 mil", amount="4000"))
    assert "no tiene abonos registrados" in text_of(scene.say("el abono de Norma fueron 4 mil"))


def test_correcting_to_the_same_value_says_there_is_nothing_to_correct(scene):
    a = sale(scene)
    pay(scene.conn, scene.tenant, scene.person, a, "10000", pay_date=date(2026, 9, 29))
    scene.model.will(route9(), reading(action="correct", amount_words="10 mil", amount="10000"))
    assert "ya está así" in text_of(scene.say("el abono de Norma fueron 10 mil"))


def test_a_correction_with_no_new_value_asks_for_it(scene):
    a = sale(scene)
    pay(scene.conn, scene.tenant, scene.person, a)
    scene.model.will(route9(), reading(action="correct"))
    assert "¿Cuál es el monto o la fecha correctos?" in text_of(scene.say("corrige el abono de Norma")) and len(rows(scene.conn, a)) == 1


def test_deleting_a_payment_is_not_done_over_whatsapp(scene):
    a = sale(scene)
    pay(scene.conn, scene.tenant, scene.person, a)
    scene.model.will(route9(), reading(action="delete"))
    assert "no borro abonos por aquí para que quede el historial. Sí puedo corregir" in text_of(scene.say("borra el abono de Norma")) and len(rows(scene.conn, a)) == 1


# ---- the rest ----

def test_a_payment_is_about_the_sale_just_discussed_when_no_name_is_said(scene):
    from langgraph.checkpoint.memory import InMemorySaver
    from staff_bot_v2.tests.test_turn import BASE
    from staff_bot_v2.turn import make_turn_graph
    a = sale(scene)
    sale(scene, "Pedro Luna Soto", "Oaxaca")
    graph = make_turn_graph(lambda: scene.conn, scene.model, scene.storage, base_url=BASE).compile(checkpointer=InMemorySaver())
    config = {"configurable": {"thread_id": "focus"}}

    class Threaded:
        def invoke(self, inp, **_):
            return graph.invoke(inp, config)
    scene.graph = Threaded()
    scene.model.will(route9(), ten_thousand())
    scene.say("Norma abonó 10 mil")
    assert graph.get_state(config).values["active_operation"] == a
    scene.model.will(route9(reference=None), reading(amount_words="2 mil", amount="2000"))
    sent = scene.say("y 2 mil más")
    assert "Venta: Norma Beltrán Ríos a Los Cabos" in text_of(sent) and scene.question_id() is None


def test_a_reading_the_model_cannot_fill_asks_the_person_instead_of_guessing(scene):
    a = sale(scene)
    scene.model.will(route9(), *TWICE)
    assert "No estoy seguro" in text_of(scene.say("Norma algo")) and rows(scene.conn, a) == []


def test_a_spent_budget_while_reading_is_said_and_nothing_is_written(scene):
    a = sale(scene)
    scene.model.will(route9(), spend.BudgetExceeded("daily cap"))
    assert "Algo falló de mi lado" in text_of(scene.say("Norma abonó 10 mil")) and rows(scene.conn, a) == []


def test_the_model_only_sees_the_message_the_sales_currency_and_what_is_owed_never_other_operations(scene):
    a = sale(scene, price="50000")
    sale(scene, "Pedro Luna Soto", "Oaxaca", price="99999")
    pay(scene.conn, scene.tenant, scene.person, a, "10000")
    scene.model.will(route9(), ten_thousand())
    scene.say("Norma abonó 10 mil")
    seen = scene.model.shown[1]
    assert "Still owed on the sale: 40000.00 MXN" in seen and "Pedro" not in seen and "99999" not in seen and "Oaxaca" not in seen


def test_a_payment_writes_nothing_else_in_the_sale(scene):
    a = sale(scene)
    with scene.conn.cursor() as cur:
        cur.execute("SELECT version, sale_price, commission, status FROM operations WHERE id = %s", (a,))
        before = cur.fetchone()
    scene.model.will(route9(), ten_thousand())
    sent = scene.say("Norma abonó 10 mil")
    scene.say(button=proposal_button(sent, "ok"))
    with scene.conn.cursor() as cur:
        cur.execute("SELECT version, sale_price, commission, status FROM operations WHERE id = %s", (a,))
        assert cur.fetchone() == before


# ---- the proof of payment (PAG-04; document 10, decision 5): kept while the summary waits, linked only when confirmed ----

PROOF = ("comprobante.pdf", "application/pdf", PDF)


def documents(scene):
    return scene.rows("SELECT type, status, operation_id, payment_id, file_name FROM documents WHERE tenant_id = %s ORDER BY id")


def test_a_proof_sent_with_the_payment_waits_as_a_pending_file_and_is_linked_to_the_payment_only_when_confirmed(scene):
    a = sale(scene)
    scene.model.will(route9(), ten_thousand())
    sent = scene.say("Norma abonó 10 mil", files=[PROOF])
    assert "Comprobante: comprobante.pdf (se guarda al confirmar)" in text_of(sent)
    assert documents(scene) == [("payment_proof", "pending", None, None, "comprobante.pdf")]              # kept, but linked to nothing yet
    done = scene.say(button=proposal_button(sent, "ok"))
    assert "Guardé el comprobante con el abono." in text_of(done)
    [(kind, status, operation_id, payment_id, _)] = documents(scene)
    assert (kind, status, operation_id) == ("payment_proof", "attached", a) and payment_id == rows(scene.conn, a)[0][0]


def test_discarding_the_payment_deletes_the_file_that_was_kept_for_it(scene):
    sale(scene)
    scene.model.will(route9(), ten_thousand())
    sent = scene.say("Norma abonó 10 mil", files=[PROOF])
    with scene.conn.cursor() as cur:
        cur.execute("SELECT storage_key FROM documents WHERE tenant_id = %s", (scene.tenant,))
        key = cur.fetchone()[0]
    assert scene.storage.get(scene.tenant, key)
    scene.say(button=proposal_button(sent, "no"))
    assert documents(scene) == []
    with pytest.raises(Exception):
        scene.storage.get(scene.tenant, key)                                                              # the object went with it


def test_a_proof_survives_the_question_that_comes_first(scene):
    a = sale(scene)
    scene.model.will(route9(), reading())
    asked = scene.say("Norma abonó", files=[PROOF])
    assert "Me falta el monto del abono" in text_of(asked) and len(documents(scene)) == 1 and documents(scene)[0][1] == "pending"
    scene.model.will(answers(), ten_thousand())
    sent = scene.say("10 mil")                                                                            # no file in this message
    assert "Comprobante: comprobante.pdf" in text_of(sent)
    scene.say(button=proposal_button(sent, "ok"))
    assert documents(scene)[0][1:3] == ("attached", a) and len(documents(scene)) == 1


def test_a_proof_survives_the_question_of_which_sale(scene):
    a = sale(scene)
    sale(scene, "Pedro Luna Soto", "Oaxaca")
    scene.model.will(route9(reference=None))
    asked = scene.say("abonó 10 mil", files=[PROOF])
    assert len(documents(scene)) == 1
    scene.model.will(ten_thousand())
    sent = scene.say(button=next(b["id"] for b in asked[-1][1]["buttons"] if "Norma" in b["label"]))
    scene.say(button=proposal_button(sent, "ok"))
    assert documents(scene)[0][1:3] == ("attached", a)


def test_the_same_file_already_in_the_sale_is_said_and_not_saved_twice(scene):
    a = sale(scene)
    scene.model.will(route9(), ten_thousand())
    first = scene.say("Norma abonó 10 mil", files=[PROOF])
    scene.say(button=proposal_button(first, "ok"))
    scene.model.will(route9(), reading(amount_words="2 mil", amount="2000"))
    sent = scene.say("Norma abonó 2 mil", files=[PROOF])
    assert "Ojo: ese comprobante ya está guardado en esta venta; no lo guardo otra vez." in text_of(sent)
    done = scene.say(button=proposal_button(sent, "ok"))
    assert "Guardé el comprobante" not in text_of(done) and len(documents(scene)) == 1 and len(rows(scene.conn, a)) == 2


def test_a_file_that_cannot_be_kept_is_said_and_the_payment_goes_on(scene):
    a = sale(scene)
    scene.model.will(route9(), ten_thousand())
    sent = scene.say("Norma abonó 10 mil", files=[("virus.exe", "application/x-msdownload", b"MZ")])
    assert "No guardé el comprobante" in text_of(sent) and "Esto entendí del abono" in text_of(sent) and documents(scene) == []
    scene.say(button=proposal_button(sent, "ok"))
    assert len(rows(scene.conn, a)) == 1


def test_only_the_first_of_several_files_is_the_proof_and_the_rest_are_said(scene):
    sale(scene)
    scene.model.will(route9(), ten_thousand())
    sent = scene.say("Norma abonó 10 mil", files=[PROOF, ("otro.pdf", "application/pdf", PDF + b"\n%2")])
    assert "Recibí 2 archivos y solo tomé el primero" in text_of(sent) and len(documents(scene)) == 1


def test_corregir_keeps_the_proof_for_the_new_proposal(scene):
    a = sale(scene)
    scene.model.will(route9(), ten_thousand())
    sent = scene.say("Norma abonó 10 mil", files=[PROOF])
    scene.say(button=proposal_button(sent, "fix"))
    assert len(documents(scene)) == 1 and documents(scene)[0][1] == "pending"                            # still there, waiting
    scene.model.will(answers(), reading(amount_words="4,500", amount="4500"))
    again = scene.say("fueron 4,500")
    assert "Comprobante: comprobante.pdf" in text_of(again)
    scene.say(button=proposal_button(again, "ok"))
    assert documents(scene)[0][1:3] == ("attached", a) and len(documents(scene)) == 1


def test_a_proof_sent_with_a_correction_is_linked_to_the_new_payment(scene):
    a = sale(scene)
    pay(scene.conn, scene.tenant, scene.person, a, "10000", pay_date=date(2026, 9, 29))
    scene.model.will(route9(), reading(action="correct", amount_words="4 mil", amount="4000"))
    sent = scene.say("el abono de Norma fueron 4 mil", files=[PROOF])
    scene.say(button=proposal_button(sent, "ok"))
    new = [r for r in rows(scene.conn, a) if r[3] == "active"][0][0]
    assert documents(scene)[0][1:4] == ("attached", a, new)


def test_a_payment_that_fails_to_be_written_leaves_its_proof_pending_not_linked(scene):
    a = sale(scene)
    scene.model.will(route9(), ten_thousand())
    sent = scene.say("Norma abonó 10 mil", files=[PROOF])
    with scene.conn.cursor() as cur:
        cur.execute("UPDATE operations SET status = 'cancelled', closure_reason = 'Otro', version = version + 1 WHERE id = %s", (a,))
    scene.conn.commit()
    scene.say(button=proposal_button(sent, "ok"))
    assert rows(scene.conn, a) == [] and documents(scene)[0][1:4] == ("pending", None, None)


# ---- a flow that continues keeps its path (document 10: "new payment" and "correct" are two paths; document 14: a correction goes back to the subgraph that asked) ----

def test_corregir_on_the_summary_of_a_NEW_payment_stays_a_new_payment_even_if_the_model_reads_the_combined_text_as_a_correction(scene):
    """The first real chat (2026-10-01): "Julian abono 15 mil" + Corregir + "Fueron 25 mil" answered "esa venta no tiene abonos registrados"."""
    a = sale(scene)
    scene.model.will(route9(), reading(amount_words="15 mil", amount="15000"))
    sent = scene.say("Norma abono 15 mil")
    scene.say(button=proposal_button(sent, "fix"))
    scene.model.will(answers(), reading(action="correct", amount_words="25 mil", amount="25000"))          # what the real model did with the combined text
    again = scene.say("Fueron 25 mil")
    assert "Esto entendí del abono:" in text_of(again) and "Monto: $25,000 MXN" in text_of(again) and "no tiene abonos" not in text_of(again)
    scene.say(button=proposal_button(again, "ok"))
    assert [(r[1], r[3]) for r in rows(scene.conn, a)] == [(Decimal("25000.00"), "active")]


def test_corregir_on_the_summary_of_a_correction_stays_a_correction(scene):
    a = sale(scene)
    pay(scene.conn, scene.tenant, scene.person, a, "10000", pay_date=date(2026, 9, 27))
    scene.model.will(route9(), reading(action="correct", amount_words="4 mil", amount="4000"))
    sent = scene.say("el abono de Norma fueron 4 mil")
    scene.say(button=proposal_button(sent, "fix"))
    scene.model.will(answers(), reading(action="log", amount_words="3 mil", amount="3000"))                # read as a NEW payment this time
    again = scene.say("fueron 3 mil")
    assert "Esto entendí de la corrección de un abono:" in text_of(again) and "Antes: $10,000 MXN" in text_of(again)


def test_a_question_about_what_a_new_payment_lacks_keeps_it_a_new_payment(scene):
    a = sale(scene)
    scene.model.will(route9(), reading())
    scene.say("Norma abonó")
    scene.model.will(answers(), reading(action="correct", amount_words="10 mil", amount="10000"))
    sent = scene.say("eran 10 mil")                                                                       # "eran" sounds like a correction
    assert "Esto entendí del abono:" in text_of(sent) and "no tiene abonos" not in text_of(sent)
    scene.say(button=proposal_button(sent, "ok"))
    assert len(rows(scene.conn, a)) == 1


def test_a_delete_request_is_still_recognised_inside_a_continued_flow(scene):
    a = sale(scene)
    scene.model.will(route9(), reading())
    scene.say("Norma abonó")
    scene.model.will(answers(), reading(action="delete"))
    assert "no borro abonos por aquí" in text_of(scene.say("mejor borra ese abono")) and rows(scene.conn, a) == []


# ---- "Conviértela en venta": the open quote in focus (found in the first real chat of payments: the bot had just said "conviértela en venta primero") ----

def converts(reference=None):
    return ClassifyRequestOutput(answers_pending=AP.NOT_APPLICABLE, requests=[3], special=None, operation_reference=reference)


def test_converting_a_quote_that_a_payment_was_refused_for_works_without_naming_it_again(talking):
    quote_id = quote(talking.conn, talking.tenant, talking.person, "Marisol Ruiz Vega", "Cancún")
    quote(talking.conn, talking.tenant, talking.person, "Pedro Luna Soto", "Oaxaca")             # another open quote: without a focus "it" would be ambiguous
    talking.model.will(route9(reference="Marisol"))
    assert "es una cotización, no una venta. Conviértela en venta primero" in text_of(talking.say("Marisol abono 5 mil"))
    assert talking.state_of()["active_operation"] == quote_id
    talking.model.will(converts())
    asked = talking.say("Conviértela en venta")
    assert "Convierto la cotización de Marisol Ruiz Vega a Cancún en venta." in text_of(asked) and "No lo hice" not in text_of(asked)
    assert talking.rows("SELECT type FROM operations WHERE tenant_id = %s AND id = " + str(quote_id)) == [("quote",)]      # nothing written before the yes


def test_a_message_that_names_another_quote_converts_that_one_and_not_the_one_in_focus(talking):
    marisol = quote(talking.conn, talking.tenant, talking.person, "Marisol Ruiz Vega", "Cancún")
    pedro = quote(talking.conn, talking.tenant, talking.person, "Pedro Luna Soto", "Oaxaca")
    talking.model.will(route9(reference="Marisol"))
    talking.say("Marisol abono 5 mil")
    talking.model.will(converts("Pedro"))
    asked = talking.say("Pedro aceptó")
    assert "Convierto la cotización de Pedro Luna Soto" in text_of(asked) and talking.state_of()["active_operation"] == pedro and marisol


def test_with_nothing_named_and_a_sale_in_focus_nothing_is_converted(talking):
    a = sale(talking)
    talking.model.will(route9(), ten_thousand())
    sent = talking.say("Norma abonó 10 mil")
    talking.say(button=proposal_button(sent, "ok"))                                                  # a sale is now the operation being talked about
    talking.model.will(converts())
    assert "no encontré una cotización abierta" in text_of(talking.say("Conviértela en venta")) and talking.rows("SELECT type FROM operations WHERE tenant_id = %s AND id = " + str(a)) == [("sale",)]


def test_with_nothing_named_and_nothing_in_focus_it_says_it_found_no_quote(talking):
    quote(talking.conn, talking.tenant, talking.person, "Marisol Ruiz Vega", "Cancún")
    talking.model.will(converts())
    assert "no encontré una cotización abierta" in text_of(talking.say("Conviértela en venta"))


def test_a_quote_in_focus_from_a_while_ago_is_not_it(talking):
    quote(talking.conn, talking.tenant, talking.person, "Marisol Ruiz Vega", "Cancún")
    talking.model.will(route9(reference="Marisol"))
    talking.say("Marisol abono 5 mil")
    with talking.conn.cursor() as cur:
        cur.execute("UPDATE outbox SET created_at = now() - interval '2 hours' WHERE tenant_id = %s", (talking.tenant,))
    talking.conn.commit()
    talking.model.will(converts())
    assert "no encontré una cotización abierta" in text_of(talking.say("Conviértela en venta"))


# ---- found in the first real chat of change and cancel (2026-10-01): "Cambia la cantidad que ha pagado", "Quitarle 2 mil pesos", "Cambia a pagado 45 mil" ----

def test_a_relative_amount_on_a_recorded_payment_is_asked_for_its_final_value_and_never_used_as_the_new_amount(scene):
    a = sale(scene)
    pay(scene.conn, scene.tenant, scene.person, a, "48000", pay_date=date(2026, 9, 29))
    scene.model.will(route9(), reading(action="correct", amount_words="2 mil", amount="2000", relative=True))
    asked = text_of(scene.say("Norma, quítale 2 mil pesos a lo pagado"))
    assert "Dime el valor final, no cuánto quitar o poner." in asked and "Esto entendí" not in asked and [r[3] for r in rows(scene.conn, a)] == ["active"]
    scene.model.will(answers(), reading(action="correct", amount_words="46 mil", amount="46000"))
    sent = scene.say("46 mil")
    assert "Antes: $48,000 MXN" in text_of(sent) and "Monto: $46,000 MXN" in text_of(sent)
    scene.say(button=proposal_button(sent, "ok"))
    assert [(r[1], r[3]) for r in rows(scene.conn, a)] == [(Decimal("48000.00"), "corrected"), (Decimal("46000.00"), "active")]


def test_changing_what_was_paid_with_no_amount_asks_for_the_new_amount_and_never_says_it_does_not_delete(scene):
    a = sale(scene)
    pay(scene.conn, scene.tenant, scene.person, a, "48000", pay_date=date(2026, 9, 29))
    scene.model.will(route9(), reading(action="correct"))
    asked = text_of(scene.say("Norma, cambia la cantidad que ha pagado"))
    assert "¿Cuál es el monto o la fecha correctos?" in asked and "no borro" not in asked and len(rows(scene.conn, a)) == 1


def test_a_relative_flag_means_nothing_outside_a_correction(scene):
    sale(scene)
    scene.model.will(route9(), reading(amount_words="5 mil", amount="5000", relative=True))                 # a new payment: "abonó 5 mil" is what it is
    assert "Esto entendí del abono:" in text_of(scene.say("Norma abonó 5 mil"))



def test_check_reading_keeps_relative_only_for_corrections():
    assert check_reading(reading(action="correct", amount_words="2 mil", amount="2000", relative=True), "quítale 2 mil").relative is True
    assert check_reading(reading(amount_words="5 mil", amount="5000", relative=True), "abonó 5 mil").relative is False


# ---- found in the second real chat of change and cancel (2026-10-01): the final amount was asked three times, and Corregir forgot which payment it was about ----

def test_the_answer_to_a_relative_ask_is_read_without_the_relative_phrase(scene):
    a = sale(scene)
    pay(scene.conn, scene.tenant, scene.person, a, "48000", pay_date=date(2026, 9, 29))
    scene.model.will(route9(), reading(action="correct"))
    scene.say("Norma, cambia lo abonado")
    scene.model.will(answers(), reading(action="correct", amount_words="2 mil", amount="2000", relative=True))
    scene.say("Quítale 2 mil")
    scene.model.will(answers(), reading(action="correct", amount_words="35 mil", amount="35000"))
    sent = scene.say("35 mil")
    last_read = scene.model.shown[-1]
    assert "Quítale" not in last_read and "35 mil" in last_read                                          # what the model reads is the ask plus the answer, never the earlier delta
    assert "Antes: $48,000 MXN" in text_of(sent) and "Monto: $35,000 MXN" in text_of(sent)


def test_corregir_on_a_correction_keeps_the_payment_it_was_about_and_does_not_ask_which_again(scene):
    a = sale(scene)
    pay(scene.conn, scene.tenant, scene.person, a, "23000", "k1", pay_date=date(2026, 9, 30))
    pay(scene.conn, scene.tenant, scene.person, a, "25000", "k2", pay_date=date(2026, 9, 30))
    scene.model.will(route9(), reading(action="correct", amount_words="35 mil", amount="35000", scope="payment"))
    asked = scene.say("Norma, pagado 35 mil")
    chosen = scene.say(button=next(b["id"] for b in asked[-1][1]["buttons"] if b["label"] == "$25,000 MXN"))
    scene.say(button=proposal_button(chosen, "fix"))
    scene.model.will(answers(), reading(action="correct", amount_words="15 mil", amount="15000"))
    again = scene.say("Fueron 15 mil")
    assert "¿Cuál corrijo?" not in text_of(again) and "Antes: $25,000 MXN" in text_of(again) and "Monto: $15,000 MXN" in text_of(again)
    scene.say(button=proposal_button(again, "ok"))
    assert sorted(r[1] for r in rows(scene.conn, a) if r[3] == "active") == [Decimal("15000.00"), Decimal("23000.00")]


# ---- PAG-10: "que quede en 24 mil": the total paid, or one payment? The code computes the difference, the person chooses which payment takes it ----

def two_payments(scene):
    a = sale(scene)
    pay(scene.conn, scene.tenant, scene.person, a, "23000", "k1", pay_date=date(2026, 9, 29))
    pay(scene.conn, scene.tenant, scene.person, a, "10000", "k2", pay_date=date(2026, 9, 30))
    return a


def tap(asked, label_part):
    return next(b["id"] for b in asked[-1][1]["buttons"] if label_part in b["label"])


def test_an_amount_that_may_be_the_total_asks_whether_it_is_the_total_or_one_payment(scene):
    two_payments(scene)
    scene.model.will(route9(), reading(action="correct", amount_words="24 mil", amount="24000"))
    asked = scene.say("Norma, que quede en 24 mil")
    assert "¿$24,000 MXN es el total pagado o el monto de un abono?" in text_of(asked)
    assert [b["label"] for b in asked[-1][1]["buttons"]] == ["El total pagado", "Un abono"]


def test_the_total_asks_which_payment_takes_the_difference_with_the_result_shown_and_the_most_recent_first(scene):
    a = two_payments(scene)
    scene.model.will(route9(), reading(action="correct", amount_words="24 mil", amount="24000"))
    asked = scene.say("Norma, que quede en 24 mil")
    which = scene.say(button=tap(asked, "total"))
    assert "suman $33,000 MXN y quieres que sean $24,000 MXN. Hay que bajar $9,000 MXN." in text_of(which)
    assert [b["label"] for b in which[-1][1]["buttons"]] == ["$10,000 → $1,000", "$23,000 → $14,000"]      # most recent first
    sent = scene.say(button=tap(which, "$23,000"))
    assert "Antes: $23,000 MXN" in text_of(sent) and "Monto: $14,000 MXN" in text_of(sent) and "Saldo después: $26,000 MXN" in text_of(sent)
    scene.say(button=proposal_button(sent, "ok"))
    assert sorted(r[1] for r in rows(scene.conn, a) if r[3] == "active") == [Decimal("10000.00"), Decimal("14000.00")]


def test_a_scope_the_model_read_as_total_skips_the_first_question(scene):
    two_payments(scene)
    scene.model.will(route9(), reading(action="correct", amount_words="24 mil", amount="24000", scope="total"))
    which = scene.say("Norma, que el total pagado quede en 24 mil")
    assert "Hay que bajar $9,000 MXN" in text_of(which) and "total pagado o el monto" not in text_of(which)


def test_one_payment_stays_the_old_path_and_never_asks_about_the_total(scene):
    two_payments(scene)
    scene.model.will(route9(), reading(action="correct", amount_words="4 mil", amount="4000", scope="payment"))
    assert "tiene varios abonos. ¿Cuál corrijo?" in text_of(scene.say("el abono de Norma fueron 4 mil"))


def test_the_answer_one_payment_goes_on_to_which_one(scene):
    two_payments(scene)
    scene.model.will(route9(), reading(action="correct", amount_words="24 mil", amount="24000"))
    asked = scene.say("Norma, que quede en 24 mil")
    assert "tiene varios abonos. ¿Cuál corrijo?" in text_of(scene.say(button=tap(asked, "Un abono")))


def test_a_typed_del_total_answers_the_scope_question(scene):
    two_payments(scene)
    scene.model.will(route9(), reading(action="correct", amount_words="24 mil", amount="24000"))
    scene.say("Norma, que quede en 24 mil")
    scene.model.will(answers())
    assert "Hay que bajar $9,000 MXN" in text_of(scene.say("del total"))


def test_raising_the_total_offers_a_new_payment_for_the_difference_or_raising_one(scene):
    a = two_payments(scene)
    scene.model.will(route9(), reading(action="correct", amount_words="40 mil", amount="40000", scope="total"))
    which = scene.say("Norma, el total pagado es de 40 mil")
    assert "Hay que subir $7,000 MXN. ¿Registro un abono nuevo o a cuál abono se lo sumo?" in text_of(which)
    assert [b["label"] for b in which[-1][1]["buttons"]][0] == "Nuevo +$7,000"
    sent = scene.say(button=tap(which, "Nuevo"))
    assert "Esto entendí del abono:" in text_of(sent) and "Monto: $7,000 MXN" in text_of(sent)
    scene.say(button=proposal_button(sent, "ok"))
    assert sorted(r[1] for r in rows(scene.conn, a) if r[3] == "active") == [Decimal("7000.00"), Decimal("10000.00"), Decimal("23000.00")]


def test_a_total_equal_to_the_sum_says_there_is_nothing_to_change(scene):
    two_payments(scene)
    scene.model.will(route9(), reading(action="correct", amount_words="33 mil", amount="33000", scope="total"))
    assert "ya suman $33,000 MXN" in text_of(scene.say("Norma, el total pagado es de 33 mil"))


def test_a_total_no_payment_can_absorb_is_said_and_nothing_is_asked(scene):
    a = sale(scene)
    pay(scene.conn, scene.tenant, scene.person, a, "5000", "k1", pay_date=date(2026, 9, 29))
    pay(scene.conn, scene.tenant, scene.person, a, "4000", "k2", pay_date=date(2026, 9, 30))
    scene.model.will(route9(), reading(action="correct", amount_words="1 mil", amount="1000", scope="total"))
    assert "ningún abono alcanza para bajar el total hasta $1,000 MXN" in text_of(scene.say("Norma, el total pagado es de 1 mil"))


def test_options_that_would_leave_a_payment_at_zero_or_less_are_not_offered(scene):
    two_payments(scene)
    scene.model.will(route9(), reading(action="correct", amount_words="14 mil", amount="14000", scope="total"))
    which = scene.say("Norma, el total pagado es de 14 mil")                       # down 19,000: only the 23,000 payment can take it
    assert [b["label"] for b in which[-1][1]["buttons"]] == ["$23,000 → $4,000"]


def test_if_the_payments_changed_since_the_question_nothing_is_proposed(scene):
    a = two_payments(scene)
    scene.model.will(route9(), reading(action="correct", amount_words="24 mil", amount="24000", scope="total"))
    which = scene.say("Norma, que el total pagado quede en 24 mil")
    pay(scene.conn, scene.tenant, scene.person, a, "1000", "k3", pay_date=date(2026, 9, 30))        # somebody logged one in the meantime
    said = text_of(scene.say(button=tap(which, "$23,000")))
    assert "cambiaron desde que te pregunté" in said and "Esto entendí" not in said


def test_a_total_in_another_currency_than_the_sales_is_not_applied(scene):
    two_payments(scene)
    scene.model.will(route9(), reading(action="correct", amount_words="24 mil dólares", amount="24000", currency="USD", scope="total"))
    assert "el total lo cuento en MXN" in text_of(scene.say("Norma, el total pagado es de 24 mil dólares"))


def test_with_a_single_payment_an_amount_is_that_payment_and_asks_nothing_about_the_total(scene):
    a = sale(scene)
    pay(scene.conn, scene.tenant, scene.person, a, "23000", "k1", pay_date=date(2026, 9, 29))
    scene.model.will(route9(), reading(action="correct", amount_words="24 mil", amount="24000"))
    assert "Antes: $23,000 MXN" in text_of(scene.say("Norma, que quede en 24 mil"))


def test_check_reading_keeps_the_scope_only_for_corrections_and_only_known_values():
    assert check_reading(reading(action="correct", amount_words="24 mil", amount="24000", scope="total"), "que quede en 24 mil").scope == "total"
    assert check_reading(reading(amount_words="5 mil", amount="5000", scope="total"), "abonó 5 mil").scope is None


# ---- answers fill the slots of what was already read (2026-10-02): the answer is read alone and merged over the first reading ----

def test_an_answer_with_only_a_date_keeps_the_amount_already_read_and_the_model_is_shown_the_question(scene):
    a = sale(scene)
    scene.model.will(route9(), reading(amount_words="10 mil", amount="10000", date="2026-10-05"))                 # a date in the future: asked again
    asked = scene.say("Norma abonó 10 mil el 5 de octubre")
    assert "Me falta la fecha del abono" in text_of(asked)
    scene.model.will(answers(), reading(date="2026-09-28"))
    sent = scene.say("fue el 28")
    assert "Monto: $10,000 MXN" in text_of(sent) and "Fecha: 28 sep 2026" in text_of(sent)
    assert "The assistant had asked" in scene.model.shown[-1] and "Me falta la fecha del abono" in scene.model.shown[-1] and "Norma abonó" not in scene.model.shown[-1]
    scene.say(button=proposal_button(sent, "ok"))
    assert [r[1] for r in rows(scene.conn, a)] == [Decimal("10000.00")]


def test_an_answer_never_changes_the_path_a_new_payment_stays_a_new_payment_and_a_correction_a_correction(scene):
    a = sale(scene)
    pay(scene.conn, scene.tenant, scene.person, a, "10000", pay_date=date(2026, 9, 27))
    scene.model.will(route9(), reading(action="correct"))
    scene.say("Norma, cambia el abono")
    scene.model.will(answers(), reading(action="log", amount_words="4 mil", amount="4000"))                           # the model reads the answer as a new payment...
    assert "Esto entendí de la corrección de un abono:" in text_of(scene.say("fueron 4 mil"))                        # ...and it stays a correction
    scene.model.will(route9(), reading())
    scene.say("Norma abonó")
    scene.model.will(answers(), reading(action="correct", amount_words="3 mil", amount="3000"))
    assert "Esto entendí del abono:" in text_of(scene.say("3 mil"))


def test_a_question_stored_before_the_slots_existed_is_asked_again_not_continued(scene):
    from staff_bot_v2.nodes import ask_for_data as afd
    from staff_bot_v2.nodes.ask_for_data import QuestionKind
    a = sale(scene)
    afd.open_question(scene.conn, scene.tenant, scene.person, QuestionKind.PAYMENT_DATA,
                      {"flow": "payments", "purpose": "data", "operation_id": a, "text": "Norma abonó", "lead": "Abono.", "ask": "Me falta el monto del abono.", "proof": None, "action": "log"}, [], operation_id=a)
    scene.model.will(answers())
    assert "esa pregunta ya no está vigente" in text_of(scene.say("10 mil"))


def test_a_reference_the_router_returned_with_the_words_la_venta_de_still_finds_the_sale(scene):
    sale(scene)
    scene.model.will(route9(reference="la venta de Norma"), ten_thousand())
    assert "Esto entendí del abono:" in text_of(scene.say("en la venta de Norma abonó 10 mil"))


# ---- the pesos really paid, for a payment that already says how many dollars it covered (Edgar, 2026-10-04) ----

def _sale_in_dollars_with_one_payment(scene):
    a = sale(scene, price="15988")
    scene.conn.execute("UPDATE operations SET currency = 'USD' WHERE id = %s", (a,))
    scene.conn.commit()
    pay(scene.conn, scene.tenant, scene.person, a, "15988", pay_date=date(2026, 9, 10))
    scene.conn.execute("UPDATE payments SET currency = 'USD' WHERE operation_id = %s", (a,))
    scene.conn.commit()
    return a


def test_pesos_given_for_an_existing_dollar_payment_keep_the_dollars_and_are_not_asked_to_be_converted(scene):
    a = _sale_in_dollars_with_one_payment(scene)
    scene.model.will(route9(), reading(action="correct", amount_words="280,000 pesos", amount="280000", currency="MXN"))
    sent = scene.say("los 15,988 de Norma fueron 280,000 pesos")
    assert "a cuántos" not in text_of(sent).lower() and "Esto entendí de la corrección de un abono:" in text_of(sent)
    assert "280,000" in text_of(sent) and "15,988" in text_of(sent)                                 # the summary shows both: what was paid and what it covered
    done = scene.say(button=proposal_button(sent, "ok"))
    active = [r for r in rows(scene.conn, a) if r[3] == "active"]
    assert len(active) == 1 and (active[0][1], active[0][5], active[0][6]) == (Decimal("15988.00"), Decimal("280000.00"), "MXN")      # the dollars stay; the pesos are what was paid


def test_giving_the_same_pesos_again_says_there_is_nothing_to_correct(scene):
    a = _sale_in_dollars_with_one_payment(scene)
    scene.model.will(route9(), reading(action="correct", amount_words="280,000 pesos", amount="280000", currency="MXN"))
    sent = scene.say("el abono de Norma fueron 280,000 pesos")
    scene.say(button=proposal_button(sent, "ok"))
    scene.model.will(route9(), reading(action="correct", amount_words="280,000 pesos", amount="280000", currency="MXN"))
    again = scene.say("el abono de Norma fueron 280,000 pesos")
    assert "ya está así" in text_of(again)


def test_an_amount_in_another_currency_on_a_settled_sale_corrects_its_payment_instead_of_adding_one(scene):
    """Edgar, 2026-10-04: «lo de Javier fue en pesos, 280,000» on a sale with nothing left to pay: the pesos of the payment already recorded, not a second payment."""
    a = _sale_in_dollars_with_one_payment(scene)
    scene.model.will(route9(), reading(action="log", amount_words="280,000", amount="280000", currency="MXN"))
    sent = scene.say("lo de Norma fue en pesos, 280,000")
    assert "a cuántos" not in text_of(sent).lower() and "Esto entendí de la corrección de un abono:" in text_of(sent)
    scene.say(button=proposal_button(sent, "ok"))
    active = [r for r in rows(scene.conn, a) if r[3] == "active"]
    assert len(active) == 1 and (active[0][1], active[0][5], active[0][6]) == (Decimal("15988.00"), Decimal("280000.00"), "MXN")


def test_a_sale_with_a_balance_still_takes_a_new_payment_in_another_currency(scene):
    a = sale(scene)                                                                                 # 50,000 MXN, nothing paid
    scene.model.will(route9(), reading(action="log", amount_words="300 dólares", amount="300", currency="USD"))
    asked = scene.say("Norma abonó 300 dólares")
    assert "a cuántos MXN equivale (USD)" in text_of(asked)                                         # unchanged: the sale owes money, so it is a new payment

