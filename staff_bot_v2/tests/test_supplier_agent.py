# -*- coding: utf-8 -*-
"""The supplier agent (EXPERIMENT, off unless SUPPLIER_AGENT=1; document 12): the suppliers path read by an agent. The model's decisions are scripted: these tests prove the WIRING and the LIMITS (every name and phone
still has to be in the message, nothing is written by a reply, the flag off changing nothing), not what a model decides; that is measured with the real model in
`evals/staff_v2/conversations_real.py --supplier-agent`."""
import pytest

from staff_bot_v2 import supplier_agent
from staff_bot_v2.supplier_agent import AgentStep, check_step
from staff_bot_v2.tests.test_supplier_flow import conn, contacts_of, link_secret, names, person, reading, route11, scene, text_of  # noqa: F401


def step(tool, reading=None, text=None):
    return AgentStep(tool=tool, reading=reading, text=text)


@pytest.fixture()
def on(monkeypatch):
    monkeypatch.setenv(supplier_agent.ENV_FLAG, "1")


# ---- check_step: the model decides, the code checks ----

def test_a_name_or_phone_that_is_not_in_the_message_is_thrown_away_even_when_the_agent_proposes_it():
    got = check_step(step("propose", reading(supplier_name="Mayoreo Sol", contacts=[person("Pedro Ruiz", "55 1234 5678")])), "agrega a Mayoreo Sol, contacto Pedro Ruiz 55 1234 5678")
    assert got.intent.supplier_name == "Mayoreo Sol" and got.intent.contacts[0].phone == "+525512345678"
    invented = check_step(step("propose", reading(supplier_name="Mayoreo Sol", contacts=[person("Pedro Ruiz", "55 9999 0000")])), "agrega a Mayoreo Sol, contacto Pedro Ruiz")
    assert invented.intent.contacts[0].phone is None and invented.intent.contacts[0].problem == "method"      # the phone was not said: asked, never invented


def test_a_reply_needs_text_and_a_proposal_with_no_reading_is_nothing():
    assert check_step(step("reply", text="Eso no es del directorio."), "hola").say == "Eso no es del directorio."
    assert check_step(step("reply", text=None), "hola").say is None
    assert check_step(step("propose"), "hola").intent is None


# ---- whole conversations ----

def test_off_by_default_the_fixed_reading_is_used_and_the_agent_never_called(scene):
    scene.model.will(route11(), reading(supplier_name="Mayoreo Sol", contacts=[person("Pedro Ruiz", "55 1234 5678")]))
    assert text_of(scene.say("agrega a Mayoreo Sol, contacto Pedro Ruiz 55 1234 5678")) == "Listo, agregué a Mayoreo Sol al directorio con Pedro Ruiz."
    assert not supplier_agent.enabled() and all("You decide what to do with a message about the franchise's directory" not in shown for shown in scene.model.shown)


def test_a_supplier_proposed_by_the_agent_is_added_the_same_way_as_the_fixed_reading(on, scene):
    scene.model.will(route11(), step("propose", reading(supplier_name="Mayoreo Sol", contacts=[person("Pedro Ruiz", "55 1234 5678")])))
    assert text_of(scene.say("agrega a Mayoreo Sol, contacto Pedro Ruiz 55 1234 5678")) == "Listo, agregué a Mayoreo Sol al directorio con Pedro Ruiz."
    assert names(scene.conn, scene.tenant) == ["Mayoreo Sol"] and contacts_of(scene.conn, scene.tenant, "Mayoreo Sol") == [("Pedro Ruiz", "+525512345678", None)]


def test_a_reply_of_the_agent_replaces_the_fixed_no_entendi_and_writes_nothing(on, scene):
    scene.model.will(route11(), step("reply", text="Eso no es del directorio, pero si quieres agrego un proveedor: dime su nombre."))
    said = text_of(scene.say("qué tal el clima"))
    assert said.startswith("Eso no es del directorio") and "no entendí qué hacer con el directorio" not in said and names(scene.conn, scene.tenant) == []


def test_an_unclear_reading_still_gets_the_fixed_words_when_the_agent_proposes_it(on, scene):
    scene.model.will(route11(), step("propose", reading(action="unclear")))
    assert "no entendí qué hacer con el directorio" in text_of(scene.say("mmm"))
