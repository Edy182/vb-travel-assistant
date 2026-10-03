# -*- coding: utf-8 -*-
"""The suppliers subgraph (document 12, request 11): the reading's checks, the data layer and whole conversations with a fake model."""
from __future__ import annotations

import pytest

from staff_bot_v2.contracts import AnswersPending as AP
from staff_bot_v2.nodes.classify_request import ClassifyRequestOutput
from staff_bot_v2.nodes.interpret_supplier import ContactReading, SupplierReading, check_reading
from staff_bot_v2.nodes.supplier_tools import (NewContact, SupplierConflict, add_contacts, change_contact, create_supplier, delete_supplier, load_supplier, normalize_phone, rename_supplier,
                                               usage_count, valid_email)
from staff_bot_v2.tests.test_register_flow import conn, proposal_button  # noqa: F401
from staff_bot_v2.tests.test_turn import PDF, TWICE, link_secret, scene  # noqa: F401
from staff_bot_v2.tests.test_convert_quote import quote
from staff_bot_v2.tests._factories import make_salesperson, make_tenant


def reading(**kw) -> SupplierReading:
    base = dict(action="add", supplier_name=None, contacts=[], target=None, contact_name=None, field=None, new_value=None)
    return SupplierReading(**{**base, **kw})


def person(name=None, phone=None, email=None) -> ContactReading:
    return ContactReading(name=name, phone=phone, email=email)


def route11():
    return ClassifyRequestOutput(answers_pending=AP.NOT_APPLICABLE, requests=[11], special=None, operation_reference=None)


def answers():
    return ClassifyRequestOutput(answers_pending=AP.YES, requests=[], special=None, operation_reference=None)


def text_of(sent):
    return " / ".join(body.get("body", "") for _, body in sent)


def names(conn, tenant, *, deleted=False):
    with conn.cursor() as cur:
        cur.execute(f"SELECT name FROM suppliers WHERE tenant_id = %s AND deleted_at IS {'NOT NULL' if deleted else 'NULL'} ORDER BY name", (tenant,))
        return [r[0] for r in cur.fetchall()]


def contacts_of(conn, tenant, supplier_name):
    with conn.cursor() as cur:
        cur.execute("SELECT k.name, k.phone_e164, k.email FROM supplier_contacts k JOIN suppliers s ON s.id = k.supplier_id WHERE k.tenant_id = %s AND s.name = %s AND k.deleted_at IS NULL "
                    "ORDER BY k.id", (tenant, supplier_name))
        return cur.fetchall()


# ---- phones and emails ----

@pytest.mark.parametrize("raw, expected", [("55 1234 5678", "+525512345678"), ("(998) 123 4567", "+529981234567"), ("+52 55 1234 5678", "+525512345678"),
                                           ("+52 1 55 1234 5678", "+525512345678"), ("+1 305 555 0100", "+13055550100"), ("12345", None), ("", None), (None, None), ("abc", None)])
def test_phones_are_stored_in_e164_with_mexico_as_the_default_and_a_wrong_number_is_never_guessed(raw, expected):
    assert normalize_phone(raw) == expected


def test_an_email_needs_its_shape_and_is_lower_cased():
    assert valid_email("Pedro@Mayoreo.MX ") == "pedro@mayoreo.mx" and valid_email("pedro@") is None and valid_email("sin arroba") is None


# ---- check_reading: the model proposes, the code decides ----

def test_a_name_a_phone_or_an_email_that_is_not_in_the_message_is_thrown_away():
    said = "agrega a Mayoreo Sol, contacto Pedro 55 1234 5678"
    got = check_reading(reading(supplier_name="Mayoreo Sol", contacts=[person("Pedro", "55 1234 5678"), person("Ana", "55 9999 9999", "ana@mayoreo.mx")]), said)
    assert got.supplier_name == "Mayoreo Sol" and got.contacts[0].phone == "+525512345678" and got.contacts[0].problem is None
    assert got.contacts[1].name is None and got.contacts[1].problem == "name"        # Ana, her phone and her email are not in the message
    assert check_reading(reading(supplier_name="Viajes Inventados"), said).supplier_name is None


