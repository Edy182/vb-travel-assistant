# -*- coding: utf-8 -*-
"""Meta's webhook (`/webhook/meta` in webhook.py), through Flask's test client against a real Postgres. Notices are signed the way Meta signs them (HMAC-SHA256 of the raw body with the app secret), so the check is
exercised for real. The Twilio doors are tested in test_webhook.py; here, that both can live in the same app and that a Meta-only app has no Twilio door."""
import hashlib
import hmac
import itertools
import json
import os

import pytest

from staff_bot_v2 import download_links, inbound, outbound, person_numbers
from staff_bot_v2.storage import LocalDiskStorage
from staff_bot_v2.tests._factories import make_salesperson, make_tenant
from staff_bot_v2.webhook import create_app

DSN = os.environ.get("STAFF_BOT_DEV_DATABASE_URL")
SECRET = "meta-app-secret-of-the-tests"
VERIFY = "meta-verify-token"
PHONE_ID = "1459703690548897"
BASE = "https://bot.example.test"
META = {"app_secret": SECRET, "verify_token": VERIFY, "phone_number_id": PHONE_ID}
_numbers = itertools.count(1)
_ids = itertools.count(1)


@pytest.fixture(scope="module")
def conn():
    if not DSN:
        pytest.skip("STAFF_BOT_DEV_DATABASE_URL not configured")
    from staff_bot_v2.dev import prepare_test_database
    return prepare_test_database(DSN)


@pytest.fixture(autouse=True)
def link_secret(monkeypatch):
    monkeypatch.setenv(download_links.SECRET_ENV, "s" * 32)


class Site:
    def __init__(self, conn, tmp_path, *, twilio=True):
        self.conn = conn
        self.storage = LocalDiskStorage(tmp_path / "bucket")
        self.app = create_app(get_conn=lambda: conn, storage=self.storage, auth_token="twilio-token" if twilio else "", public_base_url=BASE if twilio else "", meta_whatsapp=META)
        self.client = self.app.test_client()
        self.tenant = make_tenant(conn)
        self.sender = f"52155123{next(_numbers):05d}"   # what Meta gives as `from`: digits, here with the 1 a number written by Twilio would have
        self.person = make_salesperson(conn, self.tenant, whatsapp=self.sender)

    def notice(self, *messages, statuses=None, phone_id=PHONE_ID):
        value = {"messaging_product": "whatsapp", "metadata": {"display_phone_number": "15550783881", "phone_number_id": phone_id}}
        if messages:
            value["messages"] = list(messages)
        if statuses:
            value["statuses"] = statuses
        return {"object": "whatsapp_business_account", "entry": [{"id": "1", "changes": [{"value": value, "field": "messages"}]}]}

    def text(self, body="Hola", *, wamid=None, sender=None):
        return {"from": sender or self.sender, "id": wamid or f"wamid.{next(_ids)}", "timestamp": "1", "type": "text", "text": {"body": body}}

    def post(self, payload, *, sign=True, signature=None, raw=None):
        body = raw if raw is not None else json.dumps(payload).encode()
        headers = {"Content-Type": "application/json"}
        if sign:
            headers["X-Hub-Signature-256"] = signature or "sha256=" + hmac.new(SECRET.encode(), body, hashlib.sha256).hexdigest()
        return self.client.post("/webhook/meta", data=body, headers=headers)

    def inbox(self):
        with self.conn.cursor() as cur:
            cur.execute("SELECT sid, text, attachment, vendedor_id, source FROM inbox WHERE tenant_id = %s ORDER BY id", (self.tenant,))
            return cur.fetchall()


@pytest.fixture()
def site(conn, tmp_path):
    return Site(conn, tmp_path)


# --- the handshake ---

def test_the_handshake_answers_the_challenge_when_the_verify_token_matches(site):
    response = site.client.get("/webhook/meta", query_string={"hub.mode": "subscribe", "hub.verify_token": VERIFY, "hub.challenge": "1158201444"})
    assert response.status_code == 200 and response.data == b"1158201444" and response.mimetype == "text/plain"


@pytest.mark.parametrize("args,status", [
    ({"hub.mode": "subscribe", "hub.verify_token": "wrong", "hub.challenge": "1"}, 403),
    ({"hub.mode": "subscribe", "hub.challenge": "1"}, 403),
    ({"hub.mode": "unsubscribe", "hub.verify_token": VERIFY, "hub.challenge": "1"}, 403),
    ({"hub.mode": "subscribe", "hub.verify_token": VERIFY, "hub.challenge": "<script>alert(1)</script>"}, 400),
    ({"hub.mode": "subscribe", "hub.verify_token": VERIFY}, 400),
])
def test_the_handshake_refuses_a_wrong_token_a_wrong_mode_and_a_challenge_that_is_not_a_short_word(site, args, status):
    assert site.client.get("/webhook/meta", query_string=args).status_code == status


# --- the signature ---

