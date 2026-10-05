# -*- coding: utf-8 -*-
"""A TEMPORARY probe of Meta's WhatsApp Cloud API (Edgar, 2026-10-05): does a `.zip` or a `.txt` sent to a business number reach the webhook, and with what type, name and size?

Why: Twilio does not deliver `.zip` or `.txt` (document 34), so an exported chat is uploaded from a link. Meta's own documents list `.txt` and say nothing about `.zip`; no source says what Meta DOES with an
inbound zip. Before moving the production number off Twilio, this answers it with Meta's FREE test number (it is a separate number: nothing here touches Twilio or the production number).

What it does: three routes, registered ONLY when `META_PROBE_VERIFY_TOKEN` and `META_PROBE_APP_SECRET` are set (off by default, like `/debug/conversation`):
- `GET  /meta-probe`          Meta's webhook verification (`hub.challenge`), checked against the verify token.
- `POST /meta-probe`          a notification: refused unless its `X-Hub-Signature-256` is the HMAC-SHA256 of the raw body with the app secret (fail closed). For each message it records ONLY metadata: the type, the
                              mime type, the file name, the media id and the errors Meta attaches, and, when `META_PROBE_ACCESS_TOKEN` is set, it downloads the media and records its size and the first four bytes
                              (a zip starts with 504b0304). The bytes and the text of any message are never stored or logged. 20 records are kept in memory.
- `GET  /meta-probe/results`  those records, with the verify token in the `X-Probe-Token` header (never in the URL).

NOT a feature: it reads nothing into the bot's inbox, answers nothing and writes to no table. It is deleted when the question is answered (document 34).

Nothing in this file imports `langgraph` or `langchain`.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import urllib.request
from collections import deque
from datetime import datetime, timezone

from flask import Flask, Response, abort, jsonify, request

log = logging.getLogger(__name__)

GRAPH = "https://graph.facebook.com/v21.0"
MAX_RECORDS = 20
MAX_DOWNLOAD_BYTES = 20 * 1024 * 1024
TIMEOUT_SECONDS = 15


def _graph_get(url: str, token: str, *, limit: int) -> bytes:
    """One authenticated GET (Meta's media addresses need the bearer token). Reads at most `limit` bytes."""
    http_request = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}"})
    with urllib.request.urlopen(http_request, timeout=TIMEOUT_SECONDS) as response:   # noqa: S310 (a fixed https address of Meta)
        return response.read(limit + 1)


def media_facts(media_id: str, token: str, get=_graph_get) -> dict:
    """What Meta says about a media id and what its bytes are: the mime type and size it declares, the real size and the first four bytes. Never the bytes themselves."""
    info = json.loads(get(f"{GRAPH}/{media_id}", token, limit=64 * 1024))
    facts = {"declared_mime": info.get("mime_type"), "declared_size": info.get("file_size")}
    if info.get("url"):
        data = get(info["url"], token, limit=MAX_DOWNLOAD_BYTES)
        facts["downloaded_size"] = len(data)
        facts["first_bytes"] = data[:4].hex()
        facts["looks_like_zip"] = data[:4] == b"PK\x03\x04"
        facts["sha256_matches"] = hashlib.sha256(data).hexdigest() == info.get("sha256") if info.get("sha256") else None
    return facts


def _records_of(payload: dict, token: str | None, get) -> list[dict]:
    found = []
    for entry in payload.get("entry") or []:
        for change in entry.get("changes") or []:
            for message in (change.get("value") or {}).get("messages") or []:
                kind = message.get("type")
                record = {"at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "type": kind, "errors": message.get("errors")}
                media = message.get(kind) if kind in ("document", "image", "audio", "video", "sticker") else None
                if isinstance(media, dict):
                    record.update({"mime_type": media.get("mime_type"), "filename": media.get("filename"), "media_id": media.get("id")})
                    if token and media.get("id"):
                        try:
                            record["download"] = media_facts(media["id"], token, get)
                        except Exception as error:   # the probe reports what failed instead of hiding it
                            record["download_error"] = f"{type(error).__name__}: {str(error)[:200]}"
                found.append(record)
    return found


def register(app: Flask, *, verify_token: str, app_secret: str, access_token: str = "", get=_graph_get) -> None:
    """Adds the three routes to the web app. `get` is injectable so the tests never call Meta."""
    records: deque[dict] = deque(maxlen=MAX_RECORDS)

    @app.get("/meta-probe")
    def meta_probe_verify():
        sent = request.args.get("hub.verify_token", "")
        if request.args.get("hub.mode") != "subscribe" or not hmac.compare_digest(sent.encode(), verify_token.encode()):
            abort(403)
        return Response(request.args.get("hub.challenge", ""), mimetype="text/plain")

    @app.post("/meta-probe")
    def meta_probe_receive():
        body = request.get_data()
        expected = "sha256=" + hmac.new(app_secret.encode(), body, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(request.headers.get("X-Hub-Signature-256", "").encode(), expected.encode()):
            log.warning("meta-probe: notification refused, invalid signature")
            abort(403)
        try:
            payload = json.loads(body)
        except ValueError:
            return Response("", status=200)   # not ours to retry
        for record in _records_of(payload, access_token or None, get):
            records.append(record)
            log.info("meta-probe: type=%s mime=%s filename=%s download=%s", record["type"], record.get("mime_type"), record.get("filename"), record.get("download") or record.get("download_error"))
        return Response("", status=200)

    @app.get("/meta-probe/results")
    def meta_probe_results():
        if not hmac.compare_digest(request.headers.get("X-Probe-Token", "").encode(), verify_token.encode()):
            abort(404)
        return jsonify({"records": list(records)})
