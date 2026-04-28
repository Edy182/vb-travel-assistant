"""Safety rails for the Tier 3 worker.

Three layers:
  1. Allowlist of who can issue commands (only specific Slack user IDs).
  2. Daily cost cap on API-fallback spend (kill switch above $X).
  3. Pattern denylist for dangerous shell/tool actions invoked by Claude.
     Enforced via a PreToolUse hook the worker injects when spawning
     Claude Code (see hooks/pre_tool_use.py).
"""
from __future__ import annotations

import os
import re
import time
from datetime import date
from pathlib import Path

# ──────────────────────────────────────────────────────────────────────
#  USER ALLOWLIST
# ──────────────────────────────────────────────────────────────────────
# Slack user IDs allowed to issue commands. Empty = anyone in the channel
# (DEV ONLY — ALWAYS set this in prod). Get the user id with
# `@<user>` mentions in Slack: the API returns it as "U0123ABC".
ALLOWED_USERS = set(
    u.strip() for u in os.getenv("SLACK_ALLOWED_USERS", "").split(",") if u.strip()
)


def is_user_allowed(slack_user_id: str) -> bool:
    if not ALLOWED_USERS:
        return True  # dev mode — anyone in the channel
    return slack_user_id in ALLOWED_USERS


# ──────────────────────────────────────────────────────────────────────
#  DAILY API BUDGET
# ──────────────────────────────────────────────────────────────────────
# Persisted to disk so a worker restart doesn't reset the day's spend.
_BUDGET_FILE = Path(os.getenv("WORKER_STATE_DIR", "/tmp")) / "voyage_daily_spend.txt"
DAILY_API_BUDGET_USD = float(os.getenv("DAILY_API_BUDGET_USD", "5"))


def _load_today() -> float:
    if not _BUDGET_FILE.exists():
        return 0.0
    try:
        line = _BUDGET_FILE.read_text(encoding="utf-8").strip()
        if not line:
            return 0.0
        d, val = line.split(",", 1)
        if d != date.today().isoformat():
            return 0.0
        return float(val)
    except Exception:
        return 0.0


def _save_today(total: float) -> None:
    try:
        _BUDGET_FILE.parent.mkdir(parents=True, exist_ok=True)
        _BUDGET_FILE.write_text(
            f"{date.today().isoformat()},{total:.4f}", encoding="utf-8"
        )
    except Exception:
        pass


def record_spend(usd: float) -> tuple[float, bool]:
    """Add `usd` to today's tally. Returns (today_total, exceeded_cap)."""
    total = _load_today() + usd
    _save_today(total)
    return total, total >= DAILY_API_BUDGET_USD


def get_today_spend() -> float:
    return _load_today()


def can_spend(usd: float) -> bool:
    return _load_today() + usd < DAILY_API_BUDGET_USD


# ──────────────────────────────────────────────────────────────────────
#  TOOL-CALL DENYLIST (Claude's PreToolUse hook reads this)
# ──────────────────────────────────────────────────────────────────────
# These are pattern fragments — match anywhere in a Bash command string
# OR in a tool input JSON dump. Always-deny, no exceptions.
DENY_PATTERNS = [
    # Git destructive
    re.compile(r"git\s+push\s+--force(?!-with-lease)"),
    re.compile(r"git\s+push\s+-f\b"),
    re.compile(r"git\s+reset\s+--hard\s+(origin/)?master"),
    re.compile(r"git\s+branch\s+-D\s+(master|main)"),
    re.compile(r"git\s+filter-branch"),
    re.compile(r"git\s+config\s+--global"),
    # Filesystem destructive (outside repo)
    re.compile(r"rm\s+-rf\s+/(?!c/Users/jacky/Desktop/vb_poc)"),
    re.compile(r"rm\s+-rf\s+~"),
    # Network destructive / data exfil
    re.compile(r"curl[^|]*\|\s*(bash|sh|zsh)"),
    re.compile(r"wget[^|]*\|\s*(bash|sh|zsh)"),
    # Railway env mutations to billing/critical keys
    re.compile(r"variableUpsert.*name\":\s*\"(STRIPE|RAILWAY_API_TOKEN|ANTHROPIC_API_KEY|SLACK_BOT_TOKEN|TWILIO|META_)"),
    # DB destructive (writing to prod conversations is allowed via
    # migrations but never via raw SQL from the agent loop)
    re.compile(r"DROP\s+(DATABASE|TABLE|SCHEMA)\b", re.IGNORECASE),
    re.compile(r"TRUNCATE\b", re.IGNORECASE),
    # Skip pre-commit / hooks
    re.compile(r"--no-verify\b"),
    re.compile(r"-c\s+commit\.gpgsign=false"),
]


def is_denied(payload: str) -> tuple[bool, str]:
    """Return (deny, reason) for a tool-call payload string."""
    for pat in DENY_PATTERNS:
        m = pat.search(payload)
        if m:
            return True, f"matched DENY pattern {pat.pattern!r} → {m.group(0)!r}"
    return False, ""
