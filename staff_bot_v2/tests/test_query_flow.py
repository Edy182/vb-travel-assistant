# -*- coding: utf-8 -*-
"""The query subgraph (document 07; rules CST-01 to CST-06, CST-08, GEN-01 to GEN-06): the checks of the model's figures, the nodes one by one, and whole conversations through the
parent graph with a fake model."""
import re
from datetime import date

import pytest

from staff_bot_v2.tests._factories import grant_permissions
from staff_bot_v2 import spend
from staff_bot_v2.nodes import answer_general as general
from staff_bot_v2.nodes.compose_answer import AnswerText, compose_answer, render
from staff_bot_v2.nodes.plan_query import QueryPlan, check_plan
from staff_bot_v2.nodes.verify_figures import unverified_figures
from staff_bot_v2.tests._factories import make_salesperson, make_tenant
from staff_bot_v2.tests.test_convert_quote import quote
from staff_bot_v2.tests.test_register_flow import conn  # noqa: F401
from staff_bot_v2.tests.test_turn import TWICE, link_secret, route, scene  # noqa: F401
from staff_bot_v2.tests.test_query_tools import pay, set_dates

TODAY = date(2026, 9, 29)


def plan(**kw) -> QueryPlan:
    base = dict(tool="search_operations", one_operation=False, whole_record=False, client=None, destination=None, operation_type=None, status=None, folio_number=None, booking_number=None,
                date_field=None, date_from=None, date_to=None, metric=None, whose=None, supplier=None, person=None, document_type=None, all_time=False)
    return QueryPlan(**{**base, **kw})


def said(text: str) -> AnswerText:
    return AnswerText(text=text)


RESULTS = {"tool": "search_operations", "total": 1, "shown": 1, "operations": [
    {"folio": 12, "type": "sale", "status": "active", "client": "Norma Beltrán Ríos", "destination": "Los Cabos", "departure_date": "2026-12-20", "price": "52500.00", "currency": "MXN",
     "balance": "40000.00", "client_phone": "+525512345678"}]}


# ---- verify_figures (CST-06) ----

@pytest.mark.parametrize("answer", [
    "Norma va a Los Cabos, sale el 20 de diciembre, $52,500 MXN, folio 12.",
    "Sale el 20 dic 2026 y le faltan 40000.00 MXN.",
    "Hay 1 venta: folio 12, saldo $40,000 MXN.",
    "Su teléfono es +525512345678.",
    "Sin cifras: Norma viaja a Los Cabos.",
])
def test_an_answer_whose_figures_are_all_in_the_results_passes(answer):
    assert unverified_figures(answer, RESULTS) == []


@pytest.mark.parametrize("answer,flagged", [
    ("Cuesta $53,000 MXN.", "53,000"),                                  # an invented amount
    ("Sale el 21 de diciembre.", "21 de diciembre"),                     # a wrong day
    ("Sale el 20 de enero.", "20 de enero"),                             # a wrong month
    ("Sale el 20 de diciembre de 2027.", "20 de diciembre de 2027"),     # a wrong year
    ("Pagó 12,500 MXN y debe 40,000 MXN.", "12,500"),                    # an amount the tools did not hand over
    ("Son 2 ventas en total.", "2"),                                     # a count the tools did not give
    ("Su teléfono es +525512345679.", "525512345679"),
])
def test_a_figure_the_results_do_not_contain_is_flagged(answer, flagged):
    assert flagged in unverified_figures(answer, RESULTS)


def test_a_sum_the_model_computed_itself_is_flagged_because_the_tools_are_the_ones_that_add():
    results = {"tool": "aggregate_summary", "metric": "commissions", "yours": [{"currency": "MXN", "total": "3000.00", "count": 1}, {"currency": "USD", "total": "200.00", "count": 1}]}
    assert unverified_figures("Tienes $3,000 MXN y $200 USD.", results) == []
    assert unverified_figures("En total son 3,200.", results) == ["3,200"]


def test_a_number_inside_a_hostile_text_of_the_results_does_not_make_other_numbers_true():
    results = {"tool": "search_operations", "total": 1, "shown": 1, "operations": [{"folio": 3, "client": "Ana", "notes": "dijo que serían 99999 pesos"}]}
    assert unverified_figures("Cuesta $99,999.", results) == []          # documented limit: a figure that IS in the data passes; the harm is bounded to real figures


# ---- plan_query: the model proposes, the code decides ----

