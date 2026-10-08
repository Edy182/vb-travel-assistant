# -*- coding: utf-8 -*-
"""The change and cancel subgraph (document 08; rules CMB-01 to CMB-10, CAN-01 to CAN-08): the checks over the model's readings and whole conversations through the parent graph with a fake
model. Every path and every button: Confirmar, Corregir, Descartar and the answer to each question the subgraph can ask."""
from decimal import Decimal

import pytest

from staff_bot_v2.tests._factories import grant_permissions
from staff_bot_v2 import spend
from staff_bot_v2.contracts import AnswersPending as AP
from staff_bot_v2.nodes.change_tools import FIELDS, load_operation
from staff_bot_v2.nodes.classify_request import ClassifyRequestOutput
from staff_bot_v2.nodes.interpret_change import ChangeItem, ChangeReading, check_reading
from staff_bot_v2.nodes.interpret_reason import ReasonReading, check_reading as check_reason
from staff_bot_v2.tests._factories import make_salesperson
from staff_bot_v2.tests.test_convert_quote import quote
from staff_bot_v2.tests.test_query_flow import talking  # noqa: F401
from staff_bot_v2.tests.test_register_flow import conn, proposal_button  # noqa: F401
from staff_bot_v2.tests.test_turn import TWICE, link_secret, scene  # noqa: F401


def routes(request, reference="Norma"):
    return ClassifyRequestOutput(answers_pending=AP.NO, requests=[request], special=None, operation_reference=reference)


def answers():
    """The router's reading of a typed reply to an open question: it answers it (document 13)."""
    return ClassifyRequestOutput(answers_pending=AP.YES, requests=[], special=None, operation_reference=None)


def item(field, words=None, value=None, clear=False, relative=False):
    return ChangeItem(field=field, value_words=words, value=value, clear=clear, relative=relative)


def reading(*items, scope=None, scope_words=None, not_a_change=False):
    return ChangeReading(changes=list(items), scope=scope, scope_words=scope_words, not_a_change=not_a_change)


def reason(intent="cancel", reason=None, detail=None):
    return ReasonReading(intent=intent, reason=reason, detail=detail)


def sale(scene, client="Norma Beltrán Ríos", destination="Los Cabos", **kw):
    return quote(scene.conn, scene.tenant, scene.person, client, destination, kind="sale", price=kw.pop("price", "50000"), commission=kw.pop("commission", "3000"), **kw)


def text_of(sent):
    return " / ".join(body.get("body", "") for _, body in sent)


def values(scene, operation_id, *columns):
    return scene.rows(f"SELECT {', '.join(columns)} FROM operations WHERE tenant_id = %s AND id = " + str(int(operation_id)))[0]


def history(scene, operation_id):
    return scene.rows("SELECT action, field, before, after, status FROM history WHERE tenant_id = %s AND entity = 'operation' AND entity_id = " + str(int(operation_id)) + " ORDER BY id")


# ---- check_reading: the model proposes, the code decides ----

def operation_for(scene, a):
    return load_operation(scene.conn, scene.tenant, a)


def test_a_value_whose_words_are_not_in_the_message_is_asked_not_changed(scene):
    op = operation_for(scene, sale(scene))
    checked = check_reading(reading(item("price", "52 mil", "52000")), "cambia el precio", op)
    assert checked.ask and "nuevo valor" in checked.ask and not checked.changes


def test_a_relative_change_is_asked_for_the_final_value_whatever_the_model_says(scene):
    op = operation_for(scene, sale(scene))
    assert "valor final" in check_reading(reading(item("price", None, None, relative=True)), "súbele 500", op).ask
    assert "valor final" in check_reading(reading(item("price", "súbele 500", "50500")), "súbele 500", op).ask      # the model computed it: not trusted


@pytest.mark.parametrize("words,asked", [("el 20", True), ("20", True), ("el 24 de diciembre", False), ("24/12/2026", False), ("2026-12-24", False), ("dic 24", False)])
def test_a_date_with_no_month_is_asked_by_code_cmb_08(scene, words, asked):
    op = operation_for(scene, sale(scene))
    checked = check_reading(reading(item("departure_date", words, "2026-12-24")), f"la salida es {words}", op)
    assert bool(checked.ask) is asked and (checked.ask is None or "mes" in checked.ask)


def test_a_price_that_sounds_per_person_is_asked_as_a_total(scene):
    op = operation_for(scene, sale(scene))
    assert "TOTAL" in check_reading(reading(item("price", "24 mil por persona", "24000")), "el precio es 24 mil por persona", op).ask


def test_an_invalid_value_is_asked_never_guessed(scene):
    op = operation_for(scene, sale(scene))
    assert "lada" in check_reading(reading(item("client_phone", "123", "123")), "su teléfono es 123", op).ask
    assert "nombre y apellido" in check_reading(reading(item("client_name", "Ana", "Ana")), "ponle Ana", op).ask
    assert "pesos" in check_reading(reading(item("currency", "bitcoins", "BTC")), "la moneda es bitcoins", op).ask


def test_nothing_usable_says_what_can_be_changed_and_a_field_outside_the_list_cannot_even_be_said(scene):
    op = operation_for(scene, sale(scene))
    assert check_reading(reading(), "cámbialo", op).unclear and check_reading(reading(not_a_change=True), "cuánto debe", op).unclear
    with pytest.raises(ValueError):
        item("folio_number", "5", "5")                                                              # the closed list is in the schema itself
    assert "closure_reason" in FIELDS and "folio_number" not in FIELDS


