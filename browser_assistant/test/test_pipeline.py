# -*- coding: utf-8 -*-
"""The whole pipeline in one run, with the real pieces of both sides (Edgar, 2026-10-31: «simules el pipeline completo para que me asegures que lo que llega a producción funciona»):

  the bot's tool (`request_portal_quote`) -> the short link it sends -> the page the server serves for it -> the extension, loaded for real in Chromium, following that link in a fake HotelDO
  -> the search result posted to the REAL server code (the Flask app, with the dev database) -> the three-option answer with its photos -> the quotation made ahead by the same extension (`followups`)
  -> its result posted again -> the buttons -> the outbox, sent in order through a recording provider (what the person's phone would receive).

Faked: HotelDO (Playwright routes), WhatsApp (a recording provider), the phone (headless Chromium: no Firefox, no Android freezing, no background tone). Everything else is the code that runs in production."""
import json
import re
import tempfile

import pytest

sync_api = pytest.importorskip("playwright.sync_api")

from test_link_flow import EXT, HOST, HOTEL_ONLY_FLOW, QUOTATION_ID, SUGGESTIONS, _GO, _chromium, overlay_text   # noqa: E402

from staff_bot_v2 import outbound, permissions   # noqa: E402
from staff_bot_v2.agent_tools import AgentTools   # noqa: E402
from staff_bot_v2.storage import LocalDiskStorage   # noqa: E402
from staff_bot_v2.tests.test_portal_quote_filters import TODAY, conn, set_link, who  # noqa: E402,F401
from staff_bot_v2.tests.test_webhook import link_secret  # noqa: E402,F401
from staff_bot_v2.webhook import create_app   # noqa: E402

ORIGIN = "https://staff-bot-web-production.up.railway.app"   # the only origin the extension posts to
PHOTO_IDS = [f"{n:08x}-0000-4000-8000-{n:012x}" for n in range(1, 8)]
PHOTOS = "".join(f'<img src="https://media.staticontent.com/media/pictures/{i}/316x311?t=1"><img src="https://media.staticontent.com/media/pictures/{i}/51x50?t=1">' for i in PHOTO_IDS)
# the portal's list for the search AND for the quotation's walk: one hotel, as the real card is laid out (price, base, commission, plan, nights), with its carousel pictures
CARDS = ("<html><body><div class='results-cluster-container accommodation-cluster'>" + PHOTOS + "<h2 class='accommodation-name'>Urban Hotel</h2><span class='primary-tag-text'>All inclusive</span>"
         "<p class='first-message'>5 noches, 2 personas</p><span class='tax-message'>Impuestos incluidos</span><span class='base-price-value'>3,800</span><span class='revenue-value'>802</span>"
         f"<span class='main-value'>4,602</span><button {_GO('/accommodations/detail/PRD1')}>Ver detalle</button></div></body></html>")


class RecordingProvider:
    """What WhatsApp would receive, in the order it was sent; a picture is `Said` as soon as it is sent (the wait for Twilio's status is covered by its own tests)."""
    def __init__(self):
        self.sent = []

    def send(self, message):
        self.sent.append((message["type"], message["body"]))
        return f"SM{len(self.sent)}"


