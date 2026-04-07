#!/bin/sh
# Bootstrap script for the Voyage Flask backend.
#
# Why a separate script instead of an inline CMD with $PORT:
# Railway can have a "Custom Start Command" set in its UI from the
# legacy Nixpacks days. That override sometimes wraps $PORT in
# literal single quotes when handed to a Docker container, so the
# shell never expands it and gunicorn sees the string '$PORT'.
# Reading PORT from env inside this script avoids that path entirely.

# Default to 8080 if Railway didn't inject a PORT.
PORT="${PORT:-8080}"
echo "[start.sh] Starting gunicorn on 0.0.0.0:${PORT}"
exec gunicorn app:app --bind "0.0.0.0:${PORT}" --timeout 120
