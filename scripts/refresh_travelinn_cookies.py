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
       PowerShell:
           $env:TRAVELINN_USER = "your_login"
           $env:TRAVELINN_PASS = "your_password"
       Bash:
           export TRAVELINN_USER=your_login
           export TRAVELINN_PASS=your_password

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

NOTE
----
The login flow below is copied verbatim from browser_agent.py
(search_travelinn) so the behavior matches what the production scraper
does. Don't edit one without editing the other.
"""

import base64
import json
import os
import sys
import time
from pathlib import Path

# Auto-load credentials from .env in the project root so the user
# doesn't have to set env vars manually for every run.
# override=True so .env always wins, even if the user already has
# stale TRAVELINN_USER/TRAVELINN_PASS set in their shell from an
# earlier session (e.g. leftover example placeholders).
try:
    from dotenv import load_dotenv
    PROJECT_ROOT = Path(__file__).resolve().parent.parent
    load_dotenv(PROJECT_ROOT / ".env", override=True)
except ImportError:
    pass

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

    # Defensive check — refuse to proceed if the user accidentally left
    # the literal example placeholders from the docstring.
    if user in ("your_login", "your_username", "") or password in ("your_password", ""):
        print("ERROR: TRAVELINN_USER and TRAVELINN_PASS look like example placeholders, not real credentials.")
        print()
        print("Either:")
        print("  1. Make sure your .env file in the project root has REAL TravelInn credentials:")
        print("       TRAVELINN_USER=<your real login>")
        print("       TRAVELINN_PASS=<your real password>")
        print("     This script auto-loads .env via python-dotenv.")
        print()
        print("  2. Or set them in your shell BEFORE running the script:")
        print("       PowerShell: $env:TRAVELINN_USER = '<real login>'")
        print("                   $env:TRAVELINN_PASS = '<real password>'")
        print("       Bash:       export TRAVELINN_USER=<real login>")
        print("                   export TRAVELINN_PASS=<real password>")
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
            # Step 1 — load with networkidle so the SPA's login form actually renders.
            print("[refresh] Loading TravelInn...")
            page.goto(TRAVELINN_URL, wait_until="networkidle", timeout=30_000)
            time.sleep(1)

            # Step 2 — dismiss any promotional popup that blocks the form.
            for selector in [
                '.close',
                'a:has-text("no me intersa")',
                'a:has-text("no me interesa")',
                'button:has-text("Cerrar")',
                'button:has-text("OK")',
                'button:has-text("Aceptar")',
                '[aria-label="Close"]',
                'button:has-text("×")',
                '.modal-close',
                '[data-dismiss="modal"]',
            ]:
                try:
                    btn = page.query_selector(selector)
                    if btn and btn.is_visible():
                        btn.click()
                        time.sleep(0.5)
                        print(f"[refresh] Dismissed popup with: {selector}")
                        break
                except Exception:
                    pass

            # Step 3 — force-remove any leftover modal backdrops via JS.
            page.evaluate("""() => {
                document.querySelectorAll('.modal-backdrop, .modal.show').forEach(el => el.remove());
                document.body.classList.remove('modal-open');
                document.body.style.overflow = 'auto';
            }""")
            time.sleep(0.5)

            # Step 4 — find and fill the login form. PriceAgencies (TravelInn)
            # actually labels its field "Usuario" so we need to also try the
            # Spanish 'usuario' name attribute, not just the English ones
            # browser_agent.py was using.
            login_form = page.query_selector(
                'input[type="email"], input[name="email"], input[name="username"], '
                'input[name="usuario"], input[id="email"], input[id="usuario"], '
                'input[placeholder*="suario"]'
            )
            if not login_form:
                print("[refresh] Could NOT find the login form on the page.")
                print("[refresh] You may already be logged in (cookies still valid),")
                print("[refresh] or TravelInn changed their HTML. Check the browser window.")
            else:
                print("[refresh] Filling login form...")
                login_form.fill(user)
                time.sleep(0.5)

                pass_field = page.query_selector('input[type="password"]')
                if pass_field:
                    pass_field.fill(password)
                    time.sleep(0.5)

                login_btn = page.query_selector('button[type="submit"], input[type="submit"]')
                if login_btn:
                    login_btn.click()
                    print("[refresh] Login button clicked. Waiting for response...")
                    try:
                        page.wait_for_load_state("networkidle", timeout=15_000)
                    except Exception:
                        pass
                    time.sleep(2)

            # Step 5 — check for the verification screen.
            verify_input = page.query_selector(
                'input[name*="code"], input[name*="verif"], input[name*="otp"], '
                'input[placeholder*="código"], input[placeholder*="code"]'
            )
            page_text = page.content().lower()
            needs_verification = (
                verify_input is not None
                or "verif" in page_text
                or "código" in page_text
                or "codigo" in page_text
            )

            print()
            if needs_verification:
                print("=" * 70)
                print("[refresh] 2FA REQUIRED")
                print("[refresh] CHECK YOUR EMAIL for the TravelInn verification code")
                print("[refresh] and type it into the BROWSER WINDOW that just opened.")
                print("[refresh] Waiting up to 5 minutes for you to finish the 2FA flow...")
                print("=" * 70)
            else:
                print("[refresh] No 2FA prompt detected.")
                print("[refresh] You may already be logged in, or the form layout changed.")
                print("[refresh] If the visible browser is on the dashboard, just press Enter")
                print("[refresh] when prompted at the end. Otherwise complete login manually.")
            print()

            # Step 6 — wait for the dashboard / search form to appear.
            try:
                # Try the URL change first (the most common success signal).
                page.wait_for_url("**/inicio*", timeout=300_000)
                print("[refresh] URL navigated past login.")
            except Exception:
                # Fall back to waiting for the search form to render.
                try:
                    page.wait_for_selector(
                        'input[placeholder*="Ciudad"], input[placeholder*="destino"]',
                        timeout=300_000,
                    )
                    print("[refresh] Search form detected — login looks complete.")
                except Exception:
                    print("[refresh] Did NOT detect login completion.")
                    print("[refresh] Saving whatever cookies are present anyway.")

            time.sleep(2)

            # Step 7 — dump cookies.
            cookies = context.cookies()
            COOKIES_PATH.write_text(json.dumps(cookies, indent=2))
            print()
            print(f"[refresh] Saved {len(cookies)} cookies to {COOKIES_PATH}")

            # Step 8 — encode and print to stdout.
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
            # Skip the interactive prompt when stdin isn't a TTY (e.g.
            # when this script is run from another tool that captures
            # output). When run by a human directly in a terminal, it
            # still waits so they can verify the browser session before
            # it closes.
            if sys.stdin.isatty():
                print()
                try:
                    input("[refresh] Press Enter to close the browser...")
                except (EOFError, KeyboardInterrupt):
                    pass
            browser.close()


if __name__ == "__main__":
    main()
