# -*- coding: utf-8 -*-
"""The buttons of the automatic notices (document 17, request 14): what a tap on a payment, trip or quote follow-up notice does. No model: the button's id says what the person wants and the notice row says
which sale or quote.

    `notice:<id>:log_payment`      "Apuntar abono": the payment flow starts for the notice's sale and asks the amount (`payment_flow.start_log`).
    `notice:<id>:cancel_sale`      "Cancelar venta" (the overdue notices, AVI-08): the cancel path starts for the notice's sale and asks the reason (`change_flow.start_cancel`), then the usual
                                   confirmation. Nothing is cancelled by the tap.
    `notice:<id>:understood`       "Entendido": the notice is closed (`done`). The only button of the trip notice.
    `notice:<id>:still_interested` quote follow-up: the quote stays open; the answer is written to the dated follow-up history (CNV-05) and the next notice is counted from today (CNV-04).
    `notice:<id>:accepted`         quote follow-up: the quote starts converting into a sale (`register_flow.start_conversion`: it asks only what a sale still lacks, then the usual confirmation).
    `notice:<id>:fell_through`     quote follow-up: the cancel path starts for the quote and asks the reason; confirmed, the quote is closed as lost with it (CNV-06, CAN-01).
    `draft:<kind>:<operation>:yes|no`  NOT a notice id: the question «¿Te redacto el mensaje para el cliente?» that follows «Sigue interesado» (`client_message`). Yes writes the message the person will copy and send
                                   themselves (the one place of this file that reads a model, with the front-door agent's); no says «Va.». The notice was closed by the tap that asked the question.
    `notice:<id>:write_message`    the check-in notice's «Sí, redáctalo»: the notice is closed and the message for the traveler is written (`client_message`, kind `checkin`: the one model call of this file).
    `notice:<id>:skip_message`     the check-in notice's «No, gracias»: the notice is closed and nothing is written («Va.»).
    `notice:<id>:resume`           a draft's notice (PED-07): the draft is asked about again from where it was (`register_flow.resume`).
    `notice:<id>:discard`          a draft's notice: the draft is discarded, nothing is registered (`register_flow.discard_draft`).
    `notice:<id>:close_quote`      the fourth message of the follow-up ("¿La cierro?"): the same cancel path as `fell_through`.
    `notice:<id>:keep_open`        the fourth message: the quote stays open and nothing more is asked about it.

Each notice type (and, for the follow-up, each stage) has the buttons its template carries (`buttons_of`); a tap of any other one (an id made up, an old template) is gone. The notice must be the tapper's own and still alive (`pending` or
`sent`): a tap on someone else's, a closed one or one that does not exist says so, like the reminders' buttons. A tap that starts a payment, a cancellation or a conversion does NOT change the quote or
sale (the person may not finish); the follow-up buttons do close the NOTICE and record the answer, because the person answered it.

Nothing in this file imports `langgraph` or `langchain` except `make_notices`, the graph.
"""
from __future__ import annotations

from datetime import date

from staff_bot_v2 import change_flow, client_message, notify, payment_flow, register_flow, spend, wording
from staff_bot_v2.contracts import ResultType, State, User
from staff_bot_v2.focus import with_focus

GONE = "ese aviso ya no está vigente."
FOLLOWUP_REPLIES = ("still_interested", "accepted", "fell_through")
ASK_REPLIES = ("close_quote", "keep_open")
BUTTONS = {"payment_due_soon": ("log_payment", "understood"), "payment_overdue": ("log_payment", "cancel_sale", "understood"), "upcoming_trip": ("understood",),
           "quote_followup": FOLLOWUP_REPLIES, "draft_no_response": ("resume", "discard"), "checkin": ("write_message", "skip_message")}


def buttons_of(kind: str, stage: int) -> tuple[str, ...]:
    """The buttons the template of this notice carries: the quote follow-up's fourth message (`notify.ASK_STAGE`) has its own two."""
    return ASK_REPLIES if kind == "quote_followup" and stage == notify.ASK_STAGE else BUTTONS[kind]
ALIVE = ("pending", "sent")


def _result(kind: ResultType, **data) -> dict:
    return {"result": {"type": kind.value, "data": data}}


