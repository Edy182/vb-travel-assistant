# -*- coding: utf-8 -*-
"""Meta's Cloud API adapter (`meta_whatsapp.py`): the signature, what a notice says, what goes out, the files. No network and no database: the HTTP layer is a fake that records what it was asked, so these tests say that the
payloads have the shape Meta's documentation lists; they cannot say that Meta accepts them (that is the test number's job, before the cutover)."""
import hashlib
import hmac
import json
from datetime import date, datetime, timezone
from decimal import Decimal

import pytest

from staff_bot_v2 import meta_whatsapp as meta
from staff_bot_v2 import notice_flow, notify

PHONE_ID = "1459703690548897"
SECRET = "app-secret-of-the-tests"
TOKEN = "EAAB-token-that-must-never-be-logged"


def sign(body: bytes, secret: str = SECRET) -> str:
    return "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


# --- the signature ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------

def test_a_correct_signature_passes_and_a_wrong_one_does_not():
    body = b'{"object":"whatsapp_business_account"}'
    assert meta.verify_signature(SECRET, body, sign(body)) is True
    assert meta.verify_signature(SECRET, body, sign(body, "another-secret")) is False
    assert meta.verify_signature(SECRET, body + b" ", sign(body)) is False   # a body changed in flight


@pytest.mark.parametrize("secret,header", [("", "sha256=abc"), (SECRET, ""), (SECRET, "abc"), (SECRET, "sha1=abc")])
def test_a_missing_secret_or_header_never_passes(secret, header):
    assert meta.verify_signature(secret, b"{}", header) is False


# --- numbers ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("given,sent", [("+52 1 55 1854 2255", "525518542255"), ("5215518542255", "525518542255"), ("525518542255", "525518542255"), ("whatsapp:+525518542255", "525518542255"),
                                         ("+1 650 555 1234", "16505551234"), ("", "")])
def test_a_number_is_sent_as_digits_and_a_mexican_mobile_without_the_one(given, sent):
    assert meta.graph_number(given) == sent


# --- what arrives -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------

def notice(*, messages=None, statuses=None, phone_id=PHONE_ID):
    value = {"messaging_product": "whatsapp", "metadata": {"display_phone_number": "15550783881", "phone_number_id": phone_id}}
    if messages is not None:
        value["messages"] = messages
    if statuses is not None:
        value["statuses"] = statuses
    return {"object": "whatsapp_business_account", "entry": [{"id": "102290129340398", "changes": [{"value": value, "field": "messages"}]}]}


def test_a_text_message_is_read():
    parsed = meta.parse_notification(notice(messages=[{"from": "5215518542255", "id": "wamid.A", "timestamp": "1", "type": "text", "text": {"body": " Hola "}}]), PHONE_ID)
    assert parsed.messages == (meta.InboundMessage("wamid.A", "5215518542255", body="Hola"),)


def test_a_tap_on_a_template_button_is_a_button_with_its_payload():
    raw = {"context": {"from": "15550783881", "id": "wamid.T"}, "from": "525518542255", "id": "wamid.B", "type": "button", "button": {"payload": "notice:41:done", "text": "Hecho"}}
    assert meta.parse_notification(notice(messages=[raw]), PHONE_ID).messages[0].button == ("notice:41:done", "Hecho")


def test_a_tap_on_a_session_button_and_on_a_list_row_are_buttons_too():
    taps = [{"from": "5255", "id": "wamid.C", "type": "interactive", "interactive": {"type": "button_reply", "button_reply": {"id": "draft:yes", "title": "Sí"}}},
            {"from": "5255", "id": "wamid.D", "type": "interactive", "interactive": {"type": "list_reply", "list_reply": {"id": "row:2", "title": "Cancún"}}}]
    assert [m.button for m in meta.parse_notification(notice(messages=taps), PHONE_ID).messages] == [("draft:yes", "Sí"), ("row:2", "Cancún")]


def test_a_document_and_an_image_carry_the_media_id_and_not_the_bytes():
    doc = {"from": "5255", "id": "wamid.E", "type": "document", "document": {"id": "622684793477189", "mime_type": "application/pdf", "filename": "cotizacion.pdf", "caption": "mira"}}
    img = {"from": "5255", "id": "wamid.F", "type": "image", "image": {"id": "999111", "mime_type": "image/jpeg"}}
    first, second = meta.parse_notification(notice(messages=[doc, img]), PHONE_ID).messages
    assert first.body == "mira" and first.media == ({"media_id": "622684793477189", "mime": "application/pdf", "name": "cotizacion.pdf"},)
    assert second.media == ({"media_id": "999111", "mime": "image/jpeg", "name": "imagen.jpg"},) and second.voice is False