def test_a_scope_counts_only_with_the_words_that_say_it_written_in_the_message(scene):
    """Found in the first measurement: the model assumed "only this operation" on its own, which would skip the question of CMB-07."""
    op = operation_for(scene, sale(scene))
    name = item("client_name", "Norma Salgado Pérez", "Norma Salgado Pérez")
    assert check_reading(reading(name, scope="operation"), "ponle Norma Salgado Pérez", op).scope is None                                  # no words
    assert check_reading(reading(name, scope="operation", scope_words="solo en esta"), "ponle Norma Salgado Pérez", op).scope is None      # words not in the message
    assert check_reading(reading(name, scope="client", scope_words="en todas sus ventas"), "ponle Norma Salgado Pérez en todas sus ventas", op).scope == "client"


def test_at_most_three_changes_are_read(scene):
    op = operation_for(scene, sale(scene))
    many = [item("hotel", "Riu", "Riu"), item("notes", "algo", "algo"), item("destination", "Cancún", "Cancún"), item("departure_city", "CDMX", "CDMX")]
    assert len(check_reading(reading(*many), "Riu algo Cancún CDMX", op).changes) == 3


def test_the_data_entry_error_reason_counts_only_if_the_person_said_it():
    assert check_reason(reason(reason="Error de captura"), "ya no va a viajar").reason is None and check_reason(reason(reason="Error de captura"), "ya no va a viajar").overruled
    for said in ("fue un error de captura", "me equivoqué, error de captura", "7"):
        assert check_reason(reason(reason="Error de captura"), said).reason == "Error de captura", said
    assert check_reason(reason(reason="Desistió"), "ya no quiso").reason == "Desistió"
    assert check_reason(reason(intent="delete", reason="Desistió"), "bórrala").reason is None           # a delete or a reactivation carries no reason


# ---- request 5: a change that does not ask for confirmation is applied and reported (CMB-01) ----

def test_a_change_of_a_plain_field_is_applied_and_reported_with_its_history(scene):
    a = sale(scene)
    scene.model.will(routes(5), reading(item("hotel", "Riu Palace", "Riu Palace")))
    sent = scene.say("cambia el hotel de Norma a Riu Palace")
    assert text_of(sent) == "Hecho: en la venta de Norma Beltrán Ríos a Los Cabos, el hotel pasó de sin dato a Riu Palace." and scene.model.calls == 2
    assert values(scene, a, "hotel", "version") == ("Riu Palace", 2)
    assert [h[0] for h in history(scene, a)] == ["change_intent", "changed"]                       # the intent first, the result after


def test_several_changes_in_one_message_are_listed(scene):
    sale(scene)
    scene.model.will(routes(5), reading(item("hotel", "Riu", "Riu"), item("notes", "pide vista al mar", "pide vista al mar")))
    sent = text_of(scene.say("el hotel de Norma es Riu y anota que pide vista al mar"))
    assert "Hecho: en la venta de Norma Beltrán Ríos a Los Cabos:" in sent and "• El hotel: de sin dato a Riu" in sent and "• Las notas" in sent


# ---- money and deadlines ask first, with before and after, and every button works ----

def propose_price(scene, new="52000", words="52 mil"):
    scene.model.will(routes(5), reading(item("price", words, new)))
    return scene.say(f"el precio de Norma es {words}")


def test_a_price_change_shows_before_and_after_and_writes_only_on_the_tap(scene):
    a = sale(scene)
    sent = propose_price(scene)
    assert "Esto entendí del cambio en la venta:" in text_of(sent) and "El precio: de $50,000 MXN a $52,000 MXN" in text_of(sent) and "¿Lo cambio así?" in text_of(sent)
    assert sent[-1][0] == "buttons" and values(scene, a, "sale_price") == (Decimal("50000.00"),)
    done = scene.say(button=proposal_button(sent, "ok"))
    assert text_of(done) == "Hecho: en la venta de Norma Beltrán Ríos a Los Cabos, el precio pasó de $50,000 MXN a $52,000 MXN."
    assert values(scene, a, "sale_price", "version") == (Decimal("52000.00"), 2) and [h[0] for h in history(scene, a)] == ["change_intent", "changed"]


def test_descartar_writes_nothing(scene):
    a = sale(scene)
    sent = propose_price(scene)
    assert "la descarté" in text_of(scene.say(button=proposal_button(sent, "no"))) and values(scene, a, "sale_price") == (Decimal("50000.00"),)


def test_the_second_tap_says_it_was_already_done_and_changes_nothing_more(scene):
    a = sale(scene)
    sent = propose_price(scene)
    button = proposal_button(sent, "ok")
    scene.say(button=button)
    assert "Hecho: en la venta" in text_of(scene.say(button=button)) and values(scene, a, "version") == (2,)


def test_corregir_asks_what_is_wrong_keeps_the_path_and_the_answer_makes_a_new_proposal_without_writing(scene):
    a = sale(scene)
    sent = propose_price(scene)
    asked = scene.say(button=proposal_button(sent, "fix"))
    assert "¿Qué quieres corregir?" in text_of(asked) and "«el precio es 52,000»" in text_of(asked) and values(scene, a, "sale_price") == (Decimal("50000.00"),)
    scene.model.will(answers(), reading(item("price", "53 mil", "53000")))
    again = scene.say("mejor 53 mil")
    assert "El precio: de $50,000 MXN a $53,000 MXN" in text_of(again) and 'Message: "mejor 53 mil"' in scene.model.shown[-1] and "Corrección" not in scene.model.shown[-1]
    scene.say(button=proposal_button(again, "ok"))
    assert values(scene, a, "sale_price") == (Decimal("53000.00"),)


def test_corregir_stays_a_change_even_if_the_model_reads_the_answer_as_something_else(scene):
    """The path-keeping rule (CLAUDE.md): the continuation is a change because the question was, not because the model says so."""
    a = sale(scene)
    sent = propose_price(scene)
    scene.say(button=proposal_button(sent, "fix"))
    scene.model.will(answers(), reading(not_a_change=True))
    saying = scene.say("la verdad quería decir otra cosa")
    assert "Puedo cambiar el precio" in text_of(saying) and values(scene, a, "sale_price") == (Decimal("50000.00"),)


