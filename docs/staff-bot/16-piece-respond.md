# Shared piece: respond (draft, 2026-09-26)

Diagram and tables: artifact "Respond piece". The decisions marked as a proposal were resolved by Claude on
Edgar's delegation; they can be reverted. It's the graph's exit. No model.

## Structure
`build_message` → `apply_limits` → `resume_queue` → `save_context` → `write_outbox`. Afterwards, **outside
the graph**, `send` (with retries and a failed-message queue) and `log_trace`. An empty result goes to `fail_safe`.

## Decisions (proposal)
1. **Messages are written to an outbox and a separate process sends them** (the *outbox* pattern), instead
   of sending them from the node. Reason: on resuming or retrying, a node re-runs, and neither Twilio
   nor Meta offers an idempotency key for sending. Third-party sources (AWS Prescriptive Guidance,
   microservices.io and others) describe the pattern; claiming with `FOR UPDATE SKIP LOCKED` comes from the same
   guides, and matches the queue with atomic claiming that already exists (document 05).
2. **At-least-once delivery, and a rare duplicate is accepted.** The same guides say the pattern never
   loses a message but can repeat it if the process dies right between sending and marking sent. For a chat
   repeating a message is much cheaper than losing a confirmation, and writes are already idempotent.
   My own judgment.
3. **Writing to the outbox is idempotent** with a unique key per entry and order, so repeating the node doesn't
   duplicate rows.
4. **The provider is isolated in `send`.** Twilio today, Meta direct later: the migration touches one node.
5. **Channel limits.** Official Meta source: the body of a text message goes up to 4096 characters, that of
   one with buttons up to 1024, and Twilio limits attachments to 16 MB. The Twilio documentation I could read doesn't
   state the maximum text length; I didn't take it as known. Own rule: short messages, split by paragraphs, with
   a maximum of three messages per turn.
6. **One attachment per message, in messages separate from the text.** Our own judgment and consistent with document 09's limit of one
   file per message.
7. **Order:** sending is sequential per conversation, waiting for the provider to accept each message. Meta doesn't
   guarantee arrival order in what I could read; it's noted as a risk and not promised.
8. **The request queue is resumed by asking**, with "Yes, go on" and "Not anymore" buttons, not by running it on its own.
   My own judgment, because of the one-question-per-turn rule and because an action nobody asked for must not run.
9. **No model:** texts come from templates per result type, with amounts and dates formatted by the
   code; the text from query and general questions arrives already verified (document 07).
10. **The clock's notices use the same outbox and the same sending**, to have a single point for retries,
    failures and traces.

## Effect on the webhook
Since the graph doesn't send directly, the webhook can answer quickly and the sending happens afterward. That helps with
point 13.2 of document 05 (Twilio time limits, still unverified at the time; see documents 25 and 28), although the 12 s wait for
bursts remained to be reviewed (later replaced, document 25).

## Where each decision comes from
Official: Meta's message limits and Twilio's attachment limits. Third parties: outbox and claiming with `SKIP LOCKED`.
Our own judgment: at-least-once delivery, three messages maximum per turn, resuming the queue with buttons.

**Not verified:** the maximum text length on Twilio, the arrival-order guarantee, and the maximum of three
messages per turn with real use.

## Built (2026-09-28, `staff_bot_v2/respond.py` and `staff_bot_v2/wording.py`)
- **`wording.py` holds everything the bot says for a result**, in Mexican Spanish and apart from the logic, so Edgar and
  Gisela can review the wording in one file. It is a first draft. Each result type documents the data it must carry
  (its contract). A result type with no template yet raises `NotImplementedError` on purpose: each one is added with
  the subgraph that produces it. Built so far: `document_saved`, `document_pending`, `document_delivered` (attachment,
  download link, web link), `documents_listed` (new, for DOC-11), `not_found`, `no_permission`, `not_available`,
  `not_done`. Amounts and dates are formatted by code, never by a model.
- **Spanish grammar is code, not luck:** "el itinerario" but "la cotización" and "la identificación" (the article agrees
  with the noun); "ese"/"esa"; singular and plural labels. My first version said "el cotización".
- **`respond` is one graph node** that chains the document's steps as pure functions (`build_message`, `apply_limits`,
  `resume_queue`, `write_outbox`; `save_context` needs nothing because the bot's last lines are read from the outbox).
  DEVIATION, declared: the diagram draws five nodes, but none pauses or needs its own checkpoint, and each extra node is
  one more checkpoint write per turn. Reversible.
- **What it says:** the messages a piece already built (a question from `ask_for_data`) come first, then the ones the
  result turns into. An empty turn is never left in silence: it says "algo falló" and records the error in
  `control.errors`.
- **Limits:** adjacent short texts are merged; more than 3 messages in a turn is a bug in whoever built them and
  raises instead of dropping. **A text over 4096 characters can't even be built** (`TextMessage` refuses it), so it is
  split where it is created (`wording.text_messages`, at paragraphs, then lines, then a space). My first version
  split inside `respond`, where it could never run.
- **The queue:** if the message held a second request still waiting, the last thing said is "¿Sigo con eso?" with
  "Sí, sigue" / "Ya no" (ids `q:<turn>:go|drop`). It never runs on its own; the queue stays in the state until answered.
- **Idempotent:** each message is written with the key `<sid of the turn>:<position>`, so running the node again for the
  same turn (a resume after a crash) duplicates nothing. The destination is the salesperson's own WhatsApp number,
  looked up within their franchise; none on file fails loudly and writes nothing.
- **Clears what must not live between turns** (`result`, `output`, `requests`, `operation_reference`,
  `answers_pending`, `work`): LangGraph erases nothing on its own.
- 59 tests (36 wording, 23 respond) against real Postgres and the node inside a real LangGraph graph; six mutations
  (no idempotency key, silent empty turn, result not cleared, queue question dropped, destination not scoped to the
  franchise, feminine articles forgotten) each fail tests.
- Not built: templates for the other subgraphs' results, `log_trace`, and the runner that calls this at the end of a turn.

## Status update (2026-09-29, audit against this document)
Templates now also exist for `registered` (with dates, document 20 section 5), `greeting`, `out_of_scope`, `unclear`, `general_answer` and `not_done` with the reasons of the register flow. A result type with no template still raises on purpose (`converted` and the others come with their subgraphs).
The "runner that calls this at the end of a turn" is built (`runner.py`, document 33). The three-message limit caught a real defect in review: an unread attachment, a removed optional value, the question and a waiting request made four; the file note now goes first so the texts merge.
