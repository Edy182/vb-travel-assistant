# -*- coding: utf-8 -*-
"""The server-browser runner (`portal_runner`) against a fake portal in a local Chromium: the same fake pages the extension's flow tests use, so what the runner returns can be compared with what the extension posts.
No Steel, no network, no real HotelDO."""
import glob
import json
import os
import pathlib
import sys

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import sync_playwright   # noqa: E402

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2] / "browser_assistant" / "test"))
import test_link_flow as fake   # noqa: E402  (the fake portal's pages)

from staff_bot_v2 import portal_quotes   # noqa: E402
from staff_bot_v2.portal_runner import Runner   # noqa: E402

HOST = fake.HOST
FLAGS = {"quote": False}   # while a quotation is walked the hotel list is the one its walk needs (the same fake pages the extension's flow test uses)


def _chromium():
    local = os.environ.get("LOCALAPPDATA", "")
    found = sorted(glob.glob(os.path.join(local, "ms-playwright", "chromium-*", "chrome-win64", "chrome.exe")))
    return found[-1] if found else None


@pytest.fixture()
def page():
    FLAGS["quote"] = False
    path = _chromium()
    if not path:
        pytest.skip("no Chromium available")
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=path, headless=True)
        context = browser.new_context()

        def serve(route):
            url = route.request.url
            where = url[len(HOST):].split("?")[0]
            if "/suggestions" in url:
                return route.fulfill(status=200, content_type="application/json", body=json.dumps(fake.SUGGESTIONS))
            if where.startswith("/trip/start/"):
                return route.fulfill(status=200, content_type="text/html; charset=utf-8", body=fake.PACKAGE_RESULTS.replace("<html><body>", "<html><body><script>history.replaceState(null, '', '/trip/accommodations/results/PRTEST1?searchParams=abc&tripItem=H1&searchId=s1&stepNum=0&abcv=zz&currency=MXN&flow=FH&pageviewId=old')</script>", 1))
            if where.startswith("/trip/flight/"):
                return route.fulfill(status=200, content_type="text/html; charset=utf-8", body=fake.PICKER)
            if where.startswith("/accommodations/results/"):
                return route.fulfill(status=200, content_type="text/html; charset=utf-8", body=fake.HOTEL_ONLY_FLOW["/accommodations/results/"] if FLAGS["quote"] else fake.RESULTS)
            key = next((k for k in fake.HOTEL_ONLY_FLOW if where.startswith(k)), None)
            route.fulfill(status=200, content_type="text/html; charset=utf-8", body=fake.HOTEL_ONLY_FLOW[key] if key else "<html><body>inicio</body></html>")

        context.route(f"{HOST}/**", serve)
        yield context.new_page()
        browser.close()


def _request(**change):
    return {"mode": "hotels", "destination": "Cancun", "origin": "Ciudad de Mexico", "checkIn": "2026-11-12", "checkOut": "2026-11-17", "adults": 2, "childAges": [], **change}


def test_a_hotel_search_gives_the_payload_the_extension_would_post_and_the_server_accepts_it(page):
    payload = Runner(page, HOST).search(_request())
    assert payload["ok"] is True and [h["hotel_name"] for h in payload["hotels"]] == ["Hotel Prueba"] and payload["hotels"][0]["price_client"] == 11905.0
    assert portal_quotes.clean_result(payload, "hotels")["hotels"][0]["hotel_name"] == "Hotel Prueba"      # the server's own cleaning takes it as it takes the extension's


def test_a_package_search_reads_the_hotels_the_flight_of_the_package_and_the_picker_alternatives(page):
    payload = Runner(page, HOST).search(_request(mode="packages"))
    assert payload["ok"] is True and [h["hotel_name"] for h in payload["hotels"]] == ["Riu Prueba"]
    assert [(leg["from"], leg["to"]) for leg in payload["flight"]] == [("MEX", "CUN"), ("CUN", "NLU")]
    assert len(payload["flight_options"]) == 2 and payload["base_hotel"] == "Riu Prueba"
    assert portal_quotes.clean_result(payload, "packages")["flight_options"]


def test_a_page_without_cards_is_no_results(page):
    empty = Runner(page, HOST)
    page.context.route(f"{HOST}/accommodations/results/**", lambda route: route.fulfill(status=200, content_type="text/html", body="<html><body>Sin resultados</body></html>"))
    out = empty.search(_request())
    assert out["ok"] is False and out["reason"] == "no_results"


