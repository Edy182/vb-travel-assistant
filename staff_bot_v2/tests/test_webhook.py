# -*- coding: utf-8 -*-
"""Tests for webhook.py and twilio_media.py: the web side of the bot, through Flask's test client against a real
Postgres and a disk store. Requests are SIGNED the way Twilio signs them (`RequestValidator.compute_signature`),
so the signature check is exercised for real, not bypassed."""
import itertools
import os

import pytest
from twilio.request_validator import RequestValidator

from staff_bot_v2 import download_links, inbound
from staff_bot_v2.storage import LocalDiskStorage
from staff_bot_v2.tests._factories import make_document, make_operation, make_salesperson, make_tenant
from staff_bot_v2.tests.test_turn import PDF
from staff_bot_v2.webhook import attachment_name, create_app, digits, find_salesperson

DSN = os.environ.get("STAFF_BOT_DEV_DATABASE_URL")
TOKEN = "twilio-test-auth-token"
BASE = "https://bot.example.test"
_numbers = itertools.count(1)
_sids = itertools.count(1)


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
    def __init__(self, conn, tmp_path):
        self.conn = conn
        self.storage = LocalDiskStorage(tmp_path / "bucket")
        self.app = create_app(get_conn=lambda: conn, storage=self.storage, auth_token=TOKEN, public_base_url=BASE)
        self.client = self.app.test_client()
        self.tenant = make_tenant(conn)
        self.number = f"521551234{next(_numbers):04d}"  # 12 digits, Mexican mobile with the 1
        self.person = make_salesperson(conn, self.tenant, whatsapp=self.number)

    def post(self, fields=None, *, sign=True, signature=None, **extra):
        fields = {"MessageSid": f"SM{next(_sids)}", "From": f"whatsapp:+{self.number}", **(fields or {}), **extra}
        headers = {}
        if sign:
            headers["X-Twilio-Signature"] = signature or RequestValidator(TOKEN).compute_signature(
                f"{BASE}/webhook/whatsapp", fields)
        return self.client.post("/webhook/whatsapp", data=fields, headers=headers)

    def inbox(self):
        with self.conn.cursor() as cur:
            cur.execute("SELECT sid, text, attachment, vendedor_id FROM inbox WHERE tenant_id = %s ORDER BY id",
                        (self.tenant,))
            return cur.fetchall()

    def outbox(self):
        with self.conn.cursor() as cur:
            cur.execute("SELECT type, body FROM outbox WHERE tenant_id = %s ORDER BY id", (self.tenant,))
            return cur.fetchall()


@pytest.fixture()
def site(conn, tmp_path):
    return Site(conn, tmp_path)


# --- the signature ---

def test_a_signed_message_is_stored_and_answered_with_an_empty_twiml(site):
    response = site.post({"Body": "Hola"}, MessageSid="SMok")
    assert response.status_code == 200 and response.mimetype == "text/xml" and b"<Response" in response.data
    assert site.inbox() == [("SMok", "Hola", None, site.person)]


@pytest.mark.parametrize("how", ["missing", "wrong", "signed_with_another_token", "signed_for_another_url"])
def test_a_request_without_a_valid_signature_is_refused_and_stores_nothing(site, how):
    fields = {"MessageSid": "SMbad", "From": f"whatsapp:+{site.number}", "Body": "Hola"}
    kwargs = {"missing": {"sign": False}, "wrong": {"signature": "AAAA"}}.get(how, {})
    if how == "signed_with_another_token":
        kwargs["signature"] = RequestValidator("another-token").compute_signature(f"{BASE}/webhook/whatsapp", fields)
    if how == "signed_for_another_url":
        kwargs["signature"] = RequestValidator(TOKEN).compute_signature("https://evil.example/webhook/whatsapp", fields)
    assert site.post({"MessageSid": "SMbad", "Body": "Hola"}, **kwargs).status_code == 403
    assert site.inbox() == []


