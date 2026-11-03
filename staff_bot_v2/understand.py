# -*- coding: utf-8 -*-
"""`understand`, the front door of the graph (document 13), as a LangGraph
subgraph:

    read_context -> shortcuts --(a shortcut fired)--------------------> END
                        |
                        +--(nothing fired)--> classify (the model) --(it failed)--> END
                                                    |
                                                    +--> gate --> END

It leaves `route` in the state: where the turn goes next (a subgraph name,
`resume_pending`, `ask_which_pending`, `respond`, a button's target...). The PARENT
graph reads `route` and does the routing; this piece never runs another one.

The state is what `contracts.State` says; all values plain (strict msgpack, document 26).
`context` holds what `read_context` found so later nodes needn't read it again;
`classification` holds the checked router answer, for the gate and the trace.

When the model fails (document 13, decision 8): an invalid answer twice in a row
(`call_model` already retried once) means the person is asked, never a default step; a spend
cap or budget error answers "algo falló" and records it (no silence). Anything else is a
real bug and propagates.

A request that waited from the previous turn is offered ONCE (by `respond`). If the person
writes something else instead, the waiting request is dropped: the new message's own queue
replaces it (a declared choice; otherwise stale requests would pile up).

`queue_go` hands the waiting request its ORIGINAL text in `context["queued_text"]`, because
the tap that resumed it says nothing ("Sí, sigue").

Uses `langgraph` (the graph) and our own adapter for the model (no LangChain).
"""
from __future__ import annotations

from staff_bot_v2 import llm, spend
from staff_bot_v2.contracts import AnswersPending, ResultType, State
from staff_bot_v2.nodes.ask_for_data import Option, QuestionKind
from staff_bot_v2.nodes.classify_request import Classification, RouterContext, classify_request
from staff_bot_v2.nodes.gate import decide
from staff_bot_v2.nodes.read_context import PendingQuestionInfo, UnderstandContext, read_context
from staff_bot_v2.nodes.shared_contact import only_contact_cards
from staff_bot_v2.nodes.shortcuts import is_greeting, resolve_shortcut


def _result(kind: ResultType, **data) -> dict:
    return {"type": kind.value, "data": data}


def _pending_to_dict(p: PendingQuestionInfo) -> dict:
    return {"id": p.id, "kind": p.kind.value, "subject": p.subject, "options": [o.__dict__ for o in p.options],
            "attempts": p.attempts, "draft_id": p.draft_id, "operation_id": p.operation_id, "text": p.text}


def _pending_from_dict(d: dict | None) -> PendingQuestionInfo | None:
    if not d:
        return None
    return PendingQuestionInfo(d["id"], QuestionKind(d["kind"]), d["subject"], tuple(Option(**o) for o in d["options"]),
                               d["attempts"], d["draft_id"], d["operation_id"], d["text"])


def _context_to_dict(u: UnderstandContext) -> dict:
    return {"pending": _pending_to_dict(u.pending) if u.pending else None, "pending_text": u.router.pending_question,
            "last_bot": u.router.last_bot, "earlier_bot": list(u.router.earlier_bot), "previous_user": list(u.router.previous_user), "open_drafts": list(u.router.open_drafts), "recent_operations": list(u.router.recent_operations),
            "open_questions": u.open_questions, "open_proposal_id": u.open_proposal, "channel_source": u.router.channel_source,
            "drafts": [{"id": d.id, "client": d.client, "destination": d.destination} for d in u.drafts],
            "file_names": list(u.router.file_names)}


def _router_context(ctx: dict) -> RouterContext:
    return RouterContext(pending_question=ctx["pending_text"], last_bot=ctx["last_bot"],
                         earlier_bot=tuple(ctx.get("earlier_bot") or ()), previous_user=tuple(ctx.get("previous_user") or ()), open_drafts=tuple(ctx["open_drafts"]),
                         recent_operations=tuple(ctx.get("recent_operations") or ()), channel_source=ctx["channel_source"],
                         file_names=tuple(ctx["file_names"]))


def _classification_to_dict(c: Classification) -> dict:
    return {"requests": list(c.requests), "groups": list(c.groups), "answers_pending": c.answers_pending.value,
            "operation_reference": c.operation_reference, "special": c.special, "notes": list(c.notes)}


def _classification_from_dict(d: dict) -> Classification:
    return Classification(tuple(d["requests"]), tuple(d["groups"]), AnswersPending(d["answers_pending"]),
                          d["operation_reference"], d["special"], tuple(d["notes"]))


