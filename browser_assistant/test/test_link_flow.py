# -*- coding: utf-8 -*-
"""The one-tap link, end to end in a real Chromium with the Chrome build loaded: tapping a link with a search in its fragment makes the
extension resolve the city, go to the results, read the cards and show them in the overlay. A login in the middle is waited out.
The portal is faked with Playwright routes (no network, no real HotelDO)."""
import base64
import glob
import json
import os
import pathlib
import tempfile

import pytest

sync_api = pytest.importorskip("playwright.sync_api")

EXT = pathlib.Path(__file__).resolve().parents[1]
HOST = "https://t2.e-agencias.com"
REQUEST = {"mode": "hotels", "destination": "Cancun", "origin": "Ciudad de Mexico", "checkIn": "2026-11-12", "checkOut": "2026-11-17", "adults": 2, "childAges": []}
SUGGESTIONS = {"items": [{"items": [{"display": "Cancún, Quintana Roo, México", "target": {"type": "CITY", "gid": "CIT_1569", "code": "CUN"}}]}]}
RESULTS = """<html><body>
<div class="results-cluster-container accommodation-cluster"><h2 class="accommodation-name">Hotel Prueba</h2><span class="primary-tag-text">All inclusive</span>
  <p class="first-message">5 noches, 2 personas</p><span class="tax-message">Impuestos incluidos</span>
  <span class="base-price-value">10,000</span><span class="revenue-value">1,905</span><span class="main-value">11,905</span></div>
</body></html>"""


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
    state = {"logged_in": True, "visited": [], "posted": [], "post_status": 200}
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
            if "/suggestions" in url:
                route.fulfill(status=200, content_type="application/json", body=json.dumps(SUGGESTIONS))
            elif path_.startswith("/login"):
                route.fulfill(status=200, content_type="text/html", body="<html><body>Inicia sesión</body></html>")
            elif not state["logged_in"]:
                route.fulfill(status=200, content_type="text/html", body="<html><body><script>location.replace('/login/signin')</script></body></html>")
            elif path_.startswith("/accommodations/results/"):
                route.fulfill(status=200, content_type="text/html", body="<html><body>Sin resultados</body></html>" if state.get("no_results") else RESULTS)
            else:
                route.fulfill(status=200, content_type="text/html", body="<html><body>inicio</body></html>")

        def voyage(route):
            req = route.request
            state["posted"].append({"url": req.url, "auth": req.headers.get("authorization"), "body": req.post_data_json if req.post_data else None})
            route.fulfill(status=state["post_status"], content_type="application/json", body=json.dumps({"status": "received"}))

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
    wait_overlay(page, "Los mandé a Voyage")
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
