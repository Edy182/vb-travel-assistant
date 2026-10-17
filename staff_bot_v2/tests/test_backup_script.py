"""`scripts/backup_database.py` (document 47): the parts that decide which copies are deleted and how a copy is named. The dump, the encryption and the upload are checked by running the job against a real database (document 47)."""
import importlib.util
import os
from datetime import datetime, timedelta, timezone

import pytest

SPEC = importlib.util.spec_from_file_location("backup_database", os.path.join(os.path.dirname(__file__), "..", "..", "scripts", "backup_database.py"))
backup = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(backup)

NOW = datetime(2026, 10, 17, 8, 0, tzinfo=timezone.utc)


def copies(ages_in_days):
    return [(f"staff-bot/{age}", NOW - timedelta(days=age)) for age in ages_in_days]


def test_a_copy_is_named_by_prefix_month_and_the_moment_it_was_made():
    assert backup.backup_key("staff-bot", NOW) == "staff-bot/2026/10/staff-bot-20261017T080000Z.dump.gpg"


def test_only_copies_older_than_the_limit_are_deleted():
    assert sorted(backup.expired(copies(range(0, 40)), NOW, 30), key=lambda key: int(key.split("/")[1])) == [f"staff-bot/{age}" for age in range(31, 40)]


def test_the_newest_copies_are_never_deleted_even_if_all_are_old():
    old = copies([60, 50, 45, 40, 35, 34, 33, 32, 31])   # a run that stopped a month ago: nothing newer exists
    deleted = backup.expired(old, NOW, 30)
    assert sorted(deleted) == ["staff-bot/50", "staff-bot/60"] and len(old) - len(deleted) == backup.MIN_KEPT


def test_nothing_is_deleted_when_every_copy_is_recent_or_there_are_none():
    assert backup.expired(copies([0, 1, 2]), NOW, 30) == [] and backup.expired([], NOW, 30) == []


def test_a_missing_variable_stops_the_job_with_its_name(monkeypatch):
    monkeypatch.delenv("BACKUP_PASSPHRASE", raising=False)
    with pytest.raises(SystemExit) as stopped:
        backup.need("BACKUP_PASSPHRASE")
    assert "BACKUP_PASSPHRASE" in str(stopped.value)
