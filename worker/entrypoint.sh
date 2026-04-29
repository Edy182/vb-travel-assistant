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

# 2. Configure git identity + gh auth (needed to push branches and open PRs)
git config --global user.email "voyage-worker@railway.app"
git config --global user.name "Voyage Worker"
if [ -n "$GITHUB_TOKEN" ]; then
    echo "$GITHUB_TOKEN" | gh auth login --with-token 2>/dev/null || true
fi

# 3. Clone or pull the voyage repo (needed for code tasks)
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
    if [ -n "$GITHUB_TOKEN" ]; then
        git -C /app/voyage remote set-url origin \
            "https://x-access-token:${GITHUB_TOKEN}@github.com/Edy182/vb-travel-assistant.git"
    fi
    git -C /app/voyage pull --ff-only origin master 2>/dev/null || true
fi

exec uvicorn worker.app:api --host 0.0.0.0 --port "${PORT:-8000}"
