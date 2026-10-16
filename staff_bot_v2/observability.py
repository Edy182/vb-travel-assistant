"""Langfuse observability (2026-10-16; Edgar: «observabilidad completa durante el periodo de prueba gratis»).

What it records: one trace per turn (`runner.run_turn`, grouped as a session per person) and, inside it, one generation per model call (`spend.call_model_with_spend`, the only place the nodes call a model): the node, the
model, the tokens, the cost in dollars, the latency and the prompt version.

**It is off unless `LANGFUSE_PUBLIC_KEY` and `LANGFUSE_SECRET_KEY` are set**, so it is undone with a variable, like `PROMPT_CACHE`. **It never breaks a turn**: every call into the SDK is wrapped, a failure is logged, and the bot goes on
(the SDK also sends in a background thread). A Langfuse outage costs observability, never an answer.

**What it sends is a decision, and the default is the safe one: an allowlist.** Every franchise sends only the technical data (node, model, tokens, cost, times); the text of the messages and the model outputs go only for the tenants listed in
`LANGFUSE_CONTENT_TENANTS=1,4` (their ids). A franchise that is onboarded later sends no text until someone adds it to the list, so forgetting is the safe mistake (until 2026-10-16 it was «everyone but the excluded», where forgetting leaked).
The old `LANGFUSE_CONTENT=all` is ignored on purpose. The system prompts are never sent, only their version: they are the same for everybody and 3,000 tokens each. Phone numbers, account numbers and emails are masked before anything
leaves (`mask`), but NAMES are not: that is why a franchise is added to the list only with its written consent (pilot terms and privacy notice, `docs/legal`).

Declared limits: the legacy `mask` of the SDK (the recommended `mask_otel_spans` works on raw spans and these are written through the SDK API, so the legacy one covers what we send); the SDK context may not follow a node that LangGraph runs
in another thread, and then that generation shows up as its own trace instead of inside the turn (to be checked with real keys); Langfuse Cloud Hobby keeps 30 days of data and has no audit log.
"""
from __future__ import annotations

import contextlib
import contextvars
import logging
import os
import re

log = logging.getLogger("staff_bot_v2.observability")

_client = None
_content_tenants: frozenset[int] = frozenset()   # the tenants whose text goes to Langfuse; every other one sends only the technical data

_turn_span = contextvars.ContextVar("observability_turn_span", default=None)   # the open `turn` observation, the parent of the node spans

_NUMBER = re.compile(r"\+?\d[\d\s().-]{7,}\d")
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")


def _mask_text(text: str) -> str:
    """Phone numbers, card and bank account numbers (nine digits or more, spaces or dashes inside) and emails. An ISO date (eight digits) and the amounts (commas) are left alone."""
    text = _EMAIL.sub("[correo]", text)
    return _NUMBER.sub(lambda m: "[número]" if sum(c.isdigit() for c in m.group()) >= 9 else m.group(), text)


def mask(*, data, **_kwargs):
    """The SDK calls it with everything it is about to send (`input`, `output`, `metadata`)."""
    if isinstance(data, str):
        return _mask_text(data)
    if isinstance(data, dict):
        return {key: mask(data=value) for key, value in data.items()}
    if isinstance(data, (list, tuple)):
        return [mask(data=value) for value in data]
    return data


def _langfuse_client(env):
    from langfuse import Langfuse
    return Langfuse(public_key=env["LANGFUSE_PUBLIC_KEY"], secret_key=env["LANGFUSE_SECRET_KEY"], host=env.get("LANGFUSE_HOST") or None,
                    environment=env.get("LANGFUSE_ENVIRONMENT") or "production", mask=mask)


def configure(environ=None, client_factory=None) -> bool:
    """Called once when the worker starts. True if Langfuse is on."""
    global _client, _content_tenants
    env = os.environ if environ is None else environ
    _content_tenants = frozenset(int(part) for part in (env.get("LANGFUSE_CONTENT_TENANTS") or "").replace(" ", "").split(",") if part.isdigit())
    if (env.get("LANGFUSE_CONTENT") or "").strip():
        log.warning("observability: LANGFUSE_CONTENT is ignored now; the text goes only for the tenants in LANGFUSE_CONTENT_TENANTS")
    _client = None
    if not (env.get("LANGFUSE_PUBLIC_KEY") and env.get("LANGFUSE_SECRET_KEY")):
        return False
    try:
        _client = (client_factory or _langfuse_client)(env)
    except Exception:
        log.exception("observability: Langfuse could not start; the bot goes on without it")
        _client = None
    return _client is not None


def content_allowed(tenant_id: int | None) -> bool:
    return tenant_id in _content_tenants


