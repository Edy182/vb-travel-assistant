"""The nightly backup of the staff bot's database (document 47, 2026-10-16).

Why it exists: on 2026-10-16 the Railway plan (Hobby) showed «No Backups» on the bot's Postgres, and it cannot create them (Pro does). The database is the only copy of every franchise's quotes, sales, payments and reminders.

What it does, once per run (a cron job of its own, `Dockerfile.backup`): `pg_dump` (custom format) → encrypted with gpg (AES-256, a passphrase only Edgar has: the dump holds clients' names and amounts, and the bucket's owner must not be able to read it) → uploaded
to an S3-compatible bucket that is NOT Railway's (a copy that survives a problem with the Railway account) → the copies older than `BACKUP_KEEP_DAYS` are deleted, always keeping the newest `MIN_KEPT` → a ping to `BACKUP_PING_URL` (a dead-man's
switch such as Healthchecks.io: if the ping does not come, the monitor tells Edgar). Any failure exits with a non-zero code and prints the reason, never the connection string or the passphrase.

**The documents' files** (the quotes, proofs and itineraries in Railway's bucket) are copied the same night with rclone (`sync_files`), ENCRYPTED with the same passphrase (rclone's `crypt`: names and content), to `<destination bucket>/files/current`. What was changed or deleted in the source goes to `files/deleted/<day>` and
is dropped after `BACKUP_KEEP_DAYS` (a deleted file must not live in the backup forever: a franchise that leaves and asks for its data to be deleted). It runs only when `BACKUP_SOURCE_BUCKET` is set.

Variables: `BACKUP_DATABASE_URL` (or `DATABASE_URL`), `BACKUP_BUCKET`, `BACKUP_ENDPOINT`, `BACKUP_ACCESS_KEY_ID`, `BACKUP_SECRET_ACCESS_KEY`, `BACKUP_PASSPHRASE`, optional `BACKUP_PREFIX` (default `staff-bot`), `BACKUP_KEEP_DAYS` (30), `BACKUP_PING_URL`.
For the files: `BACKUP_SOURCE_BUCKET`, `BACKUP_SOURCE_ENDPOINT`, `BACKUP_SOURCE_ACCESS_KEY_ID`, `BACKUP_SOURCE_SECRET_ACCESS_KEY` (Railway's bucket; a key that can only read is better).
For a test without a bucket, `BACKUP_LOCAL_DIR` writes the encrypted dump to that folder instead of uploading it, and `BACKUP_SOURCE_LOCAL` / `BACKUP_DEST_LOCAL` are folders instead of the two buckets.
Restore: document 47.
"""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import urllib.request
from datetime import datetime, timedelta, timezone

MIN_KEPT = 7   # whatever the age, the newest copies are never deleted: a run that stops must not empty the bucket


def backup_key(prefix: str, now: datetime) -> str:
    return f"{prefix}/{now:%Y/%m}/staff-bot-{now:%Y%m%dT%H%M%SZ}.dump.gpg"


def expired(copies: list[tuple[str, datetime]], now: datetime, keep_days: int, min_kept: int = MIN_KEPT) -> list[str]:
    """The keys to delete: older than `keep_days`, and never one of the newest `min_kept`. `copies` is (key, when it was written)."""
    newest_first = sorted(copies, key=lambda copy: copy[1], reverse=True)
    protected = {key for key, _ in newest_first[:min_kept]}
    limit = now - timedelta(days=keep_days)
    return [key for key, written in newest_first if written < limit and key not in protected]


def need(name: str, default: str | None = None) -> str:
    value = os.environ.get(name, default)
    if not value:
        sys.exit(f"missing variable: {name}")
    return value


def dump(database_url: str, path: str) -> None:
    subprocess.run(["pg_dump", "--format=custom", "--no-owner", "--file", path, database_url], check=True)


def encrypt(source: str, target: str, passphrase: str) -> None:
    subprocess.run(["gpg", "--batch", "--yes", "--pinentry-mode", "loopback", "--passphrase-fd", "0", "--symmetric", "--cipher-algo", "AES256", "--output", target, source],
                   input=passphrase.encode(), check=True)


def bucket_client():
    import boto3
    return boto3.client("s3", endpoint_url=need("BACKUP_ENDPOINT"), aws_access_key_id=need("BACKUP_ACCESS_KEY_ID"), aws_secret_access_key=need("BACKUP_SECRET_ACCESS_KEY"))


def prune(client, bucket: str, prefix: str, now: datetime, keep_days: int) -> int:
    copies = []
    for page in client.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=f"{prefix}/"):
        copies += [(item["Key"], item["LastModified"]) for item in page.get("Contents", [])]
    old = expired(copies, now, keep_days)
    for key in old:
        client.delete_object(Bucket=bucket, Key=key)
    return len(old)


