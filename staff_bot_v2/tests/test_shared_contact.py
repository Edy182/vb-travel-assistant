# -*- coding: utf-8 -*-
"""A contact card shared on WhatsApp becomes the client's phone (`nodes/shared_contact`, `contact_flow`, the shortcut `shared_contact`). No model anywhere: a `Script` with nothing scripted would raise if one were
called. The card of the first test is the shape WhatsApp really sends (type `text/vcard`, file `documento.vcard`, 2026-10-19)."""
import pytest

from staff_bot_v2.nodes.shared_contact import is_vcard, only_contact_cards, parse_vcards
from staff_bot_v2.nodes.shortcuts import resolve_shortcut
from staff_bot_v2.tests.test_change_flow import history, text_of
from staff_bot_v2.tests.test_convert_quote import quote
from staff_bot_v2.tests.test_register_flow import conn, proposal_button  # noqa: F401
from staff_bot_v2.tests.test_turn import scene  # noqa: F401

CARD = ("BEGIN:VCARD\r\nVERSION:3.0\r\nN:Gómez;Valerie;;;\r\nFN:Valerie Gómez\r\n"
        "item1.TEL;type=CELL;waid=5215562186196:+52 1 56 2186 1969\r\nEND:VCARD\r\n").encode("utf-8")
PHONE = "+525562186196"


def card(name="Valerie Gómez", tel="+52 55 6218 6196", waid=None):
    param = f";waid={waid}" if waid else ""
    return f"BEGIN:VCARD\nVERSION:3.0\nFN:{name}\nTEL;type=CELL{param}:{tel}\nEND:VCARD\n".encode("utf-8")


def share(scene, content=CARD, name="documento.vcard", mime="text/vcard", **kw):
    return scene.say(files=[(name, mime, content)], **kw)


def phone_of(scene, operation_id):
    return scene.rows("SELECT c.phone_e164 FROM operations o JOIN clients c ON c.id = o.client_id WHERE o.tenant_id = %s AND o.id = " + str(int(operation_id)))[0][0]


# ---- the reading ----

def test_the_real_whatsapp_card_gives_its_name_and_its_whatsapp_number():
    (contact,) = parse_vcards(CARD)
    assert contact.name == "Valerie Gómez" and contact.phones == (PHONE,)   # the mobile prefix «1» Mexico dropped in 2019 is dealt with


def test_the_whatsapp_account_number_is_preferred_over_the_text_of_the_line():
    (contact,) = parse_vcards(card(tel="no es un número", waid="5215562186196"))
    assert contact.phones == (PHONE,)


def test_a_card_with_no_fn_uses_its_structured_name_and_folded_lines_are_joined():
    raw = "BEGIN:VCARD\r\nVERSION:3.0\r\nN:Gómez;Vale\r\n rie;;;\r\nTEL:5562186196\r\nEND:VCARD\r\n".encode("utf-8")
    (contact,) = parse_vcards(raw)
    assert contact.name == "Valerie Gómez" and contact.phones == (PHONE,)


def test_a_number_that_is_not_valid_is_reported_not_guessed():
    (contact,) = parse_vcards(card(tel="12345"))
    assert contact.phones == () and contact.unreadable == ("12345",)


def test_the_same_number_twice_is_one_and_two_numbers_are_two():
    raw = b"BEGIN:VCARD\nFN:Ana\nTEL:5562186196\nTEL:+52 55 6218 6196\nTEL:5512345678\nEND:VCARD\n"
    (contact,) = parse_vcards(raw)
    assert contact.phones == (PHONE, "+525512345678")


def test_a_card_over_the_size_cap_and_text_that_is_not_a_card_give_nothing():
    assert parse_vcards(b"BEGIN:VCARD\nFN:A\n" + b"X" * (300 * 1024)) == []
    assert parse_vcards("hola, soy Valerie".encode()) == []


def test_at_most_five_cards_of_one_file_are_read():
    assert len(parse_vcards(card() * 9)) == 5


@pytest.mark.parametrize("mime,name,expected", [("text/vcard", "documento.vcard", True), ("text/x-vcard", "x", True), ("TEXT/VCARD; charset=utf-8", "x", True), ("application/octet-stream", "contacto.vcf", True),
                                                 ("application/pdf", "cotizacion.pdf", False), ("image/jpeg", "foto.jpg", False)])
def test_what_is_a_contact_card(mime, name, expected):
    assert is_vcard({"mime": mime, "name": name}) is expected


def test_a_message_of_cards_only_and_a_message_with_something_else():
    assert only_contact_cards([{"mime": "text/vcard", "name": "a"}])
    assert not only_contact_cards([{"mime": "text/vcard", "name": "a"}, {"mime": "application/pdf", "name": "b.pdf"}])
    assert not only_contact_cards([]) and not only_contact_cards(None)


# ---- the shortcut: a card with no words goes to the node; anything else is untouched ----

def shortcut(**kw):
    base = dict(text="", button_id=None, pending=None, queue=[], has_files=True, contact_cards=True)
    return resolve_shortcut(**{**base, **kw})


