# -*- coding: utf-8 -*-
"""The temporary probe of Meta's WhatsApp Cloud API (`meta_probe.py`): verification, the signature, that only metadata is kept and that it does not exist unless configured. Flask's test client, no database, no
network: the download is a fake."""
import hashlib
import hmac
import json

import pytest
from flask import Flask

from staff_bot_v2 import meta_probe
from staff_bot_v2.tests.test_webhook import link_secret  # noqa: F401  (sets the download-link secret `create_app` requires)

VERIFY, SECRET, TOKEN = "verify-me", "app-secret", "access-token"
ZIP_BYTES = b"PK\x03\x04" + b"rest of the archive"


def fake_get(url, token, *, limit):
    assert token == TOKEN
    if url.endswith("/MEDIA1"):
        return json.dumps({"url": "https://lookaside.example/zip", "mime_type": "application/zip", "file_size": len(ZIP_BYTES), "sha256": hashlib.sha256(ZIP_BYTES).hexdigest()}).encode()
    if url == "https://lookaside.example/zip":
        return ZIP_BYTES
    raise OSError("not found")


def app_with(**kw):
    app = Flask(__name__)
    meta_probe.register(app, verify_token=VERIFY, app_secret=SECRET, access_token=kw.get("access_token", TOKEN), get=fake_get)
    return app.test_client()


def post(client, payload, *, secret=SECRET):
    body = json.dumps(payload).encode()
    signature = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return client.post("/meta-probe", data=body, headers={"X-Hub-Signature-256": signature, "Content-Type": "application/json"})


def message(kind, **fields):
    return {"entry": [{"changes": [{"value": {"messages": [{"type": kind, "from": "5215500000000", **fields}]}}]}]}


def results(client):
    return client.get("/meta-probe/results", headers={"X-Probe-Token": VERIFY}).get_json()["records"]


def test_meta_verifies_the_webhook_with_the_verify_token_and_nobody_else_does():
    client = app_with()
    ok = client.get("/meta-probe?hub.mode=subscribe&hub.verify_token=verify-me&hub.challenge=12345")
    assert ok.status_code == 200 and ok.get_data(as_text=True) == "12345"
    assert client.get("/meta-probe?hub.mode=subscribe&hub.verify_token=wrong&hub.challenge=1").status_code == 403
    assert client.get("/meta-probe").status_code == 403


def test_a_notification_with_no_or_a_wrong_signature_is_refused_and_records_nothing():
    client = app_with()
    assert client.post("/meta-probe", data=b"{}", headers={"Content-Type": "application/json"}).status_code == 403
    assert post(client, message("text"), secret="another-secret").status_code == 403
    assert results(client) == []


def test_a_zip_is_recorded_with_its_type_name_and_first_bytes_and_never_its_content(app=None):
    client = app_with()
    assert post(client, message("document", document={"id": "MEDIA1", "mime_type": "application/zip", "filename": "WhatsApp Chat - Norma.zip"})).status_code == 200
    [record] = results(client)
    assert (record["type"], record["mime_type"], record["filename"]) == ("document", "application/zip", "WhatsApp Chat - Norma.zip")
    assert record["download"] == {"declared_mime": "application/zip", "declared_size": len(ZIP_BYTES), "downloaded_size": len(ZIP_BYTES), "first_bytes": "504b0304", "looks_like_zip": True,
                                  "sha256_matches": True}
    assert "rest of the archive" not in json.dumps(record)                                                # the bytes are never kept


def test_an_unsupported_message_shows_the_errors_meta_attaches_and_a_text_keeps_no_text():
    client = app_with()
    post(client, message("unsupported", errors=[{"code": 131051, "title": "Unsupported message type"}]))
    post(client, message("text", text={"body": "a client's private message"}))
    unsupported, text = results(client)
    assert unsupported["type"] == "unsupported" and unsupported["errors"][0]["code"] == 131051
    assert text["type"] == "text" and "private message" not in json.dumps(text)


def test_a_failed_download_is_reported_not_hidden_and_without_a_token_nothing_is_downloaded():
    post(client := app_with(), message("document", document={"id": "GONE", "mime_type": "text/plain", "filename": "_chat.txt"}))
    assert "OSError" in results(client)[0]["download_error"]
    post(client := app_with(access_token=""), message("document", document={"id": "MEDIA1", "mime_type": "application/zip", "filename": "x.zip"}))
    assert "download" not in results(client)[0] and "download_error" not in results(client)[0]


def test_the_results_need_the_token_in_the_header_and_answer_404_otherwise():
    client = app_with()
    assert client.get("/meta-probe/results").status_code == 404 and client.get("/meta-probe/results?token=verify-me").status_code == 404


def test_only_twenty_records_are_kept():
    client = app_with()
    for _ in range(25):
        post(client, message("text"))
    assert len(results(client)) == 20


@pytest.mark.parametrize("config", [None, {}, {"verify_token": "x", "app_secret": ""}, {"verify_token": "", "app_secret": "y"}])
def test_the_routes_do_not_exist_unless_both_the_verify_token_and_the_app_secret_are_set(config, link_secret):   # `create_app` needs the download-link secret: the fixture sets it, the test no longer depends on whoever runs it
    from staff_bot_v2.webhook import create_app
    app = create_app(get_conn=lambda: None, storage=None, auth_token="t", public_base_url="https://bot.example.test", meta_probe=config)
    client = app.test_client()
    assert client.get("/meta-probe").status_code == 404 and client.post("/meta-probe", data=b"{}").status_code == 404
