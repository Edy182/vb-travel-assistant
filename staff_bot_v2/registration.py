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
from types import SimpleNamespace
from decimal import Decimal

from staff_bot_v2 import alternatives, confirm, drafts, summaries
from staff_bot_v2.contracts import ButtonsMessage
from staff_bot_v2.nodes.convert_operation import ConversionConflict, QuoteToConvert, convert_quote
from staff_bot_v2.nodes.write_operation import NotReadyError, find_repeat, write_operation
from staff_bot_v2.nodes.payment_tools import record_payment
from staff_bot_v2.operation_data import Kind, OperationData, ready_to_confirm

ACTION = "register_operation"
ACTION_CONVERT = "convert_quote"


def propose_registration(conn, tenant_id: int, salesperson_id: int, data: OperationData, *, today: date,
                         doubts: dict | None = None, draft_id: int | None = None) -> tuple[confirm.Proposal, list[ButtonsMessage]]:
    if not ready_to_confirm(data, today):
        raise ValueError("only complete, valid data is proposed: ask for what is missing first (`operation_data.missing`)")
    repeat = None if data.alternative_of is not None else find_repeat(   # the person already said it is another option of that trip: the repeat warning would say the same thing twice
        conn, tenant_id, client_name=data.primary_passenger, client_phone=data.client_phone, destination=data.destination, departure_date=data.departure_date)
    if repeat is None and data.alternative_of is not None and data.kind == Kind.QUOTE and (identical := alternatives.find_identical(conn, tenant_id, data)) is not None:   # «another option of the trip» does not excuse a quote that is exactly one the trip already has
        repeat = SimpleNamespace(client=identical.client, destination=identical.destination, folio_number=identical.folio_number, kind="quote", identical=True)
    option_of = None if data.alternative_of is None else {"folio_number": alternatives.folio_of(conn, tenant_id, data.alternative_of)}
    proposal = confirm.create_proposal(conn, tenant_id, salesperson_id, ACTION, data.to_dict(), draft_id=draft_id)
    summary = summaries.operation_summary(
        data, today=today, doubts=doubts, alternative=option_of, repeat=None if repeat is None else {
            "client": repeat.client, "destination": repeat.destination, "folio_number": repeat.folio_number, "kind": repeat.kind, "identical": getattr(repeat, "identical", False)})
    return proposal, confirm.proposal_messages(proposal.id, summary)


def propose_conversion(conn, tenant_id: int, salesperson_id: int, data: OperationData, *, quote: QuoteToConvert, today: date,
                       doubts: dict | None = None, draft_id: int | None = None, is_owner: bool = False) -> tuple[confirm.Proposal, list[ButtonsMessage]]:
    """The proposal to convert `quote` into the sale `data` describes. It holds the VERSION the quote has now and what it will change (`before`): the write is refused if
    the quote moved in between (document 14, decision 5). No repeat warning: the "repeat" would be the quote itself."""
    if not ready_to_confirm(data, today):
        raise ValueError("only complete, valid data is proposed: ask for what is missing first (`operation_data.missing`)")
    proposal = confirm.create_proposal(conn, tenant_id, salesperson_id, ACTION_CONVERT, data.to_dict(), version_read=quote.version, before=quote.snapshot, draft_id=draft_id)
    quoted = quote.snapshot.get("quoted_price")
    closing, staying = alternatives.other_options(conn, tenant_id, quote.id, salesperson_id, is_owner) if alternatives.enabled() else ([], [])   # the other options of the trip, closed by this conversion (QUOTE_ALTERNATIVES)
    summary = summaries.operation_summary(data, today=today, doubts=doubts, conversion={
        "folio_number": quote.folio_number, "quoted_price": None if quoted is None else Decimal(quoted), "closing": closing, "staying": staying, "quote_date": quote.snapshot.get("quote_date"),
        "reactivating": quote.snapshot.get("closure_reason") or "perdida" if quote.snapshot.get("status") == "lost" else None})
    return proposal, confirm.proposal_messages(proposal.id, summary)


