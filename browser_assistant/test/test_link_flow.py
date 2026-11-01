# -*- coding: utf-8 -*-
"""The one-tap link, end to end in a real Chromium with the Chrome build loaded: tapping a link with a search in its fragment makes the
extension resolve the city, go to the results, read the cards and show them in the overlay. A login in the middle is waited out.
The portal is faked with Playwright routes (no network, no real HotelDO)."""
import base64
import glob
import json
import os
import pathlib
import re
import tempfile

import pytest

sync_api = pytest.importorskip("playwright.sync_api")

from test_page_scripts import FARES_PAGE, FARES_SCRIPT, FARES_TARGET   # the same fare dialog, served by the fake portal

EXT = pathlib.Path(__file__).resolve().parents[1]
HOST = "https://t2.e-agencias.com"
REQUEST = {"mode": "hotels", "destination": "Cancun", "origin": "Ciudad de Mexico", "checkIn": "2026-11-12", "checkOut": "2026-11-17", "adults": 2, "childAges": []}
SUGGESTIONS = {"items": [{"items": [{"display": "Cancún, Quintana Roo, México", "target": {"type": "CITY", "gid": "CIT_1569", "code": "CUN"}}]}]}
RESULTS = """<html><body>
<div class="results-cluster-container accommodation-cluster"><h2 class="accommodation-name">Hotel Prueba</h2><span class="primary-tag-text">All inclusive</span>
  <p class="first-message">5 noches, 2 personas</p><span class="tax-message">Impuestos incluidos</span>
  <span class="base-price-value">10,000</span><span class="revenue-value">1,905</span><span class="main-value">11,905</span></div>
</body></html>"""


PACKAGE_RESULTS = """<html><body>
<div class="route"><img class="airline-icon" alt="Aeroméxico" src="/airline/AM"><span>MEX</span><b>21:00</b><span class="stops">Directo<i></i></span><span>CUN</span><b>00:32</b><sup>+1</sup></div>
<div class="route"><img class="airline-icon" alt="Aeroméxico" src="/airline/AM"><span>CUN</span><b>10:34</b><span class="stops">Directo<i></i></span><span>NLU</span><b>11:56</b></div>
<div class="results-cluster-container accommodation-cluster"><h2 class="accommodation-name">Riu Prueba</h2><span class="product-message">Vuelo + Alojamiento</span>
  <p class="first-message">Precio final por persona</p><span class="tax-message">Incluye impuestos, tasas y cargos</span>
  <span class="base-price-value">13,309</span><span class="revenue-value">4,080</span><span class="main-value">17,389</span></div>
</body></html>"""


def _flight_cluster(price, airline="Aeroméxico", stops="Directo"):
    return f"""<div class="cluster-container COMMON">
  <div class="sub-cluster"><span data-sfa-id="sense" style="text-transform:uppercase">Ida</span> <b>MEX</b> <b>CUN</b>
    <div data-sfa-id="airline-container">{airline}</div><div><b>21:00</b> <span data-sfa-id="stops-text">{stops}</span> <b>00:32</b> <sup>+1</sup></div>
    <i class="backpack-image baggage-icon -INCLUDED"></i></div>
  <div class="sub-cluster"><span data-sfa-id="sense" style="text-transform:uppercase">Regreso</span> <b>CUN</b> <b>NLU</b>
    <div data-sfa-id="airline-container">{airline}</div><div><b>10:34</b> <span data-sfa-id="stops-text">Directo</span> <b>11:56</b></div>
    <i class="backpack-image baggage-icon -INCLUDED"></i></div>
  <span data-sfa-id="total-desglose-desktop">Final 2 personasMXN${price}</span></div>"""


PICKER = ("<html><body><label><input type='checkbox' name='inline-filters-stops' value='NA' checked> Todas las escalas</label>"
          "<label><input type='checkbox' name='inline-filters-stops' value='NONE'> Directo</label>"
          + _flight_cluster("36,693") + _flight_cluster("38,167", "Viva") +
          "<script>document.querySelectorAll('input').forEach(i => i.addEventListener('change', () => document.body.appendChild(document.createElement('i'))))</script></body></html>")
PACKAGE = {**REQUEST, "mode": "packages"}

# The package picker as the real portal has it (read 2026-10-31): every option has «Ver opciones», which opens the dialog «Selecciona tu tarifa» (cards `.cards-wrapper upselling-card`, a cross `i.modal-close`).
_ICON = lambda kind, on: f'<i class="eva-3-icon-{kind}-filled -eva-3-icon-lg {"INCLUDED" if on else "NOT_INCLUDED"}"></i>'   # noqa: E731
_FARE_SETS = [[("Standard", "0", (1, 0, 0)), ("Standard", "2,757", (1, 0, 1)), ("Standard", "7,002", (1, 1, 1))],   # each flight has its OWN fares, so a read that takes the previous flight's dialog is told apart
              [("Zero", "0", (1, 0, 0)), ("Plus", "5,178", (1, 1, 1)), ("Plus", "5,385", (1, 1, 1))]]
PICKER_FARES = (PICKER.replace("</span></div>", "</span><a class=\"open-fares\">Ver opciones</a></div>")
                .replace("</body>", "<div id='modal'></div><script>"
                         "const SETS = " + str([[[n, e, list(i)] for n, e, i in fares] for fares in _FARE_SETS]).replace("'", '"') + ";"
                         "const icon = (k, on) => '<i class=\"eva-3-icon-' + k + '-filled -eva-3-icon-lg ' + (on ? 'INCLUDED' : 'NOT_INCLUDED') + '\"></i>';"
                         "window.addEventListener('popstate', () => { document.querySelector('#modal').innerHTML = ''; });"
                         "document.querySelectorAll('.open-fares').forEach((a, which) => a.addEventListener('click', () => { history.pushState(null, '', '#upselling'); const CARDS = SETS[which]; setTimeout(() => {"
                         "document.querySelector('#modal').innerHTML = '<i class=\"modal-close\"></i><div class=\"cards-wrapper\">' + CARDS.map((c, i) => '<upselling-card><div class=\"upselling-card' + (i === 0 ? ' -selected' : '') + '\">"
                         "<b>' + c[0] + '</b> <span>Cabina Económica</span> <span>+ MXN$' + c[1] + '</span> <span>Adicional por 3 personas</span>' + icon('backpack', c[2][0]) + icon('handbag', c[2][1]) + icon('suitcase', c[2][2]) + '</div></upselling-card>').join('') + '</div>';"
                         "}, 300); }));"   # the cross does nothing: only going back closes it, as on the phone
                         "</script></body>"))


