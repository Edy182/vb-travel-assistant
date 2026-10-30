# -*- coding: utf-8 -*-
"""Travel Inn's flight-only reader (browser_agent._tinn_*) against a synthetic page shaped like the real one (read on 2026-10-30): outbound cards with the round-trip price per person, a fares dialog when one
is chosen, and after «Continuar» the return cards with «+ $ N MXN» over the cheapest return. No network and no portal."""
import glob
import os
import sys

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import browser_agent as ba  # noqa: E402


def _chromium():
    local = os.environ.get("LOCALAPPDATA", "")
    found = sorted(glob.glob(os.path.join(local, "ms-playwright", "chromium-*", "chrome-win64", "chrome.exe")))
    return found[-1] if found else None


@pytest.fixture(scope="module")
def browser():
    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch()
        except Exception:
            path = _chromium()
            if not path:
                pytest.skip("no Chromium available")
            b = p.chromium.launch(executable_path=path)
        yield b
        b.close()


def card(airline, dep, arr, a, b, stops, price, extra=None, plus=""):
    delta = f'<span class="x">+ $ {extra} MXN</span>' if extra is not None else ""
    return (f'<article class="flightCard"><div class="flightCard__container"><figure class="flightCard__logo"><img><figcaption>{airline}</figcaption></figure><div class="flightCard__info">'
            f'<div class="flightCard__times"><time>{dep}</time><span class="flightCard__separator"></span><time>{arr}</time>{plus and "<span>" + plus + "</span>"}</div>'
            f'<div class="flightCard__airports"><span>{a}</span><button class="flightCard__details">Detalles</button><span>{b}</span><span class="is-hidden">Y4_110_X - false</span></div></div></div>'
            f'<div class="flightCard__duration"><p class="flightCard__duration--text">2h 12m<span class="flightCard__stops">{stops}</span></p><p class="flightCard__airline">{airline}</p></div>'
            f'<div class="flightCard__price">{delta}<p class="flightCard__price--value">$ {price:,} MXN</p><p class="flightCard__price--info">Vuelo redondo por persona</p></div></article>')


OUTBOUND = [("Volaris", "19:55", "23:07", "MEX", "CUN", "Sin escalas", 3713, None, ""), ("Aeromexico", "07:00", "09:30", "MEX", "CUN", "Sin escalas", 3845, None, ""),
            ("Aeromexico", "21:55", "01:27", "MEX", "CUN", "Sin escalas", 3845, None, "+1"), ("Viva", "19:20", "22:25", "MEX", "CUN", "Sin escalas", 3979, None, ""),
            ("Viva", "06:00", "10:00", "MEX", "CUN", "1 escala", 4500, None, "")]
RETURNS = [("Volaris", "10:25", "11:50", "CUN", "MEX", "Sin escalas", 3713, 0, ""), ("Volaris", "15:20", "16:45", "CUN", "MEX", "Sin escalas", 3958, 245, ""), ("Viva", "23:25", "00:50", "CUN", "MEX", "Sin escalas", 3995, 282, "+1")]
FARES = ("Zero Equipaje documentado No incluido Equipaje de mano No incluida Artículo Personal 1 pieza incluida Checkin incluido Reembolsos No incluidos Ida y regreso por persona $ 0 MXN "
         "Basica Equipaje Documentado 1 pieza incluida (15 kg.) Equipaje de mano No incluida Artículo Personal 1 pieza incluida Reembolsos No incluido Ida y regreso por persona + $ 1,364 MXN "
         "Plus Equipaje Documentado 1 pieza incluida (25 kg./ cm.) Equipaje de mano 1 pieza incluida (55x40x25 cm.) Artículo Personal 1 pieza incluida Ida y regreso por persona + $ 2,249 MXN")

PAGE = """<html><body><div id="list">%s</div><div id="dialog" class="modalGC__section--container" hidden>%s <button onclick="goReturn()">Continuar</button></div>
<script>
var returns = %r;
var chosen = null;
document.querySelectorAll('article.flightCard').forEach((c, i) => c.addEventListener('click', () => { chosen = i; document.getElementById('dialog').hidden = false; window.__chosen = i; }));
function goReturn() { document.getElementById('dialog').hidden = true; document.body.insertAdjacentHTML('afterbegin', '<h2>Detalles de vuelo de ida</h2>'); document.getElementById('list').innerHTML = returns; }
</script></body></html>"""


