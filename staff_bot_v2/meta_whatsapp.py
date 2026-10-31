# -*- coding: utf-8 -*-
"""WhatsApp through Meta's Cloud API directly (Edgar, 2026-10-27: «terminemos lo de Meta»; document 22, section B, and document 16: «the provider stays isolated in send, so migrating touches a single node»).

What is here, and what Twilio's adapter does that it replaces:

- **Receiving** (`verify_signature`, `parse_notification`): Meta calls ONE webhook with JSON. The signature is `X-Hub-Signature-256: sha256=<HMAC-SHA256 of the body with the app secret>`; the verification handshake is a
  GET with `hub.mode`, `hub.challenge` and `hub.verify_token` ([Create a webhook endpoint](https://developers.facebook.com/documentation/business-messaging/whatsapp/webhooks/create-webhook-endpoint)). A notice carries
  `entry[].changes[].value` with `metadata.phone_number_id`, `messages[]` and `statuses[]` ([messages webhook](https://developers.facebook.com/documentation/business-messaging/whatsapp/webhooks/reference/messages),
  [statuses](https://developers.facebook.com/documentation/business-messaging/whatsapp/webhooks/reference/messages/status)). A tap on a button of a SESSION message arrives as `interactive.button_reply` and a tap on a
  quick-reply button of a TEMPLATE as `type: "button"` with `button.payload` and `button.text` ([button](https://developers.facebook.com/documentation/business-messaging/whatsapp/webhooks/reference/messages/button)).
- **Sending** (`MetaSendProvider`, the `SendProvider` of `outbound.py`): `POST /{phone_number_id}/messages` with a bearer token; the answer's `messages[0].id` (a `wamid...`) is the id the delivery reports use
  (`outbound.record_delivery`). Text, a file by link, up to three reply buttons ([reply buttons](https://developers.facebook.com/documentation/business-messaging/whatsapp/messages/interactive-reply-buttons-messages):
  title 20, id 256, body 1,024) and the approved templates of document 29 by NAME.
- **Files** (`MetaMediaFetcher`): a media id is turned into a short-lived URL (`GET /{media-id}`) that is downloaded with the same bearer token ([media](https://developers.facebook.com/documentation/business-messaging/whatsapp/business-phone-numbers/media)).
  A shared contact (`type: "contacts"`) has no file: it is rewritten as the vCard the contact flow already reads (`nodes/shared_contact.py`).

**Declared differences from the Twilio adapter (reversible; Edgar decides):**
1. A list is still sent as numbered text, as with Twilio, so the person types the number: the tap of a list row is a different inbound shape that nobody has measured.
2. The provider is chosen by configuration: the worker uses Meta when `META_ACCESS_TOKEN` and `META_PHONE_NUMBER_ID` are set and Twilio otherwise (Edgar: no more flags; going back is removing those variables).
3. A template's buttons carry `notice:<id>:<action>` as their payload at SEND time. In Twilio the id was a variable inside the template; in Meta the quick-reply title is fixed in the template and the payload is given when it is sent.
4. A Mexican number is sent as `52` plus ten digits: Meta's own test console writes it that way, and a number remembered as `521...` (what Twilio gave) is rewritten.

**Not verified against Meta (to confirm with the test number before the cutover):** the exact JSON of a template WITH a quick-reply button (the documentation pages opened give only its field names: `components[].type = "button"`,
`sub_type = "quick_reply"`, `index`, `parameters[{type: "payload", payload}]`), the hosts the media URL can point to (`MEDIA_HOST_SUFFIXES` is an assumption, from the one example Meta shows) and whether a Mexican mobile written
`521...` is accepted as it is. The payload shapes below are covered by tests that ASSERT the shape the documentation lists; they cannot say Meta accepts it.

Nothing in this file imports `langgraph` or `langchain`.
"""
from __future__ import annotations

import hashlib
import hmac
import logging
import re
from dataclasses import dataclass
from urllib.parse import urlsplit

from staff_bot_v2.documents import MAX_FILE_BYTES

log = logging.getLogger("staff_bot_v2.meta_whatsapp")