def test_a_contact_needs_a_name_and_a_phone_or_an_email():
    said = "a Mayoreo Sol agrégale a Pedro"
    assert check_reading(reading(supplier_name="Mayoreo Sol", contacts=[person("Pedro")]), said).contacts[0].problem == "method"
    bad = "a Mayoreo Sol agrégale a Pedro, 5555 1234"
    assert check_reading(reading(supplier_name="Mayoreo Sol", contacts=[person("Pedro", "5555 1234")]), bad).contacts[0].problem == "phone_invalid"
    mixed = check_reading(reading(supplier_name="Mayoreo Sol", contacts=[person("Pedro", "5555 1234", "pedro@mayoreo.mx")]), "a Mayoreo Sol agrégale a Pedro, 5555 1234, pedro@mayoreo.mx").contacts[0]
    assert mixed.problem is None and mixed.email == "pedro@mayoreo.mx" and mixed.dropped == "el teléfono"      # the good way is kept, the bad one is said


def test_a_new_value_is_checked_by_its_field():
    said = "el teléfono de Pedro de Mayoreo Sol es 55 9999 0000"
    got = check_reading(reading(action="change", supplier_name="Mayoreo Sol", target="contact", contact_name="Pedro", field="phone", new_value="55 9999 0000"), said)
    assert got.new_value == "+525599990000" and got.new_value_problem is None
    assert check_reading(reading(action="change", target="contact", field="phone", new_value="5555 1234"), "cambia el teléfono de Pedro a 5555 1234").new_value_problem == "phone_invalid"
    assert check_reading(reading(action="change", target="contact", field="phone", new_value=None), "cambia el teléfono de Pedro").new_value_problem == "missing"


def test_what_belongs_to_another_action_is_dropped():
    assert check_reading(reading(action="delete", supplier_name="Mayoreo Sol", contacts=[person("Pedro", "55 1234 5678")], field="phone", target="supplier"), "borra a Mayoreo Sol").contacts == ()
    assert check_reading(reading(action="add", supplier_name="Mayoreo Sol", target="contact", field="name", new_value="Sol Viajes"), "agrega a Mayoreo Sol").target is None


# ---- the data layer ----

def test_a_supplier_is_created_with_its_contacts_and_a_second_with_the_same_name_is_refused_by_the_database(conn):
    tenant = make_tenant(conn)
    me = make_salesperson(conn, tenant)
    saved = create_supplier(conn, tenant, me, "Mayoreo Sol", [NewContact("Pedro", "+525512345678")])
    assert saved.added == ["Pedro"] and names(conn, tenant) == ["Mayoreo Sol"]
    with pytest.raises(SupplierConflict):
        create_supplier(conn, tenant, me, "  mayoreo   SOL ", [])
    assert names(conn, tenant) == ["Mayoreo Sol"]


def test_a_supplier_can_have_no_contacts_and_the_same_phone_twice_is_said_not_duplicated(conn):
    tenant = make_tenant(conn)
    me = make_salesperson(conn, tenant)
    saved = create_supplier(conn, tenant, me, "Sol Viajes", [])
    assert saved.added == [] and contacts_of(conn, tenant, "Sol Viajes") == []
    first = add_contacts(conn, tenant, me, saved.supplier_id, [NewContact("Pedro", "+525512345678")])
    again = add_contacts(conn, tenant, me, saved.supplier_id, [NewContact("Pedro Ruiz", "+525512345678"), NewContact("Ana", None, "ana@sol.mx")])
    assert first.added == ["Pedro"] and again.skipped == ["Pedro Ruiz"] and again.added == ["Ana"]


def test_a_name_that_was_deleted_can_be_added_again(conn):
    tenant = make_tenant(conn)
    me = make_salesperson(conn, tenant)
    first = create_supplier(conn, tenant, me, "Mayoreo Sol", [])
    delete_supplier(conn, tenant, me, True, supplier_id=first.supplier_id)
    second = create_supplier(conn, tenant, me, "Mayoreo Sol", [])
    assert second.supplier_id != first.supplier_id and names(conn, tenant) == ["Mayoreo Sol"] and names(conn, tenant, deleted=True) == ["Mayoreo Sol"]


def test_renaming_to_another_active_suppliers_name_is_refused_and_the_old_name_stays_in_the_operations(conn):
    tenant = make_tenant(conn)
    me = make_salesperson(conn, tenant)
    a = create_supplier(conn, tenant, me, "Mayoreo Sol", [])
    create_supplier(conn, tenant, me, "Sol Viajes", [])
    with pytest.raises(SupplierConflict):
        rename_supplier(conn, tenant, me, a.supplier_id, "sol viajes")
    sale = quote(conn, tenant, me, "Norma", "Cancún", kind="sale")
    with conn.cursor() as cur:
        cur.execute("UPDATE operations SET supplier_id = %s, supplier_name = 'Mayoreo Sol' WHERE id = %s", (a.supplier_id, sale))
    conn.commit()
    assert rename_supplier(conn, tenant, me, a.supplier_id, "Mayoreo del Sol") == ("Mayoreo Sol", "Mayoreo del Sol")
    with conn.cursor() as cur:
        cur.execute("SELECT supplier_name FROM operations WHERE id = %s", (sale,))
        assert cur.fetchone()[0] == "Mayoreo Sol"                                                                  # decision 7: the registered sale keeps what it said


