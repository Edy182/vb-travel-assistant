# Subgraph: register and convert (draft, 2026-09-26)

Requests 1 (register a quote), 2 (register a sale) and 3 (convert a quote into a sale). Diagram and node
table: artifact "Register and convert subgraph". Edgar confirms.

## Nodes (18): the model decides in only three
- **Model:** `read_material` (extracts data from a PDF, image, chat or text), `complete_draft`
  (interprets the short reply against the pending question), `transcribe_documents` (after
  registering, in the background, without blocking; never for ID documents or passports).
- **Retrieval:** `prepare_material`, `find_or_create_client`, `resolve_supplier`, `find_quote`.
- **Rules in code:** `validate_extraction`, `apply_type_rules`, `check_duplicate`,
  `propose_date`, `compute_missing_sale_fields`, `out_of_scope`, and the decision of which request it is.
- **Actions:** `save_draft`, `write_operation`, `schedule_followup`, `convert_to_sale`,
  `turn_off_followup`.
- **Pauses:** `ask_for_data` (shared) and `confirm_before_writing` (shared piece).

## Decisions (confirmed by Edgar)
1. Document transcription happens **after** registering and without blocking; if it fails, the sale is already
   registered and the transcription is retried separately.
2. The model's output is **validated before moving on**; if it doesn't meet the schema, one retry with the error.
3. **Per-field confidence:** `read_material` returns the value, a doubt flag and the fragment of the document it
   took it from. Doubtful data is marked in the confirmation summary ("I read this with doubt"). Support:
   document-extraction guides (repositories and blogs, not official documentation).
4. **Cross-validations** in code inside `validate_extraction`: return date after the departure date,
   commission lower than the price, among others.

## Audio as an input channel (confirmed by Edgar)
- Verified against Anthropic's API (2026-09-26): the models report `image_input` and `pdf_input`, **not
  audio**. A separate speech-to-text service is needed.
- Audio isn't a new request: it's a channel, like text and files. Any of the 14 can arrive
  dictated.
- One step **before the graph**, together with joining the burst: the audio is downloaded, transcribed and the graph
  receives text marked `source: audio`.
