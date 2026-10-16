"""`observability`: Langfuse, off unless its keys are set, never breaks a turn, and sends the text only when told to (2026-10-16).

None of these tests talks to Langfuse: a fake client records what the module would send.
"""
import contextlib
from types import SimpleNamespace

import pytest

from staff_bot_v2 import observability

KEYS = {"LANGFUSE_PUBLIC_KEY": "pk-test", "LANGFUSE_SECRET_KEY": "sk-test"}


class FakeObservation:
    def __init__(self, kwargs, fail_update=False):
        self.kwargs, self.updates, self.fail_update = kwargs, [], fail_update

    def update(self, **kwargs):
        if self.fail_update:
            raise RuntimeError("langfuse is down")
        self.updates.append(kwargs)


class FakeClient:
    def __init__(self, fail_start=False, fail_update=False):
        self.observations, self.fail_start, self.fail_update, self.flushed = [], fail_start, fail_update, 0

    @contextlib.contextmanager
    def start_as_current_observation(self, **kwargs):
        if self.fail_start:
            raise RuntimeError("langfuse is down")
        observation = FakeObservation(kwargs, self.fail_update)
        self.observations.append(observation)
        yield observation

    def flush(self):
        self.flushed += 1


@pytest.fixture(autouse=True)
def clean():
    yield
    observability.configure({})


def turned_on(extra=None, client=None):
    client = client or FakeClient()
    assert observability.configure({**KEYS, **(extra or {})}, client_factory=lambda env: client)
    return client


def result():
    return SimpleNamespace(output=SimpleNamespace(model_dump=lambda mode="json": {"type": "query"}), input_tokens=120, output_tokens=30, cost_usd=0.0021,
                           latency_seconds=1.234, attempts=1, cache_read_tokens=100, cache_write_tokens=0)


ADAPTER = SimpleNamespace(model="claude-haiku-5-5", provider="anthropic")


def test_without_keys_it_is_off_and_does_nothing():
    assert observability.configure({}) is False
    assert observability.describe().startswith("off")
    with observability.generation("classify_request", ADAPTER, 1, user="hola", prompt_version="v1") as observed:
        observed.done(result())   # no error, no client
    with observability.turn(1, 2, trace_id="t", text="hola", messages=1):
        pass


def test_a_generation_carries_the_numbers_and_the_node():
    client = turned_on()
    with observability.generation("classify_request", ADAPTER, 1, user="hola", prompt_version="abc") as observed:
        observed.done(result())
    observation = client.observations[0]
    assert (observation.kwargs["as_type"], observation.kwargs["name"], observation.kwargs["model"]) == ("generation", "classify_request", "claude-haiku-5-5")
    done = observation.updates[0]
    assert done["usage_details"] == {"input": 120, "output": 30} and done["cost_details"] == {"total": 0.0021}
    assert done["metadata"]["cache_read_tokens"] == 100


def test_the_text_is_not_sent_by_default():
    client = turned_on()
    with observability.generation("classify_request", ADAPTER, 1, user="Cotiza a Ana Duarte", prompt_version="abc") as observed:
        observed.done(result())
    observation = client.observations[0]
    assert observation.kwargs["input"] == {"prompt_version": "abc"}
    assert observation.updates[0]["output"] is None
    with observability.turn(1, 2, trace_id="t", text="Cotiza a Ana Duarte", messages=1):
        pass
    assert client.observations[1].kwargs["input"] is None


def test_the_text_goes_only_for_the_listed_tenants_and_a_new_franchise_stays_technical():
    client = turned_on({"LANGFUSE_CONTENT_TENANTS": "1, 4"})
    assert observability.describe() == "on (text of tenants [1, 4]; technical data only for the rest)"
    for tenant in (1, 3):
        with observability.generation("classify_request", ADAPTER, tenant, user="Cotiza a Ana Duarte", prompt_version="abc") as observed:
            observed.done(result())
    allowed, unlisted = client.observations
    assert allowed.kwargs["input"] == {"user": "Cotiza a Ana Duarte", "prompt_version": "abc"} and allowed.updates[0]["output"] == {"type": "query"}
    assert unlisted.kwargs["input"] == {"prompt_version": "abc"} and unlisted.updates[0]["output"] is None


def test_the_old_all_switch_is_ignored_so_nobody_is_sent_by_forgetting():
    turned_on({"LANGFUSE_CONTENT": "all"})
    assert observability.describe() == "on (technical data only, no text)"
    assert not observability.content_allowed(1)


def test_the_session_is_the_person():
    client = turned_on({"LANGFUSE_CONTENT_TENANTS": "4"})
    with observability.turn(4, 9, trace_id="SM123", text="hola", messages=2):
        pass
    kwargs = client.observations[0].kwargs
    assert (kwargs["name"], kwargs["input"]) == ("turn", "hola")
    assert kwargs["metadata"] == {"tenant_id": "4", "salesperson_id": "9", "trace_id": "SM123", "messages": 2}


def test_langfuse_down_never_breaks_the_call():
    turned_on(client=FakeClient(fail_start=True))
    ran = []
    with observability.generation("classify_request", ADAPTER, 1, user="hola", prompt_version="v1") as observed:
        ran.append(True)
        observed.done(result())
    with observability.turn(1, 2, trace_id="t", text="hola", messages=1):
        ran.append(True)
    assert ran == [True, True]
    turned_on(client=FakeClient(fail_update=True))
    with observability.generation("classify_request", ADAPTER, 1, user="hola", prompt_version="v1") as observed:
        observed.done(result())   # the update raises inside the SDK: swallowed


def test_an_error_of_the_bot_still_propagates_and_is_marked():
    client = turned_on()
    with pytest.raises(ValueError):
        with observability.generation("classify_request", ADAPTER, 1, user="hola", prompt_version="v1"):
            raise ValueError("the model failed")
    assert client.observations[0].updates[-1] == {"level": "ERROR", "status_message": "ValueError"}


def test_phones_accounts_and_emails_are_masked_and_dates_and_amounts_are_not():
    text = "Llama a +52 55 1234 5678 o al 5512345678, CLABE 012345678901234567, a ana@correo.com. Sale 2026-10-15, $74,350 MXN, folio 39."
    masked = observability.mask(data=text)
    assert "5678" not in masked and "ana@" not in masked and "[correo]" in masked and masked.count("[número]") == 3
    assert "2026-10-15" in masked and "$74,350" in masked and "folio 39" in masked
    assert observability.mask(data={"a": ["x 5512345678", 3]}) == {"a": ["x [número]", 3]}


def test_flush_goes_to_the_client():
    client = turned_on()
    observability.flush()
    assert client.flushed == 1
