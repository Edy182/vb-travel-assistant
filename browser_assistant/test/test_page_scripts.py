# -*- coding: utf-8 -*-
"""`page_scripts.js` run in a real Chromium against a synthetic page shaped like HotelDO's result cards.
No network and no portal: the fixture only has the class names the extractor reads (taken from providers/hoteldo_scraper.py)."""
import glob
import json
import os
import pathlib

import pytest

playwright_sync = pytest.importorskip("playwright.sync_api")

SCRIPT = pathlib.Path(__file__).resolve().parents[1] / "page_scripts.js"

CARDS = """
<div class="results-cluster-container accommodation-cluster">
  <span class="primary-tag-text">All inclusive</span>
  <h2 class="accommodation-name -has-preferential-icon">Riu Ventura - All Inclusive</h2>
  <span class="rating-text -eva-3-bold">8.9</span>
  <span class="-eva-3-mr-xsm location">Cancún, Plaza. A 11.43 km del centro</span>
  <i class="eva-3-icon-star-filled"></i><i class="eva-3-icon-star-filled"></i><i class="eva-3-icon-star-filled"></i><i class="eva-3-icon-star-filled"></i>
  <span class="list-item-text">Cancelación gratis</span>
  <span class="label-text">- 45 %</span>
  <p class="first-message">5 noches, 2 personas</p>
  <span class="tax-message">Impuestos incluidos</span>
  <p class="from-label">Desde</p>
  <span class="currency">MXN$</span><span class="base-price-value">26,004</span>
  <p class="revenue-message">Tu Comisión</p><span class="currency">MXN$</span><span class="revenue-value">4,953</span>
  <p class="final-client-label">Final cliente</p><span class="currency">MXN$</span><span class="main-value">30,957</span>
</div>
<div class="results-cluster-container accommodation-cluster">
  <span class="sponsored-label">Anuncio</span>
  <h2 class="accommodation-name">Hotel Solo Cuarto</h2>
  <p class="first-message">5 noches, 2 personas</p>
  <span class="tax-message">Impuestos incluidos</span>
  <span class="base-price-value">5,000</span><span class="revenue-value">800</span><span class="main-value">5,800</span>
</div>
<div class="accommodation-cluster">
  <h2 class="accommodation-name">Hotel Diseño Viejo</h2>
  <span class="mealplan">Desayuno incluido</span>
  <span class="tertiary-price">Final 3 personas MXN$ 29,945</span>
</div>
<div class="results-cluster-container accommodation-cluster"><h2 class="accommodation-name">Riu Ventura - All Inclusive</h2><span class="main-value">1</span></div>
<div class="results-cluster-container accommodation-cluster"><h2 class="accommodation-name">Hotel Sin Precio</h2></div>
"""


def _chromium_path():
    local = os.environ.get("LOCALAPPDATA", "")
    found = sorted(glob.glob(os.path.join(local, "ms-playwright", "chromium-*", "chrome-win64", "chrome.exe")))
    return found[-1] if found else None


@pytest.fixture(scope="module")
def browser():
    with playwright_sync.sync_playwright() as p:
        try:
            b = p.chromium.launch()
        except Exception:
            path = _chromium_path()
            if not path:
                pytest.skip("no Chromium available for Playwright")
            b = p.chromium.launch(executable_path=path)
        yield b
        b.close()


def _page(browser, body):
    page = browser.new_page()
    page.set_content(f"<html><body>{body}</body></html>")
    page.add_script_tag(path=str(SCRIPT.parent / "lib.js"))   # the page scripts take the portal's selectors from VoyageLib (the manifest loads lib.js first)
    page.add_script_tag(path=str(SCRIPT))
    return page


def test_a_card_that_only_offers_options_with_free_cancellation_is_not_a_price_with_free_cancellation(browser):
    card = lambda tag: f'<div class="accommodation-cluster"><h2 class="accommodation-name">Hotel {tag[:6]}</h2><span class="list-item-text">{tag}</span><span class="currency">MXN$</span><span class="main-value">9,671</span></div>'   # noqa: E731
    page = _page(browser, card("Opciones con cancelación gratis") + card("Reserva flexible") + card("Cancelación gratis"))
    out = page.evaluate("VoyagePage.waitAndExtract(3000)")
    assert [(h["hotel_name"], h["free_cancellation"]) for h in out["hotels"]] == [("Hotel Opcion", False), ("Hotel Reserv", True), ("Hotel Cancel", True)]


def test_it_reads_the_real_card_layout_once_per_hotel_and_skips_cards_without_a_price(browser):
    page = _page(browser, CARDS)
    out = page.evaluate("VoyagePage.waitAndExtract(3000)")
    assert out["ok"] is True
    by_name = {h["hotel_name"]: h for h in out["hotels"]}
    assert set(by_name) == {"Riu Ventura - All Inclusive", "Hotel Solo Cuarto", "Hotel Diseño Viejo"}   # the duplicate name and the card with no price are dropped
    riu = by_name["Riu Ventura - All Inclusive"]
    assert (riu["price_client"], riu["price_base"], riu["commission_amount"]) == (30957.0, 26004.0, 4953.0)   # Final cliente = base + the agency's commission
    assert riu["price_base"] + riu["commission_amount"] == riu["price_client"]
    assert (riu["board"], riu["stars"], riu["nights"], riu["people"], riu["taxes_included"], riu["free_cancellation"], riu["discount"], riu["sponsored"]) == ("Todo Incluido", 4, 5, 2, True, True, "- 45 %", False)
    assert riu["rating"] == "8.9" and riu["price_currency"] == "MXN"
    room_only = by_name["Hotel Solo Cuarto"]
    assert (room_only["board"], room_only["sponsored"], room_only["free_cancellation"]) == ("", True, False)   # no plan tag: left empty, not guessed
    old = by_name["Hotel Diseño Viejo"]
    assert (old["price_client"], old["price_base"], old["board"]) == (29945.0, 0, "Desayuno")   # the older layout still reads, with no base price


PACKAGE_CARD = """
<div class="results-cluster-container accommodation-cluster">
  <span class="primary-tag-text">All inclusive</span>
  <h2 class="accommodation-name -has-preferential-icon">Riu Dunamar - All Inclusive</h2>
  <span class="product-message">Vuelo + Alojamiento</span>
  <p class="first-message">Precio final por persona</p>
  <span class="tax-message">Incluye impuestos, tasas y cargos</span>
  <span class="base-price-value">13,309</span><span class="revenue-value">4,080</span><span class="main-value">17,389</span>
</div>
"""


def test_a_package_card_is_priced_per_person_and_says_so(browser):
    page = _page(browser, PACKAGE_CARD)
    hotel = page.evaluate("VoyagePage.waitAndExtract(3000)")["hotels"][0]
    assert (hotel["price_basis"], hotel["product"], hotel["taxes_included"]) == ("per_person", "Vuelo + Alojamiento", True)
    assert (hotel["price_client"], hotel["price_base"], hotel["commission_amount"]) == (17389.0, 13309.0, 4080.0)


FLIGHT_HEADER = """
<div class="route" style="display:flex;gap:4px"><img class="airline-icon" alt="Aeroméxico" src="airline/AM"><span>MEX</span><b>21:00</b><span class="stops">Directo<i></i></span><span>CUN</span><b>00:32</b><sup>+1</sup></div>
<div class="route" style="display:flex;gap:4px"><img class="airline-icon" alt="Aeroméxico" src="airline/AM"><span>CUN</span><b>06:04</b><span class="stops">Directo<i></i></span><span>MEX</span><b>07:40</b></div>
<div class="luggage-item-title">Incluye una mochila o bolsa</div><div class="luggage-item-title">No incluye equipaje de mano</div><div class="luggage-item-title">No incluye equipaje para documentar</div>
<div class="luggage-item-title">Incluye una mochila o bolsa</div><div class="luggage-item-title">No incluye equipaje de mano</div><div class="luggage-item-title">No incluye equipaje para documentar</div>
"""


def test_the_flight_header_of_a_package_page_is_read_leg_by_leg_with_its_baggage(browser):
    page = _page(browser, FLIGHT_HEADER + PACKAGE_CARD)
    flight = page.evaluate("VoyagePage.waitAndExtract(3000)")["flight"]
    assert [(l["airline"], l["from"], l["depart"], l["stops"], l["to"], l["arrive"], l["days_later"]) for l in flight] == [
        ("Aeroméxico", "MEX", "21:00", "Directo", "CUN", "00:32", 1),
        ("Aeroméxico", "CUN", "06:04", "Directo", "MEX", "07:40", 0),
    ]
    assert flight[0]["baggage"] == ["Incluye una mochila o bolsa", "No incluye equipaje de mano", "No incluye equipaje para documentar"] == flight[1]["baggage"]


def test_a_hotel_only_page_has_no_flight(browser):
    assert _page(browser, CARDS).evaluate("VoyagePage.waitAndExtract(3000)")["flight"] == []


def test_a_hotel_only_card_is_priced_for_the_whole_stay(browser):
    page = _page(browser, CARDS)
    riu = {h["hotel_name"]: h for h in page.evaluate("VoyagePage.waitAndExtract(3000)")["hotels"]}["Riu Ventura - All Inclusive"]
    assert riu["price_basis"] == "stay_total"


