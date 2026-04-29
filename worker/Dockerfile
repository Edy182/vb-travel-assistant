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
 && curl -fsSL https://cli.github.com/packages/githubcli-archive-keyring.gpg \
      | dd of=/usr/share/keyrings/githubcli-archive-keyring.gpg \
 && echo "deb [arch=$(dpkg --print-architecture) signed-by=/usr/share/keyrings/githubcli-archive-keyring.gpg] https://cli.github.com/packages stable main" \
      > /etc/apt/sources.list.d/github-cli.list \
 && apt-get update && apt-get install -y --no-install-recommends gh \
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

WORKDIR /app

# Non-root user — Claude CLI refuses bypassPermissions when running as root.
RUN useradd -m -u 1001 -s /bin/sh voyage \
 && chown -R voyage:voyage /app

ENV WORKER_CWD=/app/voyage
ENV CLAUDE_HOME=/home/voyage/.claude
ENV WORKER_STATE_DIR=/app/state
ENV HOME=/home/voyage

RUN mkdir -p /app/state && chmod +x /app/worker/entrypoint.sh

USER voyage
EXPOSE 8000
