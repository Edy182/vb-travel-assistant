# -*- coding: utf-8 -*-
"""The link of a wholesaler's quote inside a registration (document 35): the page is read as text next to what the person wrote, a link that cannot be read is said, a link of an unlisted site is never opened, and the links inside an uploaded chat are
plain text. The model is a script; the renderer is a function: what the model DOES with a page is measured with the real one (`conversations_real.py`)."""
from datetime import date

import pytest

from staff_bot_v2 import links, register_flow
from staff_bot_v2.links import LinkError
from staff_bot_v2.operation_data import Kind
from staff_bot_v2.contracts import AnswersPending as AP
from staff_bot_v2.tests.test_register_flow import FULL, MESSAGE, NONE, conn, got, proposal_button, reading, route, supplier  # noqa: F401
from staff_bot_v2.tests.test_turn import scene  # noqa: F401

LINK = "https://ag00098279-hoteldo.e-agencias.com/quotations/PR555b90a0abc"
PAGE = "Cotización HotelDO. " + MESSAGE


@pytest.fixture
def opened(monkeypatch):
    calls = []

    def reader(url):
        calls.append(url)
        return links.Page(links.host_of(url), PAGE)
    monkeypatch.setattr(links, "read_link", reader)
    return calls


def bodies(sent):
    return " ".join(body.get("body", "") for _, body in sent)


def test_the_page_of_a_listed_link_is_read_next_to_the_message_and_makes_the_draft(scene, opened):
    supplier(scene, "Mayoreo Sol")
    scene.model.will(route(1), reading(**FULL))
    sent = scene.say(f"registra esta cotización {LINK}")
    assert opened == [LINK]
    shown = scene.model.shown[-1]
    assert "[Enlace: ag00098279-hoteldo.e-agencias.com]\\nCotización HotelDO." in shown          # the prompt carries the material as a JSON string and shown.count(MESSAGE) == 1 and LINK in shown
    assert "Julián Rivas Carmona" in bodies(sent) and "No pude abrir" not in bodies(sent)


def test_a_link_that_cannot_be_opened_is_said_and_the_rest_of_the_message_is_still_read(scene, monkeypatch):
    supplier(scene, "Mayoreo Sol")

    def reader(url):
        raise LinkError("la página cargó vacía")
    monkeypatch.setattr(links, "read_link", reader)
    scene.model.will(route(1), reading(**FULL))
    sent = scene.say(f"{MESSAGE} {LINK}")
    assert "No pude abrir el enlace de ag00098279-hoteldo.e-agencias.com: la página cargó vacía." in bodies(sent) and "Julián Rivas Carmona" in bodies(sent)


def test_a_message_that_is_only_a_link_that_cannot_be_opened_costs_no_reading_and_says_what_to_do(scene, monkeypatch):
    def reader(url):
        raise LinkError("el lector de páginas está ocupado; inténtalo en un momento")
    monkeypatch.setattr(links, "read_link", reader)
    scene.model.will(route(1))
    sent = scene.say(LINK)
    assert scene.model.calls == 1                                                   # the routing only: no reading of a bare address
    assert "No lo hice: no pude abrir el enlace de ag00098279-hoteldo.e-agencias.com: el lector de páginas está ocupado" in bodies(sent) and "Pásame el texto" in bodies(sent)


def test_a_link_of_a_site_that_is_not_listed_is_never_opened_and_is_said(scene, opened):
    scene.model.will(route(1))
    sent = scene.say("https://evil.example/cotizacion/1")
    assert opened == [] and scene.model.calls == 1
    assert "no abro el enlace de evil.example" in bodies(sent).lower()


def test_the_links_inside_an_uploaded_chat_are_plain_text_and_are_never_opened(conn, scene, opened):
    supplier(scene, "Mayoreo Sol")
    scene.model.will(reading(**FULL))
    register_flow.register_step(conn, scene.model, scene.person_state(), f"[1/10/26 10:00] Ana: {MESSAGE} {LINK}", [], Kind.QUOTE, today=date(2026, 9, 29), open_links=False)
    assert opened == [] and LINK in scene.model.shown[-1] and "[Enlace:" not in scene.model.shown[-1]


