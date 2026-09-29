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