QUOTATION_ID = "PRb77237f1bbd242f2b2ca1c753aa72cec29888675"
_GO = lambda path: f"onclick=\"location.href='{path}'\""   # noqa: E731  (the portal changes page when a button is pressed)
_RESULTS_PAGE = ("<html><body>"
                 "<div class='accommodation-cluster'><h2 class='accommodation-name'>Extended Suites Cancún Cumbres</h2><span class='main-value'>7,500</span><button>Ver detalle</button></div>"
                 f"<div class='accommodation-cluster'><h2 class='accommodation-name'>Grand Park Royal Cancún</h2><span class='main-value'>18,530</span><button {_GO('/trip/accommodations/detail/PRD1')}>Ver detalle</button></div></body></html>")
def _quote_cluster(airport, out_dep, out_arr, back_dep, back_arr, total, next_to="/trip/flight/PRF1"):
    leg = lambda a, b, dep, arr: (f"<div class='sub-cluster'><span data-sfa-id='sense'>Ida</span> <b>{a}</b> <b>{b}</b><div data-sfa-id='airline-container'>Aeroméxico</div>"   # noqa: E731
                                  f"<div><b>{dep}</b> <span>Directo</span> <b>{arr}</b></div></div>")
    return (f"<div class='cluster-container COMMON'>{leg(airport, 'CUN', out_dep, out_arr)}{leg('CUN', airport, back_dep, back_arr)}<span data-sfa-id='total-desglose-desktop'>Final 2 personasMXN${total}</span>"
            f"<buy-button><a {_GO(next_to)}><em>Siguiente</em></a></buy-button></div>")


QUOTE_FLOW = {
    "/trip/start/": "<html><body>Cargando…<script>setTimeout(() => location.replace('/trip/accommodations/results/PRTEST1?flow=FH&tripItem=H1'), 1500)</script></body></html>",   # like the real portal (2026-10-31): a loading page that moves to the list after a while
    "/trip/accommodations/results/": _RESULTS_PAGE,
    "/trip/accommodations/detail/": ("<html><body><div><span>Reserva flexible: Puedes cancelar gratis</span> Final cliente MXN$ 20,665 <button>Seleccionar</button></div>"
                                     f"<div><span>No puedes cancelar ni realizar cambios</span> Final cliente MXN$ 18,851 <button {_GO('/trip/flight/PRF1')}>Seleccionar</button></div></body></html>"),
    "/trip/flight/": "<html><body>" + _quote_cluster("NLU", "13:30", "16:56", "07:01", "08:35", "37,702") + _quote_cluster("MEX", "18:55", "22:31", "06:01", "07:35", "37,902", next_to="/trips/xs/PRS1") + "</body></html>",
    "/trips/xs/": f"<html><body><p>Final 2 personas MXN$37,902</p><button {_GO(f'/checkout/{QUOTATION_ID}/form')}>Comprar</button></body></html>",
    "/checkout/": ("<html><body><button onclick=\"document.getElementById('m').hidden = false\">Generar cotización</button><button onclick=\"window.__purchased = true; document.title = 'PURCHASED'\">Comprar</button>"
                   "<div id='m' hidden><input type='text' value='Edgar Duarte'><input type='tel' value='5512345678'><button onclick=\"document.getElementById('m').remove()\">Generar</button></div></body></html>"),
    "/quotations/": "<html><head><title>Cotización</title></head><body>Cotización para Cancún</body></html>",
}
_HOTEL_ONLY_CARDS = ("<html><body><div class='accommodation-cluster'><h2 class='accommodation-name'>Otro Hotel</h2><span class='main-value'>7,500</span><button>Ver detalle</button></div>"
                     f"<div class='accommodation-cluster'><h2 class='accommodation-name'>Urban Hotel</h2><span class='main-value'>4,602</span><button {_GO('/accommodations/detail/PRD1')}>Ver detalle</button></div></body></html>")
HOTEL_ONLY_FLOW = {   # a hotel-only trip: list, rates, summary («Siguiente»), the insurance step, the form and the public quotation
    "/accommodations/results/": _HOTEL_ONLY_CARDS,
    "/accommodations/detail/": f"<html><body><div><span>Reserva flexible: Puedes cancelar gratis</span> Final cliente MXN$ 4,602 <button {_GO('/trips/xs/PRS1')}>Seleccionar</button></div></body></html>",
    "/trips/xs/insurances/": ("<html><body><div><h3>Sin asistencia</h3><p>MXN$ 0</p>"
                              f"<button onclick=\"window.__insurance = 'none'\">Seleccionar</button></div><div><h3>Platino Nacional</h3><p>Por día, por persona MXN$ 37</p><button onclick=\"window.__insurance = 'PAID'\">Seleccionar</button></div>"
                              f"<button {_GO(f'/checkout/{QUOTATION_ID}/form')}>Siguiente</button></body></html>"),
    "/trips/xs/": f"<html><body><p>Precio final para 2 personas MXN$ 4,602</p><button {_GO('/trips/xs/insurances/PRI1')}>Siguiente</button></body></html>",
    "/checkout/": ("<html><body><button onclick=\"document.getElementById('m').hidden = false\">Generar cotización</button><button onclick=\"window.__purchased = true\">Comprar</button>"
                   "<div id='m' hidden><input type='text' placeholder='Ingresa nombre y apellido del cliente'><input type='text' placeholder='Ingresa el telefono del cliente'><input type='text' placeholder='Ingresa las direcciones de email separadas por coma'>"
                   "<button onclick=\"window.__typed = Array.from(document.querySelectorAll('#m input')).map(i => i.value); document.getElementById('m').remove()\">Generar</button></div></body></html>"),
    "/quotations/": "<html><head><title>Cotización</title></head><body>Cotización para Yucatán</body></html>",
}
def _flight_quote_cluster(out_dep, out_arr, back_dep, back_arr, total, mark):
    leg = lambda a, b, dep, arr: (f"<div class='sub-cluster'><span data-sfa-id='sense'>Ida</span> <b>{a}</b> <b>{b}</b><div data-sfa-id='airline-container'>Aeroméxico</div>"   # noqa: E731
                                  f"<div><b>{dep}</b> <span data-sfa-id='stops-text'>Directo</span> <b>{arr}</b></div></div>")
    return (f"<div class='cluster-container COMMON'>{leg('MEX', 'CUN', out_dep, out_arr)}{leg('CUN', 'MEX', back_dep, back_arr)}<span data-sfa-id='total-desglose-desktop'>Precio finalMXN${total}</span>"
            f"<a class='open-fares' onclick=\"window.__opened = '{mark}'; document.getElementById('modal').innerHTML = document.getElementById('dialog').innerHTML\">Ver opciones</a></div>")