def describe() -> str:
    if _client is None:
        return "off (LANGFUSE_PUBLIC_KEY and LANGFUSE_SECRET_KEY are not set)"
    return f"on (text of tenants {sorted(_content_tenants)}; technical data only for the rest)" if _content_tenants else "on (technical data only, no text)"


def _safely(action, what: str):
    try:
        return action()
    except Exception:
        log.warning("observability: %s failed; the bot goes on", what, exc_info=True)
        return None


class _Scope:
    """The context managers of the SDK that are open, closed in reverse order, each one guarded: an exception on exit must not reach the turn."""

    def __init__(self):
        self._open = []

    def enter(self, manager):
        entered = manager.__enter__()
        self._open.append(manager)
        return entered

    def close(self):
        while self._open:
            manager = self._open.pop()
            _safely(lambda: manager.__exit__(None, None, None), "closing an observation")


class Generation:
    """What `generation` yields: `done(result)` fills in the output and the numbers; with Langfuse off it does nothing."""

    def __init__(self, observation=None, with_content: bool = False):
        self._observation, self._with_content = observation, with_content

    def done(self, result) -> None:
        if self._observation is None:
            return
        output = _safely(lambda: result.output.model_dump(mode="json"), "reading the output") if self._with_content else None
        _safely(lambda: self._observation.update(
            output=output, usage_details={"input": result.input_tokens, "output": result.output_tokens}, cost_details={"total": result.cost_usd},
            metadata={"latency_seconds": round(result.latency_seconds, 2), "attempts": result.attempts, "cache_read_tokens": result.cache_read_tokens, "cache_write_tokens": result.cache_write_tokens}),
            "recording a generation")

    def fail(self, error: BaseException) -> None:
        if self._observation is not None:
            _safely(lambda: self._observation.update(level="ERROR", status_message=type(error).__name__), "recording an error")


@contextlib.contextmanager
def generation(node: str, adapter, tenant_id: int, *, user: str, prompt_version: str | None):
    scope, generated = _Scope(), Generation()
    if _client is not None:
        with_content = content_allowed(tenant_id)

        def start():
            return scope.enter(_client.start_as_current_observation(
                as_type="generation", name=node, model=adapter.model, input={"user": user, "prompt_version": prompt_version} if with_content else {"prompt_version": prompt_version},
                metadata={"tenant_id": str(tenant_id), "provider": adapter.provider}))
        observation = _safely(start, "starting a generation")
        generated = Generation(observation, with_content)
    try:
        yield generated
    except BaseException as error:
        generated.fail(error)
        raise
    finally:
        scope.close()


@contextlib.contextmanager
def turn(tenant_id: int, salesperson_id: int, *, trace_id: str, text: str, messages: int):
    """One trace per turn; the session is the person, so a conversation reads as one."""
    scope, span = _Scope(), None
    if _client is not None:
        def start():
            from langfuse import propagate_attributes
            opened = scope.enter(_client.start_as_current_observation(
                as_type="span", name="turn", input=text if content_allowed(tenant_id) else None,
                metadata={"tenant_id": str(tenant_id), "salesperson_id": str(salesperson_id), "trace_id": trace_id, "messages": messages}))
            scope.enter(propagate_attributes(user_id=f"{tenant_id}:{salesperson_id}", session_id=f"{tenant_id}:{salesperson_id}", trace_name="turn",
                                             tags=[f"tenant:{tenant_id}"], metadata={"tenant_id": str(tenant_id)}))
            return opened
        span = _safely(start, "starting a turn")
    token = _turn_span.set(span)
    try:
        yield
    except BaseException as error:
        if span is not None:
            _safely(lambda: span.update(level="ERROR", status_message=type(error).__name__), "recording an error")
        raise
    finally:
        _turn_span.reset(token)
        scope.close()


def graph_callbacks(tenant_id: int | None) -> list:
    """The LangGraph integration of Langfuse (its «Agent Graphs» view: the path a message took through the nodes). Each node's span carries the node's state, which holds the text of the messages, so it follows the SAME allowlist as the text:
    only a tenant in `LANGFUSE_CONTENT_TENANTS` gets it; every other franchise has no node spans, only the turn and the model calls with technical data. The spans nest under the open `turn` span. The handler is our own
    (`graph_trace.py`): Langfuse's needs the whole `langchain` package. An error in it is never raised into the turn."""
    root = _turn_span.get()
    if _client is None or root is None or not content_allowed(tenant_id):
        return []
    try:
        from staff_bot_v2.graph_trace import NodeTracer
        return [NodeTracer(root)]
    except Exception:
        log.warning("observability: the node tracer could not start; the node spans are skipped", exc_info=True)
        return []


def flush() -> None:
    if _client is not None:
        _safely(_client.flush, "flushing")
