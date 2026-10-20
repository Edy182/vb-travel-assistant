# -*- coding: utf-8 -*-
"""The reminders, the front-door agent against the fixed path of today (document 50, step 4; 2026-10-20).

    python evals/staff_v2/agent_reminders.py --arm agent --runs 2 --cap 0.3 --approved 0.5
    python evals/staff_v2/agent_reminders.py --arm fixed --runs 1 --cap 0.3 --approved 0.5
    python evals/staff_v2/agent_reminders.py --arm agent --only rem_for_

Runs the reminder scenarios of `conversations_real.py` (`rem_*`: a day alone gets nine, a time said is kept, a night time is moved, a missing day is asked, view / postpone / remove, Corregir, several sales that fit, change, and the
owner setting one for someone of the team) through the whole graph with the real models. The checks are THOSE scenarios' own, written for the fixed path before the agent existed, so both arms answer to the same judge: `agent` puts the
front-door agent (Haiku 5.5) in front, `fixed` is the graph as it was (router + `interpret_reminder`, the model production uses for it). The scenario's own answer to a question asked by the code is read by the fixed steps in both arms,
which is the design (sheet 3 of document 20: a question and its answer are not read together).

Duckling is not running here (`DUCKLING_URL` unset): the model's date stands in both arms, so the second computation of the moment (REC-09) is not exercised. It is the code's, and it is the same code in both arms.
What it does not measure: tone, a long conversation, real people. Spend: hard cap and the daily ledger of `spend_guard`.
"""
import argparse
import os
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import agent_front_door as FD  # noqa: E402
import conversations_real as CR  # noqa: E402
from staff_bot_v2 import llm  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--arm", default="agent", help="agent or fixed")
    ap.add_argument("--only", default="rem_")
    ap.add_argument("--runs", type=int, default=1)
    ap.add_argument("--cap", type=float, default=0.20)
    ap.add_argument("--approved", type=float, default=None)
    args = ap.parse_args()
    for flag in ("CLARIFY_REPLY", "REGISTER_AGENT", "CHANGE_AGENT", "DOCUMENTS_SAVE_AGENT", "QUOTE_ALTERNATIVES", "PESOS_ONLY"):
        os.environ[flag] = "1"
    if args.arm == "agent":
        shared = {}
        build, make_graph = CR.build, CR.make_turn_graph

        def build_remembering(conn, tmp, meter, key):   # `CR.build` is where the meter and the key are known: the agent's adapter shares them
            shared["meter"], shared["key"] = meter, key
            return build(conn, tmp, meter, key)

        def graph_with_agent(*a, **k):
            return make_graph(*a, agent_adapter=FD.MeteredAgent(llm.AnthropicAdapter(shared["key"], model=FD.AGENT_MODEL), shared["meter"]), **k)

        CR.build, CR.make_turn_graph = build_remembering, graph_with_agent
    forwarded = ["--only", args.only, "--runs", str(args.runs), "--cap", str(args.cap), "--reminder-model", FD.AGENT_MODEL]
    if args.approved is not None:
        forwarded += ["--approved", str(args.approved)]
    sys.argv = [sys.argv[0], *forwarded]
    CR.main()


if __name__ == "__main__":
    main()
