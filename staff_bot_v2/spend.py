# -*- coding: utf-8 -*-
"""llm_spend: document 21, slice 0, task 6. Trace of every model call and
daily/monthly spend caps per tenant.

Depends on `staff_bot_v2/llm.py` (task 8, already built): wraps `call_model`
with (a) a budget check BEFORE calling -- so a call that's already known to
be rejected for money reasons isn't even attempted -- and (b) logging the
call AFTER, so the next check already counts it. The caps come from
`tenants.presupuesto_diario_usd` / `presupuesto_mensual_usd`, columns that
already existed since document 19 (that table's scope: only columns get
added to it, it's never recreated).

"Anthropic's spend-cap errors are not retried" (document 21): this is already
true in `llm.py` without doing anything here -- `call_model` only retries
`ValidationError`/`InvalidOutputError`, any exception from the provider's SDK
propagates as-is, a single time. What this file adds is TELLING THAT
EXCEPTION APART (so whoever reads it knows it was the provider saying no, not
a bug of ours) using the SDK's typed hierarchy -- Anthropic's official docs:
"catch the SDK's typed classes rather than string-matching error messages" --
verified 2026-09-28 against `docs.anthropic.com`, not assumed.

Nothing in this file imports `langgraph` or `langchain`.
"""
from __future__ import annotations

from typing import TypeVar

from pydantic import BaseModel

from staff_bot_v2 import alerts, llm, observability, prompts

T = TypeVar("T", bound=BaseModel)


class BudgetExceeded(Exception):
    """The TENANT's cap (`tenants.presupuesto_diario_usd` /
    `presupuesto_mensual_usd`), not the provider's -- see `ProviderCapError`
    for that other case. Raised BEFORE calling the model: there is no point
    attempting a call that's already known to cost money the tenant hasn't
    budgeted for."""


class ProviderCapError(Exception):
    """The provider (Anthropic, today; the others once it's their turn)
    rejected the call because of ITS OWN spend cap -- different from the
    tenant's. Document 21: not retried. `original` is the SDK's real
    exception, so no detail (request_id, etc.) is lost."""

    def __init__(self, provider: str, original: Exception):
        self.provider = provider
        self.original = original
        super().__init__(f"{provider} rejected the call because of its own spend cap: {original}")


def _is_provider_cap(provider: str, error: Exception) -> bool:
    """Verified against the installed SDK's exception hierarchy, not against
    message text (Anthropic's official docs, cited above). Only Anthropic is
    verified -- it's the production provider (document 22); OpenAI/Google
    carry the same idea unconfirmed against a real case, document 30."""
    if provider == "anthropic":
        import anthropic
        # 400 invalid_request_error: an org/workspace cap set by hand.
        # 429 rate_limit_error: can also be the usage tier's monthly cap, not
        # just a passing rate limit -- Anthropic's SDK already retries a 429
        # twice on its own (automatic backoff) before this is even seen, so
        # if it gets here a third attempt of ours would be pointless.
        return isinstance(error, (anthropic.RateLimitError, anthropic.BadRequestError))
    return False


def _timezone(conn, tenant_id: int) -> str:
    with conn.cursor() as cur:
        cur.execute("SELECT zona_horaria FROM tenants WHERE id = %s", (tenant_id,))
        row = cur.fetchone()
    return row[0] if row else "America/Mexico_City"


def spend_today(conn, tenant_id: int) -> float:
    """Sum of `cost_usd` for the TENANT's calendar day, not UTC's (same
    reason as `avisos.vence_local`, document 19: a calendar day is not the
    same instant in every timezone)."""
    with conn.cursor() as cur:
        cur.execute("""
            SELECT COALESCE(SUM(t.cost_usd), 0)
            FROM llm_traces t JOIN tenants te ON te.id = t.tenant_id
            WHERE t.tenant_id = %s
              AND (t.created_at AT TIME ZONE te.zona_horaria)::date = (now() AT TIME ZONE te.zona_horaria)::date
        """, (tenant_id,))
        (total,) = cur.fetchone()
    return float(total)


def spend_this_month(conn, tenant_id: int) -> float:
    with conn.cursor() as cur:
        cur.execute("""
            SELECT COALESCE(SUM(t.cost_usd), 0)
            FROM llm_traces t JOIN tenants te ON te.id = t.tenant_id
            WHERE t.tenant_id = %s
              AND date_trunc('month', t.created_at AT TIME ZONE te.zona_horaria)
                = date_trunc('month', now() AT TIME ZONE te.zona_horaria)
        """, (tenant_id,))
        (total,) = cur.fetchone()
    return float(total)


def check_budget(conn, tenant_id: int) -> None:
    """Raises `BudgetExceeded` if that tenant has ALREADY reached its daily
    or monthly cap. `NULL` in the column = no cap (not compared)."""
    with conn.cursor() as cur:
        cur.execute(
            "SELECT presupuesto_diario_usd, presupuesto_mensual_usd FROM tenants WHERE id = %s",
            (tenant_id,),
        )
        row = cur.fetchone()
    if row is None:
        return
    daily_budget, monthly_budget = row

    if daily_budget is not None:
        spent = spend_today(conn, tenant_id)
        if spent >= float(daily_budget):
            alerts.notify("budget_exceeded", conn, tenant_id, scope="diario")
            raise BudgetExceeded(
                f"daily cap reached for tenant {tenant_id}: ${spent:.4f} >= ${daily_budget}"
            )
    if monthly_budget is not None:
        spent = spend_this_month(conn, tenant_id)
        if spent >= float(monthly_budget):
            alerts.notify("budget_exceeded", conn, tenant_id, scope="mensual")
            raise BudgetExceeded(
                f"monthly cap reached for tenant {tenant_id}: ${spent:.4f} >= ${monthly_budget}"
            )