def test_a_plan_keeps_only_what_the_code_accepts():
    checked = check_plan(plan(client="  Julián   Rivas  ", one_operation=True, folio_number=-4, date_field="departure", date_from="2026-12-31", date_to="2026-12-01"))
    assert (checked.client, checked.folio_number, checked.date_from, checked.date_to) == ("Julián Rivas", None, date(2026, 12, 1), date(2026, 12, 31))
    assert check_plan(plan(date_field="departure", date_from="not a date")).date_field is None     # no usable date, no date filter
    assert len(check_plan(plan(client="x" * 500)).client) == 80


def test_whose_only_travels_with_the_commissions_metric():
    assert check_plan(plan(tool="aggregate_summary", metric="commissions", whose="franchise")).whose == "franchise"
    assert check_plan(plan(tool="aggregate_summary", metric="payments_due", whose="franchise")).whose is None


def test_an_aggregate_needs_a_known_metric_and_a_supplier_lookup_needs_a_name_or_it_is_unsupported():
    assert check_plan(plan(tool="aggregate_summary", metric="commissions")).metric == "commissions"
    assert check_plan(plan(tool="aggregate_summary", metric=None)).tool == "unsupported"
    assert check_plan(plan(tool="look_up_supplier", supplier="Mayoreo Sol")).tool == "look_up_supplier"
    assert check_plan(plan(tool="look_up_supplier")).tool == "look_up_supplier"                         # no name: the directory itself, listed
    assert check_plan(plan(tool="unsupported")).tool == "unsupported"


# ---- compose_answer ----

def test_a_faithful_answer_is_sent_as_the_model_wrote_it_after_one_call(conn, scene):
    scene.model.will(said("Norma debe $40,000 MXN de su viaje a Los Cabos."))
    assert compose_answer(conn, scene.tenant, scene.model, question="q", results=RESULTS) == ("Norma debe $40,000 MXN de su viaje a Los Cabos.", True)
    assert scene.model.calls == 1


def test_an_invented_figure_gets_one_regeneration_that_names_it(conn, scene):
    scene.model.will(said("Norma debe $45,000 MXN."), said("Norma debe $40,000 MXN."))
    text, verified = compose_answer(conn, scene.tenant, scene.model, question="q", results=RESULTS)
    assert (text, verified, scene.model.calls) == ("Norma debe $40,000 MXN.", True, 2)
    assert "45,000" in scene.model.shown[1]                                       # the second call was told which figure was not in the data


def test_two_invented_answers_are_replaced_by_the_code_rendering_and_no_figure_is_invented(conn, scene):
    scene.model.will(said("Debe $45,000 MXN."), said("Debe $46,000 MXN."))
    text, verified = compose_answer(conn, scene.tenant, scene.model, question="q", results=RESULTS)
    assert verified is False and "45,000" not in text and "46,000" not in text and "Norma Beltrán Ríos" in text and "$40,000 MXN" in text
    assert unverified_figures(text, RESULTS) == []


def test_a_model_that_cannot_fill_the_schema_does_not_leave_the_question_unanswered(conn, scene):
    scene.model.will(*TWICE)
    text, verified = compose_answer(conn, scene.tenant, scene.model, question="q", results=RESULTS)
    assert verified is False and "Norma Beltrán Ríos" in text


def test_nothing_found_is_said_by_the_code_without_calling_the_model(conn, scene):
    text, _ = compose_answer(conn, scene.tenant, scene.model, question="q", results={"tool": "search_operations", "total": 0, "shown": 0, "operations": []})
    assert "No encontré nada" in text and scene.model.calls == 0


def _empty(**searched):
    period = searched.pop("period", None)
    return {"tool": "search_operations", "total": 0, "shown": 0, "operations": [], "ids": [], "searched": searched, **({"period": period} if period else {})}


def test_an_empty_search_by_period_says_the_period_and_does_not_ask_for_a_name(conn, scene):
    """Edgar, 2026-10-16: «qué cotizaciones tuve el mes pasado» was answered «dime el nombre del cliente o el destino»."""
    text, _ = compose_answer(conn, scene.tenant, scene.model, question="q", results=_empty(type="quote", period={"from": "2026-09-01", "to": "2026-09-30"}))
    assert text == "No encontré cotizaciones del 1 sep 2026 al 30 sep 2026. ¿Quieres que busque en otro periodo?" and scene.model.calls == 0


