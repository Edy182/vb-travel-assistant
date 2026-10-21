# -*- coding: utf-8 -*-
"""Closing several operations with ONE confirmation, one proposal at a time, and the format of the agent's own words (document 50, step 11).

Found 2026-10-20 in a real chat: «Las 2, motivo, no le alcanzó» made the agent call `cancel_operation` twice; the system keeps ONE open proposal per person, so the second replaced the first, the person saw one
summary and one quote was closed, while the agent had said «te mandé las dos propuestas». And it wrote «**#10**» (Markdown) where the franchise says «referencia 10».
What a real model chooses is measured by `evals/staff_v2/agent_front_door.py --only cerrar_dos_cotizaciones`."""
from __future__ import annotations

from staff_bot_v2 import agent
from staff_bot_v2.tests._factories import make_salesperson
from staff_bot_v2.tests.test_agent import tools_of, use, world  # noqa: F401
from staff_bot_v2.tests.test_convert_quote import quote
from staff_bot_v2.tests.test_register_flow import conn, proposal_button  # noqa: F401
from staff_bot_v2.tests.test_reminder_flow import text_of
from staff_bot_v2.tests.test_turn import link_secret  # noqa: F401


def two_quotes(world):
    first = quote(world.conn, world.tenant, world.person, "Elia Duarte Chavez", "Cancún", kind="quote", price="30000")
    second = quote(world.conn, world.tenant, world.person, "Elia Duarte Chavez", "Cancún", kind="quote", price="34000")
    return first, second


def ref(world, operation_id):
    return world.rows("SELECT folio_number FROM operations WHERE tenant_id = %s AND id = " + str(operation_id))[0][0]


def status_of(world, operation_id):
    return world.rows("SELECT status FROM operations WHERE tenant_id = %s AND id = " + str(operation_id))[0][0]


def pending(world):
    return [r[0] for r in world.rows("SELECT id FROM proposals WHERE tenant_id = %s AND status = 'pending' ORDER BY id")]


def test_two_quotes_are_one_proposal_with_both_references_and_one_tap_closes_both(world):
    first, second = two_quotes(world)
    world.agent.will(use("cancel_operation", operation_ids=[first, second], reason="Sin disponibilidad"), "Te mandé el resumen para cerrar las dos.")
    sent = world.say("cierra las 2 cotizaciones de Elia, no le alcanzó")
    body = text_of(sent)
    assert "cerrar las 2 cotizaciones" in body and f"referencia {ref(world, first)}" in body and f"referencia {ref(world, second)}" in body and "Motivo: Sin disponibilidad" in body and sent[-1][0] == "buttons"
    assert len(pending(world)) == 1 and status_of(world, first) == "active" and status_of(world, second) == "active"        # nothing before the tap, and ONE confirmation waits
    done = text_of(world.say(button=proposal_button(sent, "ok")))
    assert "Marqué como perdidas las 2 cotizaciones" in done and f"referencia {ref(world, first)}" in done and f"referencia {ref(world, second)}" in done and "Motivo: Sin disponibilidad" in done
    assert status_of(world, first) == "lost" and status_of(world, second) == "lost"


def test_one_operation_still_goes_through_the_single_proposal(world):
    first, _ = two_quotes(world)
    world.agent.will(use("cancel_operation", operation_ids=[first], reason="Desistió"), "")
    sent = world.say("cierra la 10, desistió")
    assert "¿La cancelo así?" in text_of(sent)


def test_a_second_proposal_in_the_same_message_is_refused_and_the_first_stays(world):
    first, second = two_quotes(world)
    tools = tools_of(world)
    one = tools.run("cancel_operation", {"operation_ids": [first], "reason": "Desistió"})
    assert one.get("proposed") is True
    waiting = pending(world)
    refused = tools.run("cancel_operation", {"operation_ids": [second], "reason": "Desistió"})
    assert "already waiting" in refused["error"] and pending(world) == waiting                         # the first proposal was not replaced
    assert "already waiting" in tools.run("change_operation", {"operation_id": second, "changes": {"destination": "Tokio"}})["error"]