def test_a_voice_note_is_marked_so_the_worker_transcribes_it():
    raw = {"from": "5255", "id": "wamid.G", "type": "audio", "audio": {"id": "1908647269898587", "mime_type": "audio/ogg; codecs=opus", "voice": True}}
    message = meta.parse_notification(notice(messages=[raw]), PHONE_ID).messages[0]
    assert message.voice is True and message.media[0]["mime"] == "audio/ogg; codecs=opus"


def test_a_shared_contact_becomes_the_vcard_the_contact_flow_reads():
    from staff_bot_v2.nodes.shared_contact import parse_vcards
    raw = {"from": "5255", "id": "wamid.H", "type": "contacts", "contacts": [{"name": {"formatted_name": "Norma Pérez"}, "phones": [{"phone": "+52 55 1234 5678", "type": "CELL"}]}]}
    message = meta.parse_notification(notice(messages=[raw]), PHONE_ID).messages[0]
    assert message.media[0]["mime"] == "text/vcard" and message.media[0]["name"] == "documento.vcard"
    (card,) = parse_vcards(message.media[0]["vcard"].encode("utf-8"))   # the fetcher hands the runner these bytes
    assert card.name == "Norma Pérez" and any("5512345678" in "".join(c for c in number if c.isdigit()) for number in card.phones)


def test_what_nobody_reads_is_counted_and_never_raises():
    odd = [{"from": "5255", "id": "wamid.I", "type": "reaction", "reaction": {"emoji": "👍"}}, {"from": "5255", "id": "wamid.J", "type": "sticker"},
           {"from": "5255", "type": "text", "text": {"body": "no id"}}, {"id": "wamid.K", "type": "text", "text": {"body": "no sender"}},
           {"from": "5255", "id": "wamid.L", "type": "image", "image": {}}]
    parsed = meta.parse_notification(notice(messages=odd), PHONE_ID)
    assert parsed.messages == () and parsed.ignored == 5
    assert meta.parse_notification({}, PHONE_ID) == meta.Notification()
    assert meta.parse_notification({"entry": [{"changes": [{"value": None}]}]}, PHONE_ID) == meta.Notification()


def test_a_notice_of_another_number_of_the_account_is_skipped():
    text = [{"from": "5255", "id": "wamid.M", "type": "text", "text": {"body": "hola"}}]
    assert meta.parse_notification(notice(messages=text, phone_id="999"), PHONE_ID) == meta.Notification()


def test_delivery_reports_say_what_happened_and_the_error_code():
    statuses = [{"id": "wamid.S1", "status": "delivered", "recipient_id": "5255"},
                {"id": "wamid.S2", "status": "failed", "recipient_id": "5255", "errors": [{"code": 131049, "title": "healthy ecosystem"}]},
                {"id": "wamid.S3", "status": "read"}, {"status": "sent"}]
    parsed = meta.parse_notification(notice(statuses=statuses), PHONE_ID)
    assert parsed.statuses == (meta.StatusReport("wamid.S1", "delivered"), meta.StatusReport("wamid.S2", "failed", 131049), meta.StatusReport("wamid.S3", "read"))


# --- the templates: the table matches what the bot really builds ------------------------------------------------------------------------------------------------------------------------------

NOW = datetime(2026, 11, 3, 15, 0, tzinfo=timezone.utc)
TODAY = date(2026, 11, 3)
BUILT = [
    notify.reminder_message({"id": 7, "text": "llamar a Norma", "expires_at": NOW, "expires_local": NOW, "client": "Norma", "destination": "Cancún", "created_by": None}, NOW),
    notify.payment_message({"id": 8, "type": "payment_due_soon", "client": "Norma", "destination": "Cancún", "currency": "MXN", "balance": Decimal("5000"), "due": date(2026, 11, 10)}, TODAY),
    notify.payment_message({"id": 9, "type": "payment_overdue", "client": "Norma", "destination": "Cancún", "currency": "MXN", "balance": Decimal("5000"), "due": date(2026, 11, 1)}, TODAY),
    notify.trip_message({"id": 10, "client": "Norma", "destination": "Cancún", "departure": date(2026, 11, 6)}),
    notify.followup_message({"id": 11, "stage": 1, "client": "Norma", "destination": "Cancún", "quote_date": date(2026, 10, 30)}, TODAY),
    notify.followup_message({"id": 12, "stage": notify.ASK_STAGE, "client": "Norma", "destination": "Cancún", "quote_date": date(2026, 10, 20)}, TODAY),
    notify.checkin_message({"id": 13, "stage": notify.OUTBOUND, "client": "Norma", "destination": "Cancún"}),
]


