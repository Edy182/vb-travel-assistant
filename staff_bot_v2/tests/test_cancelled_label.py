# -*- coding: utf-8 -*-
"""A closed operation never reads as an active one (Edgar, 2026-10-03: "si lo lista, debe poner claramente cancelado siempre"), and an operation recorded before folios existed never prints the word None.
Found in a real chat: "Que cotizaciones tengo" listed a quote that had just been closed next to its active twin without saying so, and "Cotización folio None".
2026-10-06: it says WHICH closure it is, as a CRM does: a SALE that falls through is «cancelada», a QUOTE that was not sold is «perdida» (this replaces the single word «cancelada» of 2026-10-03)."""
from staff_bot_v2 import change_flow, payment_flow
from staff_bot_v2.nodes.compose_answer import _list, _list_line
from staff_bot_v2.nodes.payment_tools import OperationMatch


def op(**kw):
    return {"type": "quote", "status": "active", "folio": 2, "client": "Valerie Bala", "destination": "Cancún", "currency": "MXN", "price": "28502", **kw}


def test_a_lost_quote_is_listed_under_perdidas_a_cancelled_sale_under_canceladas_and_an_active_one_under_activas():
    results = {"tool": "search_operations", "total": 3, "shown": 3,
               "operations": [op(folio=1), op(folio=3, status="lost"), op(folio=4, type="sale", status="cancelled")]}
    text = _list(results)
    active, rest = text.split("🔴 *Canceladas*\n")
    cancelled, lost = rest.split("🔴 *Perdidas*\n")
    assert "🟢 *Activas*\n*Venta Referencia 1" not in active and "*Cotización Referencia 1: Valerie Bala*" in active
    assert "*Venta Referencia 4: Valerie Bala*" in cancelled and "*Cotización Referencia 3: Valerie Bala*" not in cancelled
    assert "*Cotización Referencia 3: Valerie Bala*" in lost and "*Venta Referencia 4: Valerie Bala*" not in lost


def test_the_whole_card_of_a_cancelled_quote_and_of_its_active_twin():
    assert _list_line(op(folio=3, status="lost"), False) == "*Referencia 3: Valerie Bala*\nCancún, sin fecha, $28,502 MXN"
    assert _list_line(op(folio=2), False) == "*Referencia 2: Valerie Bala*\nCancún, sin fecha, $28,502 MXN"


def test_an_operation_with_no_folio_says_sin_folio_and_never_none():
    card = _list_line(op(folio=None, status="lost"), False)
    assert card == "*Sin referencia: Valerie Bala*\nCancún, sin fecha, $28,502 MXN" and "None" not in card


def test_the_options_of_a_which_one_question_say_perdida_for_a_lost_quote_and_cancelada_for_a_cancelled_sale_in_both_flows():
    lost, cancelled = OperationMatch(6, 3, "Valerie Bala", "Cancún", "quote", "lost"), OperationMatch(4, 1, "Julián Rivas", "Cancún", "sale", "cancelled")
    for build in (change_flow._option, payment_flow._option):
        assert build(lost).description == "Cancún · referencia 3 · cotización · perdida" and "cancelada" not in build(lost).description
        assert build(cancelled).description.endswith("· cancelada")