def test_changing_a_contact_writes_the_history_and_a_taken_phone_is_refused(conn):
    tenant = make_tenant(conn)
    me = make_salesperson(conn, tenant)
    s = create_supplier(conn, tenant, me, "Mayoreo Sol", [NewContact("Pedro", "+525512345678"), NewContact("Ana", "+525599990000")])
    pedro, ana = load_supplier(conn, tenant, s.supplier_id).contacts
    assert change_contact(conn, tenant, me, pedro.id, "phone", "+525511112222") == ("Pedro", "+525512345678", "+525511112222")
    with pytest.raises(SupplierConflict):
        change_contact(conn, tenant, me, ana.id, "phone", "+525511112222")
    with conn.cursor() as cur:
        cur.execute("SELECT action, before, after FROM history WHERE tenant_id = %s AND entity = 'contact' AND entity_id = %s AND action = 'contact_changed'", (tenant, pedro.id))
        assert cur.fetchall() == [("contact_changed", "+525512345678", "+525511112222")]


def test_deleting_marks_hides_the_contacts_counts_the_operations_and_compares_the_version(conn):
    tenant = make_tenant(conn)
    me = make_salesperson(conn, tenant)
    s = create_supplier(conn, tenant, me, "Mayoreo Sol", [NewContact("Pedro", "+525512345678")])
    sale = quote(conn, tenant, me, "Norma", "Cancún", kind="sale")
    with conn.cursor() as cur:
        cur.execute("UPDATE operations SET supplier_id = %s WHERE id = %s", (s.supplier_id, sale))
    conn.commit()
    assert usage_count(conn, tenant, supplier_id=s.supplier_id) == 1
    row = load_supplier(conn, tenant, s.supplier_id)
    with pytest.raises(SupplierConflict):
        delete_supplier(conn, tenant, me, False, supplier_id=s.supplier_id)                                      # not the owner
    with pytest.raises(SupplierConflict):
        delete_supplier(conn, tenant, me, True, supplier_id=s.supplier_id, version_read=row.version + 5)          # it changed meanwhile
    deleted = delete_supplier(conn, tenant, me, True, supplier_id=s.supplier_id, version_read=row.version)
    assert deleted.operations == 1 and load_supplier(conn, tenant, s.supplier_id) is None and names(conn, tenant) == []
    with conn.cursor() as cur:
        cur.execute("SELECT supplier_id FROM operations WHERE id = %s", (sale,))
        assert cur.fetchone()[0] == s.supplier_id                                                                  # the operation keeps its reference and its copy of the name


def test_a_tenant_never_sees_or_deletes_another_tenants_supplier(conn):
    a, b = make_tenant(conn), make_tenant(conn)
    me = make_salesperson(conn, a)
    other = create_supplier(conn, b, make_salesperson(conn, b), "Mayoreo Sol", [])
    assert load_supplier(conn, a, other.supplier_id) is None
    with pytest.raises(SupplierConflict):
        delete_supplier(conn, a, me, True, supplier_id=other.supplier_id)
    assert names(conn, b) == ["Mayoreo Sol"]


# ---- conversations ----

def test_a_new_supplier_with_a_contact_is_created_without_asking_for_confirmation(scene):
    scene.model.will(route11(), reading(supplier_name="Mayoreo Sol", contacts=[person("Pedro Ruiz", "55 1234 5678")]))
    said = text_of(scene.say("agrega a Mayoreo Sol, contacto Pedro Ruiz 55 1234 5678"))
    assert said == "Listo, agregué a Mayoreo Sol al directorio con Pedro Ruiz."
    assert names(scene.conn, scene.tenant) == ["Mayoreo Sol"] and contacts_of(scene.conn, scene.tenant, "Mayoreo Sol") == [("Pedro Ruiz", "+525512345678", None)]


