"""
QA Test: run one search across all providers and produce a comparison report.

Usage:
    python scripts/qa_test.py

Outputs:
    - static/qa_report.html — visual comparison report
    - static/qa_*.png — screenshots from each portal
    - qa_results.json — raw extracted data
"""

import json
import os
import sys
import time
from datetime import datetime
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from dotenv import load_dotenv
load_dotenv(PROJECT_ROOT / ".env", override=True)

# ── Test parameters ──────────────────────────────────────────────
QUOTE = {
    "destino": "Cancun",
    "fecha_ida": "2026-11-07",
    "fecha_vuelta": "2026-11-12",
    "adultos": 2,
    "ninos": 1,
    "edades_ninos": [7],
    "tipo": "todo incluido",
    "categoria_hotel": "5 estrellas",
    "ciudad_salida": "Ciudad de Mexico",
}
MAX_PER_PROVIDER = 10


def run_provider(name, quote, max_results):
    """Run a single provider and return results + timing + screenshot path."""
    t0 = time.time()
    screenshot = f"static/qa_{name}.png"
    results = {"source": name, "results": [], "errors": [], "screenshot": screenshot}

    try:
        if name == "travelinn":
            from browser_agent import search_travelinn
            r = search_travelinn(quote, max_results=max_results)
        elif name == "xiinbal":
            from providers.xiinbal_scraper import search_xiinbal
            r = search_xiinbal(quote, max_results=max_results)
        elif name == "azabache":
            from providers.azabache_scraper import search_azabache
            r = search_azabache(quote, max_results=max_results)
        elif name == "hoteldo":
            from providers.hoteldo_scraper import search_hoteldo_scraper
            r = search_hoteldo_scraper(quote, max_results=max_results)
        else:
            return results

        results["results"] = r.get("results", [])
        results["errors"] = r.get("errors", [])
    except Exception as e:
        results["errors"] = [str(e)[:200]]

    results["time_seconds"] = round(time.time() - t0, 1)
    results["count"] = len(results["results"])
    return results


