# -*- coding: utf-8 -*-
"""The query subgraph, wired (document 07, requests 4 and 12): a question about the agency's data, or a general question.

    START --(request 4)---> ask     : plan_query -> search / aggregate / look up -> compose_answer + verify_figures  (or asks which operation)
       +----(request 12)--> general : answer_general

And the way back in, when the person answers "which one?" (`answer`, called by the parent graph's `resume_pending`).

DECLARED DECISIONS (each reversible; the reasons and the practice behind them are in document 06, "Built: the query subgraph"):
- **One tool call, not a loop.** Document 18 and slice 3 of document 21: start with a single tool-calling call and add the bounded loop only if an evaluation shows a question that
  needs two. So `iteration_control` and `cut_off` (document 07) are not built, and rule CST-07 (the 5-round cap) has nothing to cap yet. The plan is a typed structure the code checks
  (`plan_query.check_plan`), which is also what keeps the model from choosing anything but one of the fixed tools.
- **Steps are functions inside one node per request**, like the documents subgraph: none pauses, and each extra node is one more checkpoint write per turn (document 26).
- **The model never sees who is asking, an id, or a table.** Permissions (the franchise, whose commission) are applied by the tools from the session (`query_tools`).
- **A question about ONE operation that matches several asks which** (CST-02) with two or three data points each; the row it leaves is answered from the database, not from a paused graph.
- **`read_document` (the fourth tool) is not built**: the text of a document is not stored yet (transcription is not wired), so there is nothing to read. A question that needs
  it is answered honestly as unsupported.

Uses `langgraph` (the graph) and our own adapter for the model (no LangChain).
"""
from __future__ import annotations

from datetime import date

from staff_bot_v2 import llm, register_flow, spend, wording
from staff_bot_v2.contracts import ResultType, State, User
from staff_bot_v2.nodes import ask_for_data as afd
from staff_bot_v2.nodes.ask_for_data import AnswerOutcome, Option, QuestionKind
from staff_bot_v2.nodes.answer_general import answer_general
from staff_bot_v2.nodes.compose_answer import compose_answer, render, render_detail
from staff_bot_v2.nodes.find_operation import asks_for_a_folio, folio_in
from staff_bot_v2.focus import conversation_of, in_focus as _in_focus, with_focus as _with_focus
from staff_bot_v2.nodes.plan_query import CheckedPlan, plan_query
from staff_bot_v2.nodes.query_tools import aggregate_summary, look_up_supplier, operation_detail, search_operations
from staff_bot_v2.summaries import format_date

FLOW = "query"
QUERY_REQUEST, GENERAL_REQUEST = 4, 12
UNSUPPORTED = ("eso todavía no lo sé ver por aquí. Sí puedo contestar sobre tus ventas, cotizaciones, comisiones, pagos, viajes y proveedores (lo que dicen los documentos todavía no lo leo).")


def _say(kind: ResultType, **data) -> dict:
    return {"result": {"type": kind.value, "data": data}}


def _options(results: dict) -> list[Option]:
    """Two or three data points per candidate (CST-02): the destination, the dates or the price, the folio."""
    out = []
    for op_id, op in zip(results["ids"], results["operations"]):
        when = format_date(date.fromisoformat(op["departure_date"])) if op.get("departure_date") else None
        detail = " · ".join(part for part in (op["destination"], when, f"folio {op['folio']}" if op.get("folio") else None, "cancelada" if wording.status_tag(op.get("status")) else None) if part)
        out.append(Option(str(op_id), op["client"], detail))
    return out


def _run_plan(conn, user: User, plan: CheckedPlan, *, today) -> dict:
    if plan.tool == "aggregate_summary":
        return aggregate_summary(conn, user, plan.metric, date_from=plan.date_from, date_to=plan.date_to, today=today, whose=plan.whose)
    if plan.tool == "look_up_supplier":
        return look_up_supplier(conn, user, supplier=plan.supplier, person=plan.person)
    return search_operations(conn, user, client=plan.client, destination=plan.destination, type=plan.operation_type, status=plan.status,
                             folio_number=plan.folio_number, booking_number=plan.booking_number, date_field=plan.date_field, date_from=plan.date_from, date_to=plan.date_to)


