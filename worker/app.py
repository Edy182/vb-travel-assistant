"""Slack-driven Tier 3 worker for Voyage.

Receives @mentions in Slack, queues work in a background thread,
spawns Claude Code (CLI primary, API fallback), streams progress
back to the same Slack thread, posts the final result.

Endpoint:
  POST /slack/events  ← Slack Events API webhook URL
  GET  /healthz       ← Railway healthcheck

Config (env vars):
  SLACK_BOT_TOKEN, SLACK_SIGNING_SECRET   ← Slack app credentials
  AUDIT_CHANNEL                            ← optional: channel for run summaries
  ANTHROPIC_API_KEY                        ← API fallback only
  CLAUDE_CLI_BIN                           ← override path to `claude` binary
  CLAUDE_HOME                              ← path to ~/.claude (auth dir)
  WORKER_CWD                               ← project root inside container
  DAILY_API_BUDGET_USD                     ← API spend cap, default $5
  SLACK_ALLOWED_USERS                      ← comma-separated user IDs (optional)
"""
from __future__ import annotations

import os
import threading
import time
import traceback
from datetime import datetime, timezone

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, PlainTextResponse
from slack_bolt import App as SlackApp
from slack_bolt.adapter.fastapi import SlackRequestHandler

from . import claude_runner, safety


SLACK_BOT_TOKEN = os.environ.get("SLACK_BOT_TOKEN", "")
SLACK_SIGNING_SECRET = os.environ.get("SLACK_SIGNING_SECRET", "")
AUDIT_CHANNEL = os.environ.get("AUDIT_CHANNEL", "")

slack_app = SlackApp(
    token=SLACK_BOT_TOKEN,
    signing_secret=SLACK_SIGNING_SECRET,
)
handler = SlackRequestHandler(slack_app)


def _strip_mention(text: str, bot_user_id: str | None) -> str:
    """Remove the leading <@BOTID> from a message body."""
    if not text:
        return ""
    if bot_user_id:
        prefix = f"<@{bot_user_id}>"
        if text.lstrip().startswith(prefix):
            return text.lstrip()[len(prefix):].strip()
    # also strip any leading <@U.....> just in case
    import re
    return re.sub(r"^<@[A-Z0-9]+>\s*", "", text.strip())


def _post(client, channel: str, text: str, thread_ts: str | None = None):
    try:
        return client.chat_postMessage(channel=channel, text=text, thread_ts=thread_ts)
    except Exception as e:
        print(f"[worker] slack post err: {e}", flush=True)
        return None


def _run_in_background(task: str, channel: str, thread_ts: str, user: str, client):
    """The actual work: invoke Claude, stream updates, post final result."""
    started = time.time()
    started_iso = datetime.now(timezone.utc).isoformat(timespec="seconds")

    # Stream live status updates (rate-limited so we don't hammer Slack)
    last_update = [0.0]
    update_buf: list[str] = []

    def on_line(line: str):
        update_buf.append(line)
        now = time.time()
        if now - last_update[0] < 8:
            return  # rate-limit: max ~1 update / 8s
        last_update[0] = now
        recent = "\n".join(update_buf[-5:])
        _post(client, channel,
              f"_running... last lines:_\n```{recent[:1500]}```",
              thread_ts=thread_ts)

    try:
        result = claude_runner.run_task(task, on_line=on_line)
    except Exception as e:
        traceback.print_exc()
        _post(client, channel,
              f"❌ worker crashed: `{type(e).__name__}: {e}`",
              thread_ts=thread_ts)
        return

    elapsed = time.time() - started
    today_spend = safety.get_today_spend()
    status = "✅" if result.ok else "❌"
    summary_lines = [
        f"{status} *{result.via.upper()}* run finished in {elapsed:.1f}s",
        f"_today's API spend: ${today_spend:.2f} / ${safety.DAILY_API_BUDGET_USD:.2f}_",
    ]
    if result.pr_url:
        summary_lines.append(f"📌 PR: {result.pr_url}")
    if result.error:
        summary_lines.append(f"⚠ error: `{result.error[:200]}`")
    if result.summary:
        summary_lines.append(f"\n{result.summary[:1500]}")
    _post(client, channel, "\n".join(summary_lines), thread_ts=thread_ts)

    # Optional: also post brief result to AUDIT_CHANNEL for log
    if AUDIT_CHANNEL and AUDIT_CHANNEL != channel:
        _post(client, AUDIT_CHANNEL,
              f"{status} task by <@{user}> at {started_iso}: "
              f"{task[:120]!r} → {result.via}, "
              f"{'PR ' + result.pr_url if result.pr_url else result.summary[:200]}",
              thread_ts=None)


@slack_app.event("app_mention")
def on_mention(event, client, ack):
    ack()  # Slack expects a fast ack; the actual work runs in a thread.
    user = event.get("user", "")
    channel = event.get("channel", "")
    thread_ts = event.get("thread_ts") or event.get("ts")

    if not safety.is_user_allowed(user):
        _post(client, channel,
              f"<@{user}> not in SLACK_ALLOWED_USERS — request ignored.",
              thread_ts=thread_ts)
        return

    bot_user_id = client.auth_test().get("user_id")
    task = _strip_mention(event.get("text", ""), bot_user_id)
    if not task:
        _post(client, channel,
              "Got an empty mention. Send `@voyage <task description>`.",
              thread_ts=thread_ts)
        return

    _post(client, channel,
          f"🛠 _kicking off task..._\n> {task[:500]}",
          thread_ts=thread_ts)

    t = threading.Thread(
        target=_run_in_background,
        args=(task, channel, thread_ts, user, client),
        daemon=True,
    )
    t.start()


# ──────────────────────────────────────────────────────────────────────
#  FASTAPI WIRING
# ──────────────────────────────────────────────────────────────────────
api = FastAPI(title="Voyage Claude Worker")


@api.post("/slack/events")
async def slack_events(request: Request):
    return await handler.handle(request)


@api.get("/healthz")
def healthz():
    return JSONResponse({
        "ok": True,
        "today_spend": safety.get_today_spend(),
        "budget_usd": safety.DAILY_API_BUDGET_USD,
        "cli_available": claude_runner._cli_available(),
    })


@api.get("/")
def root():
    return PlainTextResponse("voyage-claude-worker — POST /slack/events")