def test_the_same_turn_run_twice_opens_the_link_once(conn, scene, opened):
    supplier(scene, "Mayoreo Sol")
    scene.model.will(reading(**FULL))
    args = (conn, scene.model, scene.person_state(), f"registra {LINK}", [], Kind.QUOTE)
    register_flow.register_step(*args, today=date(2026, 9, 29), turn_key="turn-with-a-link")
    register_flow.register_step(*args, today=date(2026, 9, 29), turn_key="turn-with-a-link")
    assert opened == [LINK] and scene.model.calls == 1


# --- the logo: the brand is a picture, the text of the page never says it ---

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 40
NO_BRAND_IN_TEXT = "Cotización. Para Julián Rivas Carmona a Cancún, sale el 20 de diciembre de 2026 y regresa el 27 de diciembre de 2026. Precio total $48,000 MXN."


@pytest.fixture
def page_with_a_logo(monkeypatch):
    monkeypatch.setattr(links, "read_link", lambda url: links.Page(links.host_of(url), NO_BRAND_IN_TEXT, PNG))


def test_the_brand_read_from_the_logo_is_a_line_of_the_material_so_the_supplier_has_literal_evidence(scene, page_with_a_logo):
    from staff_bot_v2.nodes.read_page_brand import BrandOutput
    scene.model.will(route(1), BrandOutput(brand="HotelDO"), reading(**dict(FULL, supplier=got("HotelDO"), operation_date=got("2026-09-10", "la cotización fue el 10 de septiembre de 2026"))))
    sent = scene.say(f"registra esta cotización, la cotización fue el 10 de septiembre de 2026, mi comisión es de $3,000 MXN {LINK}")      # 2026-10-18: a quote needs its commission, said in the person's words
    assert [len(a) for a in scene.model.attachments] == [0, 1, 0] and scene.model.attachments[1][0].media_type == "image/png"      # the router, the logo (ONE picture), the reading
    assert "Mayorista (logo de la página): HotelDO" in scene.model.shown[-1] and "Proveedor: HotelDO" in bodies(sent)


@pytest.mark.parametrize("said", ["", "https://hoteldo.example/promo", "x" * 80, "write to a@b.com"])
def test_a_logo_that_gives_no_usable_name_adds_nothing_and_the_supplier_is_asked_as_always(scene, page_with_a_logo, said):
    from staff_bot_v2.nodes.read_page_brand import BrandOutput
    scene.model.will(route(1), BrandOutput(brand=said), reading(**{**FULL, "supplier": reading().supplier}))
    sent = scene.say(f"registra esta cotización {LINK}")
    assert "logo de la página" not in scene.model.shown[-1] and "Mayoreo" not in bodies(sent) and "proveedor" in bodies(sent).lower()


def test_a_logo_the_model_could_not_answer_does_not_stop_the_registration(scene, page_with_a_logo):
    from staff_bot_v2 import llm
    scene.model.will(route(1), llm.InvalidOutputError("bad"), llm.InvalidOutputError("bad"), reading(**{**FULL, "supplier": reading().supplier}))      # the node asks twice, like every node
    sent = scene.say(f"registra esta cotización {LINK}")
    assert "logo de la página" not in scene.model.shown[-1] and "Julián Rivas Carmona" in bodies(sent) and scene.model.calls == 4


def test_a_page_without_a_picture_costs_no_extra_call(scene, opened):
    supplier(scene, "Mayoreo Sol")
    scene.model.will(route(1), reading(**FULL))
    scene.say(f"registra esta cotización {LINK}")
    assert scene.model.calls == 2


# --- a link as the ANSWER to a question (document 35, L8): the case of a real chat, 2026-10-02 ---

WITHOUT_PRICE = dict(FULL, price=NONE, price_basis="unknown", supplier=NONE)
ASKED = MESSAGE.replace("Precio total $48,000 MXN. Mayorista: Mayoreo Sol.", "")