GRAPH = "https://graph.facebook.com/v25.0"   # the version Meta's own console shows in its curl example (2026-10-27)
SIGNATURE_PREFIX = "sha256="
TIMEOUT_SECONDS = (5, 20)  # connect, read
TEXT_LIMIT = 4096
BUTTON_LIMITS = {"buttons": 3, "title": 20, "id": 256, "body": 1024}   # the numbers of Meta's reply-buttons page
MEDIA_HOST_SUFFIXES = (".fbsbx.com", ".facebook.com", ".fbcdn.net", ".whatsapp.net")   # an assumption (document 34 style): the one URL Meta shows is lookaside.fbsbx.com
MAX_REDIRECTS = 3
LANGUAGE = "es_MX"
IMAGE_EXTENSIONS = (".jpg", ".jpeg", ".png")

# Each template of document 29: (how many variables its BODY takes, the actions of its buttons in order). When a template has buttons, the variable after the body's is the notice id: it is not part of the text, it goes
# in every button's payload (`notice:<id>:<action>`, which `notice_flow` reads). `tests/test_meta_whatsapp.py` checks these numbers against what `notify.py` really builds.
TEMPLATES: dict[str, tuple[int, tuple[str, ...]]] = {
    "recordatorio_v1": (2, ("done", "postpone")),
    "pago_por_vencer_v1": (4, ("log_payment", "understood")),
    "pago_vencido_v1": (3, ("log_payment", "cancel_sale", "understood")),
    "viaje_proximo_v1": (3, ("understood",)),
    "seguimiento_cotizacion_v1": (3, ("still_interested", "accepted", "fell_through")),
    "cierre_cotizacion_v1": (3, ("close_quote", "keep_open")),
    "borrador_pendiente_v2": (2, ("resume", "discard")),
    "borrador_por_descartar_v1": (1, ("resume", "discard")),
    "checkin_vuelo_v1": (1, ("write_message", "skip_message")),
    "aviso_equipo_v1": (3, ()),
    "acceso_equipo_v1": (2, ()),
}


class MetaSendError(RuntimeError):
    """Meta refused a message. The text says its code and title and never includes the token."""

    def __init__(self, message: str, status: int = 0, code: int | None = None):
        super().__init__(message)
        self.status = status
        self.code = code


def verify_signature(app_secret: str, raw_body: bytes, header: str) -> bool:
    """`X-Hub-Signature-256`. A missing app secret or header never passes (fail closed)."""
    if not app_secret or not header or not header.startswith(SIGNATURE_PREFIX):
        return False
    expected = hmac.new(app_secret.encode(), raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, header[len(SIGNATURE_PREFIX):].strip().lower())


def graph_number(number: str) -> str:
    """The recipient as Meta wants it here: digits only, and a Mexican mobile as `52` + ten digits (`521` + ten digits is rewritten)."""
    digits = re.sub(r"\D", "", number or "")
    if len(digits) == 13 and digits.startswith("521"):
        return "52" + digits[3:]
    return digits


# --- what arrives -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class InboundMessage:
    sid: str                                   # the wamid: the inbox's unique key, so Meta's retries are a no-op
    sender: str                                # digits, as Meta gives them (`from`)
    body: str = ""
    button: tuple[str, str] | None = None      # (id, label) of a tap
    media: tuple[dict, ...] = ()               # attachments as stored in the inbox: {"media_id" | "vcard", "mime", "name"}
    voice: bool = False                        # a voice note: stored apart, transcribed by the worker


@dataclass(frozen=True)
class StatusReport:
    sid: str
    status: str                                # sent, delivered, read, failed (played for voice)
    error_code: int | None = None


@dataclass(frozen=True)
class Notification:
    messages: tuple[InboundMessage, ...] = ()
    statuses: tuple[StatusReport, ...] = ()
    ignored: int = 0                           # messages of a type nobody reads (a reaction, a location, a sticker): counted, never answered


def _name_for(mime: str, filename: str, fallback: str) -> str:
    if filename:
        return filename
    extension = {"application/pdf": "pdf", "image/jpeg": "jpg", "image/png": "png", "image/webp": "webp"}.get((mime or "").split(";")[0].strip().lower())
    return f"{fallback}.{extension}" if extension else fallback


