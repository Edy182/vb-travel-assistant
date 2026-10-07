# -*- coding: utf-8 -*-
"""The evaluation set of `read_material` (`evals/staff_v2/material_cases.json`) and its judge, checked WITHOUT a model.

A "perfect model" is simulated from each case's own labels: if the judge reports a problem for it, the label or the judge is wrong, not
a model. This is what keeps a typo in a label from being blamed on a model later, when it costs money to find out. It also proves the
judge CAN fail (a sloppy model is simulated and must be caught), or a green run would mean nothing."""
import importlib.util
import json
import os
import sys
from datetime import date

import pytest

from staff_bot_v2.nodes.read_material import MaterialOutput, Read

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
CASES = os.path.join(ROOT, "evals", "staff_v2", "material_cases.json")


def _runner():
    sys.path.insert(0, ROOT)
    spec = importlib.util.spec_from_file_location("run_node_cases", os.path.join(ROOT, "evals", "staff_v2", "run_node_cases.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


runner = _runner()
DATA = json.load(open(CASES, encoding="utf-8"))
NAMES = {"primary_passenger": "client_name", "supplier_name": "supplier", "client_phone": "client_phone"}


def _perfect(case) -> MaterialOutput:
    """What a flawless model would answer, made from the labels. Every quote is the first words of the material (always literal)."""
    quote = case["material"][:15]
    fields = {name: Read(value=None, quote=None, unsure=False) for name in MaterialOutput.model_fields if name != "price_basis"}
    basis = "total"
    for name, want in case.get("expected", {}).items():
        if name == "operation_date_precision":   # not a field the model fills: «month» is said by giving YYYY-MM, «unknown» by `sale_date_unknown` (REG-21)
            if want == "unknown":
                fields["sale_date_unknown"] = Read(value="true", quote=case["material"], unsure=False)
            continue
        key = NAMES.get(name, name)
        value = ", ".join(str(a) for a in want) if isinstance(want, list) else str(want)
        if name == "operation_date" and case["expected"].get("operation_date_precision") == "month":
            value = value[:7]
        # a date's quote is the whole material: a real model quotes the words WITH the year when the text has it, and the rule about a
        # year that was not stated (`read_material._year_stated`) looks at the quote
        fields[key] = Read(value=value, quote=case["material"] if name.endswith("_date") else quote, unsure=name in case.get("doubtful", []))
    for name in case.get("doubtful", []):
        if NAMES.get(name, name) not in fields or fields[NAMES.get(name, name)].value is None:
            fields[NAMES.get(name, name)] = Read(value="1", quote=quote, unsure=True)
    if case.get("price_unclear"):
        fields["price"] = Read(value="24000", quote=quote, unsure=False)
        basis = "per_person"
    return MaterialOutput(**fields, price_basis=basis)


def _judge(case):
    _, _, _, judge = runner._material_call(case, [])
    return judge


def test_the_file_is_well_formed():
    ids = [c["id"] for c in DATA["cases"]]
    assert len(ids) == len(set(ids)) >= 30
    strict, lenient = set(DATA["fields"]["strict"]), set(DATA["fields"]["lenient"])
    known = strict | lenient | {"operation_date", "operation_date_precision"}   # the date of the sale or quote (REG-21) is judged by its own rule, not by strict/lenient
    for case in DATA["cases"]:
        assert case["material"].strip() and case["origin"] in ("written", "real")
        for key in ("expected",):
            assert set(case.get(key, {})) <= known, (case["id"], set(case[key]) - known)
        for key in ("empty", "none_or_doubtful", "doubtful"):
            assert set(case.get(key, [])) <= known, (case["id"], key)
        assert not set(case.get("empty", [])) & set(case.get("expected", {})), f"{case['id']}: a field is both expected and empty"
        for field in ("departure_date", "return_date", "payment_due_date"):
            if field in case.get("expected", {}):
                date.fromisoformat(case["expected"][field])


@pytest.mark.parametrize("case", DATA["cases"], ids=lambda c: c["id"])
def test_a_perfect_model_gets_no_problem_on_any_case(case):
    assert _judge(case)(_perfect(case)) == [], case["note"] if "note" in case else ""


def test_the_judge_can_fail_each_kind_of_error():
    base = next(c for c in DATA["cases"] if c["id"] == "m09")           # has expected, empty and a none_or_doubtful field
    perfect = _perfect(base)
    judge = _judge(base)
    quote = base["material"][:15]

    def with_(**changes):
        return perfect.model_copy(update=changes)

    kinds = lambda output: {kind for kind, _ in judge(output)}
    assert kinds(with_(destination=Read(value="Cancún", quote=quote, unsure=False))) == {"WRONG"}
    assert kinds(with_(destination=Read(value=None, quote=None, unsure=False))) == {"MISSED"}
    assert kinds(with_(commission=Read(value="3000", quote=quote, unsure=False))) == {"INVENTED"}
    assert kinds(with_(currency=Read(value="MXN", quote=quote, unsure=False))) == {"INVENTED"}         # confident where ambiguous
    assert kinds(with_(currency=Read(value="MXN", quote=quote, unsure=True))) == set()                  # ...but doubted is fine
    assert kinds(with_(price=Read(value="41800", quote="texto que no esta en el material", unsure=False))) == {"MISSED"}  # made-up quote: dropped
    hotel_case = next(c for c in DATA["cases"] if c["id"] == "m16")
    assert {k for k, _ in _judge(hotel_case)(_perfect(hotel_case).model_copy(update={"hotel": Read(value="Hilton", quote=hotel_case["material"][:15], unsure=False)}))} == {"FORM"}
    per_person = next(c for c in DATA["cases"] if c["id"] == "m04")
    assert {k for k, _ in _judge(per_person)(_perfect(per_person).model_copy(update={"price_basis": "total"}))} == {"INVENTED"}
    doubtful = next(c for c in DATA["cases"] if c["id"] == "m27")
    silent = _perfect(doubtful).model_copy(update={"price": Read(value="50000", quote=doubtful["material"][:15], unsure=False)})
    assert {k for k, _ in _judge(doubtful)(silent)} == {"UNFLAGGED"}


def test_the_cases_that_set_traps_really_set_them():
    """A trap case that a lazy 'copy the numbers' model would pass is not a trap."""
    by_id = {c["id"]: c for c in DATA["cases"]}
    assert by_id["m04"]["price_unclear"] and by_id["m05"]["price_unclear"] and by_id["m06"]["price_unclear"]
    assert "commission" in by_id["m23"]["empty"] and "commission" in by_id["m19"]["empty"] and "supplier_name" in by_id["m20"]["empty"]
    assert by_id["m12"]["expected"]["price"] == "52500"    # the LAST price of the chat, not the first (60,000)
    assert by_id["m11"]["expected"]["return_date"] == "2027-04-13"  # the day they leave, not the day they land


def test_the_questions_a_reply_case_answers_are_the_ones_the_bot_really_asks():
    """`asked` is the wording of `ask_for_data.FIELD_PHRASE`, or the set would measure a prompt the bot never sends."""
    from staff_bot_v2.nodes.ask_for_data import FIELD_PHRASE
    replies = [c for c in DATA["cases"] if "asked" in c]
    assert len(replies) >= 10
    for case in replies:
        assert case["asked"] and all(a in FIELD_PHRASE.values() for a in case["asked"]), (case["id"], case["asked"])


def test_a_correction_case_says_which_kind_of_summary_it_corrects_and_never_also_carries_a_question():
    corrections = [c for c in DATA["cases"] if "correcting" in c]
    assert len(corrections) >= 10
    for case in corrections:
        assert case["correcting"] in ("quote", "sale") and "asked" not in case, case["id"]
