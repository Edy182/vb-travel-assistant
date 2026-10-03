# Plan and tasks per slice (draft, 2026-09-26)

Derives from the spec: the subgraphs and pieces (documents 06 to 17), the data model (19), the contracts (20) and the rule-to-case table (`evals/staff_v2/rules.json`).
Replaces phases 1 to 3 of document 18 with concrete tasks; phase 0 remains the one from document 18. No dates or hours: there's no basis to estimate them and the first slice will provide the measure.
Decisions marked as proposed were resolved by Claude on Edgar's delegation; they can be reverted.

Terminology: a "slice" (Spanish "corte") is a vertical slice in Alistair Cockburn's walking-skeleton sense: a thin piece of the whole system built end to end, not a layer.

## How each slice is worked
1. **Before coding**, in this order: the cases for the slice's rules that have none (`python evals/staff_v2/validate_rules.py`), any missing contract detail, and unit tests for the code nodes.
2. **Code** in `staff_bot_v2/`, short branch from master and one PR per piece; Edgar does the merge after seeing the diff.
3. **Evaluate** in order from cheapest to most expensive (document 18): unit tests, model double, recordings, and `--real` once a day.
4. **Done** when: all the slice's rules have a complete case (not partial), they pass `sin_nombres_rotos.py` and `sin_puntos_ciegos.py`, the per-turn cost is measured, and the subgraph's document and diagram are up to date.
5. **Dependencies between slices:** a slice can't finish with rules that depend on a later one; if one does, it's flagged here.

## Split of the 120 rules (as of today)
| Slice | Rules | With complete case | Partial | NO CASE |
|---|---|---|---|---|
| 0 Foundations | 8 (`TRA`) | 0 | 2 | 6 |
| 1 Understand, ask for data, respond and documents | 25 (`DOC`, `PED` except `PED-07`) | 6 | 8 | 11 |
| 2 Register and convert | 14 (`REG` except 12 and 13, `CNV-01` to `03`) | 3 | 5 | 6 |
| 3 Query and general questions | 14 (`CST`, `GEN`) | 2 | 6 | 6 |
| 4 Change and cancel | 18 (`CMB`, `CAN`) | 2 | 6 | 10 |
| 5 Payments | 9 (`PAG`) | 1 | 3 | 5 |
| 6 Reminders and notifications | 22 (`REC`, `AVI`, `CNV-04` to `06`, `PED-07`) | 0 | 3 | 19 |
| 7 Suppliers | 9 (`PRV`, `REG-13`) | 0 | 3 | 6 |
| 8 Audio | 1 (`REG-12`) | 0 | 1 | 0 |

## Slice 0: foundations (no subgraphs)
**Rules:** `TRA-01` to `TRA-08`.
**Tasks**
1. ~~Postgres-in-Docker test...~~ **Done (2026-09-28, `staff_bot_v2/tests/test_postgres_durability.py`,
   document 26):** pause inside a subgraph + resume after a simulated restart, `LANGGRAPH_STRICT_MSGPACK`
   (includes a real CVE, CVE-2026-28277, and its import-order gotcha), dedicated `search_path` (works,
   not used yet because PgBouncer was unconfirmed -- confirmed absent since), `delete_thread` and latency measured per
   durability mode (`async` by default). 6 tests, first real use of `langgraph` in the repo.
2. `create_schema` script with the full data model (document 19), the `active_payments` view and the `pg_trgm` and `unaccent` extensions; run against the disposable local database. (Built as `staff_bot_v2/schema.py::migrate`.)
3. `staff_bot_v2/contracts.py`: enums, state, messages and results (document 20, sections 0 to 2).
4. ~~Intake: idempotency by `sid`, burst over `inbox` and dead-letter queue.~~ **Done
   (2026-09-28, `staff_bot_v2/inbound.py`, document 25):** trailing-debounce window with `pending_bursts` and
   `NOTIFY`/`LISTEN` with a polling backup, not the fixed window that had been assumed here. 7 tests against
   real Postgres.
