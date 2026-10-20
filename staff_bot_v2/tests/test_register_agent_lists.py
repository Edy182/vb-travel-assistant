# -*- coding: utf-8 -*-
"""The register agent chooses among the franchise's own lists (document 06, «The register agent chooses among the franchise's own lists»; 2026-10-10, from Gisela's chat): the SUPPLIER a reply means and the CLIENT a name means.
The model's decisions are scripted: these tests prove the wiring and the checks the code puts around the model (a number outside the list, a new supplier's name that is not made of the person's words, a client of another
franchise, the flag off changing nothing), not what a model decides: that is measured with the real model (`evals/staff_v2/conversations_real.py --register-lists`)."""
import pytest

from staff_bot_v2 import register_agent
from staff_bot_v2.contracts import AnswersPending as AP
from staff_bot_v2.nodes.write_operation import NotReadyError, similar_clients
from staff_bot_v2.operation_data import Kind, OperationData
from staff_bot_v2.register_agent import ClientStep, SupplierStep
from staff_bot_v2.tests._factories import make_tenant
from staff_bot_v2.tests.test_convert_quote import quote
from staff_bot_v2.tests.test_register_flow import FULL, MESSAGE, NONE, conn, got, link_secret, operations, proposal_button, reading, scene, supplier, suppliers  # noqa: F401
from staff_bot_v2.tests.test_turn import TWICE, bodies, route
from staff_bot_v2.nodes.choose_option import OptionChoice

# The generic option reader (`choose_option`, always on since 2026-10-18) runs first on a typed reply to a question with options when no option matches; it declines words it cannot place and the question's own agent
# (`ClientStep`) reads them. These tests were written when the reader was off: the scripted model needs the decline in its queue.
DECLINE = OptionChoice(option_number=None, decisive_words=None)


@pytest.fixture()
def on(monkeypatch):
    monkeypatch.setenv(register_agent.ENV_FLAG, "1")


def option_button(sent, label):
    """The id of the button whose label starts with `label` in what was just sent."""
    for _, body in sent:
        for button in body.get("buttons", []):
            if button["label"].startswith(label):
                return button["id"]
    raise AssertionError(f"no button {label!r} in {sent}")


NO_SUPPLIER = {**FULL, "supplier": NONE}
SUPPLIER_MESSAGE = MESSAGE.replace(" Mayorista: Mayoreo Sol.", "")


def ask_for_the_supplier(scene):
    """A quote that has everything but the supplier: the bot asks for it."""
    scene.model.will(route(1), reading(**NO_SUPPLIER))
    asked = scene.say(SUPPLIER_MESSAGE)
    assert "proveedor" in bodies(asked)[0].lower()
    return asked


def the_supplier_of_the_quote(scene):
    return scene.rows("SELECT supplier_id, supplier_name FROM operations WHERE tenant_id = %s")


def confirm(scene, proposed):
    scene.say(button=proposal_button(proposed, "ok"))


# ---------------- the supplier ----------------

def test_off_by_default_a_sentence_for_the_supplier_is_saved_as_typed_which_is_the_defect_the_agent_closes(scene):
    supplier(scene, "Hotel Do")
    ask_for_the_supplier(scene)
    scene.model.will(route(answers=AP.YES))
    proposed = scene.say("Si , el proveedor es hotel do")
    assert not register_agent.enabled() and "Proveedor: Si , el proveedor es hotel do" in bodies(proposed)[0]
    assert all("Directory of suppliers" not in shown for shown in scene.model.shown)


