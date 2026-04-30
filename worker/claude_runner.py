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

Modes:
  - "execute" (default): full tools, may open a PR.
  - "plan":     no Edit/Write/NotebookEdit tools, short turn budget; the
                model produces a plan and returns. Used for plan-first flow
                so the human approves before any code is touched.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, List, Optional

import anthropic

from . import safety


CLI_BIN = os.getenv("CLAUDE_CLI_BIN", "claude")
CLAUDE_HOME = os.getenv("CLAUDE_HOME", str(Path.home() / ".claude"))
CWD = os.getenv("WORKER_CWD", "/app/voyage")  # path inside container where vb_poc lives
MAX_TURNS = int(os.getenv("CLAUDE_MAX_TURNS", "50"))
PLAN_MAX_TURNS = int(os.getenv("CLAUDE_PLAN_MAX_TURNS", "8"))

# Path to the stdio MCP server that exposes ask_edgar. Lives next to the
# worker code; the in-container path is /app/worker/tools/ask_edgar_mcp.py.
ASK_EDGAR_MCP_PATH = os.getenv(
    "ASK_EDGAR_MCP_PATH",
    str(Path(__file__).parent / "tools" / "ask_edgar_mcp.py"),
)
# Fully-qualified MCP tool name as Claude Code exposes it: mcp__<server>__<tool>.
ASK_EDGAR_TOOL_FULLNAME = "mcp__voyage_ask_edgar__ask_edgar"

_ASK_EDGAR_HINT = (
    "\n\nThe `ask_edgar` MCP tool is available. Call it ONLY when you need "
    "human input that you can't produce yourself — captcha challenges, "
    "ambiguous decisions you can't resolve from the code, missing credentials, "
    "or before an irreversible action. The tool blocks until the human replies "
    "in Slack. Don't use it for trivia or things you can find by reading files."
)


@dataclass
class RunResult:
    ok: bool
    output: str
    via: str  # "cli" or "api"
    cost_usd: float = 0.0
    error: str = ""
    pr_url: Optional[str] = None
    summary: str = ""
    mode: str = "execute"  # "plan" | "execute"


@dataclass
class VerifyResult:
    ok: bool
    files_checked: int = 0
    failures: List[str] = field(default_factory=list)
    skipped: List[str] = field(default_factory=list)
    comment_posted: bool = False
    error: str = ""


def _cli_available() -> bool:
    return shutil.which(CLI_BIN) is not None and Path(CLAUDE_HOME).exists()


def _find_pr_url(text: str) -> Optional[str]:
    m = re.search(r"https://github\.com/[^\s)]+/pull/\d+", text)
    return m.group(0) if m else None


_SUMMARY_MAX_CHARS = int(os.getenv("WORKER_SUMMARY_MAX_CHARS", "3000"))
_TOOL_TRACE_RX = re.compile(r"^\[(?:Bash|Read|Edit|Write|Grep|Glob|Tool|Agent)\]")


def _extract_summary(text: str) -> str:
    """Return the agent's final natural-language reply, up to ~3000 chars.

    Walks paragraphs from the end backwards and accumulates everything that
    isn't a tool-use trace, stopping at the first trace or when we've
    collected ~SUMMARY_MAX_CHARS chars. Keeps lists / multi-paragraph
    audits / structured reports intact instead of returning only the last
    closing line (the previous behavior dropped the body of long-form
    responses like the mobile UX audit we just ran).
    """
    # Strip ANSI control sequences first.
    stripped = re.sub(r"\x1b\[[0-9;]*m", "", text)
    paragraphs = [p.strip() for p in stripped.split("\n\n") if p.strip()]
    if not paragraphs:
        return ""
    kept: list[str] = []
    total = 0
    for p in reversed(paragraphs):
        if _TOOL_TRACE_RX.match(p):
            # Hit the tool-trace tail of the agent's run — stop walking
            # backward so we don't pollute the summary with raw tool calls.
            if kept:
                break
            else:
                # Edge case: no natural-language paragraphs at all (rare;
                # the agent only emitted tool traces). Skip and keep
                # looking; we'd rather return SOMETHING than empty.
                continue
        kept.append(p)
        total += len(p) + 2  # +2 for the joiner
        if total >= _SUMMARY_MAX_CHARS:
            break
    if not kept:
        return paragraphs[-1][:_SUMMARY_MAX_CHARS]
    summary = "\n\n".join(reversed(kept))
    if len(summary) > _SUMMARY_MAX_CHARS:
        summary = summary[-_SUMMARY_MAX_CHARS:]  # prefer keeping the tail
        # Trim to a clean newline boundary if possible
        nl = summary.find("\n")
        if 0 < nl < 200:
            summary = summary[nl + 1:].lstrip()
    return summary


