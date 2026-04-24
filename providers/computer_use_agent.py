"""Claude Computer Use agent runner — generic, reusable.

A bounded agent loop that drives a Playwright Page via Claude's
Computer Use tool. Designed to replace hand-rolled DOM scrapers for
portals whose UI churns too fast to maintain bespoke code.

Architecture:
  - Two-model routing: Haiku 4.5 drives navigation (clicks, typing,
    scrolling) because most actions are simple and Haiku is ~4x cheaper.
    Sonnet 4.6 runs only the final extraction turn (reading the
    results page into a structured JSON schema).
  - Hard caps on turns and USD spend — runaway agent cost is the #1
    foot-gun of this architecture; we refuse to let it happen.
  - Action execution via Playwright directly, not Steel's helper API.
    Decouples us from Steel so we can swap the browser layer (Surfsky,
    Browserbase, self-hosted Camoufox) without rewriting the agent.

Usage:
  agent = ComputerUseAgent(page, viewport=(1280, 768))
  result = agent.run(
      task="Find the cheapest all-inclusive package to Cancún...",
      extraction_schema={"hotels": [{"name": "string", "price_mxn": "number", ...}]},
      max_turns=25,
      budget_usd=0.50,
  )
  # result.data -> matches schema, or None if agent gave up
  # result.turns_used, result.cost_usd, result.traces -> telemetry

Env:
  ANTHROPIC_API_KEY             required
  AGENT_HAIKU_MODEL             override (default claude-haiku-4-5)
  AGENT_SONNET_MODEL            override (default claude-sonnet-4-6)
  AGENT_MAX_TURNS               hard per-run cap (default 30)
  AGENT_DAILY_BUDGET_USD        cumulative daily ceiling for dev safety
  AGENT_SCREENSHOT_WIDTH        default 1280
  AGENT_SCREENSHOT_HEIGHT       default 768
"""

from __future__ import annotations

import base64
import json
import os
import time
from dataclasses import dataclass, field
from typing import Any, Optional

import anthropic


# Per-1M-token prices (USD) — update when Anthropic's pricing shifts.
# Haiku is the nav default; Sonnet is the extraction specialist.
_PRICING = {
    "claude-haiku-4-5":   {"input": 0.80, "output": 4.00,  "cache_read": 0.08},
    "claude-sonnet-4-6":  {"input": 3.00, "output": 15.00, "cache_read": 0.30},
    "claude-opus-4-7":    {"input": 15.0, "output": 75.00, "cache_read": 1.50},
}

# Computer Use tool spec. Haiku 4.5 only supports the 2025-01-24
# tool version; the newer 2025-11-24 is Sonnet-only. We use the
# older tool universally so the same agent loop works with both models
# (nav=Haiku, extract=Sonnet). Update paired tool+beta if Anthropic
# ships a version both models support.
_COMPUTER_TOOL_TYPE = "computer_20250124"
_COMPUTER_BETA = "computer-use-2025-01-24"


@dataclass
class AgentResult:
    """Structured outcome of one agent run."""
    ok: bool
    data: Optional[dict] = None
    message: str = ""
    turns_used: int = 0
    cost_usd: float = 0.0
    traces: list[dict] = field(default_factory=list)  # per-turn audit log


class BudgetExceeded(Exception):
    """Raised when cumulative daily spend crosses AGENT_DAILY_BUDGET_USD.
    The agent loop itself refuses to continue; callers decide whether to
    re-raise or degrade gracefully."""


# Module-level daily spend tracker. Simple in-memory counter keyed by
# YYYY-MM-DD. Resets on process restart — good enough for dev guardrails;
# production would use Redis or a DB row.
_DAILY_SPEND: dict[str, float] = {}


def _today() -> str:
    import datetime as _dt
    return _dt.datetime.utcnow().strftime("%Y-%m-%d")


def _record_spend(usd: float) -> None:
    d = _today()
    _DAILY_SPEND[d] = _DAILY_SPEND.get(d, 0.0) + usd
    cap_raw = os.getenv("AGENT_DAILY_BUDGET_USD", "").strip()
    if cap_raw:
        try:
            cap = float(cap_raw)
            if _DAILY_SPEND[d] > cap:
                raise BudgetExceeded(
                    f"Agent daily spend ${_DAILY_SPEND[d]:.2f} exceeded "
                    f"AGENT_DAILY_BUDGET_USD=${cap:.2f}"
                )
        except ValueError:
            pass


def _token_cost(model: str, usage: dict) -> float:
    """Compute USD cost from Anthropic's usage dict for a single turn."""
    price = _PRICING.get(model, {"input": 3.0, "output": 15.0, "cache_read": 0.30})
    fresh_in = usage.get("input_tokens", 0) or 0
    cached_in = usage.get("cache_read_input_tokens", 0) or 0
    out = usage.get("output_tokens", 0) or 0
    return (
        fresh_in * price["input"] / 1_000_000
        + cached_in * price["cache_read"] / 1_000_000
        + out * price["output"] / 1_000_000
    )


