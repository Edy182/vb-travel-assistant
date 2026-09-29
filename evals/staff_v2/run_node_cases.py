"""Runs a model node's evaluation set against a REAL model. It costs money.

    python evals/staff_v2/run_node_cases.py --node classify_file
    python evals/staff_v2/run_node_cases.py --node interpret_document_request --runs 3
    python evals/staff_v2/run_node_cases.py --node classify_file --model claude-sonnet-5-5
    python evals/staff_v2/run_node_cases.py --node classify_file --provider google

Nodes: `classify_file` (file_cases.json) and `interpret_document_request`
(request_cases.json). Each run is ~25 short calls, a few cents. `--runs N`
repeats the whole set N times and reports how often each case failed: a case
that fails every time is a real problem, one that fails once in three is
run-to-run variance (the models sample; the Anthropic adapter sets no temperature).

Hard spend cap (`--cap`, default 0.50 USD across ALL the runs of one command):
it adds up each call's cost and aborts past it, so a mistake can't burn the balance.

It uses the same prompt and the same code-level check as the node, but skips the
database: it measures the model's quality, not the spend logging (which has its
own tests). Reads the provider's key (ANTHROPIC_API_KEY, OPENAI_API_KEY or
GOOGLE_API_KEY) from the environment or `.env`; it never prints it.

Errors are counted in two kinds because they don't cost the same:
- WRONG: the node states a type (or an operation) that differs from the label.
  The serious one: a document gets filed or fetched wrongly and nobody notices.
- ASKED: the node answers "nothing" where the label had an answer. It costs one
  extra question to the salesperson.
"""
import argparse
import json
import os
import sys
from collections import Counter

from dotenv import load_dotenv

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, ROOT)

from staff_bot_v2 import llm  # noqa: E402
from staff_bot_v2.nodes import classify_file as classify  # noqa: E402
from staff_bot_v2.nodes import interpret_document_request as interpret  # noqa: E402
from staff_bot_v2.nodes.common import MAX_OUTPUT_TOKENS, OpenOperation  # noqa: E402

PROVIDERS = {
    "anthropic": (llm.AnthropicAdapter, "ANTHROPIC_API_KEY"),
    "openai": (llm.OpenAIAdapter, "OPENAI_API_KEY"),
    "google": (llm.GoogleAdapter, "GOOGLE_API_KEY"),
}


def _classify_call(case, operations):
    user = classify._build_user_prompt(case["message"], case["file_name"], operations)

    def check(output):
        got = classify.check_classification(output, operations)
        return got.document_type, got.operation_id

    return classify.SYSTEM_PROMPT, user, classify.ClassifyFileOutput, check


def _interpret_call(case, operations):
    user = interpret._build_user_prompt(case["message"], operations)

    def check(output):
        got = interpret.check_request(output, operations)
        return got.document_type, got.operation_id

    return interpret.SYSTEM_PROMPT, user, interpret.InterpretRequestOutput, check


NODES = {
    "classify_file": ("file_cases.json", _classify_call),
    "interpret_document_request": ("request_cases.json", _interpret_call),
}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--node", choices=sorted(NODES), required=True)
    parser.add_argument("--cap", type=float, default=0.50, help="hard spend cap in USD, all runs together")
    parser.add_argument("--runs", type=int, default=1)
    parser.add_argument("--provider", choices=sorted(PROVIDERS), default="anthropic")
    parser.add_argument("--model", default=None, help="defaults to the adapter's own default")
    args = parser.parse_args()

    load_dotenv(os.path.join(ROOT, ".env"))
    adapter_class, key_name = PROVIDERS[args.provider]
    api_key = os.environ.get(key_name)
    if not api_key:
        print(f"{key_name} is not set")
        return 2

    cases_file, build_call = NODES[args.node]
    with open(os.path.join(os.path.dirname(__file__), cases_file), encoding="utf-8") as f:
        data = json.load(f)
    operations = [OpenOperation(id=1000 + i, client=o["client"], destination=o["destination"])
                  for i, o in enumerate(data["operations"], start=1)]
    adapter = adapter_class(api_key=api_key, **({"model": args.model} if args.model else {}))
    print(f"node={args.node} provider={adapter.provider} model={adapter.model} runs={args.runs}")

    spent, latencies = 0.0, []
    misses = Counter()  # case id -> how many runs it failed
    kinds = Counter()   # "type WRONG", "type ASKED", "operation WRONG", "operation ASKED"
    fully_right_per_run = []
    for run in range(1, args.runs + 1):
        right = 0
        for case in data["cases"]:
            if spent >= args.cap:
                print(f"ABORTED: spend cap of {args.cap} USD reached after {spent:.4f} USD")
                return 1
            system, user, schema, check = build_call(case, operations)
            result = llm.call_model(adapter, system=system, user=user, schema=schema,
                                    max_tokens=MAX_OUTPUT_TOKENS)
            spent += result.cost_usd
            latencies.append(result.latency_seconds)
            got_type, got_op_id = check(result.output)
            got_type = got_type.value if got_type else None
            got_op = got_op_id - 1000 if got_op_id else None
            want_type, want_op = case["expected"]["document_type"], case["expected"]["operation"]

            problems = []
            if got_type != want_type:
                kinds["type ASKED" if got_type is None else "type WRONG"] += 1
                problems.append(f"type {got_type!r} (wanted {want_type!r})")
            if got_op != want_op:
                kinds["operation ASKED" if got_op is None else "operation WRONG"] += 1
                problems.append(f"operation {got_op!r} (wanted {want_op!r})")
            if problems:
                misses[case["id"]] += 1
                print(f"run {run} {case['id']} MISS {'; '.join(problems)}")
            else:
                right += 1
        fully_right_per_run.append(right)
        print(f"run {run}: {right}/{len(data['cases'])} fully right")

    latencies.sort()
    n = len(data["cases"])
    print(f"\n{args.node} on {adapter.model}: fully right per run {fully_right_per_run} of {n} | "
          f"cost {spent:.4f} USD | latency median {latencies[len(latencies) // 2]:.2f}s, "
          f"worst {latencies[-1]:.2f}s")
    print("errors:", dict(kinds) or "none")
    print("cases that failed (times out of runs):",
          {c: f"{k}/{args.runs}" for c, k in sorted(misses.items())} or "none")
    return 0


if __name__ == "__main__":
    sys.exit(main())
