# -*- coding: utf-8 -*-
"""Free check (no model): every field of the graph state declared in `staff_bot_v2/contracts.py::State` (document 20, section 1) has someone who WRITES it and someone who READS it.

Why it exists: on 2026-09-30 `active_operation` ("the operation being discussed", kept between turns) was declared and never written or read, and the query subgraph shipped without
the conversation memory the design gave it. A declared field nobody uses is a piece of the design that was silently not built. The rule is in CLAUDE.md ("Fidelidad a los diseños").

A field may be unused only if it is in `DECLARED_DEVIATIONS` WITH its reason and the document that records it: a silent deviation fails the check, a declared one is listed.

    python evals/staff_v2/sin_contratos_huecos.py        # exit 1 if a field has no writer or no reader and is not a declared deviation

Heuristic, on purpose simple: a WRITE is `"field":` in a dict that is returned (or `field=`), a READ is `["field"]`, `.get("field")` or `get("field")`, all in non-test code. Resetting a field to empty in
`respond.py` (what must not live between turns) is not a use.
"""
import ast
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
CODE = ROOT / "staff_bot_v2"

# field -> (why it is not written/read, where that decision is recorded). Every entry is a deviation Edgar can overrule.
DECLARED_DEVIATIONS = {
    "work": ("draft, proposal and version ride in database rows (`drafts`, `proposals.version_read`), not in the state, so the conversation survives a new message on the thread "
             "(document 05, section 15); the query has no loop, so there is no round counter", "docs/staff-bot/06-subgraph-register-convert.md, 'Built: the register flow' and 'query subgraph'"),
}


def state_fields() -> list[str]:
    tree = ast.parse((CODE / "contracts.py").read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef) and node.name == "State":
            return [item.target.id for item in node.body if isinstance(item, ast.AnnAssign)]
    raise SystemExit("State not found in contracts.py")


def code_lines() -> list[tuple[str, str]]:
    lines = []
    for path in sorted(CODE.rglob("*.py")):
        if "tests" in path.parts or path.name == "contracts.py" or "__pycache__" in path.parts:
            continue
        for line in path.read_text(encoding="utf-8").splitlines():
            if path.name == "respond.py" and re.search(r'"(work|result|output|requests)": ', line):
                continue  # the reset of what must not live between turns
            lines.append((path.name, line))
    return lines


def main() -> int:
    lines = code_lines()
    failures = 0
    print(f"{'field':<20}{'writes':>8}{'reads':>8}")
    for field in state_fields():
        write = re.compile(rf'"{field}"\s*:|\b{field}\s*=(?!=)')
        read = re.compile(rf'\["{field}"\]|get\("{field}"\)')
        writes = sum(1 for _, line in lines if write.search(line))
        reads = sum(1 for _, line in lines if read.search(line))
        note = ""
        if writes == 0 or reads == 0:
            if field in DECLARED_DEVIATIONS:
                reason, where = DECLARED_DEVIATIONS[field]
                note = f"  declared deviation ({where})"
            else:
                note = "  <-- NOT USED and not a declared deviation"
                failures += 1
        print(f"{field:<20}{writes:>8}{reads:>8}{note}")
    if failures:
        print(f"\n{failures} declared field(s) of the state nobody writes or reads. Build it, or record the deviation in DECLARED_DEVIATIONS with its reason (Edgar decides).")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