def test_a_sentence_that_names_a_supplier_of_the_directory_links_that_supplier(on, scene):
    hotel_do = supplier(scene, "Hotel Do")
    supplier(scene, "Mayoreo Sol")
    ask_for_the_supplier(scene)
    scene.model.will(route(answers=AP.YES), SupplierStep(tool="choose", number=1))               # the list is by use, then by name: Hotel Do is the first
    proposed = scene.say("Si , el proveedor es hotel do")
    shown = scene.model.shown[-1]
    assert "1. Hotel Do" in shown and "2. Mayoreo Sol" in shown and "Si , el proveedor es hotel do" in shown
    assert "Proveedor: Hotel Do" in bodies(proposed)[0] and "(con duda)" not in bodies(proposed)[0]
    confirm(scene, proposed)
    assert the_supplier_of_the_quote(scene) == [(hotel_do, "Hotel Do")]
    assert suppliers(scene) == ["Hotel Do", "Mayoreo Sol"]                                         # nothing was added to the directory


def test_a_supplier_that_is_not_in_the_directory_is_taken_by_its_name_alone_when_the_words_are_the_persons(on, scene):
    supplier(scene, "Mayoreo Sol")
    ask_for_the_supplier(scene)
    scene.model.will(route(answers=AP.YES), SupplierStep(tool="new", name="Viajes Aurora"))
    proposed = scene.say("es con Viajes Aurora")
    assert "Proveedor: Viajes Aurora" in bodies(proposed)[0]
    confirm(scene, proposed)
    assert the_supplier_of_the_quote(scene) == [(None, "Viajes Aurora")]


def test_a_new_name_that_is_not_made_of_the_persons_words_is_not_taken_and_the_text_is_kept_as_typed(on, scene):
    supplier(scene, "Mayoreo Sol")
    ask_for_the_supplier(scene)
    scene.model.will(route(answers=AP.YES), SupplierStep(tool="new", name="Mayorista Inventado"))   # the model made it up: those words are not in the reply
    proposed = scene.say("es con Viajes Aurora")
    assert "Inventado" not in bodies(proposed)[0] and "Proveedor: es con Viajes Aurora" in bodies(proposed)[0]


def test_a_number_outside_the_list_is_ignored(on, scene):
    supplier(scene, "Mayoreo Sol")
    ask_for_the_supplier(scene)
    scene.model.will(route(answers=AP.YES), SupplierStep(tool="choose", number=7))
    proposed = scene.say("con Zeta Mundial")
    assert "Proveedor: con Zeta Mundial" in bodies(proposed)[0]                                      # ignored: the text stays as typed, as before


def test_a_new_name_that_only_looks_like_an_entry_is_settled_by_the_directory_as_always(on, scene):
    hotel_do = supplier(scene, "Hotel Do")
    ask_for_the_supplier(scene)
    scene.model.will(route(answers=AP.YES), SupplierStep(tool="new", name="hoteldo"))             # the model's «new» is a NAME, and the directory settles it (here by the compact key: the same supplier)
    proposed = scene.say("con hoteldo")
    assert "Proveedor: Hotel Do" in bodies(proposed)[0] and "(con duda)" not in bodies(proposed)[0]   # 2026-10-17: «hoteldo» IS «Hotel Do» (the compact key), an exact match with no doubt; before it was «one similar», marked as a doubt
    confirm(scene, proposed)
    assert the_supplier_of_the_quote(scene) == [(hotel_do, "Hotel Do")]


def test_an_unclear_reply_gets_the_agents_question_and_a_second_unclear_one_gets_the_plain_question(on, scene):
    supplier(scene, "Mayoreo Sol")
    ask_for_the_supplier(scene)
    scene.model.will(route(answers=AP.YES), SupplierStep(tool="ask", text="¿Con cuál de tus mayoristas es?"))
    asked = scene.say("con el de siempre")
    assert bodies(asked)[0].endswith("¿Con cuál de tus mayoristas es?") or "¿Con cuál de tus mayoristas es?" in bodies(asked)[0]
    scene.model.will(route(answers=AP.YES), SupplierStep(tool="ask", text="¿Cuál?"))
    again = scene.say("pues el normal")
    assert "No pude ubicar el proveedor" in bodies(again)[0] and "¿Cuál?" not in bodies(again)[0]