def test_a_page_without_results_says_so_and_gives_a_hint(browser):
    page = _page(browser, "<p>Tu sesión ha expirado, inicia sesión de nuevo</p>")
    out = page.evaluate("VoyagePage.waitAndExtract(700)")
    assert out["ok"] is False and out["reason"] == "no_results" and "sesión ha expirado" in out["hint"]


def test_a_verification_frame_is_reported_and_left_alone(browser):
    page = _page(browser, '<iframe src="about:blank" data-x></iframe>')
    page.evaluate("() => document.querySelector('iframe').setAttribute('src', 'https://geo.captcha-delivery.com/captcha/')")
    out = page.evaluate("VoyagePage.waitAndExtract(700)")
    assert out["ok"] is False and out["reason"] == "challenge"


def test_cards_that_appear_after_the_call_are_picked_up_without_polling(browser):
    page = _page(browser, "<p>cargando</p>")
    page.evaluate("""() => setTimeout(() => {
        document.body.insertAdjacentHTML('beforeend', '<div class="results-cluster-container accommodation-cluster"><h2 class="accommodation-name">Hotel Tardío</h2><span class="main-value">9,999</span></div>');
    }, 300)""")
    out = page.evaluate("VoyagePage.waitAndExtract(5000)")
    assert out["ok"] is True and [h["hotel_name"] for h in out["hotels"]] == ["Hotel Tardío"] and out["hotels"][0]["price_client"] == 9999.0
    assert page.evaluate("VoyagePage.probe().stage").startswith("done")


def test_a_page_that_is_not_the_one_asked_for_is_not_read(browser):
    page = _page(browser, CARDS)   # cards present, but the page's path is not the results path
    out = page.evaluate("VoyagePage.waitAndExtract(700, { expect: '^/trip/' })")
    assert out["ok"] is False and out["reason"] == "wrong_page"
    assert page.evaluate("VoyagePage.waitAndExtract(700, { expect: 'blank' })")["ok"] is True


def test_a_package_page_waits_briefly_for_its_flight_header(browser):
    page = _page(browser, PACKAGE_CARD)
    page.evaluate("""() => setTimeout(() => {
        document.body.insertAdjacentHTML('beforeend', '<div class="route"><img class="airline-icon" alt="Aeroméxico"><span>MEX</span><b>21:00</b><span>Directo</span><span>CUN</span><b>00:32</b></div>');
    }, 400)""")
    out = page.evaluate("VoyagePage.waitAndExtract(3000, { wantFlight: true })")
    assert out["ok"] is True and [l["from"] for l in out["flight"]] == ["MEX"]


def test_a_package_page_without_a_readable_flight_reports_what_it_does_have(browser):
    page = _page(browser, PACKAGE_CARD + '<div class="route">sin logo</div>')
    out = page.evaluate("VoyagePage.waitAndExtract(3000, { wantFlight: true, flightWaitMs: 300 })")
    assert out["ok"] is True and out["flight"] == []
    assert out["flight_debug"] == {"routes": 1, "airline_icons": 0, "luggage": 0, "direct_labels": 0, "path": "blank"}


def test_a_hotel_only_read_has_no_flight_debug(browser):
    out = _page(browser, CARDS).evaluate("VoyagePage.waitAndExtract(3000)")
    assert "flight_debug" not in out


def test_what_the_reader_returns_for_a_package_with_its_flight_is_accepted_by_the_server(browser):
    """The contract between the two sides: the reader's output, as the extension posts it, passes the server's own validation."""
    from staff_bot_v2 import portal_quotes
    page = _page(browser, FLIGHT_HEADER + PACKAGE_CARD)
    out = page.evaluate("VoyagePage.waitAndExtract(3000, { wantFlight: true })")
    clean = portal_quotes.clean_result({"ok": True, "hotels": out["hotels"], "flight": out["flight"]})
    assert clean["hotels"][0]["price_basis"] == "per_person" and [leg["from"] for leg in clean["flight"]] == ["MEX", "CUN"]
    assert clean["flight"][0]["stops"] == "Directo" and clean["flight"][0]["airline"] == "Aeroméxico"


FLIGHT_CLUSTER = """
<div class="cluster-container COMMON">
  <div class="sub-cluster">
    <span data-sfa-id="sense" style="text-transform:uppercase"> Ida </span> <span>jue. 3 dic. 2026</span> <b>MEX</b> <span>Ciudad de México</span> <b>CUN</b> <span>Cancún</span> <span>Equipaje</span>
    <div data-sfa-id="airline-container"> Aeroméxico </div>
    <div><b>20:05</b> <span data-sfa-id="stops-text"> Directo </span> <b>23:38</b> <span>2 h 33 m</span></div>
    <div><b>21:00</b> <span>Directo</span> <b>00:32</b> <sup>+1</sup> <span>2 h 32 m</span></div>
    <i class="backpack-image baggage-icon -INCLUDED"></i><i class="handbag-image baggage-icon NOT-INCLUDED"></i><i class="bag-image baggage-icon NOT-INCLUDED"></i>
  </div>
  <div class="sub-cluster">
    <span data-sfa-id="sense" style="text-transform:uppercase"> Regreso </span> <span>mar. 8 dic. 2026</span> <b>CUN</b> <span>Cancún</span> <b>NLU</b> <span>Ciudad de México</span>
    <div data-sfa-id="airline-container"> Aeroméxico </div>
    <div><b>10:34</b> <span data-sfa-id="stops-text"> 1 Escala </span> <b>11:56</b> <span>2 h 22 m</span></div>
    <i class="backpack-image baggage-icon -INCLUDED"></i><i class="handbag-image baggage-icon -INCLUDED"></i><i class="bag-image baggage-icon NOT-INCLUDED"></i>
  </div>
  <span data-sfa-id="total-desglose-desktop">Precio finalMXN$6,687</span>
</div>
<div class="cluster-container COMMON"><div class="sub-cluster">IDA sin precio</div></div>
"""


def test_a_flight_only_page_is_read_option_by_option_with_the_selected_row_of_each_direction(browser):
    page = _page(browser, FLIGHT_CLUSTER)
    out = page.evaluate("VoyagePage.waitAndExtractFlights(3000)")
    assert out["ok"] is True and out["hotels"] == [] and len(out["flights"]) == 1      # the cluster with no price is skipped
    option = out["flights"][0]
    assert (option["price_total"], option["currency"]) == (6687.0, "MXN")
    ida, vuelta = option["legs"]
    assert (ida["airline"], ida["from"], ida["to"], ida["depart"], ida["arrive"], ida["stops"], ida["days_later"]) == ("Aeroméxico", "MEX", "CUN", "20:05", "23:38", "Directo", 0)   # the first row; «IDA» is not an airport
    assert (vuelta["from"], vuelta["to"], vuelta["depart"], vuelta["arrive"], vuelta["stops"]) == ("CUN", "NLU", "10:34", "11:56", "1 Escala")
    assert ida["baggage"] == ["Mochila"] and vuelta["baggage"] == ["Mochila", "Equipaje de mano"]


def test_a_flight_page_without_cards_says_so(browser):
    out = _page(browser, "<p>No encontramos vuelos</p>").evaluate("VoyagePage.waitAndExtractFlights(700)")
    assert out["ok"] is False and out["reason"] == "no_results"


FILTERABLE_FLIGHT_PAGE = """
<div id="side">
  <label><input type="checkbox" name="inline-filters-stops" value="NA" checked> Todas las escalas</label>
  <label><input type="checkbox" name="inline-filters-stops" value="NONE"> Directo</label>
  <label><input type="checkbox" name="inline-filters-airlines" value="NA" checked> Todas las aerolíneas</label>
  <label><input type="checkbox" name="inline-filters-airlines" value="VB"> Viva</label>
  <label><input type="checkbox" name="inline-filters-airlines" value="AM"> Aeroméxico</label>
  <label><input type="checkbox" name="inline-filters-outboundAirports" value="NLU"> AIFA Felipe Ángeles</label>
</div>
<div id="list"></div>
"""

FILTERABLE_FLIGHT_SCRIPT = """
const CARDS = [
  {airline: "Aeroméxico", stops: "Directo", price: "6,687"}, {airline: "Viva", stops: "Directo", price: "7,472"}, {airline: "Aeroméxico", stops: "1 Escala", price: "8,897"},
];
function draw() {
  const on = (v) => document.querySelector('[value="' + v + '"]').checked;
  const wanted = (c) => !(on("VB") || on("AM")) || (on("VB") && c.airline === "Viva") || (on("AM") && c.airline === "Aeroméxico");
  document.getElementById("list").innerHTML = CARDS.filter((c) => (!on("NONE") || c.stops === "Directo") && wanted(c)).map((c) =>
    '<div class="cluster-container COMMON"><div class="sub-cluster"><span data-sfa-id="sense" style="text-transform:uppercase">Ida</span> <b>MEX</b> <b>CUN</b>' +
    '<div data-sfa-id="airline-container">' + c.airline + '</div><div><b>20:05</b> <span data-sfa-id="stops-text">' + c.stops + '</span> <b>23:38</b></div>' +
    '<i class="backpack-image baggage-icon -INCLUDED"></i></div><span data-sfa-id="total-desglose-desktop">Precio finalMXN$' + c.price + '</span></div>').join("");
}
document.querySelectorAll("input").forEach((i) => i.addEventListener("change", () => setTimeout(draw, 50)));
draw();
"""


