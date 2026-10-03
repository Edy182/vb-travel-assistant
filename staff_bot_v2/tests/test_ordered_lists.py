# -*- coding: utf-8 -*-
"""A list of operations is ordered and built by code (Edgar, 2026-10-03: "deberia darlas en orden ... una lista bien ordenada"). Found in a real chat: "Que cotizaciones tengo" came out as folios 2, 6, 4, 3 (active first, then by
registration date, so the folio did not rule) and its wording changed from one answer to the next (a bullet, a dash, and a comment of the model's own: "El folio 3 parece duplicado del 2").

Order: the best name match, then ACTIVE before cancelled, then the NEWEST folio first (a cap of 5 must never hide the last one registered), a record with no folio last. Form: one header, one line per operation with the same fields
in the same order, one footer; no model writes it. The model keeps the questions about ONE operation and about figures."""
import re

import pytest

from staff_bot_v2.nodes.compose_answer import _list, render
from staff_bot_v2.nodes.query_tools import search_operations
from staff_bot_v2.nodes.verify_figures import unverified_figures
from staff_bot_v2.tests.test_convert_quote import quote
from staff_bot_v2.tests.test_query_flow import plan, sale
from staff_bot_v2.tests.test_register_flow import conn  # noqa: F401
from staff_bot_v2.tests.test_turn import link_secret, route, scene  # noqa: F401


@pytest.fixture(autouse=True)
def high_folios_are_ours(scene):
    """The test database is shared and other tests assign small folios: these use 7000+ and leave none behind."""
    def clean():
        with scene.conn.cursor() as cur:
            cur.execute("UPDATE operations SET folio_number = NULL WHERE folio_number >= 7000")
        scene.conn.commit()
    clean()
    yield
    clean()


def numbered(scene, operation_id, number):
    with scene.conn.cursor() as cur:
        cur.execute("UPDATE operations SET folio_number = %s WHERE id = %s AND tenant_id = %s", (number, operation_id, scene.tenant))
    scene.conn.commit()
    return operation_id


def mine(text):
    """The folios of this test (7000+) in the order the text lists them."""
    return [int(n) for n in re.findall(r"Folio (7\d{3})", text)]


def four_quotes(scene):
    """Registered out of folio order on purpose, one of them cancelled and one with no folio (as the old sample rows were)."""
    numbered(scene, quote(scene.conn, scene.tenant, scene.person, "Ana Uno", "Reikiavik"), 7002)
    numbered(scene, quote(scene.conn, scene.tenant, scene.person, "Bea Dos", "Reikiavik", status="lost"), 7004)
    numbered(scene, quote(scene.conn, scene.tenant, scene.person, "Caro Tres", "Reikiavik"), 7006)
    numbered(scene, quote(scene.conn, scene.tenant, scene.person, "Dani Cuatro", "Reikiavik"), 7003)
    numbered(scene, quote(scene.conn, scene.tenant, scene.person, "Eli Sin Folio", "Reikiavik"), None)        # the factory numbers every operation: this one is taken back to having none


# --- the order ---

def test_active_first_then_the_newest_folio_on_top_then_the_one_with_no_folio_then_the_cancelled(scene):
    four_quotes(scene)
    found = search_operations(scene.conn, scene.person_state(), destination="Reikiavik", type="quote")
    assert [(op["folio"], op["status"]) for op in found["operations"]] == [(7006, "active"), (7003, "active"), (7002, "active"), (None, "active"), (7004, "lost")]


def test_a_cancelled_operation_comes_after_every_active_one_whatever_its_folio(scene):
    numbered(scene, quote(scene.conn, scene.tenant, scene.person, "Zeta Cancelada", "Lima", status="lost"), 7009)
    numbered(scene, quote(scene.conn, scene.tenant, scene.person, "Yoli Activa", "Lima"), 7001)
    found = search_operations(scene.conn, scene.person_state(), destination="Lima")
    assert [(op["folio"], op["status"]) for op in found["operations"]] == [(7001, "active"), (7009, "lost")]


def test_the_cap_shows_the_newest_not_the_oldest(scene):
    for number in range(7001, 7008):
        numbered(scene, quote(scene.conn, scene.tenant, scene.person, f"Cliente{number}", "Berlín"), number)
    found = search_operations(scene.conn, scene.person_state(), destination="Berlín")
    assert [op["folio"] for op in found["operations"]] == [7007, 7006, 7005, 7004, 7003] and found["total"] == 7


# --- the form ---

OPS = [dict(folio=6, type="quote", status="active", client="Fernando Zapata Burgos", destination="Punta Cana", currency="MXN"),
       dict(folio=2, type="quote", status="active", client="Valerie Bala", destination="Cancún", departure_date="2026-12-19", price="28502.00", currency="MXN"),
       dict(folio=3, type="quote", status="lost", client="Valerie Bala", destination="Cancún", departure_date="2026-12-19", price="28502.00", currency="MXN")]


