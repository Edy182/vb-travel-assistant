# -*- coding: utf-8 -*-
"""The detail of ONE operation as a card (Edgar, 2026-10-03: "cuando da el detalle ... en un formato ordenado de lista", for quotes and sales; document 07): the folio and the client in bold, the state, then the groups Viaje, Dinero, Abonos, Reserva and
Notas with one "label: value" per line, and ONE last line with what is not recorded. Built by code when the person asks for the operation itself ("folio 7", "dime del folio 7"); a question about one fact ("a qué hora sale el folio 7") keeps its
answer from the model."""
import pytest

from staff_bot_v2.nodes.compose_answer import AnswerText, render_detail
from staff_bot_v2.nodes.plan_query import QueryPlan, check_plan
from staff_bot_v2.nodes.find_operation import asks_for_a_folio
from staff_bot_v2.tests.test_convert_quote import quote
from staff_bot_v2.tests.test_query_flow import plan, sale, talking  # noqa: F401
from staff_bot_v2.tests.test_register_flow import conn  # noqa: F401
from staff_bot_v2.tests.test_turn import link_secret, route, scene  # noqa: F401

SALE = dict(folio=1, type="sale", status="active", client="Julian Rivas", destination="Cancún", departure_date="2026-12-20", return_date="2027-01-01", payment_due_date="2026-10-15", booked_on="2026-09-30", adults=1, children=0,
            price="48000.00", currency="MXN", supplier="Travel inn", salesperson="Edgar Duarte", commission="2000.00", paid="30000.00", balance="18000.00",
            passengers=[dict(name="Julian Rivas", type="adult", age=None, primary=True)], flights=[],
            payments=[dict(amount="20000.00", currency="MXN", paid_in=None, paid_currency=None, date="2026-10-01"), dict(amount="10000.00", currency="MXN", paid_in=None, paid_currency=None, date="2026-10-02")])
QUOTE = dict(folio=3, type="quote", status="lost", client="Valerie Bala", destination="Cancún", departure_date="2026-12-19", return_date="2026-12-26", adults=5, children=0, price="28502.00", currency="MXN", closure_reason="Error de captura",
             salesperson="Edgar Duarte", quoted_on="2026-10-03", commission="(solo la ve quien registró la operación o el dueño de la franquicia)", notes="Solo boletos de avión; *cotización* enviada por enlace",
             flights=[dict(leg="outbound", airline="Aeroméxico", number="AM123", **{"from": "MEX", "to": "CUN"}, departs="2026-12-19 17:45", arrives=None)], passengers=[], payments=[])


# --- the card ---

def test_the_whole_card_of_an_active_sale():
    assert render_detail(SALE) == (
        "*Referencia 1: Julian Rivas*\nVenta activa\n\n"
        "*Viaje*\nDestino: Cancún\nSalida: 20 dic 2026\nRegreso: 1 ene 2027\nPasajeros: Julian Rivas (adulto)\n\n"
        "*Dinero*\nPrecio: $48,000 MXN\nPagado: $30,000 MXN\nSaldo: $18,000 MXN\nFecha límite de pago: 15 oct 2026\nComisión: $2,000 MXN\n\n"
        "*Abonos*\n1 oct 2026: $20,000 MXN\n2 oct 2026: $10,000 MXN\n\n"
        "*Reserva*\nProveedor: Travel inn\nVendedor: Edgar Duarte\nFecha de venta: 30 sep 2026\n\n"
        "Sin registrar: teléfono del cliente, hotel, ciudad de salida, número de reserva")


def test_the_whole_card_of_a_cancelled_quote_with_a_flight_and_a_hidden_commission():
    assert render_detail(QUOTE) == (
        "*Referencia 3: Valerie Bala*\nCotización perdida (motivo: Error de captura)\n\n"
        "*Viaje*\nDestino: Cancún\nSalida: 19 dic 2026\nRegreso: 26 dic 2026\nIda: Aeroméxico AM123, MEX a CUN, 19 dic 2026 17:45\nViajan: 5 adultos\n\n"
        "*Dinero*\nPrecio: $28,502 MXN\n\n"
        "*Reserva*\nVendedor: Edgar Duarte\nFecha de cotización: 3 oct 2026\n\n"
        "*Notas*\nSolo boletos de avión; cotización enviada por enlace\n\n"
        "Sin registrar: teléfono del cliente, hotel, ciudad de salida, proveedor")