@pytest.mark.parametrize("template,variables", BUILT)
def test_every_template_the_clock_builds_has_the_variables_the_table_says(template, variables):
    body_count, actions = meta.TEMPLATES[template]
    assert len(variables) == body_count + (1 if actions else 0), (template, variables)   # the last one is the notice id, which only the buttons carry


def test_the_buttons_of_the_table_are_the_ones_of_notice_flow_and_the_free_text_twins():
    for kind, template in notify.TEMPLATE_OF.items():
        if kind in notice_flow.BUTTONS:
            assert meta.TEMPLATES[template][1] == notice_flow.buttons_of(kind, 1), template
    assert meta.TEMPLATES[notify.ASK_TEMPLATE][1] == notice_flow.ASK_REPLIES
    for template, (_, buttons) in notify.FREE_TEXT_IN_WINDOW.items():
        assert meta.TEMPLATES[template][1] == tuple(action for _, action in buttons), template


def test_template_components_put_the_body_variables_and_one_payload_per_button():
    components = meta.template_components("pago_vencido_v1", {"1": "Norma", "2": "Cancún", "3": "2", "4": "9"})
    assert components[0] == {"type": "body", "parameters": [{"type": "text", "text": "Norma"}, {"type": "text", "text": "Cancún"}, {"type": "text", "text": "2"}]}
    assert [(c["sub_type"], c["index"], c["parameters"][0]["payload"]) for c in components[1:]] == [("quick_reply", "0", "notice:9:log_payment"), ("quick_reply", "1", "notice:9:cancel_sale"), ("quick_reply", "2", "notice:9:understood")]


def test_a_template_without_buttons_has_only_a_body_and_a_missing_variable_raises():
    assert [c["type"] for c in meta.template_components("aviso_equipo_v1", {"1": "Gisela", "2": "lo marcó como hecho", "3": "llamar"})] == ["body"]
    with pytest.raises(RuntimeError, match="missing"):
        meta.template_components("viaje_proximo_v1", {"1": "Norma", "2": "Cancún", "3": "6 nov"})   # no notice id


# --- what goes out ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------

class Response:
    def __init__(self, status=200, body=None):
        self.status_code, self._body = status, body if body is not None else {"messaging_product": "whatsapp", "messages": [{"id": "wamid.SENT"}]}

    def json(self):
        if self._body is ValueError:
            raise ValueError("no json")
        return self._body


class FakeHttp:
    def __init__(self, *responses):
        self.calls, self._responses = [], list(responses) or [Response()]

    def post(self, url, json=None, headers=None, timeout=None):
        self.calls.append({"url": url, "json": json, "headers": headers})
        return self._responses.pop(0) if len(self._responses) > 1 else self._responses[0]


def provider(http, approved=("viaje_proximo_v1", "checkin_vuelo_v1", "aviso_equipo_v1")):
    return meta.MetaSendProvider(TOKEN, PHONE_ID, approved=set(approved), http=http)


def test_a_text_goes_to_the_messages_endpoint_with_the_bearer_token_and_returns_the_wamid():
    http = FakeHttp()
    assert provider(http).send({"type": "text", "destination": "whatsapp:+5215518542255", "body": {"type": "text", "body": "Hola"}}) == "wamid.SENT"
    call = http.calls[0]
    assert call["url"] == f"{meta.GRAPH}/{PHONE_ID}/messages" and call["headers"] == {"Authorization": f"Bearer {TOKEN}"}
    assert call["json"] == {"messaging_product": "whatsapp", "recipient_type": "individual", "to": "525518542255", "type": "text", "text": {"body": "Hola", "preview_url": False}}


def test_the_slice_zero_text_key_is_read_too():
    http = FakeHttp()
    provider(http).send({"type": "text", "destination": "+525518542255", "body": {"text": "viejo"}})
    assert http.calls[0]["json"]["text"]["body"] == "viejo"


