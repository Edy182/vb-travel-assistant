# -*- coding: utf-8 -*-
"""The parent graph: one turn of the staff bot, from a message to the outbox.

    START -> understand --(route)--> documents ---------+
                              |----> query ------------+
                              |----> register ----------+
                              |----> proposal ----------+  (Confirmar / Corregir / Descartar)
                              |----> resume_pending ----+--> respond -> END
                              |----> not_built ---------+
                              +----> respond (a greeting, unclear, a stale button...)

`understand` (document 13) leaves `route` in the state and this graph does the routing, so no piece
ever runs another one. `respond` (document 16) is the only exit: every path ends there, and
nothing but `respond` writes to the outbox.

`resume_pending` is where a reply to an open question lands. It reads the question from its
database row (`ask_for_data.answer_question`), not from a paused graph: a live pause is abandoned
when a new message arrives on its thread (document 05, section 15), the row is not. A NEW topic while
a question is open is routed by `understand` like any request and leaves the question open.

`not_built`: the pieces that do not exist yet answer honestly that they can't do it yet, instead
of failing or pretending. Each one is replaced by its real subgraph as it is built.

Uses `langgraph`.
"""
from __future__ import annotations

import psycopg
from langgraph.types import RetryPolicy

from staff_bot_v2 import change_flow, chat_upload, contact_flow, documents_agent, documents_flow, download_links, llm, notice_flow, payment_flow, query_flow, register_agent, register_flow, reminder_flow, spend, supplier_flow
from staff_bot_v2.contracts import ResultType, State
from staff_bot_v2.focus import conversation_of
from staff_bot_v2.nodes import choose_option, compose_clarification, which_pending
from staff_bot_v2.nodes.ask_for_data import AnswerStatus, Reply, answer_question
from staff_bot_v2.respond import make_respond
from staff_bot_v2.understand import make_understand

# LangGraph's RetryPolicy (document 20, section 6: transient errors are retried with growing delay, up to 3, "only where retrying is safe"), on the nodes where it
# IS safe: no model call inside, so a re-run costs nothing and cannot stretch a turn past `inbound.LEASE_SECONDS` (derived from the model calls a turn can make), and
# every effect in them is idempotent (the outbox key, the proposal's fingerprint, the question that is reused). Only a dropped or refused database connection is retried:
# LangGraph's default would retry almost any exception, including a spent budget (`spend.BudgetExceeded`), which must never be retried (TRA-07).
TRANSIENT_DB_ERRORS = (psycopg.OperationalError, psycopg.InterfaceError)
DB_RETRY = RetryPolicy(max_attempts=3, initial_interval=0.5, backoff_factor=2.0, retry_on=TRANSIENT_DB_ERRORS)

# The pieces `understand` may hand the turn to, and the node each one runs in.
BUILT_ROUTES = {"documents": "documents", "register_convert": "register", "query": "query", "payments": "payments", "notices": "notices", "upload_link": "upload_link", "chat_uploaded": "chat_uploaded", "change_cancel": "change", "suppliers": "suppliers", "reminders": "reminders", "resume_pending": "resume_pending", "shared_contact": "shared_contact", "respond": "respond",
                "ask_which_pending": "ask_which", "resume_draft": "resume_draft",
                "confirm_proposal": "proposal", "correct_proposal": "proposal", "discard_proposal": "proposal"}


def _result(kind: ResultType, **data) -> dict:
    return {"type": kind.value, "data": data}