def files_env(passphrase_obscured: str) -> dict[str, str]:
    """The rclone configuration, all in environment variables (no file, nothing written to disk): `src` is the source bucket (or a local folder in a test), `dst` the destination, and `files` a `crypt` remote over `dst:<root>/files`: the current copy
    is `files:current` and what was changed or deleted is `files:deleted/<day>` (rclone wants the backup folder on the SAME remote as the destination, and not inside it: found running it)."""
    env = dict(os.environ)
    local_source, local_dest = os.environ.get("BACKUP_SOURCE_LOCAL"), os.environ.get("BACKUP_DEST_LOCAL")
    if local_source:
        env["RCLONE_CONFIG_SRC_TYPE"] = "local"
    else:
        env.update(RCLONE_CONFIG_SRC_TYPE="s3", RCLONE_CONFIG_SRC_PROVIDER="Other", RCLONE_CONFIG_SRC_ENDPOINT=need("BACKUP_SOURCE_ENDPOINT"), RCLONE_CONFIG_SRC_ACCESS_KEY_ID=need("BACKUP_SOURCE_ACCESS_KEY_ID"),
                   RCLONE_CONFIG_SRC_SECRET_ACCESS_KEY=need("BACKUP_SOURCE_SECRET_ACCESS_KEY"))
    if local_dest:
        env["RCLONE_CONFIG_DST_TYPE"] = "local"
    else:
        env.update(RCLONE_CONFIG_DST_TYPE="s3", RCLONE_CONFIG_DST_PROVIDER="Other", RCLONE_CONFIG_DST_ENDPOINT=need("BACKUP_ENDPOINT"), RCLONE_CONFIG_DST_ACCESS_KEY_ID=need("BACKUP_ACCESS_KEY_ID"),
                   RCLONE_CONFIG_DST_SECRET_ACCESS_KEY=need("BACKUP_SECRET_ACCESS_KEY"), RCLONE_CONFIG_DST_NO_CHECK_BUCKET="true")
    root = local_dest or need("BACKUP_BUCKET")
    env.update(RCLONE_CONFIG_FILES_TYPE="crypt", RCLONE_CONFIG_FILES_REMOTE=f"dst:{root}/files", RCLONE_CONFIG_FILES_PASSWORD=passphrase_obscured)
    return env


def sync_files(now: datetime, keep_days: int, passphrase: str) -> str:
    """Mirrors the source bucket into the encrypted destination; what the mirror would overwrite or delete is kept in `files/deleted/<day>` and dropped after `keep_days`."""
    try:
        obscured = subprocess.run(["rclone", "obscure", "-"], input=passphrase.encode(), capture_output=True, check=True).stdout.decode().strip()
        env = files_env(obscured)
        source = os.environ.get("BACKUP_SOURCE_LOCAL") or f"{need('BACKUP_SOURCE_BUCKET')}"
        source = f"src:{source}"
        subprocess.run(["rclone", "sync", source, "files:current", "--backup-dir", f"files:deleted/{now:%Y-%m-%d}", "--transfers", "4", "--stats-one-line", "-v"], env=env, check=True, capture_output=True)
        subprocess.run(["rclone", "mkdir", "files:deleted"], env=env, check=True, capture_output=True)   # the first night nothing was deleted yet and there is nothing to prune: the folder must exist
        subprocess.run(["rclone", "delete", "files:deleted", "--min-age", f"{keep_days}d"], env=env, check=True, capture_output=True)
        subprocess.run(["rclone", "rmdirs", "files:deleted", "--leave-root"], env=env, check=True, capture_output=True)
        counted = subprocess.run(["rclone", "size", "files:current", "--json"], env=env, check=True, capture_output=True).stdout.decode().strip()
    except subprocess.CalledProcessError as error:   # the environment holds the keys: only the command and the exit code are said
        sys.exit(f"{error.cmd[0]} {error.cmd[1]} failed with exit code {error.returncode}: {(error.stderr or b'').decode()[-300:].replace(passphrase, '***')}")
    return counted


def main() -> int:
    now = datetime.now(timezone.utc)
    prefix, keep_days = os.environ.get("BACKUP_PREFIX", "staff-bot"), int(os.environ.get("BACKUP_KEEP_DAYS", "30"))
    database_url = os.environ.get("BACKUP_DATABASE_URL") or need("DATABASE_URL")
    passphrase = need("BACKUP_PASSPHRASE")
    key, local_dir = backup_key(prefix, now), os.environ.get("BACKUP_LOCAL_DIR")
    with tempfile.TemporaryDirectory() as work:
        raw, sealed = os.path.join(work, "dump"), os.path.join(work, "dump.gpg")
        try:
            dump(database_url, raw)
            encrypt(raw, sealed, passphrase)
        except subprocess.CalledProcessError as error:   # the command line holds the connection string: only the program and its exit code are said
            sys.exit(f"{error.cmd[0]} failed with exit code {error.returncode}")
        size = os.path.getsize(sealed)
        if local_dir:
            target = os.path.join(local_dir, os.path.basename(key))
            os.makedirs(local_dir, exist_ok=True)
            with open(sealed, "rb") as source, open(target, "wb") as out:
                out.write(source.read())
            print(f"backup written to {target} ({size} bytes)")
        else:
            client, bucket = bucket_client(), need("BACKUP_BUCKET")
            client.upload_file(sealed, bucket, key)
            print(f"backup uploaded: {key} ({size} bytes); {prune(client, bucket, prefix, now, keep_days)} old copies deleted")
    if os.environ.get("BACKUP_SOURCE_BUCKET") or os.environ.get("BACKUP_SOURCE_LOCAL"):
        print(f"files copied (encrypted): {sync_files(now, keep_days, passphrase)}")
    ping = os.environ.get("BACKUP_PING_URL")
    if ping:
        try:
            urllib.request.urlopen(ping, timeout=10).read()
        except Exception as error:   # a ping that fails does not undo a backup that worked; the monitor will notice the silence
            print(f"the ping failed: {type(error).__name__}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