def test_an_empty_search_by_name_says_the_name_and_asks_for_it_again(conn, scene):
    text, _ = compose_answer(conn, scene.tenant, scene.model, question="q", results=_empty(client="Ana Duarte", destination="Oaxaca", type="sale"))
    assert text == "No encontré ventas de Ana Duarte a Oaxaca. ¿Está escrito de otra forma? Dime el nombre completo o el destino y lo busco otra vez."


def test_an_empty_search_with_a_status_and_nothing_registered_says_so(conn, scene):
    assert compose_answer(conn, scene.tenant, scene.model, question="q", results=_empty(type="quote", status="lost"))[0] == "No encontré cotizaciones perdidas."
    assert compose_answer(conn, scene.tenant, scene.model, question="q", results=_empty(type="sale"))[0] == "Todavía no tienes ventas registradas."


def test_an_empty_search_by_folio_says_the_folio(conn, scene):
    assert "No encontré la referencia 77 en tu franquicia" in compose_answer(conn, scene.tenant, scene.model, question="q", results=_empty(folio=77))[0]


def test_the_search_tool_tells_what_it_searched(conn, scene):
    from datetime import date
    from staff_bot_v2.nodes import query_tools
    found = query_tools.search_operations(conn, scene.person_state(), type="quote", date_field="booked", date_from=date(2026, 9, 1), date_to=date(2026, 9, 30))
    assert found["searched"] == {"type": "quote"} and found["period"] == {"from": "2026-09-01", "to": "2026-09-30"}
    assert "period" not in query_tools.search_operations(conn, scene.person_state(), type="sale")


def test_an_answer_too_long_for_whatsapp_is_not_sent(conn, scene):
    scene.model.will(said("Norma " * 200), said("Norma debe $40,000 MXN."))
    assert compose_answer(conn, scene.tenant, scene.model, question="q", results=RESULTS)[0] == "Norma debe $40,000 MXN."


@pytest.mark.parametrize("results", [
    RESULTS,
    {"tool": "search_operations", "total": 9, "shown": 2, "operations": [RESULTS["operations"][0], {**RESULTS["operations"][0], "folio": 13, "status": "cancelled"}]},
    {"tool": "look_up_supplier", "total": 1, "shown": 1, "suppliers": [{"supplier": "Mayoreo Sol", "contacts": [{"name": "Rosa", "phone": "+525512345678", "email": None}]}]},
    {"tool": "aggregate_summary", "metric": "sales_by_period", "period": {"from": "2026-09-01", "to": "2026-09-30"}, "sales": [{"currency": "MXN", "total": "70000.00", "count": 2}],
     "cancelled_sales": 1},
    {"tool": "aggregate_summary", "metric": "commissions", "period": {"from": "2026-09-01", "to": "2026-09-30"}, "yours": [{"currency": "MXN", "total": "3000.00", "count": 1}],
     "franchise": [{"currency": "MXN", "total": "7500.00", "count": 2}]},
    {"tool": "aggregate_summary", "metric": "payments_due", "period": {"from": None, "to": None}, "owed": [{"currency": "MXN", "total": "60000.00", "count": 2}],
     "operations": [{"folio": 3, "client": "Ana", "destination": "Roma", "payment_due_date": "2026-09-01", "currency": "MXN", "balance": "40000.00", "overdue": True}], "total": 2},
    {"tool": "aggregate_summary", "metric": "upcoming_trips", "period": {"from": "2026-09-29", "to": "2026-10-29"}, "total": 1,
     "operations": [{"folio": 3, "client": "Ana", "destination": "Roma", "departure_date": "2026-10-10", "return_date": "2026-10-15"}]},
    {"tool": "aggregate_summary", "metric": "conversion", "period": {"from": "2026-09-01", "to": "2026-09-30"}, "quotes_made": 4, "converted": 1, "still_open": 2, "lost": 1,
     "rate_percent": 50},
])
def test_what_the_code_renders_never_contains_a_figure_that_is_not_in_the_results(results):
    assert unverified_figures(render(results), results) == []


# ---- answer_general (request 12; GEN-01 to GEN-06) ----

def test_a_general_answer_with_a_price_or_a_time_or_a_date_is_asked_again_and_then_replaced(conn, scene):
    scene.model.will(said("Ofrécele un descuento de $500 pesos."), said("Di que son recomendaciones generales y pregúntale qué le preocupa."))
    assert "$500" not in general.answer_general(conn, scene.tenant, scene.model, message_text="q") and scene.model.calls == 2
    scene.model.will(said("Sale a las 14:30."), said("El vuelo es el 5 de enero."))
    assert general.answer_general(conn, scene.tenant, scene.model, message_text="q") == general.SAFE_ANSWER
    scene.model.will(*TWICE)
    assert general.answer_general(conn, scene.tenant, scene.model, message_text="q") == general.SAFE_ANSWER


