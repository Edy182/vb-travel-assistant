# -*- coding: utf-8 -*-
"""The operation "in focus" comes from what the bot LAST SAID (`outbox.operation_id`, stamped by `respond` from `with_focus`), not from a field that outlives it (Edgar, 2026-10-03: «su cotización»
went to the wrong client because `active_operation` still held an operation the last message was no longer about). Rule REF-03; document 20, section 1."""
from staff_bot_v2 import outbound
from staff_bot_v2.focus import in_focus
from staff_bot_v2.tests.test_query_flow import plan, said, sale, talking, two_julians  # noqa: F401
from staff_bot_v2.tests.test_turn import link_secret, route, scene  # noqa: F401
from staff_bot_v2.tests.test_register_flow import conn  # noqa: F401


def _user(scene):
    return {"tenant_id": scene.tenant, "salesperson_id": scene.person, "name": "x", "role": "salesperson", "timezone": "America/Mexico_City"}


def _say(scene, operation_id, key, *, minutes_ago=0, message_type="text"):
    """One message the bot sent this person, stamped with the operation it was about."""
    queued = outbound.enqueue_message(scene.conn, scene.tenant, scene.person, "+5215500000000", message_type, {"type": message_type, "body": "algo"},
                                      idempotency_key=key, operation_id=operation_id)
    if minutes_ago:
        with scene.conn.cursor() as cur:
            cur.execute("UPDATE outbox SET created_at = now() - make_interval(mins => %s) WHERE id = %s", (minutes_ago, queued["id"]))
        scene.conn.commit()


def _state(operation_id):
    return {"active_operation": operation_id, "context": {"last_bot": "algo"}}


def test_the_focus_is_the_operation_the_newest_message_was_about(talking):
    a = sale(talking, "Norma Beltrán Ríos", "Los Cabos")
    _say(talking, a, "f1:0")
    assert in_focus(talking.conn, _user(talking), _state(a))[0] == a


def test_a_newer_message_about_nothing_ends_the_focus_even_if_the_state_still_holds_it(talking):
    a = sale(talking, "Norma Beltrán Ríos", "Los Cabos")
    _say(talking, a, "f2:0")
    _say(talking, None, "f3:0")        # the bot then said something that was about no operation
    assert in_focus(talking.conn, _user(talking), _state(a)) is None


def test_a_newer_message_about_another_operation_moves_the_focus_to_it_never_keeps_the_old_one(talking):
    a = sale(talking, "Norma Beltrán Ríos", "Los Cabos")
    b = sale(talking, "Pedro Luna Soto", "Oaxaca")
    _say(talking, a, "f4:0")
    _say(talking, b, "f5:0")
    assert in_focus(talking.conn, _user(talking), _state(a)) is None     # the state says A, the last thing said was B: not A
    assert in_focus(talking.conn, _user(talking), _state(b))[0] == b


def test_a_message_older_than_the_window_gives_no_focus(talking):
    a = sale(talking, "Norma Beltrán Ríos", "Los Cabos")
    _say(talking, a, "f6:0", minutes_ago=45)
    assert in_focus(talking.conn, _user(talking), _state(a)) is None


def test_a_message_of_another_person_does_not_give_focus(talking):
    from staff_bot_v2.tests._factories import make_salesperson
    a = sale(talking, "Norma Beltrán Ríos", "Los Cabos")
    other_person = make_salesperson(talking.conn, talking.tenant)
    outbound.enqueue_message(talking.conn, talking.tenant, other_person, "+5215511111111", "text", {"type": "text", "body": "algo"}, idempotency_key="f7:0", operation_id=a)
    assert in_focus(talking.conn, _user(talking), _state(a)) is None


def test_every_message_of_a_turn_about_an_operation_is_stamped_and_the_stamp_does_not_outlive_the_turn(talking):
    rivas = two_julians(talking)
    talking.model.will(route(4), plan(one_operation=True, client="Julián Rivas"), said("Julián Rivas Carmona va a Cancún."))
    talking.say("qué tiene Julián Rivas")
    with talking.conn.cursor() as cur:
        cur.execute("SELECT operation_id FROM outbox WHERE tenant_id = %s", (talking.tenant,))
        stamps = [row[0] for row in cur.fetchall()]
    assert stamps and set(stamps) == {rivas}
    assert talking.state_of().get("turn_operation") is None and talking.state_of()["active_operation"] == rivas


def test_after_the_bot_talks_about_something_else_su_is_not_the_old_operation(talking):
    """The failing chat, in small: a question about Rivas, then an answer about no single operation (a total over several sales), then «de qué vendedor es»: the state still
    holds Rivas, but the last thing the bot said was not about him, so it asks which one instead of answering for the wrong client."""
    sale(talking, "Julián Rivas Carmona", "Cancún", commission="2000")
    sale(talking, "Julián Soto Vega", "Mérida", commission="1000")
    talking.model.will(route(4), plan(one_operation=True, client="Julián Rivas"), said("Julián Rivas Carmona va a Cancún."))
    talking.say("qué tiene Julián Rivas")
    talking.model.will(route(4), plan(tool="aggregate_summary", metric="commissions"), said("Llevas $3,000 MXN de comisión, de 2 ventas."))
    talking.say("cuánto llevo de comisión este mes")
    assert talking.state_of()["active_operation"] is not None      # the stale field is still there: that is exactly why it must not be the authority
    talking.model.will(route(4), plan(one_operation=True))
    [(kind, body)] = talking.say("de qué vendedor es")
    assert "¿De cuál hablas?" in body["body"]


# ---- the documents subgraph: every path that names an operation leaves it in focus (it wrote `active_operation` by hand in two places before) ----

def test_the_documents_dead_end_shows_the_record_and_leaves_the_operation_in_focus(talking):
    from staff_bot_v2.contracts import DocumentType as DT
    from staff_bot_v2.nodes.interpret_document_request import InterpretRequestOutput
    operation = talking.operation("Valerie Bala Cano", "Cancún")
    talking.model.will(route(8), InterpretRequestOutput(operation_ref=1, document_type=DT.ITINERARY))
    [(_, body)] = talking.say("Mándame el itinerario de Valerie")
    assert "no tiene documentos guardados" in body["body"] and "*Sin referencia: Valerie Bala Cano*" in body["body"]
    assert talking.state_of()["active_operation"] == operation
    assert in_focus(talking.conn, _user(talking), talking.state_of() | {"context": {"last_bot": "algo"}})[0] == operation


def test_asking_which_document_of_an_operation_leaves_that_operation_in_focus(talking):
    from staff_bot_v2.contracts import DocumentType as DT
    from staff_bot_v2.nodes.interpret_document_request import InterpretRequestOutput
    operation = talking.operation("Julián Rivas", "Japón")
    talking.document(operation, "voucher", file_name="a.pdf")
    talking.document(operation, "voucher", file_name="b.pdf")
    talking.model.will(route(8), InterpretRequestOutput(operation_ref=1, document_type=DT.VOUCHER))
    [(kind, body)] = talking.say("los vouchers de Julián")
    assert kind == "buttons" and talking.state_of()["active_operation"] == operation
