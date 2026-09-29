# Message count and Twilio charge (2026-09-28)

Document 21, slice 0, task 10 -- the last of the slice. Code in `staff_bot_v2/message_cost.py`.

## What it does, in one sentence
Counts inbound and outbound messages per tenant, today and this month, and multiplies them by what Twilio charges
for each one -- together with `llm_spend` (document 30), to have in one place how much it costs to run a
tenant: channel and model.

## The price, already verified, not re-researched
$0.005 USD per WhatsApp message, inbound or outbound, on top of Meta's fees -- official
Twilio source, already cited in document 22 (`twilio.com/en-us/whatsapp/pricing`). It wasn't looked up again: that document
already left it sourced.

## Why there's no new table or column
`llm_spend` (document 30) needed a table of its own (`llm_traces`) because a model call's cost
**varies** by tokens -- it has to be stored per row or it's lost. Twilio's charge is the same fixed figure per
message, so there's nothing to lose by not storing it: counting rows in `inbox` and `outbox`
on read, and multiplying, gives the same result. One less table to maintain.

## What counts and what doesn't
- `inbox`: all of it. Idempotency by `sid` (document 25) already guarantees there are no extra rows.
- `outbox`: only `status = 'sent'`, by `sent_at` (when it was really sent, not when it was put in
  the queue). A message that stayed `'pending'` or reached `'failed'` (document 27) never cost Twilio
  anything -- counting it would have inflated the number for no reason.
- The day and the month are the tenant's (`tenants.zona_horaria`), same criterion as `llm_spend`.

## Tested with real inserts, not made-up numbers
The tests use `inbound.receive_message` and `outbound.enqueue_message`/`mark_sent` for real -- the same
paths the bot would use in production -- instead of inserting rows by hand in a shape that might not match
the real one.

## Slice 0: plumbing complete
With this task, the ten tasks of document 21 for slice 0 are closed (except the ones that stay blocked on slice 1: the model double/recorder, task 7, and the real 3-provider comparison, task 8). What comes next is slice 1 (document
21): the shared pieces (`understand`, `ask_for_data`, `respond`) and the documents subgraph, on top of what
already exists here.

## Where it comes from
Official: Twilio's price, already cited in document 22 (the source isn't repeated). My own judgment: counting instead
of storing per row, and cutting by `sent_at` instead of `created_at` for outbound.