def test_an_identical_name_says_it_exists_and_offers_the_contact_and_with_a_contact_it_adds_it(scene):
    create_supplier(scene.conn, scene.tenant, scene.person, "Mayoreo Sol", [])
    scene.model.will(route11(), reading(supplier_name="Mayoreo Sol"))
    assert "Mayoreo Sol ya está en el directorio. Si quieres agregarle un contacto" in text_of(scene.say("agrega a Mayoreo Sol"))
    scene.model.will(route11(), reading(supplier_name="mayoreo sol", contacts=[person("Ana", None, "ana@sol.mx")]))
    assert text_of(scene.say("agrega a mayoreo sol, contacto Ana ana@sol.mx")) == "Mayoreo Sol ya estaba en el directorio. Le agregué a Ana."
    assert names(scene.conn, scene.tenant) == ["Mayoreo Sol"] and contacts_of(scene.conn, scene.tenant, "Mayoreo Sol") == [("Ana", None, "ana@sol.mx")]


def test_a_similar_name_asks_whether_it_is_the_same_and_a_new_one_is_created_when_it_is_not(scene):
    create_supplier(scene.conn, scene.tenant, scene.person, "Mayoreo Sol", [])
    scene.model.will(route11(), reading(supplier_name="Mayoreo Soles"))
    asked = scene.say("agrega a Mayoreo Soles")
    assert "Ya hay proveedores parecidos a «Mayoreo Soles». ¿Es alguno de estos o es uno nuevo?" in text_of(asked)
    assert [b["label"] for b in asked[-1][1]["buttons"]] == ["Mayoreo Sol", "Es uno nuevo"]
    said = text_of(scene.say(button=next(b["id"] for b in asked[-1][1]["buttons"] if b["label"] == "Es uno nuevo")))
    assert said == "Listo, agregué a Mayoreo Soles al directorio." and names(scene.conn, scene.tenant) == ["Mayoreo Sol", "Mayoreo Soles"]


def test_a_similar_name_that_is_the_same_adds_the_contact_to_the_existing_one(scene):
    create_supplier(scene.conn, scene.tenant, scene.person, "Mayoreo Sol", [])
    scene.model.will(route11(), reading(supplier_name="Mayoreo Soles", contacts=[person("Pedro", "55 1234 5678")]))
    asked = scene.say("agrega a Mayoreo Soles, contacto Pedro 55 1234 5678")
    said = text_of(scene.say(button=next(b["id"] for b in asked[-1][1]["buttons"] if b["label"] == "Mayoreo Sol")))
    assert said == "Mayoreo Sol ya estaba en el directorio. Le agregué a Pedro." and names(scene.conn, scene.tenant) == ["Mayoreo Sol"]


def test_a_contact_with_no_phone_or_email_is_asked_for_and_the_answer_completes_it_in_the_same_path(scene):
    scene.model.will(route11(), reading(supplier_name="Mayoreo Sol", contacts=[person("Pedro")]))
    assert "Me falta el teléfono o el correo de Pedro." in text_of(scene.say("agrega a Mayoreo Sol, contacto Pedro"))
    assert names(scene.conn, scene.tenant) == []                                                                       # nothing written while it is incomplete
    scene.model.will(answers())                                                                                       # the router reads the reply; the PHONE is put in the slot by code
    said = text_of(scene.say("55 1234 5678"))
    assert said == "Listo, agregué a Mayoreo Sol al directorio con Pedro." and scene.model.calls == 3
    assert contacts_of(scene.conn, scene.tenant, "Mayoreo Sol") == [("Pedro", "+525512345678", None)]


def test_a_name_missing_is_asked_and_the_answer_is_the_name_of_the_supplier_with_the_contact_already_read(scene):
    scene.model.will(route11(), reading(contacts=[person("Pedro", "55 1234 5678")]))
    assert "¿Cómo se llama el proveedor?" in text_of(scene.say("agrega un proveedor con contacto Pedro 55 1234 5678"))
    scene.model.will(answers())
    assert text_of(scene.say("Sol Viajes")) == "Listo, agregué a Sol Viajes al directorio con Pedro."
    assert contacts_of(scene.conn, scene.tenant, "Sol Viajes") == [("Pedro", "+525512345678", None)]