def test_a_long_general_answer_is_cut_at_a_sentence_under_the_limit(conn, scene):
    scene.model.will(said(("Escucha primero qué le preocupa. " * 40).strip()))
    assert len(general.answer_general(conn, scene.tenant, scene.model, message_text="q")) <= general.MAX_CHARS


@pytest.mark.parametrize("text,bad", [("Cuesta $1,200", True), ("son 300 pesos", True), ("a las 9:30", True), ("el 5 de enero", True), ("cerca del 15%", True),
                                      ("Escucha primero qué le preocupa", False), ("Ofrece 2 opciones", False)])
def test_what_counts_as_an_invented_figure_in_a_general_answer(text, bad):
    assert general.invents_figures(text) is bad


# ---- whole conversations through the parent graph ----

def sale(scene, client, destination, **kw):
    operation_id = quote(scene.conn, scene.tenant, scene.person, client, destination, kind="sale", **kw)
    return operation_id


def test_a_question_about_a_figure_is_planned_read_by_the_tools_and_answered_with_checked_figures(scene):
    a = sale(scene, "Norma Beltrán Ríos", "Los Cabos", price="50000", commission="3000")
    set_dates(scene.conn, a, sale_date=date(2026, 9, 10))
    scene.model.will(route(4), plan(tool="aggregate_summary", metric="commissions"), said("Llevas $3,000 MXN de comisión este mes."))
    [(kind, body)] = scene.say("cuánto llevo de comisión")
    assert body["body"] == "Llevas $3,000 MXN de comisión este mes." and scene.model.calls == 3
    assert '"yours"' in scene.model.shown[2] and "3000.00" in scene.model.shown[2] and '"franchise"' not in scene.model.shown[2]   # a salesperson gets no franchise total


def test_the_model_never_sees_an_id_an_email_or_another_franchise(scene):
    sale(scene, "Norma Beltrán Ríos", "Los Cabos")
    other_tenant = make_tenant(scene.conn)
    quote(scene.conn, other_tenant, make_salesperson(scene.conn, other_tenant), "Norma Ajena Ajena", "Roma", kind="sale")
    scene.model.will(route(4), plan(one_operation=True, client="Norma"), said("Norma Beltrán Ríos va a Los Cabos."))
    scene.say("qué tiene Norma")
    seen = scene.model.shown[2]
    assert "Ajena" not in seen and '"ids"' not in seen and '"id"' not in seen and "@" not in seen.split("RESULTS:")[1]


def test_several_operations_that_could_be_it_are_asked_about_with_data_to_tell_them_apart_and_the_choice_is_answered(scene):
    a = sale(scene, "Julián Rivas Carmona", "Cancún")
    sale(scene, "Julián Soto Vega", "Mérida")
    set_dates(scene.conn, a, departure_date=date(2026, 12, 20), return_date=date(2026, 12, 27))
    scene.model.will(route(4), plan(one_operation=True, client="Julián"))
    [(kind, body)] = scene.say("cuándo sale Julián")
    assert kind == "buttons" and "¿De cuál hablas?" in body["body"] and scene.model.calls == 2
    assert "Cancún" in body["body"] and "20 dic 2026" in body["body"]                     # two or three data points each (CST-02)
    scene.model.will(said("Julián Rivas Carmona sale el 20 de diciembre de 2026."))
    sent = scene.say(button=next(b["id"] for b in body["buttons"] if "Rivas" in b["label"]))
    assert "Julián Rivas Carmona sale el 20 de diciembre" in sent[-1][1]["body"] and scene.question_id() is None and scene.model.calls == 3
    assert "Soto" not in scene.model.shown[2]                                           # only the chosen operation reaches the model the second time


def test_asking_about_one_operation_that_does_not_exist_says_so_without_calling_the_model_again(scene):
    scene.model.will(route(4), plan(one_operation=True, client="Marisol Ortega"))
    [(kind, body)] = scene.say("cuánto debe Marisol Ortega")
    assert "No encontré esa venta" in body["body"] and scene.model.calls == 2


