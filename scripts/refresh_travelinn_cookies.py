"""
Refresh TravelInn session cookies for the Railway deployment.

WHY THIS EXISTS
---------------
TravelInn (priceagencies.com.mx) requires a 2FA email verification code
on first login from a new IP address. The Railway container runs Chromium
headlessly, so there's no human to type the code into the browser. The
scraper falls through, the search times out, and we get zero results.

Workaround: log in ONCE locally with a visible browser, type the email
code yourself, save the resulting session cookies, and ship them to
Railway as a base64-encoded environment variable. start.sh decodes the
env var into travelinn_cookies.json on container boot, and the scraper
loads them automatically — skipping the login flow entirely.

USAGE
-----
1. Make sure playwright is installed locally:
       pip install playwright
       playwright install chromium

2. Set credentials in your shell (or in a local .env file):
       export TRAVELINN_USER=your_login
       export TRAVELINN_PASS=your_password
   On Windows PowerShell:
       $env:TRAVELINN_USER = "your_login"
       $env:TRAVELINN_PASS = "your_password"

3. Run this script:
       python scripts/refresh_travelinn_cookies.py

4. A Chrome window opens. The script logs in. When TravelInn asks for
   the verification code, check your email and type it in the visible
   browser yourself. The script waits up to 5 minutes for you.

5. Once you're past the verification screen, the script saves the new
   cookies to travelinn_cookies.json AND prints a base64 blob to stdout.

6. Copy the base64 blob, go to Railway → web service → Variables, and
   paste it into TRAVELINN_COOKIES_B64. Save — Railway redeploys.

7. Done. The Railway container now has fresh cookies and the scraper
   skips the 2FA flow on the next quote.

REPEAT
------
TravelInn cookies typically last 1-7 days. When the scraper logs start
showing 2FA timeouts again, re-run this script and re-paste.
"""

import base64
import json
import os
import sys
from pathlib import Path

try:
    from playwright.sync_api import sync_playwright
except ImportError:
    print("ERROR: playwright is not installed locally.")
    print("       Run: pip install playwright && playwright install chromium")
    sys.exit(1)


TRAVELINN_URL = "https://res.priceagencies.com.mx/inicio"
COOKIES_PATH = Path(__file__).resolve().parent.parent / "travelinn_cookies.json"


def main():
    user = os.getenv("TRAVELINN_USER", "").strip()
    password = os.getenv("TRAVELINN_PASS", "").strip()
    if not user or not password:
        print("ERROR: TRAVELINN_USER and TRAVELINN_PASS must be set in your environment.")
        print("       export TRAVELINN_USER=your_login")
        print("       export TRAVELINN_PASS=your_password")
        sys.exit(1)

    print(f"[refresh] Launching Chrome (visible) to log into {TRAVELINN_URL}")
    print(f"[refresh] User: {user}")
    print()

    with sync_playwright() as p:
        # headless=False so YOU can interact with it for the 2FA step.
        browser = p.chromium.launch(headless=False)
        context = browser.new_context(
            user_agent=(
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/120.0.0.0 Safari/537.36"
            ),
            viewport={"width": 1280, "height": 900},
            locale="es-MX",
        )
        page = context.new_page()

        try:
            page.goto(TRAVELINN_URL, wait_until="domcontentloaded", timeout=30_000)

            # The login form may appear automatically; if not the user can
            # click around manually before we wait.
            try:
                page.wait_for_selector('input[name="usuario"], input[type="email"], input[name="email"]', timeout=10_000)
                # Try common selectors for the username field.
                for selector in [
                    'input[name="usuario"]',
                    'input[type="email"]',
                    'input[name="email"]',
                ]:
                    try:
                        page.fill(selector, user, timeout=2_000)
                        break
                    except Exception:
                        continue
                for selector in [
                    'input[name="contrasena"]',
                    'input[name="password"]',
                    'input[type="password"]',
                ]:
                    try:
                        page.fill(selector, password, timeout=2_000)
                        break
                    except Exception:
                        continue
                # Submit
                for selector in [
                    'button[type="submit"]',
                    'input[type="submit"]',
                    'button:has-text("Ingresar")',
                    'button:has-text("Iniciar")',
                ]:
                    try:
                        page.click(selector, timeout=2_000)
                        break
                    except Exception:
                        continue
                print("[refresh] Login form submitted.")
            except Exception as e:
                print(f"[refresh] Could not auto-fill login form ({e})")
                print("[refresh] Please complete the login manually in the visible browser.")

            print()
            print("=" * 70)
            print("[refresh] CHECK YOUR EMAIL for the TravelInn verification code")
            print("[refresh] and type it into the BROWSER WINDOW that just opened.")
            print("[refresh] Waiting up to 5 minutes for you to finish the 2FA flow...")
            print("=" * 70)
            print()

            # Wait for any URL change away from the login page, or for a
            # known post-login element to appear. We give the user up to
            # 5 minutes to type the code.
            try:
                page.wait_for_url("**/inicio*", timeout=300_000)
            except Exception:
                # Even if the URL didn't change, the user may have navigated
                # to a different page. Don't fail — just continue and dump
                # whatever cookies are present.
                print("[refresh] URL didn't change to /inicio. Saving cookies anyway.")

            # Give the page a moment to settle.
            page.wait_for_timeout(2_000)

            cookies = context.cookies()
            COOKIES_PATH.write_text(json.dumps(cookies, indent=2))
            print()
            print(f"[refresh] Saved {len(cookies)} cookies to {COOKIES_PATH}")

            # Encode for Railway and print to stdout.
            raw = COOKIES_PATH.read_bytes()
            b64 = base64.b64encode(raw).decode("ascii")
            print()
            print("=" * 70)
            print("TRAVELINN_COOKIES_B64 (paste this into Railway as an env var):")
            print("=" * 70)
            print(b64)
            print("=" * 70)
            print()
            print("Next steps:")
            print("  1. Copy the base64 string above")
            print("  2. Railway -> web service -> Variables tab")
            print("  3. Add or update TRAVELINN_COOKIES_B64 with the value")
            print("  4. Save (Railway redeploys automatically)")
            print("  5. Send a WhatsApp test message and watch the logs:")
            print("     Auto-searching suppliers ...")
            print("     [TravelInn] Loaded saved cookies")
            print("     [TravelInn] Done: N results")
        finally:
            print()
            input("[refresh] Press Enter to close the browser...")
            browser.close()


if __name__ == "__main__":
    main()