def test_a_hotel_only_quotation_is_walked_to_its_public_address_with_the_total_the_portal_showed(page):
    quote = {**fake.HOTEL_ONLY_QUOTE}
    FLAGS["quote"] = True
    payload = Runner(page, HOST).quote(_request(mode="quote", origin="", portal_query={}, quote=quote))
    assert payload["ok"] is True, payload
    assert payload["quote_url"] == f"{HOST}/quotations/{fake.QUOTATION_ID}" and payload["total"] == 4602
    assert portal_quotes.clean_result({"ok": True, "quote_url": payload["quote_url"], "total": payload["total"]}, "quote")["quote"]["url"] == payload["quote_url"]


def test_a_package_quotation_waits_for_the_list_behind_the_loading_page_before_it_walks(page):
    """Edgar's first server search (2026-11-01): the search address shows `/trip/start/` for seconds and every quotation answered wrong_page in 3 s."""
    FLAGS["quote"] = False
    page.context.unroute(f"{HOST}/**")

    def serve(route):
        where = route.request.url[len(HOST):].split("?")[0]
        if "/suggestions" in route.request.url:
            return route.fulfill(status=200, content_type="application/json", body=json.dumps(fake.SUGGESTIONS))
        key = next((k for k in fake.QUOTE_FLOW if where.startswith(k)), None)
        route.fulfill(status=200, content_type="text/html; charset=utf-8", body=fake.QUOTE_FLOW[key] if key else "<html><body>inicio</body></html>")

    page.context.route(f"{HOST}/**", serve)
    payload = Runner(page, HOST).quote(_request(mode="quote", quote={**fake.QUOTE_PACKAGE}))
    assert payload.get("reason") != "wrong_page", payload          # it got past the loading page: whatever the fake flow does next, the walk started on the list



# The picker's «Horarios» group as the real portal has it (read live, 2026-11-02): a closed group «Horarios»; inside, two sliders («Ida», «Regreso») with a bar and two handles, whose label shows the hour of each handle;
# letting a handle go makes the page show its loader and then draw the flights again. A handle is only moved by a real mouse drag, and the page's sticky header covers it near the screen edges.
FAKE_SLIDERS = """
<style>.slider-bar{position:relative;width:270px;height:8px;background:#ccc;margin:30px 20px}.slider-handler{position:absolute;width:24px;height:24px;top:-8px;background:#c00}.-left{left:0}.-right{right:0}</style>
<filter-group data-sfa-id="time" class="dropdown-item"><div class="header">Horarios</div><div id="panel" style="display:none">
  <slider-filter class="slider-filter outboundTimeRange"><span>IdaVuelo a Cancún</span><span class="lbl"></span><div class="eva-3-range-slider"><div class="slider-bar"><div class="slider-handler -left"></div><div class="slider-handler -right"></div></div></div></slider-filter>
  <slider-filter class="slider-filter inboundTimeRange"><span>RegresoVuelo a Ciudad de México</span><span class="lbl"></span><div class="eva-3-range-slider"><div class="slider-bar"><div class="slider-handler -left"></div><div class="slider-handler -right"></div></div></div></slider-filter>
</div></filter-group><div id="list"></div>
<script>
const FULL = {outboundTimeRange: [335, 1399], inboundTimeRange: [70, 1405]};            // 05:35-23:19 and 01:10-23:25, as in the live page
const FLIGHTS = [["MEX", "19:55", "01:25"], ["MEX", "05:40", "15:10"], ["MEX", "09:05", "15:10"], ["NLU", "21:30", "12:00"], ["TLC", "13:30", "09:30"], ["MEX", "10:15", "22:50"]];
const state = {outboundTimeRange: [0, 1], inboundTimeRange: [0, 1]};
const hhmm = (m) => String(Math.floor(m / 60)).padStart(2, "0") + ":" + String(Math.round(m % 60)).padStart(2, "0");
const minutes = (t) => parseInt(t.slice(0, 2)) * 60 + parseInt(t.slice(3));
const at = (name, p) => FULL[name][0] + (FULL[name][1] - FULL[name][0]) * p;
function label(name) { document.querySelector("slider-filter." + name + " .lbl").textContent = hhmm(at(name, state[name][0])) + " sáb. 12 dic. 2026 " + hhmm(at(name, state[name][1])); }
function draw() {
  const ok = FLIGHTS.filter((f) => minutes(f[1]) >= at("outboundTimeRange", state.outboundTimeRange[0]) - 1 && minutes(f[1]) <= at("outboundTimeRange", state.outboundTimeRange[1]) + 1
                                && minutes(f[2]) >= at("inboundTimeRange", state.inboundTimeRange[0]) - 1 && minutes(f[2]) <= at("inboundTimeRange", state.inboundTimeRange[1]) + 1);
  document.getElementById("list").innerHTML = ok.map((f) => '<div class="cluster-container COMMON"><div class="sub-cluster"><span data-sfa-id="sense">Ida</span> <b>' + f[0] + '</b> <b>CUN</b><div data-sfa-id="airline-container">Viva</div><div><b>' + f[1] + '</b> <span>Directo</span> <b>23:00</b></div></div><div class="sub-cluster"><span data-sfa-id="sense">Regreso</span> <b>CUN</b> <b>' + f[0] + '</b><div data-sfa-id="airline-container">Viva</div><div><b>' + f[2] + '</b> <span>Directo</span> <b>23:30</b></div></div><span data-sfa-id="total-desglose-desktop">Precio finalMXN$9,000</span></div>').join("");
}
document.querySelector("filter-group .header").addEventListener("click", () => { const p = document.getElementById("panel"); p.style.display = p.style.display === "none" ? "block" : "none"; });
let dragging = null;
document.querySelectorAll("slider-filter").forEach((s) => { const name = s.className.split(" ").pop(); s.querySelectorAll(".slider-handler").forEach((h) => h.addEventListener("mousedown", () => { dragging = {name, side: h.classList.contains("-left") ? 0 : 1, bar: s.querySelector(".slider-bar")}; })); label(name); });
document.addEventListener("mousemove", (e) => { if (!dragging) return; const r = dragging.bar.getBoundingClientRect(); state[dragging.name][dragging.side] = Math.min(1, Math.max(0, (e.clientX - r.left) / r.width)); label(dragging.name); });
document.addEventListener("mouseup", () => { if (!dragging) return; dragging = null; const l = document.createElement("div"); l.className = "loader-modal-content"; l.textContent = "Cargando"; document.body.appendChild(l); setTimeout(() => { l.remove(); draw(); }, 700); });
draw();
</script>
"""


