# -*- coding: utf-8 -*-
"""A cancelled operation reads as cancelled, always (Edgar, 2026-10-03: "si lo lista, debe poner claramente cancelado siempre"), and an operation recorded before folios existed never prints the word None.
Found in a real chat: "Que cotizaciones tengo" listed a quote that had just been cancelled as "(perdida)" next to its active twin, and "Cotización folio None"."""
from staff_bot_v2 import change_flow, payment_flow
from staff_bot_v2.nodes.compose_answer import _list_line
from staff_bot_v2.nodes.payment_tools import OperationMatch


def op(**kw):
    return {"type": "quote", "status": "active", "folio": 2, "client": "Valerie Bala", "destination": "Cancún", "currency": "MXN", "price": "28502", **kw}


def test_a_lost_quote_and_a_cancelled_sale_are_both_listed_as_cancelled_and_an_active_one_with_no_label():
    for line in (_list_line(op(status="lost"), False), _list_line(op(type="sale", status="cancelled"), True)):
        assert "(cancelada)" in line and "perdida" not in line
    assert "cancelada" not in _list_line(op(), False) and "perdida" not in _list_line(op(), False)


def test_the_whole_line_of_a_cancelled_quote_next_to_its_active_twin():
    assert _list_line(op(folio=3, status="lost"), False) == "• Folio 3 (cancelada) · Valerie Bala · Cancún · sin fecha de salida · $28,502 MXN"
    assert _list_line(op(folio=2), False) == "• Folio 2 · Valerie Bala · Cancún · sin fecha de salida · $28,502 MXN"


def test_an_operation_with_no_folio_says_sin_folio_and_never_none():
    line = _list_line(op(folio=None, status="lost"), False)
    assert line == "• Sin folio (cancelada) · Valerie Bala · Cancún · sin fecha de salida · $28,502 MXN" and "None" not in line


def test_the_options_of_a_which_one_question_say_cancelada_for_a_lost_quote_in_both_flows():
    lost, cancelled = OperationMatch(6, 3, "Valerie Bala", "Cancún", "quote", "lost"), OperationMatch(4, 1, "Julián Rivas", "Cancún", "sale", "cancelled")
    for build in (change_flow._option, payment_flow._option):
        assert build(lost).description == "Cancún · folio 3 · cotización · cancelada" and "perdida" not in build(lost).description
        assert build(cancelled).description.endswith("· cancelada")
