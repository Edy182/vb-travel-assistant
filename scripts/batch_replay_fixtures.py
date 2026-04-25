"""Replay every HotelDO fixture against both Haiku and Sonnet for the
extraction step, side-by-side. Validates that the prompt works across
multiple page states and gives us a Haiku-vs-Sonnet cost/quality
comparison without burning live HotelDO traffic."""

from __future__ import annotations

import base64
import json
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from dotenv import load_dotenv  # noqa: E402
load_dotenv(PROJECT_ROOT / ".env", override=True)

from providers.hoteldo_agent import _BASE_SYSTEM, _EXTRACTION_SCHEMA, _build_task  # noqa: E402
from providers.computer_use_agent import _schema_to_json_schema  # noqa: E402
import anthropic  # noqa: E402

MODELS = [
    ("haiku", "claude-haiku-4-5", 0.80, 4.00),
    ("sonnet", "claude-sonnet-4-5", 3.00, 15.00),
]


def find_best_screenshot(run_dir: Path) -> Path:
    """Pick the screenshot most likely to contain the top flight bar.
    Turn 1 (no scroll) usually has it; later turns are scrolled past it."""
    t1 = run_dir / "turn_01_before.png"
    if t1.exists():
        return t1
    shots = sorted(run_dir.glob("turn_*_before.png"))
    return shots[0] if shots else None


def run_extract(model: str, screenshot_b64: str, task: str) -> dict:
    client = anthropic.Anthropic()
    system = (
        _BASE_SYSTEM
        + "\n\nExtract structured results from the screenshot. "
          "Call return_results. Do NOT emit free-form text."
    )
    return_tool = {
        "name": "return_results",
        "description": "Return results.",
        "input_schema": _schema_to_json_schema(_EXTRACTION_SCHEMA),
    }
    resp = client.beta.messages.create(
        model=model,
        max_tokens=4096,
        system=[{"type": "text", "text": system}],
        messages=[{"role": "user", "content": [
            {"type": "text", "text": f"Task: {task}"},
            {"type": "image", "source": {
                "type": "base64", "media_type": "image/png", "data": screenshot_b64,
            }},
        ]}],
        tools=[return_tool],
        tool_choice={"type": "tool", "name": "return_results"},
    )
    tu = next((b for b in resp.content if getattr(b, "type", "") == "tool_use"), None)
    return tu.input if tu else {"_error": "no tool_use"}, resp.usage


def cost_for(usage, in_rate: float, out_rate: float) -> float:
    in_t = getattr(usage, "input_tokens", 0) or 0
    out_t = getattr(usage, "output_tokens", 0) or 0
    return in_t * in_rate / 1_000_000 + out_t * out_rate / 1_000_000


def main():
    fixtures_dir = PROJECT_ROOT / "fixtures" / "hoteldo"
    runs = sorted(fixtures_dir.glob("run_20260425_*"))
    print(f"Found {len(runs)} fixtures from today\n")

    rows = []
    total_cost_by_model = {"haiku": 0.0, "sonnet": 0.0}
    for run_dir in runs:
        quote = json.loads((run_dir / "quote.json").read_text(encoding="utf-8"))
        ss_path = find_best_screenshot(run_dir)
        if not ss_path:
            continue
        ss_b64 = base64.b64encode(ss_path.read_bytes()).decode("ascii")
        task = _build_task(quote)
        dest = quote.get("destino", "?")
        print(f"=== {run_dir.name} ({dest}) — {ss_path.name} ===")

        for label, model, in_rate, out_rate in MODELS:
            try:
                data, usage = run_extract(model, ss_b64, task)
                cost = cost_for(usage, in_rate, out_rate)
                total_cost_by_model[label] += cost
                hotels = data.get("hotels", []) if isinstance(data, dict) else []
                first = hotels[0] if hotels else {}
                ida = first.get("flight_ida", {}) if isinstance(first, dict) else {}
                ida_full = (
                    f"{ida.get('departure_airport', '?')} {ida.get('departure_time', '')}->"
                    f"{ida.get('arrival_airport', '?')} {ida.get('arrival_time', '')} "
                    f"{ida.get('airline', '')}".strip()
                )
                rows.append({
                    "fixture": run_dir.name,
                    "dest": dest,
                    "model": label,
                    "hotels": len(hotels),
                    "first_hotel": first.get("hotel_name", "—") if isinstance(first, dict) else "—",
                    "first_ida": ida_full,
                    "no_inv": data.get("no_inventory_reason", "") if isinstance(data, dict) else "",
                    "cost": round(cost, 4),
                })
                print(f"  {label:6s}: {len(hotels):2d} hotels, ${cost:.4f}, "
                      f"first={(first.get('hotel_name', '—') if isinstance(first, dict) else '—')[:35]}, "
                      f"ida={ida_full[:40]}")
            except Exception as e:
                print(f"  {label:6s}: ERROR {type(e).__name__}: {e}")
        print()

    print("\n=== TOTALS ===")
    for label in ("haiku", "sonnet"):
        print(f"  {label}: ${total_cost_by_model[label]:.4f}")
    if total_cost_by_model["haiku"] > 0:
        ratio = total_cost_by_model["sonnet"] / total_cost_by_model["haiku"]
        print(f"  Sonnet is {ratio:.1f}x more expensive than Haiku")


if __name__ == "__main__":
    main()
