# -*- coding: utf-8 -*-
"""Tests for staff_bot_v2/contracts.py. Call no model: free, always run
(document 18, test pyramid)."""
import pytest
from pydantic import ValidationError

from staff_bot_v2.contracts import (
    MessageButton,
    ButtonsMessage,
    ListMessage,
    TextMessage,
    Result,
    Role,
    DocumentType,
    ResultType,
    User,
    output_message_adapter,
)


def test_document_type_sensitive_only_id_and_passport():
    # Rule DOC-02 (evals/staff_v2/rules.json): ID documents and passports are
    # never transcribed or read in queries.
    assert DocumentType.ID_DOCUMENT.sensitive
    assert DocumentType.PASSPORT.sensitive
    for doc_type in DocumentType:
        if doc_type not in (DocumentType.ID_DOCUMENT, DocumentType.PASSPORT):
            assert not doc_type.sensitive


def test_user_is_a_typed_dict_not_an_object():
    # Graph state: TypedDict, not BaseModel (document 20 §1). Behaves like a
    # normal Python dict.
    u: User = {"tenant_id": 1, "salesperson_id": 9, "name": "Gisela", "role": Role.OWNER, "timezone": "America/Mexico_City"}
    assert u["role"] == "owner"
    assert isinstance(u, dict)


def test_buttons_message_respects_whatsapp_limits():
    ok = ButtonsMessage(body="x" * 1024, buttons=[MessageButton(id="c:1:ok", label="x" * 20)])
    assert len(ok.buttons) == 1

    with pytest.raises(ValidationError):
        ButtonsMessage(body="x", buttons=[MessageButton(id="c:1:ok", label="x" * 21)])

    with pytest.raises(ValidationError):
        ButtonsMessage(body="x", buttons=[MessageButton(id="c:1:ok", label="x")] * 4)

    with pytest.raises(ValidationError):
        ButtonsMessage(body="x" * 1025, buttons=[MessageButton(id="c:1:ok", label="x")])


def test_list_message_respects_whatsapp_limits():
    from staff_bot_v2.contracts import ListRow

    ok = ListMessage(body="x", button="Choose", rows=[ListRow(id=str(i), label="x") for i in range(10)])
    assert len(ok.rows) == 10

    with pytest.raises(ValidationError):
        ListMessage(body="x", button="Choose", rows=[ListRow(id=str(i), label="x") for i in range(11)])


def test_adapter_rebuilds_the_right_type_from_a_dict():
    # This is how a message arrives from `outbox` (document 19): a dict from
    # the database, not an already-built Python object.
    m = output_message_adapter.validate_python({"type": "text", "body": "hello"})
    assert isinstance(m, TextMessage)

    m2 = output_message_adapter.validate_python(
        {"type": "buttons", "body": "x", "buttons": [{"id": "c:1:ok", "label": "Yes"}]}
    )
    assert isinstance(m2, ButtonsMessage)

    with pytest.raises(ValidationError):
        output_message_adapter.validate_python({"type": "something_that_does_not_exist"})


def test_result_only_accepts_one_type_from_the_closed_list():
    r = Result(type=ResultType.PAYMENT_LOGGED, data={"client": "Julian", "balance": "3000.00"})
    assert r.data["client"] == "Julian"

    r_empty = Result(type=ResultType.NOT_AVAILABLE)
    assert r_empty.data == {}  # `data` is optional; not_available doesn't always carry a reason

    with pytest.raises(ValidationError):
        Result(type="something_that_does_not_exist")
