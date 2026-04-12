"""
Open HotelDO in a visible browser. Log in manually, solve CAPTCHA.
Once you see the dashboard, come back here and press Enter.
Cookies will be saved automatically.
"""
import json, time, sys
from pathlib import Path

try:
    from dotenv import load_dotenv
    PROJECT_ROOT = Path(__file__).resolve().parent.parent
    load_dotenv(PROJECT_ROOT / ".env", override=True)
except ImportError:
    PROJECT_ROOT = Path(__file__).resolve().parent.parent

from playwright.sync_api import sync_playwright

COOKIES_PATH = PROJECT_ROOT / "hoteldo_cookies.json"

with sync_playwright() as p:
    browser = p.chromium.launch(headless=False)
    ctx = browser.new_context(viewport={"width": 1280, "height": 900}, locale="es-MX")
    page = ctx.new_page()

    page.goto("https://ag00098279-hoteldo.e-agencias.com/login/signin", wait_until="domcontentloaded", timeout=30000)
    print("\n" + "=" * 50)
    print("Log in manually in the browser window.")
    print("Solve the CAPTCHA if needed.")
    print("Once you see the DASHBOARD, press Enter here.")
    print("=" * 50)
    input("\nPress Enter when logged in... ")

    cookies = ctx.cookies()
    with open(COOKIES_PATH, "w") as f:
        json.dump(cookies, f, indent=2)
    print(f"\nSaved {len(cookies)} cookies to {COOKIES_PATH}")
    browser.close()