def _screenshot(page, width: int, height: int) -> str:
    """Take a screenshot sized to the agent's declared viewport and
    return it as base64 PNG. We let Playwright handle DPR-aware
    rendering; Claude's Computer Use tool expects pixel coordinates
    matching the screenshot's dimensions."""
    png = page.screenshot(full_page=False, type="png")
    return base64.b64encode(png).decode("ascii")


def _execute_action(page, action: dict) -> None:
    """Translate a Claude Computer Use tool_use block into Playwright
    calls. Supports the core verbs we need; unknown verbs raise so we
    notice drift early instead of silently no-op'ing."""
    verb = action.get("action")
    coord = action.get("coordinate")  # [x, y]
    text = action.get("text")
    if verb == "screenshot":
        return  # caller will re-screenshot at end of loop
    if verb in ("left_click", "click"):
        if not coord:
            return
        page.mouse.click(coord[0], coord[1])
        return
    if verb == "double_click":
        if coord:
            page.mouse.dblclick(coord[0], coord[1])
        return
    if verb == "right_click":
        if coord:
            page.mouse.click(coord[0], coord[1], button="right")
        return
    if verb == "mouse_move":
        if coord:
            page.mouse.move(coord[0], coord[1])
        return
    if verb == "type":
        if text:
            page.keyboard.type(text, delay=25)
        return
    if verb == "key":
        # Claude sends xdotool-style key names; Playwright uses a slightly
        # different vocabulary. Map the common ones.
        mapping = {"Return": "Enter", "Page_Down": "PageDown",
                   "Page_Up": "PageUp", "Escape": "Escape"}
        key = mapping.get(text or "", text or "")
        if key:
            page.keyboard.press(key)
        return
    if verb == "scroll":
        direction = action.get("scroll_direction", "down")
        amount = int(action.get("scroll_amount", 3)) * 120
        dx, dy = 0, 0
        if direction == "down": dy = amount
        elif direction == "up": dy = -amount
        elif direction == "right": dx = amount
        elif direction == "left": dx = -amount
        if coord:
            page.mouse.move(coord[0], coord[1])
        page.mouse.wheel(dx, dy)
        return
    if verb == "wait":
        time.sleep(float(action.get("duration", 1)))
        return
    raise NotImplementedError(f"Computer Use verb not handled: {verb!r}")