def test_a_signed_request_whose_body_was_changed_afterwards_is_refused(site):
    fields = {"MessageSid": "SMt", "From": f"whatsapp:+{site.number}", "Body": "Hola"}
    signature = RequestValidator(TOKEN).compute_signature(f"{BASE}/webhook/whatsapp", fields)
    assert site.post({"MessageSid": "SMt", "Body": "Hola, cancela todo"}, signature=signature).status_code == 403


def test_the_app_refuses_to_exist_without_the_token_or_an_https_address_or_the_link_secret(conn, tmp_path, monkeypatch):
    storage = LocalDiskStorage(tmp_path)
    with pytest.raises(RuntimeError, match="TWILIO_AUTH_TOKEN"):
        create_app(get_conn=lambda: conn, storage=storage, auth_token="", public_base_url=BASE)
    with pytest.raises(RuntimeError, match="https"):
        create_app(get_conn=lambda: conn, storage=storage, auth_token=TOKEN, public_base_url="http://bot.test")
    monkeypatch.delenv(download_links.SECRET_ENV)
    with pytest.raises(download_links.MissingSecretError):
        create_app(get_conn=lambda: conn, storage=storage, auth_token=TOKEN, public_base_url=BASE)


# --- who is writing ---

def test_a_retry_from_twilio_with_the_same_sid_stores_one_message(site):
    for _ in range(2):
        assert site.post({"Body": "Hola"}, MessageSid="SMretry").status_code == 200
    assert len(site.inbox()) == 1


def test_an_unhandled_error_is_a_500_for_the_person_and_an_alert_without_the_request_for_the_administrator(site, monkeypatch):
    """Document 43: the route, the class and the place go to the administrator; never what was in the request. An HTTP error such as a 404 is an answer, not a failure."""
    from staff_bot_v2 import alerts, inbound
    sent = []
    alerts.configure(alerts.Alerts(type("Sender", (), {"send": lambda self, text: sent.append(text)})()))
    try:
        monkeypatch.setattr(inbound, "receive_message", lambda *a, **k: (_ for _ in ()).throw(ValueError("Julián Rivas pagó 48,000")))
        assert site.post({"Body": "hola"}).status_code == 500
        [text] = sent
        assert "POST /webhook/whatsapp" in text and "ValueError" in text and "Julián" not in text and "48,000" not in text
        sent.clear()
        assert site.client.get("/ruta-que-no-existe").status_code == 404
        assert sent == []
    finally:
        alerts.configure(None)


def test_a_number_that_is_nobody_is_ignored_and_stores_nothing(site):
    assert site.post({"Body": "Hola"}, From="whatsapp:+5215599990000").status_code == 200
    assert site.inbox() == []


def test_the_same_number_in_two_franchises_is_ignored_never_guessed(conn, site):
    other = make_tenant(conn)
    make_salesperson(conn, other, whatsapp=site.number)
    assert site.post({"Body": "Hola"}).status_code == 200
    assert site.inbox() == [] and find_salesperson(conn, site.number) is None


@pytest.mark.parametrize("foreign", ["whatsapp:+15598760001", "+445598760001", "whatsapp:+525598760001999"])
def test_a_number_of_another_country_with_the_same_last_ten_digits_is_not_that_person(conn, foreign):
    """Identity is the whole number: a US or UK number whose last ten digits are a Mexican salesperson's must not be taken for them (document 42)."""
    tenant = make_tenant(conn)
    person = make_salesperson(conn, tenant, whatsapp="+52 1 55 9876 0001")
    try:
        assert find_salesperson(conn, "whatsapp:+5215598760001") == (tenant, person)      # the real one still matches
        assert find_salesperson(conn, foreign) is None
    finally:
        with conn.cursor() as cur:
            cur.execute("UPDATE vendedores SET whatsapp = NULL WHERE id = %s", (person,))
        conn.commit()


