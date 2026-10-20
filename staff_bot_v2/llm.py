# -*- coding: utf-8 -*-
"""Minimal interface for calling the model (document 21, slice 0, task 8 --
only the interface and the provider adapters. Comparing the three providers
ON REAL NODES (router, file classifier, closure reason, payment, PDF
extraction -- document 22) stays blocked until those nodes exist: they are
slice 1+ pieces, none of them has an input/output schema or evaluation cases
yet. There is nothing to compare against without inventing one -- and "eval
harness first, don't iterate blind" (constitution) means that invention
doesn't count. What IS tested here, with real calls, is that the same
pydantic schema comes out equally validated against all three providers --
the plumbing, not the business decision.

A node (once it exists) calls `call_model(adapter, system=..., user=...,
schema=...)` and gets back a `CallResult` with the output ALREADY validated,
plus tokens, cost and latency -- so `spend.py` (task 6) can read from here
without touching every node again.

All three adapters use each provider's NATIVE structured-output mechanism,
verified 2026-09-28 by reading the installed SDK (not assumed from an older
version -- document 29):
- Anthropic (`anthropic` 1.8.0): `output_config={"format": {"type":
  "json_schema", "schema": ...}}`. Does NOT send `temperature`: this version
  removed it from `Messages.create` (already documented in requirements.txt).
- OpenAI (`openai` 2.16.0): Responses API, `text={"format": {"type":
  "json_schema", ...}}`, `strict=False` on purpose -- true strict mode
  requires the pydantic JSON Schema to have `additionalProperties: false` at
  every level and every field marked `required`, which pydantic doesn't
  generate that way by default; validating with pydantic AFTERWARD is
  preferred over fighting that shape.
- Google (`google-genai` 1.65.0): `response_mime_type="application/json"` +
  `response_json_schema=...`. Its list of supported JSON Schema keywords is
  shorter than pydantic's (no `default`, for example) -- schemas with
  optional fields can fail; documented as a known limit, not solved here
  (slice 1, once there's a real schema that needs it).

All three clients are wrapped with LangSmith (`wrap_anthropic`/`wrap_openai`/
`wrap_gemini`, document 21 task 7b, document 23) ALWAYS, in code -- what
`LANGSMITH_TRACING` turns on or off is whether those wrappers actually send
anything, not whether they exist (verified 2026-09-28:
`langsmith.utils.tracing_is_enabled()` returns `False` without that variable,
and with that, the wrapper makes no network call -- it behaves identically to
an unwrapped client). So the day observability needs to be turned on, it's
the variable, not this file.

Real bug found by actually wrapping, not in the docs: `langsmith` 0.14.1
wraps `client.completions.create` without checking it exists, and `anthropic`
1.8.0 no longer has that old API ("Text Completions"): it blows up with
`AttributeError` on construction. A fake `completions` is added before
wrapping (never actually called: nothing in this project uses that API) --
see `_NoCompletions`.

Nothing in this file imports `langgraph` or `langchain`.
"""
from __future__ import annotations

import os
import time
from dataclasses import dataclass
from typing import Protocol, TypeVar

import base64

from pydantic import BaseModel, ValidationError

T = TypeVar("T", bound=BaseModel)

# Price per million tokens (input, output), USD. Verified 2026-09-28 against
# each provider's official page (document 29) -- not a number inherited
# without checking (spend discipline). Check again if `spend.py` (task 6)
# gives numbers that don't match the real invoice.
USD_PRICE_PER_MILLION: dict[tuple[str, str], tuple[float, float]] = {
    ("anthropic", "claude-haiku-4-5-20251001"): (1.00, 5.00),
    ("anthropic", "claude-sonnet-5-5"): (2.00, 10.00),  # verified 2026-09-28, platform.claude.com/docs/en/about-claude/pricing
    ("anthropic", "claude-haiku-5-5"): (0.10, 0.50),  # for prompts up to 100,000 tokens; derived 2026-10-15 from the batch table (batch is 50 % of standard: $0.05 / $0.25), platform.claude.com/docs/en/build-with-claude/batch-processing -- check it on the pricing page
    ("openai", "gpt-5-nano"): (0.05, 0.40),
    ("google", "gemini-3.1-flash-lite"): (0.25, 1.50),
}


