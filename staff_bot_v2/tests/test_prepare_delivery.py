# -*- coding: utf-8 -*-
"""Tests for nodes/prepare_delivery.py (rules DOC-10, DOC-13, DOC-14). Pure: no
database and no network, so they never skip."""
import pytest

from staff_bot_v2.contracts import DocumentType
from staff_bot_v2.nodes import prepare_delivery as pd
from staff_bot_v2.nodes.prepare_delivery import (
    DeliverableDocument, DeliveryMode, DeliveryReason, prepare_delivery,
)

MB = 1024 * 1024


def _doc(doc_type=DocumentType.ITINERARY, mime="application/pdf", size=1 * MB, web_link=False):
    return DeliverableDocument(type=doc_type, mime=mime, size_bytes=size, is_web_link=web_link)


def test_a_small_pdf_goes_as_an_attachment_with_a_short_fetch_window():
    plan = prepare_delivery(_doc())
    assert (plan.mode, plan.reason) == (DeliveryMode.ATTACHMENT, DeliveryReason.FITS)
    assert plan.link_valid_seconds == pd.ATTACHMENT_FETCH_SECONDS == 600


@pytest.mark.parametrize("doc_type", [DocumentType.ID_DOCUMENT, DocumentType.PASSPORT])
def test_sensitive_documents_always_go_as_a_short_lived_link_even_if_tiny(doc_type):
    plan = prepare_delivery(_doc(doc_type=doc_type, mime="image/jpeg", size=100 * 1024))
    assert (plan.mode, plan.reason) == (DeliveryMode.DOWNLOAD_LINK, DeliveryReason.SENSITIVE)
    assert plan.link_valid_seconds == pd.SENSITIVE_LINK_SECONDS == 3600


def test_the_sensitive_link_lives_shorter_than_a_normal_download_link():
    assert pd.ATTACHMENT_FETCH_SECONDS < pd.SENSITIVE_LINK_SECONDS < pd.DOWNLOAD_LINK_SECONDS


def test_a_web_link_document_is_sent_as_text_and_nothing_of_ours_is_signed():
    plan = prepare_delivery(_doc(mime=None, size=None, web_link=True))
    assert (plan.mode, plan.reason, plan.link_valid_seconds) == (DeliveryMode.WEB_LINK, DeliveryReason.WEB_LINK, None)


def test_a_web_link_wins_over_everything_else():
    # Even if it were typed as a passport: it is an address to another site,
    # there is no file of ours to protect or sign.
    assert prepare_delivery(_doc(doc_type=DocumentType.PASSPORT, mime=None, size=None, web_link=True)).mode == DeliveryMode.WEB_LINK


@pytest.mark.parametrize("mime", ["text/plain", "application/zip", "image/webp"])
def test_types_whatsapp_cannot_attach_go_as_a_link(mime):
    plan = prepare_delivery(_doc(mime=mime))
    assert (plan.mode, plan.reason) == (DeliveryMode.DOWNLOAD_LINK, DeliveryReason.NOT_ATTACHABLE)
    assert plan.link_valid_seconds == pd.DOWNLOAD_LINK_SECONDS == 24 * 3600


def test_the_document_size_limit_is_inclusive():
    assert prepare_delivery(_doc(size=pd.MAX_DOCUMENT_BYTES)).mode == DeliveryMode.ATTACHMENT
    over = prepare_delivery(_doc(size=pd.MAX_DOCUMENT_BYTES + 1))
    assert (over.mode, over.reason) == (DeliveryMode.DOWNLOAD_LINK, DeliveryReason.TOO_LARGE)


def test_images_have_a_lower_limit_than_documents():
    assert prepare_delivery(_doc(mime="image/png", size=pd.MAX_IMAGE_BYTES)).mode == DeliveryMode.ATTACHMENT
    over = prepare_delivery(_doc(mime="image/png", size=pd.MAX_IMAGE_BYTES + 1))
    assert over.reason == DeliveryReason.TOO_LARGE
    # the same size is fine for a PDF
    assert prepare_delivery(_doc(mime="application/pdf", size=pd.MAX_IMAGE_BYTES + 1)).mode == DeliveryMode.ATTACHMENT


def test_an_unknown_size_is_not_risked_as_an_attachment():
    plan = prepare_delivery(_doc(size=None))
    assert (plan.mode, plan.reason) == (DeliveryMode.DOWNLOAD_LINK, DeliveryReason.SIZE_UNKNOWN)


def test_an_unknown_mime_is_not_attachable():
    assert prepare_delivery(_doc(mime=None)).reason == DeliveryReason.NOT_ATTACHABLE


@pytest.mark.parametrize("doc_type", [t for t in DocumentType if not t.sensitive])
def test_every_non_sensitive_type_can_be_an_attachment_when_it_fits(doc_type):
    assert prepare_delivery(_doc(doc_type=doc_type)).mode == DeliveryMode.ATTACHMENT
