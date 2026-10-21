# -*- coding: utf-8 -*-
"""The front-door agent and the questions the system leaves open (document 50, step 9): it sees the open question with its options numbered, decides THAT a message answers it (and which option), and the graph's own `resume_pending`
applies the answer: a tap-like reply for an option, the person's own words for a value (read alone with the question in front, sheet 3 of document 20). A message about something else is handled as usual and the question stays
open (PED-06). The agent is a script; what a real one decides is measured by `evals/staff_v2/agent_reminders.py` and `agent_front_door.py`."""
from __future__ import annotations

from datetime import datetime

from staff_bot_v2 import agent
from staff_bot_v2.nodes.duckling import Reading
from staff_bot_v2.tests.test_agent import tools_of, use, world  # noqa: F401
from staff_bot_v2.tests.test_convert_quote import quote
from staff_bot_v2.tests.test_register_flow import conn, proposal_button  # noqa: F401
from staff_bot_v2.tests.test_reminder_flow import duck, text_of  # noqa: F401
from staff_bot_v2.tests.test_turn import link_secret  # noqa: F401


def two_duartes(world):
    quote(world.conn, world.tenant, world.person, "Ana Duarte", "Oaxaca", kind="sale", price="30000", commission="1500")
    quote(world.conn, world.tenant, world.person, "Luis Duarte", "Los Cabos", kind="sale", price="40000", commission="2000")


def ask_which_sale(world, duck):
    duck["mañana"] = [Reading(datetime(2026, 9, 30, 0, 0), "day")]
    world.agent.will(use("reminders", action="create", text="cobrarle a Duarte", literal_when="mañana", day="2026-09-30", operation_ref="Duarte"), "")
    asked = world.say("recuérdame mañana cobrarle a Duarte")
    assert "varias ventas" in text_of(asked)
    return asked


def test_a_reply_that_picks_an_option_in_other_words_is_applied_as_that_option(world, duck):
    two_duartes(world)
    ask_which_sale(world, duck)
    labels = [o["label"] for o in world.rows("SELECT options FROM pending_questions WHERE tenant_id = %s AND status = 'open'")[0][0]]
    number = labels.index("Luis Duarte") + 1                                # the number the person sees, whatever order the options came in
    world.agent.will(use("answer_open_question", option_number=number))     # «la que viaja a Los Cabos» names no label: the agent reads it and says which it is
    sent = world.say("la que viaja a Los Cabos")
    assert world.model.calls == 0 and sent[-1][0] == "buttons" and "Luis Duarte" in text_of(sent) and "Ana Duarte" not in text_of(sent), text_of(sent)


def test_a_message_about_something_else_is_handled_and_the_question_stays_open(world, duck):
    two_duartes(world)
    ask_which_sale(world, duck)
    world.agent.will(use("reminders", action="view"), "")
    world.say("qué recordatorios tengo")
    assert world.rows("SELECT count(*) FROM pending_questions WHERE tenant_id = %s AND status = 'open'") == [(1,)]


def test_the_tool_refuses_what_the_open_question_cannot_take(world, duck):
    tools = tools_of(world)
    tools.message = "el viernes"
    assert tools.run("answer_open_question", {})["error"] == "there is no open question"
    two_duartes(world)
    ask_which_sale(world, duck)
    options = world.rows("SELECT options FROM pending_questions WHERE tenant_id = %s AND status = 'open'")[0][0]
    tools.pending = {"id": 1, "kind": "which_operation", "subject": {}, "options": options, "text": "x"}
    assert "option_number is not one" in tools.run("answer_open_question", {"option_number": 9})["error"]
    assert "has options" in tools.run("answer_open_question", {})["error"]                     # a question with options is not answered with free words unless it takes them
    assert tools.reply is None


def test_the_agent_is_shown_the_question_text_as_the_person_saw_it_and_not_a_database_id(world, duck):
    two_duartes(world)
    ask_which_sale(world, duck)
    world.agent.will("¿Cuál de las dos?")
    world.say("la de diciembre")
    block = agent.open_question_block({"id": 7, "kind": "which_operation", "subject": {}, "options": [{"value": "5", "label": "Ana Duarte", "description": "Oaxaca"}], "text": "¿De cuál?"})
    assert '"number": 1' in block and "Ana Duarte" in block and '"value"' not in block and "5" not in block.replace("1", "")
    seen = str(world.agent.seen[-1])
    assert "<open_question>" in seen and "varias ventas" in seen
