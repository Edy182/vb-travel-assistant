# -*- coding: utf-8 -*-
"""The front-door agent and the reminders (document 50, step 4): the agent only READS what the person said about their reminders and hands it to the reminders subgraph's own code (`reminder_flow.route`), so the date is still
settled by the code's parser, what is missing is still asked by the code (and the answer is read alone), a new reminder is still a proposal written by the person's tap, and the words copied from the message are still checked.
The agent is a script here: what a real one reads is measured by `evals/staff_v2/agent_front_door.py`.

In these conversations "now" is Tuesday 2026-09-29 06:00 in Mexico City, so the next Friday is October 2nd."""
from __future__ import annotations

from datetime import datetime

from staff_bot_v2 import agent
from staff_bot_v2.agent_tools import AgentTools
from staff_bot_v2.nodes.duckling import Reading
from staff_bot_v2.tests.test_agent import TODAY, last_result, tools_of, use, world  # noqa: F401
from staff_bot_v2.tests.test_reminder_flow import FRIDAY, answers, duck, reading, rows_of, text_of  # noqa: F401
from staff_bot_v2.tests.test_register_flow import conn, proposal_button  # noqa: F401
from staff_bot_v2.tests.test_turn import link_secret, bodies  # noqa: F401

LOCAL_NOW = datetime(2026, 9, 29, 6, 0)


def friday(duck):
    duck["el viernes"] = [Reading(datetime(2026, 10, 2, 0, 0), "day")]


def test_a_new_reminder_is_a_proposal_and_only_the_persons_tap_writes_it(world, duck):
    friday(duck)
    world.agent.will(use("reminders", action="create", text="cobrarle a Javier", literal_when="el viernes", day="2026-10-02"), "")
    sent = world.say("recuérdame el viernes cobrarle a Javier")
    assert world.model.calls == 0 and [b["label"] for b in sent[-1][1]["buttons"]] == ["Confirmar", "Corregir", "Descartar"]   # the router and the reading model were never asked
    assert "cobrarle a Javier" in text_of(sent) and rows_of(world) == []                                                      # nothing is written before the tap
    world.say(button=proposal_button(sent, "ok"))
    assert rows_of(world) == [("cobrarle a Javier", datetime(2026, 10, 2, 9, 0), "pending")]


def test_words_that_are_not_in_the_message_are_thrown_away_and_the_day_is_asked(world, duck):
    friday(duck)
    world.agent.will(use("reminders", action="create", text="cobrarle a Javier", literal_when="el lunes", day="2026-10-05"), "")   # the agent invented the day: the message does not say «el lunes»
    sent = world.say("recuérdame cobrarle a Javier")
    assert "¿Para cuándo" in text_of(sent) and rows_of(world) == []


def test_a_missing_day_is_asked_by_the_code_and_the_answer_is_read_alone_with_the_question(world, duck):
    friday(duck)
    world.agent.will(use("reminders", action="create", text="cobrarle a Javier"), "")
    asked = world.say("recuérdame cobrarle a Javier")
    assert "¿Para cuándo" in text_of(asked)
    world.agent.will(use("answer_open_question"))      # since step 9 the AGENT sees the open question and says that «el viernes» answers it; the fixed steps still read the answer ALONE, with the question in front
    world.model.will(reading(text=None, literal_when="el viernes", proposed_when="2026-10-02"))
    sent = world.say("el viernes")
    assert world.agent.calls == 3 and world.model.calls == 1 and "cobrarle a Javier" in text_of(sent) and "vie 2 oct" in text_of(sent)


def test_view_lists_the_reminders_as_the_code_writes_them(world, duck):
    friday(duck)
    world.agent.will(use("reminders", action="create", text="cobrarle a Javier", literal_when="el viernes", day="2026-10-02"), "")
    world.say(button=proposal_button(world.say("recuérdame el viernes cobrarle a Javier"), "ok"))
    world.agent.will(use("reminders", action="view"), "")
    sent = world.say("qué recordatorios tengo")
    assert "cobrarle a Javier" in text_of(sent) and world.model.calls == 0


def test_a_reminder_for_someone_else_is_refused_to_a_person_who_is_not_an_owner(world, duck):
    friday(duck)
    world.agent.will(use("reminders", action="create", text="llamar a Valerie", literal_when="el viernes", day="2026-10-02", for_person="Gisela"), "")
    sent = world.say("recuérdale a Gisela el viernes que llame a Valerie")
    assert "dueño" in text_of(sent) and rows_of(world) == []


def test_after_the_tool_ran_the_message_cannot_go_to_the_fixed_steps_again(world, duck):
    friday(duck)
    tools = tools_of(world)
    tools.now, tools.message = LOCAL_NOW, "recuérdame el viernes cobrarle a Javier"
    tools.run("reminders", {"action": "create", "text": "cobrarle a Javier", "literal_when": "el viernes", "day": "2026-10-02"})
    assert tools.changed and tools.run("hand_off", {"why": "x"}).get("error") and not tools.handed_off


def test_without_the_persons_clock_the_tool_says_it_is_not_available(world):
    assert "not available" in tools_of(world).run("reminders", {"action": "view"})["error"]


def test_an_action_that_is_not_one_of_the_five_is_refused(world):
    tools = tools_of(world)
    tools.now, tools.message = LOCAL_NOW, "hola"
    assert "action must be" in tools.run("reminders", {"action": "unclear"})["error"]


def test_the_agent_is_told_the_weekday_and_the_time_it_is_for_the_person():
    turn = agent.tagged_turn("hola", TODAY, "none", LOCAL_NOW)
    assert "<now>martes 2026-09-29 06:00</now>" in turn and "<now>" not in agent.tagged_turn("hola", TODAY, "none")


def test_the_agents_own_words_next_to_a_reminder_are_not_sent_it_could_say_done_before_the_tap(world, duck):
    friday(duck)
    world.agent.will(use("reminders", action="create", text="cobrarle a Javier", literal_when="el viernes", day="2026-10-02"), "Listo, te llegará el recordatorio el viernes.")
    sent = world.say("recuérdame el viernes cobrarle a Javier")
    assert "Listo, te llegará" not in text_of(sent) and [kind for kind, _ in sent] == ["buttons"]