class ComputerUseAgent:
    """Run one task against one Playwright page. Instances are single-
    use — construct per scrape, discard after run()."""

    def __init__(
        self,
        page,
        *,
        viewport: tuple[int, int] = (1280, 768),
        nav_model: Optional[str] = None,
        extract_model: Optional[str] = None,
        client: Optional[anthropic.Anthropic] = None,
    ):
        self.page = page
        self.viewport = viewport
        self.nav_model = nav_model or os.getenv("AGENT_HAIKU_MODEL", "claude-haiku-4-5")
        self.extract_model = extract_model or os.getenv("AGENT_SONNET_MODEL", "claude-sonnet-4-6")
        self.client = client or anthropic.Anthropic()
        self._tools = [{
            "type": _COMPUTER_TOOL_TYPE,
            "name": "computer",
            "display_width_px": viewport[0],
            "display_height_px": viewport[1],
            "display_number": 1,
        }]
        self._traces: list[dict] = []
        self._cost: float = 0.0

    def _call_claude(
        self,
        model: str,
        system: str,
        messages: list[dict],
        max_tokens: int = 2048,
    ):
        resp = self.client.beta.messages.create(
            model=model,
            max_tokens=max_tokens,
            system=[{"type": "text", "text": system,
                     "cache_control": {"type": "ephemeral"}}],
            messages=messages,
            tools=self._tools,
            betas=[_COMPUTER_BETA],
        )
        usage = {
            "input_tokens": getattr(resp.usage, "input_tokens", 0),
            "cache_read_input_tokens": getattr(resp.usage, "cache_read_input_tokens", 0),
            "output_tokens": getattr(resp.usage, "output_tokens", 0),
        }
        turn_cost = _token_cost(model, usage)
        self._cost += turn_cost
        _record_spend(turn_cost)
        return resp, turn_cost

    def run(
        self,
        task: str,
        *,
        extraction_schema: Optional[dict] = None,
        max_turns: Optional[int] = None,
        budget_usd: float = 1.0,
    ) -> AgentResult:
        """Drive the page toward the task goal. When the agent decides
        it has the answer it returns a tool_use=None text block; we
        then (optionally) run one Sonnet extraction turn against the
        final screenshot to produce the structured `extraction_schema`.
        """
        cap = max_turns or int(os.getenv("AGENT_MAX_TURNS", "30"))
        system = (
            "You are a browser-automation agent. Your job is to complete "
            "a specific task on the current web page using the computer "
            "tool. Always wait for the page to finish loading before "
            "acting. Do not navigate to unrelated URLs. When the task is "
            "complete, respond with a short text summary and STOP "
            "issuing tool calls."
        )
        # Prime the first turn with the task and an initial screenshot.
        ss = _screenshot(self.page, *self.viewport)
        messages: list[dict] = [{
            "role": "user",
            "content": [
                {"type": "text", "text": task},
                {"type": "image", "source": {
                    "type": "base64", "media_type": "image/png", "data": ss
                }},
            ],
        }]

        turns = 0
        while turns < cap:
            turns += 1
            resp, turn_cost = self._call_claude(self.nav_model, system, messages)
            if self._cost > budget_usd:
                return AgentResult(ok=False, message=f"Budget ${budget_usd:.2f} exceeded at turn {turns}",
                                   turns_used=turns, cost_usd=self._cost, traces=self._traces)
            actions = [b for b in resp.content if getattr(b, "type", "") == "tool_use"]
            if not actions:
                # Agent decided it's done — finalize.
                final_text = next(
                    (b.text for b in resp.content if getattr(b, "type", "") == "text"),
                    "",
                )
                if extraction_schema is not None:
                    data = self._extract(final_text, extraction_schema, system)
                else:
                    data = {"summary": final_text}
                return AgentResult(ok=True, data=data, message=final_text,
                                   turns_used=turns, cost_usd=self._cost, traces=self._traces)
            # Execute each tool_use, re-screenshot, feed result back.
            messages.append({"role": "assistant", "content": [b.model_dump() for b in resp.content]})
            tool_results = []
            for a in actions:
                self._traces.append({"turn": turns, "action": a.input.get("action"), "coord": a.input.get("coordinate")})
                try:
                    _execute_action(self.page, a.input)
                except NotImplementedError as e:
                    tool_results.append({"type": "tool_result", "tool_use_id": a.id,
                                         "content": [{"type": "text", "text": str(e)}],
                                         "is_error": True})
                    continue
                except Exception as e:
                    # Page could have been closed by a navigation, Steel
                    # session timed out, network hiccup, etc. Tell the
                    # agent so it can try another approach instead of
                    # aborting the whole scrape.
                    msg = f"Action failed: {type(e).__name__}: {e}"
                    tool_results.append({"type": "tool_result", "tool_use_id": a.id,
                                         "content": [{"type": "text", "text": msg}],
                                         "is_error": True})
                    # If the page is gone we can't screenshot either,
                    # so bail the loop with a structured error.
                    if "has been closed" in str(e) or "Target closed" in str(e):
                        return AgentResult(
                            ok=False,
                            message=f"Browser context closed on turn {turns} ({e})",
                            turns_used=turns, cost_usd=self._cost, traces=self._traces,
                        )
                    continue
                # Small settle + screenshot back.
                time.sleep(0.4)
                try:
                    shot = _screenshot(self.page, *self.viewport)
                    tool_results.append({
                        "type": "tool_result",
                        "tool_use_id": a.id,
                        "content": [{"type": "image",
                                     "source": {"type": "base64",
                                                "media_type": "image/png",
                                                "data": shot}}],
                    })
                except Exception as e:
                    if "has been closed" in str(e) or "Target closed" in str(e):
                        return AgentResult(
                            ok=False,
                            message=f"Screenshot failed — context closed on turn {turns}",
                            turns_used=turns, cost_usd=self._cost, traces=self._traces,
                        )
                    tool_results.append({"type": "tool_result", "tool_use_id": a.id,
                                         "content": [{"type": "text",
                                                      "text": f"Screenshot failed: {e}"}],
                                         "is_error": True})
            messages.append({"role": "user", "content": tool_results})
        return AgentResult(ok=False, message=f"Hit max_turns={cap} without completing",
                           turns_used=turns, cost_usd=self._cost, traces=self._traces)

    def _extract(self, agent_summary: str, schema: dict, base_system: str) -> dict:
        """One-shot extraction: take the current page's screenshot +
        the nav agent's summary, ask Sonnet to produce structured data
        matching `schema`. Kept separate so navigation runs on Haiku
        but extraction uses the better reasoning model."""
        ss = _screenshot(self.page, *self.viewport)
        system = (
            base_system
            + "\n\nExtraction task: inspect the screenshot and the "
              "agent's summary, then produce a JSON object matching "
              "EXACTLY this schema:\n"
            + json.dumps(schema, indent=2)
            + "\n\nReply with ONLY the JSON object — no prose, no "
              "markdown fences."
        )
        resp, _ = self._call_claude(
            self.extract_model,
            system,
            [{"role": "user", "content": [
                {"type": "text", "text": f"Agent summary: {agent_summary}"},
                {"type": "image", "source": {"type": "base64",
                                             "media_type": "image/png",
                                             "data": ss}},
            ]}],
            max_tokens=4096,
        )
        text = next((b.text for b in resp.content if getattr(b, "type", "") == "text"), "").strip()
        # Be tolerant of occasional ```json fences even though we asked for none.
        if text.startswith("```"):
            text = text.strip("`").split("\n", 1)[-1].rsplit("```", 1)[0]
        try:
            return json.loads(text)
        except Exception as e:
            return {"_extract_error": str(e), "_raw": text[:500]}
