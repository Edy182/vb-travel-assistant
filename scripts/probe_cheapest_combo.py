"""
Headless probe: find the 'paquete mas economico' banner on TravelInn's
Cambiar vuelo screen and dump its structure so we can write a real
selector for it.

Reuses the same login+search flow as probe_travelinn_flights.py but
runs HEADLESS and skips the interactive 'press Enter' loops so it can
run from any environment with the cookies file present.

Outputs a JSON report to stdout listing every element whose text
contains 'economico' / 'recomendado' / 'sugerido' along with its
tag, class chain, parent classes, and a snippet of nearby text + any
$ price found in the same subtree.
"""

import json
import os
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

try:
    from dotenv import load_dotenv
    load_dotenv(PROJECT_ROOT / ".env", override=True)
except ImportError:
    pass

from playwright.sync_api import sync_playwright  # noqa: E402

COOKIES_PATH = PROJECT_ROOT / "travelinn_cookies.json"
SCREENSHOT_PATH = PROJECT_ROOT / "travelinn_cheapest_probe.png"
TRAVELINN_URL = "https://res.priceagencies.com.mx/inicio"


PROBE_JS = r"""
() => {
    // Find every element whose text mentions one of the keywords.
    const KEYWORDS = ['economico', 'económico', 'recomendado', 'sugerido', 'mejor precio', 'mas barato', 'más barato'];
    const matches = [];
    const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_ELEMENT, null);
    let node;
    const seenEls = new Set();
    while ((node = walker.nextNode())) {
        const text = (node.innerText || '').toLowerCase();
        if (!text) continue;
        // Only the smallest element that still contains the keyword
        // (i.e. don't report <body> for every keyword on the page).
        const hit = KEYWORDS.find(k => text.includes(k));
        if (!hit) continue;
        // Skip if any child also contains the keyword (we want leaf-ish hits).
        let childHasIt = false;
        for (const child of node.children) {
            const ct = (child.innerText || '').toLowerCase();
            if (KEYWORDS.some(k => ct.includes(k))) { childHasIt = true; break; }
        }
        if (childHasIt) continue;
        if (seenEls.has(node)) continue;
        seenEls.add(node);

        // Walk up to capture the parent chain (5 levels)
        const parents = [];
        let p = node.parentElement;
        for (let i = 0; i < 5 && p; i++) {
            parents.push({
                tag: p.tagName.toLowerCase(),
                class: (p.className && typeof p.className === 'string') ? p.className.substring(0, 120) : '',
                id: p.id || '',
            });
            p = p.parentElement;
        }

        // Find any $ price in this element's subtree
        const priceMatches = (node.innerText || '').match(/\$\s*[\d,]+/g) || [];

        matches.push({
            keyword: hit,
            tag: node.tagName.toLowerCase(),
            class: (node.className && typeof node.className === 'string') ? node.className.substring(0, 200) : '',
            id: node.id || '',
            text: (node.innerText || '').replace(/\s+/g, ' ').trim().substring(0, 300),
            outerHTML: (node.outerHTML || '').substring(0, 800),
            parents: parents,
            prices: priceMatches,
        });
        if (matches.length >= 30) return matches;
    }
    return matches;
}
"""