def test_someone_elses_commission_is_hidden_from_the_model_and_said_to_be_hidden(scene):
    colleague = make_salesperson(scene.conn, scene.tenant)
    quote(scene.conn, scene.tenant, colleague, "Pedro Luna Soto", "Oaxaca", kind="sale", commission="4500")
    grant_permissions(scene.conn, scene.person, see_all=True)         # may see the colleague's sale, not its commission (document 44)
    scene.model.will(route(4), plan(one_operation=True, client="Pedro Luna"), said("La comisión de esa venta solo la ve quien la registró o el dueño."))
    scene.say("cuánta comisión tiene Pedro Luna")
    assert "4500" not in scene.model.shown[2] and "solo la ve quien registró" in scene.model.shown[2]


def test_the_franchise_owner_does_see_it(scene):
    from staff_bot_v2.tests.test_turn import Scene
    owner_scene = Scene(scene.conn, scene.tmp / "o", owner=True)
    colleague = make_salesperson(scene.conn, owner_scene.tenant)
    quote(scene.conn, owner_scene.tenant, colleague, "Pedro Luna Soto", "Oaxaca", kind="sale", commission="4500")
    owner_scene.model.will(route(4), plan(one_operation=True, client="Pedro Luna"), said("Su comisión es $4,500 MXN."))
    [(kind, body)] = owner_scene.say("cuánta comisión tiene Pedro Luna")
    assert "4500.00" in owner_scene.model.shown[2] and body["body"] == "Su comisión es $4,500 MXN."


def test_a_list_longer_than_five_says_how_many_there_are_and_shows_five_built_by_code_without_the_model(scene):
    """CHANGED 2026-10-03 (Edgar: "una lista bien ordenada"): a list is built by code, not written by the model; the cap and the count are the same."""
    for index in range(7):
        sale(scene, f"Cliente Número{index} Prueba", "Cancún")
    scene.model.will(route(4), plan(destination="Cancún"))                                       # the router and the plan only: nothing composes the answer
    [(kind, body)] = scene.say("mis ventas a Cancún")
    assert scene.model.calls == 2 and body["body"].startswith("*Tienes 7 ventas; te muestro las 5 más recientes*") and body["body"].count("Número") == 5
    assert re.search(r"Para acotar, dime el cliente, el destino o las fechas\. Para ver todos los datos de una, escribe por ejemplo «referencia \d+»\.$", body["body"])


def test_the_model_inventing_a_balance_is_caught_and_the_user_gets_the_real_one(scene):
    a = sale(scene, "Norma Beltrán Ríos", "Los Cabos", price="50000")
    pay(scene.conn, scene.tenant, a, "10000")
    scene.model.will(route(4), plan(one_operation=True, client="Norma"), said("Debe $35,000 MXN."), said("Debe $41,000 MXN."))
    [(kind, body)] = scene.say("cuánto debe Norma")
    assert "35,000" not in body["body"] and "41,000" not in body["body"] and "$40,000 MXN" in body["body"]


def test_a_supplier_contact_question_is_answered_from_the_directory(scene):
    with scene.conn.cursor() as cur:
        cur.execute("INSERT INTO suppliers (tenant_id, name, normalized_name) VALUES (%s, 'Mayoreo Sol', 'mayoreo sol') RETURNING id", (scene.tenant,))
        supplier = cur.fetchone()[0]
        cur.execute("INSERT INTO supplier_contacts (tenant_id, supplier_id, name, phone_e164) VALUES (%s, %s, 'Rosa Medina', '+525512345678')", (scene.tenant, supplier))
    scene.conn.commit()
    scene.model.will(route(4), plan(tool="look_up_supplier", supplier="Mayoreo Sol"), said("Tu contacto en Mayoreo Sol es Rosa Medina, +525512345678."))
    [(kind, body)] = scene.say("quién es mi contacto en Mayoreo Sol")
    assert "Rosa Medina" in body["body"] and scene.model.calls == 3


def test_a_question_no_tool_gives_is_said_to_be_unsupported_and_says_what_can_be_asked(scene):
    scene.model.will(route(4), plan(tool="unsupported"))
    [(kind, body)] = scene.say("cuántas personas llamaron ayer a la agencia")
    assert "todavía no lo sé ver por aquí" in body["body"] and "lo que dicen sus documentos" in body["body"] and scene.model.calls == 2


def test_a_plan_the_model_cannot_fill_asks_the_person_instead_of_guessing(scene):
    scene.model.will(route(4), *TWICE)
    [(kind, body)] = scene.say("cuánto ahí lo de ayer")
    assert "No estoy seguro" in body["body"]


