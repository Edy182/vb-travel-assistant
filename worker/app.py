"""Slack-driven Tier 3 worker for Voyage.

Receives @mentions in Slack, queues work in a background thread,
spawns Claude Code (CLI primary, API fallback), streams progress
back to the same Slack thread, posts the final result.

Endpoints:
  POST /slack/events       ← Slack Events API webhook URL
  POST /internal/run-task  ← cron / scheduler entry point (shared-secret auth)
  GET  /healthz            ← Railway healthcheck

Config (env vars):
  SLACK_BOT_TOKEN, SLACK_SIGNING_SECRET   ← Slack app credentials
  AUDIT_CHANNEL                            ← optional: channel for run summaries
  ANTHROPIC_API_KEY                        ← API fallback only
  CLAUDE_CLI_BIN                           ← override path to `claude` binary
  CLAUDE_HOME                              ← path to ~/.claude (auth dir)
  WORKER_CWD                               ← project root inside container
  DAILY_API_BUDGET_USD                     ← API spend cap, default $5
  SLACK_ALLOWED_USERS                      ← comma-separated user IDs (optional)
  WORKER_INTERNAL_SECRET                   ← shared secret for /internal/run-task
  CRON_RESULT_CHANNEL                      ← default Slack channel for cron results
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
WORKER_INTERNAL_SECRET = os.environ.get("WORKER_INTERNAL_SECRET", "")
CRON_RESULT_CHANNEL = os.environ.get("CRON_RESULT_CHANNEL", "")

# Plan-first flow: when the worker's task message starts with this marker
# we know it produced a plan in the current Slack thread. On the user's
# next mention we look for it, treat the prior message as the plan, and
# decide whether to execute or revise.
#
# Two markers because we display one (with emoji) but match on the
# emoji-free substring — Slack sometimes normalizes the emoji byte sequence
# in conversations.replies responses, which would break a strict equality.
PLAN_MARKER_TEXT = "*Voyage plan*"
PLAN_MARKER = f"📋 {PLAN_MARKER_TEXT}"
# Single-line escape hatch — `@voyage !ship the foo bar` skips planning.
SKIP_PLAN_PREFIX = "!"
# Approval keywords (lowercase, anchored to message start). Anything else
# in a thread that already has a plan is treated as plan-revision feedback.
import re as _re
_APPROVAL_RX = _re.compile(
    r"^\s*(go|ship|do\s*it|proceed|execute|yes|lgtm|approved?|ok|okay|👍|✅)\b",
    _re.IGNORECASE,
)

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


def _resolve_plan_state(client, channel: str, thread_ts: str, bot_user_id: str,
                       current_text: str) -> tuple[str, dict]:
    """Look at the Slack thread to decide what mode to run in.

    Returns (mode, context) where:
      mode ∈ {"plan", "execute"}
      context = {original_task?, prior_plan?, user_feedback?}

    Logic:
      - Skip-plan prefix on the user's text → execute immediately, no context.
      - No prior plan in the thread → plan mode (first turn of this thread).
      - Prior plan exists + user message looks like approval → execute, with
        plan + (no feedback) as context.
      - Prior plan exists + user message looks like feedback → plan mode,
        carrying the prior plan + the user's feedback so the model revises.
    """
    if current_text.startswith(SKIP_PLAN_PREFIX):
        return "execute", {"original_task": current_text.lstrip(SKIP_PLAN_PREFIX).strip()}

    msgs: list[dict] = []
    fetch_error: str = ""
    try:
        resp = client.conversations_replies(channel=channel, ts=thread_ts, limit=50)
        msgs = resp.get("messages", []) or []
    except Exception as e:
        # Most common failure here is `missing_scope` — the bot lacks
        # channels:history (public) / groups:history (private) / im:history (DM).
        # Surface it so it isn't silently swallowed into a plan/replan loop.
        fetch_error = str(e)
        print(f"[worker] conversations_replies err: {fetch_error}", flush=True)

    # Find the most recent message containing our plan marker. Don't filter on
    # `user == bot_user_id` because Slack returns bot posts with `bot_id` set
    # and `user` sometimes blank — that filter was the original silent-fail mode.
    # The marker is unique enough that any message containing it IS our plan.
    last_plan_idx = -1
    for i in range(len(msgs) - 1, -1, -1):
        text = msgs[i].get("text") or ""
        if PLAN_MARKER_TEXT in text:
            last_plan_idx = i
            break

    if last_plan_idx < 0:
        # If we got here because of a fetch failure AND the user's message
        # looks like an approval ("go" etc), tell them what's wrong instead
        # of silently re-planning with "go" as the task.
        if fetch_error and _APPROVAL_RX.match(current_text or ""):
            _post(
                client, channel,
                "⚠ I can't read this thread's history (Slack error: "
                f"`{fetch_error[:200]}`). The plan-first flow needs the "
                "`channels:history` / `groups:history` / `im:history` scope. "
                "Add it on the Slack app config and reinstall the bot, then "
                "retry. To skip planning meanwhile, send "
                "`@voyage !<task>`.",
                thread_ts=thread_ts,
            )
            # Returning execute with empty task aborts cleanly — kicker post
            # in on_mention will already show the user we tried.
            return "execute", {"original_task": ""}
        # First mention in this thread — kick off plan-first flow.
        return "plan", {"original_task": current_text}

    # Recover the original ask: scan backward from the plan message for the
    # first non-bot message. That's what the user originally said.
    original_task = ""
    for j in range(last_plan_idx - 1, -1, -1):
        m = msgs[j]
        # A user message has `user` set AND is not our bot. (Bot posts may
        # have `user` set to the bot user OR blank — either way, skip them.)
        u = m.get("user") or ""
        if u and u != bot_user_id and not m.get("bot_id"):
            original_task = (m.get("text") or "").strip()
            # strip leading bot mention if present
            original_task = _re.sub(r"^<@[A-Z0-9]+>\s*", "", original_task)
            break

    prior_plan = msgs[last_plan_idx].get("text") or ""
    # Trim our own marker line so the model sees just the plan body.
    prior_plan = prior_plan.replace(PLAN_MARKER, "").replace(PLAN_MARKER_TEXT, "").strip()

    if _APPROVAL_RX.match(current_text or ""):
        return "execute", {
            "original_task": original_task,
            "prior_plan": prior_plan,
            "user_feedback": "",
        }

    # Anything else in a planned thread = revision feedback.
    return "plan", {
        "original_task": original_task,
        "prior_plan": prior_plan,
        "user_feedback": current_text,
    }


def _run_in_background(task: str, channel: str, thread_ts: str, user: str, client,
                       mode: str = "execute", context: dict | None = None):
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
        result = claude_runner.run_task(
            task, on_line=on_line, mode=mode, context=context,
            slack_channel=channel, slack_thread_ts=thread_ts or "",
        )
    except Exception as e:
        traceback.print_exc()
        _post(client, channel,
              f"❌ worker crashed: `{type(e).__name__}: {e}`",
              thread_ts=thread_ts)
        return

    elapsed = time.time() - started
    today_spend = safety.get_today_spend()
    status = "✅" if result.ok else "❌"

    # Plan-mode: post the plan with the marker so future turns can find it,
    # and do NOT run the verifier (no PR yet).
    if result.mode == "plan":
        plan_body = (result.summary or result.output[-2000:]).strip()
        msg = (
            f"{PLAN_MARKER} _({elapsed:.1f}s)_\n"
            f"{plan_body}\n\n"
            f"Reply `@voyage go` to execute, or describe revisions to update the plan.\n"
            f"_(use `@voyage !<task>` next time to skip planning entirely.)_"
        )
        _post(client, channel, msg[:3500], thread_ts=thread_ts)
        return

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

    # Self-verify: only when a PR was actually opened.
    if result.ok and result.pr_url:
        try:
            v = claude_runner.verify_pr(result.pr_url, on_line=on_line)
            if v.error:
                _post(client, channel,
                      f"⚠ self-verify could not run: `{v.error[:200]}`",
                      thread_ts=thread_ts)
            else:
                vstatus = "✅" if v.ok else "⚠️"
                line = (
                    f"{vstatus} self-verify: {v.files_checked} py file(s) compiled"
                    f"{', ' + str(len(v.failures)) + ' failure(s)' if v.failures else ''}"
                    f"{' — comment posted on PR' if v.comment_posted else ' — comment NOT posted'}"
                )
                _post(client, channel, line, thread_ts=thread_ts)
        except Exception as e:
            traceback.print_exc()
            _post(client, channel,
                  f"⚠ self-verify crashed: `{type(e).__name__}: {e}`",
                  thread_ts=thread_ts)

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

    mode, ctx = _resolve_plan_state(client, channel, thread_ts, bot_user_id, task)
    # Sentinel: scope error already announced in-thread; abort here.
    if mode == "execute" and ctx.get("original_task") == "" and not ctx.get("prior_plan"):
        return
    # Use the cleaned task (strips `!` prefix and recovers original ask in
    # approval/feedback turns) so the runner gets the right text.
    task = ctx.get("original_task") or task

    if mode == "plan":
        if ctx.get("prior_plan"):
            _post(client, channel,
                  f"📝 _revising plan with your feedback..._\n> {task[:300]}",
                  thread_ts=thread_ts)
        else:
            _post(client, channel,
                  f"🧭 _drafting a plan first (reply `@voyage go` to execute, or "
                  f"`@voyage !<task>` next time to skip planning)..._\n> {task[:400]}",
                  thread_ts=thread_ts)
    else:
        kicker = ctx.get("original_task") or task
        _post(client, channel,
              f"🛠 _executing..._\n> {kicker[:500]}",
              thread_ts=thread_ts)

    t = threading.Thread(
        target=_run_in_background,
        args=(task, channel, thread_ts, user, client),
        kwargs={"mode": mode, "context": ctx},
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


@api.post("/internal/run-task")
async def internal_run_task(request: Request):
    """Cron / scheduler entry point.

    Auth: header `X-Internal-Secret` must match `WORKER_INTERNAL_SECRET`
    env var. If the env var is unset the endpoint refuses ALL calls (it
    is not safe to expose unauthenticated task execution).

    Body (JSON):
      { "task":   "what to do (required)",
        "channel": "slack channel id for results (default: CRON_RESULT_CHANNEL)",
        "label":   "label for audit log (optional)",
        "skip_plan": true | false (default true) — cron tasks are pre-vetted,
                     so we default to direct execution. Set false to force
                     a plan-only response (useful for dry-run scheduling). }

    Returns 202 immediately; the actual work runs in a background thread
    and posts to Slack when done. Same flow as a Slack mention.
    """
    if not WORKER_INTERNAL_SECRET:
        return JSONResponse(
            {"error": "WORKER_INTERNAL_SECRET not configured on this worker"},
            status_code=503,
        )
    if request.headers.get("x-internal-secret", "") != WORKER_INTERNAL_SECRET:
        return JSONResponse({"error": "bad secret"}, status_code=401)

    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"error": "body must be JSON"}, status_code=400)

    task = (body.get("task") or "").strip()
    if not task:
        return JSONResponse({"error": "missing 'task'"}, status_code=400)

    channel = body.get("channel") or CRON_RESULT_CHANNEL
    if not channel:
        return JSONResponse(
            {"error": "no channel: pass body.channel or set CRON_RESULT_CHANNEL"},
            status_code=400,
        )

    label = (body.get("label") or "cron").strip()[:80]
    skip_plan = bool(body.get("skip_plan", True))
    mode = "execute" if skip_plan else "plan"
    ctx = {"original_task": task}

    # Post a kickoff message so the human sees the run start. Use the
    # already-configured Slack client from slack_bolt's app.
    client = slack_app.client
    try:
        kick = client.chat_postMessage(
            channel=channel,
            text=(f"🤖 _cron task `{label}` starting "
                  f"({'plan-only' if mode == 'plan' else 'execute'})..._\n"
                  f"> {task[:400]}"),
        )
        thread_ts = kick.get("ts")
    except Exception as e:
        # Posting failure is fatal — without a thread we have nowhere to
        # report results. Surface the error so the cron alerts.
        return JSONResponse(
            {"error": f"slack post failed: {e}"}, status_code=502,
        )

    t = threading.Thread(
        target=_run_in_background,
        args=(task, channel, thread_ts, f"cron:{label}", client),
        kwargs={"mode": mode, "context": ctx},
        daemon=True,
    )
    t.start()

    return JSONResponse(
        {"ok": True, "label": label, "channel": channel, "thread_ts": thread_ts},
        status_code=202,
    )


@api.get("/healthz")
def healthz():
    return JSONResponse({
        "ok": True,
        "today_spend": safety.get_today_spend(),
        "budget_usd": safety.DAILY_API_BUDGET_USD,
        "cli_available": claude_runner._cli_available(),
        "cron_enabled": bool(WORKER_INTERNAL_SECRET),
    })


@api.get("/")
def root():
    return PlainTextResponse(
        "voyage-claude-worker — POST /slack/events | POST /internal/run-task"
    )


# ──────────────────────────────────────────────────────────────────────
#  HOTELDO SESSION HEARTBEAT
#
#  Background thread that keeps the Steel session for HotelDO warm by
#  re-touching the portal home every ~10 min. Captures the refreshed
#  session context and pushes it to Railway's HOTELDO_STEEL_CONTEXT_B64
#  env var so the next scraper run inherits live __cf_bm cookies. See
#  scripts/hoteldo_session_heartbeat.py for the standalone version and
#  the rationale (DataDome's 30-min cookie TTL → captcha re-prompt
#  cycle is the root cause this targets).
#
#  Disabled when HOTELDO_HEARTBEAT_INTERVAL_SEC=0 or unset. Default
#  interval 600 s. Lives in the same process as the FastAPI worker so
#  no extra Railway service to provision.
# ──────────────────────────────────────────────────────────────────────


def _heartbeat_loop() -> None:
    interval = int(os.environ.get("HOTELDO_HEARTBEAT_INTERVAL_SEC", "0") or "0")
    if interval <= 0:
        return
    # The heartbeat module lives outside the worker package; pull it in
    # via project-root sys.path. CWD is set by entrypoint.sh to the
    # voyage repo checkout, so a sys.path bump is enough.
    import sys
    from pathlib import Path
    project_root = Path(os.environ.get("WORKER_CWD") or os.getcwd()).resolve()
    if str(project_root) not in sys.path:
        sys.path.insert(0, str(project_root))
    try:
        from scripts.hoteldo_session_heartbeat import tick  # type: ignore
    except Exception as e:
        print(f"[heartbeat] cannot import tick: {type(e).__name__}: {e}",
              flush=True)
        return
    print(f"[heartbeat] starting; interval={interval}s", flush=True)
    consecutive_failures = 0
    while True:
        try:
            ok = tick()
        except Exception as e:
            print(f"[heartbeat] tick crashed: {type(e).__name__}: {e}",
                  flush=True)
            ok = False
        if ok:
            consecutive_failures = 0
        else:
            consecutive_failures += 1
            if consecutive_failures >= 3:
                print(
                    f"[heartbeat] {consecutive_failures} consecutive failures — "
                    "Steel session may need a manual refresh in the dashboard",
                    flush=True,
                )
        time.sleep(interval)


@api.on_event("startup")
def _start_heartbeat() -> None:
    """Launch the heartbeat in a daemon thread when the worker boots.
    Opt-in via HOTELDO_HEARTBEAT_INTERVAL_SEC (set to 600 to enable)."""
    interval = (os.environ.get("HOTELDO_HEARTBEAT_INTERVAL_SEC") or "").strip()
    if not interval or interval == "0":
        return
    t = threading.Thread(target=_heartbeat_loop, daemon=True, name="hd-heartbeat")
    t.start()