_PLAN_PROMPT_HEADER = (
    "PLAN-ONLY MODE — do NOT write or edit any code yet.\n\n"
    "Read whatever files you need to understand the task, but do NOT call "
    "Edit / Write / NotebookEdit. Produce a concise plan with these sections:\n"
    "  1) FILES — bullet list of files you intend to touch (paths only).\n"
    "  2) CHANGE — one line per file describing the edit in plain English.\n"
    "  3) RISK  — single short paragraph on what could break, side effects, "
    "or anything ambiguous about the ask.\n"
    "  4) QUESTIONS (optional) — anything you'd want a human to confirm before "
    "proceeding.\n\n"
    "Keep the plan under ~25 lines total. Then STOP.\n"
)


def _build_prompt(task: str, mode: str, context: Optional[dict]) -> str:
    """Wrap the user's raw task into a CLI prompt, depending on mode."""
    context = context or {}
    if mode == "plan":
        return _PLAN_PROMPT_HEADER + "\nTASK:\n" + task
    # execute mode — if a prior plan / feedback exists, anchor on it
    prior_plan = (context.get("prior_plan") or "").strip()
    user_feedback = (context.get("user_feedback") or "").strip()
    original_task = (context.get("original_task") or "").strip()
    if not prior_plan:
        return task
    parts = ["EXECUTING APPROVED PLAN.\n"]
    if original_task:
        parts.append("ORIGINAL ASK:\n" + original_task + "\n")
    parts.append("APPROVED PLAN (already shown to the user in Slack):\n" + prior_plan + "\n")
    if user_feedback:
        parts.append(
            "USER FEEDBACK on top of the plan (apply this verbatim — it overrides the "
            "plan where they conflict):\n" + user_feedback + "\n"
        )
    parts.append(
        "Implement the plan. Make the edits, run smoke checks if applicable, "
        "commit on a fresh feature branch, push, and open a PR. Keep the change "
        "minimal — do not refactor outside of what the plan describes."
    )
    return "\n".join(parts)


def _write_mcp_config(slack_channel: str, slack_thread_ts: str) -> Optional[str]:
    """Write a per-task MCP config JSON exposing ask_edgar.

    Returns the path to the temp file (caller is responsible for cleanup),
    or None if Slack credentials aren't configured (in which case the
    server would fail anyway and we just don't register it).
    """
    bot_token = os.environ.get("SLACK_BOT_TOKEN", "")
    if not bot_token or not slack_channel or not Path(ASK_EDGAR_MCP_PATH).exists():
        return None
    cfg = {
        "mcpServers": {
            "voyage_ask_edgar": {
                "command": sys.executable,
                "args": [ASK_EDGAR_MCP_PATH],
                "env": {
                    "SLACK_BOT_TOKEN": bot_token,
                    "ASK_EDGAR_CHANNEL": slack_channel,
                    "ASK_EDGAR_THREAD_TS": slack_thread_ts or "",
                    "SLACK_ALLOWED_USERS": os.environ.get("SLACK_ALLOWED_USERS", ""),
                },
            }
        }
    }
    f = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8")
    try:
        json.dump(cfg, f)
    finally:
        f.close()
    return f.name