def test_when_the_model_fails_the_text_is_kept_as_typed_like_before(on, scene):
    supplier(scene, "Mayoreo Sol")
    ask_for_the_supplier(scene)
    scene.model.will(route(answers=AP.YES), *TWICE)                                                    # `call_model` retries an invalid answer once: it failed twice
    proposed = scene.say("con Zeta Mundial")
    assert "Proveedor: con Zeta Mundial" in bodies(proposed)[0]


# ---------------- the client ----------------

EXISTING = "Valerie Bala Duarte"
TYPED = "Valeria Bala"
CLIENT_MESSAGE = MESSAGE.replace("Julián Rivas Carmona", TYPED)
CLIENT_READING = {**FULL, "client_name": got(TYPED)}


def clients(scene):
    return [row[0] for row in scene.rows("SELECT name FROM clients WHERE tenant_id = %s ORDER BY id")]


def a_registration_with_a_similar_client(scene):
    supplier(scene, "Mayoreo Sol")
    quote(scene.conn, scene.tenant, scene.person, EXISTING, "Cancún")
    scene.model.will(route(1), reading(**CLIENT_READING))
    return scene.say(CLIENT_MESSAGE)


def test_off_by_default_a_similar_name_is_registered_as_a_new_client_without_asking(scene):
    proposed = a_registration_with_a_similar_client(scene)
    assert "misma persona" not in bodies(proposed)[0] and TYPED in bodies(proposed)[0]
    confirm(scene, proposed)
    assert clients(scene) == [EXISTING, TYPED]


def test_a_similar_client_is_asked_about_before_the_proposal_and_a_tap_on_yes_attaches_it(on, scene):
    asked = a_registration_with_a_similar_client(scene)
    body = bodies(asked)[0]
    assert f"«{EXISTING}»" in body and f"«{TYPED}»" in body and "1 operación, la última a Cancún" in body and "misma persona" in body
    assert [b["label"] for _, m in asked for b in m.get("buttons", [])] == ["Sí, es la misma", "No, es otra persona"]
    assert len(operations(scene)) == 1 and clients(scene) == [EXISTING]                             # nothing was written, nothing was created
    proposed = scene.say(button=option_button(asked, "Sí"))                                          # a tap: no model
    assert EXISTING in bodies(proposed)[0] and TYPED not in bodies(proposed)[0]
    confirm(scene, proposed)
    assert clients(scene) == [EXISTING]                                                              # no duplicate
    assert len({row[7] for row in operations(scene)}) == 1 and len(operations(scene)) == 2          # both operations hang from the same client


def test_a_tap_on_no_keeps_the_name_as_it_was_and_does_not_ask_again(on, scene):
    asked = a_registration_with_a_similar_client(scene)
    proposed = scene.say(button=option_button(asked, "No"))
    assert TYPED in bodies(proposed)[0] and "misma persona" not in bodies(proposed)[0]
    confirm(scene, proposed)
    assert clients(scene) == [EXISTING, TYPED]


def test_words_for_the_answer_are_read_by_the_agent_against_the_candidates(on, scene):
    asked = a_registration_with_a_similar_client(scene)
    scene.model.will(route(answers=AP.YES), DECLINE, ClientStep(tool="use", number=1))
    proposed = scene.say("sí, es ella, Valerie")
    shown = scene.model.shown[-1]
    assert f"1. {EXISTING} (1 operaciones" in shown or f"1. {EXISTING} (" in shown and "Valeria Bala" in shown
    assert EXISTING in bodies(proposed)[0]
    confirm(scene, proposed)
    assert clients(scene) == [EXISTING]


def test_words_that_say_it_is_another_person_register_a_new_client(on, scene):
    a_registration_with_a_similar_client(scene)
    scene.model.will(route(answers=AP.YES), ClientStep(tool="new"))
    proposed = scene.say("no, es otra persona")
    assert TYPED in bodies(proposed)[0]
    confirm(scene, proposed)
    assert clients(scene) == [EXISTING, TYPED]


