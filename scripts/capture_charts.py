"""Screenshots of the panel's charts, over DEMO data in a disposable database (never production).

    STAFF_BOT_DEV_DATABASE_URL=postgresql://postgres:<password>@localhost:55433/postgres python scripts/capture_charts.py <folder for the screenshots>

Why it exists: a chart cannot be judged from its code or from three real operations (it would look empty). This seeds a throwaway database `panel_charts_demo` with a
franchise and a year of INVENTED sales (made-up names, amounts and suppliers: nothing of any real client), starts the staff bot's web app (port 5089) and the panel
(port 3189, `next start` over the build in `frontend/.next`: run `npx next build` first) and takes the pictures a person would see. Like `check_panel_edit.py` it refuses to
go on unless the panel says it is talking to the local test franchise.
"""
import atexit
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from datetime import date, timedelta

import psycopg
import requests

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, ROOT)

ADMIN_DSN = os.environ.get("STAFF_BOT_DEV_DATABASE_URL")
DB_NAME = "panel_charts_demo"
FLASK, NEXT = "http://localhost:5089", "http://localhost:3189"
EMAIL, PASSWORD, FRANCHISE = "owner@charts-demo.test", "charts-demo-password", "Demo Charts"

processes = []
temp_dir = tempfile.mkdtemp(prefix="panel_charts_demo_")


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


def wait_for(url, seconds, what):
    deadline = time.time() + seconds
    while time.time() < deadline:
        try:
            urllib.request.urlopen(url, timeout=5)
            return
        except Exception:
            time.sleep(1.0)
    raise SystemExit(f"{what} did not come up at {url}")


# A year of invented sales: (month offset from the first month, client, destination, supplier, price, commission)
DEMO = [
    (0, "Cliente Demo Uno", "Cancún", "Mayoreo Sol", 38000, 3100), (1, "Cliente Demo Dos", "Los Cabos", "Viajes Aurora", 52000, 4400), (1, "Cliente Demo Tres", "Cancún", "Mayoreo Sol", 29000, 2300),
    (2, "Cliente Demo Cuatro", "Punta Cana", "Hoteldo", 61000, 5200), (3, "Cliente Demo Cinco", "Oaxaca", "Travel Inn", 18000, 1500), (3, "Cliente Demo Seis", "Cancún", "Mayoreo Sol", 44000, 3600),
    (4, "Cliente Demo Siete", "Japón", "Viajes Aurora", 98000, 8800), (5, "Cliente Demo Ocho", "Los Cabos", "Mayoreo Sol", 47000, 3900), (5, "Cliente Demo Nueve", "Mérida", "Travel Inn", 21000, 1700),
    (6, "Cliente Demo Diez", "Cancún", "Hoteldo", 56000, 4700), (7, "Cliente Demo Once", "Punta Cana", "Mayoreo Sol", 69000, 5800), (7, "Cliente Demo Doce", "Tulum", "Xiinbal", 33000, 2700),
    (8, "Cliente Demo Trece", "Cancún", "Mayoreo Sol", 41000, 3400), (9, "Cliente Demo Catorce", "Los Cabos", "Viajes Aurora", 58000, 4900), (9, "Cliente Demo Quince", "Oaxaca", "Travel Inn", 19500, 1600),
    (10, "Cliente Demo Dieciséis", "Cancún", "Mayoreo Sol", 63000, 5300), (11, "Cliente Demo Diecisiete", "Japón", "Viajes Aurora", 112000, 9900),
]
# The year before, 30 % smaller and with other names, so the cards have a previous period to be compared with.
DEMO = [(o - 12, c.replace("Demo", "Previo"), d, sup, int(pr * 0.7), int(co * 0.7)) for o, c, d, sup, pr, co in DEMO] + DEMO
FIRST_MONTH = (2025, 11)


def month_of(offset):
    year, month = FIRST_MONTH[0] + (FIRST_MONTH[1] - 1 + offset) // 12, (FIRST_MONTH[1] - 1 + offset) % 12 + 1
    return year, month


