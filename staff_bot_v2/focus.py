# -*- coding: utf-8 -*-
"""The operation being talked about (`active_operation`, document 20 section 1: written by the subgraphs, kept between turns), shared by every subgraph that reads or writes it.
No model in this file."""
from __future__ import annotations

from staff_bot_v2.contracts import State, User
from staff_bot_v2.nodes.find_operation import find_operation


def in_focus(conn, user: User, state: State) -> tuple[int, str, str] | None:
    """The operation in focus as (id, client, destination), but only while the conversation is recent: it is used when the bot said something in the last minutes
    (`read_context.LAST_BOT_MAX_AGE_MINUTES`), so an operation from yesterday is never "that one". Read again from the database with the franchise filter, so what is gone or
    not in the franchise is not in focus."""
    operation_id = state.get("active_operation")
    if not operation_id or not (state.get("context") or {}).get("last_bot"):
        return None
    found = find_operation(conn, user["tenant_id"], int(operation_id))
    return (found.id, found.client, found.destination) if found else None


def with_focus(update: dict, operation_id: int | None) -> dict:
    """A state update that also leaves `operation_id` in focus."""
    return {**update, "active_operation": operation_id} if operation_id else update