def main():
    if not COOKIES_PATH.exists():
        print(f"ERROR: {COOKIES_PATH} not found.")
        sys.exit(1)

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
            viewport={"width": 1280, "height": 900},
            locale="es-MX",
        )
        with open(COOKIES_PATH) as f:
            cookies = json.load(f)
        context.add_cookies(cookies)
        print(f"[probe] Loaded {len(cookies)} cookies", flush=True)

        page = context.new_page()

        try:
            print("[probe] Loading TravelInn...", flush=True)
            page.goto(TRAVELINN_URL, wait_until="networkidle", timeout=30_000)
            time.sleep(2)

            # Dismiss popups
            for sel in ['a:has-text("no me intersa")', 'a:has-text("no me interesa")', '.close']:
                try:
                    btn = page.query_selector(sel)
                    if btn and btn.is_visible():
                        btn.click()
                        time.sleep(0.3)
                except Exception:
                    pass
            page.evaluate("""() => {
                document.querySelectorAll('.modal-backdrop, .modal.show').forEach(el => el.remove());
                document.body.classList.remove('modal-open');
                document.body.style.overflow = 'auto';
            }""")

            if "login" in page.url:
                print("[probe] ERROR: cookies expired, redirected to login")
                return

            # Paquetes tab
            tab = page.query_selector('a:has-text("Paquetes")')
            if tab:
                tab.click()
                time.sleep(1)

            check_in = (datetime.now() + timedelta(days=30)).strftime("%d/%m/%Y")
            check_out = (datetime.now() + timedelta(days=35)).strftime("%d/%m/%Y")
            print(f"[probe] Search: CDMX -> CUN, {check_in} - {check_out}", flush=True)

            page.fill('#ap_origin_flightPackage', "")
            page.type('#ap_origin_flightPackage', "Ciudad de Mexico", delay=60)
            time.sleep(1.5)
            page.keyboard.press("ArrowDown")
            time.sleep(0.2)
            page.keyboard.press("Enter")
            time.sleep(0.4)

            page.fill('#ap_dest_flightPackage', "")
            page.type('#ap_dest_flightPackage', "Cancun", delay=60)
            time.sleep(1.5)
            page.keyboard.press("ArrowDown")
            time.sleep(0.2)
            page.keyboard.press("Enter")
            time.sleep(0.4)

            try:
                page.fill('#ap_flightPackage_start', check_in)
                page.keyboard.press("Escape")
                page.fill('#ap_flightPackage_end', check_out)
                page.keyboard.press("Escape")
            except Exception as e:
                print(f"[probe] WARN date fill: {e}", flush=True)

            print("[probe] Submitting search...", flush=True)
            for btn_sel in ['button:has-text("Buscar")', 'input[type="submit"]', '.btn-buscar', '#searchPackageButton']:
                try:
                    btn = page.query_selector(btn_sel)
                    if btn and btn.is_visible():
                        btn.click()
                        break
                except Exception:
                    pass

            # Wait for hotel results
            try:
                page.wait_for_selector('.hotel-item, [class*=hotel-item]', timeout=30_000)
                print("[probe] Hotel results loaded", flush=True)
            except Exception:
                print("[probe] ERROR: results never loaded")
                page.screenshot(path=str(SCREENSHOT_PATH), full_page=True)
                return
            time.sleep(2)

            # Click first hotel to expand
            page.evaluate("""() => {
                document.querySelectorAll('.modal-backdrop, .modal.show').forEach(el => el.remove());
                document.body.classList.remove('modal-open');
                document.body.style.overflow = 'auto';
            }""")
            first_hotel = page.query_selector('.hotel-item')
            if first_hotel:
                first_hotel.click()
                time.sleep(2)

            # Click Cambiar vuelo
            cambiar = page.evaluate("""() => {
                const btns = document.querySelectorAll('.changeFlightClass, a[title="Cambiar vuelo"], a.ap_changeFlight');
                for (let b of btns) {
                    if (b.offsetParent !== null) { b.click(); return true; }
                }
                return false;
            }""")
            if not cambiar:
                print("[probe] ERROR: no Cambiar vuelo link visible")
                page.screenshot(path=str(SCREENSHOT_PATH), full_page=True)
                return
            print("[probe] Cambiar vuelo clicked, waiting for flights...", flush=True)
            time.sleep(5)

            # Wait for actual flight content (either layout)
            try:
                page.wait_for_function(
                    """() => {
                        const legacy = document.querySelectorAll('article.flightCard').length;
                        const v2 = document.querySelectorAll('.ffflightGroup.schedule').length;
                        const skel = document.querySelectorAll('.flightCard.skeleton__element').length;
                        return (legacy > 0 || v2 > 0) && skel === 0;
                    }""",
                    timeout=30_000,
                )
                print("[probe] Flight content rendered", flush=True)
            except Exception as e:
                print(f"[probe] WARN: wait timed out: {e}", flush=True)

            time.sleep(2)

            # NOW probe for the cheapest-combo banner
            print()
            print("=" * 70)
            print("PROBE: looking for 'economico' / 'recomendado' / 'sugerido' elements")
            print("=" * 70)
            matches = page.evaluate(PROBE_JS)
            print(f"Found {len(matches)} matching elements")
            print()
            for i, m in enumerate(matches):
                print(f"--- match #{i + 1} ---")
                print(f"  keyword:  {m['keyword']}")
                print(f"  tag:      <{m['tag']}>")
                print(f"  class:    {m['class']}")
                print(f"  id:       {m['id']}")
                print(f"  text:     {m['text']}")
                print(f"  prices:   {m['prices']}")
                print(f"  parents (innermost first):")
                for p in m["parents"]:
                    pid = f" #{p['id']}" if p["id"] else ""
                    print(f"    <{p['tag']}{pid} class=\"{p['class']}\">")
                print(f"  outerHTML (800ch): {m['outerHTML']}")
                print()

            # Extra: also dump the URL and a screenshot for sanity
            print(f"[probe] URL on Cambiar vuelo: {page.url}")
            page.screenshot(path=str(SCREENSHOT_PATH), full_page=True)
            print(f"[probe] Screenshot saved to {SCREENSHOT_PATH}")

        except Exception as e:
            import traceback
            print(f"[probe] FATAL: {e}")
            traceback.print_exc()
            try:
                page.screenshot(path=str(SCREENSHOT_PATH), full_page=True)
            except Exception:
                pass
        finally:
            browser.close()


if __name__ == "__main__":
    main()
