# -*- coding: utf-8 -*-
"""`prepare_delivery` for the documents subgraph (rules DOC-10, DOC-13, DOC-14,
document 09): decides HOW a document reaches the person, from what it is.
Pure code: no database, no model, no network, and it makes no link itself
(`download_links.py` does; the storage and the route come with the web
service). What is delivered is always a COPY: the original stays stored,
untouched, in the operation.

Precedence, first match wins:
1. WEB_LINK: the document is a link to another site (a wholesaler's page). The
   address is sent as text; nothing of ours is signed or served.
2. DOWNLOAD_LINK, reason SENSITIVE: an ID document or a passport always goes as
   a short-lived link, never as an attachment, because an attachment already
   delivered stays in the recipient's chat and can't be taken back (decided
   2026-09-28, document 09).
3. DOWNLOAD_LINK, reason NOT_ATTACHABLE: WhatsApp attaches PDF, JPEG and PNG
   (Twilio's media guidance, read 2026-09-28: "documents: PDF, DOC, DOCX,
   PPTX, XLSX; images: JPG, JPEG, PNG; WEBP only for stickers"). A plain-text
   chat, a zip or a WebP goes as a link. Word, Excel and PowerPoint could be
   attached too, but they aren't accepted yet (document 09).
4. DOWNLOAD_LINK, reason TOO_LARGE or SIZE_UNKNOWN: over the limit, or the size
   isn't recorded (then we don't risk a rejected send).
5. ATTACHMENT otherwise: the address in `link_valid_seconds` is what Twilio
   fetches to attach the file, so it only needs to live minutes.

Limits: 16 MB for documents (document 09; Twilio says 20 MB in general) and
5 MB for images (Twilio's media guidance). `[NEEDS CLARIFICATION]` measure
with real files which limit Twilio really applies.

The three lifetimes are PROPOSALS (no source), kept as constants so they are
easy to change: 10 minutes for the address Twilio fetches, 24 hours for a link a
person opens by hand, 1 hour for a sensitive document. The old bot used 7 days
for everything.

Nothing in this file imports `langgraph` or `langchain`.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from staff_bot_v2.contracts import DocumentType

MAX_DOCUMENT_BYTES = 16 * 1024 * 1024
MAX_IMAGE_BYTES = 5 * 1024 * 1024
ATTACHABLE_MIMES = frozenset({"application/pdf", "image/jpeg", "image/png"})
IMAGE_MIMES = frozenset({"image/jpeg", "image/png"})

ATTACHMENT_FETCH_SECONDS = 10 * 60
DOWNLOAD_LINK_SECONDS = 24 * 3600
SENSITIVE_LINK_SECONDS = 3600


class DeliveryMode(StrEnum):
    ATTACHMENT = "attachment"
    DOWNLOAD_LINK = "download_link"
    WEB_LINK = "web_link"


class DeliveryReason(StrEnum):
    FITS = "fits"
    WEB_LINK = "web_link"
    SENSITIVE = "sensitive"
    NOT_ATTACHABLE = "not_attachable"
    TOO_LARGE = "too_large"
    SIZE_UNKNOWN = "size_unknown"


@dataclass(frozen=True)
class DeliverableDocument:
    """What the planner needs to know about a stored document."""
    type: DocumentType
    mime: str | None
    size_bytes: int | None
    is_web_link: bool


@dataclass(frozen=True)
class DeliveryPlan:
    mode: DeliveryMode
    reason: DeliveryReason
    # How long the signed address must work; None for WEB_LINK (nothing of ours is signed).
    link_valid_seconds: int | None


def prepare_delivery(document: DeliverableDocument) -> DeliveryPlan:
    if document.is_web_link:
        return DeliveryPlan(DeliveryMode.WEB_LINK, DeliveryReason.WEB_LINK, None)

    if document.type.sensitive:
        return DeliveryPlan(DeliveryMode.DOWNLOAD_LINK, DeliveryReason.SENSITIVE, SENSITIVE_LINK_SECONDS)

    if document.mime not in ATTACHABLE_MIMES:
        return DeliveryPlan(DeliveryMode.DOWNLOAD_LINK, DeliveryReason.NOT_ATTACHABLE, DOWNLOAD_LINK_SECONDS)

    if document.size_bytes is None:
        return DeliveryPlan(DeliveryMode.DOWNLOAD_LINK, DeliveryReason.SIZE_UNKNOWN, DOWNLOAD_LINK_SECONDS)
    limit = MAX_IMAGE_BYTES if document.mime in IMAGE_MIMES else MAX_DOCUMENT_BYTES
    if document.size_bytes > limit:
        return DeliveryPlan(DeliveryMode.DOWNLOAD_LINK, DeliveryReason.TOO_LARGE, DOWNLOAD_LINK_SECONDS)

    return DeliveryPlan(DeliveryMode.ATTACHMENT, DeliveryReason.FITS, ATTACHMENT_FETCH_SECONDS)
