"""Replay a recorded agent fixture — extraction-prompt iteration only.

Scope intentionally narrow: we're NOT re-running Claude's navigation
against recorded screenshots (that gets messy when the agent picks a
different action than the recording — the recorded "next screenshot"
no longer applies). What we iterate on in practice is the EXTRACTION
schema + prompt: given the final page screenshot, produce clean JSON.

Usage:
    python scripts/replay_agent_fixture.py fixtures/hoteldo/run_20260424_123045
    python scripts/replay_agent_fixture.py fixtures/hoteldo/run_... --model claude-sonnet-4-6

Cost per replay: ~$0.02 (one Sonnet call with one screenshot + schema).
Compare against ~$0.20 for a live run. 10x cheaper iteration.
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

try:
    from dotenv import load_dotenv
    load_dotenv(PROJECT_ROOT / ".env", override=True)
except ImportError:
    pass


def _find_last_screenshot(run_dir: Path) -> Path:
    shots = sorted(run_dir.glob("turn_*_before.png"))
    if not shots:
        raise SystemExit(f"No screenshots in {run_dir}")
    # The "before" of the LAST recorded turn is the best approximation
    # of what the page looked like right before the agent gave up or
    # extracted. For a successful run the final screenshot is the
    # results page we want the extraction to target.
    return shots[-1]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("run_dir", type=Path, help="fixtures/<portal>/run_<ts>/")
    ap.add_argument("--model", default=os.getenv("AGENT_SONNET_MODEL", "claude-sonnet-4-6"))
    ap.add_argument("--schema", type=Path, default=None,
                    help="Optional JSON file overriding the extraction schema")
    ap.add_argument("--save-output", type=Path, default=None,
                    help="Write the extracted JSON to this path")
    args = ap.parse_args()

    run_dir = args.run_dir.resolve()
    if not run_dir.is_dir():
        raise SystemExit(f"Not a directory: {run_dir}")

    # Figure out which portal this fixture is from so we grab the right
    # schema + system prompt. Infer from the parent folder.
    portal = run_dir.parent.name
    if portal == "hoteldo":
        from providers.hoteldo_agent import _BASE_SYSTEM, _EXTRACTION_SCHEMA, _build_task
    else:
        raise SystemExit(f"Replay not wired for portal {portal!r}")

    quote = json.loads((run_dir / "quote.json").read_text(encoding="utf-8"))
    schema = (
        json.loads(args.schema.read_text(encoding="utf-8"))
        if args.schema else _EXTRACTION_SCHEMA
    )
    screenshot_path = _find_last_screenshot(run_dir)
    print(f"Replaying extraction against {screenshot_path.name}")

    img_b64 = base64.b64encode(screenshot_path.read_bytes()).decode("ascii")
    task = _build_task(quote)

    import anthropic
    from providers.computer_use_agent import _schema_to_json_schema
    client = anthropic.Anthropic()
    system = (
        _BASE_SYSTEM
        + "\n\nExtract structured results from the screenshot. Call the "
          "`return_results` tool with your answer. Do NOT emit free-form "
          "text — only call the tool."
    )
    return_tool = {
        "name": "return_results",
        "description": "Return the structured extraction results. Call this exactly once.",
        "input_schema": _schema_to_json_schema(schema),
    }
    resp = client.beta.messages.create(
        model=args.model,
        max_tokens=8192,
        system=[{"type": "text", "text": system,
                 "cache_control": {"type": "ephemeral"}}],
        messages=[{"role": "user", "content": [
            {"type": "text", "text": f"Original task: {task}"},
            {"type": "image", "source": {
                "type": "base64", "media_type": "image/png", "data": img_b64,
            }},
        ]}],
        tools=[return_tool],
        tool_choice={"type": "tool", "name": "return_results"},
    )
    tool_use = next((b for b in resp.content if getattr(b, "type", "") == "tool_use"), None)
    if tool_use is not None:
        text = json.dumps(tool_use.input)
    else:
        text = next((b.text for b in resp.content if getattr(b, "type", "") == "text"), "").strip()
        if text.startswith("```"):
            text = text.strip("`").split("\n", 1)[-1].rsplit("```", 1)[0]

    # Cost log
    usage = resp.usage
    in_t = getattr(usage, "input_tokens", 0) or 0
    out_t = getattr(usage, "output_tokens", 0) or 0
    cache_t = getattr(usage, "cache_read_input_tokens", 0) or 0
    # Rough cost — mirror the rates from computer_use_agent.py
    if "haiku" in args.model:
        cost = in_t * 0.80/1_000_000 + cache_t * 0.08/1_000_000 + out_t * 4.00/1_000_000
    else:
        cost = in_t * 3.00/1_000_000 + cache_t * 0.30/1_000_000 + out_t * 15.00/1_000_000

    print(f"\nTokens: in={in_t} cached={cache_t} out={out_t}   cost=${cost:.4f}")
    print("\n=== Extracted JSON ===")
    try:
        data = json.loads(text)
        # ensure_ascii=True so Windows cp1252 console doesn't choke on
        # em-dashes / arrows / accents. The saved file stays UTF-8
        # faithful — only the terminal preview is ASCII-escaped.
        print(json.dumps(data, indent=2)[:2000])
        if args.save_output:
            args.save_output.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
            print(f"\nSaved to {args.save_output}")
    except Exception as e:
        print(f"[PARSE FAIL] {e}")
        print("Raw:")
        print(text[:2000])


if __name__ == "__main__":
    main()
