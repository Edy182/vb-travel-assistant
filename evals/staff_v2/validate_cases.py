"""Validates the router evaluation set. It doesn't call the model: it is free and always runs.

    python evals/staff_v2/validate_cases.py

Checks the shape of each case, that ids aren't repeated, that labels exist, and that `requests`
match `groups`, and shows how many cases there are per group and per request to see what is
still uncovered. Exits non-zero if there are errors.
"""
import json
import os
import sys
from collections import Counter

PATH = os.path.join(os.path.dirname(__file__), "router_cases.json")

# Request (1 to 12) -> the group that handles it (document 05, section 10, and document 13).
GROUP_OF = {
    1: "register_convert", 2: "register_convert", 3: "register_convert",
    4: "query", 12: "query",
    5: "change_cancel", 6: "change_cancel",
    7: "documents", 8: "documents",
    9: "payments", 10: "reminders", 11: "suppliers",
}
NO_REQUEST_GROUPS = ("unclear", "out_of_scope")
ANSWERS_PENDING = {"yes", "no", "unsure", "not_applicable"}


def main() -> int:
    with open(PATH, encoding="utf-8") as f:
        data = json.load(f)
    valid_groups = set(data["groups"])
    errors = []
    ids = Counter(c["id"] for c in data["cases"])
    errors += [f"repeated id: {i}" for i, n in ids.items() if n > 1]

    by_group, by_request, by_origin, by_pending = Counter(), Counter(), Counter(), Counter()
    hard, decided = 0, []
    for c in data["cases"]:
        cid = c.get("id", "?")
        for field in ("origin", "message", "context", "expected"):
            if field not in c:
                errors.append(f"{cid}: missing '{field}'")
        if not c.get("message", {}).get("text", "").strip():
            errors.append(f"{cid}: message without text")
        if c.get("origin") not in ("real", "written"):
            errors.append(f"{cid}: invalid origin")
        expected = c.get("expected", {})
        if expected.get("answers_pending") not in ANSWERS_PENDING:
            errors.append(f"{cid}: invalid answers_pending")
        groups, requests = expected.get("groups", []), expected.get("requests", [])
        for g in groups:
            if g not in valid_groups:
                errors.append(f"{cid}: unknown group '{g}'")
        # Requests must fall in the stated groups (unclear and out_of_scope carry no request).
        expected_groups = [GROUP_OF[r] for r in requests if r in GROUP_OF]
        if any(r not in GROUP_OF for r in requests):
            errors.append(f"{cid}: request outside 1 to 12")
        actual_groups = [g for g in groups if g not in NO_REQUEST_GROUPS]
        if expected_groups != actual_groups:
            errors.append(f"{cid}: requests {requests} don't match groups {groups}")
        if expected.get("answers_pending") == "yes" and (groups or requests):
            errors.append(f"{cid}: if it answers the pending question, groups and requests must be empty")
        context = c.get("context", {})
        if expected.get("answers_pending") in ("yes", "unsure") \
                and not context.get("pending_question") and not context.get("last_bot"):
            errors.append(f"{cid}: answers a pending question but there is no context")
        for g in groups or ["(none: answers the pending question)"]:
            by_group[g] += 1
        for r in requests:
            by_request[r] += 1
        by_origin[c.get("origin")] += 1
        by_pending[expected.get("answers_pending")] += 1
        hard += c.get("difficulty") == "high"
        if c.get("decision") or c.get("gap"):
            decided.append(cid)

    print(f"{len(data['cases'])} cases | by origin: {dict(by_origin)} | high difficulty: {hard}")
    print("by group:", dict(by_group))
    print("by request:", {r: by_request.get(r, 0) for r in range(1, 13)})
    print("answers_pending:", dict(by_pending))
    uncovered = [r for r in range(1, 13) if by_request.get(r, 0) < 2]
    if uncovered:
        print(f"WARNING: requests with fewer than 2 cases: {uncovered}")
    print(f"Cases with a recorded specification decision: {decided}")
    print(f"{len(data['shortcuts'])} shortcut (button) cases for code tests, not for the model")

    for err in errors:
        print("ERROR:", err)
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
