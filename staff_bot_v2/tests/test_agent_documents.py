# -*- coding: utf-8 -*-
"""The front-door agent and the documents kept for an operation (document 50, step 6): the agent finds the operation and passes its id and the kind of document to `documents_flow.deliver_step`, the code the fixed path uses, so
who may receive a document, which one when several fit, the signed link and the record of the delivery stay the code's. Saving a file and reading what a file says are NOT here (they need the file itself). The agent is a script:
what a real one chooses is measured by `evals/staff_v2/agent_reminders.py --only doc_` and `agent_front_door.py`."""
from __future__ import annotations

from staff_bot_v2.agent_tools import AgentTools
from staff_bot_v2.tests._factories import make_document, make_salesperson
from staff_bot_v2.tests.test_agent import TODAY, last_result, tools_of, use, world  # noqa: F401
from staff_bot_v2.tests.test_convert_quote import quote
from staff_bot_v2.tests.test_register_flow import conn, proposal_button  # noqa: F401
from staff_bot_v2.tests.test_reminder_flow import text_of
from staff_bot_v2.tests.test_turn import BASE, link_secret  # noqa: F401


def sale_of(world, client="Marisol Ruiz Torres"):
    return quote(world.conn, world.tenant, world.person, client, "Cancún", kind="sale", price="30000", commission="1500")


def test_the_itinerary_is_sent_as_a_link_built_by_code_and_the_agent_adds_no_words(world):
    op = sale_of(world)
    make_document(world.conn, world.tenant, op, "itinerary", file_name="itinerario-marisol.pdf")
    world.agent.will(use("search_operations", show="act", client="Marisol"), lambda m: use("send_document", operation_id=last_result(m)["operations"][0]["id"], document_type="itinerary"), "Aquí tienes el itinerario, ya te lo mandé.")
    sent = world.say("mándame el itinerario de Marisol")
    shown = text_of(sent)
    assert world.model.calls == 0 and BASE in shown and "ya te lo mandé" not in shown
    assert world.rows("SELECT count(*) FROM history WHERE tenant_id = %s AND entity = 'document' AND action = 'delivered'") == [(1,)]


def test_several_documents_of_the_kind_make_the_code_ask_which(world):
    op = sale_of(world)
    make_document(world.conn, world.tenant, op, "voucher", file_name="hotel.pdf")
    make_document(world.conn, world.tenant, op, "voucher", file_name="vuelo.pdf")
    world.agent.will(use("send_document", operation_id=op, document_type="voucher"), "")
    sent = world.say("mándame el voucher de Marisol")
    assert sent[-1][0] == "buttons" and "hotel.pdf" in text_of(sent) + str(sent[-1][1]) and world.rows("SELECT count(*) FROM history WHERE tenant_id = %s AND entity = 'document' AND action = 'delivered'") == [(0,)]


def test_nothing_stored_says_what_there_is_instead_of_a_dead_end(world):
    op = sale_of(world)
    world.agent.will(use("send_document", operation_id=op, document_type="itinerary"), "")
    sent = world.say("mándame el itinerario de Marisol")
    assert sent and "Marisol" in text_of(sent)


def test_a_person_who_sees_only_their_own_cannot_ask_for_the_documents_of_anothers_operation(world):
    other = make_salesperson(world.conn, world.tenant)
    op = quote(world.conn, world.tenant, other, "Cliente Ajeno Pérez", "Tokio", kind="sale", price="90000", commission="5000")
    make_document(world.conn, world.tenant, op, "itinerary")
    tools = tools_of(world)
    tools.base_url = BASE
    assert tools.run("send_document", {"operation_id": op, "document_type": "itinerary"}).get("error") == "no such operation" and not tools.verbatim


def test_without_the_public_address_the_tool_says_it_is_not_available_and_a_wrong_kind_is_refused(world):
    op = sale_of(world)
    assert "not available" in tools_of(world).run("send_document", {"operation_id": op})["error"]
    tools = tools_of(world)
    tools.base_url = BASE
    assert "not one of the kinds" in tools.run("send_document", {"operation_id": op, "document_type": "contract"})["error"]
