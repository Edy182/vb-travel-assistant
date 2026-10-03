# -*- coding: utf-8 -*-
"""The buttons of the automatic notices (document 17, request 14): what a tap on a payment or trip notice does. No model: the button's id says what the person wants and the notice row says which sale.

    `notice:<id>:log_payment`   "Apuntar abono": the payment flow starts for the notice's sale and asks the amount (`payment_flow.start_log`).
    `notice:<id>:cancel_sale`   "Cancelar venta" (the overdue notices, AVI-08): the cancel path starts for the notice's sale and asks the reason (`change_flow.start_cancel`), then the usual
                                confirmation. Nothing is cancelled by the tap.
    `notice:<id>:understood`    "Entendido": the notice is closed (`done`). The only button of the trip notice.

Each notice type has the buttons its template carries (`BUTTONS`); a tap of any other one (an id made up, an old template) is gone.

The notice must be the tapper's own and still alive (`pending` or `sent`): a tap on someone else's, a closed one or one that does not exist says so, like the reminders' buttons. A tap does NOT
mark the notice done when it starts a payment or a cancellation (the person may not finish), only "Entendido" does.

Nothing in this file imports `langgraph` or `langchain`.
"""
from __future__ import annotations

from datetime import date

from staff_bot_v2 import change_flow, payment_flow
from staff_bot_v2.contracts import ResultType, State, User

GONE = "ese aviso ya no está vigente."
BUTTONS = {"payment_due_soon": ("log_payment", "understood"), "payment_overdue": ("log_payment", "cancel_sale", "understood"), "upcoming_trip": ("understood",)}
ALIVE = ("pending", "sent")


def _result(kind: ResultType, **data) -> dict:
    return {"result": {"type": kind.value, "data": data}}


def get_notice(conn, tenant_id: int, salesperson_id: int, notice_id: int) -> tuple[str, int | None] | None:
    """(its type, its sale) for the person's own live automatic notice; None for someone else's, a closed one or one that is not an automatic notice (a reminder)."""
    with conn.cursor() as cur:
        cur.execute("SELECT type, operation_id FROM notifications WHERE id = %s AND tenant_id = %s AND vendedor_id = %s AND type = ANY(%s) AND status = ANY(%s)",
                    (notice_id, tenant_id, salesperson_id, list(BUTTONS), list(ALIVE)))
        row = cur.fetchone()
    conn.commit()
    return row


def button_step(conn, user: User, notice_id: int, action: str, *, today: date) -> dict:
    tenant_id, person = user["tenant_id"], user["salesperson_id"]
    found = get_notice(conn, tenant_id, person, notice_id)
    if found is None or found[1] is None:
        return _result(ResultType.NOT_DONE, reason=GONE)
    kind, operation_id = found
    if action not in BUTTONS[kind]:
        return _result(ResultType.NOT_DONE, reason=GONE)
    if action == "understood":
        with conn.cursor() as cur:
            cur.execute("UPDATE notifications SET status = 'done' WHERE id = %s AND tenant_id = %s AND vendedor_id = %s", (notice_id, tenant_id, person))
        conn.commit()
        return _result(ResultType.GENERAL_ANSWER, text="Listo.")
    if action == "log_payment":
        return payment_flow.start_log(conn, user, operation_id, today=today)
    if action == "cancel_sale":
        return change_flow.start_cancel(conn, user, operation_id)
    raise ValueError(f"a notice has no button {action!r}")


def make_notices(get_conn):
    """The (uncompiled) `StateGraph` of the piece. The connection is never in the state."""
    from langgraph.graph import END, START, StateGraph

    from staff_bot_v2.register_flow import local_today

    def notices(state: State) -> dict:
        shortcut = (state.get("context") or {}).get("shortcut_data") or {}
        return button_step(get_conn(), state["user"], int(shortcut["notice_id"]), shortcut["action"], today=local_today(state))

    graph = StateGraph(State)
    graph.add_node("notices", notices)
    graph.add_edge(START, "notices")
    graph.add_edge("notices", END)
    return graph


__all__ = ["GONE", "button_step", "get_notice", "make_notices"]