FLIGHT_ONLY_FLOW = {   # a flight-only trip: the options, the fares dialog of one of them, the form and the public quotation (no hotel, no summary, no insurance)
    "/shop/flights/results/": ("<html><body>" + _flight_quote_cluster("19:55", "23:28", "06:01", "07:35", "3,625", "other") + _flight_quote_cluster("13:30", "16:56", "10:34", "11:56", "3,628", "wanted")
                               + "<div id='modal'></div><template id='dialog'><div class='cards-wrapper'><upselling-card><div class='upselling-card -selected'><b>Light</b> <span>Cabina Económica</span> <span>+ MXN$0</span></div></upselling-card>"
                               "<upselling-card><div class='upselling-card'><b>Basic</b> <span>Cabina Económica</span> <span>+ MXN$686</span></div></upselling-card></div><p>Precio final del vuelo para 1 persona MXN$ 3,628</p>"
                               f"<button onclick=\"location.href = '/checkout/{QUOTATION_ID}/form?via=' + window.__opened\">Continuar</button></template></body></html>"),
    "/checkout/": QUOTE_FLOW["/checkout/"],
    "/quotations/": "<html><head><title>Cotización</title></head><body>Cotización de vuelo</body></html>",
}
HOTEL_ONLY_QUOTE = {"hotel": "Urban Hotel", "legs": [], "hotelOnly": True, "freeCancellation": True, "total": 4602, "currency": "MXN", "agent": {"name": "Edgar Duarte", "phone": "5512345678", "email": "edgar@example.test"}}
QUOTE_PACKAGE = {"hotel": "Grand Park Royal Cancún", "freeCancellation": False, "total": 37902, "currency": "MXN",
                 "legs": [{"from": "MEX", "to": "CUN", "depart": "18:55", "arrive": "22:31", "airline": "Aeroméxico"}, {"from": "CUN", "to": "MEX", "depart": "06:01", "arrive": "07:35", "airline": "Aeroméxico"}]}


def link(request=REQUEST):
    return f"{HOST}/#v=" + base64.urlsafe_b64encode(json.dumps(request).encode()).decode().rstrip("=")


def _chromium():
    local = os.environ.get("LOCALAPPDATA", "")
    found = sorted(glob.glob(os.path.join(local, "ms-playwright", "chromium-*", "chrome-win64", "chrome.exe")))
    return found[-1] if found else None