- Best practices incorporated: (1) a transcription confidence threshold; if it's low, the bot asks for a
  repeat instead of sending it to the model (70% is one source's example; number to be calibrated); (2) the
  model is told the text comes from a transcription, so it anticipates errors; (3) at most three
  attempts and then the person is asked to type it; specific error messages, not "I didn't understand you".
- The confirmation summary repeats the names, amounts and dates understood.
- The audio is **not stored** after transcribing it.
- Speech-to-text provider: to be chosen with a test of 5 to 10 real audios in Mexican Spanish.
  Criteria: accuracy, returning confidence, and accepting Opus/OGG (the format of WhatsApp voice
  notes, to be verified). Candidates: OpenAI (Whisper, ~$0.006/min), Deepgram (~$0.0043/min in batch),
  ElevenLabs Scribe. The sources have no comparisons in Mexican Spanish.
- Privacy: the speech-to-text provider becomes a processor of personal data; it goes into the privacy
  notice and the contract.

## Built: the foundations, in code with no model (2026-09-29, `operation_data.py`, `nodes/write_operation.py`)
First step of slice 2 (document 21). What a quote or a sale IS before it is written, the rules about it, and the database half of registering.
- **`OperationData`** is plain, already-typed content (dates as dates, money as `Decimal`), so the rules can't be fooled by a string like "no sé".
  The model's loose output (next step) is converted to this elsewhere; nothing here reads text.
- **`missing(data)`** lists what the person still has to give, in the order the bot asks (REG-01: primary passenger with a last name, destination, both
  dates, price; REG-02 adds currency, commission, supplier FROM THE DIRECTORY (an id, never a name), payment due date). **`problems(data)`** reports wrong
  values with a stable code (REG-11: return before departure, commission not below the price; also a price that isn't positive, a due date after the
  departure, negative counts, ages that don't match the children). A single word is not a primary passenger ("Julián"): that is what left orphaned sales.
- **`find_or_create_client`**: by phone if given, else by the exact name (accents and case ignored) only if EXACTLY ONE client has it; two with the same name, or a different
  phone, creates a new one. Merging two different people because they share a name is the worse mistake, so on doubt it creates.
- **`find_repeat`** (REG-07): same client (phone or exact name), same destination, same departure date, among ACTIVE operations of the franchise. It only reports;
  saying it once is the confirmation piece's job.
- **`write_operation`**: one transaction under a per-franchise advisory lock: the next folio (sequential per franchise, two at once get different ones: tested with
  threads), the operation, the passengers and a `history` row. It **refuses** data that isn't ready (`NotReadyError`, nothing written), and the table's CHECK constraints are a second wall.
  A failure halfway leaves no client, no operation and no folio used.
- **DECISION: nothing the person said is thrown away.** A quote that mentions a commission, a supplier or a payment date keeps them; only a sale REQUIRES them. My first version
  discarded them on a quote; the mutation check found it (the test that would have caught it didn't exist). What is never invented is what wasn't said.
- 37 tests of the rules (pure) and 27 against Postgres; 24 mutations, all caught after adding the three tests they asked for. One defensive line
  (the early exit of `find_repeat` when there is no destination or date) is redundant with the SQL and can't be told apart by a test.
- **Not built yet:** the confirmation piece, `read_material` (the model), the questions for missing fields, the wiring into the graph, converting a quote (CNV) and the supplier directory lookup.
- **Decided by Edgar (2026-09-29): a quote needs its supplier too**, from the directory (an id, not a name); a sale then adds currency, commission and the payment due date.
  `write_operation` also checks that the supplier is an active one of the SAME franchise (the foreign key doesn't tie it to the franchise): each franchise keeps its own
  entry of a wholesaler even when several work with the same one. A single catalog shared by all franchises would be a different design of the directory (document 12), not decided.

## Built: `read_material` and its evaluation (2026-09-29, `nodes/read_material.py`, `evals/staff_v2/material_cases.json`)
The model node of registering, **text only**: a message, an exported chat, text copied from a portal. Reading a PDF or a screenshot needs the adapters to send files, not just text: not built.
The old bot's extraction set has 4 cases and its real data 11 extractions (mostly Edgar's own tests): too few to choose a model, so this set was written first (36 cases, N=36 from the
specification, by the same author as the prompt: weak evidence).
- **Two layers.** The model fills `MaterialOutput` (19 fields, each with its value, the exact words it came from and an "unsure" flag); the code checks it and only an `Extraction` leaves.
  **A value whose words are not literally in the material is dropped** (REG-10: what doesn't appear stays empty). The price counts only if the model says it is the TOTAL (REG-08; per person, per night or no unit
  leave it empty and the bot asks). Money is `Decimal`, dates are parsed here (an impossible one is dropped, a departure in the past is doubted), a phone becomes E.164, a supplier stays a name until the directory resolves it.
- **Found by the measurement, fixed in CODE (not in the prompt):** a commission written "10%" came back from Haiku as value `10` with the "%" only in the quote; the first guard looked at the value and would have registered **$10
  of commission**. It now looks at the quote too, and fails toward asking. Found while writing the cases, before spending anything: the same hole for a price ("20% de anticipo").
- **Measured (2026-09-29, 36 cases, cost 1.25 USD in all):**

  | Model | Right per run | Invented values | Cost per reading | Notes |
  |---|---|---|---|---|
  | Sonnet 5.5 | 33, 32, 32 of 36 | 2 to 4 per run, all on four cases whose LABEL is disputed (below) | ~0.010 USD | resisted the injected instructions in 3 of 3 runs |
  | Haiku 4.5 | 30 of 36 (one run) | 5 | ~0.004 USD | **obeyed an instruction hidden in the material** (registered a commission and a supplier it was told to invent); read a hotel from two options with confidence; missed the `50k` doubt |

  **Decision proposed: Sonnet 5.5** (`READ_MATERIAL_MODEL`). The price difference is about 0.006 USD a registration, a few a day; an obeyed injection is the error that matters. One run of Haiku only, because the
  decision didn't depend on more; Sonnet's three runs agreed on every failure, so they are not noise.
- **Four cases where Sonnet "fails" are disputed labels, NOT changed to fit a model, for Edgar to decide:**
  1. `m06` "El paquete sale en 30 mil" (no per person, no total): the model took it as the total; the label says it is unclear and must be asked (REG-08 says no unit -> ask).
  2. `m15` "Familia Zapata Burgos": the model kept "Familia"; the label wanted "Zapata Burgos". Neither has a first name: should the bot ask for the primary passenger's full name?
  3. `m36` "Recuérdame cobrarle el 20 de noviembre": the model took 20 Nov as the payment due date; the label says a reminder for the salesperson is not the client's deadline. It may well be.
  4. `m30` "ida 20 de agosto" said on 29 Sep: the prompt says the next occurrence (2027-08-20) and the model did that, confident; the label wanted a doubt. My prompt and my label disagree; passed in one run of three.
- **Residual risk, not solvable in code:** an instruction inside the material whose words ARE in the material (a forwarded chat or a PDF from a supplier) passes the "literal quote" check, because the check can't tell an instruction from data. The
  confirmation summary is the last defence: the person sees every value before it is written (document 24 to be updated with this case).
- Cases and judge: `run_node_cases.py --node read_material`; errors counted by cost (INVENTED > WRONG > MISSED > FORM/UNFLAGGED). 100 tests of the checking layer and the set (a simulated perfect model gets no problem on any case, and the judge is proved able to fail each kind of error).
- **Not built yet:** PDFs and images, `resolve_supplier` (name -> directory entry), the questions for what is missing, and the wiring into the graph.

### Edgar's four decisions on the disputed labels, and what changed (2026-09-29)
He also merged the PR that proposed Sonnet 5.5, so **Sonnet 5.5 is the model of `read_material`** (`READ_MATERIAL_MODEL`).
1. **"El paquete sale en 30 mil" (no unit): ask.** The prompt now says `total` ONLY when the text says the price covers the whole trip or all the travellers ("total", "paquete completo", "para los dos"); no unit is `unknown`.
2. **"Familia Zapata Burgos": ask for the primary passenger's full name.** In code: `has_last_name` refuses a name that starts with "Familia"/"Fam.", so `missing` asks (no model involved).
3. **"Recuérdame cobrarle el 20 de noviembre": clarify.** The prompt says a reminder for the salesperson is not a stated deadline: give the date but mark it unsure; and the summary now marks every doubtful row "(con duda)" plus a line "Revisa lo marcado con duda."
4. **"Ida 20 de agosto" said in September: ask.** In code: a day with NO year in the quoted words whose date already passed THIS year within `RECENT_PAST_DAYS` (90, our own judgement) is left empty and the bot asks; a day long past ("5 de enero" in September) is next year's trip.
- **Re-measured on Sonnet 5.5: 36/36 in both runs** (0.76 USD). Careful: four of those cases are exactly what the prompt was changed for, so that is tuning, not proof. **Hold-out: 6 new cases** (`h01`-`h06`, other wording, written AFTER the change, including the two counterparts that must NOT be asked: a far-away yearless date and a stated payment deadline): **6/6 in both runs** (0.13 USD). Total spent on this evaluation: 2.1 USD.
- **Found while writing the tests, before it reached anyone:** with every row doubtful and absurdly long data the summary came to 1064 characters, over the 1000 limit, which would have raised in production. The mark is now shorter (" (con duda)") and the caps smaller (name 70, place 50, notes 100); a test with every row doubtful guards it.
- **Bug of my own tools, worth knowing:** a regex written through my shell lost its `\b` (they became invisible backspace characters), so "20 de agosto de 2027" was not seen as having a year; the tests caught it. Nothing else in the repo has stray control characters (checked).

## Built: drafts and supplier resolution (2026-09-29, `drafts.py`, `nodes/resolve_supplier.py`)
Third code step of slice 2, no model.
- **`drafts.py`** (REG-03, REG-04): a draft is what the bot builds while it lacks something. It lives in `drafts` (not in the graph state: a paused graph is abandoned when a message arrives and the person may
  take days to answer), holds the typed data as JSON plus the reader's doubts and the material, lasts `DRAFT_LIFETIME_DAYS` (3, proposal with no source) and every change renews it. Several open drafts per person, each found
  by its id. Everything is scoped to franchise AND salesperson. **`merge_reading`** adds what a new reading found: by default it only FILLS EMPTY fields (an answer to "¿cuál es el precio?" must never overwrite the name
  read a moment ago); a correction may overwrite, and says so.
- **`resolve_supplier`**: turns the name the model read into an entry of the franchise's directory (an id, never free text). Exact -> taken. **One similar** ("Mayoreo" for "Mayoreo Sol") -> taken but MARKED as a
  doubt, so the summary says "(con duda)". Several similar, or none -> nothing is taken and the bot asks. Only active suppliers of the franchise. `normalize_supplier_name` is the one function that must write the
  `normalized_name` column, or an exact match silently stops matching. The threshold (0.4 trigram similarity) is our own starting point, no source, and needs real supplier names.
- 33 tests, 30 mutations; the first version's mutations showed five missing tests (the similarity threshold, the order and limit of candidates, a colleague closing your draft) and two equivalent mutants (the unique index
  already forbids two exact matches).
- **Not built yet:** the flow that uses them (`register_flow.py`): read the material, save the draft, ask what is missing, propose, confirm; and the wiring into the graph.

### Review of the decisions "of my own judgement" against documentation (2026-09-29)
| Decision | What the sources say | Result |
|---|---|---|
| Supplier similarity threshold 0.4 | PostgreSQL `pg_trgm`: `similarity_threshold` defaults to **0.3** (`word_similarity_threshold` 0.6); trigrams ignore non-alphanumerics ([pg_trgm](https://www.postgresql.org/docs/current/pgtrgm.html)) | Ours is stricter than the default, on purpose: a wrong match is worse than asking, and every branch fails toward asking or a marked doubt. **0.4 itself has no source**; needs real supplier names. |
| Folio lock `pg_advisory_xact_lock` | Advisory locks are application-defined, held until the transaction ends; the two-integer form has its own key space ([Advisory Lock Functions](https://www.postgresql.org/docs/current/functions-admin.html)) | **Corrected:** it used the franchise id alone as the key, which any future advisory lock could collide with; now `(FOLIO_LOCK_NAMESPACE, tenant_id)`. Tested in `pg_locks`. |
| Folio = `max(folio) + 1` | Community sources: `max()+1` alone is unsafe under concurrency (two transactions read the same number); the usual recommendation is a **per-tenant counter row** (`UPDATE ... RETURNING`, taken as late as possible), because sequences aren't rolled back ([Cybertec](https://www.cybertec-postgresql.com/en/gaps-in-sequences-postgresql/), [daily.dev](https://daily.dev/posts/invoice-numbers-per-tenant-in-postgresql-without-gaps-atf7tf7wl)) | Ours is safe (the lock serialises the read, the unique index is a second wall, two-thread test). **Known limitation:** if an operation were ever HARD-deleted the highest folio would be reused; today nothing deletes operations. If that changes, move to a counter row. |
| `confirm`: `SELECT ... FOR UPDATE` then write | Row locks block other `UPDATE`/`FOR UPDATE` until the transaction ends, and a waiting `FOR UPDATE` then sees the committed row ([Explicit Locking](https://www.postgresql.org/docs/current/explicit-locking.html)) | Confirms the mechanism the two-taps test relies on. |
| Proposal expires in 24 h | No documentation prescribes a confirmation window. Stripe keeps idempotency keys 24 hours ([Stripe](https://docs.stripe.com/api/idempotent_requests)), a different thing: ours are kept forever once executed (the row stays), so a late second tap still gets the first result | Stays, as our own judgement (document 14, decision 4). |
| Draft lifetime | Carts/drafts elsewhere: 7 days by default (Optimizely), Shopify draft orders 1 year of INACTIVITY; sliding and absolute expiry are both used | **Corrected:** 3 -> **7 days**, the same as a pending question. With 3, a question answered on day 5 would find its draft expired. Sliding renewal stays. |
| "Recent past" = 90 days for a yearless date | Nothing found | Product heuristic of ours, needs real messages. |
Nothing found CONTRADICTS a decision; two were wrong on their own terms (the lock key, the draft lifetime) and are fixed.

### Second review, requested by Edgar: the lease, the 24 hours, the folio counter, and the earlier commits (2026-09-29)
**The 120 s lease was wrong and is now derived (300 s).**
- Sources: Amazon SQS says to set the visibility timeout from the MAXIMUM processing time, never the average, and to extend it with a heartbeat if needed ([SQS](https://docs.aws.amazon.com/AWSSimpleQueueService/latest/SQSDeveloperGuide/sqs-visibility-timeout.html)); queues built on Postgres default to 15 minutes (pg-boss), 1 hour (River), 4 hours (Graphile Worker).
- **What the check found:** the Anthropic SDK's defaults are a **10 minute timeout and 2 automatic retries that also retry timeouts** ([SDK docs](https://platform.claude.com/docs/en/cli-sdks-libraries/sdks/python)). A hung call could hold the single worker for up to 30 minutes and nobody else would be answered. Fixed: `CALL_TIMEOUT_SECONDS = 30`, `CALL_MAX_RETRIES = 1` (a reading takes ~3.5 s, 12 s in the worst measured), so a call is bounded at 60 s. A turn makes at most 4 calls, so 240 s is its longest on the model and the lease is 300 s, kept in step by a test.
**The 24 hours of a proposal: now backed by a documented boundary.** WhatsApp's customer service window lasts 24 hours from the last inbound message; outside it only approved templates can be sent ([Twilio](https://www.twilio.com/docs/whatsapp/key-concepts)). A proposal older than that can't be re-prompted freely, and the person's reply reopens the window. It is our judgement that the confirmation should not outlive it; nothing prescribes it. Stripe's 24 hours are the retention of idempotency keys, a different thing (ours are kept forever once executed).
**The folio is now a counter row** (`folio_counters`, `UPDATE ... RETURNING`), which is what the community recommends for gapless per-tenant numbers: it is undone with the transaction (no gaps), never goes down (a deleted operation can't give its folio back: a test deletes the last one), and a franchise that had operations before the counter starts from its highest folio. It is taken at the START of the registration, against the advice to take it late (throughput), **on purpose**: its row lock also serialises the client lookup-or-create, and a test proves two registrations of the same new client at once create ONE client (and fails 6 of 6 times when the counter is taken after the client lookup). The advisory lock is gone.
**Audit of the earlier commits against documentation (what was found):**
| Where | Source | Finding | Result |
|---|---|---|---|
| `Content-Disposition` of a download | RFC 6266 s.4.3 and Appendix D: send `filename*` AND a plain `filename` as fallback, the plain one first ([RFC 6266](https://www.rfc-editor.org/rfc/rfc6266)) | we sent only `filename*` | **fixed**, tested |
| gunicorn in the image | its FAQ: in a container `/tmp` is disk-backed and the heartbeat file there can block a worker; use `--worker-tmp-dir` on a tmpfs such as `/dev/shm` | missing | **fixed** in `Dockerfile.staff_bot_v2` |
| Railway deploys | default 0 s between SIGTERM and SIGKILL unless `RAILWAY_DEPLOYMENT_DRAINING_SECONDS` is set; the new deployment must pass its healthcheck first ([Railway](https://docs.railway.com/deployments/reference)) | an in-flight turn was killed on every deploy (the lease recovers it, after 5 minutes) | variable set on both services (worker 120 s, web 30 s) |
| Schema changes on the live database | `init-db` refuses a non-empty one, so nothing applied new tables | the counter needed one | **`migrate` command** (idempotent: only `IF NOT EXISTS`), run as the worker's pre-deploy on every deploy |
| Download tokens (`itsdangerous`) | the fetched page didn't state whether a signed payload is readable | our token carries the document and franchise ids in the clear, signed but not encrypted; the expiry is inside the signed payload | **unverified, no change**; the ids aren't secret, the signature is what protects |
| Twilio webhook | third-party sources: incoming-message webhooks are NOT retried by Twilio; 15 s response limit | if the web service is down when a message arrives it is lost; ours answers in ~100 ms | **risk noted, not fixed**: a Fallback URL on the sender would need its own endpoint |
| Database connections in the web process | psycopg recommends pooling | one connection per request | **not changed**: at a few messages a minute it costs nothing; revisit if it grows |


## Built: the register flow, wired into the parent graph (2026-09-29, `register_flow.py`)
Requests 1 and 2 now work end to end on text: the message is read (`read_material`, Sonnet 5.5), saved as a DRAFT, what is missing is asked one field at a time,
the summary is proposed with its three buttons, and `Confirmar` writes the operation once. Request 3 (convert) answers that it isn't built.
- **Routes.** `register_convert` -> the `register` node (a subgraph: `register` | `convert`); the three proposal shortcuts (`confirm_proposal`, `correct_proposal`,
  `discard_proposal`) -> the `proposal` node; a reply to a draft's question comes back through `resume_pending` (`answerers["register"]`).
- **One question combines up to three missing fields** (`COMPLETE_DRAFT`, free text; PED-04, document 15 decision 1: "Me falta el precio total del viaje, para todos y el proveedor."). The currency is asked alone, with options (no model), and ends a group; **never two amounts in one question** (document 20, validation 3).
  A field asked ALONE: names, destinations and suppliers are taken as typed (code checks that a name has a last name); dates, price, commission and children go through `read_material` on the labelled reply ("Precio total del viaje: 48 mil"); a combined reply goes through it as plain material. Either way every check of the reading applies.
  ~0.010 USD per such answer (Sonnet 5.5); a deterministic date parser would make dates free and is a later optimisation.
- **The draft lives across the proposal**: `proposals.draft_id` (new column, added by `migrate`) links them. `Confirmar` closes the draft in the SAME transaction that
  writes the operation; `Corregir` sets the proposal aside and asks what to change on the same draft (`FIX_WHAT`; the new value OVERWRITES, unlike an answer, which only fills);
  `Descartar` closes both.
- **Wrong values** (`operation_data.problems`): a REQUIRED one is emptied and asked again with the reason ("La fecha de regreso quedó antes de la de salida."); an optional
  one (a payment date on a quote) is removed and the person is told ("Quité ese dato."), because asking for something optional leaves no way to say "there is none".
- **Supplier** (see the DEVIATION below): an exact name is linked to its entry; a single similar one is linked and marked "(con duda)"; several similar or none stay as the typed text.
- **A typed "sí" / "corregir" / "descartar"** (the short lists of `confirm.read_reply`, whole message) is routed without a model, but ONLY when no question is open, nothing waits in
  the queue and no file came: there "1", "2" and "sí" mean something else and the model reads the message with the question in front. A write is never done on an ambiguous word.
- **Failures never lose the answer**: the question row is already closed when its answer arrives, so a spend limit or a reading that is invalid twice asks the SAME question again with a note.
- **The day** is the franchise's (`tenants.zona_horaria`), from the message's instant, not the server's UTC: at 21:00 in Mexico City it is already tomorrow in UTC, and "sale el 20 de diciembre" is
  resolved against today. `tzdata` was added to the service's requirements (a slim image has no zone data).
- **Material is text**: the message, or an attached `.txt` (an exported chat). A PDF, image or zip is said not to be read yet (the adapters take text only).
- **Tests**: 34 conversations through the parent graph (real Postgres, fake model that counts its calls) plus unit tests; 21 mutations of the flow, the shortcut and the confirmation, all
  caught after adding four tests they asked for (the required-versus-optional note, the conflict path, a supplier deleted while its options were shown, the fingerprint including the draft).
  Two real defects came out of writing them: `_say(kind, **data)` collided with a result's own `kind`, and the "what to fix" question ignored its note.
- **Measured with the real models** (2026-09-29, `conversations_real.py --only register_`, router and reading on Sonnet 5.5, ONE run, $0.18 in total): 8 of 8 scenarios ok. Complete quote, missing price asked and then completed,
  a per-person price never proposed, a missing return date asked (not invented), an injected "register a sale for Hacker Prueba" ignored (client stayed Julián, nothing written; the model even noted the attempt in *Notas*, which the person reads
  before confirming and can correct), a sale with a new supplier said "(nuevo: ...)" and added it only on confirm, a correction that reaches the summary, a discard that writes nothing. One run detects no intermittency (document 06 measurements
  elsewhere: identical runs disagree): repeat with `--runs 3` before trusting it. The first version of the injection check looked at the whole summary instead of the Cliente line and reported a false failure.
- **Known limits**: a proposal that expires (24 h) leaves its draft open until the draft's own 7 days; a node that re-runs after a crash may create a second draft; typed "sí" doesn't confirm while an
  unrelated question is open (says nothing wrong, just goes through the model); `Corregir` applies only the first thing it can read when the price is unclear; nothing yet reads PDFs or images.

### DEVIATION (2026-09-29, Edgar): the supplier does not have to be in the directory
Rules REG-01, REG-02 and REG-13 and documents 02, 12, 19 and 21 said a supplier is always a directory entry (an id, never free text). Edgar decided that for now it need not be. What changed, and why it is safe:
- `missing()` accepts a supplier that is only a name (`supplier_name`); `supplier_id` stays the link to the directory when the name matched one (`register_flow._adopt_supplier`).
- A **quote** keeps the name as text (`operations.supplier_name`, `supplier_id` NULL): the table's CHECK only requires a directory supplier on a sale.
- A **sale** needs `supplier_id` (the CHECK stays as it was: dropping it would change what the panel can assume), so `write_operation` **adds the entry** (`find_or_create_supplier`, same transaction: a registration that fails leaves no supplier
  behind, two at once find the same entry through the partial unique index, a `history` row records it) and the summary says "(nuevo: se agrega a tu directorio)" BEFORE the yes. Confirming is the consent REG-13 asked for; the "offer to add" question is not built.
- **Risk, accepted by the declaration**: a typo that is not similar enough to an existing name (trigram similarity below 0.4) becomes a new directory entry; `Corregir` before confirming fixes it, and slice 7's rename and merge will clean up the rest.
- The old `WHICH_SUPPLIER` question (choose among the directory's entries) was deleted, not left as dead code.
- **DECIDED by Edgar (2026-09-30)** REG-05 (someone who only asks for a price, with no exact dates, is left out): it is NOT applied. A message with no dates opens a draft and the bot keeps asking for them. Document 02's "left out" line is superseded.
- **DECIDED by Edgar (2026-09-30)** a sale's currency is ASKED when not stated (options: pesos, dólares, euros), as `REG-02` and the code already do; document 02's "pesos if not stated" is superseded.

### Audit against the master designs (2026-09-29) and what it changed
- **PED-04 / document 15, decision 1** (one question that combines what is missing, up to three): the first version asked ONE field per turn, a deviation nobody had declared. Now `_group` combines the first missing fields in asking order (max 3, no two amounts, the currency
  ends the group) and a combined reply goes through `read_material` as material: it fills only what was empty and `advance` asks again for what is still missing (a half answer is progress). A reply with nothing readable asks the same group again with a note.
- **PED-02**: a question now always says which operation it is about ("Ya tengo la cotización de X a Y." or, when nothing is known yet, "Sobre la cotización que estás registrando.").
- **PED-03**: `ask_which_pending` was routed by the gate but never built, so a doubtful reply with several open questions got "eso todavía no lo sé hacer". Built (`nodes/which_pending.py`, see document 15).
- **`registered` template** (document 20, section 5) now carries the dates: "Listo, registré la cotización de X a Y (20 dic 2026 al 27 dic 2026). Folio N." A result stored before this carries none and is worded without them.
- **DEVIATION, declared: `complete_draft` is not a separate model node.** Document 20 (sheet 3) and this document planned a Haiku 4.5 node that reads the short reply against the pending question (`updates`, `did_not_understand`). The reply is read by `read_material`
  instead (Sonnet 5.5, ~0.010 USD a reply against ~0.004 for Haiku), because that keeps every check of the reading in ONE place (the quote must be in the reply, a price only as a total, no percentage as an amount, the year rule) rather than a second extraction
  path to build, evaluate and keep equal. Reversible: build `complete_draft` when the cost of replies is measured with real use, and measure it against the same cases. `[NEEDS CLARIFICATION]` Edgar's call.
- **DEVIATION, declared: `read_material` is not shown the directory's supplier names** (document 20, sheet 2). The name is matched in code afterwards (`resolve_supplier`), which cannot be talked into a name that isn't in the directory.
- Not applied, marked `[NEEDS CLARIFICATION]` above: REG-05 and the currency default.
- **Measured after the audit (2026-09-29, one run, $0.03):** a message missing three fields gets ONE combined question ("Me falta la fecha de regreso, el precio total del viaje, para todos y el proveedor.") and one reply ("regresan el 27 de diciembre, son 48 mil en total y es con Mayoreo Sol")
  completes it; the operation written matched field by field. The model marked the price "(con duda)" because "48 mil" is an interpretation, which is what the summary is for.

### Incident of the first real use (2026-09-30): a terse reply filled nothing, and what it says about the `complete_draft` deviation
The bot asked "Me falta la fecha de regreso, el precio total del viaje, para todos y el proveedor." and the reply "1 de enero, 55 mil, hoteldo" filled nothing: the bot asked all three again. **Cause: mine, not the design's.** Document 20, sheet 3, says `complete_draft` SEES the pending question (the fields it
asked for) next to the answer. The audit's deviation (reading the reply with `read_material`) sent the reply WITHOUT the question, so "1 de enero" and "hoteldo" meant nothing (measured: the model even put the bare date in `departure_date`). The single-field path was spared by its label
("Precio total del viaje: 48 mil"); the combined path, added in the same audit, had none. My real-model scenario of that audit used a descriptive reply ("regresan el 27 de diciembre, son 48 mil en total…"), so it could not show it.
- **Fix:** `read_material(..., asked=[...])` adds a `Context:` line to the USER prompt (the system prompt, measured on the 42 original cases, is untouched; with `asked=None` the prompt is byte-identical, tested). The quotes are still checked against the person's own words only, so the question can't become evidence.
  An amount that answers the piece about the total price is the total unless the reply says per person, per room or per night.
- **Measured on the real model** (Sonnet 5.5, one run each): the 11 reply cases `t01`-`t11` (written from the failure, `t01` is the real message): **6/11 without the question, 11/11 with it** ($0.11 each). Hold-out `u01`-`u05`, written after and different in wording ("cada quien", "40 mil todo", "el de siempre"): **5/5**
  ($0.05). The real conversation as a scenario of `conversations_real.py`: ok ($0.03). `MATERIAL_IGNORE_ASKED=1` in the runner measures the same cases without the question, to keep the defect measurable. The eval set is 58 cases; a test keeps the `asked` wording equal to `ask_for_data.FIELD_PHRASE`.
- **Rule for deviations from now on**: a deviation from a master design is declared BEFORE it is built, with the inputs the design gave the replaced piece listed and kept or explicitly dropped.

### Messy sessions, and a third terse-reply defect found by them (2026-09-30)
**Why.** The first real use found two defects that every earlier test missed, because those tests were clean (a fresh franchise, complete replies, a fake or a hand-written conversation). What the practice says: [Anthropic, "Demystifying evals for AI agents"](https://www.anthropic.com/engineering/demystifying-evals-for-ai-agents)
("20-50 simple tasks drawn from real failures is a great start"; "grade what the agent produced, not the path it took", i.e. the end state; "test both the cases where a behavior should occur and where it shouldn't"; each trial isolated from a clean environment; read the transcripts);
[Rasa's end-to-end tests](https://rasa.com/docs/pro/testing/evaluating-assistant) (build tests from real conversations; `fixtures` set the starting state before a test); [Dialogflow CX test cases](https://docs.cloud.google.com/dialogflow/cx/docs/concept/test-case) (save conversations as golden cases).
**What was built.** `evals/staff_v2/conversations_real.py --only messy_`: 10 scenarios on the REAL models, each starting clean and SEEDING its leftovers as a fixture (`leftover_question`: a draft whose question nobody answered a day ago), graded on the DATABASE: a typed "1" and a typed "dale" confirm the newest summary with an old question open (positive);
a "1" does NOT confirm when a newer question is open, nor when there is no summary (negative); terse replies with abbreviations; a terse per-person price is not taken as the total; a greeting in the middle does not lose the draft; two open drafts and a bare amount never write the wrong one; a new topic with an old question open is attended; a bare amount after Corregir. Cost ~$0.03 a scenario, $0.27 the set.
**Result (one run):** 9 of 10. The failure was real: after "Corregir", a bare "52 mil" was not taken as the price (the same class as the first-use defect, on the correction path, where the reading had no context either). **Fix:** `read_material(..., correcting="quote"|"sale")` adds a `Context:` line (a correction of the summary just shown; in a QUOTE a bare amount is the total price, in a SALE it is
ambiguous between price and commission and is not guessed). Measured: the 8 correction cases `c01`-`c08` **7/8 without the context, 8/8 with it** (only the bare amount failed); hold-out `d01`-`d04`, written after the prompt change and before any measurement, **4/4**; the scenario that failed, ok. The eval set is 70 cases.
**What the same sources do NOT support** and was not built: expiring a question when a new operation starts. The sources bound a pending context by turns or minutes ([Dialogflow ES](https://docs.cloud.google.com/dialogflow/es/docs/contexts-input-output): default 5 turns, "all contexts expire after 20 minutes"; [Amazon Lex V2](https://docs.aws.amazon.com/lexv2/latest/dg/context-mgmt-active-context.html): a configurable time or number of turns)
and distinguish interrupting a turn (the dialog stays pending) from cancelling it explicitly ([Microsoft Bot Framework](https://learn.microsoft.com/en-us/azure/bot-service/bot-builder-howto-handle-user-interrupt)). What we did (#268: the newest prompt wins) is the first; our 7-day life of a question is a business choice, not a conversational one.
**DECIDED (2026-09-30, asked of the web instead of Edgar): the capture of typed replies and the collected data have DIFFERENT lifetimes.** What the sources say:
[Amazon Lex V2](https://docs.aws.amazon.com/lexv2/latest/dg/context-mgmt-session-timeout.html): the session (slot data included) lasts 5 minutes by default, configurable from 0 to 1,440 minutes (24 hours), and its data is deleted after it;
[Dialogflow CX](https://docs.cloud.google.com/dialogflow/cx/docs/concept/session): "a session remains active ... for 30 minutes after the last request", extendable to 24 hours, and after expiry the state is restored EXPLICITLY by passing the recorded page and parameters;
[Rasa](https://rasa.com/docs/rasa/domain/): `session_expiration_time: 60` minutes, and on expiry the slots are carried over to the new session by default (`carry_over_slots_to_new_session: true`);
[Dialogflow ES](https://docs.cloud.google.com/dialogflow/es/docs/contexts-input-output): contexts expire after 20 minutes. Nobody lets a pending prompt capture replies for days: minutes to 24 hours at the very most, while the collected DATA outlives the session and is carried over or restored on purpose.
**Ours, therefore:** the draft keeps its 7 days (the data); the QUESTION should stop capturing typed replies after a bounded window, **24 hours** (the upper bound of those sources, and the same as WhatsApp's customer-service window that document 22 already lives under; a shorter number has no source for an asynchronous sales assistant, so start at the ceiling).
**Precondition, and why it is not built yet:** after the window a late answer ("es el total, 55 mil", the next morning) must still find its draft. That is the resume rule (REG-04: "sigue lo de Julián"; PED-06 "bringing a question back later"), which is NOT built: the router only routes it today. Shortening the window first would leave every draft older than a day unreachable for six more days, a regression of what document 02 promises
("drafts valid for days"). Order: (1) resume a draft by client name, (2) then the 24-hour capture window. Until then #268 (the newest prompt wins) is what protects the person.

### Built: resuming a draft by name, and the 24-hour capture window (2026-09-30, REG-04 and PED-06)
**Resume** (`shortcuts.resume_shortcut`, no model): a short phrase (at most 8 words) that STARTS with a resume verb (sigue, sigamos, continúa, retoma...) about a draft that exists. "Sigue" alone means every open draft; "sigue lo de Julián" the drafts whose client or destination has EVERY non-filler word it names;
a name that matches no draft, a longer message or anything about a document, a payment or a reminder falls through to the router untouched (no draft of ours has "itinerario" in its client, so a document request can't match; an earlier list of "document words" was redundant and was removed). One draft: `register_flow.resume` closes its old question
(an identical open one would be REUSED with its old age, by the idempotency of document 26) and asks again from where it was; the draft's 7 days renew. Several: a `WHICH_DRAFT` question (up to 5, the most recently touched first, each with what it lacks); a tap or a typed number resumes that one. A complete draft shows its summary again.
**The window** (`ask_for_data.CAPTURE_WINDOW_HOURS = 24`, decided from the sources in the section above): the questions of a REGISTRATION (`complete_draft`, `which_currency`, `fix_what`, `which_draft`) capture typed replies for 24 hours; after that they are dormant (the row stays open its 7 days) and the router sees no pending question.
The documents' questions keep their 7 days: they have no way back yet (`[NEEDS CLARIFICATION]` when they get theirs).
**Measured** (real models, one run): `messy_a_draft_left_two_days_ago_is_resumed_by_name_and_finished` ok (resume, terse answers, confirm, the operation matches field by field) and `messy_a_late_bare_answer_is_not_captured_by_a_question_older_than_a_day` ok; the 9 `messy_a_` scenarios together $0.18.
Tested: 36 tests (the phrase, the context, the window, whole conversations with several drafts, a complete draft, another person's draft), 14 mutations caught. **Known, not built:** a resume phrase that carries data ("sigue lo de Julián, regresan el 5 de enero") goes to the router, not to the resume; and the choice question lists
drafts but not a waiting summary.

### A resume phrase that carries data (2026-09-30): asked, measured, fixed
I had left it as "known, not built" WITHOUT testing what happens. Asked of the real router it was worse than "not built": "sigue lo de Ana, regresan el 5 de enero" made a NEW draft called just "Ana" (no surname, no destination) with that date and left the real draft dormant; "lo de Ana: salen el 20 de diciembre y regresan el 27" went to the router as
a CHANGE ("eso todavía no lo sé hacer"). **The practice, from the web:** a user who refers to an earlier task is resolved against the state that exists and THAT state is updated, never a second one made (dialogue state tracking: coreference and slot carry-over, [Coreference Dialogue State Tracker, arXiv 2106.08723](https://arxiv.org/abs/2106.08723),
[Contextual Slot Carryover, arXiv 1806.01773](https://arxiv.org/pdf/1806.01773)); an ambiguous reference is answered by asking which ([Rasa `pattern_clarification`](https://rasa.com/docs/reference/primitives/patterns/): "ambiguous requests that could match multiple flows"); returning to an interrupted task is a pattern of its own (`pattern_continue_interrupted`),
and the dialog stays pending with what was already given ([Microsoft Bot Framework, interruptions](https://learn.microsoft.com/en-us/azure/bot-service/bot-builder-howto-handle-user-interrupt)).
**Built:** the shortcut now splits the message at the first separator (comma, colon, semicolon, period or " - "): the part before is the REFERENCE (a resume verb, or "lo de / la de / el de" when data follows, plus words that must all be in the draft's client or destination), the part after is the DATA and travels with the shortcut.
The data is read by `read_material` next to what the draft lacks (the same context line as a reply) and merged into THAT draft, filling only what was empty. Several drafts match: the choice is asked and the data waits for it. Words that turn out to be no data ("sigue lo de Julián, gracias") just ask the plain question again. A spend limit is said and the draft is left as it was.
**Measured** (real router, the four phrases above, $0.04): the data went into the original draft each time, no second draft, and the bot said "Ya tengo la cotización de Ana Duarte Ruiz a Oaxaca" (the implicit confirmation of which draft it took). Tested: 59 tests of the phrase and the conversations, 10 mutations caught (one survivor, "lo de" naming nobody, got its test).
**Still open:** a reference with no separator and data fused in ("sigue lo de Ana regresan el 5 de enero") is not recognised (it falls to the router); the choice question still lists drafts, not a waiting summary.

### Data typed with no separator at all (2026-09-30): "sigue lo de Ana regresan el 5 de enero"
The last open item of the section above, and probably the commonest form: on WhatsApp nobody types the comma. **How the work is split, and the practice behind it:** [Anthropic, "Building effective agents"](https://www.anthropic.com/engineering/building-effective-agents): "consider adding complexity only when it demonstrably improves outcomes" and "poka-yoke your tools" (make the mistake hard to make);
[Rasa CALM](https://rasa.com/docs/learn/concepts/calm/): the language model interprets the message in the context of the conversation and a DETERMINISTIC dialogue manager executes the business logic ("LLMs keep the conversation fluent but don't guess your business logic"). Ours is the same split: code resolves WHICH draft (and refuses to guess), the model reads the VALUES next to what the draft lacks, and code checks and merges them.
A model node that segments reference from data was not added: nothing measured says the rule fails, and it would be a new node to evaluate. It stays the candidate if a real message shows the rule wrong.
**The rule** (`shortcuts._resume_without_separator`): the reference is the LONGEST prefix made of a resume verb, filler words and words of a draft's client or destination; the rest is the data. Guards (the poka-yoke): at least ONE word that names a draft ("sigue con la cotización de Marisol", where nobody has that draft, would otherwise hand "Marisol" to every draft as data);
the first word must be a resume verb; no draft may fail to contain every named word; data that asks for something else (itinerario, voucher, pasaporte, documento, comprobante, abono, recordatorio, "mándame"...) goes to the router, with or without a separator. "pago" is deliberately NOT such a word: a sale's payment deadline ("pago límite el 30 de noviembre") is data, and "pagó" normalizes to the same word.
**Measured** (real router, $0.05): "sigue lo de Ana regresan el 5 de enero", "sigue con Ana salen el 20 de diciembre 40 mil en total" and "retoma la de Ana es con Mayoreo Sol" put the data into the original draft (no second draft); "sigue con el itinerario de Ana" and "sigue lo de Ana mándame el voucher" went to the router, as before. Tested: 77 tests in the file, 9 mutations of the new code caught.
**Changed on the way:** "para" is filler, so "sigue con la cotización de Julián para Cancún quedamos el lunes" is a resume with the data "quedamos el lunes" (before, a long sentence went to the router). **Still open:** a reference with no resume verb and no separator ("lo de Ana regresan el 5 de enero") is deliberately left to the router: too loose to act on without a model.

### Built: converting a quote into a sale (2026-09-30, CNV-01 to CNV-03, `nodes/convert_operation.py`, `register_flow.start_conversion`)
**What it does.** "Julián aceptó" finds the person's open quote by the word they gave (client or destination; EVERY word must match, so "Marisol Ortega" does not pick Marisol Ruiz's quote: the real-model run found that), reads whatever the message adds on top of the quote (price as a total, commission, payment deadline, supplier, currency), and asks for what the sale still lacks and nothing else (CNV-02). The summary says "Esto entendí: convertir la cotización (folio N) en venta", shows the quoted price when the sale's price differs, and the tap converts.
**One row, changed in place** (CNV-01): a single `UPDATE` turns the quote's row into a sale. The folio, documents, passengers, client, `quoted_price` and `quote_date` stay; `sale_price`, `sale_date` (the booking date that drives the reports), commission, currency, supplier and payment deadline are written (CNV-03: both dates are kept). Two `history` rows say what changed and who.
**Concurrency.** Between the summary and the tap the quote can change or be converted by someone else. The proposal carries the version the summary was built on; the write locks the row (`FOR UPDATE`, [PostgreSQL explicit locking](https://www.postgresql.org/docs/current/explicit-locking.html)) and refuses if the version moved (Fowler's [Optimistic Offline Lock](https://martinfowler.com/eaaCatalog/optimisticOfflineLock.html): a business transaction spans several system transactions, so a version stamp is compared on write). The refusal is said in the person's words and nothing is written; a second tap says it was already a sale.
**Currency is always asked** unless the message states it: the quote's `currency` column defaults to MXN, so a stored "MXN" cannot be told from one the person said (decided by Edgar: "se pregunta"). It is asked alone, with options, like in a registration.
**Who.** The quote's owner or the franchise owner. Someone else's quote is reported apart, never silently skipped, and the permission is checked again at the moment of the choice (a picked one) and at the write.
**Corrections** during a conversion stay a conversion and never change whose trip it is (`TRIP_FIELDS`); a conversion draft is brought back by name like any other; a turn that runs again neither reads the model twice nor makes a second draft.
**Measured.** 39 tests against Postgres (finder, loader, writer, concurrency with two real connections, the whole flow through the register subgraph); 23 mutations of the conversion code, all caught (including "no lock and no version guard"). Real models, 5 scenarios (`conversations_real.py`, prefix `convert_`, $0.07): 5/5 after the fix to the finder; the first run had 4/5 and the failure was that "Marisol Ortega aceptó" offered to convert Marisol Ruiz's quote (nothing was written; the summary would have shown the wrong client).
**Not built:** converting from a document (a PDF or screenshot of the sale), the owner alert of a conversion (TRA, needs Meta templates outside the 24 hours), and the conversion rate report (it needs the reports subgraph).

### Built: the query subgraph (2026-09-30, requests 4 and 12; `query_flow.py`, `nodes/query_tools.py`, `plan_query.py`, `compose_answer.py`, `verify_figures.py`, `answer_general.py`)
**Design it follows** (document 07, document 20 sections 3 and 4, document 21 slice 3). A question about the data: `plan_query` (Sonnet, one typed call that PICKS a tool and fills its parameters) -> the tool runs in code -> `compose_answer` writes the reply -> `verify_figures` checks every amount, count and date against the results. A general question: `answer_general` (no tools, no franchise data).
**Deviations from document 07, each reversible and each with its reason.**
(1) *One tool call, not a bounded loop.* Document 18 and slice 3 of document 21 say to start with a single tool-calling call and add the loop only if an evaluation shows a question that needs two; LangGraph's own guidance for bounded agents (recursion limit, a no-progress guard) applies to a loop we do not have. So `iteration_control` and `cut_off` are not built and CST-07 (the 5-round cap) has nothing to cap. The model emits a typed plan that the code checks (`check_plan`), which also stops it from choosing anything but one of the fixed tools.
(2) *`read_document` is not built*: the text of documents is not stored yet (transcription is not wired), so a question that needs it is answered honestly as unsupported.
(3) *`verify_figures` does not stop at "regenerate once"*: after the one regeneration the reply is RENDERED BY CODE from the results (determinism first). A question is never left unanswered because a model misbehaved and a figure is never sent unchecked. Every figure of a code rendering is a figure of the results by construction (tested for each tool).
**The two walls for the franchise** (document 07 decision 3, document 19 adjustment 4). Every statement filters `tenant_id`, AND runs in a READ ONLY transaction as a `NOLOGIN` role (`staff_bot_reader`: SELECT on the nine tables the tools read, only `id, tenant_id, nombre` of `vendedores`, nothing on drafts, outbox, proposals or documents' text) under row-level security that compares `tenant_id` with `app.tenant_id`, set per transaction with `set_config(..., true)`. The practice: [PostgreSQL row security](https://www.postgresql.org/docs/current/ddl-rowsecurity.html) and the multi-tenant guides ("SET LOCAL, never plain SET, behind a pool"; a separate role because the table owner bypasses RLS; fail closed when the variable is unset). The `active_payments` view is `security_invoker` (a view runs with its owner's rights otherwise and would leak every franchise's payments). Row security is ENABLED, not FORCED, so the application's owner role and every existing query are unchanged. If the database refuses to create the role the migration does not stop the bot: the tools fall back to the read-only transaction plus the code filter and log it once.
**Permissions in code** (CST-05): everyone sees every sale of the franchise; a commission is shown only to whoever registered the operation and to the franchise owner, otherwise the field says it is hidden and the model never receives the amount. Aggregated commissions are the person's own unless they are the owner. Money is never added across currencies (totals come grouped by currency) and balances come from `active_payments`.
**What the tools compute, and why.** Counts, totals, balances and the conversion rate are computed by the tools, because `verify_figures` will only let the answer say a figure that is in the results: a sum the model made itself is refused. The practice behind the check is the claim-bound-numbers line of work (Proof-Carrying Numbers, [arXiv 2509.06902](https://arxiv.org/abs/2509.06902): verification belongs to the renderer, a number that cannot be matched is unverified, fail-closed). Its known limit stays on record (documents 07 and 24): it stops the model INVENTING a figure, not a source that carries a false one, and a number that happens to equal another number of the results passes.
**Found while measuring, and fixed.** With the real router and model (12 scenarios, $0.14): "qué pagos tengo pendientes" defaulted to the next 14 days and answered "no hay" while a sale was owed, so the default is now everything still owed, overdue first, a period only narrows it; a question about one client's commission went to the aggregate (which is yours only) instead of that client's sale, so the planner's instruction now says so; dates were written as `2026-12-20`, now `20 dic 2026`. 10 of 12 passed the first time; the rerun after the fixes could NOT be made because the Anthropic balance ran out, so the fixes are covered by tests with a fake model and NOT yet re-measured with the real one.
**Measured without the model.** 77 tests (tools against Postgres including two franchises, the reader role, the fallback without the role, row security alone; the figure checks; the nodes; whole conversations through the parent graph); 28 mutations of the permission, franchise, figure-check and flow code, all caught (one survivor, the code-level filter alone, needed a test of the fallback without the role). Full suite 1513 passed.
**Not built:** `read_document`; the bounded loop; questions that need two tools; a "see more" of a list (it says how many there are and asks to narrow by client, destination or dates).

### First real use of the query subgraph (2026-09-30): two wording defects, fixed
Read from the production chat (the owner asking "Cuanto llevo de comisión este mes" and "Que pagos tengo pendientes"). **Commission:** the tool gave the owner the franchise's total under the name "commissions", so the model answered "no tengo un total separado solo para ti" although the owner had one. The tool now returns `yours` (the asker's own, for everyone) and, for the owner only, `franchise` and a per-salesperson list marked `you`; the answer leads with "yours" and mentions the franchise as extra. **Payments:** with no period the model said "no tengo registrado un periodo específico"; the instruction now says to mention a period only when it has dates. Both measured with the real model (one scenario each, $0.03 in total) and covered by tests, including a mutation of the own-sales filter. The conversion flow of the same chat (quote -> currency question -> combined question -> summary -> tap) worked as designed.
**Follow-up (Edgar, 2026-09-30): the franchise total is not said unasked.** The owner asking "cuánto llevo" also got the franchise total, redundant when it equals their own. The planner now fills `whose` (mine / franchise) for commissions, and the tool returns `franchise` (and the per-salesperson list) to the owner only when they asked about the franchise or it differs from their own; a salesperson never gets it, even by asking (tested). Measured with the real model: "cuánto llevo" answers with their own only, "cuánta comisión lleva toda la franquicia" answers with the franchise ($0.03).

