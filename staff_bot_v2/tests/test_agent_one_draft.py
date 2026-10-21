# -*- coding: utf-8 -*-
"""One draft per quote (document 50, step 12; document 17, addendum of 2026-10-21): `save_draft` refuses to open a second draft when an open one from an EARLIER message looks like the same quote, and tells the agent
which one to add to. Before, only the prompt kept the agent from it, and the old path left name-only drafts behind (16 Oct) that sent «sin terminar» notices for days. What a real model chooses is measured by
`agent_front_door.py --only borrador_`."""
from __future__ import annotations

from staff_bot_v2 import drafts
from staff_bot_v2.operation_data import Kind, OperationData
from staff_bot_v2.tests._factories import make_salesperson
from staff_bot_v2.tests.test_agent import FULL, tools_of, world  # noqa: F401
from staff_bot_v2.tests.test_register_flow import conn  # noqa: F401
from staff_bot_v2.tests.test_turn import link_secret  # noqa: F401


def left_over(world, person=None, **data):
    """A draft an earlier message left half-done."""
    made = drafts.create_draft(world.conn, world.tenant, person or world.person, OperationData(kind=Kind.QUOTE, currency="MXN", commission_currency="MXN", **data), doubts={}, turn_key=f"old-{data.get('primary_passenger')}")
    return made.id


def open_drafts(world):
    return [r[0] for r in world.rows("SELECT id FROM drafts WHERE tenant_id = %s AND status = 'open' ORDER BY id")]


def test_a_new_draft_that_looks_like_a_half_done_one_is_refused_and_pointed_to_it(world):
    old = left_over(world, primary_passenger="Elia Duarte")
    refused = tools_of(world).run("save_draft", {"fields": {"client_name": "Elia Duarte Chavez", "destination": "Puerto Escondido", "price": "25732"}})
    assert refused["use_draft_id"] == old and "already looks like this one" in refused["error"] and refused["that_draft"]["fields"]["primary_passenger"] == "Elia Duarte"
    assert open_drafts(world) == [old]                                                                # nothing was opened


def test_adding_to_the_draft_it_points_to_completes_it(world):
    old = left_over(world, primary_passenger="Elia Duarte")
    tools = tools_of(world)
    done = tools.run("save_draft", {"draft_id": old, "fields": {"destination": "Puerto Escondido", "price": "25732"}})
    assert done["draft_id"] == old and done["fields"]["destination"] == "Puerto Escondido" and open_drafts(world) == [old]


def test_another_client_another_price_or_another_destination_is_another_quote(world):
    left_over(world, primary_passenger="Elia Duarte", destination="Puerto Escondido", price=25732)
    for fields in ({"client_name": "Marisol Ruiz Torres"}, {"client_name": "Elia Duarte", "destination": "Puerto Escondido", "price": "21893"}, {"client_name": "Elia Duarte", "destination": "Tokio"}):
        assert "draft_id" in tools_of(world).run("save_draft", {"fields": fields}), fields


def test_separate_quote_says_the_person_asked_for_another_one(world):
    old = left_over(world, primary_passenger="Elia Duarte")
    made = tools_of(world).run("save_draft", {"fields": {"client_name": "Elia Duarte"}, "separate_quote": True})
    assert made["draft_id"] != old and len(open_drafts(world)) == 2


def test_a_complete_draft_is_not_in_the_way_it_waits_for_a_tap_not_for_more_data(world):
    complete = tools_of(world).run("save_draft", {"fields": FULL})
    assert complete["missing"] == []
    another = tools_of(world).run("save_draft", {"fields": {"client_name": "Luis Mendoza"}})
    assert another["draft_id"] != complete["draft_id"]


def test_an_old_draft_another_persons_and_a_conversion_are_not_in_the_way(world):
    stranger = make_salesperson(world.conn, world.tenant)
    left_over(world, person=stranger, primary_passenger="Elia Duarte")                                # somebody else's
    assert "draft_id" in tools_of(world).run("save_draft", {"fields": {"client_name": "Elia Duarte"}})
    old = left_over(world, primary_passenger="Rosa Lima")
    world.conn.execute("UPDATE drafts SET updated_at = now() - interval '3 hours' WHERE id = %s", (old,))   # older than the window: the clock handles it with its notices
    world.conn.commit()
    assert "draft_id" in tools_of(world).run("save_draft", {"fields": {"client_name": "Rosa Lima"}})


def test_two_drafts_of_the_same_message_are_both_allowed(world):
    tools = tools_of(world)
    first = tools.run("save_draft", {"fields": {"client_name": "Elia Duarte", "destination": "Puerto Escondido"}})
    second = tools.run("save_draft", {"fields": {"client_name": "Elia Duarte", "destination": "Puerto Escondido", "price": "21893"}})
    assert "draft_id" in first and "draft_id" in second and first["draft_id"] != second["draft_id"]      # two options sent in ONE message: the guard only looks at earlier messages