def test_a_relative_value_is_asked_and_the_answer_completes_the_change(scene):
    a = sale(scene)
    scene.model.will(routes(5), reading(item("price", None, None, relative=True)))
    asked = text_of(scene.say("súbele 500 al precio de Norma"))
    assert "Dime el valor final" in asked and "Cambio en la venta de Norma Beltrán Ríos a Los Cabos." in asked and values(scene, a, "sale_price") == (Decimal("50000.00"),)
    scene.model.will(answers(), reading(item("price", "50,500", "50500")))
    sent = scene.say("50,500")
    assert "De $50,000 MXN a $50,500 MXN".lower() in text_of(sent).lower()


def test_an_ambiguous_date_is_asked_before_changing(scene):
    a = sale(scene)
    scene.model.will(routes(5), reading(item("departure_date", "el 24", "2026-12-24")))
    asked = text_of(scene.say("la salida de Norma es el 24"))
    assert "¿De qué mes es la fecha de salida?" in asked and values(scene, a, "departure_date")[0].isoformat() == "2026-12-20"
    scene.model.will(answers(), reading(item("departure_date", "el 24 de diciembre", "2026-12-24")))
    sent = text_of(scene.say("el 24 de diciembre"))
    assert "La fecha de salida: de 20 dic 2026 a 24 dic 2026" in sent


def test_a_per_person_price_is_asked_as_a_total(scene):
    sale(scene)
    scene.model.will(routes(5), reading(item("price", "24 mil por persona", "24000")))
    assert "precio TOTAL" in text_of(scene.say("el precio de Norma es 24 mil por persona"))


def test_a_closure_reason_goes_to_or_from_data_entry_error_only_with_confirmation(scene):
    a = quote(scene.conn, scene.tenant, scene.person, "Marisol Ruiz Vega", "Cancún", status="lost")
    scene.model.will(routes(5, "Marisol"), reading(item("closure_reason", "Sin respuesta", "Sin respuesta")))
    assert "Hecho: en la cotización" in text_of(scene.say("el motivo de Marisol es Sin respuesta")) and values(scene, a, "closure_reason") == ("Sin respuesta",)   # applied: not a risky one
    scene.model.will(routes(5, "Marisol"), reading(item("closure_reason", "Error de captura", "Error de captura")))
    sent = scene.say("el motivo de Marisol es Error de captura")
    assert "¿Lo cambio así?" in text_of(sent) and values(scene, a, "closure_reason") == ("Sin respuesta",)                                                  # to it: asks


# ---- the refusals are in code, with no second reading ----

def test_a_required_field_is_not_emptied(scene):
    a = sale(scene)
    scene.model.will(routes(5), reading(item("destination", clear=True)))
    assert "es obligatorio y no se puede dejar vacío" in text_of(scene.say("quítale el destino a Norma")) and values(scene, a, "destination") == ("Los Cabos",)


def test_a_cancelled_operation_is_not_edited(scene):
    a = quote(scene.conn, scene.tenant, scene.person, "Marisol Ruiz Vega", "Cancún", status="lost")
    scene.model.will(routes(5, "Marisol"), reading(item("price", "50 mil", "50000")))
    assert "está perdida y ya no se edita" in text_of(scene.say("el precio de Marisol es 50 mil")) and values(scene, a, "quoted_price") == (Decimal("48000.00"),)


def test_an_incoherent_change_is_refused(scene):
    a = sale(scene, price="10000", commission="3000")
    scene.model.will(routes(5), reading(item("commission", "10 mil", "10000")))
    assert "la comisión tiene que ser menor al precio" in text_of(scene.say("la comisión de Norma es 10 mil")) and values(scene, a, "commission") == (Decimal("3000.00"),)


def test_someone_elses_operation_cannot_be_changed_unless_you_are_the_franchise_owner(scene):
    colleague = make_salesperson(scene.conn, scene.tenant)
    a = quote(scene.conn, scene.tenant, colleague, "Pedro Luna Soto", "Oaxaca", kind="sale")
    grant_permissions(scene.conn, scene.person, see_all=True)         # without it the colleague's sale is not even found (document 44)
    scene.model.will(routes(5, "Pedro"), reading(item("hotel", "Riu", "Riu")))
    assert "solo quien registró esa operación o el dueño" in text_of(scene.say("el hotel de Pedro es Riu")) and values(scene, a, "hotel") == ("",)
    scene.model.will(routes(5, "Pedro"), reading(item("hotel", "Riu", "Riu")))
    assert "Hecho: en la venta de Pedro Luna Soto" in text_of(scene.say("el hotel de Pedro es Riu", role="owner"))


def test_a_change_that_leaves_things_as_they_are_says_so(scene):
    sale(scene)
    scene.model.will(routes(5), reading(item("destination", "Los Cabos", "Los Cabos")))
    assert "ya está así" in text_of(scene.say("el destino de Norma es Los Cabos"))


def test_a_reading_the_model_cannot_fill_asks_the_person_and_a_spent_budget_is_said(scene):
    a = sale(scene)
    scene.model.will(routes(5), *TWICE)
    assert "No estoy seguro" in text_of(scene.say("cambia algo de Norma"))
    scene.model.will(routes(5), spend.BudgetExceeded("daily cap"))
    assert "Algo falló de mi lado" in text_of(scene.say("cambia el hotel de Norma")) and values(scene, a, "version") == (1,)


# ---- CMB-09: the operation moved between the summary and the tap ----

def test_an_operation_that_changed_between_the_summary_and_the_tap_is_not_written_and_the_person_is_told(scene):
    a = sale(scene)
    sent = propose_price(scene)
    with scene.conn.cursor() as cur:
        cur.execute("UPDATE operations SET hotel = 'Otro', version = version + 1 WHERE id = %s", (a,))
    scene.conn.commit()
    assert "cambió mientras confirmabas" in text_of(scene.say(button=proposal_button(sent, "ok"))) and values(scene, a, "sale_price") == (Decimal("50000.00"),)