def test_a_signed_text_is_stored_with_its_wamid_and_the_reply_number_is_remembered(site, conn):
    wamid = "wamid.HBgLtest1"
    response = site.post(site.notice(site.text("Hola", wamid=wamid)))
    assert response.status_code == 200
    assert site.inbox() == [(wamid, "Hola", None, site.person, "text")]
    with conn.cursor() as cur:
        assert person_numbers.reply_number(cur, site.tenant, site.person) == "+" + site.sender


@pytest.mark.parametrize("how", ["missing", "wrong", "another_secret", "body_changed", "no_prefix"])
def test_a_notice_without_a_valid_signature_is_refused_and_stores_nothing(site, how):
    payload = site.notice(site.text("Hola"))
    body = json.dumps(payload).encode()
    good = hmac.new(SECRET.encode(), body, hashlib.sha256).hexdigest()
    kwargs = {"missing": {"sign": False}, "wrong": {"signature": "sha256=" + "0" * 64}, "another_secret": {"signature": "sha256=" + hmac.new(b"other", body, hashlib.sha256).hexdigest()},
              "body_changed": {"signature": "sha256=" + good, "raw": body.replace(b"Hola", b"Cancela todo")}, "no_prefix": {"signature": good}}[how]
    assert site.post(payload, **kwargs).status_code == 403
    assert site.inbox() == []


# --- what is stored ---

def test_a_retry_of_the_same_wamid_is_stored_once(site):
    message = site.text("Hola", wamid="wamid.retry")
    assert site.post(site.notice(message)).status_code == 200 and site.post(site.notice(message)).status_code == 200
    assert len(site.inbox()) == 1


def test_a_tap_on_a_template_button_is_stored_as_a_button_with_no_text(site):
    tap = {"from": site.sender, "id": "wamid.tap1", "type": "button", "context": {"id": "wamid.T"}, "button": {"payload": "notice:41:done", "text": "Hecho"}}
    site.post(site.notice(tap))
    assert site.inbox() == [("wamid.tap1", "", {"button": {"id": "notice:41:done", "label": "Hecho"}}, site.person, "text")]


def test_a_document_is_stored_with_its_media_id_and_the_caption_as_text(site):
    doc = {"from": site.sender, "id": "wamid.doc1", "type": "document", "document": {"id": "622684793477189", "mime_type": "application/pdf", "filename": "cotizacion.pdf", "caption": "esta es"}}
    site.post(site.notice(doc))
    assert site.inbox() == [("wamid.doc1", "esta es", {"media_id": "622684793477189", "mime": "application/pdf", "name": "cotizacion.pdf"}, site.person, "text")]


def test_a_voice_note_is_stored_apart_for_the_worker_to_transcribe(site):
    voice = {"from": site.sender, "id": "wamid.voice1", "type": "audio", "audio": {"id": "1908647269898587", "mime_type": "audio/ogg; codecs=opus", "voice": True}}
    site.post(site.notice(voice))
    assert site.inbox() == [("wamid.voice1", "", {"media_id": "1908647269898587", "mime": "audio/ogg; codecs=opus", "name": "audio"}, site.person, "audio")]


def test_a_shared_contact_is_stored_as_a_vcard_the_runner_can_read_without_a_download(site):
    card = {"from": site.sender, "id": "wamid.card1", "type": "contacts", "contacts": [{"name": {"formatted_name": "Norma Pérez"}, "phones": [{"phone": "+52 55 1234 5678"}]}]}
    site.post(site.notice(card))
    (row,) = site.inbox()
    assert row[2]["mime"] == "text/vcard" and "FN:Norma Pérez" in row[2]["vcard"] and row[2]["name"] == "documento.vcard"


def test_a_number_nobody_matches_and_a_notice_for_another_number_store_nothing_and_still_answer_200(site):
    assert site.post(site.notice(site.text("Hola", sender="5215500000000"))).status_code == 200
    assert site.post(site.notice(site.text("Hola"), phone_id="999")).status_code == 200
    assert site.inbox() == []


def test_a_notice_that_is_not_json_or_has_nothing_to_read_is_answered_200(site):
    assert site.post(None, raw=b"not json at all").status_code == 200
    assert site.post({"object": "whatsapp_business_account", "entry": []}).status_code == 200
    assert site.post(site.notice({"from": site.sender, "id": "wamid.react", "type": "reaction", "reaction": {"emoji": "👍"}})).status_code == 200
    assert site.inbox() == []


def test_a_failure_to_store_is_a_500_so_meta_retries_and_the_retry_stores_everything_once(site, monkeypatch):
    first, second = site.text("uno", wamid="wamid.r1"), site.text("dos", wamid="wamid.r2")
    notice = site.notice(first, second)
    real = inbound.receive_message

    def hiccup(conn, tenant, person, sid, text, **kwargs):
        raise RuntimeError("the inbox hiccuped")

    monkeypatch.setattr(inbound, "receive_message", hiccup)
    assert site.post(notice).status_code == 500   # not swallowed: Meta retries for days
    site.conn.rollback()
    monkeypatch.setattr(inbound, "receive_message", real)
    assert site.post(notice).status_code == 200 and site.post(notice).status_code == 200
    assert [row[1] for row in site.inbox()] == ["uno", "dos"]   # stored once each, the second delivery was a no-op


