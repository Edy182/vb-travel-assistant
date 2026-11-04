# -*- coding: utf-8 -*-
"""A new quote that is another option of a trip the client already has (QUOTE_ALTERNATIVES): the agent may link it ONLY to a quote its own tool offered (`propose_registration` → `open_quotes_of_this_client_and_destination`).
Found 2026-10-21 by repeating a scenario fourteen times: the agent passed the REFERENCE number (1) instead of the quote's id (6) and the new quote was saved as an option of operation 1, because the tool only checked that the id
existed in the franchise (any client's, any person's)."""
from __future__ import annotations

import pytest

from staff_bot_v2.tests._factories import make_salesperson
from staff_bot_v2.tests.test_agent import FULL, tools_of, world  # noqa: F401
from staff_bot_v2.tests.test_convert_quote import quote
from staff_bot_v2.tests.test_register_flow import conn  # noqa: F401
from staff_bot_v2.tests.test_turn import link_secret  # noqa: F401


@pytest.fixture()
def seeded(world, monkeypatch):
    monkeypatch.setenv("QUOTE_ALTERNATIVES", "1")
    other = make_salesperson(world.conn, world.tenant)
    strangers = [quote(world.conn, world.tenant, other, f"Cliente {n} Ajeno", "Tokio", kind="quote") for n in range(3)]   # lower ids, other clients: the id 1-3 must not be linkable by mistake
    first = quote(world.conn, world.tenant, world.person, "Luis Mendoza", "Los Cabos", kind="quote", price="25000")
    world.conn.execute("UPDATE operations SET folio_number = 9077 WHERE id = %s", (first,))   # the reference number a person sees is not the id (in production it was 1 and 6)
    world.conn.commit()
    tools = tools_of(world)
    draft = tools.run("save_draft", {"fields": FULL})["draft_id"]
    return tools, draft, first, strangers


def test_the_tool_offers_the_open_quote_and_links_the_new_one_only_to_it(seeded):
    tools, draft, first, _ = seeded
    offered = tools.run("propose_registration", {"draft_id": draft})
    assert offered["needs_answer"] == "same_trip" and offered["open_quotes_of_this_client_and_destination"][0]["quote_id"] == first
    done = tools.run("propose_registration", {"draft_id": draft, "same_trip_as_quote_id": first})
    assert done.get("proposed") is True


def test_the_reference_number_or_another_clients_operation_is_never_linked(seeded):
    tools, draft, first, strangers = seeded
    reference = tools.run("propose_registration", {"draft_id": draft})["open_quotes_of_this_client_and_destination"][0]["reference"]
    assert reference != first                                                  # the trap of the real failure: two different numbers for the same quote
    for wrong in (reference, strangers[0], 999999):
        refused = tools.run("propose_registration", {"draft_id": draft, "same_trip_as_quote_id": wrong})
        assert "not one of the open quotes" in refused["error"] and refused["use_one_of_these_quote_ids"] == [first]
    assert tools.conn.execute("SELECT count(*) FROM operations WHERE tenant_id = %s AND alternative_of IS NOT NULL", (tools.tenant,)).fetchone()[0] == 0