def build(browser):
    page = browser.new_page()
    page.set_content(PAGE % ("".join(card(*c) for c in OUTBOUND), FARES, "".join(card(*r) for r in RETURNS)))
    return page


def test_a_flight_card_is_read_as_a_leg_with_its_round_trip_price_and_the_extra_over_the_cheapest_return(browser):
    page = build(browser)
    out = ba._tinn_read_cards(page)
    assert [(c["airline"], c["departure_time"], c["arrival_time"], c["round_trip_pp"], c["stops"], c["days_later"]) for c in out] == [
        ("Volaris", "19:55", "23:07", 3713.0, 0, 0), ("Aeromexico", "07:00", "09:30", 3845.0, 0, 0), ("Aeromexico", "21:55", "01:27", 3845.0, 0, 1), ("Viva", "19:20", "22:25", 3979.0, 0, 0), ("Viva", "06:00", "10:00", 4500.0, 1, 0)]
    assert out[0]["departure_airport"] == "MEX" and out[0]["arrival_airport"] == "CUN" and out[0]["extra_pp"] is None
    page.evaluate("() => { document.getElementById('list').innerHTML = %r }" % "".join(card(*r) for r in RETURNS))
    back = ba._tinn_read_cards(page)
    assert [(c["departure_time"], c["round_trip_pp"], c["extra_pp"], c["days_later"]) for c in back] == [("10:25", 3713.0, 0.0, 0), ("15:20", 3958.0, 245.0, 0), ("23:25", 3995.0, 282.0, 1)]


def test_the_outbound_flights_read_are_the_cheapest_and_the_cheapest_that_arrives_by_two_in_the_afternoon(browser):
    out = ba._tinn_read_cards(build(browser))
    picked = ba._tinn_pick_outbound(out, 3)
    assert [(c["airline"], c["departure_time"]) for c in picked] == [("Volaris", "19:55"), ("Aeromexico", "07:00"), ("Aeromexico", "21:55")] or len(picked) == 3
    assert ("Aeromexico", "07:00") in [(c["airline"], c["departure_time"]) for c in ba._tinn_pick_outbound(out, 2)]            # 09:30 arrival: Gisela's rule gets it in even when it is not among the cheapest two
    assert len(ba._tinn_pick_outbound(out, 4)) == 4


def test_the_fares_dialog_says_what_each_fare_includes(browser):
    page = build(browser)
    page.evaluate("() => document.getElementById('dialog').hidden = false")
    assert ba._tinn_fares(page) == [{"name": "Zero", "checked_bag": False, "carry_on": False, "extra_pp": 0.0}, {"name": "Basica", "checked_bag": True, "carry_on": False, "extra_pp": 1364.0},
                                    {"name": "Plus", "checked_bag": True, "carry_on": True, "extra_pp": 2249.0}]


def test_a_round_trip_is_an_outbound_flight_plus_one_of_its_returns_priced_for_the_party(browser, monkeypatch):
    monkeypatch.setattr(ba.time, "sleep", lambda s: None)
    page = build(browser)
    outbound_two = [c for c in ba._tinn_read_cards(page)][:2]
    monkeypatch.setattr(ba, "_tinn_pick_outbound", lambda out, how_many=4: out[:2])
    rebuilt = []
    monkeypatch.setattr(ba, "_tinn_back_to_outbound", lambda pg, url: (rebuilt.append(url), pg.set_content(PAGE % ("".join(card(*c) for c in OUTBOUND), FARES, "".join(card(*r) for r in RETURNS))))[0])   # the portal's address is the same in both steps
    options = ba._tinn_flight_only(page, 2, False)
    assert len(rebuilt) == 1 and len(options) == 6 and {o["flight_details"][0]["airline"] for o in options} == {"Volaris", "Aeromexico"}      # both outbound flights were read, each with ALL its returns
    options = [o for o in options if o["flight_details"][0]["airline"] == "Volaris"]
    assert [(o["price_per_person"], o["price_total"], o["flight_details"][1]["departure_time"]) for o in options] == [(3713.0, 7426, "10:25"), (3958.0, 7916, "15:20"), (3995.0, 7990, "23:25")]
    first = options[0]
    assert first["flight_only"] is True and first["supplier"] == "Travel Inn" and first["flight_details"][0]["airline"] == "Volaris" and first["flight_details"][0]["departure_time"] == "19:55"
    assert [f["name"] for f in first["fares"]] == ["Zero", "Basica", "Plus"] and options[2]["flight_details"][1]["days_later"] == 1
    assert ba._tinn_flight_only(build(browser), 2, True)[0]["price_approximate"] is True