def test_an_unclear_answer_is_asked_once_more_in_the_agents_words_and_keeps_the_buttons(on, scene):
    a_registration_with_a_similar_client(scene)
    scene.model.will(route(answers=AP.YES), DECLINE, ClientStep(tool="ask", text="¿Valeria es Valerie Bala Duarte, la de Cancún?"))
    again = scene.say("mmm no sé")
    assert "¿Valeria es Valerie Bala Duarte, la de Cancún?" in bodies(again)[0]
    assert [b["label"] for _, m in again for b in m.get("buttons", [])] == ["Sí, es la misma", "No, es otra persona"]


def test_a_number_outside_the_list_asks_again_instead_of_attaching_anything(on, scene):
    a_registration_with_a_similar_client(scene)
    scene.model.will(route(answers=AP.YES), DECLINE, ClientStep(tool="use", number=5))
    again = scene.say("sí")
    assert "misma persona" in bodies(again)[0] and clients(scene) == [EXISTING]


def test_an_exact_name_or_a_known_phone_is_linked_without_asking(on, scene):
    supplier(scene, "Mayoreo Sol")
    quote(scene.conn, scene.tenant, scene.person, TYPED, "Cancún")                                  # the exact name, only one client has it: it links, nothing to ask
    scene.model.will(route(1), reading(**CLIENT_READING))
    proposed = scene.say(CLIENT_MESSAGE)
    assert "misma persona" not in bodies(proposed)[0]


def test_correcting_the_name_after_confirming_an_existing_client_asks_again_for_the_new_name(on, scene):
    asked = a_registration_with_a_similar_client(scene)
    proposed = scene.say(button=option_button(asked, "Sí"))
    assert EXISTING in bodies(proposed)[0]
    scene.say(button=proposal_button(proposed, "fix"))
    scene.model.will(route(answers=AP.YES), reading(client_name=got("Valeria Bala Rojas")))
    after = scene.say("el nombre es Valeria Bala Rojas")
    assert "Valeria Bala Rojas" in bodies(after)[0]                                                  # a name that no longer is the confirmed client's: the answer was about the other name
    assert scene.rows("SELECT payload->>'client_id' FROM drafts WHERE tenant_id = %s")[0][0] is None     # the confirmation was about the other name: the link is gone (and the new name is asked about, if similar)


def test_converting_a_quote_does_not_ask_about_the_client(on, scene):
    """The client of a conversion is the quote's: nothing similar is looked for."""
    supplier(scene, "Mayoreo Sol")
    quote(scene.conn, scene.tenant, scene.person, "Valerie Bala Duarte", "Cancún")
    quote(scene.conn, scene.tenant, scene.person, "Valerie Bala Duarte Segundo", "Tulum")           # a similar client exists next to the one being converted
    scene.model.will(route(1), reading(**{**FULL, "client_name": got("Valerie Bala Duarte")}))
    proposed = scene.say(MESSAGE.replace("Julián Rivas Carmona", "Valerie Bala Duarte"))
    assert "misma persona" not in bodies(proposed)[0]


def test_a_person_who_sees_only_their_own_is_never_offered_another_persons_client(on, scene, conn, tmp_path):
    """Document 44: the question names the existing client and counts its operations; for a person without «ver todo» that must be THEIR clients and THEIR operations only."""
    from staff_bot_v2.tests._factories import make_salesperson
    from staff_bot_v2.tests.test_turn import Scene
    supplier(scene, "Mayoreo Sol")
    colleague = make_salesperson(scene.conn, scene.tenant)
    quote(scene.conn, scene.tenant, colleague, EXISTING, "Cancún")                                  # the existing client is the COLLEAGUE's
    scene.model.will(route(1), reading(**CLIENT_READING))
    proposed = scene.say(CLIENT_MESSAGE)
    assert "misma persona" not in bodies(proposed)[0] and TYPED in bodies(proposed)[0]               # not named to this person: a new client, as before
    owner = Scene(conn, tmp_path, owner=True)                                                        # the owner sees the whole franchise
    supplier(owner, "Mayoreo Sol")
    quote(owner.conn, owner.tenant, make_salesperson(owner.conn, owner.tenant), EXISTING, "Cancún")
    owner.model.will(route(1), reading(**CLIENT_READING))
    assert "misma persona" in bodies(owner.say(CLIENT_MESSAGE))[0]


