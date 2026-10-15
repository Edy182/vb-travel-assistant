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

## Moving the router and the query path to another model, by variable (2026-10-15)
`ROUTER_MODEL` moves `classify_request` and `QUERY_MODEL` moves the query path (`plan_query` and `compose_answer`), both read once at the start of the worker (`service.model_from_env`). **Unset or empty is Sonnet 5.5 (what runs today), so the way back is to delete the variable.** A model that is not in `llm.USD_PRICE_PER_MILLION` stops the start: its first call would fail at the cost line, on a real message. The query path used to follow the router's adapter; it now has its own, so the two move independently. `READ_MATERIAL_MODEL` and the two agents (documents, change) are NOT moved by a variable: `register_model` also serves the reminder and payment agents, the document reader and `transcribe_document`, none of which was measured on another model.

Why: `claude-haiku-5-5` (about $0.10 / $0.50 per million tokens, 20 times less than Sonnet 5.5; derived from the batch table of platform.claude.com/docs/en/build-with-claude/batch-processing, to be checked on the pricing page) measured on 2026-10-15, one pass each unless said: router 187 cases 183, 183 and 182 (Sonnet ~185; the fixed misses are r13 and e36, which Sonnet also misses; r44, of02, of05, r25 and n13 move between passes and almost always answer «unclear» instead of acting); 60 conversation scenarios with the router on Haiku 5.5, 53/60, the 7 failures being among the 8 that fail with Sonnet too; `plan_query` 51/52 (f05); `read_material` 79/79 (text only: **not measured with real images or PDFs**, which is why it stays on Sonnet for now). `compose_answer` has no eval cases: before switching `QUERY_MODEL`, run the `query_*` scenarios of `conversations_real.py` and read the answers.
