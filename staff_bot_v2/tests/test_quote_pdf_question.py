# -*- coding: utf-8 -*-
"""A quote file that nobody owns (document 06, «Alternatives of one trip», 2026-10-12, Edgar's chat: a bare «Cotizacion boletos.pdf» for a trip already quoted was saved as a document of the old quote, and it was a new
option). With QUOTE_ALTERNATIVES on, before «¿de quién es este archivo?» the bot asks once, with two buttons, whether it is a NEW quote to register or the document of one that exists. The code asks, no model decides it; the
reading of the file into the new draft is the existing one (measured with the real model: `evals/staff_v2/conversations_real.py`)."""
import pytest

from staff_bot_v2 import alternatives, drafts
from staff_bot_v2.contracts import DocumentType as DT
from staff_bot_v2.tests.test_turn import PDF, bodies, conn, file_says, link_secret, route, scene  # noqa: F401


@pytest.fixture()
def on(monkeypatch):
    monkeypatch.setenv(alternatives.ENV_FLAG, "1")


def button(sent, label):
    for _, body in sent:
        for item in body.get("buttons", []):
            if item["label"].startswith(label):
                return item["id"]
    raise AssertionError(f"no button {label!r} in {sent}")


def a_quote_file_nobody_owns(scene):
    scene.operation("Marisol Ruiz", "Cancún")
    scene.model.will(route(7), file_says(DT.QUOTE, None))
    return scene.say("", files=[("Cotizacion boletos.pdf", "application/pdf", PDF)])


def test_off_by_default_the_old_question_about_whose_file_it_is(scene):
    sent = a_quote_file_nobody_owns(scene)
    assert not alternatives.enabled() and "¿De quién es este archivo?" in bodies(sent)[0]


def test_a_quote_file_nobody_owns_asks_new_quote_or_document_of_one_that_exists(on, scene):
    sent = a_quote_file_nobody_owns(scene)
    body = bodies(sent)[0]
    assert "Cotizacion boletos.pdf" in body and "cotización nueva para registrar, o es el documento de una que ya tienes" in body
    assert [b["label"] for _, m in sent for b in m.get("buttons", [])] == ["Cotización nueva", "De una que ya tengo"]
    assert scene.rows("SELECT status, operation_id FROM documents WHERE tenant_id = %s") == [("pending", None)]       # kept, waiting


def test_a_document_of_one_that_exists_goes_on_to_ask_whose_it_is_and_the_answer_is_kept(on, scene):
    sent = a_quote_file_nobody_owns(scene)
    asked = scene.say(button=button(sent, "De una que ya tengo"))
    assert "¿De quién es este archivo?" in bodies(asked)[0]
    saved = scene.say("marisol")
    assert "Guardé la cotización en la cotización de Marisol Ruiz" in bodies(saved)[0]
    assert scene.rows("SELECT status, type FROM documents WHERE tenant_id = %s") == [("attached", "quote")]
    assert scene.rows("SELECT action, after FROM history WHERE tenant_id = %s AND action = 'quote_kind_answer'") == [("quote_kind_answer", "old")]


def test_a_new_quote_opens_a_quote_draft_that_keeps_the_file_and_the_answer_is_kept(on, scene):
    sent = a_quote_file_nobody_owns(scene)
    done = scene.say(button=button(sent, "Cotización nueva"))
    [draft] = scene.rows("SELECT id, goal FROM drafts WHERE tenant_id = %s")
    assert draft[1] == "quote"
    [(document_id,)] = scene.rows("SELECT id FROM documents WHERE tenant_id = %s")
    assert drafts.file_ids(scene.conn, scene.tenant, draft[0]) == [document_id]                                       # the file belongs to the new draft
    assert scene.rows("SELECT action, after FROM history WHERE tenant_id = %s AND action = 'quote_kind_answer'") == [("quote_kind_answer", "new")]
    assert done


def test_a_quote_file_that_already_has_an_owner_is_not_asked_and_neither_is_another_kind_of_file(on, scene):
    scene.operation("Marisol Ruiz", "Cancún")
    scene.model.will(route(7), file_says(DT.QUOTE, 1))
    owned = scene.say("la cotización de marisol", files=[("cot.pdf", "application/pdf", PDF)])
    assert "cotización nueva para registrar" not in bodies(owned)[0] and "Guardé" in bodies(owned)[0]
    scene.model.will(route(7), file_says(DT.VOUCHER, None))
    voucher = scene.say("", files=[("voucher.pdf", "application/pdf", PDF)])
    assert "cotización nueva para registrar" not in bodies(voucher)[0] and "¿De quién es este archivo?" in bodies(voucher)[0]


def test_with_the_documents_agent_on_as_in_production_the_question_is_asked_too(on, scene, monkeypatch):
    """Edgar's chat of 2026-10-12 17:35: the question did not appear because production runs the documents agent (DOCUMENTS_SAVE_AGENT=1), which saves the file and asks whose it is by its own path. The question now lives where
    both ways end."""
    from staff_bot_v2 import documents_agent
    monkeypatch.setenv(documents_agent.SAVE_ENV_FLAG, "1")
    scene.operation("Marisol Ruiz", "Cancún")
    scene.model.will(route(7), documents_agent.OwnerStep(tool="ask", target_number=None, document_type=DT.QUOTE, text=None))
    sent = scene.say("", files=[("Cotizacion boletos.pdf", "application/pdf", PDF)])
    assert "cotización nueva para registrar, o es el documento de una que ya tienes" in bodies(sent)[0]
    asked = scene.say(button=button(sent, "De una que ya tengo"))
    assert "¿De quién es este archivo?" in bodies(asked)[0] and "cotización nueva para registrar" not in bodies(asked)[0]   # no loop after the answer


def test_a_file_whose_kind_the_person_names_as_quote_is_asked_the_same_way(on, scene):
    scene.operation("Marisol Ruiz", "Cancún")
    scene.model.will(route(7), file_says(None, None, doubt=True))
    sent = scene.say("mira esto", files=[("scan001.pdf", "application/pdf", PDF)])
    assert "¿Qué tipo de documento es scan001.pdf?" in bodies(sent)[0]
    asked = scene.say("cotización")                                                      # the type, typed: matched by label, no model
    assert "cotización nueva para registrar, o es el documento de una que ya tienes" in bodies(asked)[0]
