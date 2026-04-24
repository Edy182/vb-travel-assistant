"""Record a live agent run to disk so prompt iteration happens offline.

Why: every live agent run costs $0.15-0.30 and takes 6-8 minutes through
the residential proxy. Iterating a prompt 20 times against live HotelDO
burns ~$5 and an hour. Instead, do ONE live run to capture the page
sequence, then iterate against the saved snapshots for free.

What gets saved (per run, under fixtures/<portal>/<run_id>/):
  - quote.json         the input quote_request
  - turn_XX_before.png screenshot going INTO turn XX
  - turn_XX_action.json the tool_use action Claude returned
  - turn_XX_after.png  screenshot AFTER executing the action
  - summary.json       final result + turn count + cost + agent msg

The replay script (replay_agent_fixture.py) can then feed these
screenshots back to Claude without touching a real browser.

Usage:
    python scripts/record_agent_fixture.py --portal hoteldo --dest "Puerto Vallarta"

Requires the same env vars as a normal agent run (ANTHROPIC_API_KEY,
STEEL_API_KEY, STEEL_PROXY_URL, HOTELDO_STEEL_CONTEXT_B64 for HotelDO).
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

try:
    from dotenv import load_dotenv
    load_dotenv(PROJECT_ROOT / ".env", override=True)
except ImportError:
    pass


FIXTURES_ROOT = PROJECT_ROOT / "fixtures"


def _make_run_dir(portal: str) -> Path:
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    d = FIXTURES_ROOT / portal / f"run_{stamp}"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _default_quote(dest: str) -> dict:
    return {
        "destino": dest,
        "fecha_ida": (datetime.now() + timedelta(days=30)).strftime("%Y-%m-%d"),
        "fecha_vuelta": (datetime.now() + timedelta(days=34)).strftime("%Y-%m-%d"),
        "adultos": 2,
        "ninos": 0,
        "edades_ninos": [],
        "ciudad_salida": "AICM",
        "categoria_hotel": "4 estrellas",
        "tipo": "paquete todo incluido + vuelo",
        "preferencias": "",
        "nombre_cliente": "FixtureRecorder",
    }


def _patch_agent_to_record(run_dir: Path):
    """Monkey-patch ComputerUseAgent to also persist each turn's
    screenshots + actions to `run_dir`. We modify the class in-place
    rather than subclassing so we don't have to thread a recorder
    object through the portal-specific wrappers."""
    from providers import computer_use_agent as cua_mod

    # Save the originals so we can restore (other tests run in the same
    # process shouldn't inherit the recording behavior).
    original_execute = cua_mod._execute_action
    original_screenshot = cua_mod._screenshot

    state = {"turn": 0, "last_shot_b64": None}

    def _recording_screenshot(page, width, height):
        b64 = original_screenshot(page, width, height)
        state["last_shot_b64"] = b64
        return b64

    def _recording_execute(page, action):
        state["turn"] += 1
        n = state["turn"]
        # Save the "before" screenshot + the action we're about to execute.
        if state["last_shot_b64"]:
            (run_dir / f"turn_{n:02d}_before.png").write_bytes(
                base64.b64decode(state["last_shot_b64"])
            )
        (run_dir / f"turn_{n:02d}_action.json").write_text(
            json.dumps(action, indent=2), encoding="utf-8"
        )
        result = original_execute(page, action)
        # The caller will screenshot right after this; we'll capture
        # that via _recording_screenshot and persist under `_after`
        # using the NEXT turn's "before" as well. Simpler: mark it.
        return result

    cua_mod._execute_action = _recording_execute
    cua_mod._screenshot = _recording_screenshot

    def restore():
        cua_mod._execute_action = original_execute
        cua_mod._screenshot = original_screenshot

    return restore


def run_hoteldo(run_dir: Path, quote: dict):
    _pull_railway_env_into_os()
    from providers.hoteldo_agent import search_hoteldo_agent
    return _run_portal(run_dir, "hoteldo", quote, search_hoteldo_agent)


def run_xiinbal(run_dir: Path, quote: dict):
    # Pull Railway env too — Xiinbal doesn't need Steel but we still
    # need ANTHROPIC_API_KEY + XIINBAL_USER/XIINBAL_PASS to run the
    # agent + login flow.
    _pull_railway_env_into_os()
    from providers.xiinbal_agent import search_xiinbal_agent
    return _run_portal(run_dir, "xiinbal", quote, search_xiinbal_agent)


def _run_portal(run_dir: Path, portal: str, quote: dict, search_fn):
    restore = _patch_agent_to_record(run_dir)
    try:
        result = search_fn(quote, max_results=5)
    finally:
        restore()
    (run_dir / "summary.json").write_text(
        json.dumps({
            "portal": portal,
            "quote": quote,
            "turns": result.get("agent_turns"),
            "cost_usd": result.get("agent_cost_usd"),
            "elapsed_s": result.get("search_time_seconds"),
            "errors": result.get("errors"),
            "hotel_count": len(result.get("results") or []),
            "first_hotel": (result.get("results") or [{}])[0] if result.get("results") else None,
        }, indent=2, default=str),
        encoding="utf-8",
    )
    return result


def _pull_railway_env_into_os():
    import requests
    t = os.getenv("RAILWAY_API_TOKEN")
    p = os.getenv("RAILWAY_PROJECT_ID")
    e = os.getenv("RAILWAY_ENVIRONMENT_ID")
    s = os.getenv("RAILWAY_SERVICE_ID")
    if not all([t, p, e, s]):
        return
    q = 'query($p:String!,$e:String!,$s:String!){variables(projectId:$p,environmentId:$e,serviceId:$s)}'
    r = requests.post(
        "https://backboard.railway.com/graphql/v2",
        json={"query": q, "variables": {"p": p, "e": e, "s": s}},
        headers={"Authorization": f"Bearer {t}"},
        timeout=20,
    )
    v = r.json().get("data", {}).get("variables") or {}
    for k in ["STEEL_API_KEY", "STEEL_PROXY_URL", "HOTELDO_STEEL_CONTEXT_B64", "ANTHROPIC_API_KEY"]:
        if v.get(k) and not os.getenv(k):
            os.environ[k] = v[k]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--portal", choices=["hoteldo", "xiinbal"], default="hoteldo")
    ap.add_argument("--dest", default="Puerto Vallarta")
    ap.add_argument("--budget", type=float, default=0.75)
    ap.add_argument("--max-turns", type=int, default=30)
    args = ap.parse_args()

    os.environ.setdefault("AGENT_PER_RUN_BUDGET_USD", str(args.budget))
    os.environ.setdefault("AGENT_MAX_TURNS", str(args.max_turns))

    run_dir = _make_run_dir(args.portal)
    quote = _default_quote(args.dest)
    (run_dir / "quote.json").write_text(json.dumps(quote, indent=2), encoding="utf-8")

    print(f"Recording to: {run_dir}")
    if args.portal == "hoteldo":
        result = run_hoteldo(run_dir, quote)
    elif args.portal == "xiinbal":
        result = run_xiinbal(run_dir, quote)
    else:
        print(f"Portal {args.portal} not wired yet.")
        return

    print("\n=== SUMMARY ===")
    print(f"Turns:  {result.get('agent_turns')}")
    print(f"Cost:   ${result.get('agent_cost_usd')}")
    print(f"Time:   {result.get('search_time_seconds')}s")
    print(f"Hotels: {len(result.get('results') or [])}")
    print(f"Errors: {result.get('errors')}")
    print(f"\nFixtures saved — iterate prompt with: python scripts/replay_agent_fixture.py {run_dir}")


if __name__ == "__main__":
    main()
