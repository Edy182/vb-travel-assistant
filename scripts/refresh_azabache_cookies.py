"""
Refresh Azabache session cookies. Solve the reCAPTCHA once manually,
cookies get saved for automated runs.

Usage:
    venv/Scripts/python.exe scripts/refresh_azabache_cookies.py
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

from playwright.sync_api import sync_playwright

AZABACHE_URL = "https://portal.azabache.travel/login"
COOKIES_PATH = PROJECT_ROOT / "azabache_cookies.json"


def main():
    user = os.getenv("AZABACHE_USER", "").strip()
    password = os.getenv("AZABACHE_PASS", "").strip()

    if not user or not password:
        print("ERROR: AZABACHE_USER/AZABACHE_PASS not set in .env")
        sys.exit(1)

    print(f"[refresh] URL: {AZABACHE_URL}")
    print(f"[refresh] User: {user}")
    print()

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=False)
        context = browser.new_context(
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
            viewport={"width": 1280, "height": 900},
        )
        page = context.new_page()

        try:
            page.goto(AZABACHE_URL, wait_until="networkidle", timeout=30000)
            time.sleep(2)

            # Pre-fill credentials
            try:
                text_input = page.query_selector('input[type="text"]')
                if text_input:
                    text_input.click()
                    page.keyboard.type(user, delay=30)
                pass_input = page.query_selector('input[type="password"]')
                if pass_input:
                    pass_input.click()
                    page.keyboard.type(password, delay=30)
                print("[refresh] Pre-filled credentials")
            except Exception:
                pass

            print()
            print("=" * 60)
            print("SOLVE THE CAPTCHA AND CLICK 'INICIAR SESION'")
            print("Once you see the dashboard, come back here")
            print("and press Enter.")
            print("=" * 60)
            input("[refresh] Press Enter after you're logged in...")

            print(f"[refresh] URL: {page.url}")

            # Save localStorage (Azabache uses JWT tokens, not cookies)
            storage = page.evaluate("""() => {
                const data = {};
                for (let i = 0; i < localStorage.length; i++) {
                    const key = localStorage.key(i);
                    data[key] = localStorage.getItem(key);
                }
                return data;
            }""")
            with open(COOKIES_PATH, "w") as f:
                json.dump(storage, f, indent=2)
            print(f"[refresh] Saved {len(storage)} localStorage entries to {COOKIES_PATH}")
            for k in storage:
                print(f"  {k}: {str(storage[k])[:50]}...")

            b64 = base64.b64encode(json.dumps(storage).encode()).decode("ascii")
            print()
            print("=" * 60)
            print("BASE64 FOR RAILWAY (copy to AZABACHE_COOKIES_B64):")
            print("=" * 60)
            print(b64)
            print(f"\nLength: {len(b64)} chars")

            try:
                import subprocess
                subprocess.run(["clip"], input=b64.encode(), check=True)
                print("[refresh] Copied to clipboard!")
            except Exception:
                print("[refresh] Copy manually from above.")

        except Exception as e:
            import traceback
            print(f"[refresh] Error: {e}")
            traceback.print_exc()
        finally:
            if sys.stdin.isatty():
                input("[refresh] Press Enter to close browser...")
            browser.close()


if __name__ == "__main__":
    main()