# ---- CMB-07: the client's data ----

def same_client_second_operation(scene, first):
    with scene.conn.cursor() as cur:
        cur.execute("SELECT client_id FROM operations WHERE id = %s", (first,))
        (client_id,) = cur.fetchone()
        cur.execute("INSERT INTO operations (tenant_id, folio_number, type, client_id, vendedor_id, destination, quoted_price, supplier_name, adults, quote_date) "
                    "VALUES (%s, 998, 'quote', %s, %s, 'Oaxaca', 1000, 'X', 2, '2026-09-01') RETURNING id", (scene.tenant, client_id, scene.person))
        (second,) = cur.fetchone()
    scene.conn.commit()
    return second


def client_name(scene, operation_id):
    return scene.rows("SELECT c.name FROM operations o JOIN clients c ON c.id = o.client_id WHERE o.tenant_id = %s AND o.id = " + str(int(operation_id)))[0][0]


def test_a_clients_name_asks_whether_it_applies_to_all_their_operations_and_each_answer_works(scene):
    first = sale(scene)
    second = same_client_second_operation(scene, first)
    scene.model.will(routes(5, "Los Cabos"), reading(item("client_name", "Norma Salgado Pérez", "Norma Salgado Pérez")))
    asked = scene.say("ponle a la de Los Cabos el nombre Norma Salgado Pérez")
    assert "¿Solo en esta operación o en todas las suyas?" in text_of(asked) and client_name(scene, first) == "Norma Beltrán Ríos"
    done = scene.say(button=next(b["id"] for b in asked[-1][1]["buttons"] if b["label"].startswith("Solo")))
    assert "Hecho: en la venta" in text_of(done) and scene.model.calls == 2                              # the choice did not read the message again
    assert client_name(scene, first) == "Norma Salgado Pérez" and client_name(scene, second) == "Norma Beltrán Ríos"


def test_a_clients_name_for_all_their_operations_by_the_choice_or_by_saying_so(scene):
    first = sale(scene)
    second = same_client_second_operation(scene, first)
    scene.model.will(routes(5, "Los Cabos"), reading(item("client_name", "Norma Salgado Pérez", "Norma Salgado Pérez")))
    asked = scene.say("ponle a la de Los Cabos el nombre Norma Salgado Pérez")
    scene.say(button=next(b["id"] for b in asked[-1][1]["buttons"] if b["label"].startswith("Todas")))
    assert client_name(scene, first) == client_name(scene, second) == "Norma Salgado Pérez"
    scene.model.will(routes(5, "Los Cabos"), reading(item("client_name", "Norma B. Ríos", "Norma B. Ríos"), scope="client", scope_words="en todas sus ventas"))
    said = scene.say("cámbiale a la de Los Cabos el nombre a Norma B. Ríos en todas sus ventas")
    assert "Hecho: en la venta" in text_of(said) and scene.model.calls == 4 and client_name(scene, second) == "Norma B. Ríos"      # said in the message: not asked


def test_a_clients_name_together_with_a_price_explains_its_scope_in_the_summary(scene):
    first = sale(scene)
    same_client_second_operation(scene, first)
    scene.model.will(routes(5, "Los Cabos"), reading(item("client_name", "Norma Salgado Pérez", "Norma Salgado Pérez"), item("price", "52 mil", "52000"), scope="operation", scope_words="solo en esta"))
    sent = scene.say("a la de Los Cabos ponle Norma Salgado Pérez solo en esta y el precio 52 mil")
    assert "Solo en esta operación: las demás del cliente conservan el nombre actual." in text_of(sent) and "El nombre del cliente: de Norma Beltrán Ríos a Norma Salgado Pérez" in text_of(sent)
    scene.say(button=proposal_button(sent, "ok"))
    assert client_name(scene, first) == "Norma Salgado Pérez" and values(scene, first, "sale_price") == (Decimal("52000.00"),)


def test_a_clients_name_with_no_other_operations_asks_nothing_and_a_phone_is_the_clients(scene):
    a = sale(scene)
    scene.model.will(routes(5), reading(item("client_name", "Norma Salgado Pérez", "Norma Salgado Pérez")))
    assert "Hecho: en la venta" in text_of(scene.say("ponle a Norma el nombre Norma Salgado Pérez")) and client_name(scene, a) == "Norma Salgado Pérez"
    scene.model.will(routes(5, "Salgado"), reading(item("client_phone", "55 3333 3333", "55 3333 3333")))
    assert "Hecho: en la venta" in text_of(scene.say("el teléfono de Salgado es 55 3333 3333"))


# ---- which operation ----

def test_with_several_candidates_it_asks_which_and_the_choice_goes_on_in_the_same_path(scene):
    sale(scene, "Julián Rivas Carmona", "Cancún")
    b = sale(scene, "Julián Soto Vega", "Mérida")
    scene.model.will(routes(5, "Julián"))
    asked = scene.say("cambia el hotel de Julián a Riu")
    assert "¿Cuál cambio?" in text_of(asked) and scene.model.calls == 1
    scene.model.will(reading(item("hotel", "Riu", "Riu")))
    done = scene.say(button=next(b_["id"] for b_ in asked[-1][1]["buttons"] if "Soto" in b_["label"]))
    assert "Hecho: en la venta de Julián Soto Vega a Mérida" in text_of(done) and values(scene, b, "hotel") == ("Riu",)


def test_nobody_named_says_it_was_not_found(scene):
    scene.model.will(routes(5, "Marisol Ortega"))
    assert "No encontré esa venta" in text_of(scene.say("cambia el hotel de Marisol Ortega"))


