#!/bin/sh
set -e

# Decode Claude CLI credentials from env var (packed at deploy time).
# Structure inside the tar: .claude/.credentials.json
# Extracted to /root so Claude CLI finds them at /root/.claude/.credentials.json
if [ -n "$CLAUDE_AUTH_TAR_B64" ]; then
    echo "[worker] Decoding Claude auth..."
    mkdir -p /root/.claude
    echo "$CLAUDE_AUTH_TAR_B64" | base64 -d | tar xz -C /root
    echo "[worker] Auth ready at /root/.claude/"
else
    echo "[worker] CLAUDE_AUTH_TAR_B64 not set — Claude CLI will be unauthenticated"
fi

exec uvicorn worker.app:api --host 0.0.0.0 --port "${PORT:-8000}"