def make_turn_graph(get_conn, adapter: llm.ProviderAdapter, storage, *, base_url: str,
                    router_adapter: llm.ProviderAdapter | None = None, register_adapter: llm.ProviderAdapter | None = None,
                    query_adapter: llm.ProviderAdapter | None = None, documents_agent_adapter: llm.ProviderAdapter | None = None,
                    change_agent_adapter: llm.ProviderAdapter | None = None, agent_adapter: llm.ProviderAdapter | None = None,
                    message_adapter: llm.ProviderAdapter | None = None):
    """The (uncompiled) `StateGraph` of a turn. `get_conn` gives a database connection (never in the
    state); `adapter` is the model of the document nodes; `router_adapter` the one of `understand`'s
    classifier (it defaults to `adapter`; production gives it the stronger model, document 13); `register_adapter` the one that
    reads the material of a quote or sale (defaults to the router's: production gives it `read_material.READ_MATERIAL_MODEL`); `query_adapter` answers questions about the data
    (document 20, sheets 7 and 8: Sonnet; it defaults to the router's, which is the same model);
    `storage` keeps the files; `base_url` is the public address the signed download links are built on."""
    from langgraph.graph import END, START, StateGraph

    # Registry of who answers a question, by the `flow` the asking piece wrote in the question's subject.
    register_model = register_adapter or router_adapter or adapter
    query_model = query_adapter or router_adapter or adapter
    answerers = {
        documents_flow.FLOW: lambda conn, user, outcome, state: documents_flow.answer(conn, storage, user, outcome, base_url,
                                                                                    reader=documents_flow.kept_reader(conn, register_model, storage, user, register_flow.local_today(state))),
        register_flow.FLOW: lambda conn, user, outcome, state: register_flow.answer_turn(state, conn, register_model, outcome, storage),
        which_pending.FLOW: lambda conn, user, outcome, state: which_answered(conn, user, outcome, state),
        query_flow.FLOW: lambda conn, user, outcome, state: query_flow.answer(conn, query_model, user, outcome, storage, register_model),
        change_flow.FLOW: lambda conn, user, outcome, state: change_flow.answer(conn, adapter, user, outcome, today=register_flow.local_today(state), agent_adapter=change_agent_adapter),
        supplier_flow.FLOW: lambda conn, user, outcome, state: supplier_flow.answer(conn, adapter, user, outcome),
        contact_flow.FLOW: lambda conn, user, outcome, state: contact_flow.answer(conn, user, outcome),
        reminder_flow.FLOW: lambda conn, user, outcome, state: reminder_flow.answer(conn, adapter, user, outcome, now=register_flow.local_now(state), agent_adapter=register_model),
        payment_flow.FLOW: lambda conn, user, outcome, state: payment_flow.answer(conn, adapter, user, outcome, today=register_flow.local_today(state), storage=storage, agent_adapter=register_model),
    }

    def apply_answer(state: State, question_id: int, reply: Reply) -> dict:
        """A reply applied to one open question, from its row: answered (its flow goes on), asked again, on hold, or gone."""
        user = state["user"]
        conn = get_conn()
        outcome = answer_question(conn, user["tenant_id"], user["salesperson_id"], question_id, reply)
        if outcome.status == AnswerStatus.GONE:
            return {"result": _result(ResultType.NOT_DONE, reason="esa pregunta ya no está vigente. Dime qué necesitas.")}
        if outcome.status != AnswerStatus.ANSWERED:  # asked again, or left on hold: the outcome carries what to say
            return {"output": [m.model_dump() for m in outcome.messages]}
        flow = outcome.subject.get("flow")
        if flow not in answerers:
            control = dict(state.get("control") or {})
            control["errors"] = [*control.get("errors", []), f"resume_pending: no answerer for flow {flow!r}"]
            return {"result": _result(ResultType.NOT_AVAILABLE), "control": control}
        return answerers[flow](conn, user, outcome, state)  # already a state update: {"result": ...} or {"output": ...}

    def resume_pending(state: State) -> dict:
        reply = Reply(**state["context"]["reply"])
        if documents_agent.save_enabled() and not reply.button_id and reply.text:   # EXPERIMENT (DOCUMENTS_SAVE_AGENT=1): a typed answer to «¿De quién es este archivo?» that no option matches is read by the agent
            try:
                better = documents_agent.interpret_owner_reply(get_conn(), documents_agent_adapter or adapter, state["user"], state["pending_question"]["id"], reply.text,
                                                               conversation_of(get_conn(), state["user"], state))
            except (spend.BudgetExceeded, spend.ProviderCapError) as error:
                control = dict(state.get("control") or {})
                control["errors"] = [*control.get("errors", []), f"resume_pending: {type(error).__name__}"]
                return {"result": _result(ResultType.NOT_AVAILABLE), "control": control}
            reply = better or reply
        if not reply.button_id and reply.text:   # words that no option matches («la de Cancún», «el de Marisol») are read against the options the code stored
            try:
                better = choose_option.interpret_option_reply(get_conn(), register_model, state["user"], state["pending_question"]["id"], reply.text, conversation_of(get_conn(), state["user"], state))
            except (spend.BudgetExceeded, spend.ProviderCapError):
                better = None   # a spend limit never loses the old behaviour: the question is asked again
            reply = better or reply
        return apply_answer(state, state["pending_question"]["id"], reply)

    def which_answered(conn, user, outcome, state) -> dict:
        """The person chose which question the doubtful message answered: it is applied to THAT one, or dropped if it was something else."""
        chosen = outcome.answer["value"]
        if chosen == which_pending.NEW_TOPIC:
            return {"result": _result(ResultType.GENERAL_ANSWER, text="Va. Dime qué necesitas.")}
        return apply_answer(state, int(chosen), Reply(**outcome.subject["reply"]))

    def ask_which(state: State) -> dict:
        user, reply = state["user"], state["context"].get("reply") or {"text": state["input"].get("text", ""), "button_id": None}
        return {"output": which_pending.open_which_pending(get_conn(), user["tenant_id"], user["salesperson_id"], reply)}

    def resume_draft(state: State) -> dict:
        return register_flow.resume_node(state, get_conn(), register_model)

    def proposal(state: State) -> dict:
        proposal_id = state["context"]["shortcut_data"]["proposal_id"]
        return register_flow.handle_proposal(get_conn(), state["user"], state["route"], proposal_id, today=register_flow.local_today(state), storage=storage)

    def upload_link(state: State) -> dict:
        """The name of an exported chat arrived as the whole message (Twilio does not deliver the file): the answer is the one-hour upload link (document 34 B)."""
        user = state["user"]
        try:
            token = chat_upload.create_token(user["tenant_id"], user["salesperson_id"])
        except download_links.MissingSecretError:
            return {"result": _result(ResultType.NOT_AVAILABLE)}
        return {"result": _result(ResultType.GENERAL_ANSWER, text=chat_upload.link_reply(token, base_url))}

    def chat_uploaded(state: State) -> dict:
        return register_flow.ask_chat_kind(get_conn(), state["user"], int(state["context"]["shortcut_data"]["document_id"]), storage)

    def not_built(state: State) -> dict:
        return {"result": _result(ResultType.NOT_DONE, reason="eso todavía no lo sé hacer por aquí.")}

    def unclear_assist(state: State) -> dict:
        """EXPERIMENT (`REGISTER_AGENT=1`, document 06): a message the router could not place, while a registration is in progress: the agent decides whether they ask to throw it away (the confirmation is asked)."""
        if state["input"].get("files"):
            return {}
        text = (state.get("context") or {}).get("queued_text") or state["input"].get("text", "")
        try:
            update = register_flow.unclear_step(get_conn(), register_model, state["user"], text)
            return {**update, "result": None} if update else {}   # the question REPLACES the router's «no estoy seguro»: `respond` would send both
        except (spend.BudgetExceeded, spend.ProviderCapError):
            return {}   # a spend limit never loses the fixed answer

    def clarify(state: State) -> dict:
        """`unclear` and `out_of_scope` answered by a reply written for that message (`CLARIFY_REPLY=1`, 2026-10-16) instead of the fixed template, by the query path's model (Sonnet 5.5 in production: measured 15 of 15 on the cases where Haiku 5.5 offered what the bot cannot do). Any failure leaves the fixed template: the result stays as the router left it."""
        result = state.get("result") or {}
        if state["input"].get("files"):
            return {}
        context = state.get("context") or {}
        recent = [line for line in [context.get("last_bot"), *(context.get("earlier_bot") or [])] if isinstance(line, str) and line]
        user = state["user"]
        try:
            text = compose_clarification.compose_clarification(get_conn(), user["tenant_id"], query_model, kind=result.get("type", ""), message=state["input"].get("text", ""),
                                                                conversation=recent, salesperson_id=user["salesperson_id"])
        except (spend.BudgetExceeded, spend.ProviderCapError):
            return {}   # a spend limit never loses the fixed answer
        return {"result": _result(ResultType.GENERAL_ANSWER, text=text)} if text else {}

    def node_of(state: State) -> str:
        return BUILT_ROUTES.get(state["route"], "not_built")

    def clarifies(state: State) -> bool:
        """The reply for a message the bot cannot act on (`unclear`, `out_of_scope`) is WRITTEN for it by the model when `CLARIFY_REPLY=1`; the fixed template is only the net under it. ONE rule, used by every way into `respond`."""
        return node_of(state) == "respond" and compose_clarification.enabled() and (state.get("result") or {}).get("type") in (ResultType.UNCLEAR.value, ResultType.OUT_OF_SCOPE.value)

    def by_route(state: State) -> str:
        node = node_of(state)
        if register_agent.enabled():
            unclear = node == "respond" and (state.get("result") or {}).get("type") == ResultType.UNCLEAR.value
            # «Descartar» with a registration open and no operation named is understood by the router as cancelling a saved operation («¿Cuál cancelo?», seen with the real model, 2026-10-05)
            cancel_with_no_name = node == "change" and (state.get("requests") or [None])[0] == change_flow.CANCEL_REQUEST and not state.get("operation_reference")
            if unclear or cancel_with_no_name:
                return "unclear_assist"
        if clarifies(state):
            return "clarify"
        return node

    def after_assist(state: State) -> str:
        """The agent asked to confirm a discard (an output is waiting): say it. Otherwise the turn goes where the router sent it, and a message that is still `unclear` after the assistant had nothing to do (no draft open)
        goes to the reply written for it, not to the fixed template: before 2026-10-18 this edge went straight to `respond` and, with `REGISTER_AGENT=1`, «gracias» and «ayúdame con una venta» never reached `clarify`."""
        if state.get("output"):
            return "respond"
        return "clarify" if clarifies(state) else node_of(state)

    graph = StateGraph(State)
    graph.add_node("understand", make_understand(get_conn, router_adapter or adapter, agent_adapter, base_url, storage, register_model).compile())   # `agent_adapter`: the front-door agent (document 50); None = the router decides, as before
    graph.add_node("documents", documents_flow.make_documents(get_conn, adapter, storage, base_url=base_url, agent_adapter=documents_agent_adapter, reader_adapter=register_model).compile())
    graph.add_node("query", query_flow.make_query(get_conn, query_model, storage, register_model).compile())
    graph.add_node("payments", payment_flow.make_payments(get_conn, adapter, storage, register_model).compile())
    graph.add_node("change", change_flow.make_change(get_conn, adapter, change_agent_adapter).compile())
    graph.add_node("upload_link", upload_link)
    graph.add_node("chat_uploaded", chat_uploaded, retry_policy=DB_RETRY)
    graph.add_node("notices", notice_flow.make_notices(get_conn, register_model, storage, message_adapter or register_model).compile())
    graph.add_node("suppliers", supplier_flow.make_suppliers(get_conn, adapter, register_model).compile())
    graph.add_node("reminders", reminder_flow.make_reminders(get_conn, adapter, register_model).compile())
    graph.add_node("register", register_flow.make_register(get_conn, register_model, storage, base_url).compile())
    graph.add_node("proposal", proposal, retry_policy=DB_RETRY)
    graph.add_node("resume_pending", resume_pending)
    graph.add_node("ask_which", ask_which, retry_policy=DB_RETRY)
    graph.add_node("resume_draft", resume_draft)
    graph.add_node("shared_contact", contact_flow.make_shared_contact(get_conn))   # no retry policy: it WRITES a phone (history, version lock), and a retry is only for nodes whose every effect is idempotent
    graph.add_node("not_built", not_built)
    graph.add_node("unclear_assist", unclear_assist)
    graph.add_node("clarify", clarify)
    graph.add_node("respond", make_respond(get_conn), retry_policy=DB_RETRY)
    graph.add_edge(START, "understand")
    graph.add_conditional_edges("understand", by_route, ["documents", "query", "payments", "change", "suppliers", "reminders", "notices", "upload_link", "chat_uploaded", "register", "proposal", "resume_pending", "ask_which", "resume_draft", "shared_contact", "respond", "unclear_assist", "clarify", "not_built"])
    for node in ("documents", "query", "payments", "change", "suppliers", "reminders", "notices", "upload_link", "chat_uploaded", "register", "proposal", "resume_pending", "ask_which", "resume_draft", "shared_contact", "not_built"):
        graph.add_edge(node, "respond")
    graph.add_conditional_edges("unclear_assist", after_assist, ["documents", "query", "payments", "change", "suppliers", "reminders", "notices", "upload_link", "chat_uploaded", "register", "proposal", "resume_pending",
                                                                  "ask_which", "resume_draft", "shared_contact", "respond", "not_built", "clarify"])
    graph.add_edge("clarify", "respond")
    graph.add_edge("respond", END)
    return graph