5. ~~Outbox and `send` process...~~ **Done (2026-09-28, `staff_bot_v2/outbound.py`, document 27):**
   claiming with `FOR UPDATE SKIP LOCKED`, instant notification with a backup (same pattern as intake), ordering
   per conversation (if one message fails, those after it in the batch aren't sent out of order), backoff on
   retries and a Twilio adapter for `'text'`/`'attachment'` (verified against `app.py`, already in production).
   `'buttons'`/`'list'`/`'template'` stay explicitly unimplemented until task 9. 6 tests against
   real Postgres, with a fake provider (never real Twilio in automated tests).
6. ~~Trace and `llm_spend` per tenant...~~ **Done (2026-09-28, `staff_bot_v2/spend.py`, document 30):**
   `call_model_with_spend` checks the budget first, logs to `llm_traces` (new table) afterward. Daily/monthly
   cap read from `tenants` (already existed since document 19). Anthropic spend-cap errors
   identified via the SDK's typed hierarchy (`ProviderCapError`) -- they were already not retried from
   `llm.py`, this just tells them apart from a bug of ours. 7 tests, none spend real money.
7. Model double with a script, per-call recording in `evals/crm/grabadora.py` and a runner for the router's evaluation set with a per-run spend cap. **Blocked:** depends on the router node (`classify_request`), which is slice 1.
7b. ~~Wrap each provider's client with its LangSmith wrapper...~~ **Done (2026-09-28,
    `staff_bot_v2/llm.py`, document 31):** all three clients are always wrapped; `LANGSMITH_TRACING`
    decides whether they send anything, with no code change. Real bug found and patched: langsmith 0.14.1's
    `wrap_anthropic` blows up against `anthropic` 1.8.0 (which no longer has the Completions API that wrapper assumes
    exists). Verified with the same 3 real calls from document 29: identical result, wrapped or not.
8. **Partial (2026-09-28, `staff_bot_v2/llm.py`, document 29):** minimal interface + per-provider adapter
   (Anthropic, OpenAI, Google), all three verified with real calls. **Still pending and blocked:** the
   comparison of the three providers on the router, the file classifier, the closure reason, the payment and
   PDF extraction -- those nodes don't exist yet (slice 1 onward), there's nothing to compare against without inventing data.
9. ~~Verify Twilio's docs for button and list limits...~~ **Done (2026-09-28,
   document 28):** 3 buttons in-session (not 10, that's the template limit), label≤20, id≤200; list up to
   10 rows, label≤24, description≤72, id≤200. Caught a real error in `contracts.py`
   (`MessageButton.id` allowed 256, the real limit is 200). The tapped button reaches the webhook in
   `ButtonPayload` (the id) and `ButtonText` (the text, for display only).
10. ~~Count messages and Twilio's charge per tenant...~~ **Done (2026-09-28,
    `staff_bot_v2/message_cost.py`, document 32):** counts rows in `inbox`/`outbox`
    (only what was really sent) instead of storing a cost per row -- Twilio's charge is fixed per message, it doesn't
    vary like a model's. `spend_summary_today`/`_this_month` combine this with `llm_spend`.
**Done:** the no-model scenarios pass (duplicate message, retried send, pause resumed after restart with Postgres); Edgar created the development workspace with its cap.
**Rule cases for slice 0 (2026-09-28):** `TRA-01`, `TRA-02` and `TRA-06` have complete cases and `TRA-07` has its cases except the owner alert. They are pytest tests against real Postgres, referenced from `evals/staff_v2/rules.json` as `test:<file>::<function>` (checked by `validate_rules.py`). Three tests were added for them: two simultaneous deliveries of the same `sid` store one message; a failed send is retried and reaches the provider exactly once; a provider cap error isn't retried (adapter called once even with `retries=3`). `TRA-03`, `TRA-04`, `TRA-05` and `TRA-08` are marked `blocked_by: slice 1` in `rules.json`: they need the graph's failure node, the confirm piece and the session-reading tools.