def test_someone_who_is_not_the_owner_cannot_change_or_delete_and_is_told_before_anything_is_asked(scene):
    create_supplier(scene.conn, scene.tenant, scene.person, "Mayoreo Sol", [NewContact("Pedro", "+525512345678")])
    scene.model.will(route11(), reading(action="delete", supplier_name="Mayoreo Sol", target="supplier"))
    assert "Eso solo lo puede hacer el dueño de la franquicia." in text_of(scene.say("borra a Mayoreo Sol"))
    scene.model.will(route11(), reading(action="change", supplier_name="Mayoreo Sol"))
    assert "Eso solo lo puede hacer el dueño de la franquicia." in text_of(scene.say("cambia Mayoreo Sol"))
    assert names(scene.conn, scene.tenant) == ["Mayoreo Sol"]


def test_the_refusal_does_not_offer_to_notify_the_owner_because_nothing_can_do_it(scene):
    create_supplier(scene.conn, scene.tenant, scene.person, "Mayoreo Sol", [])
    scene.model.will(route11(), reading(action="delete", supplier_name="Mayoreo Sol", target="supplier"))
    assert "avise" not in text_of(scene.say("borra a Mayoreo Sol"))


def test_anyone_may_add(scene):
    scene.model.will(route11(), reading(supplier_name="Sol Viajes"))
    assert "Listo, agregué a Sol Viajes" in text_of(scene.say("agrega a Sol Viajes", role="salesperson"))


def test_the_owner_renames_a_supplier_and_it_is_reported(scene):
    create_supplier(scene.conn, scene.tenant, scene.person, "Mayoreo Sol", [])
    scene.model.will(route11(), reading(action="change", supplier_name="Mayoreo Sol", target="supplier", field="name", new_value="Sol Viajes"))
    said = text_of(scene.say("Mayoreo Sol ahora se llama Sol Viajes", role="owner"))
    assert said == "Hecho: el proveedor Mayoreo Sol ahora se llama Sol Viajes." and names(scene.conn, scene.tenant) == ["Sol Viajes"]


def test_the_owner_changes_a_phone_and_a_taken_name_is_refused_without_writing(scene):
    create_supplier(scene.conn, scene.tenant, scene.person, "Mayoreo Sol", [NewContact("Pedro", "+525512345678")])
    create_supplier(scene.conn, scene.tenant, scene.person, "Sol Viajes", [])
    scene.model.will(route11(), reading(action="change", supplier_name="Mayoreo Sol", target="contact", contact_name="Pedro", field="phone", new_value="55 9999 0000"))
    said = text_of(scene.say("el teléfono de Pedro de Mayoreo Sol es 55 9999 0000", role="owner"))
    assert said == "Hecho: en Mayoreo Sol, el teléfono de Pedro pasó de +525512345678 a +525599990000." and contacts_of(scene.conn, scene.tenant, "Mayoreo Sol")[0][1] == "+525599990000"
    scene.model.will(route11(), reading(action="change", supplier_name="Mayoreo Sol", target="supplier", field="name", new_value="Sol Viajes"))
    assert "ya hay otro proveedor con ese nombre" in text_of(scene.say("Mayoreo Sol ahora se llama Sol Viajes", role="owner"))
    assert names(scene.conn, scene.tenant) == ["Mayoreo Sol", "Sol Viajes"]


def test_a_change_with_several_contacts_asks_which_and_with_none_by_that_name_says_so(scene):
    create_supplier(scene.conn, scene.tenant, scene.person, "Mayoreo Sol", [NewContact("Pedro Ruiz", "+525512345678"), NewContact("Pedro Luna", "+525599990000")])
    scene.model.will(route11(), reading(action="change", supplier_name="Mayoreo Sol", target="contact", contact_name="Pedro", field="email", new_value="pedro@sol.mx"))
    asked = scene.say("el correo de Pedro de Mayoreo Sol es pedro@sol.mx", role="owner")
    assert "tiene varios contactos que podrían ser" in text_of(asked)
    said = text_of(scene.say(button=next(b["id"] for b in asked[-1][1]["buttons"] if b["label"] == "Pedro Luna"), role="owner"))
    assert "el correo de Pedro Luna pasó de sin dato a pedro@sol.mx" in said
    scene.model.will(route11(), reading(action="change", supplier_name="Mayoreo Sol", target="contact", contact_name="Marta", field="email", new_value="m@sol.mx"))
    assert "no tiene un contacto que se llame «Marta»" in text_of(scene.say("el correo de Marta de Mayoreo Sol es m@sol.mx", role="owner"))


