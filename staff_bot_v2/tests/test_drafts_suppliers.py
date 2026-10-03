# -*- coding: utf-8 -*-
"""Tests for drafts.py and nodes/resolve_supplier.py against a real Postgres (rules REG-03, REG-04, REG-13's first half, isolation)."""
import os
from datetime import date
from decimal import Decimal

import pytest

from staff_bot_v2 import drafts
from staff_bot_v2.drafts import merge_reading
from staff_bot_v2.nodes.resolve_supplier import (
    Outcome, list_suppliers, normalize_supplier_name, resolve_supplier,
)
from staff_bot_v2.operation_data import Kind, OperationData
from staff_bot_v2.tests._factories import make_salesperson, make_tenant

DSN = os.environ.get("STAFF_BOT_DEV_DATABASE_URL")


@pytest.fixture(scope="module")
def conn():
    if not DSN:
        pytest.skip("STAFF_BOT_DEV_DATABASE_URL not configured")
    from staff_bot_v2.dev import prepare_test_database
    return prepare_test_database(DSN)


@pytest.fixture()
def who(conn):
    tenant = make_tenant(conn)
    return tenant, make_salesperson(conn, tenant)


def _supplier(conn, tenant, name):
    with conn.cursor() as cur:
        cur.execute("INSERT INTO suppliers (tenant_id, name, normalized_name) VALUES (%s, %s, %s) RETURNING id",
                    (tenant, name, normalize_supplier_name(name)))
        supplier_id = cur.fetchone()[0]
    conn.commit()
    return supplier_id


# --- the one normalization ---

@pytest.mark.parametrize("raw, expected", [("Mayoreo Sol", "mayoreo sol"), ("  MAYOREO   sol ", "mayoreo sol"), ("Mayoreo-Sol!", "mayoreo sol"),
                                           ("Viajes Águila del Sol", "viajes aguila del sol"), ("", ""), (None, ""), ("!!!", "")])
def test_supplier_names_are_normalized_the_same_way_everywhere(raw, expected):
    assert normalize_supplier_name(raw) == expected


# --- resolve_supplier ---

def test_the_same_name_however_it_is_written_is_an_exact_match(conn, who):
    tenant, _ = who
    sid = _supplier(conn, tenant, "Mayoreo Sol")
    for written in ("Mayoreo Sol", "mayoreo sol", "MAYOREO  SOL", "Mayoreo-Sol"):
        match = resolve_supplier(conn, tenant, written)
        assert (match.outcome, match.chosen.id) == (Outcome.EXACT, sid)


def test_a_partial_name_that_fits_one_supplier_is_taken_as_similar_never_as_exact(conn, who):
    tenant, _ = who
    sid = _supplier(conn, tenant, "Mayoreo Sol")
    _supplier(conn, tenant, "TravelInn")
    match = resolve_supplier(conn, tenant, "Mayoreo")
    assert (match.outcome, match.chosen.id) == (Outcome.ONE_SIMILAR, sid)


def test_a_typo_close_to_one_supplier_is_one_similar(conn, who):
    tenant, _ = who
    sid = _supplier(conn, tenant, "Mayoreo Sol")
    match = resolve_supplier(conn, tenant, "Mayorio Sol")
    assert (match.outcome, match.chosen.id) == (Outcome.ONE_SIMILAR, sid)


def test_two_suppliers_that_fit_are_never_chosen_between_and_are_offered(conn, who):
    tenant, _ = who
    _supplier(conn, tenant, "Mayoreo Sol")
    _supplier(conn, tenant, "Mayoreo Sur")
    match = resolve_supplier(conn, tenant, "Mayoreo")
    assert match.outcome is Outcome.SEVERAL and match.chosen is None and {c.name for c in match.candidates} == {"Mayoreo Sol", "Mayoreo Sur"}


