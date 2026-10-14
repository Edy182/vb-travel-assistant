# llm_spend: trace and caps per tenant (2026-09-28)

Document 21, slice 0, task 6. Depends on `staff_bot_v2/llm.py` (task 8, already built). Code in
`staff_bot_v2/spend.py`.

## What it does, in one sentence
Before every model call, it checks whether that tenant has already reached its daily or monthly spend cap; after
every call, it records what it cost. A node calls `call_model_with_spend(conn, tenant_id, node, adapter,
...)` instead of `llm.call_model(...)` directly, and doesn't have to do anything else.

## The caps already existed, they weren't invented here
`tenants.presupuesto_diario_usd` and `presupuesto_mensual_usd` (daily and monthly budget) were added in `schema.py` since slice 0,
task 2 (document 19) -- before there was anything to fill them. `spend.py` is the first thing that reads them.
`NULL` in either column means "no cap": it isn't compared, it never blocks.

## `llm_traces`: a new table, not in the original document 19
Same pattern as `pending_bursts` (document 25) and `available_at` (document 27): added while building
this task, when `llm.py` (task 8) already returned cost/tokens/latency and there was nowhere to store them. One
row per call, with `node` (which part of the bot made it), provider, model, tokens on each side, cost, latency
and attempts.

## The day and the month are the tenant's, not UTC's
`spend_today`/`spend_this_month` compare using `tenants.zona_horaria` (the same column that already existed for
`notifications.expires_local`, document 19: "a calendar day is not the same instant in every timezone"). A
tenant in Mexico and another in a different timezone don't share the same midnight cutoff.

## Anthropic's spend-cap errors, verified against the official docs
The task says "handling Anthropic's spend-cap errors (not retried)." Verified on 2026-09-28 against
`platform.claude.com/docs/en/api/errors`, not from memory:
- **400 `invalid_request_error`** (`anthropic.BadRequestError`): an organization or *workspace* cap set by
  hand in the console.
- **429 `rate_limit_error`** (`anthropic.RateLimitError`): can be a passing rate limit, or the usage tier's
  monthly cap -- "a tier spend-cap 429 has no `retry-after` header and keeps failing until access
  resumes". Anthropic's SDK already retries a 429 twice on its own, with backoff, before this reaches our
  code -- if it arrives anyway, a third attempt of ours wouldn't do anything.

**It was already not being retried, without writing anything new to achieve it**: `call_model` (document 29) only catches
`ValidationError`/`InvalidOutputError` in its retry loop; any exception from the provider's SDK already
propagated immediately. What `spend.py` does add is **identifying** that exception
(`_is_provider_cap`, via the SDK's typed hierarchy, not by message text -- the official docs
explicitly ask for it that way) and re-raising it as `ProviderCapError`, so whoever reads it knows it was the
provider who said no, not a bug of ours.

**Only Anthropic is verified.** OpenAI and Google carry the same idea (`_is_provider_cap` already
accounts for them in its signature) but unconfirmed against a real case -- Anthropic is the production provider
(document 22), the other two are for comparison. Completed when needed, not before.

## Tested without spending money to trigger the error
`test_is_provider_cap_tells_anthropic_rate_limit_apart_from_other_errors` builds a real
`anthropic.RateLimitError` (the same class a real call would raise) with an HTTP 429 response
built by hand, instead of exhausting a real budget to force it. It's the SDK's real exception, with its
real hierarchy -- not a generic double that just looks similar.

## Known gap, not fixed here
If a call fails schema validation after exhausting retries (`InvalidOutputError`), that token consumption
is NOT recorded in `llm_traces` -- `llm.py` doesn't expose tokens on a validation failure. The common case
is that the retry does work; if `llm_spend` starts not matching some provider's real invoice, that
is the moment to fix it (constitution, principle 1), not before.

## Where it comes from
Official: `platform.claude.com/docs/en/api/errors` (error types, typed exception hierarchy), and the
installed source code of `anthropic` (`RateLimitError`, `BadRequestError`, confirmed with `inspect`). My own
judgment: grouping by tenant with the day/month in its timezone, and the known gap above.

## Cost sweep with other models (2026-10-14, Edgar: «vamos a bajar el costo lo más posible probando con otros modelos»)

Measured with `evals/staff_v2/run_node_cases.py` (one pass each, production prompts, text only: the Google and OpenAI adapters do not take files, so `read_material` cannot move). **Router (187 cases):** Sonnet 5.5 ~185 (~$1.5), Haiku 4.5 161 ($0.55), Gemini 3.5 Flash-Lite 168 default ($0.13), 174 at `--effort medium` ($0.33), 174 at `high` ($0.49). The router is NOT moved: the cheap models fail the short replies that depend on the conversation («sí», «el pasaporte») and ambiguous amounts («ponle 10 mil» must stay unclear). **plan_query (52 cases):** Sonnet ~52, Haiku 50 ($0.21), GPT-5-mini 49 ($0.085), Gemini 3.5 Flash-Lite 49 ($0.04), GPT-4.1-mini 48 ($0.05), GPT-5-nano 5 (a reasoning model that spends its token budget thinking). `plan_query` is 11 % of the AI cost, so moving it saves 5 to 10 % of the total and it would add a provider (the data contract and the privacy notice, `docs/legal`, must list it). Nothing was changed in production.

**Tooling changes.** `llm.py`: prices of the candidates (NOT verified against the official pages, which did not load; third-party trackers), Google adapter with `thinking_level` and the thinking tokens counted as output (before, the printed cost was lower than the invoice). Runner: a model that cannot fill the schema counts as a failed case instead of aborting the sweep; a transient error (503, 429, overloaded) is waited for and retried; `--effort` sets the thinking level of Gemini.
