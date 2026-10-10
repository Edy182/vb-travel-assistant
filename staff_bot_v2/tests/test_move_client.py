# -*- coding: utf-8 -*-
"""Moving a SAVED operation to another existing client (document 06, «The register agent chooses among the franchise's own lists», 2026-10-10): the case of Edgar's chat, where «Valeria bala» was saved as a second client
next to «Valerie Bala Duarte» and «adjúntala al cliente que ya existe» got «No estoy seguro». With REGISTER_AGENT=1 the message the fixed change reading could not use is read by the register agent against the clients that
could be the one, and a clear request becomes a proposal confirmed like every change. The model's decision is scripted: these tests prove the wiring and the checks around it (the permission, the version, the franchise of the
client, what a person may see, the confirmation), not what a model decides: that is measured with the real model (`conversations_real.py --register-agent --only register_lists_move`)."""
import pytest

from staff_bot_v2 import register_agent
from staff_bot_v2.nodes.change_tools import ChangeConflict, load_operation, move_operation_to_client
from staff_bot_v2.nodes.write_operation import candidates_for_move
from staff_bot_v2.register_agent import MoveStep
from staff_bot_v2.tests._factories import make_salesperson, make_tenant
from staff_bot_v2.tests.test_change_flow import answers, history, reading, routes, text_of, values  # noqa: F401
from staff_bot_v2.tests.test_change_flow import conn, link_secret, proposal_button, scene  # noqa: F401
from staff_bot_v2.tests.test_convert_quote import quote

EXISTING, TYPED = "Valerie Bala Duarte", "Valeria bala"
MESSAGE = "Debes adjuntarla en el mismo cliente que ya existe en el sistema que se llama Valerie Bala Duarte."


@pytest.fixture()
def on(monkeypatch):
    monkeypatch.setenv(register_agent.ENV_FLAG, "1")


def the_case(scene, *, owner=None):
    """«Valerie Bala Duarte» already has a quote; the new one was saved under «Valeria bala». Returns (the new operation, the existing client's id, the new client's id)."""
    existing = quote(scene.conn, scene.tenant, owner or scene.person, EXISTING, "Cancún")
    new = quote(scene.conn, scene.tenant, scene.person, TYPED, "Vancouver")
    return new, client_of(scene, existing), client_of(scene, new)


def client_of(scene, operation_id):
    return scene.rows("SELECT client_id FROM operations WHERE tenant_id = %s AND id = " + str(int(operation_id)))[0][0]


def history_of_client(scene, client_id):
    return scene.rows("SELECT action, field, before FROM history WHERE tenant_id = %s AND entity = 'client' AND entity_id = " + str(int(client_id)) + " ORDER BY id")


def say_it(scene, text=MESSAGE):
    """Says it; if the message names the other client the bot first asks WHICH operation it is about (it matches the words of the text too): the person taps the new one."""
    sent = scene.say(text)
    if "Tengo varias que podrían ser" in text_of(sent):
        button = next(b["id"] for _, body in sent for b in body.get("buttons", []) if b["label"].startswith(TYPED))
        sent = scene.say(button=button)
    return sent


def test_off_by_default_the_message_gets_the_fixed_note_and_the_agent_is_never_called(scene):
    new, existing_client, new_client = the_case(scene)
    scene.model.will(routes(5, "Vancouver"), reading(not_a_change=True))
    said = say_it(scene)
    assert not register_agent.enabled() and "Puedo cambiar el precio" in text_of(said)
    assert client_of(scene, new) == new_client and all("Existing clients that could be the one" not in shown for shown in scene.model.shown)


