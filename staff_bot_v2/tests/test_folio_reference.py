# -*- coding: utf-8 -*-
"""An operation named by its FOLIO (document 36): "cancela el folio 3". The bot says folios in every confirmation, so people answer with them; before this, every flow looked an operation up only by the words of the client's name or
the destination, and "folio" was a filler word: "Cancela el folio 3" got "No encontré esa venta" for a folio that existed (a real chat, 2026-10-03).

The number is read with a rule (`folio_in`), looked up EXACTLY inside the franchise (never a similar one), and what the person may do with the operation is still checked where it is used (OWASP API1: object-level authorization on
every use of an id that comes from the user)."""
from datetime import date

import pytest

from staff_bot_v2.tests._factories import grant_permissions
from staff_bot_v2 import wording
from staff_bot_v2.contracts import AnswersPending as AP
from staff_bot_v2.contracts import Result, ResultType
from staff_bot_v2.nodes.classify_request import ClassifyRequestOutput
from staff_bot_v2.nodes.convert_operation import find_convertible_quotes
from staff_bot_v2.nodes.find_operation import folio_in, list_candidate_operations
from staff_bot_v2.nodes.payment_tools import find_operations
from staff_bot_v2.tests._factories import make_operation, make_salesperson, make_tenant
from staff_bot_v2.tests.test_change_flow import reason, routes, text_of, values
from staff_bot_v2.tests.test_convert_quote import accepted, quote
from staff_bot_v2.tests.test_payment_flow import route9, ten_thousand
from staff_bot_v2.tests.test_reminder_flow import reading as reminder_reading
from staff_bot_v2.tests.test_reminder_flow import route10
from staff_bot_v2.tests.test_register_flow import conn, proposal_button  # noqa: F401
from staff_bot_v2.tests.test_register_flow import reading as register_reading
from staff_bot_v2.tests.test_turn import scene  # noqa: F401


@pytest.fixture(autouse=True)
def high_folios_are_ours(scene):
    """The test database is shared and the registration tests assign small folios: these tests use 7000+ and leave none behind."""
    def clean():
        with scene.conn.cursor() as cur:
            cur.execute("UPDATE operations SET folio_number = NULL WHERE folio_number >= 7000")
        scene.conn.commit()
    clean()
    yield
    clean()


def with_folio(scene, operation_id, number):
    with scene.conn.cursor() as cur:
        cur.execute("UPDATE operations SET folio_number = %s WHERE id = %s AND tenant_id = %s", (number, operation_id, scene.tenant))
    scene.conn.commit()
    return operation_id


def two_valeries(scene):
    """Two quotes of the SAME client and destination, folios 2 and 3 (the real chat), and the id of each."""
    return (with_folio(scene, quote(scene.conn, scene.tenant, scene.person, "Valerie Bala Cano", "Cancún"), 7002),
            with_folio(scene, quote(scene.conn, scene.tenant, scene.person, "Valerie Bala Cano", "Cancún"), 7003))


# --- the rule ---

@pytest.mark.parametrize("text, number", [
    ("Cancela el folio 3", 3), ("cancela el Folio 3", 3), ("FOLIO 12", 12), ("el folio #3", 3), ("folio # 3", 3), ("el folio número 5", 5), ("folio num. 5", 5), ("folio no. 7", 7), ("folio nº 7", 7), ("folio: 9", 9),
    ("folio3", 3), ("abona 10 mil al folio 7001", 7001), ("mira el folio 3 y el folio 4", 3), ("folio 1234567", 1234567),
    # «referencia» is the word the bot says since 2026-10-17; «folio» is still read
    ("Cancela la referencia 3", 3), ("la Referencia 3", 3), ("REFERENCIA 12", 12), ("la referencia #3", 3), ("la referencia número 5", 5), ("referencia: 9", 9),
    ("referencia3", 3), ("abona 10 mil a la referencia 7001", 7001),
])
def test_a_folio_is_read_when_the_word_referencia_or_folio_comes_before_the_number(text, number):
    assert folio_in(text) == number


@pytest.mark.parametrize("text", [
    "cancela el 3", "la 3", "#3", "3", "folio", "referencia", "folios 3 y 4", "referencias 3 y 4", "el folio de Marisol", "la referencia de Marisol", "precio 3000", "folio 12345678", "foliar 3", "", None, "sale el 3 de enero, folio",
])
def test_a_bare_number_or_the_word_alone_is_never_a_folio(text):
    assert folio_in(text) is None