def test_with_no_name_and_the_operation_just_talked_about_in_focus_it_is_that_one(talking):
    a = sale(talking)
    sale(talking, "Pedro Luna Soto", "Oaxaca")
    talking.model.will(routes(5, "Norma"), reading(item("hotel", "Riu", "Riu")))
    talking.say("el hotel de Norma es Riu")
    assert talking.state_of()["active_operation"] == a
    talking.model.will(routes(5, None), reading(item("notes", "pide vista al mar", "pide vista al mar")))
    assert "Hecho: en la venta de Norma Beltrán Ríos" in text_of(talking.say("y anota que pide vista al mar"))


def test_the_model_sees_only_the_operation_being_changed(scene):
    sale(scene)
    sale(scene, "Pedro Luna Soto", "Oaxaca", price="99999")
    scene.model.will(routes(5), reading(item("hotel", "Riu", "Riu")))
    scene.say("el hotel de Norma es Riu")
    assert "Pedro" not in scene.model.shown[1] and "99999" not in scene.model.shown[1] and "50000" in scene.model.shown[1]


# ---- request 6: cancel ----

def propose_cancel(scene, reference="Norma", said="desistió"):
    scene.model.will(routes(6, reference), reason(reason="Desistió", detail=said))
    return scene.say(f"cancela la venta de {reference}, {said}")


def test_a_cancellation_with_its_reason_in_the_message_asks_for_confirmation_and_cancels_on_the_tap(scene):
    a = sale(scene)
    sent = propose_cancel(scene)
    assert "Esto entendí: cancelar la venta:" in text_of(sent) and "Motivo: Desistió" in text_of(sent) and "¿La cancelo así?" in text_of(sent) and sent[-1][0] == "buttons"
    assert values(scene, a, "status") == ("active",)                                                     # CAN-02: nothing before the tap
    done = scene.say(button=proposal_button(sent, "ok"))
    assert text_of(done) == "Cancelé la venta de Norma Beltrán Ríos a Los Cabos. Motivo: Desistió."
    assert values(scene, a, "status", "closure_reason") == ("cancelled", "Desistió") and [h[0] for h in history(scene, a)] == ["cancel_intent", "cancelled", "cancelled"]


def test_without_a_reason_it_shows_the_numbered_list_and_a_number_or_words_answer_it(scene):
    a = sale(scene)
    scene.model.will(routes(6), reason())
    asked = text_of(scene.say("cancela la de Norma"))
    assert "¿Por qué se cancela la venta de Norma Beltrán Ríos a Los Cabos?" in asked and "1. Desistió" in asked and "7. Error de captura" in asked and "8. Compró por su cuenta" in asked and "9. Otro" in asked
    assert values(scene, a, "status") == ("active",)
    scene.model.will(answers(), reason(reason="Sin disponibilidad"))
    sent = scene.say("3")
    assert "Motivo: Sin disponibilidad" in text_of(sent) and "Norma Beltrán Ríos a Los Cabos" in text_of(sent) and "Message: \"3\"" in scene.model.shown[-1]
    scene.say(button=proposal_button(sent, "ok"))
    assert values(scene, a, "status", "closure_reason") == ("cancelled", "Sin disponibilidad")


def test_an_answer_that_fits_no_reason_shows_the_list_again(scene):
    sale(scene)
    scene.model.will(routes(6), reason())
    scene.say("cancela la de Norma")
    scene.model.will(answers(), reason())
    assert "¿Por qué se cancela" in text_of(scene.say("pues no sé"))


def test_data_entry_error_is_never_chosen_for_the_person(scene):
    a = sale(scene)
    scene.model.will(routes(6), reason(reason="Error de captura"))
    asked = text_of(scene.say("cancela la de Norma, ya no va a viajar"))
    assert "¿Fue un error de captura?" in asked and "¿Por qué se cancela" in asked and values(scene, a, "status") == ("active",)
    scene.model.will(answers(), reason(reason="Error de captura"))
    sent = scene.say("sí, fue un error de captura")
    done = scene.say(button=proposal_button(sent, "ok"))
    assert "Como es un error de captura, no cuenta en los reportes." in text_of(done) and values(scene, a, "closure_reason") == ("Error de captura",)


def test_asking_to_delete_explains_it_is_not_deleted_and_goes_on_with_the_reason(scene):
    a = sale(scene)
    scene.model.will(routes(6), reason(intent="delete"))
    asked = text_of(scene.say("bórrala, la de Norma"))
    assert "No borro operaciones para que quede el historial. Sí puedo cancelarla con un motivo." in asked and "¿Por qué se cancela" in asked and values(scene, a, "status") == ("active",)
    scene.model.will(answers(), reason(reason="Desistió"))
    sent = scene.say("desistió")
    scene.say(button=proposal_button(sent, "ok"))
    assert values(scene, a, "status") == ("cancelled",) and scene.rows("SELECT count(*) FROM operations WHERE tenant_id = %s")[0][0] == 1       # CAN-08: nothing deleted


def test_reactivating_is_the_owners_and_a_not_cancelled_one_has_nothing_to_reactivate(scene):
    """CAN-05 as decided by Edgar on 2026-10-01: the franchise owner can do it over WhatsApp (see the tests of the reactivation below); anyone else is told it is the owner's."""
    a = quote(scene.conn, scene.tenant, scene.person, "Lorena Quiroz Vega", "Mérida", status="lost")
    scene.model.will(routes(6, "Lorena"))
    said = text_of(scene.say("reactiva la de Lorena"))
    assert "ya está perdida. Reactivarla lo hace el dueño de la franquicia (desde el panel o por aquí)" in said and scene.model.calls == 1       # no second reading: one message covers both
    assert values(scene, a, "status") == ("lost",)
    sale(scene)
    scene.model.will(routes(6), reason(intent="reactivate"))
    assert "no está cancelada, así que no hay nada que reactivar" in text_of(scene.say("reactiva la de Norma"))