@pytest.fixture()
def world():
    path = _chromium()
    if not path:
        pytest.skip("no Chromium available")
    state = {"logged_in": True, "visited": [], "urls": [], "posted": [], "post_status": 200}
    with sync_api.sync_playwright() as p, tempfile.TemporaryDirectory() as profile:
        ctx = p.chromium.launch_persistent_context(
            profile, executable_path=path, headless=False,
            args=["--headless=new", f"--disable-extensions-except={EXT}", f"--load-extension={EXT}",
                  "--host-resolver-rules=MAP staff-bot-web-production.up.railway.app 127.0.0.1"],   # whatever escapes the fake route can never reach the real server
        )

        def serve(route):
            url = route.request.url
            path_ = url[len(HOST):].split("?")[0]
            state["visited"].append(path_)
            state["urls"].append(url)
            if "/suggestions" in url:
                route.fulfill(status=200, content_type="application/json", body=json.dumps(SUGGESTIONS))
            elif path_.startswith("/login"):
                route.fulfill(status=200, content_type="text/html", body="<html><body>Inicia sesión</body></html>")
            elif not state["logged_in"]:
                route.fulfill(status=200, content_type="text/html", body="<html><body><script>location.replace('/login/signin')</script></body></html>")
            elif state.get("quote_flow") and next((k for k in (FLIGHT_ONLY_FLOW if state.get("flight_only") else HOTEL_ONLY_FLOW if state.get("hotel_only") else QUOTE_FLOW) if path_.startswith(k)), None):
                flow = FLIGHT_ONLY_FLOW if state.get("flight_only") else HOTEL_ONLY_FLOW if state.get("hotel_only") else QUOTE_FLOW
                route.fulfill(status=200, content_type="text/html; charset=utf-8", body=flow[next(k for k in flow if path_.startswith(k))])
            elif path_.startswith("/trip/start/"):   # the portal ends a package search on its results page, under the results address
                route.fulfill(status=200, content_type="text/html; charset=utf-8", body=PACKAGE_RESULTS.replace("<html><body>", "<html><body><script>history.replaceState(null, '', '/trip/accommodations/results/PRTEST1?searchParams=abc&tripItem=H1&searchId=s1&stepNum=0&abcv=zz&currency=MXN&flow=FH&pageviewId=old')</script>", 1))
            elif path_.startswith("/trip/accommodations/results/"):
                header_less = re.sub(r'<div class="route">.*?</div>\n', "", PACKAGE_RESULTS)   # a results page whose flight header is not there (seen on 2026-10-28)
                route.fulfill(status=200, content_type="text/html; charset=utf-8", body=header_less if state.get("no_header") else PACKAGE_RESULTS)
            elif path_.startswith("/trip/flight/"):
                picker = "<html><body>nada</body></html>" if state.get("picker_empty") else PICKER_FARES if state.get("picker_fares") else PICKER.replace("cluster-container COMMON", "cluster-container SELECTED", 1) if state.get("no_header") else PICKER
                route.fulfill(status=200, content_type="text/html; charset=utf-8", body=picker)
            elif path_.startswith("/shop/flights/results/"):   # a flight search: the options and, per option, the fare dialog
                route.fulfill(status=200, content_type="text/html; charset=utf-8", body=f"<html><body>{FARES_PAGE}<script>{FARES_SCRIPT}</script></body></html>")
            elif path_.startswith("/accommodations/results/"):
                unfiltered = state.get("unfiltered_first") and not state.get("served_unfiltered")   # the portal's list WITHOUT the filter the address asked for, once (Gisela's phone, 2026-10-31)
                if unfiltered:
                    state["served_unfiltered"] = True
                route.fulfill(status=200, content_type="text/html", body=RESULTS.replace("Hotel Prueba", "Hotel Sin Plan").replace("All inclusive", "") if unfiltered else "<html><body>Sin resultados</body></html>" if state.get("no_results") else RESULTS)
            else:
                route.fulfill(status=200, content_type="text/html", body="<html><body>inicio</body></html>")

        def voyage(route):
            req = route.request
            if req.url.endswith("/extension/config.json"):   # the selectors the server publishes: not a result; a test can set state["config"]
                state["config_asked"] = state.get("config_asked", 0) + 1
                return route.fulfill(status=200, content_type="application/json", body=json.dumps(state.get("config", {"selectors": {}})))
            body = req.post_data_json if req.post_data else None
            if isinstance(body, dict) and "awake" in body:   # the tone's state travels with every result: kept apart so the tests compare what the search itself said
                state.setdefault("awake", []).append(body.pop("awake"))
            state["posted"].append({"url": req.url, "auth": req.headers.get("authorization"), "body": body})
            reply = {"status": "received"}
            if state.get("update"):   # the server says a newer version exists
                reply["update"] = state["update"]
            if state.get("followups") and "/30/results" in req.url:   # the answer to a search may carry the quotations to make next; from then on the fake portal serves the hotel-only trip
                reply["followups"] = state["followups"]
                state["quote_flow"], state["hotel_only"] = True, True
            route.fulfill(status=state["post_status"], content_type="application/json", body=json.dumps(reply))

        ctx.route(f"{HOST}/**", serve)
        ctx.route("https://staff-bot-web-production.up.railway.app/**", voyage)
        yield ctx, state
        ctx.close()


def overlay_text(page):
    return page.evaluate("() => { const h = document.getElementById('voyage-overlay'); return h ? h.shadowRoot.textContent : null; }")


def wait_overlay(page, needle, ms=15000):
    page.wait_for_function(
        "(n) => { const h = document.getElementById('voyage-overlay'); return !!h && h.shadowRoot.textContent.includes(n); }",
        arg=needle, timeout=ms,
    )


def test_tapping_the_link_runs_the_search_and_shows_the_results_on_the_page(world):
    ctx, state = world
    page = ctx.new_page()
    page.goto(link())
    wait_overlay(page, "1 opciones leídas")
    text = overlay_text(page)
    assert "Hotel Prueba" in text and "$11,905 MXN" in text and "Total desde $11,905 MXN (impuestos incluidos)" in text
    assert any(v.startswith("/accommodations/results/CIT_1569/2026-11-12/2026-11-17/2") for v in state["visited"])
    assert page.url.startswith(f"{HOST}/accommodations/results/") and "#v=" not in page.url   # the fragment is gone from the address bar


def test_a_login_in_the_middle_is_waited_out_and_the_search_continues_after_it(world):
    ctx, state = world
    state["logged_in"] = False
    page = ctx.new_page()
    page.goto(link())
    wait_overlay(page, "Inicia sesión en HotelDO")
    assert not any(v.startswith("/accommodations/") for v in state["visited"])   # nothing was searched without a session
    state["logged_in"] = True                                                      # the person signs in...
    page.goto(f"{HOST}/")                                                          # ...and lands on the portal's home page
    wait_overlay(page, "1 opciones leídas")
    assert "Hotel Prueba" in overlay_text(page)


def test_an_invalid_link_says_so_and_searches_nothing(world):
    ctx, state = world
    page = ctx.new_page()
    page.goto(link({**REQUEST, "adults": 99}))
    wait_overlay(page, "no es válido")
    assert not any(v.startswith("/accommodations/") or "/suggestions" in v for v in state["visited"])


SERVER = "https://staff-bot-web-production.up.railway.app"
TOKEN = "t" * 43


def voyage_link(job=7, callback=None):
    return link({**REQUEST, "job": job, "token": TOKEN, "callback": callback or f"{SERVER}/api/portal-quotes/{job}/results"})


def wait_posted(page, state, ms=15000):
    """Playwright's sync API runs the route handlers only while a Playwright call is in progress, so the wait is made of its own short waits (a `time.sleep` would starve them)."""
    waited = 0
    while waited < ms and not state["posted"]:
        page.wait_for_timeout(200)
        waited += 200


def test_a_link_from_voyage_posts_what_it_read_to_voyage_with_its_token(world):
    ctx, state = world
    page = ctx.new_page()
    page.goto(voyage_link())
    wait_overlay(page, "te llegan por WhatsApp")
    assert "segundo plano" not in overlay_text(page) and "Extensión" not in overlay_text(page)      # nothing about the version or the tone while the tone is not running
    assert len(state["posted"]) == 1
    sent = state["posted"][0]
    assert sent["url"] == f"{SERVER}/api/portal-quotes/7/results" and sent["auth"] == f"Bearer {TOKEN}"
    assert sent["body"]["ok"] is True and [h["hotel_name"] for h in sent["body"]["hotels"]] == ["Hotel Prueba"] and sent["body"]["hotels"][0]["price_client"] == 11905
    from staff_bot_v2 import portal_quotes   # the contract between the two sides: what the extension really sent is what the server accepts
    assert portal_quotes.clean_result(sent["body"])["hotels"][0]["price_client"] == 11905.0