# --- the lookup is exact and inside the franchise ---

def test_a_folio_finds_that_one_operation_and_not_the_similar_ones(scene):
    first, second = two_valeries(scene)
    assert [m.id for m in find_operations(scene.conn, scene.tenant, "folio 7003")] == [second]
    assert [m.id for m in find_operations(scene.conn, scene.tenant, "", text="Cancela el folio 7002")] == [first]
    assert {first, second} <= {m.id for m in find_operations(scene.conn, scene.tenant, "Valerie")}                                        # by name: both, as always


def test_a_folio_that_does_not_exist_finds_nothing_and_is_not_a_similar_one(scene):
    two_valeries(scene)
    assert find_operations(scene.conn, scene.tenant, "folio 7099") == []


def test_a_folio_of_another_franchise_is_not_found_here(scene):
    other = make_tenant(scene.conn, "Otra franquicia")
    foreign = make_operation(scene.conn, other, "Pedro Luna", "Oaxaca", salesperson_id=make_salesperson(scene.conn, other))
    with scene.conn.cursor() as cur:
        cur.execute("UPDATE operations SET folio_number = 7007 WHERE id = %s", (foreign,))
    scene.conn.commit()
    assert find_operations(scene.conn, other, "folio 7007")[0].id == foreign              # theirs: found
    assert find_operations(scene.conn, scene.tenant, "folio 7007") == []                  # ours: nothing (BOLA: the number alone opens no door)
    assert find_convertible_quotes(scene.conn, scene.tenant, "folio 7007") == [] and list_candidate_operations(scene.conn, scene.tenant, "del folio 7007") == []


def test_a_folio_names_an_open_quote_for_conversion_and_only_that(scene):
    first, second = two_valeries(scene)
    assert [q.id for q in find_convertible_quotes(scene.conn, scene.tenant, "folio 7003")] == [second]
    sale = with_folio(scene, quote(scene.conn, scene.tenant, scene.person, "Norma Beltrán", "Los Cabos", kind="sale"), 7004)
    lost = with_folio(scene, quote(scene.conn, scene.tenant, scene.person, "Ana Duarte", "Oaxaca", status="lost"), 7005)
    assert find_convertible_quotes(scene.conn, scene.tenant, "folio 7004") == [] and find_convertible_quotes(scene.conn, scene.tenant, "folio 7005") == []     # a sale or a lost quote is not converted
    assert sale and lost


def test_a_file_that_names_a_folio_has_that_operation_as_its_only_candidate(scene):
    first, second = two_valeries(scene)
    assert [c.id for c in list_candidate_operations(scene.conn, scene.tenant, "este PDF es del folio 7002")] == [first]
    assert list_candidate_operations(scene.conn, scene.tenant, "este PDF es del folio 7050") == []


def test_the_message_for_a_folio_that_does_not_exist_names_it_and_the_other_one_is_unchanged():
    [message] = wording.result_messages(Result(type=ResultType.NOT_FOUND, data={"folio": 7099}))
    assert message.body == "No encontré la referencia 7099 en tu franquicia. Revisa el número, o dime el nombre del cliente o el destino."
    [plain] = wording.result_messages(Result(type=ResultType.NOT_FOUND, data={"folio": None}))
    assert plain.body.startswith("No encontré esa venta.")


# --- the flows ---

@pytest.mark.parametrize("word", ["referencia", "folio"])        # the bot says «referencia» since 2026-10-17; «folio» is still understood
@pytest.mark.parametrize("reference", [None, "referencia 7003", "folio 7003", "7003"])
def test_cancelling_a_quote_by_its_folio_closes_that_one_as_lost_whatever_the_router_returned(scene, reference, word):
    """The real chat: "Cancela el folio 3" (a QUOTE: it is closed as lost). The router may give no reference, the words, or the bare number: the folio in the message decides."""
    first, second = two_valeries(scene)
    scene.model.will(routes(6, reference), reason(reason="Desistió", detail="desistió"))
    sent = scene.say(f"Cancela la {word} 7003, desistió")
    assert "cancelar la cotización" in text_of(sent) or "cotización" in text_of(sent)
    scene.say(button=proposal_button(sent, "ok"))
    assert values(scene, second, "status", "closure_reason") == ("lost", "Desistió") and values(scene, first, "status") == ("active",)


