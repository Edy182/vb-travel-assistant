# -*- coding: utf-8 -*-
"""Tests for spend.py. Like test_schema.py, they need a real Postgres and
skip themselves without STAFF_BOT_DEV_DATABASE_URL. None of them calls a real
model -- not even the provider-cap ones, which build the SDK's real exception
by hand instead of spending money to trigger it."""
import os

import pytest
from pydantic import BaseModel

from staff_bot_v2 import alerts, llm, spend

DSN = os.environ.get("STAFF_BOT_DEV_DATABASE_URL")
pytestmark = pytest.mark.skipif(not DSN, reason="STAFF_BOT_DEV_DATABASE_URL not configured")


class _TestResponse(BaseModel):
    number: int


class _FakeAdapter:
    provider = "fake"
    model = "fake-1"

    def __init__(self, cost_usd=0.01, raise_error=None):
        self._cost_usd = cost_usd
        self._raise_error = raise_error

    def call(self, *, system, user, schema, temperature=0.0, max_tokens=1024):
        if self._raise_error is not None:
            raise self._raise_error
        return llm.CallResult(
            output=_TestResponse(number=1), provider=self.provider, model=self.model,
            input_tokens=100, output_tokens=50, cost_usd=self._cost_usd,
            latency_seconds=0.01, attempts=1,
        )


@pytest.fixture(scope="module")
def conn():
    from staff_bot_v2.dev import prepare_test_database
    c = prepare_test_database(DSN)
    yield c


@pytest.fixture(scope="module")
def tenant_id(conn):
    with conn.cursor() as cur:
        cur.execute("SELECT id FROM tenants ORDER BY id LIMIT 1")
        return cur.fetchone()[0]


def test_log_call_and_spend_today_add_up_the_same(conn, tenant_id):
    adapter = _FakeAdapter(cost_usd=0.05)
    result = llm.call_model(adapter, system="s", user="u", schema=_TestResponse)
    before = spend.spend_today(conn, tenant_id)
    spend.log_call(conn, tenant_id, "test_node", result)
    after = spend.spend_today(conn, tenant_id)
    assert after == pytest.approx(before + 0.05)


def test_check_budget_does_not_raise_without_a_cap_set(conn, tenant_id):
    with conn.cursor() as cur:
        cur.execute("UPDATE tenants SET presupuesto_diario_usd = NULL, presupuesto_mensual_usd = NULL WHERE id = %s", (tenant_id,))
    conn.commit()
    spend.check_budget(conn, tenant_id)  # should raise nothing


def test_check_budget_raises_once_the_daily_cap_is_reached(conn, tenant_id):
    with conn.cursor() as cur:
        cur.execute("UPDATE tenants SET presupuesto_diario_usd = 0.01, presupuesto_mensual_usd = NULL WHERE id = %s", (tenant_id,))
    conn.commit()
    # more than $0.01 was already spent today by the previous test in this file
    with pytest.raises(spend.BudgetExceeded):
        spend.check_budget(conn, tenant_id)
    with conn.cursor() as cur:
        cur.execute("UPDATE tenants SET presupuesto_diario_usd = NULL WHERE id = %s", (tenant_id,))  # clean up for the rest of the file
    conn.commit()


def test_call_model_with_spend_does_not_call_if_the_budget_is_already_reached(conn, tenant_id):
    with conn.cursor() as cur:
        cur.execute("UPDATE tenants SET presupuesto_diario_usd = 0.0000001 WHERE id = %s", (tenant_id,))
    conn.commit()
    adapter = _FakeAdapter()
    with pytest.raises(spend.BudgetExceeded):
        spend.call_model_with_spend(conn, tenant_id, "test_node", adapter,
                                     system="s", user="u", schema=_TestResponse)
    with conn.cursor() as cur:
        cur.execute("UPDATE tenants SET presupuesto_diario_usd = NULL WHERE id = %s", (tenant_id,))
    conn.commit()


def test_call_model_with_spend_logs_the_trace_when_it_passes(conn, tenant_id):
    adapter = _FakeAdapter(cost_usd=0.02)
    before = spend.spend_today(conn, tenant_id)
    spend.call_model_with_spend(conn, tenant_id, "test_node", adapter,
                                 system="s", user="u", schema=_TestResponse)
    after = spend.spend_today(conn, tenant_id)
    assert after == pytest.approx(before + 0.02)


def test_is_provider_cap_tells_anthropic_rate_limit_apart_from_other_errors():
    # The REAL SDK exception is built by hand (the same class a real call
    # would raise), not a generic mock -- to test the real typed hierarchy
    # without spending money to trigger a genuine 429/400.
    import httpx2
    import anthropic

    request = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")
    response_429 = httpx2.Response(429, request=request)
    cap_error = anthropic.RateLimitError("cap reached", response=response_429, body=None)
    assert spend._is_provider_cap("anthropic", cap_error) is True

    assert spend._is_provider_cap("anthropic", ValueError("something else")) is False
    assert spend._is_provider_cap("openai", cap_error) is False  # not verified yet, document 30


