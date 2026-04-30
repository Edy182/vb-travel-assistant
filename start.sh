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

    # Use Python (already in the image) instead of shell `base64 -d`
    # because Python's b64decode with validate=False silently ignores
    # any non-alphabet characters (BOM, terminal CR, copy-paste cruft).
    # Also strips all whitespace before decoding for safety.
    if python3 - <<'PYTHON_EOF'
import os, sys, base64
raw = os.environ.get("TRAVELINN_COOKIES_B64", "")
print(f"[start.sh:py] env var raw length = {len(raw)}", file=sys.stderr)
print(f"[start.sh:py] first 20 chars: {raw[:20]!r}", file=sys.stderr)
print(f"[start.sh:py] last 20 chars:  {raw[-20:]!r}", file=sys.stderr)
# Strip ALL whitespace (newlines, CR, spaces, tabs).
cleaned = "".join(raw.split())
print(f"[start.sh:py] cleaned length  = {len(cleaned)}", file=sys.stderr)
# validate=False makes b64decode tolerant of non-alphabet bytes.
try:
    data = base64.b64decode(cleaned, validate=False)
except Exception as e:
    print(f"[start.sh:py] decode error: {e}", file=sys.stderr)
    sys.exit(1)
print(f"[start.sh:py] decoded {len(data)} bytes", file=sys.stderr)
if len(data) < 100:
    print(f"[start.sh:py] ERROR: decoded blob too small, refusing to write", file=sys.stderr)
    sys.exit(2)
# Sanity-check that the decoded blob looks like a JSON array (cookies).
if not data.lstrip().startswith(b"["):
    print(f"[start.sh:py] WARN: decoded blob doesn't start with [, first 60 bytes: {data[:60]!r}", file=sys.stderr)
with open("/app/travelinn_cookies.json", "wb") as f:
    f.write(data)
print(f"[start.sh:py] wrote /app/travelinn_cookies.json", file=sys.stderr)
PYTHON_EOF
    then
        echo "[start.sh] Cookies file written ($(wc -c < /app/travelinn_cookies.json) bytes)"
    else
        echo "[start.sh] ERROR: cookies decode failed (see [start.sh:py] lines above)"
        rm -f /app/travelinn_cookies.json
    fi
else
    echo "[start.sh] TRAVELINN_COOKIES_B64 is NOT set — scraper will need to log in fresh and 2FA will block it"
fi

# ─── Restore other provider cookies from env vars ───────────────────────
# Same pattern as TravelInn but for Azabache, HotelDO, and Xiinbal.
for PAIR in "AZABACHE_COOKIES_B64:azabache_cookies.json" \
            "HOTELDO_COOKIES_B64:hoteldo_cookies.json" \
            "XIINBAL_COOKIES_B64:xiinbal_cookies.json"; do
    ENV_NAME="${PAIR%%:*}"
    FILE_NAME="${PAIR#*:}"
    ENV_VAL=$(eval echo "\$$ENV_NAME")
    if [ -n "$ENV_VAL" ]; then
        python3 -c "
import os, sys, base64
raw = os.environ.get('$ENV_NAME', '')
cleaned = ''.join(raw.split())
try:
    data = base64.b64decode(cleaned, validate=False)
except Exception as e:
    print(f'[start.sh] $ENV_NAME decode error: {e}', file=sys.stderr)
    sys.exit(1)
with open('/app/$FILE_NAME', 'wb') as f:
    f.write(data)
print(f'[start.sh] Wrote /app/$FILE_NAME ({len(data)} bytes)')
" 2>&1
    else
        echo "[start.sh] $ENV_NAME not set — provider will try credential login"
    fi
done

# ─── Sibling-service mode (cron) ─────────────────────────────────────────
# When this image is reused by another Railway service for a one-shot job
# (e.g. the `nightly-judge` cron service), set CRON_CMD to the command to
# run. start.sh execs it and exits instead of starting gunicorn. The
# cookie-restore steps above still run; they're idempotent and harmless
# when the env vars aren't set.
if [ -n "$CRON_CMD" ]; then
    echo "[start.sh] CRON_CMD set, executing: $CRON_CMD"
    exec sh -c "$CRON_CMD"
fi

# Default to 8080 if Railway didn't inject a PORT.
PORT="${PORT:-8080}"
echo "[start.sh] Starting gunicorn on 0.0.0.0:${PORT}"
WORKERS="${GUNICORN_WORKERS:-3}"
exec gunicorn app:app --bind "0.0.0.0:${PORT}" --timeout 300 --workers "$WORKERS"
