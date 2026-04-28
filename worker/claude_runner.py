"""Spawn Claude Code (CLI subprocess primary, API fallback) for one task.

Architecture:
  - Primary path: subprocess `claude --print "<task>" --max-turns 50` against
    a `~/.claude/` directory authenticated to your Pro/Max account. "Free"
    inside your existing subscription.
  - Fallback path: anthropic.Anthropic().messages.create(...) — billed per
    token, gated by safety.can_spend().
  - The CLI subprocess streams its stdout; we capture it line-by-line, look
    for status markers (PR opened, error, completion), and surface those
    back to the Slack reply.

The fallback only fires if:
  - claude CLI is missing on PATH, OR
  - subprocess exits non-zero and the error suggests rate limits/auth issues
    (we don't fall back on user errors like "task is unclear").
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

import anthropic

from . import safety


CLI_BIN = os.getenv("CLAUDE_CLI_BIN", "claude")
CLAUDE_HOME = os.getenv("CLAUDE_HOME", str(Path.home() / ".claude"))
CWD = os.getenv("WORKER_CWD", "/app/voyage")  # path inside container where vb_poc lives
MAX_TURNS = int(os.getenv("CLAUDE_MAX_TURNS", "50"))


@dataclass
class RunResult:
    ok: bool
    output: str
    via: str  # "cli" or "api"
    cost_usd: float = 0.0
    error: str = ""
    pr_url: Optional[str] = None
    summary: str = ""


def _cli_available() -> bool:
    return shutil.which(CLI_BIN) is not None and Path(CLAUDE_HOME).exists()


def _find_pr_url(text: str) -> Optional[str]:
    m = re.search(r"https://github\.com/[^\s)]+/pull/\d+", text)
    return m.group(0) if m else None


def _extract_summary(text: str) -> str:
    """Pick the last assistant-style block as the summary. Claude Code's
    `--print` mode usually ends with a final natural-language summary."""
    # Strip ANSI and tool-call noise; grab last paragraph
    stripped = re.sub(r"\x1b\[[0-9;]*m", "", text)
    paragraphs = [p.strip() for p in stripped.split("\n\n") if p.strip()]
    if not paragraphs:
        return ""
    # Last paragraph that's not a tool-use trace
    for p in reversed(paragraphs):
        if not re.match(r"^\[(?:Bash|Read|Edit|Write|Grep|Glob|Tool)\]", p):
            return p[:1800]
    return paragraphs[-1][:1800]


def run_via_cli(
    task: str,
    on_line: Optional[Callable[[str], None]] = None,
) -> RunResult:
    """Spawn `claude --print` as a subprocess. Stream stdout."""
    cmd = [
        CLI_BIN,
        "--print",
        task,
        "--max-turns", str(MAX_TURNS),
        # Allow claude to use its full toolkit; safety hooks are configured
        # via .claude/settings.json mounted into the container.
    ]
    env = os.environ.copy()
    env["HOME"] = str(Path(CLAUDE_HOME).parent)  # so ~/.claude resolves
    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        bufsize=1,
        cwd=CWD,
        env=env,
    )
    output_chunks: list[str] = []
    assert proc.stdout is not None
    for line in proc.stdout:
        output_chunks.append(line)
        if on_line:
            try:
                on_line(line.rstrip("\n"))
            except Exception:
                pass
    proc.wait()
    text = "".join(output_chunks)
    if proc.returncode != 0:
        # Heuristic: rate-limit / auth error → fallback. Otherwise just fail.
        rate_hit = any(
            tok in text.lower()
            for tok in ("rate limit", "rate_limit_exceeded", "429", "unauthorized", "authentication")
        )
        return RunResult(
            ok=False,
            output=text,
            via="cli",
            error=f"CLI exit {proc.returncode}; rate_or_auth_issue={rate_hit}",
            summary=_extract_summary(text),
        )
    pr = _find_pr_url(text)
    return RunResult(
        ok=True,
        output=text,
        via="cli",
        pr_url=pr,
        summary=_extract_summary(text),
    )


def run_via_api(
    task: str,
    on_line: Optional[Callable[[str], None]] = None,
) -> RunResult:
    """Fallback when CLI is unavailable / rate-limited. Single-shot prompt
    with no tool use — just have Claude reason about the task and produce
    a plan + a PR description, which a human (or the next CLI session)
    can execute. We're NOT doing full tool-use loops via the API path
    because that's expensive — fallback should be *cheap* and *advisory*."""
    if not safety.can_spend(0.20):
        return RunResult(
            ok=False, output="", via="api",
            error=f"daily API budget ${safety.DAILY_API_BUDGET_USD:.2f} reached",
        )
    client = anthropic.Anthropic()
    resp = client.messages.create(
        model=os.getenv("AGENT_FALLBACK_MODEL", "claude-haiku-4-5"),
        max_tokens=1500,
        messages=[{
            "role": "user",
            "content": (
                "You are an advisor for the Voyage project (Mexican travel-agency SaaS, "
                "Flask + Next.js + Playwright scrapers). The Tier 3 worker's primary "
                "Claude Code CLI path is unavailable right now. Read the task below and "
                "respond with: (a) a 1-2 sentence diagnosis of what to do, (b) the "
                "specific files to edit, (c) the rough patch in pseudocode. Do NOT "
                "claim work was done — this is advisory only.\n\n"
                f"TASK:\n{task}"
            ),
        }],
    )
    text = "".join(b.text for b in resp.content if getattr(b, "type", "") == "text")
    # Cost: rough Haiku 4.5 pricing
    in_tok = getattr(resp.usage, "input_tokens", 0) or 0
    out_tok = getattr(resp.usage, "output_tokens", 0) or 0
    cost = (in_tok * 0.80 + out_tok * 4.00) / 1_000_000
    safety.record_spend(cost)
    if on_line:
        on_line(f"[api fallback] {text[:200]}")
    return RunResult(
        ok=True, output=text, via="api", cost_usd=cost,
        summary=_extract_summary(text),
    )


def run_task(task: str, on_line: Optional[Callable[[str], None]] = None) -> RunResult:
    """Primary entry point. Try CLI first, fall back to API only on
    transient (rate/auth) errors."""
    if _cli_available():
        result = run_via_cli(task, on_line=on_line)
        if result.ok:
            return result
        # If CLI failed for a rate/auth reason, advise via API
        if "rate_or_auth_issue=True" in (result.error or ""):
            api = run_via_api(task, on_line=on_line)
            api.error = (result.error or "") + " | " + (api.error or "")
            return api
        return result
    # No CLI installed → API only
    return run_via_api(task, on_line=on_line)
