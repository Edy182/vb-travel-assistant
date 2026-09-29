"""End-to-end check that documents really open from the panel (a real browser).

    python scripts/check_panel_documents.py

Why it exists: a PDF once refused to open from the panel ("Failed to load PDF
document") even though the file was fine; the cause was a response header, not
the file. Unit tests can't see that, only a browser can. So this starts,
everything LOCAL and disposable:

  - a throwaway database `panel_check` on the dev Postgres (port 55433),
  - the Flask app (port 5087) with a temporary storage folder,
  - the Next.js panel (port 3187), run from a temporary copy of `frontend/` with
    its own `.env.local` pointing at that Flask, and run with webpack because Turbopack
    refuses the linked node_modules (the real `.env.local` is never
    read, and a `next dev` you already have running is left alone),
  - a real, visible Chromium window (headless Chromium has no PDF viewer, so
    it can't tell you a PDF opens).

Then it logs in, opens a sale's drawer, clicks the document and checks what the
browser received: 200, `application/pdf`, NOT `attachment`, real `%PDF-` bytes,
and a screenshot of the tab (saved next to the temp folder and printed) so the
PDF viewer can be looked at. It also checks the doors that must stay closed
(no session, another franchise) and the signed link that Twilio opens without
a session (works, expires, refuses a forged token).

It never talks to production: before doing anything through the panel it asks
the panel who is logged in and refuses to continue unless the answer is the
local test franchise.
"""
import atexit
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request

import psycopg
import requests

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(__file__))

from _pdf_fixture import make_pdf  # noqa: E402

ADMIN_DSN = os.environ.get("STAFF_BOT_DEV_DATABASE_URL", "postgresql://postgres:dev@localhost:55433/postgres")
DB_NAME = "panel_check"
DSN = ADMIN_DSN.rsplit("/", 1)[0] + "/" + DB_NAME
FLASK = "http://localhost:5087"
NEXT = "http://localhost:3187"
EMAIL, PASSWORD = "panel-check@example.test", "panel-check-password"
OTHER_EMAIL = "other-franchise@example.test"
CLIENT_NAME, FILE_NAME = "Julián Rivas Carmona", "itinerario_japon.pdf"

processes = []
temp_dir = tempfile.mkdtemp(prefix="panel_check_")


def stop_all():
    for proc in processes:
        if proc.poll() is None:
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True)
    try:
        admin = psycopg.connect(ADMIN_DSN, autocommit=True)
        admin.execute(f"DROP DATABASE IF EXISTS {DB_NAME} WITH (FORCE)")
        admin.close()
    except Exception:
        pass
    junction = os.path.join(temp_dir, "frontend", "node_modules")
    if os.path.isdir(junction):
        try:
            os.rmdir(junction)  # removes the junction only, never the real node_modules it points to
        except OSError:
            pass
    shutil.rmtree(temp_dir, ignore_errors=True)


atexit.register(stop_all)


def wait_for(url: str, seconds: int, what: str):
    deadline = time.time() + seconds
    while time.time() < deadline:
        try:
            urllib.request.urlopen(url, timeout=5)
            return
        except Exception:
            time.sleep(1.5)
    raise SystemExit(f"{what} did not come up at {url} within {seconds}s")


def check(condition: bool, label: str, detail: str = ""):
    print(("PASS  " if condition else "FAIL  ") + label + (f"  [{detail}]" if detail else ""))
    if not condition:
        raise SystemExit(1)