def test_a_picture_goes_as_an_image_and_anything_else_as_a_document_with_its_name():
    http = FakeHttp()
    sender = provider(http)
    sender.send({"type": "attachment", "destination": "525518542255", "body": {"url": "https://x.example/d/abc", "name": "Foto.JPG"}})
    sender.send({"type": "attachment", "destination": "525518542255", "body": {"url": "https://x.example/d/def", "name": "itinerario.pdf"}})
    assert http.calls[0]["json"]["image"] == {"link": "https://x.example/d/abc"} and http.calls[0]["json"]["type"] == "image"
    assert http.calls[1]["json"]["document"] == {"link": "https://x.example/d/def", "filename": "itinerario.pdf"}


def test_buttons_go_as_reply_buttons_with_their_ids_and_titles():
    http = FakeHttp()
    provider(http).send({"type": "buttons", "destination": "525518542255", "body": {"body": "¿Lo registro?", "buttons": [{"id": "confirm", "label": "Confirmar"}, {"id": "fix", "label": "Corregir"}]}})
    interactive = http.calls[0]["json"]["interactive"]
    assert http.calls[0]["json"]["type"] == "interactive" and interactive["type"] == "button" and interactive["body"] == {"text": "¿Lo registro?"}
    assert interactive["action"]["buttons"] == [{"type": "reply", "reply": {"id": "confirm", "title": "Confirmar"}}, {"type": "reply", "reply": {"id": "fix", "title": "Corregir"}}]


@pytest.mark.parametrize("body", [
    {"body": "x", "buttons": [{"id": str(i), "label": "a"} for i in range(4)]},                        # four buttons
    {"body": "x", "buttons": [{"id": "1", "label": "Un título de más de veinte caracteres"}]},          # title too long
    {"body": "x", "buttons": [{"id": "i" * 257, "label": "a"}]},                                         # id too long
    {"body": "x" * 1025, "buttons": [{"id": "1", "label": "a"}]},                                        # body too long
])
def test_buttons_that_do_not_fit_meta_limits_go_as_the_numbered_text(body):
    http = FakeHttp()
    provider(http).send({"type": "buttons", "destination": "525518542255", "body": body})
    assert len(http.calls) == 1 and http.calls[0]["json"]["type"] == "text" and "Responde:" in http.calls[0]["json"]["text"]["body"] or "1." in http.calls[0]["json"]["text"]["body"]


def test_buttons_meta_refuses_with_a_client_error_go_as_text_and_a_server_error_is_retried_by_the_outbox():
    refused = FakeHttp(Response(400, {"error": {"code": 131009, "message": "bad parameter"}}), Response())
    assert provider(refused).send({"type": "buttons", "destination": "525518542255", "body": {"body": "x", "buttons": [{"id": "1", "label": "a"}]}}) == "wamid.SENT"
    assert [c["json"]["type"] for c in refused.calls] == ["interactive", "text"]
    broken = FakeHttp(Response(503, {"error": {"code": 1, "message": "unavailable"}}))
    with pytest.raises(meta.MetaSendError):
        provider(broken).send({"type": "buttons", "destination": "525518542255", "body": {"body": "x", "buttons": [{"id": "1", "label": "a"}]}})


def test_a_list_goes_as_numbered_text_as_with_twilio():
    http = FakeHttp()
    provider(http).send({"type": "list", "destination": "525518542255", "body": {"body": "¿Cuál?", "rows": [{"label": "Cancún"}, {"label": "Tulum"}]}})
    assert http.calls[0]["json"]["type"] == "text" and "1. Cancún" in http.calls[0]["json"]["text"]["body"]


def test_an_approved_template_goes_by_name_with_its_language_and_components():
    http = FakeHttp()
    provider(http).send({"type": "template", "destination": "+5215518542255", "template": "viaje_proximo_v1", "variables": {"1": "Norma", "2": "Cancún", "3": "6 nov 2026", "4": "10"}, "body": {"template": "viaje_proximo_v1"}})
    sent = http.calls[0]["json"]
    assert sent["type"] == "template" and sent["template"]["name"] == "viaje_proximo_v1" and sent["template"]["language"] == {"code": "es_MX"} and sent["to"] == "525518542255"
    assert sent["template"]["components"][1] == {"type": "button", "sub_type": "quick_reply", "index": "0", "parameters": [{"type": "payload", "payload": "notice:10:understood"}]}


