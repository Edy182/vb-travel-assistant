# -*- coding: utf-8 -*-
"""Tests for summaries.py. Pure. The summary is what a person reads before anything is written, so it is tested as text."""
from datetime import date
from decimal import Decimal

import pytest

from staff_bot_v2.contracts import ButtonsMessage
from staff_bot_v2.operation_data import Kind, OperationData
from staff_bot_v2.summaries import MAX_SUMMARY_CHARS, format_date, format_money, operation_summary

TODAY = date(2026, 9, 29)
QUOTE = OperationData(kind=Kind.QUOTE, primary_passenger="Julián Rivas", destination="Japón", departure_date=date(2026, 12, 20),
                      return_date=date(2026, 12, 27), price=Decimal("48000"), supplier_id=3, supplier_name="Mayoreo Sol")


def test_a_quote_summary_lists_what_was_understood_and_asks_once():
    text = operation_summary(QUOTE, today=TODAY)
    assert text.splitlines() == [
        "Esto entendí de la cotización:", "• Cliente: Julián Rivas", "• Destino: Japón", "• Salida: 20 dic 2026",
        "• Regreso: 27 dic 2026", "• Precio: $48,000 MXN", "• Proveedor: Mayoreo Sol", "• Fecha: 29 sep 2026", "¿La registro así?"]


def test_a_sale_summary_adds_commission_and_the_payment_deadline_in_its_own_currency():
    sale = QUOTE.with_(kind=Kind.SALE, currency="USD", price=Decimal("2500.50"), commission=Decimal("250"),
                       payment_due_date=date(2026, 11, 30), operation_date=date(2026, 9, 25))
    text = operation_summary(sale, today=TODAY)
    assert text.startswith("Esto entendí de la venta:")
    assert "• Precio: $2,500.50 USD" in text and "• Comisión: $250 USD" in text and "• Pago límite: 30 nov 2026" in text
    assert "• Fecha: 25 sep 2026" in text


def test_the_travellers_and_hotel_appear_only_when_given_and_the_notes_never():
    text = operation_summary(QUOTE.with_(adults=2, children=1, children_ages=(7,), hotel="Sakura", hotel_category="5 estrellas",
                                         notes="vista al mar"), today=TODAY)
    assert "• Viajan: 2 adultos, 1 menor (7 años)" in text and "• Hotel: Sakura 5 estrellas" in text
    assert "Notas" not in text and "vista al mar" not in text   # Edgar, 2026-10-05: the notes are not in the summary
    bare = operation_summary(QUOTE, today=TODAY)
    assert "Viajan" not in bare and "Hotel" not in bare and "Notas" not in bare


@pytest.mark.parametrize("adults, children, expected", [(1, 0, "1 adulto"), (2, 0, "2 adultos"), (0, 1, "1 menor"), (0, 3, "3 menores")])
def test_singular_and_plural_of_the_travellers(adults, children, expected):
    assert f"• Viajan: {expected}" in operation_summary(QUOTE.with_(adults=adults, children=children), today=TODAY).splitlines()


def test_a_repeat_is_warned_once_with_its_folio_and_kind():
    text = operation_summary(QUOTE, today=TODAY, repeat={"client": "Julián Rivas", "destination": "Japón", "folio_number": 3, "kind": "sale"})
    assert "Ojo: ya hay una venta de Julián Rivas a Japón con esa salida (referencia 3)." in text
    assert text.endswith("¿La registro así?") and text.count("Ojo") == 1
    assert "Ojo" not in operation_summary(QUOTE, today=TODAY)


@pytest.mark.parametrize("amount, currency, expected", [
    (Decimal("48000"), "MXN", "$48,000 MXN"), (Decimal("48000.00"), "MXN", "$48,000 MXN"), (Decimal("1234567.5"), "USD", "$1,234,567.50 USD"),
    (Decimal("0.10"), None, "$0.10 MXN"), (Decimal("999.99"), "EUR", "$999.99 EUR")])
def test_money_is_formatted_by_code(amount, currency, expected):
    assert format_money(amount, currency) == expected


def test_every_month_is_named_in_spanish():
    assert [format_date(date(2026, m, 1)).split()[1] for m in range(1, 13)] == [
        "ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"]


def test_the_summary_always_fits_a_message_with_buttons_however_absurd_the_inputs():
    huge = "Nombre " * 500
    full = QUOTE.with_(kind=Kind.SALE, currency="USD", commission=Decimal("1"), payment_due_date=date(2026, 11, 30),
                       primary_passenger=huge, destination=huge, supplier_name=huge, hotel=huge, hotel_category=huge, notes=huge,
                       adults=2, children=2, children_ages=(3, 5))
    text = operation_summary(full, today=TODAY, repeat={"client": huge, "destination": huge, "folio_number": 12345, "kind": "sale"})
    assert len(text) <= MAX_SUMMARY_CHARS
    ButtonsMessage(body=text, buttons=[{"id": "c:1:ok", "label": "Confirmar"}])  # the real limit: would raise if it did not fit