def generate_html_report(quote, provider_results, intelligence_result):
    """Generate an interactive HTML comparison report."""
    html = f"""<!DOCTYPE html>
<html><head><meta charset="utf-8"><title>QA Report — {datetime.now().strftime('%Y-%m-%d %H:%M')}</title>
<style>
  * {{ box-sizing: border-box; }}
  body {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif; max-width: 1400px; margin: 0 auto; padding: 20px; background: #f5f5f5; }}
  h1 {{ color: #333; }} h2 {{ color: #635bff; border-bottom: 2px solid #635bff; padding-bottom: 8px; }}
  .quote-params {{ background: #fff; padding: 15px; border-radius: 8px; margin-bottom: 20px; border: 1px solid #ddd; }}
  .quote-params span {{ display: inline-block; margin-right: 15px; font-size: 14px; }}
  .provider {{ background: #fff; padding: 20px; border-radius: 8px; margin-bottom: 20px; border: 1px solid #ddd; }}
  .provider-header {{ display: flex; justify-content: space-between; align-items: center; }}
  .provider-header .stats {{ font-size: 13px; color: #888; }}
  .error {{ color: #d9534f; font-size: 13px; }}
  table {{ width: 100%; border-collapse: collapse; margin-top: 10px; font-size: 13px; }}
  th {{ background: #f0f0f0; text-align: left; padding: 8px; border: 1px solid #ddd; cursor: pointer; user-select: none; position: relative; }}
  th:hover {{ background: #e0e0e0; }}
  th .sort-arrow {{ float: right; color: #aaa; }}
  td {{ padding: 8px; border: 1px solid #ddd; vertical-align: top; }}
  .intelligence {{ background: linear-gradient(135deg, #f0f0ff, #fff0f5); }}
  .badge {{ display: inline-block; padding: 2px 8px; border-radius: 10px; font-size: 11px; font-weight: bold; }}
  .badge-ok {{ background: #d4edda; color: #155724; }}
  .badge-err {{ background: #f8d7da; color: #721c24; }}
  .badge-warn {{ background: #fff3cd; color: #856404; }}
  /* Verification status */
  .status-btn {{ cursor: pointer; font-size: 16px; border: none; background: none; padding: 2px 6px; border-radius: 4px; }}
  .status-btn:hover {{ background: #eee; }}
  tr.verified {{ background: #d4edda !important; }}
  tr.mismatch {{ background: #f8d7da !important; }}
  tr.flagged {{ background: #fff3cd !important; }}
  /* Filter bar */
  .filter-bar {{ display: flex; gap: 10px; margin: 15px 0; flex-wrap: wrap; align-items: center; }}
  .filter-bar label {{ font-size: 12px; color: #666; }}
  .filter-bar select, .filter-bar input {{ padding: 4px 8px; border: 1px solid #ddd; border-radius: 4px; font-size: 12px; }}
  .filter-bar .count {{ font-size: 12px; color: #888; margin-left: auto; }}
  /* Drag handle */
  tr {{ transition: background 0.2s; }}
  tr:hover {{ background: #f0f0ff !important; }}
  .drag-handle {{ cursor: grab; color: #ccc; font-size: 14px; }}
  .drag-handle:active {{ cursor: grabbing; }}
  /* Notes */
  .note-input {{ width: 100%; border: 1px solid #ddd; border-radius: 3px; padding: 3px 6px; font-size: 11px; }}
  .note-input:focus {{ border-color: #635bff; outline: none; }}
  /* Summary bar */
  .summary {{ display: flex; gap: 20px; padding: 12px; background: #fff; border-radius: 8px; border: 1px solid #ddd; margin-bottom: 15px; font-size: 13px; }}
  .summary .stat {{ text-align: center; }}
  .summary .stat .num {{ font-size: 20px; font-weight: bold; color: #635bff; }}
</style></head><body>
<h1>QA Report — {datetime.now().strftime('%Y-%m-%d %H:%M')}</h1>
<div class="quote-params">
  <strong>Search parameters:</strong><br>
  <span><strong>Destino:</strong> {quote['destino']}</span>
  <span><strong>Fechas:</strong> {quote['fecha_ida']} ->{quote['fecha_vuelta']}</span>
  <span><strong>Ocupación:</strong> {quote['adultos']} adultos, {quote['ninos']} niños (edades: {quote.get('edades_ninos',[])})</span>
  <span><strong>Tipo:</strong> {quote.get('tipo','')}</span>
  <span><strong>Categoría:</strong> {quote.get('categoria_hotel','')}</span>
  <span><strong>Salida:</strong> {quote.get('ciudad_salida','')}</span>
</div>
"""

    # Per-provider sections
    for pr in provider_results:
        name = pr["source"]
        count = pr["count"]
        elapsed = pr.get("time_seconds", 0)
        errors = pr.get("errors", [])
        badge = f'<span class="badge badge-ok">{count} results</span>' if count > 0 else f'<span class="badge badge-err">0 results</span>'
        if errors:
            badge += f' <span class="badge badge-warn">{len(errors)} errors</span>'

        html += f"""
<div class="provider">
  <div class="provider-header">
    <h2>{name.upper()}</h2>
    <div class="stats">{badge} · {elapsed}s</div>
  </div>
"""
        if errors:
            html += f'<p class="error">Errors: {"; ".join(str(e)[:100] for e in errors)}</p>'

        if count > 0:
            tid = name.replace(" ", "_")
            html += f"""
<div class="filter-bar">
  <label>Filter: <input type="text" placeholder="Search hotel..." oninput="filterTable('{tid}', this.value)"></label>
  <label>Status: <select onchange="filterStatus('{tid}', this.value)">
    <option value="all">All</option>
    <option value="verified">Verified</option>
    <option value="mismatch">Mismatch</option>
    <option value="flagged">Flagged</option>
    <option value="unchecked">Unchecked</option>
  </select></label>
  <span class="count" id="count_{tid}"></span>
</div>
<table id="tbl_{tid}"><tr>
  <th style="width:30px">QA</th>
  <th onclick="sortTable('{tid}',1)">#</th>
  <th onclick="sortTable('{tid}',2)">Hotel <span class="sort-arrow">&#9650;&#9660;</span></th>
  <th onclick="sortTable('{tid}',3)">Stars</th>
  <th onclick="sortTable('{tid}',4)">Board</th>
  <th onclick="sortTable('{tid}',5)">Price Total <span class="sort-arrow">&#9650;&#9660;</span></th>
  <th>Nights</th><th>Flight</th><th>Notes</th>
</tr>"""
            for i, r in enumerate(pr["results"][:15], 1):
                flight = ""
                fds = r.get("flight_details", [])
                if fds:
                    fd = fds[0] if isinstance(fds[0], dict) else {}
                    if fd.get('airline') or fd.get('departure_airport'):
                        flight = f"{fd.get('airline','')} {fd.get('departure_airport','')}-&gt;{fd.get('arrival_airport','')} {fd.get('departure_time','')}-{fd.get('arrival_time','')}"
                    elif fd.get('note'):
                        flight = f"<em>{fd['note']}</em>"
                    bag = fd.get('baggage','')
                    if bag:
                        flight += f"<br><small style='color:#888'>{bag[:50]}</small>"
                if not flight and r.get('badge') and 'vuelo' in r.get('badge','').lower():
                    flight = f"<span class='badge badge-ok'>{r['badge']}</span>"
                if not flight and r.get('flight_included'):
                    flight = "<span class='badge badge-ok'>Vuelo incluido</span>"
                html += f"""<tr data-status="unchecked" data-price="{r.get('price_total',0)}">
  <td><button class="status-btn" onclick="cycleStatus(this)" title="Click to cycle: unchecked -> verified -> mismatch -> flagged">⬜</button></td>
  <td>{i}</td>
  <td><strong>{r.get('hotel_name','') or '(flight)'}</strong><br><small style="color:#888">{r.get('supplier','')}</small></td>
  <td>{'★' * r.get('stars',0)}</td>
  <td>{r.get('board','')}</td>
  <td><strong>${r.get('price_total',0):,.0f}</strong> {r.get('price_currency','MXN')}</td>
  <td>{r.get('nights',0)}</td>
  <td style="font-size:11px">{flight}</td>
  <td><input class="note-input" placeholder="Manual price / notes..." onchange="saveNotes()"></td>
</tr>"""
            html += "</table>"

        screenshot = pr.get("screenshot", "")
        if screenshot and os.path.exists(screenshot):
            html += f'<p><strong>Portal screenshot:</strong></p><img class="screenshot" src="{os.path.basename(screenshot)}" />'
        html += "</div>"

    # Intelligence layer section
    if intelligence_result:
        stats = intelligence_result.get("stats", {})
        ranked = intelligence_result.get("ranked", [])
        html += f"""
<div class="provider intelligence">
  <div class="provider-header">
    <h2>INTELLIGENCE LAYER</h2>
    <div class="stats">{stats.get('total_raw',0)} raw ->{stats.get('total_deduped',0)} deduped ->{stats.get('total_ranked',0)} ranked</div>
  </div>
  <table><tr>
    <th>Rank</th><th>Score</th><th>Hotel</th><th>Stars</th><th>Board</th><th>Price</th><th>Supplier</th><th>Recommendation</th><th>Alternatives</th>
  </tr>"""
        for r in ranked[:10]:
            alts = ", ".join(f"{a.get('supplier','')}: ${a.get('price_total',0):,.0f}" for a in r.get("alternatives", []))
            html += f"""<tr class="ranked">
  <td>#{r.get('rank','')}</td>
  <td>{'💎' * r.get('value_score',0)}</td>
  <td>{r.get('hotel_name','')}</td>
  <td>{'★' * r.get('stars',0)}</td>
  <td>{r.get('board','')}</td>
  <td>${r.get('price_total',0):,.0f} {r.get('price_currency','MXN')}</td>
  <td>{r.get('supplier','')}</td>
  <td style="font-size:11px;font-style:italic">{r.get('recommendation','')}</td>
  <td style="font-size:11px">{alts}</td>
</tr>"""
        html += "</table>"

        wa = intelligence_result.get("whatsapp_message", "")
        if wa:
            html += f'<h3>WhatsApp Message Preview:</h3><pre style="background:#e8f5e9;padding:15px;border-radius:8px;white-space:pre-wrap;font-size:12px">{wa}</pre>'
        html += "</div>"

    # Summary bar
    total_results = sum(p["count"] for p in provider_results)
    total_providers = sum(1 for p in provider_results if p["count"] > 0)
    html += f"""
<div class="summary" id="qa-summary">
  <div class="stat"><div class="num" id="sum-total">{total_results}</div>Total results</div>
  <div class="stat"><div class="num">{total_providers}</div>Providers</div>
  <div class="stat"><div class="num" id="sum-verified">0</div>Verified</div>
  <div class="stat"><div class="num" id="sum-mismatch">0</div>Mismatches</div>
  <div class="stat"><div class="num" id="sum-flagged">0</div>Flagged</div>
  <div class="stat"><div class="num" id="sum-unchecked">{total_results}</div>Unchecked</div>
</div>

<script>
const statusIcons = {{unchecked: '⬜', verified: '✅', mismatch: '❌', flagged: '🟡'}};
const statusOrder = ['unchecked', 'verified', 'mismatch', 'flagged'];

function cycleStatus(btn) {{
  const tr = btn.closest('tr');
  const current = tr.dataset.status;
  const next = statusOrder[(statusOrder.indexOf(current) + 1) % statusOrder.length];
  tr.dataset.status = next;
  tr.className = next === 'unchecked' ? '' : next;
  btn.textContent = statusIcons[next];
  updateSummary();
  saveState();
}}

function updateSummary() {{
  const rows = document.querySelectorAll('tr[data-status]');
  const counts = {{unchecked: 0, verified: 0, mismatch: 0, flagged: 0}};
  rows.forEach(r => counts[r.dataset.status]++);
  document.getElementById('sum-verified').textContent = counts.verified;
  document.getElementById('sum-mismatch').textContent = counts.mismatch;
  document.getElementById('sum-flagged').textContent = counts.flagged;
  document.getElementById('sum-unchecked').textContent = counts.unchecked;
}}

function sortTable(tid, col) {{
  const tbl = document.getElementById('tbl_' + tid);
  const rows = Array.from(tbl.querySelectorAll('tr[data-status]'));
  const isNum = col === 1 || col === 3 || col === 5;
  rows.sort((a, b) => {{
    let va = a.cells[col].textContent.trim();
    let vb = b.cells[col].textContent.trim();
    if (isNum) {{ va = parseFloat(va.replace(/[^\\d.-]/g, '')) || 0; vb = parseFloat(vb.replace(/[^\\d.-]/g, '')) || 0; }}
    return va > vb ? 1 : va < vb ? -1 : 0;
  }});
  if (tbl.dataset.sortCol === String(col) && tbl.dataset.sortDir !== 'desc') {{
    rows.reverse(); tbl.dataset.sortDir = 'desc';
  }} else {{ tbl.dataset.sortDir = 'asc'; }}
  tbl.dataset.sortCol = col;
  const tbody = tbl.querySelector('tbody') || tbl;
  rows.forEach(r => tbody.appendChild(r));
}}

function filterTable(tid, query) {{
  const tbl = document.getElementById('tbl_' + tid);
  const rows = tbl.querySelectorAll('tr[data-status]');
  const q = query.toLowerCase();
  let shown = 0;
  rows.forEach(r => {{
    const match = r.textContent.toLowerCase().includes(q);
    r.style.display = match ? '' : 'none';
    if (match) shown++;
  }});
  const countEl = document.getElementById('count_' + tid);
  if (countEl) countEl.textContent = q ? shown + ' shown' : '';
}}

function filterStatus(tid, status) {{
  const tbl = document.getElementById('tbl_' + tid);
  const rows = tbl.querySelectorAll('tr[data-status]');
  rows.forEach(r => {{
    r.style.display = (status === 'all' || r.dataset.status === status) ? '' : 'none';
  }});
}}

function saveState() {{
  const state = {{}};
  document.querySelectorAll('tr[data-status]').forEach((r, i) => {{
    const note = r.querySelector('.note-input');
    state[i] = {{ status: r.dataset.status, note: note ? note.value : '' }};
  }});
  localStorage.setItem('qa_state', JSON.stringify(state));
}}

function saveNotes() {{ saveState(); }}

function loadState() {{
  try {{
    const state = JSON.parse(localStorage.getItem('qa_state') || '{{}}');
    document.querySelectorAll('tr[data-status]').forEach((r, i) => {{
      if (state[i]) {{
        r.dataset.status = state[i].status;
        r.className = state[i].status === 'unchecked' ? '' : state[i].status;
        r.querySelector('.status-btn').textContent = statusIcons[state[i].status];
        const note = r.querySelector('.note-input');
        if (note && state[i].note) note.value = state[i].note;
      }}
    }});
    updateSummary();
  }} catch(e) {{}}
}}

window.addEventListener('load', loadState);
</script>

<p style="text-align:center;color:#aaa;margin-top:30px;font-size:12px">
  Generated {datetime.now().strftime('%Y-%m-%d %H:%M:%S')} · QA Script v2 (interactive)
</p>
</body></html>"""
    return html


