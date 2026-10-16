"""Rule-to-case table: checks that every cited case exists and shows which rules have no case.
A case reference is `router:<id>`, `file:<id>` (a `classify_file` case), `request:<id>` (an
`interpret_document_request` case), `conv:<id>` or `test:<file>::<function>` (a pytest test).

    python evals/staff_v2/validate_rules.py

It doesn't call the model: it is free and always runs. It exits non-zero only if a rule cites
a case that doesn't exist (broken reference) or if a rule id is repeated.
Rules with NO CASE don't fail the run: they are the pending work list.
"""
import json
import os
import sys
from collections import Counter

HERE = os.path.dirname(__file__)
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))


def load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def main() -> int:
    rules = load(os.path.join(HERE, "rules.json"))
    router = load(os.path.join(HERE, "router_cases.json"))
    file_ids = {c["id"] for c in load(os.path.join(HERE, "file_cases.json"))["cases"]}
    request_ids = {c["id"] for c in load(os.path.join(HERE, "request_cases.json"))["cases"]}
    reminder_ids = {c["id"] for c in load(os.path.join(HERE, "reminder_cases.json"))["cases"]}   # the cases of `interpret_reminder` (REC-10, REC-11 cite them as `reminder:<id>`; the validator did not know the kind and the rules file failed on master since 2026-10-13)
    conv = load(os.path.join(ROOT, "evals", "crm", "casos_conversacion.json"))

    router_ids = {c["id"] for c in router["cases"]} | {s["id"] for s in router.get("shortcuts", [])}
    conv_list = conv if isinstance(conv, list) else conv.get("casos", [])
    conv_ids = {c["id"] for c in conv_list}

    errors = []
    repeated = [i for i, n in Counter(r["id"] for r in rules["rules"]).items() if n > 1]
    errors += [f"repeated rule: {i}" for i in repeated]

    no_case, partial, complete = [], [], []
    used_router, used_conv = set(), set()
    for r in rules["rules"]:
        for ref in r["cases"]:
            kind, _, case_id = ref.partition(":")
            if kind == "router":
                used_router.add(case_id)
                if case_id not in router_ids:
                    errors.append(f"{r['id']}: nonexistent case {ref}")
            elif kind == "file":
                if case_id not in file_ids:
                    errors.append(f"{r['id']}: nonexistent case {ref}")
            elif kind == "request":
                if case_id not in request_ids:
                    errors.append(f"{r['id']}: nonexistent case {ref}")
            elif kind == "reminder":
                if case_id not in reminder_ids:
                    errors.append(f"{r['id']}: nonexistent case {ref}")
            elif kind == "test":
                # test:<path>::<function> -- a pytest test in the repo
                path, _, func = case_id.partition("::")
                full = os.path.join(ROOT, path)
                if not os.path.isfile(full):
                    errors.append(f"{r['id']}: test file not found {ref}")
                else:
                    with open(full, encoding="utf-8") as f:
                        if f"def {func}(" not in f.read():
                            errors.append(f"{r['id']}: test function not found {ref}")
            elif kind == "conv":
                used_conv.add(case_id)
                if case_id not in conv_ids:
                    errors.append(f"{r['id']}: nonexistent case {ref}")
            else:
                errors.append(f"{r['id']}: malformed reference {ref}")
        if not r["cases"]:
            no_case.append(r)
        elif r.get("partial"):
            partial.append(r)
        else:
            complete.append(r)

    total = len(rules["rules"])
    print(f"{total} rules | with a complete case: {len(complete)} | partial: {len(partial)} | NO CASE: {len(no_case)}")

    by_prefix = {}
    for r in rules["rules"]:
        prefix = r["id"].split("-")[0]
        by_prefix.setdefault(prefix, [0, 0, 0])
        by_prefix[prefix][0 if not r["cases"] else (1 if r.get("partial") else 2)] += 1
    print("by area (no case / partial / complete):")
    for prefix, (n, p, c) in by_prefix.items():
        print(f"  {prefix}: {n} / {p} / {c}")

    print("\nNO CASE:")
    for r in no_case:
        print(f"  {r['id']}: {r['text']}")

    if rules.get("conflicts"):
        print("\nCONFLICTS with the new specification:")
        for c in rules["conflicts"]:
            print(f"  {c['case']} against {c['rule']}: {c['text']}")

    orphan_conv = sorted(conv_ids - used_conv)
    print(f"\nPrevious-bot conversation cases that no rule cites: {len(orphan_conv)}")
    for c in orphan_conv:
        print(f"  {c}")
    orphan_router = sorted(i for i in router_ids - used_router if not i.startswith("a"))
    print(f"Router cases that no rule cites: {len(orphan_router)} (they are routing cases; not all must be cited)")

    for e in errors:
        print("ERROR:", e)
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