def test_a_person_who_sees_only_their_own_is_offered_only_their_clients_and_the_whole_franchise_is_offered_to_the_rest(conn):
    from staff_bot_v2.tests._factories import make_salesperson
    tenant = make_tenant(conn, "Counts")
    mine, theirs = make_salesperson(conn, tenant), make_salesperson(conn, tenant)
    quote(conn, tenant, mine, EXISTING, "Cancún")
    quote(conn, tenant, theirs, "Valerie Bala Rojas", "Tulum")
    only_mine = similar_clients(conn, tenant, TYPED, None, only_person=mine)
    assert [(c.name, c.operations, c.last_destination) for c in only_mine] == [(EXISTING, 1, "Cancún")]
    assert {c.name for c in similar_clients(conn, tenant, TYPED, None)} == {EXISTING, "Valerie Bala Rojas"}


# ---------------- the database half ----------------

def test_similar_clients_lists_the_similar_ones_and_nothing_when_the_name_links_by_itself(conn):
    tenant = make_tenant(conn, "Similar clients")
    with conn.cursor() as cur:
        cur.execute("INSERT INTO clients (tenant_id, name, phone_e164) VALUES (%s, 'Valerie Bala Duarte', NULL), (%s, 'Edgar Duarte', '+525500000001'), (%s, 'Juan Perez', NULL)", (tenant, tenant, tenant))
    conn.commit()
    assert [c.name for c in similar_clients(conn, tenant, "Valeria bala", None)] == ["Valerie Bala Duarte"]
    assert similar_clients(conn, tenant, "valerie bala duarte", None) == []                           # the exact name (accents and case ignored): it links
    assert similar_clients(conn, tenant, "Carlos Rojas", None) == []                                   # nothing like it
    assert similar_clients(conn, tenant, "Edgar Duarte Mena", "+525500000001") == []                 # the phone names one: it links by phone
    other = make_tenant(conn, "Another franchise")
    assert similar_clients(conn, other, "Valeria bala", None) == []                                    # never across franchises


def test_writing_with_a_client_of_another_franchise_is_refused_and_nothing_is_written(conn):
    from datetime import date
    from decimal import Decimal
    from staff_bot_v2.nodes.write_operation import write_operation
    mine, theirs = make_tenant(conn, "Mine"), make_tenant(conn, "Theirs")
    with conn.cursor() as cur:
        cur.execute("INSERT INTO clients (tenant_id, name) VALUES (%s, 'Ajena Cliente') RETURNING id", (theirs,))
        (foreign,) = cur.fetchone()
        cur.execute("INSERT INTO vendedores (tenant_id, nombre) VALUES (%s, 'Vendedora') RETURNING id", (mine,))
        (person,) = cur.fetchone()
    conn.commit()
    data = OperationData(kind=Kind.QUOTE, primary_passenger="Ana Rivas", destination="Cancún", departure_date=date(2026, 12, 20), return_date=date(2026, 12, 27), price=Decimal("1000"), currency="MXN",
                         supplier_name="Mayoreo Sol", commission=Decimal("100"), operation_date=date(2026, 9, 10), client_id=foreign)
    with pytest.raises(NotReadyError, match="not a client of this franchise"):
        write_operation(conn, mine, person, data, today=date(2026, 10, 1), proposal_id=None)
    with conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM operations WHERE tenant_id = %s", (mine,))
        assert cur.fetchone()[0] == 0