def test_reading_is_not_blocked_by_a_waiting_proposal(world):
    first, _ = two_quotes(world)
    tools = tools_of(world)
    tools.run("cancel_operation", {"operation_ids": [first], "reason": "Desistió"})
    assert "error" not in tools.run("get_operation", {"operation_id": first})


def test_the_refusal_names_the_operation_that_cannot_be_closed_and_nothing_is_proposed(world):
    first, _ = two_quotes(world)
    other = make_salesperson(world.conn, world.tenant)
    foreign = quote(world.conn, world.tenant, other, "Cliente Ajeno Pérez", "Tokio", kind="quote", price="9000")
    tools = tools_of(world)
    refused = tools.run("cancel_operation", {"operation_ids": [first, foreign], "reason": "Desistió"})
    assert refused == {"error": "no such operation", "operation_id": foreign} and pending(world) == []
    assert "between 1 and 5" in tools.run("cancel_operation", {"operation_ids": list(range(1, 8)), "reason": "Desistió"})["error"]
    assert "between 1 and 5" in tools.run("cancel_operation", {"operation_ids": [], "reason": "Desistió"})["error"]


def test_one_that_moved_before_the_tap_closes_none_and_says_which(world):
    first, second = two_quotes(world)
    world.agent.will(use("cancel_operation", operation_ids=[first, second], reason="Desistió"), "")
    sent = world.say("cierra las 2 de Elia")
    world.conn.execute("UPDATE operations SET hotel = 'Riu', version = version + 1 WHERE id = %s", (second,))
    world.conn.commit()
    told = text_of(world.say(button=proposal_button(sent, "ok")))
    assert f"referencia {ref(world, second)}" in told and "No cerré ninguna" in told
    assert status_of(world, first) == "active" and status_of(world, second) == "active"             # all or none


def test_corregir_on_a_group_closing_sets_it_aside_and_writes_nothing(world):
    first, second = two_quotes(world)
    world.agent.will(use("cancel_operation", operation_ids=[first, second], reason="Desistió"), "")
    sent = world.say("cierra las 2 de Elia")
    told = text_of(world.say(button=proposal_button(sent, "fix")))
    assert "no las cierro" in told and pending(world) == [] and status_of(world, first) == "active" and status_of(world, second) == "active"


def test_descartar_on_a_group_closing_writes_nothing(world):
    first, second = two_quotes(world)
    world.agent.will(use("cancel_operation", operation_ids=[first, second], reason="Desistió"), "")
    sent = world.say("cierra las 2 de Elia")
    world.say(button=proposal_button(sent, "no"))
    assert pending(world) == [] and status_of(world, first) == "active" and status_of(world, second) == "active"


# ---- the format of the agent's own words ----

def test_markdown_is_converted_to_the_whatsapp_syntax_and_the_words_are_left_alone():
    assert agent.to_whatsapp("la **#10** y la __11__") == "la *#10* y la _11_"
    assert agent.to_whatsapp("## Resumen\ntodo *bien*") == "*Resumen*\ntodo *bien*"
    assert agent.to_whatsapp("mira [la liga](https://a.com/x)") == "mira la liga (https://a.com/x)"
    assert agent.to_whatsapp("el folio 10") == "el folio 10"                                          # syntax only: no word is replaced by code


def test_the_style_counter_counts_what_the_model_wrote_before_the_cleaning():
    before = dict(agent.STYLE_FAULTS)
    agent.note_style("la **#10** y el folio 11")
    agent.note_style("la referencia 10")
    after = agent.STYLE_FAULTS
    assert after["messages"] - before["messages"] == 2 and after["markdown_bold"] - before["markdown_bold"] == 1
    assert after["hash_number"] - before["hash_number"] == 1 and after["folio_word"] - before["folio_word"] == 1
