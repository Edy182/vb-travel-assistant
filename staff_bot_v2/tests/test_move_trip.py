# -*- coding: utf-8 -*-
"""Moving an operation to another client moves its whole TRIP (document 06, update of 2026-10-21). Found by `test_coherence_random.py`: moving ONE option of a trip left its other options with the old client,
so one trip belonged to two clients (and the reports, the notices and the closing of a trip all work per trip)."""
from __future__ import annotations

import pytest

from staff_bot_v2 import change_flow, confirm
from staff_bot_v2.nodes.change_tools import ChangeConflict, load_operation, move_operation_to_client
from staff_bot_v2.tests._factories import make_salesperson, make_tenant
from staff_bot_v2.tests.test_convert_quote import quote
from staff_bot_v2.tests.test_register_flow import conn  # noqa: F401


@pytest.fixture()
def franchise(conn):
    tenant = make_tenant(conn)
    owner = make_salesperson(conn, tenant, owner=True)
    seller = make_salesperson(conn, tenant)
    other = make_salesperson(conn, tenant)
    return tenant, owner, seller, other


def client_of(conn, operation_id):
    return conn.execute("SELECT client_id FROM operations WHERE id = %s", (operation_id,)).fetchone()[0]


def a_trip(conn, tenant, owners, client="Valeria Bala"):
    """Quotes of one trip, all under the same (duplicate) client; the first is the root."""
    ids = [quote(conn, tenant, owner, client, "Vancouver", price=str(40000 + n * 1000)) for n, owner in enumerate(owners)]
    shared = client_of(conn, ids[0])
    for op in ids[1:]:
        conn.execute("UPDATE operations SET client_id = %s, alternative_of = %s WHERE id = %s", (shared, ids[0], op))
    conn.commit()
    return ids


def the_real_client(conn, tenant, owner):
    op = quote(conn, tenant, owner, "Valerie Bala Duarte", "Cancún")
    return op, client_of(conn, op)


def test_moving_one_option_moves_the_whole_trip_and_the_duplicate_client_goes(conn, franchise):
    tenant, owner, seller, _ = franchise
    root, option = a_trip(conn, tenant, [seller, seller])
    _, real = the_real_client(conn, tenant, seller)
    duplicate = client_of(conn, root)
    moved = move_operation_to_client(conn, tenant, seller, False, operation_id=option, client_id=real)
    assert client_of(conn, root) == real and client_of(conn, option) == real
    assert moved.also_moved and moved.client_deleted and conn.execute("SELECT count(*) FROM clients WHERE id = %s", (duplicate,)).fetchone()[0] == 0
    for op in (root, option):                                                                          # each one has its own history row and its version moved
        assert conn.execute("SELECT count(*) FROM history WHERE entity = 'operation' AND entity_id = %s AND action = 'changed' AND field = 'client'", (op,)).fetchone()[0] == 1


def test_a_closed_option_and_an_option_already_split_off_come_along(conn, franchise):
    tenant, owner, seller, _ = franchise
    root, option, third = a_trip(conn, tenant, [seller, seller, seller])
    conn.execute("UPDATE operations SET status = 'lost', closure_reason = 'Desistió' WHERE id = %s", (third,))          # closed options belong to the trip too
    _, other_client = the_real_client(conn, tenant, seller)
    conn.execute("UPDATE operations SET client_id = %s WHERE id = %s", (other_client, option))                           # a trip already split by the old behaviour: it heals
    conn.commit()
    _, real = the_real_client(conn, tenant, seller)
    move_operation_to_client(conn, tenant, seller, False, operation_id=root, client_id=real)
    assert {client_of(conn, root), client_of(conn, option), client_of(conn, third)} == {real}


def test_a_seller_cannot_move_a_trip_that_has_an_option_of_somebody_else_but_the_franchise_owner_can(conn, franchise):
    tenant, owner, seller, other = franchise
    root, option = a_trip(conn, tenant, [seller, other])
    _, real = the_real_client(conn, tenant, seller)
    with pytest.raises(ChangeConflict, match="otras opciones de otra persona"):
        move_operation_to_client(conn, tenant, seller, False, operation_id=root, client_id=real)
    assert client_of(conn, root) != real and client_of(conn, option) != real                                              # all or none
    move_operation_to_client(conn, tenant, owner, True, operation_id=root, client_id=real)
    assert client_of(conn, root) == real and client_of(conn, option) == real


def test_a_lone_quote_moves_alone_as_before(conn, franchise):
    tenant, owner, seller, _ = franchise
    lone = quote(conn, tenant, seller, "Valeria Bala", "Vancouver")
    _, real = the_real_client(conn, tenant, seller)
    moved = move_operation_to_client(conn, tenant, seller, False, operation_id=lone, client_id=real)
    assert moved.also_moved == () and client_of(conn, lone) == real


def user_of(tenant, person, role):
    return {"tenant_id": tenant, "salesperson_id": person, "role": role}


def test_the_summary_says_the_trip_moves_and_the_result_says_what_moved(conn, franchise):
    tenant, owner, seller, _ = franchise
    root, option = a_trip(conn, tenant, [seller, seller])
    _, real = the_real_client(conn, tenant, seller)
    operation = load_operation(conn, tenant, option)
    sent = change_flow._propose_move(conn, user_of(tenant, seller, "seller"), operation, real, "Valerie Bala Duarte", 1, "pasa esa a Valerie")
    body = sent["output"][0]["body"]
    assert "Pasan también las otras opciones del mismo viaje (referencia" in body and "se queda sin operaciones y se borra" in body
    proposal = confirm.open_proposal(conn, tenant, seller)
    done = confirm.confirm(conn, tenant, seller, proposal.id, change_flow.change_executor(tenant, seller, is_owner=False))
    from staff_bot_v2 import wording
    from staff_bot_v2.contracts import Result
    said = wording.result_messages(Result.model_validate(change_flow.done(done.result, already=False)["result"]))
    assert "También pasó la otra opción del viaje (referencia" in said[0].body


def test_the_proposal_refuses_at_once_what_the_confirmation_would_refuse(conn, franchise):
    tenant, owner, seller, other = franchise
    root, option = a_trip(conn, tenant, [seller, other])
    _, real = the_real_client(conn, tenant, seller)
    sent = change_flow._propose_move(conn, user_of(tenant, seller, "seller"), load_operation(conn, tenant, root), real, "Valerie Bala Duarte", 1, "pásala")
    assert "otras opciones de otra persona" in str(sent) and confirm.open_proposal(conn, tenant, seller) is None
