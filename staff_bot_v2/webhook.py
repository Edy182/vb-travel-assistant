# -*- coding: utf-8 -*-
"""The web side of the staff bot: what Twilio calls, and what a person opens (documents 05, 09, 25, 28).

    POST /webhook/whatsapp   Twilio delivers a message. Checked, stored in the inbox, answered at once (empty TwiML).
    GET/POST /webhook/meta   Meta's Cloud API (`meta_whatsapp.py`): the verification handshake, and the messages and delivery reports of OUR number, checked with `X-Hub-Signature-256`. Only exists when Meta's
                             webhook settings are given; the Twilio doors only exist when Twilio's token is (a deployment may have either or both while the number moves).
    GET  /d/<token>          A signed, expiring download link for a stored document.
    GET  /health             The database answers.

It is PLUMBING like `inbound.py`: it decides nothing about what a message means. The graph does, later, in the
worker process (`service.py`), which claims the burst this file stored.

- **The signature is checked first, and there is no way around it.** Twilio signs every request with the auth token
  (`X-Twilio-Signature`); a request without a valid one is refused with 403 before anything is read or stored. The app
  refuses to be created without the token (no fallback, no "dev mode" switch). The old bot (`app.py`) doesn't
  check it.
- **Who is writing comes from the phone number, never from the message body.** The number is matched to a
  salesperson by its last ten digits (a Mexican mobile is written with or without the 1 after 52). Zero matches or
  more than one (the same number in two franchises) means the message is ignored and logged, never guessed.
- **Answering Twilio takes milliseconds.** The file is NOT downloaded here: the message is stored with the file's URL and
  the worker downloads it (`twilio_media.py`), so Twilio's 15 s limit never depends on a download.
- **A ceiling per person:** `inbound.MESSAGE_LIMIT` stored messages in `MESSAGE_LIMIT_WINDOW_SECONDS` (30 in 10 minutes); past it the message is dropped and logged (security audit, 2026-10-23).
- **Idempotent by `MessageSid`:** Twilio retries; the inbox's unique key makes a retry a no-op (`receive_message`).
- **What is stored** follows the convention of `runner.py`: a tap is `{"button": {"id", "label"}}` with no text; a
  file is `{"url", "mime", "name"}`. WhatsApp puts a document's name in `Body`, so a body that looks like a file name is
  the name (the old bot did the same); otherwise it is made from the type. A message with several files becomes
  several inbox rows (`<sid>`, `<sid>:1`, ...), the text on the first.
- **Voice notes** (document 41) are stored as they come (`source = 'audio'`, the media in `attachment`); the worker transcribes them before the graph (`voice.py`), because Twilio waits 15 seconds for the webhook.
- **Downloads (`/d/<token>`)**: the token carries the document, the franchise and its own expiry, all signed
  (`download_links.py`); the file is read from the franchise's own folder of the bucket. Served with the stored type,
  `nosniff` and `no-store`; PDFs and images inline (so the browser shows them: a panel bug once hid a PDF behind a
  corrupted body), everything else as an attachment. A web link (a document that lives on another site) has no file.
  Expired is 410, anything else that doesn't work is 404, and neither says whether the document exists.

- **The upload page (`/subir/<token>`, document 34 B):** Twilio does not deliver `.zip` or `.txt`, so an exported chat is uploaded here from the phone's browser. A capability URL (`chat_upload.py`): signed, one
  hour, `GET` only shows the form, `410` when expired, no third-party resource, `Referrer-Policy: no-referrer`, `X-Robots-Tag: noindex`, a strict Content-Security-Policy. Only this route accepts a body larger than the webhook's
  1 MB; the file is read in memory, bounded, and staged for the person; the rest happens in WhatsApp.

Uses `flask` and Twilio's `RequestValidator`. Nothing here imports `langgraph` or `langchain`.
"""
from __future__ import annotations

import hmac
import logging
import os
import re
from urllib.parse import quote

from flask import Flask, Response, abort, g, jsonify, request, session