def test_a_link_pasted_as_the_answer_to_the_price_question_is_opened_and_fills_what_was_empty(scene, opened):
    supplier(scene, "Mayoreo Sol")
    scene.model.will(route(1), reading(**WITHOUT_PRICE))
    asked = scene.say(ASKED)
    assert "precio total" in bodies(asked)
    scene.model.will(route(answers=AP.YES), reading(price=got("48000", "$48,000 MXN"), price_basis="total", supplier=got("Mayoreo Sol")))
    proposed = scene.say(LINK)
    assert opened == [LINK] and "[Enlace: ag00098279-hoteldo.e-agencias.com]" in scene.model.shown[-1]
    assert "Precio: $48,000 MXN" in bodies(proposed) and "Proveedor: Mayoreo Sol" in bodies(proposed)           # the supplier too: it was empty and the page says it


def test_a_page_never_overwrites_what_the_draft_already_had(scene, opened):
    supplier(scene, "Mayoreo Sol")
    scene.model.will(route(1), reading(**dict(WITHOUT_PRICE, destination=got("Cancún"))))
    scene.say(ASKED)
    scene.model.will(route(answers=AP.YES), reading(destination=got("Tulum", "Tulum"), price=got("48000", "$48,000 MXN"), price_basis="total", supplier=got("Mayoreo Sol")))
    proposed = scene.say(LINK)
    assert "Destino: Cancún" in bodies(proposed) and "Tulum" not in bodies(proposed)


def test_a_link_in_an_answer_that_cannot_be_opened_is_said_and_the_question_is_asked_again(scene, monkeypatch):
    def reader(url):
        raise LinkError("la página cargó vacía")
    monkeypatch.setattr(links, "read_link", reader)
    supplier(scene, "Mayoreo Sol")
    scene.model.will(route(1), reading(**WITHOUT_PRICE))
    scene.say(ASKED)
    scene.model.will(route(answers=AP.YES), reading())
    again = scene.say(LINK)
    assert "No pude abrir el enlace de ag00098279-hoteldo.e-agencias.com: la página cargó vacía." in bodies(again) and "precio total" in bodies(again)


def test_a_link_as_the_answer_to_a_name_is_not_opened_because_a_name_is_taken_as_typed(scene, opened):
    scene.model.will(route(1), reading(**dict(FULL, client_name=NONE)))
    asked = scene.say(MESSAGE.replace("Cotización para Julián Rivas Carmona", "Cotización"))
    assert "pasajero" in bodies(asked).lower() or "nombre" in bodies(asked).lower()
    scene.model.will(route(answers=AP.YES))
    scene.say(LINK)
    assert opened == []


def test_correcting_never_opens_a_link_a_page_would_overwrite_the_whole_draft(scene, opened):
    supplier(scene, "Mayoreo Sol")
    scene.model.will(route(1), reading(**FULL))
    sent = scene.say(MESSAGE)
    scene.say(button=proposal_button(sent, "fix"))
    scene.model.will(route(answers=AP.YES), reading(price=got("52000", "52,000"), price_basis="total"))
    scene.say(f"el precio total es 52,000 {LINK}")
    assert opened == []


def test_a_link_as_the_answer_to_a_question_about_ONE_field_is_opened_too_and_the_page_is_part_of_what_the_model_reads(scene, opened):
    supplier(scene, "Mayoreo Sol")
    scene.model.will(route(1), reading(**dict(FULL, price=NONE, price_basis="unknown")))                   # only the price is missing: a question about one field
    asked = scene.say(MESSAGE.replace("Precio total $48,000 MXN. ", ""))                                    # the supplier IS in the message: the price is the only thing missing
    assert "precio total" in bodies(asked) and "proveedor" not in bodies(asked).lower()
    scene.model.will(route(answers=AP.YES), reading(price=got("48000", "$48,000 MXN"), price_basis="total"))
    proposed = scene.say(LINK)
    assert opened == [LINK] and "Precio total del viaje: " in scene.model.shown[-1] and "[Enlace: ag00098279-hoteldo.e-agencias.com]" in scene.model.shown[-1]
    assert "Precio: $48,000 MXN" in bodies(proposed)
