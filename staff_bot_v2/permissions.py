# -*- coding: utf-8 -*-
"""What a person may see, beyond the two roles (document 44, 2026-10-08).

Until now a person was an OWNER (sees and does everything in the franchise) or plain STAFF (the bot let them read every sale of the franchise; the panel showed only their own trips). With the first
franchise of a third party the franchise owner has to decide what each of their people may see, so a staff member now has three switches, all OFF unless the owner turns them on:

  - `see_all`: the franchise's trips and clients, not only their own (bot and panel). Without it a person reads, asks about and is offered only the operations they registered.
  - `see_commissions`: the commissions of the franchise, not only their own (bot and panel).
  - `see_sensitive_documents`: the ID documents and passports of ANY operation (bot and panel), not only of the operations they registered (DOC-14).

An owner has all three, always; the switches of an owner mean nothing. Editing stays as before (each person changes and cancels their own, the owner anyone's): the switches decide what is SEEN.

The switches are read from the database on every turn and every panel request (never kept in a session), so taking one away takes effect at once. A user built without `permissions` (an old test, a code path that forgot) has NONE of them: the safe side."""
from __future__ import annotations

from typing import Mapping

SEE_ALL = "see_all"
SEE_COMMISSIONS = "see_commissions"
SEE_SENSITIVE_DOCUMENTS = "see_sensitive_documents"
PERMISSIONS = (SEE_ALL, SEE_COMMISSIONS, SEE_SENSITIVE_DOCUMENTS)
COLUMN = {SEE_ALL: "can_see_all", SEE_COMMISSIONS: "can_see_commissions", SEE_SENSITIVE_DOCUMENTS: "can_see_sensitive_documents"}


def is_owner(user: Mapping) -> bool:
    return user.get("role") == "owner"                         # `Role` is a StrEnum: the enum and the plain string both compare equal


def has(user: Mapping, permission: str) -> bool:
    """An owner has every permission; anybody else only the ones the owner turned on."""
    if permission not in PERMISSIONS:
        raise ValueError(permission)
    return is_owner(user) or (user.get("permissions") or {}).get(permission) is True


def only_person(user: Mapping) -> int | None:
    """The salesperson whose operations are the only ones this user may see, or None when they may see the franchise's."""
    return None if has(user, SEE_ALL) else user["salesperson_id"]


def visible_scope(cur, tenant_id: int, salesperson_id: int) -> int | None:
    """`only_person` for code that has the person's ids but not the whole `User` (what the router is shown): None for an owner or a person with `see_all`, otherwise the person's own id.
    Someone who does not exist in that franchise gets their own id too, which matches nothing."""
    cur.execute("SELECT es_dueno, can_see_all FROM vendedores WHERE id = %s AND tenant_id = %s", (salesperson_id, tenant_id))
    row = cur.fetchone()
    return None if row and (row[0] or row[1]) else salesperson_id


def load(cur, tenant_id: int, salesperson_id: int) -> dict[str, bool]:
    """The three switches of one person, as the database has them (all False for someone who does not exist in that franchise)."""
    cur.execute("SELECT can_see_all, can_see_commissions, can_see_sensitive_documents FROM vendedores WHERE id = %s AND tenant_id = %s", (salesperson_id, tenant_id))
    row = cur.fetchone() or (False, False, False)
    return dict(zip(PERMISSIONS, (bool(value) for value in row)))