def convert_and_close_options(conn, tenant_id: int, salesperson_id: int, is_owner: bool, data: OperationData, *, operation_id: int, version_read: int, today: date, proposal_id: int | None = None,
                              reactivate: bool = False) -> tuple:
    """The write of a conversion, WITHOUT committing: the quote becomes the sale `data` describes and, with the options of a trip on, the trip's other open quotes this person may close become `lost` («Eligió otra
    opción») in the same transaction. Shared by the chat's confirmation (`registration_executor`) and the panel's «Elegir esta opción» (`panel_create.choose_option`), so the two cannot disagree about what choosing an
    option does. Returns (what `convert_quote` wrote, the folios closed, the folios that stayed open because they are somebody else's); raises `ConversionConflict` / `NotReadyError` as `convert_quote` does."""
    done = convert_quote(conn, tenant_id, salesperson_id, is_owner, data, operation_id=operation_id, version_read=version_read, today=today, proposal_id=proposal_id, commit=False, reactivate=reactivate)
    closed, kept = [], []
    if alternatives.enabled():
        with conn.cursor() as cur:
            closed, kept = alternatives.close_other_options(cur, tenant_id, salesperson_id, is_owner, chosen_id=done.operation_id, chosen_folio=done.folio_number, proposal_id=proposal_id)
    return done, closed, kept


def registration_executor(tenant_id: int, salesperson_id: int, *, today: date, is_owner: bool = False):
    """The `execute` for `confirm.confirm`: writes WITHOUT committing (`confirm` commits together with marking the proposal executed)."""
    def execute(conn, proposal: confirm.Proposal) -> dict:
        if proposal.action == ACTION_CONVERT:
            try:
                data = OperationData.from_dict(proposal.data)
                done, closed, kept = convert_and_close_options(conn, tenant_id, salesperson_id, is_owner, data, operation_id=int(proposal.before["operation_id"]),
                                                               version_read=int(proposal.version_read), today=today, proposal_id=proposal.id, reactivate=proposal.before.get("status") == "lost")
            except ConversionConflict as error:
                raise confirm.ConflictError(str(error), say=f"{error}. Dime otra vez cuál cotización y la preparo de nuevo.") from error
            except NotReadyError as error:
                raise confirm.ConflictError(str(error), say="No pude convertirla: solo quien la registró o el dueño de la franquicia puede hacerlo.") from error
            if proposal.draft_id is not None:
                drafts.close_draft(conn, tenant_id, salesperson_id, proposal.draft_id, "confirmed", operation_id=done.operation_id, commit=False)
            paid = _record_settlement(conn, tenant_id, salesperson_id, data, done.operation_id, proposal.id, today)
            return {"operation_id": done.operation_id, "folio_number": done.folio_number, "kind": "sale", "converted": True,
                    "client": done.client, "destination": done.destination, "paid": paid, "closed_options": closed, "kept_options": kept}
        try:
            data = OperationData.from_dict(proposal.data)
            written = write_operation(conn, tenant_id, salesperson_id, data, today=today, proposal_id=proposal.id, commit=False)
        except NotReadyError as error:
            raise confirm.ConflictError(str(error)) from error
        files = 0
        if proposal.draft_id is not None:  # same transaction: the operation, its files and the draft's closing stand or fall together
            with conn.cursor() as cur:
                files = drafts.attach_files(cur, tenant_id, salesperson_id, proposal.draft_id, written.operation_id)   # BEFORE closing: closing empties the draft's material (document 34 D10)
            drafts.close_draft(conn, tenant_id, salesperson_id, proposal.draft_id, "confirmed", operation_id=written.operation_id, commit=False)
        return {"files": files, "operation_id": written.operation_id, "folio_number": written.folio_number, "client_id": written.client_id,
                "kind": data.kind.value, "client": data.primary_passenger, "destination": data.destination,
                "departure_date": data.departure_date.isoformat(), "return_date": data.return_date.isoformat(),
                "paid": _record_settlement(conn, tenant_id, salesperson_id, data, written.operation_id, proposal.id, today)}
    return execute


def _record_settlement(conn, tenant_id: int, salesperson_id: int, data: OperationData, operation_id: int, proposal_id: int, today: date) -> dict | None:
    """A sale said to be already paid in full gets its payment of the whole price in the SAME transaction (Edgar, 2026-10-05: the summary already said «Pago: Liquidado», a second question about the payment was noise). Dated the day
    of the sale (the first of its month when only the month is known), or today for a sale of today; the key makes a retry the same payment. Returns what the confirmation says, or None when the sale was not said to be paid."""
    if data.kind != Kind.SALE or not data.paid_in_full or data.price is None:
        return None
    paid_on = data.operation_date or today
    record_payment(conn, tenant_id, salesperson_id, operation_id=operation_id, amount=data.price, pay_date=paid_on, idempotency_key=f"registration:{proposal_id}", proposal_id=proposal_id, commit=False)
    return {"amount": str(data.price), "currency": data.currency or "MXN"}