def get_notice(conn, tenant_id: int, salesperson_id: int, notice_id: int) -> tuple[str, int | None, int, int | None] | None:
    """(its type, its sale or quote, its stage, its draft) for the person's own live automatic notice; None for someone else's, a closed one, one with neither an operation nor a draft, or one that is
    not an automatic notice (a reminder)."""
    with conn.cursor() as cur:
        cur.execute("SELECT type, operation_id, stage, draft_id FROM notifications WHERE id = %s AND tenant_id = %s AND vendedor_id = %s AND type = ANY(%s) AND status = ANY(%s) "
                    "AND (operation_id IS NOT NULL OR draft_id IS NOT NULL)",
                    (notice_id, tenant_id, salesperson_id, list(BUTTONS), list(ALIVE)))
        row = cur.fetchone()
    conn.commit()
    return row


def _closed_quote_reason(conn, tenant_id: int, operation_id: int) -> str | None:
    """Why a quote's follow-up no longer applies, or None while the quote is still an OPEN quote (a quote that became a sale keeps `status = active`, so the type is checked too)."""
    operation = change_flow.load_operation(conn, tenant_id, operation_id)
    if operation is None:
        return GONE
    if operation.type != "quote":
        return "esa cotización ya es una venta, así que ese aviso ya no aplica."
    if not operation.open:
        return f"esa cotización ya está {wording.closed_word(operation.type)}, así que ese aviso ya no aplica."
    return None


def _answer_followup(conn, user: User, notice_id: int, operation_id: int, reply: str) -> None:
    """The person's answer is a dated line of the follow-up history (CNV-05) and the notice is closed, in ONE transaction."""
    tenant_id, person = user["tenant_id"], user["salesperson_id"]
    try:
        with conn.cursor() as cur:
            cur.execute("INSERT INTO history (tenant_id, vendedor_id, entity, entity_id, action, field, before, after, status) VALUES (%s, %s, 'operation', %s, 'followup', 'reply', %s, %s, 'ok')",
                        (tenant_id, person, operation_id, str(notice_id), reply))
            cur.execute("UPDATE notifications SET status = 'done' WHERE id = %s AND tenant_id = %s AND vendedor_id = %s", (notice_id, tenant_id, person))
        conn.commit()
    except Exception:
        conn.rollback()
        raise


def _days_between_followups(conn, tenant_id: int) -> int:
    with conn.cursor() as cur:
        cur.execute("SELECT dias_seguimiento_cotizacion FROM tenants WHERE id = %s", (tenant_id,))
        row = cur.fetchone()
    conn.commit()
    return max(int(row[0] or 3), 1) if row else 3


def _draft_button(conn, user: User, notice_id: int, draft_id: int, action: str, *, today: date, storage=None) -> dict:
    """"Retomar" and "Descartar" on a draft's notice: the notice is closed (the person answered it) and the draft goes on or is discarded."""
    tenant_id, person = user["tenant_id"], user["salesperson_id"]
    with conn.cursor() as cur:
        cur.execute("UPDATE notifications SET status = 'done' WHERE id = %s AND tenant_id = %s AND vendedor_id = %s", (notice_id, tenant_id, person))
    conn.commit()
    if action == "resume":
        return register_flow.resume(conn, user, draft_id, today=today)
    return register_flow.discard_draft(conn, user, draft_id, storage)


def _checkin_button(conn, adapter, user: User, notice_id: int, operation_id: int, leg: int, action: str, *, today: date) -> dict:
    """«Sí, redáctalo» and «No, gracias» on a check-in notice: the notice is closed (the person answered it) and, on yes, the message for the traveler is written (`client_message`)."""
    tenant_id, person = user["tenant_id"], user["salesperson_id"]
    with conn.cursor() as cur:
        cur.execute("UPDATE notifications SET status = 'done' WHERE id = %s AND tenant_id = %s AND vendedor_id = %s", (notice_id, tenant_id, person))
    conn.commit()
    if action == "skip_message":
        return client_message.decline()
    return draft_step(conn, adapter, user, "checkin", operation_id, "draft_yes", today=today, leg=leg)