def test_a_similar_name_is_never_taken_for_a_change_the_owner_chooses_or_says_none(scene):
    create_supplier(scene.conn, scene.tenant, scene.person, "Mayoreo Sol", [])
    scene.model.will(route11(), reading(action="change", supplier_name="Mayoreo Soles", target="supplier", field="name", new_value="Sol Viajes"))
    asked = scene.say("Mayoreo Soles ahora se llama Sol Viajes", role="owner")
    assert [b["label"] for b in asked[-1][1]["buttons"]] == ["Mayoreo Sol", "Ninguno"] and names(scene.conn, scene.tenant) == ["Mayoreo Sol"]
    said = text_of(scene.say(button=next(b["id"] for b in asked[-1][1]["buttons"] if b["label"] == "Ninguno"), role="owner"))
    assert "dime el nombre exacto" in said and names(scene.conn, scene.tenant) == ["Mayoreo Sol"]


def test_deleting_a_supplier_always_asks_and_says_how_many_operations_mention_it_and_the_sales_keep_the_name(scene):
    s = create_supplier(scene.conn, scene.tenant, scene.person, "Mayoreo Sol", [NewContact("Pedro", "+525512345678")])
    sale = quote(scene.conn, scene.tenant, scene.person, "Norma", "Cancún", kind="sale")
    with scene.conn.cursor() as cur:
        cur.execute("UPDATE operations SET supplier_id = %s, supplier_name = 'Mayoreo Sol' WHERE id = %s", (s.supplier_id, sale))
    scene.conn.commit()
    scene.model.will(route11(), reading(action="delete", supplier_name="Mayoreo Sol", target="supplier"))
    sent = scene.say("borra a Mayoreo Sol", role="owner")
    shown = text_of(sent)
    assert "borrar un proveedor del directorio" in shown and "Su contacto deja de aparecer" in shown and "1 operación lo mencionan y conservan su nombre" in shown
    assert names(scene.conn, scene.tenant) == ["Mayoreo Sol"]                                                          # nothing is written until the person confirms
    done = text_of(scene.say(button=proposal_button(sent, "ok"), role="owner"))
    assert done == "Borré a Mayoreo Sol del directorio. 1 operación lo mencionan y conservan su nombre." and names(scene.conn, scene.tenant) == []
    assert scene.rows("SELECT supplier_name FROM operations WHERE tenant_id = %s") == [("Mayoreo Sol",)]


def test_deleting_one_contact_leaves_the_supplier_and_the_other_contacts(scene):
    create_supplier(scene.conn, scene.tenant, scene.person, "Mayoreo Sol", [NewContact("Pedro Ruiz", "+525512345678"), NewContact("Ana Díaz", "+525599990000")])
    scene.model.will(route11(), reading(action="delete", supplier_name="Mayoreo Sol", target="contact", contact_name="Pedro"))
    sent = scene.say("quita a Pedro de Mayoreo Sol", role="owner")
    assert "quitar a una persona de contacto del directorio" in text_of(sent) and "Pedro Ruiz, de Mayoreo Sol" in text_of(sent)
    assert "Quité a Pedro Ruiz de Mayoreo Sol." in text_of(scene.say(button=proposal_button(sent, "ok"), role="owner"))
    assert names(scene.conn, scene.tenant) == ["Mayoreo Sol"] and [c[0] for c in contacts_of(scene.conn, scene.tenant, "Mayoreo Sol")] == ["Ana Díaz"]


def test_discarding_or_correcting_a_delete_writes_nothing(scene):
    create_supplier(scene.conn, scene.tenant, scene.person, "Mayoreo Sol", [])
    scene.model.will(route11(), reading(action="delete", supplier_name="Mayoreo Sol", target="supplier"))
    sent = scene.say("borra a Mayoreo Sol", role="owner")
    assert "Va, no lo borro" in text_of(scene.say(button=proposal_button(sent, "fix"), role="owner")) and names(scene.conn, scene.tenant) == ["Mayoreo Sol"]
    scene.model.will(route11(), reading(action="delete", supplier_name="Mayoreo Sol", target="supplier"))
    sent = scene.say("borra a Mayoreo Sol", role="owner")
    scene.say(button=proposal_button(sent, "no"), role="owner")
    assert names(scene.conn, scene.tenant) == ["Mayoreo Sol"]


