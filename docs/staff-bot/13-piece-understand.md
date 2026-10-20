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

### Second prompt iteration: file requests with no verb (2026-09-29)
Whole conversations on the real models (document 09, "First run of whole conversations") showed two misses with
a cost of one extra question: "la cotización de la de Punta Cana" (no verb) came back `unclear` 3/3, and "qué documentos
tengo de Julián" went to the query group 3/3 in the router alone (1/3 in the whole flow). Before touching the prompt,
10 cases were written (`w01`-`w10`: 7 file requests without a verb, 3 contrasts that name a quote but ask a
number or a date, so they must stay queries). **Baseline, Sonnet 5.5, 3 runs, prompt unchanged: 7, 8, 7 of 10**;
`w01` and `w05` failed 3/3, `w06` and `w07` 1/3, the contrasts passed.
- **The change** (request 8 line and one rule): asking for a file needs no verb (a document type or the words
  documentos/archivos next to a client or destination, with nothing else, is 8); asking WHICH files a sale has is 8;
  asking about a sale's data or numbers is 4 even when "cotización" appears. Its examples use other names than the cases.
- **After: 10/10 in all 3 runs.** That is the tuned set, so it proves nothing about generalizing. **Hold-out:** 6 cases
  written AFTER the change with different wording (`h01`-`h06`: "el itinerario de la de Cancún", "pasaporte de Ana",
  "los papeles de Julián", "qué tengo guardado de Fernando", and two contrasts): **6/6**, one run.
- **Regression check, whole set once (131 cases, 0.78 USD): 129/131.** The two misses, `r13` and `e36`, are the only two
  `unsure` cases (a reply the router should call "unsure", it said "no" or read it as a new request). **Not a
  regression, measured:** the same two cases, 3 runs each on the OLD prompt (from `master`) and on the new one, fail 3/3 on
  both. The model answers "unclear, not an answer" where the label says "unsure", which the gate handles by asking, the
  safe direction. The 129/131 is therefore 129/131 for the old prompt too on these two.
- The router's set is now 131 cases (45 real, 86 written). The `w` cases are tuning cases and the `h` cases are the only
  hold-out; a third iteration needs new hold-out cases.

