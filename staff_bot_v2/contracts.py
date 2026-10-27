# -*- coding: utf-8 -*-
"""Contracts for staff bot v2: the single source of truth for each closed
vocabulary, the graph state, messages, and what each node returns.

This is document 20 (docs/staff-bot/20-contracts.md) turned into code.
Constitution rule (docs/staff-bot/00-constitution.md, principle 5): a closed
list is defined ONCE here and everything else imports it. `crm/vocabulario.py`
is the cautionary tale for why: the same fields declared three times
(extraction, turn, query) drifted out of sync on their own, and the bot ended
up offering a status that did not exist.
"""
from enum import StrEnum
from typing import Literal, NotRequired, Optional, TypedDict

from pydantic import BaseModel, Field, TypeAdapter

# The 12 requests a salesperson can send (document 02). Request 13 (ask_for_data)
# and 14 (notify) are not sent by the user, so they are not here.
Request = Literal[1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12]


class RouteGroup(StrEnum):
    """Which subgraph `understand` routes to. `unclear` and `out_of_scope`
    have no request: they are the gate's two outputs that go to no subgraph."""
    REGISTER_CONVERT = "register_convert"
    QUERY = "query"
    CHANGE_CANCEL = "change_cancel"
    DOCUMENTS = "documents"
    PAYMENTS = "payments"
    REMINDERS = "reminders"
    SUPPLIERS = "suppliers"
    UNCLEAR = "unclear"
    OUT_OF_SCOPE = "out_of_scope"


class OperationType(StrEnum):
    QUOTE = "quote"
    SALE = "sale"


class OperationStatus(StrEnum):
    """`lost` only applies to a quote and `cancelled` only to a sale
    (document 19); the constraint lives in the database, not here."""
    ACTIVE = "active"
    CANCELLED = "cancelled"
    LOST = "lost"


class DocumentType(StrEnum):
    ITINERARY = "itinerary"
    QUOTE = "quote"
    VOUCHER = "voucher"
    PAYMENT_PROOF = "payment_proof"
    ID_DOCUMENT = "id_document"
    PASSPORT = "passport"
    OTHER = "other"

    @property
    def sensitive(self) -> bool:
        """ID document and passport: never transcribed or read in queries
        (document 09, decision 5)."""
        return self in (DocumentType.ID_DOCUMENT, DocumentType.PASSPORT)


# Closure reasons: SAME VALUES, same order as `crm/vocabulario.py`, so the old
# bot's data can be migrated without translating anything. Only the member
# NAMES are English here -- the string VALUES stay in Spanish on purpose,
# because they are stored data, not a naming choice (see module docstring).
class ClosureReason(StrEnum):
    GAVE_UP = "Desistió"
    NO_RESPONSE = "Sin respuesta"
    NOT_AVAILABLE = "Sin disponibilidad"
    NONPAYMENT = "Falta de pago"
    BETTER_PRICE_ELSEWHERE = "Mejor precio afuera"
    POSTPONED = "Pospuesto"
    DATA_ENTRY_ERROR = "Error de captura"
    BOUGHT_ON_THEIR_OWN = "Compró por su cuenta"   # 2026-10-06: the client bypassed the agency (bought directly from the official channel); not the same as a better price elsewhere
    OTHER = "Otro"


# 2026-10-12 (Edgar): when one option of a trip is converted into a sale, the other open options of that trip are closed with this reason. It is NOT a member of `ClosureReason` on purpose: the person and the model
# can never choose it (it is not in the lists they are offered), only `alternatives.close_other_options` writes it, and the reports leave it out (it is not a lost sale: the trip was won).
ALTERNATIVE_CHOSEN_REASON = "Eligió otra opción"


class AnswersPending(StrEnum):
    """What `classify_request` decides about whether the message answers the
    question the bot left pending (document 13)."""
    YES = "yes"
    NO = "no"
    UNSURE = "unsure"
    NOT_APPLICABLE = "not_applicable"


class ChannelSource(StrEnum):
    TEXT = "text"
    AUDIO = "audio"


class Role(StrEnum):
    OWNER = "owner"
    SALESPERSON = "salesperson"


