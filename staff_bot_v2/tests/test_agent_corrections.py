# -*- coding: utf-8 -*-
"""The front-door agent and the corrections (document 50, step 7): correcting a payment, reopening an operation, attaching it to another client, and general advice. The agent only decides and passes ids and the person's words; the
code of the fixed path does the rest (which payment, who may reopen, which clients an operation may be moved to, a proposal the person confirms; advice answered by a model that sees none of the franchise's data). The agent is a script here;
what a real one chooses is measured by `evals/staff_v2/agent_reminders.py --only corr_` and `agent_front_door.py`."""
from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from staff_bot_v2 import agent_tools
from staff_bot_v2.nodes import payment_tools
from staff_bot_v2.tests.test_agent import FakeAgent, TODAY, last_result, tools_of, use, world  # noqa: F401
from staff_bot_v2.tests.test_convert_quote import quote
from staff_bot_v2.tests.test_register_flow import conn, proposal_button  # noqa: F401
from staff_bot_v2.tests.test_reminder_flow import text_of
from staff_bot_v2.tests.test_turn import BASE, Scene, link_secret  # noqa: F401
from staff_bot_v2.turn import make_turn_graph


@pytest.fixture()
def boss(conn, tmp_path):
    scene = Scene(conn, tmp_path, owner=True)
    scene.agent = FakeAgent()
    scene.graph = make_turn_graph(lambda: conn, scene.model, scene.storage, base_url=BASE, agent_adapter=scene.agent).compile()
    return scene


def paid_sale(scene, amounts=(Decimal("10000"),), client="Norma Beltrán Ríos"):
    op = quote(scene.conn, scene.tenant, scene.person, client, "Los Cabos", kind="sale", price="50000", commission="3000")
    for n, amount in enumerate(amounts):
        payment_tools.record_payment(scene.conn, scene.tenant, scene.person, operation_id=op, amount=amount, pay_date=date(2026, 9, 20 + n), idempotency_key=f"t-{op}-{n}")
    return op


def amounts_of(scene, op):
    return sorted(p.amount for p in payment_tools.active_payments(scene.conn, scene.tenant, op))


# ---- correct a payment ----

def test_a_payment_is_corrected_through_a_proposal_and_only_the_tap_changes_it(world):
    op = paid_sale(world)
    world.agent.will(use("correct_payment", operation_id=op, amount="12000"), "Listo, ya lo corregí.")
    sent = world.say("el abono de Norma fueron 12 mil, no 10")
    assert world.model.calls == 0 and "Listo, ya lo corregí" not in text_of(sent) and sent[-1][0] == "buttons"
    assert amounts_of(world, op) == [Decimal("10000.00")]
    world.say(button=proposal_button(sent, "ok"))
    assert amounts_of(world, op) == [Decimal("12000.00")]


def test_several_payments_make_the_code_ask_which_one(world):
    op = paid_sale(world, (Decimal("10000"), Decimal("5000")))
    world.agent.will(use("correct_payment", operation_id=op, amount="7000", amount_is="one_payment"), "")
    sent = world.say("corrige un abono de Norma, fueron 7 mil")
    assert sent[-1][0] == "buttons" and amounts_of(world, op) == [Decimal("5000.00"), Decimal("10000.00")]


def test_a_payment_of_someone_elses_sale_is_not_reachable_by_a_person_who_sees_only_their_own(world):
    from staff_bot_v2.tests._factories import make_salesperson
    other = make_salesperson(world.conn, world.tenant)
    op = quote(world.conn, world.tenant, other, "Cliente Ajeno Pérez", "Tokio", kind="sale", price="90000", commission="5000")
    tools = tools_of(world)
    tools.message = "corrige el abono"
    assert "not a sale you can correct" in tools.run("correct_payment", {"operation_id": op, "amount": "100"})["error"]


# ---- reopen ----

def close(scene, op):
    scene.conn.execute("UPDATE operations SET status = 'cancelled', closure_reason = 'Desistió' WHERE id = %s", (op,))
    scene.conn.commit()


def test_the_owner_reopens_a_cancelled_sale_through_a_proposal(boss):
    op = paid_sale(boss, ())
    close(boss, op)
    boss.agent.will(use("reopen_operation", operation_id=op), "Listo, reabierta.")
    sent = boss.say("reactiva la venta de Norma")
    assert "Listo, reabierta" not in text_of(sent) and sent[-1][0] == "buttons"
    boss.say(button=proposal_button(sent, "ok"))
    assert boss.conn.execute("SELECT status FROM operations WHERE id = %s", (op,)).fetchone()[0] == "active"


def test_anyone_else_is_told_only_the_owner_reopens_and_nothing_is_proposed(world):
    op = paid_sale(world, ())
    close(world, op)
    world.agent.will(use("reopen_operation", operation_id=op), "")
    sent = world.say("reactiva la venta de Norma")
    assert "dueño" in text_of(sent) and not any(kind == "buttons" for kind, _ in sent)


def test_an_open_operation_has_nothing_to_reopen(world):
    op = paid_sale(world, ())
    assert "nothing to reopen" in tools_of(world).run("reopen_operation", {"operation_id": op})["error"]


# ---- attach to another client ----

def test_an_operation_is_attached_to_another_client_only_if_the_code_accepts_that_client(boss):
    op = paid_sale(boss, (), client="Marisol Ruiz")
    quote(boss.conn, boss.tenant, boss.person, "Marisol Ruiz Torres", "Cancún", kind="quote")
    target = boss.conn.execute("SELECT id FROM clients WHERE tenant_id = %s AND name = 'Marisol Ruiz Torres'", (boss.tenant,)).fetchone()[0]
    stranger = quote(boss.conn, boss.tenant, boss.person, "Zacarías Pimentel", "Oaxaca", kind="quote")
    nobody = boss.conn.execute("SELECT c.id FROM clients c JOIN operations o ON o.client_id = c.id WHERE o.id = %s", (stranger,)).fetchone()[0]
    tools = tools_of(boss, role="owner")
    tools.message = "pásale la venta de Marisol Ruiz al cliente que ya tengo, Marisol Ruiz Torres"
    assert tools.run("move_to_client", {"operation_id": op, "client_id": nobody}).get("candidates") is not None and not tools.verbatim   # an id that is not a candidate is never accepted: the agent is shown the candidates
    assert tools.run("move_to_client", {"operation_id": op, "client_name": "Marisol Ruiz Torres"}).get("done") and tools.verbatim[-1].get("buttons")   # the name, as the person said it, names exactly one candidate


# ---- general advice ----

def test_general_advice_is_answered_by_the_part_that_sees_no_data_and_the_agents_words_are_not_sent(world, monkeypatch):
    seen = {}

    def fake(conn, tenant_id, adapter, *, message_text, salesperson_id=None, conversation=None):
        seen.update(message_text=message_text, conversation=conversation)
        return "Sugerencia general: pregunta qué incluye la otra oferta."

    monkeypatch.setattr(agent_tools, "answer_general", fake)
    world.agent.will(use("general_advice", question="cómo le contesto a un cliente que dice que otra agencia es más barata"), "Mi propia respuesta inventada.")
    sent = world.say("cómo le contesto a un cliente que dice que otra agencia es más barata")
    shown = text_of(sent)
    assert "Sugerencia general" in shown and "inventada" not in shown and world.model.calls == 0
    assert seen["conversation"] is None                      # it gets the question and nothing of the franchise


def test_without_a_question_or_a_provider_advice_is_not_available(world):
    tools = tools_of(world)
    assert "not available" in tools.run("general_advice", {"question": "hola"})["error"]
