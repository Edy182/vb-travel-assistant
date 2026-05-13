"""Validate the all_flight_options extraction JS against the saved
picker HTML. No browser needed — load the static HTML, run the JS via
a headless Playwright on file:// or use BeautifulSoup-style parsing.

We use Playwright's file:// load so the same JS runs as in production.
"""
import json
import re
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

OUT = Path(__file__).resolve().parent
TS = "validate"

EXTRACT_JS = r"""
() => {
    const readLegAirports = (choice) => {
        const codes = Array.from(choice.querySelectorAll('airport-item span.eva-3-body-2'))
            .map(el => (el.textContent || '').trim());
        return codes.filter(c => /^[A-Z]{3}$/.test(c));
    };
    const grabClusterPrice = (cluster) => {
        const wrapper = cluster.closest('.cluster-container') || cluster.parentElement;
        if (!wrapper) return null;
        const itemFares = Array.from(wrapper.querySelectorAll('.item-fare, .item-fare-trips'));
        for (const fare of itemFares) {
            const detail = fare.querySelector('.item-detail');
            if (!detail || !/Final\s+\d+\s+personas?/i.test(detail.textContent || '')) continue;
            const amt = fare.querySelector('.amount.price-amount');
            if (!amt) continue;
            const raw = (amt.textContent || '').trim().replace(/[^\d.,]/g, '').replace(/,/g, '');
            const n = parseFloat(raw);
            if (isFinite(n)) return n;
        }
        return null;
    };
    const out = [];
    const allClusters = Array.from(document.querySelectorAll(
        '.cluster-content.cluster, .eva-3-cluster-basic [class*=cluster-content]'
    ));
    allClusters.forEach((cluster, cluster_idx) => {
        const cluster_price = grabClusterPrice(cluster);
        const isSelectedCluster = !!cluster.closest('.flightHotelSelectedCluster');
        const choices = cluster.querySelectorAll('route-choice');
        choices.forEach((choice, choice_idx) => {
            const direction = choice_idx === 0 ? 'ida' : 'vuelta';
            const airports = readLegAirports(choice);
            const dep_airport = airports[0] || '';
            const arr_airport = airports[airports.length - 1] || '';
            const itins = choice.querySelectorAll('itinerary');
            itins.forEach((itin, itin_idx) => {
                // Times live in itinerary-element.leave (departure) and
                // itinerary-element.arrive (arrival). Each holds a single
                // HH:MM. Read them separately instead of trying to regex
                // both out of a flattened innerText.
                const grabHHMM = (el) => {
                    if (!el) return '';
                    const m = (el.innerText || '').match(/(\d{2}:\d{2})/);
                    return m ? m[1] : '';
                };
                const leaveEl = itin.querySelector('itinerary-element.leave');
                const arriveEl = itin.querySelector('itinerary-element.arrive');
                const departure_time = grabHHMM(leaveEl);
                const arrival_time = grabHHMM(arriveEl);
                // Duration appears under itinerary-element.time (or as
                // free text inside itin). Pull the first "Nh Nm" pattern.
                const timeEl = itin.querySelector('itinerary-element.time');
                const durSrc = timeEl ? (timeEl.innerText || '') : (itin.innerText || '');
                const durMatch = durSrc.match(/(\d+\s*h(?:\s*\d+\s*m)?)/i);
                const airlineEl = itin.querySelector('itinerary-element.airlines');
                let airline = '';
                if (airlineEl) {
                    airline = (airlineEl.innerText || '').trim().split('\n')[0].trim();
                }
                const radio = itin.querySelector('input[type="radio"]');
                out.push({
                    cluster_idx,
                    direction,
                    departure_airport: dep_airport,
                    arrival_airport: arr_airport,
                    departure_time,
                    arrival_time,
                    duration: durMatch ? durMatch[1].replace(/\s+/g, ' ') : '',
                    airline: airline,
                    in_selected_cluster: isSelectedCluster,
                    radio_checked: radio ? radio.checked : false,
                    cluster_price,
                });
            });
        });
    });
    return out;
}
"""


def main():
    html_path = OUT / "cluster_dom_1778524915.html"
    if not html_path.exists():
        print(f"FAIL: {html_path} not found"); return
    html_content = html_path.read_text(encoding="utf-8", errors="replace")
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        ctx = browser.new_context()
        # Block all external fetches so set_content returns immediately
        # without trying to load CSS/fonts/JS from the saved page.
        ctx.route("**/*", lambda route: route.abort() if route.request.url != "about:blank" else route.continue_())
        page = ctx.new_page()
        page.set_content(html_content, wait_until="commit", timeout=30000)
        # Render JS components inside the static html — Angular won't fire,
        # but the DOM is already serialized so querySelectorAll works.
        data = page.evaluate(EXTRACT_JS)
        browser.close()
    print(f"extracted {len(data)} flight legs")
    by_cluster = {}
    for leg in data:
        by_cluster.setdefault(leg["cluster_idx"], []).append(leg)
    for cidx, legs in sorted(by_cluster.items()):
        print(f"\ncluster[{cidx}] (selected_cluster={legs[0]['in_selected_cluster']}):")
        for leg in legs[:6]:
            print(f"  {leg['direction']:<6} {leg['departure_airport']}->{leg['arrival_airport']}  "
                  f"{leg['departure_time']}-{leg['arrival_time']}  {leg['duration']:<10}  "
                  f"{leg['airline']:<30}  checked={leg['radio_checked']}")
    out_json = OUT / "validate_flight_extract.json"
    out_json.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\nsaved {out_json.name}")


if __name__ == "__main__":
    main()