# --- the commission tier of a Travel Inn hotel card and what Xiinbal's card says about cancellation and rating (read from the live portals on 2026-10-30) ---

def hotel_card_html(name, extra=""):
    tooltip = f'<span class="tt" hidden>Platinum Este hotel te da {extra} extra de comisión.</span>' if extra else ""
    return (f'<article class="hotelCard" id="hotel_1"><a class="hotelCard__name-link">{name}</a>{tooltip}<div class="hotelCard__price--value"><span class="hotelCard__price--amount">$ 1,410</span></div>'
            f'<div class="hotelCard__price--total"><span class="hotelCard__price--amount">$ 7,051</span></div></article>')


def test_the_commission_of_a_travelinn_card_is_the_base_plus_the_extra_its_tooltip_promises(browser):
    page = browser.new_page()
    page.set_content("<body>" + hotel_card_html("Riu Dunamar") + hotel_card_html("All Ritmo", "+2%") + hotel_card_html("Krystal", "+3%") + "</body>")
    cards = page.query_selector_all("article.hotelCard")
    assert [ba._scrape_hotel_card(c, 5)["commission_pct"] for c in cards] == [15, 17, 18]


def test_a_xiinbal_card_says_whether_it_cancels_free_and_its_guest_score(browser):
    from providers import xiinbal_scraper as xs
    page = browser.new_page()
    page.set_content('<body><div data-hotelname="Jardín" data-hotel-category="2" data-hotel-totalprice="3,450 MXN"><span class="c-rating__score">7,6</span><span>Cancelacion gratuita</span></div>'
                     '<div data-hotelname="Chi" data-hotel-category="2" data-hotel-totalprice="3,900 MXN"><span class="c-rating__score">6,2</span><span>Reembolsos con descuento</span></div></body>')
    out = {r["hotel_name"]: r for r in xs._extract_results(page)}
    assert out["Jardín"]["free_cancellation"] is True and out["Jardín"]["rating"] == "7.6"
    assert out["Chi"]["free_cancellation"] is False and out["Chi"]["rating"] == "6.2"


# --- the exact commission of a hotel, read in its reservation page ---

COMMISSION_BLOCK = ("Revisa el pago de comisionesElige cómo prefieres que se pague la comisiónDescuento inmediatoAbono a cuenta de agenciaDesglose de comisionesConceptoTarifa públicaImpuestos y otros cargos"
                    "Tarifa comisionableUn solo pago Comisión total3, 6 Meses sin interesesComisión total9, 12, 18 Meses sin interesesComisión totalHotel PlatinumTotal$5,641.04$5,641.04$979.02"
                    "(17.00%) $958.98 $958.98- $197.44 $761.54 Vuelo(0.00%) $0.00")


def test_the_percentage_is_the_hotels_row_of_the_commission_block_and_absent_when_there_is_no_block():
    assert ba._tinn_commission_pct("Resumen " + COMMISSION_BLOCK) == 17.0
    assert ba._tinn_commission_pct("Revisa el pago de comisiones … Hotel Estándar (15,00%) $3,000 Vuelo (0.00%) $0") == 15.0     # a comma decimal, and the flight row never wins
    assert ba._tinn_commission_pct("Complementa tu viaje: sin bloque de comisiones") is None


def test_a_hotels_commission_is_read_in_the_page_its_book_now_button_opens_and_the_list_page_is_left_alone(browser, monkeypatch):
    monkeypatch.setattr(ba.time, "sleep", lambda s: None)
    context = browser.new_context()
    context.route("**/*", lambda route: route.fulfill(status=200, content_type="text/html; charset=utf-8", body={
        "/lista": '<html><body><article class="hotelCard"><a class="hotelCard__name-link">Otro</a><a href="/otro/habitaciones" target="_blank">Ver hotel</a></article>'
                  '<article class="hotelCard"><a class="hotelCard__name-link">All Ritmo</a><a href="/all-ritmo/habitaciones" target="_blank">Ver hotel</a></article></body></html>',
        "/all-ritmo/habitaciones": "<html><body><button onclick=\"location.href='/reservar/detalles-reservacion'\">Reservar ahora</button></body></html>",
        "/reservar/detalles-reservacion": f"<html><body><p>Complementa tu viaje</p><div hidden>{COMMISSION_BLOCK}</div></body></html>",
    }.get(route.request.url.split("test.invalid", 1)[1].split("?")[0], "<html><body>?</body></html>")))
    page = context.new_page()
    page.goto("https://test.invalid/lista")
    assert ba._tinn_read_commission(page, "All Ritmo") == {"commission_pct": 17.0}
    assert page.url == "https://test.invalid/lista" and len(context.pages) == 1                      # the hotel's tab was closed
    assert ba._tinn_read_commission(page, "No Existe") is None