def test_call_model_with_spend_reraises_as_provider_cap_error(conn, tenant_id):
    import httpx2
    import anthropic

    request = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")
    response_400 = httpx2.Response(400, request=request)
    real_error = anthropic.BadRequestError("You have reached your specified workspace API usage limits.",
                                            response=response_400, body=None)

    class _AdapterThatRejectsForCap(_FakeAdapter):
        provider = "anthropic"

        def call(self, **kwargs):
            raise real_error

    with pytest.raises(spend.ProviderCapError) as exc_info:
        spend.call_model_with_spend(conn, tenant_id, "test_node", _AdapterThatRejectsForCap(),
                                     system="s", user="u", schema=_TestResponse)
    assert exc_info.value.original is real_error


def test_the_provider_cap_and_a_franchise_budget_alert_the_administrator(conn, tenant_id):
    """Document 43: Anthropic's cap (every franchise stops) and a franchise's own budget each raise one alert, without the provider's message."""
    import anthropic
    import httpx2
    sent = []
    alerts.configure(alerts.Alerts(type("Sender", (), {"send": lambda self, text: sent.append(text)})()))
    try:
        request = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")
        capped = anthropic.BadRequestError("You have reached your specified workspace API usage limits.", response=httpx2.Response(400, request=request), body=None)

        class Rejects(_FakeAdapter):
            provider = "anthropic"

            def call(self, **kwargs):
                raise capped

        with pytest.raises(spend.ProviderCapError):
            spend.call_model_with_spend(conn, tenant_id, "test_node", Rejects(), system="s", user="u", schema=_TestResponse)
        with conn.cursor() as cur:
            cur.execute("UPDATE tenants SET presupuesto_diario_usd = 0.0001, presupuesto_mensual_usd = NULL WHERE id = %s", (tenant_id,))
        conn.commit()
        spend.log_call(conn, tenant_id, "n", llm.CallResult(output=_TestResponse(number=1), provider="anthropic", model="m", input_tokens=10, output_tokens=10, cost_usd=0.01, latency_seconds=0.01, attempts=1), salesperson_id=None)
        with pytest.raises(spend.BudgetExceeded):
            spend.check_budget(conn, tenant_id)
        assert len(sent) == 2 and "Anthropic" in sent[0] and "presupuesto diario" in sent[1]
        assert "workspace" not in sent[0]
    finally:
        alerts.configure(None)
        with conn.cursor() as cur:
            cur.execute("UPDATE tenants SET presupuesto_diario_usd = NULL WHERE id = %s", (tenant_id,))
        conn.commit()


def test_a_provider_cap_error_is_not_retried(conn, tenant_id):
    # TRA-07: a spend cap doesn't lift by asking again, so the adapter must be
    # called exactly once even though `retries` allows more attempts.
    import httpx2
    import anthropic

    request = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")
    cap_error = anthropic.RateLimitError("cap reached", response=httpx2.Response(429, request=request), body=None)

    class _CountingAdapter(_FakeAdapter):
        provider = "anthropic"
        calls = 0

        def call(self, **kwargs):
            type(self).calls += 1
            raise cap_error

    with pytest.raises(spend.ProviderCapError):
        spend.call_model_with_spend(conn, tenant_id, "test_node", _CountingAdapter(),
                                     system="s", user="u", schema=_TestResponse, retries=3)
    assert _CountingAdapter.calls == 1


def test_a_model_call_is_observed_with_its_node(conn, tenant_id):
    """Langfuse (2026-10-16): `call_model_with_spend` is the one place the nodes call a model, so it is where each call is recorded."""
    from staff_bot_v2 import observability
    from staff_bot_v2.tests.test_observability import FakeClient
    client = FakeClient()
    observability.configure({"LANGFUSE_PUBLIC_KEY": "pk", "LANGFUSE_SECRET_KEY": "sk"}, client_factory=lambda env: client)
    try:
        spend.call_model_with_spend(conn, tenant_id, "observed_node", _FakeAdapter(), system="s", user="u", schema=_TestResponse)
    finally:
        observability.configure({})
    assert client.observations[0].kwargs["name"] == "observed_node"
    assert client.observations[0].updates[0]["usage_details"] == {"input": 100, "output": 50}


class _NamedAdapter(_FakeAdapter):
    def __init__(self, model):
        super().__init__()
        self.model = model


def test_a_node_moved_to_its_own_adapter_uses_it_and_no_other_node_does(conn, tenant_id):
    """`INTERPRET_REMINDER_MODEL` (2026-10-16): the override is by node name, so the other users of the same adapter stay where they were."""
    shared, own = _NamedAdapter("shared-model"), _NamedAdapter("own-model")
    spend.use_node_adapter("moved_node", own)
    try:
        moved = spend.call_model_with_spend(conn, tenant_id, "moved_node", shared, system="s", user="u", schema=_TestResponse)
        other = spend.call_model_with_spend(conn, tenant_id, "other_node", shared, system="s", user="u", schema=_TestResponse)
    finally:
        spend.use_node_adapter("moved_node", None)
    assert (moved.model, other.model) == ("own-model", "shared-model")
    assert "moved_node" not in spend.NODE_ADAPTERS