def test_the_whole_text_of_a_list():
    text = _list({"tool": "search_operations", "total": 3, "shown": 3, "operations": OPS})
    assert text == ("Tienes 3 cotizaciones:\n"
                    "• Folio 6 · Fernando Zapata Burgos · Punta Cana · sin fecha de salida · sin precio\n"
                    "• Folio 2 · Valerie Bala · Cancún · sale 19 dic 2026 · $28,502 MXN\n"
                    "• Folio 3 (cancelada) · Valerie Bala · Cancún · sale 19 dic 2026 · $28,502 MXN\n\n"
                    "Para ver el detalle de una, escribe «folio» y su número.")


def test_one_operation_is_singular_and_a_mixed_list_names_the_type_of_each_line():
    one = _list({"tool": "search_operations", "total": 1, "shown": 1, "operations": OPS[:1]})
    assert one.startswith("Tienes 1 cotización:\n")
    mixed = _list({"tool": "search_operations", "total": 2, "shown": 2, "operations": [dict(OPS[1], type="sale", balance="1000.00"), OPS[2]]})
    assert mixed.startswith("Tienes 2 operaciones:\n") and "• Venta Folio 2 ·" in mixed and "$28,502 MXN · saldo $1,000 MXN" in mixed and "• Cotización Folio 3 (cancelada) ·" in mixed


def test_a_truncated_list_says_how_many_and_how_to_narrow_it():
    text = _list({"tool": "search_operations", "total": 9, "shown": 3, "operations": OPS})
    assert text.startswith("Tienes 9 cotizaciones; te muestro las 3 primeras:\n") and text.endswith("Para acotar, dime el cliente, el destino o las fechas. Para ver el detalle de una, escribe «folio» y su número.")


def test_the_list_itself_never_shows_more_than_the_cap_even_if_it_is_given_more_rows():
    many = [dict(OPS[1], folio=number) for number in range(20, 8, -1)]                                       # twelve rows: the tool caps at 5, and the list does not trust it
    text = _list({"tool": "search_operations", "total": 12, "shown": 12, "operations": many})
    assert text.count("\n• ") == 5 and text.startswith("Tienes 12 cotizaciones")


def test_what_is_not_recorded_is_said_and_the_word_none_never_appears():
    text = _list({"tool": "search_operations", "total": 1, "shown": 1, "operations": [dict(OPS[0], folio=None)]})
    assert "Sin folio · Fernando Zapata Burgos · Punta Cana · sin fecha de salida · sin precio" in text and "None" not in text


def test_a_list_never_carries_a_commission_a_phone_or_a_hidden_field():
    text = _list({"tool": "search_operations", "total": 1, "shown": 1, "operations": [dict(OPS[1], commission="(solo la ve quien registró la operación o el dueño de la franquicia)", client_phone="+525512345678", hotel="Riu")]})
    assert "comisión" not in text.lower() and "solo la ve" not in text and "+5255" not in text and "Riu" not in text


def test_every_figure_of_a_list_is_in_its_results():
    results = {"tool": "search_operations", "total": 9, "shown": 3, "operations": OPS}
    assert unverified_figures(render(results), results) == []


# --- the flow ---

def test_the_question_what_quotes_do_i_have_is_answered_by_code_in_order_and_the_model_never_composes_it(scene):
    four_quotes(scene)
    scene.model.will(route(4), plan(operation_type="quote", destination="Reikiavik"))
    [(kind, body)] = scene.say("Que cotizaciones tengo")
    assert scene.model.calls == 2                                                                  # the router and the plan: nothing writes the answer
    assert body["body"].startswith("Tienes 5 cotizaciones:\n")
    assert re.findall(r"^• (Folio \d+(?: \(cancelada\))?|Sin folio)", body["body"], re.MULTILINE) == ["Folio 7006", "Folio 7003", "Folio 7002", "Sin folio", "Folio 7004 (cancelada)"]
    assert body["body"].endswith("\n\nPara ver el detalle de una, escribe «folio» y su número.")


def test_the_same_question_twice_gives_the_same_text(scene):
    four_quotes(scene)
    texts = []
    for _ in range(2):
        scene.model.will(route(4), plan(operation_type="quote", destination="Reikiavik"))
        texts.append(scene.say("Que cotizaciones tengo")[0][1]["body"])
    assert texts[0] == texts[1]


def test_a_question_about_one_operation_is_still_answered_by_the_model(scene):
    from staff_bot_v2.nodes.compose_answer import AnswerText
    a = sale(scene, "Norma Beltrán Ríos", "Los Cabos", price="50000", commission="3000")
    scene.model.will(route(4), plan(one_operation=True, client="Norma"), AnswerText(text="Norma va a Los Cabos por $50,000 MXN."))
    [(kind, body)] = scene.say("dime de Norma")
    assert scene.model.calls == 3 and body["body"] == "Norma va a Los Cabos por $50,000 MXN." and a
