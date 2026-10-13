# -*- coding: utf-8 -*-
"""The register agent's tool `read_file` (2026-10-12, Edgar's chat: «Ahí viene en el documento» got «No alcanzo a ver el documento por aquí», and he asked if it was not an agent with tools). The agent never opens a file: it
asks the code, which reads the kept files of the registration AGAIN for what is still missing (the same reader as when a file is given to a draft). The model's choices are scripted here: these tests prove the wiring and the
guards (no file kept: the claim is corrected; nothing found: said, not invented); what the real model chooses is measured with the real model."""
import pytest

from staff_bot_v2 import drafts, register_agent, register_flow, wording
from staff_bot_v2.contracts import AnswersPending as AP
from staff_bot_v2.contracts import DocumentType
from staff_bot_v2.nodes.save_document import save_document
from staff_bot_v2.register_agent import AssistStep
from staff_bot_v2.tests.test_register_flow import FULL, MESSAGE, NONE, conn, link_secret, reading, scene  # noqa: F401
from staff_bot_v2.tests.test_turn import PDF, bodies, route

NO_PRICE = {**FULL, "price": NONE, "price_basis": "unknown"}
NO_PRICE_MESSAGE = MESSAGE.replace(" Precio total $48,000 MXN.", "")


@pytest.fixture()
def on(monkeypatch):
    monkeypatch.setenv(register_agent.ENV_FLAG, "1")


def a_registration_asking_the_price_with_a_file_kept(scene):
    scene.model.will(route(1), reading(**NO_PRICE))
    asked = scene.say(NO_PRICE_MESSAGE)
    assert "precio" in bodies(asked)[0].lower()
    [(draft_id,)] = scene.rows("SELECT id FROM drafts WHERE tenant_id = %s AND status = 'open'")
    saved = save_document(scene.conn, scene.storage, scene.tenant, operation_id=None, doc_type=DocumentType.QUOTE, file_name="Cotizacion boletos.pdf", uploaded_by=scene.person, content=PDF, mime="application/pdf")
    assert drafts.keep_files(scene.conn, scene.tenant, scene.person, draft_id, [saved.id])
    return draft_id


def test_saying_the_data_is_in_the_file_makes_the_agent_ask_the_code_to_read_it_again_and_the_result_is_what_the_person_gets(on, scene, monkeypatch):
    draft_id = a_registration_asking_the_price_with_a_file_kept(scene)
    read = []
    monkeypatch.setattr(register_flow, "read_kept_file_into_draft", lambda conn, adapter, storage, user, did, document_id, *, today: read.append((did, document_id)) or {"output": [m.model_dump() for m in wording.text_messages("Leído del archivo: $62,000.")]})
    scene.model.will(route(answers=AP.YES), reading(), AssistStep(tool="read_file", text=None))
    said = scene.say("Ahí viene en el documento")
    assert "Leído del archivo: $62,000." in bodies(said)[0]
    assert len(read) == 1 and read[0][0] == draft_id
    assert "Files kept with this registration (already read once): 1." in scene.model.shown[-1]               # the agent was told there is a file it can ask for


def test_when_the_file_says_nothing_new_the_bot_says_it_already_read_it_and_asks_instead_of_claiming_it_cannot_see_it(on, scene, monkeypatch):
    a_registration_asking_the_price_with_a_file_kept(scene)
    monkeypatch.setattr(register_flow, "read_kept_file_into_draft", lambda *a, **k: None)
    scene.model.will(route(answers=AP.YES), reading(), AssistStep(tool="read_file", text=None))
    said = scene.say("Ahí viene en el documento")
    assert "Ya leí el archivo y no encontré ese dato" in bodies(said)[0] and "No alcanzo a ver" not in bodies(said)[0]


def test_the_agent_claiming_a_file_that_is_not_kept_is_corrected_by_the_code(on, scene):
    scene.model.will(route(1), reading(**NO_PRICE))
    scene.say(NO_PRICE_MESSAGE)                                                                                   # no file was ever kept
    scene.model.will(route(answers=AP.YES), reading(), AssistStep(tool="read_file", text=None))
    said = scene.say("Ahí viene en el documento")
    assert "No tengo ningún archivo guardado con este registro" in bodies(said)[0]