def test_the_flight_sidebar_is_ticked_like_a_person_would_and_the_filtered_list_is_what_is_read(browser):
    page = _page(browser, FILTERABLE_FLIGHT_PAGE)
    page.evaluate(FILTERABLE_FLIGHT_SCRIPT)
    out = page.evaluate("VoyagePage.waitAndExtractFlights(3000, {filters: {stops: ['NONE'], airlines: ['Aeroméxico'], outboundAirports: ['TLC']}})")
    assert out["ok"] is True
    assert [(f["legs"][0]["airline"], f["legs"][0]["stops"]) for f in out["flights"]] == [("Aeroméxico", "Directo")]    # the list the portal redrew
    assert out["filtering"]["applied"] == ["NONE", "Aeroméxico"] and out["filtering"]["missing"] == ["TLC"]              # a box that is not there is reported, not guessed


# The real portal shows a loader as soon as a box is ticked and redraws the list about ten seconds later (measured 2026-10-29); here, a second. The old code went on at the first change (the loader itself) and read the old list.
SLOW_FLIGHT_SCRIPT = FILTERABLE_FLIGHT_SCRIPT.replace(
    'document.querySelectorAll("input").forEach((i) => i.addEventListener("change", () => setTimeout(draw, 50)));',
    '''document.querySelectorAll("input").forEach((i) => i.addEventListener("change", () => {
  const loader = document.createElement("div"); loader.className = "loader-modal-content"; loader.textContent = "Cargando"; document.body.appendChild(loader);
  setTimeout(() => { draw(); loader.remove(); }, 1200);
}));''')


def test_the_filtered_list_is_read_after_the_portals_loader_goes_not_at_the_first_change(browser):
    assert SLOW_FLIGHT_SCRIPT != FILTERABLE_FLIGHT_SCRIPT
    page = _page(browser, FILTERABLE_FLIGHT_PAGE)
    page.evaluate(SLOW_FLIGHT_SCRIPT)
    out = page.evaluate("VoyagePage.waitAndExtractFlights(3000, {filters: {stops: ['NONE'], airlines: ['Aeroméxico']}})")
    assert out["ok"] is True and out["filtering"]["applied"] == ["NONE", "Aeroméxico"]
    assert [(f["legs"][0]["airline"], f["legs"][0]["stops"]) for f in out["flights"]] == [("Aeroméxico", "Directo")]    # the list the portal redrew, not the stale one with the three flights


FARES_PAGE = """
<div id="list"></div><div id="modal"></div>
"""

FARES_SCRIPT = """
const FARES = [
  ["Light", "Económica", "0", [1, 0, 0]], ["Basic", "Económica", "725", [1, 1, 0]], ["Am Plus Basic", "Premium Economy", "1,068", [1, 1, 0]],
  ["Classic", "Económica", "1,184", [1, 1, 1]], ["Flex", "Económica", "3,277", [1, 1, 1]],
];
let first = 0;
const icon = (kind, on) => '<i class="eva-3-icon-' + kind + '-filled -eva-3-icon-lg ' + (on ? "INCLUDED" : "NOT_INCLUDED") + '"></i>';
function cards() {
  document.querySelector("#modal").innerHTML = '<div class="cards-wrapper">' + FARES.slice(first, first + 3).map((f, i) =>
    '<upselling-card><div class="upselling-card' + (first + i === 0 ? " -selected" : "") + '"><b>' + f[0] + '</b> <span>Cabina ' + f[1] + '</span> <span>+ MXN$' + f[2] + '</span> <span>Por persona</span>' +
    icon("backpack", f[3][0]) + icon("handbag", f[3][1]) + icon("suitcase", f[3][2]) + '</div></upselling-card>').join("") +
    '</div><div class="eva-3-nav-slider" id="prev"></div><div class="eva-3-nav-slider" id="next"></div>';
  document.querySelector("#next").addEventListener("click", () => { first = Math.min(first + 1, FARES.length - 3); setTimeout(cards, 30); });
}
function cluster(price, dep) {
  return '<div class="cluster-container COMMON"><div class="sub-cluster"><span data-sfa-id="sense" style="text-transform:uppercase">Ida</span> <b>MEX</b> <b>CUN</b>' +
    '<div data-sfa-id="airline-container">Aeroméxico</div><div><b>' + dep + '</b> <span data-sfa-id="stops-text">Directo</span> <b>23:38</b></div></div>' +
    '<span data-sfa-id="total-desglose-desktop">Precio finalMXN$' + price + '</span><div class="wrapper-content-fare-families"><a class="open-fares">Ver opciones</a></div></div>';
}
document.querySelector("#list").innerHTML = cluster("6,687", "20:05") + cluster("7,472", "09:00");
document.querySelectorAll(".open-fares").forEach((a) => a.addEventListener("click", () => setTimeout(cards, 30)));
"""

FARES_TARGET = {"price_total": 7472.0, "currency": "MXN", "legs": [{"from": "MEX", "to": "CUN", "depart": "09:00", "arrive": "23:38"}]}


def test_the_fares_of_one_flight_are_read_from_its_dialog_walking_the_carousel(browser):
    page = _page(browser, FARES_PAGE)
    page.evaluate(FARES_SCRIPT)
    out = page.evaluate("(t) => VoyagePage.readFares(t, 3000)", FARES_TARGET)
    assert out["ok"] is True and out["fares"]["base_total"] == 7472.0 and out["fares"]["currency"] == "MXN"
    items = out["fares"]["items"]
    assert [i["name"] for i in items] == ["Light", "Basic", "Am Plus Basic", "Classic", "Flex"]                       # the carousel was walked to its end
    assert [i["extra"] for i in items] == [0, 725, 1068, 1184, 3277]
    assert items[0]["selected"] is True and not any(i["selected"] for i in items[1:])
    assert items[0]["cabin"] == "Económica" and items[2]["cabin"] == "Premium Economy"
    assert items[0]["baggage"] == ["Mochila"] and items[1]["baggage"] == ["Mochila", "Equipaje de mano"] and items[3]["baggage"] == ["Mochila", "Equipaje de mano", "Equipaje documentado"]


def test_a_flight_the_page_no_longer_lists_is_not_guessed(browser):
    page = _page(browser, FARES_PAGE)
    page.evaluate(FARES_SCRIPT)
    out = page.evaluate("(t) => VoyagePage.readFares(t, 1500)", {**FARES_TARGET, "price_total": 9999.0})
    assert out == {"ok": False, "reason": "fare_option_not_found"}


PICKER_CLUSTERS = """
<div class="cluster-container SELECTED"><div class="sub-cluster"><span data-sfa-id="sense">Ida</span> <b>NLU</b> <b>CUN</b><div data-sfa-id="airline-container">Aeroméxico</div><div><b>13:30</b> <span>Directo</span> <b>16:56</b></div></div>
  <div class="sub-cluster"><span data-sfa-id="sense">Regreso</span> <b>CUN</b> <b>MEX</b><div data-sfa-id="airline-container">Aeroméxico</div><div><b>07:56</b> <span>Directo</span> <b>09:30</b></div></div>
  <span data-sfa-id="total-desglose-desktop">Final 2 personasMXN$38,621</span></div>
<div class="cluster-container COMMON"><div class="sub-cluster"><span data-sfa-id="sense">Ida</span> <b>NLU</b> <b>CUN</b><div data-sfa-id="airline-container">Aeroméxico</div><div><b>13:30</b> <span>Directo</span> <b>16:56</b></div></div>
  <div class="sub-cluster"><span data-sfa-id="sense">Regreso</span> <b>CUN</b> <b>MEX</b><div data-sfa-id="airline-container">Aeroméxico</div><div><b>07:56</b> <span>Directo</span> <b>09:30</b></div></div>
  <span data-sfa-id="total-desglose-desktop">Final 2 personasMXN$38,621</span></div>
<div class="cluster-container VIRTUAL_INTERLINING_2OW"><div class="sub-cluster"><span data-sfa-id="sense">Ida</span> <b>NLU</b> <b>CUN</b><div data-sfa-id="airline-container">Viva</div><div><b>19:50</b> <span>Directo</span> <b>23:00</b></div></div>
  <div class="sub-cluster"><span data-sfa-id="sense">Regreso</span> <b>CUN</b> <b>NLU</b><div data-sfa-id="airline-container">Aeroméxico</div><div><b>10:34</b> <span>Directo</span> <b>11:56</b></div></div>
  <span data-sfa-id="total-desglose-desktop">Final 2 personasMXN$39,259</span></div>
"""


def test_the_package_picker_gives_every_kind_of_cluster_once_and_tells_the_selected_one(browser):
    out = _page(browser, PICKER_CLUSTERS).evaluate("VoyagePage.waitAndExtractFlights(3000)")
    assert out["ok"] is True
    assert [(f["price_total"], f["legs"][0]["airline"]) for f in out["flights"]] == [(38621.0, "Aeroméxico"), (39259.0, "Viva")]   # the selected one is also a «COMMON» one: once; the interlined one is read too
    assert out["selected"]["price_total"] == 38621.0 and out["selected"]["legs"][0]["from"] == "NLU" and out["selected"]["legs"][1]["to"] == "MEX"


