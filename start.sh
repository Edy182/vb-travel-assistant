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
# travelinn_cookies.json from CWD (/app) on startup and skips the login
# flow when the cookies are valid.
#
# To refresh cookies: run `python scripts/refresh_travelinn_cookies.py`
# locally, complete the 2FA in the visible browser, the script dumps the
# new base64 string to stdout. Paste it into Railway as TRAVELINN_COOKIES_B64
# and the next deploy will pick it up.

echo "[start.sh] PWD=$(pwd)"
if [ -n "$TRAVELINN_COOKIES_B64" ]; then
    B64_LEN=$(printf '%s' "$TRAVELINN_COOKIES_B64" | wc -c)
    echo "[start.sh] TRAVELINN_COOKIES_B64 is set (length=${B64_LEN} chars)"
    if [ -f /app/travelinn_cookies.json ]; then
        echo "[start.sh] /app/travelinn_cookies.json already exists ($(wc -c < /app/travelinn_cookies.json) bytes) — overwriting from env"
    fi
    # Strip whitespace/newlines from the env value before decoding —
    # Railway's UI sometimes wraps long values across lines on paste.
    CLEANED_B64=$(printf '%s' "$TRAVELINN_COOKIES_B64" | tr -d '[:space:]')
    if printf '%s' "$CLEANED_B64" | base64 -d > /app/travelinn_cookies.json 2>/tmp/b64err; then
        FILE_SIZE=$(wc -c < /app/travelinn_cookies.json)
        if [ "$FILE_SIZE" -gt 100 ]; then
            echo "[start.sh] Cookies file written to /app/travelinn_cookies.json (${FILE_SIZE} bytes)"
        else
            echo "[start.sh] WARN: decoded file is suspiciously small (${FILE_SIZE} bytes); contents:"
            cat /app/travelinn_cookies.json
            rm -f /app/travelinn_cookies.json
        fi
    else
        echo "[start.sh] ERROR: base64 decode failed:"
        cat /tmp/b64err 2>/dev/null
        rm -f /app/travelinn_cookies.json
    fi
else
    echo "[start.sh] TRAVELINN_COOKIES_B64 is NOT set — scraper will need to log in fresh and 2FA will block it"
fi

# Default to 8080 if Railway didn't inject a PORT.
PORT="${PORT:-8080}"
echo "[start.sh] Starting gunicorn on 0.0.0.0:${PORT}"
exec gunicorn app:app --bind "0.0.0.0:${PORT}" --timeout 120
