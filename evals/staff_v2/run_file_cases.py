"""Runs the `classify_file` evaluation set against the REAL model. It costs money.

    python evals/staff_v2/run_file_cases.py                      # Haiku 4.5 (default)
    python evals/staff_v2/run_file_cases.py --provider openai    # gpt-5-nano
    python evals/staff_v2/run_file_cases.py --provider google    # gemini-3.1-flash-lite
    python evals/staff_v2/run_file_cases.py --model claude-sonnet-5-5

25 short calls, a few cents each run. It has a hard spend cap (`--cap`,
default 0.25 USD): it adds up each call's cost and aborts if a run goes over it,
so a mistake in a loop can't burn the balance.

It uses the same prompt and the same code-level check as the node
(`nodes/classify_file.py`) but skips the database: it measures the model's
quality, not the spend logging (which has its own tests). Reads the provider's
key (ANTHROPIC_API_KEY, OPENAI_API_KEY or GOOGLE_API_KEY) from the environment
or from `.env`; it never prints it.

Errors are counted in two kinds because they don't cost the same:
- WRONG: the node states a type (or an operation) that differs from the label.
  It is the serious one: a document gets filed wrongly and nobody notices.
- ASKED: the node doubts where the label had an answer. It costs one extra
  question to the salesperson.
"""
import argparse
import json
import os
import sys

from dotenv import load_dotenv

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, ROOT)

from staff_bot_v2 import llm  # noqa: E402
from staff_bot_v2.nodes import classify_file as node  # noqa: E402


PROVIDERS = {
    "anthropic": (llm.AnthropicAdapter, "ANTHROPIC_API_KEY"),
    "openai": (llm.OpenAIAdapter, "OPENAI_API_KEY"),
    "google": (llm.GoogleAdapter, "GOOGLE_API_KEY"),
}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--cap", type=float, default=0.25, help="hard spend cap in USD")
    parser.add_argument("--provider", choices=sorted(PROVIDERS), default="anthropic")
    parser.add_argument("--model", default=None, help="defaults to the adapter's own default")
    args = parser.parse_args()

    load_dotenv(os.path.join(ROOT, ".env"))
    adapter_class, key_name = PROVIDERS[args.provider]
    api_key = os.environ.get(key_name)
    if not api_key:
        print(f"{key_name} is not set")
        return 2

    with open(os.path.join(os.path.dirname(__file__), "file_cases.json"), encoding="utf-8") as f:
        data = json.load(f)
    operations = [node.OpenOperation(id=1000 + i, client=o["client"], destination=o["destination"])
                  for i, o in enumerate(data["operations"], start=1)]
    adapter = adapter_class(api_key=api_key, **({"model": args.model} if args.model else {}))
    print(f"provider={adapter.provider} model={adapter.model}")

    spent, latencies = 0.0, []
    wrong_type, asked_type, wrong_op, asked_op, right = [], [], [], [], 0
    for case in data["cases"]:
        if spent >= args.cap:
            print(f"ABORTED: spend cap of {args.cap} USD reached after {spent:.4f} USD")
            return 1
        result = llm.call_model(
            adapter, system=node.SYSTEM_PROMPT,
            user=node._build_user_prompt(case["message"], case["file_name"], operations),
            schema=node.ClassifyFileOutput, max_tokens=node.MAX_OUTPUT_TOKENS,
        )
        spent += result.cost_usd
        latencies.append(result.latency_seconds)
        got = node.check_classification(result.output, operations)
        got_type = got.document_type.value if got.document_type else None
        got_op = got.operation_id - 1000 if got.operation_id else None
        want_type, want_op = case["expected"]["document_type"], case["expected"]["operation"]

        problems = []
        if got_type != want_type:
            (asked_type if got_type is None else wrong_type).append(case["id"])
            problems.append(f"type {got_type!r} (wanted {want_type!r})")
        if got_op != want_op:
            (asked_op if got_op is None else wrong_op).append(case["id"])
            problems.append(f"operation {got_op!r} (wanted {want_op!r})")
        if not problems:
            right += 1
        print(f"{case['id']} {'ok  ' if not problems else 'MISS'} {'; '.join(problems)}")

    n = len(data["cases"])
    latencies.sort()
    print(f"\n{right}/{n} cases fully right | cost {spent:.4f} USD | "
          f"latency median {latencies[len(latencies) // 2]:.2f}s, worst {latencies[-1]:.2f}s")
    print(f"type      WRONG: {len(wrong_type)} {wrong_type} | ASKED: {len(asked_type)} {asked_type}")
    print(f"operation WRONG: {len(wrong_op)} {wrong_op} | ASKED: {len(asked_op)} {asked_op}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
