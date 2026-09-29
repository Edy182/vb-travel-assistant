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
