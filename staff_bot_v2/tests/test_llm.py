# -*- coding: utf-8 -*-
"""Tests for llm.py. Two groups:

- With a FAKE adapter (always, $0, testing `call_model` itself: the retry and
  the final error).
- With the REAL providers (Anthropic, OpenAI, Google) -- these DO cost real
  cents, and skip themselves unless explicitly requested with
  STAFF_BOT_RUN_REAL_MODEL_TESTS=1 (spend discipline: not run on every
  routine `pytest`, same as `--real` in evals/crm). Each one skips separately
  if that specific key's environment variable is missing.
"""
import os

import pytest
from pydantic import BaseModel

from staff_bot_v2 import llm

RUN_REAL_MODEL_TESTS = os.environ.get("STAFF_BOT_RUN_REAL_MODEL_TESTS") == "1"


class _TestResponse(BaseModel):
    number: int
    text: str


class _FakeAdapter:
    """Fulfills `llm.ProviderAdapter`. `responses` is an ordered list of
    BaseModel instances (success) or exceptions (to simulate a validation
    failure) returned one per call to `call`."""
    provider = "fake"
    model = "fake-1"

    def __init__(self, responses):
        self._responses = iter(responses)

    def call(self, *, system, user, schema, temperature=0.0, max_tokens=1024):
        item = next(self._responses)
        if isinstance(item, Exception):
            raise item
        return llm.CallResult(
            output=item, provider=self.provider, model=self.model,
            input_tokens=10, output_tokens=5, cost_usd=0.0, latency_seconds=0.001, attempts=1,
        )


@pytest.mark.slow
def test_adapters_build_with_langsmith_wrapped_without_calling_anyone():
    """$0: calls no provider, only builds. Exists because `wrap_anthropic`
    from langsmith 0.14.1 really blows up against `anthropic` 1.8.0 without
    the `_NoCompletions` patch (document 31) -- this test is what catches it
    if a future version of either one breaks that combination again."""
    llm.AnthropicAdapter(api_key="test-key-not-used")
    llm.OpenAIAdapter(api_key="test-key-not-used")
    llm.GoogleAdapter(api_key="test-key-not-used")


def test_cost_usd_computes_per_million_tokens():
    # Haiku 4.5: $1/$5 per million (document 29). 1000 input tokens and 1000
    # output tokens -> (1000*1 + 1000*5) / 1_000_000 = 0.006
    cost = llm._cost_usd("anthropic", "claude-haiku-4-5-20251001", 1000, 1000)
    assert cost == pytest.approx(0.006)


def test_call_model_retries_once_if_the_output_does_not_meet_the_schema():
    ok = _TestResponse(number=1, text="fine")
    adapter = _FakeAdapter([llm.InvalidOutputError("wrong the first time"), ok])
    result = llm.call_model(adapter, system="s", user="u", schema=_TestResponse)
    assert result.output == ok
    assert result.attempts == 2  # failed once, worked on the retry


def test_call_model_raises_after_exhausting_retries():
    adapter = _FakeAdapter([
        llm.InvalidOutputError("wrong"), llm.InvalidOutputError("wrong again"),
    ])
    with pytest.raises(llm.InvalidOutputError):
        llm.call_model(adapter, system="s", user="u", schema=_TestResponse, retries=1)


# ---------------------------------------------------------------------------
# Real providers. STAFF_BOT_RUN_REAL_MODEL_TESTS=1, and each one's key.
# ---------------------------------------------------------------------------

_TEST_SYSTEM = "You respond only with the requested JSON, nothing else."
_TEST_USER = "Respond with number=42 and text='done'."


def _validate_real_call(result: llm.CallResult):
    assert isinstance(result.output, _TestResponse)
    assert result.output.number == 42
    assert result.input_tokens > 0 and result.output_tokens > 0
    assert result.cost_usd > 0
    assert result.latency_seconds > 0