def fallback_for(state: State) -> dict:
    """What the shortcuts did before the agent took the greeting and the contact card (document 50, step 10): the answer for a message the agent did NOT take (it handed it off, it failed, the budget or the provider's cap).
    Deterministic and with no model, so a hello is never answered «no estoy seguro de lo que necesitas» (PED-12) and a shared contact still reaches its own flow. `{}` when it is neither."""
    inp, ctx = state["input"], state.get("context") or {}
    text = inp.get("text", "")
    if only_contact_cards(inp.get("files")) and not text.strip():
        return {"route": "shared_contact", "classification": {"shortcut": "shared_contact"}}
    if not inp.get("files") and is_greeting(text):
        pending = ctx.get("pending")
        if pending is None:
            return {"route": "respond", "result": _result(ResultType.GREETING), "classification": {"shortcut": "greeting"}}
        return {"route": "respond", "result": _result(ResultType.GREETING, pending_text=pending["text"]), "classification": {"shortcut": "greeting_pending"}}
    return {}


def make_understand(get_conn, adapter, agent_adapter=None, base_url: str = "", storage=None, reader_adapter=None):
    """The uncompiled `StateGraph`. `get_conn` gives a database connection when a node needs
    one; `adapter` is the model provider (Sonnet 5.5, document 13)."""
    from langgraph.graph import END, START, StateGraph

    def read_context_node(state: State) -> dict:
        user, inp = state["user"], state["input"]
        found = read_context(get_conn(), user["tenant_id"], user["salesperson_id"],
                             channel_source=inp["channel_source"], message_text=inp.get("text", ""),
                             file_names=tuple(f["name"] for f in inp.get("files") or []))
        pending = found.pending
        return {
            "context": _context_to_dict(found),
            "pending_question": None if pending is None else {
                "id": pending.id, "type": pending.kind.value, "draft_id": pending.draft_id,
                "operation_id": pending.operation_id, "missing_fields": [],
                "options": [o.value for o in pending.options]},
            "route": "",  # nothing decided yet this turn
        }

    def shortcuts_node(state: State) -> dict:
        inp, ctx = state["input"], state["context"]
        queue = list(state.get("request_queue") or [])
        from staff_bot_v2 import portal_verification   # a message that is only digits, from a person a portal is waiting a code from, is that code: no model
        if portal_verification.receive(get_conn(), state["user"]["tenant_id"], state["user"]["salesperson_id"], inp.get("text", "")):
            return {"route": "respond", "classification": {"shortcut": "portal_code"}, "result": _result(ResultType.GENERAL_ANSWER, text="Gracias, ya lo tengo. Sigo con tu búsqueda.")}
        shortcut = resolve_shortcut(
            text=inp.get("text", ""), button_id=(inp.get("button") or {}).get("id"),
            pending=_pending_from_dict(ctx["pending"]), queue=queue, has_files=bool(inp.get("files")),
            open_proposal=ctx.get("open_proposal_id"), drafts=ctx.get("drafts") or [], contact_cards=only_contact_cards(inp.get("files")), agent_takes_over=agent_adapter is not None)
        if shortcut is None:
            return {}
        route, update = shortcut.route, {"classification": {"shortcut": shortcut.route}}
        merged = {**ctx, "shortcut_data": shortcut.data}
        if route == "greeting":
            update.update(route="respond", result=_result(ResultType.GREETING))
        elif route == "greeting_pending":
            update.update(route="respond", result=_result(ResultType.GREETING, pending_text=ctx["pending"]["text"]))
        elif route == "stale_button":
            update.update(route="respond", result=_result(
                ResultType.NOT_DONE, reason="esa opción ya no está vigente. Dime qué necesitas."))
        elif route == "quote_link":   # a tap on «Cotización N»: the quotation made ahead, «being prepared» or the one-tap link, by code (document 55)
            from staff_bot_v2 import portal_prefetch
            conn = get_conn()
            texts = portal_prefetch.button_reply(conn, state["user"]["tenant_id"], state["user"]["salesperson_id"], shortcut.data["kind"], shortcut.data["number"], base_url)
            if len(texts) > 1:   # the text for the client goes first and ALONE (it is forwarded as it is); the quotation message is the answer of the turn
                from staff_bot_v2 import outbound, person_numbers
                with conn.cursor() as cur:
                    number = person_numbers.reply_number(cur, state["user"]["tenant_id"], state["user"]["salesperson_id"])
                    if not number:
                        cur.execute("SELECT whatsapp FROM vendedores WHERE id = %s AND tenant_id = %s", (state["user"]["salesperson_id"], state["user"]["tenant_id"]))
                        found = cur.fetchone()
                        number = found[0] if found else None
                if number:
                    for i, extra in enumerate(texts[:-1]):
                        outbound.enqueue_message(conn, state["user"]["tenant_id"], state["user"]["salesperson_id"], number, "text", {"body": extra}, sort_order=i, idempotency_key=f"quote_button:{state['input'].get('sid')}:{i}", commit=True)
            update.update(route="respond", result=_result(ResultType.GENERAL_ANSWER, text=texts[-1]))
        elif route == "photos":   # a tap on «📷 Ver fotos»: one collage per option of that search, then a line (document 55)
            from staff_bot_v2 import outbound, person_numbers, portal_prefetch, portal_quotes
            conn = get_conn()
            tenant_id, person_id = state["user"]["tenant_id"], state["user"]["salesperson_id"]
            reply = portal_quotes.photos_reply(conn, tenant_id, person_id, shortcut.data["job"], base_url)
            sent, without = reply if reply is not None else (None, [])
            with conn.cursor() as cur:
                number = person_numbers.reply_number(cur, tenant_id, person_id)
                if not number:
                    cur.execute("SELECT whatsapp FROM vendedores WHERE id = %s AND tenant_id = %s", (person_id, tenant_id))
                    found = cur.fetchone()
                    number = found[0] if found else None
            if not sent or not number:
                update.update(route="respond", result=_result(ResultType.GENERAL_ANSWER, text=portal_prefetch.STALE_BUTTON if reply is None else "Esa búsqueda no tiene fotos para mostrar."))
            else:
                for i, body in enumerate(sent):
                    outbound.enqueue_message(conn, tenant_id, person_id, number, "attachment", body, sort_order=i, idempotency_key=f"photos:{state['input'].get('sid')}:{i}", commit=True)
                lacking = (" No encontré fotos de la opción " + " ni de la ".join(str(n) for n in without) + ".") if without else ""
                update.update(route="respond", result=_result(ResultType.GENERAL_ANSWER, text="Esas son las fotos de las opciones." + lacking))
        elif route == "queue_drop":
            update.update(route="respond", request_queue=[], result=_result(
                ResultType.GENERAL_ANSWER, text="Listo, lo dejo. Dime qué necesitas."))
        elif route == "queue_go":
            first, *rest = queue
            merged["queued_text"] = first["text"]
            update.update(route=first["group"], requests=[first["request"]], request_queue=rest)
        elif route == "resume_pending":
            merged["reply"] = shortcut.data["reply"]
            update["route"] = route
        else:  # confirm/correct/discard a proposal, reminders, payments, close a notice
            update["route"] = route
            if route == "reminders":
                update["requests"] = [10]
        update["context"] = merged
        return update

    def after_shortcuts(state: State) -> str:
        if state.get("route"):
            return END
        return "agent" if agent_adapter is not None else "classify"

    def after_agent(state: State) -> str:
        return END if state.get("route") else "classify"

    def classify_node(state: State) -> dict:
        user, inp, ctx = state["user"], state["input"], state["context"]
        router_context = _router_context(ctx)
        try:
            found = classify_request(get_conn(), user["tenant_id"], adapter, text=inp.get("text", ""),
                                     context=router_context, salesperson_id=user["salesperson_id"])
        except llm.InvalidOutputError:
            has_context = bool(ctx["pending_text"] or ctx["last_bot"])
            found = Classification((), ("unclear",), AnswersPending.NO if has_context else AnswersPending.NOT_APPLICABLE,
                                   None, "unclear", ("the model's answer was invalid twice: asking the person",))
        except (spend.BudgetExceeded, spend.ProviderCapError) as error:
            control = dict(state.get("control") or {})
            control["errors"] = [*control.get("errors", []), f"understand: {type(error).__name__}"]
            return {"route": "respond", "result": _result(ResultType.NOT_AVAILABLE), "control": control,
                    "classification": {"failed": type(error).__name__}}
        return {"classification": _classification_to_dict(found), "requests": list(found.requests),
                "operation_reference": found.operation_reference, "answers_pending": found.answers_pending.value}

    def after_classify(state: State) -> str:
        return END if state.get("route") else "gate"

    def gate_node(state: State) -> dict:
        ctx = state["context"]
        decision = decide(_classification_from_dict(state["classification"]),
                          text=state["input"].get("text", ""), pending=_pending_from_dict(ctx["pending"]))
        update = {"route": decision.route, "requests": list(decision.requests),
                  "request_queue": list(decision.queue), "classification": {
                      **state["classification"], "notes": list(decision.notes)}}
        if decision.result is not None:
            update["result"] = decision.result
        if decision.reply is not None:
            update["context"] = {**ctx, "reply": decision.reply}
        return update

    graph = StateGraph(State)
    graph.add_node("read_context", read_context_node)
    graph.add_node("shortcuts", shortcuts_node)
    graph.add_node("classify", classify_node)
    graph.add_node("gate", gate_node)
    graph.add_edge(START, "read_context")
    graph.add_edge("read_context", "shortcuts")
    if agent_adapter is not None:
        from staff_bot_v2.agent import make_agent_node
        graph.add_node("agent", make_agent_node(get_conn, agent_adapter, base_url, storage, reader_adapter, fallback_for))   # document 50: the front-door agent decides first; what it does not take goes on to the router
        graph.add_conditional_edges("shortcuts", after_shortcuts, ["agent", END])
        graph.add_conditional_edges("agent", after_agent, ["classify", END])
    else:
        graph.add_conditional_edges("shortcuts", after_shortcuts, ["classify", END])
    graph.add_conditional_edges("classify", after_classify, ["gate", END])
    graph.add_edge("gate", END)
    return graph
