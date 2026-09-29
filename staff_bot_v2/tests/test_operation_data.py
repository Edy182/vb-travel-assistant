# -*- coding: utf-8 -*-
"""Tests for operation_data.py (rules REG-01, REG-02, REG-11). Pure."""
from datetime import date
from decimal import Decimal

import pytest

from staff_bot_v2.operation_data import (
    Field, Kind, OperationData, has_last_name, missing, problems, ready_to_confirm,
)

DEP, RET = date(2026, 12, 20), date(2026, 12, 27)


def quote(**kw):
    base = dict(kind=Kind.QUOTE, primary_passenger="Julián Rivas", destination="Japón", departure_date=DEP,
                return_date=RET, price=Decimal("48000"))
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
        Field.PRIMARY_PASSENGER, Field.DESTINATION, Field.DEPARTURE_DATE, Field.RETURN_DATE, Field.PRICE]


@pytest.mark.parametrize("field, value", [
    ("primary_passenger", None), ("primary_passenger", "  "), ("destination", None), ("destination", "   "),
    ("departure_date", None), ("return_date", None), ("price", None)])
def test_each_required_field_alone_makes_a_quote_not_ready(field, value):
    assert missing(quote(**{field: value})) == [Field(field)]


@pytest.mark.parametrize("name, ok", [
    ("Julián Rivas", True), ("Julián Rivas Carmona", True), ("María de los Ángeles Ruiz", True),
    ("Julián", False), ("J. R.", False), ("1234 5678", False), ("", False), (None, False), ("  Ana   Duarte ", True),
    ("Ana X", False)])
def test_a_primary_passenger_needs_a_first_and_a_last_name(name, ok):
    assert has_last_name(name) is ok
    assert (Field.PRIMARY_PASSENGER not in missing(quote(primary_passenger=name))) is ok


def test_a_quote_does_not_ask_for_what_only_a_sale_needs():
    assert missing(quote(currency=None, commission=None, supplier_id=None, payment_due_date=None)) == []


# --- REG-02: what a sale adds ---

def test_a_complete_sale_is_ready():
    assert ready_to_confirm(sale())


def test_a_sale_adds_currency_commission_supplier_and_due_date_in_that_order():
    assert missing(sale(currency=None, commission=None, supplier_id=None, payment_due_date=None)) == [
        Field.CURRENCY, Field.COMMISSION, Field.SUPPLIER, Field.PAYMENT_DUE_DATE]


def test_a_supplier_that_is_only_a_name_is_not_a_supplier():
    """It has to come from the directory (an id), never free text (document 12)."""
    assert missing(sale(supplier_id=None, supplier_name="Mayoreo Sol")) == [Field.SUPPLIER]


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