def test_a_clear_request_becomes_a_proposal_and_only_the_tap_moves_it(on, scene):
    new, existing_client, new_client = the_case(scene)
    scene.model.will(routes(5, "Vancouver"), reading(not_a_change=True), MoveStep(tool="move", number=1))
    proposed = say_it(scene)
    body = text_of(proposed)
    shown = scene.model.shown[-1]
    assert "1. Valerie Bala Duarte (1 operaciones, la última a Cancún)" in shown and MESSAGE in shown
    assert f"«{TYPED}» → «{EXISTING}»" in body and "tiene 1 operación" in body and f"«{TYPED}» se queda sin operaciones y se borra" in body
    assert client_of(scene, new) == new_client                                                       # nothing is written before the tap
    done = scene.say(button=proposal_button(proposed, "ok"))
    assert client_of(scene, new) == existing_client and "Hecho" in text_of(done) and EXISTING in text_of(done)
    assert [(a, f, b, c) for a, f, b, c, _ in history(scene, new) if a in ("changed",)] == [("changed", "client", TYPED, EXISTING)]
    assert any(row[0] == "move_intent" for row in history(scene, new))
    assert scene.rows("SELECT count(*) FROM clients WHERE tenant_id = %s AND id = " + str(new_client))[0][0] == 0                # the duplicate it leaves empty is deleted (Edgar, 2026-10-10)
    assert scene.rows("SELECT count(*) FROM clients WHERE tenant_id = %s")[0][0] == 1
    assert [row[0] for row in history_of_client(scene, new_client)] == ["deleted"]                                              # and its name stays in the history


def test_descartar_moves_nothing(on, scene):
    new, existing_client, new_client = the_case(scene)
    scene.model.will(routes(5, "Vancouver"), reading(not_a_change=True), MoveStep(tool="move", number=1))
    proposed = say_it(scene)
    scene.say(button=proposal_button(proposed, "no"))
    assert client_of(scene, new) == new_client


def test_corregir_sets_it_aside_and_moves_nothing(on, scene):
    new, existing_client, new_client = the_case(scene)
    scene.model.will(routes(5, "Vancouver"), reading(not_a_change=True), MoveStep(tool="move", number=1))
    proposed = say_it(scene)
    said = scene.say(button=proposal_button(proposed, "fix"))
    assert "no la paso" in text_of(said) and client_of(scene, new) == new_client


def test_the_agent_saying_none_keeps_the_fixed_note(on, scene):
    new, _, new_client = the_case(scene)
    scene.model.will(routes(5, "Vancouver"), reading(not_a_change=True), MoveStep(tool="none"))
    assert "Puedo cambiar el precio" in text_of(say_it(scene, "ponle un nombre más bonito")) and client_of(scene, new) == new_client


def test_a_number_outside_the_list_moves_nothing_and_keeps_the_fixed_note(on, scene):
    new, _, new_client = the_case(scene)
    scene.model.will(routes(5, "Vancouver"), reading(not_a_change=True), MoveStep(tool="move", number=9))
    assert "Puedo cambiar el precio" in text_of(say_it(scene)) and client_of(scene, new) == new_client


def test_a_question_of_the_agent_is_said_as_text_and_writes_nothing(on, scene):
    new, _, new_client = the_case(scene)
    scene.model.will(routes(5, "Vancouver"), reading(not_a_change=True), MoveStep(tool="ask", text="¿Es Valerie Bala Duarte, la de Cancún?"))
    said = say_it(scene, "pásala al cliente de antes")
    assert "¿Es Valerie Bala Duarte, la de Cancún?" in text_of(said) and client_of(scene, new) == new_client


def test_when_there_is_nobody_to_move_it_to_the_agent_is_not_even_called(on, scene):
    new = quote(scene.conn, scene.tenant, scene.person, TYPED, "Vancouver")                         # no other client with a similar name, and the message names none
    scene.model.will(routes(5, "Vancouver"), reading(not_a_change=True))
    assert "Puedo cambiar el precio" in text_of(say_it(scene, "adjúntala al cliente que ya existe")) and len(scene.model.shown) == 2