from staff_bot_v2 import alerts, chat_upload, download_links, extension_updates, inbound, open_link, outbound
from staff_bot_v2 import options_page, person_numbers, photo_collage, portal_quotes
from staff_bot_v2 import meta_whatsapp as meta_whatsapp_module
from staff_bot_v2.respond import lookup_destination
from staff_bot_v2.storage import ObjectNotFound, StorageError, safe_name

log = logging.getLogger(__name__)

MAX_FILES_PER_MESSAGE = 10
MAX_DEBUG_MESSAGES = 100
BUTTON_WINDOW_SECONDS = 1  # a tap alone is not the start of a burst worth waiting for
EMPTY_TWIML = '<?xml version="1.0" encoding="UTF-8"?><Response></Response>'
INLINE_TYPES = ("application/pdf", "image/jpeg", "image/png", "image/webp")
NAME_LOOKS_LIKE_A_FILE = re.compile(r"^[^\n/\\]{1,120}\.[A-Za-z0-9]{2,5}$")


def digits(number: str) -> str:
    return re.sub(r"\D", "", number or "")


def canonical_number(number: str) -> tuple[str, str] | None:
    """What identifies a phone: `("MX", ten digits)` for a Mexican number written any way (`+52 1 55...`, `52 55...`, the ten digits alone), `("OTHER", all its digits)` for any other country's.
    Matching on the last ten digits alone (what this did until 2026-10-08) lets a foreign number whose last ten digits equal a salesperson's be taken for that salesperson (a US area code
    that is also a Mexican lada), and with it into their franchise: identity is the whole number, country included (document 42)."""
    d = digits(number)
    if len(d) < 10:
        return None
    if len(d) == 10:
        return ("MX", d)
    if len(d) == 12 and d.startswith("52"):
        return ("MX", d[2:])
    if len(d) == 13 and d.startswith("521"):
        return ("MX", d[3:])
    return ("OTHER", d)


def find_salesperson(conn, from_number: str) -> tuple[int, int] | None:
    """(tenant_id, salesperson_id) for the sender, or None if the number matches nobody or more than one person."""
    who = canonical_number(from_number)
    if who is None:
        return None
    with conn.cursor() as cur:
        cur.execute(
            "SELECT tenant_id, id, whatsapp FROM vendedores "
            "WHERE right(regexp_replace(whatsapp, '\\D', '', 'g'), 10) = %s AND activo "
            "UNION ALL "   # the extra numbers of a person (document 48): any of them is that person
            "SELECT n.tenant_id, n.vendedor_id, n.whatsapp FROM vendedor_numeros n JOIN vendedores v ON v.id = n.vendedor_id AND v.tenant_id = n.tenant_id "
            "WHERE right(regexp_replace(n.whatsapp, '\\D', '', 'g'), 10) = %s AND n.deleted_at IS NULL AND v.activo",
            (digits(from_number)[-10:], digits(from_number)[-10:]))
        rows = {(tenant, person) for tenant, person, stored in cur.fetchall() if canonical_number(stored) == who}
    return next(iter(rows)) if len(rows) == 1 else None


def attachment_name(body: str, mime: str) -> str:
    """Twilio doesn't send the file's name; WhatsApp usually puts a document's name in the body."""
    body = (body or "").strip()
    if NAME_LOOKS_LIKE_A_FILE.match(body):
        return body
    extension = (mime.split(";")[0].split("/")[-1] or "bin").strip()
    return f"documento.{extension}"


