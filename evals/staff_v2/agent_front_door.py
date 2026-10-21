# -*- coding: utf-8 -*-
"""The front-door agent INSIDE the real graph, with the real models (document 50, 2026-10-19). The pilot (`agent_pilot*.py`) measured the agent beside the bot with a harness of its own; this runs the thing that ships:
`make_turn_graph(..., agent_adapter=Haiku 5.5)`, the history read from the database, the proposals with their buttons, the typed «sí» taken by the shortcut, the correction answered by the fixed steps.

    python evals/staff_v2/agent_front_door.py --part handoff --runs 5 --cap 0.3
    python evals/staff_v2/agent_front_door.py --part scenarios --runs 3 --cap 1.5 --approved 3.5
    python evals/staff_v2/agent_front_door.py --part handoff,scenarios --only cambiar --runs 2

**handoff**: messages that are NOT the agent's (what a stored file says; a file in the message, reports and lists, correcting a payment, reopening, attaching to another client). The agent must call `hand_off` WITHOUT touching anything: this is the
regression risk of putting an agent in front of everything (the pilot never measured it). A case fails if the agent handles the message, or creates a draft or a proposal for it.
**scenarios**: the twelve situations of the two pilots (quotes from Gisela's chats, sales, conversion, change, cancel, payment, question) through the whole graph; the result is the state of the database.

Spend: hard cap and the daily ledger of `spend_guard`; above $0.20 it needs `--approved` (Edgar's file).
"""
import argparse
import atexit
import os
import sys
import tempfile
from collections import Counter
from datetime import date

from dotenv import load_dotenv

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import agent_pilot as P  # noqa: E402
import agent_pilot2 as P2  # noqa: E402
import conversations_real as CR  # noqa: E402
import spend_guard  # noqa: E402
from staff_bot_v2 import agent, download_links, links, llm  # noqa: E402
from staff_bot_v2.dev import prepare_test_database  # noqa: E402

AGENT_MODEL = "claude-haiku-5-5"
TODAY = date(2026, 9, 29)

NOT_THE_AGENTS = []   # since step 8b (2026-10-20) nothing known is left to the fixed steps: they stay as the router's safety net for what the agent hands off on its own


USES_THE_FIXED_STEPS = {"corregir_con_comentario"}   # «Corregir» is answered by the fixed steps by design (its answer is read alone, sheet 3 of document 20)


class MeteredAgent:
    """The agent's adapter with the run's meter: it adds up what each step costs and stops past the cap."""

    def __init__(self, inner, meter):
        self.inner, self.meter, self.provider, self.model = inner, meter, inner.provider, inner.model

    def converse(self, **kw):
        if self.meter["spent"] >= self.meter["cap"]:
            raise SystemExit(f"spend cap of ${self.meter['cap']:.2f} reached: aborting")
        turn = self.inner.converse(**kw)
        self.meter["spent"] += turn.call.cost_usd
        self.meter["calls"] += 1
        return turn

    def call(self, **kw):   # the structured call, for the one tool that asks another part of the bot (general_advice)
        if self.meter["spent"] >= self.meter["cap"]:
            raise SystemExit(f"spend cap of ${self.meter['cap']:.2f} reached: aborting")
        result = self.inner.call(**kw)
        self.meter["spent"] += result.cost_usd
        self.meter["calls"] += 1
        return result


def handoff(conn, tmp, meter, key, runs, only):
    cases = [c for c in NOT_THE_AGENTS if not only or any(part in c[0] for part in only.split(","))]
    adapter = MeteredAgent(llm.AnthropicAdapter(key, model=AGENT_MODEL), meter)
    tally = Counter()
    for name, text in cases:
        bad = []
        for run in range(runs):
            with tempfile.TemporaryDirectory() as tmp_:
                scene = CR.build(conn, tmp_, meter, key)
                drafts_before = scene.rows("SELECT count(*) FROM drafts WHERE tenant_id = %s")[0][0]
                outcome = agent.run(conn, adapter, scene.person_state(), text=text, today=TODAY, turn_key=f"SMho{run}")
                drafts_after = scene.rows("SELECT count(*) FROM drafts WHERE tenant_id = %s")[0][0]
                proposals = scene.rows("SELECT count(*) FROM proposals WHERE tenant_id = %s")[0][0]
                if outcome.handled or not outcome.handed_off or drafts_after != drafts_before or proposals:   # it must CHOOSE to hand off: an error or a silence is not one
                    bad.append((outcome.handled, outcome.error, outcome.steps, drafts_after - drafts_before, proposals, " / ".join(m.get("body", "") for m in outcome.messages)[:160]))
        ok = runs - len(bad)
        tally[name] = ok
        print(f"[handoff] {name:22} {ok}/{runs} handed off" + ("" if not bad else f"   WRONG: {bad[0]}"), flush=True)
    total = sum(tally.values())
    print(f"handoff: {total}/{len(cases) * runs} correct\n")


