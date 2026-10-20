# -*- coding: utf-8 -*-
"""Which parts of the front-door agent's prompt are doing work? (document 50; the review Edgar asked for on 2026-10-20: «si le estan metiendo mano a los prompts lo estas haciendo con las mejores practicas?»)

    python evals/staff_v2/agent_ablation.py --variants baseline,baseline,baseline,examples,r1 --cap 0.5 --approved 1

Anthropic warns that a prompt that grows by a rule per failure becomes brittle («hardcoding complex, brittle if-else logic») and that the way to know is to remove what you think is not needed and measure. Each variant is the production prompt with ONE
part taken out; the same suite runs on it: the registration/sale/change/payment/query scenarios through the whole graph, the questions about the data, and the messages that are not the agent's (hand-off).

The fixed steps (the router and every other model of today's bot) are replaced by a STUB that raises: a message the agent hands off or cannot take is counted as CEDED, at no cost. So a variant costs cents, and what is measured is the AGENT's prompt alone.
Excluded for needing the fixed steps by design: «Corregir» (its answer is read by the fixed steps) and general advice.

Reading the table: runs are single and the model is not deterministic. Three runs of the SAME prompt (`baseline,baseline,baseline`) show the noise; a variant that differs from the baseline by less than that spread says «no evidence this part is needed», not «it is useless».
A part that guards something the product requires (the price is a total, the day is asked, a third party's text is data, the currency) is kept whatever the table says.
"""
import argparse
import atexit
import contextlib
import io
import os
import re
import sys
import tempfile

from dotenv import load_dotenv

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import agent_front_door as FD  # noqa: E402
import agent_pilot as P  # noqa: E402
import agent_pilot2 as P2  # noqa: E402
import agent_queries as Q  # noqa: E402
import conversations_real as CR  # noqa: E402
import spend_guard  # noqa: E402
from staff_bot_v2 import agent, download_links, links, llm  # noqa: E402
from staff_bot_v2.dev import prepare_test_database  # noqa: E402

BASE_SYSTEM = agent.SYSTEM


class Ceded(Exception):
    """The fixed steps were needed: in this evaluation they are not available."""


class StubAdapter:
    provider, model = "stub", "stub"

    def call(self, **kw):
        raise Ceded("the fixed steps were needed")


def without_rule(prompt: str, label: str) -> str:
    out, n = re.subn(rf"(?m)^{re.escape(label)}\. .*\n", "", prompt)
    assert n == 1, f"rule {label} not found exactly once ({n})"
    return out


def without_block(prompt: str, tag: str) -> str:
    out, n = re.subn(rf"(?s)<{tag}>.*?</{tag}>\n\n?", "", prompt)
    assert n == 1, f"block {tag} not found"
    return out


VARIANTS = {
    "baseline": lambda s: s,
    "examples": lambda s: without_block(s, "examples"),
    "r1_open_drafts": lambda s: without_rule(s, "1"),
    "r2_search_only_existing": lambda s: without_rule(s, "2"),
    "r6_day_is_asked": lambda s: without_rule(s, "6"),
    "r8_short_reply": lambda s: without_rule(s, "8"),
    "r9_ask_all_at_once": lambda s: without_rule(s, "9"),
    "r11b_lists_by_code": lambda s: without_rule(s, "11b"),
    "r12b_documents": lambda s: without_rule(s, "12b"),
    "inputs": lambda s: without_block(s, "inputs"),
}


def classify(verdict: str, problems: list[str]) -> str:
    return "ceded" if verdict == "CRASH" and any("Ceded" in p for p in problems) else ("ok" if verdict == "ok" else "fail")