def test_the_whole_pipeline_from_the_bots_tool_to_what_the_phone_receives(conn, who, tmp_path, monkeypatch):
    path = _chromium()
    if not path:
        pytest.skip("no Chromium available")
    monkeypatch.setattr(outbound.time, "sleep", lambda seconds: None)
    tenant, person, _ = who
    set_link(conn, tenant, "HOTEL DO", f"{HOST}/")
    with conn.cursor() as cur:
        cur.execute("UPDATE vendedores SET nombre = 'Edgar Duarte', email = 'edgar@example.test' WHERE id = %s AND tenant_id = %s", (person, tenant))
        granted = permissions.load(cur, tenant, person)
    conn.commit()
    app = create_app(get_conn=lambda: conn, storage=LocalDiskStorage(tmp_path / "bucket"), auth_token="x", public_base_url=ORIGIN)
    server = app.test_client()

    # 1. the bot's tool, as the agent calls it
    user = {"tenant_id": tenant, "salesperson_id": person, "name": "Edgar Duarte", "role": "salesperson", "timezone": "America/Mexico_City", "permissions": granted}
    tools = AgentTools(conn, user, today=TODAY, turn_key="PIPE", base_url=ORIGIN)
    assert tools.request_portal_quote("hotels", "Cancún", "2026-11-12", "2026-11-17", 2)["sent_to_the_person"] is True
    said = " ".join(m["body"] for m in tools.verbatim)
    short = re.search(r"/q/(\d+\.[A-Za-z0-9_-]+)", said)
    assert short, said

    # 2. the page the server serves for that link is what the browser opens first: it hands the person on to their own HotelDO with the search in the fragment
    page_html = server.get(f"/q/{short.group(1)}").get_data(as_text=True)
    assert 'var payload = "' in page_html and "Abrir tu b" in page_html

    # 3. the extension follows it in a fake HotelDO; what it posts goes to the real server code
    posted = []
    with sync_api.sync_playwright() as p, tempfile.TemporaryDirectory() as profile:
        ctx = p.chromium.launch_persistent_context(profile, executable_path=path, headless=False,
                                                   args=["--headless=new", f"--disable-extensions-except={EXT}", f"--load-extension={EXT}"])

        def portal(route):
            url = route.request.url
            where = url[len(HOST):].split("?")[0]
            if "/suggestions" in url:
                return route.fulfill(status=200, content_type="application/json", body=json.dumps(SUGGESTIONS))
            if where.startswith("/accommodations/results/"):
                return route.fulfill(status=200, content_type="text/html; charset=utf-8", body=CARDS)
            key = next((k for k in HOTEL_ONLY_FLOW if where.startswith(k)), None)
            route.fulfill(status=200, content_type="text/html; charset=utf-8", body=HOTEL_ONLY_FLOW[key] if key else "<html><body>inicio</body></html>")

        def voyage(route):
            req = route.request
            local = req.url[len(ORIGIN):]
            if req.method == "POST":
                headers = {k: v for k, v in req.headers.items() if k.lower() in ("authorization", "content-type", "x-voyage-extension")}
                answer = server.post(local, data=req.post_data, headers=headers)
                posted.append((local, req.post_data_json, answer.status_code))
            else:
                answer = server.get(local)
            route.fulfill(status=answer.status_code, content_type=answer.content_type, body=answer.get_data())

        ctx.route(f"{HOST}/**", portal)
        ctx.route(f"{ORIGIN}/**", voyage)
        ctx.route("https://media.staticontent.com/**", lambda route: route.fulfill(status=200, content_type="image/png", body=b""))
        page = ctx.new_page()
        page.goto(f"{ORIGIN}/q/{short.group(1)}")   # the real page, which sends a computer on to HotelDO by itself
        waited = 0
        while waited < 170000:
            page.wait_for_timeout(500)
            waited += 500
            with conn.cursor() as cur:
                cur.execute("SELECT count(*) FROM portal_quote_jobs WHERE tenant_id = %s AND vendedor_id = %s AND status = 'received'", (tenant, person))
                done = cur.fetchone()[0]
                cur.execute("SELECT count(*) FROM outbox WHERE tenant_id = %s AND vendedor_id = %s AND type = 'buttons' AND idempotency_key NOT LIKE '%%_late:%%'", (tenant, person))
                buttons = cur.fetchone()[0]
            conn.commit()
            if done >= 2 and buttons:
                break
        panel = overlay_text(page)
        ctx.close()

    # 4. what the server kept
    with conn.cursor() as cur:
        cur.execute("SELECT request->>'mode', status, result->>'extension', result->'quote'->>'total', jsonb_array_length(coalesce(result->'hotels', '[]'::jsonb)), result->'hotels'->0->'photos', result->>'awake' "
                    "FROM portal_quote_jobs WHERE tenant_id = %s AND vendedor_id = %s ORDER BY id", (tenant, person))
        jobs = cur.fetchall()
    manifest = json.loads((EXT / "manifest.json").read_text(encoding="utf-8"))
    assert [(j[0], j[1]) for j in jobs] == [("hotels", "received"), ("quote", "received")], (jobs, panel)
    assert [j[6] for j in jobs] == ["none", "none"]                                              # headless Chromium has no background tone: the extension says so with every result
    assert jobs[0][2] == manifest["version"] and jobs[1][2] == manifest["version"]            # the server knows which version answered
    assert jobs[0][5] == PHOTO_IDS[:5] and jobs[1][3] == "4602.0"                               # the first five pictures of the card; the quotation's total as HotelDO showed it
    assert all(status == 200 for _, _, status in posted), posted

    # 5. what the phone receives, in order
    provider = RecordingProvider()
    batch = outbound.claim_outbound_batch(conn, tenant, person)
    outbound.process_outbound_batch(tenant, person, batch, provider, conn)
    kinds = [kind for kind, _ in provider.sent]
    first_text = next(body["body"] for kind, body in provider.sent if kind == "text" and "Hoteles en" in body["body"])
    assert kinds.index("text") < kinds.index("attachment") and kinds.count("attachment") == 5, kinds
    assert "Urban Hotel" in " ".join(b.get("body", "") for k, b in provider.sent if k == "text") and "Hoteles en Cancún" in first_text
    assert "extensión" not in " ".join(b.get("body", "") for k, b in provider.sent if k == "text").lower()      # no «actualiza tu extensión» for a current version
    pictures = [body["url"] for kind, body in provider.sent if kind == "attachment"]
    assert pictures == [f"https://media.staticontent.com/media/pictures/{i}/1200x800" for i in PHOTO_IDS[:5]]
    last_texts = [i for i, (kind, _) in enumerate(provider.sent) if kind == "text"]
    assert max(i for i, kind in enumerate(kinds) if kind == "attachment") < last_texts[-1]        # the closing line comes after the last picture
    assert kinds[-1] == "buttons" and [b["id"] for b in provider.sent[-1][1]["buttons"]] == ["hq:hotel:1"]   # the button of the quotation that was made, last
    # and the person taps it: the answer is the quotation, at once
    from staff_bot_v2 import portal_prefetch
    answer = portal_prefetch.button_reply(conn, tenant, person, "hotel", 1, ORIGIN)
    assert len(answer) == 1 and f"{HOST}/quotations/{QUOTATION_ID}" in answer[0] and answer[0].startswith("Hola, esta es la opción de hotel")
    assert "te llegan por WhatsApp" in panel or "Listo" in panel, panel
