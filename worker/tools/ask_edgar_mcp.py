"""Stdio MCP server exposing one tool: `ask_edgar`.

Spawned by `claude --mcp-config <file>` with per-task env vars set by
worker/claude_runner.py (`SLACK_BOT_TOKEN`, `ASK_EDGAR_CHANNEL`,
`ASK_EDGAR_THREAD_TS`, `SLACK_ALLOWED_USERS`).

Behaviour of `ask_edgar(question, timeout_seconds)`:
  1. Post the question to the configured Slack channel/thread with a
     prominent emoji so the human notices.
  2. Poll `conversations.replies` (or `conversations.history` if no
     thread_ts is set) for a new message from a user that is allowed
     (i.e. listed in SLACK_ALLOWED_USERS, if set; otherwise any human).
  3. Return that user's reply text.
  4. If no reply arrives within `timeout_seconds`, return a string
     starting with `[ASK_EDGAR_TIMEOUT]` so the calling agent can
     decide whether to proceed with best judgment or stop.

Why direct JSON-RPC and not the `mcp` SDK: the SDK adds ~10 transitive
deps and we only need ~6 message types here. Keeping the worker
container lean.

Protocol reference: https://modelcontextprotocol.io/specification
"""
from __future__ import annotations

import json
import os
import sys
import time
from typing import Any

# slack_sdk is imported lazily inside _ask_edgar_impl so the MCP protocol
# layer (initialize / tools/list) can run without it — useful for smoke
# tests outside the worker container.


# ──────────────────────────────────────────────────────────────────────
#  Tool implementation
# ──────────────────────────────────────────────────────────────────────

POLL_INTERVAL_SEC = 5


def _allowed_users() -> set[str]:
    raw = os.environ.get("SLACK_ALLOWED_USERS", "")
    return {u.strip() for u in raw.split(",") if u.strip()}


def _ask_edgar_impl(question: str, timeout_seconds: int = 300) -> str:
    """The actual blocking call. Returns the human's reply text, or a
    `[ASK_EDGAR_TIMEOUT]`-prefixed string on timeout."""
    bot_token = os.environ.get("SLACK_BOT_TOKEN", "")
    channel = os.environ.get("ASK_EDGAR_CHANNEL", "")
    thread_ts = os.environ.get("ASK_EDGAR_THREAD_TS", "") or None

    if not bot_token:
        return "[ASK_EDGAR_ERROR] SLACK_BOT_TOKEN not set; cannot reach Slack."
    if not channel:
        return "[ASK_EDGAR_ERROR] ASK_EDGAR_CHANNEL not set; nowhere to post."

    try:
        from slack_sdk import WebClient
        from slack_sdk.errors import SlackApiError
    except ImportError as e:
        return f"[ASK_EDGAR_ERROR] slack_sdk not installed: {e}"

    client = WebClient(token=bot_token)
    allowed = _allowed_users()

    # Identify ourselves so we don't treat the bot's own posts as replies.
    try:
        bot_user_id = client.auth_test()["user_id"]
    except SlackApiError as e:
        return f"[ASK_EDGAR_ERROR] auth_test failed: {e.response.get('error', e)}"

    text = (
        ":raising_hand: *Voyage worker needs you*\n"
        f"{question}\n\n"
        f"_(Reply in this thread within {timeout_seconds}s. The agent is paused waiting.)_"
    )
    try:
        posted = client.chat_postMessage(channel=channel, text=text, thread_ts=thread_ts)
    except SlackApiError as e:
        return f"[ASK_EDGAR_ERROR] chat_postMessage failed: {e.response.get('error', e)}"
    bot_msg_ts = posted["ts"]

    # Determine the reply-polling target. If we posted into a thread, we
    # poll that thread's replies. If we posted at channel root, we poll
    # the channel history but anchored to our message's ts.
    poll_thread_ts = thread_ts or bot_msg_ts

    deadline = time.time() + max(30, int(timeout_seconds))
    seen: set[str] = set()
    seen.add(bot_msg_ts)

    while time.time() < deadline:
        try:
            resp = client.conversations_replies(
                channel=channel, ts=poll_thread_ts, oldest=bot_msg_ts, limit=50,
            )
            for m in resp.get("messages", []) or []:
                ts = m.get("ts")
                if not ts or ts in seen:
                    continue
                seen.add(ts)
                user = m.get("user") or ""
                if user == bot_user_id:
                    continue
                if not user:
                    # bot or app message without user attribution — skip
                    continue
                if allowed and user not in allowed:
                    # ignore replies from people not on the allowlist
                    continue
                reply = (m.get("text") or "").strip()
                if reply:
                    return reply
        except SlackApiError as e:
            # Transient Slack error — back off and try again
            err = e.response.get("error", str(e))
            # Don't spam: just sleep.
            sys.stderr.write(f"[ask_edgar] poll err: {err}\n")
        time.sleep(POLL_INTERVAL_SEC)

    return (
        f"[ASK_EDGAR_TIMEOUT] No reply received within {timeout_seconds} seconds. "
        "If you can proceed safely with best judgement, do so and note the assumption "
        "in your final summary. Otherwise stop and report what you needed."
    )