# --------------------------------------------------------------------------------
# Graph state (document 20, section 1).
#
# LangGraph does not erase anything on its own: a field marked below as "not
# kept between turns" only stays empty if one of our own nodes sets it to None
# on purpose. The natural candidate is `respond` (document 16), the last node
# of every turn: it clears `requests`, `operation_reference`, `answers_pending`,
# `work`, `result` and `output` before finishing. If it did not, that data
# from the previous turn would still be there the next time the state is read.
#
# Drafts, proposals, questions and notifications are NOT here: they live in
# tables (document 19). The Postgres test (document 05, section 15) confirmed
# why: while a subgraph is paused, the state above cannot see what that
# subgraph already computed. If we kept the draft there, it would become
# invisible right when it is needed most.
# --------------------------------------------------------------------------------


class InputFile(TypedDict):
    name: str
    mime: str
    size_bytes: int
    document_id: NotRequired[Optional[int]]  # filled in if already saved to `documents`
    path: NotRequired[Optional[str]]  # where intake put the downloaded bytes (never the bytes themselves: state is plain data)


class Button(TypedDict):
    id: str  # document 20 §: c:<id>:ok|fix|no, notice:<id>:..., draft:<kind>:<operation>:yes|no, p:<id>:<n>, l:<id>:<n>
    label: str


class Input(TypedDict):
    """What arrived in this burst. Not kept between turns."""
    sid: str
    text: str
    button: NotRequired[Optional[Button]]
    files: NotRequired[list[InputFile]]
    channel_source: ChannelSource
    stt_confidence: NotRequired[Optional[float]]
    received_at: str  # ISO 8601 instant in UTC


class User(TypedDict):
    """From the session, never from the model (constitution, principle 6)."""
    tenant_id: int
    salesperson_id: int
    name: str
    role: Role
    timezone: str
    permissions: NotRequired[dict[str, bool]]   # what the franchise owner let this person see (staff_bot_v2/permissions.py); absent = none of it


class PendingQuestion(TypedDict):
    id: int
    type: str
    draft_id: NotRequired[Optional[int]]
    operation_id: NotRequired[Optional[int]]
    missing_fields: list[str]
    options: NotRequired[Optional[list[str]]]


class Work(TypedDict, total=False):
    """What a subgraph carries while it works a turn. Not kept between turns."""
    draft_id: int
    proposal_id: int
    version_read: int
    iterations: int  # capped at 5 in the query agent (document 07)
    operation_id: int
    document_type: str
    document_id: int


class Control(TypedDict):
    trace_id: str
    errors: list[str]
    retries: int


class State(TypedDict, total=False):
    input: Input
    user: User
    pending_question: Optional[PendingQuestion]
    active_operation: Optional[int]
    turn_operation: Optional[int]  # the operation THIS turn's messages are about; `respond` stamps it on the outbox and clears it (focus.py)
    requests: list[Request]  # up to 2; unclear/out_of_scope go alone
    request_queue: list[dict]  # requests waiting their turn, with their text
    operation_reference: Optional[str]
    answers_pending: AnswersPending
    work: Work
    result: Optional[dict]  # tagged union with `type`, section 2.3 below
    output: "list[OutputMessage]"  # section 2.2 below
    control: Control
    # Written by `understand`, not kept between turns (like `requests`): what it read, what the
    # model said, and where the turn goes next. Plain values only (strict msgpack, document 26).
    context: dict         # pending_text, last_bot, open_drafts, open_questions: what `read_context` found
    classification: dict  # the checked router answer (`classify_request`), for the gate and the trace
    route: str            # where the turn goes: a subgraph, "resume_pending", "respond", a shortcut...


# --------------------------------------------------------------------------------
# Output messages (document 20, section 2.2).
#
# These ARE validated with pydantic instead of TypedDict: they are real limits
# of the WhatsApp API (verified against Meta's official documentation in
# document 15), and a 30-character button or a 12-row list should not even be
# constructible in Python, not just rejected once WhatsApp bounces it.
# Document 20 note: these same limits had not been verified against Twilio
# yet, which is what the bot runs on today (document 22) -- done in document 28.
# --------------------------------------------------------------------------------