def main() -> int:
    if not ADMIN_DSN:
        raise SystemExit("needs STAFF_BOT_DEV_DATABASE_URL (a disposable Postgres)")
    if len(sys.argv) < 2 or sys.argv[1].startswith("--"):
        raise SystemExit("usage: capture_charts.py <folder for the screenshots>")
    out = os.path.abspath(sys.argv[1])
    os.makedirs(out, exist_ok=True)
    if not os.path.isdir(os.path.join(ROOT, "frontend", ".next")):
        raise SystemExit("run `npx next build` in frontend/ first")
    dsn = ADMIN_DSN.rsplit("/", 1)[0] + "/" + DB_NAME
    admin = psycopg.connect(ADMIN_DSN, autocommit=True)
    admin.execute(f"DROP DATABASE IF EXISTS {DB_NAME} WITH (FORCE)")
    admin.execute(f"CREATE DATABASE {DB_NAME}")
    admin.close()
    from staff_bot_v2 import provision
    from staff_bot_v2.dev import prepare_test_database
    from staff_bot_v2.storage import LocalDiskStorage
    from staff_bot_v2.tests.test_convert_quote import quote
    from staff_bot_v2.webhook import create_app
    conn = prepare_test_database(dsn)
    tenant, owner = provision.create_franchise(conn, franchise=FRANCHISE, email=EMAIL, password=PASSWORD, owner="Dueña Demo", whatsapp="+52 55 5500 2222")
    conn.commit()
    if "--admin" in sys.argv:   # the platform administrator's screens (Administración, Monitor): the demo door becomes an administrator
        with conn.cursor() as cur:
            cur.execute("UPDATE tenants SET is_admin = TRUE WHERE id = %s", (tenant,))
            cur.execute("UPDATE vendedores SET es_plataforma = TRUE WHERE tenant_id = %s AND es_dueno", (tenant,))
        conn.commit()
    ops = []
    for offset, client, destination, supplier, price, commission in DEMO:
        op = quote(conn, tenant, owner, client, destination, kind="sale", price=str(price), commission=str(commission), supplier_name=supplier)
        year, month = month_of(offset)
        with conn.cursor() as cur:
            sold = date(year, month, 5)   # day 5: the current month's sale is not in the future
            cur.execute("UPDATE operations SET sale_date = %s, quote_date = %s, departure_date = %s, return_date = %s WHERE id = %s",
                        (sold, date(year, month, 2), sold + timedelta(days=60), sold + timedelta(days=67), op))
        ops.append(op)
        conn.commit()
    # The most recent nine sales still owe money (due dates from overdue to next month) and leave over the next two months, as in a live franchise;
    # the older ones are settled and have already travelled.
    today = date.today()
    recent = ops[-9:]
    for op, due, leaves in zip(recent, (-9, 2, 6, 13, 20, 27, 41, 55, 70), (3, 9, 16, 24, 31, 40, 52, 58, 75)):
        with conn.cursor() as cur:
            cur.execute("UPDATE operations SET payment_due_date = %s, departure_date = %s, return_date = %s WHERE id = %s",
                        (today + timedelta(days=due), today + timedelta(days=leaves), today + timedelta(days=leaves + 7), op))
    # The older sales are paid in full; the recent ones have paid a 30 % deposit.
    with conn.cursor() as cur:
        for n, (op, row) in enumerate(zip(ops, DEMO)):
            paid = row[4] * (0.3 if op in recent else 1)
            cur.execute("INSERT INTO payments (tenant_id, operation_id, amount, currency, date, recorded_by) VALUES (%s, %s, %s, 'MXN', %s, %s)", (tenant, op, paid, today - timedelta(days=5), owner))
    conn.commit()
    for i, status in enumerate(["active", "active", "active", "lost", "lost"]):    # quotes: three open and two lost, for the conversion bar
        quote(conn, tenant, owner, f"Cotizacion Demo {i}", "Cancún", status=status)
    with conn.cursor() as cur:    # two staff members for the team screen: the permission switches show on them (an owner shows «Todo»)
        for name, number, switches in (("Vendedora Demo", "+52 55 5500 3333", (True, False, False)), ("Vendedor Demo Dos", "+52 55 5500 4444", (False, False, False))):
            cur.execute("INSERT INTO vendedores (tenant_id, nombre, whatsapp, can_see_all, can_see_commissions, can_see_sensitive_documents) VALUES (%s, %s, %s, %s, %s, %s)", (tenant, name, number, *switches))
    conn.commit()
    from werkzeug.security import generate_password_hash
    with conn.cursor() as cur:    # a staff member with NO switch turned on and a panel login, to see what the panel shows them (three trips of their own)
        cur.execute("UPDATE vendedores SET email = 'vendedor@charts-demo.test', password_hash = %s WHERE nombre = 'Vendedor Demo Dos' AND tenant_id = %s RETURNING id", (generate_password_hash("staff-demo-password"), tenant))
        (staff_id,) = cur.fetchone()
        cur.execute("UPDATE operations SET vendedor_id = %s WHERE id = ANY(%s)", (staff_id, ops[-3:]))
    conn.commit()
    print(f"seeded: franchise {tenant}, {len(DEMO)} invented sales and 5 quotes")

    from staff_bot_v2 import download_links
    os.environ[download_links.SECRET_ENV] = "c" * 32
    app = create_app(get_conn=lambda: psycopg.connect(dsn), storage=LocalDiskStorage(os.path.join(temp_dir, "bucket")), auth_token="charts-demo", public_base_url="https://charts-demo.example.test",
                     close_connections=True, panel_secret="charts-demo-session-secret")
    threading.Thread(target=lambda: app.run(host="127.0.0.1", port=5089, use_reloader=False), daemon=True).start()
    wait_for(FLASK + "/health", 30, "the staff bot's web app")
    env = dict(os.environ, FLASK_URL="http://localhost:5999", STAFF_BOT_URL=FLASK, PANEL_AUTH="staffbot")
    processes.append(subprocess.Popen("npx next start --port 3189", cwd=os.path.join(ROOT, "frontend"), env=env, shell=True,
                                      stdout=open(os.path.join(temp_dir, "next.log"), "w"), stderr=subprocess.STDOUT))
    wait_for(NEXT + "/login", 90, "the panel")
    login = requests.post(f"{FLASK}/login", json={"email": EMAIL, "password": PASSWORD})
    cookies = [{"name": k, "value": v, "domain": "localhost", "path": "/"} for k, v in login.cookies.get_dict().items()]

    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        for scheme, width in (("light", 1360), ("movil", 390)):   # the panel has no dark mode (nothing sets `.dark`): desktop and phone
            ctx = browser.new_context(viewport={"width": width, "height": 900})
            ctx.add_cookies(cookies)
            if "--claro" in sys.argv:   # the light glass (the preference is kept in the browser)
                ctx.add_init_script("window.localStorage.setItem('voyage.vidrio', 'claro')")
            page = ctx.new_page()
            who = page.request.get(NEXT + "/api/auth/check").json()
            if FRANCHISE not in str(who):
                raise SystemExit(f"the panel is not talking to the local demo franchise: {who}")
            pages = [("/dashboard", "resumen"), ("/dashboard/reportes", "reportes")]
            if "--admin" in sys.argv:   # the internal screens
                pages += [("/dashboard/admin", "admin"), ("/dashboard/monitor", "monitor")]
            if "--todas" in sys.argv:   # every screen of the panel, to review them one by one
                pages += [("/dashboard/viajes", "viajes"), ("/dashboard/clientes", "clientes"), ("/dashboard/comisiones", "comisiones"), ("/dashboard/equipo", "equipo"), ("/dashboard/cuenta", "cuenta")]
            for path, name in pages:
                page.goto(NEXT + path)
                page.wait_for_timeout(500)
                if path == "/dashboard":
                    page.get_by_role("button", name="Este año").click()
                page.wait_for_selector("svg.recharts-surface", timeout=30000) if path == "/dashboard" else page.wait_for_timeout(1500)
                page.wait_for_timeout(1500)   # the animation of the charts
                shot = os.path.join(out, f"{name}_{scheme}.png")
                page.screenshot(path=os.path.join(out, f"{name}_vista_{scheme}.png"), full_page=False)   # what the window shows (the photo behind is fixed: a full-page capture shows it only at the top)
                page.screenshot(path=shot, full_page=True)
                print("screenshot:", shot)
                if path == "/dashboard":   # the period also moves the conversion and the funnel
                    page.get_by_role("button", name="Mes pasado").click()
                    page.wait_for_timeout(1500)
                    page.screenshot(path=os.path.join(out, f"{name}_mespasado_{scheme}.png"), full_page=False)
                    if "--fondo" in sys.argv:   # the photo behind the Resumen: it must stay put while scrolling and change by itself after 30 s
                        page.mouse.wheel(0, 1300)
                        page.wait_for_timeout(800)
                        page.screenshot(path=os.path.join(out, f"{name}_fondo_scroll_{scheme}.png"), full_page=False)
                        for vuelta in (1, 2, 3):   # three changes: every photo of the rotation must have shown up
                            page.wait_for_timeout(32000)
                            page.screenshot(path=os.path.join(out, f"{name}_fondo_despues{vuelta}_{scheme}.png"), full_page=False)
                if path == "/dashboard" and scheme == "movil":   # the phone's menu (the hamburger opens the sidebar as a drawer)
                    page.get_by_role("button", name="Abrir menú de navegación").click()
                    page.wait_for_timeout(900)
                    page.screenshot(path=os.path.join(out, f"{name}_menu_{scheme}.png"), full_page=False)
                    page.get_by_role("button", name="Cerrar menú").click()
                    page.wait_for_timeout(500)
                if path == "/dashboard/viajes":   # the trip drawer floats over everything: it must be glass too
                    page.locator("tr.cursor-pointer").first.click()
                    page.wait_for_timeout(1200)
                    page.screenshot(path=os.path.join(out, f"{name}_cajon_{scheme}.png"), full_page=False)
                if path == "/dashboard/reportes":   # the period filter: the last 3 months
                    page.get_by_role("combobox", name="Periodo").click()
                    page.get_by_role("option", name="Últimos 3 meses").click()
                    page.wait_for_timeout(1500)
                    page.screenshot(path=os.path.join(out, f"{name}_3meses_{scheme}.png"), full_page=True)
            anon = browser.new_context(viewport={"width": width, "height": 900})   # the login: no session, so it shows the photo background too
            login_page = anon.new_page()
            login_page.goto(NEXT + "/login")
            login_page.wait_for_timeout(3000)
            login_page.screenshot(path=os.path.join(out, f"login_{scheme}.png"), full_page=False)
            anon.close()
            ctx.close()
        if "--dias" in sys.argv:    # the photo (and the accent that follows it) of the next days: the clock of the page is moved forward
            for k in range(1, 7):
                ctx = browser.new_context(viewport={"width": 1360, "height": 900})
                ctx.add_cookies(cookies)
                if "--claro" in sys.argv:
                    ctx.add_init_script("window.localStorage.setItem('voyage.vidrio', 'claro')")
                ctx.add_init_script("""(() => { const off = %d * 86400000, D = Date;
                    window.Date = class extends D { constructor(...a) { if (a.length === 0) super(D.now() + off); else super(...a); } static now() { return D.now() + off; } }; })()""" % k)
                page = ctx.new_page()
                page.goto(NEXT + "/dashboard")
                page.wait_for_selector("svg.recharts-surface", timeout=30000)
                page.wait_for_timeout(3500)
                page.screenshot(path=os.path.join(out, f"resumen_dia{k}.png"), full_page=False)
                print("screenshot:", f"resumen_dia{k}")
                ctx.close()
        if "--todas" in sys.argv:    # what a staff member without switches sees (desktop only)
            staff_login = requests.post(f"{FLASK}/login", json={"email": "vendedor@charts-demo.test", "password": "staff-demo-password"})
            staff_cookies = [{"name": k, "value": v, "domain": "localhost", "path": "/"} for k, v in staff_login.cookies.get_dict().items()]
            ctx = browser.new_context(viewport={"width": 1360, "height": 900})
            ctx.add_cookies(staff_cookies)
            page = ctx.new_page()
            for path, name in (("/dashboard/viajes", "staff_viajes"), ("/dashboard/clientes", "staff_clientes")):
                page.goto(NEXT + path)
                page.wait_for_timeout(2500)
                shot = os.path.join(out, f"{name}_light.png")
                page.screenshot(path=shot, full_page=False)
                print("screenshot:", shot)
            ctx.close()
        browser.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