def test_a_template_meta_has_not_approved_is_never_sent_as_text():
    http = FakeHttp()
    with pytest.raises(RuntimeError, match="not approved"):
        provider(http).send({"type": "template", "destination": "525518542255", "template": "pago_vencido_v1", "variables": {}, "body": {}})
    with pytest.raises(RuntimeError, match="not approved"):
        provider(http).send({"type": "template", "destination": "525518542255", "template": "invented_v9", "variables": {}, "body": {}})
    assert http.calls == []


def test_an_unknown_type_is_refused_and_an_error_never_carries_the_token():
    with pytest.raises(NotImplementedError):
        provider(FakeHttp()).send({"type": "video", "destination": "5255", "body": {}})
    with pytest.raises(meta.MetaSendError) as caught:
        provider(FakeHttp(Response(401, {"error": {"code": 190, "message": "Invalid OAuth access token"}}))).send({"type": "text", "destination": "525518542255", "body": {"body": "x"}})
    assert caught.value.code == 190 and caught.value.status == 401 and TOKEN not in str(caught.value)
    with pytest.raises(meta.MetaSendError, match="no message id"):
        provider(FakeHttp(Response(200, {"messages": []}))).send({"type": "text", "destination": "525518542255", "body": {"body": "x"}})


def test_the_provider_refuses_to_start_without_its_credentials():
    with pytest.raises(RuntimeError):
        meta.MetaSendProvider("", PHONE_ID)
    with pytest.raises(RuntimeError):
        meta.MetaSendProvider(TOKEN, "")


# --- the files -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------

class Download:
    def __init__(self, status=200, body=None, chunks=(), headers=None):
        self.status_code, self._body, self._chunks, self.headers, self.closed = status, body, list(chunks), headers or {}, False

    def json(self):
        return self._body

    def iter_content(self, chunk_size=0):
        return iter(self._chunks)

    def close(self):
        self.closed = True


class FakeSession:
    def __init__(self, *responses):
        self.calls, self._responses = [], list(responses)

    def get(self, url, headers=None, allow_redirects=True, stream=False, timeout=None):
        self.calls.append({"url": url, "headers": headers})
        return self._responses.pop(0)


def fetcher(*responses):
    session = FakeSession(*responses)
    return meta.MetaMediaFetcher(TOKEN, session=session), session


def test_a_media_id_is_turned_into_a_url_and_downloaded_with_the_token():
    fetch, session = fetcher(Download(body={"url": "https://lookaside.fbsbx.com/whatsapp_business/attachments/?mid=1", "mime_type": "application/pdf"}), Download(chunks=[b"%PDF-", b"1.7"]))
    assert fetch({"media_id": "622684793477189", "mime": "application/pdf", "name": "a.pdf"}) == b"%PDF-1.7"
    assert session.calls[0]["url"] == f"{meta.GRAPH}/622684793477189" and session.calls[1]["headers"] == {"Authorization": f"Bearer {TOKEN}"}


def test_a_shared_contact_needs_no_download():
    fetch, session = fetcher()
    assert fetch({"vcard": "BEGIN:VCARD\r\nEND:VCARD", "mime": "text/vcard", "name": "documento.vcard"}) == b"BEGIN:VCARD\r\nEND:VCARD" and session.calls == []


@pytest.mark.parametrize("url", ["http://lookaside.fbsbx.com/x", "https://evil.example/x", "https://user:pw@lookaside.fbsbx.com/x", "https://fbsbx.com.evil.example/x"])
def test_a_media_url_that_is_not_https_or_not_meta_is_refused_before_the_token_is_sent(url):
    fetch, session = fetcher(Download(body={"url": url}))
    with pytest.raises(meta.MediaDownloadError, match="refused"):
        fetch({"media_id": "622684793477189"})
    assert len(session.calls) == 1   # only the call to the Graph API: the token never went to the other address


def test_a_redirect_to_another_host_is_refused_and_a_bad_media_id_never_reaches_the_network():
    fetch, session = fetcher(Download(body={"url": "https://lookaside.fbsbx.com/x"}), Download(status=302, headers={"Location": "https://evil.example/steal"}))
    with pytest.raises(meta.MediaDownloadError, match="refused"):
        fetch({"media_id": "622684793477189"})
    fetch2, session2 = fetcher()
    for bad in ("", "abc", "../me", "1 2", "9" * 60):
        with pytest.raises(meta.MediaDownloadError):
            fetch2({"media_id": bad})
    assert session2.calls == []