def test_a_leg_whose_text_the_layout_hides_is_still_read_from_the_text_content(browser):
    hidden = PICKER_CLUSTERS.replace('<div><b>13:30</b> <span>Directo</span> <b>16:56</b></div>', '<div style="display:none"><b>13:30</b> <span>Directo</span> <b>16:56</b></div>', 1)
    out = _page(browser, hidden).evaluate("VoyagePage.waitAndExtractFlights(3000)")
    assert out["ok"] is True and out["flights"][0]["legs"][0]["depart"] == "13:30"


def test_the_flight_probe_says_what_a_page_without_options_looks_like(browser):
    probe = _page(browser, "<p>cargando</p><div class='skeleton'></div>").evaluate("VoyagePage.probeFlights()")
    assert probe["clusters"] == 0 and probe["prices"] == 0 and probe["skeletons"] == 1 and probe["text"].startswith("cargando")


NARROW_LAYOUT = """
<div class="cluster-container COMMON">
  <div class="sub-cluster"><span>Ida</span> <span>sáb. 12 dic. 2026</span> <span data-sfa-id="airline-container">Aeroméxico</span> <b>NLU</b> <b>13:30</b> <span>Directo</span> <b>CUN</b> <b>16:56</b> <span>Duración: 2 h 26 m</span>
    <p>Incluye una mochila o bolsa</p><p>Debe caber bajo el asiento delantero.</p><p>No incluye equipaje de mano</p><p>No incluye equipaje para documentar</p></div>
  <div class="sub-cluster"><span>Regreso</span> <span>jue. 17 dic. 2026</span> <span data-sfa-id="airline-container">Aeroméxico</span> <b>CUN</b> <b>23:10</b> <span>1 Escala</span> <b>MEX</b> <b>01:35</b> <sup>+1</sup>
    <p>Incluye una mochila o bolsa</p><p>Incluye equipaje de mano</p><p>No incluye equipaje para documentar</p></div>
  <span data-sfa-id="total-desglose-desktop">Final 2 personasMXN$38,621</span></div>
"""


def test_the_narrow_layout_row_with_the_arrival_airport_between_the_stops_and_the_time_is_read(browser):
    """Seen on the real portal at 560 px: «NLU 13:30 Directo CUN 16:56» (the wide layout writes «13:30 Directo 16:56»)."""
    out = _page(browser, NARROW_LAYOUT).evaluate("VoyagePage.waitAndExtractFlights(3000)")
    assert out["ok"] is True
    ida, regreso = out["flights"][0]["legs"]
    assert (ida["from"], ida["to"], ida["depart"], ida["arrive"], ida["stops"], ida["days_later"], ida["airline"]) == ("NLU", "CUN", "13:30", "16:56", "Directo", 0, "Aeroméxico")
    assert (regreso["from"], regreso["to"], regreso["depart"], regreso["arrive"], regreso["stops"], regreso["days_later"]) == ("CUN", "MEX", "23:10", "01:35", "1 Escala", 1)
    assert ida["baggage"] == ["Mochila"] and regreso["baggage"] == ["Mochila", "Equipaje de mano"]        # no icons there: the sentences say it


# --- HotelDO's own quotation: ONE press per page, from a closed list, and never the purchase ---

LIB = SCRIPT.parent / "lib.js"
QUOTE = {"hotel": "Grand Park Royal Cancún", "freeCancellation": False, "total": 37902, "currency": "MXN",
         "legs": [{"from": "MEX", "to": "CUN", "depart": "18:55", "arrive": "22:31", "airline": "Aeroméxico"}, {"from": "CUN", "to": "MEX", "depart": "06:01", "arrive": "07:35", "airline": "Aeroméxico"}]}
RECORD = "<script>window.__pressed = []; document.addEventListener('click', (e) => { const t = e.target.closest('button, a, [data-mark]'); if (t) window.__pressed.push((t.dataset.mark || t.innerText || '').trim()); });</script>"


def _page_at(browser, path, body):
    page = browser.new_page()
    made = {"yes": False}   # like the real portal (2026-10-31): a quotation's address answers 404 until «Generar» was pressed (the fake button pings /__generated), then 200 with «Cotización para …»

    def serve(route):
        where = route.request.url.split("e-agencias.com", 1)[-1].split("?")[0]
        if where == "/__generated":
            made["yes"] = True
            return route.fulfill(status=200, content_type="text/plain", body="ok")
        if where.startswith("/quotations/"):
            return route.fulfill(status=200 if made["yes"] else 404, content_type="text/html; charset=utf-8",
                                 body="<html><head><title>Cotización para Cancún | X</title></head><body></body></html>" if made["yes"] else "<html><head><title>Pagina no encontrada</title></head><body></body></html>")
        return route.fulfill(status=200, content_type="text/html; charset=utf-8", body=f"<html><body>{RECORD}{body}</body></html>")

    page.route("**/*", serve)
    page.goto("https://ag00098279-hoteldo.e-agencias.com" + path)
    page.add_script_tag(path=str(LIB))
    page.add_script_tag(path=str(SCRIPT))
    return page


def _step(page, quote=None, hint=False):
    out = page.evaluate("(q) => VoyagePage.quoteStep(q, 1500)", quote or QUOTE)
    if not hint and isinstance(out, dict) and out.get("ok") is False:
        out = {k: v for k, v in out.items() if k != "hint"}   # every stop also carries a snapshot of the page (`pageSnapshot`): the tests that are about it ask for it
    return out


def _pressed(page):
    return page.evaluate("window.__pressed")


RESULT_CARDS = """
<div class="accommodation-cluster"><h2 class="accommodation-name">Extended Suites Cancún Cumbres</h2><span class="main-value">7,500</span><button>Ver detalle</button></div>
<div class="accommodation-cluster"><h2 class="accommodation-name">Grand Park Royal Cancún</h2><span class="main-value">18,530</span><button data-mark="detail-grand">Ver detalle</button></div>
"""


def test_the_hotel_of_the_package_is_opened_by_its_name_and_a_hotel_that_is_not_listed_opens_nothing(browser):
    page = _page_at(browser, "/trip/accommodations/results/PR1?flow=FH", RESULT_CARDS)
    assert _step(page) == {"ok": True, "step": "hotel"} and _pressed(page) == ["detail-grand"]
    page = _page_at(browser, "/trip/accommodations/results/PR1?flow=FH", RESULT_CARDS)
    assert _step(page, {**QUOTE, "hotel": "Hotel Que No Esta"}, hint=True)["hint"].startswith("vi 2 tarjetas, 2 con nombre: Extended Suites Cancún Cumbres / Grand Park Royal Cancún; ese hotel no estaba") and _pressed(page) == []


def _rate(final, cancel, mark):
    free = "Reserva flexible: Puedes cancelar gratis hasta el 05/12/2026" if cancel else "No puedes cancelar ni realizar cambios"
    return f'<div class="rate"><span>All inclusive</span> {free} <span>Desde MXN$ {final - 4000:,}</span> <span>Final cliente MXN$ {final:,}</span><button data-mark="{mark}">Seleccionar</button></div>'


def test_the_rate_pressed_is_the_cheapest_of_the_kind_the_card_showed(browser):
    rates = _rate(20665, True, "free-20665") + _rate(18851, False, "plain-18851") + _rate(22050, True, "free-22050") + _rate(19001, False, "plain-19001")
    page = _page_at(browser, "/trip/accommodations/detail/PR1", rates)
    assert _step(page) == {"ok": True, "step": "rate", "rate": 18851} and _pressed(page) == ["plain-18851"]
    page = _page_at(browser, "/trip/accommodations/detail/PR1", rates)
    assert _step(page, {**QUOTE, "freeCancellation": True})["rate"] == 20665 and _pressed(page) == ["free-20665"]
    page = _page_at(browser, "/trip/accommodations/detail/PR1", "<p>Sin habitaciones</p>")
    assert _step(page) == {"ok": False, "reason": "quote_room_not_found"}


def _cluster(frm, to, out, back, airline, total, mark, back_to=None):
    leg = lambda a, b, dep, arr: (f'<div class="sub-cluster"><span data-sfa-id="sense">Ida</span> <b>{a}</b> <b>{b}</b><div data-sfa-id="airline-container">{airline}</div>'   # noqa: E731
                                  f'<div><b>{dep}</b> <span>Directo</span> <b>{arr}</b></div></div>')
    return (f'<div class="cluster-container COMMON">{leg(frm, to, *out)}{leg(to, back_to or frm, *back)}<span data-sfa-id="total-desglose-desktop">Final 2 personasMXN${total:,}</span>'
            f'<buy-button><div><a class="eva-3-btn-ghost" data-mark="{mark}"><em>Siguiente</em></a></div></buy-button></div>')


def test_the_flight_of_the_package_is_chosen_by_airports_and_times_and_its_price_is_reported(browser):
    picker = (_cluster("NLU", "CUN", ("13:30", "16:56"), ("07:01", "08:35"), "Aeroméxico", 37702, "nlu")
              + _cluster("MEX", "CUN", ("18:55", "22:31"), ("06:01", "07:35"), "Viva", 38100, "viva")
              + _cluster("MEX", "CUN", ("18:55", "22:31"), ("06:01", "07:35"), "Aeroméxico", 37902, "aero"))
    page = _page_at(browser, "/trip/flight/PR1", picker)
    assert _step(page) == {"ok": True, "step": "flight", "total": 37902.0} and _pressed(page) == ["aero"]          # the same times on two airlines: the airline decides
    page = _page_at(browser, "/trip/flight/PR1", picker)
    assert _step(page, {**QUOTE, "legs": [{**QUOTE["legs"][0], "depart": "09:00"}, QUOTE["legs"][1]]}) == {"ok": False, "reason": "quote_flight_not_found"} and _pressed(page) == []


