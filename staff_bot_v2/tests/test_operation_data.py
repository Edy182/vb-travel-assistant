# -*- coding: utf-8 -*-
"""Tests for operation_data.py (rules REG-01, REG-02, REG-11). Pure."""
import json
from datetime import date
from decimal import Decimal

import pytest

from staff_bot_v2.operation_data import (
    Field, Kind, OperationData, has_last_name, missing, problems, ready_to_confirm,
)

DEP, RET = date(2026, 12, 20), date(2026, 12, 27)


def quote(**kw):
    base = dict(kind=Kind.QUOTE, primary_passenger="Julián Rivas", destination="Japón", departure_date=DEP,
                return_date=RET, price=Decimal("48000"), commission=Decimal("4800"), supplier_id=3)   # a quote needs its commission too (Edgar, 2026-10-18)
    return OperationData(**{**base, **kw})


def sale(**kw):
    base = dict(kind=Kind.SALE, primary_passenger="Julián Rivas", destination="Japón", departure_date=DEP,
                return_date=RET, price=Decimal("48000"), currency="MXN", commission=Decimal("4800"), supplier_id=3,
                payment_due_date=date(2026, 11, 30))
    return OperationData(**{**base, **kw})


# --- REG-01: what a quote needs ---

def test_a_complete_quote_is_ready():
    assert missing(quote()) == [] and problems(quote()) == [] and ready_to_confirm(quote())


def test_an_empty_quote_lists_everything_in_the_order_the_bot_asks():
    assert missing(OperationData(kind=Kind.QUOTE)) == [
        Field.PRIMARY_PASSENGER, Field.DESTINATION, Field.DEPARTURE_DATE, Field.RETURN_DATE, Field.PRICE, Field.SUPPLIER, Field.COMMISSION]


@pytest.mark.parametrize("field, value", [
    ("primary_passenger", None), ("primary_passenger", "  "), ("destination", None), ("destination", "   "),
    ("departure_date", None), ("return_date", None), ("price", None), ("supplier_id", None), ("commission", None)])
def test_each_required_field_alone_makes_a_quote_not_ready(field, value):
    assert missing(quote(**{field: value})) == [Field("supplier" if field == "supplier_id" else field)]


@pytest.mark.parametrize("name, ok", [
    ("Julián Rivas", True), ("Julián Rivas Carmona", True), ("María de los Ángeles Ruiz", True),
    ("Julián", False), ("J. R.", False), ("1234 5678", False), ("", False), (None, False), ("  Ana   Duarte ", True),
    ("Ana X", False), ("Familia Zapata Burgos", False), ("familia Zapata", False), ("Fam. Zapata Burgos", False),
    ("Familiar Ruiz", True), ("Julián Familia", True)])
def test_a_primary_passenger_needs_a_first_and_a_last_name(name, ok):
    assert has_last_name(name) is ok
    assert (Field.PRIMARY_PASSENGER not in missing(quote(primary_passenger=name))) is ok


def test_a_quote_does_not_ask_for_what_only_a_sale_needs():
    assert missing(quote(currency=None, payment_due_date=None)) == []


def test_a_quote_needs_its_commission_and_a_zero_one_is_a_commission():
    """Edgar, 2026-10-18: when the quote becomes a sale the agent would have to look for the commission later, from wherever it came. A commission of zero was said: it counts."""
    assert missing(quote(commission=None)) == [Field.COMMISSION]
    assert missing(quote(commission=Decimal("0"))) == []
    assert [p.code for p in problems(quote(commission=Decimal("48000")))] == ["commission_not_below_price"]   # the same sanity as a sale


def test_a_quote_needs_a_supplier_but_a_name_alone_is_enough_for_now():
    """Edgar, 2026-09-29: a quote has a supplier; it doesn't have to be in the directory yet."""
    assert missing(quote(supplier_id=None, supplier_name="Mayoreo Sol")) == []
    assert missing(quote(supplier_id=None, supplier_name=None)) == [Field.SUPPLIER]
    assert missing(quote(supplier_id=None, supplier_name="   ")) == [Field.SUPPLIER]


# --- REG-02: what a sale adds ---

def test_a_complete_sale_is_ready():
    assert ready_to_confirm(sale())


def test_a_sale_adds_currency_commission_and_due_date_to_what_a_quote_needs():
    assert missing(sale(currency=None, commission=None, payment_due_date=None)) == [
        Field.CURRENCY, Field.COMMISSION, Field.PAYMENT_DUE_DATE]
    assert missing(sale(supplier_id=None)) == [Field.SUPPLIER]


def test_a_sale_said_to_be_paid_needs_no_due_date_and_any_other_sale_still_does():
    """Real chat, 2026-10-05: «ya está liquidada» answered the due-date question and the bot still asked for it. A settled sale has nothing to pay by."""
    assert missing(sale(payment_due_date=None, paid_in_full=True)) == []
    assert ready_to_confirm(sale(payment_due_date=None, paid_in_full=True))
    assert missing(sale(payment_due_date=None)) == [Field.PAYMENT_DUE_DATE]
    assert missing(sale(payment_due_date=None, paid_in_full=False)) == [Field.PAYMENT_DUE_DATE]
    assert missing(sale(payment_due_date=None, paid_in_full=True, commission=None)) == [Field.COMMISSION]   # only the due date is excused


def test_a_sale_with_a_supplier_that_is_only_a_name_is_ready_the_write_adds_it_to_the_directory():
    assert missing(sale(supplier_id=None, supplier_name="Mayoreo Sol")) == []
    assert missing(sale(supplier_id=None, supplier_name=None)) == [Field.SUPPLIER]