def _answer(conn, adapter, user: User, question: str, results: dict, *, listing: bool = False, card: bool = False) -> dict:
    """The database ids never go to the model (and so are never "figures" `verify_figures` would accept): they stay in the code, which used them to ask which one.
    A `listing` (the person asked for several operations, no one in particular) is built by code: always the same list, in order, no model and no comment of its own (document 07, update 2026-10-03)."""
    shown = {key: value for key, value in results.items() if key not in ("ids", "focus_id")}
    if listing:
        return _say(ResultType.QUERY, text=render(shown))
    if card:   # the person asked for the operation itself, not for one fact about it: the whole record as a card, built by code (document 07, CST-10 and CST-11)
        return _say(ResultType.QUERY, text=render_detail(shown["operations"][0]))
    text, _ = compose_answer(conn, user["tenant_id"], adapter, question=question, results=shown, salesperson_id=user["salesperson_id"])
    return _say(ResultType.QUERY, text=text)


def ask_step(conn, adapter: llm.ProviderAdapter, user: User, text: str, *, today, recent_bot: tuple[str, ...] = (), focus: tuple[int, str, str] | None = None,
             previous_user: tuple[str, ...] = ()) -> dict:
    """From a question to: the answer, or which operation it is about, or that it cannot be answered. `recent_bot` and `focus` are the conversation's context (document 20, sheet 1
    and section 1): with them a follow-up ("y la franquicia", "de qué vendedor es") is read against what was just said; without them nothing changes."""
    tenant_id = user["tenant_id"]
    try:
        plan = plan_query(conn, tenant_id, adapter, message_text=text, today=today, salesperson_id=user["salesperson_id"], recent_bot=recent_bot,
                          focus=focus[1:] if focus else None, previous_user=previous_user)
    except llm.InvalidOutputError:
        return _say(ResultType.UNCLEAR)  # never guess what to read
    if plan.tool == "unsupported":
        return _say(ResultType.NOT_DONE, reason=UNSUPPORTED)
    if focus and plan.tool == "search_operations" and plan.one_operation and not (plan.client or plan.destination or plan.folio_number or plan.booking_number):
        # The model said the question is about ONE operation and named none: the referent is the one in focus. The code decides that, from what the model said and what is stored.
        detail = operation_detail(conn, user, focus[0])
        return _with_focus(_answer(conn, adapter, user, text, detail, card=plan.whole_record), focus[0]) if detail else _say(ResultType.NOT_FOUND)
    results = _run_plan(conn, user, plan, today=today)
    if plan.tool == "search_operations" and asks_for_a_folio(text):
        # "folio 7", "dime del folio 7": the person asked for THE OPERATION (the footer of every list invites it), not for one fact about it: the whole record as a card, built by code (document 07, update 2026-10-03)
        if results["total"] == 0:
            return _say(ResultType.NOT_FOUND, folio=folio_in(text))
        detail = operation_detail(conn, user, results["ids"][0]) if results["total"] == 1 else None
        if detail is not None:
            return _with_focus(_say(ResultType.QUERY, text=render_detail(detail["operations"][0])), results["ids"][0])
    operation_id = results.get("focus_id")   # a figure that comes from ONE operation leaves that operation in focus
    if plan.tool == "search_operations" and plan.one_operation:
        if results["total"] == 0:
            return _say(ResultType.NOT_FOUND)
        if results["total"] > 1:
            subject = {"flow": FLOW, "purpose": "which", "question": text, "whole_record": plan.whole_record}
            _, messages = afd.open_question(conn, tenant_id, user["salesperson_id"], QuestionKind.WHICH_OPERATION, subject, _options(results))
            return {"output": messages}
        operation_id = results["ids"][0]
        results = operation_detail(conn, user, operation_id) or results
    return _with_focus(_answer(conn, adapter, user, text, results, listing=plan.tool == "search_operations" and not plan.one_operation, card=plan.whole_record), operation_id)   # `check_plan` keeps whole_record only for ONE operation of search_operations


