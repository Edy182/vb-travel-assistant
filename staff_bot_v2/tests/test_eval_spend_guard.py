# -*- coding: utf-8 -*-
"""The limit on what the evals with the real model may spend: the runner's guard (`evals/staff_v2/spend_guard.py`) and the Claude Code hook (`.claude/hooks/eval_spend_guard.py`). Free: no model, no database.
A guard nobody tests is one more promise; this one exists because a promise was broken (Edgar, 2026-10-05)."""
import importlib.util
import json
import sys
from datetime import date, timedelta
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def load(name: str, relative: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / relative)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture()
def guard(tmp_path, monkeypatch):
    module = load("spend_guard_under_test", "evals/staff_v2/spend_guard.py")
    monkeypatch.setattr(module, "LEDGER", tmp_path / "ledger.json")
    return module


@pytest.fixture()
def hook(tmp_path, monkeypatch):
    module = load("eval_spend_guard_under_test", ".claude/hooks/eval_spend_guard.py")
    monkeypatch.setattr(module, "APPROVAL", tmp_path / "spend_approved.json")
    return module


def approve(hook, usd, day=None):
    hook.APPROVAL.write_text(json.dumps({"date": (day or date.today()).isoformat(), "usd": usd}), encoding="utf-8")


def blocked(hook, command=None, tool="Bash", path=None):
    args = {"command": command} if command is not None else {"file_path": path}
    try:
        hook.check_event({"tool_name": tool, "tool_input": args})
    except SystemExit as stop:
        return stop.code == 2
    return False


# ---- the runner's guard ----

def test_a_cheap_run_starts_and_a_big_cap_needs_the_approved_amount(guard):
    guard.check(0.20, None, "x")
    with pytest.raises(SystemExit, match="above \\$0.20"):
        guard.check(0.50, None, "x")
    with pytest.raises(SystemExit, match="above the approved"):
        guard.check(1.50, 1.00, "x")
    guard.check(1.50, 1.50, "x")


def test_the_days_total_stops_the_runs_that_would_pass_the_daily_limit_and_a_new_day_starts_clean(guard):
    guard.record(0.90)
    assert guard.spent_today() == pytest.approx(0.90)
    with pytest.raises(SystemExit, match="already spent"):
        guard.check(0.20, None, "x")
    guard.check(0.10, None, "x")
    guard.LEDGER.write_text(json.dumps({(date.today() - timedelta(days=1)).isoformat(): 5.0}), encoding="utf-8")
    assert guard.spent_today() == 0.0
    guard.check(0.20, None, "x")


def test_a_run_that_spent_nothing_writes_nothing_and_a_broken_ledger_is_not_a_reason_to_fail(guard):
    guard.record(0.0)
    assert not guard.LEDGER.exists()
    guard.LEDGER.write_text("not json", encoding="utf-8")
    assert guard.spent_today() == 0.0


# ---- the hook ----

RUN = "venv/Scripts/python evals/staff_v2/conversations_real.py --only chg_ --runs 2"


def test_a_run_over_the_cheap_cap_is_blocked_without_todays_approval_and_allowed_with_it(hook):
    assert blocked(hook, RUN + " --cap 1.5")
    assert blocked(hook, 'bash "$S/run_eval.sh" --query-agent --only query_ --cap 0.80')
    assert blocked(hook, "venv/Scripts/python evals/staff_v2/run_node_cases.py --node classify_request --cap 0.9")
    assert not blocked(hook, RUN + " --cap 0.15") and not blocked(hook, RUN)           # a cheap run, or the default cap (0.20), needs nothing
    approve(hook, 1.0)
    assert not blocked(hook, RUN + " --cap 0.8") and blocked(hook, RUN + " --cap 1.5")  # the approval covers up to what Edgar wrote
    approve(hook, 5.0, day=date.today() - timedelta(days=1))
    assert blocked(hook, RUN + " --cap 0.8")                                              # yesterday's approval is no approval


def test_the_flag_alone_is_not_an_approval(hook):
    assert blocked(hook, RUN + " --cap 0.20 --approved 1.5")
    approve(hook, 1.5)
    assert not blocked(hook, RUN + " --cap 1.0 --approved 1.5")


def test_the_old_evals_that_pay_the_model_need_an_approval_and_the_free_ones_do_not(hook):
    assert blocked(hook, "venv/Scripts/python evals/crm/conversacion.py --grabar")
    assert blocked(hook, "python evals/crm/conversacion.py --real")
    assert not blocked(hook, "venv/Scripts/python evals/crm/conversacion.py") and not blocked(hook, "python evals/crm/sin_puntos_ciegos.py")
    approve(hook, 0.5)
    assert not blocked(hook, "venv/Scripts/python evals/crm/conversacion.py --grabar")


def test_the_assistant_cannot_create_the_approval_or_edit_the_guard_but_can_read_them(hook):
    assert blocked(hook, "python .claude/hooks/approve_spend.py 5")
    assert blocked(hook, 'echo {"date":"2026-10-05","usd":9} > .claude/spend_approved.json')
    assert blocked(hook, "sed -i s/0.20/9/ .claude/hooks/eval_spend_guard.py")
    assert blocked(hook, "python - <<'EOF'\nopen('evals/staff_v2/spend_guard.py','w').write('')\nEOF")
    assert blocked(hook, tool="Edit", path="C:\\repo\\.claude\\hooks\\eval_spend_guard.py") and blocked(hook, tool="Write", path=".claude/spend_approved.json")
    assert blocked(hook, tool="Edit", path=".claude/settings.json")
    assert not blocked(hook, "cat .claude/spend_approved.json") and not blocked(hook, "grep -n CHEAP_CAP .claude/hooks/eval_spend_guard.py")
    assert not blocked(hook, 'git commit -m "feat: eval_spend_guard for the evals"') and not blocked(hook, tool="Edit", path="staff_bot_v2/change_flow.py")


def test_ordinary_commands_and_the_runners_name_in_other_commands_are_never_blocked(hook):
    for command in ("git add -A", "venv/Scripts/python -m pytest staff_bot_v2/tests -q", "grep -n 'def chg_' evals/staff_v2/conversations_real.py",
                    "python - <<'EOF'\nopen('evals/staff_v2/conversations_real.py').read()\nEOF", "ls -la"):
        assert not blocked(hook, command), command
    import io
    import sys
    stdin, sys.stdin = sys.stdin, io.StringIO("this is not json")
    try:
        hook.main()      # a hook never blocks what it cannot read
    finally:
        sys.stdin = stdin
