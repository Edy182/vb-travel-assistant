# -*- coding: utf-8 -*-
"""The limit on what a run of the evals with the REAL model may spend, put in the tool and not in anyone's good intentions.

Why it exists (Edgar, 2026-10-05, the balance of the API ran out for the second time in a week): the rule «only the scenarios the change touches» was written down on 2026-09-24 and again on 2026-09-30,
and a session still spent about $3.2 on experiments with a cap I chose myself ($1.50). A rule that depends on remembering it is not a control. This one is checked by the runner:

- a run may ask for a cap of at most `CHEAP_CAP` ($0.20: a dozen scenarios by name, `--only`);
- what every run spent is written to a ledger, and a run that would take the day past `DAILY_LIMIT` ($1.00) does not start;
- more than that needs `--approved <usd>`, and the claude code hook `.claude/hooks/eval_spend_guard.py` does not let a tool call carry that flag, or a bigger cap, unless Edgar created today's approval
  (`! python .claude/hooks/approve_spend.py 1.5`, which only he can run: the hook refuses it to the assistant).

The ledger (`.spend_ledger.json`, not committed) counts only runs of these runners: it is a brake, not an accounting of the Anthropic balance.
"""
from __future__ import annotations

import json
import sys
from datetime import date
from pathlib import Path

CHEAP_CAP = 0.20
DAILY_LIMIT = 1.00
LEDGER = Path(__file__).with_name(".spend_ledger.json")


def _load() -> dict:
    try:
        return json.loads(LEDGER.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def spent_today() -> float:
    return float(_load().get(date.today().isoformat(), 0.0))


def check(cap: float, approved: float | None, what: str) -> None:
    """Stops the run (SystemExit with the reason) before a single call is made."""
    if approved is not None:
        if cap > approved + 1e-9:
            sys.exit(f"{what}: --cap {cap:.2f} is above the approved ${approved:.2f}.")
        return
    if cap > CHEAP_CAP + 1e-9:
        sys.exit(f"{what}: --cap {cap:.2f} is above ${CHEAP_CAP:.2f}. Fewer scenarios (--only), or Edgar approves the amount (--approved <usd>, and the hook needs his approval file).")
    if spent_today() + cap > DAILY_LIMIT + 1e-9:
        sys.exit(f"{what}: today these runners already spent ${spent_today():.2f}; with this cap the day would pass ${DAILY_LIMIT:.2f}. Edgar approves more with --approved <usd>.")


def record(spent: float) -> None:
    """Adds what a run spent to today's total (also when it stops half way: the caller registers this with `atexit`)."""
    if spent <= 0:
        return
    ledger = _load()
    today = date.today().isoformat()
    ledger = {today: round(float(ledger.get(today, 0.0)) + spent, 4)}   # older days are dropped: the file never grows
    try:
        LEDGER.write_text(json.dumps(ledger), encoding="utf-8")
    except OSError:
        pass   # a brake that cannot write is not a reason to lose the run's results