def log_call(conn, tenant_id: int, node: str, result: llm.CallResult,
             salesperson_id: int | None = None, prompt_version: str | None = None) -> None:
    """`prompt_version`: the fingerprint of the system prompt that was sent (`prompts.version_of`), so the cost, the latency and the quality of a node can be compared across prompt changes."""
    with conn.cursor() as cur:
        cur.execute("""
            INSERT INTO llm_traces
                (tenant_id, vendedor_id, node, provider, model,
                 input_tokens, output_tokens, cost_usd, latency_seconds, attempts, prompt_version,
                 cache_read_tokens, cache_write_tokens)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        """, (tenant_id, salesperson_id, node, result.provider, result.model,
              result.input_tokens, result.output_tokens, result.cost_usd,
              result.latency_seconds, result.attempts, prompt_version,
              result.cache_read_tokens, result.cache_write_tokens))
    conn.commit()


def converse_with_spend(conn, tenant_id: int, node: str, adapter, *, system: str, messages: list[dict], tools: list[dict], salesperson_id: int | None = None,
                        max_tokens: int = 1024, observed_user: str = "") -> llm.ToolTurn:
    """`call_model_with_spend` for one step of an agent loop (`llm.AnthropicAdapter.converse`): the tenant's budget is checked BEFORE every step (a loop of eight steps cannot go past it by more than one step), the provider's own
    cap is told apart and not retried, and every step is logged like any other call, so the cost of an agent turn is the sum of its rows in `llm_traces`."""
    adapter = NODE_ADAPTERS.get(node, adapter)
    check_budget(conn, tenant_id)
    prompt_version = prompts.version_of(system)
    with observability.generation(node, adapter, tenant_id, user=observed_user, prompt_version=prompt_version) as observed:
        try:
            turn = adapter.converse(system=system, messages=messages, tools=tools, max_tokens=max_tokens)
        except Exception as error:
            if _is_provider_cap(adapter.provider, error):
                alerts.notify("provider_cap", conn, tenant_id)
                raise ProviderCapError(adapter.provider, error) from error
            raise
        observed.done(turn.call)
    log_call(conn, tenant_id, node, turn.call, salesperson_id=salesperson_id, prompt_version=prompt_version)
    return turn


# A node that a variable moved to its own model (2026-10-16): set once at the start of the worker (`use_node_adapter`), empty in the tests and in the evals, which pass the adapter they want.
# Declared deviation from passing the adapter down: the small readers (reminders, payments, changes...) share ONE adapter in `turn`, and moving one of them would have moved them all, unmeasured. The node name is already in this call, so the choice lives here.
NODE_ADAPTERS: dict[str, llm.ProviderAdapter] = {}


def use_node_adapter(node: str, adapter: llm.ProviderAdapter | None) -> None:
    if adapter is None:
        NODE_ADAPTERS.pop(node, None)
    else:
        NODE_ADAPTERS[node] = adapter


def call_model_with_spend(
    conn, tenant_id: int, node: str, adapter: llm.ProviderAdapter, *,
    system: str, user: str, schema: type[T],
    salesperson_id: int | None = None, temperature: float = 0.0, max_tokens: int = 1024,
    retries: int = 1, attachments: tuple = (),
) -> llm.CallResult:
    """What a node calls in practice: checks the budget, calls the model,
    logs the spend. If the provider rejects it because of ITS OWN cap
    (`_is_provider_cap`), it's re-raised as `ProviderCapError` -- identified,
    not retried -- instead of letting the SDK's raw exception through without
    marking where it came from.

    Scope note: if the call fails schema validation after exhausting retries
    (`InvalidOutputError`), that token usage is NOT logged to `llm_traces` --
    `llm.py` doesn't expose tokens on a validation failure. This is a known
    gap, not fixed here (constitution, principle 1: the common case is that
    the retry does succeed; if `llm_spend` starts not matching the provider's
    real invoice, that's the moment to fix it, not before)."""
    adapter = NODE_ADAPTERS.get(node, adapter)
    check_budget(conn, tenant_id)
    prompt_version = prompts.version_of(system)
    with observability.generation(node, adapter, tenant_id, user=user, prompt_version=prompt_version) as observed:   # Langfuse: off unless its keys are set; it never raises (observability.py)
        try:
            result = llm.call_model(
                adapter, system=system, user=user, schema=schema,
                temperature=temperature, max_tokens=max_tokens, retries=retries, attachments=tuple(attachments),
            )
        except Exception as e:
            if _is_provider_cap(adapter.provider, e):
                alerts.notify("provider_cap", conn, tenant_id)
                raise ProviderCapError(adapter.provider, e) from e
            raise
        observed.done(result)
    log_call(conn, tenant_id, node, result, salesperson_id=salesperson_id, prompt_version=prompt_version)
    return result