@pytest.mark.parametrize("name", ["Xiinbal Turismo", "zzzz", "", None, "!!!"])
def test_a_name_that_matches_nothing_is_none(conn, who, name):
    tenant, _ = who
    _supplier(conn, tenant, "Mayoreo Sol")
    assert resolve_supplier(conn, tenant, name).outcome is Outcome.NONE


def test_a_deleted_supplier_is_never_found(conn, who):
    tenant, _ = who
    sid = _supplier(conn, tenant, "Mayoreo Sol")
    with conn.cursor() as cur:
        cur.execute("UPDATE suppliers SET deleted_at = now() WHERE id = %s", (sid,))
    conn.commit()
    assert resolve_supplier(conn, tenant, "Mayoreo Sol").outcome is Outcome.NONE
    assert list_suppliers(conn, tenant) == ()


def test_another_franchises_supplier_is_never_found_even_with_the_same_name(conn, who):
    tenant, _ = who
    stranger = make_tenant(conn)
    _supplier(conn, stranger, "Mayoreo Sol")
    assert resolve_supplier(conn, tenant, "Mayoreo Sol").outcome is Outcome.NONE
    mine = _supplier(conn, tenant, "Mayoreo Sol")  # both franchises may have their own entry of the same wholesaler
    assert resolve_supplier(conn, tenant, "Mayoreo Sol").chosen.id == mine


def test_the_list_to_pick_from_is_alphabetical_limited_and_only_active_suppliers_of_the_franchise(conn, who):
    tenant, _ = who
    for name in ("Zeta Tours", "Alfa Viajes", "Mega Travel"):
        _supplier(conn, tenant, name)
    assert [c.name for c in list_suppliers(conn, tenant)] == ["Alfa Viajes", "Mega Travel", "Zeta Tours"]
    assert len(list_suppliers(conn, tenant, limit=2)) == 2


# --- merging a new reading into a draft ---

def data(**kw):
    return OperationData(**{**dict(kind=Kind.QUOTE), **kw})


def test_a_new_reading_only_fills_what_is_empty_and_never_overwrites():
    current = data(primary_passenger="Julián Rivas", destination="Japón", price=Decimal("48000"))
    found = data(primary_passenger="Otra Persona", destination="Cancún", price=Decimal("1"), return_date=date(2026, 12, 27), adults=2)
    merged = merge_reading(current, found)
    assert (merged.primary_passenger, merged.destination, merged.price) == ("Julián Rivas", "Japón", Decimal("48000"))
    assert (merged.return_date, merged.adults) == (date(2026, 12, 27), 2)


def test_a_correction_may_overwrite_but_only_what_it_found():
    current = data(primary_passenger="Julián Rivas", destination="Japón", price=Decimal("48000"))
    merged = merge_reading(current, data(price=Decimal("51000")), overwrite=True)
    assert (merged.price, merged.destination, merged.primary_passenger) == (Decimal("51000"), "Japón", "Julián Rivas")


def test_the_kind_is_never_changed_by_a_reading_and_empty_tuples_are_not_data():
    current = data(kind=Kind.SALE, children_ages=(4, 9))
    merged = merge_reading(current, data(kind=Kind.QUOTE, children_ages=()), overwrite=True)
    assert merged.kind is Kind.SALE and merged.children_ages == (4, 9)


def test_a_draft_lives_at_least_as_long_as_a_question_about_it():
    """Found by checking the numbers against documentation: with 3 days a draft died before the 7-day question that asks for its missing data."""
    from staff_bot_v2.nodes.ask_for_data import QUESTION_LIFETIME_DAYS
    assert drafts.DRAFT_LIFETIME_DAYS >= QUESTION_LIFETIME_DAYS == 7


def test_a_saved_draft_really_lasts_that_long(conn, who):
    tenant, person = who
    draft = drafts.create_draft(conn, tenant, person, data(primary_passenger="Ana Duarte"))
    with conn.cursor() as cur:
        cur.execute("SELECT expires_at > now() + interval '6 days 23 hours', expires_at < now() + interval '7 days 1 hour' FROM drafts WHERE id = %s", (draft.id,))
        assert cur.fetchone() == (True, True)