def test_a_spent_budget_while_planning_is_said_and_nothing_else_happens(scene):
    scene.model.will(route(4), spend.BudgetExceeded("daily cap"))
    [(kind, body)] = scene.say("cuánto llevo de comisión")
    assert "Algo falló de mi lado" in body["body"]


def test_a_general_question_is_answered_with_one_call_and_no_data_of_the_franchise(scene):
    sale(scene, "Norma Beltrán Ríos", "Los Cabos")
    scene.model.will(route(12), said("Es una recomendación general: escucha primero qué le preocupa del precio."))
    [(kind, body)] = scene.say("qué le digo a un cliente que dice que está caro")
    assert "recomendación general" in body["body"] and scene.model.calls == 2 and "Norma" not in scene.model.shown[1]


def test_a_question_about_data_that_is_not_there_does_not_invent_it(scene):
    sale(scene, "Norma Beltrán Ríos", "Los Cabos")
    scene.model.will(route(4), plan(one_operation=True, client="Norma"), said("No tengo registrado el hotel de Norma."))
    [(kind, body)] = scene.say("qué hotel tiene Norma")
    assert body["body"] == "No tengo registrado el hotel de Norma." and '"hotel": null' in scene.model.shown[2]


def test_the_query_reads_nothing_and_writes_nothing(scene):
    sale(scene, "Norma Beltrán Ríos", "Los Cabos")
    before = scene.rows("SELECT count(*), sum(version) FROM operations WHERE tenant_id = %s")
    scene.model.will(route(4), plan(one_operation=True, client="Norma"), said("Norma va a Los Cabos."))
    scene.say("qué tiene Norma")
    assert scene.rows("SELECT count(*), sum(version) FROM operations WHERE tenant_id = %s") == before
    assert scene.rows("SELECT count(*) FROM drafts WHERE tenant_id = %s")[0][0] == 0


# ---- the conversation's context: a follow-up is read against what was just said (document 20, sheet 1 and section 1: `active_operation`) ----

@pytest.fixture()
def talking(scene):
    """The scene with a checkpointer, like production: what a turn leaves in the state (the operation in focus) is there for the next one."""
    from langgraph.checkpoint.memory import InMemorySaver
    from staff_bot_v2.turn import make_turn_graph
    from staff_bot_v2.tests.test_turn import BASE
    graph = make_turn_graph(lambda: scene.conn, scene.model, scene.storage, base_url=BASE).compile(checkpointer=InMemorySaver())
    config = {"configurable": {"thread_id": f"{scene.tenant}:{scene.person}"}}

    class Threaded:
        def invoke(self, inp, **_):
            return graph.invoke(inp, config)

    scene.graph, scene.state_of = Threaded(), lambda: graph.get_state(config).values
    return scene


def two_julians(scene):
    rivas = sale(scene, "Julián Rivas Carmona", "Cancún", commission="2000")
    sale(scene, "Julián Soto Vega", "Mérida")
    return rivas


def test_a_follow_up_with_no_name_is_about_the_operation_the_last_answer_was_about(talking):
    rivas = two_julians(talking)
    talking.model.will(route(4), plan(one_operation=True, client="Julián Rivas"), said("Julián Rivas Carmona va a Cancún."))
    talking.say("qué tiene Julián Rivas")
    assert talking.state_of()["active_operation"] == rivas
    talking.model.will(route(4), plan(one_operation=True), said("Lo registró Test person."))        # "de qué vendedor es": the model names nobody
    [(kind, body)] = talking.say("de qué vendedor es")
    assert kind == "text" and body["body"] == "Lo registró Test person." and talking.question_id() is None     # NOT "¿de cuál hablas?" although two Julián exist
    seen = talking.model.shown[-2]                                                                  # what the planner was given
    assert "Operation in focus" in seen and "Julián Rivas Carmona" in seen and "The bot's last messages" in seen
    assert "Rivas" in talking.model.shown[-1] and "Soto" not in talking.model.shown[-1]             # and the answer was written from THAT operation only


def test_a_question_that_names_someone_is_about_who_it_names_focus_or_not(talking):
    two_julians(talking)
    talking.model.will(route(4), plan(one_operation=True, client="Julián Rivas"), said("Rivas."))
    talking.say("qué tiene Julián Rivas")
    talking.model.will(route(4), plan(one_operation=True, client="Julián Soto"), said("Soto va a Mérida."))
    [(kind, body)] = talking.say("y Julián Soto")
    assert body["body"] == "Soto va a Mérida." and "Soto" in talking.model.shown[-1] and "Rivas" not in talking.model.shown[-1]