@dataclass(frozen=True)
class Attachment:
    """A file the model has to SEE (document 34): an image or a PDF. It goes before the text of the request, introduced by its `label` when it has one (Anthropic's vision and PDF guidance:
    the file first, then the question; several files each introduced by a short label)."""
    kind: str            # "image" or "pdf"
    media_type: str
    data: bytes
    label: str = ""


class InvalidOutputError(Exception):
    """The model answered something that doesn't meet the schema, after
    exhausting retries (document 05, error strategy: "the model gets an
    argument wrong: retry once; if it persists, ask the user" -- the second
    part is decided by the calling node, not this function)."""


@dataclass
class CallResult:
    output: BaseModel
    provider: str
    model: str
    input_tokens: int
    output_tokens: int
    cost_usd: float
    latency_seconds: float
    attempts: int
    cache_read_tokens: int = 0    # tokens of the prompt that were read from Anthropic's cache (0.1x the input price); `input_tokens` counts them too
    cache_write_tokens: int = 0   # tokens written to the cache by this call (1.25x for the 5 minute life, 2x for the hour)


CACHE_READ_MULTIPLIER = 0.1                    # Anthropic prompt caching, verified 2026-10-07 on the pricing page: a hit costs 0.1x the input price
CACHE_WRITE_MULTIPLIER = {"5m": 1.25, "1h": 2.0}


def _cost_usd(provider: str, model: str, input_tokens: int, output_tokens: int, cache_read_tokens: int = 0, cache_write_tokens: int = 0, cache_ttl: str = "5m") -> float:
    """`input_tokens` is the TOTAL of the prompt (what was read from the cache and what was written to it included); the cached parts are priced apart."""
    input_price, output_price = USD_PRICE_PER_MILLION[(provider, model)]
    plain = input_tokens - cache_read_tokens - cache_write_tokens
    cost = plain * input_price + cache_read_tokens * input_price * CACHE_READ_MULTIPLIER + cache_write_tokens * input_price * CACHE_WRITE_MULTIPLIER.get(cache_ttl, 1.25) + output_tokens * output_price
    return cost / 1_000_000


def _with_additional_properties_false(schema: dict) -> dict:
    """Anthropic requires `additionalProperties: false` explicitly on EVERY
    object in the schema (proven 2026-09-28 with a real call: without this,
    400 "For 'object' type, 'additionalProperties' must be explicitly set to
    false"). `pydantic.model_json_schema()` does not add it on its own, so
    it's injected here, recursively -- including whatever hangs off `$defs`,
    not just the top level."""
    if isinstance(schema, dict):
        if schema.get("type") == "object" and "additionalProperties" not in schema:
            schema = {**schema, "additionalProperties": False}
        return {key: _with_additional_properties_false(value) for key, value in schema.items()}
    if isinstance(schema, list):
        return [_with_additional_properties_false(v) for v in schema]
    return schema


class ProviderAdapter(Protocol):
    provider: str
    model: str

    def call(self, *, system: str, user: str, schema: type[T],
              temperature: float = 0.0, max_tokens: int = 1024) -> CallResult:
        """(An adapter that is given files also takes `attachments=`; `call_model` only passes it when there are some, so a text-only adapter never sees the argument.)
        Makes the call and returns the output ALREADY validated against
        `schema`. Raises `InvalidOutputError` if it doesn't -- lets the
        provider's own exception (spend cap, network, etc.) propagate as-is,
        without wrapping it: document 05 says those errors are not retried
        here."""
        ...