def test_a_cancelled_sale_says_cancelada_and_a_lost_quote_says_perdida_each_with_the_motivo():
    for kind, status in (("sale", "cancelled"), ("quote", "lost")):
        card = render_detail(dict(SALE, type=kind, status=status, closure_reason="Desistió"))
        assert card.split("\n")[1] == f"{'Venta cancelada' if kind == 'sale' else 'Cotización perdida'} (motivo: Desistió)"


def test_the_commission_is_shown_only_when_the_tool_let_this_person_see_it_and_a_hidden_one_is_not_called_missing():
    hidden = render_detail(dict(SALE, commission="(solo la ve quien registró la operación o el dueño de la franquicia)"))
    assert "Comisión" not in hidden and "solo la ve" not in hidden and "comisión" not in hidden.split("Sin registrar:")[1]
    assert "Comisión: $2,000 MXN" in render_detail(SALE)


def test_a_sale_with_no_commission_recorded_says_so_in_the_last_line():
    assert "comisión" in render_detail(dict(SALE, commission=None)).split("Sin registrar:")[1]


def test_a_minimal_record_has_no_none_no_empty_group_and_says_what_is_missing():
    card = render_detail(dict(folio=None, type="quote", status="active", client="Ana", destination="Roma", currency="MXN"))
    assert card == ("*Sin referencia: Ana*\nCotización activa\n\n*Viaje*\nDestino: Roma\n\n"
                    "Sin registrar: fecha de salida, fecha de regreso, precio, teléfono del cliente, hotel, ciudad de salida, proveedor")
    assert "None" not in card and "*Dinero*" not in card and "*Abonos*" not in card and "*Notas*" not in card


def test_the_marks_of_the_formatting_inside_the_values_cannot_break_the_card():
    card = render_detail(dict(SALE, client="Ana *VIP* _Luna_", hotel="Riu ~Palace~ `5`", notes="*urgente*"))
    assert card.startswith("*Referencia 1: Ana VIP Luna*\n") and "Hotel: Riu Palace 5" in card and "*Notas*\nurgente" in card


def test_long_notes_are_cut_with_an_ellipsis():
    card = render_detail(dict(SALE, notes="x" * 400))
    assert "*Notas*\n" + "x" * 300 + "…" in card and "x" * 301 not in card


def test_a_payment_in_another_currency_says_what_was_paid_and_the_children_have_their_age():
    card = render_detail(dict(SALE, payments=[dict(amount="17000.00", currency="MXN", paid_in="1000.00", paid_currency="USD", date="2026-10-01")],
                              passengers=[dict(name="Ana", type="adult", age=None, primary=True), dict(name="Beto", type="child", age=7, primary=False)]))
    assert "1 oct 2026: $17,000 MXN (pagó $1,000 USD)" in card and "Pasajeros: Ana (adulto), Beto (menor, 7 años)" in card


def test_without_a_list_of_passengers_the_counts_are_said_in_singular_and_plural():
    def travellers(**kw):
        return next(line for line in render_detail(dict(SALE, passengers=[], **kw)).split("\n") if line.startswith("Viajan:"))        # the WHOLE line: "1 adulto" is inside "1 adultos"
    assert travellers(adults=1, children=0) == "Viajan: 1 adulto"
    assert travellers(adults=2, children=1) == "Viajan: 2 adultos, 1 menor"
    assert travellers(adults=1, children=2) == "Viajan: 1 adulto, 2 menores"


def test_no_separator_marks_between_the_fields():
    card = render_detail(SALE)
    assert "·" not in card and "•" not in card and " | " not in card


# --- the message that asks for the operation itself ---

@pytest.mark.parametrize("text", ["folio 7", "Folio 7", "Referencia 7", "la referencia 7", "dime de la referencia 7", "detalle de la referencia #7", "referencia7", "el folio 7", "dime del folio 7", "detalle del folio 7", "muéstrame el folio número 7", "datos del folio #7", "ver folio 7", "Dame el folio: 7", "folio7"])
def test_a_message_that_only_asks_for_a_folio_is_recognised(text):
    assert asks_for_a_folio(text)


