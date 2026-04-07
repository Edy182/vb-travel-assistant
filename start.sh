#!/bin/sh
# Bootstrap script for the Voyage Flask backend.
#
# Why a separate script instead of an inline CMD with $PORT:
# Railway can have a "Custom Start Command" set in its UI from the
# legacy Nixpacks days. That override sometimes wraps $PORT in
# literal single quotes when handed to a Docker container, so the
# shell never expands it and gunicorn sees the string '$PORT'.
# Reading PORT from env inside this script avoids that path entirely.

# ─── Restore TravelInn cookies from env var ───────────────────────────────
# TravelInn requires a 2FA email code on first login from a new IP. There's
# no human at the Railway container to type the code, so we ship a fresh
# cookies file every time the session expires by base64-encoding it into
# this env var. The scraper (browser_agent.py) auto-loads
# /app/travelinn_cookies.json on startup and skips the login flow when the
# cookies are valid.
#
# To refresh cookies: run `python scripts/refresh_travelinn_cookies.py`
# locally, complete the 2FA in the visible browser, the script dumps the
# new base64 string to stdout. Paste it into Railway as TRAVELINN_COOKIES_B64
# and the next deploy will pick it up.
if [ -n "$TRAVELINN_COOKIES_B64" ] && [ ! -f /app/travelinn_cookies.json ]; then
    echo "[start.sh] Decoding TRAVELINN_COOKIES_B64 to /app/travelinn_cookies.json"
    if echo "$TRAVELINN_COOKIES_B64" | base64 -d > /app/travelinn_cookies.json 2>/dev/null; then
        echo "[start.sh] Cookies file written ($(wc -c < /app/travelinn_cookies.json) bytes)"
    else
        echo "[start.sh] WARN: failed to decode TRAVELINN_COOKIES_B64; deleting file"
        rm -f /app/travelinn_cookies.json
    fi
fi

# Default to 8080 if Railway didn't inject a PORT.
PORT="${PORT:-8080}"
echo "[start.sh] Starting gunicorn on 0.0.0.0:${PORT}"
exec gunicorn app:app --bind "0.0.0.0:${PORT}" --timeout 120