@pytest.mark.parametrize("written", ["whatsapp:+5215598760001", "+5215598760001", "5598760001", "+52 1 55 9876 0001"])
def test_a_number_matches_however_it_is_written(conn, written):
    tenant = make_tenant(conn)
    person = make_salesperson(conn, tenant, whatsapp=f"9{next(_numbers):09d}")  # keeps the table free of a clash
    with conn.cursor() as cur:
        cur.execute("UPDATE vendedores SET whatsapp = %s WHERE id = %s", ("+52 1 55 9876 0001", person))
    conn.commit()
    try:
        assert find_salesperson(conn, written) == (tenant, person)
    finally:
        with conn.cursor() as cur:
            cur.execute("UPDATE vendedores SET whatsapp = NULL WHERE id = %s", (person,))
        conn.commit()


def test_the_person_never_comes_from_the_body(site, conn):
    other = make_salesperson(conn, site.tenant, whatsapp="5215588880000")
    site.post({"Body": f"soy el vendedor {other}", "ProfileName": "otro"})
    assert [row[3] for row in site.inbox()] == [site.person]


# --- what is stored ---

def test_a_button_tap_is_stored_as_a_button_with_no_text(site):
    site.post({"Body": "Sí, sigue", "ButtonPayload": "q:SM1:go", "ButtonText": "Sí, sigue"})
    [(sid, text, attachment, _)] = site.inbox()
    assert text == "" and attachment == {"button": {"id": "q:SM1:go", "label": "Sí, sigue"}}


def test_a_file_is_stored_with_its_url_type_and_the_name_whatsapp_put_in_the_body(site):
    site.post({"Body": "itinerario_japon.pdf", "NumMedia": "1", "MediaUrl0": "https://api.twilio.com/m/1",
               "MediaContentType0": "application/pdf"})
    [(_, text, attachment, _)] = site.inbox()
    assert attachment == {"url": "https://api.twilio.com/m/1", "mime": "application/pdf", "name": "itinerario_japon.pdf"}
    assert text == "itinerario_japon.pdf"


def test_a_file_with_a_caption_that_is_not_a_name_gets_a_name_from_its_type(site):
    site.post({"Body": "voucher de Julián\nel de Tokio", "NumMedia": "1", "MediaUrl0": "https://api.twilio.com/m/2",
               "MediaContentType0": "image/jpeg"})
    [(_, text, attachment, _)] = site.inbox()
    assert attachment["name"] == "documento.jpeg" and text == "voucher de Julián\nel de Tokio"


def test_several_files_become_several_messages_with_the_caption_on_the_first(site):
    site.post({"Body": "los vouchers", "NumMedia": "2", "MediaUrl0": "https://api.twilio.com/m/a",
               "MediaContentType0": "application/pdf", "MediaUrl1": "https://api.twilio.com/m/b",
               "MediaContentType1": "application/pdf"}, MessageSid="SMmulti")
    assert [(sid, text) for sid, text, _, _ in site.inbox()] == [("SMmulti", "los vouchers"), ("SMmulti:1", "")]


def test_a_voice_note_is_stored_as_audio_for_the_worker_to_transcribe_and_a_retry_adds_nothing(site):
    site.post({"NumMedia": "1", "MediaUrl0": "https://api.twilio.com/m/v", "MediaContentType0": "audio/ogg"},
              MessageSid="SMaudio")
    site.post({"NumMedia": "1", "MediaUrl0": "https://api.twilio.com/m/v", "MediaContentType0": "audio/ogg"},
              MessageSid="SMaudio")  # a retry
    [(sid, text, attachment, _)] = site.inbox()
    assert (sid, text) == ("SMaudio", "") and attachment == {"url": "https://api.twilio.com/m/v", "mime": "audio/ogg", "name": "audio"}
    with site.conn.cursor() as cur:
        cur.execute("SELECT source FROM inbox WHERE tenant_id = %s", (site.tenant,))
        assert cur.fetchall() == [("audio",)]
    assert site.outbox() == []          # the answer comes from the worker, after the transcription


def test_an_empty_message_stores_nothing(site):
    assert site.post({"Body": "  "}).status_code == 200 and site.inbox() == []


def test_the_upload_size_of_the_webhook_itself_is_capped(site):
    response = site.post({"Body": "x" * (1024 * 1024 + 10)})
    assert response.status_code in (403, 413) and site.inbox() == []


