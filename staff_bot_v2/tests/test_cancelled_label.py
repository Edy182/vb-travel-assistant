# -*- coding: utf-8 -*-
"""A cancelled operation reads as cancelled, always (Edgar, 2026-10-03: "si lo lista, debe poner claramente cancelado siempre"), and an operation recorded before folios existed never prints the word None.
Found in a real chat: "Que cotizaciones tengo" listed a quote that had just been cancelled as "(perdida)" next to its active twin, and "Cotización folio None"."""
from staff_bot_v2 import change_flow, payment_flow
from staff_bot_v2.nodes.compose_answer import _list, _list_line
from staff_bot_v2.nodes.payment_tools import OperationMatch


def op(**kw):
    return {"type": "quote", "status": "active", "folio": 2, "client": "Valerie Bala", "destination": "Cancún", "currency": "MXN", "price": "28502", **kw}


def test_a_lost_quote_and_a_cancelled_sale_are_both_listed_under_canceladas_and_an_active_one_under_activas():
    results = {"tool": "search_operations", "total": 3, "shown": 3,
               "operations": [op(folio=1), op(folio=3, status="lost"), op(folio=4, type="sale", status="cancelled")]}
    text = _list(results)
    active, cancelled = text.split("🔴 *Canceladas*\n")
    assert "🟢 *Activas*\n*Venta Folio 1" not in active and "*Cotización Folio 1: Valerie Bala*" in active and "perdida" not in text.lower()
    assert "*Cotización Folio 3: Valerie Bala*" in cancelled and "*Venta Folio 4: Valerie Bala*" in cancelled


def test_the_whole_card_of_a_cancelled_quote_and_of_its_active_twin():
    assert _list_line(op(folio=3, status="lost"), False) == "*Folio 3: Valerie Bala*\nCancún, sin fecha, $28,502 MXN"
    assert _list_line(op(folio=2), False) == "*Folio 2: Valerie Bala*\nCancún, sin fecha, $28,502 MXN"


def test_an_operation_with_no_folio_says_sin_folio_and_never_none():
    card = _list_line(op(folio=None, status="lost"), False)
    assert card == "*Sin folio: Valerie Bala*\nCancún, sin fecha, $28,502 MXN" and "None" not in card


def test_the_options_of_a_which_one_question_say_cancelada_for_a_lost_quote_in_both_flows():
    lost, cancelled = OperationMatch(6, 3, "Valerie Bala", "Cancún", "quote", "lost"), OperationMatch(4, 1, "Julián Rivas", "Cancún", "sale", "cancelled")
    for build in (change_flow._option, payment_flow._option):
        assert build(lost).description == "Cancún · folio 3 · cotización · cancelada" and "perdida" not in build(lost).description
        assert build(cancelled).description.endswith("· cancelada")
