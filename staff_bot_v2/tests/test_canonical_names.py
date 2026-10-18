# -*- coding: utf-8 -*-
"""Names are written as names, and a supplier is the directory entry it IS (Edgar, 2026-10-17): people type «julian rivas» and «hoteldo», and the directory already had «Hotel Do».

- `proper_name`: a name with no capital letter at all gets its initials (particles stay low); a name that already has one is respected. Deterministic, no model.
- `compact_key`/`directory_entry`: «HotelDO», «Hotel Do», «hotel-do» and «Hotel D.O.» are the same supplier, in every flow that writes one (register, change, the directory itself).
- What an operation keeps as its supplier text is the directory's name, not what was typed, so the panel groups them.
"""
import os
from datetime import date
from decimal import Decimal

import pytest

from staff_bot_v2.nodes import change_tools, supplier_tools
from staff_bot_v2.nodes.resolve_supplier import Outcome, compact_key, directory_entry, resolve_supplier
from staff_bot_v2.nodes.write_operation import find_or_create_client, find_or_create_supplier, write_operation
from staff_bot_v2.operation_data import Kind, OperationData, proper_name
from staff_bot_v2.tests._factories import make_salesperson, make_tenant

DSN = os.environ.get("STAFF_BOT_DEV_DATABASE_URL")
TODAY = date(2026, 10, 17)


@pytest.mark.parametrize("typed, written", [
    ("julian rivas", "Julian Rivas"), ("maria de la luz", "Maria de la Luz"), ("  ana   perez  ", "Ana Perez"), ("josé  luis y maría", "José Luis y María"),
    ("juan-carlos o'brien", "Juan-Carlos O'Brien"), ("Abril osiris Vázquez Bustos", "Abril Osiris Vázquez Bustos"), ("ana Perez", "Ana Perez"), ("Juan-carlos O'brien", "Juan-Carlos O'Brien"), ("de la cruz", "De la Cruz"), ("j. perez", "J. Perez"), ("hotel do", "Hotel Do"), ("megatravel", "Megatravel"),
])
def test_a_word_that_starts_in_lower_case_gets_its_initial_and_the_particles_stay_low(typed, written):
    assert proper_name(typed) == written


@pytest.mark.parametrize("typed", ["McDonald", "Julián Rivas", "DuArte", "JULIAN RIVAS", "HotelDO", "Mayoreo Sol", "Ana de la Cruz"])
def test_a_word_that_already_has_a_capital_is_respected(typed):
    assert proper_name(typed) == typed


def test_nothing_is_nothing():
    assert proper_name(None) is None and proper_name("   ") is None and proper_name("") is None


@pytest.mark.parametrize("variant", ["HotelDO", "Hotel Do", "hotel do", "hotel-do", "Hotel D.O.", "  HOTEL   DO ", "hoteldo", "Hótel Do"])
def test_the_variations_of_a_supplier_share_one_compact_key(variant):
    assert compact_key(variant) == "hoteldo"


@pytest.mark.parametrize("different", ["Hotel Do Mexico", "Hotelbeds", "Do Hotel"])
def test_a_different_supplier_has_a_different_key(different):
    assert compact_key(different) != "hoteldo"


@pytest.fixture(scope="module")
def conn():
    if not DSN:
        pytest.skip("STAFF_BOT_DEV_DATABASE_URL not configured")
    from staff_bot_v2.dev import prepare_test_database
    return prepare_test_database(DSN)


@pytest.fixture()
def scene(conn):
    tenant = make_tenant(conn)
    person = make_salesperson(conn, tenant)
    with conn.cursor() as cur:
        cur.execute("INSERT INTO suppliers (tenant_id, name, normalized_name) VALUES (%s, 'Hotel Do', 'hotel do') RETURNING id", (tenant,))
        entry = cur.fetchone()[0]
    conn.commit()
    return tenant, person, entry


def _one(conn, sql, params=()):
    with conn.cursor() as cur:
        cur.execute(sql, params)
        return cur.fetchone()


@pytest.mark.parametrize("variant", ["HotelDO", "hoteldo", "hotel-do", "Hotel D.O."])
def test_a_variation_is_the_same_entry_in_the_lookup_and_in_the_resolver(conn, scene, variant):
    tenant, _, entry = scene
    with conn.cursor() as cur:
        assert directory_entry(cur, tenant, variant) == (entry, "Hotel Do")
    match = resolve_supplier(conn, tenant, variant)
    assert match.outcome == Outcome.EXACT and match.chosen.id == entry          # exact, no doubt: it is not «one similar»


def test_another_franchise_s_entry_is_not_found(conn, scene):
    other = make_tenant(conn)
    with conn.cursor() as cur:
        assert directory_entry(cur, other, "HotelDO") is None