@pytest.mark.parametrize("body, mime, expected", [
    ("itinerario.pdf", "application/pdf", "itinerario.pdf"), ("mira esto", "application/pdf", "documento.pdf"),
    ("", "image/png", "documento.png"), ("a/b.pdf", "application/pdf", "documento.pdf"),
    ("x" * 200 + ".pdf", "application/pdf", "documento.pdf"), ("", "text/plain; charset=utf-8", "documento.plain"),
])
def test_the_file_name_comes_from_the_body_only_when_it_looks_like_one(body, mime, expected):
    assert attachment_name(body, mime) == expected


def test_digits():
    assert digits("whatsapp:+52 1 (55) 1234-0001") == "5215512340001"


# --- straight into the runner: the glue between the two processes ---

def test_a_webhook_message_is_claimed_and_answered_by_the_runner(site, tmp_path):
    from langgraph.checkpoint.memory import InMemorySaver

    from staff_bot_v2 import runner
    from staff_bot_v2.tests.test_turn import Script
    from staff_bot_v2.turn import make_turn_graph
    graph = make_turn_graph(lambda: site.conn, Script(), site.storage, base_url=BASE).compile(checkpointer=InMemorySaver())
    site.post({"Body": "Hola"})
    with site.conn.cursor() as cur:
        cur.execute("UPDATE pending_bursts SET expires_at = now() WHERE tenant_id = %s", (site.tenant,))
    site.conn.commit()
    batch = inbound.claim_batch(site.conn, site.tenant, site.person)
    assert runner.run_turn(site.conn, graph, site.tenant, site.person, batch, fetch=lambda a: b"") == "ok"
    assert "soy Voyage" in site.outbox()[-1][1]["body"]


# --- downloads ---

def _stored_document(site, doc_type="itinerary", name="itinerario japón.pdf", mime="application/pdf", content=PDF):
    op = make_operation(site.conn, site.tenant, "Julián Rivas", "Japón", salesperson_id=site.person)
    document_id = make_document(site.conn, site.tenant, op, doc_type, file_name=name)
    with site.conn.cursor() as cur:
        cur.execute("SELECT storage_key FROM documents WHERE id = %s", (document_id,))
        key = cur.fetchone()[0]
        cur.execute("UPDATE documents SET mime = %s WHERE id = %s", (mime, document_id))
    site.conn.commit()
    site.storage.put(site.tenant, key, content, content_type=mime)
    return document_id


def _link(site, document_id, seconds=600, tenant=None):
    return f"/d/{download_links.create_token(document_id, tenant or site.tenant, seconds)}"


def test_a_valid_link_serves_the_exact_bytes_inline_with_safe_headers(site):
    response = site.client.get(_link(site, _stored_document(site)))
    assert response.status_code == 200 and response.data == PDF and response.mimetype == "application/pdf"
    assert response.headers["Content-Disposition"].startswith("inline;")
    assert "itinerario%20jap%C3%B3n.pdf" in response.headers["Content-Disposition"]
    # RFC 6266: a plain `filename` fallback FIRST, then the UTF-8 `filename*`
    assert response.headers["Content-Disposition"] == (
        "inline; filename=\"itinerario_japon.pdf\"; filename*=UTF-8''itinerario%20jap%C3%B3n.pdf")
    assert response.headers["X-Content-Type-Options"] == "nosniff" and response.headers["Cache-Control"] == "private, no-store"


def test_a_text_or_zip_file_is_a_download_not_something_the_browser_renders(site):
    response = site.client.get(_link(site, _stored_document(site, "other", "chat.txt", "text/plain", b"hola")))
    assert response.headers["Content-Disposition"].startswith("attachment;")


def test_an_expired_link_is_410_a_forged_one_404_and_neither_says_whether_the_document_exists(site):
    document_id = _stored_document(site)
    expired = download_links.create_token(document_id, site.tenant, 60, now=1)
    assert site.client.get(f"/d/{expired}").status_code == 410
    assert site.client.get("/d/not-a-token").status_code == 404
    assert site.client.get(_link(site, 999999)).status_code == 404
    assert site.client.get(_link(site, document_id)[:-3] + "xxx").status_code == 404


