# -*- coding: utf-8 -*-
"""The front-door agent and the supplier directory (document 50, step 5): the agent only READS what the person said (the fields of `interpret_supplier`) and hands it to the suppliers subgraph's own code (`supplier_flow.route`),
so the owner-only rule for change and delete, the similar-name question, the missing-datum question and the confirmation of a delete stay the code's. The agent is a script here: what a real one reads is measured by
`evals/staff_v2/agent_suppliers.py` and `agent_front_door.py`."""
from __future__ import annotations

import pytest

from staff_bot_v2.nodes.supplier_tools import NewContact, create_supplier
from staff_bot_v2.tests.test_agent import FakeAgent, tools_of, use, world  # noqa: F401
from staff_bot_v2.tests.test_register_flow import conn, proposal_button  # noqa: F401
from staff_bot_v2.tests.test_supplier_flow import contacts_of, names, text_of
from staff_bot_v2.tests.test_turn import Scene, link_secret  # noqa: F401
from staff_bot_v2.turn import make_turn_graph
from staff_bot_v2.tests.test_turn import BASE


@pytest.fixture()
def boss(conn, tmp_path):
    scene = Scene(conn, tmp_path, owner=True)
    scene.agent = FakeAgent()
    scene.graph = make_turn_graph(lambda: conn, scene.model, scene.storage, base_url=BASE, agent_adapter=scene.agent).compile()
    return scene


def test_a_new_supplier_with_a_contact_is_added_by_the_code_and_the_agent_adds_no_words(world):
    world.agent.will(use("supplier_directory", action="add", supplier_name="Viajes del Sol", contacts=[{"name": "Ana", "phone": "55 1234 5678"}]), "Listo, ya quedó guardado y te lo confirmo.")
    sent = world.say("agrega un proveedor: Viajes del Sol, contacto Ana 55 1234 5678")
    assert world.model.calls == 0 and "Listo, ya quedó guardado y te lo confirmo" not in text_of(sent)
    assert names(world.conn, world.tenant) == ["Viajes del Sol"] and contacts_of(world.conn, world.tenant, "Viajes del Sol") == [("Ana", "+525512345678", None)]


def test_a_phone_that_is_not_in_the_message_is_thrown_away_not_saved(world):
    world.agent.will(use("supplier_directory", action="add", supplier_name="Viajes del Sol", contacts=[{"name": "Ana", "phone": "55 9999 0000"}]), "")
    world.say("agrega a Viajes del Sol, contacto Ana")
    assert all(phone is None for _, phone, _ in contacts_of(world.conn, world.tenant, "Viajes del Sol"))


def test_changing_the_directory_is_the_owners_and_nothing_is_changed_for_anyone_else(world):
    create_supplier(world.conn, world.tenant, world.person, "Mayoreo Sol", [NewContact("Pedro", "+525511112222")])
    world.agent.will(use("supplier_directory", action="change", supplier_name="Mayoreo Sol", target="contact", contact_name="Pedro", field="phone", new_value="55 3333 4444"), "")
    sent = world.say("cámbiale el teléfono a Pedro de Mayoreo Sol a 55 3333 4444")
    assert "dueño" in text_of(sent) and contacts_of(world.conn, world.tenant, "Mayoreo Sol") == [("Pedro", "+525511112222", None)]


def test_an_owner_changes_a_contacts_phone_and_it_is_applied_and_reported(boss):
    create_supplier(boss.conn, boss.tenant, boss.person, "Mayoreo Sol", [NewContact("Pedro", "+525511112222")])
    boss.agent.will(use("supplier_directory", action="change", supplier_name="Mayoreo Sol", target="contact", contact_name="Pedro", field="phone", new_value="55 3333 4444"), "")
    boss.say("cámbiale el teléfono a Pedro de Mayoreo Sol a 55 3333 4444")
    assert contacts_of(boss.conn, boss.tenant, "Mayoreo Sol") == [("Pedro", "+525533334444", None)] and boss.model.calls == 0


def test_a_delete_is_a_proposal_and_only_the_owners_tap_removes_it(boss):
    create_supplier(boss.conn, boss.tenant, boss.person, "Mayoreo Sol", [NewContact("Pedro", "+525511112222")])
    boss.agent.will(use("supplier_directory", action="delete", supplier_name="Mayoreo Sol", target="supplier"), "")
    sent = boss.say("borra al proveedor Mayoreo Sol")
    assert [b["label"] for b in sent[-1][1]["buttons"]] == ["Confirmar", "Corregir", "Descartar"] and names(boss.conn, boss.tenant) == ["Mayoreo Sol"]
    boss.say(button=proposal_button(sent, "ok"))
    assert names(boss.conn, boss.tenant) == []


def test_the_tool_refuses_an_action_that_is_not_one_of_the_three_and_blocks_the_hand_off_once_it_ran(world):
    tools = tools_of(world)
    tools.message = "agrega a Sol"
    assert "action must be" in tools.run("supplier_directory", {"action": "unclear"})["error"]
    tools.run("supplier_directory", {"action": "add", "supplier_name": "Sol"})
    assert tools.changed and tools.said_by_code and not tools.run("hand_off", {"why": "x"}).get("handed_off")