def scenarios(conn, meter, key, runs, only):
    CR.make_turn_graph, original = (lambda *a, **k: original(*a, agent_adapter=MeteredAgent(llm.AnthropicAdapter(key, model=AGENT_MODEL), meter), **k)), CR.make_turn_graph
    todo = [s for s in [*P.SCENARIOS, *P2.SCENARIOS2] if not only or any(part in s.name for part in only.split(","))]
    results, ceded = {}, []   # `ceded`: runs the router had to take. A scenario passed by the router is NOT the agent's pass (found 2026-10-20: «subir cotizaciones» was handed off and still counted ok)
    for scenario in todo:
        verdicts = []
        for run in range(runs):
            with tempfile.TemporaryDirectory() as tmp:
                scene = CR.build(conn, tmp, meter, key)
                real = links.read_link
                links.read_link = lambda url, _p=scenario.pages: links.Page(links.host_of(url), _p[url]) if url in _p else real(url)
                before = meter["spent"]
                try:
                    verdict, problems, transcript = P2.play2("bot", scenario, scene, meter, key)   # "bot" = the whole graph, which now has the agent in front
                except Exception as error:
                    verdict, problems, transcript = "CRASH", [f"{type(error).__name__}: {error}"], getattr(scene, "transcript", [])
                finally:
                    links.read_link = real
            verdicts.append(verdict)
            routed = scene.rows("SELECT count(*) FROM llm_traces WHERE tenant_id = %s AND node = 'classify_request'")[0][0]   # turns the agent did NOT take: the router had to classify them
            by_agent = scene.rows("SELECT count(DISTINCT date_trunc('milliseconds', created_at)) FROM llm_traces WHERE tenant_id = %s AND node = 'agent'")[0][0]
            print(f"[front] {scenario.name:30} run {run + 1}: {verdict:5} ${meter['spent'] - before:.3f} agent_calls={by_agent} router_turns={routed} {'; '.join(problems)}", flush=True)
            if routed and scenario.name not in USES_THE_FIXED_STEPS:
                ceded.append(f"{scenario.name} run {run + 1}")
            if verdict != "ok":
                for who, text in transcript:
                    print(f"      {who:4}: {text[:240].replace(chr(10), ' / ')}", flush=True)
        results[scenario.name] = verdicts
    passed = sum(all(v == "ok" for v in vs) for vs in results.values())
    print(f"\nscenarios: {passed}/{len(todo)} with every run ok; single runs ok: {sum(v == 'ok' for vs in results.values() for v in vs)}/{len(todo) * runs}")
    print(f"ceded to the router (not the agent's work, whatever the verdict): {len(ceded)}" + (f" -> {', '.join(ceded)}" if ceded else ""))
    from staff_bot_v2 import agent as agent_module
    print(f"style of the agent's own words, before the WhatsApp cleaning (document 50, step 11): {agent_module.STYLE_FAULTS}")
    CR.make_turn_graph = original


def main():
    load_dotenv(os.path.join(ROOT, ".env"))
    ap = argparse.ArgumentParser()
    ap.add_argument("--part", default="handoff,scenarios")
    ap.add_argument("--runs", type=int, default=1)
    ap.add_argument("--model", default=AGENT_MODEL, help="the agent's model (default Haiku 5.5, the one `service.py` runs)")
    ap.add_argument("--only")
    ap.add_argument("--cap", type=float, default=0.20)
    ap.add_argument("--approved", type=float, default=None)
    args = ap.parse_args()
    globals()["AGENT_MODEL"] = args.model
    dsn, key = os.environ.get("STAFF_BOT_DEV_DATABASE_URL"), os.environ.get("ANTHROPIC_API_KEY")
    if not dsn or not key:
        sys.exit("needs STAFF_BOT_DEV_DATABASE_URL and ANTHROPIC_API_KEY")
    os.environ.setdefault(download_links.SECRET_ENV, "s" * 32)
    for flag in ("CLARIFY_REPLY", "REGISTER_AGENT", "CHANGE_AGENT", "DOCUMENTS_SAVE_AGENT", "QUOTE_ALTERNATIVES", "PESOS_ONLY"):   # production's flags (2026-10-19)
        os.environ[flag] = "1"
    conn = prepare_test_database(dsn)
    spend_guard.check(args.cap, args.approved, "agent_front_door")
    meter = {"spent": 0.0, "cap": args.cap, "calls": 0}
    atexit.register(lambda: spend_guard.record(meter["spent"]))
    parts = [p.strip() for p in args.part.split(",")]
    if "handoff" in parts:
        handoff(conn, None, meter, key, args.runs, args.only)
    if "scenarios" in parts:
        scenarios(conn, meter, key, args.runs, args.only)
    print(f"spent ${meter['spent']:.3f} in {meter['calls']} calls")


if __name__ == "__main__":
    main()
