# -*- coding: utf-8 -*-
"""Tests for download_links.py. Pure. The clock is injected (`now`) so expiry is
tested exactly, without waiting."""
import pytest

from staff_bot_v2 import download_links as dl
from staff_bot_v2.download_links import LinkError, MissingSecretError, create_token, read_token

SECRET = "a-test-secret-of-sufficient-length"
NOW = 1_800_000_000.0


def test_a_token_round_trips_to_its_document_and_tenant():
    token = create_token(42, 7, 600, secret=SECRET, now=NOW)
    target = read_token(token, secret=SECRET, now=NOW + 10)
    assert (target.document_id, target.tenant_id) == (42, 7)


def test_the_link_works_until_its_expiry_and_not_a_second_after():
    token = create_token(1, 1, 600, secret=SECRET, now=NOW)
    assert read_token(token, secret=SECRET, now=NOW + 600).document_id == 1
    with pytest.raises(LinkError, match="expired"):
        read_token(token, secret=SECRET, now=NOW + 601)


def test_each_link_carries_its_own_lifetime():
    short = create_token(1, 1, 600, secret=SECRET, now=NOW)
    long = create_token(1, 1, 24 * 3600, secret=SECRET, now=NOW)
    later = NOW + 3600
    with pytest.raises(LinkError):
        read_token(short, secret=SECRET, now=later)
    assert read_token(long, secret=SECRET, now=later).document_id == 1


def test_a_tampered_token_is_rejected():
    token = create_token(42, 7, 600, secret=SECRET, now=NOW)
    for bad in (token[:-2] + ("aa" if token[-2:] != "aa" else "bb"), "x" + token, token + "x", "", "not-a-token"):
        with pytest.raises(LinkError, match="not valid"):
            read_token(bad, secret=SECRET, now=NOW)


def test_the_document_number_cannot_be_swapped_for_the_neighbours():
    # Signing the payload is the whole point: a valid token for document 42 can't
    # be turned into one for 43 without the secret.
    import base64, json
    token = create_token(42, 7, 600, secret=SECRET, now=NOW)
    body, signature = token.rsplit(".", 1)
    payload_b64 = body.split(".")[0]
    padded = payload_b64 + "=" * (-len(payload_b64) % 4)
    payload = json.loads(base64.urlsafe_b64decode(padded))
    payload["d"] = 43
    forged_body = base64.urlsafe_b64encode(json.dumps(payload).encode()).decode().rstrip("=")
    with pytest.raises(LinkError):
        read_token(f"{forged_body}.{signature}", secret=SECRET, now=NOW)


def test_a_token_made_with_another_secret_is_rejected():
    token = create_token(1, 1, 600, secret=SECRET, now=NOW)
    with pytest.raises(LinkError):
        read_token(token, secret="a-different-secret-of-enough-length", now=NOW)


def test_the_lifetime_must_be_positive():
    for bad in (0, -1):
        with pytest.raises(ValueError):
            create_token(1, 1, bad, secret=SECRET, now=NOW)


def test_there_is_no_fallback_secret(monkeypatch):
    # The old bot falls back to a value written in the repository; this one must
    # refuse to sign or read anything without a configured secret.
    monkeypatch.delenv(dl.SECRET_ENV, raising=False)
    with pytest.raises(MissingSecretError):
        create_token(1, 1, 600, now=NOW)
    with pytest.raises(MissingSecretError):
        read_token("anything", now=NOW)


def test_a_too_short_secret_is_refused(monkeypatch):
    monkeypatch.setenv(dl.SECRET_ENV, "short")
    with pytest.raises(MissingSecretError):
        create_token(1, 1, 600, now=NOW)


def test_the_secret_is_read_from_the_environment(monkeypatch):
    monkeypatch.setenv(dl.SECRET_ENV, SECRET)
    token = create_token(5, 9, 600, now=NOW)
    assert read_token(token, now=NOW).tenant_id == 9


def test_the_url_is_short_and_has_the_expected_shape():
    token = create_token(123456, 12, 24 * 3600, secret=SECRET, now=NOW)
    url = dl.download_url(token, "https://bot.example.test/")
    assert url == f"https://bot.example.test/d/{token}"
    assert len(url) < 200  # Twilio recommends short, stable media URLs