# ──────────────────────────────────────────────────────────────────────
#  MCP protocol (stdio JSON-RPC 2.0)
# ──────────────────────────────────────────────────────────────────────
# Minimal subset: initialize, notifications/initialized, tools/list, tools/call.
# Each request is a single line of JSON; each response is a single line of JSON.

PROTOCOL_VERSION = "2024-11-05"
SERVER_NAME = "voyage_ask_edgar"
SERVER_VERSION = "0.1.0"

TOOL_DEF = {
    "name": "ask_edgar",
    "description": (
        "Pause the current task to ask the human (Edgar) a question via Slack, "
        "then resume with their reply. Use this when you genuinely need human "
        "input you cannot produce on your own: a captcha challenge to solve, "
        "an ambiguous decision between two non-obvious paths, a missing "
        "credential, or confirmation before an irreversible action. Do NOT "
        "use it for trivia or when you can answer the question yourself by "
        "reading files / running commands. The tool posts your question to "
        "Slack and blocks until the human replies (or until timeout). The "
        "reply is returned as a plain string. If you receive a string "
        "starting with [ASK_EDGAR_TIMEOUT], no human replied — proceed with "
        "best judgement and note the assumption in your final summary."
    ),
    "inputSchema": {
        "type": "object",
        "properties": {
            "question": {
                "type": "string",
                "description": (
                    "What you want the human to answer. Be specific and short. "
                    "Include any URL, screenshot link, or context they need to "
                    "actually answer (e.g. the Steel session URL for a captcha)."
                ),
            },
            "timeout_seconds": {
                "type": "integer",
                "minimum": 30,
                "maximum": 1800,
                "default": 300,
                "description": "How long to wait for a reply before giving up.",
            },
        },
        "required": ["question"],
    },
}


def _send(obj: dict[str, Any]) -> None:
    sys.stdout.write(json.dumps(obj) + "\n")
    sys.stdout.flush()


def _result(req_id: Any, result: dict) -> None:
    _send({"jsonrpc": "2.0", "id": req_id, "result": result})


def _error(req_id: Any, code: int, message: str) -> None:
    _send({"jsonrpc": "2.0", "id": req_id, "error": {"code": code, "message": message}})


def _handle_request(req: dict) -> None:
    method = req.get("method", "")
    req_id = req.get("id")
    params = req.get("params") or {}

    if method == "initialize":
        _result(req_id, {
            "protocolVersion": PROTOCOL_VERSION,
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
        })
        return

    if method == "notifications/initialized":
        # Notification — no response.
        return

    if method == "tools/list":
        _result(req_id, {"tools": [TOOL_DEF]})
        return

    if method == "tools/call":
        name = params.get("name", "")
        args = params.get("arguments") or {}
        if name != "ask_edgar":
            _error(req_id, -32601, f"unknown tool: {name!r}")
            return
        question = (args.get("question") or "").strip()
        if not question:
            _error(req_id, -32602, "missing required argument: question")
            return
        timeout_seconds = int(args.get("timeout_seconds") or 300)
        try:
            answer = _ask_edgar_impl(question, timeout_seconds)
        except Exception as e:
            _error(req_id, -32000, f"ask_edgar crashed: {type(e).__name__}: {e}")
            return
        _result(req_id, {
            "content": [{"type": "text", "text": answer}],
            "isError": answer.startswith("[ASK_EDGAR_ERROR]"),
        })
        return

    # Unknown method — only error if it's a request (has id), notifications get ignored.
    if req_id is not None:
        _error(req_id, -32601, f"method not found: {method!r}")


def main() -> int:
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except json.JSONDecodeError as e:
            sys.stderr.write(f"[ask_edgar] bad JSON on stdin: {e}\n")
            continue
        try:
            _handle_request(req)
        except Exception as e:
            req_id = req.get("id")
            if req_id is not None:
                _error(req_id, -32000, f"internal error: {type(e).__name__}: {e}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
