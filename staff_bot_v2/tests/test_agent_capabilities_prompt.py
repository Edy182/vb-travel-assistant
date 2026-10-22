# -*- coding: utf-8 -*-
"""What the front-door agent says when it is asked what it can do (Edgar, 2026-10-22): the facts come from the ONE list the greeting already uses (`wording`), never from a copy in the prompt that could drift, and the ways of giving
material are always part of the answer. What the model DOES with the prompt is measured with the real model (`evals/staff_v2/agent_capabilities.py`); this only pins what the prompt carries."""
from staff_bot_v2 import agent, wording


def test_the_prompt_carries_the_ways_in_and_the_capabilities_from_the_one_source():
    block = agent.SYSTEM.split("<what_you_can_do>" + chr(10))[1].split("</what_you_can_do>")[0]   # the tag is also NAMED inside a definition: the block is the one that opens a line
    assert wording.WAYS_IN in block and wording.CAPABILITIES in block
    assert block.index(wording.WAYS_IN) < block.index(wording.CAPABILITIES)   # the ways to give material come first: they are the core of the product


def test_a_question_about_what_it_can_do_is_the_agents_own_and_not_a_hand_off():
    definitions = agent.SYSTEM.split("<definitions>")[1].split("</definitions>")[0]
    asked, not_yours = definitions.index("Being ASKED what you can do"), definitions.index("- NOT yours")
    assert asked < not_yours   # the catch-all hand-off is read last
    assert "ALWAYS name the ways of giving you material" in definitions
    assert "general advice" in definitions[asked:not_yours]   # «how do I answer an objection» is not a question about the bot


def test_the_rule_and_its_examples_are_there_with_the_contrast():
    assert "19. When you describe what you can do" in agent.SYSTEM
    examples = agent.SYSTEM.split("<examples>")[1]
    assert "whether you understand voice notes" in examples and "you do not describe what you can do" in examples