def create_app(*, get_conn, storage, auth_token: str = "", public_base_url: str = "", close_connections: bool = False,
               debug_token: str = "", panel_secret: str = "", rates_fetch=None, meta_probe: dict | None = None, meta_whatsapp: dict | None = None) -> Flask:
    """`get_conn` opens a database connection; a request opens one and, with `close_connections`, closes it when the
    request ends (production: a connection per request, never shared between threads). `public_base_url` is the
    address Twilio calls, exactly as configured in its console (the signature covers the URL). `meta_whatsapp` is `{"app_secret", "verify_token", "phone_number_id"}` (all three) and turns Meta's door on;
    without Twilio's token the Twilio doors answer 404."""
    meta_on = bool(meta_whatsapp and meta_whatsapp.get("app_secret") and meta_whatsapp.get("verify_token") and meta_whatsapp.get("phone_number_id"))
    if not auth_token and not meta_on:
        raise RuntimeError("TWILIO_AUTH_TOKEN is required: the webhook can't run without checking Twilio's signature")
    if auth_token and not public_base_url.startswith("https://"):
        raise RuntimeError("PUBLIC_BASE_URL must be the https address Twilio calls")
    download_links.get_secret()  # fail at start, not at the first download
    validator = None
    if auth_token:
        from twilio.request_validator import RequestValidator
        validator = RequestValidator(auth_token)
    base = public_base_url.rstrip("/")
    app = Flask(__name__)
    app.config["MAX_CONTENT_LENGTH"] = 1024 * 1024  # a webhook body is small; the files are downloaded separately

    def db():
        if "conn" not in g:
            g.conn = get_conn()
        return g.conn

    @app.teardown_appcontext
    def close_connection(_error):
        conn = g.pop("conn", None)
        if conn is not None and close_connections:
            conn.close()

    def signed_url() -> str:
        query = request.query_string.decode()
        return f"{base}{request.path}" + (f"?{query}" if query else "")

    def accept(number: str, reply_number: str, sid: str, body: str, attachments: list[dict], button: tuple[str, str] | None, voice: bool) -> None:
        """What both providers share once a request is authentic: who is writing (from the phone number, never from the body), the ceiling per person, the number the answer goes to (document 48) and the inbox.
        `attachments` are the dicts the inbox keeps (`{"url" | "media_id" | "vcard", "mime", "name"}`); `voice` marks a voice note, stored apart."""
        conn = db()
        sender = find_salesperson(conn, number)
        if sender is None:
            log.warning("webhook: sender not matched to exactly one salesperson (ends in %s), message ignored", digits(number)[-4:])
            return
        tenant_id, salesperson_id = sender
        if inbound.over_message_limit(conn, tenant_id, salesperson_id):   # a ceiling per person (see `inbound.MESSAGE_LIMIT`): dropped and logged, the person is not answered
            log.warning("webhook: person %s of franchise %s is over %s messages in %s s, message dropped", salesperson_id, tenant_id, inbound.MESSAGE_LIMIT, inbound.MESSAGE_LIMIT_WINDOW_SECONDS)
            return
        with conn.cursor() as cur:
            person_numbers.remember_reply_number(cur, tenant_id, salesperson_id, reply_number)   # the answer goes to the number that wrote (document 48)
        conn.commit()
        if not sid or not (body or attachments or button):
            return
        if voice:   # a voice note (document 41): stored as it came; the worker downloads it, transcribes it and drops it, before the graph
            inbound.receive_message(conn, tenant_id, salesperson_id, sid, "", source="audio", attachment=attachments[0], window_seconds=inbound.TEXT_WINDOW_SECONDS)
        elif button:
            inbound.receive_message(conn, tenant_id, salesperson_id, sid, "", attachment={"button": {"id": button[0], "label": button[1] or body}}, window_seconds=BUTTON_WINDOW_SECONDS)
        elif attachments:
            for i, attachment in enumerate(attachments):   # a message with several files becomes several inbox rows (`<sid>`, `<sid>:1`, ...), the text on the first
                inbound.receive_message(conn, tenant_id, salesperson_id, sid if i == 0 else f"{sid}:{i}", body if i == 0 else "", attachment=attachment)
        else:
            inbound.receive_message(conn, tenant_id, salesperson_id, sid, body)

    @app.post("/webhook/whatsapp")
    def whatsapp():
        if validator is None:   # Meta-only deployment: Twilio's door does not exist
            abort(404)
        if not validator.validate(signed_url(), request.form, request.headers.get("X-Twilio-Signature", "")):
            log.warning("webhook: request refused, invalid Twilio signature")
            abort(403)
        form = request.form
        sid, body = form.get("MessageSid", "").strip(), form.get("Body", "").strip()
        try:
            media_count = min(int(form.get("NumMedia", "0") or 0), MAX_FILES_PER_MESSAGE)
        except ValueError:
            media_count = 0
        media = [(form.get(f"MediaUrl{i}", ""), form.get(f"MediaContentType{i}", "")) for i in range(media_count)]
        button_id = (form.get("ButtonPayload") or "").strip()
        audio = next(((u, m) for u, m in media if m.startswith("audio/")), None)
        if audio:
            attachments = [{"url": audio[0], "mime": audio[1], "name": "audio"}]
        else:
            attachments = [{"url": url, "mime": mime, "name": attachment_name(body, mime)} for url, mime in media]
        accept(form.get("From", ""), form.get("From", "").replace("whatsapp:", "").strip(), sid, body, attachments, (button_id, form.get("ButtonText") or body) if button_id else None, audio is not None)
        return _empty()

    @app.post("/webhook/whatsapp/status")
    def message_status():
        """Twilio's report on a message WE sent (queued, sent, delivered, read, undelivered, failed): signed like every call, recorded, and an alert when it did not arrive (document 27, addendum 2026-10-21)."""
        if validator is None:
            abort(404)
        if not validator.validate(signed_url(), request.form, request.headers.get("X-Twilio-Signature", "")):
            log.warning("webhook: status report refused, invalid Twilio signature")
            abort(403)
        sid, status = request.form.get("MessageSid", "").strip(), request.form.get("MessageStatus", "").strip().lower()
        code = request.form.get("ErrorCode", "").strip()
        failed_for = outbound.record_delivery(db(), sid, status, int(code) if code.isdigit() else None) if sid and status else None
        if failed_for is not None:
            alerts.notify("undelivered", db(), failed_for, scope=f"código {code}" if code else status)
        return ("", 204)

    @app.get("/d/<token>")
    @app.get("/d/<token>/<path:_name>")  # the name is cosmetic (see `download_links.download_url`): the token decides
    def download(token: str, _name: str = ""):
        try:
            target = download_links.read_token(token)
        except download_links.LinkError as error:
            abort(410 if error.expired else 404)
        conn = db()
        with conn.cursor() as cur:
            cur.execute(
                "SELECT file_name, mime, storage_key FROM documents "
                "WHERE id = %s AND tenant_id = %s AND status = 'attached' AND storage_key IS NOT NULL",
                (target.document_id, target.tenant_id))
            row = cur.fetchone()
        if row is None:
            abort(404)
        file_name, mime, key = row
        try:
            content = storage.get(target.tenant_id, key)
        except (ObjectNotFound, StorageError):
            log.exception("download: document %s has a row but no readable file", target.document_id)
            abort(404)
        disposition = "inline" if mime in INLINE_TYPES else "attachment"
        response = Response(content, mimetype=mime or "application/octet-stream")
        # RFC 6266, section 4.3 and Appendix D: send `filename*` (UTF-8) AND a plain `filename` as a fallback for user agents that don't know `filename*`, the plain one first.
        shown = file_name or "documento"
        fallback = safe_name(shown)
        response.headers["Content-Disposition"] = f"{disposition}; filename=\"{fallback}\"; filename*=UTF-8''{quote(shown, safe='')}"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Cache-Control"] = "private, no-store"
        return response

    # ---- the upload page for exported chats (document 34 B) ----

    @app.before_request
    def a_bigger_body_only_for_the_upload_page():
        if request.path.startswith("/subir/"):
            request.max_content_length = chat_upload.MAX_UPLOAD_BYTES + 1024 * 1024   # the multipart envelope; the webhook keeps its 1 MB
        elif request.path == "/webhook/meta":
            request.max_content_length = 3 * 1024 * 1024   # Meta's own ceiling for a notice (3 MB, its webhooks overview)

    if meta_on:
        @app.get("/webhook/meta")
        def meta_handshake():
            """Meta's verification: `hub.mode=subscribe` and OUR verify token; the answer is the `hub.challenge` as plain text (and nothing else: a challenge that is not a short word is refused)."""
            challenge = request.args.get("hub.challenge", "")
            if request.args.get("hub.mode") != "subscribe" or not hmac.compare_digest(request.args.get("hub.verify_token", ""), meta_whatsapp["verify_token"]):
                abort(403)
            if not re.fullmatch(r"[\w-]{1,200}", challenge):
                abort(400)
            return Response(challenge, mimetype="text/plain")

        @app.post("/webhook/meta")
        def meta_notification():
            """Messages and delivery reports of OUR number. The signature is checked on the raw body before anything is read (403 otherwise, nothing stored); once it passes the answer is 200 for everything that was
            read, matched or dropped on purpose (a sender nobody matches, a kind nobody reads), like Twilio's. A FAILURE to store is not swallowed: it is a 500 (and an alert), so Meta retries the notice for days; storing
            is idempotent by `wamid`, so what was already stored is a no-op the second time."""
            if not meta_whatsapp_module.verify_signature(meta_whatsapp["app_secret"], request.get_data(), request.headers.get("X-Hub-Signature-256", "")):
                log.warning("webhook: Meta notice refused, invalid signature")
                abort(403)
            payload = request.get_json(silent=True, force=True)
            notice = meta_whatsapp_module.parse_notification(payload if isinstance(payload, dict) else {}, meta_whatsapp["phone_number_id"])
            for message in notice.messages:
                accept(message.sender, "+" + message.sender, message.sid, message.body, list(message.media), message.button, message.voice)
            for report in notice.statuses:
                failed_for = outbound.record_delivery(db(), report.sid, report.status, report.error_code)
                if failed_for is not None:
                    alerts.notify("undelivered", db(), failed_for, scope=f"código {report.error_code}" if report.error_code else report.status)
            if notice.ignored:
                log.info("webhook: %s Meta message(s) of a kind nobody reads were dropped", notice.ignored)
            return ("", 200)

    def upload_page(html: str, status: int = 200) -> Response:
        response = Response(html, status=status, mimetype="text/html")
        response.headers["Cache-Control"] = "no-store"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Robots-Tag"] = "noindex, nofollow"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Content-Security-Policy"] = "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'"
        return response

    def device_of(user_agent: str) -> str:
        """A coarse class of the device, enough to tell «only iPhones fail» from «everyone fails», never the full header."""
        agent = user_agent.lower()
        system = "ios" if ("iphone" in agent or "ipad" in agent) else "android" if "android" in agent else "desktop" if agent else "unknown"
        return f"{system}{'+whatsapp-browser' if 'whatsapp' in agent else ''}"

    @app.after_request
    def trace_the_upload_page(response):
        """One line per visit to the upload page and per upload (Edgar, 2026-10-05: Gisela could not upload from her iPhone and nothing was left to show why). The method, the status, the device class and, for
        a POST, the size of the request and the extension of the file: NEVER the token (it is a credential), the file's name (it may carry a client's name) or any of its content."""
        if request.path.startswith("/subir/"):
            log.info("upload page: %s -> %s device=%s%s", request.method, response.status_code, device_of(request.headers.get("User-Agent", "")),
                     f" bytes={request.content_length} ext={g.get('upload_extension', '-')}" if request.method == "POST" else "")   # the route notes the extension; the body is NOT parsed here (a too-large one would raise again)
        return response

    @app.errorhandler(Exception)
    def unexpected(error):
        """An exception nobody handled: the person who asked gets the default 500 and the administrator an alert with the route, the class and the place (document 43), never the data of the request.
        A 404, a 413 or any other HTTP error is an answer, not a failure: it goes through untouched."""
        from werkzeug.exceptions import HTTPException, InternalServerError
        if isinstance(error, HTTPException):
            return error
        log.exception("unhandled error in %s %s", request.method, request.path)
        rule = request.url_rule.rule if request.url_rule else "?"
        alerts.notify("web_error", None, session.get("tenant_id"), error=error, scope=f"{request.method} {rule}")
        return InternalServerError()

    @app.errorhandler(413)
    def too_large(_error):
        if request.path.startswith("/subir/"):
            return upload_page(chat_upload.page("Ese archivo es demasiado grande. Exporta el chat sin multimedia.", "error"), 413)
        return Response("request too large", status=413)

    def upload_target(token: str):
        """(tenant, salesperson) or a ready-made refusal page (410 for a link that expired, 404 for one that never worked: neither says more)."""
        try:
            return chat_upload.read_token(token), None
        except download_links.LinkError as error:
            return None, upload_page(chat_upload.page(str(error), "error"), 410 if error.expired else 404)

    @app.post("/api/portal-quotes/<int:job_id>/results")
    def portal_quote_result(job_id: int):
        """The person's browser posts what it read for a search (document 55). The bearer token is the job's single-use secret: it opens this one result and nothing else. A wrong token and a missing job are the
        same 404; the body is checked field by field in `portal_quotes.clean_result`. No CORS headers on purpose: the extension posts from its own background, which its host permission allows, and no web page may."""
        header = request.headers.get("Authorization", "")
        token = header[7:].strip() if header.lower().startswith("bearer ") else ""
        if request.content_length is None or request.content_length > portal_quotes.MAX_RESULT_BYTES:
            return jsonify({"error": "demasiado grande"}), 413
        try:
            return jsonify(portal_quotes.receive_result(db(), job_id, token, request.get_json(silent=True), base_url=base, extension_version=request.headers.get("X-Voyage-Extension", "")))
        except portal_quotes.PortalQuoteError as error:
            return jsonify({"error": str(error)}), error.status

    @app.get("/abrir/<host>")
    def open_in_firefox(host: str):
        """The page the one-tap search link points to: it takes the link to Firefox on Android (document 55). Static; the job travels in the fragment, which this server never receives."""
        html = open_link.page(host)
        if html is None:
            return Response("not found", status=404)
        return Response(html, mimetype="text/html", headers=open_link.HEADERS)

    @app.get("/q/<code>")
    def open_short_link(code: str):
        """The short form of the one-tap link (`/q/<job>.<token>`): the server builds the long link from the job it holds and serves the page that opens it in Firefox (document 55)."""
        found, reason = portal_quotes.open_payload(db(), code, base)
        if found is None:
            return Response(open_link.GONE_PAGE, status=404 if reason == "bad" else 410, mimetype="text/html", headers=open_link.HEADERS)
        html = open_link.page(*found)
        return Response(html, mimetype="text/html", headers=open_link.HEADERS) if html else Response(open_link.GONE_PAGE, status=410, mimetype="text/html", headers=open_link.HEADERS)

    @app.get("/opciones/<path:token>")
    def all_options_page(token: str):
        """The page with ALL the options of a search (document 55): a compact list of every platform with filters and the text for the client. It shows the agent's commission, so the address is a signed token that expires
        and the page is never cached. A token that is bad, expired or of a search older than six hours gets the page that says so (410)."""
        found = options_page.read_token(token)
        row = options_page.job_for_page(db(), *found) if found else None
        headers = {"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer"}
        if row is None:
            return Response(options_page.EXPIRED, status=410, mimetype="text/html", headers=headers)
        request_, result_ = row
        host = portal_quotes.hotel_portal_host(db(), found[0])
        return Response(options_page.render(options_page.build(request_, result_, hoteldo_host=host)), mimetype="text/html", headers=headers)

    @app.get("/foto/<path:name>")
    def option_collage(name: str):
        """The collage of one option's photos (document 55): the signed token says which search of which franchise and which option; the photo references come from the stored result, and only from the portals' own
        image hosts (`photo_collage`). Twilio fetches this address when it sends the picture. 404 for anything that is not a valid, unexpired token or has no readable photo."""
        found = photo_collage.read_photo_token(name[:-4] if name.endswith(".jpg") else name)
        data = portal_quotes.collage_for(db(), *found) if found else None
        if data is None:
            abort(404)
        return Response(data, mimetype="image/jpeg", headers={"Cache-Control": "private, max-age=3600", "X-Content-Type-Options": "nosniff"})

    @app.get("/extension/<name>")
    def extension_file(name: str):
        """What an installed Firefox asks for to update the Voyage extension by itself: the update manifest and the signed versions (public by design; only those names exist)."""
        found = extension_updates.read(name)
        if found is None:
            return Response("not found", status=404)
        content, mime = found
        return Response(content, mimetype=mime, headers={"Cache-Control": "no-cache" if name == "updates.json" else "public, max-age=3600"})

    @app.get("/subir/<token>")
    def upload_form(token: str):
        target, refusal = upload_target(token)
        return refusal if refusal is not None else upload_page(chat_upload.page())

    @app.post("/subir/<token>")
    def upload_chat(token: str):
        target, refusal = upload_target(token)
        if refusal is not None:
            return refusal
        tenant_id, salesperson_id = target
        conn = db()
        with conn.cursor() as cur:
            cur.execute("SELECT 1 FROM vendedores WHERE id = %s AND tenant_id = %s", (salesperson_id, tenant_id))
            known = cur.fetchone() is not None
        conn.commit()
        if not known:
            return upload_page(chat_upload.page("Este enlace no es válido.", "error"), 404)
        sent = request.files.get("archivo")
        if sent is None or not sent.filename:
            return upload_page(chat_upload.page("Elige un archivo.", "error"), 400)
        g.upload_extension = sent.filename.rsplit(".", 1)[-1].lower()[:5] if "." in sent.filename else "-"   # for the trace: the extension only, never the name
        try:
            text = chat_upload.read_chat_file(sent.stream.read(chat_upload.MAX_UPLOAD_BYTES + 1))
            chat_upload.stage_chat(conn, storage, tenant_id, salesperson_id, text)
        except chat_upload.ChatUploadError as error:
            log.info("upload page: the file was refused: %s", error)   # the message is the one the person reads, written by us: it has no content of the file
            return upload_page(chat_upload.page(str(error), "error"), 400)
        return upload_page(chat_upload.done_page())

    @app.get("/debug/conversation")
    def debug_conversation():
        """A READ-ONLY view of one salesperson's recent messages (in and out), to watch a test without copying
        and pasting. It exists ONLY when `debug_token` is configured, needs the token in the `X-Debug-Token` header
        (never in the URL: URLs are logged), and answers 404 to everything else, so it doesn't reveal itself.
        It shows clients' messages: turn it on to test, and remove the variable after."""
        sent = request.headers.get("X-Debug-Token", "")
        if not debug_token or not hmac.compare_digest(sent.encode(), debug_token.encode()):
            abort(404)
        sender = find_salesperson(db(), request.args.get("number", ""))
        if sender is None:
            abort(404)
        tenant_id, salesperson_id = sender
        try:
            limit = max(1, min(int(request.args.get("limit", "20")), MAX_DEBUG_MESSAGES))
        except ValueError:
            limit = 20
        with db().cursor() as cur:
            cur.execute(
                """
                SELECT * FROM (
                    SELECT created_at, 'in' AS direction, source AS kind,
                           jsonb_build_object('text', text, 'attachment', attachment) AS content, NULL::text AS status
                    FROM inbox WHERE tenant_id = %(t)s AND vendedor_id = %(p)s
                  UNION ALL
                    SELECT created_at, 'out', type, body, status
                    FROM outbox WHERE tenant_id = %(t)s AND vendedor_id = %(p)s
                ) m ORDER BY created_at DESC LIMIT %(n)s
                """, {"t": tenant_id, "p": salesperson_id, "n": limit})
            rows = cur.fetchall()
        messages = [{"at": at.isoformat(), "direction": direction, "kind": kind, "content": content, "status": status}
                    for at, direction, kind, content, status in reversed(rows)]
        return {"messages": messages}

    if meta_probe and meta_probe.get("verify_token") and meta_probe.get("app_secret"):   # TEMPORARY (document 34): off unless both are set; see meta_probe.py
        from staff_bot_v2 import meta_probe as probe
        probe.register(app, verify_token=meta_probe["verify_token"], app_secret=meta_probe["app_secret"], access_token=meta_probe.get("access_token", ""))

    @app.get("/health")
    def health():
        with db().cursor() as cur:
            cur.execute("SELECT 1")
            cur.fetchone()
        return {"status": "ok"}

    if panel_secret:   # the panel's CRM screens read from here; off unless the old app's session secret is given (panel_api.py)
        from staff_bot_v2 import panel_api
        panel_api.register(app, db=db, storage=storage, secret=panel_secret, rates_fetch=rates_fetch)
        from staff_bot_v2 import panel_auth
        panel_auth.register(app, db=db)   # the login and the team: the old app is retired (panel_auth.py)

    return app


def _empty() -> Response:
    return Response(EMPTY_TWIML, mimetype="text/xml")


