"""
Refresh HotelDO session cookies for automated access.

WHY THIS EXISTS
---------------
HotelDO (e-agencias.com) uses reCAPTCHA on login. The automated
Browser-use agent can't solve image CAPTCHAs. Workaround: log in
ONCE locally with a visible browser, solve the CAPTCHA yourself,
save the session cookies, and replay them on automated runs.

USAGE
-----
1. Run this script:
       venv/Scripts/python.exe scripts/refresh_hoteldo_cookies.py

2. A Chrome window opens with the HotelDO login page.
   Enter your credentials and solve the CAPTCHA manually.

3. Once you're logged in and see the dashboard, press Enter in the
   terminal. The script saves cookies to hoteldo_cookies.json and
   prints a base64 blob for Railway.

4. Copy the base64 blob to Railway env var HOTELDO_COOKIES_B64.

REPEAT
------
Cookies typically last days to weeks. Re-run when automated
searches start failing with login errors.
"""

import base64
import json
import os
import sys
import time
from pathlib import Path

try:
    from dotenv import load_dotenv
    PROJECT_ROOT = Path(__file__).resolve().parent.parent
    load_dotenv(PROJECT_ROOT / ".env", override=True)
except ImportError:
    PROJECT_ROOT = Path(__file__).resolve().parent.parent

try:
    from playwright.sync_api import sync_playwright
except ImportError:
    print("ERROR: playwright not installed. Run: pip install playwright && playwright install chromium")
    sys.exit(1)


HOTELDO_URL = "https://ag00098279-hoteldo.e-agencias.com/login/signin"
COOKIES_PATH = PROJECT_ROOT / "hoteldo_cookies.json"


def main():
    user = os.getenv("HOTELDO_USER", "").strip()
    password = os.getenv("HOTELDO_PASS", "").strip()

    if not user or not password:
        print("ERROR: HOTELDO_USER and HOTELDO_PASS not set.")
        print("       Make sure your .env has them.")
        sys.exit(1)

    print(f"[refresh] Launching Chrome (visible) to log into HotelDO")
    print(f"[refresh] URL: {HOTELDO_URL}")
    print(f"[refresh] User: {user}")
    print()

    with sync_playwright() as p:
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
            print("[refresh] Loading HotelDO login page...")
            page.goto(HOTELDO_URL, wait_until="networkidle", timeout=30_000)
            time.sleep(2)

            # Pre-fill email if there's a visible input
            try:
                email_input = page.query_selector('input[type="email"], input[name="email"], input[name="username"], #email, #username')
                if email_input and email_input.is_visible():
                    email_input.fill(user)
                    print(f"[refresh] Pre-filled email: {user}")
                    time.sleep(0.5)
            except Exception:
                pass

            # Pre-fill password
            try:
                pass_input = page.query_selector('input[type="password"], input[name="password"], #password')
                if pass_input and pass_input.is_visible():
                    pass_input.fill(password)
                    print("[refresh] Pre-filled password")
                    time.sleep(0.5)
            except Exception:
                pass

            print()
            print("=" * 60)
            print("SOLVE THE CAPTCHA IN THE BROWSER WINDOW")
            print("Then click 'Iniciar sesión' / 'Login'")
            print("Once you see the dashboard, come back here")
            print("and press Enter.")
            print("=" * 60)
            input("[refresh] Press Enter after you're logged in...")

            # Verify we're actually logged in (not still on login page)
            current_url = page.url
            print(f"[refresh] Current URL: {current_url}")
            if "login" in current_url.lower() or "signin" in current_url.lower():
                print("[refresh] WARNING: URL still contains 'login' — you might not be logged in yet.")
                input("[refresh] If you're sure you're logged in, press Enter again...")

            # Save cookies
            cookies = context.cookies()
            with open(COOKIES_PATH, "w") as f:
                json.dump(cookies, f, indent=2)
            print(f"[refresh] Saved {len(cookies)} cookies to {COOKIES_PATH}")

            # Generate base64 for Railway
            cookie_bytes = json.dumps(cookies).encode("utf-8")
            b64 = base64.b64encode(cookie_bytes).decode("ascii")
            print()
            print("=" * 60)
            print("BASE64 FOR RAILWAY (copy this to HOTELDO_COOKIES_B64):")
            print("=" * 60)
            print(b64)
            print()
            print(f"Length: {len(b64)} chars")

            # Also copy to clipboard if possible
            try:
                import subprocess
                subprocess.run(["clip"], input=b64.encode(), check=True)
                print("[refresh] Copied to clipboard!")
            except Exception:
                print("[refresh] Could not copy to clipboard — copy manually from above.")

        except Exception as e:
            import traceback
            print(f"[refresh] Error: {e}")
            traceback.print_exc()
        finally:
            if sys.stdin.isatty():
                input("[refresh] Press Enter to close the browser...")
            browser.close()


if __name__ == "__main__":
    main()