def test_cancelling_a_folio_that_does_not_exist_says_so_and_touches_nothing(scene):
    first, second = two_valeries(scene)
    scene.model.will(routes(6, None))
    said = text_of(scene.say("Cancela la referencia 7099"))
    assert said == "No encontré la referencia 7099 en tu franquicia. Revisa el número, o dime el nombre del cliente o el destino."
    assert values(scene, first, "status") == ("active",) and values(scene, second, "status") == ("active",)


def test_a_bare_number_is_not_a_folio_the_person_is_asked_which(scene):
    first, second = two_valeries(scene)
    scene.model.will(routes(6, None))
    asked = text_of(scene.say("Cancela el 7003"))
    assert "¿Cuál" in asked or "cuál" in asked
    assert values(scene, first, "status") == ("active",) and values(scene, second, "status") == ("active",)


def test_the_folio_does_not_skip_who_may_cancel_it(scene):
    colleague = make_salesperson(scene.conn, scene.tenant)
    theirs = with_folio(scene, quote(scene.conn, scene.tenant, colleague, "Pedro Luna Soto", "Oaxaca", kind="sale"), 7008)
    grant_permissions(scene.conn, scene.person, see_all=True)         # without it the colleague's folio is not found either (document 44)
    scene.model.will(routes(6, None))
    assert "Eso solo lo puede hacer el dueño de esa operación o de la franquicia" in text_of(scene.say("cancela el folio 7008")) and values(scene, theirs, "status") == ("active",)
    scene.model.will(routes(6, None), reason(reason="Otro"))
    sent = scene.say("cancela el folio 7008, otro motivo", role="owner")
    scene.say(button=proposal_button(sent, "ok"), role="owner")
    assert values(scene, theirs, "status") == ("cancelled",)


@pytest.mark.parametrize("word", ["referencia", "folio"])
@pytest.mark.parametrize("reference", [None, "7001"])
def test_a_payment_names_its_sale_by_folio(scene, reference, word):
    other = with_folio(scene, quote(scene.conn, scene.tenant, scene.person, "Norma Beltrán Ríos", "Los Cabos", kind="sale", price="50000", commission="3000"), 7001)
    decoy = with_folio(scene, quote(scene.conn, scene.tenant, scene.person, "Norma Beltrán Ríos", "Los Cabos", kind="sale", price="20000", commission="1000"), 7002)
    scene.model.will(route9(reference), ten_thousand())
    sent = scene.say(f"abona 10 mil a la {word} 7001")
    assert "Saldo después: $40,000 MXN" in text_of(sent) and other and decoy                  # the 50,000 one, not the 20,000 one with the same client


@pytest.mark.parametrize("word", ["referencia", "folio"])
@pytest.mark.parametrize("reference", [None, "7002"])
def test_a_conversion_names_its_quote_by_folio(scene, reference, word):
    first, second = two_valeries(scene)
    scene.model.will(accepted(reference), register_reading())                                       # the router, then the reading of the message that starts the conversion
    said = text_of(scene.say(f"La {word} 7002 aceptó"))
    assert "Valerie Bala Cano" in said and "no encontré" not in said.lower()                   # it is the quote of folio 7002 that is being converted
    [(draft,)] = scene.rows("SELECT d.operation_id FROM drafts d WHERE d.tenant_id = %s AND d.status = 'open' ORDER BY d.id DESC LIMIT 1")
    assert draft == first


@pytest.mark.parametrize("reference", [None, "7001"])
def test_a_reminder_attaches_to_the_operation_of_its_folio(scene, reference):
    with_folio(scene, quote(scene.conn, scene.tenant, scene.person, "Norma Beltrán Ríos", "Los Cabos", kind="sale"), 7001)
    scene.model.will(route10(None), reminder_reading(text="cobrar", literal_when="mañana", proposed_when="2026-09-30T09:00", operation_ref=reference))
    assert "Norma Beltrán Ríos a Los Cabos" in text_of(scene.say("recuérdame cobrar el folio 7001 mañana"))