def test_a_person_over_the_message_ceiling_is_dropped(site):
    for _ in range(inbound.MESSAGE_LIMIT):
        assert site.post(site.notice(site.text("hola"))).status_code == 200
    assert len(site.inbox()) == inbound.MESSAGE_LIMIT
    assert site.post(site.notice(site.text("uno de más"))).status_code == 200
    assert len(site.inbox()) == inbound.MESSAGE_LIMIT


# --- delivery reports ---

def a_sent_message(site, wamid):
    message_id = outbound.enqueue_message(site.conn, site.tenant, site.person, f"+{site.sender}", "text", {"text": "hola"}, idempotency_key=f"meta-status-{wamid}")["id"]
    outbound.mark_sent(site.conn, message_id, wamid)
    return message_id


def delivery_of(site, message_id):
    with site.conn.cursor() as cur:
        cur.execute("SELECT delivery_status, delivery_error FROM outbox WHERE id = %s", (message_id,))
        return cur.fetchone()


def test_a_delivery_report_is_recorded_by_wamid(site):
    message_id = a_sent_message(site, "wamid.out1")
    assert site.post(site.notice(statuses=[{"id": "wamid.out1", "status": "delivered", "recipient_id": site.sender}])).status_code == 200
    assert delivery_of(site, message_id) == ("delivered", None)
    site.post(site.notice(statuses=[{"id": "wamid.out1", "status": "sent"}]))   # an older report arriving later never replaces the advanced one
    assert delivery_of(site, message_id) == ("delivered", None)


def test_a_failed_report_records_the_code_and_raises_one_alert(site, monkeypatch):
    heard = []

    class Fake:
        def notify(self, kind, *, franchise, tenant_id=None, error=None, scope="", urgent=False):
            heard.append((kind, tenant_id, scope))

    from staff_bot_v2 import alerts
    monkeypatch.setattr(alerts, "_alerts", Fake())
    message_id = a_sent_message(site, "wamid.out2")
    failed = {"id": "wamid.out2", "status": "failed", "recipient_id": site.sender, "errors": [{"code": 131049, "title": "healthy ecosystem engagement"}]}
    assert site.post(site.notice(statuses=[failed])).status_code == 200 and site.post(site.notice(statuses=[failed])).status_code == 200
    assert delivery_of(site, message_id) == ("failed", 131049) and heard == [("undelivered", site.tenant, "código 131049")]


def test_a_report_without_a_valid_signature_records_nothing(site):
    message_id = a_sent_message(site, "wamid.out3")
    assert site.post(site.notice(statuses=[{"id": "wamid.out3", "status": "failed"}]), sign=False).status_code == 403
    assert delivery_of(site, message_id) == (None, None)


# --- the two providers in one app ---

def test_a_meta_only_app_has_no_twilio_door_and_needs_no_twilio_token(conn, tmp_path):
    only = Site(conn, tmp_path, twilio=False)
    assert only.client.post("/webhook/whatsapp", data={"MessageSid": "SM1", "From": f"whatsapp:+{only.sender}", "Body": "Hola"}).status_code == 404
    assert only.client.post("/webhook/whatsapp/status", data={"MessageSid": "SM1", "MessageStatus": "delivered"}).status_code == 404
    assert only.post(only.notice(only.text("Hola"))).status_code == 200 and len(only.inbox()) == 1


def test_an_app_with_neither_provider_refuses_to_exist_and_one_without_meta_has_no_meta_door(conn, tmp_path):
    storage = LocalDiskStorage(tmp_path)
    with pytest.raises(RuntimeError, match="TWILIO_AUTH_TOKEN"):
        create_app(get_conn=lambda: conn, storage=storage)
    with pytest.raises(RuntimeError, match="TWILIO_AUTH_TOKEN"):
        create_app(get_conn=lambda: conn, storage=storage, meta_whatsapp={"app_secret": SECRET, "verify_token": "", "phone_number_id": PHONE_ID})   # all three or none
    twilio_only = create_app(get_conn=lambda: conn, storage=storage, auth_token="t", public_base_url=BASE).test_client()
    assert twilio_only.get("/webhook/meta", query_string={"hub.mode": "subscribe", "hub.verify_token": VERIFY, "hub.challenge": "1"}).status_code == 404
    assert twilio_only.post("/webhook/meta", data=b"{}").status_code == 404


def test_both_doors_work_in_the_same_app_while_the_number_moves(site):
    from twilio.request_validator import RequestValidator
    fields = {"MessageSid": "SMboth", "From": f"whatsapp:+{site.sender}", "Body": "por Twilio"}
    signature = RequestValidator("twilio-token").compute_signature(f"{BASE}/webhook/whatsapp", fields)
    assert site.client.post("/webhook/whatsapp", data=fields, headers={"X-Twilio-Signature": signature}).status_code == 200
    assert site.post(site.notice(site.text("por Meta", wamid="wamid.both"))).status_code == 200
    assert [row[0] for row in site.inbox()] == ["SMboth", "wamid.both"]