@pytest.mark.skipif(not RUN_REAL_MODEL_TESTS, reason="STAFF_BOT_RUN_REAL_MODEL_TESTS=1 not set (costs real money)")
@pytest.mark.skipif(not os.environ.get("ANTHROPIC_API_KEY"), reason="ANTHROPIC_API_KEY not configured")
def test_anthropic_adapter_real_call():
    adapter = llm.AnthropicAdapter(api_key=os.environ["ANTHROPIC_API_KEY"])
    result = llm.call_model(adapter, system=_TEST_SYSTEM, user=_TEST_USER, schema=_TestResponse)
    _validate_real_call(result)


@pytest.mark.skipif(not RUN_REAL_MODEL_TESTS, reason="STAFF_BOT_RUN_REAL_MODEL_TESTS=1 not set (costs real money)")
@pytest.mark.skipif(not os.environ.get("OPENAI_API_KEY"), reason="OPENAI_API_KEY not configured")
def test_openai_adapter_real_call():
    adapter = llm.OpenAIAdapter(api_key=os.environ["OPENAI_API_KEY"])
    result = llm.call_model(adapter, system=_TEST_SYSTEM, user=_TEST_USER, schema=_TestResponse)
    _validate_real_call(result)


@pytest.mark.skipif(not RUN_REAL_MODEL_TESTS, reason="STAFF_BOT_RUN_REAL_MODEL_TESTS=1 not set (costs real money)")
@pytest.mark.skipif(not os.environ.get("GOOGLE_API_KEY"), reason="GOOGLE_API_KEY not configured")
def test_google_adapter_real_call():
    adapter = llm.GoogleAdapter(api_key=os.environ["GOOGLE_API_KEY"])
    result = llm.call_model(adapter, system=_TEST_SYSTEM, user=_TEST_USER, schema=_TestResponse)
    _validate_real_call(result)


def test_anthropic_adapter_skips_a_thinking_block_before_the_text():
    # Regression: Sonnet 5.5 answers with a thinking block first, and the
    # adapter used to read content[0].text (AttributeError on ThinkingBlock).
    from types import SimpleNamespace

    class _Messages:
        def create(self, **kwargs):
            return SimpleNamespace(
                content=[SimpleNamespace(type="thinking", thinking="hmm"),
                         SimpleNamespace(type="text", text='{"number": 42, "text": "done"}')],
                usage=SimpleNamespace(input_tokens=10, output_tokens=5), stop_reason="end_turn")

    adapter = object.__new__(llm.AnthropicAdapter)  # skip __init__: no key, no network
    adapter._client = SimpleNamespace(messages=_Messages())
    adapter.model = "claude-haiku-4-5-20251001"
    result = adapter.call(system="s", user="u", schema=_TestResponse)
    assert result.output.number == 42


def test_anthropic_adapter_raises_invalid_output_if_there_is_no_text_block():
    from types import SimpleNamespace

    class _Messages:
        def create(self, **kwargs):
            return SimpleNamespace(content=[SimpleNamespace(type="thinking", thinking="...")],
                                   usage=SimpleNamespace(input_tokens=10, output_tokens=200),
                                   stop_reason="max_tokens")

    adapter = object.__new__(llm.AnthropicAdapter)
    adapter._client = SimpleNamespace(messages=_Messages())
    adapter.model = "claude-haiku-4-5-20251001"
    with pytest.raises(llm.InvalidOutputError):
        adapter.call(system="s", user="u", schema=_TestResponse)


# --- the SDK's defaults are 10 minutes and 2 retries: one hung call would hold the single worker for up to 30 minutes ---

def test_the_anthropic_client_has_an_explicit_timeout_and_one_retry_not_the_sdks_defaults():
    adapter = llm.AnthropicAdapter(api_key="test-key-not-used")
    client = adapter._client
    assert client.max_retries == llm.CALL_MAX_RETRIES == 1
    assert float(client.timeout) == llm.CALL_TIMEOUT_SECONDS == 30.0


def test_a_call_that_carries_files_has_its_own_longer_timeout_and_keeps_one_retry():
    adapter = llm.AnthropicAdapter(api_key="test-key-not-used")
    assert float(adapter._files_client.timeout) == llm.FILE_CALL_TIMEOUT_SECONDS == 90.0 and adapter._files_client.max_retries == llm.FILE_CALL_MAX_RETRIES == 1
    assert float(adapter._client.timeout) == 30.0     # the text calls keep theirs