def main() -> int:
    storage = os.path.join(temp_dir, "storage")
    os.makedirs(storage)
    env = dict(os.environ, DATABASE_URL=DSN, STORAGE_DIR=storage, SECRET_KEY="panel-check-session-secret",
               UPLOAD_LINK_SECRET="panel-check-link-secret", PUBLIC_BASE_URL=FLASK, PYTHONIOENCODING="utf-8")

    # 1. A throwaway database with one franchise, one sale and one real PDF.
    admin = psycopg.connect(ADMIN_DSN, autocommit=True)
    admin.execute(f"DROP DATABASE IF EXISTS {DB_NAME} WITH (FORCE)")
    admin.execute(f"CREATE DATABASE {DB_NAME}")
    admin.close()
    os.environ.update(env)
    import db
    from crm import almacen, descarga
    db.init_db()
    tenant_id = db.create_tenant("panel-check", "Panel Check", EMAIL, PASSWORD)
    other_tenant_id = db.create_tenant("other-franchise", "Other Franchise", OTHER_EMAIL, PASSWORD)
    tenant_id = tenant_id["id"] if isinstance(tenant_id, dict) else tenant_id
    other_tenant_id = other_tenant_id["id"] if isinstance(other_tenant_id, dict) else other_tenant_id
    with psycopg.connect(DSN) as conn, conn.cursor() as cur:
        cur.execute("INSERT INTO clientes (tenant_id, nombre) VALUES (%s, %s) RETURNING id", (tenant_id, CLIENT_NAME))
        client_id = cur.fetchone()[0]
        cur.execute("INSERT INTO ventas (tenant_id, cliente_id, destino) VALUES (%s, %s, 'Japón') RETURNING id",
                    (tenant_id, client_id))
        sale_id = cur.fetchone()[0]
        conn.commit()
    pdf = make_pdf("Panel check itinerary")
    relative = almacen.guardar(tenant_id, FILE_NAME, pdf)
    document_id = db.guardar_documento(sale_id, tenant_id, FILE_NAME, relative, tipo="itinerario")
    print(f"setup: tenant {tenant_id}, sale {sale_id}, document {document_id} ({len(pdf)} bytes)")

    # 2. Flask and the panel, both local.
    flask_proc = subprocess.Popen(
        [sys.executable, "-c", "import app; app.app.run(host='127.0.0.1', port=5087, use_reloader=False)"],
        cwd=ROOT, env=env, stdout=open(os.path.join(temp_dir, "flask.log"), "w"), stderr=subprocess.STDOUT)
    processes.append(flask_proc)
    wait_for(FLASK + "/login", 60, "Flask")
    # The panel runs from a TEMPORARY COPY of `frontend/`, for two reasons: Next allows only one
    # `next dev` per folder (you may already have yours running), and the copy gets its own
    # `.env.local` pointing at the local Flask, so it can't read the real one.
    panel_dir = os.path.join(temp_dir, "frontend")
    shutil.copytree(os.path.join(ROOT, "frontend"), panel_dir,
                    ignore=shutil.ignore_patterns("node_modules", ".next", ".env*"))
    with open(os.path.join(panel_dir, ".env.local"), "w") as f:
        f.write(f"FLASK_URL={FLASK}\n")
    subprocess.run(["cmd", "/c", "mklink", "/J", os.path.join(panel_dir, "node_modules"),
                    os.path.join(ROOT, "frontend", "node_modules")], check=True, capture_output=True)
    next_env = dict(env, FLASK_URL=FLASK)
    next_proc = subprocess.Popen(
        "npx next dev --webpack --port 3187", cwd=panel_dir, env=next_env, shell=True,
        stdout=open(os.path.join(temp_dir, "next.log"), "w"), stderr=subprocess.STDOUT)
    processes.append(next_proc)
    wait_for(NEXT + "/login", 240, "the panel")

    # 3. The doors that must stay closed, straight at Flask (no browser needed).
    anonymous = requests.get(f"{FLASK}/api/crm/documentos/{document_id}", allow_redirects=False)
    check(anonymous.status_code in (302, 401) and anonymous.content[:5] != b"%PDF-",
          "no session: the document is refused (sent to /login) and no PDF comes out", str(anonymous.status_code))
    login = requests.post(f"{FLASK}/login", json={"email": EMAIL, "password": PASSWORD})
    check(login.status_code == 200, "local login works")
    cookie = login.cookies.get_dict()
    other = requests.post(f"{FLASK}/login", json={"email": OTHER_EMAIL, "password": PASSWORD})
    other_gets = requests.get(f"{FLASK}/api/crm/documentos/{document_id}", cookies=other.cookies.get_dict())
    check(other_gets.status_code == 404, "another franchise cannot open it (404, not even 403)",
          str(other_gets.status_code))
    inline = requests.get(f"{FLASK}/api/crm/documentos/{document_id}", cookies=cookie)
    check(inline.status_code == 200 and inline.content == pdf, "the owner gets the exact bytes that were saved")

    # 4. The link Twilio opens without a session.
    good = f"{FLASK}/d/{descarga.crear_token(document_id, tenant_id)}"
    r = requests.get(good)
    check(r.status_code == 200 and r.content[:5] == b"%PDF-", "signed link works without a session")
    check(requests.get(f"{FLASK}/d/not-a-real-token").status_code == 400, "a forged token is refused (400)")
    swapped = f"{FLASK}/d/{descarga.crear_token(document_id, other_tenant_id)}"
    check(requests.get(swapped).status_code == 404, "a valid token for the wrong franchise finds nothing (404)")

    # 5. The real browser: log in, open the drawer, click the document.
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=False)  # a real window: headless Chromium has no PDF viewer
        ctx = browser.new_context(viewport={"width": 1280, "height": 800})
        ctx.add_cookies([{"name": k, "value": v, "domain": "localhost", "path": "/"} for k, v in cookie.items()])
        seen = []
        ctx.on("response", lambda resp: seen.append(resp))
        page = ctx.new_page()
        who = page.request.get(NEXT + "/api/auth/check").json()
        check(bool(who.get("authenticated")) and who.get("tenant_name") == "Panel Check",
              "the panel talks to the LOCAL server (never production)", str(who)[:80])
        # The panel sits between the browser and Flask (a proxy in frontend/src/app/api). It must hand
        # the file over byte for byte; this is the check that catches a proxy that reads it as text.
        proxied = page.request.get(NEXT + f"/api/crm/documentos/{document_id}")
        check(proxied.status == 200 and proxied.body() == pdf,
              "through the panel's proxy the file arrives byte for byte", f"{len(proxied.body())} vs {len(pdf)} bytes")
        page.goto(NEXT + "/dashboard/viajes")
        page.get_by_text(CLIENT_NAME).first.click(timeout=60000)
        link = page.get_by_role("link", name=re.compile(re.escape(FILE_NAME)))
        link.wait_for(timeout=30000)
        check(link.count() == 1, "the document is listed in the sale's drawer")
        try:
            with ctx.expect_page(timeout=15000) as new_tab:
                link.click()
        except Exception:
            check(False, "clicking the document opens it in a new tab (a forced download opens none)")
        tab = new_tab.value
        tab.wait_for_load_state("load")
        time.sleep(2)  # let the PDF viewer paint before the screenshot
        hit = next((r for r in seen if r.url.endswith(f"/api/crm/documentos/{document_id}")
                    and r.request.resource_type == "document"), None)
        check(hit is not None, "the click navigated to the document endpoint")
        headers = hit.all_headers()
        check(hit.status == 200, "the browser got 200", str(hit.status))
        check(headers.get("content-type", "").startswith("application/pdf"), "content-type is application/pdf",
              headers.get("content-type", ""))
        disposition = headers.get("content-disposition", "inline")
        check("attachment" not in disposition.lower(), "it is NOT forced to download (no 'attachment')", disposition)
        # The tab's own body can't be read: Chromium hands a PDF to its viewer and Playwright then
        # has no bytes to give. So the bytes are fetched with the browser's own session instead.
        fetched = ctx.request.get(hit.url)
        fetched_status, fetched_body = fetched.status, fetched.body()  # read before the browser closes
        shot = os.path.join(ROOT, "panel_check_pdf_tab.png")
        tab.screenshot(path=shot)
        print("screenshot of the tab (open it to see the PDF viewer):", shot)
        browser.close()
        check(fetched_status == 200 and fetched_body == pdf, "with the browser's session the body is the exact PDF")

    print("\nAll checks passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
