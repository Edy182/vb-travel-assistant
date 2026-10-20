# -*- coding: utf-8 -*-
"""The front-door agent saves a file into an operation (document 50, step 8b; Edgar, 2026-10-20: a document is ALWAYS saved with a Confirm button) and answers what a kept document says. The file is stored PENDING first, the proposal
is built by code, the tap attaches it, a discard deletes it, `Corregir` asks whose it is, and a file with no owner waits and is shown to the agent on the next turn. The agent is a script; what a real one chooses is measured by
`evals/staff_v2/agent_front_door.py`."""
from __future__ import annotations

from staff_bot_v2 import agent, agent_tools
from staff_bot_v2.tests._factories import make_salesperson
from staff_bot_v2.tests.test_agent import TODAY, last_result, tools_of, use, world  # noqa: F401
from staff_bot_v2.tests.test_agent_corrections import paid_sale
from staff_bot_v2.tests.test_convert_quote import quote
from staff_bot_v2.tests.test_register_flow import conn, proposal_button  # noqa: F401
from staff_bot_v2.tests.test_reminder_flow import text_of
from staff_bot_v2.tests.test_turn import link_secret  # noqa: F401

PDF = b"%PDF-1.4\n%%EOF"
FILE = [("itinerario.pdf", "application/pdf", PDF)]


def docs(scene, status):
    return scene.rows(f"SELECT type, operation_id FROM documents WHERE tenant_id = %s AND status = '{status}' ORDER BY id")


def test_a_file_is_proposed_for_the_operation_and_only_the_tap_attaches_it(world):
    op = paid_sale(world, (), client="Marisol Ruiz Torres")
    world.agent.will(use("search_operations", show="act", client="Marisol"), lambda m: use("attach_file", document_type="itinerary", operation_id=last_result(m)["operations"][0]["id"]), "Listo, ya lo guardé.")
    sent = world.say("el itinerario de Marisol", files=FILE)
    assert world.model.calls == 0 and sent[-1][0] == "buttons" and "Marisol" in text_of(sent) and "ya lo guardé" not in text_of(sent)
    assert docs(world, "pending") == [("itinerary", None)] and docs(world, "attached") == []              # waiting: nothing is attached before the tap
    done = world.say(button=proposal_button(sent, "ok"))
    assert docs(world, "attached") == [("itinerary", op)] and docs(world, "pending") == [] and "Guardé" in text_of(done)


def test_discarding_the_proposal_leaves_no_file_behind(world):
    op = paid_sale(world, (), client="Marisol Ruiz Torres")
    world.agent.will(use("attach_file", document_type="voucher", operation_id=op), "")
    sent = world.say("el voucher de Marisol", files=FILE)
    world.say(button=proposal_button(sent, "no"))
    assert docs(world, "pending") == [] and docs(world, "attached") == []


def test_correct_asks_whose_the_file_is_and_keeps_it_waiting(world):
    op = paid_sale(world, (), client="Marisol Ruiz Torres")
    quote(world.conn, world.tenant, world.person, "Luis Duarte", "Los Cabos", kind="sale", price="30000", commission="1500")
    world.agent.will(use("attach_file", document_type="itinerary", operation_id=op), "")
    sent = world.say("itinerario", files=FILE)
    asked = world.say(button=proposal_button(sent, "fix"))
    assert asked and asked[-1][0] in ("buttons", "list") and docs(world, "pending") == [("itinerary", None)]


def test_a_file_with_no_owner_waits_and_the_next_turn_shows_it_to_the_agent_which_then_proposes_it(world):
    op = paid_sale(world, (), client="Marisol Ruiz Torres")
    world.agent.will(use("attach_file", document_type="itinerary"), "¿De quién es este archivo?")
    first = world.say("mira este", files=FILE)
    assert "¿De quién es este archivo?" in text_of(first) and docs(world, "pending") == [("itinerary", None)]
    document_id = world.rows("SELECT id FROM documents WHERE tenant_id = %s AND status = 'pending'")[0][0]
    world.agent.will(lambda m: use("attach_file", document_type="itinerary", operation_id=op, document_id=document_id), "")
    sent = world.say("es de Marisol")
    seen = str(world.agent.seen[-1])
    assert "<pending_files>" in seen and f'"document_id": {document_id}' in seen
    assert sent[-1][0] == "buttons" and docs(world, "attached") == []


def test_the_waiting_list_leaves_out_what_belongs_to_a_draft_or_a_payment(world):
    from staff_bot_v2.nodes.save_document import save_document
    from staff_bot_v2.contracts import DocumentType
    waiting = save_document(world.conn, world.storage, world.tenant, operation_id=None, doc_type=DocumentType.ITINERARY, file_name="a.pdf", uploaded_by=world.person, content=PDF + b"1", mime="application/pdf")
    save_document(world.conn, world.storage, world.tenant, operation_id=None, doc_type=DocumentType.PAYMENT_PROOF, file_name="p.pdf", uploaded_by=world.person, content=PDF + b"2", mime="application/pdf")
    block = agent.pending_files_block(tools_of(world))
    assert f'"document_id": {waiting.id}' in block and "p.pdf" not in block


def test_a_person_cannot_attach_a_file_to_an_operation_they_do_not_see_nor_use_someone_elses_waiting_file(world):
    other = make_salesperson(world.conn, world.tenant)
    op = quote(world.conn, world.tenant, other, "Cliente Ajeno Pérez", "Tokio", kind="sale", price="90000", commission="5000")
    tools = tools_of(world)
    tools.storage = world.storage
    assert tools.run("attach_file", {"document_type": "itinerary", "operation_id": op}).get("error") == "no such operation"
    assert "no file" in tools.run("attach_file", {"document_type": "itinerary"})["error"]
    assert "not waiting" in tools.run("attach_file", {"document_type": "itinerary", "document_id": 999999})["error"]


def test_a_stored_document_is_read_by_the_code_of_the_fixed_path_and_the_agent_adds_no_words(world, monkeypatch):
    op = paid_sale(world, (), client="Marisol Ruiz Torres")
    seen = {}

    def fake(conn, adapter, reader, storage, user, question, operation_id, document_type):
        seen.update(question=question, operation_id=operation_id, document_type=document_type)
        return {"result": {"type": "query", "data": {"text": "El vuelo sale a las 8:15."}}}

    monkeypatch.setattr(agent_tools.query_flow, "_read_document_of", fake)
    world.agent.will(use("read_stored_document", operation_id=op, question="a qué hora sale el vuelo", document_type="voucher"), "Yo creo que sale a las 9.")
    sent = world.say("en el voucher de Marisol, a qué hora sale el vuelo")
    assert "8:15" in text_of(sent) and "9" not in text_of(sent).replace("8:15", "") and seen == {"question": "a qué hora sale el vuelo", "operation_id": op, "document_type": "voucher"}


def test_reading_a_stored_document_of_an_operation_the_person_does_not_see_is_refused(world):
    other = make_salesperson(world.conn, world.tenant)
    op = quote(world.conn, world.tenant, other, "Cliente Ajeno Pérez", "Tokio", kind="sale", price="90000", commission="5000")
    tools = tools_of(world)
    tools.storage = world.storage
    tools.adapter = object()
    assert tools.run("read_stored_document", {"operation_id": op, "question": "qué dice"}).get("error") == "no such operation"