def test_a_link_never_serves_a_document_of_another_franchise(conn, site, tmp_path):
    document_id = _stored_document(site)
    stranger = make_tenant(conn)
    assert site.client.get(_link(site, document_id, tenant=stranger)).status_code == 404


def test_a_link_to_a_web_link_document_or_a_pending_one_serves_nothing(site):
    op = make_operation(site.conn, site.tenant, "Marisol Ruiz", "Cancún", salesperson_id=site.person)
    web = make_document(site.conn, site.tenant, op, "quote", web_link="https://mayorista.example/x")
    pending = make_document(site.conn, site.tenant, None, "voucher", status="pending")
    assert site.client.get(_link(site, web)).status_code == 404
    assert site.client.get(_link(site, pending)).status_code == 404


def test_a_row_whose_file_is_missing_from_the_bucket_is_404_not_a_crash(site):
    op = make_operation(site.conn, site.tenant, "Fernando Zapata", "Punta Cana", salesperson_id=site.person)
    document_id = make_document(site.conn, site.tenant, op, "voucher")  # a row with a key and no object
    assert site.client.get(_link(site, document_id)).status_code == 404


def test_health_answers_when_the_database_does(site):
    assert site.client.get("/health").get_json() == {"status": "ok"}


# --- the Twilio media download ---

class FakeResponse:
    def __init__(self, status=200, chunks=(b"data",), headers=None):
        self.status_code, self._chunks, self.headers, self.closed = status, chunks, headers or {}, False

    def iter_content(self, chunk_size):
        yield from self._chunks

    def close(self):
        self.closed = True


class FakeSession:
    def __init__(self, *responses):
        self.responses, self.calls = list(responses), []

    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        return self.responses.pop(0)


def _fetcher(*responses):
    from staff_bot_v2.twilio_media import TwilioMediaFetcher
    session = FakeSession(*responses)
    return TwilioMediaFetcher("AC123", "secret", session=session), session


def test_the_media_download_sends_the_credentials_to_twilio_and_returns_the_bytes():
    fetch, session = _fetcher(FakeResponse(chunks=(b"%PDF", b"-1.4")))
    assert fetch({"url": "https://api.twilio.com/2010/Accounts/AC/Messages/MM/Media/ME"}) == b"%PDF-1.4"
    assert session.calls[0][1]["auth"] == ("AC123", "secret") and session.calls[0][1]["allow_redirects"] is False


def test_a_redirect_is_followed_but_the_credentials_go_only_to_twilios_own_hosts():
    fetch, session = _fetcher(FakeResponse(302, headers={"Location": "https://s3-external-1.amazonaws.com/bucket/file"}),
                              FakeResponse(chunks=(b"file",)))
    assert fetch({"url": "https://api.twilio.com/media/1"}) == b"file"
    assert session.calls[0][1]["auth"] is not None and session.calls[1][1]["auth"] is None


@pytest.mark.parametrize("url", ["http://api.twilio.com/m", "https://evil.example/m", "https://api.twilio.com.evil.example/m",
                                 "https://user:pw@api.twilio.com/m", "file:///etc/passwd", "", "https://169.254.169.254/latest"])
def test_a_url_that_is_not_twilios_is_refused_before_any_request(url):
    from staff_bot_v2.twilio_media import MediaDownloadError
    fetch, session = _fetcher()
    with pytest.raises(MediaDownloadError):
        fetch({"url": url})
    assert session.calls == []


def test_a_redirect_to_another_host_is_refused_and_the_credentials_never_left():
    from staff_bot_v2.twilio_media import MediaDownloadError
    fetch, session = _fetcher(FakeResponse(302, headers={"Location": "https://evil.example/steal"}))
    with pytest.raises(MediaDownloadError, match="evil.example"):
        fetch({"url": "https://api.twilio.com/media/1"})
    assert len(session.calls) == 1


