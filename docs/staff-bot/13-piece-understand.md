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
