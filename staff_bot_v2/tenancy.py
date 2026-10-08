# -*- coding: utf-8 -*-
"""Checks that a row a tool is about to point at belongs to the franchise that asks (docs/staff-bot/42-tenant-isolation.md).

The tables reference each other by a plain id (`notifications.operation_id` -> `operations.id`), and the database does not know that both rows must belong to the same franchise: a tool
that is handed another franchise's id would store the pointer and could read the other row back through a join. Tools get their ids from lookups that already filter by franchise, so this does
not happen today; the check makes the tool itself refuse, instead of trusting every caller. (The structural fix, a composite foreign key `(tenant_id, operation_id)`, is a migration of
production and is proposed in the document, not done here.)
"""
from __future__ import annotations


def require_own_operation(cur, tenant_id: int, operation_id: int | None) -> None:
    """`LookupError` unless `operation_id` is None or an operation of this franchise."""
    if operation_id is None:
        return
    cur.execute("SELECT 1 FROM operations WHERE id = %s AND tenant_id = %s", (operation_id, tenant_id))
    if cur.fetchone() is None:
        raise LookupError("esa operación no es de esta franquicia")
