"""End-to-end check that an owner can edit and reactivate an operation from the panel (a real browser).

    STAFF_BOT_DEV_DATABASE_URL=postgresql://postgres:<password>@localhost:55433/postgres python scripts/check_panel_edit.py

Why it exists: the write is covered by `staff_bot_v2/tests/test_panel_edit.py`, but only a browser can see what the owner sees: that the buttons are there for
an owner and not for staff, that the form opens with the real values, that a change of money asks for confirmation showing the before and the after, that the
panel's proxy lets the new routes through and that the drawer closes and the list shows the change. So this starts, everything LOCAL and disposable:

  - a throwaway database `panel_edit_check` on the dev Postgres (the schema is built from scratch there; the database you point at is never touched),
  - the staff bot's web app (port 5088) with a temporary storage folder,
  - the panel (port 3188), `next start` over the build in `frontend/.next` (run `npx next build` first), with the environment pointing at that local app,
  - a headless Chromium.

It never talks to production: before doing anything through the panel it asks the panel who is logged in and refuses to continue unless the answer is the local test
franchise. Screenshots of the form and of the drawer are saved in the system's temp folder and their paths are printed.
"""
import atexit
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request

import psycopg
import requests
from werkzeug.security import generate_password_hash

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, ROOT)

ADMIN_DSN = os.environ.get("STAFF_BOT_DEV_DATABASE_URL")
DB_NAME = "panel_edit_check"
FLASK = "http://localhost:5088"
NEXT = "http://localhost:3188"
OWNER_EMAIL, STAFF_EMAIL, PASSWORD = "owner@edit-check.test", "staff@edit-check.test", "edit-check-password"
FRANCHISE = "Edit Check"

processes = []
temp_dir = tempfile.mkdtemp(prefix="panel_edit_check_")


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
    shutil.rmtree(temp_dir, ignore_errors=True)


atexit.register(stop_all)


def wait_for(url: str, seconds: int, what: str):
    deadline = time.time() + seconds
    while time.time() < deadline:
        try:
            urllib.request.urlopen(url, timeout=5)
            return
        except Exception:
            time.sleep(1.0)
    raise SystemExit(f"{what} did not come up at {url} within {seconds}s")


def check(condition: bool, label: str, detail: str = ""):
    print(("PASS  " if condition else "FAIL  ") + label + (f"  [{detail}]" if detail else ""))
    if not condition:
        raise SystemExit(1)


pump = [time.sleep]   # replaced by `page.wait_for_timeout`: Playwright's sync API only handles a dialog while one of ITS calls is running, so a plain sleep leaves a confirm waiting forever


def wait_until(fn, seconds: int = 15):
    deadline = time.time() + seconds
    while time.time() < deadline:
        value = fn()
        if value:
            return value
        pump[0](400)
    return fn()