@pytest.mark.parametrize("text", ["a qué hora sale el folio 7", "a qué hora sale la referencia 7", "cancela la referencia 7", "referencia", "referencias 7", "cancela el folio 7", "abona 10 mil al folio 7", "cuánto debe el folio 7", "folio 7 y folio 8", "el 7", "7", "folio", "dime del folio", "folios 7", "", None])
def test_a_message_with_any_other_word_or_no_number_is_not(text):
    assert not asks_for_a_folio(text)


# --- the flow ---

def folio_of(scene, operation_id):
    return scene.rows("SELECT folio_number FROM operations WHERE tenant_id = %s AND id = " + str(int(operation_id)))[0][0]


@pytest.mark.parametrize("phrase", ["folio {n}", "dime del folio {n}", "referencia {n}", "dime de la referencia {n}"])
def test_asking_for_a_folio_gives_the_card_by_code_and_the_model_does_not_write_it(scene, phrase):
    a = sale(scene, "Norma Beltrán Ríos", "Los Cabos", price="50000", commission="3000")
    n = folio_of(scene, a)
    scene.model.will(route(4), plan(one_operation=True, folio_number=n))
    [(kind, body)] = scene.say(phrase.format(n=n))
    assert scene.model.calls == 2                                                                  # the router and the plan: nothing writes the answer
    assert body["body"].startswith(f"*Referencia {n}: Norma Beltrán Ríos*\nVenta activa\n\n*Viaje*\nDestino: Los Cabos") and "*Dinero*\nPrecio: $50,000 MXN" in body["body"] and "Comisión: $3,000 MXN" in body["body"]


def test_the_card_is_given_even_if_the_plan_did_not_mark_it_as_one_operation(scene):
    a = quote(scene.conn, scene.tenant, scene.person, "Valerie Bala Cano", "Cancún")
    n = folio_of(scene, a)
    scene.model.will(route(4), plan(one_operation=False, folio_number=n))
    [(kind, body)] = scene.say(f"folio {n}")
    assert scene.model.calls == 2 and body["body"].startswith(f"*Referencia {n}: Valerie Bala Cano*\nCotización activa")


def test_a_quote_that_fell_through_says_perdida_in_its_card(scene):
    a = quote(scene.conn, scene.tenant, scene.person, "Valerie Bala Cano", "Cancún", status="lost")
    n = folio_of(scene, a)
    scene.model.will(route(4), plan(one_operation=True, folio_number=n))
    [(kind, body)] = scene.say(f"folio {n}")
    assert body["body"].split("\n")[1] == "Cotización perdida (motivo: Desistió)"                  # the test factory closes it with that reason


def test_a_question_about_one_fact_of_the_operation_is_still_answered_by_the_model(scene):
    a = sale(scene, "Norma Beltrán Ríos", "Los Cabos", price="50000", commission="3000")
    n = folio_of(scene, a)
    scene.model.will(route(4), plan(one_operation=True, folio_number=n), AnswerText(text="Norma sale el 20 de diciembre."))
    [(kind, body)] = scene.say(f"a qué hora sale el folio {n}")
    assert scene.model.calls == 3 and body["body"] == "Norma sale el 20 de diciembre."


def test_a_folio_that_does_not_exist_is_said_with_its_number_and_no_card(scene):
    scene.model.will(route(4), plan(one_operation=True, folio_number=987654))
    [(kind, body)] = scene.say("folio 987654")
    assert scene.model.calls == 2 and body["body"] == "No encontré la referencia 987654 en tu franquicia. Revisa el número, o dime el nombre del cliente o el destino."


def test_the_card_leaves_the_operation_in_focus_so_the_next_message_can_say_the_one_i_mean(scene):
    from staff_bot_v2 import query_flow
    from staff_bot_v2.tests.test_query_flow import TODAY
    a = sale(scene, "Norma Beltrán Ríos", "Los Cabos", price="50000", commission="3000")
    n = folio_of(scene, a)
    scene.model.will(plan(one_operation=True, folio_number=n))
    answered = query_flow.ask_step(scene.conn, scene.model, scene.person_state(), f"folio {n}", today=TODAY)
    assert answered["active_operation"] == a and answered["result"]["data"]["text"].startswith(f"*Referencia {n}: Norma Beltrán Ríos*")


