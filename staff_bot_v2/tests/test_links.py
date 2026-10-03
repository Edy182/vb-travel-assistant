# -*- coding: utf-8 -*-
"""Reading the link of a wholesaler's quote (document 35): which links are opened (the allowlist), what the client of the renderer does with each answer, and how the registration uses the page."""
import pytest
import requests

from staff_bot_v2 import links
from staff_bot_v2.links import LinkError

HOTELDO = "https://ag00098279-hoteldo.e-agencias.com/quotations/PR555b90a0abc"


@pytest.fixture(autouse=True)
def default_list(monkeypatch):
    monkeypatch.delenv("LINK_ALLOWED_HOSTS", raising=False)


# --- which links are opened ---

@pytest.mark.parametrize("url", [
    HOTELDO,
    "https://portal.azabache.travel/cotizacion/123",
    "https://xiinbal.paquetedinamico.com/x?token=abc",
    "https://panel.euromundo.com.mx/q/9",
    "https://agencia.expediataap.com/itinerary/1",
])
def test_the_links_of_the_listed_portals_are_opened(url):
    assert links.clean_url(url) == url


@pytest.mark.parametrize("url", [
    "http://ag1-hoteldo.e-agencias.com/q/1",                      # not https
    "https://e-agencias.com/q/1",                                  # the bare domain of a dotted entry is not a subdomain of it
    "https://evil-e-agencias.com/q/1",                             # ends like it but is another domain
    "https://e-agencias.com.evil.example/q/1",                     # starts like it
    "https://ag1-hoteldo.e-agencias.com@evil.example/q/1",         # the host is what is after the @
    "https://user:pass@ag1-hoteldo.e-agencias.com/q/1",            # credentials in the address
    "https://ag1-hoteldo.e-agencias.com:8443/q/1",                 # an odd port
    "https://portal.azabache.travel.evil.example/",
    "https://evil.example/portal.azabache.travel",
    "https://127.0.0.1/",
    "https://169.254.169.254/latest/meta-data/",
    "https://localhost/",
    "https://web.railway.internal/",
    "ftp://ag1-hoteldo.e-agencias.com/q/1",
    "https://ag1-hoteldo.e-agencias.com/" + "a" * links.MAX_URL_CHARS,
])
def test_anything_else_is_not(url):
    assert links.clean_url(url) is None


def test_the_trailing_punctuation_of_a_sentence_is_not_part_of_the_link():
    assert links.clean_url(HOTELDO + ").") == HOTELDO


def test_the_list_can_be_replaced_with_a_variable_and_an_empty_one_opens_nothing(monkeypatch):
    monkeypatch.setenv("LINK_ALLOWED_HOSTS", "otro.example.com, .mayorista.mx")
    assert links.clean_url("https://otro.example.com/a") and links.clean_url("https://x.mayorista.mx/a") and links.clean_url(HOTELDO) is None
    monkeypatch.setenv("LINK_ALLOWED_HOSTS", "")
    assert links.clean_url(HOTELDO) is None


def test_the_addresses_of_a_message_are_found_once_each_in_order_and_what_is_left_is_the_message():
    text = f"mira {HOTELDO}, y también https://evil.example/x y otra vez {HOTELDO}."
    assert links.urls_in(text) == [HOTELDO, "https://evil.example/x"]
    assert links.without_urls(text) == "mira y también y otra vez"                                # the punctuation that touched a link goes with it
    assert links.urls_in("") == [] and links.urls_in(None) == [] and links.without_urls(None) == ""


# --- what the registration is given ---

def test_the_listed_links_of_a_message_are_opened_and_each_one_that_cannot_be_read_becomes_a_note():
    opened = []

    def reader(url):
        opened.append(url)
        if "azabache" in url:
            raise LinkError("la página cargó vacía")
        return links.Page(links.host_of(url), "Hotel Sol 48,000 MXN")

    text = f"{HOTELDO} https://portal.azabache.travel/q/1 https://evil.example/x"
    pages, notes = links.open_links(text, reader=reader)
    assert pages == [links.Page("ag00098279-hoteldo.e-agencias.com", "Hotel Sol 48,000 MXN")]
    assert opened == [HOTELDO, "https://portal.azabache.travel/q/1"]                       # the third is over the limit AND not listed: never opened
    assert notes == ["No pude abrir el enlace de portal.azabache.travel: la página cargó vacía."]


def test_a_link_to_a_site_that_is_not_listed_is_said_and_never_given_to_the_reader():
    def reader(url):
        raise AssertionError("must not be opened")
    pages, notes = links.open_links("https://evil.example/x", reader=reader)
    assert pages == [] and notes == ["No abro el enlace de evil.example: solo abro los de los portales de mayoristas autorizados."]


