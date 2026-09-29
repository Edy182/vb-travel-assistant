# Shared piece: understand (draft, 2026-09-26)

Diagram and tables: artifact "Understand piece". The decisions marked as a proposal were resolved by Claude on
Edgar's delegation; they can be reverted. It's the graph's front door: it decides what the person wants and which step it goes to.

## Structure
`read_context` (retrieval) → `shortcuts` (code) → `classify_request` (model) → `gate` (code) →
`route`. If something isn't clear: `ask_for_data`; if it's unrelated to the work: `out_of_scope`; if the model fails:
`fail_safe`. It's a subgraph with a single model node.

## Decisions (proposal)
1. **Buttons with an identifier don't go through the model.** Confirm or Cancel resumes its pause; Done and
   Postpone go to reminders; Log payment goes to payments. Our own judgment, backed by the principle of rules
   in code before the model.
2. **Strict-schema output and a forced label.** Official Anthropic source (platform.claude.com,
   "Structured outputs" and "Strict tool use"): to classify, a tool with a fixed-values field
   (enum) and a `tool_choice` that forces its use; with `strict: true` the output meets the schema.
3. **Routing:** the *routing* pattern and `Command` or conditional edges, official from LangGraph
   (docs.langchain.com/oss/python/langgraph/graph-api).
4. **No model confidence percentage.** Third-party guides (futureagi, Respan and others) say the
   confidence the model reports is poorly calibrated, and that thresholds are useless until calibrated with data.
   Instead there's a "not clear" output and the gate acts by rules. It's a third-party source, not official.
5. **The model proposes and the code decides:** the model says which request it thinks it is and whether the message answers the
   pending question; the gate applies the rules of request 13 (answer the pending one, ask
   if in doubt, clarify, reject). Third-party support: "the classifier proposes; a gate in front of
   each action requires validated data and authentication".
6. **Up to two requests per message, one at a time.** The second waits in a queue in the state and is resumed
   when the first finishes, saying which goes first. Third-party support (ML6 and others): handle intents
   separately and confirm the detected ones. Three or more: the first is handled and the rest are told to wait.
7. **Two requests with a file:** the router receives the file names, the accompanying text and a
   summary of the open drafts, to tell "material to register" from "a file for an existing
   sale". It's the case that already failed in production (an itinerary read as a new sale).
8. **Fail-safe:** if the model fails or its output doesn't meet the schema, one retry and then the
   user is asked; there is never a default step. Third-party support (financial-agent examples in LangGraph):
   fail toward the safe side.
9. **Model:** start with Haiku 4.5, which is already the current classifier, and decide with evals whether Sonnet is worth it.
   Not decided without data.

## Blocker to resolve before fixing the model: the evaluation set is missing
There's no labeled set of real messages for the router. Without it, choosing a model, tuning the prompt or
deciding when it says "not clear" is iterating blind. Proposal: assemble 60 to 100 real messages from the
production traces with their correct request (including the ones that failed: a loose last name, a file with no
owner, an ambiguous short reply) and run them with the recordings mechanism (`--grabar` once, then
replay for free), as is already done in `evals/crm/`.

## Open contradiction, already noted in document 05 (§13.1 and §14.6)
The gate assumes that a reply to a pending question **does go through `understand`** (to detect whether it is a
reply or new material). Subgraphs 06 to 12 and the v2 diagram assumed the reply resumes directly in
the step that asked. This document resolves the contradiction in favor of going through `understand`, because it's the
only way to meet request 13's rule of "changes the subject and the draft waits"; the cost is one
model call per short reply. Button shortcuts avoid it when possible. It has to be confirmed with the
LangGraph-with-Postgres test of document 05 (done 2026-09-27, section 15 of document 05: confirmed).

## Where each decision comes from
Official: structured output and forced tool (Anthropic), routing (LangGraph). Third parties:
poorly calibrated confidence, multiple intents, fail-safe. Our own judgment: button shortcuts, the queue of
two requests and the reply going through `understand`.

**Not verified:** how LangGraph behaves if a message arrives with a pause open (point 13.1; resolved in section 15 of document 05); Haiku's
performance as a router with our real messages.