def test_descartar_a_cancellation_writes_nothing(scene):
    a = sale(scene)
    sent = propose_cancel(scene)
    assert "la descarté" in text_of(scene.say(button=proposal_button(sent, "no"))) and values(scene, a, "status") == ("active",)


def test_corregir_a_cancellation_asks_the_reason_again_and_stays_a_cancellation(scene):
    a = sale(scene)
    sent = propose_cancel(scene)
    asked = scene.say(button=proposal_button(sent, "fix"))
    assert "Va, la corrijo. ¿Por qué se cancela" in text_of(asked) and values(scene, a, "status") == ("active",)
    scene.model.will(answers(), reason(intent="other", reason="Falta de pago"))                      # the model reads it as "other": the path does not change
    again = scene.say("4")
    assert "Esto entendí: cancelar la venta:" in text_of(again) and "Motivo: Falta de pago" in text_of(again)
    scene.say(button=proposal_button(again, "ok"))
    assert values(scene, a, "status", "closure_reason") == ("cancelled", "Falta de pago")


def test_a_quote_is_marked_lost(scene):
    a = quote(scene.conn, scene.tenant, scene.person, "Marisol Ruiz Vega", "Cancún")
    scene.model.will(routes(6, "Marisol"), reason(reason="Sin respuesta"))
    sent = scene.say("cancela la cotización de Marisol, no contesta")
    assert "cancelar la cotización (se marca como perdida)" in text_of(sent)
    done = scene.say(button=proposal_button(sent, "ok"))
    assert text_of(done) == "Marqué como perdida la cotización de Marisol Ruiz Vega a Cancún. Motivo: Sin respuesta." and values(scene, a, "status") == ("lost",)


def test_the_payments_are_mentioned_and_only_recorded_no_refund_is_computed(scene):
    a = sale(scene)
    with scene.conn.cursor() as cur:
        cur.execute("INSERT INTO payments (tenant_id, operation_id, amount, date) VALUES (%s, %s, 10000, '2026-09-20')", (scene.tenant, a))
    scene.conn.commit()
    sent = propose_cancel(scene)
    assert "Tiene 1 abono por $10,000 MXN: los dejo registrados, no calculo reembolsos." in text_of(sent)
    done = text_of(scene.say(button=proposal_button(sent, "ok")))
    assert "Tenía 1 abono por $10,000 MXN: quedan registrados, no calculo reembolsos." in done and "reembols" in done and "devolver" not in done
    assert scene.rows("SELECT count(*), sum(amount) FROM payments WHERE tenant_id = %s") == [(1, Decimal("10000.00"))]


def test_someone_elses_operation_cannot_be_cancelled_unless_you_are_the_franchise_owner(scene):
    colleague = make_salesperson(scene.conn, scene.tenant)
    a = quote(scene.conn, scene.tenant, colleague, "Pedro Luna Soto", "Oaxaca", kind="sale")
    grant_permissions(scene.conn, scene.person, see_all=True)         # without it the colleague's sale is not even found (document 44)
    scene.model.will(routes(6, "Pedro"))
    assert "Eso solo lo puede hacer el dueño de esa operación o de la franquicia" in text_of(scene.say("cancela la de Pedro")) and values(scene, a, "status") == ("active",)
    scene.model.will(routes(6, "Pedro"), reason(reason="Otro"))
    sent = scene.say("cancela la de Pedro, otro motivo", role="owner")
    scene.say(button=proposal_button(sent, "ok"), role="owner")
    assert values(scene, a, "status") == ("cancelled",)


def test_a_cancellation_whose_operation_moved_before_the_tap_is_refused(scene):
    a = sale(scene)
    sent = propose_cancel(scene)
    with scene.conn.cursor() as cur:
        cur.execute("UPDATE operations SET hotel = 'Riu', version = version + 1 WHERE id = %s", (a,))
    scene.conn.commit()
    assert "cambió mientras confirmabas" in text_of(scene.say(button=proposal_button(sent, "ok"))) and values(scene, a, "status") == ("active",)


def test_a_reading_that_fails_shows_the_list_and_a_spent_budget_is_said(scene):
    a = sale(scene)
    scene.model.will(routes(6), *TWICE)
    shown = text_of(scene.say("cancela la de Norma"))
    assert "No me quedó claro." in shown and "1. Desistió" in shown and values(scene, a, "status") == ("active",)                # the list again, never a lost cancellation
    scene.model.will(routes(6), spend.BudgetExceeded("daily cap"))
    assert "Algo falló de mi lado" in text_of(scene.say("cancela la de Norma")) and values(scene, a, "status") == ("active",)


def test_the_two_paths_do_not_mix_a_change_never_cancels_and_a_cancellation_never_changes(scene):
    a = sale(scene)
    scene.model.will(routes(5), reading(item("closure_reason", "Desistió", "Desistió")))
    assert "sigue abierta" in text_of(scene.say("el motivo de Norma es Desistió")) and values(scene, a, "status") == ("active",)
    scene.model.will(routes(6), reason(reason="Desistió"))
    scene.say("cancela la de Norma, desistió")
    assert values(scene, a, "price" if False else "hotel") == ("",) and values(scene, a, "status") == ("active",)                          # only the proposal exists until the tap


def test_a_change_after_a_cancellation_cannot_touch_the_data(scene):
    a = sale(scene)
    sent = propose_cancel(scene)
    scene.say(button=proposal_button(sent, "ok"))
    scene.model.will(routes(5), reading(item("price", "1 mil", "1000")))
    assert "está cancelada y ya no se edita" in text_of(scene.say("el precio de Norma es 1 mil")) and values(scene, a, "sale_price") == (Decimal("50000.00"),)


# ---- the franchise owner reactivates (CAN-05, decided by Edgar 2026-10-01) ----

