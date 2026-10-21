# Outbox and sending (2026-09-28)

Document 21, slice 0, task 5. Counterpart to intake (document 25), in the opposite direction. Code in
`staff_bot_v2/outbound.py`. Decisions marked as proposed were resolved by Claude on Edgar's delegation; they
can be reverted.

## What it does, in one sentence
A message built by the graph (or by "notify", document 17) is stored in `outbox` instead of being sent
directly; a separate process claims it and sends it through Twilio, with retries and without sending it twice or out of
order.

## Why an outbox and not sending directly
Document 16: "sending is done by a separate process, so a graph retry never sends a message twice
by accident nor loses one." If the node that builds the reply and the one that sends it were the same step, a
graph retry (from a crash, for example) would send the message again. Separating them, with a unique key per
entry (`idx_outbox_idempotency_key`), makes writing the message repeatable with no effect (constitution, principle 4).

## The mechanism, with its sources
1. **No trailing window, unlike intake.** `pending_bursts` (document 25) waits on purpose
   for messages to pile up; here there's no reason to wait -- a pending message is sent as soon as it's
   claimed.
2. **Atomic claiming with `FOR UPDATE SKIP LOCKED`**, same pattern as `inbound.py::claim_batch`: two processes
   can't claim the same message. ALL of a destination's pending messages are claimed at once, not
   one by one -- that's what makes ordering per conversation possible (point 4).
3. **Instant notification with a polling backup**, like intake: PostgreSQL's `NOTIFY`/`LISTEN` wakes
   the process immediately, but the official docs say it isn't reliable (it's lost if nobody is listening at
   the exact instant); `listen_and_send` recomputes every round how long until the next ready message
   and uses that as the wait cap -- the real backup.
4. **Ordering per conversation** (document 16). Within a claimed batch, messages are sent one at a time in
   `sort_order` order. If one fails, the ones after it in THAT batch aren't sent -- they go back to `'pending'`
   right away (`_return_to_pending`) instead of staying stuck in `'sending'` forever. That way "confirmed"
   never arrives before the summary it's supposed to confirm, and no message gets lost along the way.
5. **Backoff on retries.** `available_at` (a new column, not in the original document 19 -- same
   pattern as `pending_bursts`): a message that fails goes back to `'pending'` but with this column in the future
   (2s, 4s), so it isn't retried in the same instant. On reaching `MAX_ATTEMPTS` (3, same criterion as the
   rest of the design) it stays `'failed'` for good -- it doesn't disappear, it's a dead-letter queue for manual review
   (document 05, error strategy).
6. **The provider stays isolated in a single class**, `TwilioSendProvider`, which fulfills the `SendProvider` contract
   (one method, `send(message) -> sid`). The rest of the file doesn't know which provider is behind it -- document 16:
   "the provider... stays isolated in `send`, so the migration touches a single node" (to Meta Cloud API direct,
   once document 22's rule is met).

## What the Twilio adapter DOES and DOESN'T send
`TwilioSendProvider` only implements `'text'` and `'attachment'` -- the exact pattern `app.py::send_whatsapp_message` already uses
in production (`client.messages.create(body=, from_=, to=, media_url=[...])`), verified there, not invented here.
`'buttons'`, `'list'` and `'template'` use Twilio's Content API, which **wasn't verified yet** at the time -- document
21, task 9, left it explicitly pending ("verify Twilio's docs for button and list limits... before starting slice 1");
verified afterward in document 28, but the sending shape still isn't implemented. No subgraph that produces those types exists yet (slice 1
onward), so an explicit `NotImplementedError` is left with the reason, instead of guessing that
API's shape and discovering in production that it was wrong.

## Dead-letter queue
Same as intake: `mark_send_failed` adds one attempt per message and, on reaching `MAX_ATTEMPTS`, marks
`'failed'` for manual review. It doesn't retry on its own nor disappear.

## What the Postgres test left as a lesson
1. **A test's first version assumed the global outbox was empty** between tests in the same file,
   but `destinations_with_pending` is global on purpose (any salesperson with something ready) and another earlier test
   in the same file leaves a message unclaimed (a test for idempotency only). Fixed by checking that
   its OWN pair doesn't appear, not that the whole list is empty -- the same kind of lesson `inbound.py` already left
   about module-scoped tests sharing a database.
2. The `listen_and_send` tests (instant notification and reconnection after `pg_terminate_backend`) are
   a copy, practically line by line, of `inbound.py::listen_and_claim`'s -- it's the same mechanism,
   with the data's direction reversed.

## Where it comes from
Official: PostgreSQL's `NOTIFY`/`LISTEN` docs (already cited in document 25), the code of
`app.py::send_whatsapp_message` from this same repo (Twilio pattern already proven in production). Third parties: none
new, it reuses document 25's sources for the claiming and notification mechanism. My own judgment: `available_at`
with a 2s/4s backoff, `MAX_ATTEMPTS=3` (same value as the rest of the design), leaving `'buttons'`/`'list'`/`'template'`
unimplemented instead of guessing their shape.

**Pending, with an owner already assigned:** the real shape of `'buttons'`, `'list'` and `'template'` on Twilio --
document 21, task 9 (limits verified in document 28; the sending shape itself is slice 1 work).

## Addendum 2026-10-21 (audit, risk R-01): what Twilio says after it accepts a message

**The gap.** `outbox.sent` meant Twilio ACCEPTED the message, not that it arrived: Twilio's own statuses go on after the API call (queued, sent, delivered, read, and `undelivered` or `failed` with an error code; code 63016 is the 24-hour window being closed: [Twilio, troubleshooting undelivered WhatsApp messages](https://support.twilio.com/hc/en-us/articles/360009017934-Troubleshooting-Undelivered-Twilio-for-WhatsApp-Messages), [status definitions](https://support.twilio.com/hc/en-us/articles/223134347-What-do-the-SMS-statuses-mean-); the second page is about SMS, so the WhatsApp behaviour was not assumed from it). A template Meta refused would have looked like a success. Production showed 339 messages in 30 days, all `sent` and none retried, which proves nothing about delivery.

**What it does.** Every send passes `status_callback` (the web service's `/webhook/whatsapp/status`, built from `PUBLIC_BASE_URL`; per message, so nothing is configured in Twilio's console). The route is signed like the message route (403 otherwise), writes `outbox.delivery_status`, `delivery_error` and `delivery_at` (three nullable columns, added by the idempotent migration), never lets an older report replace a more advanced one (reports can arrive out of order; the ranking is queued < sent < delivered < read < undelivered/failed), ignores a message it does not know, and, the first time a message is reported `undelivered` or `failed`, raises the alert `undelivered` («código 63016»…), one per half hour per reason. It answers 204 always for a signed request.

**Deploy order.** The web service first (it holds the route), then the worker (it starts asking for reports); the other way round Twilio would call an address that does not exist yet (harmless: it logs a warning on its side).

**Declared.** A message still `sent` after a while with no final report is not alerted (a «stuck in sent» rule would need a clock and a threshold nobody measured). A notice whose message came back undelivered is not reopened (there is no link between a notice and its outbox row). **Measured.** Free: provider (every send kind carries the address; none without it), outbox (the reports, the order, the alert once, unknown ones), webhook (signed and refused, the alert, 204); 267 passed in the related suites. **Not run against Twilio:** the first real message after the deploy is the test: `SELECT delivery_status, count(*) FROM outbox GROUP BY 1` should show `delivered` within seconds.
