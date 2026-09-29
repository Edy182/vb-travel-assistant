# Minimal interface for calling the model (2026-09-28)

Document 21, slice 0, task 8 -- **only the first half**: the interface and the per-provider adapters. Comparing
the three providers on real nodes (router, file classifier, closure reason, payment,
PDF extraction -- document 22) stays blocked: those pieces are slice 1 onward and none exists
yet, neither its input/output schema nor an evaluation case. There's nothing to compare against without inventing it, and
that doesn't count as a comparison (constitution: "eval harness first, don't iterate blind"). Code in
`staff_bot_v2/llm.py`.

## What it does, in one sentence
A node calls `call_model(adapter, system=, user=, schema=)` and receives the output ALREADY validated against
that pydantic schema, plus tokens, cost and latency -- without the node knowing which provider is behind it.

## The three adapters, verified with real calls, not just read
Each one uses the provider's **native** structured-output mechanism (none "forces it with a
tool" as a fallback -- all three already offer real structured output). The signatures were taken by
inspecting the **installed** SDK, not a remembered version:

- **Anthropic** (`anthropic` 1.8.0): `output_config={"format": {"type": "json_schema", "schema": ...}}`.
  Doesn't send `temperature` -- this version removed it from `Messages.create()` (already documented in
  `requirements.txt`, it broke `/api/chat` in production on 2026-09-07).
- **OpenAI** (`openai` 2.16.0): Responses API, `text={"format": {"type": "json_schema", ...}}`, with
  `strict=False` on purpose (see below).
- **Google** (`google-genai` 1.65.0): `response_mime_type="application/json"` + `response_json_schema=...`.

## Two real failures that only appeared when actually calling
Neither was in the documentation read before writing the code; the first real call against each API
found them.

1. **Anthropic requires `additionalProperties: false` explicitly on every object in the schema.** Without it: `400
   "For 'object' type, 'additionalProperties' must be explicitly set to false"`. `pydantic.model_json_schema()`
   doesn't add it on its own. `_with_additional_properties_false()` was added, which walks the schema recursively (including whatever
   hangs off `$defs`) and injects the key where it's missing.
2. **`gpt-5-nano` rejects `temperature` entirely.** `400 "Unsupported parameter: 'temperature' is not
   supported with this model"` -- it's from the reasoning-model family, the same kind of restriction Anthropic
   already has. The OpenAI adapter stops sending it.

OpenAI's `strict=True` is **not** used on purpose: it requires the JSON Schema to have `additionalProperties: false`
at every level and every field marked `required` (no loose optionals), a shape pydantic doesn't generate that way by
default. `strict=False` + validating with pydantic afterward was preferred, instead of fighting that shape for a
test schema that isn't the final one.

## Models and prices chosen (verified 2026-09-28, not inherited)
| Provider | Model | Input / million | Output / million | Source |
|---|---|---|---|---|
| Anthropic | `claude-haiku-4-5-20251001` | $1.00 | $5.00 | claude.com/pricing (official) |
| OpenAI | `gpt-5-nano` | $0.05 | $0.40 | developers.openai.com/api/docs/pricing (official) |
| Google | `gemini-3.1-flash-lite` | $0.25 | $1.50 | ai.google.dev/gemini-api/docs/pricing (official) |

Table in `llm.py::USD_PRICE_PER_MILLION`. Check again if `llm_spend` (task 6) gives numbers that don't
match each provider's real invoice.

## Verified with real calls (not just the $0 tests)
`staff_bot_v2/tests/test_llm.py` has two groups:
- With a fake adapter, always run, $0: `call_model`'s retry when the output doesn't meet the
  schema, and the final error if retries run out.
- With the three real providers -- cost real cents, skip themselves unless
  `STAFF_BOT_RUN_REAL_MODEL_TESTS=1`, and each one skips separately if its key is missing.

Runs on 2026-09-28: Anthropic and Google, once, with all three keys set. OpenAI, twice -- the
first failed for lack of balance on the account (`RateLimitError 429 insufficient_quota /
credit_balance_exhausted`, not the code); after loading balance, the second run **passed**.
- **Anthropic: OK.** Validated output, real tokens and cost.
- **OpenAI: OK** (after loading balance). Validated output, real tokens and cost.
- **Google: OK.** Validated output, real tokens and cost.

All three adapters end up verified end to end with real calls, not just with the test schema
read.

## What's left pending, with a clear owner
- **The comparison of the 3 providers on real nodes** (document 22): blocked until the
  router, the file classifier, `interpret_reason`, `interpret_payment` and `transcribe_document` exist
  (slice 1 onward), with their own schemas and evaluation cases. "A node switches provider only if it
  wins with data" -- without those nodes there's no data to win or lose.
- **Google's schema compatibility** with optional fields (`default`) wasn't tested -- its list of
  supported JSON Schema keywords is shorter than pydantic's. Reviewed when a real schema
  (slice 1) needs it, not before (constitution, principle 1).

## Where it comes from
Official: `claude.com/pricing`, `developers.openai.com/api/docs/pricing`, `ai.google.dev/gemini-api/docs/pricing`,
and the installed source code of the three SDKs (`anthropic.types`, `openai.types.responses`,
`google.genai.types` -- read directly with `inspect`, not assumed from an earlier version). The two failures around
`additionalProperties` and `temperature` come from each API's real responses, not from documentation.