def test_a_delete_with_no_target_asks_and_the_answer_keeps_the_delete_path(scene):
    create_supplier(scene.conn, scene.tenant, scene.person, "Mayoreo Sol", [NewContact("Pedro", "+525512345678")])
    scene.model.will(route11(), reading(action="delete", supplier_name="Mayoreo Sol"))
    asked = scene.say("borra lo de Mayoreo Sol", role="owner")
    assert "¿Qué borro?" in text_of(asked) and [b["label"] for b in asked[-1][1]["buttons"]] == ["Todo el proveedor", "Una persona"]     # a choice between alternatives: buttons
    sent = scene.say("todo el proveedor", role="owner")                                                        # typed: it matches the button, and no model reads it (not even the router)
    assert "borrar un proveedor del directorio" in text_of(sent) and scene.model.calls == 2


def test_a_confirmation_after_the_supplier_changed_is_refused_and_nothing_is_deleted(scene):
    s = create_supplier(scene.conn, scene.tenant, scene.person, "Mayoreo Sol", [])
    scene.model.will(route11(), reading(action="delete", supplier_name="Mayoreo Sol", target="supplier"))
    sent = scene.say("borra a Mayoreo Sol", role="owner")
    rename_supplier(scene.conn, scene.tenant, scene.person, s.supplier_id, "Mayoreo del Sol")                        # somebody renamed it in the meantime: the version moved
    assert "cambió mientras confirmabas" in text_of(scene.say(button=proposal_button(sent, "ok"), role="owner")) and names(scene.conn, scene.tenant) == ["Mayoreo del Sol"]


def test_a_message_that_is_not_about_the_directory_says_what_can_be_done(scene):
    scene.model.will(route11(), reading(action="unclear"))
    assert "Puedo agregar un proveedor o un contacto" in text_of(scene.say("qué proveedores tengo"))


def test_a_delete_with_no_supplier_named_asks_which_one_at_a_time_and_the_answer_keeps_the_path(scene):
    create_supplier(scene.conn, scene.tenant, scene.person, "Hoteldo", [])
    create_supplier(scene.conn, scene.tenant, scene.person, "Travel Inn", [])
    scene.model.will(route11(), reading(action="delete"))
    assert "Si son varios, los hago de uno en uno" in text_of(scene.say("borra los 2 proveedores", role="owner"))
    scene.model.will(answers())                                                                  # the router reads the reply; the NAME is not read by a model
    sent = scene.say("Hoteldo", role="owner")
    assert "borrar un proveedor del directorio" in text_of(sent) and "• Hoteldo" in text_of(sent) and scene.model.calls == 3
    assert names(scene.conn, scene.tenant) == ["Hoteldo", "Travel Inn"]


def test_a_supplier_with_no_contacts_is_deleted_without_asking_whether_it_is_the_supplier_or_a_person(scene):
    create_supplier(scene.conn, scene.tenant, scene.person, "Mayoreo Sol", [])
    scene.model.will(route11(), reading(action="delete", supplier_name="Mayoreo Sol"))
    assert "borrar un proveedor del directorio" in text_of(scene.say("borra a Mayoreo Sol", role="owner"))


def test_the_not_understood_message_reads_after_its_prefix(scene):
    scene.model.will(route11(), reading(action="unclear"))
    assert text_of(scene.say("qué proveedores tengo")).startswith("No lo hice: no entendí qué hacer con el directorio. Puedo agregar")


def test_a_model_that_fails_twice_is_never_guessed(scene):
    from staff_bot_v2.tests.test_turn import TWICE as BAD
    scene.model.will(route11(), *BAD)
    assert "No estoy seguro de lo que necesitas" in text_of(scene.say("borra a Mayoreo Sol", role="owner"))


# ---- every question is a slot or a choice: no answer is joined to the first message and read again (2026-10-02) ----

def test_changing_a_supplier_with_no_target_asks_with_buttons_and_the_new_name_is_taken_as_typed(scene):
    create_supplier(scene.conn, scene.tenant, scene.person, "Mayoreo Sol", [NewContact("Pedro", "+525512345678")])
    scene.model.will(route11(), reading(action="change", supplier_name="Mayoreo Sol"))
    asked = scene.say("cambia lo de Mayoreo Sol", role="owner")
    assert "Cambio en Mayoreo Sol. ¿Qué cambio?" in text_of(asked) and [b["label"] for b in asked[-1][1]["buttons"]] == ["Su nombre", "Un contacto"]
    name = scene.say(button=next(b["id"] for b in asked[-1][1]["buttons"] if b["label"] == "Su nombre"), role="owner")
    assert "¿Cuál es el nombre nuevo?" in text_of(name)
    scene.model.will(answers())
    assert text_of(scene.say("Sol Viajes", role="owner")) == "Hecho: el proveedor Mayoreo Sol ahora se llama Sol Viajes." and scene.model.calls == 3 and names(scene.conn, scene.tenant) == ["Sol Viajes"]