## Slice 1: `understand`, `ask_for_data`, `respond` and documents (requests 7 and 8)
**Pieces:** document 13 (`read_context`, shortcuts, `classify_request`, gate, `queue_request`, `out_of_scope`, `safe_failure`), 15, 16 and document 09's subgraph.
**Tables:** `documents`, `pending_questions`, `inbox`, `outbox`, `history`; seeded test operations, because registering doesn't exist yet.
**Rules to write first (no case):** `DOC-02`, `DOC-08`, `DOC-09`, `DOC-11` to `DOC-15`, `PED-02`, `PED-04` and `PED-11`.
**Tasks:** conversation cases for those rules; `validate_file` and `compute_fingerprint`; `classify_file` and `interpret_document_request`; `transcribe_document` (and the privacy-risk decision from document 20);
delivery with a signed link; `classify_request` with the 89-case set; `ask_for_data` with buttons and lists; `respond` with channel limits.
**Progress (2026-09-28):** `validate_file` and `compute_fingerprint` built (`staff_bot_v2/documents.py`, document 09): rule `DOC-09` complete, `DOC-08` partial. 23 tests, no database, no model.
**Progress (2026-09-28, second):** `classify_file` built (`staff_bot_v2/nodes/classify_file.py`, document 09) with its 25-case evaluation set: 24/25, no wrong answers stated with confidence. `interpret_document_request` built too (24/24 on Haiku 4.5 and Sonnet 5.5, 3 runs each, no errors). The code nodes of the request path are built too (`find_operation`, `check_permission`, `choose_document`, `record_delivery`; `prepare_delivery` and the signed-link module built after deciding storage: a private Railway Bucket, document 09). The storage module over the bucket is built too (`storage.py`, `documents.storage_key`). `check_duplicate`, `save_document` and `attach_pending_document` are built too. `open_link` is built too (SSRF-safe, document 09). All the code nodes of the documents subgraph now exist. The first shared piece is built too: `ask_for_data` (`nodes/ask_for_data.py`, document 15), the first real `langgraph` code (a pause with `interrupt`, resumed after a process restart, with the strict serializer on). `respond` is built too (`respond.py`, `wording.py`, document 16): all the bot's document wording in one reviewable file. `classify_request`, the router's model node, is built and measured (document 13: Sonnet 5.5 95-100%, Haiku 4.5 84-94%; recommendation to confirm). `understand` is complete (document 13): `read_context`, shortcuts, the gate and the graph that joins them with the model node. Next: wiring the documents subgraph and the parent graph that reads `route`.
**Progress (2026-09-29):** the parent graph exists (`staff_bot_v2/turn.py`: understand -> documents / resume_pending / not_built -> respond) and the documents subgraph is wired into it (`documents_flow.py`, document 09, "Built: the subgraph wired"): both paths run in 30 conversation tests. Questions are answered from their database row (`answer_question`), not from a paused graph. Left of the slice: links and PDF text, intake putting files on disk, the `/d/<token>` route, `ask_which_pending`, the confirm piece for the rest.
**Done:** in addition to the general criteria, the router beats the current classifier on the evaluation set (baseline to be measured), and the document cases from `evals/crm/casos_conversacion.json`, ported, pass.

## Slice 2: register and convert (requests 1, 2 and 3)
**Pieces:** document 06 and the `confirm_before_writing` piece (14).
**Tables:** `drafts`, `operations`, `clients`, `proposals`, `passengers`, `flights`, `services`; **the supplier directory as data** (`suppliers`, `supplier_contacts`) with the initial load done by Edgar and a minimal add outside the chat.
**Dependency:** `REG-01`/`REG-02` require a supplier, **DEVIATION (Edgar, 2026-09-29): a directory entry or, for now, just its name** (a sale adds the entry when it is written, and says so in its summary). The suppliers subgraph arrives in slice 7, so here the directory is only read and matched, and `REG-13` (offering to add it) stays in slice 7.
**Rules to write first:** `REG-05`, `REG-06`, `REG-10`, `REG-11`, `CNV-02` and `CNV-03`.
**Conflict to resolve:** the `sint_insiste_sin_dinero` case contradicts `REG-02`; it's changed when ported.
**Tasks:** `read_material` with literal verification of the evidence; `complete_draft`; rules for each type and for duplicates; `propose_date`; confirmation with before and after, idempotency and expiry; converting as a change of the same record.
**Done:** the ported registration cases pass with the new spec and the extraction set in `evals/crm/run.py` doesn't get worse.

## Slice 3: query and general questions (requests 4 and 12)
**Pieces:** document 07. **Tables:** all read-only, with a read-only role and per-tenant RLS (document 19, adjustment 4).
**Rules to write first:** `CST-04`, `CST-05`, `CST-06`, `CST-07`, `GEN-03` and `GEN-05`.
**Tasks:** the four tools with permissions in code; `verify_figures`; start with **a single tool-calling call** and add the bounded loop only if an evaluation demands it (document 18); `answer_general` bounded to travel sales.
**Done:** every figure in an answer comes from the results, and no tenant sees another's data in a test case with two tenants.

## Slice 4: change and cancel (requests 5 and 6)
**Pieces:** document 08, with `explain_cannot_delete` and `explain_reactivate`. **Tables:** `operations` (`version`), `history`, `cambios_venta` replaced by `history`.
**Rules to write first:** `CMB-03` to `CMB-05`, `CMB-08` to `CMB-10`, `CAN-03`, `CAN-04`, `CAN-06` and `CAN-07`.
**Tasks:** `interpret_change` and `interpret_reason`; risk classification; version comparison on write; the cancellation-reason exception; turning off notifications (no real effect until slice 6).
**Done:** a change with a stale version is not written, and the history records intent and result.

