# Observability: integrate LangSmith in the future? (draft, 2026-09-27)

Answers Edgar's question: whether it's worth developing with a later LangSmith integration in mind, when there are more franchises. It updates the "no LangSmith for now" decision from document 05 (section 5) and document 18 (point 4)
with a numeric threshold and a concrete pattern so as not to close the door. The decisions marked as a proposal were resolved by Claude on Edgar's delegation; they can be reverted.

## What LangSmith is, in one sentence
It's LangChain's service for seeing, in a console, every model call the bot made: what was sent to it, what it answered, how long it took and how much it cost. It's production observability, not the graph (that's LangGraph, already decided) nor
the testing before launch (that's the evaluations in document 18). It's a separate service, with its own cost and its own data policy.

## What the official documentation says
- **It works with Anthropic's SDK directly, without LangChain.** The `wrap_anthropic` wrapper (Python) wraps the `anthropic` client in a single line and doesn't require LangChain's models: `client = wrap_anthropic(anthropic.Anthropic())`.
  It matches the decision in section C of document 22 (direct SDK inside the nodes).
- **It's turned on and off with an environment variable** (`LANGSMITH_TRACING`), without touching the code once the wrapper is in place.
- **Pricing (langchain.com/pricing):** the free plan ("Developer") includes up to 5,000 base traces a month per organization, and after that it's charged by usage; the Plus plan costs 39 dollars per seat per month with 10,000 traces included.
  Self-hosting it (so the data doesn't leave our infrastructure) is an Enterprise feature, with custom pricing.
- **Anthropic, in its official evaluations guide ("Demystifying evals for AI agents"):** it distinguishes automated evaluations, which run before launch and on every change, from production monitoring, which "comes in after launch
  to catch drift and real-world failures that evaluations don't anticipate". It recommends combining both, not choosing one. LangSmith falls in the second category.

## Why "no LangSmith for now" was still the right decision, with the reason put to the test
Document 05 justified it with the monthly seat cost against the total budget. With the trace count, a more precise reason emerges. With your real traces' data from September 23 to 26, about 22 turns a day across
2 people and about 3 model steps per turn (`router`, plus the subgraph node, plus sometimes an extraction one), that comes to the order of 33 traces per person per day, or about 1,000 a month per person. **With 3 people per franchise, a single
active franchise would exhaust the free plan's 5,000 traces in under two months**, and with 2 or 3 franchises it would exhaust it in the first month. It's a count with very little data and done by me; it's useful for the order of magnitude, not for budgeting.

## The point to resolve before sending any data: privacy
LangSmith in the cloud stores the traces on LangChain's infrastructure, outside ours. A trace from this bot carries clients' names, phone numbers and sometimes the text of an itinerary. It's the same unresolved point already noted
in document 22 for the model providers (what Mexican data-protection law requires to send clients' data to a third party in the United States, and what the provider's data-processing contract says). I didn't review it here
either. Self-hosting LangSmith avoids sending the data to its cloud, but it's an Enterprise feature, with its own price and paperwork.

## Proposal: design to be able to turn it on, not turn it on now
1. **Don't activate LangSmith now.** There's already an own trace (document 05, `trace` table) that costs nothing and sends nothing to a third party; today's usage is two people and justifies neither the spend nor the unresolved privacy risk.
2. **Do leave the door open from slice 0**, at almost no cost: the minimal interface for calling the model (document 22) wraps each provider's client with `wrap_anthropic` (or its equivalent) **behind a flag that's off by
   default** (`LANGSMITH_TRACING=false`). The day it's wanted for measuring, the flag is turned on and the account is created, without touching the nodes' code. It's my own proposal, not a documentation recommendation, which doesn't talk about when to adopt it. (Built, document 31.)
3. **Review the decision when the first of these happens:** the real count of model calls (which `llm_spend` already stores) gets close to 5,000 a month, or there are 3 or more active franchises, or something is needed that the `trace` table doesn't do well
   on its own: dashboards, automatic alerts or comparing latency across franchises. Until then, the `trace` table and the evaluations (document 18) cover what's needed, as Anthropic's guide recommends for this stage.
4. **Before activating it with real client data**, resolve the privacy point above, same as for any model provider.

## Where it comes from
Official: LangSmith and its Anthropic wrapper, its pricing table, Anthropic's evaluations guide. Our own judgment: the per-franchise trace count (with very little data), the review threshold and the design with the flag off.
**Not verified:** the price per trace outside the plans (the page only says "pay per use"); the privacy requirements for Mexican clients' data.