def call_model(adapter: ProviderAdapter, *, system: str, user: str,
                schema: type[T], temperature: float = 0.0, max_tokens: int = 1024,
                retries: int = 1, attachments: tuple = ()) -> CallResult:
    """One retry if the output doesn't meet the schema (document 05), with
    the SAME adapter -- the node decides the provider, not this function."""
    last_error: Exception | None = None
    for attempt in range(retries + 1):
        try:
            extra = {"attachments": attachments} if attachments else {}
            result = adapter.call(system=system, user=user, schema=schema,
                                   temperature=temperature, max_tokens=max_tokens, **extra)
            result.attempts = attempt + 1
            return result
        except (ValidationError, InvalidOutputError) as e:
            last_error = e
    raise InvalidOutputError(f"invalid output after {retries + 1} attempt(s): {last_error}")


class _NoCompletions:
    """See module docstring: minimal patch so `wrap_anthropic` from langsmith
    0.14.1 doesn't blow up against `anthropic` 1.8.0, which no longer has the
    Completions API. Never actually called."""

    def create(self, *args, **kwargs):
        raise NotImplementedError("Anthropic's Completions API doesn't exist in this SDK")


# The SDK's defaults are a 10 minute timeout and 2 automatic retries, retrying timeouts too (Anthropic SDK docs): one hung call could hold the
# single worker for up to 30 minutes, and nobody else would be answered. A reading takes ~3.5 s (12 s worst measured), so 30 s is generous; one retry.
# Worst case per call: CALL_TIMEOUT_SECONDS * (1 + CALL_MAX_RETRIES) = 60 s. `inbound.LEASE_SECONDS` is derived from this (see there).
CALL_TIMEOUT_SECONDS = 30.0
CALL_MAX_RETRIES = 1
# A call that carries FILES (the transcription of images and scanned PDFs) takes longer: a 9-page PDF with 28,000 characters of text-layer junk (Gisela's Punta Cana, 2026-10-05) timed out at 30 s and the person would have been
# told «no pude leer el archivo». 90 s, and the SDK's retry stays at one (it also covers a connection error, a 429 and a 5xx or 529, which a first version without retries lost): the worst case of such a call is 180 s, the same
# factor of two as the text calls (document 34).
FILE_CALL_TIMEOUT_SECONDS = 90.0
FILE_CALL_MAX_RETRIES = 1


