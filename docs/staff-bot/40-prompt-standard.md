# 40. The prompt standard (2026-10-07)

**What this is.** The way every prompt of the bot is written, measured and changed from now on. It comes out of the review of document 38 (30 prompt texts read against Anthropic's guidance) and of the first fix measured with the real model (request 6 of the router, 47 of 47). Edgar asked (2026-10-07) to bring ALL the prompts to the best practice of Anthropic, LangGraph, LangChain and LangSmith, accepting the cost of the tests. This document is the standard; each group of prompts is converted in its own PR with its own measurement (section «Process»).

## Sources (pages opened 2026-10-06 and 07)

Anthropic: [Prompting best practices](https://platform.claude.com/docs/en/build-with-claude/prompt-engineering/claude-prompting-best-practices), [Prompting Claude Sonnet 5.5](https://platform.claude.com/docs/en/build-with-claude/prompt-engineering/prompting-claude-sonnet-5-5), [Ticket routing](https://platform.claude.com/docs/en/about-claude/use-case-guides/ticket-routing) (document 38 has what each says).
LangSmith: [Evaluation concepts](https://docs.langchain.com/langsmith/evaluation-concepts), [Prompt engineering concepts](https://docs.langchain.com/langsmith/prompt-engineering-concepts).
LangGraph: [Thinking in LangGraph](https://docs.langchain.com/oss/python/langgraph/thinking-in-langgraph). LangChain: [Context engineering](https://docs.langchain.com/oss/python/langchain/context-engineering).

## What each one gives us, and what we do with it

| Practice | Source | What the bot does |
|---|---|---|
| Define a category by its CONDITION and say why; examples are 3-5, diverse and wrapped in `<example>` | Anthropic (clarity, examples, ticket routing) | every definition has a condition and a reason; examples differ in verb, form and situation |
| Tags separate instructions, context, examples and inputs | Anthropic | the system prompt is sectioned (below); the data of each turn is tagged |
| Say what to do, not what not to do; no shouting | Anthropic | rules are positive and carry their reason; an invariant that code also enforces says so |
| Effort and thinking are chosen by measurement; a task of several steps needs thinking | Anthropic (Sonnet 5.5) | the effort of each node is swept against its cases before it is changed; never lowered by an instruction |
| «Splits ... to prevent overfitting»; a dataset has a part that judges and a part that teaches | LangSmith (evaluation) | a prompt never quotes a phrase of the case files (the held-out guard, `test_prompt_standard.py`) |
| Code evaluators first; an LLM judge «requires careful review» | LangSmith | all our cases are judged by code against the database or the schema: no model judges a model |
| Outputs are not deterministic: repeat | LangSmith | `--runs 3` on any case that failed once or that decides money |
| Compare versions side by side before promoting | LangSmith (experiments, prompt environments) | each group is measured BEFORE (the old prompt) and AFTER on the same cases, same model |
| Every prompt change is a version with an identifier | LangSmith (prompt commits) | `llm_traces.prompt_version` = fingerprint of the system prompt of each call (`prompts.version_of`): cost and quality can be read per version |
| State holds raw data; the prompt is built inside the node | LangGraph | already so (`_user_prompt` builds from the data); kept |
| Errors by kind: retry what is transient, give the model what it can fix, ask the person what only they can say, let the rest surface | LangGraph | already so (`llm.call_model` retries invalid output once; asking is `ask_for_data`) |
| «The right context was not passed to the LLM» is the first cause of failure; the prompt may depend on the state | LangChain (context engineering) | a rule that depends on optional data travels WITH the data (as `RECENT_OPERATIONS_BLOCK`); the rest of the rules do not change per turn |

**Not adopted, on purpose:** the LangChain and LangSmith packages and services. The project decided against LangChain in the nodes and LangSmith is off (document 31); the practices are taken, the dependencies are not. If Edgar wants the LangSmith service for tracing, it is a separate decision with its own cost.

## The structure of a system prompt

```
<role>   one sentence: who it is, the ONE decision it takes, and that the code (not it) writes, checks and decides the rest. </role>
<inputs> what it is given each turn (names of the blocks) and what it never sees. </inputs>
<definitions>
   each category or field defined by its condition, with the reason; the Spanish vocabulary as a glossary («ficha», «abono»), never as the definition.
</definitions>
<rules>   positive, each with its why; invariants that code also checks are marked as such. </rules>
<examples>
   <example> 3 to 5, different in verb, form and situation, each with a one-line rationale; never a phrase of the case files. </example>
</examples>
<untrusted_text> the shared block: prompts.untrusted("...") </untrusted_text>
```
The data of each turn goes in the user prompt in tagged blocks (`<message>`, `<operations>`, `<pending_question>`...), every text written by a person through `json.dumps` as before. Shared pieces live in `staff_bot_v2/prompts.py` (the untrusted block, the glossary of kinds of document) and are written once.

## Process, per group of prompts (never all at once)

1. **Measure the old prompts** on their cases with the production model, ONE pass (three where a case flips): that is the baseline. Without it nothing can be said to have improved.
2. **Rewrite** to the structure above. No quoted phrase of the case files (the guard fails the PR). One idea per rule. Shared parts from `prompts.py`.
3. **Measure the new prompts** on the same cases, same model, and compare case by case (a case that passed and now fails is a regression to explain, not an average to accept).
4. **Whole conversations** (`conversations_real.py`) for the paths the group touches, by exact name.
5. **PR** with both measurements, the cost and what was NOT measured. Edgar approves before the merge (it changes what the model reads); then web and worker are deployed.
6. Register the group in `prompts.CONVERTED` in the same PR.

The cost gate stays: Edgar signs the spend of the day (`approve_spend.py`); the cap of every command is the one the tool enforces.

## The groups, in the order of what they cost and what they risk

- **A. The readers on Haiku and `plan_query`:** `interpret_payment`, `interpret_change`, `interpret_reminder`, `interpret_supplier`, `interpret_reason`, `classify_file`, `interpret_document_request`, `plan_query` (244 cases; ~$0.4 a pass on Haiku). `plan_query` runs on Sonnet in production and is 11 % of the spend: it is measured on both models (a cost step, document 38).
- **B. `read_material` and the agents on Sonnet** (the reading is 24 % of the spend; 70 + the scenarios of registering).
- **C. The router** (52 % of the spend): the remaining definitions as conditions, then the effort sweep; ~$1.4 a full pass of its 181 cases.
- **D. The rest:** `compose_answer`, `answer_general`, the vision prompts and the agents on the fixed paths.

Already done: request 6 of the router (document 38).

## Checklist of a converted prompt

Role in one sentence; every category by condition with its reason; every rule positive with its why; 3 to 5 diverse examples in tags; no phrase of the case files; shared blocks from `prompts.py`; the user prompt tagged; measured before and after on the same cases and model; `CONVERTED` updated; limits of the measurement written in the PR.

## Group A, converted (2026-10-07)

Eight prompts: `classify_file`, `interpret_document_request`, `interpret_payment`, `interpret_change`, `interpret_reminder`, `interpret_supplier`, `interpret_reason`, `plan_query`. All registered in `prompts.CONVERTED`: the guard finds no phrase of the case files in them, and they have role, inputs, definitions, rules with their reasons, 4 to 6 examples and the untrusted-text block.

**Measured with the real model (Haiku 4.5, one pass each; 244 cases; $0.51 before, $0.5 after, ~$0.3 in the re-runs):**

| prompt | before | after | what moved |
|---|---|---|---|
| classify_file | 25/25 | 25/25 | f19 fell in the first pass and came back once «other» was defined by what the file shows |
| interpret_document_request | 24/24 | 24/24 | |
| interpret_change | 38/38 | 37/38 | c17 (per-person price): the case's own note calls it a known residual of Haiku; nothing is changed either way |
| interpret_payment | 43/46 | 46/46 | p02, p12, p33 fixed (currency and date said only when the message says them); p38 fell and came back with the scope defined and one example |
| interpret_reason | 27/27 | 27/27 | |
| interpret_supplier | 19/19 | 19/19 | s10 fell, came back with «a supplier named and no person: target is supplier» |
| interpret_reminder | 25/27 | 26/27 | r09 fixed; r24 and r25 fell, came back with «a bare verb is still that action» and «again is not a moment»; r12 is the old known miss |
| plan_query | 37/38 | 37/38 | w08, w09 fell, came back with «a message that only points at one trip asks for the record»; f05 still misses (before: `unsupported`, now `look_up_supplier`; the same ambiguity: a phone of a person) |

Total 238/244 before, 241/244 after. The table is the first pass plus the re-runs of the cases that moved.

**Second step, the data of each turn (same day).** Anthropic asks for the data to be in tags too, and LangChain's context engineering asks for the context of a turn to be built apart from the instructions. The per-turn text of the eight readers now has its blocks tagged: `<operations>`, `<context>` (today, the sale's currency, the question being answered), and `conversation_text` (shared) wraps the lines in `<conversation>` and its rules in `<how_to_read_the_conversation>`; the message stays last, on its own line (`Message: "..."`, quoted by `json.dumps` as always). The text inside the tags is the same as before. A full pass of the eight sets with the tagged data: **241/244 in one clean pass** (c17 and p38 passed; w08 fell that time and had passed in the earlier runs; f05 and r12 are the old misses). Cost of that pass: $0.59. Three free tests that pinned the old format were updated (`test_readers_see_the_conversation.py`).

**Deviations, declared:**
- The `CONTEXT_RULES` of reminders, suppliers and document requests (the sentences that say how to read the conversation) are NOT rewritten to the standard: they quote phrases and change what the model does with the conversation; they go with the conversation scenarios. The tags around them are new.
- Because `conversation_text` is shared, every node that shows a conversation now sees the tags: the answer-general node, the query, change, payment, reminder, supplier and cancel agents. They were NOT measured with the model.
- The `description` of each schema field (which also reach the model) were not touched.
- `documents_agent` used to cut its glossary out of the old interpreter prompt with `split("Document types:")`; it now takes `prompts.DOCUMENT_TYPES`, so ITS prompts changed too (the glossary gained its XML tags and «reservación», «boleto»). The agent scenarios were NOT measured with the model; the free tests of the agent pass.
- `plan_query` was measured on Haiku (the runner's default), not on Sonnet, which is what production runs. The step of moving it to Haiku (document 38) rests on this measurement and still needs a measurement with the conversation scenarios.
- Whole conversations (`conversations_real.py`) were not run for this group.

## Group B, converted (2026-10-07)

`read_material` (Sonnet 5.5, the reading of every registration) and the prompts of the three agents that are ON in production (`CHANGE_AGENT`, `REGISTER_AGENT`, `DOCUMENTS_SAVE_AGENT` = 1): `change_agent`, `register_agent` (the assistant and the discard reader), `documents_agent` (`OWNER_SYSTEM_PROMPT` and `OWNER_REPLY_SYSTEM_PROMPT`). Structure of the standard, no phrase of the case files (the guard), shared glossary and untrusted block; the user prompt of `read_material` has its context in `<context>` and the text last.

**Not converted, on purpose:** the agents that are OFF in production (`CANCEL_AGENT`, `DOCUMENTS_AGENT`, `PAYMENT_AGENT`, `QUERY_AGENT`, `REMINDER_AGENT`, `SUPPLIER_AGENT` = 0). They are experiments; a prompt that nobody reads in production is not worth the measurement. The four that wrap a reader (`cancel`, `payment`, `reminder`, `supplier`) carry the converted reader prompt inside their own, which is untested while they are off: it is the first thing to check if one is switched on. The schema `description` of `MaterialOutput` (long, with phrases) is not touched.

**Measured with the real model:**

| set | before | after | cost |
|---|---|---|---|
| `read_material`, 36 of the 79 cases, Sonnet 5.5 (those that depend on the prompt: total or per person, dates and months, «no me acuerdo», injected instructions, replies and corrections) | 36/36 | 36/36 | $0.458 → $0.495 |
| conversations of the three agents (5 change, 5 register agent + discard, 6 save) | 16/17 | 16/17 | $0.544 → $0.557 |

The one failure in both is `register_agent_a_month_alone_for_a_missing_field_is_asked_the_day_then_proposed`: since REG-21 the bot also asks the day the quote was made, and the scenario's script was written before. It is a stale script, not the prompt; it needs its own fix.

**What this costs in production:** the new `read_material` prompt is longer (definitions, reasons, examples): +8 % in the cost of a call in the measurement ($0.458 → $0.495 for 36 cases), about +$0.0013 a reading, ~2 % of the total spend. Prompt caching of the system prompt would more than cancel it (the cost plan of document 38, not done).

**Not measured:** the other 43 cases of `read_material` and its repetitions (one pass); the whole conversations of registering that go through `read_material` (`register_*`); the agents that are OFF; `answer_general`.

**Data for the cost plan (step «plan_query to Haiku»):** `plan_query` with the group A prompt, 38 cases: Haiku 37/38 ($0.128), Sonnet 5.5 38/38 ($0.324). They are not equal: Haiku sends one plain question about a client's phone to the supplier directory. Saves ~60 % of that node (~6.6 % of the total spend), at the price of that one miss; the decision is Edgar's.

## Group C, the router (2026-10-07)

`classify_request` rewritten to the standard: role, inputs, requests defined by what the person wants, `special` and `answers_pending` defined by condition, rules with their reason, six examples, shared untrusted block; its user prompt has the context in `<context>` and the message last. The guard passes. New knobs in the Anthropic adapter and the node runner: `--effort` and `--thinking` (they send `output_config.effort` and `thinking.type`; with none given nothing changes).

**Measured (Sonnet 5.5, the 28 cases the labels call difficulty high or medium, one pass):**

| | result | cost per call |
|---|---|---|
| new prompt, default effort (`high`) | 26/28 | $0.0081 |
| old prompt, default effort | the same two misses (r13, e36, checked on both); r06 passes 2/2 | $0.0097 |
| new prompt, `low` | 25/28: r13, e36, r06 | $0.0073 |
| new prompt, `medium` | r06 fails 2/2 | |

**The prompt holds on the hard cases** (same two known misses as before: a reply that the labels want as «unsure»). **Lower effort does not hold:** `low` and `medium` both read the real message «La puedes renombrar» as unclear (3 of 3 and 2 of 2 runs; default effort 2 of 2 right), the model no longer infers the field from the verb. The saving was ~25 % of a router call (~13 % of the total spend); it breaks a real case, so **it is not adopted: the router stays at the default effort.** Not tested: `thinking: between_tools`, and effort on the 153 easy cases (it would not be adopted anyway after this).

**The whole set, new prompt, default effort (one pass, $1.35): 177/181.** The misses: r13 and e36 (the two the old prompt also misses), **n22** («Julián pagó y ya se va el jueves, cámbiale la salida al viernes»: it gave only the change, not the payment first) and **h04** («qué tengo guardado de Fernando»: it gave a query, not the files). n22 and h04 were hold-outs written to catch overfitting; the old prompt passes both (2 of 2 runs, twice), so they were **regressions of the rewrite**. Fixed by condition (no phrase of the cases): request 4 asks for «a fact» of the data, request 8 for «which files are kept for a sale or a person (what is saved for them)», and a message that reports that somebody paid, with no amount, carries a payment (9) and the other request it also asks for.

**After the fix (one pass each):** the cases of the groups touched by the wording (payments and changes `n`, hold-outs `h`, files `fo`, `of`, whole record `w`, `f`, `g`, `tq`, `cl`): **84 of 84**, including n22 and h04. **Not rerun after the fix: the 97 cases `r`, `e` and `ro`**, which passed in the full pass (except r13 and e36, the old misses) with the wording before the fix; the fix only touches the lines of requests 4, 8 and 9. Limits: one pass, no repeats; the router has no measure of its own run-to-run flips (document 38, point 9).

## Group D, converted (2026-10-07)

`compose_answer` (and its `ANSWER_RULES`, now with the reason of each rule; the query agent that shares them is OFF), `answer_general`, `transcribe_document` and `read_page_brand`: the structure of the standard, XML sections, examples, shared untrusted block; the data of the compose prompt in `<question>`, `<results>` and `<feedback>` (the `RESULTS:` label stays inside its tag: a flow test reads it).

**Measured with the real model, one pass, no «before» pass** (the scenarios passed with the code of master; only if one failed would the old prompt be run on it): 12 conversation scenarios, $0.31. **10/12.** Passing: the cancelled quote said as cancelled, commission of the month, someone else's commission not said, a field not recorded is said not invented, a balance, the owner and the franchise's figure, a general question about a price and a general tip with no figures, a general follow-up, and the identity document never read. **The two failures** (`register_a_portal_screenshot_...` and `register_a_scanned_pdf_...`) are the stale script of REG-21 again: the file was transcribed and read (the bot names the client and the destination it read), and then the bot asks the day the quote was made, which the script does not answer. They are not caused by the prompt, and **now proven**: once the scripts answer the day of the quote («hoy»), both pass with the new prompts, as does `register_agent_a_month_alone_for_a_missing_field...` (4 of 4, $0.31, PR of the scripts, 2026-10-07).

**Not measured:** `read_page_brand` (its scenario needs the renderer service), the other query scenarios, and `transcribe_document` with a wholesaler's real scan beyond those two.

## Group E, the agents that are OFF (2026-10-07), NOT measured

Edgar asked (2026-10-07) to bring them to the standard without testing, so that they are ready the day one is switched on. `cancel_agent`, `payment_agent`, `reminder_agent`, `supplier_agent`, `query_agent` and the send agent of `documents_agent` now have role, inputs, definitions (the tools), rules with their reason, examples and the untrusted-text block. The four that wrap a reader carry the reader's prompt inside `<reading_rules>` (the reader's prompt is the converted one of group A, so both read the same). The query agent keeps `ANSWER_RULES` (converted in group D) inside its rules. Registered in `prompts.CONVERTED`: the guard passes, the free tests pass (162 of the agents with the dev database).

**NOT measured with the model, on purpose, and they are OFF** (`CANCEL_AGENT`, `PAYMENT_AGENT`, `REMINDER_AGENT`, `SUPPLIER_AGENT`, `QUERY_AGENT`, `DOCUMENTS_AGENT` = 0): these prompts were measured before in their old form (documents 07 to 12), and the new form was not. **Before switching any of them on, run its scenarios of `conversations_real.py` (`--query-agent`, `--payment-agent`, ...) and compare with the numbers of its experiment section.**

## Prompt caching of the system prompt (2026-10-07, the cost plan)

Source: [Prompt caching](https://platform.claude.com/docs/en/build-with-claude/prompt-caching), opened 2026-10-07. Sonnet 5.5: minimum 512 tokens to cache, a hit costs 0.1x the input price ($0.20 against $2 per million), a write 1.25x (5 minutes) or 2x (1 hour), the cache is per workspace and needs the identical prefix. Haiku 4.5 needs 4,096 tokens, so the Haiku prompts (about half of that) do not cache: `cache_control` is ignored there and nothing is surcharged.

What changed: `AnthropicAdapter` marks the system prompt as cacheable when `PROMPT_CACHE` is `5m` or `1h` (off when unset, so it is undone with a variable, without a deploy; the node runner has `--cache`). The prompts are identical for every tenant and every call of a node, so all of them share one cache entry. `CallResult` and `llm_traces` record `cache_read_tokens` and `cache_write_tokens`, and `_cost_usd` prices them, so the spend control keeps adding up what is really billed.

**Measured (router, the 28 hard cases, back to back, Sonnet 5.5, default effort): $0.0690 with the cache against $0.2278 without, 26/28 right in both with the same two misses; median latency 1.5 s against 2.1 s.** That is -70 % per router call at a hit rate near 100 %. **It is the best case**: real traffic is not back to back, and a cache that expires before the next call is paid at 1.25x for nothing. Break-even is a hit rate of about 28 % (a write costs 0.25x more than a plain read, a hit saves 0.9x of the cached part). With one or two franchises the hits will be rare; with twenty they will not. The column `cache_read_tokens` tells it from the first real week: if reads are fewer than a third of the calls, switch to `1h` (2x per write, but one write serves the whole hour) or switch it off.

## Closing the measurements (2026-10-07)

**Router, all 181 cases now measured with the final wording** (one pass each, with the cache on): the 97 cases `r`, `e` and `ro`: **95/97**, the two misses being r13 and e36 (the old ones, the old prompt misses them too); the 84 cases around requests 4, 8 and 9: 84/84 (section «Group C»); the 28 hard and medium ones: 26/28 with the same two. Nothing else fails.

**`read_material`, all 79 cases:** the other 43: **43/43** ($0.304 with the cache, $0.0071 a call); the first 36 were 36/36 before and after the rewrite. Together, 79/79 with the new prompt.

**`thinking: between_tools` on the router (the one effort setting left):** 25/28; it breaks r06 («La puedes renombrar») again, 2 of 2 runs more, exactly like `low` and `medium`. Cost $0.045 against $0.069 with the cache at default effort: -34 %, but at the price of reading a real message as unclear. **Not adopted: the router stays at default effort and thinking.** What is left of the idea is the cache.

**What the cache did on `read_material`:** $0.0071 a call against $0.0137 uncached (the first 36 cases, new prompt): -48 %, in a back-to-back run (the best case; see the previous section).

## Descriptions of the fields and sentences about the conversation (2026-10-07)

Edgar asked to bring them to the standard too: the `description` of the fields of each model's answer (they travel to the API with the schema) and the `CONTEXT_RULES` (how to read the conversation lines). The guard now also checks them (`test_the_descriptions_of_the_fields_and_the_sentences_about_the_conversation_quote_no_phrase_of_the_evaluation_sets`): the quoted phrases they carry (single quotes included) must not be phrases of the case files.

**Done:** the descriptions of `interpret_reason`, `interpret_reminder`, `interpret_supplier`, `plan_query` (`whole_record`, with new examples), `read_material` (`operation_date`, `not_remembered`, `hotel_category`) and the four `CONTEXT_RULES` (documents, reminders, suppliers, general answers) now state the rule in words and quote no phrase of the cases. Measured: `read_material` 36/36 on its 36 sensitive cases ($0.27 with the cache); the document, reason, supplier and reminder readers and `plan_query` as before, apart from the cases that already flip between runs (r12, r21, f05, w01, c17).

**NOT done, on purpose, and measured:** `interpret_payment` and `interpret_change`. Taking the example phrases out of their descriptions lost cases with Haiku 4.5 (three runs each): payment p34 and p37 (the scope of a correction) and sometimes p19 (the new date against the date corrected); change c16 (a day with no month) until its `value` description was told what to give, and c17 became worse. Adding different examples did not bring p37 back (2 of 3 runs failed). **Those examples are doing the teaching: they stay, they are a known risk of overfitting, and they are named in `KEPT_EXAMPLES` in `test_prompt_standard.py`** (the guard skips those two modules). The way out is a stronger reader model or more cases of that kind (a held-out part), not removing the phrases.

**What this shows about the evaluation:** a case whose sentence is also in the description passes because it is in the description. The sets of those two readers measure less than they seem to.


## Read documents (2026-10-07)

Proposal checked against the practice before building (sources opened 2026-10-07): [Anthropic, PDF support](https://platform.claude.com/docs/en/build-with-claude/pdf-support) (32 MB and 100 pages a request, 1,500 to 3,000 text tokens a page plus the page as an image, put the PDF before the question), [Citations](https://platform.claude.com/docs/en/build-with-claude/citations) (all active models; **incompatible with structured outputs**, so not used), data minimisation for OCR (process only what is asked, [reject unsupported files and set limits](https://www.geosurge.ai/corpus/gen-3471/optical-character-recognition/privacy-aware-ocr-pipelines.html)) and the defenses against injected instructions in files ([least privilege, delimiters, validate the output](https://mindgard.ai/blog/indirect-prompt-injection-examples)). Design and declared deviations in document 07, «`read_document`, built».

**Measured with the real model:** the planner with the new tool: 46/47 on the 47 cases of its set on Haiku (the nine new ones, written to separate a document question from a question about registered data, all right; the miss is the old f05), and the 9 new plus the 7 `f` cases on Sonnet 5.5, the production model: 21/21. Six conversations: no readable file said, an answer from the stored text, the figures of the answer (nights and a time), an instruction inside a document treated as data, a passport never read, and a scanned quote read once by the model and stored: **6/6**, $0.06 in all.

**Not measured:** a long document that is cut at 30,000 characters, several files for one question, the first-read latency on a real phone, and a real wholesaler's PDF beyond the scanned quote.

**First real use (2026-10-07, the chat of Edgar's number, an itinerary of Japan):** four questions, all answered from the file; one answer opened with «El documento no menciona a Javier Duarte»: an itinerary rarely carries the client's name, and the prompt had not said that the document is the one stored for the operation asked about. The scenario `query_a_document_that_does_not_name_the_client_is_not_questioned` reproduces it (old prompt 0 of 3, new 4 of 4 with the other three document scenarios), and the prompt now says it. Cause: a missing statement of what the document IS in the inputs, fixed there, not a word list.