def cancelled_sale(scene, why="Desistió"):
    from staff_bot_v2.nodes.change_tools import cancel_operation
    a = sale(scene)
    cancel_operation(scene.conn, scene.tenant, scene.person, False, operation_id=a, reason=why)
    return a


def reactivation_proposal(scene):
    scene.model.will(routes(6), reason(intent="reactivate"))
    return scene.say("reactiva la de Norma", role="owner")


def test_the_franchise_owner_reactivates_with_a_confirmation_that_says_why_it_was_closed_and_what_does_not_come_back(scene):
    a = cancelled_sale(scene, "Mejor precio afuera")
    sent = reactivation_proposal(scene)
    shown = text_of(sent)
    assert "Esto entendí: reactivar la venta:" in shown and "Estaba cancelada por: Mejor precio afuera" in shown and "recordatorios que se apagaron" in shown and "¿La reactivo así?" in shown
    assert values(scene, a, "status") == ("cancelled",) and sent[-1][0] == "buttons"                        # nothing before the tap
    done = scene.say(button=proposal_button(sent, "ok"), role="owner")
    assert text_of(done) == "Hecho: en la venta de Norma Beltrán Ríos a Los Cabos, el estado pasó de cancelada a activa."
    assert values(scene, a, "status", "closure_reason") == ("active", None)


def test_a_salesperson_who_is_not_the_franchise_owner_is_told_it_is_the_owners_and_nothing_is_read(scene):
    a = cancelled_sale(scene)
    scene.model.will(routes(6))
    said = text_of(scene.say("reactiva la de Norma"))
    assert "Reactivarla lo hace el dueño de la franquicia" in said and scene.model.calls == 1 and values(scene, a, "status") == ("cancelled",)


def test_the_owner_who_says_cancel_again_is_told_it_is_cancelled_and_how_to_reactivate_it(scene):
    a = cancelled_sale(scene)
    scene.model.will(routes(6), reason(intent="cancel", reason="Desistió"))
    said = text_of(scene.say("cancela la de Norma, desistió", role="owner"))
    assert "ya está cancelada. Si quieres que vuelva a estar activa dime «reactívala»" in said and values(scene, a, "status") == ("cancelled",)


def test_descartar_a_reactivation_writes_nothing_and_corregir_sets_it_aside(scene):
    a = cancelled_sale(scene)
    sent = reactivation_proposal(scene)
    assert "la descarté" in text_of(scene.say(button=proposal_button(sent, "no"), role="owner")) and values(scene, a, "status") == ("cancelled",)
    sent = reactivation_proposal(scene)
    assert "Va, no la reactivo" in text_of(scene.say(button=proposal_button(sent, "fix"), role="owner")) and values(scene, a, "status") == ("cancelled",)


def test_a_reactivation_whose_operation_moved_before_the_tap_is_refused_and_the_second_tap_repeats_the_result(scene):
    a = cancelled_sale(scene)
    sent = reactivation_proposal(scene)
    with scene.conn.cursor() as cur:
        cur.execute("UPDATE operations SET version = version + 1 WHERE id = %s", (a,))
    scene.conn.commit()
    assert "cambió mientras confirmabas" in text_of(scene.say(button=proposal_button(sent, "ok"), role="owner")) and values(scene, a, "status") == ("cancelled",)
    sent = reactivation_proposal(scene)
    button = proposal_button(sent, "ok")
    scene.say(button=button, role="owner")
    assert "pasó de cancelada a activa" in text_of(scene.say(button=button, role="owner")) and values(scene, a, "status") == ("active",)


def test_a_lost_quote_is_reactivated_too(scene):
    a = quote(scene.conn, scene.tenant, scene.person, "Marisol Ruiz Vega", "Cancún", status="lost")
    scene.model.will(routes(6, "Marisol"), reason(intent="reactivate"))
    sent = scene.say("reactiva la cotización de Marisol", role="owner")
    assert "reactivar la cotización" in text_of(sent) and "Estaba perdida por: Desistió" in text_of(sent)
    done = text_of(scene.say(button=proposal_button(sent, "ok"), role="owner"))
    assert "el estado pasó de perdida a activa" in done and values(scene, a, "status") == ("active",)


# ---- answers fill the slots of what was already read (2026-10-02): the answer is read alone; nothing already read is lost ----

def test_the_valid_entries_are_kept_while_another_is_asked_and_the_answer_is_read_alone_and_fills_only_that_slot(scene):
    a = sale(scene)
    scene.model.will(routes(5), reading(item("departure_date", "el 24", "2026-12-24"), item("hotel", "Riu", "Riu")))              # the entry with the problem comes FIRST: the valid one after it must not be lost
    assert "¿De qué mes es la fecha de salida?" in text_of(scene.say("la salida de Norma es el 24 y el hotel Riu"))
    assert values(scene, a, "hotel")[0] in ("", None)                  # nothing written while something is asked
    scene.model.will(answers(), reading(item("departure_date", "el 24 de diciembre", "2026-12-24")))
    sent = scene.say("el 24 de diciembre")
    assert "Riu" in text_of(sent) and "24 dic 2026" in text_of(sent)                                                  # the hotel read in the first message was not lost
    assert "The assistant had asked about the field departure_date" in scene.model.shown[-1] and "Riu" not in scene.model.shown[-1]


def test_two_entries_with_a_problem_are_asked_one_after_the_other_and_none_is_dropped(scene):
    a = sale(scene)
    scene.model.will(routes(5), reading(item("price", None, None, relative=True), item("departure_date", "el 24", "2026-12-24")))
    assert "Dime el valor final" in text_of(scene.say("súbele 500 al precio de Norma y la salida el 24"))
    scene.model.will(answers(), reading(item("price", "53 mil", "53000")))
    assert "¿De qué mes es la fecha de salida?" in text_of(scene.say("53 mil"))
    scene.model.will(answers(), reading(item("departure_date", "el 24 de diciembre", "2026-12-24")))
    sent = scene.say("el 24 de diciembre")
    assert "El precio: de $50,000 MXN a $53,000 MXN" in text_of(sent) and "24 dic 2026" in text_of(sent)
    scene.say(button=proposal_button(sent, "ok"))
    assert values(scene, a, "sale_price", "departure_date") == (Decimal("53000.00"), values(scene, a, "departure_date")[0]) and values(scene, a, "departure_date")[0].isoformat() == "2026-12-24"


