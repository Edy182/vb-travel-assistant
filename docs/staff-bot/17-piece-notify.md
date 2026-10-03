# Shared piece: notify (draft, 2026-09-26)

Diagram and tables: artifact "Notify piece". The decisions marked as a proposal were resolved by Claude on
Edgar's delegation; they can be reverted. It's the clock: notices about payments, trips and followups, requested reminders
(document 11) and unanswered drafts (document 15). No model.

## Structure
A separate process, every 5 minutes: `select_due` → `check_still_valid` → `night_window` →
`merge_notices` → `decide_recipients` → `build_notice` → `write_outbox` → `mark_sent`. If the
notice limit is reached, `ask_to_close` instead of another notice. The notice types and their buttons are in the artifact.

## Decisions (proposal)
1. **`notify` isn't a graph step.** It needs no model or pauses, and running it on the salesperson's thread
   would force serializing a notice and a message from them on the same thread. The official documentation (document
   05, sections 4 and 7) says the enqueue strategies for this belong to the LangSmith service, not to the
   library; with the library alone we would have to build it. It's our own judgment; it corrects what
   sections 10 and 12 of document 05 said.
2. **Replies to a notice arrive as buttons carrying the notice's id** and `understand` sends them straight to their
   destination (document 13, shortcuts), without depending on the thread. So that free text like "they already paid" gets understood,
   `read_context` reads the bot's last lines from the outbox.
3. **A clock every 5 minutes that claims with `FOR UPDATE SKIP LOCKED`.** It's the queue with atomic claiming that
   already exists; the pattern comes from third-party guides. Reminders can be requested at any time, and the
   automatic ones go out at 9 am (request 14, rule 7), hence a single frequent clock.
4. **Idempotency:** unique key per notice and date, so a restart or two consecutive ticks don't duplicate.
5. **After an outage, only today's stage is sent** for periodic notices (7, 3, 1 days), not the missed ones;
   reminders requested by a person do go out late, with a delay notice (document 11). Our own judgment,
   backed by third-party guides on schedulers.
6. **Always a Meta template, without distinguishing the 24-hour window.** A single code path. Official Meta
   source: inside an open window, text messages and utility templates are free; a
   template outside the window is charged. So always sending a template costs no more inside the window and
   avoids two paths. **My own judgment.**
7. **One template per notice type** (six, in the artifact's table), each with its buttons. Official Meta
   source: a template is reviewed within up to 24 hours, assigned to a category (utility, marketing or
   authentication) and can be paused if it gets poor quality or low readership. The category changes the price; they have to be
   written as utility (informational) and checked that Meta doesn't reclassify them as marketing, especially quote
   followup.
8. **Merge notices into one message** (rule 6) with a single summary template. I didn't verify Meta's rules
   on line breaks and length inside a template variable; the official page I read doesn't cover them. If they aren't
   allowed, the summary goes on one line with separators.
9. **Escalate to the franchise owner** only when the payment is overdue without being recorded (rule 3); the
   owner isn't copied on the other notices.

## Cost
Rates from Meta's official calculator for Mexico in pesos, which Edgar copied on 2026-09-26 (rate in force since
2026-07-01, lowest volume tier): **utility template, MX$0.1565; marketing template,
MX$0.5614.** Edgar gave them in that order and I assume the first is utility. They're only charged outside the
24-hour window; inside, according to the official page, text messages and utility templates are free.

Order of magnitude: a thousand utility templates outside the window cost about MX$157; the WhatsApp budget in
`memory/project_v1_costs.md` (about 20 USD a month with 20 franchises) covers about 2,500 a month in total. If Meta
reclassified a template as marketing, it would cost 3.6 times more (MX$561 per thousand). I don't know how many notices per month
there will be; it has to be measured with the first franchises before setting the price.

The 0.0080 USD figure the blogs gave matches the utility one (about MX$0.157 at the implied exchange rate);
the blogs' marketing figure (0.0436 USD) doesn't match the official one, so the blogs were out of date. The claim
that "from 2026-10-01 inside the window stops being free", which several blogs make, remains
unconfirmed in the official source; the calculator that was read doesn't indicate it.

## Where each decision comes from
Official: free inside the window, review, categories and pausing of templates (Meta). Third parties: claiming with
`SKIP LOCKED` and schedulers. Our own judgment: taking `notify` out of the graph, always a template, only today's stage
after an outage, and the escalation rules.

**Not verified:** the October 1 change; line-break rules in template variables; that Meta doesn't reclassify followup notices as marketing; how many notices per month there will be.

## Built 2026-10-02 (slice 6, part B, first piece: the requested reminders; `staff_bot_v2/notify.py`)

The clock is a thread of the worker (`clock_forever`, every `NOTIFY_EVERY_SECONDS`, 60 by default) that takes the due `requested_reminder` rows and writes each to the outbox as the template `recordatorio_v1`
(`{{1}}` the text, `{{2}}` the sale, `{{3}}` the notice's id, which the buttons `notice:<id>:done|postpone` carry). Everything above holds, with these declared departures:

- **One transaction per tick instead of a claim and a rescuer** (document 11, decision 3): the due rows are locked with `FOR UPDATE SKIP LOCKED`, written to the outbox and marked `sent`, and committed together
  (the transactional outbox: `enqueue_message(..., commit=False)`). A crash before the commit leaves them pending; after it the sender retries. No row can be left "claimed", so no rescuer.
- **Idempotency by the notice and its moment** (`notice:<id>:<when>`): a postponed reminder has a new moment and is sent again.
- **The night window** is a pure function, `may_send` (REC-07, AVI-09): nothing between 22:00 and 07:00; what waited goes at 8:00; a moment the person SET between 7:00 and 8:00 goes on time.
- **A late reminder says so** (decision 5): more than 30 minutes past its moment, its text carries "(era para el ...)"; it is never dropped.
- **The send is switched on by configuration**: the worker only starts the clock, and the provider only knows a template, when `TWILIO_TEMPLATE_SIDS` has it (the Content sids of the templates Meta APPROVED, document 29).
  Until then the reminders stay `pending` and go, marked late, when it is set. **Not verified:** a real send of a template (the six were pending at Meta when this was built).
- **Not built yet:** the automatic notices (payments 7/3/1 days, overdue, trips, quote follow-up, drafts with no reply), the owner's copy of an overdue payment, the limit of notices and merging several into one (AVI-06 is deferred, document 29).