def test_too_many_redirects_an_error_status_and_a_giant_file_are_all_bounded():
    from staff_bot_v2.documents import MAX_FILE_BYTES
    from staff_bot_v2.twilio_media import MAX_REDIRECTS, MediaDownloadError
    loop = [FakeResponse(302, headers={"Location": "https://api.twilio.com/again"}) for _ in range(MAX_REDIRECTS + 1)]
    with pytest.raises(MediaDownloadError, match="redirects"):
        _fetcher(*loop)[0]({"url": "https://api.twilio.com/media/1"})
    with pytest.raises(MediaDownloadError, match="404"):
        _fetcher(FakeResponse(404))[0]({"url": "https://api.twilio.com/media/1"})
    huge = FakeResponse(chunks=[b"x" * (1024 * 1024)] * 40)
    got = _fetcher(huge)[0]({"url": "https://api.twilio.com/media/1"})
    assert len(got) == MAX_FILE_BYTES + 1 and huge.closed


def test_a_request_signed_for_a_url_with_a_query_string_is_accepted(site):
    """Twilio signs the URL exactly as configured, query string included."""
    fields = {"MessageSid": "SMq", "From": f"whatsapp:+{site.number}", "Body": "Hola"}
    url = f"{BASE}/webhook/whatsapp?tenant=1&x=%C3%A1"
    signature = RequestValidator(TOKEN).compute_signature(url, fields)
    response = site.client.post("/webhook/whatsapp?tenant=1&x=%C3%A1", data=fields, headers={"X-Twilio-Signature": signature})
    assert response.status_code == 200 and len(site.inbox()) == 1


def test_a_pending_document_is_not_served_even_when_its_file_exists_in_the_bucket(site):
    pending = make_document(site.conn, site.tenant, None, "voucher", status="pending")
    with site.conn.cursor() as cur:
        cur.execute("SELECT storage_key FROM documents WHERE id = %s", (pending,))
        key = cur.fetchone()[0]
    site.storage.put(site.tenant, key, PDF, content_type="application/pdf")
    assert site.client.get(_link(site, pending)).status_code == 404


def test_a_deactivated_salesperson_writing_to_the_webhook_is_ignored(site):
    with site.conn.cursor() as cur:
        cur.execute("UPDATE vendedores SET activo = FALSE WHERE id = %s", (site.person,))
    site.conn.commit()
    assert site.post({"Body": "Hola"}).status_code == 200 and site.inbox() == []


# --- /debug/conversation: a read-only view for watching a test ---

DEBUG = "debug-token-for-tests"


@pytest.fixture()
def debug_site(conn, tmp_path):
    site = Site(conn, tmp_path)
    site.client = create_app(get_conn=lambda: conn, storage=site.storage, auth_token=TOKEN, public_base_url=BASE,
                             debug_token=DEBUG).test_client()
    return site


def _view(site, token=DEBUG, **params):
    headers = {"X-Debug-Token": token} if token is not None else {}
    return site.client.get("/debug/conversation", query_string={"number": site.number, **params}, headers=headers)


def test_the_debug_view_shows_what_came_in_and_what_went_out_in_order(debug_site):
    site = debug_site
    site.post({"Body": "Hola"})
    inbound.claim_batch(site.conn, site.tenant, site.person)
    from staff_bot_v2 import outbound
    outbound.enqueue_message(site.conn, site.tenant, site.person, "+5215500000000", "text",
                             {"type": "text", "body": "Hola, soy Voyage"}, idempotency_key="dbg1")
    messages = _view(site).get_json()["messages"]
    assert [(m["direction"], m["kind"]) for m in messages] == [("in", "text"), ("out", "text")]
    assert messages[0]["content"]["text"] == "Hola" and messages[1]["content"]["body"] == "Hola, soy Voyage"
    assert messages[1]["status"] == "pending"


def test_the_limit_keeps_the_most_recent_and_is_capped(debug_site):
    site = debug_site
    for i in range(5):
        site.post({"Body": f"mensaje {i}"})
    assert [m["content"]["text"] for m in _view(site, limit="2").get_json()["messages"]] == ["mensaje 3", "mensaje 4"]
    assert len(_view(site, limit="100000").get_json()["messages"]) == 5