def general_step(conn, adapter: llm.ProviderAdapter, user: User, text: str, conversation=None) -> dict:
    return _say(ResultType.GENERAL_ANSWER, text=answer_general(conn, user["tenant_id"], adapter, message_text=text, salesperson_id=user["salesperson_id"], conversation=conversation))


def answer(conn, adapter: llm.ProviderAdapter, user: User, outcome: AnswerOutcome) -> dict:
    """The person chose which operation they meant. The id comes from the options WE stored; the question is read again from the row, and the operation is read again from the
    database (it is checked against the franchise once more, by the tool)."""
    if outcome.subject.get("purpose") != "which":
        raise ValueError(f"a {FLOW} question with no known purpose: {outcome.subject}")
    detail = operation_detail(conn, user, int(outcome.answer["value"]))
    if detail is None:
        return _say(ResultType.NOT_FOUND)
    return _with_focus(_answer(conn, adapter, user, outcome.subject["question"], detail, card=bool(outcome.subject.get("whole_record"))), int(outcome.answer["value"]))


def make_query(get_conn, adapter: llm.ProviderAdapter):
    """The (uncompiled) `StateGraph` of the subgraph. The connection is never in the state."""
    from langgraph.graph import END, START, StateGraph

    from staff_bot_v2 import query_agent   # EXPERIMENT, off unless QUERY_AGENT=1 (document 07, «Experiment: queries as an agent»)

    def _wording_text(state: State) -> str:
        return (state.get("context") or {}).get("queued_text") or state["input"].get("text", "")

    def _guarded(state: State, run) -> dict:
        try:
            return run()
        except (spend.BudgetExceeded, spend.ProviderCapError) as error:
            control = dict(state.get("control") or {})
            control["errors"] = [*control.get("errors", []), f"query: {type(error).__name__}"]
            return {**_say(ResultType.NOT_AVAILABLE), "control": control}

    def ask(state: State) -> dict:
        if query_agent.enabled():
            return _guarded(state, lambda: query_agent.agent_ask_step(get_conn(), adapter, state["user"], _wording_text(state), today=register_flow.local_today(state),
                                                                      conversation=conversation_of(get_conn(), state["user"], state)))
        context = state.get("context") or {}
        recent = tuple(line for line in [context.get("last_bot"), *(context.get("earlier_bot") or ())] if line)
        return _guarded(state, lambda: ask_step(get_conn(), adapter, state["user"], _wording_text(state), today=register_flow.local_today(state), recent_bot=recent,
                                                focus=_in_focus(get_conn(), state["user"], state), previous_user=tuple(context.get("previous_user") or ())))

    def general(state: State) -> dict:
        return _guarded(state, lambda: general_step(get_conn(), adapter, state["user"], _wording_text(state), conversation_of(get_conn(), state["user"], state, with_operation=False)))

    def by_request(state: State) -> str:
        first = (state.get("requests") or [None])[0]
        if first == QUERY_REQUEST:
            return "ask"
        if first == GENERAL_REQUEST:
            return "general"
        raise ValueError(f"the query subgraph got request {first!r}; it handles {QUERY_REQUEST} and {GENERAL_REQUEST}")

    graph = StateGraph(State)
    graph.add_node("ask", ask)
    graph.add_node("general", general)
    graph.add_conditional_edges(START, by_request, ["ask", "general"])
    graph.add_edge("ask", END)
    graph.add_edge("general", END)
    return graph


__all__ = ["FLOW", "answer", "ask_step", "general_step", "make_query"]
