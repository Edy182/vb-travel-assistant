# -*- coding: utf-8 -*-
"""`check_permission` for the documents subgraph (rule DOC-14, document 02
request 8 rule 5). Pure code: who is asking comes from the session, never from
the model (constitution, principle 6), which is why the model nodes are never
told who is asking.

The rule: everyone in the franchise may ask for the documents of any
operation, EXCEPT an ID document or a passport, which only the operation's
owner or the franchise's owner may ask for.

DEVIATION from document 09, which lists `choose_document` BEFORE
`check_permission`: the graph runs this first and hands `can_see_sensitive` to
`choose_document`, so that someone without permission is never told that an
operation has, say, two passports before being refused. Reversible; declared
here so it isn't a silent change.

Nothing in this file imports `langgraph` or `langchain`.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from staff_bot_v2 import permissions
from staff_bot_v2.contracts import DocumentType, Role, User
from staff_bot_v2.nodes.find_operation import OperationRecord


class DenialReason(StrEnum):
    SENSITIVE_OWNER_ONLY = "sensitive_owner_only"


@dataclass(frozen=True)
class Permission:
    allowed: bool
    reason: DenialReason | None = None


def can_see_sensitive(user: User, operation: OperationRecord) -> bool:
    """The franchise's owner, the person who owns this operation, or a person the owner allowed to see the sensitive documents of every operation (document 44)."""
    return permissions.has(user, permissions.SEE_SENSITIVE_DOCUMENTS) or user["salesperson_id"] == operation.salesperson_id


def check_permission(user: User, operation: OperationRecord, document_type: DocumentType | None) -> Permission:
    """`document_type` None means "no kind named": always allowed here, because
    `choose_document` then leaves the sensitive ones out of what it lists."""
    if document_type is not None and document_type.sensitive and not can_see_sensitive(user, operation):
        return Permission(False, DenialReason.SENSITIVE_OWNER_ONLY)
    return Permission(True)