def test_the_worst_a_single_call_can_take_is_a_minute():
    assert llm.CALL_TIMEOUT_SECONDS * (1 + llm.CALL_MAX_RETRIES) == 60


def test_the_anthropic_adapter_sends_effort_and_thinking_only_when_they_are_set():
    """The effort sweep (document 40) needs the knobs; the production adapters stay as they were measured because the default sends nothing."""
    from types import SimpleNamespace

    seen = []

    class _Messages:
        def create(self, **kwargs):
            seen.append(kwargs)
            return SimpleNamespace(content=[SimpleNamespace(type="text", text='{"number": 1, "text": "x"}')],
                                   usage=SimpleNamespace(input_tokens=10, output_tokens=5), stop_reason="end_turn")

    adapter = object.__new__(llm.AnthropicAdapter)
    adapter._client = SimpleNamespace(messages=_Messages())
    adapter.model = "claude-sonnet-5-5"
    adapter.call(system="s", user="u", schema=_TestResponse)
    assert "effort" not in seen[-1]["output_config"] and "thinking" not in seen[-1]
    adapter.effort, adapter.thinking = "low", "between_tools"
    adapter.call(system="s", user="u", schema=_TestResponse)
    assert seen[-1]["output_config"]["effort"] == "low" and seen[-1]["output_config"]["format"]["type"] == "json_schema"
    assert seen[-1]["thinking"] == {"type": "between_tools"}


def test_the_cache_prices_are_a_tenth_for_a_read_and_one_and_a_quarter_or_two_for_a_write():
    plain = llm._cost_usd("anthropic", "claude-sonnet-5-5", 3000, 300)                 # $2 in, $10 out per million
    assert plain == pytest.approx((3000 * 2 + 300 * 10) / 1_000_000)
    hit = llm._cost_usd("anthropic", "claude-sonnet-5-5", 3000, 300, cache_read_tokens=2000)
    assert hit == pytest.approx((1000 * 2 + 2000 * 2 * 0.1 + 300 * 10) / 1_000_000)
    wrote = llm._cost_usd("anthropic", "claude-sonnet-5-5", 3000, 300, cache_write_tokens=2000)
    assert wrote == pytest.approx((1000 * 2 + 2000 * 2 * 1.25 + 300 * 10) / 1_000_000)
    wrote_hour = llm._cost_usd("anthropic", "claude-sonnet-5-5", 3000, 300, cache_write_tokens=2000, cache_ttl="1h")
    assert wrote_hour == pytest.approx((1000 * 2 + 2000 * 2 * 2.0 + 300 * 10) / 1_000_000)


def test_the_adapter_caches_the_system_prompt_only_when_asked_and_counts_what_the_cache_gave():
    from types import SimpleNamespace

    seen = []

    class _Messages:
        def create(self, **kwargs):
            seen.append(kwargs)
            return SimpleNamespace(content=[SimpleNamespace(type="text", text='{"number": 1, "text": "x"}')],
                                   usage=SimpleNamespace(input_tokens=1000, output_tokens=5, cache_read_input_tokens=2000, cache_creation_input_tokens=0), stop_reason="end_turn")

    adapter = object.__new__(llm.AnthropicAdapter)
    adapter._client = SimpleNamespace(messages=_Messages())
    adapter.model = "claude-sonnet-5-5"
    result = adapter.call(system="the system prompt", user="u", schema=_TestResponse)
    assert seen[-1]["system"] == "the system prompt"                       # off by default: the string goes as it always did
    adapter.cache = "5m"
    result = adapter.call(system="the system prompt", user="u", schema=_TestResponse)
    assert seen[-1]["system"] == [{"type": "text", "text": "the system prompt", "cache_control": {"type": "ephemeral"}}]
    assert result.cache_read_tokens == 2000 and result.input_tokens == 3000      # the total of the prompt, the cached part included
    assert result.cost_usd == pytest.approx((1000 * 2 + 2000 * 2 * 0.1 + 5 * 10) / 1_000_000)
    adapter.cache = "1h"
    adapter.call(system="s", user="u", schema=_TestResponse)
    assert seen[-1]["system"][0]["cache_control"] == {"type": "ephemeral", "ttl": "1h"}