def test_a_failure_is_reported_to_voyage_too(world):
    ctx, state = world
    state["no_results"] = True
    page = ctx.new_page()
    page.goto(voyage_link())
    wait_posted(page, state, 50000)
    assert state["posted"], (overlay_text(page), state["visited"][-6:])
    assert state["posted"][0]["body"] == {"ok": False, "reason": "no_results"}
    assert "Se lo avisé a Voyage" in overlay_text(page)


def test_a_link_naming_another_server_is_refused_and_nothing_is_posted(world):
    ctx, state = world
    page = ctx.new_page()
    page.goto(voyage_link(callback="https://evil.example/api/portal-quotes/7/results"))
    wait_overlay(page, "no es válido")
    assert state["posted"] == []


QUERY = {"stars": ["5", "4"], "meal_plans": ["A"], "rate_score": ["9"], "sorting": ["total_price_ascending"]}


def test_a_link_with_portal_filters_opens_the_results_already_filtered_and_sorted(world):
    ctx, state = world
    page = ctx.new_page()
    page.goto(link({**REQUEST, "query": QUERY}))
    wait_overlay(page, "1 opciones leídas")
    results = [u for u in state["urls"] if "/accommodations/results/" in u]
    assert results and results[0].endswith("reSearch=true&stars=5&stars=4&meal_plans=A&rate_score=9&sorting=total_price_ascending")


def test_a_link_asking_for_any_other_parameter_is_refused_and_nothing_is_opened(world):
    ctx, state = world
    page = ctx.new_page()
    page.goto(link({**REQUEST, "query": {"stars": ["5"], "redirect": ["https://evil.example"]}}))
    wait_overlay(page, "no es válido")
    assert not any("/accommodations/" in u or "/suggestions" in u for u in state["urls"])


def test_a_link_built_by_the_server_with_filters_is_understood_by_the_extension(world):
    """The contract between both sides: the link `portal_quotes.build_link` really writes, for real filters, opens the filtered search and the result is posted back."""
    from datetime import date
    from staff_bot_v2 import portal_quotes
    ctx, state = world
    request = portal_quotes.clean_request({"mode": "hotels", "destination": "Cancún", "check_in": "2026-11-12", "check_out": "2026-11-17", "adults": 2, "child_ages": [],
                                           "filters": {"min_stars": 4, "all_inclusive": True, "min_rating": 9, "max_total": 40000}}, today=date(2026, 10, 28))
    page = ctx.new_page()
    page.goto(portal_quotes.build_link("t2.e-agencias.com", 7, TOKEN, request, SERVER))
    wait_overlay(page, "te llegan por WhatsApp")
    results = [u for u in state["urls"] if "/accommodations/results/" in u]
    from urllib.parse import parse_qs, urlsplit
    asked = parse_qs(urlsplit(results[0]).query)   # the budget now goes to the portal too (hotel-only): every filter is a parameter of the address
    assert results and asked["stars"] == ["4", "5"] and asked["meal_plans"] == ["A"] and asked["rate_score"] == ["9"] and asked["total_price_range"] == ["0-40000"] and asked["sorting"] == ["total_price_ascending"]
    assert len(state["posted"]) == 1 and state["posted"][0]["url"] == f"{SERVER}/api/portal-quotes/7/results"


def test_a_package_link_also_reads_the_flight_picker_and_posts_the_alternatives_with_the_hotels(world):
    ctx, state = world
    page = ctx.new_page()
    page.goto(link({**PACKAGE, "job": 8, "token": TOKEN, "callback": f"{SERVER}/api/portal-quotes/8/results", "flightQuery": {"stops": ["NONE"]}}))
    wait_posted(page, state, 30000)
    assert len(state["posted"]) == 1
    body = state["posted"][0]["body"]
    assert body["ok"] is True and [h["hotel_name"] for h in body["hotels"]] == ["Riu Prueba"] and body["base_hotel"] == "Riu Prueba"
    assert [(o["price_total"], o["legs"][0]["airline"]) for o in body["flight_options"]] == [(36693.0, "Aeroméxico"), (38167.0, "Viva")]
    picker = [u for u in state["urls"] if "/trip/flight/" in u]
    assert len(picker) == 1 and "/PRTEST1?" in picker[0] and "tripItem=F0" in picker[0] and "stepNum=1" in picker[0] and "searchId=s1" in picker[0]   # the package's own address, path swapped
    from staff_bot_v2 import portal_quotes   # the contract between the two sides
    clean = portal_quotes.clean_result(body)
    assert len(clean["flight_options"]) == 2 and clean["base_hotel"] == "Riu Prueba"


def test_a_fares_link_opens_the_flight_reads_its_fare_dialog_and_posts_the_fares(world):
    ctx, state = world
    page = ctx.new_page()
    page.goto(link({**REQUEST, "mode": "flights", "job": 9, "token": TOKEN, "callback": f"{SERVER}/api/portal-quotes/9/results", "faresFor": FARES_TARGET}))
    wait_posted(page, state, 30000)
    assert len(state["posted"]) == 1
    body = state["posted"][0]["body"]
    assert body["ok"] is True and [i["name"] for i in body["fares"]["items"]] == ["Light", "Basic", "Am Plus Basic", "Classic", "Flex"] and body["fares"]["base_total"] == 7472.0
    assert any(v.startswith("/shop/flights/results/roundtrip/CUN/CUN/2026-11-12/2026-11-17/2/0/0") for v in state["visited"])
    from staff_bot_v2 import portal_quotes   # the contract between the two sides
    assert len(portal_quotes.clean_result(body, "flights")["fares"]["items"]) == 5


