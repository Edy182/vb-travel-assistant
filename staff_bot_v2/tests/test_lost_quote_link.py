# -*- coding: utf-8 -*-
"""A sale of a client who has a recently LOST quote of the same trip (Adriana, 2026-11-01): the bot used to open a new sale without asking. Now `propose_registration` of a SALE offers the lost quotes («¿es esa?»); if the person
says yes and is the franchise's owner, the conversion proposal REACTIVATES the quote and the sale takes the destination and dates just given; anyone else is told the owner does it; «no» registers a new sale."""
from __future__ import annotations

from datetime import date

import pytest

from staff_bot_v2 import alternatives
from staff_bot_v2.nodes.convert_operation import ConversionConflict, NotReadyError, convert_quote, load_quote
from staff_bot_v2.operation_data import Kind, OperationData
from staff_bot_v2.tests.test_agent import FULL, tools_of, world  # noqa: F401
from staff_bot_v2.tests.test_convert_quote import quote, row
from staff_bot_v2.tests.test_register_flow import conn  # noqa: F401
from staff_bot_v2.tests.test_turn import link_secret  # noqa: F401

TODAY = date(2026, 9, 30)


def sale_data(**change):
    base = dict(kind=Kind.SALE, primary_passenger="Luis Mendoza", destination="Los Cabos, México", departure_date=date(2027, 2, 5), return_date=date(2027, 2, 9), price=32000, currency="MXN",
                commission=2000, commission_currency="MXN", supplier_name="Mayoreo Sol", operation_date=date(2026, 9, 29), paid_in_full=True)
    base.update(change)
    return OperationData(**base)


def lost(world, destination="Los Cabos", client="Luis Mendoza", *, reason="Sin respuesta", days_ago=5):
    operation_id = quote(world.conn, world.tenant, world.person, client, destination, status="lost", kind="quote")
    with world.conn.cursor() as cur:
        cur.execute("UPDATE operations SET closure_reason = %s, updated_at = now() - make_interval(days => %s) WHERE id = %s", (reason, days_ago, operation_id))
    world.conn.commit()
    return operation_id


@pytest.fixture()
def owner_world(conn, tmp_path):
    from staff_bot_v2.tests.test_agent import FakeAgent
    from staff_bot_v2.tests.test_turn import BASE, Scene
    from staff_bot_v2.turn import make_turn_graph
    scene = Scene(conn, tmp_path, owner=True)
    scene.agent = FakeAgent()
    scene.graph = make_turn_graph(lambda: conn, scene.model, scene.storage, base_url=BASE, agent_adapter=scene.agent).compile()
    return scene


def test_only_a_recent_lost_quote_of_the_same_client_and_place_is_offered(world):
    found = lost(world)
    lost(world, destination="Tokio")                                                    # another place
    lost(world, client="Ana Paz Ruiz")                                                  # another client
    lost(world, reason="Error de captura")                                              # not a sale that fell through
    lost(world, days_ago=45)                                                            # too old
    offered = alternatives.find_lost_quotes(world.conn, world.tenant, sale_data())
    assert [o.operation_id for o in offered] == [found] and offered[0].closure_reason == "Sin respuesta"
    assert alternatives.find_lost_quotes(world.conn, world.tenant, sale_data(kind=Kind.QUOTE)) == []   # a quote is not a sale that came back


def test_a_sale_of_that_client_is_asked_about_and_a_new_sale_is_registered_when_the_answer_is_no(world):
    found = lost(world)
    tools = tools_of(world)
    draft = tools.run("save_draft", {"kind": "sale", "fields": {**FULL, "paid_in_full": True}})["draft_id"]
    asked = tools.run("propose_registration", {"draft_id": draft})
    assert asked["needs_answer"] == "lost_quote" and asked["lost_quotes_of_this_client_and_destination"][0]["quote_id"] == found
    assert tools.run("propose_registration", {"draft_id": draft, "separate_trip": True}).get("proposed") is True


def test_only_the_franchise_owner_reactivates_and_only_a_quote_that_was_offered(world, owner_world):
    found = lost(world)
    tools = tools_of(world)
    draft = tools.run("save_draft", {"kind": "sale", "fields": {**FULL, "paid_in_full": True}})["draft_id"]
    refused = tools.run("propose_registration", {"draft_id": draft, "lost_quote_id": found})
    assert "only the franchise's owner" in refused["error"]                              # a salesperson is told, and a new sale is the way
    wrong = tools.run("propose_registration", {"draft_id": draft, "lost_quote_id": 999999})
    assert "not one of the lost quotes" in wrong["error"] and wrong["use_one_of_these_quote_ids"] == [found]


def test_the_owner_says_yes_the_proposal_says_it_reactivates_and_the_tap_converts_it_with_the_new_trip_and_its_payment(owner_world):
    from decimal import Decimal
    from staff_bot_v2.tests.test_agent import bodies, last_result, proposal_button, use
    world = owner_world
    found = lost(world)
    world.agent.will(use("save_draft", kind="sale", fields={**FULL, "paid_in_full": True}), lambda m: use("propose_registration", draft_id=last_result(m)["draft_id"], lost_quote_id=found), "Revisa el resumen.")
    sent = world.say("Venta de Luis Mendoza a Los Cabos del 5 al 9 de febrero, 32,000, Mayoreo Sol, comisión 2,000, ya está pagado")
    summary = bodies(sent)[-1]
    assert "reactivar la cotización" in summary and "estaba perdida: Sin respuesta" in summary and "Pago: Liquidado" in summary
    world.say(button=proposal_button(sent, "ok"))
    state = world.rows("SELECT type, status, closure_reason, destination, departure_date, return_date, sale_price, payment_due_date FROM operations WHERE tenant_id = %s AND id = %s", (found,))
    assert state == [("sale", "active", None, "Los Cabos", date(2027, 2, 5), date(2027, 2, 9), Decimal("32000.00"), None)]
    assert world.rows("SELECT count(*) FROM operations WHERE tenant_id = %s AND type = 'sale'") == [(1,)]       # no second sale was opened
    assert world.rows("SELECT amount FROM payments WHERE tenant_id = %s AND operation_id = %s", (found,)) == [(Decimal("32000.00"),)]
    assert world.rows("SELECT count(*) FROM history WHERE tenant_id = %s AND entity_id = %s AND action = 'reactivated'", (found,))[0][0] == 2


def test_the_conversion_of_a_lost_quote_needs_the_reactivation_and_the_owner(conn, world):
    found = lost(world)
    version = load_quote(conn, world.tenant, found, include_lost=True).version
    assert load_quote(conn, world.tenant, found) is None                                 # not open: the ordinary loader does not see it
    with pytest.raises(ConversionConflict):
        convert_quote(conn, world.tenant, world.person, True, sale_data(), operation_id=found, version_read=version, today=TODAY)
    with pytest.raises(NotReadyError):                                                   # a salesperson cannot reactivate
        convert_quote(conn, world.tenant, world.person, False, sale_data(), operation_id=found, version_read=version, today=TODAY, reactivate=True)
    assert row(conn, found)[1] == "lost" if len(row(conn, found)) > 1 else True