PICKER_SIDEBAR = """
<div id="side"><label><input type="checkbox" name="inline-filters-outboundAirports" value="NLU"> AIFA</label></div><div id="list"></div>
<script>
const OTHER = %s, WANTED = %s, CHEAP = %s;   // CHEAP: the same flight listed without the box ticked, at a lower price (no luggage)
function draw() { document.getElementById("list").innerHTML = document.querySelector('[value="NLU"]').checked ? OTHER + WANTED : OTHER + CHEAP; }
document.querySelector('[value="NLU"]').addEventListener("change", () => setTimeout(draw, 50));
draw();
</script>
"""


def test_the_flight_is_chosen_with_the_searchs_boxes_ticked_so_it_is_the_fare_and_price_the_message_said(browser):
    # job 85, 2026-11-01: without the boxes the picker listed the flight at 33,693 (no carry-on); with them, at the 34,839 the message said (with it). Job 86: the flight was not even among the 10 listed without them.
    other = _cluster("TLC", "CUN", ("08:25", "11:42"), ("21:40", "22:59"), "Volaris", 33719, "other")
    wanted = _cluster("MEX", "CUN", ("18:55", "22:31"), ("06:01", "07:35"), "Aeroméxico", 37902, "aero")
    cheap = _cluster("MEX", "CUN", ("18:55", "22:31"), ("06:01", "07:35"), "Aeroméxico", 37000, "cheap")
    body = PICKER_SIDEBAR % (json.dumps(other), json.dumps(wanted), json.dumps(cheap))
    boxes = {"flightQuery": {"outboundAirports": ["NLU"]}}
    page = _page_at(browser, "/trip/flight/PR1", body)
    assert _step(page, {**QUOTE, **boxes}) == {"ok": True, "step": "flight", "total": 37902.0} and _pressed(page) == ["aero"]          # ticked first: the listing of the search, not the cheaper one without the luggage
    page = _page_at(browser, "/trip/flight/PR1", body)
    assert _step(page) == {"ok": True, "step": "flight", "total": 37000.0} and _pressed(page) == ["cheap"]                           # nothing to tick (the extension's own link): the list as it is
    page = _page_at(browser, "/trip/flight/PR1", body)
    assert _step(page, {**QUOTE, **boxes, "legs": [{**QUOTE["legs"][0], "depart": "09:00"}, QUOTE["legs"][1]]}) == {"ok": False, "reason": "quote_flight_not_found"}   # ticking never makes it guess


def test_the_summary_is_left_by_its_one_buy_button_which_only_opens_the_form_and_a_page_with_two_is_not_trusted(browser):
    page = _page_at(browser, "/trips/xs/PR1", "<p>Precio final por persona MXN$ 18,951</p><p>Final 2 personas MXN$37,902</p><button>Comprar</button>")
    assert _step(page) == {"ok": True, "step": "summary", "total": 37902} and _pressed(page) == ["Comprar"]
    page = _page_at(browser, "/trips/xs/PR1", "<p>Final 2 personas MXN$37,902</p><button>Comprar</button><button>Comprar</button>")
    assert _step(page) == {"ok": False, "reason": "quote_stuck"} and _pressed(page) == []


FORM = """
<button data-mark="open" onclick="document.getElementById('m').hidden = false">Generar cotización</button>
<button data-mark="PURCHASE">Comprar</button>
<div id="m" hidden><input type="text" value="{name}"><input type="tel" value="{phone}"><input type="email" value="agente@example.test"><input type="checkbox">
  <button data-mark="generate" onclick="fetch('/__generated'); document.getElementById('m').remove()">Generar</button></div>
"""


def test_the_quotation_is_generated_from_the_form_without_typing_anything_and_the_purchase_is_never_pressed(browser):
    page = _page_at(browser, "/checkout/PRb77237f1bbd242f2b2ca1c753aa72cec29888675/form?modal=open", FORM.format(name="Edgar Duarte", phone="5512345678"))
    out = _step(page)
    assert out == {"ok": True, "step": "quote", "done": True, "quote_url": "https://ag00098279-hoteldo.e-agencias.com/quotations/PRb77237f1bbd242f2b2ca1c753aa72cec29888675"}
    assert _pressed(page) == ["open", "generate"] and "PURCHASE" not in _pressed(page)


def test_a_form_that_does_not_carry_the_agents_data_is_left_for_the_person_to_fill(browser):
    page = _page_at(browser, "/checkout/PRb77237f1bbd242f2b2ca1c753aa72cec29888675/form", FORM.format(name="Edgar Duarte", phone=""))
    assert _step(page) == {"ok": False, "reason": "quote_form_empty"} and _pressed(page) == ["open"]               # nothing typed, «Generar» not pressed


def test_a_dialog_that_never_closes_is_not_reported_as_a_quotation(browser):
    stuck = FORM.format(name="Edgar Duarte", phone="5512345678").replace(" onclick=\"fetch('/__generated'); document.getElementById('m').remove()\"", "")   # «Generar» does nothing: no quotation exists
    page = _page_at(browser, "/checkout/PRb77237f1bbd242f2b2ca1c753aa72cec29888675/form", stuck)
    assert _step(page) == {"ok": False, "reason": "quote_not_created"} and _pressed(page) == ["open", "generate"]


def test_the_form_page_offers_nothing_else_to_press_not_even_when_only_the_purchase_is_there(browser):
    page = _page_at(browser, "/checkout/PRb77237f1bbd242f2b2ca1c753aa72cec29888675/form", "<button data-mark='PURCHASE'>Comprar</button>")
    assert _step(page) == {"ok": False, "reason": "quote_stuck"} and _pressed(page) == []


def test_any_other_page_is_not_walked(browser):
    page = _page_at(browser, "/mis-reservas", "<button>Comprar</button>")
    out = _step(page, hint=True)
    assert out["ok"] is False and out["reason"] == "wrong_page" and out["url"] == "/mis-reservas" and _pressed(page) == []
    assert out["hint"].startswith("/mis-reservas · ancho ") and "· escritorio · botones: Comprar" in out["hint"]            # a stop says where it was, how wide, and the labels it saw


# --- a hotel-only trip, and the agent's own data typed into the quotation form ---

HOTEL_ONLY = {**QUOTE, "legs": [], "hotelOnly": True, "total": 31219, "agent": {"name": "Edgar Duarte", "phone": "5512345678", "email": "edgar@example.test"}}


def test_a_hotel_only_list_and_rates_are_walked_on_their_own_addresses(browser):
    page = _page_at(browser, "/accommodations/results/CIT_1569/2026-12-12/2026-12-17/2", RESULT_CARDS)
    assert _step(page, {**HOTEL_ONLY, "hotel": "Grand Park Royal Cancún"}) == {"ok": True, "step": "hotel"} and _pressed(page) == ["detail-grand"]
    rates = _rate(20665, True, "free-20665") + _rate(18851, False, "plain-18851")
    page = _page_at(browser, "/accommodations/detail/265543/2026-12-12/2026-12-17/2", rates)
    assert _step(page, HOTEL_ONLY)["rate"] == 18851 and _pressed(page) == ["plain-18851"]


def test_the_hotel_only_summary_is_left_by_its_next_button_and_reads_the_total_with_its_own_words(browser):
    page = _page_at(browser, "/trips/xs/PR1", "<p>Precio final para 2 personas MXN$ 31,219</p><button>Siguiente</button>")
    assert _step(page, HOTEL_ONLY) == {"ok": True, "step": "summary", "total": 31219} and _pressed(page) == ["Siguiente"]
    page = _page_at(browser, "/trips/xs/PR1", "<p>Precio final para 2 personas MXN$ 31,219</p><button>Comprar</button>")
    assert _step(page, HOTEL_ONLY) == {"ok": False, "reason": "quote_stuck"} and _pressed(page) == []      # a hotel-only trip never presses «Comprar»


INSURANCE = """
<div id="free"><h3>Sin asistencia</h3><p>MXN$ 0</p><button data-mark="no-insurance">Seleccionar</button><p>¿Vas a viajar sin cobertura?</p></div>
<div id="paid"><h3>Platino Nacional</h3><p>Por día, por persona MXN$ 37</p><button data-mark="PAID-INSURANCE">Seleccionar</button></div>
<button data-mark="next">Siguiente</button>
"""


def test_the_insurance_step_chooses_only_the_card_that_says_without_assistance_and_then_goes_on(browser):
    page = _page_at(browser, "/trips/xs/insurances/PR1", INSURANCE)
    assert _step(page, HOTEL_ONLY) == {"ok": True, "step": "insurance"} and _pressed(page) == ["no-insurance", "next"]       # never the paid one
    swapped = INSURANCE.replace('<div id="free">', '<div id="x">').replace("Sin asistencia", "Asistencia basica")
    page = _page_at(browser, "/trips/xs/insurances/PR1", swapped)
    assert _step(page, HOTEL_ONLY) == {"ok": False, "reason": "quote_stuck"} and _pressed(page) == []                        # no card that says it: nothing is pressed


