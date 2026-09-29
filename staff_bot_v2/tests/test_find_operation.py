# -*- coding: utf-8 -*-
"""Tests for nodes/find_operation.py against a real Postgres (pg_trgm and
unaccent are what is being tested, so a fake would prove nothing). Each test
uses its own tenant, so operations from other tests never show up."""
import os

import pytest

from staff_bot_v2.nodes.find_operation import find_operation, list_candidate_operations
from staff_bot_v2.tests._factories import make_operation, make_salesperson, make_tenant

DSN = os.environ.get("STAFF_BOT_DEV_DATABASE_URL")


@pytest.fixture(scope="module")
def conn():
    if not DSN:
        pytest.skip("STAFF_BOT_DEV_DATABASE_URL not configured")
    from staff_bot_v2.dev import prepare_test_database
    return prepare_test_database(DSN)


def _names(operations):
    return [o.client for o in operations]


def test_a_first_name_finds_the_client_with_the_full_name(conn):
    tenant = make_tenant(conn)
    make_operation(conn, tenant, "Marisol Ruiz", "Cancún")
    julian = make_operation(conn, tenant, "Julián Rivas Carmona", "Japón")
    result = list_candidate_operations(conn, tenant, "el itinerario de Julián")
    assert result[0].id == julian  # the match comes first, whatever the recency


def test_accents_and_case_are_ignored_both_ways(conn):
    tenant = make_tenant(conn)
    make_operation(conn, tenant, "Marisol Ruiz", "Cancún")
    julian = make_operation(conn, tenant, "Julián Rivas", "Japón")
    assert list_candidate_operations(conn, tenant, "ITINERARIO DE JAPON")[0].id == julian
    assert list_candidate_operations(conn, tenant, "el de julian")[0].id == julian


def test_a_destination_word_matches_and_two_operations_can_both_match(conn):
    tenant = make_tenant(conn)
    a = make_operation(conn, tenant, "Marisol Ruiz", "Cancún")
    b = make_operation(conn, tenant, "Norma Reyes", "Cancún")
    make_operation(conn, tenant, "Julián Rivas", "Japón")
    top_two = {o.id for o in list_candidate_operations(conn, tenant, "el itinerario de Cancún")[:2]}
    assert top_two == {a, b}


def test_a_near_miss_word_does_not_count_as_a_match(conn):
    # Measured: "Cancún" against "Punta Cana" scores 0.60. If that counted as a
    # match, the OLDER Punta Cana operation would jump ahead of the newest one;
    # under the 0.7 threshold only recency decides.
    tenant = make_tenant(conn)
    make_operation(conn, tenant, "Fernando Zapata", "Punta Cana")
    newest = make_operation(conn, tenant, "Zoe Pérez", "Oaxaca")
    assert list_candidate_operations(conn, tenant, "el archivo de Cancún")[0].id == newest


def test_with_no_match_the_most_recent_come_first_up_to_the_limit(conn):
    tenant = make_tenant(conn)
    ids = [make_operation(conn, tenant, f"Cliente{chr(65 + i)}{chr(75 + i)}", "Oaxaca") for i in range(12)]
    result = list_candidate_operations(conn, tenant, "manda todo")
    assert len(result) == 10
    assert [o.id for o in result] == list(reversed(ids))[:10]


def test_never_returns_another_tenants_operations(conn):
    mine, theirs = make_tenant(conn), make_tenant(conn)
    make_operation(conn, mine, "Julián Rivas", "Japón")
    make_operation(conn, theirs, "Julián Rivas", "Japón")
    result = list_candidate_operations(conn, mine, "Julián")
    assert len(result) == 1


def test_lost_operations_are_included_by_default_and_excluded_on_request(conn):
    tenant = make_tenant(conn)
    active = make_operation(conn, tenant, "Marisol Ruiz", "Cancún")
    lost = make_operation(conn, tenant, "Norma Reyes", "Cancún", status="lost")
    assert {o.id for o in list_candidate_operations(conn, tenant, "Cancún")} == {active, lost}
    assert [o.id for o in list_candidate_operations(conn, tenant, "Cancún", only_active=True)] == [active]


def test_a_hostile_message_is_only_a_parameter_not_sql(conn):
    tenant = make_tenant(conn)
    make_operation(conn, tenant, "Marisol Ruiz", "Cancún")
    hostile = "x'; DROP TABLE operations; --"
    assert len(list_candidate_operations(conn, tenant, hostile)) == 1  # still there, still works
    assert len(list_candidate_operations(conn, tenant, hostile)) == 1


def test_find_operation_returns_the_record_with_its_owner(conn):
    tenant = make_tenant(conn)
    owner = make_salesperson(conn, tenant)
    op = make_operation(conn, tenant, "Julián Rivas", "Japón", salesperson_id=owner)
    found = find_operation(conn, tenant, op)
    assert found.id == op and found.salesperson_id == owner
    assert found.client == "Julián Rivas" and found.destination == "Japón" and found.status == "active"


def test_find_operation_refuses_another_tenants_id_and_unknown_ids(conn):
    mine, theirs = make_tenant(conn), make_tenant(conn)
    their_op = make_operation(conn, theirs, "Julián Rivas", "Japón")
    assert find_operation(conn, mine, their_op) is None
    assert find_operation(conn, mine, 99999999) is None