def _refresh_master_checkout() -> tuple[bool, str]:
    """Force /app/voyage to match latest origin/master before each task.

    Without this, the worker reuses whatever state the previous task left
    in /app/voyage — possibly an unrelated feature branch, possibly stale
    master. Both lead to PRs whose diff includes silent reverts of work
    that landed on master while this container has been running.

    Steps (in order):
      1. git fetch origin master --prune
      2. git checkout master  (works even if currently on a different branch)
      3. git reset --hard origin/master  (drops any leftover commits / staged
         changes from prior tasks; the bot always pushes before exiting so
         there shouldn't be unsynced work to lose)
      4. git clean -fd  (removes untracked files / dirs)

    Returns (ok, summary). Logs failures but does NOT abort the task —
    callers who get ok=False can still proceed; they just lose the freshness
    guarantee.
    """
    cmds = [
        ["git", "fetch", "origin", "master", "--prune"],
        ["git", "checkout", "master"],
        ["git", "reset", "--hard", "origin/master"],
        ["git", "clean", "-fd"],
    ]
    for cmd in cmds:
        try:
            r = subprocess.run(cmd, cwd=CWD, capture_output=True,
                               text=True, timeout=30)
        except Exception as e:
            print(f"[worker] git prep crashed: {' '.join(cmd)} → {type(e).__name__}: {e}",
                  flush=True)
            return False, f"crash: {e}"
        if r.returncode != 0:
            err = (r.stderr or r.stdout or "").strip()[:300]
            print(f"[worker] git prep failed: {' '.join(cmd)} → {err}", flush=True)
            return False, f"{cmd[1]}: {err[:80]}"
    # Get current HEAD for the kickoff log
    try:
        head = subprocess.run(["git", "rev-parse", "--short", "HEAD"],
                              cwd=CWD, capture_output=True, text=True, timeout=10)
        sha = head.stdout.strip() or "?"
    except Exception:
        sha = "?"
    print(f"[worker] /app/voyage refreshed to origin/master @ {sha}", flush=True)
    return True, sha