def test_a_currency_that_is_not_one_of_ours_counts_as_missing_and_as_a_problem():
    assert Field.CURRENCY in missing(sale(currency="XYZ"))
    assert [p.code for p in problems(sale(currency="XYZ"))] == ["currency_unknown"]


# --- REG-11 and the sanity of values ---

@pytest.mark.parametrize("change, code", [
    (dict(return_date=date(2026, 12, 19)), "return_before_departure"),
    (dict(price=Decimal("0")), "price_not_positive"),
    (dict(price=Decimal("-5")), "price_not_positive"),
    (dict(commission=Decimal("48000")), "commission_not_below_price"),
    (dict(commission=Decimal("50000")), "commission_not_below_price"),
    (dict(commission=Decimal("-1")), "commission_negative"),
    (dict(payment_due_date=date(2026, 12, 21)), "due_after_departure"),
    (dict(adults=-1), "count_negative"),
    (dict(children=2, children_ages=(4,)), "ages_do_not_match_children"),
    (dict(children=1, children_ages=(19,)), "child_age_out_of_range"),
])
def test_wrong_values_are_reported_with_a_stable_code(change, code):
    assert code in [p.code for p in problems(sale(**change))]
    assert not ready_to_confirm(sale(**change))


def test_a_return_on_the_departure_day_and_a_commission_just_below_the_price_are_fine():
    assert problems(sale(return_date=DEP, commission=Decimal("47999.99"))) == []


def test_problems_only_look_at_what_is_present_so_a_partial_draft_has_none():
    assert problems(OperationData(kind=Kind.SALE)) == []


def test_a_quote_never_complains_about_a_commission_it_does_not_use():
    assert problems(quote(commission=None)) == []


# --- storing an operation as JSON (a proposal keeps it until it is confirmed) ---

def test_an_operation_survives_a_round_trip_through_json_exactly():
    import json
    full = sale(adults=2, children=1, children_ages=(7,), hotel="Sakura", extra_passengers=("Luis Ruiz",),
                supplier_name="Mayoreo Sol", client_phone="+5215511110001", operation_date=date(2026, 9, 25),
                price=Decimal("48000.50"), commission=Decimal("4800.25"))
    stored = json.loads(json.dumps(full.to_dict()))          # what the database keeps
    assert OperationData.from_dict(stored) == full
    assert isinstance(stored["price"], str) and stored["departure_date"] == "2026-12-20" and stored["kind"] == "sale"


def test_a_stored_operation_with_a_field_we_do_not_know_is_refused_not_ignored():
    stored = quote().to_dict()
    stored["price_per_person"] = "100"
    with pytest.raises(ValueError, match="unknown fields"):
        OperationData.from_dict(stored)


def test_money_keeps_its_cents_and_never_becomes_a_float():
    stored = quote(price=Decimal("0.10")).to_dict()
    assert stored["price"] == "0.10" and OperationData.from_dict(stored).price == Decimal("0.10")


# --- the month of a sale (2026-10-05) ---

def test_not_remembering_the_date_is_only_a_mark_and_never_becomes_the_month_of_the_trip():
    """REG-21 (Edgar, 2026-10-06): it used to become the month of the trip when the trip had already happened (REG-20). That month is always the same or later than the real one and flowed into the
    reports, so it is not made up any more: the mark stays while there is no date (the bot asks for at least the month) and goes away when a day or a month arrives."""
    from staff_bot_v2.operation_data import clear_stale_unknown_date
    past = sale(departure_date=date(2026, 8, 28), return_date=date(2026, 8, 31), operation_date_precision="unknown")
    assert clear_stale_unknown_date(past) == past and clear_stale_unknown_date(past).operation_date is None             # still no date: nothing is made up
    said = sale(departure_date=date(2026, 8, 28), operation_date=date(2026, 8, 10), operation_date_precision="unknown")
    assert clear_stale_unknown_date(said).operation_date == date(2026, 8, 10) and clear_stale_unknown_date(said).operation_date_precision is None   # a real day wins
    month = sale(operation_date=date(2026, 8, 1), operation_date_precision="month")
    assert clear_stale_unknown_date(month) == month                                                                    # a month said stays a month
    plain = sale()
    assert clear_stale_unknown_date(plain) == plain


def test_the_commission_and_the_supplier_may_be_unknown_only_in_a_settled_sale_of_a_trip_that_already_happened():
    from staff_bot_v2.operation_data import closed_history
    today = date(2026, 9, 29)
    past = sale(departure_date=date(2026, 8, 28), return_date=date(2026, 8, 31), paid_in_full=True, commission=None, supplier_id=None, supplier_name=None, payment_due_date=None,
                unknown_fields=("commission", "supplier"))
    assert closed_history(past, today) and missing(past, today) == []
    assert missing(past) == [Field.SUPPLIER, Field.COMMISSION]                                   # without `today` nothing is excused
    assert Field.COMMISSION in missing(past.with_(paid_in_full=None), today)                      # not said to be paid
    assert Field.COMMISSION in missing(past.with_(departure_date=date(2026, 12, 20), return_date=date(2026, 12, 27)), today)   # a trip still to come
    assert missing(past.with_(unknown_fields=("supplier",)), today) == [Field.COMMISSION]        # only what was said not to be remembered


def test_with_pesos_only_the_currency_is_never_missing_and_without_it_it_still_is(monkeypatch):
    monkeypatch.delenv("PESOS_ONLY", raising=False)
    assert missing(sale(currency=None)) == [Field.CURRENCY]
    monkeypatch.setenv("PESOS_ONLY", "1")
    assert missing(sale(currency=None)) == []                                  # a sale with no currency said is in pesos
    assert ready_to_confirm(sale(currency=None))