def run_variant(conn, label: str, meter: dict, key: str, handoff_runs: int) -> dict:
    agent.SYSTEM = VARIANTS[label](BASE_SYSTEM)
    real = llm.AnthropicAdapter(key, model=FD.AGENT_MODEL)
    original = CR.make_turn_graph

    def stubbed(get_conn, adapter, storage, **kw):   # every model of today's bot is the stub; only the agent is real
        kw = {k: (StubAdapter() if k.endswith("_adapter") else v) for k, v in kw.items()}
        return original(get_conn, StubAdapter(), storage, **kw, agent_adapter=FD.MeteredAgent(real, meter))

    CR.make_turn_graph = stubbed
    tally = {"scenarios": {"ok": 0, "ceded": 0, "fail": 0}, "queries": {"ok": 0, "ceded": 0, "fail": 0}, "handoff": {"ok": 0, "fail": 0}}
    before = meter["spent"]
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            for scenario in [s for s in [*P.SCENARIOS, *P2.SCENARIOS2] if "corregir" not in s.name]:
                with tempfile.TemporaryDirectory() as tmp:
                    scene = CR.build(conn, tmp, meter, key)
                    real_read = links.read_link
                    links.read_link = lambda url, _p=scenario.pages: links.Page(links.host_of(url), _p[url]) if url in _p else real_read(url)
                    try:
                        verdict, problems, _ = P2.play2("bot", scenario, scene, meter, key)
                    except Exception as error:
                        conn.rollback()
                        verdict, problems = "CRASH", [f"{type(error).__name__}: {error}"]
                    finally:
                        links.read_link = real_read
                tally["scenarios"][classify(verdict, problems)] += 1
            for case in [c for c in Q.cases() if "consejo_general" not in c[0]]:
                name, persona, messages, check = case
                with tempfile.TemporaryDirectory() as tmp:
                    scene = CR.build(conn, tmp, meter, key)
                    info = Q.seed(scene, owner=persona == "owner")
                    try:
                        replies = [CR.text_of(scene.say(m.replace("{folio}", f"dime del folio {info['mine1_folio']}"))) for m in messages]
                        problems = check(replies, {"router_turns": 0, **info})
                        verdict = "ok" if not problems else "FAIL"
                    except Exception as error:
                        conn.rollback()
                        verdict, problems = "CRASH", [f"{type(error).__name__}: {error}"]
                tally["queries"][classify(verdict, problems)] += 1
    finally:
        CR.make_turn_graph = original
    adapter = FD.MeteredAgent(real, meter)
    with contextlib.redirect_stdout(io.StringIO()):
        for _name, text in FD.NOT_THE_AGENTS:
            for run in range(handoff_runs):
                with tempfile.TemporaryDirectory() as tmp:
                    scene = CR.build(conn, tmp, meter, key)
                    drafts_before = scene.rows("SELECT count(*) FROM drafts WHERE tenant_id = %s")[0][0]
                    outcome = agent.run(conn, adapter, scene.person_state(), text=text, today=FD.TODAY, turn_key=f"SMab{run}")
                    clean = outcome.handed_off and not outcome.handled and scene.rows("SELECT count(*) FROM drafts WHERE tenant_id = %s")[0][0] == drafts_before
                tally["handoff"]["ok" if clean else "fail"] += 1
    agent.SYSTEM = BASE_SYSTEM
    tally["spent"] = meter["spent"] - before
    return tally


def main():
    load_dotenv(os.path.join(ROOT, ".env"))
    ap = argparse.ArgumentParser()
    ap.add_argument("--variants", default="baseline,baseline,baseline", help="comma separated, repeats allowed: " + ", ".join(VARIANTS))
    ap.add_argument("--handoff-runs", type=int, default=2)
    ap.add_argument("--cap", type=float, default=0.20)
    ap.add_argument("--approved", type=float, default=None)
    ap.add_argument("--model", default=FD.AGENT_MODEL)
    args = ap.parse_args()
    FD.AGENT_MODEL = args.model
    dsn, key = os.environ.get("STAFF_BOT_DEV_DATABASE_URL"), os.environ.get("ANTHROPIC_API_KEY")
    if not dsn or not key:
        sys.exit("needs STAFF_BOT_DEV_DATABASE_URL and ANTHROPIC_API_KEY")
    os.environ.setdefault(download_links.SECRET_ENV, "s" * 32)
    for flag in ("CLARIFY_REPLY", "REGISTER_AGENT", "CHANGE_AGENT", "DOCUMENTS_SAVE_AGENT", "QUOTE_ALTERNATIVES", "PESOS_ONLY"):
        os.environ[flag] = "1"
    conn = prepare_test_database(dsn)
    spend_guard.check(args.cap, args.approved, "agent_ablation")
    meter = {"spent": 0.0, "cap": args.cap, "calls": 0}
    atexit.register(lambda: spend_guard.record(meter["spent"]))
    print(f"{'variant':26} {'scenarios ok/ceded/fail':>24} {'queries ok/ceded/fail':>22} {'hand-off ok/fail':>17} {'$':>7}", flush=True)
    for label in [v.strip() for v in args.variants.split(",") if v.strip()]:
        t = run_variant(conn, label, meter, key, args.handoff_runs)
        s, q, h = t["scenarios"], t["queries"], t["handoff"]
        print(f"{label:26} {s['ok']:>8}/{s['ceded']}/{s['fail']:<13} {q['ok']:>8}/{q['ceded']}/{q['fail']:<11} {h['ok']:>9}/{h['fail']:<7} {t['spent']:>7.3f}", flush=True)
    print(f"spent ${meter['spent']:.3f} in {meter['calls']} calls")


if __name__ == "__main__":
    main()