def test_at_most_two_links_are_looked_at_per_message():
    many = " ".join(f"https://a{i}-hoteldo.e-agencias.com/q" for i in range(5))
    seen = []
    links.open_links(many, reader=lambda url: seen.append(url) or links.Page("h", "t"))
    assert len(seen) == links.MAX_LINKS == 2


def test_the_material_of_a_page_says_its_host_then_the_brand_of_its_logo_when_there_is_one_then_its_text():
    page = links.Page("ag1-hoteldo.e-agencias.com", "Cotización\nCancún")
    assert links.as_material(page, "HotelDO") == "[Enlace: ag1-hoteldo.e-agencias.com]\nMayorista (logo de la página): HotelDO\nCotización\nCancún"
    assert links.as_material(page) == "[Enlace: ag1-hoteldo.e-agencias.com]\nCotización\nCancún"


# --- the client of the renderer ---

class Answer:
    def __init__(self, status, body):
        self.status_code, self._body = status, body

    def json(self):
        if self._body is None:
            raise ValueError("no json")
        return self._body


class Session:
    def __init__(self, answer=None, error=None):
        self.answer, self.error, self.sent = answer, error, []

    def post(self, url, json, headers, timeout):
        self.sent.append((url, json, headers, timeout))
        if self.error:
            raise self.error
        return self.answer


@pytest.fixture
def renderer(monkeypatch):
    monkeypatch.setenv("RENDERER_URL", "https://renderer.internal/")
    monkeypatch.setenv("RENDERER_SECRET", "s3cret")


def test_the_renderer_is_called_with_the_secret_and_a_timeout_and_its_text_is_returned(renderer):
    session = Session(Answer(200, {"text": "  Hotel Sol  "}))
    assert links.read_link(HOTELDO, session=session) == links.Page("ag00098279-hoteldo.e-agencias.com", "Hotel Sol", None)
    assert session.sent == [("https://renderer.internal/render", {"url": HOTELDO}, {"X-Renderer-Secret": "s3cret"}, links.CALL_TIMEOUT_SECONDS)]


@pytest.mark.parametrize("answer, said", [
    (Answer(200, {"text": "   "}), "la página cargó vacía"),
    (Answer(422, {"error": "empty"}), "la página cargó vacía"),
    (Answer(503, {"error": "busy"}), "el lector de páginas está ocupado; inténtalo en un momento"),
    (Answer(502, {"error": "redirected"}), "la página me mandó a otro sitio"),
    (Answer(502, {"error": "unreachable"}), "la página no abrió"),
    (Answer(400, {"error": "not_allowed"}), "ese portal no está en la lista de los que abro"),
    (Answer(403, {"error": "forbidden"}), "no pude leer la página"),
    (Answer(500, None), "no pude leer la página"),
])
def test_every_answer_of_the_renderer_becomes_a_phrase_for_the_person(renderer, answer, said):
    with pytest.raises(LinkError) as raised:
        links.read_link(HOTELDO, session=Session(answer))
    assert str(raised.value) == said


def test_a_renderer_that_does_not_answer_is_a_phrase_not_a_crash(renderer):
    with pytest.raises(LinkError, match="no respondió"):
        links.read_link(HOTELDO, session=Session(error=requests.ConnectionError("down")))


def test_without_a_renderer_configured_nothing_is_called_and_the_person_is_told(monkeypatch):
    monkeypatch.delenv("RENDERER_URL", raising=False)
    monkeypatch.delenv("RENDERER_SECRET", raising=False)
    with pytest.raises(LinkError, match="todavía no puedo abrir enlaces"):
        links.read_link(HOTELDO, session=Session(error=AssertionError("must not be called")))


PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 40


def test_the_picture_of_the_top_of_the_page_comes_with_the_text_when_it_is_a_png(renderer):
    import base64
    page = links.read_link(HOTELDO, session=Session(Answer(200, {"text": "Hotel Sol", "picture": base64.b64encode(PNG).decode()})))
    assert page.picture == PNG


@pytest.mark.parametrize("picture", [None, "", "no es base64 !!", "aGVsbG8=", "A" * 8])
def test_a_picture_that_is_not_a_png_is_dropped_and_the_text_is_still_read(renderer, picture):
    page = links.read_link(HOTELDO, session=Session(Answer(200, {"text": "Hotel Sol", "picture": picture})))
    assert page.text == "Hotel Sol" and page.picture is None


def test_a_picture_over_the_limit_is_dropped(renderer):
    import base64
    big = PNG + b"0" * links.MAX_PICTURE_BYTES
    assert links.read_link(HOTELDO, session=Session(Answer(200, {"text": "t", "picture": base64.b64encode(big).decode()}))).picture is None