# --- by NAME: the plan says the person asked for the whole record (`whole_record`) ---

def test_the_card_by_name_when_the_plan_says_the_whole_record_is_asked_and_the_model_does_not_write_it(scene):
    a = sale(scene, "Norma Beltrán Ríos", "Los Cabos", price="50000", commission="3000")
    scene.model.will(route(4), plan(one_operation=True, whole_record=True, client="Norma"))
    [(kind, body)] = scene.say("dime de Norma")
    assert scene.model.calls == 2 and body["body"].startswith(f"*Referencia {folio_of(scene, a)}: Norma Beltrán Ríos*\nVenta activa\n\n*Viaje*")


def test_a_question_about_one_fact_by_name_is_still_answered_by_the_model(scene):
    sale(scene, "Norma Beltrán Ríos", "Los Cabos", price="50000", commission="3000")
    scene.model.will(route(4), plan(one_operation=True, whole_record=False, client="Norma"), AnswerText(text="Norma debe $50,000 MXN."))
    [(kind, body)] = scene.say("cuánto debe Norma")
    assert scene.model.calls == 3 and body["body"] == "Norma debe $50,000 MXN."


def test_two_matches_ask_which_and_the_choice_is_answered_with_the_card_when_the_whole_record_was_asked(scene):
    a = sale(scene, "Julián Rivas Carmona", "Cancún")
    sale(scene, "Julián Soto Vega", "Mérida")
    scene.model.will(route(4), plan(one_operation=True, whole_record=True, client="Julián"))
    [(kind, body)] = scene.say("dime de Julián")
    assert kind == "buttons" and "¿De cuál hablas?" in body["body"] and scene.model.calls == 2
    sent = scene.say(button=next(b["id"] for b in body["buttons"] if "Rivas" in b["label"]))
    assert scene.model.calls == 2 and sent[-1][1]["body"].startswith(f"*Referencia {folio_of(scene, a)}: Julián Rivas Carmona*") and "Soto" not in sent[-1][1]["body"]


def test_the_choice_of_a_question_about_one_fact_is_still_answered_by_the_model(scene):
    sale(scene, "Julián Rivas Carmona", "Cancún")
    sale(scene, "Julián Soto Vega", "Mérida")
    scene.model.will(route(4), plan(one_operation=True, whole_record=False, client="Julián"))
    [(kind, body)] = scene.say("cuándo sale Julián")
    scene.model.will(AnswerText(text="Julián Rivas Carmona sale el 20 de diciembre."))
    sent = scene.say(button=next(b["id"] for b in body["buttons"] if "Rivas" in b["label"]))
    assert scene.model.calls == 3 and sent[-1][1]["body"] == "Julián Rivas Carmona sale el 20 de diciembre."


def test_the_whole_record_by_name_with_an_operation_in_focus_and_no_name_is_that_operations_card(scene, talking):
    a = sale(scene, "Norma Beltrán Ríos", "Los Cabos", price="50000", commission="3000")
    scene.model.will(route(4), plan(one_operation=True, whole_record=True, client="Norma"))
    scene.say("dime de Norma")
    scene.model.will(route(4), plan(one_operation=True, whole_record=True))                         # "dame todos los datos de esa": no name, the one in focus
    [(kind, body)] = scene.say("dame todos los datos de esa")
    assert body["body"].startswith(f"*Referencia {folio_of(scene, a)}: Norma Beltrán Ríos*")


@pytest.mark.parametrize("tool, one, whole, expected", [("search_operations", True, True, True), ("search_operations", True, False, False), ("search_operations", False, True, False),
                                                         ("aggregate_summary", True, True, False), ("look_up_supplier", True, True, False), ("unsupported", True, True, False)])
def test_the_whole_record_travels_only_with_one_operation_of_search_operations(tool, one, whole, expected):
    base = dict(tool=tool, one_operation=one, whole_record=whole, client=None, destination=None, operation_type=None, status=None, folio_number=None, booking_number=None, date_field=None, date_from=None, date_to=None,
                metric="commissions" if tool == "aggregate_summary" else None, whose=None, supplier=None, person=None, document_type=None, all_time=False)
    assert check_plan(QueryPlan(**base)).whole_record is expected