def _vcard_of(contacts: list) -> str:
    """The contacts of a `contacts` message as vCard 3.0 text: what `parse_vcards` reads (a name and phone numbers)."""
    cards = []
    for contact in contacts or []:
        name = ((contact.get("name") or {}).get("formatted_name") or "").replace("\n", " ").strip()
        lines = ["BEGIN:VCARD", "VERSION:3.0", f"FN:{name}"]
        for phone in contact.get("phones") or []:
            number = (phone.get("phone") or phone.get("wa_id") or "").replace("\n", " ").strip()
            if number:
                lines.append(f"TEL;TYPE=CELL:{number}")
        lines.append("END:VCARD")
        cards.append("\r\n".join(lines))
    return "\r\n".join(cards)


def _message(raw: dict) -> InboundMessage | None:
    sid, sender, kind = raw.get("id", ""), raw.get("from", ""), raw.get("type", "")
    if not sid or not sender:
        return None
    if kind == "text":
        return InboundMessage(sid, sender, body=((raw.get("text") or {}).get("body") or "").strip())
    if kind == "button":   # a tap on a quick-reply button of a template
        button = raw.get("button") or {}
        if button.get("payload"):
            return InboundMessage(sid, sender, button=(button["payload"], button.get("text") or ""))
        return None
    if kind == "interactive":
        interactive = raw.get("interactive") or {}
        reply = interactive.get(interactive.get("type", "")) or {}
        if interactive.get("type") in ("button_reply", "list_reply") and reply.get("id"):
            return InboundMessage(sid, sender, button=(reply["id"], reply.get("title") or ""))
        return None
    if kind in ("image", "document", "audio", "video"):
        media = raw.get(kind) or {}
        if not media.get("id"):
            return None
        mime = (media.get("mime_type") or "").strip()
        name = "audio" if kind == "audio" else _name_for(mime, media.get("filename") or "", "imagen" if kind == "image" else "documento" if kind == "document" else "video")
        return InboundMessage(sid, sender, body=(media.get("caption") or "").strip(), media=({"media_id": media["id"], "mime": mime, "name": name},), voice=kind == "audio")
    if kind == "contacts":
        vcard = _vcard_of(raw.get("contacts"))
        if vcard:
            return InboundMessage(sid, sender, media=({"vcard": vcard, "mime": "text/vcard", "name": "documento.vcard"},))
        return None
    return None


def parse_notification(payload: dict, phone_number_id: str) -> Notification:
    """What one POST of Meta says, for OUR number only: a notice of another number of the same account (the test number, for one) is skipped. Anything unexpected is skipped, never raised: Meta retries on an error."""
    messages, statuses, ignored = [], [], 0
    for entry in (payload or {}).get("entry") or []:
        for change in entry.get("changes") or []:
            value = change.get("value") or {}
            if (value.get("metadata") or {}).get("phone_number_id") != phone_number_id:
                continue
            for raw in value.get("messages") or []:
                parsed = _message(raw)
                if parsed is None:
                    ignored += 1
                else:
                    messages.append(parsed)
            for raw in value.get("statuses") or []:
                if raw.get("id") and raw.get("status"):
                    errors = raw.get("errors") or [{}]
                    code = errors[0].get("code")
                    statuses.append(StatusReport(raw["id"], str(raw["status"]).lower(), int(code) if isinstance(code, int) or str(code).isdigit() else None))
    return Notification(tuple(messages), tuple(statuses), ignored)


# --- what goes out ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------

def template_components(name: str, variables: dict) -> list[dict]:
    """The `components` of a template message: the body's variables, then one payload per button. A variable the template needs and the notice did not give is a bug, not a blank: it raises."""
    body_count, actions = TEMPLATES[name]
    needed = [str(i) for i in range(1, body_count + 1)] + ([str(body_count + 1)] if actions else [])
    missing = [key for key in needed if key not in variables]
    if missing:
        raise RuntimeError(f"the template {name!r} needs the variables {needed}; missing {missing}")
    components = []
    if body_count:
        components.append({"type": "body", "parameters": [{"type": "text", "text": str(variables[str(i)])} for i in range(1, body_count + 1)]})
    notice_id = str(variables[str(body_count + 1)]) if actions else ""
    for index, action in enumerate(actions):
        components.append({"type": "button", "sub_type": "quick_reply", "index": str(index), "parameters": [{"type": "payload", "payload": f"notice:{notice_id}:{action}"}]})
    return components