def button_step(conn, adapter, user: User, notice_id: int, action: str, *, today: date, storage=None, message_adapter=None) -> dict:
    tenant_id, person = user["tenant_id"], user["salesperson_id"]
    found = get_notice(conn, tenant_id, person, notice_id)
    if found is None:
        return _result(ResultType.NOT_DONE, reason=GONE)
    kind, operation_id, stage, draft_id = found
    if action not in buttons_of(kind, stage):
        return _result(ResultType.NOT_DONE, reason=GONE)
    if kind == "draft_no_response":
        return _draft_button(conn, user, notice_id, draft_id, action, today=today, storage=storage)
    if kind == "quote_followup" and (closed := _closed_quote_reason(conn, tenant_id, operation_id)) is not None:   # the notice was delivered while the quote was open and it is not any more: its buttons answer nothing (found 2026-10-21: «Sigue interesado» on a lost quote said it would ask again in three days and wrote a reply)
        with conn.cursor() as cur:
            cur.execute("UPDATE notifications SET status = 'dismissed' WHERE id = %s AND tenant_id = %s AND vendedor_id = %s", (notice_id, tenant_id, person))
        conn.commit()
        return _result(ResultType.NOT_DONE, reason=closed)
    if kind == "checkin":
        return _checkin_button(conn, message_adapter or adapter, user, notice_id, operation_id, stage, action, today=today)
    if action == "understood":
        with conn.cursor() as cur:
            cur.execute("UPDATE notifications SET status = 'done' WHERE id = %s AND tenant_id = %s AND vendedor_id = %s", (notice_id, tenant_id, person))
        conn.commit()
        return _result(ResultType.GENERAL_ANSWER, text="Listo.")
    if action == "log_payment":
        return payment_flow.start_log(conn, user, operation_id, today=today)
    if action == "cancel_sale":
        return change_flow.start_cancel(conn, user, operation_id)
    _answer_followup(conn, user, notice_id, operation_id, action)
    if action == "still_interested":
        days = _days_between_followups(conn, tenant_id)
        more = f"Te vuelvo a avisar en {days} días." if stage < notify.FOLLOWUP_MAX else f"En {days} días te pregunto si la cierro."
        client = change_flow.load_operation(conn, tenant_id, operation_id).client
        return with_focus({"output": [client_message.offer("quote_followup", operation_id, f"Anotado: sigue interesado. {more}", client).model_dump()]}, operation_id)
    if action == "keep_open":
        return with_focus(_result(ResultType.GENERAL_ANSWER, text="Va, la dejo abierta. Ya no te aviso más de esta cotización."), operation_id)
    if action == "accepted":
        return with_focus(register_flow.start_conversion(conn, adapter, user, operation_id, "", today=today), operation_id)
    return change_flow.start_cancel(conn, user, operation_id, trip=True)   # fell_through and close_quote: the reason is asked and the trip's open options are closed as lost on the confirmation


def draft_step(conn, adapter, user: User, kind: str, operation_id: int, action: str, *, today: date, leg: int | None = None) -> dict:
    """«Sí, redáctalo» or «No, gracias» after an answered notice (`client_message`). A spent budget says the service is not available: the message is never replaced by something invented."""
    if action == "draft_no":
        return client_message.decline()
    try:
        update = client_message.write(conn, adapter, user, kind, operation_id, today=today, leg=leg)
    except (spend.BudgetExceeded, spend.ProviderCapError):
        return _result(ResultType.NOT_AVAILABLE)
    return with_focus(update, operation_id) if "output" in update else update


def make_notices(get_conn, adapter, storage=None, message_adapter=None):
    """The (uncompiled) `StateGraph` of the piece. The connection is never in the state. `adapter` only names the model of the draft a conversion opens: the taps read nothing. `message_adapter` writes the
    message for a client when the person asks for it (`draft_step`); it defaults to `adapter`."""
    from langgraph.graph import END, START, StateGraph

    from staff_bot_v2.register_flow import local_today

    def notices(state: State) -> dict:
        shortcut = (state.get("context") or {}).get("shortcut_data") or {}
        if shortcut["action"] in ("draft_yes", "draft_no"):
            return draft_step(get_conn(), message_adapter or adapter, state["user"], shortcut["kind"], int(shortcut["operation_id"]), shortcut["action"], today=local_today(state))
        return button_step(get_conn(), adapter, state["user"], int(shortcut["notice_id"]), shortcut["action"], today=local_today(state), storage=storage, message_adapter=message_adapter or adapter)

    graph = StateGraph(State)
    graph.add_node("notices", notices)
    graph.add_edge(START, "notices")
    graph.add_edge("notices", END)
    return graph


__all__ = ["GONE", "button_step", "get_notice", "make_notices"]
