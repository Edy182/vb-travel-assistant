# -*- coding: utf-8 -*-
"""`choose_document` for the documents subgraph (rules DOC-10, DOC-11, DOC-12,
document 09). Given an operation and the kind of document asked for (or none),
it decides what the bot does next, from what is actually saved. No model.

Outcomes:
- DELIVER: exactly one document to send. Also when there are several
  itineraries: the most recent is sent and `has_more` is true so the reply says
  there are more (document 09, DOC-12).
- CHOOSE: several of a kind that isn't an itinerary (vouchers, per DOC-12) and
  the person picks one. Up to 10, newest first (a WhatsApp list holds 10 rows,
  document 28). `[NEEDS CLARIFICATION]` the specification only says what to do
  with vouchers and itineraries: quotes, payment proofs, IDs, passports and
  "other" are treated like vouchers (ask which), because guessing "the latest"
  could hand over the wrong payment proof. Reversible.
- NONE_OF_TYPE: nothing of that kind; `available` says what there is, so the
  reply can offer it (DOC-11).
- LIST_TYPES: no kind was named ("the documents of Julián"); `available` says
  what there is (DOC-11).
- NO_DOCUMENTS: the operation has nothing (that the person may see).

`include_sensitive` False leaves ID documents and passports out of EVERYTHING,
including the counts, so a refusal never leaks that they exist (see
`check_permission`). Pending documents (no operation yet) never count.

Nothing in this file imports `langgraph` or `langchain`.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from staff_bot_v2.contracts import DocumentType

MAX_CHOICES = 10


class ChoiceOutcome(StrEnum):
    DELIVER = "deliver"
    CHOOSE = "choose"
    NONE_OF_TYPE = "none_of_type"
    LIST_TYPES = "list_types"
    NO_DOCUMENTS = "no_documents"


@dataclass(frozen=True)
class DocumentRef:
    id: int
    type: DocumentType
    file_name: str
    created_at: datetime


@dataclass(frozen=True)
class DocumentChoice:
    outcome: ChoiceOutcome
    documents: tuple[DocumentRef, ...] = ()
    has_more: bool = False
    # (type, how many), in the order of `DocumentType`: what the operation has.
    available: tuple[tuple[DocumentType, int], ...] = ()


def choose_document(
    conn, tenant_id: int, operation_id: int, document_type: DocumentType | None, *,
    include_sensitive: bool,
) -> DocumentChoice:
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT id, type, file_name, created_at FROM documents
            WHERE tenant_id = %s AND operation_id = %s AND status = 'attached'
              AND (%s OR NOT sensitive)
            ORDER BY created_at DESC, id DESC
            """,
            (tenant_id, operation_id, include_sensitive),
        )
        every = [DocumentRef(id=r[0], type=DocumentType(r[1]), file_name=r[2], created_at=r[3])
                 for r in cur.fetchall()]

    if not every:
        return DocumentChoice(ChoiceOutcome.NO_DOCUMENTS)

    counts = {t: 0 for t in DocumentType}
    for d in every:
        counts[d.type] += 1
    available = tuple((t, n) for t, n in counts.items() if n > 0)

    if document_type is None:
        return DocumentChoice(ChoiceOutcome.LIST_TYPES, available=available)

    of_type = [d for d in every if d.type == document_type]  # already newest first
    if not of_type:
        return DocumentChoice(ChoiceOutcome.NONE_OF_TYPE, available=available)
    if len(of_type) == 1:
        return DocumentChoice(ChoiceOutcome.DELIVER, documents=(of_type[0],), available=available)
    if document_type == DocumentType.ITINERARY:
        return DocumentChoice(ChoiceOutcome.DELIVER, documents=(of_type[0],), has_more=True, available=available)
    return DocumentChoice(ChoiceOutcome.CHOOSE, documents=tuple(of_type[:MAX_CHOICES]),
                          has_more=len(of_type) > MAX_CHOICES, available=available)