def test_a_package_whose_results_page_has_no_flight_header_takes_the_selected_flight_from_the_picker(world):
    ctx, state = world
    state["no_header"] = True
    page = ctx.new_page()
    page.goto(link({**PACKAGE, "job": 10, "token": TOKEN, "callback": f"{SERVER}/api/portal-quotes/10/results"}))
    wait_posted(page, state, 70000)
    body = state["posted"][0]["body"]
    assert [h["hotel_name"] for h in body["hotels"]] == ["Riu Prueba"] and len(body["flight_options"]) == 2
    assert [(leg["from"], leg["to"]) for leg in body["flight"]] == [("MEX", "CUN"), ("CUN", "NLU")] and body["flight"][0]["airline"] == "Aeroméxico"   # the picker's selected combination
    from staff_bot_v2 import portal_quotes
    assert len(portal_quotes.clean_result(body)["flight"]) == 2


def test_a_picker_that_gives_no_options_leaves_the_hotels_alone_and_says_why(world):
    ctx, state = world
    state["picker_empty"] = True
    page = ctx.new_page()
    page.goto(link({**PACKAGE, "job": 11, "token": TOKEN, "callback": f"{SERVER}/api/portal-quotes/11/results"}))
    wait_overlay(page, "No pude leer las opciones de vuelo del paquete (no_results)", 120000)   # two tries of 30 s: the picker is reloaded once
    wait_posted(page, state, 20000)
    body = state["posted"][0]["body"]
    assert [h["hotel_name"] for h in body["hotels"]] == ["Riu Prueba"] and "flight_options" not in body



def test_a_quotation_link_walks_the_portal_to_the_quotation_and_posts_its_address_without_buying(world):
    ctx, state = world
    state["quote_flow"] = True
    page = ctx.new_page()
    page.goto(link({**REQUEST, "mode": "quote", "query": {}, "quote": QUOTE_PACKAGE, "job": 9, "token": TOKEN, "callback": f"{SERVER}/api/portal-quotes/9/results"}))
    wait_posted(page, state, 90000)
    assert state["posted"], (overlay_text(page), state["visited"][-8:])
    sent = state["posted"][0]
    assert sent["url"] == f"{SERVER}/api/portal-quotes/9/results" and sent["auth"] == f"Bearer {TOKEN}"
    assert sent["body"] == {"ok": True, "quote_url": f"{HOST}/quotations/{QUOTATION_ID}", "total": 37902}
    walked = [v.split("?")[0] for v in state["visited"] if not v.startswith("/login") and "/suggestions" not in v]
    for prefix in ("/trip/accommodations/detail/", "/trip/flight/", "/trips/xs/", f"/checkout/{QUOTATION_ID}/form", f"/quotations/{QUOTATION_ID}"):
        assert any(w.startswith(prefix) for w in walked), (prefix, walked)
    assert not any(page_.evaluate("() => window.__purchased === true") for page_ in ctx.pages)      # the form's own «Comprar» was never pressed
    from staff_bot_v2 import portal_quotes   # the contract between the two sides: what the extension sent is what the server accepts
    assert portal_quotes.clean_result(sent["body"], "quote")["quote"]["url"] == f"{HOST}/quotations/{QUOTATION_ID}"
    wait_overlay(page, "la cotización te llega por WhatsApp")
    assert f"{HOST}/quotations/{QUOTATION_ID}" not in overlay_text(page) and "37,902" not in overlay_text(page)      # everything happens on WhatsApp: the panel is one line, not the quotation


def test_a_quotation_whose_hotel_is_not_on_the_page_stops_at_once_and_says_so_to_voyage(world):
    ctx, state = world
    state["quote_flow"] = True
    page = ctx.new_page()
    page.goto(link({**REQUEST, "mode": "quote", "query": {}, "quote": {**QUOTE_PACKAGE, "hotel": "Hotel Que No Esta"}, "job": 9, "token": TOKEN, "callback": f"{SERVER}/api/portal-quotes/9/results"}))
    wait_posted(page, state, 60000)
    body = state["posted"][0]["body"] if state["posted"] else None
    assert body and body["ok"] is False and body["reason"] == "quote_hotel_not_found" and body["detail"].startswith("vi 2 tarjetas"), (overlay_text(page), state["visited"][-6:])   # and what the page showed travels with it
    assert not any(v.startswith("/trip/accommodations/detail/") for v in state["visited"])


def test_a_hotel_only_quotation_link_walks_the_hotel_only_pages_chooses_no_insurance_types_the_agents_data_and_posts_the_address(world):
    ctx, state = world
    state["quote_flow"] = True
    state["hotel_only"] = True
    page = ctx.new_page()
    page.goto(link({**REQUEST, "mode": "quote", "origin": "", "query": {}, "quote": HOTEL_ONLY_QUOTE, "job": 11, "token": TOKEN, "callback": f"{SERVER}/api/portal-quotes/11/results"}))
    wait_posted(page, state, 90000)
    assert state["posted"], (overlay_text(page), state["visited"][-8:])
    sent = state["posted"][0]
    assert sent["url"] == f"{SERVER}/api/portal-quotes/11/results" and sent["body"] == {"ok": True, "quote_url": f"{HOST}/quotations/{QUOTATION_ID}", "total": 4602}
    walked = [v.split("?")[0] for v in state["visited"] if not v.startswith("/login") and "/suggestions" not in v]
    for prefix in ("/accommodations/detail/", "/trips/xs/PR", "/trips/xs/insurances/", f"/checkout/{QUOTATION_ID}/form", f"/quotations/{QUOTATION_ID}"):
        assert any(w.startswith(prefix) for w in walked), (prefix, walked)
    assert not any(w.startswith("/trip/") for w in walked)                                          # no package page was visited
    checkout = next(pg for pg in ctx.pages if "/checkout/" in pg.url)
    assert checkout.evaluate("window.__typed") == ["Edgar Duarte", "5512345678", "edgar@example.test"] and checkout.evaluate("window.__purchased === true") is False
    insurance = [pg for pg in ctx.pages if pg.url.startswith(f"{HOST}/trips/xs/insurances/")]
    from staff_bot_v2 import portal_quotes
    assert portal_quotes.clean_result(sent["body"], "quote")["quote"]["url"] == f"{HOST}/quotations/{QUOTATION_ID}"

