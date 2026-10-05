# -*- coding: utf-8 -*-
"""The estimated exchange rates (`rates.py`). The API is never asked from a test: `fetch` is a fake that counts its calls."""
from datetime import date
from decimal import Decimal

import pytest

from staff_bot_v2.rates import MAX_FETCHES_PER_CALL, Rates
from staff_bot_v2.tests.test_register_flow import conn  # noqa: F401

TODAY = date(2026, 10, 4)


class Fake:
    def __init__(self, value="17.5"):
        self.value, self.calls = (None if value is None else Decimal(value)), []

    def __call__(self, currency, day):
        self.calls.append((currency, day))
        return self.value


@pytest.fixture(autouse=True)
def clean(conn):
    conn.execute("DELETE FROM exchange_rates")
    conn.commit()


def test_pesos_need_no_rate_and_no_call(conn):
    fake = Fake()
    rates = Rates(conn, fake, today=TODAY)
    assert rates.mxn_per("MXN", date(2026, 9, 10)) == 1 and rates.mxn_per(None, date(2026, 9, 10)) == 1 and fake.calls == []


def test_a_rate_is_asked_once_and_kept_for_that_day(conn):
    fake = Fake("16.9435")
    assert Rates(conn, fake, today=TODAY).mxn_per("USD", date(2026, 9, 10)) == Decimal("16.9435")
    assert Rates(conn, fake, today=TODAY).mxn_per("USD", date(2026, 9, 10)) == Decimal("16.943500")      # another request: from the table
    assert fake.calls == [("USD", date(2026, 9, 10))]


def test_a_failure_is_no_estimate_and_nothing_is_stored_so_the_next_request_tries_again(conn):
    broken = Fake(None)
    assert Rates(conn, broken, today=TODAY).estimate(Decimal("100"), "USD", date(2026, 9, 10)) is None
    fixed = Fake("17")
    assert Rates(conn, fixed, today=TODAY).estimate(Decimal("100"), "USD", date(2026, 9, 10)) == Decimal("1700")
    assert len(broken.calls) == 1 and len(fixed.calls) == 1


def test_a_day_that_has_not_come_uses_the_latest_rate(conn):
    fake = Fake("18")
    Rates(conn, fake, today=TODAY).mxn_per("USD", date(2026, 12, 1))
    assert fake.calls == [("USD", TODAY)]


def test_without_a_fetch_there_is_no_estimate_for_another_currency(conn):
    assert Rates(conn, None, today=TODAY).mxn_per("USD", date(2026, 9, 10)) is None


def test_one_request_cannot_call_the_api_without_a_limit(conn):
    fake = Fake("17")
    rates = Rates(conn, fake, today=TODAY)
    answers = [rates.mxn_per("USD", date(2026, 1, 1 + n)) for n in range(MAX_FETCHES_PER_CALL + 3)]
    assert len(fake.calls) == MAX_FETCHES_PER_CALL and answers[-1] is None


def test_the_api_is_asked_with_a_named_user_agent_because_the_default_one_gets_a_403_from_the_server(monkeypatch):
    import io
    import json
    import urllib.request

    from staff_bot_v2 import rates
    seen = {}

    def fake_urlopen(request, timeout):
        seen["url"], seen["agent"], seen["timeout"] = request.full_url, request.get_header("User-agent"), timeout
        return io.BytesIO(json.dumps({"rates": {"MXN": 16.9435}}).encode())

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    assert rates.fetch_from_api("USD", date(2026, 9, 10)) == Decimal("16.9435")
    assert seen["agent"] == rates.USER_AGENT and "Python-urllib" not in seen["agent"] and "base=USD" in seen["url"] and seen["timeout"] == rates.TIMEOUT_SECONDS

