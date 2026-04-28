# Voyage Claude Worker — Tier 3 automation
# Runs FastAPI + Slack Bolt on Railway, spawns Claude Code CLI for each task.

FROM python:3.12-slim

# ──────────────────────────────────────────────────────────────────────
#  System deps + Node.js (for the Claude Code CLI installed via npm)
# ──────────────────────────────────────────────────────────────────────
RUN apt-get update && apt-get install -y --no-install-recommends \
    curl \
    git \
    ca-certificates \
    gnupg \
 && curl -fsSL https://deb.nodesource.com/setup_20.x | bash - \
 && apt-get install -y --no-install-recommends nodejs \
 && npm install -g @anthropic-ai/claude-code \
 && apt-get clean \
 && rm -rf /var/lib/apt/lists/*

# ──────────────────────────────────────────────────────────────────────
#  Python deps
# ──────────────────────────────────────────────────────────────────────
WORKDIR /app/worker
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# ──────────────────────────────────────────────────────────────────────
#  Worker source
# ──────────────────────────────────────────────────────────────────────
COPY . .

# ──────────────────────────────────────────────────────────────────────
#  Voyage repo clone — the worker needs the codebase to act on.
# Worker pulls latest from origin/master on each task to stay current.
# ──────────────────────────────────────────────────────────────────────
WORKDIR /app
RUN git clone --depth 50 https://github.com/Edy182/vb-travel-assistant.git voyage \
 || echo "(repo clone deferred to runtime — set GITHUB_TOKEN if private)"

ENV WORKER_CWD=/app/voyage
ENV CLAUDE_HOME=/root/.claude
ENV WORKER_STATE_DIR=/app/state

# State dir for daily-spend file. /app/state should be a Railway volume
# so the budget persists across restarts.
RUN mkdir -p /app/state

# Final WORKDIR is /app (parent of worker/) so `import worker.app` resolves.
# The startCommand in railway.toml expects to run from /app.
WORKDIR /app
EXPOSE 8000

CMD ["uvicorn", "worker.app:api", "--host", "0.0.0.0", "--port", "8000"]
