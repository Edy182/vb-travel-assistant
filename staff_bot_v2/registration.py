# -*- coding: utf-8 -*-
"""Registering a quote or a sale, seen from the confirmation (documents 06 and 14): what is PROPOSED and what is WRITTEN when the
salesperson confirms. The generic piece (`confirm.py`) knows nothing about quotes; this file is the one that does.

    propose_registration(data)  ->  a proposal holding exactly `data`, its summary and the three buttons
    registration_executor(today) ->  what `confirm` runs inside its lock: re-checks and writes the operation

**The repeat notice is said ONCE** (REG-07): `propose_registration` looks for a repeat when it builds the summary and shows it; the
proposal that results is then confirmable as any other, so confirming it registers even though it repeats (the person was told).

**The re-check happens where the write happens** (`write_operation` refuses data that isn't ready or a supplier that is no longer an
active one of the franchise): if the world changed between the summary and the tap, that is a CONFLICT, nothing is written and the
proposal is closed, and the person is offered to prepare it again.
"""
from __future__ import annotations

from datetime import date

from staff_bot_v2 import confirm, drafts, summaries
from staff_bot_v2.contracts import ButtonsMessage
from staff_bot_v2.nodes.write_operation import NotReadyError, find_repeat, write_operation
from staff_bot_v2.operation_data import OperationData, ready_to_confirm

ACTION = "register_operation"


def propose_registration(conn, tenant_id: int, salesperson_id: int, data: OperationData, *, today: date,
                         doubts: dict | None = None, draft_id: int | None = None) -> tuple[confirm.Proposal, list[ButtonsMessage]]:
    if not ready_to_confirm(data):
        raise ValueError("only complete, valid data is proposed: ask for what is missing first (`operation_data.missing`)")
    repeat = find_repeat(conn, tenant_id, client_name=data.primary_passenger, client_phone=data.client_phone,
                         destination=data.destination, departure_date=data.departure_date)
    proposal = confirm.create_proposal(conn, tenant_id, salesperson_id, ACTION, data.to_dict(), draft_id=draft_id)
    summary = summaries.operation_summary(
        data, today=today, doubts=doubts, repeat=None if repeat is None else {
            "client": repeat.client, "destination": repeat.destination, "folio_number": repeat.folio_number, "kind": repeat.kind})
    return proposal, confirm.proposal_messages(proposal.id, summary)


def registration_executor(tenant_id: int, salesperson_id: int, *, today: date):
    """The `execute` for `confirm.confirm`: writes WITHOUT committing (`confirm` commits together with marking the proposal executed)."""
    def execute(conn, proposal: confirm.Proposal) -> dict:
        try:
            data = OperationData.from_dict(proposal.data)
            written = write_operation(conn, tenant_id, salesperson_id, data, today=today, proposal_id=proposal.id, commit=False)
        except NotReadyError as error:
            raise confirm.ConflictError(str(error)) from error
        if proposal.draft_id is not None:  # same transaction: the operation and the draft's closing stand or fall together
            drafts.close_draft(conn, tenant_id, salesperson_id, proposal.draft_id, "confirmed", operation_id=written.operation_id, commit=False)
        return {"operation_id": written.operation_id, "folio_number": written.folio_number, "client_id": written.client_id,
                "kind": data.kind.value, "client": data.primary_passenger, "destination": data.destination,
                "departure_date": data.departure_date.isoformat(), "return_date": data.return_date.isoformat()}
    return execute