EMPTY_FORM = """
<button data-mark="open" onclick="document.getElementById('m').hidden = false">Generar cotización</button>
<button data-mark="PURCHASE">Comprar</button>
<div id="m" hidden><input type="text" placeholder="Ingresa nombre y apellido del cliente"><input type="text" placeholder="Ingresa el telefono del cliente"><input type="text" placeholder="Ingresa las direcciones de email separadas por coma">
  <button data-mark="generate" onclick="window.__typed = Array.from(document.querySelectorAll('#m input')).map(i => i.value); fetch('/__generated'); document.getElementById('m').remove()">Generar</button></div>
"""


def test_an_empty_quotation_form_gets_the_agents_own_name_phone_and_email_and_nothing_else(browser):
    page = _page_at(browser, "/checkout/PRb77237f1bbd242f2b2ca1c753aa72cec29888675/form", EMPTY_FORM)
    out = _step(page, HOTEL_ONLY)
    assert out["ok"] is True and out["done"] is True and _pressed(page) == ["open", "generate"] and "PURCHASE" not in _pressed(page)
    assert page.evaluate("window.__typed") == ["Edgar Duarte", "5512345678", "edgar@example.test"]


def test_a_field_that_already_has_a_value_is_not_overwritten_and_a_missing_datum_stops_the_walk(browser):
    filled = EMPTY_FORM.replace('placeholder="Ingresa nombre y apellido del cliente"', 'placeholder="Ingresa nombre y apellido del cliente" value="Ya escrito"')
    page = _page_at(browser, "/checkout/PRb77237f1bbd242f2b2ca1c753aa72cec29888675/form", filled)
    assert _step(page, HOTEL_ONLY)["ok"] is True and page.evaluate("window.__typed")[0] == "Ya escrito"
    page = _page_at(browser, "/checkout/PRb77237f1bbd242f2b2ca1c753aa72cec29888675/form", EMPTY_FORM)
    no_phone = {**HOTEL_ONLY, "agent": {"name": "Edgar Duarte", "email": "edgar@example.test"}}
    assert _step(page, no_phone) == {"ok": False, "reason": "quote_form_empty"} and _pressed(page) == ["open"]                # the phone is not in the link: nothing is invented, «Generar» is not pressed


# --- a flight-only quotation: the option, its fares dialog (the selected fare) and «Continuar»

FLIGHT_ONLY = {"hotel": "Vuelo Ciudad de Mexico - Cancun", "flightOnly": True, "freeCancellation": False, "total": 3628, "currency": "MXN",
               "legs": [{"from": "MEX", "to": "CUN", "depart": "13:30", "arrive": "16:56", "airline": "Aeroméxico"}, {"from": "CUN", "to": "MEX", "depart": "10:34", "arrive": "11:56", "airline": "Aeroméxico"}],
               "agent": {"name": "Edgar Duarte", "phone": "5512345678", "email": "edgar@example.test"}}


def _flight_option(frm, to, out, back, price, mark):
    leg = lambda a, b, dep, arr: (f'<div class="sub-cluster"><span data-sfa-id="sense">Ida</span> <b>{a}</b> <b>{b}</b><div data-sfa-id="airline-container">Aeroméxico</div>'   # noqa: E731
                                  f'<div><b>{dep}</b> <span data-sfa-id="stops-text">Directo</span> <b>{arr}</b></div></div>')
    return (f'<div class="cluster-container COMMON">{leg(frm, to, *out)}{leg(to, frm, *back)}<span data-sfa-id="total-desglose-desktop">Precio finalMXN${price:,}</span>'
            f'<a class="open-fares" data-mark="open-{mark}">Ver opciones</a></div>')


def _fares_dialog(selected_extra="0", total="3,628", selected_first=True):
    sel = lambda on: " -selected" if on else ""   # noqa: E731
    return ('<div class="cards-wrapper">'
            f'<upselling-card><div class="upselling-card{sel(selected_first)}"><b>Light</b> <span>Cabina Económica</span> <span>+ MXN${selected_extra}</span></div></upselling-card>'
            f'<upselling-card><div class="upselling-card{sel(not selected_first)}"><b>Basic</b> <span>Cabina Económica</span> <span>+ MXN$686</span></div></upselling-card></div>'
            f'<p>Precio final del vuelo para 1 persona MXN$ {total}</p><button data-mark="continue">Continuar</button>')


FLIGHT_PAGE = (_flight_option("MEX", "CUN", ("13:30", "16:56"), ("10:34", "11:56"), 3628, "aero")
               + _flight_option("MEX", "CUN", ("19:55", "23:28"), ("06:01", "07:35"), 3625, "other")
               + "<div id='modal'></div>")
OPEN_FARES = "<script>document.querySelectorAll('.open-fares').forEach((a) => a.addEventListener('click', () => { document.querySelector('#modal').innerHTML = window.__dialog; }));</script>"


def _flight_page(browser, dialog):
    page = _page_at(browser, "/shop/flights/results/roundtrip/MEX/CUN/2026-12-12/2026-12-17/1/0/0", FLIGHT_PAGE + f"<script>window.__dialog = {dialog!r};</script>".replace("\'", "'") + OPEN_FARES)
    return page


def test_the_flight_is_told_apart_by_airports_times_and_price_and_its_selected_fare_is_continued(browser):
    page = _flight_page(browser, _fares_dialog())
    assert _step(page, FLIGHT_ONLY) == {"ok": True, "step": "fare", "total": 3628} and _pressed(page) == ["open-aero", "continue"]


def test_a_flight_that_is_not_listed_or_whose_price_moved_is_not_guessed(browser):
    page = _flight_page(browser, _fares_dialog())
    assert _step(page, {**FLIGHT_ONLY, "legs": [{**FLIGHT_ONLY["legs"][0], "depart": "09:00"}, FLIGHT_ONLY["legs"][1]]}) == {"ok": False, "reason": "quote_flight_not_found"} and _pressed(page) == []
    page = _flight_page(browser, _fares_dialog())
    assert _step(page, {**FLIGHT_ONLY, "total": 5000}) == {"ok": False, "reason": "quote_flight_not_found"} and _pressed(page) == []


def test_a_fare_other_than_the_one_the_price_was_said_for_stops_the_walk_before_continuing(browser):
    page = _flight_page(browser, _fares_dialog(selected_first=False))                  # the portal selected Basic: no «+ 0» fare is selected
    assert _step(page, FLIGHT_ONLY) == {"ok": False, "reason": "quote_fare_mismatch"} and _pressed(page) == ["open-aero"]
    page = _flight_page(browser, _fares_dialog(selected_extra="686", total="4,314"))
    assert _step(page, FLIGHT_ONLY) == {"ok": False, "reason": "quote_fare_mismatch"} and _pressed(page) == ["open-aero"]
    page = _flight_page(browser, _fares_dialog(total="3,990"))                         # the dialog's total is not the one said
    assert _step(page, FLIGHT_ONLY) == {"ok": False, "reason": "quote_fare_mismatch"} and _pressed(page) == ["open-aero"]


LAZY_LIST = RESULT_CARDS + """<div id="more"></div>
<script>
let loaded = false;
window.addEventListener("scroll", () => {
  if (loaded) return;
  loaded = true;
  setTimeout(() => { document.querySelector("#more").innerHTML = '<div class="accommodation-cluster"><h2 class="accommodation-name">Urban Hotel</h2><span class="main-value">4,602</span><button data-mark="detail-urban">Ver detalle</button></div>'; }, 100);
});
document.body.style.minHeight = "4000px";
</script>"""


def test_a_hotel_that_the_list_loads_only_after_scrolling_is_found_and_a_missing_one_says_how_many_cards_were_seen(browser):
    page = _page_at(browser, "/accommodations/results/CIT_4545/2026-12-17/2026-12-20/2", LAZY_LIST)
    assert _step(page, {**HOTEL_ONLY, "hotel": "Urban Hotel"}) == {"ok": True, "step": "hotel"} and _pressed(page) == ["detail-urban"]
    page = _page_at(browser, "/accommodations/results/CIT_4545/2026-12-17/2026-12-20/2", LAZY_LIST)
    out = _step(page, {**HOTEL_ONLY, "hotel": "Hotel Que No Esta"}, hint=True)
    assert out["ok"] is False and out["reason"] == "quote_hotel_not_found" and out["hint"].startswith("vi 3 tarjetas, 3 con nombre: ") and _pressed(page) == []


FARES_WITH_CROSS = FARES_SCRIPT + """
const drawn = cards;
cards = function () {
  drawn();
  const cross = document.createElement('i');
  cross.className = 'modal-close';
  cross.addEventListener('click', () => { document.querySelector('#modal').innerHTML = ''; });
  document.querySelector('#modal').prepend(cross);
};
"""


def test_the_fares_of_a_flight_are_read_and_the_dialog_is_closed_for_the_next_one(browser):
    page = _page(browser, FARES_PAGE)
    page.evaluate(FARES_WITH_CROSS)
    out = page.evaluate("(t) => VoyagePage.readFares(t, 3000, true)", FARES_TARGET)
    assert out["ok"] is True and [(i["name"], i["extra"]) for i in out["fares"]["items"]][:2] == [("Light", 0), ("Basic", 725)] and out["fares"]["items"][1]["perPerson"] is True
    assert page.evaluate("document.querySelectorAll('.cards-wrapper upselling-card').length") == 0                # closed, ready for the next flight