@pytest.mark.parametrize("token", [None, "", "wrong", DEBUG + "x", DEBUG[:-1]])
def test_without_the_right_token_it_answers_404_like_a_route_that_does_not_exist(debug_site, token):
    debug_site.post({"Body": "secreto"})
    response = _view(debug_site, token=token)
    assert response.status_code == 404 and b"secreto" not in response.data


def test_it_does_not_exist_at_all_when_no_token_is_configured(site):
    site.post({"Body": "Hola"})
    assert _view(site, token=DEBUG).status_code == 404 and _view(site, token="").status_code == 404


def test_the_token_in_the_url_is_not_accepted(debug_site):
    response = debug_site.client.get("/debug/conversation", query_string={"number": debug_site.number, "token": DEBUG})
    assert response.status_code == 404


def test_it_never_shows_another_franchises_messages_or_an_unknown_number(conn, debug_site, tmp_path):
    site = debug_site
    other = Site(conn, tmp_path / "other")
    other.post({"Body": "de la otra franquicia"})
    assert [m["content"]["text"] for m in _view(site).get_json()["messages"]] == []
    assert _view(site, number="5215500009999").status_code == 404
    assert site.client.get("/debug/conversation", headers={"X-Debug-Token": DEBUG}).status_code == 404  # no number


def test_it_never_shows_a_colleagues_messages_of_the_same_franchise(conn, debug_site):
    from staff_bot_v2 import outbound
    site = debug_site
    colleague = make_salesperson(conn, site.tenant, whatsapp="5215577770000")
    inbound.receive_message(conn, site.tenant, colleague, "SMcol", "mensaje del colega", window_seconds=0)
    outbound.enqueue_message(conn, site.tenant, colleague, "+5215577770000", "text",
                             {"type": "text", "body": "respuesta al colega"}, idempotency_key="col1")
    site.post({"Body": "mi mensaje"})
    seen = [m["content"] for m in _view(site).get_json()["messages"]]
    assert seen == [{"text": "mi mensaje", "attachment": None}]


# --- the file's name at the end of the address (what WhatsApp shows) ---

def test_the_address_can_end_with_the_files_name_and_serves_the_same_file(site):
    document_id = _stored_document(site)
    token = download_links.create_token(document_id, site.tenant, 600)
    plain = site.client.get(f"/d/{token}")
    named = site.client.get(f"/d/{token}/itinerario_japon.pdf")
    assert named.status_code == 200 and named.data == plain.data == PDF


def test_the_name_in_the_address_never_changes_what_is_served_or_skips_the_token_check(site):
    document_id = _stored_document(site)
    token = download_links.create_token(document_id, site.tenant, 600)
    assert site.client.get(f"/d/{token}/cualquier_cosa.exe").data == PDF  # cosmetic only
    assert site.client.get("/d/not-a-token/itinerario.pdf").status_code == 404
    expired = download_links.create_token(document_id, site.tenant, 60, now=1)
    assert site.client.get(f"/d/{expired}/itinerario.pdf").status_code == 410


def test_the_built_address_ends_with_a_safe_name_and_the_old_form_still_works():
    url = download_links.download_url("TOKEN", "https://x.test/", "Itinerario Japón 2026.pdf")
    assert url == "https://x.test/d/TOKEN/Itinerario_Japon_2026.pdf"
    assert download_links.download_url("TOKEN", "https://x.test") == "https://x.test/d/TOKEN"
    assert download_links.download_url("TOKEN", "https://x.test", "../../etc/passwd").endswith("/etc_passwd") or \
        "/../" not in download_links.download_url("TOKEN", "https://x.test", "../../etc/passwd")


# --- Twilio's report on a message WE sent (document 27, addendum of 2026-10-21) ---