class MetaSendProvider:
    """The `outbound.SendProvider` for Meta's Cloud API. `http` is `requests` (injected in tests); `approved` is the set of template names Meta approved for OUR account: a template outside it is a configuration error (the outbox keeps the message and retries it), never a silent text."""

    def __init__(self, access_token: str, phone_number_id: str, *, approved: set[str] | None = None, http=None, graph: str = GRAPH):
        if not access_token or not phone_number_id:
            raise RuntimeError("META_ACCESS_TOKEN and META_PHONE_NUMBER_ID are required")
        if http is None:
            import requests as http
        self._http = http
        self._url = f"{graph}/{phone_number_id}/messages"
        self._headers = {"Authorization": f"Bearer {access_token}"}
        self._approved = set(approved or ())

    def _post(self, payload: dict) -> str:
        response = self._http.post(self._url, json={"messaging_product": "whatsapp", "recipient_type": "individual", **payload}, headers=self._headers, timeout=TIMEOUT_SECONDS)
        if response.status_code >= 400:
            try:
                error = response.json().get("error") or {}
            except ValueError:
                error = {}
            raise MetaSendError(f"Meta answered {response.status_code}: code {error.get('code')}, {error.get('message') or error.get('type') or 'no detail'}", response.status_code, error.get("code"))
        sent = (response.json().get("messages") or [{}])[0].get("id")
        if not sent:
            raise MetaSendError("Meta accepted the request but gave no message id", response.status_code)
        return sent

    def _buttons(self, destination: str, body: dict) -> str | None:
        """Real reply buttons, or None when this message cannot go that way (more than three, a title or id too long, a body too long) or Meta refused it: the caller then sends the numbered text."""
        buttons, text = body.get("buttons") or [], body.get("body") or ""
        if not text or not 1 <= len(buttons) <= BUTTON_LIMITS["buttons"] or len(text) > BUTTON_LIMITS["body"]:
            return None
        if any(len(b["label"]) > BUTTON_LIMITS["title"] or len(b["id"]) > BUTTON_LIMITS["id"] for b in buttons):
            return None
        payload = {"to": destination, "type": "interactive", "interactive": {"type": "button", "body": {"text": text}, "action": {"buttons": [{"type": "reply", "reply": {"id": b["id"], "title": b["label"]}} for b in buttons]}}}
        try:
            return self._post(payload)
        except MetaSendError as error:
            if error.status >= 500 or error.status == 429:   # Meta's own trouble: the outbox retries it, as for any send
                raise
            log.warning("meta refused the buttons (%s, code %s): sending the numbered text instead", error.status, error.code)
            return None

    def send(self, message: dict) -> str:
        from staff_bot_v2.outbound import text_for_channel   # lazy: outbound imports this package's alerts, and the adapter is chosen at start
        kind, destination, body = message["type"], graph_number(message["destination"]), message["body"] or {}
        text = body.get("body") if "body" in body else body.get("text", "")
        if kind == "text":
            return self._post({"to": destination, "type": "text", "text": {"body": text[:TEXT_LIMIT], "preview_url": False}})
        if kind == "attachment":
            url, name = body["url"], body.get("name") or ""
            if name.lower().endswith(IMAGE_EXTENSIONS):
                return self._post({"to": destination, "type": "image", "image": {"link": url, **({"caption": body["caption"][:1024]} if body.get("caption") else {})}})
            document = {"link": url, **({"filename": name} if name else {})}
            return self._post({"to": destination, "type": "document", "document": document})
        if kind in ("buttons", "list"):
            if kind == "buttons":
                real = self._buttons(destination, body)
                if real is not None:
                    return real
            return self._post({"to": destination, "type": "text", "text": {"body": text_for_channel(kind, body)[:TEXT_LIMIT], "preview_url": False}})
        if kind == "template":
            name = message.get("template") or body.get("template")
            if name not in TEMPLATES or name not in self._approved:
                raise RuntimeError(f"the template {name!r} is not approved for this Meta account (META_APPROVED_TEMPLATES): not sent")
            return self._post({"to": destination, "type": "template", "template": {"name": name, "language": {"code": LANGUAGE}, "components": template_components(name, message.get("variables") or {})}})
        raise NotImplementedError(f"type={kind!r}: not a message the sender knows")


# --- the files ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------

class MediaDownloadError(RuntimeError):
    """The file could not be downloaded; the text says why and never includes the token."""