NARROW_CARDS = """
<div class="accommodation-cluster"><div class="accommodation-name-wrapper" data-mark="name-grand"><h5 class="eva-3-h5 accommodation-name">Grand Park Royal Cancún</h5></div><span class="main-value">18,530</span><button data-mark="CART"><i class="btn-icon eva-3-icon-multi-product"></i></button></div>
<div class="accommodation-cluster"><div class="accommodation-name-wrapper"><h5 class="eva-3-h5 accommodation-name">Otro Hotel</h5></div><span class="main-value">7,500</span><a data-mark="offer-otro">Ver oferta</a><button data-mark="CART"><i class="btn-icon"></i></button></div>
"""


def test_a_card_without_the_detail_button_of_the_desktop_layout_is_opened_by_its_name_and_the_failure_says_whether_the_hotel_was_there(browser):
    page = _page_at(browser, "/trip/accommodations/results/PR1?flow=FH", NARROW_CARDS)
    assert _step(page, {**QUOTE, "hotel": "Grand Park Royal Cancún"}) == {"ok": True, "step": "hotel", "how": "el nombre"} and _pressed(page) == ["name-grand"]   # the phone's card (read live): its only button is the cart's, with an icon and no text: the name wrapper is what opens the page, and the cart is never pressed
    page = _page_at(browser, "/trip/accommodations/results/PR1?flow=FH", NARROW_CARDS)
    assert _step(page, {**QUOTE, "hotel": "Otro Hotel"}) == {"ok": True, "step": "hotel", "how": "otro control de la tarjeta"} and _pressed(page) == ["offer-otro"]   # a control that says «Ver oferta»
    page = _page_at(browser, "/trip/accommodations/results/PR1?flow=FH", NARROW_CARDS)
    out = _step(page, {**QUOTE, "hotel": "Hotel Que No Esta"}, hint=True)
    assert out["ok"] is False and out["reason"] == "quote_hotel_not_found" and "ese hotel no estaba" in out["hint"] and _pressed(page) == []



PHONE_RATES = """
<div class="room"><div class="pack"><span>Desayuno</span><span>Cancelación gratis: Puedes cancelar gratis hasta el 10 de diciembre</span>
  <div class="price"><div class="box">3 noches, 2 personas Impuestos incluidos Desde MXN$ 1,473 Tu Comisión MXN$ 281 Final cliente MXN$ 1,755 <button data-mark="free-1755">Seleccionar</button> <button>Agregar</button></div></div></div></div>
<div class="room"><div class="pack"><span>Sin cancelación</span><span>No reembolsable</span>
  <div class="price"><div class="box">3 noches, 2 personas Impuestos incluidos Desde MXN$ 1,200 Tu Comisión MXN$ 200 Final cliente MXN$ 1,400 <button data-mark="plain-1400">Seleccionar</button> <button>Agregar</button></div></div></div></div>
"""


def test_on_the_phone_the_cancellation_text_is_beside_the_price_box_and_the_rate_of_the_kind_the_card_showed_is_still_chosen(browser):
    page = _page_at(browser, "/accommodations/detail/6138989/2026-12-17/2026-12-20/2", PHONE_RATES)
    assert _step(page, {**HOTEL_ONLY, "freeCancellation": True})["rate"] == 1755 and _pressed(page) == ["free-1755"]       # the dearer rate is the one that cancels free
    page = _page_at(browser, "/accommodations/detail/6138989/2026-12-17/2026-12-20/2", PHONE_RATES)
    assert _step(page, {**HOTEL_ONLY, "freeCancellation": False})["rate"] == 1400 and _pressed(page) == ["plain-1400"]


def test_the_total_of_the_summary_is_the_trips_not_an_upsell_cards_that_also_says_final_n_personas(browser):
    body = "<p>Cenote desde Mérida Cancelación gratis 52% de descuento Final 2 personas MXN$ 2,752</p><p>Precio final para 2 personas MXN$ 1,755</p><button>Siguiente</button>"
    page = _page_at(browser, "/trips/xs/PR1", body)
    assert _step(page, HOTEL_ONLY) == {"ok": True, "step": "summary", "total": 1755}


def test_the_phones_checkout_page_is_walked_like_the_desktops_form(browser):
    page = _page_at(browser, "/checkout/PR32ff9f83503d4d92b1c5feb8ab73f92829890364/step/pivot", FORM.format(name="Edgar Duarte", phone="5512345678"))
    out = _step(page, HOTEL_ONLY)
    assert out.get("ok") is True and out.get("quote_url", "").endswith("/quotations/PR32ff9f83503d4d92b1c5feb8ab73f92829890364") and _pressed(page) == ["open", "generate"]   # the purchase is never pressed


PHONE_PACKAGE_RATES = """
<div class="r"><span>All inclusive</span><span>No puedes cancelar ni realizar cambios</span><div class="box">Precio final por persona Incluye impuestos Desde MXN$ 6,380 Tu Comisión MXN$ 2,987 Final cliente MXN$ 9,367 <button data-mark="plain-9367">Siguiente</button></div></div>
<div class="r"><span>All inclusive</span><span>Cancelación gratis: Puedes cancelar gratis hasta el 10 de diciembre</span><div class="box">Precio final por persona Incluye impuestos Desde MXN$ 6,900 Tu Comisión MXN$ 3,000 Final cliente MXN$ 9,900 <button data-mark="free-9900">Siguiente</button></div></div>
<button data-mark="PAGE-NEXT">Siguiente</button>
"""


def test_a_packages_rate_on_the_phone_is_chosen_with_its_next_button_beside_a_price_and_no_other_next_button_is_pressed(browser):
    page = _page_at(browser, "/trip/accommodations/detail/PR1", PHONE_PACKAGE_RATES)
    assert _step(page, {**QUOTE, "freeCancellation": True})["rate"] == 9900 and _pressed(page) == ["free-9900"]
    page = _page_at(browser, "/trip/accommodations/detail/PR1", PHONE_PACKAGE_RATES)
    assert _step(page, {**QUOTE, "freeCancellation": False})["rate"] == 9367 and _pressed(page) == ["plain-9367"]            # a «Siguiente» with no «Final cliente» beside it is never a rate


def test_a_packages_summary_on_the_phone_goes_on_with_its_next_button_and_reads_the_packages_price_not_an_upsell_cards(browser):
    body = "<p>Cenote Cancelación gratis 45% de descuento Final 3 personas MXN$ 2,646</p><p>Paquete para 3 personas MXN$ 28,103 Incluye impuestos</p><button data-mark=\"next\">Siguiente</button>"
    page = _page_at(browser, "/trips/xs/PR1", body)
    assert _step(page) == {"ok": True, "step": "summary", "total": 28103} and _pressed(page) == ["next"]
    desktop = "<p>Final 3 personas MXN$ 28,103</p><button data-mark=\"buy\">Comprar</button>"
    page = _page_at(browser, "/trips/xs/PR1", desktop)
    assert _step(page) == {"ok": True, "step": "summary", "total": 28103} and _pressed(page) == ["buy"]                      # the desktop's package summary is as before


PHONE_FARES_PAGE = """
<div id="list"><div class="cluster-container VIRTUAL_INTERLINING_2OW">
  <div class="sub-cluster"><span data-sfa-id="sense">Ida</span> <b>TLC</b> <b>CUN</b><div data-sfa-id="airline-container">Volaris</div><div><b>08:25</b> <span data-sfa-id="stops-text">Directo</span> <b>11:42</b></div></div>
  <div class="sub-cluster"><span data-sfa-id="sense">Regreso</span> <b>CUN</b> <b>NLU</b><div data-sfa-id="airline-container">Aeroméxico</div><div><b>10:34</b> <span data-sfa-id="stops-text">Directo</span> <b>11:56</b></div></div>
  <div class="middle-text">Agrega equipaje cambiando de categoría <span class="eva-3-btn -eva-3-valign -link" id="opener"><em class="btn-text">Ver más</em></span></div>
  <span data-sfa-id="total-desglose-mobile">Final 3 personasMXN$28,103</span><buy-button><a><em>Siguiente</em></a></buy-button></div></div>
<div id="modal"></div>
<script>
const FARES = [["Zero", "0", [1, 0, 0]], ["Plus", "5,178", [1, 1, 1]], ["Plus", "5,385", [1, 1, 1]]];
const icon = (k, on) => '<i class="eva-3-icon-' + k + '-filled ' + (on ? 'INCLUDED' : 'NOT_INCLUDED') + '"></i>';
document.querySelector('#opener').addEventListener('click', () => {
  document.querySelector('#modal').innerHTML = '<i class="modal-close"></i><div class="cards-wrapper">' + FARES.map((f, i) => '<upselling-card><div class="upselling-card' + (i === 0 ? ' -selected' : '') + '"><b>' + f[0] + '</b> <span>Cabina Económica</span> <span>+ MXN$' + f[1] + '</span> <span>Adicional por 3 personas</span>' + icon('backpack', f[2][0]) + icon('handbag', f[2][1]) + icon('suitcase', f[2][2]) + '</div></upselling-card>').join('') + '</div>';
  document.querySelector('.modal-close').addEventListener('click', () => { document.querySelector('#modal').innerHTML = ''; });
});
</script>
"""


