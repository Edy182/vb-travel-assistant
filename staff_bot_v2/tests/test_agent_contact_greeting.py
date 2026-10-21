# -*- coding: utf-8 -*-
"""The front-door agent and the two things that were shortcuts with no model (document 50, step 10): a greeting and a contact card. The agent decides them with the conversation in view (a nickname on the card is fine when
the conversation says who); the write of the phone is the contact flow's own, and the number must be one the card carried. If the agent hands the message off or fails, the shortcuts' deterministic answer comes back
(`understand.fallback_for`): a hello is never «no estoy seguro» and a shared contact still reaches its own flow. The buttons, a typed yes and an exact option stay shortcuts. The agent is a script here."""
from __future__ import annotations

import json

from staff_bot_v2.nodes.shortcuts import resolve_shortcut
from staff_bot_v2.tests.test_agent import tools_of, use, world  # noqa: F401
from staff_bot_v2.tests.test_convert_quote import quote
from staff_bot_v2.tests.test_register_flow import conn  # noqa: F401
from staff_bot_v2.tests.test_reminder_flow import text_of
from staff_bot_v2.tests.test_shared_contact import card
from staff_bot_v2.tests.test_turn import link_secret  # noqa: F401

PHONE = "+525562186196"


def client_phone(world, op):
    return world.rows("SELECT c.phone_e164 FROM operations o JOIN clients c ON c.id = o.client_id WHERE o.id = " + str(int(op)) + " AND o.tenant_id = %s")[0][0]


def send(world, name="Vale Gómez", tel="+52 55 6218 6196"):
    return world.say(files=[("contacto.vcard", "text/vcard", card(name, tel))])


def test_a_card_with_a_nickname_is_saved_on_the_client_the_agent_knows_it_is(world):
    op = quote(world.conn, world.tenant, world.person, "Valerie Gómez", "Cancún", kind="sale", price="30000", commission="1500")
    world.agent.will(use("read_contact_card"), use("search_operations", show="act", client="Valerie"), lambda m: use("save_contact_phone", operation_id=json.loads(m[-1]["content"][0]["content"])["operations"][0]["id"], phone=PHONE), "Listo.")
    sent = send(world)                                      # «Vale»: the fixed path's word rule matches nothing and would ask; the agent knows it from the conversation
    assert world.model.calls == 0 and client_phone(world, op) == PHONE and "Listo." not in text_of(sent)


def test_a_number_that_is_not_on_the_card_is_refused_and_nothing_is_written(world):
    op = quote(world.conn, world.tenant, world.person, "Valerie Gómez", "Cancún", kind="sale", price="30000", commission="1500")
    tools = tools_of(world)
    tools.files = [{"name": "c.vcard", "mime": "text/vcard", "path": None, "size_bytes": 0}]
    assert "no readable" in tools.run("read_contact_card", {})["error"]
    assert "not on the card" in tools.run("save_contact_phone", {"operation_id": op, "phone": "+525500000000"})["error"]
    assert client_phone(world, op) is None


def test_if_the_agent_is_not_sure_it_hands_off_and_the_fixed_flow_asks_which_client(world):
    quote(world.conn, world.tenant, world.person, "Marisol Ruiz", "Cancún", kind="sale", price="30000", commission="1500")
    world.agent.will(use("hand_off", why="I cannot tell which client it is"))
    sent = send(world, name="Alguien Desconocido")
    assert sent[-1][0] in ("buttons", "list") and "Alguien Desconocido" in text_of(sent) + str(sent[-1][1]) and world.model.calls == 0


def test_if_the_agent_fails_the_shared_contact_still_reaches_its_own_flow(world):
    quote(world.conn, world.tenant, world.person, "Valerie Gómez", "Cancún", kind="sale", price="30000", commission="1500")
    world.agent.will(RuntimeError("the provider is down"))
    send(world, name="Valerie Gómez")
    assert client_phone(world, world.rows("SELECT id FROM operations WHERE tenant_id = %s")[0][0]) == PHONE


def test_a_greeting_is_answered_by_the_agent_and_a_failure_gives_the_old_deterministic_greeting(world):
    world.agent.will("¡Hola! ¿En qué te ayudo?")
    assert "En qué te ayudo" in text_of(world.say("hola")) and world.model.calls == 0
    world.agent.will(RuntimeError("down"))
    again = text_of(world.say("buenas"))
    assert again and "no estoy seguro" not in again.lower()


def test_with_a_question_open_the_agent_is_shown_it_and_the_fallback_greeting_shows_it_again(world):
    from staff_bot_v2.nodes import ask_for_data as afd
    from staff_bot_v2.nodes.ask_for_data import Option, QuestionKind
    afd.open_question(world.conn, world.tenant, world.person, QuestionKind.WHICH_OPERATION, {"flow": "documents", "purpose": "which", "text": "x"}, [Option("1", "Ana Duarte", "Oaxaca"), Option("2", "Luis Duarte", "Los Cabos")])
    world.agent.will("Hola. Te preguntaba de cuál se trata: 1 Ana o 2 Luis.")
    world.say("hola")
    assert "<open_question>" in world.agent.seen[-1][-1]["content"]
    world.agent.will(RuntimeError("down"))
    assert "Ana Duarte" in text_of(world.say("hola"))                      # the fallback shows the question again, as before


def test_the_buttons_the_typed_yes_and_an_exact_option_stay_shortcuts_with_the_agent_on():
    exact = resolve_shortcut(text="hola", button_id="c:1:ok", pending=None, queue=[], has_files=False, agent_takes_over=True)
    assert exact is not None and exact.route == "confirm_proposal"                  # a tap never depends on a model
    assert resolve_shortcut(text="hola", button_id=None, pending=None, queue=[], has_files=False, agent_takes_over=True) is None
    assert resolve_shortcut(text="hola", button_id=None, pending=None, queue=[], has_files=False).route == "greeting"          # without the agent, as always
    assert resolve_shortcut(text="", button_id=None, pending=None, queue=[], has_files=True, contact_cards=True, agent_takes_over=True) is None
    assert resolve_shortcut(text="", button_id=None, pending=None, queue=[], has_files=True, contact_cards=True).route == "shared_contact"