def test_the_first_question_carries_no_context_so_the_planner_prompt_is_what_it_was(talking):
    two_julians(talking)
    talking.model.will(route(4), plan(tool="aggregate_summary", metric="commissions"), said("Llevas $2,001 MXN."))
    talking.say("cuánto llevo de comisión")
    assert "Operation in focus" not in talking.model.shown[1] and "last messages" not in talking.model.shown[1]


def test_an_operation_from_a_while_ago_is_not_that_one(talking):
    two_julians(talking)
    talking.model.will(route(4), plan(one_operation=True, client="Julián Rivas"), said("Rivas."))
    talking.say("qué tiene Julián Rivas")
    with talking.conn.cursor() as cur:                                                              # the conversation went quiet for two hours
        cur.execute("UPDATE outbox SET created_at = now() - interval '2 hours' WHERE tenant_id = %s", (talking.tenant,))
    talking.conn.commit()
    talking.model.will(route(4), plan(one_operation=True))
    [(kind, body)] = talking.say("de qué vendedor es")
    assert "¿De cuál hablas?" in body["body"] and "Operation in focus" not in talking.model.shown[-1]   # asked, not guessed from yesterday


def test_the_operation_in_focus_is_read_again_from_the_database_so_a_foreign_one_is_ignored(talking):
    from staff_bot_v2.query_flow import _in_focus
    other = make_tenant(talking.conn)
    foreign = quote(talking.conn, other, make_salesperson(talking.conn, other), "Ajeno Ajeno", "Roma", kind="sale")
    user = {"tenant_id": talking.tenant, "salesperson_id": talking.person, "name": "x", "role": "salesperson", "timezone": "America/Mexico_City"}
    assert _in_focus(talking.conn, user, {"active_operation": foreign, "context": {"last_bot": "algo"}}) is None
    assert _in_focus(talking.conn, user, {"active_operation": 10**9, "context": {"last_bot": "algo"}}) is None
    assert _in_focus(talking.conn, user, {"active_operation": None, "context": {"last_bot": "algo"}}) is None


def test_the_choice_from_a_list_leaves_that_operation_in_focus(talking):
    rivas = two_julians(talking)
    talking.model.will(route(4), plan(one_operation=True, client="Julián"))
    [(kind, body)] = talking.say("cuándo sale Julián")
    talking.model.will(said("Rivas sale pronto."))
    talking.say(button=next(b["id"] for b in body["buttons"] if "Rivas" in b["label"]))
    assert talking.state_of()["active_operation"] == rivas


def test_a_registration_a_conversion_and_a_delivered_file_leave_their_operation_in_focus(talking):
    from staff_bot_v2.register_flow import _done
    assert _done({"kind": "quote", "folio_number": 1, "operation_id": 7}, already=False)["active_operation"] == 7
    assert _done({"converted": True, "folio_number": 1, "operation_id": 8}, already=False)["active_operation"] == 8
    assert "active_operation" not in _done({"kind": "quote", "folio_number": 1}, already=False)
    operation = talking.operation("Julián Rivas", "Japón")
    talking.document(operation, "itinerary")
    talking.model.will(route(8), __import__("staff_bot_v2.nodes.interpret_document_request", fromlist=["x"]).InterpretRequestOutput(
        operation_ref=1, document_type=__import__("staff_bot_v2.contracts", fromlist=["x"]).DocumentType.ITINERARY))
    talking.say("el itinerario de Julián")
    assert talking.state_of()["active_operation"] == operation


