# 51 — Architecture and product audit (2026-10-21)

**Asked by Edgar** (2026-10-21): audit the CRM against elite travel CRMs, look for desynchronisation and failure points between the layers, and propose fixes. «Lo que no aplique, solo ignóralo.»

**Method.** Read the code (`staff_bot_v2/`, `frontend/src/`), the design documents it cites (17, 25, 26, 27, 33, 42, 43, 50), and ran read-only checks on the PRODUCTION database (30 and 14 day windows; counts and timings, no message text). Comparators were searched on the web and the pages opened where a claim depends on them. Every finding says whether it was **verified in code**, **measured in production**, or is an **opinion**.

**Left out as not applicable** (not product features today): email intake, multi-channel lead capture and ad attribution, YCloud (the channel is Twilio, document 22), corporate-travel booking (TravelPerk) and DMC operations (Lemax) — a different category from a retail agency's quoting CRM; the nearest comparators are Tern, Travefy and TravelJoy. Provider APIs and scrapers are in the backlog (CRM pivot, 2026-09-22).

**Honest scale.** Production is one franchise with two people testing (about 270 messages in 30 days). Nothing below is a base rate across franchises; the measured zeros mean «nothing went wrong yet at this volume».

---

## 1. Product gaps against elite practice

| # | Pillar | What we have (evidence) | Elite practice | Gap | Impact | Effort |
|---|---|---|---|---|---|---|
| P1 | Commissions | Commission typed per operation; panel sums it by month and supplier (`panel_api.commissions`); open-quote estimate from the franchise's average rate. The page says so itself: it «no registra si la comisión ya se cobró del mayorista» (`comisiones/page.tsx`). | Expected vs received vs outstanding per booking, with supplier statements matched to bookings and unclaimed commission tracked ([Tern](https://help.tern.travel/en/articles/9415229-tern-agency-commission-reconciliation), [Travefy](https://travefy.com/blog-post/travel-agent-commission); vendor documentation, not independently verified) | **Commission receivable is not tracked**: the agency cannot see what a wholesaler still owes it | High (cash flow) | Medium |
| P2 | Quotes | Each quote is a row with a quote date; options of one trip are grouped (`alternative_of`); every field change is in `history`; three follow-ups and a «¿la cierro?» (document 17). | A quote has a validity date and expires; revisions are versions | **No validity or expiry** (no column, no code mentions it): a supplier price can be sold after it stopped being valid | Medium-high | Low-medium (an optional `valid_until` read from the PDF or link, a notice before it, and closing when it passes) |
| P3 | Commissions / margins | `operations.cost` exists and the panel can read it; **nothing in the bot writes it**. No rate per supplier. | Commission rules per supplier (percent, tiers), expected commission computed, margin alerts | Commission is typed, never computed; no margin or low-commission alert | Medium | Medium |
| P4 | Pipeline states | Quote `active` / `lost` (with reason); sale `active` / `cancelled`; client stages from the sales (plus «Prospecto perdido», #624, awaiting deploy). | Intermediate states (sent to the client, negotiating) | A quote has one open state; «sent» and «negotiating» are not tracked | Low | Low-medium |
| P5 | Itinerary and documents | Typed documents (itinerary, quote, voucher, proof of payment, ID, passport) linked to the operation; ID and passport are never read by the model; signed expiring download links; `booking_number` as free text on the operation; the bot answers what a stored PDF says. `flights`, `services` and `passengers` tables exist but only `passengers` is ever written. | Structured itinerary (legs, vouchers, reservation locators) | Flights and services are tables nobody fills; the locator is one free-text field | Low-medium | Medium |
| P6 | Automation | Payment notices (7, 3, 1 days before and 1 to 3 after), a trip notice 3 days before departure, quote follow-ups, draft reminders, requested reminders; one trip is followed once (19 Oct) and closed as one (21 Oct, #625). | Same, plus post-trip follow-up | Covered. Missing only a post-trip touch (review, rebooking) | Low | Low |
| P7 | Analytics | Conversion (of what is closed), loss reasons, monthly series, commission by month and supplier, top destinations, client stages. | LTV, conversion by source, balance of commissions receivable | No LTV; no conversion by destination or seller; the receivable balance depends on P1 | Medium | Low once P1 exists |

**Order I would take them in:** P2 (cheap, prevents a real mistake), then P1 (the largest value), then P3 on top of P1's data. P4, P5 and the post-trip touch wait for a franchise to ask.

---

## 2. Reliability: what holds, and the risks

### 2.1 Verified as sound (code, and production where marked)

- **Webhook.** The signature is checked before anything is read (403 otherwise), the sender comes from the phone number, the message is stored and Twilio is answered in milliseconds, files are downloaded later by the worker, and delivery is idempotent by `MessageSid` (`webhook.py`, `inbound.receive_message`).
- **Inbound retries and dead letters.** A claim is a lease (`LEASE_SECONDS`, derived from the longest possible turn); a dead worker's message is requeued, counts an attempt, and at `MAX_ATTEMPTS` goes to the dead-letter queue (`failed_at`) with an alert (`alerts.notify("dead_letter")`). **Production: 0 messages in the dead-letter queue, 0 claimed and unfinished for more than 20 minutes.**
- **Outbound.** Messages are rows in `outbox` with an idempotency key, sent in order per conversation by a separate process, with backoff and a `failed` state (`outbound.mark_send_failed`). **Production: 339 messages in 30 days, all `sent`, none ever retried.**
- **Atomic confirmation.** A proposal is locked (`FOR UPDATE`), executed and marked executed in one transaction; a second tap gets the already-done answer (`confirm.py`); each operation carries a `version` that the chat, the panel and the group closing check before writing.
- **No orphan data from a half-done update.** A commission is a column of the operation, not a separate record, so a failed message cannot leave a commission without its quote; the reply goes through the outbox after the state is committed; a turn that runs again finds the proposal already executed. **Production checks, all zero:** sales with payments above their price, operations without a client, documents without a file or link, pending proposals past their expiry, notices stuck in `claimed`, quotes still open with a past departure.
- **Tenant isolation.** Documented in 42; the gap it names (the application's role bypasses row-level security, so writes and the panel rely on the filter in the code) is still open: **9 of the 27 tables with a `tenant_id` have row security** (production).
- **No external queue by decision** (25, 26, 27): Postgres with advisory locks. At 20 franchises (about 400 messages a day) one worker is enough; the per-person lock (#521) is merged and the second replica is a Railway setting with a documented trigger.

### 2.2 Risks found

| ID | Risk | Evidence | Severity | Proposed fix |
|---|---|---|---|---|
| R-01 | **No delivery receipts.** `outbox.sent` means Twilio accepted the message, not that it was delivered. A message can be accepted and then fail (Twilio documents `undelivered` and `failed` as later states, and code 63016 for a closed 24-hour window). Notices go out of the window as templates, so a template problem would look like success. | Verified in code: no `StatusCallback` and no status route; `mark_sent` stores the sid only. Production: 0 failures seen, but they would not be visible. Practice: [Twilio, troubleshooting undelivered WhatsApp messages](https://support.twilio.com/hc/en-us/articles/360009017934-Troubleshooting-Undelivered-Twilio-for-WhatsApp-Messages) and its [status definitions](https://support.twilio.com/hc/en-us/articles/223134347-What-do-the-SMS-statuses-mean-) (the SMS article: check that WhatsApp behaves the same). | Medium | Patch A |
| R-02 | **A permanent outbound failure is silent, and the retry window is about six seconds.** `MAX_ATTEMPTS = 3` with 2 s and 4 s of backoff: a Twilio blip longer than that turns a reply, or a notice, into `failed` for good, with no alert (the alert kinds are inbound dead letters, unexpected failures, budget, provider cap, voice and web errors). The notice stays marked `sent` (`notify.py` marks it when it is queued in the outbox, not when it is delivered). | Verified in code (`outbound.py`: `MAX_ATTEMPTS`, `BACKOFF_CAP_SECONDS`, `mark_send_failed`; `alerts.py`: the kinds). Production: never triggered. | Medium | Patch B |
| R-03 | **The panel does not see what the bot just did until the tab regains focus** (and then only if the data is older than 30 seconds). A closing made by WhatsApp stays on screen as open. Writes from a stale screen are refused by the version check, so nothing is corrupted. | Verified in code (`useDatos.ts`: `visibilitychange`, `FRESCO_MS = 30_000`; no polling or push outside the monitor pages, which poll every 10 s). | Low at two users | Patch C |
| R-04 | **`inbox.status` is vestigial.** All 276 rows say `pending` though processed; the real state is `processed_at` and `failed_at`. Nothing reads it, but anyone querying it would count processed messages as pending. | Production count; no reader in the code (searched). | Low | Drop the column, or set it in `mark_processed`. |
| R-05 | **Latency and head-of-line blocking.** One worker serves everyone in turn. End to end to «processed»: text p50 9.3 s, p95 24.7 s, maximum 43 s; with files p50 8.2 s, p95 28.0 s, maximum 40.9 s (14 days, production). About 4 s (text) or 12 s (files) of that is the deliberate burst window. A 40 s turn delays the next person by up to 40 s. | Measured. | Low now | The documented trigger (second replica) already exists; nothing to build. Keep measuring. |
| R-06 | **Single wall for tenant isolation on writes and the panel.** | Document 42, gap 1; 9 of 27 tables. | Medium before a pilot of 3 to 5 franchises | Follow document 42: run the application as a role that does not bypass row security, table by table. |

Heavy loads, checked: files are capped (16 MB, three images per message), every model and page call has a timeout and a retry bound, the lease is derived from them, and spend is capped per franchise. A PDF is read inside the turn, which is why a file turn is the slow one; the bound is acceptable at this volume.

---

## 3. Proposed patches (sketches: none of this is applied)

Each touches the bot's sending path, so it needs Edgar's OK, its own branch and tests, and a deploy of both services.

**Patch A — delivery receipts (R-01).** Schema: `ALTER TABLE outbox ADD COLUMN delivery_status TEXT, ADD COLUMN error_code INTEGER` (nullable, no backfill). Sending: pass `status_callback=f"{BASE_URL}/webhook/whatsapp/status"` to every `messages.create`. Route (signature-checked like the message route):

```python
@app.post("/webhook/whatsapp/status")
def message_status():
    check_signature()                                  # the same validator as /webhook/whatsapp
    sid, status = request.form["MessageSid"], request.form["MessageStatus"]
    code = request.form.get("ErrorCode")
    outbound.record_delivery(conn, sid, status, int(code) if code else None)   # UPDATE outbox ... WHERE provider_sid = %s
    if status in ("undelivered", "failed"):
        alerts.notify("undelivered", conn, tenant_of(sid), scope=str(code or ""))
    return ("", 204)
```

Add the alert kind `undelivered` (quiet period 30 minutes like the others) and, for notices only, re-open the notification (`status = 'pending'`) when the code says the template was refused. A message still `sent` after, say, 10 minutes with no final status is itself worth an alert.

**Patch B — outbound failures are heard, and retried for longer (R-02).**

```python
# outbound.py
MAX_ATTEMPTS = 6
BACKOFF_CAP_SECONDS = 600            # 2, 4, 8 ... capped at ten minutes: a half-hour window, not six seconds

def mark_send_failed(conn, message_id, error, ...):
    ...                                                  # unchanged UPDATE, now RETURNING status, tenant_id
    if status == "failed":
        alerts.notify("outbound_failed", conn, tenant_id, scope=error[:80])
```

and a `notify.py` rule: a notice whose outbox row ended `failed` goes back to `pending` once, instead of staying `sent`. New alert kind `outbound_failed` (quiet period 30 minutes). Test: a provider that raises three times and then works delivers the message; one that never works ends `failed` and raises the alert once.

**Patch C — fresher panel without a push channel (R-03).** In `useDatos`, while the tab is visible, re-request every 60 seconds when the last load is older than that, and keep the visibility rule. Cost: one cheap read per minute per open panel; no new infrastructure. Server-Sent Events would be the next step and are not worth it at this size.

**Patch D — `valid_until` (P2).** `operations.valid_until DATE NULL`; the reader (PDF and link) fills it when the document says it; the follow-up generator adds a notice the day before it and the closing path offers «vencida» as a closure reason on the day after. Not a sketch of code: it needs the reader's prompt measured with the real model first.

---

## 4. What I would do first

1. **R-02 + R-01 (Patches B and A)**, in that order: the first is small and makes failures audible; the second makes them visible. Both are worth having before a second franchise sends its first reminder.
2. **P2** (`valid_until`), then **P1** (commission received).
3. **R-06** before the pilot of 3 to 5 franchises.
4. Leave R-03, R-04 and R-05 until they hurt.

**Not measured or not done.** No load test (the figures are from real use at two users); the elite comparisons rest on vendor documentation; the full test suite was not run for this audit (it changes no code). The two product gaps most likely to be wrong are P3 (maybe a franchise does not want commission rules) and P4 (maybe it never needs intermediate states): ask a franchise owner other than Gisela and Edgar before building either.
