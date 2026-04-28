# Voyage Claude Worker — Tier 3 automation

A Slack-driven Claude Code worker that takes tasks from Slack, runs them
through Claude Code (CLI-subprocess primarily, API fallback), and reports
back. The whole loop you've been doing manually — debug, fix, push,
deploy, verify — done autonomously while you're not at the terminal.

## Architecture

```
Slack message  →  worker/app.py (FastAPI + Slack Bolt)
                  ├─ ack Slack within 3s
                  ├─ enqueue task in background thread
                  └─ background thread:
                      ├─ safety gate: budget cap, allow-list check
                      ├─ claude_runner.run_task(task)
                      │   ├─ try CLI: subprocess `claude --print "<task>"`
                      │   │   uses Pro/Max via persisted ~/.claude/ auth
                      │   └─ fallback: Anthropic API ($5/day hard cap)
                      ├─ capture output, parse PR/diff/error
                      └─ post result back to Slack channel
```

## Tools the worker grants Claude

- **GitHub MCP**: open PR, request review, merge if CI green
- **Railway API**: read env vars, set env vars (allow-list only), redeploy
- **Postgres MCP**: read conversations DB, query saved supplier_results
- **Playwright MCP**: spawn a browser session for live scraper testing
- **Bash**: same shell access Claude Code has locally — guarded by hooks

## Hooks (safety guardrails)

- **PreToolUse**: blocks `git push --force`, env writes to billing keys,
  `rm -rf` outside repo, anything matching `safety.DENY_PATTERNS`.
- **PostToolUse**: appends every tool call to `worker/audit.log` and
  Postgres `worker_audit` table for review.

## Setup

### One-time, on your laptop
1. Install Claude Code: `npm install -g @anthropic-ai/claude-code`
2. Login: `claude login` — opens browser, authenticates with your Pro/Max account
3. Verify: `claude --print "say hi"` should work without prompting
4. Locate auth: `~/.claude/` (Mac/Linux) or `%USERPROFILE%\.claude\` (Windows)
5. We'll copy this directory into the Railway volume during deploy

### Slack workspace
1. slack.com/create — new workspace named "Voyage", channel `#dev`
2. api.slack.com/apps → Create New App → From scratch → "Voyage Claude"
3. Install to your workspace
4. OAuth scopes (Bot): `chat:write`, `app_mentions:read`, `channels:history`, `commands`
5. Event Subscriptions → enable → request URL: `https://your-railway-url/slack/events`
6. Subscribe to bot events: `app_mention`, `message.channels`
7. Copy Bot User OAuth Token (starts `xoxb-`) and Signing Secret

### Anthropic API (overflow)
1. console.anthropic.com → Billing → top up $20
2. API Keys → create "voyage-worker" key (starts `sk-ant-`)

### Railway deploy
1. Create new Railway service in same project as the Voyage backend
2. Set source to `vb_poc/worker/` directory
3. Add persistent volume mounted at `/root/.claude` (Railway → Service → Settings → Volumes → New)
4. Upload your local `~/.claude/` contents to that volume (one-time, can use `railway run` + scp or Railway's file browser)
5. Environment variables (set on Railway):
   ```
   SLACK_BOT_TOKEN=xoxb-...
   SLACK_SIGNING_SECRET=...
   ANTHROPIC_API_KEY=sk-ant-...        # overflow only
   GITHUB_TOKEN=ghp_...                 # for PR creation
   RAILWAY_API_TOKEN=...                # to manage the main Voyage service
   RAILWAY_PROJECT_ID=...
   RAILWAY_ENVIRONMENT_ID=...
   RAILWAY_SERVICE_ID=...               # the MAIN voyage service, not this worker
   DATABASE_PUBLIC_URL=postgresql://... # same as main service
   DAILY_API_BUDGET_USD=5               # overflow cap
   AUDIT_CHANNEL=#dev                   # Slack channel for results
   ```
6. Deploy. Update Slack app's request URL to the Railway-assigned URL.

### First-run smoke test
In your `#dev` channel: `@voyage-claude say hi`. Worker should ack, run a
zero-tool prompt, and reply within 5-10s. If that works, the loop is live.

## First real task — fix `dom_query` forcing

Once the smoke test works, the FIRST real Tier 3 task is exactly the
work that was queued from last night's HotelDO debug:

```
@voyage-claude In providers/computer_use_agent.py, the agent ignores
the dom_query tool — Haiku 4.5 keeps doing screenshot-based extraction
by habit. Fix: after turn 1 (initial screenshot), force tool_choice on
turn 2 to require dom_query. Specifically:
  - On turn 2 only, pass tool_choice={"type": "tool", "name": "dom_query"}
  - The agent should respond with a dom_query call (likely against
    .accommodation-cluster with no fields to preview the DOM)
  - From turn 3 onward go back to "auto" so the agent decides
After fix, run providers/computer_use_agent.py syntax check and open a PR.
```

If that works end-to-end (PR opened, CI passes, you 👍, auto-merge,
redeploy, smoke test verifies HotelDO returns real hotel names not
hallucinations), Tier 3 is real.

## Roadmap

- **Phase 0 (this README + scaffold)**: Slack message → Claude → reply.
- **Phase 1**: + GitHub PR creation + CI status reporting + auto-merge on green.
- **Phase 2**: + smoke test cron (5am daily) + auto-fix for selector breaks.
- **Phase 3**: + cookie auto-rotation + provider fingerprint escalation.
- **Phase 4**: + new-provider onboarding from a spec doc.
