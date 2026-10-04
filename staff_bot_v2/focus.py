# -*- coding: utf-8 -*-
"""The operation being talked about, shared by every subgraph that reads or writes it. No model in this file.

It is DERIVED FROM WHAT THE BOT SAID, not from a field that outlives it (Edgar, 2026-10-03: "su cotización" went to the wrong client because `active_operation` kept an operation the
last message was no longer about). A subgraph that talks about an operation says so with `with_focus`; `respond` stamps that operation on every message of the turn
(`outbox.operation_id`); a follow-up is read against the bot's LAST message and only if that message carries the same operation. A turn about nothing in particular leaves the
newest message unstamped, so the focus is gone, which is the safe side: the person is asked which one. Same idea as a Dialogflow context, which expires (5 turns or 20 minutes) instead of
waiting for someone to clear it; here the expiry is derived from the last message and the same 30 minutes the bot's last lines are read with."""
from __future__ import annotations

from staff_bot_v2.contracts import State, User
from staff_bot_v2.nodes.common import Conversation
from staff_bot_v2.nodes.find_operation import find_operation
from staff_bot_v2.nodes.read_context import LAST_BOT_MAX_AGE_MINUTES


def in_focus(conn, user: User, state: State) -> tuple[int, str, str] | None:
    """The operation in focus as (id, client, destination), but only while the conversation is recent: it is used when the bot said something in the last minutes
    (`read_context.LAST_BOT_MAX_AGE_MINUTES`), so an operation from yesterday is never "that one". Read again from the database with the franchise filter, so what is gone or
    not in the franchise is not in focus."""
    operation_id = state.get("active_operation")
    if not operation_id or not (state.get("context") or {}).get("last_bot"):
        return None
    if _operation_of_last_message(conn, user) != int(operation_id):
        return None  # the bot has said something else since: it is not "that one" any more
    found = find_operation(conn, user["tenant_id"], int(operation_id))
    return (found.id, found.client, found.destination) if found else None


def _operation_of_last_message(conn, user: User) -> int | None:
    """The operation stamped on the newest message the bot sent this person within the window (None if it is about none, or there is no recent message)."""
    with conn.cursor() as cur:
        cur.execute(
            "SELECT operation_id FROM outbox WHERE tenant_id = %s AND vendedor_id = %s AND type IN ('text', 'buttons', 'list') "
            "AND created_at > now() - make_interval(mins => %s) ORDER BY id DESC LIMIT 1",
            (user["tenant_id"], user["salesperson_id"], LAST_BOT_MAX_AGE_MINUTES))
        row = cur.fetchone()
    conn.commit()
    return row[0] if row else None


def conversation_of(conn, user: User, state: State, *, with_operation: bool = True) -> Conversation:
    """What was just said, for the node of a subgraph that reads the person's words: the bot's last messages and the person's previous ones (both from `read_context`, the same window the
    router reads) and, if `with_operation`, the operation in focus. A node that never chooses an operation (suppliers, general advice) takes `with_operation=False`: an operation in focus
    would only be noise there."""
    context = state.get("context") or {}
    recent = tuple(line for line in [context.get("last_bot"), *(context.get("earlier_bot") or ())] if line)
    found = in_focus(conn, user, state) if with_operation else None
    return Conversation(recent, tuple(context.get("previous_user") or ()), (found[1], found[2]) if found else None, found[0] if found else None)


def with_focus(update: dict, operation_id: int | None) -> dict:
    """A state update that also leaves `operation_id` in focus."""
    return {**update, "active_operation": operation_id, "turn_operation": operation_id} if operation_id else update
