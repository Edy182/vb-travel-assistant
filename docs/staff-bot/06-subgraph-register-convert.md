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