def _check(url: str) -> str:
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    if parts.scheme != "https":
        raise MediaDownloadError(f"refused: not https ({parts.scheme or 'no scheme'})")
    if parts.username or parts.password:
        raise MediaDownloadError("refused: the address carries credentials")
    if not any(host == suffix[1:] or host.endswith(suffix) for suffix in MEDIA_HOST_SUFFIXES):
        raise MediaDownloadError(f"refused: host {host!r} is not one of Meta's")
    return host


class MetaMediaFetcher:
    """`fetch(attachment) -> bytes` for the runner. The bearer token goes only to the hosts of `MEDIA_HOST_SUFFIXES` and never to wherever a redirect points; at most `MAX_FILE_BYTES + 1` bytes are read."""

    def __init__(self, access_token: str, *, session=None, graph: str = GRAPH):
        import requests
        self._headers = {"Authorization": f"Bearer {access_token}"}
        self._session = session or requests.Session()
        self._graph = graph

    def __call__(self, attachment: dict) -> bytes:
        if attachment.get("vcard") is not None:
            return attachment["vcard"].encode("utf-8")
        media_id = str(attachment.get("media_id") or "")
        if not re.fullmatch(r"\d{5,40}", media_id):
            raise MediaDownloadError("refused: not a media id")
        info = self._session.get(f"{self._graph}/{media_id}", headers=self._headers, timeout=TIMEOUT_SECONDS)
        if info.status_code != 200:
            raise MediaDownloadError(f"Meta answered {info.status_code} for the media id")
        url = (info.json() or {}).get("url") or ""
        for _ in range(MAX_REDIRECTS + 1):
            _check(url)
            response = self._session.get(url, headers=self._headers, allow_redirects=False, stream=True, timeout=TIMEOUT_SECONDS)
            try:
                if response.status_code in (301, 302, 303, 307, 308):
                    url = response.headers.get("Location") or ""
                    continue
                if response.status_code != 200:
                    raise MediaDownloadError(f"Meta answered {response.status_code} for the file")
                content = b""
                for chunk in response.iter_content(chunk_size=64 * 1024):
                    content += chunk
                    if len(content) > MAX_FILE_BYTES:
                        return content[: MAX_FILE_BYTES + 1]   # enough for `validate_file` to say «too large»
                return content
            finally:
                response.close()
        raise MediaDownloadError(f"more than {MAX_REDIRECTS} redirects")


def approved_templates(raw: str | None) -> set[str]:
    """`META_APPROVED_TEMPLATES`: a JSON list of the template names Meta approved for this account. Empty is fine (nothing bot-initiated is sent); a malformed one or a name nobody knows stops the start."""
    import json
    if not raw or not raw.strip():
        return set()
    try:
        found = json.loads(raw)
    except json.JSONDecodeError as error:
        raise RuntimeError(f"META_APPROVED_TEMPLATES is not valid JSON: {error}") from error
    if not isinstance(found, list) or not all(isinstance(name, str) for name in found) or not set(found) <= set(TEMPLATES):
        raise RuntimeError(f"META_APPROVED_TEMPLATES must be a JSON list whose names are among {sorted(TEMPLATES)}")
    return set(found)


def configured() -> bool:
    """Whether the WORKER was given Meta's credentials: the sender and the media fetcher then use Meta instead of Twilio."""
    import os
    return bool(os.environ.get("META_ACCESS_TOKEN") and os.environ.get("META_PHONE_NUMBER_ID"))


def webhook_settings() -> dict | None:
    """What the WEB service needs to open Meta's door: the app secret (the signature), the verify token (the handshake) and our phone number id (a notice of another number is skipped). All three or none."""
    import os
    settings = {"app_secret": os.environ.get("META_APP_SECRET", ""), "verify_token": os.environ.get("META_WEBHOOK_VERIFY_TOKEN", ""), "phone_number_id": os.environ.get("META_PHONE_NUMBER_ID", "")}
    return settings if all(settings.values()) else None


def template_configured(name: str) -> bool:
    """Whether Meta approved this template for our account (`META_APPROVED_TEMPLATES`): a template that is not there is never queued, because the outbox would hold a message nobody can send."""
    import os
    try:
        return name in approved_templates(os.environ.get("META_APPROVED_TEMPLATES"))
    except RuntimeError:
        return False