def test_line_breaks_and_extra_spaces_inside_a_value_cannot_forge_a_line_of_the_summary():
    text = operation_summary(QUOTE.with_(hotel="hola\n• Precio: $1 MXN\n\n  ya"), today=TODAY)
    assert [line for line in text.splitlines() if line.startswith("• Precio:")] == ["• Precio: $48,000 MXN"]  # no forged line
    assert "• Hotel: hola • Precio: $1 MXN ya" in text.splitlines()  # it stays inside its own line


# --- doubts (REG-10) ---

def test_a_doubtful_field_is_marked_in_its_row_and_the_person_is_told_to_check():
    text = operation_summary(QUOTE, today=TODAY, doubts={"price": "the model was unsure"})
    lines = text.splitlines()
    assert "• Precio: $48,000 MXN (con duda)" in lines and "Revisa lo marcado con duda." in lines
    assert lines[-1] == "¿La registro así?" and "• Cliente: Julián Rivas" in lines   # the others are not marked


def test_a_doubt_about_a_field_that_travels_in_a_shared_row_marks_that_row():
    text = operation_summary(QUOTE.with_(adults=2, children=1, children_ages=(7,)), today=TODAY, doubts={"children_ages": "x"})
    assert "• Viajan: 2 adultos, 1 menor (7 años) (con duda)" in text.splitlines()


def test_no_doubts_means_no_marks_and_no_review_line():
    text = operation_summary(QUOTE, today=TODAY, doubts={})
    assert "duda" not in text and "Revisa" not in text


def test_a_doubt_about_something_the_summary_does_not_show_marks_nothing():
    assert "duda" not in operation_summary(QUOTE, today=TODAY, doubts={"booking_number": "x"})


def test_every_row_doubtful_at_once_still_fits_a_message_with_buttons():
    huge = "Nombre " * 500
    full = QUOTE.with_(kind=Kind.SALE, currency="USD", commission=Decimal("1"), payment_due_date=date(2026, 11, 30), primary_passenger=huge, destination=huge,
                       supplier_name=huge, hotel=huge, hotel_category=huge, notes=huge, adults=2, children=2, children_ages=(3, 5))
    every = {key: "x" for keys in __import__("staff_bot_v2.summaries", fromlist=["DOUBT_KEYS"]).DOUBT_KEYS.values() for key in keys}
    text = operation_summary(full, today=TODAY, doubts=every, repeat={"client": huge, "destination": huge, "folio_number": 12345, "kind": "sale"})
    assert len(text) <= MAX_SUMMARY_CHARS and text.count("(con duda)") >= 9


def test_a_summary_that_would_not_fit_is_a_visible_error_never_a_silently_cut_message(monkeypatch):
    """The caps make it impossible; if someone raises them, the failure must be loud (a cut summary could hide the price)."""
    from staff_bot_v2 import summaries
    monkeypatch.setattr(summaries, "CAPS", {"name": 9000, "place": 9000, "notes": 9000})
    with pytest.raises(ValueError, match="limit is"):
        operation_summary(QUOTE.with_(hotel="x" * 5000), today=TODAY)


def test_a_sale_dated_by_its_month_is_shown_as_a_month_and_never_as_the_first_of_it():
    sale = QUOTE.with_(kind=Kind.SALE, currency="MXN", commission=Decimal("250"), payment_due_date=date(2026, 11, 30), operation_date=date(2026, 8, 1), operation_date_precision="month")
    text = operation_summary(sale, today=TODAY)
    assert "• Fecha: ago 2026 (solo el mes)" in text and "1 ago" not in text


def test_a_sale_said_to_be_paid_says_only_liquidado_in_the_summary():
    sale = QUOTE.with_(kind=Kind.SALE, currency="MXN", commission=Decimal("250"), paid_in_full=True)
    text = operation_summary(sale, today=TODAY)
    assert "• Pago: Liquidado ($48,000 MXN)" in text.splitlines() and "propongo" not in text


# ---- the age of the quote at the moment of selling it (2026-10-21: quotes have no validity date, the price can change at any moment) ----

def sale_from_quote(quote_date):
    data = OperationData(kind=Kind.SALE, primary_passenger="Norma Beltrán Ríos", destination="Los Cabos", departure_date=date(2026, 12, 20), return_date=date(2026, 12, 27), price=Decimal("50000"), currency="MXN",
                         commission=Decimal("3000"), commission_currency="MXN", supplier_name="Mayoreo Sol", payment_due_date=date(2026, 11, 20), adults=2, operation_date=date(2026, 10, 21))
    return operation_summary(data, today=date(2026, 10, 21), conversion={"folio_number": 9, "quoted_price": None, "closing": [], "staying": [], "quote_date": quote_date})


@pytest.mark.parametrize("quote_date, said", [("2026-10-18", "Cotizada hace 3 días: confirma con el proveedor que el precio sigue igual."), ("2026-10-20", "Cotizada hace 1 día: confirma con el proveedor que el precio sigue igual.")])
def test_converting_a_quote_made_a_day_or_more_ago_says_how_old_it_is(quote_date, said):
    text = sale_from_quote(quote_date)
    assert said in text and text.rstrip().endswith("¿La convierto así?")                              # the warning comes before the question


@pytest.mark.parametrize("quote_date", ["2026-10-21", None])
def test_a_quote_made_today_or_with_no_date_gets_no_age_line(quote_date):
    assert "Cotizada hace" not in sale_from_quote(quote_date)