def test_on_the_phone_the_fares_of_a_mixed_airline_flight_are_read_from_its_ver_mas_and_fares_with_the_same_name_are_kept(browser):
    page = _page(browser, PHONE_FARES_PAGE)
    page.evaluate("document.querySelectorAll('script').forEach(() => {})")
    out = page.evaluate("(t) => VoyagePage.readFares(t, 3000, true)", {"price_total": 28103.0, "currency": "MXN", "legs": [{"from": "TLC", "to": "CUN", "depart": "08:25", "arrive": "11:42"}, {"from": "CUN", "to": "NLU", "depart": "10:34", "arrive": "11:56"}]})
    assert out["ok"] is True, out
    assert [(i["name"], i["extra"], i["baggage"]) for i in out["fares"]["items"]] == [("Zero", 0, ["Mochila"]), ("Plus", 5178, ["Mochila", "Equipaje de mano", "Equipaje documentado"]), ("Plus", 5385, ["Mochila", "Equipaje de mano", "Equipaje documentado"])]
    assert page.evaluate("document.querySelectorAll('.cards-wrapper upselling-card').length") == 0


def test_on_the_phone_the_dialog_stays_open_after_generating_and_the_quotation_is_still_reported_because_its_own_address_exists(browser):
    stays = FORM.format(name="Edgar Duarte", phone="5512345678").replace("; document.getElementById('m').remove()", "")   # the quotation is made, the dialog does not go away (seen on the phone)
    page = _page_at(browser, "/checkout/PR32ff9f83503d4d92b1c5feb8ab73f92829890364/step/pivot", stays)
    out = _step(page, HOTEL_ONLY)
    assert out.get("ok") is True and out.get("quote_url", "").endswith("/quotations/PR32ff9f83503d4d92b1c5feb8ab73f92829890364") and _pressed(page) == ["open", "generate"]


def test_the_checkout_page_that_is_only_passed_through_is_waited_out_until_it_settles_on_the_form(browser):
    page = _page_at(browser, "/checkout/PR32ff9f83503d4d92b1c5feb8ab73f92829890364", FORM.format(name="Edgar Duarte", phone="5512345678")
                    + "<script>setTimeout(() => history.pushState(null, '', '/checkout/PR32ff9f83503d4d92b1c5feb8ab73f92829890364/step/pivot'), 1200)</script>")   # the portal moves to the phone's form a moment later
    out = _step(page, HOTEL_ONLY)
    assert out.get("ok") is True and out.get("quote_url", "").endswith("/quotations/PR32ff9f83503d4d92b1c5feb8ab73f92829890364") and _pressed(page) == ["open", "generate"]
    never = _page_at(browser, "/checkout/PR32ff9f83503d4d92b1c5feb8ab73f92829890364", "<p>cargando</p>")
    assert _step(never, HOTEL_ONLY) == {"ok": False, "reason": "quote_stuck"} and _pressed(never) == []                      # it never settles: it stops, pressing nothing


def _package_fare_picker(browser):
    """A package's flight picker (2026-10-31, read live): the flight's «Ver opciones» opens «Mejora tu tarifa» (Zero +0 selected, Switch Documentado +1,077, Smart +2,725), each card with «Seleccionar»."""
    cluster = _cluster("MEX", "CUN", ("18:55", "22:31"), ("06:01", "07:35"), "Aeroméxico", 37902, "aero").replace("</buy-button>", '</buy-button><a class="open-fares" data-mark="open-fares">Ver opciones</a>')
    card = lambda name, extra, on: (f'<upselling-card><div class="upselling-card{" -selected" if on else ""}"><b>{name}</b> <span>Cabina Económica</span> <span>+ MXN${extra}</span>'   # noqa: E731
                                    f'<button data-mark="pick-{name}">{"Seleccionado" if on else "Seleccionar"}</button></div></upselling-card>')
    dialog = ('<div class="cards-wrapper">' + card("Zero", "0", True) + card("Switch", "1,077", False) + card("Smart", "2,725", False)
              + '</div><p>Precio final del paquete para 2 personas MXN$ 39,056</p><button data-mark="continue">Continuar</button>')
    script = ("<script>window.__dialog = " + repr(dialog) + ";"
              "document.querySelectorAll('.open-fares').forEach((a) => a.addEventListener('click', () => { document.querySelector('#modal').innerHTML = window.__dialog;"
              "document.querySelectorAll('#modal .upselling-card button').forEach((b) => b.addEventListener('click', () => { document.querySelectorAll('#modal .upselling-card').forEach((c) => c.classList.remove('-selected')); b.closest('.upselling-card').classList.add('-selected'); })); }));</script>")
    return _page_at(browser, "/trip/flight/PR1", cluster + "<div id='modal'></div>" + script)


def test_a_package_flight_priced_with_a_better_fare_gets_that_fare_chosen_in_its_dialog_before_going_on(browser):
    page = _package_fare_picker(browser)
    out = _step(page, {**QUOTE, "fareExtra": 1077.0})
    assert out == {"ok": True, "step": "flight", "total": 39056} and _pressed(page) == ["open-fares", "pick-Switch", "continue"]      # not «Siguiente» of the flight: its base fare has no luggage


def test_a_package_fare_the_portal_does_not_offer_stops_the_walk_instead_of_quoting_another_fare(browser):
    page = _package_fare_picker(browser)
    assert _step(page, {**QUOTE, "fareExtra": 999.0}) == {"ok": False, "reason": "quote_fare_not_found"} and "continue" not in _pressed(page) and "aero" not in _pressed(page)


def test_the_new_tab_hoteldo_opens_for_the_finished_quotation_is_not_opened_and_the_page_gets_its_open_back(browser):
    """HotelDO's checkout runs window.open(<origin>/quotations/<id>, "_blank") after the answer of its call, which the pop-up blocker stops and asks about when the press was not a person's (2026-10-31).
    The page's `window.open` here only records its calls (a headless browser does not report the blocked ones)."""
    opens_a_tab = FORM.format(name="Edgar Duarte", phone="5512345678").replace("fetch('/__generated');", "fetch('/__generated'); setTimeout(() => window.open('/quotations/x', '_blank'), 300);")
    recorder = "<script>window.__opens = []; window.__mine = function () { window.__opens.push(1); return {}; }; window.open = window.__mine;</script>"
    page = _page_at(browser, "/checkout/PR32ff9f83503d4d92b1c5feb8ab73f92829890364/step/pivot", recorder + opens_a_tab)
    out = _step(page, HOTEL_ONLY)
    page.wait_for_timeout(1500)
    assert out.get("ok") is True and page.evaluate("window.__opens.length") == 0               # the page asked for a new tab and got nothing
    page.wait_for_timeout(15000)
    assert page.evaluate("window.open === window.__mine")                                       # and its own window.open is back


def test_a_selector_the_server_replaces_makes_the_walk_find_a_renamed_part_of_the_portal_and_the_kill_switch_goes_back(browser):
    """HotelDO renames «cluster-container»: with the built-in selector the flight is not found; with the server's config the walk goes on, without a new version of the extension (document 55)."""
    renamed = _cluster("MEX", "CUN", ("18:55", "22:31"), ("06:01", "07:35"), "Aeroméxico", 37902, "aero").replace("cluster-container", "vuelo-card")
    page = _page_at(browser, "/trip/flight/PR1", renamed)
    assert _step(page) == {"ok": False, "reason": "no_results"} or _step(page).get("ok") is False
    page = _page_at(browser, "/trip/flight/PR1", renamed)
    page.evaluate("VoyageLib.applyConfig({ selectors: { flightCard: '.vuelo-card' } })")
    assert _step(page) == {"ok": True, "step": "flight", "total": 37902.0} and _pressed(page) == ["aero"]
    page.evaluate("VoyageLib.applyConfig({})")


def test_the_first_five_distinct_photo_ids_of_the_cards_carousel_are_kept_in_order_and_a_card_without_photos_has_none(browser):
    """Read on the live portal (2026-10-31): the card's carousel carries about fourteen pictures as media.staticontent.com/media/pictures/<id>/<w>x<h>, each in two sizes."""
    ids = [f"{n:08x}-0000-4000-8000-{n:012x}" for n in range(1, 8)]
    pics = "".join(f'<img src="https://media.staticontent.com/media/pictures/{i}/316x311?t=1"><img src="https://media.staticontent.com/media/pictures/{i}/51x50?t=1">' for i in ids)
    card = lambda name, extra: (f'<div class="results-cluster-container accommodation-cluster">{extra}<h2 class="accommodation-name">{name}</h2><p class="first-message">5 noches, 2 personas</p>'   # noqa: E731
                                '<span class="base-price-value">13,309</span><span class="revenue-value">4,080</span><span class="main-value">17,389</span></div>')
    page = _page(browser, card("Con Fotos", pics) + card("Sin Fotos", ""))
    out = page.evaluate("VoyagePage.waitAndExtract(3000)")
    by_name = {h["hotel_name"]: h for h in out["hotels"]}
    assert by_name["Con Fotos"]["photos"] == ids[:5] and by_name["Sin Fotos"]["photos"] == []

