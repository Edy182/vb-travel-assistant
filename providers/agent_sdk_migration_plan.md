# Claude Agent SDK — migration plan for `computer_use_agent.py`

Status: **not started**. Tracked here so we don't forget; execute when
we have 2+ portals on the agent pattern (Xiinbal + HotelDO) and the
custom loop becomes harder to maintain than the SDK would.

## What this replaces

`providers/computer_use_agent.py` currently hand-rolls:
- The conversation loop (`while turns < cap`) with tool_use / tool_result
  alternation.
- Per-turn token accounting via Anthropic's raw usage dict.
- Playwright-direct action translation.
- Context-trimming of stale screenshots.
- Error handling around closed pages / timeouts.

Anthropic ships `claude-agent-sdk` (Python) which gives all of the above
except the Playwright translation for free.

## Why we don't do it today

1. SDK not yet in `requirements.txt` — needs `pip install claude-agent-sdk`
   and a Railway requirements rebuild.
2. Our loop has a custom two-model routing pattern (Haiku for nav,
   Sonnet for extraction). SDK may or may not support that split
   natively — investigation needed. Worst case we keep the split as
   "SDK for nav, standalone client call for extraction."
3. The budget-guardrail + daily-spend tracker is our own invention; not
   sure SDK has an equivalent. We'd either keep our tracker or build a
   custom middleware if SDK supports that.
4. Still debugging the live flow — migrating mid-debug is a bad idea.
   Migrate after the current implementation is proven in shadow mode.

## Migration steps (when we get to it)

1. `pip install claude-agent-sdk` → commit to `requirements.txt`.
2. Rewrite `ComputerUseAgent.run` as an SDK `Agent` subclass:
   - System prompt → SDK's `instructions` arg.
   - Computer tool → register via SDK's tool decorator.
   - Our `_execute_action` stays — it's the Playwright bridge and has
     nothing to do with Anthropic's SDK.
   - Budget guardrails → SDK middleware hook (check if exists;
     otherwise wrap `agent.run` with our own check).
3. Keep `_extract` as a standalone `client.beta.messages.create` call —
   single-shot, doesn't need the agent loop.
4. Context trimming: SDK may expose a `context_strategy` param that
   does this natively; if so, delete our `_prune_stale_screenshots`.
5. Test against the fixture suite (see `scripts/replay_agent_fixture.py`).
   If replay outputs match pre-migration, ship.

## Expected impact

- Code line count: ~300 → ~150 in `computer_use_agent.py`.
- New features we get for free: streaming output, native checkpoint /
  resume, per-session token telemetry, better error messages.
- Cost: same (we're not changing models or prompts).
- Risk: SDK quirks we haven't discovered yet. Keep the old file in the
  repo under `.deprecated/` until we've run 50+ production scrapes on
  the new path.

## Decision trigger

Move this out of "plan" status when any of:
- We're onboarding a 3rd portal and the repetition is obvious.
- Anthropic releases an SDK feature we want (e.g. better Computer Use
  tracing, native context management).
- Custom loop causes a specific bug SDK wouldn't have.
