# -*- coding: utf-8 -*-
"""The link of a wholesaler's quote inside a registration (document 35): the page is read as text next to what the person wrote, a link that cannot be read is said, a link of an unlisted site is never opened, and the links inside an uploaded chat are
plain text. The model is a script; the renderer is a function: what the model DOES with a page is measured with the real one (`conversations_real.py`)."""
from datetime import date

import pytest

from staff_bot_v2 import links, register_flow
from staff_bot_v2.links import LinkError
from staff_bot_v2.operation_data import Kind
from staff_bot_v2.tests.test_register_flow import FULL, MESSAGE, conn, got, reading, route, supplier  # noqa: F401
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
    scene.model.will(route(1), BrandOutput(brand="HotelDO"), reading(**dict(FULL, supplier=got("HotelDO"))))
    sent = scene.say(f"registra esta cotización {LINK}")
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