def test_an_answer_about_another_field_does_not_fill_the_slot_asked(scene):
    a = sale(scene)
    scene.model.will(routes(5), reading(item("price", None, None, relative=True)))
    scene.say("súbele 500 al precio de Norma")
    scene.model.will(answers(), reading(item("hotel", "Riu", "Riu")))
    again = text_of(scene.say("mejor ponle hotel Riu"))
    assert "Dime el valor final" in again and values(scene, a, "sale_price") == (Decimal("50000.00"),)


def test_corregir_replaces_the_field_it_says_and_keeps_the_other_changes_of_the_proposal(scene):
    a = sale(scene)
    scene.model.will(routes(5), reading(item("price", "52 mil", "52000"), item("hotel", "Riu", "Riu")))
    sent = scene.say("el precio de Norma es 52 mil y el hotel Riu")
    scene.say(button=proposal_button(sent, "fix"))
    scene.model.will(answers(), reading(item("price", "53 mil", "53000")))
    again = scene.say("mejor 53 mil")
    assert "de $50,000 MXN a $53,000 MXN" in text_of(again) and "Riu" in text_of(again)
    scene.say(button=proposal_button(again, "ok"))
    assert values(scene, a, "sale_price") == (Decimal("53000.00"),)


def test_a_question_stored_before_the_slots_existed_is_asked_again_not_continued(scene):
    from staff_bot_v2.nodes import ask_for_data as afd
    from staff_bot_v2.nodes.ask_for_data import QuestionKind
    a = sale(scene)
    afd.open_question(scene.conn, scene.tenant, scene.person, QuestionKind.CHANGE_DATA,
                      {"flow": "change", "purpose": "data", "path": "change", "operation_id": a, "text": "súbele 500", "lead": "Cambio.", "ask": "¿En cuánto queda?"}, [], operation_id=a)
    scene.model.will(answers())
    assert "esa pregunta ya no está vigente" in text_of(scene.say("52 mil"))


def test_a_reference_the_router_returned_with_the_words_la_venta_de_still_finds_the_operation_for_a_change_and_for_a_cancellation(scene):
    sale(scene)
    scene.model.will(routes(5, reference="la venta de Norma"), reading(item("price", "52 mil", "52000")))
    assert "El precio: de $50,000 MXN a $52,000 MXN" in text_of(scene.say("el precio de la venta de Norma es 52 mil"))
    scene.model.will(routes(6, reference="la venta de Norma"), reason("cancel", "Desistió"))
    assert "cancelar la venta" in text_of(scene.say("cancela la venta de Norma, ya no quiso")).lower()


# ---- a sale cannot be dated in the future (real chat, 2026-10-07: «6 de enero» became 6 ene 2027 and the sale left «este año») ----

def test_a_future_date_of_sale_or_quote_is_refused_by_the_one_check_every_path_goes_through(scene):
    from datetime import date, timedelta
    from staff_bot_v2.nodes.change_tools import Change, refusal
    operation = load_operation(scene.conn, scene.tenant, sale(scene))
    assert operation.today is not None
    tomorrow = operation.today + timedelta(days=1)
    why = refusal(operation, [Change("operation_date", tomorrow)], salesperson_id=scene.person, is_owner=True)
    assert why and "no puede ser futura" in why
    assert refusal(operation, [Change("operation_date", operation.today)], salesperson_id=scene.person, is_owner=True) is None            # today is fine
    assert refusal(operation, [Change("operation_date", date(2026, 1, 6))], salesperson_id=scene.person, is_owner=True) is None


def test_a_day_and_month_with_no_year_for_the_date_of_a_sale_is_the_latest_one_that_is_not_in_the_future(scene):
    """The reading resolved «6 de <a month that has not come yet>» to the NEXT such day (a future year); a sale already happened, so it is this year's: the latest one that is not in the future."""
    from datetime import date
    operation_id = sale(scene)
    today = load_operation(scene.conn, scene.tenant, operation_id).today
    months = ("enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre")
    month = today.month % 12 + 1                                 # a month that has not come yet this year (January, if it is December)
    next_one = date(today.year + (1 if month == 1 else 0), month, 6)
    said = f"6 de {months[month - 1]}"
    scene.model.will(routes(5), reading(item("operation_date", said, next_one.isoformat())))
    sent = scene.say(f"cambia la fecha de venta de Norma al {said}")
    assert "no puede ser futura" not in text_of(sent) and "No lo hice" not in text_of(sent)
    button = next(b["id"] for _, body in sent for b in (body.get("buttons") or []) if b["id"].endswith(":ok")) if any(body.get("buttons") for _, body in sent) else None
    if button:
        scene.say(button=button)
    saved = values(scene, operation_id, "sale_date")[0]
    assert saved is not None and saved <= today and (saved.month, saved.day) == (month, 6) and saved.year == next_one.year - 1


def test_a_date_said_with_a_future_year_is_refused_not_moved(scene):
    operation_id = sale(scene)
    before = values(scene, operation_id, "sale_date")[0]
    scene.model.will(routes(5), reading(item("operation_date", "6 de enero de 2099", "2099-01-06")))
    sent = scene.say("cambia la fecha de venta de Norma al 6 de enero de 2099")
    assert "no puede ser futura" in text_of(sent) and values(scene, operation_id, "sale_date")[0] == before