class MessageButton(BaseModel):
    id: str = Field(max_length=200)  # verified 2026-09-28 against Twilio's docs: was 256, real limit is 200
    label: str = Field(max_length=20)


class ListRow(BaseModel):
    id: str = Field(max_length=200)
    label: str = Field(max_length=24)
    description: str = Field(default="", max_length=72)


class TextMessage(BaseModel):
    type: Literal["text"] = "text"
    body: str = Field(max_length=4096)


class ButtonsMessage(BaseModel):
    type: Literal["buttons"] = "buttons"
    body: str = Field(max_length=1024)
    buttons: list[MessageButton] = Field(min_length=1, max_length=3)


class ListMessage(BaseModel):
    type: Literal["list"] = "list"
    body: str = Field(max_length=1024)
    button: str = Field(max_length=20)  # the label of the button that opens the list
    rows: list[ListRow] = Field(min_length=1, max_length=10)


class AttachmentMessage(BaseModel):
    type: Literal["attachment"] = "attachment"
    document_id: Optional[int] = None
    url: Optional[str] = None
    name: str


class TemplateMessage(BaseModel):
    """Only for messages the bot starts outside the 24-hour window (document
    17). `name` must be one of the 6 templates approved by Meta."""
    type: Literal["template"] = "template"
    name: str
    variables: dict[str, str] = Field(default_factory=dict)


# The `type` discriminator is exactly why an OutputMessage can be built from a
# dict just by knowing it says `{"type": "buttons", ...}`: pydantic picks the
# right class on its own, instead of every node importing all 5 classes.
OutputMessage = TextMessage | ButtonsMessage | ListMessage | AttachmentMessage | TemplateMessage
output_message_adapter = TypeAdapter(OutputMessage)


# --------------------------------------------------------------------------------
# Result (document 20, section 2.3): what a subgraph hands to `respond` at the
# end of a turn. `respond` (slice 1) turns it into an `OutputMessage` with a
# template per type; that conversion does not live here yet because
# `respond.py` does not exist until slice 1 (document 21).
#
# `data` is left as a free dict on purpose: the exact fields of each type (for
# example, those of "payment_logged") only get pinned down when THAT subgraph
# is built, not before; pinning them today would be guessing (constitution,
# principle 1: complexity only when it is shown to be necessary). What IS
# typed from now on is the result's name, so a typo blows up right away
# instead of being discovered when `respond` can't find its template.
# --------------------------------------------------------------------------------
class ResultType(StrEnum):
    REGISTERED = "registered"
    CONVERTED = "converted"
    CHANGED = "changed"
    CANCELLED = "cancelled"
    PAYMENT_LOGGED = "payment_logged"
    PAYMENT_CORRECTED = "payment_corrected"
    DOCUMENT_SAVED = "document_saved"
    DOCUMENT_PENDING = "document_pending"
    DOCUMENT_KEPT = "document_kept"  # a file given to the sale or quote that is still being registered: it is attached when that is confirmed (document 34 D10)
    DOCUMENT_DELIVERED = "document_delivered"
    DOCUMENTS_LISTED = "documents_listed"  # none of that type, or no type named: says what there is (DOC-11)
    QUERY = "query"  # text already checked by verify_figures (document 07)
    GENERAL_ANSWER = "general_answer"
    REMINDER_CREATED = "reminder_created"
    REMINDER_CHANGED = "reminder_changed"
    REMINDERS_LISTED = "reminders_listed"
    SUPPLIER_SAVED = "supplier_saved"
    SUPPLIER_DELETED = "supplier_deleted"
    NOT_FOUND = "not_found"
    NO_PERMISSION = "no_permission"
    NOT_AVAILABLE = "not_available"  # quota or failure (document 18, spend cap)
    NOT_DONE = "not_done"  # with `reason`
    GREETING = "greeting"          # a hello is not a request (rule PED-09)
    OUT_OF_SCOPE = "out_of_scope"  # not about the agency's sales and quotes
    UNCLEAR = "unclear"            # what is wanted can't be told: the bot says what it can do


class Result(BaseModel):
    type: ResultType
    data: dict = Field(default_factory=dict)