def run_via_cli(
    task: str,
    on_line: Optional[Callable[[str], None]] = None,
    mode: str = "execute",
    context: Optional[dict] = None,
    slack_channel: str = "",
    slack_thread_ts: str = "",
) -> RunResult:
    """Spawn `claude --print` as a subprocess. Stream stdout.

    slack_channel / slack_thread_ts: when provided, register the
    `ask_edgar` MCP tool so the agent can pause and ask the human via
    Slack for things like captcha challenges. Plan mode disables it
    (planner shouldn't ask interactively — questions belong in the plan
    body). Empty channel disables it.
    """
    # Pattern B: force /app/voyage to latest origin/master before every
    # task. Without this, repeated mentions reuse whatever branch the
    # previous task left checked out, producing PRs that silently revert
    # work landed on master since the container last booted.
    _refresh_master_checkout()

    prompt = _build_prompt(task, mode, context)
    turn_cap = PLAN_MAX_TURNS if mode == "plan" else MAX_TURNS
    cmd = [
        CLI_BIN,
        "--print",
        prompt,
        "--max-turns", str(turn_cap),
        "--permission-mode", "bypassPermissions",
    ]
    mcp_config_path: Optional[str] = None
    disallowed: list[str] = []
    if mode == "plan":
        # Belt-and-suspenders: prompt says "no edits", flag enforces it at the
        # CLI layer in case the model ignores the instruction.
        disallowed += ["Edit", "Write", "NotebookEdit"]
        # Plan mode doesn't get the interactive ask_edgar tool either —
        # questions belong in the plan body for the human to read.
        disallowed.append(ASK_EDGAR_TOOL_FULLNAME)
    else:
        mcp_config_path = _write_mcp_config(slack_channel, slack_thread_ts)
        if mcp_config_path:
            cmd += ["--mcp-config", mcp_config_path]
            cmd += ["--append-system-prompt", _ASK_EDGAR_HINT]
    if disallowed:
        cmd += ["--disallowedTools", ",".join(disallowed)]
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
    try:
        for line in proc.stdout:
            output_chunks.append(line)
            if on_line:
                try:
                    on_line(line.rstrip("\n"))
                except Exception:
                    pass
        proc.wait()
    finally:
        if mcp_config_path:
            try: os.unlink(mcp_config_path)
            except Exception: pass
    text = "".join(output_chunks)
    if proc.returncode != 0:
        # Heuristic: rate-limit / auth error → fallback. Otherwise just fail.
        # Detect failure modes that justify falling through to the API path.
        # The CLI's exact phrasing varies between subscription-cap and account
        # auth errors. Broad matching here is fine — false positives just
        # waste a small advisory call; false negatives strand the user.
        text_l = text.lower()
        rate_hit = any(
            tok in text_l
            for tok in (
                "rate limit",
                "rate_limit",
                "rate_limit_exceeded",
                "429",
                "unauthorized",
                "authentication",
                # Pro/Max subscription 5-hour usage cap phrasings
                "usage limit",
                "usage_limit",
                "5-hour",
                "5 hour",
                "limit reached",
                "quota",
                # Anthropic console balance / billing
                "credit balance",
                "credit_balance",
                "insufficient credit",
                "billing",
                # Generic "try again later" / "service overloaded" surfaces
                "try again later",
                "overloaded",
                "service unavailable",
            )
        )
        return RunResult(
            ok=False,
            output=text,
            via="cli",
            error=f"CLI exit {proc.returncode}; rate_or_auth_issue={rate_hit}",
            summary=_extract_summary(text),
            mode=mode,
        )
    # Plan mode never opens a PR; suppress any false-positive URL match.
    pr = None if mode == "plan" else _find_pr_url(text)
    return RunResult(
        ok=True,
        output=text,
        via="cli",
        pr_url=pr,
        summary=_extract_summary(text),
        mode=mode,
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


def run_task(
    task: str,
    on_line: Optional[Callable[[str], None]] = None,
    mode: str = "execute",
    context: Optional[dict] = None,
    slack_channel: str = "",
    slack_thread_ts: str = "",
) -> RunResult:
    """Primary entry point. Try CLI first, fall back to API only on
    transient (rate/auth) errors.

    mode: "plan" produces a plan-only response with edit tools disabled.
          "execute" (default) does the full tool-using loop.
    context: optional dict carrying {original_task, prior_plan, user_feedback}
             — populated by app.py when re-entering an approved-plan thread.
    slack_channel / slack_thread_ts: routed to the ask_edgar MCP server
             so the agent's questions land in the right Slack thread.
    """
    if _cli_available():
        result = run_via_cli(
            task, on_line=on_line, mode=mode, context=context,
            slack_channel=slack_channel, slack_thread_ts=slack_thread_ts,
        )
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


# ──────────────────────────────────────────────────────────────────────
#  POST-PR SELF-VERIFY
# ──────────────────────────────────────────────────────────────────────
# After the agent opens a PR we run a fast sanity check on the changed
# Python files: byte-compile each one to catch syntax errors and obvious
# typos. This is NOT a real test suite — there isn't one for providers/.
# It catches the common LLM-edit failure mode of "code looks plausible
# but won't even import." Result is posted as a comment on the PR.

_PR_URL_RE = re.compile(r"https://github\.com/([^/]+)/([^/]+)/pull/(\d+)")


def _gh(args: List[str], timeout: int = 30) -> tuple[int, str]:
    """Run `gh ...` and return (exit_code, combined_output)."""
    try:
        proc = subprocess.run(
            ["gh", *args],
            capture_output=True, text=True, timeout=timeout, cwd=CWD,
        )
        return proc.returncode, (proc.stdout or "") + (proc.stderr or "")
    except FileNotFoundError:
        return 127, "gh CLI not installed"
    except subprocess.TimeoutExpired:
        return 124, "gh timed out"


def verify_pr(pr_url: str, on_line: Optional[Callable[[str], None]] = None) -> VerifyResult:
    """Sanity-check changed *.py files in `pr_url` and post a comment.

    Logic:
      1. Pull the PR's head branch + changed-file list via `gh`.
      2. For each .py file, fetch its content from the head branch and
         run `python -m py_compile`. Anything else (.ts, .tsx, .md, etc.)
         is listed as skipped.
      3. Post a markdown comment on the PR with the result. Comment posting
         failure does NOT make the verify itself fail — the data is still
         in the result.
    """
    m = _PR_URL_RE.match(pr_url.strip())
    if not m:
        return VerifyResult(ok=False, error=f"bad PR URL: {pr_url!r}")
    owner, repo, num = m.group(1), m.group(2), m.group(3)
    repo_slug = f"{owner}/{repo}"

    rc, out = _gh(["pr", "view", num, "--repo", repo_slug,
                   "--json", "headRefName,files"])
    if rc != 0:
        return VerifyResult(ok=False, error=f"gh pr view failed: {out[:300]}")
    try:
        meta = json.loads(out)
    except Exception as e:
        return VerifyResult(ok=False, error=f"bad gh json: {e}")
    branch = meta.get("headRefName") or ""
    files = [f.get("path", "") for f in (meta.get("files") or []) if f.get("path")]
    if not branch:
        return VerifyResult(ok=False, error="no headRefName in PR metadata")

    py_files = [f for f in files if f.endswith(".py")]
    skipped = [f for f in files if not f.endswith(".py")]

    failures: List[str] = []
    # Fetch the head branch into our local mirror so `git show` can read it.
    # The worker's clone is shallow (--depth 50 in entrypoint.sh), which git
    # implicitly turns into --single-branch — only master gets a remote-tracking
    # ref by default. To create refs/remotes/origin/<branch> for arbitrary
    # branches we have to pass an explicit refspec; the bare-branch form
    # downloads commits but doesn't update the local ref.
    refspec = f"+refs/heads/{branch}:refs/remotes/origin/{branch}"
    subprocess.run(["git", "fetch", "origin", refspec],
                   cwd=CWD, capture_output=True, text=True, timeout=60)

    with tempfile.TemporaryDirectory(prefix="voyage_verify_") as tmp:
        for rel in py_files:
            show = subprocess.run(
                ["git", "show", f"origin/{branch}:{rel}"],
                cwd=CWD, capture_output=True, text=True, timeout=30,
            )
            if show.returncode != 0:
                failures.append(f"{rel}: could not fetch ({show.stderr.strip()[:120]})")
                continue
            target = Path(tmp) / Path(rel).name
            target.write_text(show.stdout, encoding="utf-8")
            cc = subprocess.run(
                [sys.executable, "-m", "py_compile", str(target)],
                capture_output=True, text=True, timeout=20,
            )
            if cc.returncode != 0:
                # py_compile prints filename + error; trim for readability.
                err = (cc.stderr or cc.stdout or "").strip().splitlines()
                tail = err[-3:] if err else ["(no output)"]
                failures.append(f"{rel}: " + " | ".join(tail)[:300])

    ok = not failures
    if on_line:
        on_line(f"[verify] py_compile checked={len(py_files)} fail={len(failures)}")

    # Build PR comment
    if py_files:
        header = "✅ self-verify: all changed Python files compile" if ok else \
                 "⚠️ self-verify: one or more changed files failed to compile"
    else:
        header = "ℹ️ self-verify: no Python files in this PR — skipped"
    body_lines = [
        f"### {header}",
        "",
        f"_Automated check by the Tier 3 worker after opening this PR._",
        "",
        f"- Files compiled: **{len(py_files)}**",
        f"- Files skipped (non-.py): **{len(skipped)}**",
    ]
    if failures:
        body_lines += ["", "**Failures:**", "```"] + failures + ["```"]
    if skipped:
        body_lines += ["", "<details><summary>Skipped files</summary>", ""]
        body_lines += [f"- `{s}`" for s in skipped]
        body_lines += ["", "</details>"]
    body = "\n".join(body_lines)

    # Post the comment. Use --body-file via a temp file to avoid arg-quoting issues.
    posted = False
    with tempfile.NamedTemporaryFile("w", suffix=".md", delete=False, encoding="utf-8") as bf:
        bf.write(body)
        body_path = bf.name
    try:
        rc2, out2 = _gh(["pr", "comment", num, "--repo", repo_slug,
                         "--body-file", body_path])
        posted = (rc2 == 0)
        if not posted and on_line:
            on_line(f"[verify] gh pr comment failed: {out2[:200]}")
    finally:
        try: os.unlink(body_path)
        except Exception: pass

    return VerifyResult(
        ok=ok, files_checked=len(py_files), failures=failures,
        skipped=skipped, comment_posted=posted,
    )
