"""
Headless probe: find the 'paquete mas economico' banner on TravelInn's
Cambiar vuelo screen and dump its structure so we can write a real
selector for it.

Strategy: don't reimplement TravelInn's search form (dates, occupancy,
children ages) — that's brittle and the production scraper already
does it correctly. Instead, IMPORT browser_agent.search_travelinn and
monkey-patch the flight extractor (_dom_extract_flights_from_cards)
to run our probe JS BEFORE returning, so we capture the structure of
the live Cambiar vuelo screen.

Outputs to stdout the keyword matches, parent class chain, and any
prices found near each match.
"""

import json
import os
import sys
import time
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

try:
    from dotenv import load_dotenv
    load_dotenv(PROJECT_ROOT / ".env", override=True)
except ImportError:
    pass

import browser_agent  # noqa: E402

PROBE_JS = r"""
() => {
    const KEYWORDS = ['economico', 'económico', 'recomendado', 'sugerido', 'mejor precio', 'mas barato', 'más barato'];
    const matches = [];
    const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_ELEMENT, null);
    let node;
    const seenEls = new Set();
    while ((node = walker.nextNode())) {
        const text = (node.innerText || '').toLowerCase();
        if (!text) continue;
        const hit = KEYWORDS.find(k => text.includes(k));
        if (!hit) continue;
        let childHasIt = false;
        for (const child of node.children) {
            const ct = (child.innerText || '').toLowerCase();
            if (KEYWORDS.some(k => ct.includes(k))) { childHasIt = true; break; }
        }
        if (childHasIt) continue;
        if (seenEls.has(node)) continue;
        seenEls.add(node);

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


# Capture probe output globally so we can dump it after the scrape.
_probe_runs = []


CARD_DUMP_JS = r"""
() => {
    // Dump the FULL mainPackageCard structure: every descendant with
    // its tag, class, and direct text content. We want to see how the
    // airline/times/price are laid out so we can write real selectors.
    const card = document.querySelector('.mainPackageCard');
    if (!card) return { found: false };

    const out = {
        found: true,
        outerHTML: (card.outerHTML || '').substring(0, 5000),
        innerText: (card.innerText || '').replace(/\s+/g, ' ').trim(),
        tree: [],
    };

    function walk(el, depth) {
        if (depth > 6) return;
        // Only own text (not descendants)
        let ownText = '';
        for (const child of el.childNodes) {
            if (child.nodeType === 3) {
                const t = child.textContent.trim();
                if (t) ownText += t + ' ';
            }
        }
        out.tree.push({
            depth: depth,
            tag: el.tagName.toLowerCase(),
            class: (el.className && typeof el.className === 'string') ? el.className.substring(0, 100) : '',
            id: el.id || '',
            ownText: ownText.trim().substring(0, 120),
        });
        for (const child of el.children) {
            walk(child, depth + 1);
        }
    }
    walk(card, 0);
    return out;
}
"""


def _patched_extract(page, direction="ida"):
    """Wraps the original DOM extractor: runs the probe JS first, then
    delegates to the real extractor so the scraper still completes
    normally."""
    try:
        url = page.url
        matches = page.evaluate(PROBE_JS)
        card_dump = page.evaluate(CARD_DUMP_JS)
        screenshot_path = PROJECT_ROOT / f"probe_cambiar_vuelo_{direction}_{len(_probe_runs)}.png"
        try:
            page.screenshot(path=str(screenshot_path), full_page=True)
        except Exception:
            pass
        _probe_runs.append({
            "direction": direction,
            "url": url,
            "matches": matches,
            "card_dump": card_dump,
            "screenshot": str(screenshot_path),
        })
        print(f"[probe] {direction}: {len(matches)} matches, card_found={card_dump.get('found')}", flush=True)
    except Exception as e:
        print(f"[probe] WARN: probe JS failed: {e}", flush=True)

    return _original_extract(page, direction=direction)


_original_extract = browser_agent._dom_extract_flights_from_cards
browser_agent._dom_extract_flights_from_cards = _patched_extract


def main():
    if not os.getenv("TRAVELINN_USER") or not os.getenv("TRAVELINN_PASS"):
        print("ERROR: TRAVELINN_USER / TRAVELINN_PASS not in environment.")
        sys.exit(1)

    print("=" * 70)
    print("PROBE: cheapest-combo banner on Cambiar vuelo screen")
    print("=" * 70)
    print(f"User: {os.getenv('TRAVELINN_USER')}")
    print(f"Cookies: {(PROJECT_ROOT / 'travelinn_cookies.json').exists()}")
    print()

    quote_request = {
        "destino": "Cancun",
        "fecha_ida": "2026-08-15",
        "fecha_vuelta": "2026-08-20",
        "adultos": 2,
        "ninos": 0,
        "edades_ninos": [],
        "tipo": "todo incluido + vuelo",
        "ciudad_salida": "Ciudad de Mexico",
        "categoria_hotel": "5 estrellas",
        "preferencias": "ninguna",
        "nombre_cliente": "Probe",
    }

    t0 = time.time()
    try:
        result = browser_agent.search_travelinn(quote_request, max_results=2)
    except Exception as e:
        import traceback
        print(f"FATAL: {e}")
        traceback.print_exc()
        return
    print(f"[probe] Scrape took {time.time() - t0:.1f}s")
    print(f"[probe] source={result.get('source')} results={len(result.get('results', []))}")
    print()

    print("=" * 70)
    print(f"PROBE RESULTS — {len(_probe_runs)} extractions captured")
    print("=" * 70)
    for run_i, run in enumerate(_probe_runs):
        print()
        print(f">>> Extraction #{run_i + 1} · direction={run['direction']}")
        cd = run.get("card_dump") or {}
        if not cd.get("found"):
            print(">>> .mainPackageCard NOT FOUND")
            continue
        print(">>> .mainPackageCard innerText:")
        print(f"    {cd.get('innerText', '')[:500]}")
        print(">>> .mainPackageCard tree:")
        for n in cd.get("tree", []):
            indent = "  " * n["depth"]
            cls = f' class="{n["class"]}"' if n["class"] else ""
            tid = f' #{n["id"]}' if n["id"] else ""
            txt = f' :: "{n["ownText"]}"' if n["ownText"] else ""
            print(f"    {indent}<{n['tag']}{tid}{cls}>{txt}")
        print(">>> .mainPackageCard outerHTML (first 2000):")
        print(f"    {cd.get('outerHTML', '')[:2000]}")
        # Only dump first run's card per direction; rest are duplicates
        if run_i >= 1:
            break


if __name__ == "__main__":
    main()