def test_changing_a_contact_names_the_field_with_buttons_then_asks_the_value_and_a_bad_phone_is_asked_again(scene):
    create_supplier(scene.conn, scene.tenant, scene.person, "Mayoreo Sol", [NewContact("Pedro", "+525512345678")])
    scene.model.will(route11(), reading(action="change", supplier_name="Mayoreo Sol", target="contact", contact_name="Pedro"))
    asked = scene.say("cambia a Pedro de Mayoreo Sol", role="owner")
    assert [b["label"] for b in asked[-1][1]["buttons"]] == ["Su nombre", "Su teléfono", "Su correo"]
    value = scene.say(button=next(b["id"] for b in asked[-1][1]["buttons"] if b["label"] == "Su teléfono"), role="owner")
    assert "¿Cuál es el teléfono nuevo de Pedro?" in text_of(value)
    scene.model.will(answers())
    assert "Ese teléfono no parece válido" in text_of(scene.say("5555 1234", role="owner"))                       # code says no to it, and nothing was written
    assert contacts_of(scene.conn, scene.tenant, "Mayoreo Sol")[0][1] == "+525512345678"
    scene.model.will(answers())
    assert "pasó de +525512345678 a +525599990000" in text_of(scene.say("55 9999 0000", role="owner")) and scene.model.calls == 4


def test_the_email_of_a_contact_is_asked_and_typing_the_field_name_matches_its_button(scene):
    create_supplier(scene.conn, scene.tenant, scene.person, "Mayoreo Sol", [NewContact("Pedro", "+525512345678")])
    scene.model.will(route11(), reading(action="change", supplier_name="Mayoreo Sol", target="contact", contact_name="Pedro"))
    scene.say("cambia a Pedro de Mayoreo Sol", role="owner")
    assert "¿Cuál es el correo nuevo de Pedro?" in text_of(scene.say("su correo", role="owner"))               # typed: it matches the button, no model at all
    scene.model.will(answers())
    assert "el correo de Pedro pasó de sin dato a pedro@sol.mx" in text_of(scene.say("pedro@sol.mx", role="owner"))


def test_a_contact_that_lacks_a_phone_takes_the_answer_as_a_phone_or_an_email_and_a_bad_one_is_asked_again(scene):
    scene.model.will(route11(), reading(supplier_name="Mayoreo Sol", contacts=[person("Pedro")]))
    scene.say("agrega a Mayoreo Sol, contacto Pedro")
    scene.model.will(answers())
    assert "no parece válido" in text_of(scene.say("12345678"))
    assert names(scene.conn, scene.tenant) == []
    scene.model.will(answers())
    assert text_of(scene.say("pedro@sol.mx")) == "Listo, agregué a Mayoreo Sol al directorio con Pedro." and contacts_of(scene.conn, scene.tenant, "Mayoreo Sol") == [("Pedro", None, "pedro@sol.mx")]


def test_a_contact_that_lacks_a_name_takes_the_answer_as_the_name_and_keeps_the_phone(scene):
    scene.model.will(route11(), reading(supplier_name="Mayoreo Sol", contacts=[person(None, "55 1234 5678")]))
    assert "Me falta el nombre de la persona de contacto." in text_of(scene.say("agrega a Mayoreo Sol, contacto 55 1234 5678"))
    scene.model.will(answers())
    assert text_of(scene.say("Pedro Ruiz")) == "Listo, agregué a Mayoreo Sol al directorio con Pedro Ruiz." and contacts_of(scene.conn, scene.tenant, "Mayoreo Sol") == [("Pedro Ruiz", "+525512345678", None)]


def test_a_question_stored_before_the_slots_existed_is_asked_again_not_continued(scene):
    from staff_bot_v2.nodes import ask_for_data as afd
    from staff_bot_v2.nodes.ask_for_data import QuestionKind
    afd.open_question(scene.conn, scene.tenant, scene.person, QuestionKind.SUPPLIER_DATA,
                      {"flow": "suppliers", "purpose": "data", "path": "add", "text": "agrega a Sol", "lead": "Contacto.", "ask": "Me falta el teléfono.", "supplier_id": None, "asks": None, "intent": None}, [])
    scene.model.will(answers())
    assert "esa pregunta ya no está vigente" in text_of(scene.say("55 1234 5678"))