def test_the_operation_in_focus_survives_a_restart_through_the_real_postgres_checkpointer(scene):
    """Production keeps the state with PostgresSaver on the thread `tenant:salesperson`: the focus must come back after the process is gone (a new connection and a new compiled graph)."""
    import os
    from langgraph.checkpoint.postgres import PostgresSaver
    from staff_bot_v2.tests.test_turn import BASE
    from staff_bot_v2.turn import make_turn_graph
    dsn = os.environ["STAFF_BOT_DEV_DATABASE_URL"]
    rivas = two_julians(scene)
    config = {"configurable": {"thread_id": f"{scene.tenant}:{scene.person}:focus"}}

    def turn(graph, text, sid):
        graph.invoke({"user": {"tenant_id": scene.tenant, "salesperson_id": scene.person, "name": "x", "role": "salesperson", "timezone": "America/Mexico_City"},
                      "input": {"sid": sid, "text": text, "channel_source": "text", "received_at": "2026-09-29T12:00:00Z"},
                      "control": {"trace_id": "t", "errors": [], "retries": 0}}, config)

    scene.model.will(route(4), plan(one_operation=True, client="Julián Rivas"), said("Julián Rivas Carmona va a Cancún."))
    with PostgresSaver.from_conn_string(dsn) as saver:
        saver.setup()
        turn(make_turn_graph(lambda: scene.conn, scene.model, scene.storage, base_url=BASE).compile(checkpointer=saver), "qué tiene Julián Rivas", "SMF1")
    scene.model.will(route(4), plan(one_operation=True), said("Lo registró Test person."))
    with PostgresSaver.from_conn_string(dsn) as saver2:                                              # "the process restarted"
        graph = make_turn_graph(lambda: scene.conn, scene.model, scene.storage, base_url=BASE).compile(checkpointer=saver2)
        turn(graph, "de qué vendedor es", "SMF2")
        assert graph.get_state(config).values["active_operation"] == rivas
    assert scene.question_id() is None and "Soto" not in scene.model.shown[-1]


def test_after_a_figure_that_comes_from_one_sale_the_question_who_sold_it_is_about_that_sale(talking):
    norma = sale(talking, "Norma Beltrán Ríos", "Los Cabos", commission="2000")
    sale(talking, "Julián Soto Vega", "Mérida", commission="1")                              # other sales exist: without a focus the next question would ask which
    with talking.conn.cursor() as cur:
        cur.execute("UPDATE operations SET vendedor_id = NULL WHERE id = (SELECT max(id) FROM operations WHERE tenant_id = %s)", (talking.tenant,))
    talking.conn.commit()
    talking.model.will(route(4), plan(tool="aggregate_summary", metric="commissions"), said("Llevas $2,000 MXN de comisión, de 1 venta."))
    talking.say("cuánto llevo de comisión este mes")
    assert talking.state_of()["active_operation"] == norma
    assert "focus_id" not in talking.model.shown[2] and '"ids"' not in talking.model.shown[2]       # internal, never shown to the model
    talking.model.will(route(4), plan(one_operation=True), said("La registró Test person."))
    [(kind, body)] = talking.say("de qué vendedor es")
    assert body["body"] == "La registró Test person." and talking.question_id() is None and "Norma" in talking.model.shown[-1]


def test_after_a_figure_that_comes_from_several_sales_the_same_question_asks_which(talking):
    sale(talking, "Norma Beltrán Ríos", "Los Cabos", commission="2000")
    sale(talking, "Pedro Luna Soto", "Oaxaca", commission="1000")
    talking.model.will(route(4), plan(tool="aggregate_summary", metric="commissions"), said("Llevas $3,000 MXN de comisión, de 2 ventas."))
    talking.say("cuánto llevo de comisión este mes")
    assert talking.state_of().get("active_operation") is None
    talking.model.will(route(4), plan(one_operation=True))
    [(kind, body)] = talking.say("de qué vendedor es")
    assert "¿De cuál hablas?" in body["body"]


def test_all_time_is_kept_only_for_a_total_with_no_period_and_a_period_said_wins():
    assert check_plan(plan(tool="aggregate_summary", metric="commissions", all_time=True)).all_time is True
    assert check_plan(plan(tool="aggregate_summary", metric="commissions", all_time=True, date_from="2026-01-01", date_to="2026-12-31")).all_time is False
    assert check_plan(plan(tool="aggregate_summary", metric="commissions")).all_time is False
    assert check_plan(plan(tool="search_operations", all_time=True)).all_time is False      # only the totals have a history to add up


def test_a_question_for_all_the_time_reaches_the_tool_with_no_dates_and_the_answer_rules_say_what_to_write(scene):
    sale(scene, "Norma Beltrán Ríos", "Los Cabos", price="50000", commission="3000")
    scene.model.will(route(4), plan(tool="aggregate_summary", metric="commissions", all_time=True), said("En total llevas $3,000 MXN de comisión."))
    [(kind, body)] = scene.say("cuánto llevo de comisión en todo el tiempo")
    assert body["body"] == "En total llevas $3,000 MXN de comisión." and '"all_time": true' in scene.model.shown[2]
    from staff_bot_v2.nodes.compose_answer import ANSWER_RULES
    assert "all_time" in ANSWER_RULES and "never a range of dates" in ANSWER_RULES
