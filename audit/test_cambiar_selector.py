"""Smoke-test the 'Cambiar vuelo' click logic against the captured xs.html.

Verifies that the JS the scraper now runs in production:
  1. Finds the 'Cambiar vuelo' link by exact text match.
  2. Doesn't accidentally match other 'Cambiar' phrases (alojamiento etc).
  3. Returns true → tells the scraper the link is present.

Doesn't actually click (we don't have a real navigation context against
a static file), but confirms the selector resolves to a single,
identifiable element.
"""
import os, sys, urllib.request, requests, json
from pathlib import Path
from dotenv import load_dotenv
from playwright.sync_api import sync_playwright

load_dotenv(Path(__file__).resolve().parent.parent / ".env", override=True)
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

H = {"Authorization": f"Bearer {os.getenv('RAILWAY_API_TOKEN')}", "Content-Type": "application/json"}
WEB_SID = "3980a9f6-6455-43e3-ab65-5deeb77e4c73"
PID = os.getenv("RAILWAY_PROJECT_ID")
EID = os.getenv("RAILWAY_ENVIRONMENT_ID")
q = "query($p:String!,$e:String!,$s:String!){variables(projectId:$p,environmentId:$e,serviceId:$s)}"
r = requests.post("https://backboard.railway.app/graphql/v2", headers=H,
                  json={"query": q, "variables": {"p": PID, "e": EID, "s": WEB_SID}}, timeout=20)
secret = r.json()["data"]["variables"]["WORKER_INTERNAL_SECRET"]

base = "https://web-production-38af0.up.railway.app"
artifact = "debug_hoteldo_xs.html"
local_path = Path(__file__).resolve().parent / artifact
print(f"Fetching {artifact}...")
req = urllib.request.Request(f"{base}/static/{artifact}", headers={"X-Internal-Secret": secret})
local_path.write_bytes(urllib.request.urlopen(req, timeout=30).read())
html_text = local_path.read_text(encoding="utf-8", errors="replace")
print(f"Loaded {local_path} ({local_path.stat().st_size:,} bytes)")

JS = r"""() => {
    const norm = s => (s || '').trim().replace(/\s+/g, ' ').toLowerCase();
    const all = Array.from(document.querySelectorAll('*'));
    const matches = all.filter(el => {
        if (el.children.length > 0) return false;
        return norm(el.textContent) === 'cambiar vuelo';
    });
    return {
        found: matches.length > 0,
        match_count: matches.length,
        first_match: matches.length > 0 ? {
            tag: matches[0].tagName,
            text: matches[0].textContent.trim(),
            class: (typeof matches[0].className === 'string' ? matches[0].className : '').slice(0, 100),
            outerHTML_preview: matches[0].outerHTML.slice(0, 300),
            parent_tag: matches[0].parentElement?.tagName,
            parent_class: (matches[0].parentElement?.className || '').slice(0, 80),
        } : null,
        all_cambiar_anything: all
            .filter(el => el.children.length === 0 && /cambiar/i.test(el.textContent || ''))
            .map(el => el.textContent.trim().slice(0, 60))
            .slice(0, 10),
    };
}"""

with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)
    ctx = browser.new_context()
    ctx.route("**/*", lambda r: r.abort())
    page = ctx.new_page()
    page.set_content(html_text, wait_until="domcontentloaded", timeout=15000)
    result = page.evaluate(JS)
    print("\n=== Selector result ===")
    print(json.dumps(result, indent=2, ensure_ascii=False))
    browser.close()

ok = result.get("match_count") == 1
print()
print(f"VERDICT: {'PASS ✓ — exactly one match for Cambiar vuelo' if ok else f'FAIL ✗ — match_count={result.get(chr(34)+chr(109)+chr(97)+chr(116)+chr(99)+chr(104)+chr(95)+chr(99)+chr(111)+chr(117)+chr(110)+chr(116)+chr(34))}'}")
sys.exit(0 if ok else 1)