def post_status(site, fields, *, sign=True, signature=None):
    headers = {}
    if sign:
        headers["X-Twilio-Signature"] = signature or RequestValidator(TOKEN).compute_signature(f"{BASE}/webhook/whatsapp/status", fields)
    return site.client.post("/webhook/whatsapp/status", data=fields, headers=headers)


def a_sent_message(site, sid):
    from staff_bot_v2 import outbound
    message_id = outbound.enqueue_message(site.conn, site.tenant, site.person, f"+{site.number}", "text", {"text": "hola"}, idempotency_key=f"status-{sid}")["id"]
    outbound.mark_sent(site.conn, message_id, sid)
    return message_id


def delivery_of(site, message_id):
    with site.conn.cursor() as cur:
        cur.execute("SELECT delivery_status, delivery_error FROM outbox WHERE id = %s", (message_id,))
        return cur.fetchone()


def test_a_signed_delivery_report_is_recorded_and_answered_with_no_content(site):
    message_id = a_sent_message(site, "SMstat1")
    response = post_status(site, {"MessageSid": "SMstat1", "MessageStatus": "delivered"})
    assert response.status_code == 204 and delivery_of(site, message_id) == ("delivered", None)


def test_a_report_without_a_valid_signature_is_refused_and_records_nothing(site):
    message_id = a_sent_message(site, "SMstat2")
    assert post_status(site, {"MessageSid": "SMstat2", "MessageStatus": "failed"}, sign=False).status_code == 403
    assert post_status(site, {"MessageSid": "SMstat2", "MessageStatus": "failed"}, signature="AAAA").status_code == 403
    assert delivery_of(site, message_id) == (None, None)


def test_a_message_that_did_not_arrive_raises_one_alert_with_its_code(site, monkeypatch):
    heard = []

    class Fake:
        def notify(self, kind, *, franchise, tenant_id=None, error=None, scope="", urgent=False):
            heard.append((kind, tenant_id, scope))

    from staff_bot_v2 import alerts
    monkeypatch.setattr(alerts, "_alerts", Fake())
    message_id = a_sent_message(site, "SMstat3")
    fields = {"MessageSid": "SMstat3", "MessageStatus": "undelivered", "ErrorCode": "63016"}
    assert post_status(site, fields).status_code == 204 and post_status(site, fields).status_code == 204
    assert delivery_of(site, message_id) == ("undelivered", 63016) and heard == [("undelivered", site.tenant, "código 63016")]


def test_a_report_of_a_message_we_do_not_know_is_answered_and_ignored(site):
    assert post_status(site, {"MessageSid": "SMnobody", "MessageStatus": "delivered"}).status_code == 204


def test_a_person_over_the_message_ceiling_is_dropped_and_the_others_are_not(site, conn):
    """30 stored messages in 10 minutes is the ceiling (`inbound.MESSAGE_LIMIT`): the 31st is acknowledged to Twilio and stored nowhere; another person of the same franchise is not affected."""
    for _ in range(inbound.MESSAGE_LIMIT):
        assert site.post(Body="hola").status_code == 200
    assert len(site.inbox()) == inbound.MESSAGE_LIMIT
    assert site.post(Body="uno de más").status_code == 200
    assert len(site.inbox()) == inbound.MESSAGE_LIMIT
    other_number = f"521551234{next(_numbers):04d}"
    make_salesperson(conn, site.tenant, whatsapp=other_number)
    fields = {"MessageSid": f"SM{next(_sids)}", "From": f"whatsapp:+{other_number}", "Body": "hola"}
    signature = RequestValidator(TOKEN).compute_signature(f"{BASE}/webhook/whatsapp", fields)
    assert site.client.post("/webhook/whatsapp", data=fields, headers={"X-Twilio-Signature": signature}).status_code == 200
    assert len(site.inbox()) == inbound.MESSAGE_LIMIT + 1


def test_a_retry_of_a_stored_message_does_not_count_twice_toward_the_ceiling(site):
    sid = f"SM{next(_sids)}"
    site.post(MessageSid=sid, Body="hola")
    site.post(MessageSid=sid, Body="hola")
    assert len(site.inbox()) == 1