def test_an_expired_link_says_so_and_reads_nothing_from_the_portal(world):
    ctx, state = world
    page = ctx.new_page()
    page.goto(link({**REQUEST, "job": 7, "token": TOKEN, "callback": f"{SERVER}/api/portal-quotes/7/results", "exp": 1700000000}))
    wait_overlay(page, "Este enlace venció")
    assert not any(v.startswith("/accommodations/") or "/suggestions" in v for v in state["visited"]) and state["posted"] == []   # nothing was searched and nothing was posted


def test_a_link_that_expires_while_it_searches_says_the_answer_did_not_arrive(world):
    ctx, state = world
    state["post_status"] = 410
    page = ctx.new_page()
    page.goto(voyage_link())
    wait_overlay(page, "El enlace venció mientras buscaba")
    assert "Hotel Prueba" in overlay_text(page)                                                      # what it read is still on the screen


FLIGHT_ONLY_QUOTE = {"hotel": "Vuelo Ciudad de Mexico - Cancun", "flightOnly": True, "freeCancellation": False, "total": 3628, "currency": "MXN", "agent": {"name": "Edgar Duarte", "phone": "5512345678", "email": "edgar@example.test"},
                     "legs": [{"from": "MEX", "to": "CUN", "depart": "13:30", "arrive": "16:56", "airline": "Aeroméxico"}, {"from": "CUN", "to": "MEX", "depart": "10:34", "arrive": "11:56", "airline": "Aeroméxico"}]}


def test_a_flight_only_quotation_link_opens_the_fares_dialog_of_that_flight_continues_with_its_selected_fare_and_posts_the_address(world):
    ctx, state = world
    state["quote_flow"] = True
    state["flight_only"] = True
    page = ctx.new_page()
    page.goto(link({**REQUEST, "mode": "quote", "origin": "Ciudad de Mexico", "adults": 1, "childAges": [], "query": {}, "quote": FLIGHT_ONLY_QUOTE, "job": 12, "token": TOKEN, "callback": f"{SERVER}/api/portal-quotes/12/results"}))
    wait_posted(page, state, 90000)
    assert state["posted"], (overlay_text(page), state["visited"][-8:])
    sent = state["posted"][0]
    assert sent["url"] == f"{SERVER}/api/portal-quotes/12/results" and sent["body"] == {"ok": True, "quote_url": f"{HOST}/quotations/{QUOTATION_ID}", "total": 3628}
    walked = [v.split("?")[0] for v in state["visited"] if not v.startswith("/login") and "/suggestions" not in v]
    assert any(w.startswith("/shop/flights/results/roundtrip/") for w in walked) and any(w.startswith(f"/checkout/{QUOTATION_ID}/form") for w in walked)
    assert not any(w.startswith("/trip/") or w.startswith("/accommodations/") or w.startswith("/trips/") for w in walked)   # no hotel, package or summary page was visited
    assert any(u.endswith("/form?via=wanted") for u in state["urls"]) and not any("via=other" in u for u in state["urls"])   # the option told apart by its times and price, not the other one
    checkout = next(pg for pg in ctx.pages if "/checkout/" in pg.url)
    assert checkout.evaluate("window.__purchased === true") is False
    from staff_bot_v2 import portal_quotes
    assert portal_quotes.clean_result(sent["body"], "quote")["quote"]["url"] == f"{HOST}/quotations/{QUOTATION_ID}"


def _fragment(request):
    return base64.urlsafe_b64encode(json.dumps(request).encode()).decode().rstrip("=")


def test_a_search_whose_answer_carries_quotations_makes_them_one_after_the_other_in_the_same_tab_and_posts_each(world):
    ctx, state = world
    quote_job = lambda job: {**REQUEST, "mode": "quote", "origin": "", "query": {}, "quote": HOTEL_ONLY_QUOTE, "job": job, "token": TOKEN, "callback": f"{SERVER}/api/portal-quotes/{job}/results"}   # noqa: E731
    state["followups"] = [_fragment(quote_job(31)), _fragment(quote_job(32))]
    page = ctx.new_page()
    page.goto(link({**REQUEST, "job": 30, "token": TOKEN, "callback": f"{SERVER}/api/portal-quotes/30/results"}))
    waited = 0
    while waited < 150000 and len(state["posted"]) < 3:
        page.wait_for_timeout(300)
        waited += 300
    assert [p["url"].rsplit("/", 2)[-2] for p in state["posted"]] == ["30", "31", "32"], (overlay_text(page), state["visited"][-8:])
    assert state["posted"][0]["body"]["ok"] is True and all(p["body"] == {"ok": True, "quote_url": f"{HOST}/quotations/{QUOTATION_ID}", "total": 4602} for p in state["posted"][1:])
    assert not any("#v=" in u and "/q/" in u for u in state["urls"])
    assert sum("/suggestions" in u for u in state["urls"]) == 1                                         # the destination was resolved once, by the first search: the quotations went back to its list, they did not search again


def test_a_package_whose_luggage_was_asked_reads_the_fares_of_its_flights_and_posts_them_with_the_options(world):
    ctx, state = world
    state["picker_fares"] = True
    page = ctx.new_page()
    page.goto(link({**PACKAGE, "job": 8, "token": TOKEN, "callback": f"{SERVER}/api/portal-quotes/8/results", "flightQuery": {"baggage": ["carry_on"]}}))
    wait_posted(page, state, 90000)
    assert len(state["posted"]) == 1, overlay_text(page)
    options = state["posted"][0]["body"]["flight_options"]
    assert len(options) == 2 and all(o.get("fares") for o in options), [(o["price_total"], o.get("fares")) for o in options]   # the fares of each flight travel with it
    assert [f["extra"] for f in options[0]["fares"]] == [0, 2757, 7002] and options[0]["fares"][2]["baggage"] == ["Mochila", "Equipaje de mano", "Equipaje documentado"]
    assert [f["extra"] for f in options[1]["fares"]] == [0, 5178, 5385]                                                   # the second flight's own: the first one's dialog was closed (going back) before it was opened
    from staff_bot_v2 import portal_quotes
    clean = portal_quotes.clean_result(state["posted"][0]["body"])
    assert all(o.get("fares") for o in clean["flight_options"])                                                         # and the server keeps them