def test_a_sale_of_a_variation_is_filed_under_the_existing_entry_and_keeps_its_name(conn, scene):
    tenant, person, entry = scene
    data = OperationData(kind=Kind.SALE, primary_passenger="Marisol Ruiz", destination="Cancún", departure_date=date(2026, 12, 20), return_date=date(2026, 12, 27), price=Decimal("30000"), currency="MXN",
                         commission=Decimal("3000"), commission_currency="MXN", supplier_name="HotelDO", payment_due_date=date(2026, 11, 30), adults=2)
    written = write_operation(conn, tenant, person, data, today=TODAY)
    assert _one(conn, "SELECT supplier_id, supplier_name FROM operations WHERE id = %s", (written.operation_id,)) == (entry, "Hotel Do")
    assert _one(conn, "SELECT count(*) FROM suppliers WHERE tenant_id = %s", (tenant,)) == (1,)          # no second «HotelDO» in the directory


def test_a_quote_of_a_variation_is_linked_and_keeps_the_directory_name(conn, scene):
    tenant, person, entry = scene
    data = OperationData(kind=Kind.QUOTE, primary_passenger="Julián Rivas", destination="Japón", departure_date=date(2026, 12, 20), return_date=date(2026, 12, 27), price=Decimal("48000"), commission=Decimal("3000"), adults=2, supplier_name="hoteldo")
    written = write_operation(conn, tenant, person, data, today=TODAY)
    assert _one(conn, "SELECT supplier_id, supplier_name FROM operations WHERE id = %s", (written.operation_id,)) == (entry, "Hotel Do")


def test_a_quote_with_a_supplier_that_is_not_in_the_directory_stays_text_but_written_as_a_name(conn, scene):
    tenant, person, _ = scene
    data = OperationData(kind=Kind.QUOTE, primary_passenger="Julián Rivas", destination="Japón", departure_date=date(2026, 12, 20), return_date=date(2026, 12, 27), price=Decimal("48000"), commission=Decimal("3000"), adults=2, supplier_name="mayoreo del sol")
    written = write_operation(conn, tenant, person, data, today=TODAY)
    assert _one(conn, "SELECT supplier_id, supplier_name FROM operations WHERE id = %s", (written.operation_id,)) == (None, "Mayoreo del Sol")


def test_a_new_supplier_of_a_sale_is_born_written_as_a_name(conn, scene):
    tenant, person, _ = scene
    with conn.cursor() as cur:
        new = find_or_create_supplier(cur, tenant, person, "mayoreo del sol", None)
        cur.execute("SELECT name FROM suppliers WHERE id = %s", (new,))
        assert cur.fetchone() == ("Mayoreo del Sol",)
    conn.commit()


def test_a_client_typed_in_lower_case_is_created_written_as_a_name_and_found_again_whatever_the_case(conn, scene):
    tenant, _, _ = scene
    with conn.cursor() as cur:
        first, created = find_or_create_client(cur, tenant, "valerie bala cano", None)
        cur.execute("SELECT name FROM clients WHERE id = %s", (first,))
        assert created and cur.fetchone() == ("Valerie Bala Cano",)
        again, created_again = find_or_create_client(cur, tenant, "VALERIE BALA CANO", None)
    conn.commit()
    assert again == first and not created_again


def test_the_directory_refuses_a_supplier_that_is_a_variation_of_one_it_has(conn, scene):
    tenant, person, _ = scene
    with pytest.raises(supplier_tools.SupplierConflict):
        supplier_tools.create_supplier(conn, tenant, person, "hotel-do", [])


def test_the_directory_writes_a_new_supplier_and_its_contact_as_names(conn, scene):
    tenant, person, _ = scene
    saved = supplier_tools.create_supplier(conn, tenant, person, "mayoreo sol", [supplier_tools.NewContact(name="pedro luna", phone=None, email="pedro@mayoreo.example")])
    assert saved.supplier == "Mayoreo Sol" and saved.added == ["Pedro Luna"]
    assert _one(conn, "SELECT name FROM supplier_contacts WHERE supplier_id = %s", (saved.supplier_id,)) == ("Pedro Luna",)


def test_a_rename_that_collides_with_another_entry_by_its_compact_key_is_refused_but_the_case_of_its_own_name_is_not(conn, scene):
    tenant, person, entry = scene
    other = supplier_tools.create_supplier(conn, tenant, person, "Mayoreo Sol", [])
    with pytest.raises(supplier_tools.SupplierConflict):
        supplier_tools.rename_supplier(conn, tenant, person, other.supplier_id, "hotel d.o.")
    assert supplier_tools.rename_supplier(conn, tenant, person, entry, "HOTEL do") == ("Hotel Do", "HOTEL Do")


@pytest.mark.parametrize("key, raw, parsed", [("client", "valerie bala", "Valerie Bala"), ("supplier", "hoteldo", "Hoteldo"), ("supplier", "HotelDO", "HotelDO")])
def test_a_changed_name_or_supplier_is_parsed_as_a_name(key, raw, parsed):
    field = next((k for k, spec in change_tools.FIELDS.items() if spec.kind == ("name" if key == "client" else "supplier")), None)
    assert field is not None and change_tools.parse_value(field, raw) == parsed