def main():
    print(f"{'='*60}")
    print(f"QA TEST — {datetime.now().strftime('%Y-%m-%d %H:%M')}")
    print(f"{'='*60}")
    print(f"Destination: {QUOTE['destino']}")
    print(f"Dates: {QUOTE['fecha_ida']} ->{QUOTE['fecha_vuelta']}")
    print(f"Occupancy: {QUOTE['adultos']}A {QUOTE['ninos']}N ({QUOTE.get('edades_ninos',[])})")
    print(f"Type: {QUOTE.get('tipo','')} | Stars: {QUOTE.get('categoria_hotel','')}")
    print(f"Origin: {QUOTE.get('ciudad_salida','')}")
    print()

    os.makedirs("static", exist_ok=True)

    # Determine which providers to test
    tipo = (QUOTE.get("tipo") or "").lower()
    ciudad_salida = (QUOTE.get("ciudad_salida") or "").strip()
    needs_flights = bool(ciudad_salida) or any(k in tipo for k in ("vuelo", "paquete", "transporte"))

    if needs_flights:
        providers = ["travelinn", "xiinbal", "hoteldo"]
    else:
        providers = ["travelinn", "xiinbal", "azabache", "hoteldo"]

    print(f"Providers: {providers}")
    print()

    # Run each provider sequentially for clean screenshots
    all_results = []
    combined_results = []
    for name in providers:
        print(f"--- {name.upper()} ---")
        pr = run_provider(name, QUOTE, MAX_PER_PROVIDER)
        all_results.append(pr)
        combined_results.extend(pr["results"])
        print(f"  Results: {pr['count']} | Time: {pr.get('time_seconds',0)}s | Errors: {pr.get('errors',[])} ")
        for r in pr["results"][:3]:
            hotel = r.get("hotel_name", "") or "(flight)"
            print(f"    {hotel[:40]:40} | {r.get('stars',0)}* | {r.get('board',''):14} | ${r.get('price_total',0):>9,.0f}")
        print()

    # Run intelligence layer
    print("--- INTELLIGENCE LAYER ---")
    try:
        from providers.intelligence import process_results
        raw_for_intel = {
            "results": combined_results,
            "providers_searched": providers,
            "search_time_seconds": sum(p.get("time_seconds", 0) for p in all_results),
            "errors": [],
        }
        intel = process_results(raw_for_intel, QUOTE, max_results=10)
        print(f"  {intel['stats']['total_raw']} raw ->{intel['stats']['total_deduped']} deduped ->{intel['stats']['total_ranked']} ranked")
        for r in intel["ranked"][:5]:
            print(f"    #{r['rank']} ({r.get('value_score',0)}/5) {r.get('hotel_name','')[:35]:35} | ${r.get('price_total',0):>9,.0f} via {r.get('supplier','')}")
    except Exception as e:
        print(f"  Intelligence failed: {e}")
        intel = None

    # Save raw results
    with open("qa_results.json", "w", encoding="utf-8") as f:
        json.dump({"quote": QUOTE, "providers": all_results, "intelligence": intel}, f, indent=2, ensure_ascii=False, default=str)
    print(f"\nSaved: qa_results.json")

    # Generate HTML report
    html = generate_html_report(QUOTE, all_results, intel)
    report_path = "static/qa_report.html"
    with open(report_path, "w", encoding="utf-8") as f:
        f.write(html)
    print(f"Saved: {report_path}")
    print(f"\nOpen in browser: file:///{os.path.abspath(report_path).replace(os.sep, '/')}")


if __name__ == "__main__":
    main()