def main() -> int:
    if not ADMIN_DSN:
        raise SystemExit("needs STAFF_BOT_DEV_DATABASE_URL (a disposable Postgres)")
    if not os.path.isdir(os.path.join(ROOT, "frontend", ".next")):
        raise SystemExit("run `npx next build` in frontend/ first")
    dsn = ADMIN_DSN.rsplit("/", 1)[0] + "/" + DB_NAME

    # 1. A throwaway database with one franchise: an owner, a staff member and three sales (one open, one cancelled, one the staff member's).
    admin = psycopg.connect(ADMIN_DSN, autocommit=True)
    admin.execute(f"DROP DATABASE IF EXISTS {DB_NAME} WITH (FORCE)")
    admin.execute(f"CREATE DATABASE {DB_NAME}")
    admin.close()
    from staff_bot_v2 import provision
    from staff_bot_v2.dev import prepare_test_database
    from staff_bot_v2.nodes.change_tools import cancel_operation
    from staff_bot_v2.storage import LocalDiskStorage
    from staff_bot_v2.tests._factories import make_salesperson
    from staff_bot_v2.tests.test_convert_quote import quote
    from staff_bot_v2.webhook import create_app
    conn = prepare_test_database(dsn)
    tenant, owner = provision.create_franchise(conn, franchise=FRANCHISE, email=OWNER_EMAIL, password=PASSWORD, owner="Dueña Prueba Pérez", whatsapp="+52 55 5500 1111")
    conn.commit()
    staff = make_salesperson(conn, tenant)
    with conn.cursor() as cur:
        cur.execute("UPDATE vendedores SET nombre = 'Staff Prueba López', email = %s, password_hash = %s WHERE id = %s", (STAFF_EMAIL, generate_password_hash(PASSWORD), staff))
    conn.commit()
    open_sale = quote(conn, tenant, owner, "Norma Beltrán Ríos", "Los Cabos", kind="sale")
    closed_sale = quote(conn, tenant, owner, "Marisol Vega Ruiz", "Cancún", kind="sale")
    cancel_operation(conn, tenant, owner, True, operation_id=closed_sale, reason="Desistió")
    quote(conn, tenant, staff, "Pedro Soto Díaz", "Oaxaca", kind="sale")
    gap = quote(conn, tenant, owner, "Lucía Mora Vega", "Tulum", kind="sale")   # a past sale saved as already settled, «sin dato» in the commission and the supplier
    with conn.cursor() as cur:
        cur.execute("UPDATE operations SET commission = NULL, supplier_id = NULL, supplier_name = '', settled_on_registration = TRUE WHERE id = %s", (gap,))
    conn.commit()
    valerie = quote(conn, tenant, owner, "Valerie Bala Ruiz", "Tulum")   # a QUOTE made in August and typed now: it must show in August, never in the month it was typed
    with conn.cursor() as cur:
        cur.execute("UPDATE operations SET quote_date = '2026-08-12', created_at = now() WHERE id = %s", (valerie,))
    conn.commit()
    twin = quote(conn, tenant, owner, "Otra Persona Pérez", "Mérida", kind="sale")   # a second sale of the same client as the open one: a new name must ask for its scope
    with conn.cursor() as cur:
        cur.execute("UPDATE operations SET client_id = (SELECT client_id FROM operations WHERE id = %s) WHERE id = %s", (open_sale, twin))
    conn.commit()
    print(f"setup: franchise {tenant}, owner {owner}, staff {staff}, open sale {open_sale}, cancelled sale {closed_sale}")

    def stored(operation_id, *columns):
        with psycopg.connect(dsn) as other, other.cursor() as cur:
            cur.execute(f"SELECT {', '.join(columns)} FROM operations WHERE id = %s", (operation_id,))
            return cur.fetchone()

    # 2. The staff bot's web app, in this process, one connection per request.
    from staff_bot_v2 import download_links
    os.environ[download_links.SECRET_ENV] = "e" * 32
    app = create_app(get_conn=lambda: psycopg.connect(dsn), storage=LocalDiskStorage(os.path.join(temp_dir, "bucket")), auth_token="edit-check", public_base_url="https://edit-check.example.test",
                     close_connections=True, panel_secret="edit-check-session-secret")
    threading.Thread(target=lambda: app.run(host="127.0.0.1", port=5088, use_reloader=False), daemon=True).start()
    wait_for(FLASK + "/health", 30, "the staff bot's web app")

    # 3. The panel, over the build that is already made. The process environment wins over any `.env.local`, so it can only talk to the local app.
    # The OLD server (FLASK_URL) is a port nobody listens on: a path that the proxy does not send to the staff bot (STAFF_BOT_PATHS) fails here as it does in production, where the old server does not know it
    # (a route added to the staff bot and forgotten in the proxy answered 404 with no text: «No se pudo guardar», 2026-10-06).
    env = dict(os.environ, FLASK_URL="http://localhost:5999", STAFF_BOT_URL=FLASK, PANEL_AUTH="staffbot")
    next_proc = subprocess.Popen("npx next start --port 3188", cwd=os.path.join(ROOT, "frontend"), env=env, shell=True,
                                 stdout=open(os.path.join(temp_dir, "next.log"), "w"), stderr=subprocess.STDOUT)
    processes.append(next_proc)
    wait_for(NEXT + "/login", 90, "the panel")

    def session_of(email):
        login = requests.post(f"{FLASK}/login", json={"email": email, "password": PASSWORD})
        check(login.status_code == 200, f"local login works for {email}", str(login.status_code))
        return [{"name": k, "value": v, "domain": "localhost", "path": "/"} for k, v in login.cookies.get_dict().items()]

    # 4. The real browser.
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        ctx = browser.new_context(viewport={"width": 1280, "height": 900})
        ctx.add_cookies(session_of(OWNER_EMAIL))
        page = ctx.new_page()
        pump[0] = page.wait_for_timeout
        who = page.request.get(NEXT + "/api/auth/check").json()
        check(bool(who.get("authenticated")) and FRANCHISE in str(who), "the panel talks to the LOCAL server (never production)", str(who)[:90])

        dialogs, decision = [], {"accept": True}

        def on_dialog(dialog):
            dialogs.append(dialog.message)
            dialog.accept() if decision["accept"] else dialog.dismiss()

        page.on("dialog", on_dialog)

        def open_row(operation_id):
            """By folio: two sales can share a client name."""
            folio = stored(operation_id, "folio_number")[0]
            page.goto(NEXT + "/dashboard/viajes")
            page.get_by_role("row").filter(has_text=re.compile(rf"#{folio}(?!\d)")).first.click(timeout=60000)

        def field(name):
            return page.get_by_label(re.compile(rf"^{name}( \*)?$"))   # a required field's label ends with « *»

        def button(name):
            return page.get_by_role("button", name=name, exact=True)

        # An open sale: the owner sees Editar and no Reactivar.
        open_row(open_sale)
        button("Editar").wait_for(timeout=30000)
        check(button("Reactivar").count() == 0, "an open sale offers Editar and not Reactivar")
        button("Editar").click()
        field("Destino").wait_for(timeout=30000)
        check(field("Destino").input_value() == "Los Cabos", "the form opens with the real values")
        check(field("Precio").input_value() == "48000", "the price shows without trailing zeros")
        shot = os.path.join(tempfile.gettempdir(), "panel_edit_check_form.png")
        page.screenshot(path=shot)
        print("screenshot of the form:", shot)

        # A change that does not touch money is written without asking.
        field("Destino").fill("Cancún")
        button("Guardar cambios").click()
        check(wait_until(lambda: stored(open_sale, "destination")[0] == "Cancún"), "a plain change is written", str(stored(open_sale, "destination")))
        check(not dialogs, "a plain change asks nothing")
        button("Guardar cambios").wait_for(state="detached", timeout=15000)
        check(True, "the drawer closes after saving")

        # A change of money asks, showing the before and the after; refusing writes nothing, accepting writes.
        open_row(open_sale)
        button("Editar").click()
        field("Precio").fill("52000")
        decision["accept"] = False
        button("Guardar cambios").click()
        page.wait_for_timeout(1500)
        check(len(dialogs) == 1 and "Precio: 48000 → 52000" in dialogs[0], "a change of price asks, showing the before and the after", repr(dialogs[-1:]))
        check(float(stored(open_sale, "sale_price")[0]) == 48000, "refusing the confirmation writes nothing")
        decision["accept"] = True
        button("Guardar cambios").click()
        check(wait_until(lambda: float(stored(open_sale, "sale_price")[0]) == 52000), "accepting the confirmation writes the price", str(stored(open_sale, "sale_price")))
        with psycopg.connect(dsn) as other, other.cursor() as cur:
            cur.execute("SELECT field, before, after, vendedor_id FROM history WHERE entity = 'operation' AND entity_id = %s AND action = 'changed' ORDER BY id", (open_sale,))
            rows = cur.fetchall()
        check([r[0] for r in rows] == ["destination", "price"] and rows[-1][3] == owner, "the history keeps what changed and who did it", str(rows))

        # The client has another sale: a new name must say whether it is for all or for this one only.
        open_row(open_sale)
        button("Editar").click()
        field("Nombre del cliente").fill("Norma Beltrán Soto")
        button("Guardar cambios").click()
        scope = page.get_by_label(re.compile("^Este cliente tiene 1 venta más"))
        scope.wait_for(timeout=15000)
        page.wait_for_timeout(1000)   # the select is required: the browser refuses to send the form until a choice is made
        check(stored(open_sale, "client_id") == stored(twin, "client_id"), "a new name for a shared client asks its scope before writing anything")
        scope.select_option("operation")
        button("Guardar cambios").click()
        check(wait_until(lambda: stored(open_sale, "client_id") != stored(twin, "client_id")), "choosing «solo esta» gives this sale its own client")

        # Someone changed the operation while the form was open: nothing is written and the owner is told.
        open_row(open_sale)
        button("Editar").click()
        field("Destino").fill("Mérida")
        with psycopg.connect(dsn) as other, other.cursor() as cur:
            cur.execute("UPDATE operations SET notes = 'cambio en el chat', version = version + 1 WHERE id = %s", (open_sale,))
        button("Guardar cambios").click()
        page.get_by_text("cambió mientras la editabas").wait_for(timeout=15000)
        check(stored(open_sale, "destination")[0] == "Cancún", "a stale form writes nothing and says why")
        button("Cancelar").click()

        # A cancelled sale: Reactivar and not Editar; confirming brings it back.
        open_row(closed_sale)
        button("Reactivar").wait_for(timeout=30000)
        check(button("Editar").count() == 0, "a cancelled sale offers Reactivar and not Editar")
        shot = os.path.join(tempfile.gettempdir(), "panel_edit_check_drawer.png")
        page.screenshot(path=shot)
        print("screenshot of the drawer of a cancelled sale:", shot)
        dialogs.clear()
        button("Reactivar").click()
        check(wait_until(lambda: stored(closed_sale, "status", "closure_reason") == ("active", None)), "reactivating brings it back without its reason", str(stored(closed_sale, "status", "closure_reason")))
        check(len(dialogs) == 1 and "Reactivar la venta de Marisol Vega Ruiz" in dialogs[0], "reactivating asked first", repr(dialogs[-1:]))

        # A sale saved without commission or supplier: marked in Viajes, counted in Comisiones, completed with Editar.
        page.goto(NEXT + "/dashboard/viajes")
        page.get_by_text("Falta proveedor").first.wait_for(timeout=30000)
        check(page.get_by_text("Falta comisión").count() == 1 and page.get_by_text("Falta proveedor").count() == 1, "Viajes marks the sale that has no commission and no supplier, and only that one")
        page.goto(NEXT + "/dashboard/comisiones")
        page.get_by_text("Hay 1 venta sin comisión registrada").wait_for(timeout=30000)
        check(True, "Comisiones says how many sales are missing their commission")
        open_row(gap)
        page.get_by_text("Esta venta se guardó sin la comisión ni el proveedor").wait_for(timeout=30000)
        button("Editar").click()
        field("Proveedor").fill("Mayoreo Sol")
        field("Comisión").fill("2500")
        dialogs.clear()
        button("Guardar cambios").click()
        check(wait_until(lambda: float(stored(gap, "commission")[0] or 0) == 2500 and stored(gap, "supplier_name")[0] == "Mayoreo Sol"), "the owner completes the commission and the supplier with Editar", str(stored(gap, "commission", "supplier_name")))
        check(len(dialogs) == 1 and "Comisión: vacío → 2500" in dialogs[0], "the commission asked for confirmation, showing before and after", repr(dialogs[-1:]))
        page.goto(NEXT + "/dashboard/viajes")
        page.get_by_text("Tulum").first.wait_for(timeout=30000)
        check(page.get_by_text("Falta comisión").count() == 0 and page.get_by_text("Falta proveedor").count() == 0, "the marks are gone once it is complete")

        # A quote: dated by the day it was made, closed as «perdida» with a reason from the list.
        page.goto(NEXT + "/dashboard/viajes")
        page.get_by_text("ago 2026").first.wait_for(timeout=30000)
        check(page.get_by_role("row").filter(has_text="ago 2026").count() >= 1 and page.get_by_text("Valerie Bala Ruiz").count() == 1, "the quote made in August is in the August group")
        group_rows = page.get_by_role("row").all_inner_texts()
        sep = next((i for i, t in enumerate(group_rows) if "ago 2026" in t), None)
        check(sep is not None and any("Valerie" in t for t in group_rows[sep:sep + 2]), "...and not in the month it was typed", str(group_rows[:4]))
        open_row(valerie)
        page.get_by_text("Fecha de la cotización").first.wait_for(timeout=30000)
        check(page.get_by_text("12 ago 2026").count() == 1, "the drawer shows the day the quote was made, with its name and year")
        button("Marcar como perdida").click()
        page.get_by_label("Motivo *").select_option("Compró por su cuenta")
        page.get_by_label("Detalle (opcional)").fill("lo compró en la página oficial")
        dialogs.clear()
        button("Marcar como perdida").click()
        check(wait_until(lambda: stored(valerie, "status", "closure_reason", "closure_detail") == ("lost", "Compró por su cuenta", "lo compró en la página oficial")), "the owner closes the quote as lost with its reason and detail", str(stored(valerie, "status", "closure_reason", "closure_detail")))
        check(len(dialogs) == 1 and "Marcar como perdida la cotización de Valerie Bala Ruiz" in dialogs[0] and "Compró por su cuenta" in dialogs[0], "closing asked for confirmation naming the reason", repr(dialogs[-1:]))
        open_row(valerie)
        button("Reactivar").wait_for(timeout=30000)
        check(button("Editar").count() == 0 and button("Marcar como perdida").count() == 0, "a lost quote offers Reactivar and nothing else")
        button("Cerrar").click()

        # Readability and the Excel export (2026-10-06): the lists are not tiny, the footer of the drawer fits, «Otro mes…» reads, and the export is a real .xlsx.
        shots = tempfile.gettempdir()
        page.goto(NEXT + "/dashboard/viajes")
        page.get_by_role("combobox").first.wait_for(timeout=30000)
        page.get_by_role("combobox").first.click()
        page.get_by_role("option", name="Cotizadas").wait_for(timeout=15000)
        size = page.get_by_role("option", name="Cotizadas").evaluate("e => parseFloat(getComputedStyle(e).fontSize)")
        check(size >= 13, "the status list is drawn at a readable size, not at 62.5 %", f"{size}px")
        page.screenshot(path=os.path.join(shots, "ui_status_list.png"))
        print("screenshot:", os.path.join(shots, "ui_status_list.png"))
        page.keyboard.press("Escape")

        open_row(valerie)
        button("Cerrar").wait_for(timeout=15000)
        box = page.get_by_role("dialog").bounding_box()
        edit_box = button("Editar").bounding_box() if button("Editar").count() else button("Reactivar").bounding_box()
        check(edit_box is not None and box is not None and edit_box["x"] >= box["x"] and edit_box["x"] + edit_box["width"] <= box["x"] + box["width"] + 1, "the buttons of the drawer fit inside it", f"{edit_box} in {box}")
        page.screenshot(path=os.path.join(shots, "ui_drawer.png"))
        print("screenshot:", os.path.join(shots, "ui_drawer.png"))
        button("Cerrar").click()

        page.goto(NEXT + "/dashboard")
        page.get_by_role("group", name="Periodo").wait_for(timeout=30000)
        other_month = page.get_by_label("Otro mes")
        other_month.wait_for(timeout=15000)
        label_color = other_month.evaluate("e => getComputedStyle(e).color")
        check(other_month.inner_text().strip() == "Otro mes…" and label_color != "rgb(255, 255, 255)", "«Otro mes…» is readable on the summary", f"{other_month.inner_text()!r} {label_color}")
        other_month.click()
        page.get_by_role("option").first.click()
        page.wait_for_timeout(500)
        look = page.get_by_label("Otro mes").evaluate("e => { const c = getComputedStyle(e); return [c.backgroundColor, c.color] }")
        check(look[0] in ("rgba(0, 0, 0, 0)", "transparent", "rgb(255, 255, 255)") and look[1] != "rgb(255, 255, 255)", "a chosen month keeps a plain background and dark letters, like the other buttons", str(look))
        page.screenshot(path=os.path.join(shots, "ui_summary.png"))
        print("screenshot:", os.path.join(shots, "ui_summary.png"))

        page.goto(NEXT + "/dashboard/viajes")
        page.get_by_text("Falta proveedor").first.wait_for(timeout=30000) if False else page.get_by_role("button", name="Exportar").wait_for(timeout=30000)
        with page.expect_download(timeout=30000) as download_info:
            page.get_by_role("button", name="Exportar").click()
        download = download_info.value
        target = os.path.join(shots, "viajes_check.xlsx")
        download.save_as(target)
        check(download.suggested_filename.endswith(".xlsx"), "the export is an .xlsx", download.suggested_filename)
        import zipfile
        import re as _re
        with zipfile.ZipFile(target) as book:
            names = book.namelist()
            check("xl/worksheets/sheet1.xml" in names, "the file is a real workbook", str(names[:6]))
            strings = book.read("xl/sharedStrings.xml").decode("utf-8") if "xl/sharedStrings.xml" in names else ""
            sheet = book.read("xl/worksheets/sheet1.xml").decode("utf-8")
        folios = [int(v) for row, v in _re.findall(r'<c r="A(\d+)"[^>]*><v>(\d+)</v>', sheet) if int(row) >= 2]      # the data rows only: row 1 is the header
        check(len(folios) >= 5 and folios == sorted(folios), "the rows come out by folio, from 1 up", str(folios))
        check("Fecha de venta o cotización" in strings and "Valerie Bala Ruiz" in strings and "Compró por su cuenta" in strings, "headers, names and the closure reason come out with their accents")
        check('state="frozen"' in sheet or "<pane" in sheet, "the header row is frozen")
        check(len(_re.findall(r'<c r="G\d+" s="\d+" t="n">', sheet)) + len(_re.findall(r'<c r="G\d+" s="\d+"><v>', sheet)) >= 3, "the departure dates are real dates (numbers with a date format), not text")

        # Staff sees their own trip and no way to change it.
        staff_ctx = browser.new_context(viewport={"width": 1280, "height": 900})
        staff_ctx.add_cookies(session_of(STAFF_EMAIL))
        staff_page = staff_ctx.new_page()
        staff_page.goto(NEXT + "/dashboard/viajes")
        staff_page.get_by_text("Pedro Soto Díaz").first.click(timeout=60000)
        staff_page.get_by_role("button", name="Cerrar", exact=True).wait_for(timeout=30000)
        check(staff_page.get_by_role("button", name="Editar", exact=True).count() == 0 and staff_page.get_by_role("button", name="Reactivar", exact=True).count() == 0
              and staff_page.get_by_role("button", name="Cancelar venta", exact=True).count() == 0 and staff_page.get_by_role("button", name="Marcar como perdida", exact=True).count() == 0,
              "staff sees the drawer of their own sale without Editar, Reactivar or a way to close it")
        raw = staff_page.request.patch(NEXT + f"/api/crm/ventas/{open_sale}", data='{"version": 1, "cambios": {"destination": "Mérida"}}', headers={"Content-Type": "application/json"})
        check(raw.status == 403 and stored(open_sale, "destination")[0] == "Cancún", "and the server refuses a staff member who tries anyway", str(raw.status))
        browser.close()

    print("\nAll checks passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