# --- the draft in the database ---

def test_a_draft_is_saved_loaded_updated_and_closed(conn, who):
    tenant, person = who
    draft = drafts.create_draft(conn, tenant, person, data(primary_passenger="Julián Rivas"), doubts={"price": "unsure"}, material="cotiza a Julián", model="fake-1")
    assert draft.goal == "quote"
    loaded = drafts.load_draft(conn, tenant, person, draft.id)
    assert loaded.data.primary_passenger == "Julián Rivas" and loaded.doubts == {"price": "unsure"}
    assert drafts.update_draft(conn, tenant, person, draft.id, data(primary_passenger="Julián Rivas", destination="Japón"), {})
    assert drafts.load_draft(conn, tenant, person, draft.id).data.destination == "Japón"
    assert drafts.close_draft(conn, tenant, person, draft.id, "discarded")
    assert drafts.load_draft(conn, tenant, person, draft.id) is None
    assert not drafts.update_draft(conn, tenant, person, draft.id, data(), {})   # a closed draft can't be changed
    assert not drafts.close_draft(conn, tenant, person, draft.id, "confirmed")   # nor closed twice


def test_a_sale_draft_has_the_sale_goal(conn, who):
    tenant, person = who
    assert drafts.create_draft(conn, tenant, person, data(kind=Kind.SALE)).goal == "sale"


def test_a_person_may_have_several_open_drafts_each_found_by_its_own_id(conn, who):
    tenant, person = who
    a = drafts.create_draft(conn, tenant, person, data(primary_passenger="Ana Duarte"))
    b = drafts.create_draft(conn, tenant, person, data(primary_passenger="Luis Duarte"))
    assert drafts.load_draft(conn, tenant, person, a.id).data.primary_passenger == "Ana Duarte"
    assert drafts.load_draft(conn, tenant, person, b.id).data.primary_passenger == "Luis Duarte"


def test_someone_elses_draft_does_not_exist_for_you(conn, who):
    tenant, person = who
    draft = drafts.create_draft(conn, tenant, person, data(primary_passenger="Ana Duarte"))
    colleague, stranger = make_salesperson(conn, tenant), make_tenant(conn)
    assert drafts.load_draft(conn, tenant, colleague, draft.id) is None and drafts.load_draft(conn, stranger, person, draft.id) is None
    assert not drafts.update_draft(conn, tenant, colleague, draft.id, data(price=Decimal("1")), {})
    assert not drafts.close_draft(conn, stranger, person, draft.id, "discarded")
    assert drafts.load_draft(conn, tenant, person, draft.id).data.price is None


def test_an_expired_draft_is_not_loaded_and_a_change_renews_a_live_one(conn, who):
    tenant, person = who
    draft = drafts.create_draft(conn, tenant, person, data(primary_passenger="Ana Duarte"))
    with conn.cursor() as cur:
        cur.execute("UPDATE drafts SET expires_at = now() - interval '1 minute' WHERE id = %s", (draft.id,))
    conn.commit()
    assert drafts.load_draft(conn, tenant, person, draft.id) is None
    live = drafts.create_draft(conn, tenant, person, data(primary_passenger="Luis Duarte"))
    with conn.cursor() as cur:
        cur.execute("UPDATE drafts SET expires_at = now() + interval '1 hour' WHERE id = %s", (live.id,))
    conn.commit()
    drafts.update_draft(conn, tenant, person, live.id, data(primary_passenger="Luis Duarte", destination="Oaxaca"), {})
    with conn.cursor() as cur:
        cur.execute("SELECT expires_at > now() + interval '6 days' FROM drafts WHERE id = %s", (live.id,))
        assert cur.fetchone()[0] is True