class AnthropicAdapter:
    provider = "anthropic"

    def __init__(self, api_key: str, model: str = "claude-haiku-4-5-20251001", effort: str | None = None, thinking: str | None = None, cache: str | None = None):
        import anthropic
        from langsmith.wrappers import wrap_anthropic

        client = anthropic.Anthropic(api_key=api_key, timeout=CALL_TIMEOUT_SECONDS, max_retries=CALL_MAX_RETRIES)
        files_client = client.with_options(timeout=FILE_CALL_TIMEOUT_SECONDS, max_retries=FILE_CALL_MAX_RETRIES)
        for each in (client, files_client):
            if not hasattr(each, "completions"):
                each.completions = _NoCompletions()  # see _NoCompletions
        self._client = wrap_anthropic(client)
        self._files_client = wrap_anthropic(files_client)   # the same account, with the longer timeout of a call that carries files
        self.model = model
        self.effort = effort      # `output_config.effort` (low, medium, high...): None sends nothing and the model runs at its own default. Chosen by measurement per node (document 40, the effort sweep).
        env_cache = os.environ.get("PROMPT_CACHE", "").strip().lower()
        self.cache = cache or (env_cache if env_cache in CACHE_WRITE_MULTIPLIER else None)   # "5m" or "1h": mark the system prompt as cacheable (reads cost 0.1x). None: off. Switched on by the variable PROMPT_CACHE, so it is undone without a deploy.
        self.thinking = thinking  # the `thinking.type` ("adaptive", "between_tools"...): None sends nothing

    def converse(self, *, system: str, messages: list[dict], tools: list[dict], max_tokens: int = 1024) -> ToolTurn:
        """ONE model step of an agent loop (2026-10-19, document 50): the conversation so far, the tools it may call, and what it answered: text, tool calls, or both. The caller runs the tools and calls again; this
        never loops by itself. The system prompt and the tools are marked cacheable (they are the same on every step of every turn)."""
        t0 = time.perf_counter()
        cache = getattr(self, "cache", None) or "5m"
        control = {"type": "ephemeral"} if cache == "5m" else {"type": "ephemeral", "ttl": cache}
        cached_tools = [dict(tool) for tool in tools]
        if cached_tools:
            cached_tools[-1]["cache_control"] = control
        response = self._client.messages.create(model=self.model, system=[{"type": "text", "text": system, "cache_control": control}], tools=cached_tools, messages=messages, max_tokens=max_tokens)
        usage = response.usage
        read = getattr(usage, "cache_read_input_tokens", 0) or 0
        written = getattr(usage, "cache_creation_input_tokens", 0) or 0
        total_input = usage.input_tokens + read + written   # Anthropic reports `input_tokens` WITHOUT the cached parts
        call = CallResult(output=None, provider=self.provider, model=self.model, input_tokens=total_input, output_tokens=usage.output_tokens,
                          cost_usd=_cost_usd(self.provider, self.model, total_input, usage.output_tokens, read, written, cache), latency_seconds=time.perf_counter() - t0, attempts=1,
                          cache_read_tokens=read, cache_write_tokens=written)
        return ToolTurn(content=[block.model_dump(exclude_none=True) for block in response.content], stop_reason=response.stop_reason, call=call)

    @staticmethod
    def _content(user: str, attachments) -> "str | list[dict]":
        """The user turn: the text alone, or the files first (each one preceded by its label) and then the text. Base64, so nothing is stored on Anthropic's side beyond the request (its FAQ)."""
        if not attachments:
            return user
        blocks: list[dict] = []
        for item in attachments:
            if item.label:
                blocks.append({"type": "text", "text": f"{item.label}:"})
            source = {"type": "base64", "media_type": item.media_type, "data": base64.b64encode(item.data).decode("ascii")}
            blocks.append({"type": "document" if item.kind == "pdf" else "image", "source": source})
        blocks.append({"type": "text", "text": user})
        return blocks

    def call(self, *, system, user, schema, temperature=0.0, max_tokens=1024, attachments=()) -> CallResult:
        t0 = time.perf_counter()
        output_config = {"format": {"type": "json_schema", "schema": _with_additional_properties_false(schema.model_json_schema())}}
        effort, thinking = getattr(self, "effort", None), getattr(self, "thinking", None)   # getattr: the tests build the adapter without its constructor
        if effort:
            output_config["effort"] = effort
        extra = {"thinking": {"type": thinking}} if thinking else {}
        cache = getattr(self, "cache", None)
        if cache:   # the system prompt is the same for every tenant and every call of a node: it is the part worth caching (document 40, cost plan)
            control = {"type": "ephemeral"} if cache == "5m" else {"type": "ephemeral", "ttl": cache}
            system = [{"type": "text", "text": system, "cache_control": control}]
        response = (self._files_client if attachments else self._client).messages.create(
            model=self.model,
            system=system,
            messages=[{"role": "user", "content": self._content(user, attachments)}],
            max_tokens=max_tokens,
            output_config=output_config,
            **extra,
        )
        # Some models (Sonnet 5.5) answer with a thinking block BEFORE the text
        # block, so the text is not always content[0]: found 2026-09-28 by
        # running the same evaluation on a second model.
        text = next((block.text for block in response.content if block.type == "text"), None)
        if text is None:
            raise InvalidOutputError(f"no text block in the response (stop_reason={response.stop_reason})")
        try:
            output = schema.model_validate_json(text)
        except ValidationError as e:
            raise InvalidOutputError(str(e)) from e
        usage = response.usage
        read = getattr(usage, "cache_read_input_tokens", 0) or 0
        written = getattr(usage, "cache_creation_input_tokens", 0) or 0
        total_input = usage.input_tokens + read + written   # Anthropic reports `input_tokens` WITHOUT the cached parts
        return CallResult(
            output=output, provider=self.provider, model=self.model,
            input_tokens=total_input,
            output_tokens=usage.output_tokens,
            cost_usd=_cost_usd(self.provider, self.model, total_input, usage.output_tokens, read, written, cache or "5m"),
            latency_seconds=time.perf_counter() - t0, attempts=1,
            cache_read_tokens=read, cache_write_tokens=written,
        )