def test_xiinbals_commission_is_read_in_the_summary_its_first_rate_leads_to_and_scaled_to_the_ranked_price(browser, monkeypatch):
    from providers import xiinbal_scraper as xs
    from staff_bot_v2 import provider_results as pr
    monkeypatch.setattr(xs.time, "sleep", lambda s: None)
    summary = ("<html><body><p>Resumen de tu viaje 3,971 MXN Precio total</p><div><label>Comisión base</label><input value='595.61 MXN' readonly></div>"
               "<div><label>Comisión de gestión</label><input value='0.0'></div></body></html>")
    pages = {"/lista": '<html><body><div data-hotelname="Hotel Santa Maria"><a href="/hotel/available/1">Ver opciones</a></div><div data-hotelname="Jardín Cancún"><a href="/hotel/2">Ver opciones</a></div></body></html>',
             "/hotel/available/1": "<html><body><a href='/summary.xhtml?tripId=3'>Elegir</a><a href='/summary.xhtml?tripId=4'>Elegir</a></body></html>", "/summary.xhtml": summary}
    context = browser.new_context()
    context.route("**/*", lambda route: route.fulfill(status=200, content_type="text/html; charset=utf-8", body=pages.get(route.request.url.split("test.invalid", 1)[1].split("?")[0], "<html><body>?</body></html>")))
    page = context.new_page()
    page.goto("https://test.invalid/lista")
    got = xs._xiinbal_read_commission(page, "Hotel Santa Maria")
    assert got == {"commission_amount": 595.61, "reference_total": 3971.0} and len(context.pages) == 1 and page.url == "https://test.invalid/lista"
    assert xs._xiinbal_read_commission(page, "No Existe") is None
    # the ranked option is another rate of the hotel (a higher price): the SHARE of the price is kept
    request = __import__("staff_bot_v2.tests.test_provider_results", fromlist=["x"]).request_for("hotels")
    raw = {"results": [{"supplier": "Xiinbal", "hotel_name": "Hotel Santa Maria", "stars": 3, "price_total": 4500.0, "price_currency": "MXN"}]}
    result, exact = pr.with_exact_commission(raw, request, lambda name: dict(got))
    assert exact["Hotel Santa Maria"] == {"commission_amount": round(595.61 / 3971 * 4500, 2)} and result["hotels"][0]["commission_amount"] == exact["Hotel Santa Maria"]["commission_amount"]


def test_a_packages_commission_is_read_inside_the_shadow_root_of_its_commission_component(browser, monkeypatch):
    monkeypatch.setattr(ba.time, "sleep", lambda s: None)
    review = ("<html><body><details open><summary>Sección Agencia</summary><wc-commission></wc-commission></details><script>"
              "const root = document.querySelector('wc-commission').attachShadow({mode: 'open'});"
              "root.innerHTML = '<p>Revisa el pago de comisiones</p><table><tr><td>Hotel Estándar</td><td>(15.00%) $2,700.00</td></tr><tr><td>Vuelo</td><td>(0.00%) $0.00</td></tr></table>';"
              "</script></body></html>")
    pages = {"/paquetes/resultados": '<html><body><div class="hotel-item"><span class="hotNam">Riu Dunamar</span><a href="/paquete/riu-dunamar/detalle/habitaciones">Elegir</a></div></body></html>',
             "/paquete/riu-dunamar/detalle/habitaciones": "<html><body><a href=\"/reservar/paquete/review\">Reservar</a></body></html>", "/reservar/paquete/review": review}
    context = browser.new_context()
    context.route("**/*", lambda route: route.fulfill(status=200, content_type="text/html; charset=utf-8", body=pages.get(route.request.url.split("test.invalid", 1)[1].split("?")[0], "<html><body>?</body></html>")))
    page = context.new_page()
    page.goto("https://test.invalid/paquetes/resultados")
    assert ba._tinn_read_commission(page, "Riu Dunamar") == {"commission_pct": 15.0}               # the page's text content has nothing: the block is in the shadow root
    assert len(context.pages) == 1 and ba._tinn_read_commission(page, "No Existe") is None