def test_closing_as_confirmed_records_the_operation_and_the_time(conn, who):
    tenant, person = who
    draft = drafts.create_draft(conn, tenant, person, data())
    assert drafts.close_draft(conn, tenant, person, draft.id, "confirmed", operation_id=None)
    with conn.cursor() as cur:
        cur.execute("SELECT status, confirmed_at IS NOT NULL FROM drafts WHERE id = %s", (draft.id,))
        assert cur.fetchone() == ("confirmed", True)


def material_of(conn, draft_id):
    with conn.cursor() as cur:
        cur.execute("SELECT material FROM drafts WHERE id = %s", (draft_id,))
        return cur.fetchone()[0]


@pytest.mark.parametrize("status", ["confirmed", "discarded", "expired"])
def test_closing_a_draft_empties_the_original_text_it_kept(conn, who, status):
    tenant, person = who
    draft = drafts.create_draft(conn, tenant, person, data(primary_passenger="Ana Duarte"), material="chat completo de otra persona")
    assert material_of(conn, draft.id) == {"text": "chat completo de otra persona"}
    assert drafts.close_draft(conn, tenant, person, draft.id, status)
    assert material_of(conn, draft.id) == {}


def test_an_open_draft_keeps_its_text_while_it_is_worked_on_and_a_refused_close_empties_nothing(conn, who):
    tenant, person = who
    draft = drafts.create_draft(conn, tenant, person, data(primary_passenger="Ana Duarte"), material="el mensaje original")
    assert drafts.update_draft(conn, tenant, person, draft.id, data(primary_passenger="Ana Duarte", destination="Japón"), {})
    assert material_of(conn, draft.id) == {"text": "el mensaje original"}
    stranger = make_tenant(conn)
    assert not drafts.close_draft(conn, stranger, person, draft.id, "discarded")          # not theirs: nothing changes
    assert material_of(conn, draft.id) == {"text": "el mensaje original"}


def test_a_draft_cannot_be_closed_with_a_made_up_status(conn, who):
    tenant, person = who
    draft = drafts.create_draft(conn, tenant, person, data())
    with pytest.raises(ValueError):
        drafts.close_draft(conn, tenant, person, draft.id, "open")


# --- what the first version's mutations showed was missing ---

def test_a_name_that_only_shares_a_word_is_not_proposed_the_threshold_is_real(conn, who):
    tenant, _ = who
    _supplier(conn, tenant, "Mayoreo Sol")
    assert resolve_supplier(conn, tenant, "Sol Naciente").outcome is Outcome.NONE
    assert resolve_supplier(conn, tenant, "Viajes del Sol").outcome is Outcome.NONE


def test_several_candidates_come_best_first_and_at_most_five(conn, who):
    tenant, _ = who
    _supplier(conn, tenant, "Mayoreo Sol Cancun Playa Norte")
    for n in range(7):
        _supplier(conn, tenant, f"Mayoreo Sol {chr(97 + n)}")
    match = resolve_supplier(conn, tenant, "Mayoreo Sol X")
    assert match.outcome is Outcome.SEVERAL and len(match.candidates) == 5


def test_the_closest_candidate_is_listed_first(conn, who):
    tenant, _ = who
    _supplier(conn, tenant, "Mayoreo Sol Cancun Playa Norte")
    close = _supplier(conn, tenant, "Mayoreo Sol Cancun")
    match = resolve_supplier(conn, tenant, "Mayoreo Sol Cancun Play")
    assert match.outcome is Outcome.SEVERAL
    assert match.candidates[0].id == close


def test_a_colleague_cannot_close_your_draft(conn, who):
    tenant, person = who
    draft = drafts.create_draft(conn, tenant, person, data(primary_passenger="Ana Duarte"))
    assert not drafts.close_draft(conn, tenant, make_salesperson(conn, tenant), draft.id, "discarded")
    assert drafts.load_draft(conn, tenant, person, draft.id) is not None