@dataclass
class ToolTurn:
    """One step of a conversation with tools (`AnthropicAdapter.converse`): the model's content blocks (text and tool calls, as plain dicts so they can be sent back), why it stopped and what the call cost (the same record the structured calls leave)."""
    content: list[dict]
    stop_reason: str
    call: "CallResult"


class OpenAIAdapter:
    provider = "openai"

    def __init__(self, api_key: str, model: str = "gpt-5-nano"):
        import openai
        from langsmith.wrappers import wrap_openai
        self._client = wrap_openai(openai.OpenAI(api_key=api_key))
        self.model = model

    def call(self, *, system, user, schema, temperature=0.0, max_tokens=1024, attachments=()) -> CallResult:
        if attachments:
            raise NotImplementedError(f"the {self.provider} adapter does not take files: production reads images and PDFs with Anthropic only (document 34)")
        # Does NOT send `temperature`: proven 2026-09-28 with a real call --
        # gpt-5-nano rejects it with 400 "Unsupported parameter: 'temperature'
        # is not supported with this model" (it's from the reasoning-model
        # family, same as Anthropic dropping the parameter from
        # Messages.create in its 1.x). `temperature` is kept in the signature
        # to match the same contract as the other two adapters, but this
        # provider/model doesn't accept it.
        t0 = time.perf_counter()
        response = self._client.responses.create(
            model=self.model,
            instructions=system,
            input=user,
            max_output_tokens=max_tokens,
            text={"format": {
                "type": "json_schema",
                "name": schema.__name__,
                "schema": schema.model_json_schema(),
                "strict": False,  # see module docstring: strict=True requires a different schema shape
            }},
        )
        try:
            output = schema.model_validate_json(response.output_text)
        except ValidationError as e:
            raise InvalidOutputError(str(e)) from e
        usage = response.usage
        return CallResult(
            output=output, provider=self.provider, model=self.model,
            input_tokens=usage.input_tokens, output_tokens=usage.output_tokens,
            cost_usd=_cost_usd(self.provider, self.model, usage.input_tokens, usage.output_tokens),
            latency_seconds=time.perf_counter() - t0, attempts=1,
        )


class GoogleAdapter:
    provider = "google"

    def __init__(self, api_key: str, model: str = "gemini-3.1-flash-lite"):
        from google import genai
        from langsmith.wrappers import wrap_gemini
        # wrap_gemini is in beta per the library itself (langsmith 0.14.1
        # flags it with LangSmithBetaWarning) -- used anyway, it's the only
        # thing the official docs offer for this provider.
        self._client = wrap_gemini(genai.Client(api_key=api_key))
        self.model = model

    def call(self, *, system, user, schema, temperature=0.0, max_tokens=1024, attachments=()) -> CallResult:
        if attachments:
            raise NotImplementedError(f"the {self.provider} adapter does not take files: production reads images and PDFs with Anthropic only (document 34)")
        from google.genai import types
        t0 = time.perf_counter()
        response = self._client.models.generate_content(
            model=self.model,
            contents=user,
            config=types.GenerateContentConfig(
                system_instruction=system,
                temperature=temperature,
                max_output_tokens=max_tokens,
                response_mime_type="application/json",
                response_json_schema=schema.model_json_schema(),
            ),
        )
        try:
            output = schema.model_validate_json(response.text)
        except ValidationError as e:
            raise InvalidOutputError(str(e)) from e
        usage = response.usage_metadata
        input_tokens = usage.prompt_token_count or 0
        output_tokens = usage.candidates_token_count or 0
        return CallResult(
            output=output, provider=self.provider, model=self.model,
            input_tokens=input_tokens, output_tokens=output_tokens,
            cost_usd=_cost_usd(self.provider, self.model, input_tokens, output_tokens),
            latency_seconds=time.perf_counter() - t0, attempts=1,
        )
