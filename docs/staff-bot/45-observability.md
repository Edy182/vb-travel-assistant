# 45 - Observability with Langfuse (2026-10-16)

Edgar asked for complete observability during the free trial of the first franchises. `staff_bot_v2/observability.py` sends to Langfuse one **trace per turn** (`runner.run_turn`, one **session per person**: `tenant:person`) and, inside it, one **generation per model call** (`spend.call_model_with_spend`, the one place the nodes call a model): node, model, tokens, cost in dollars, latency, attempts, cache tokens and the prompt version. The system prompts are never sent, only their version.

## Switches (all are Railway variables on `staff-bot-worker`; nothing needs a deploy to undo)
- **`LANGFUSE_PUBLIC_KEY` + `LANGFUSE_SECRET_KEY`**: without both, it is off and the code does nothing. `LANGFUSE_HOST` picks the region (EU is the SDK default; US is `https://us.cloud.langfuse.com`). `LANGFUSE_ENVIRONMENT` defaults to `production`.
- **`LANGFUSE_CONTENT_TENANTS=1,4`** (tenant ids) is an **allowlist**: the text of the messages and the outputs of the models go only for those tenants; every other franchise sends only the technical data. A franchise onboarded later sends no text until someone adds it here, so forgetting is the safe mistake (the first version was «everyone but the excluded», changed on 2026-10-16 before any other franchise came in). The old `LANGFUSE_CONTENT=all` is ignored on purpose.
- The worker log says at start which one is on: `observability (Langfuse): on (text of tenants [1]; technical data only for the rest)`.

## What protects the data
- **Never breaks a turn**: every call into the SDK is wrapped and a failure is logged (`test_observability.py`, «langfuse down»); the SDK sends in a background thread. A Langfuse outage costs observability, not an answer.
- **Mask before sending** (`mask`): phone numbers, card and account numbers (nine digits or more) and emails. **Names and amounts are NOT masked**: that is why a franchise is added to the list only with its franchises' written consent (pilot terms and a privacy notice that names Langfuse as a processor, `docs/legal`), and why the default is technical data only.
- **Langfuse Cloud Hobby (free)**: 50,000 units a month, 2 users, **30 days of data** (older data is not shown; the plan has no audit log of who looked). Only Edgar's account should exist. If the volume or the privacy asks for it, Langfuse can be installed on our own Railway (about six services: web, worker, Postgres, ClickHouse, Redis, S3), where retention and the audit log are paid features; the code does not change, only the keys and `LANGFUSE_HOST`.

## Declared limits and things to check with real keys
- The legacy `mask` of the SDK is used (the recommended `mask_otel_spans` works on raw spans; ours are written through the SDK API).
- LangGraph may run a node in another thread: if the SDK context does not follow, that generation appears as its own trace instead of inside the turn. To be checked the first day with real keys; the cost and the node are right either way.
- `cost_details` carries OUR cost (`llm.USD_PRICE_PER_MILLION`), not Langfuse's own price table, so a model it does not know is still priced.
- Not built yet: evaluation datasets from `evals/staff_v2`, scores per turn, and the retention job (not needed on Hobby).

## SDK version (2026-10-16)
The first deploy used the Python SDK 3.x and the Cloud UI v4 showed nothing for many minutes: data from SDK versions older than 4.7 reaches the new unified table with a delay of up to ten minutes ([Langfuse FAQ](https://langfuse.com/faq/all/how-long-until-traces-appear)). The requirement is now `langfuse>=4.7,<5`, which writes the v4 data model natively (same calls: `start_as_current_observation`, `propagate_attributes`, `mask`).

## The graph of each message (2026-10-16)
Langfuse's **Agent Graphs** view ([docs](https://langfuse.com/docs/observability/features/agent-graphs)) draws, for one trace, the nodes that ran and how they connect (aggregated, or expanded in execution order). It is inferred from observations whose type is not `span`, `event` or `generation`, so `staff_bot_v2/graph_trace.py` records every node of the turn graph as an observation of type `chain`, nested like the graph (a subgraph is a node that contains nodes) and ultimately under the `turn` span. It is a callback handler of `langchain-core` written here, because Langfuse's own `langfuse.langchain.CallbackHandler` imports the whole `langchain` package and this project does not use it.

**It follows the same allowlist as the text**: a node's span carries the state it received and returned, which holds the messages (masked, long fields cut at 4,000 characters), so only the tenants in `LANGFUSE_CONTENT_TENANTS` get node spans. Every other franchise has the turn and its model calls with technical data only. Each node is one unit of the free plan's 50,000 a month.

**Checked offline** with an in-memory exporter and a two-level graph (`test_observability.py`): the nodes come out as `chain` spans nested like the graph, the phone number inside a node's state is masked, a tenant outside the list gets only the `turn` span. **Not checked until it is live:** how the graph view looks in the Cloud UI with the real bot (open a trace of Polaris, the «graph» toggle at the top left of the trace).

The static map of the whole code (every node and subgraph, not what one message did) is drawn by `python scripts/draw_staff_graph.py` into `diagramas/grafo-generado.html`.
