# -*- coding: utf-8 -*-
"""The Chrome build, loaded for real in Chromium: the manifest injects the content script into a (simulated) HotelDO page and
the two requests the runner sends get answered. The portal is faked with Playwright routes: no network, no real HotelDO."""
import glob
import json
import os
import pathlib
import tempfile

import pytest

sync_api = pytest.importorskip("playwright.sync_api")

EXT = pathlib.Path(__file__).resolve().parents[1]
HOST = "https://t1.e-agencias.com"

RESULTS = """<html><body>
<div class="results-cluster-container accommodation-cluster">
  <h2 class="accommodation-name">Hotel Prueba</h2><span class="primary-tag-text">All inclusive</span>
  <p class="first-message">5 noches, 2 personas</p><span class="tax-message">Impuestos incluidos</span>
  <span class="base-price-value">10,000</span><span class="revenue-value">1,905</span><span class="main-value">11,905</span>
</div></body></html>"""

SUGGESTIONS = {"items": [{"items": [{"display": "Cancún, Quintana Roo, México", "target": {"type": "CITY", "gid": "CIT_1569", "code": "CUN"}}]}]}


def _chromium():
    local = os.environ.get("LOCALAPPDATA", "")
    found = sorted(glob.glob(os.path.join(local, "ms-playwright", "chromium-*", "chrome-win64", "chrome.exe")))
    return found[-1] if found else None


@pytest.fixture(scope="module")
def context():
    path = _chromium()
    if not path:
        pytest.skip("no Chromium available")
    with sync_api.sync_playwright() as p, tempfile.TemporaryDirectory() as profile:
        ctx = p.chromium.launch_persistent_context(
            profile, executable_path=path, headless=False,
            args=["--headless=new", f"--disable-extensions-except={EXT}", f"--load-extension={EXT}"],
        )

        def serve(route):
            url = route.request.url
            if "/suggestions" in url:
                route.fulfill(status=200, content_type="application/json", body=json.dumps(SUGGESTIONS))
            elif "/accommodations/results/" in url:
                route.fulfill(status=200, content_type="text/html", body=RESULTS)
            else:
                route.fulfill(status=200, content_type="text/html", body="<html><body>inicio</body></html>")

        ctx.route(f"{HOST}/**", serve)
        yield ctx
        ctx.close()


def _ask(context, page, message):
    sw = context.service_workers[0] if context.service_workers else context.wait_for_event("serviceworker", timeout=15000)
    return sw.evaluate(
        "async ([url, message]) => { const [tab] = await chrome.tabs.query({ url }); return await chrome.tabs.sendMessage(tab.id, message); }",
        [page.url, message],
    )


def test_the_manifest_injects_the_content_script_and_it_answers_both_requests(context):
    page = context.new_page()
    page.goto(f"{HOST}/accommodations")
    page.wait_for_timeout(1500)   # document_idle injection
    city = _ask(context, page, {"cmd": "resolveCity", "hint": "Cancun", "profile": "sbox-hotels-facet"})
    assert city == {"code": "CIT_1569", "iata": "CUN", "display": "Cancún, Quintana Roo, México"}

    page.goto(f"{HOST}/accommodations/results/CIT_1569/2026-11-05/2026-11-10/2?from=SB2&facet=city&reSearch=true")
    page.wait_for_timeout(1500)
    out = _ask(context, page, {"cmd": "extract", "timeoutMs": 3000})
    assert out["ok"] is True and out["flight"] == []
    assert [(h["hotel_name"], h["price_client"], h["price_base"], h["board"]) for h in out["hotels"]] == [("Hotel Prueba", 11905.0, 10000.0, "Todo Incluido")]


def test_a_page_that_is_not_the_portal_gets_no_content_script(context):
    page = context.new_page()
    page.route("https://example.com/**", lambda r: r.fulfill(status=200, content_type="text/html", body="<html><body>otro sitio</body></html>"))
    page.goto("https://example.com/")
    page.wait_for_timeout(1000)
    assert page.evaluate("typeof VoyagePage") == "undefined"   # content scripts live in an isolated world: nothing leaks to the page
    sw = context.service_workers[0]
    with pytest.raises(Exception):
        sw.evaluate("async (url) => { const [tab] = await chrome.tabs.query({ url }); return await chrome.tabs.sendMessage(tab.id, { cmd: 'resolveCity', hint: 'x', profile: 'sbox-flights' }); }", page.url)


def test_the_offscreen_page_that_plays_the_tone_is_opened_answers_and_stops(context):
    """The Chrome build's way to keep a browser awake while a walk runs (Orion on an iPhone: no audio in the service worker). Chrome desktop has the side panel and does not use it in production; here the same
    calls are made from the service worker to prove the page exists, is accepted with the AUDIO_PLAYBACK reason, starts the tone and stops it."""
    page = context.new_page()
    page.goto(f"{HOST}/accommodations")
    sw = context.service_workers[0] if context.service_workers else context.wait_for_event("serviceworker", timeout=15000)
    out = sw.evaluate("""async () => {
      await chrome.offscreen.createDocument({ url: 'offscreen.html', reasons: ['AUDIO_PLAYBACK'], justification: 'test' });
      const on = await chrome.runtime.sendMessage({ type: 'voyage-tone', on: true });
      const off = await chrome.runtime.sendMessage({ type: 'voyage-tone', on: false });
      await chrome.offscreen.closeDocument();
      return { on, off };
    }""")
    assert out["off"] == {"ok": True} and out["on"].get("ok") is True, out
