# Claude Agent SDK — investigation outcome

**Status: NOT a fit for this project. No migration planned.**

Updated 2026-04-25 after reading the actual SDK README. Leaving this
file so future-us (or a future contributor) doesn't re-investigate
from scratch.

## What we assumed

That `claude-agent-sdk` (Python) was a generic tool-use loop helper —
something that would manage the `tool_use` / `tool_result` alternation,
token counting, streaming, etc. for any agent.

## What it actually is

A framework purpose-built for Claude-Code-style coding agents:

- **Async-first API** (`async for message in query(...)`).
- **Built-in tools** are `Read`, `Write`, `Bash`, `Edit`, etc. — meant
  for agents that edit source code.
- **Custom tools must be MCP servers** (`create_sdk_mcp_server`),
  which is heavier boilerplate than our direct `messages.create(...)`.
- **No documented per-turn model swapping** — our two-model routing
  (Haiku for nav, Sonnet for extraction) isn't first-class.
- **No documented token / cost tracking** — we'd keep our own
  budget guardrails anyway.

## Why this breaks for us

1. Our pipeline is 100% sync (Flask, Playwright sync API, Twilio
   webhook handlers). Migrating to async would require rewriting the
   scraper pipeline, which gains us nothing.
2. Our Computer Use + Playwright bridge is a direct function call.
   Wrapping it in an MCP server adds indirection with no upside.
3. Our two-model routing is our biggest cost lever. Giving that up
   would make every scrape 3-4x more expensive.
4. The features the SDK adds (streaming output, permission hooks,
   session checkpoints) aren't things our scraper needs.

## What we keep instead

`providers/computer_use_agent.py` — our own ~400-line implementation.
Already handles:
- Two-model routing (Haiku nav + Sonnet extract).
- Tool-based structured output via dedicated `return_results` tool.
- Budget guardrails (per-run + daily USD caps).
- Context trimming (stale screenshot pruning after 6 turns).
- Playwright-direct action translation.
- Graceful error handling on closed pages.

Total custom code is not much bigger than the SDK integration would
have been, and it fits our stack cleanly.

## Trigger to revisit

Revisit only if:
- Anthropic ships a **non-Claude-Code-oriented** agent SDK purpose-built
  for tool-use / Computer Use use cases.
- We start building actual Claude-Code-style coding agents on the side
  (unlikely for a travel-quotation product).
- A specific SDK feature becomes must-have — e.g., if they expose a
  standard API for session resume / checkpointing that our scraper
  genuinely needs.