def test_the_pickers_hour_sliders_are_dragged_into_the_humane_windows_and_the_list_is_drawn_again(page):
    from staff_bot_v2 import flight_hours
    page.set_content(f"<html><body>{FAKE_SLIDERS}</body></html>")
    runner = Runner(page, HOST)
    runner.inject()
    shown = lambda: page.evaluate("Array.from(document.querySelectorAll('#list .cluster-container')).map((c) => c.innerText.replace(/\s+/g, ' '))")   # noqa: E731
    assert len(shown()) == 6                                                                            # as the portal lists them: the red-eye and the 05:40 are there
    report = runner.set_time_windows()
    mm = lambda t: int(t[:2]) * 60 + int(t[3:])   # noqa: E731
    assert mm(flight_hours.OUTBOUND[0]) - 5 <= report["outboundTimeRange"][0] <= mm(flight_hours.OUTBOUND[0]) + 90 and report["outboundTimeRange"][1] <= mm(flight_hours.OUTBOUND[1]) + 5
    assert mm(flight_hours.INBOUND[0]) - 5 <= report["inboundTimeRange"][0] <= mm(flight_hours.INBOUND[0]) + 90 and report["inboundTimeRange"][1] <= mm(flight_hours.INBOUND[1]) + 5
    left = shown()
    assert left and all(flight_hours.humane([{"depart": row.split()[4]}, {"depart": row.split()[11]}]) for row in left), left     # every flight that is left leaves and returns inside the windows


def test_a_picker_without_the_hour_sliders_is_left_as_it_is_and_never_raises(page):
    page.set_content("<html><body><div id='list'>nada</div></body></html>")
    runner = Runner(page, HOST)
    runner.inject()
    assert runner.set_time_windows() == {"outboundTimeRange": None, "inboundTimeRange": None}


def test_a_flight_only_search_narrows_the_hour_sliders_and_reads_the_list_again(page):
    from staff_bot_v2 import flight_hours
    page.context.route(f"{HOST}/shop/flights/results/**", lambda route: route.fulfill(status=200, content_type="text/html; charset=utf-8", body=f"<html><body>{FAKE_SLIDERS}</body></html>"))
    payload = Runner(page, HOST).search(_request(mode="flights"))
    assert payload["ok"] is True and payload["flights"]
    assert len(payload["flights"]) < 6                                                                  # the page lists 6 at first (night flights among them): the narrowed list is what comes back
    assert all(flight_hours.humane(f["legs"]) for f in payload["flights"])
