# -*- coding: utf-8 -*-
"""Tests for storage.py. The SAME behaviour tests run against the disk store and
against a bucket: `moto` is an in-process S3 server that speaks the real S3 HTTP
protocol, so boto3 talks to it exactly as it will talk to Railway's bucket.
It is an approximation, not Railway itself: `[NEEDS CLARIFICATION]` a check
against a real bucket when the service is deployed (encryption at rest, addressing)."""
import datetime

import pytest

from staff_bot_v2 import storage
from staff_bot_v2.storage import (
    LocalDiskStorage, ObjectNotFound, StorageError, make_bucket_storage, make_key, safe_name,
)

PORT = 59123
BINARY = b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n" + bytes(range(256)) * 4  # bytes that are not valid text


@pytest.fixture(scope="module")
def s3_server():
    from moto.server import ThreadedMotoServer
    server = ThreadedMotoServer(port=PORT, verbose=False)
    server.start()
    yield f"http://127.0.0.1:{PORT}"
    server.stop()


@pytest.fixture(params=["disk", "bucket"])
def store(request, tmp_path, s3_server):
    if request.param == "disk":
        return LocalDiskStorage(tmp_path / "files")
    bucket = f"test-{request.node.name}".lower().replace("[", "-").replace("]", "").replace("_", "-")[:60]
    s = make_bucket_storage(bucket=bucket, endpoint=s3_server, access_key_id="test", secret_access_key="test",
                            region="us-east-1", addressing="path")
    s._client.create_bucket(Bucket=bucket)
    return s


# --- behaviour shared by both stores ---

def test_binary_bytes_round_trip_exactly(store):
    key = make_key(7, "itinerario.pdf")
    store.put(7, key, BINARY, content_type="application/pdf")
    assert store.get(7, key) == BINARY


def test_exists_and_delete(store):
    key = make_key(7, "a.pdf")
    assert store.exists(7, key) is False
    store.put(7, key, b"x", content_type="application/pdf")
    assert store.exists(7, key) is True
    store.delete(7, key)
    assert store.exists(7, key) is False


def test_deleting_something_that_is_not_there_is_not_an_error(store):
    store.delete(7, make_key(7, "never-existed.pdf"))


def test_getting_a_missing_object_raises_object_not_found(store):
    with pytest.raises(ObjectNotFound):
        store.get(7, make_key(7, "missing.pdf"))


def test_another_tenants_key_is_refused_on_every_operation(store):
    theirs = make_key(8, "secret.pdf")
    store.put(8, theirs, b"their file", content_type="application/pdf")
    for operation in (lambda: store.get(7, theirs), lambda: store.exists(7, theirs),
                      lambda: store.delete(7, theirs),
                      lambda: store.put(7, theirs, b"overwrite", content_type="application/pdf")):
        with pytest.raises(StorageError, match="another tenant"):
            operation()
    assert store.get(8, theirs) == b"their file"  # untouched


@pytest.mark.parametrize("bad", [
    "../../etc/passwd", "/absolute/path", "7/2026-09/../../8/2026-09/abcdef123456-x.pdf",
    "7/2026-09/abcdef123456-a/b.pdf", "7/2026-09/notahexvalue-x.pdf", "7/2026-9/abcdef123456-x.pdf",
    "", "7", "7/2026-09/abcdef123456-", "7\\2026-09\\abcdef123456-x.pdf",
])
def test_a_key_not_in_the_expected_shape_is_refused(store, bad):
    with pytest.raises(StorageError, match="malformed"):
        store.get(7, bad)


def test_a_key_is_stored_under_its_own_name_and_two_puts_do_not_collide(store):
    a, b = make_key(7, "same.pdf"), make_key(7, "same.pdf")
    assert a != b
    store.put(7, a, b"first", content_type="application/pdf")
    store.put(7, b, b"second", content_type="application/pdf")
    assert (store.get(7, a), store.get(7, b)) == (b"first", b"second")


# --- bucket specifics ---

def test_the_bucket_keeps_the_content_type(s3_server):
    bucket = "content-type-check"
    s = make_bucket_storage(bucket=bucket, endpoint=s3_server, access_key_id="test", secret_access_key="test",
                            region="us-east-1", addressing="path")
    s._client.create_bucket(Bucket=bucket)
    key = make_key(7, "a.pdf")
    s.put(7, key, b"x", content_type="application/pdf")
    assert s._client.head_object(Bucket=bucket, Key=key)["ContentType"] == "application/pdf"


def test_virtual_hosted_addressing_is_the_default_and_path_style_can_be_chosen():
    virtual = make_bucket_storage(bucket="b", endpoint="https://t3.storageapi.dev", access_key_id="k",
                                  secret_access_key="s", region="auto")
    path = make_bucket_storage(bucket="b", endpoint="https://t3.storageapi.dev", access_key_id="k",
                               secret_access_key="s", region="auto", addressing="path")
    assert virtual._client.meta.config.s3["addressing_style"] == "virtual"
    assert path._client.meta.config.s3["addressing_style"] == "path"
    with pytest.raises(StorageError):
        make_bucket_storage(bucket="b", endpoint="https://x", access_key_id="k", secret_access_key="s",
                            region="auto", addressing="nonsense")


def test_from_env_refuses_to_start_half_configured(monkeypatch):
    for name in ("BUCKET", "ENDPOINT", "ACCESS_KEY_ID", "SECRET_ACCESS_KEY", "REGION"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("BUCKET", "only-this")
    with pytest.raises(StorageError, match="ENDPOINT"):
        storage.from_env()


def test_from_env_builds_a_bucket_store_from_railways_variable_names(monkeypatch):
    for name, value in {"BUCKET": "b", "ENDPOINT": "https://t3.storageapi.dev", "ACCESS_KEY_ID": "k",
                        "SECRET_ACCESS_KEY": "s", "REGION": "auto"}.items():
        monkeypatch.setenv(name, value)
    built = storage.from_env()
    assert built._bucket == "b" and built._client.meta.endpoint_url == "https://t3.storageapi.dev"


# --- key and name helpers ---

def test_make_key_has_the_fixed_shape_and_the_tenant_and_month():
    key = make_key(42, "Itinerario Japón (final).pdf", today=datetime.date(2026, 9, 28))
    assert storage.KEY_PATTERN.match(key)
    assert key.startswith("42/2026-09/") and key.endswith("-Itinerario_Japon_final_.pdf")


@pytest.mark.parametrize("raw, expected", [
    ("Itinerario Japón.pdf", "Itinerario_Japon.pdf"),
    ("../../etc/passwd", "etc_passwd"),
    ("a b\\c/d.pdf", "a_b_c_d.pdf"),
    ("", "file"), (None, "file"), ("....", "file"), ("日本語.pdf", "pdf"),
])
def test_safe_name(raw, expected):
    assert safe_name(raw) == expected


def test_safe_name_is_never_longer_than_80_characters():
    assert len(safe_name("a" * 500 + ".pdf")) == 80
    assert storage.KEY_PATTERN.match(make_key(1, "a" * 500 + ".pdf"))