def test_a_failed_graph_call_or_download_says_the_status_and_a_huge_file_stops_at_the_cap(monkeypatch):
    fetch, _ = fetcher(Download(status=400, body={}))
    with pytest.raises(meta.MediaDownloadError, match="400"):
        fetch({"media_id": "622684793477189"})
    monkeypatch.setattr(meta, "MAX_FILE_BYTES", 10)
    fetch, _ = fetcher(Download(body={"url": "https://lookaside.fbsbx.com/x"}), Download(chunks=[b"x" * 8, b"x" * 8, b"never"]))
    assert len(fetch({"media_id": "622684793477189"})) == 11


# --- configuration -----------------------------------------------------------------------------------------------------------------------------------------------------------------------------

def test_the_approved_templates_come_from_a_json_list_and_a_bad_one_stops_the_start():
    assert meta.approved_templates(None) == set() and meta.approved_templates("  ") == set()
    assert meta.approved_templates(json.dumps(["checkin_vuelo_v1", "aviso_equipo_v1"])) == {"checkin_vuelo_v1", "aviso_equipo_v1"}
    for bad in ("not json", json.dumps({"a": 1}), json.dumps(["invented_v9"]), json.dumps([1])):
        with pytest.raises(RuntimeError):
            meta.approved_templates(bad)


def test_meta_is_chosen_only_when_both_credentials_are_set(monkeypatch):
    for name in ("META_ACCESS_TOKEN", "META_PHONE_NUMBER_ID"):
        monkeypatch.delenv(name, raising=False)
    assert meta.configured() is False
    monkeypatch.setenv("META_ACCESS_TOKEN", TOKEN)
    assert meta.configured() is False
    monkeypatch.setenv("META_PHONE_NUMBER_ID", PHONE_ID)
    assert meta.configured() is True


def test_the_webhook_settings_need_all_three_values(monkeypatch):
    for name in ("META_APP_SECRET", "META_WEBHOOK_VERIFY_TOKEN", "META_PHONE_NUMBER_ID"):
        monkeypatch.delenv(name, raising=False)
    assert meta.webhook_settings() is None
    monkeypatch.setenv("META_APP_SECRET", "s")
    monkeypatch.setenv("META_WEBHOOK_VERIFY_TOKEN", "v")
    assert meta.webhook_settings() is None
    monkeypatch.setenv("META_PHONE_NUMBER_ID", PHONE_ID)
    assert meta.webhook_settings() == {"app_secret": "s", "verify_token": "v", "phone_number_id": PHONE_ID}


def test_a_template_counts_as_configured_through_meta_only_when_the_worker_uses_meta(monkeypatch):
    from staff_bot_v2 import twilio_content
    monkeypatch.setenv("TWILIO_TEMPLATE_SIDS", json.dumps({"recordatorio_v1": "HX" + "a" * 32}))
    monkeypatch.delenv("META_ACCESS_TOKEN", raising=False)
    monkeypatch.delenv("META_PHONE_NUMBER_ID", raising=False)
    assert twilio_content.template_configured("recordatorio_v1") is True and twilio_content.template_configured("checkin_vuelo_v1") is False   # Twilio's list, as before
    monkeypatch.setenv("META_ACCESS_TOKEN", TOKEN)
    monkeypatch.setenv("META_PHONE_NUMBER_ID", PHONE_ID)
    monkeypatch.setenv("META_APPROVED_TEMPLATES", json.dumps(["checkin_vuelo_v1"]))
    assert twilio_content.template_configured("checkin_vuelo_v1") is True and twilio_content.template_configured("recordatorio_v1") is False   # now Meta's list decides
    monkeypatch.setenv("META_APPROVED_TEMPLATES", "not json")
    assert twilio_content.template_configured("checkin_vuelo_v1") is False   # a malformed list sends nothing


def test_a_picture_with_a_caption_goes_as_an_image_with_that_caption():
    http = FakeHttp()
    provider(http).send({"type": "attachment", "destination": "525518542255", "body": {"url": "https://x.example/p/1", "name": "1-1.jpg", "caption": "1. Riu Cancun"}})
    assert http.calls[0]["json"]["image"] == {"link": "https://x.example/p/1", "caption": "1. Riu Cancun"}
