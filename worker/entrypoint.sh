#!/bin/sh
set -e

# 1. Decode Claude CLI credentials
if [ -n "$CLAUDE_AUTH_TAR_B64" ]; then
    echo "[worker] Decoding Claude auth..."
    mkdir -p "$HOME/.claude"
    echo "$CLAUDE_AUTH_TAR_B64" | base64 -d | tar xz -C "$HOME"
    echo "[worker] Auth ready at $HOME/.claude/"
else
    echo "[worker] WARNING: CLAUDE_AUTH_TAR_B64 not set — Claude CLI will be unauthenticated"
fi

# 2. Clone or pull the voyage repo (needed for code tasks)
if [ ! -d "/app/voyage/.git" ]; then
    if [ -n "$GITHUB_TOKEN" ]; then
        echo "[worker] Cloning voyage repo..."
        git clone --depth 50 \
            "https://x-access-token:${GITHUB_TOKEN}@github.com/Edy182/vb-travel-assistant.git" \
            /app/voyage
        echo "[worker] Repo cloned."
    else
        echo "[worker] WARNING: GITHUB_TOKEN not set — creating empty /app/voyage dir. Code tasks will fail."
        mkdir -p /app/voyage
    fi
else
    echo "[worker] Pulling latest voyage..."
    git -C /app/voyage pull --ff-only origin master 2>/dev/null || true
fi

exec uvicorn worker.app:api --host 0.0.0.0 --port "${PORT:-8000}"
