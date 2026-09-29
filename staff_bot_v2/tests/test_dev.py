# -*- coding: utf-8 -*-
"""Tests for dev.py. The point: a connection left inside an open transaction
(what a failed test leaves behind) must not make `prepare_test_database` wait
forever. The call runs in a thread with a timeout so that, if this ever
regresses, the test FAILS instead of hanging the whole run."""
import os
import threading

import psycopg
import pytest

DSN = os.environ.get("STAFF_BOT_DEV_DATABASE_URL")
pytestmark = pytest.mark.skipif(not DSN, reason="STAFF_BOT_DEV_DATABASE_URL not configured")


def test_a_stray_open_transaction_does_not_block_recreating_the_database():
    from staff_bot_v2.dev import prepare_test_database

    first = prepare_test_database(DSN)
    stray = psycopg.connect(DSN)
    stray.execute("SELECT count(*) FROM tenants")  # opens a transaction that holds a lock on `tenants`

    result = {}

    def recreate():
        result["conn"] = prepare_test_database(DSN)

    thread = threading.Thread(target=recreate, daemon=True)
    thread.start()
    thread.join(timeout=60)

    assert not thread.is_alive(), "prepare_test_database is waiting on the stray transaction"
    with result["conn"].cursor() as cur:  # and the database is usable and empty again
        cur.execute("SELECT count(*) FROM operations")
        assert cur.fetchone()[0] == 0
    with pytest.raises(psycopg.OperationalError):  # it was terminated, not waited for
        stray.execute("SELECT 1")
    first.close()
