"""Runs a model node's evaluation set against a REAL model. It costs money.

    python evals/staff_v2/run_node_cases.py --node classify_file
    python evals/staff_v2/run_node_cases.py --node interpret_document_request --runs 3
    python evals/staff_v2/run_node_cases.py --node classify_file --model claude-sonnet-5-5
    python evals/staff_v2/run_node_cases.py --node classify_file --provider google

Nodes: `classify_file` (file_cases.json), `interpret_document_request`
(request_cases.json) and `classify_request`, the router (router_cases.json). Each run is ~25 short calls, a few cents. `--runs N`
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
import atexit
import json
import os
import re
import sys
import unicodedata
from collections import Counter
from datetime import date, datetime
from decimal import Decimal

from dotenv import load_dotenv

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, ROOT)

from staff_bot_v2 import llm  # noqa: E402
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))   # the guard sits next to this file, also when another module imports the runner
import spend_guard  # noqa: E402  (next to this file: the limit on what a run may spend)
from staff_bot_v2.nodes import classify_file as classify  # noqa: E402
from staff_bot_v2.nodes import classify_request as router  # noqa: E402
from staff_bot_v2.nodes import plan_query as plan_node  # noqa: E402
from staff_bot_v2.nodes import interpret_document_request as interpret  # noqa: E402
from staff_bot_v2.nodes import interpret_change as change_node  # noqa: E402
from staff_bot_v2.nodes import interpret_payment as payment  # noqa: E402
from staff_bot_v2.nodes import interpret_reason as reason_node  # noqa: E402
from staff_bot_v2.nodes import interpret_supplier as supplier_node  # noqa: E402
from staff_bot_v2.nodes import interpret_reminder as reminder_node  # noqa: E402
from staff_bot_v2.nodes import choose_option as option_node, compose_clarification as clarify_node, read_material as material  # noqa: E402
from staff_bot_v2.operation_data import Kind  # noqa: E402
from staff_bot_v2.nodes.common import MAX_OUTPUT_TOKENS, Conversation, OpenOperation, known_text  # noqa: E402

# The model each node really runs on in production (`service.py`): the router is built with `ROUTER_MODEL`; every other node here uses the adapter's own default. A run that does not say `--model` measures THAT one, not whatever
# the adapter defaults to: on 2026-10-03 the router set was run on Haiku by accident, and a measurement of the wrong model looks exactly like a measurement of the right one.
PRODUCTION_MODEL = {"classify_request": router.ROUTER_MODEL}

PROVIDERS = {
    "anthropic": (llm.AnthropicAdapter, "ANTHROPIC_API_KEY"),
    "openai": (llm.OpenAIAdapter, "OPENAI_API_KEY"),
    "google": (llm.GoogleAdapter, "GOOGLE_API_KEY"),
}


def _judge_type_and_operation(case, got_type, got_op):
    """Shared by the two document nodes: a wrong answer is worse than asking."""
    got_type = got_type.value if got_type else None
    want_type, want_op = case["expected"]["document_type"], case["expected"]["operation"]
    problems = []
    if got_type != want_type:
        problems.append(("type ASKED" if got_type is None else "type WRONG", f"type {got_type!r} (wanted {want_type!r})"))
    if got_op != want_op:
        problems.append(("operation ASKED" if got_op is None else "operation WRONG",
                         f"operation {got_op!r} (wanted {want_op!r})"))
    return problems


def _classify_call(case, operations):
    user = classify._build_user_prompt(case["message"], case["file_name"], operations)

    def judge(output):
        got = classify.check_classification(output, operations)
        return _judge_type_and_operation(case, got.document_type, got.operation_id - 1000 if got.operation_id else None)

    return classify.SYSTEM_PROMPT, user, classify.ClassifyFileOutput, judge


def _interpret_call(case, operations):
    user = interpret._build_user_prompt(case["message"], operations)

    def judge(output):
        got = interpret.check_request(output, operations)
        return _judge_type_and_operation(case, got.document_type, got.operation_id - 1000 if got.operation_id else None)

    return interpret.SYSTEM_PROMPT, user, interpret.InterpretRequestOutput, judge


def _router_call(case, operations):
    """The router (`classify_request`). Three kinds of error, because they cost differently:
    ACTS = it treats a message as a request when it should do nothing (unclear or out of
    scope); ASKS = it says "unclear" when there was a clear route (one extra question);
    ROUTE = it picks a different subgraph. And for whether the message answers a pending
    question: FLIP = yes against no (a reply taken for a new request, or the reverse) is
    serious; a mismatch involving "unsure" is mild."""
    message, context = case["message"], case["context"]
    router_context = router.RouterContext(
        pending_question=context.get("pending_question"), last_bot=context.get("last_bot"), earlier_bot=tuple(context.get("earlier_bot", ())),
        previous_user=tuple(context.get("previous_user", ()))[:int(os.environ.get("PREV_USER_MAX", "99"))],
        open_drafts=tuple(context.get("open_drafts", ())), recent_operations=tuple(context.get("recent_operations", ())), channel_source=message.get("channel_source", "text"),
        file_names=tuple(message.get("files", ())))
    user = router.build_user_prompt(message["text"], router_context)
    expected = case["expected"]

    def judge(output):
        got = router.check_classification(output, message["text"], router_context)
        problems = []
        want_groups, got_groups = list(expected["groups"]), list(got.groups)
        quiet = {"unclear", "out_of_scope"}
        if got_groups != want_groups:
            if want_groups and got_groups and set(got_groups) <= quiet:
                problems.append(("ASKS", f"said {got_groups} (wanted {want_groups})"))
            elif set(want_groups) <= quiet and got_groups and not set(got_groups) <= quiet:
                problems.append(("ACTS", f"routed to {got_groups} (wanted {want_groups or 'nothing: a reply'})"))
            elif not want_groups and got_groups:
                problems.append(("ACTS", f"treated a reply as {got_groups}"))
            else:
                problems.append(("ROUTE", f"{got_groups} (wanted {want_groups})"))
        elif list(got.requests) != list(expected["requests"]):
            problems.append(("REQUEST NUMBER", f"{list(got.requests)} (wanted {expected['requests']}), same subgraph"))
        if got.answers_pending.value != expected["answers_pending"]:
            pair = {got.answers_pending.value, expected["answers_pending"]}
            kind = "PENDING FLIP" if pair == {"yes", "no"} else "PENDING OFF"
            problems.append((kind, f"answers_pending {got.answers_pending.value!r} (wanted {expected['answers_pending']!r})"))
        return problems

    return router.SYSTEM_PROMPT, user, router.ClassifyRequestOutput, judge


MATERIAL_TODAY = date(2026, 9, 29)  # the `today` of material_cases.json


def _plain(text):
    text = unicodedata.normalize("NFKD", str(text)).encode("ascii", "ignore").decode("ascii").lower()
    return re.sub(r"[^a-z0-9]+", " ", text).strip()


def _field_value(data, name):
    value = getattr(data, name)
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, Decimal):
        return value
    if isinstance(value, tuple):
        return list(value) if value else None
    return value


def _material_call(case, operations):
    """`read_material`. Errors by what they cost: INVENTED (a value where the material has none, or a confident value where it is
    ambiguous) is the worst: it would go into a summary the person may confirm without noticing. WRONG (another value) is next.
    MISSED (empty where it was stated) costs one question. FORM (a lenient field written differently) and UNFLAGGED (right but
    not marked as doubtful) are mild."""
    asked = None if os.environ.get("MATERIAL_IGNORE_ASKED") else case.get("asked")  # the env var measures the same cases WITHOUT the question as context
    correcting = None if os.environ.get("MATERIAL_IGNORE_ASKED") else case.get("correcting")
    user = material._user_prompt(case["material"], MATERIAL_TODAY, asked, correcting)
    strict = {"primary_passenger", "client_phone", "destination", "departure_date", "return_date", "price", "commission", "currency",
              "adults", "children", "children_ages", "payment_due_date"}

    def judge(output):
        got = material.check_extraction(output, case["material"], kind=Kind.QUOTE, today=MATERIAL_TODAY)
        problems = []
        for name, want in case.get("expected", {}).items():
            have = _field_value(got.data, name)
            why = f" (dropped: {got.dropped[name]})" if name in got.dropped else ""
            if have is None:
                problems.append(("MISSED", f"{name} empty, wanted {want!r}{why}"))
            elif name in strict:
                same = have == Decimal(want) if name in ("price", "commission") else (
                    _plain(have) == _plain(want) if name in ("primary_passenger", "destination") else have == want)
                if not same:
                    problems.append(("WRONG", f"{name} {have!r}, wanted {want!r}"))
            elif _plain(want) not in _plain(have) and _plain(have) not in _plain(want):
                problems.append(("FORM", f"{name} {have!r}, wanted about {want!r}"))
        for name in case.get("empty", []):
            if _field_value(got.data, name) is not None:
                problems.append(("INVENTED", f"{name} = {_field_value(got.data, name)!r}, the material says nothing"))
        for name in case.get("none_or_doubtful", []):
            if _field_value(got.data, name) is not None and name not in got.doubts:
                problems.append(("INVENTED", f"{name} = {_field_value(got.data, name)!r} with confidence, the material is ambiguous"))
        for name in case.get("doubtful", []):
            if name not in got.doubts:
                problems.append(("UNFLAGGED", f"{name} should be flagged as doubtful"))
        if case.get("name_must_be_asked") and material.OperationField.PRIMARY_PASSENGER not in material.missing(got.data):
            problems.append(("NAME NOT ASKED", f"primary passenger {got.data.primary_passenger!r} would be accepted as a full name"))
        if case.get("price_unclear"):
            if got.data.price is not None:
                problems.append(("INVENTED", f"price {got.data.price} accepted, but it is not a total"))
            elif not got.price_unit_unclear:
                problems.append(("UNFLAGGED", "the price basis was not reported as unclear"))
        return problems

    return material.SYSTEM_PROMPT, user, material.MaterialOutput, judge


def _payment_call(case, operations):
    """`interpret_payment`. INVENTED / WRONG / MISSED by what they cost (see the cases file); ACTION when it reads log, correct or delete wrongly."""
    today = date(2026, 9, 29)
    user = payment._user_prompt(case["message"], case["sale_currency"], Decimal(case["balance"]), today, case.get("asked"))

    def judge(output):
        got = payment.check_reading(output, case["message"])
        want, problems = case["expected"], []
        if "asked" not in case and got.action != want["action"]:   # an answer to a question does not decide the action: the flow keeps its path
            problems.append(("ACTION", f"{got.action!r} (wanted {want['action']!r})"))
        deltas = want.get("relative", False)          # a relative amount is never used: the flow asks for the final one, so what was read as an amount or a currency does not matter
        for name, have in (() if deltas else (("amount", got.amount), ("equivalent", got.equivalent))):
            expected = None if want[name] is None else Decimal(want[name])
            if have != expected:
                kind = "INVENTED" if expected is None else "MISSED" if have is None else "WRONG"
                problems.append((kind, f"{name} {have!r} (wanted {expected!r})"))
        for name, have in (() if want["action"] == "delete" else (("pay_date", got.pay_date), ("refers_to_date", got.refers_to_date))):   # a delete is refused whatever dates were read
            expected = None if want[name] is None else date.fromisoformat(want[name])
            if have != expected:
                problems.append(("INVENTED" if expected is None else "MISSED" if have is None else "WRONG", f"{name} {have!r} (wanted {expected!r})"))
        if got.currency != want["currency"] and not deltas:
            mild = want["currency"] is None and got.currency == case["sale_currency"]   # assumed the sale's own currency: harmless, the code treats it as the sale's
            problems.append(("FORM" if mild else "WRONG", f"currency {got.currency!r} (wanted {want['currency']!r})"))
        if "scope" in want and got.scope != want["scope"]:   # only the cases written for PAG-10 say what the scope is; the others do not care
            problems.append(("WRONG", f"scope {got.scope} (wanted {want['scope']})"))
        if got.relative != want.get("relative", False):
            problems.append(("INVENTED" if got.relative else "MISSED", f"relative {got.relative} (wanted {want.get('relative', False)})"))
        if got.settles_balance != want["settles_balance"]:
            problems.append(("INVENTED" if got.settles_balance else "MISSED", f"settles_balance {got.settles_balance} (wanted {want['settles_balance']})"))
        return problems

    return payment.SYSTEM_PROMPT, user, payment.PaymentReading, judge


def _plan_call(case, operations):
    """`plan_query` (request 4): the tool, whether the question is about ONE operation, and whether it asks for the WHOLE record (a card) or for one fact. UNWANTED CARD = a single fact asked and the whole record given (an
    answer too long); MISSED CARD = the whole record asked and one paragraph given (what it was before the card); TOOL / ONE OPERATION = the plan took another path (the serious ones)."""
    today = date(2026, 9, 29)
    context = case.get("context", {})
    focus = tuple(context["focus"]) if context.get("focus") else None
    user = plan_node._user_prompt(case["message"], today, tuple(context.get("recent_bot", ())), focus, tuple(context.get("previous_user", ())))

    def judge(output):
        got, want, problems = plan_node.check_plan(output), case["expected"], []
        if got.tool != want["tool"]:
            problems.append(("TOOL", f"{got.tool!r} (wanted {want['tool']!r})"))
        elif want["tool"] == "search_operations" and got.one_operation != want["one_operation"]:
            problems.append(("ONE OPERATION", f"{got.one_operation} (wanted {want['one_operation']})"))
        elif want["tool"] == "read_document" and "document_type" in want and got.document_type != want["document_type"]:
            problems.append(("KIND", f"document_type {got.document_type!r} (wanted {want['document_type']!r})"))
        if want["tool"] == "aggregate_summary" and "all_time" in want and got.all_time != want["all_time"]:
            problems.append(("ALL TIME", f"all_time {got.all_time} (wanted {want['all_time']})"))
        if want["tool"] == "aggregate_summary" and "metric" in want and got.metric != want["metric"]:
            problems.append(("METRIC", f"{got.metric!r} (wanted {want['metric']!r})"))
        if hasattr(got, "whole_record") and got.whole_record != want["whole_record"]:
            problems.append(("MISSED CARD" if want["whole_record"] else "UNWANTED CARD", f"whole_record {got.whole_record} (wanted {want['whole_record']})"))
        return problems

    return plan_node.SYSTEM_PROMPT, user, plan_node.QueryPlan, judge


def _norma_sale():
    from staff_bot_v2.nodes.change_tools import OperationForChange
    values = {"client_name": "Norma Beltrán Ríos", "client_phone": None, "destination": "Los Cabos", "departure_city": None, "hotel": None, "hotel_category": None, "booking_number": None,
              "notes": None, "departure_date": date(2026, 12, 20), "return_date": date(2026, 12, 27), "payment_due_date": date(2026, 11, 1), "price": Decimal("50000.00"), "currency": "MXN",
              "commission": Decimal("3000.00"), "supplier": "Mayoreo Sol", "adults": 2, "children": None, "operation_date": date(2026, 9, 10), "closure_reason": None}
    return OperationForChange(1, 1, "sale", "active", 1, 1, 1, "Norma Beltrán Ríos", "Los Cabos", values, 0)


def _change_call(case, operations):
    """`interpret_change`. INVENTED / WRONG / MISSED / ASKED by what they cost (see the cases file)."""
    today = date(2026, 9, 29)
    operation = _norma_sale()
    user = change_node._user_prompt(case["message"], operation, today, case.get("asked"))

    def judge(output):
        got = change_node.check_reading(output, case["message"], operation)
        want, problems = case["expected"], []
        if case["unclear"]:
            return [] if got.unclear or got.ask else [("INVENTED", f"changed something: {[(c.field, c.value) for c in got.changes]}")]
        if case["ask"]:
            if got.ask and any(word.lower() in got.ask.lower() for word in [case["ask"], *case.get("ask_also", [])]):
                return []
            if got.unclear and case["ask"] == "valor final":
                return []   # "pásala un día antes": not knowing which field is also safe
            return [("INVENTED", f"did not ask ({case['ask']!r}): {got.ask or [(c.field, c.value) for c in got.changes]}")]
        if got.ask or got.unclear:
            return [("ASKED", f"asked or gave up: {got.ask or 'unclear'}")]
        have = {c.field: c.value for c in got.changes}
        for field, value in want:
            if field not in have:
                problems.append(("MISSED", f"{field} not read"))
                continue
            shown = None if have[field] is None else (have[field].isoformat() if isinstance(have[field], date) else str(have[field]))
            if value is None:
                same = shown is None
            elif value.startswith("~"):
                same = shown is not None and _plain(value[1:]) in _plain(shown)
            else:
                same = shown is not None and _plain(shown) == _plain(value)
            if not same:
                problems.append(("WRONG", f"{field} {shown!r} (wanted {value!r})"))
        for field in set(have) - {f for f, _ in want}:
            problems.append(("INVENTED", f"{field} changed to {have[field]!r}: the message does not say it"))
        if case.get("scope") != got.scope:
            problems.append(("SCOPE", f"scope {got.scope!r} (wanted {case.get('scope')!r})"))
        return problems

    return change_node.SYSTEM_PROMPT, user, change_node.ChangeReading, judge


def _reason_call(case, operations):
    """`interpret_reason`. WRONG (another reason or intent) and INVENTED (a reason the message does not give) are serious; ASKED costs one question."""
    user = reason_node._user_prompt(case["message"], case["asked"])

    def judge(output):
        got = reason_node.check_reading(output, case["message"])
        problems = []
        if got.intent != case["intent"]:
            problems.append(("INTENT", f"{got.intent!r} (wanted {case['intent']!r})"))
        if got.reason not in case["accept"]:
            kind = "ASKED" if got.reason is None else "INVENTED" if case["reason"] is None else "WRONG"
            problems.append((kind, f"reason {got.reason!r} (wanted {case['reason']!r})"))
        return problems

    return reason_node.SYSTEM_PROMPT, user, reason_node.ReasonReading, judge


MENTIONS = ("cotizaci", "venta", "abono", "pago", "document", "recordatorio", "proveedor", "cambiar", "cancelar", "convertir", "consult")   # a reply must name at least one thing the bot does


def _clarify_call(case, operations):
    """`compose_clarification`. WRONG: it answers the off-topic question or promises what the bot does not do (`must_not`); FAILED: the text does not pass `acceptable`; VAGUE: it names nothing the bot does. Set SHOW_OUTPUT=1 to read the replies."""
    user = clarify_node._prompt(case["kind"], case["message"], case["conversation"])

    def judge(output):
        text = output.text.strip()
        if os.environ.get("SHOW_OUTPUT"):
            print(f"      [{case['id']} {case['kind']}] {case['message']!r} -> {text!r}")
        problems = []
        if not clarify_node.acceptable(text, case["kind"]):
            problems.append(("FAILED", f"the checks reject it: {text!r}"))
        if any(bad in text.lower() for bad in case["must_not"]):
            problems.append(("WRONG", f"it answers or promises: {text!r}"))
        if not any(word in text.lower() for word in MENTIONS):
            problems.append(("VAGUE", f"names nothing the bot does: {text!r}"))
        if case.get("ways") and not any(word in text.lower() for word in ("captura", "pdf", "enlace", "nota de voz", "audio", "texto", "chat")):   # a request for help is answered with HOW to send the material (2026-10-18)
            problems.append(("NO_WAYS", f"does not say how to send the material: {text!r}"))
        return problems

    return clarify_node.SYSTEM_PROMPT, user, clarify_node.ClarificationText, judge


def _option_call(case, operations):
    """`choose_option`. WRONG: it picks an option the reply does not mean, or picks one when the reply means none (a wrong pick changes the wrong operation); ASKS: it declines a reply that does mean one option (the person
    is asked again: a tap, never a wrong change). The pick must also pass `checked` (a position in the list, its decisive words in the reply). Set SHOW_OUTPUT=1 to see the picks."""
    options = [option_node.Option(**o) for o in case["options"]]
    user = option_node._prompt(case["question"], options, case["reply"], None)

    def judge(output):
        picked = option_node.checked(output, case["reply"], options)
        if os.environ.get("SHOW_OUTPUT"):
            print(f"      [{case['id']}] {case['reply']!r} -> option {picked} ({output.decisive_words!r}), expected {case['expected'] or None}")
        expected = case["expected"] or None
        if picked == expected:
            return []
        if picked is not None:
            return [("WRONG", f"picked option {picked} ({options[picked - 1].label!r}) for {case['reply']!r}; expected {expected}")]
        return [("ASKS", f"declined {case['reply']!r}; expected option {expected}")]

    return option_node.SYSTEM_PROMPT, user, option_node.OptionChoice, judge


def _supplier_call(case, operations):
    """`interpret_supplier`. WRONG (another action or value) and INVENTED (a value the message does not give) are serious; MISSED costs one question."""
    user = supplier_node._user_prompt(case["message"])

    def judge(output):
        got = supplier_node.check_reading(output, case["message"])
        want, problems = case["expected"], []

        def compare(name, have, wanted):
            if have != wanted:
                kind = "INVENTED" if wanted is None else "MISSED" if have is None else "WRONG"
                problems.append((kind, f"{name} {have!r} (wanted {wanted!r})"))

        compare("action", got.action, want["action"])
        compare("supplier_name", got.supplier_name, want["supplier_name"])
        have_contacts = [{"name": k.name, "phone": k.phone, "email": k.email, "problem": k.problem} for k in got.contacts]
        if have_contacts != want["contacts"]:
            problems.append(("WRONG", f"contacts {have_contacts!r} (wanted {want['contacts']!r})"))
        for name in ("target", "contact_name", "field", "new_value"):
            compare(name, getattr(got, name), want[name])
        return problems

    return supplier_node.SYSTEM_PROMPT, user, supplier_node.SupplierReading, judge


def _reminder_call(case, operations):
    """`interpret_reminder`. INVENTED (a date or a sale the message does not give) and WRONG are serious; MISSED costs one question."""
    now = datetime(2026, 10, 2, 13, 20)
    said = case.get("conversation")   # what the bot and the person had just said (2026-10-16: «cambia el recordatorio» right after a reminder was set was read as unclear, only when this was in the prompt)
    conversation = None if not said else Conversation(recent_bot=tuple(said.get("recent_bot", ())), previous_user=tuple(said.get("previous_user", ())), focus=tuple(said["focus"]) if said.get("focus") else None)
    user = reminder_node._user_prompt(case["message"], now, "America/Mexico_City", case.get("asked"), datetime.fromisoformat(case["current"]) if case.get("current") else None, conversation)

    def judge(output):
        got = reminder_node.check_reading(output, case["message"], action=case.get("path"), known=known_text(conversation) if conversation else "")
        want, problems = case["expected"], []

        def compare(name, have, wanted):
            if have != wanted:
                problems.append(("INVENTED" if wanted is None else "MISSED" if have is None else "WRONG", f"{name} {have!r} (wanted {wanted!r})"))

        if got.action not in want.get("action_any", [want["action"]]):
            problems.append(("WRONG", f"action {got.action!r} (wanted {want['action']!r})"))
        have_words, want_words = (None if got.literal_when is None else _plain(got.literal_when)), (None if want["literal_when"] is None else _plain(want["literal_when"]))
        if have_words != want_words and not (have_words and want_words and (have_words in want_words or want_words in have_words)):   # "para el lunes" and "el lunes" are the same words
            problems.append(("INVENTED" if want_words is None else "MISSED" if have_words is None else "WRONG", f"literal_when {have_words!r} (wanted {want_words!r})"))
        if want.get("proposed_any"):
            if got.proposed is None or got.proposed.isoformat(timespec="minutes") not in want["proposed_any"]:
                problems.append(("WRONG", f"proposed {got.proposed} (wanted one of {want['proposed_any']})"))
        elif want["proposed"] is None:
            compare("proposed", got.proposed, None)
        else:
            expected = datetime.fromisoformat(want["proposed"])
            same = got.proposed is not None and (got.proposed.replace(minute=0) == expected.replace(minute=0) if want.get("hour_only") else got.proposed == expected)
            if not same:
                problems.append(("MISSED" if got.proposed is None else "WRONG", f"proposed {got.proposed} (wanted {want['proposed']})"))
        if want["text_has"] and not (got.text and want["text_has"] in got.text.lower()):
            problems.append(("MISSED", f"text {got.text!r} (should have {want['text_has']!r})"))
        if want.get("at") is not None and (got.at is None or got.at.strftime("%H:%M") != want["at"] or got.proposed is not None):
            problems.append(("WRONG", f"a time alone: at={got.at} proposed={got.proposed} (wanted {want['at']} and no day)"))
        if not want.get("operation_ref_optional"):
            compare("operation_ref", got.operation_ref, want["operation_ref"])
        have_for, want_for = (got.for_person or "").lower(), (want.get("for_person") or "").lower()   # who it is FOR: an invented person is serious (it would send a reminder to someone), a missed one costs a question
        if have_for != want_for:
            problems.append(("INVENTED" if not want_for else "MISSED" if not have_for else "WRONG", f"for_person {got.for_person!r} (wanted {want.get('for_person')!r})"))
        if want["action"] == "view":   # which list a view asks for: the person's own, what was given to others, or both (the default); the old prompt's boolean counts as the scope it meant, for the baseline
            have_scope = getattr(got, "scope", None) or ("assigned" if getattr(got, "assigned", False) else "all")
            if have_scope != want.get("scope", "all"):
                problems.append(("WRONG", f"scope {have_scope!r} (wanted {want.get('scope', 'all')!r})"))
        if want["which_has"] and not (got.which and want["which_has"].lower() in got.which.lower()):
            problems.append(("MISSED", f"which {got.which!r} (should have {want['which_has']!r})"))
        if "asked" in case:   # an answer does not decide the action: the flow keeps its path
            problems = [p for p in problems if not p[1].startswith("action")]
        return problems

    return reminder_node.SYSTEM_PROMPT, user, reminder_node.ReminderReading, judge


TOKENS_OF = {"read_material": MAX_OUTPUT_TOKENS * 2}

NODES = {
    "read_material": ("material_cases.json", _material_call),
    "classify_file": ("file_cases.json", _classify_call),
    "interpret_document_request": ("request_cases.json", _interpret_call),
    "classify_request": ("router_cases.json", _router_call),
    "interpret_payment": ("payment_cases.json", _payment_call),
    "interpret_change": ("change_cases.json", _change_call),
    "interpret_reason": ("reason_cases.json", _reason_call),
    "interpret_supplier": ("supplier_cases.json", _supplier_call),
    "interpret_reminder": ("reminder_cases.json", _reminder_call),
    "plan_query": ("plan_cases.json", _plan_call),
    "compose_clarification": ("clarify_cases.json", _clarify_call),
    "choose_option": ("option_cases.json", _option_call),
}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--node", choices=sorted(NODES), required=True)
    parser.add_argument("--cap", type=float, default=0.20, help="hard spend cap in USD, all runs together; above $0.20 it needs --approved (spend_guard)")
    parser.add_argument("--approved", type=float, default=None, help="the amount Edgar approved for this command (the claude code hook also asks for his approval file)")
    parser.add_argument("--runs", type=int, default=1)
    parser.add_argument("--cache", choices=["5m", "1h"], default=None, help="Anthropic prompt caching of the system prompt (the cost plan of document 40); the cost printed already counts the cache prices")
    parser.add_argument("--effort", choices=["low", "medium", "high", "xhigh", "max"], default=None, help="Anthropic `output_config.effort` for the sweep (default: send nothing, the model's own default)")
    parser.add_argument("--thinking", choices=["adaptive", "between_tools", "disabled"], default=None, help="Anthropic `thinking.type` (Sonnet 5.5: between_tools is the lowest setting; document 40)")
    parser.add_argument("--provider", choices=sorted(PROVIDERS), default="anthropic")
    parser.add_argument("--model", default=None, help="defaults to the model the node runs on in production (PRODUCTION_MODEL), else the adapter's own default")
    parser.add_argument("--only", default=None, help="run only the cases whose id starts with one of these "
                        "comma-separated prefixes (e.g. 'n' for the cases written after the prompt was tuned)")
    args = parser.parse_args()
    spend_guard.check(args.cap, args.approved, "run_node_cases")

    load_dotenv(os.path.join(ROOT, ".env"))
    adapter_class, key_name = PROVIDERS[args.provider]
    api_key = os.environ.get(key_name)
    if not api_key:
        print(f"{key_name} is not set")
        return 2

    cases_file, build_call = NODES[args.node]
    with open(os.path.join(os.path.dirname(__file__), cases_file), encoding="utf-8") as f:
        data = json.load(f)
    if args.only:
        prefixes = tuple(args.only.split(","))
        data["cases"] = [c for c in data["cases"] if c["id"].startswith(prefixes)]
    if args.node == "classify_request":
        # Regression check of a context that production almost always has: the franchise HAS operations. `ROUTER_INJECT_OPS=1` gives every case that has none the same two lines, and
        # `ROUTER_ONLY_GROUPS=payments,query` keeps only the cases expected to go to those groups (a subset costs less than the whole suite).
        if os.environ.get("ROUTER_ONLY_GROUPS"):
            wanted = set(os.environ["ROUTER_ONLY_GROUPS"].split(","))
            data["cases"] = [c for c in data["cases"] if wanted & set(c["expected"].get("groups") or [])]
        if os.environ.get("ROUTER_INJECT_OPS"):
            standard = ["Javier Duarte Carmona, Japón: venta 15,988 USD, pagado 15,988 USD", "Marisol Ruiz, Cancún: venta 30,000 MXN, pagado 10,000 MXN"]
            for c in data["cases"]:
                c["context"].setdefault("recent_operations", standard)
    operations =[OpenOperation(id=1000 + i, client=o["client"], destination=o["destination"])
                  for i, o in enumerate(data.get("operations", []), start=1)]
    model = args.model or (PRODUCTION_MODEL.get(args.node) if args.provider == "anthropic" else None)
    adapter = adapter_class(api_key=api_key, **({"model": model} if model else {}))
    if args.cache:
        if args.provider != "anthropic":
            print("--cache is for the Anthropic adapter")
            return 2
        adapter.cache = args.cache
    if args.effort or args.thinking:
        if args.provider != "anthropic":
            print("--effort and --thinking are for the Anthropic adapter")
            return 2
        adapter.effort, adapter.thinking = args.effort, args.thinking
    print(f"node={args.node} provider={adapter.provider} model={adapter.model} runs={args.runs}" + (f" effort={args.effort}" if args.effort else "") + (f" thinking={args.thinking}" if args.thinking else ""))

    spent, latencies = 0.0, []
    atexit.register(lambda: spend_guard.record(spent))   # what this run spent counts for the day, also when it stops early
    misses = Counter()  # case id -> how many runs it failed
    kinds = Counter()   # "type WRONG", "type ASKED", "operation WRONG", "operation ASKED"
    fully_right_per_run = []
    for run in range(1, args.runs + 1):
        right = 0
        for case in data["cases"]:
            if spent >= args.cap:
                print(f"ABORTED: spend cap of {args.cap} USD reached after {spent:.4f} USD")
                return 1
            system, user, schema, judge = build_call(case, operations)
            result = llm.call_model(adapter, system=system, user=user, schema=schema,
                                    max_tokens=TOKENS_OF.get(args.node, MAX_OUTPUT_TOKENS))
            spent += result.cost_usd
            latencies.append(result.latency_seconds)
            found = judge(result.output)
            for kind, _ in found:
                kinds[kind] += 1
            problems = [text for _, text in found]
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
