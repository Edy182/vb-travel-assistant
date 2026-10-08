# Index: staff bot redesign (LangGraph)

Start with `00-constitution.md`. Everything else is the specification, top to bottom: what the bot does, the
taxonomy, the graph, each subgraph and shared piece, the data model, the contracts and the work plan.

| # | Document | What it contains |
|---|---|---|
| 00 | `00-constitution.md` | Non-negotiable rules and how work is done so as not to deviate without warning |
| 01 | `01-function-inventory.md` | What the bot does today in production, function by function |
| 02 | `02-what-the-bot-does.md` | The 14 requests of the new bot, with their confirmed rules |
| 03 | `03-register-a-quote.md`, `03-register-a-sale.md` | Detail of requests 1 and 2, required fields per type |
| 04 | `04-taxonomy.md` | Objects, actions, tools, memory and the 9 cross-cutting guardrails |
| 05 | `05-graph.md` | Thread, state, verification against LangGraph, framework decisions, graph steps, Postgres test |
| 06 | `06-subgraph-register-convert.md` | Requests 1, 2, 3: register a quote/sale and convert |
| 07 | `07-subgraph-query.md` | Requests 4, 12: query and general questions |
| 08 | `08-subgraph-change-cancel.md` | Requests 5, 6: change a field and cancel |
| 09 | `09-subgraph-documents.md` | Requests 7, 8: save and ask for a file |
| 10 | `10-subgraph-payments.md` | Request 9: log and correct a payment |
| 11 | `11-subgraph-reminders.md` | Request 10: set, view, change and remove reminders |
| 12 | `12-subgraph-suppliers.md` | Request 11: supplier directory |
| 13 | `13-piece-understand.md` | The router: shortcuts, classification, gate |
| 14 | `14-piece-confirm.md` | Confirm before writing: the shared pause |
| 15 | `15-piece-ask-for-data.md` | Ask for a missing piece of data: the shared pause |
| 16 | `16-piece-respond.md` | Build the reply and the outbox |
| 17 | `17-piece-notify.md` | The clock: automatic notices and followup |
| 18 | `18-development-plan.md` | Phases, test pyramid, minimum spend, latency, SDD, Anthropic API |
| 19 | `19-data-model.md` | Complete database schema, verified against LangGraph and PostgreSQL |
| 20 | `20-contracts.md` | Vocabulary, state schema, sheets for the 13 model nodes, templates |
| 21 | `21-slice-plan.md` | The 9 development slices, with their rules, tasks and "done" |
| 22 | `22-ai-provider-and-channel.md` | Anthropic vs. other providers; Twilio vs. Meta direct; SDK vs. LangChain |
| 23 | `23-observability-langsmith.md` | When to integrate LangSmith, with a numeric threshold |
| 24 | `24-untrusted-content.md` | Guardrail 9: third-party content as data, not as instruction |
| 25 | `25-burst-intake.md` | Intake: idempotency by sid, burst with a trailing window (no Redis), failed-message queue |
| 26 | `26-postgres-durability.md` | LangGraph checkpointer: durability mode, `LANGGRAPH_STRICT_MSGPACK` (a real CVE), `search_path`, pruning |
| 27 | `27-outbox.md` | Sending: claiming with SKIP LOCKED, per-conversation order, backoff on retries, Twilio adapter |
| 28 | `28-twilio-limits.md` | Twilio's real button/list limits, a bug fix in `contracts.py`, how a button reaches the webhook |
| 33 | `33-service-and-webhook.md` | The service on Railway: webhook, downloads, worker, the text fallback for buttons, what to check before the first deploy |
| 34 | `34-files-and-chat-upload.md` | Reading PDFs and images (text first, transcription only when needed), the exported chat that Twilio cannot deliver (a one-hour upload page); PROPOSED, not built |
| 35 | `35-reading-links.md` | Reading the public link of a wholesaler's quote: an allowlist of portals, a separate browser service, the logo read by its own node; BUILT, not deployed (needs the renderer service) |
| 36 | `36-operations-by-folio.md` | Naming an operation by its folio ("cancela el folio 3"): read with a rule, looked up exactly inside the franchise, in every flow that identifies an operation; BUILT, not deployed |
| 29 | `29-model-interface.md` | Per-provider adapter (Anthropic/OpenAI/Google), verified with real calls; 3-provider comparison blocked until slice 1 |
| 30 | `30-llm-spend.md` | Per-call trace, daily/monthly caps per franchise, Anthropic cap errors identified |
| 31 | `31-langsmith-off.md` | Clients always wrapped with LangSmith, `LANGSMITH_TRACING` decides; a real compatibility bug found and patched |
| 32 | `32-message-count.md` | Counts inbound/outbound messages and Twilio's charge per franchise, alongside `llm_spend` |
| 42 | `42-tenant-isolation.md` | Isolation between franchises: how it works, comparison with OWASP/PostgreSQL/AWS practice, the audit of 2026-10-08 (two defects fixed) and what is still open |
| 43 | `43-failure-alerts.md` | Failure alerts to the administrator in Slack: when they go out, what they never carry, and what they do not cover |
| 44 | `44-permissions-per-person.md` | Three switches per staff member (see all, see commissions, see sensitive documents), enforced in the bot and the panel and set from the Equipo screen |

`staff_bot_v2/` holds the code (slice 0 plumbing and, from slice 1, `documents.py` and `nodes/`): `contracts.py`, `schema.py`, `inbound.py`, `outbound.py`,
`llm.py`, `spend.py`, `message_cost.py`, `dev.py` (local test databases) and its tests in
`staff_bot_v2/tests/`.
`diagramas/` holds each published artifact's source HTML, with its URL in `diagramas/README.md`.
`evals/staff_v2/` holds the router's evaluation set and the rule-case table (`rules.json`), with two free
validators: `validate_cases.py` and `validate_rules.py`.

## Status (2026-09-28)
Design complete. The 10 plumbing tasks of slice 0 (document 21) have code and tests: database schema,
contracts, intake, durability with Postgres (the first real use of `langgraph` in the repo), outbox,
Twilio limits, model interface with the 3 providers, spend per franchise, LangSmith off and
message count. Rules `TRA-01`, `TRA-02` and `TRA-06` have complete cases and `TRA-07` all but the owner alert;
`TRA-03`, `TRA-04`, `TRA-05` and `TRA-08` are blocked on slice 1 (document 21).
Pending from Edgar: a development workspace in Anthropic's console (the OpenAI/Gemini balance is already loaded
for future comparison tests), the WhatsApp sender in Twilio with the six templates.
