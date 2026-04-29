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


def _screenshot_full(page) -> tuple[str, str]:
    """Full-page screenshot for the extraction step. Captures every
    rendered card in the document, not just the viewport — without it,
    extraction sees only ~3 hotel cards (whatever was on screen when
    the nav loop ended) even though 20+ may exist below the fold.

    Returns (base64, media_type). PNG full-pages of 30+ hotel results
    can hit 5+ MB and blow Anthropic's 5 MB image limit, so we use
    JPEG quality=70 — typically 5-10x smaller, lossy but the model
    still reads card text fine. If JPEG is still too big, drop quality
    further; only fall back to viewport-only screenshot as a last resort."""
    for q in (70, 50, 35):
        img = page.screenshot(full_page=True, type="jpeg", quality=q)
        if len(img) < 5 * 1024 * 1024 - 50_000:  # 50KB headroom for base64 padding
            return base64.b64encode(img).decode("ascii"), "image/jpeg"
    # Last resort: viewport-only PNG (small enough by definition)
    img = page.screenshot(full_page=False, type="png")
    return base64.b64encode(img).decode("ascii"), "image/png"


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
        # Default extraction to Haiku — offline batch test against today's
        # 6 HotelDO fixtures showed Haiku 4.5 produces identical hotel
        # names + flight times + airlines as Sonnet 4.5/4.6 for 3.8x less
        # cost. Override with AGENT_EXTRACT_MODEL or AGENT_SONNET_MODEL
        # if a portal needs the bigger model.
        self.extract_model = (
            extract_model
            or os.getenv("AGENT_EXTRACT_MODEL")
            or os.getenv("AGENT_SONNET_MODEL")
            or "claude-haiku-4-5"
        )
        self.client = client or anthropic.Anthropic()
        self._tools = [
            {
                "type": _COMPUTER_TOOL_TYPE,
                "name": "computer",
                "display_width_px": viewport[0],
                "display_height_px": viewport[1],
                "display_number": 1,
            },
            # dom_query lets the agent extract structured data DIRECTLY
            # from the live DOM instead of guessing from pixels. Vision
            # LLMs hallucinate plausible-looking entries when screenshots
            # are partial or noisy — the DOM is the only authoritative
            # source for "is this hotel name actually on the page?". Use
            # the computer tool for NAVIGATION (clicks, scrolls), use
            # dom_query for EXTRACTION (names, prices, times). Combining
            # both removes the structured-output hallucination class.
            {
                "name": "dom_query",
                "description": (
                    "Extract structured data from the live DOM via CSS selectors. "
                    "Use this INSTEAD of reading hotel/flight/price data from screenshots — "
                    "screenshots can miss content or invent it; the DOM is authoritative. "
                    "Call this for ALL data extraction; only use screenshots to decide "
                    "what to click or where to scroll. "
                    "Example: dom_query(selector='.accommodation-cluster', "
                    "fields={'name': '.cluster-name h3', 'price': '.cluster-price', 'stars': '.stars-count', 'image': 'img@src'}, limit=20)"
                ),
                "input_schema": {
                    "type": "object",
                    "properties": {
                        "selector": {
                            "type": "string",
                            "description": "CSS selector for the container elements (one per record).",
                        },
                        "fields": {
                            "type": "object",
                            "description": (
                                "Map of output field name → extraction spec. "
                                "Specs: a CSS sub-selector picks an inner element and reads its innerText "
                                "(e.g. '.price-tag'). Append '@attr' to read an attribute (e.g. 'img@src'). "
                                "Use 'self.text' to read the container's own text, 'self.html' for outerHTML, "
                                "'attr:NAME' to read the container's attribute."
                            ),
                            "additionalProperties": {"type": "string"},
                        },
                        "limit": {
                            "type": "integer",
                            "description": "Max elements to return (default 50).",
                            "default": 50,
                        },
                    },
                    "required": ["selector"],
                },
            },
        ]
        self._traces: list[dict] = []
        self._cost: float = 0.0

    def _dom_query(self, params: dict) -> str:
        """Run a CSS-selector query against the page DOM and return the
        extracted data as JSON text. The agent calls this to read real
        page data instead of guessing from screenshots. Truncates over-
        large responses so a runaway query can't blow the context."""
        selector = (params.get("selector") or "").strip()
        fields = params.get("fields") or {}
        limit = int(params.get("limit") or 50)
        if not selector:
            return json.dumps({"error": "selector is required"})
        js = r"""(args) => {
            const els = Array.from(document.querySelectorAll(args.selector)).slice(0, args.limit);
            const fields = args.fields || {};
            const fieldNames = Object.keys(fields);
            return els.map(el => {
                const out = {};
                if (fieldNames.length === 0) {
                    // No fields specified — return innerText preview so
                    // the agent can pick selectors based on what's there.
                    out._text = (el.innerText || el.textContent || '').replace(/\s+/g, ' ').trim().slice(0, 240);
                    return out;
                }
                for (const [name, spec] of Object.entries(fields)) {
                    let val = '';
                    try {
                        if (!spec || spec === 'self.text' || spec === '.') {
                            val = (el.innerText || el.textContent || '').replace(/\s+/g, ' ').trim();
                        } else if (spec === 'self.html') {
                            val = (el.outerHTML || '').slice(0, 2000);
                        } else if (spec.startsWith('attr:')) {
                            val = el.getAttribute(spec.slice(5)) || '';
                        } else if (spec.includes('@')) {
                            const at = spec.lastIndexOf('@');
                            const sel = spec.slice(0, at);
                            const attr = spec.slice(at + 1);
                            const sub = sel ? el.querySelector(sel) : el;
                            val = sub ? (sub.getAttribute(attr) || '') : '';
                        } else {
                            const sub = el.querySelector(spec);
                            val = sub ? (sub.innerText || sub.textContent || '').replace(/\s+/g, ' ').trim() : '';
                        }
                    } catch (e) { val = '<err: ' + (e.message || e) + '>'; }
                    out[name] = val;
                }
                return out;
            });
        }"""
        try:
            result = self.page.evaluate(
                js, {"selector": selector, "fields": fields, "limit": limit}
            )
        except Exception as e:
            return json.dumps({"error": f"page.evaluate failed: {type(e).__name__}: {e}"})
        try:
            payload = json.dumps({"selector": selector, "count": len(result), "rows": result}, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"error": f"json.dumps failed: {e}"})
        # Cap response at 60 KB so a fat dump doesn't kill the context
        # window or token budget. The agent can re-query with stricter
        # fields or a tighter limit if it needs more.
        if len(payload) > 60_000:
            truncated = result[: max(1, len(result) // 2)]
            payload = json.dumps({
                "selector": selector,
                "count": len(result),
                "rows": truncated,
                "_truncated": True,
                "_hint": "Response capped at 60KB. Re-query with tighter fields or smaller limit.",
            }, ensure_ascii=False)
        print(
            f"[Agent] dom_query selector={selector!r} fields={list(fields.keys())} limit={limit} → {len(result)} elements ({len(payload)} bytes)",
            flush=True,
        )
        return payload

    @staticmethod
    def _prune_stale_screenshots(messages: list[dict], keep_full: int) -> None:
        """Replace screenshot tool_results in OLD user messages with a
        text stub ('[screenshot omitted to save tokens]'). Keeps the
        action trace intact so Claude remembers what it did, but stops
        us from re-paying for 25 turns of stale PNGs on turn 26.

        Mutates `messages` in place. Safe to call every turn — it's
        idempotent once a message has been pruned."""
        # Find indices of user-role messages carrying tool_results.
        tool_result_indices = [
            i for i, m in enumerate(messages)
            if m.get("role") == "user"
            and isinstance(m.get("content"), list)
            and any(isinstance(c, dict) and c.get("type") == "tool_result"
                    for c in m["content"])
        ]
        if len(tool_result_indices) <= keep_full:
            return
        stale = tool_result_indices[:-keep_full]
        for idx in stale:
            for c in messages[idx]["content"]:
                if not (isinstance(c, dict) and c.get("type") == "tool_result"):
                    continue
                # Already pruned? content will be a single text block.
                cc = c.get("content")
                if isinstance(cc, list) and len(cc) == 1 and cc[0].get("type") == "text":
                    continue
                c["content"] = [{"type": "text",
                                 "text": "[screenshot omitted — turn older than "
                                         f"keep_full={keep_full}]"}]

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
        extract_dom_selector: Optional[str] = None,
    ) -> AgentResult:
        """Drive the page toward the task goal. When the agent decides
        it has the answer it returns a tool_use=None text block; we
        then (optionally) run one extraction turn to produce the
        structured `extraction_schema`.

        extract_dom_selector: if set, run a dom_query against this CSS
        selector immediately before the extraction turn. The resulting
        DOM JSON is passed to _extract() so the model reads structured
        data rather than guessing from pixels. Use this for any portal
        where card-level data lives in a stable CSS class — it eliminates
        hallucination of hotel names / prices from noisy screenshots.
        """
        cap = max_turns or int(os.getenv("AGENT_MAX_TURNS", "30"))
        print(f"[Agent] run start cap={cap} budget=${budget_usd:.2f} task={task[:120]!r}", flush=True)
        try:
            print(f"[Agent] start url={self.page.url}", flush=True)
        except Exception:
            pass
        system = (
            "You are a browser-automation agent with TWO tools:\n"
            "  • computer — for NAVIGATION (clicks, scrolls, typing, key presses, screenshots). "
            "Use this to DECIDE what to do based on what you see.\n"
            "  • dom_query — for EXTRACTING DATA from the page. Returns real JSON "
            "from the live DOM via CSS selectors.\n\n"
            "CRITICAL RULE: Never extract structured data (hotel names, prices, flight "
            "times, room types, anything that goes into the final result) from screenshots. "
            "Screenshots can be partially-rendered, contain shadows/skeletons, or just be "
            "wrong, and you will hallucinate plausible-looking data. ALWAYS use dom_query "
            "for extraction. If the DOM doesn't contain something, that means it isn't on "
            "the page — do not invent it.\n\n"
            "Workflow:\n"
            "  1. Take a screenshot to see the page.\n"
            "  2. Use the computer tool for navigation (apply filters, scroll for more results, click 'Cambiar vuelo', etc).\n"
            "  3. Use dom_query to read the actual hotel/flight data once the page is in the right state. "
            "Try a broad selector first (e.g. '.accommodation-cluster' returning innerText preview), then refine.\n"
            "  4. When you have the data you need, respond with a short text summary and STOP issuing tool calls.\n\n"
            "Always wait for the page to finish loading before acting. Do not navigate to unrelated URLs."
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
        # How many recent turns' tool_results we keep in full (screenshots
        # intact). Older ones get replaced with a short text placeholder
        # so Claude remembers the action it took but we don't pay for
        # the stale screenshot. Screenshots are 1.5k-3k tokens each;
        # this alone can cut 30-turn-loop cost by ~50%.
        keep_full = int(os.getenv("AGENT_KEEP_FULL_TURNS", "6"))
        while turns < cap:
            turns += 1
            self._prune_stale_screenshots(messages, keep_full)
            resp, turn_cost = self._call_claude(self.nav_model, system, messages)
            if self._cost > budget_usd:
                print(f"[Agent] BUDGET EXCEEDED ${self._cost:.4f} > ${budget_usd:.2f} at turn {turns}", flush=True)
                return AgentResult(ok=False, message=f"Budget ${budget_usd:.2f} exceeded at turn {turns}",
                                   turns_used=turns, cost_usd=self._cost, traces=self._traces)
            actions = [b for b in resp.content if getattr(b, "type", "") == "tool_use"]
            if not actions:
                # Agent decided it's done — finalize.
                final_text = next(
                    (b.text for b in resp.content if getattr(b, "type", "") == "text"),
                    "",
                )
                print(f"[Agent] turn {turns} agent stopped (no tool_use). final_text={final_text[:200]!r}", flush=True)
                if extraction_schema is not None:
                    dom_data = None
                    if extract_dom_selector:
                        try:
                            dom_data = self._dom_query({"selector": extract_dom_selector})
                            parsed = json.loads(dom_data)
                            print(f"[Agent] pre-extract dom_query selector={extract_dom_selector!r} → {parsed.get('count', '?')} elements", flush=True)
                        except Exception as _dq_e:
                            print(f"[Agent] pre-extract dom_query failed: {_dq_e}", flush=True)
                    data = self._extract(final_text, extraction_schema, system, dom_data=dom_data)
                    n_hotels = len((data or {}).get("hotels", []) or []) if isinstance(data, dict) else 0
                    auth_failed = bool((data or {}).get("authentication_failed")) if isinstance(data, dict) else False
                    no_inv = (data or {}).get("no_inventory_reason", "") if isinstance(data, dict) else ""
                    print(f"[Agent] extract done hotels={n_hotels} auth_failed={auth_failed} no_inventory={no_inv[:120]!r}", flush=True)
                else:
                    data = {"summary": final_text}
                print(f"[Agent] DONE turns={turns} cost=${self._cost:.4f}", flush=True)
                return AgentResult(ok=True, data=data, message=final_text,
                                   turns_used=turns, cost_usd=self._cost, traces=self._traces)
            # Execute each tool_use, re-screenshot, feed result back.
            messages.append({"role": "assistant", "content": [b.model_dump() for b in resp.content]})
            # One-line per-turn summary so we can see the agent's path in
            # Railway logs without it flooding. Print BEFORE executing so
            # if a turn hangs we know the last attempted action.
            actions_summary = ", ".join(
                f"{a.input.get('action', '?')}({a.input.get('coordinate') or a.input.get('text') or ''})"[:60]
                for a in actions
            )
            try:
                cur_url = self.page.url
            except Exception:
                cur_url = "?"
            print(f"[Agent] turn {turns}/{cap} cost=${self._cost:.3f} actions=[{actions_summary[:160]}] url={cur_url[:80]}", flush=True)
            tool_results = []
            for a in actions:
                # dom_query is a return-value tool — extract real DOM
                # data and put it in the tool_result as text. No
                # screenshot capture for this branch (the agent doesn't
                # need to see anything; it just needs the data back).
                tool_name = getattr(a, "name", "")
                if tool_name == "dom_query":
                    self._traces.append({"turn": turns, "action": "dom_query",
                                         "selector": a.input.get("selector")})
                    try:
                        payload = self._dom_query(a.input)
                        tool_results.append({
                            "type": "tool_result",
                            "tool_use_id": a.id,
                            "content": [{"type": "text", "text": payload}],
                        })
                    except Exception as e:
                        tool_results.append({
                            "type": "tool_result",
                            "tool_use_id": a.id,
                            "content": [{"type": "text",
                                         "text": f"dom_query crashed: {type(e).__name__}: {e}"}],
                            "is_error": True,
                        })
                    continue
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
                        print(f"[Agent] FATAL browser closed on turn {turns}: {e}", flush=True)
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
        # Nav timed out, but the current page often has extractable data
        # (the agent was stuck in scroll/click loops, not because results
        # were missing). Force-extract from the final screenshot so a
        # noisy navigation still produces a usable answer.
        print(f"[Agent] HIT MAX_TURNS={cap} cost=${self._cost:.4f} — attempting force-extract", flush=True)
        if extraction_schema is not None:
            try:
                dom_data = None
                if extract_dom_selector:
                    try:
                        dom_data = self._dom_query({"selector": extract_dom_selector})
                        parsed = json.loads(dom_data)
                        print(f"[Agent] pre-force-extract dom_query selector={extract_dom_selector!r} → {parsed.get('count', '?')} elements", flush=True)
                    except Exception as _dq_e:
                        print(f"[Agent] pre-force-extract dom_query failed: {_dq_e}", flush=True)
                data = self._extract(
                    f"Navigation timed out at turn {cap}; extracting from current page state.",
                    extraction_schema, system, dom_data=dom_data,
                )
                n_hotels = len((data or {}).get("hotels", []) or []) if isinstance(data, dict) else 0
                print(f"[Agent] force-extract done hotels={n_hotels}", flush=True)
                return AgentResult(
                    ok=True, data=data,
                    message=f"Hit max_turns={cap}; force-extracted from final page",
                    turns_used=turns, cost_usd=self._cost, traces=self._traces,
                )
            except Exception as e:
                return AgentResult(
                    ok=False,
                    message=f"Hit max_turns={cap}; force-extract failed: {e}",
                    turns_used=turns, cost_usd=self._cost, traces=self._traces,
                )
        return AgentResult(ok=False, message=f"Hit max_turns={cap} without completing",
                           turns_used=turns, cost_usd=self._cost, traces=self._traces)

    def _extract(self, agent_summary: str, schema: dict, base_system: str,
                 dom_data: Optional[str] = None) -> dict:
        """Structured extraction via a dedicated tool.

        Instead of asking Claude for JSON in text and parsing it
        (failure-prone: markdown fences, stray explanations, truncated
        strings), we register a `return_results` tool whose input
        schema IS our extraction schema. Claude's tool_use output is
        guaranteed-valid JSON against that schema — the API won't
        accept malformed input. One less parse failure mode.

        dom_data: pre-fetched DOM JSON from _dom_query. When provided,
        it is the authoritative source for card-level data (names, prices,
        stars). The screenshot is still included for context that lives
        outside the card selector (e.g. the locked flight bar at the top
        of HotelDO's results page).
        """
        # Full-page screenshot so we capture all cards in the document,
        # not just the ~3 visible in the viewport when the loop ended.
        try:
            ss, ss_media = _screenshot_full(self.page)
        except Exception:
            ss = _screenshot(self.page, *self.viewport)
            ss_media = "image/png"
        if dom_data:
            extraction_hint = (
                "DOM card data is provided below — treat it as the "
                "authoritative source for hotel names, prices, stars, and board. "
                "Do NOT read those fields from the screenshot. "
                "Use the screenshot ONLY for data that is outside the card "
                "selector (e.g. the locked top-of-page flight bar). "
                "Call the `return_results` tool with your answer. "
                "Do NOT emit free-form text — only call the tool."
            )
        else:
            extraction_hint = (
                "The screenshot is a FULL-PAGE capture — scroll mentally "
                "from top to bottom and extract every hotel card you see, "
                "not just the first few. "
                "Call the `return_results` tool with your answer. "
                "Do NOT emit free-form text — only call the tool."
            )
        system = base_system + "\n\n" + extraction_hint
        return_tool = {
            "name": "return_results",
            "description": (
                "Return the structured extraction results. Call this exactly "
                "once when you have inspected the page."
            ),
            "input_schema": _schema_to_json_schema(schema),
        }
        user_text = f"Agent summary: {agent_summary}"
        if dom_data:
            user_text += f"\n\nDOM card data (authoritative for hotel names/prices/stars):\n{dom_data}"
        resp = self.client.beta.messages.create(
            model=self.extract_model,
            max_tokens=4096,
            system=[{"type": "text", "text": system,
                     "cache_control": {"type": "ephemeral"}}],
            messages=[{"role": "user", "content": [
                {"type": "text", "text": user_text},
                {"type": "image", "source": {"type": "base64",
                                             "media_type": ss_media,
                                             "data": ss}},
            ]}],
            tools=[return_tool],
            tool_choice={"type": "tool", "name": "return_results"},
            betas=[_COMPUTER_BETA],
        )
        usage = {
            "input_tokens": getattr(resp.usage, "input_tokens", 0),
            "cache_read_input_tokens": getattr(resp.usage, "cache_read_input_tokens", 0),
            "output_tokens": getattr(resp.usage, "output_tokens", 0),
        }
        turn_cost = _token_cost(self.extract_model, usage)
        self._cost += turn_cost
        _record_spend(turn_cost)
        tool_use = next((b for b in resp.content if getattr(b, "type", "") == "tool_use"), None)
        if tool_use is None:
            # Model emitted text instead of the tool — fall back to the
            # old parse path. Rare since we set tool_choice=force.
            text = next((b.text for b in resp.content if getattr(b, "type", "") == "text"), "").strip()
            if text.startswith("```"):
                text = text.strip("`").split("\n", 1)[-1].rsplit("```", 1)[0]
            try:
                return json.loads(text)
            except Exception as e:
                return {"_extract_error": f"no tool_use and text parse failed: {e}",
                        "_raw": text[:500]}
        return tool_use.input


def _schema_to_json_schema(schema: dict) -> dict:
    """Convert our human-friendly schema sketches (values are short type
    descriptions like 'string — hotel name' or nested dicts/lists) into
    the strict JSON Schema the Anthropic tool API expects. Rough heuristic
    mapping — good enough for our portal-extraction use case; rewrite
    if we ever need OneOf / enum / format constraints."""
    def _leaf(desc):
        d = (desc or "").lower()
        if d.startswith("int") or "integer" in d:
            return {"type": "integer"}
        if "number" in d or "float" in d or "price" in d:
            return {"type": "number"}
        if "bool" in d or "true" in d or "false" in d:
            return {"type": "boolean"}
        return {"type": "string", "description": desc}

    def _conv(node):
        if isinstance(node, dict):
            return {
                "type": "object",
                "properties": {k: _conv(v) for k, v in node.items()},
            }
        if isinstance(node, list):
            # List-of-one-dict convention: treat as array of that shape.
            if node and isinstance(node[0], dict):
                return {"type": "array", "items": _conv(node[0])}
            return {"type": "array", "items": {"type": "string"}}
        if isinstance(node, str):
            return _leaf(node)
        return {"type": "string"}

    return _conv(schema)