NEW_VERSION = {"version": "0.9.99", "url": f"{SERVER}/extension/voyage-assistant-0.9.99.xpi"}


def test_when_the_server_says_a_newer_version_exists_the_panel_gets_a_button_with_its_install_address_that_stays(world):
    ctx, state = world
    state["update"] = NEW_VERSION
    page = ctx.new_page()
    page.goto(voyage_link())
    wait_overlay(page, "te llegan por WhatsApp")
    link = page.evaluate("() => { const a = document.getElementById('voyage-overlay').shadowRoot.querySelector('.update a'); return a ? [a.href, a.textContent] : null; }")
    assert link == [NEW_VERSION["url"], "Actualizar la extensión a la versión 0.9.99"]                       # and it is still there after the panel was redrawn with the results


def test_an_update_notice_that_is_not_a_plain_version_with_an_address_on_voyages_server_is_dropped(world):
    ctx, state = world
    for bad in ({"version": "0.9.99", "url": "https://evil.example/extension/voyage-assistant-0.9.99.xpi"}, {"version": "x<script>", "url": NEW_VERSION["url"]},
                {"version": "0.9.99", "url": f"{SERVER}/other/voyage-assistant-0.9.99.xpi"}, {"version": "0.9.99", "url": f"{SERVER}/extension/voyage-assistant-0.9.99.exe"}):
        state["update"] = bad
        state["posted"].clear()
        page = ctx.new_page()
        page.goto(voyage_link())
        wait_overlay(page, "te llegan por WhatsApp")
        assert page.evaluate("() => !!document.getElementById('voyage-overlay').shadowRoot.querySelector('.update')") is False, bad
        page.close()


def test_a_queue_left_waiting_is_continued_by_the_next_portal_page_that_loads(world):
    ctx, state = world
    state["quote_flow"], state["hotel_only"] = True, True
    token = _fragment({**REQUEST, "mode": "quote", "origin": "", "query": {}, "quote": HOTEL_ONLY_QUOTE, "job": 31, "token": TOKEN, "callback": f"{SERVER}/api/portal-quotes/31/results"})
    sw = ctx.service_workers[0] if ctx.service_workers else ctx.wait_for_event("serviceworker", timeout=15000)
    sw.evaluate("(t) => chrome.storage.local.set({ queue: { items: [t], at: Date.now() } })", token)   # as if the browser had been frozen between two quotations
    page = ctx.new_page()
    page.goto(HOST + "/")                                                                                 # the person comes back and any portal page loads
    waited = 0
    while waited < 120000 and not state["posted"]:
        page.wait_for_timeout(300)
        waited += 300
    assert state["posted"] and state["posted"][0]["url"].endswith("/api/portal-quotes/31/results") and state["posted"][0]["body"]["ok"] is True, (overlay_text(page), state["visited"][-6:])


def test_the_panel_says_the_person_can_leave_as_soon_as_the_tone_runs_and_not_before(world):
    """Edgar, 2026-10-31: not at the end of the walk, and no line about the version. The tone's state is what `Awake` in the background writes (`awake.worked`)."""
    ctx, state = world
    sw = ctx.service_workers[0] if ctx.service_workers else ctx.wait_for_event("serviceworker", timeout=15000)
    sw.evaluate("() => chrome.storage.local.set({ awake: { worked: true, on: true } })")
    try:
        page = ctx.new_page()
        page.goto(voyage_link())
        wait_overlay(page, "Ya puedes salir de esta pantalla: sigo trabajando en segundo plano.")
        assert "Extensión" not in overlay_text(page)
    finally:
        sw.evaluate("() => chrome.storage.local.remove('awake')")


def test_every_result_says_whether_the_background_tone_ran(world):
    ctx, state = world
    page = ctx.new_page()
    page.goto(voyage_link())
    wait_posted(page, state, 20000)
    assert state["awake"] == ["none"]      # headless Chromium has no tone (the Firefox build does: «on» when it started)


def test_a_list_that_ignored_the_all_inclusive_filter_is_searched_again_once_before_it_is_trusted(world):
    ctx, state = world
    state["unfiltered_first"] = True
    page = ctx.new_page()
    page.goto(link({**REQUEST, "query": {"meal_plans": ["A"], "sorting": ["total_price_ascending"]}, "job": 41, "token": TOKEN, "callback": f"{SERVER}/api/portal-quotes/41/results"}))
    wait_posted(page, state, 60000)
    assert [h["hotel_name"] for h in state["posted"][0]["body"]["hotels"]] == ["Hotel Prueba"]          # the second list, the filtered one: the first (no plan on any card) was not sent
    assert sum(v.startswith("/accommodations/results/") for v in state["visited"]) >= 2


def test_the_session_link_posts_the_cookies_of_the_signed_in_tab_to_voyage_and_nothing_else(world):
    ctx, state = world
    ctx.add_cookies([{"name": "sid", "value": "abc123", "url": HOST + "/", "httpOnly": True, "secure": True}, {"name": "pref", "value": "x", "domain": ".e-agencias.com", "path": "/", "secure": True}])
    fragment = base64.urlsafe_b64encode(json.dumps({"mode": "session", "job": 50, "token": TOKEN, "exp": 4102444800, "callback": f"{SERVER}/api/portal-quotes/50/results"}).encode()).decode().rstrip("=")
    page = ctx.new_page()
    page.goto(f"{HOST}/#v={fragment}")
    wait_posted(page, state, 20000)
    body = state["posted"][0]["body"]
    assert state["posted"][0]["url"] == f"{SERVER}/api/portal-quotes/50/results" and state["posted"][0]["auth"] == f"Bearer {TOKEN}"
    assert body["ok"] is True and {c["name"]: c["value"] for c in body["cookies"]} == {"sid": "abc123", "pref": "x"}
    assert any(c["name"] == "sid" and c["httpOnly"] is True for c in body["cookies"])               # the signed-in cookie the page's own scripts cannot read
    wait_overlay(page, "Listo: tu sesión quedó guardada en Voyage")
    assert "/suggestions" not in " ".join(state["visited"])                                         # no search was made