## Slice 5: payments (request 9)
**Pieces:** document 10. **Tables:** `payments`, `active_payments`, `documents` (proof of payment).
**Rules to write first:** `PAG-02`, `PAG-03`, `PAG-05` to `PAG-07`.
**Tasks:** `interpret_payment`; different currency with an equivalent; correction with a new row; repeated-payment notice using the proof's fingerprint; **change every reader of `payments` to use `active_payments`, panel included**.
**Done:** two payments and a correction give the right balance in the bot and in the panel.

## Slice 6: reminders and notifications (request 10 and request 14)
**Pieces:** documents 11 and 17. **Tables:** `notifications`, `followup_history` inside `history`.
**External dependency:** the six templates approved by Meta through Twilio and the WhatsApp sender registered in Twilio (calendar time, not programming; started from phase 0). Edgar prefers to stay on Twilio (document 22). Without them, this slice is tested with a double for sending.
**Rules to write first:** 19 of the 22, nearly all.
**Tasks:** `interpret_reminder` with the double date calculation; clock every 5 minutes with atomic claiming; validity, nighttime window, merging notices and recipients; quote followup; drafts with no response; local time and zone.
**Done:** a notification isn't duplicated across a restart and after an outage only today's stage goes out.

## Slice 7: suppliers (request 11)
**Pieces:** document 12. **Tables:** `suppliers`, `supplier_contacts`, `history`.
**Rules to write first:** `PRV-02`, `PRV-03`, `PRV-06`, `PRV-07`, `PRV-08` and `REG-13`.
**Tasks:** `interpret_supplier`; similar names with `pg_trgm` and its threshold tuned with the initial load; E.164 phone numbers; soft delete.

## Slice 2b: files and exported chats (proposed 2026-10-02, document 34, NOT built)
**Rules:** `REG-14`, `REG-15`. **Tasks, one PR each:** (1) `prepare_material` with the caps and the local text of PDFs (no model; done 2026-10-02) and, separately, the attachment of the source file to the operation (D10); (2) `transcribe_document` for images and scanned PDFs, evaluated on the old bot's two real files and whatever samples exist (a scanned PDF is the one missing); (3) the upload page, its signed link and the `MATERIAL_KIND` question. **Decided 2026-10-02 on Edgar's delegation, reversible (document 34):** D4 (identity documents: accepted with four limits), D8 (link valid 1 hour), D9 (always ask quote or sale), D10 (the source file is attached to the operation on confirmation, an exported chat is not kept). Task 0: clear `drafts.material` when a draft closes (done 2026-10-02).

## Slice 8: audio (part of requests 1 and 2)
**Pieces:** document 06. **Tasks:** try 5 to 10 real audio clips in Mexican Spanish with the speech provider, pick one, integrate the transcription with confidence and retries before the graph. **Done:** `REG-12` with a complete case. It's the easiest slice to cut.

## Final switch
Webhook switch in a single PR once slice 5 is done and document 18's gate is met (parity with the current bot on requests 1 to 8, a real run equal or better and five days of real use without data loss). That day: backup and `reiniciar_base_v2.py` (checked beforehand with the non-destructive option), and the old code gets deleted. Slices 6 to 8 can come afterward.

**Before the first `staff_bot_v2` service exists on Railway** (not just before the webhook switch):
`LANGGRAPH_STRICT_MSGPACK=true` as an environment variable of THAT service, not set inside the app's code
(document 26: it's read once, at module level, so setting it from Python after something else already
imported the module does nothing -- open issue `langchain-ai/langgraph#7847`). It mitigates a real
vulnerability (CVE-2026-28277), it isn't a configuration preference.

## Risks of this plan
1. Slices 6 and 7 depend on third parties (Meta and Twilio for the templates, the supplier load); Twilio's per-message charge can weigh heavily on the margin (document 22); if they slip, the final switch waits only until slice 5.
2. Slice 2 is the biggest (register, confirm, drafts, directory data); it can be split into two PRs.
3. The capacity of one person with 1 or 2 hours a day (project memory, an April datum, to be confirmed): that's why slices 6 to 8 are cuttable.
4. The cases to write are most of the work of each slice; better not to leave them for the end.

## Progress note (2026-09-29, end of the audit)
Slices 0 and 1 are built and running in production; slice 2 has requests 1 and 2 on text (quote and sale registered, confirmed, corrected, discarded), the supplier as a name (DEVIATION, document 06), and combined questions. Not built in slice 2: converting a quote (request 3),
PDFs and images, adding a supplier from the chat (slice 7), REG-05 and the currency default (both decided by Edgar on 2026-09-30: keep asking for dates, ask the currency). Rules with a complete case: 28 of 120; the ones with none are nearly all in subgraphs that don't exist yet.