def test_a_person_who_sees_only_their_own_is_not_offered_a_colleagues_client(on, scene):
    colleague = make_salesperson(scene.conn, scene.tenant)
    new, _, new_client = the_case(scene, owner=colleague)                                              # «Valerie Bala Duarte» is the COLLEAGUE's
    scene.model.will(routes(5, "Vancouver"), reading(not_a_change=True))
    assert "Puedo cambiar el precio" in text_of(say_it(scene)) and client_of(scene, new) == new_client and len(scene.model.shown) == 2


# ---------------- the write ----------------

def test_the_write_refuses_a_stale_version_a_closed_operation_a_foreign_client_a_stranger_and_the_same_client(scene):
    new, existing_client, new_client = the_case(scene)
    op = load_operation(scene.conn, scene.tenant, new)
    with pytest.raises(ChangeConflict, match="cambió mientras confirmabas"):
        move_operation_to_client(scene.conn, scene.tenant, scene.person, False, operation_id=new, client_id=existing_client, version_read=op.version + 7)
    with pytest.raises(ChangeConflict, match="ya es de ese cliente"):
        move_operation_to_client(scene.conn, scene.tenant, scene.person, False, operation_id=new, client_id=new_client, version_read=op.version)
    other = make_tenant(scene.conn, "Another franchise")
    with scene.conn.cursor() as cur:
        cur.execute("INSERT INTO clients (tenant_id, name) VALUES (%s, 'Ajena') RETURNING id", (other,))
        (foreign,) = cur.fetchone()
    scene.conn.commit()
    with pytest.raises(ChangeConflict, match="ese cliente ya no existe"):
        move_operation_to_client(scene.conn, scene.tenant, scene.person, False, operation_id=new, client_id=foreign, version_read=op.version)
    closed = quote(scene.conn, scene.tenant, scene.person, "Otra Cotizada", "Tulum", status="lost")
    with pytest.raises(ChangeConflict, match="cerrada"):
        move_operation_to_client(scene.conn, scene.tenant, scene.person, False, operation_id=closed, client_id=existing_client)
    stranger = make_salesperson(scene.conn, scene.tenant)
    with pytest.raises(ChangeConflict, match="dueño"):
        move_operation_to_client(scene.conn, scene.tenant, stranger, False, operation_id=new, client_id=existing_client, version_read=op.version)
    assert client_of(scene, new) == new_client                                                       # none of the five wrote anything
    moved = move_operation_to_client(scene.conn, scene.tenant, scene.person, False, operation_id=new, client_id=existing_client, version_read=op.version)
    assert moved.client_before == TYPED and moved.client_after == EXISTING and moved.client_deleted


def test_a_client_that_still_has_another_operation_is_not_deleted(scene):
    new, existing_client, new_client = the_case(scene)
    quote(scene.conn, scene.tenant, scene.person, TYPED, "Tulum")                                       # another quote under the same typed name: that is ANOTHER client row, so give the first one a second operation
    scene.conn.cursor().execute("UPDATE operations SET client_id = %s WHERE tenant_id = %s AND id = (SELECT max(id) FROM operations WHERE tenant_id = %s)", (new_client, scene.tenant, scene.tenant))
    scene.conn.commit()
    moved = move_operation_to_client(scene.conn, scene.tenant, scene.person, False, operation_id=new, client_id=existing_client)
    assert not moved.client_deleted and scene.rows("SELECT count(*) FROM clients WHERE tenant_id = %s AND id = " + str(new_client))[0][0] == 1


def test_candidates_are_the_similar_names_and_the_names_in_the_message_never_the_operations_own_client(scene):
    new, existing_client, new_client = the_case(scene)
    quote(scene.conn, scene.tenant, scene.person, "Edgar Duarte Mena", "Tulum")
    found = candidates_for_move(scene.conn, scene.tenant, "pásala a Edgar Duarte Mena", new_client, TYPED)
    assert {c.name for c in found} == {EXISTING, "Edgar Duarte Mena"} and new_client not in {c.id for c in found}
    assert [c.name for c in candidates_for_move(scene.conn, scene.tenant, "adjúntala", new_client, TYPED)] == [EXISTING]       # no name in the message: the similar one to its own client