## Built: the rest of `understand` (2026-09-29, `understand.py` and `nodes/read_context.py`, `shortcuts.py`, `gate.py`)
All four steps exist and run as one LangGraph subgraph, `read_context` -> `shortcuts` -> `classify` (the model) -> `gate`, with
early exits: a shortcut ends it before the model, and a model failure ends it before the gate. It leaves `route` in the
state; the PARENT graph does the routing (this piece never runs another one). Three fields were added to `State`
(`context`, `classification`, `route`) and `respond` clears them at the end of the turn.
- **`read_context`** (Postgres, always within the salesperson's own franchise): the most recent OPEN pending question that
  hasn't expired, rendered again with the builder that asked it (so the router sees what the person saw); the bot's last
  message if it is recent (30 minutes, a proposal), not shown twice when it IS the pending question; up to 5 open
  drafts. A question put on hold never captures a reply.
  `[NEEDS CLARIFICATION]` the draft summary: the register subgraph hasn't defined `payload`, so it uses only the goal
  and, if present, a client and a destination. DEVIATION: the router is not shown "the last 5 operations" (sheet 1),
  because the measured prompt never had them; add them together with a new measurement.
- **`shortcuts`** (no model): a tapped button by its id (confirm/correct/discard a proposal, a notice's buttons, an option
  of the pending question, the waiting request's "Sí, sigue" / "Ya no"); a tap that belongs to nothing open is STALE and the
  person is told it no longer applies; a greeting with nothing pending (PED-09). **Declared addition PED-12 (2026-10-03):** a greeting WITH a question open is not an answer to it either: it says hello, shows the question again (`pending.text`, at most 700 characters) and offers the way out, with no model, and the question stays open and keeps taking its answer. Before, it went to the router and got "No estoy seguro de lo que necesitas" (a real chat, 80 minutes after the price question of a registration; the first time, 2026-10-02, it was a stale reminder question, fixed with a shorter window). Not the list of what the bot does: one idea per message. **Declared addition:** a typed answer that
  is wholly one option of an open question ("2", "rivas") resumes it without the model (saves ~0.0056 USD and a way to be
  wrong). The 7 button cases of the evaluation set are used as tests.
- **`gate`**: the rules of request 13. It answers the pending question, or asks which if unsure, or says what it can do
  (unclear), or refuses politely (out of scope), or routes one request, or runs the first of two and QUEUES the second with
  its text (PED-10). A new request while a question is pending is routed and the question stays open (PED-06). **An
  inconsistency is not papered over:** if the model says the message answers a pending question and none is open, the bot
  asks what the person means. A request that waited from before is offered once; if the person writes something else the
  waiting request is dropped (a declared choice).
- **When the model fails:** an invalid answer twice in a row asks the person, never a default step; a spend cap or budget error
  answers "algo falló" and records it in `control.errors`; any other error is a real bug and propagates.
- 125 tests for these four files (22 read_context, 53 shortcuts, 22 gate, 28 understand) with real Postgres and a fake
  model that counts its calls (how "no model needed" is proved). Seven mutations each fail tests: a stale tap accepted, the
  model still called after a shortcut, a second request not queued, a "yes" with nothing open pretending to resume, questions
  on hold capturing replies, the last message never expiring, a spend cap error not caught.
- Not built: the `ask_which_pending` question, resuming a queued request over the real subgraphs, and the parent graph that
  reads `route`.

## Status update (2026-09-29, audit against this document)
Since the notes above: the parent graph (`turn.py`) reads `route` and runs the subgraphs; a typed "sí" / "corregir" / "descartar" to an open proposal is a shortcut (only when no question is open, nothing waits and no file came: otherwise the model reads it with the
question in front); `ask_which_pending` is BUILT (document 15). Still not built: resuming a queued request over a real subgraph other than documents and register.

## Status update (2026-09-30, first real use): the newest thing the bot said wins
A typed "1" did not confirm a fresh summary because a question left unanswered from the test before was still open (7 days): the shortcut required NO open question, so the "1" went to the router, which doubted, and the bot asked "¿a cuál te refieres?" (listing only the old question). On the text channel the buttons go out as
"Responde: 1) Confirmar 2) Corregir 3) Descartar", so the typed digit IS how a proposal is confirmed today. **Cause: my rule ignored recency, not too little model.** The router did the right thing (it doubted); the failure was a deterministic precondition that was too strict, in a place where the deterministic fact (which message the bot sent last) is
MORE reliable than a model's guess. Now `read_context` reports the open proposal only when no question was opened after it, and `resolve_shortcut` checks the proposal FIRST (an answer that is not a clear yes / fix / discard still falls through to the older question's options). Writes stay deterministic: a model never decides that an ambiguous
message confirms one. What a model could add later, measured first: understanding natural confirmations ("sí dale, regístrala"); the list of clear yeses is short and is to be extended with real cases (document 14, decision 7).
**Known, not built:** when the router is unsure and a summary is open, `ask_which_pending` lists the open QUESTIONS but not the summary as an option.

## Status update (2026-09-30): a fifth shortcut, "sigue lo de Julián"
`shortcuts.resume_shortcut` (REG-04, PED-06): a short phrase starting with a resume verb about a draft that exists brings the draft back without the model (document 06, "resuming a draft by name"). `read_context` now also hands over the open drafts as data (`DraftRef`: id, goal, client, destination) and drops from the pending
question any question of a registration older than 24 hours (`ask_for_data.CAPTURE_WINDOW_HOURS`, document 06). Not measured on the router (its prompt is untouched); measured end to end in `conversations_real.py`.

### Follow-up questions after a bot statement (2026-09-30): the residual error above, met in real use
"Y la franquicia" after a data answer was read as unclear or out of scope. The router now receives the bot's last four lines and one rule for short follow-ups (cases `f01`-`f07`, 22/23 on the 23 cases that carry context; `r13` unchanged). Details and the query-side memory (`active_operation`) in document 06, "Conversation memory".

### Update 2026-10-03: the router learns what a folio is, and that a closing hint is not a question (REF-02)

**Found in a real chat and measured:** right after a list whose footer invites "escribe por ejemplo «folio 6»", the real router sometimes answered "No estoy seguro de lo que necesitas" to "folio 6". **Cause (two, not one):** (1) the router prompt never said what a folio is, so "folio 7006" alone was `unclear` (5 of 5 with no context); (2) the prompt's own rule says an invitation can be answered, so after a list the model answered `answers_pending: yes` (the message "answers" the footer), requests are then ignored and no question is open in the database (3 of 5 and 2 of 5 for the two bare phrasings). **Before choosing a rule, the practice was checked** (Anthropic: the simplest solution first; Rasa CALM and Red Hat: the LLM understands, deterministic logic acts; hybrid routers: narrow, high-precision rules before the model) **and so was our own procedure** (the context the model sees before a rule): the context was missing, so the fix is in the prompt; an exact rule (a shortcut for the whole message "folio N") was written and NOT applied: it stays as the second layer only if this does not hold.
**The change (3 sentences):** a folio is how the bot's own messages name an operation; a message that only names one ("folio 12", "el folio 12", "dime del folio 12") is a QUERY (4) with `operation_reference` "folio 12"; with another request's verb it is that request ("cancela el folio 12" is 6, "abona 10 mil al folio 12" is 9, "El folio 12 aceptó" is 3); a closing line that only tells the person what they can type next is a hint, not a question (`answers_pending` "no"). **Cases:** 13 new, `fo01` to `fo13` (5 phrasings after a list, 3 alone, 5 with another request's verb).
**Measured on the production router model (Sonnet 5.5), 5 runs of the 13 cases:** before 10, 12, 11, 11, 11 of 13 (`fo01` 3/5 and `fo04` 2/5 failed after a list; `fo06` 5/5 alone); after 13, 13, 13, 13, 13 (cost $0.44). **Regression:** the 104 older cases the change can touch (every case with a bot message or an open question, every query, conversion, change, cancel, payment and reminder, and every `unclear`): 102 of 104 right; the two that fail (`r13`, `e36`, both expected `unsure`) fail 3 of 3 with the OLD prompt too, so they are not caused by this change. The other 42 cases (documents, registering, suppliers, out of scope without context) were not run, to spend $0.74 and not $1.1. **A mistake caught on the way:** `run_node_cases.py` defaulted to Haiku for every node and the router runs on Sonnet 5.5 in production; the first measurement was of the wrong model. The runner now defaults to the node's production model (`PRODUCTION_MODEL`).

### Update 2026-10-03: a reply to an offer that nobody stored is a new request (PED-13)

The same day as REF-02, a second case of the same cause: «Si el itinerario» after «Sí tengo: 1 itinerario. ¿Te mando alguno?». The router read it as the answer to a question (`answers_pending = yes`) while `Pending question` was none, gave no request, and the gate ended in «No estoy seguro de lo que necesitas». **Change (prompt, two sentences, plus a code rule):** a question or offer only in the bot's last message has nothing waiting for its answer, so the reply is a new request and `answers_pending` is `no`; and `check_classification` turns `yes` with no pending question into `no` and keeps the requests the model gave. **Measured on claude-sonnet-5-5:** `of01`-`of05` before 0 of 15, after 15 of 15; 45 of 46 of the cases with a last bot message and no pending question (the miss, `r13`, is the same before); `r11` and `r44` changed from `yes` to a request (change a name, save a file) and their expectation was updated. See document 06, «the readers see the conversation».

### Built: the router sees the operations (2026-10-04, REF-05; `read_context.py`, `classify_request.py`, `find_operation.named_operations`, `payment_flow.log_step`)

**Found in the real chat.** The router answered «lo de Javier Duarte fue en pesos, 280,000» with a CHANGE of the sale (currency to pesos, price 280,000 USD), «los 15,988 de Javier Duarte fueron 280,000 pesos» with «No estoy seguro», and the payment reader took «el abono de Javier Duarte fue de 280,000 pesos» as a new payment. The cause was one: the router decided without seeing the operation the message talks about, or that it was already paid. Document 20, sheet 1 says the router sees «the last 5 operations»; `read_context` had declared that as a deviation («not shown yet, add them with a new measurement»). This is that measurement.
**Built:** `RouterContext.recent_operations`: the franchise's latest active operations, one line each with what was paid («Javier Duarte Carmona, Japón: venta 15,988 USD, pagado 15,988 USD»), PLUS the ones whose client or destination the message names (the same similarity and threshold as every search by name, however old they are). They travel in the USER prompt with their sentence («when the message names one of these clients and talks about money that was PAID, it is about a PAYMENT of that operation, not a change of the sale»), and only when there are operations: the system prompt is not touched, and a context without them gives the prompt it always gave (a test). A client name is data inside quotes. In the payment flow, a sale with NOTHING left to pay takes an amount in another currency as the correction of its existing payment (which keeps the dollars it covered; with several payments the person is asked which): a new payment on a settled sale makes no sense.
**Heuristics, named:** the sentence about payments is ours (written for this failure; measured, not sourced), five is the number of latest operations (the document's), three the number of named ones, and the rule of the settled sale is ours (it is shown for confirming before anything is written). What would replace them: the agent for registration and payments (document 06, plan B), which reads the operation itself.
**Measured (real model):** the 8 new router cases (`ro01` to `ro08`: the three phrases, a change, a currency change, a query, a file request, a plain payment) 8 of 8 twice; with operations injected, the payments, change, query, documents, unclear and out-of-scope cases 124 of 124 in one run ($0.95). **Measured with operations later (2026-10-05, $0.38 in all):** register, reminders and suppliers 30 of 30 ($0.22), and the 20 cases that belong to no group (the answers to a question and the rest) 18 of 20 ($0.16). The two misses are `r13` and `e36`, the same two known misses of the first regression check, and both fail 3 of 3 WITHOUT operations in the context too (3 runs each, $0.06), so the operations are not their cause. With this every group of the router set has been measured with the franchise's operations in the context. End to end (`pay_the_pesos_*`): four phrasings, twice each, plus the sale pushed out of the latest five by seven newer ones, 2 of 2.

### Built: `unclear` and `out_of_scope` answered by a reply written for the message (2026-10-16, `nodes/compose_clarification.py`, node `clarify`, off unless `CLARIFY_REPLY=1`)

**Why.** Edgar: the fixed «No estoy seguro de lo que necesitas» with the menu of eight, and «Con eso no te puedo ayudar», repeat the same wall whatever was said. Fallback replies that acknowledge what the person wrote work better than a stock refusal ([Saying No is An Art, arXiv 2012.01873](https://huggingface.co/papers/2012.01873)), and Rasa's two-stage fallback confirms the likely intent instead of giving up ([Rasa, fallback and handoff](https://legacy-docs-oss.rasa.com/docs/rasa/fallback-handoff/)); pages opened 2026-10-16.

**DEVIATION from document 20, section 5 (the fixed templates for `unclear` and `out_of_scope`), asked for by Edgar the same day.** The templates stay as the fallback. With the switch on, `understand` → `clarify` → `respond`: the node asks the model (the query path's, Sonnet 5.5 in production) for a reply of two sentences at most. For `unclear` it asks ONE question that offers the one or two abilities that fit what was written; for `out_of_scope` it acknowledges the topic in a few words and says what the bot does. It sees the kind, the message and the bot's last lines, never the agency's data (sheet 3 of document 20: it «never sees» database, ids, permissions).

**What the code requires (`acceptable`), and a failure of any kind leaves the fixed template:** at most 320 characters; no figure of any kind (an amount, a date, a phone); no link; no list or bold; a question when `unclear`; and, for `unclear`, none of the verbs of things the bot does not do (marcar, cerrar, borrar, agendar, reservar, buscar, deshacer: measured, Haiku 5.5 offered «¿marque como hecho el recordatorio?» in 3 of 3 runs). A model that cannot fill the schema, a spent budget or a provider cap also leave the template.

**Measured (cases `clarify_cases.json`, 17 written for this: 8 `unclear`, 9 `out_of_scope`; judged by code; the replies read by a person).** First prompt, Haiku 5.5: 16/17, with every `out_of_scope` reply opening with the same sentence and listing the same eight abilities (a wall again). Second prompt (a few words about THEIR topic, never a fixed opening, at most three abilities, no verbs outside the list): Haiku 5.5 17/17, then with the code check 16, 16, 15 of 17 in three runs (c08 «ya quedó» after a reminder rejected 3/3 and c03 once: the template is sent); Sonnet 5.5 15/15 of the cases it ran before the spend cap, and its tone is the more natural. Cost: Haiku 5.5 $0.0002 a reply, Sonnet 5.5 $0.004: an `unclear` or `out_of_scope` message is a few per hundred, so the quality is worth the difference. **Not measured:** the whole flow with the real router (`conversations_real.py`), and nothing about how often the fixed templates were sent in real chats (Langfuse can tell, for Polaris).

**Heuristics, named:** the 320-character cap, the list of verbs and the «a question when unclear» are ours (written from the replies read), not sourced.

### A call for help with a sale is a request to register one, not «unclear» (2026-10-18, Adriana's real chat)
**Found:** «Ayudame con una venta» was answered with the menu of «no entendí»: the router (Haiku 5.5, production) said `unclear`. **Measured before:** the new cases `v01`–`v06` (five phrasings of help with a quote or a sale, and «ayuda» alone as the guard) failed `v01`, `v02` and `v04` 3 of 3 runs. **Cause:** request 2 says «a message that only says there is a new sale to upload», and nothing said that a message that only ASKS FOR HELP with one is the same; the model put it under `unclear` («you cannot tell what is wanted»). **Change (one sentence in the definition of request 2):** «…or only asks for help with one («ayúdame con una venta»): the data comes next». Not three: a version with a sentence for quotes and one under `unclear` was measured too (1/10 to 3/10 failures of `w01` in the variants, the same or worse), so the shortest one stays. **Measured after (production router model):** `v01`–`v06` 6/6 in 5 of 5 runs, «ayuda» alone stays `unclear`. **Cost of the change, measured:** `w01` («la cotización de la de Punta Cana», expected `documents`) went from 0 failures in 17 runs to 1 in 10; the whole set (195 cases, one run) 188/195, whose misses are the cases that already flip between identical runs (`r13`, `e36`, `n23`, `of02`, `of05`: old prompt 1 to 4 of 10 on `n13`, `n23` and `of05` against 3, 3 and 2 of 10 with the new). **Not measured:** other phrasings of help the router has never seen; the whole flow with `conversations_real.py`.

### Built: a seventh shortcut, the shared contact card (2026-10-19, `nodes/shortcuts.py`, `nodes/shared_contact.py`, `contact_flow.py`; Edgar's plan, step 2)

**Why.** The client's phone is what the follow-up's WhatsApp button needs (document 49), and the person who knows the client has it in their phone's contacts: «Compartir contacto» is the shortest way in. **What arrives (read from a real message, 2026-10-19, `scripts/ver_ultimos_adjuntos.py`):** one attachment of type `text/vcard`, file `documento.vcard`, empty body; Twilio does not document it, so `text/x-vcard`, `text/directory` and a `.vcf` name are accepted too. **The shortcut.** Every file of the message is a contact card AND the message has no words of its own: route `shared_contact`, no model. A card with words («este es el de Valerie») goes to the router as before, because then the person is telling something.

**What the node does** (`contact_flow.py`, no model): reads the card (vCard 3.0/4.0, WhatsApp's `waid` number first, bounds before reading); finds the client by name (every word of one in the other, no accents, among the clients with something OPEN that this person may see: a heuristic with a name, nickname «Vale» matches nothing and ASKS); writes the phone with the chat's own write (`change_flow.write_changes`: intent in the history first, E.164, version lock, the franchise's unique phone, CMB-05) and says it. A phone is not risky (CMB-01), so it is written and said; **when the client already has ANOTHER number it asks first** (the usual Confirmar / Corregir / Descartar), because a card shared by mistake would replace a good number. No match or several: the person picks among options WE stored (question `which_operation`, `purpose = contact_phone`), never a guess.

**Declared deviations / limits (decided by Edgar's plan; each reversible):** one card per message (several: «mándamelos de uno en uno»); a card with several numbers is not guessed (the person writes the one they mean); only saved operations, a draft in progress does not take the card; the card's own name is never written to the client (only the phone). **Not tried with the real model on purpose:** there is none in this path. **Tried:** `tests/test_shared_contact.py` (the reading with the real card's shape, the shortcut, and the whole turn: saved, name by words, same number, a different number asks and the three buttons, nobody matches, two match, none open, someone else's quote, another client's phone, no phone, two phones, several cards, unreadable). **Not tried:** a card from an iPhone (its `TEL` lines may differ; the number comes from `waid` when it is there, else the text) and the confirmation buttons on the real number; Edgar's next real card is the test.

### Update 2026-10-19: material answers a registration question (found in Gisela's chat, 2026-10-16)

**What failed.** A message that only named the client opened a draft that asked «me falta el destino y las fechas»; twenty seconds later the portal link that carries them arrived and was read as a NEW registration: a second draft, the first one left open for days (three «sin terminar» notices every morning, a stale button, two questions open at once). It happened three times in four minutes. **Cause (not the symptom).** The router's prompt said the `yes` of `answers_pending` is for «a short reply such as a name, a number or an option» and that material with no instruction is a new sale to register: a link or a file can never answer a question, against document 02 (request 13, rule 1: the reply is read against the last question). **Fix.** One rule in the prompt, both places: a question that asks for the data of a registration already started is also answered by MATERIAL that carries it (a portal link, a quote file, a pasted quote); material that says it is another one («esta otra», «para otro cliente») is not an answer. **Measured (real model, Sonnet 5.5, one run each):** the six new cases `pm01`-`pm06` went from 4/6 (the link and the PDF came back `unsure`) to 6/6; the 24 existing cases with a pending question and the 8 with material and none pending stayed as they were (`e36` fails 3/3 with the old prompt too: it asks which of two drafts, a known miss). **Not done, and why:** no cleanup of the extra drafts that exist (the cause is not that they are left, it is that they are made); the drafts of 2026-10-16 expire by themselves on the 23rd. **Left for another step:** the `IndexError: list index out of range` of the same minute (messages 464 and 465) could not be reproduced and its logs were gone: a failed turn now stores the file, line and function where it broke (`runner.failure_note`), so the next one can be found.

### Update 2026-10-19 (second): an answer to «¿qué quieres corregir?» that comments instead of correcting (Gisela, 2026-10-15)

**What failed.** After «Corregir» the person wrote a statement about the summary (the supplier is the one the summary doubted, and there are two quotes for the client) instead of «el dato correcto». The router returned `unsure` → `unclear` and the bot answered with the whole menu («no estoy seguro de lo que necesitas»), twice; six minutes were lost and the registration was started again from nothing. **Cause.** The same as the entry above: the router's `yes` was written for short replies and did not say that a comment on the data of the registration is the answer to a correction question. **Measured first:** the case `fx01` (the real message, names changed) failed 3 of 3 with the real model, the other three (`fx02`-`fx04`) passed. **Fix.** One sentence in the `yes` rule: when the pending question asks what to correct, any message that talks about the data of that registration is its answer, even if it comments instead of giving the corrected value; a complete request about another client or trip is not. **Measured after:** `fx01`-`fx04` and `pm01`-`pm06` 10/10 in two runs; the 24 existing cases with a pending question 23/24 (`e36`, which fails with the old prompt too). **Not done:** what the bot does with the reading once the router says «yes» (the supplier is read, «two quotes» is ignored) was not changed: it follows the design (the answer is read alone, with the question in view, sheet 3 of document 20).
