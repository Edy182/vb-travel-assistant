# -*- coding: utf-8 -*-
"""Tests for nodes/check_permission.py (rule DOC-14). Pure: no database."""
import pytest

from staff_bot_v2.contracts import DocumentType, Role
from staff_bot_v2.nodes.check_permission import DenialReason, can_see_sensitive, check_permission
from staff_bot_v2.nodes.find_operation import OperationRecord

OPERATION = OperationRecord(id=1, salesperson_id=10, client="Julián Rivas", destination="Japón", status="active")


def _user(role, salesperson_id):
    return {"tenant_id": 1, "salesperson_id": salesperson_id, "name": "x", "role": role,
            "timezone": "America/Mexico_City"}


OWNER_OF_FRANCHISE = _user(Role.OWNER, 99)      # owns no operation but runs the franchise
OPERATION_OWNER = _user(Role.SALESPERSON, 10)   # the salesperson who owns OPERATION
OTHER_SALESPERSON = _user(Role.SALESPERSON, 11)

SENSITIVE = [DocumentType.ID_DOCUMENT, DocumentType.PASSPORT]
NORMAL = [t for t in DocumentType if not t.sensitive]


@pytest.mark.parametrize("doc_type", SENSITIVE)
@pytest.mark.parametrize("user", [OWNER_OF_FRANCHISE, OPERATION_OWNER])
def test_the_franchise_owner_and_the_operation_owner_may_ask_for_sensitive_documents(user, doc_type):
    assert check_permission(user, OPERATION, doc_type).allowed is True


@pytest.mark.parametrize("doc_type", SENSITIVE)
def test_another_salesperson_may_not(doc_type):
    result = check_permission(OTHER_SALESPERSON, OPERATION, doc_type)
    assert result.allowed is False and result.reason == DenialReason.SENSITIVE_OWNER_ONLY


@pytest.mark.parametrize("doc_type", NORMAL)
@pytest.mark.parametrize("user", [OWNER_OF_FRANCHISE, OPERATION_OWNER, OTHER_SALESPERSON])
def test_everyone_may_ask_for_the_other_kinds(user, doc_type):
    assert check_permission(user, OPERATION, doc_type).allowed is True


def test_no_kind_named_is_allowed_because_choose_document_hides_the_sensitive_ones():
    assert check_permission(OTHER_SALESPERSON, OPERATION, None).allowed is True


def test_an_operation_with_no_owner_is_only_open_to_the_franchise_owner():
    orphan = OperationRecord(id=2, salesperson_id=None, client="x", destination="y", status="active")
    assert can_see_sensitive(OTHER_SALESPERSON, orphan) is False
    assert can_see_sensitive(OWNER_OF_FRANCHISE, orphan) is True