## Built: `classify_request` and its evaluation (2026-09-28, `staff_bot_v2/nodes/classify_request.py`)
The model node of `understand`. It sees the text, the file NAMES, the channel, the pending question, the bot's last
message and up to 5 open drafts, and returns `answers_pending`, up to two `requests`, `special` (unclear or
out_of_scope) and the `operation_reference`. Not yet wired into a graph: the context reader (`read_context`), the
button shortcuts and the routing come next.
- **Rules in code, not in the prompt** (the model proposes, the code decides): `answers_pending` is `not_applicable`
  exactly when there is no pending question and no last bot message, so the code sets it (a model that says "yes"
  with nothing to answer is corrected); at most two requests in the order said; unclear and out_of_scope go alone; if the
  message answers the pending question the requests are ignored; an `operation_reference` that isn't in the message
  is dropped; a turn with nothing to route to becomes `unclear`. Every correction is recorded in `notes`.
- **Evaluation** (`evals/staff_v2/router_cases.json`, 115 cases: 45 real from the traces, 70 written; labels are Claude's
  proposal for Edgar and Gisela to review). Errors are counted by cost: **ACTS** (treats a message as a request when it
  should do nothing), **ASKS** (says "unclear" when there was a route: one extra question), **ROUTE** (a different
  subgraph), **PENDING FLIP** (a reply taken for a new request or the reverse: serious, a "Marisol" answering a question
  would become a new sale) and PENDING OFF (a mismatch involving "unsure").

| Run | Prompt | Cases | Haiku 4.5 | Sonnet 5.5 |
|---|---|---|---|---|
| 1 | first | 89 | 75/89 (84%): 8 PENDING FLIP, 3 ACTS, 9 ROUTE | 85/89 (95.5%): 0 FLIP, 2 ACTS, 2 ASKS |
| 2 | after ONE iteration | 89 | 84/89 (94%): 1 FLIP, 4 ACTS | not rerun |
| 3 | after ONE iteration | 26 written afterwards | 24/26 (92%): 1 FLIP, 1 ACTS | 26/26 (100%) |

- **The one iteration** added general rules the first run showed both models lacked: a bot message that only confirms
  ("Listo, cambié...") asks nothing, so what follows is a new request (this was 8 of Haiku's 14 first-run misses); a
  change needs a field that can be told from the words; correcting a payment is 9, never 5; another franchise's data is
  out of scope even worded as a query; tax and legal questions are still 12. **The score of run 2 is inflated**, because
  those rules came from the same 89 cases. Run 3 (26 cases written after) is the honest check: Haiku's 92% is close to
  its 94%, so it was not just fitting the set. The 26 are now part of the set.
- **Cost** (measured): Haiku about 0.002 USD per message, Sonnet 5.5 about 0.0056. At the ~1,000 inbound messages a month per
  franchise seen in the traces (an estimate from 4 days of test data), that is about **2 USD (Haiku) or 5.6 USD (Sonnet)
  per franchise per month** just for routing, against a price of about 50 USD. Prompt caching could cut it (the static
  system prompt is ~1,100 tokens); `[NEEDS CLARIFICATION]` whether that is above the minimum size Anthropic caches.
- **DECIDED by Edgar (2026-09-28): Sonnet 5.5 for the router.** Reasons: It made no PENDING FLIP in 115 cases, Haiku about one in 26,
  and a flip is the costly error. The extra ~3.5 USD per franchise per month is about 7% of the price. The evidence is
  thin: single runs, labels written by the same author, run-to-run variance not measured (Haiku's misses moved
  between runs in `classify_file`). To revisit when there are real messages from the first franchises: re-measure both
  on them, run each 3 times (about 2.4 USD), and check prompt caching, which could bring Sonnet's cost down.
- Residual errors are the same in both models: a follow-up question after a bot statement ("¿y cuánto es de comisión?"
  after "El precio es $40,000") read as an answer, and a change whose field can't be told ("ponle 10 mil").
- Total spent on this evaluation: about 1.0 USD.
