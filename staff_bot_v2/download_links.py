# -*- coding: utf-8 -*-
"""Signed, expiring download links for stored documents (document 09,
decision 3: "signed link with an expiry, never permanent links").

Why they exist: WhatsApp attachments travel by URL. To hand a file to Twilio,
or to give someone a download link, the file has to sit at an address that
works WITHOUT a panel session. The bucket is private, so our own service serves
a short address, `/d/<token>`, and reads the file behind it. Short on purpose:
Twilio recommends stable, short media URLs (a long pre-signed bucket URL risks
being rejected). The route that serves it doesn't exist yet; this module is
only the token.

The token carries the document, the tenant and the moment it stops working,
all signed: changing the document number in the address gets a "not valid",
and a link can't be stretched past the expiry it was made with. The expiry
travels INSIDE the token because different links need different lifetimes
(see `prepare_delivery`).

Unlike the old bot's `crm/descarga.py`, there is NO fallback secret: if
`DOWNLOAD_LINK_SECRET` is missing this refuses to work. The old one falls back
to a value written in the repository, which in production would let anyone
forge a valid link. To revoke every link at once, change the secret.

Nothing in this file imports `langgraph` or `langchain`.
"""
from __future__ import annotations

import os
import time
from dataclasses import dataclass

from itsdangerous import BadSignature, URLSafeSerializer

SALT = "staff-bot-v2-document-download"
SECRET_ENV = "DOWNLOAD_LINK_SECRET"


class LinkError(ValueError):
    """The link can't be used. `str(error)` is safe to show to a person. `expired` tells a link that WAS valid
    (worth a "ask for it again") from one that never was."""

    def __init__(self, message: str, *, expired: bool = False):
        super().__init__(message)
        self.expired = expired


class MissingSecretError(RuntimeError):
    """No signing secret is configured. Fail closed instead of using a default."""


@dataclass(frozen=True)
class LinkTarget:
    document_id: int
    tenant_id: int


def get_secret() -> str:
    secret = os.environ.get(SECRET_ENV, "")
    if len(secret) < 16:
        raise MissingSecretError(f"{SECRET_ENV} must be set to a secret of at least 16 characters")
    return secret


def create_token(document_id: int, tenant_id: int, valid_seconds: int, *,
                 secret: str | None = None, now: float | None = None) -> str:
    if valid_seconds <= 0:
        raise ValueError("valid_seconds must be positive")
    issued = time.time() if now is None else now
    payload = {"d": document_id, "t": tenant_id, "x": int(issued + valid_seconds)}
    return URLSafeSerializer(secret or get_secret(), salt=SALT).dumps(payload)


def read_token(token: str, *, secret: str | None = None, now: float | None = None) -> LinkTarget:
    """Returns who the link is for, or raises `LinkError`."""
    try:
        payload = URLSafeSerializer(secret or get_secret(), salt=SALT).loads(token)
        document_id, tenant_id, expires = int(payload["d"]), int(payload["t"]), int(payload["x"])
    except (BadSignature, KeyError, TypeError, ValueError):
        raise LinkError("This link is not valid.") from None
    if (time.time() if now is None else now) > expires:
        raise LinkError("This link expired. Ask the bot for it again.", expired=True)
    return LinkTarget(document_id=document_id, tenant_id=tenant_id)


def download_url(token: str, base_url: str, file_name: str | None = None) -> str:
    """`/d/<token>`, or `/d/<token>/<name>` when the file's name is given. The name changes nothing about what is
    served (the token decides that); it is there because WhatsApp shows the LAST part of the address as the name of
    the attachment, so without it the person sees the token."""
    url = f"{base_url.rstrip('/')}/d/{token}"
    if file_name:
        from staff_bot_v2.storage import safe_name
        url += f"/{safe_name(file_name)}"
    return url