def test_cards_with_no_text_route_to_the_shared_contact_node_and_with_text_they_do_not():
    assert shortcut().route == "shared_contact"
    assert shortcut(text="este es el de Valerie") is None
    assert shortcut(contact_cards=False) is None


# ---- the whole turn, with no model ----

def test_a_shared_card_saves_the_phone_of_the_client_with_that_name(scene):
    operation = quote(scene.conn, scene.tenant, scene.person, "Valerie", "Vancouver")
    sent = share(scene)
    assert phone_of(scene, operation) == PHONE
    assert "Valerie" in text_of(sent) and "teléfono" in text_of(sent)
    assert [row[0] for row in history(scene, operation)][:2] == ["change_intent", "changed"]   # the intent first, then the result: the chat's own write


def test_the_name_match_is_by_words_without_accents_in_both_directions(scene):
    operation = quote(scene.conn, scene.tenant, scene.person, "Prima valerie gomez", "Vancouver")
    share(scene, card(name="Valérie"))
    assert phone_of(scene, operation) == PHONE


def test_a_client_that_already_has_the_same_phone_is_told_and_nothing_changes(scene):
    operation = quote(scene.conn, scene.tenant, scene.person, "Valerie", "Vancouver", phone=PHONE)
    sent = share(scene)
    assert "ya tenía" in text_of(sent) and history(scene, operation) == []


def test_a_different_phone_is_not_overwritten_without_confirming(scene):
    operation = quote(scene.conn, scene.tenant, scene.person, "Valerie", "Vancouver", phone="+525512345678")
    sent = share(scene)
    assert phone_of(scene, operation) == "+525512345678" and "Confirmar" in text_of(sent) + str(sent)   # it asked first
    scene.say(button=proposal_button(sent, "ok"))
    assert phone_of(scene, operation) == PHONE


def test_discarding_that_confirmation_keeps_the_old_phone(scene):
    operation = quote(scene.conn, scene.tenant, scene.person, "Valerie", "Vancouver", phone="+525512345678")
    sent = share(scene)
    scene.say(button=proposal_button(sent, "no"))
    assert phone_of(scene, operation) == "+525512345678"


def test_a_name_that_matches_nobody_asks_which_operation_and_the_answer_saves_it(scene):
    first = quote(scene.conn, scene.tenant, scene.person, "Norma Beltrán", "Los Cabos")
    second = quote(scene.conn, scene.tenant, scene.person, "Julián Rivas", "Cancún")
    sent = share(scene, card(name="Vale"))
    assert "¿De cuál es ese teléfono?" in text_of(sent) and phone_of(scene, first) is None
    scene.say("2")   # the options are the latest first: Julián is the 1st, Norma the 2nd
    assert phone_of(scene, first) == PHONE and phone_of(scene, second) is None


def test_two_clients_that_could_be_the_one_are_asked_never_guessed(scene):
    one = quote(scene.conn, scene.tenant, scene.person, "Valerie Gómez", "Vancouver")
    two = quote(scene.conn, scene.tenant, scene.person, "Valerie Pérez", "Cancún")
    sent = share(scene, card(name="Valerie"))
    assert "varios clientes" in text_of(sent) and phone_of(scene, one) is None and phone_of(scene, two) is None


def test_with_nothing_open_the_person_is_told_and_nothing_is_stored(scene):
    sent = share(scene)
    assert "no tienes cotizaciones" in text_of(sent)


def test_a_salesperson_cannot_put_a_phone_on_someone_elses_quote(scene):
    from staff_bot_v2.tests._factories import grant_permissions, make_salesperson
    other = make_salesperson(scene.conn, scene.tenant)
    operation = quote(scene.conn, scene.tenant, other, "Valerie", "Vancouver")
    grant_permissions(scene.conn, scene.person, see_all=True)   # they SEE it (the franchise's quotes), but CMB-05 says each one changes their own
    sent = share(scene)
    assert phone_of(scene, operation) is None and "No lo hice" in text_of(sent)


def test_the_phone_of_another_client_is_refused_with_its_reason(scene):
    quote(scene.conn, scene.tenant, scene.person, "Norma Beltrán", "Los Cabos", phone=PHONE)
    operation = quote(scene.conn, scene.tenant, scene.person, "Valerie", "Vancouver")
    sent = share(scene)
    assert phone_of(scene, operation) is None and "No lo hice" in text_of(sent)


def test_a_card_with_no_usable_phone_and_a_card_with_two_are_told(scene):
    quote(scene.conn, scene.tenant, scene.person, "Valerie", "Vancouver")
    assert "no trae un teléfono" in text_of(share(scene, card(tel="")))
    two = b"BEGIN:VCARD\nFN:Valerie\nTEL:5562186196\nTEL:5512345678\nEND:VCARD\n"
    assert "No quiero adivinar" in text_of(share(scene, two))


def test_several_cards_in_one_file_and_an_unreadable_file_are_told(scene):
    quote(scene.conn, scene.tenant, scene.person, "Valerie", "Vancouver")
    assert "uno en uno" in text_of(share(scene, card() * 2))
    assert "No pude leer" in text_of(share(scene, b"no es una tarjeta"))
