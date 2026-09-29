# -*- coding: utf-8 -*-
"""Tests for nodes/choose_document.py (rules DOC-10, DOC-11, DOC-12) against a
real Postgres. Each test builds its own tenant and operation. Documents get
explicit `created_at` values so "the most recent" is unambiguous."""
import os

import pytest

from staff_bot_v2.contracts import DocumentType
from staff_bot_v2.nodes.choose_document import ChoiceOutcome, choose_document
from staff_bot_v2.tests._factories import make_document, make_operation, make_tenant

DSN = os.environ.get("STAFF_BOT_DEV_DATABASE_URL")
IT, VO, QU, PA = (DocumentType.ITINERARY, DocumentType.VOUCHER, DocumentType.QUOTE, DocumentType.PASSPORT)


@pytest.fixture(scope="module")
def conn():
    if not DSN:
        pytest.skip("STAFF_BOT_DEV_DATABASE_URL not configured")
    from staff_bot_v2.dev import prepare_test_database
    return prepare_test_database(DSN)


@pytest.fixture()
def scene(conn):
    tenant = make_tenant(conn)
    return conn, tenant, make_operation(conn, tenant, "Julián Rivas", "Japón")


def test_no_documents_at_all(scene):
    conn, tenant, op = scene
    assert choose_document(conn, tenant, op, IT, include_sensitive=True).outcome == ChoiceOutcome.NO_DOCUMENTS


def test_exactly_one_of_the_kind_is_delivered(scene):
    conn, tenant, op = scene
    doc = make_document(conn, tenant, op, "voucher")
    choice = choose_document(conn, tenant, op, VO, include_sensitive=True)
    assert choice.outcome == ChoiceOutcome.DELIVER and [d.id for d in choice.documents] == [doc]
    assert choice.has_more is False


def test_several_itineraries_deliver_the_most_recent_and_say_there_are_more(scene):
    conn, tenant, op = scene
    make_document(conn, tenant, op, "itinerary", created_at="2026-09-01")
    newest = make_document(conn, tenant, op, "itinerary", created_at="2026-09-20")
    make_document(conn, tenant, op, "itinerary", created_at="2026-09-10")
    choice = choose_document(conn, tenant, op, IT, include_sensitive=True)
    assert choice.outcome == ChoiceOutcome.DELIVER and [d.id for d in choice.documents] == [newest]
    assert choice.has_more is True


def test_several_vouchers_ask_which_newest_first(scene):
    conn, tenant, op = scene
    old = make_document(conn, tenant, op, "voucher", created_at="2026-09-01")
    new = make_document(conn, tenant, op, "voucher", created_at="2026-09-20")
    choice = choose_document(conn, tenant, op, VO, include_sensitive=True)
    assert choice.outcome == ChoiceOutcome.CHOOSE and [d.id for d in choice.documents] == [new, old]


def test_more_than_ten_choices_are_cut_and_flagged(scene):
    conn, tenant, op = scene
    for i in range(12):
        make_document(conn, tenant, op, "voucher", created_at=f"2026-09-{i + 1:02d}")
    choice = choose_document(conn, tenant, op, VO, include_sensitive=True)
    assert len(choice.documents) == 10 and choice.has_more is True


def test_other_kinds_with_several_also_ask_which_not_the_latest(scene):
    # A guess of "the latest" could hand over the wrong payment proof.
    conn, tenant, op = scene
    make_document(conn, tenant, op, "quote")
    make_document(conn, tenant, op, "quote")
    assert choose_document(conn, tenant, op, QU, include_sensitive=True).outcome == ChoiceOutcome.CHOOSE


def test_none_of_that_kind_says_what_there_is(scene):
    conn, tenant, op = scene
    make_document(conn, tenant, op, "voucher")
    make_document(conn, tenant, op, "voucher")
    make_document(conn, tenant, op, "quote")
    choice = choose_document(conn, tenant, op, IT, include_sensitive=True)
    assert choice.outcome == ChoiceOutcome.NONE_OF_TYPE
    assert choice.available == ((QU, 1), (VO, 2))  # in DocumentType order, with counts


def test_no_kind_named_lists_what_there_is(scene):
    conn, tenant, op = scene
    make_document(conn, tenant, op, "itinerary")
    make_document(conn, tenant, op, "voucher")
    choice = choose_document(conn, tenant, op, None, include_sensitive=True)
    assert choice.outcome == ChoiceOutcome.LIST_TYPES
    assert choice.available == ((IT, 1), (VO, 1)) and choice.documents == ()


def test_without_permission_sensitive_documents_do_not_exist_for_the_caller(scene):
    conn, tenant, op = scene
    make_document(conn, tenant, op, "passport")
    make_document(conn, tenant, op, "id_document")
    make_document(conn, tenant, op, "itinerary")
    # Listing: only the itinerary shows up, and the counts don't hint at the rest.
    listing = choose_document(conn, tenant, op, None, include_sensitive=False)
    assert listing.available == ((IT, 1),)
    # Asking for the passport directly: same answer as if there were none.
    asked = choose_document(conn, tenant, op, PA, include_sensitive=False)
    assert asked.outcome == ChoiceOutcome.NONE_OF_TYPE and asked.available == ((IT, 1),)
    # With permission they are there.
    assert choose_document(conn, tenant, op, PA, include_sensitive=True).outcome == ChoiceOutcome.DELIVER


def test_only_sensitive_documents_and_no_permission_means_no_documents(scene):
    conn, tenant, op = scene
    make_document(conn, tenant, op, "passport")
    assert choose_document(conn, tenant, op, None, include_sensitive=False).outcome == ChoiceOutcome.NO_DOCUMENTS


def test_pending_documents_and_other_operations_and_other_tenants_never_count(scene):
    conn, tenant, op = scene
    other_op = make_operation(conn, tenant, "Marisol Ruiz", "Cancún")
    make_document(conn, tenant, None, "itinerary", status="pending")   # no owner yet
    make_document(conn, tenant, other_op, "itinerary")                  # another operation
    assert choose_document(conn, tenant, op, IT, include_sensitive=True).outcome == ChoiceOutcome.NO_DOCUMENTS
    stranger = make_tenant(conn)
    make_document(conn, tenant, op, "itinerary")
    assert choose_document(conn, stranger, op, IT, include_sensitive=True).outcome == ChoiceOutcome.NO_DOCUMENTS
