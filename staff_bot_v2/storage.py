# -*- coding: utf-8 -*-
"""Where the franchises' files live (document 09, "Storage and delivery").

Decided 2026-09-28: a private Railway Bucket (S3-compatible). This module is
the ONLY thing that touches it, on purpose small, so that moving to another
S3-compatible store is a change here and nothing else.

Two implementations of the same `Storage` interface:
- `BucketStorage`: any S3-compatible bucket through `boto3` (Railway's, in
  production).
- `LocalDiskStorage`: a folder, for tests and local development.
The same tests run against both, so they behave the same.

Safety, in layers:
- Keys are made ONLY by `make_key`, in one fixed shape:
  `<tenant_id>/<YYYY-MM>/<12 hex>-<safe file name>`. Any other shape is refused,
  so a key that came from somewhere unexpected can't carry `../` or an absolute path.
- Every operation takes the `tenant_id` and refuses a key that belongs to another
  franchise. A mix-up of ids elsewhere in the code still can't read a stranger's file.
- File names from WhatsApp can hold anything; `safe_name` keeps them readable but
  ASCII-only, with no spaces or separators.

`[NEEDS CLARIFICATION]` encryption at rest: not stated in Railway's documentation
(checked 2026-09-28), and it matters most for ID documents and passports. The
bucket is private and nothing here sets server-side encryption, because an
S3-compatible store may reject the request.

Configuration comes from the variables Railway gives a bucket: `BUCKET`,
`ENDPOINT`, `ACCESS_KEY_ID`, `SECRET_ACCESS_KEY` and `REGION` (docs.railway.com/storage-buckets).
Buckets there use virtual-hosted-style addresses; older ones may need path-style,
set with `BUCKET_ADDRESSING=path`.

Nothing in this file imports `langgraph` or `langchain`.
"""
from __future__ import annotations

import os
import re
import unicodedata
import uuid
from datetime import date
from pathlib import Path
from typing import Protocol

KEY_PATTERN = re.compile(r"^(\d+)/(\d{4}-\d{2})/([0-9a-f]{12})-([A-Za-z0-9._-]{1,80})$")


class StorageError(Exception):
    pass


class ObjectNotFound(StorageError):
    pass


class Storage(Protocol):
    def put(self, tenant_id: int, key: str, data: bytes, *, content_type: str) -> None: ...

    def get(self, tenant_id: int, key: str) -> bytes: ...

    def exists(self, tenant_id: int, key: str) -> bool: ...

    def delete(self, tenant_id: int, key: str) -> None:
        """Idempotent: deleting something that isn't there is not an error."""
        ...


def safe_name(name: str | None) -> str:
    """Readable but harmless: no accents, spaces, separators or anything that
    could climb out of a folder. Never empty, at most 80 characters."""
    plain = unicodedata.normalize("NFKD", name or "").encode("ascii", "ignore").decode("ascii")
    plain = re.sub(r"[^A-Za-z0-9._-]+", "_", plain).strip("._-")
    return (plain or "file")[:80]


def make_key(tenant_id: int, file_name: str | None, *, today: date | None = None) -> str:
    day = today or date.today()
    return f"{tenant_id}/{day:%Y-%m}/{uuid.uuid4().hex[:12]}-{safe_name(file_name)}"


def _check_key(tenant_id: int, key: str) -> None:
    """Refuses any key that isn't in the shape `make_key` produces, or that
    belongs to another franchise."""
    match = KEY_PATTERN.match(key or "")
    if not match:
        raise StorageError("malformed storage key")
    if int(match.group(1)) != tenant_id:
        raise StorageError("that key belongs to another tenant")


class LocalDiskStorage:
    """A folder on disk. For tests and local development."""

    def __init__(self, root: str | os.PathLike):
        self._root = Path(root).resolve()

    def _path(self, tenant_id: int, key: str) -> Path:
        _check_key(tenant_id, key)
        path = (self._root / key).resolve()
        if self._root not in path.parents:  # belt and braces on top of the key pattern
            raise StorageError("key escapes the storage folder")
        return path

    def put(self, tenant_id: int, key: str, data: bytes, *, content_type: str) -> None:
        path = self._path(tenant_id, key)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)

    def get(self, tenant_id: int, key: str) -> bytes:
        path = self._path(tenant_id, key)
        if not path.is_file():
            raise ObjectNotFound(key)
        return path.read_bytes()

    def exists(self, tenant_id: int, key: str) -> bool:
        return self._path(tenant_id, key).is_file()

    def delete(self, tenant_id: int, key: str) -> None:
        self._path(tenant_id, key).unlink(missing_ok=True)


class BucketStorage:
    """Any S3-compatible bucket, through boto3."""

    def __init__(self, client, bucket: str):
        self._client = client
        self._bucket = bucket

    def put(self, tenant_id: int, key: str, data: bytes, *, content_type: str) -> None:
        _check_key(tenant_id, key)
        self._client.put_object(Bucket=self._bucket, Key=key, Body=data, ContentType=content_type)

    def get(self, tenant_id: int, key: str) -> bytes:
        _check_key(tenant_id, key)
        from botocore.exceptions import ClientError
        try:
            return self._client.get_object(Bucket=self._bucket, Key=key)["Body"].read()
        except ClientError as error:
            if error.response.get("Error", {}).get("Code") in ("NoSuchKey", "404"):
                raise ObjectNotFound(key) from None
            raise StorageError(str(error)) from error

    def exists(self, tenant_id: int, key: str) -> bool:
        _check_key(tenant_id, key)
        from botocore.exceptions import ClientError
        try:
            self._client.head_object(Bucket=self._bucket, Key=key)
            return True
        except ClientError as error:
            if error.response.get("Error", {}).get("Code") in ("NoSuchKey", "404", "NotFound"):
                return False
            raise StorageError(str(error)) from error

    def delete(self, tenant_id: int, key: str) -> None:
        _check_key(tenant_id, key)
        self._client.delete_object(Bucket=self._bucket, Key=key)  # S3 deletes are idempotent


def from_env() -> BucketStorage:
    """The bucket Railway gives the service. Refuses to start half-configured."""
    names = ("BUCKET", "ENDPOINT", "ACCESS_KEY_ID", "SECRET_ACCESS_KEY", "REGION")
    missing = [n for n in names if not os.environ.get(n)]
    if missing:
        raise StorageError("missing bucket variables: " + ", ".join(missing))
    return make_bucket_storage(
        bucket=os.environ["BUCKET"], endpoint=os.environ["ENDPOINT"],
        access_key_id=os.environ["ACCESS_KEY_ID"], secret_access_key=os.environ["SECRET_ACCESS_KEY"],
        region=os.environ["REGION"], addressing=os.environ.get("BUCKET_ADDRESSING", "virtual"),
    )


def make_bucket_storage(*, bucket: str, endpoint: str, access_key_id: str, secret_access_key: str,
                        region: str, addressing: str = "virtual") -> BucketStorage:
    if addressing not in ("virtual", "path"):
        raise StorageError("addressing must be 'virtual' or 'path'")
    import boto3
    from botocore.config import Config
    client = boto3.client(
        "s3", endpoint_url=endpoint, aws_access_key_id=access_key_id,
        aws_secret_access_key=secret_access_key, region_name=region,
        config=Config(signature_version="s3v4", s3={"addressing_style": addressing},
                      retries={"max_attempts": 3, "mode": "standard"}),
    )
    return BucketStorage(client, bucket)
