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
- **Not built yet:** merging several notices into one (AVI-06 is deferred, document 29). Every other notice of the design is built.

## Built 2026-10-02 (slice 6, part B, second piece: the payment notices; `notify.py`, `notice_flow.py`)

Same clock, same claim, same night window, same template path; what is new is that the notices are CREATED by the clock instead of by a person.

- **`generate_payment_notices`** runs at the start of every tick. For each active sale with a due date and a balance it works out, in the franchise's own zone, whether TODAY is one of its days (`stage_of`): 7, 3 or 1 days
  before the due date (`pago_por_vencer_v1`) and 1, 2 or 3 days after it (`pago_vencido_v1`). It inserts the row for 9:00 local (AVI-07), `ON CONFLICT DO NOTHING` on the key
  `<type>:<sale>:<due date>:<stage>:<person>`. **Only today's stage** (AVI-09, decision 5): after an outage the missed days are not made up. The key carries the due date so a moved due date gets its own notices
  (a mutation found the first version of the test did not prove that: a moved date changed the stage too, so the key never collided; the test now moves the date by one day so the stage repeats).
- **Who** (AVI-03, decision 9): the sale's owner; an OVERDUE payment is also made for each franchise owner (`es_dueno`), once if the owner is the sale's owner. Coming-due notices never go to the owner.
- **Still valid when sent** (AVI-04): the send re-reads the sale; paid (balance 0 or less), cancelled, lost or with no due date since the row was made: the row is `dismissed`, nothing is sent. The amount in the message is the balance
  AT THE MOMENT OF SENDING, not when the row was made.
- **The buttons** (`notice_flow.py`, no model): "Apuntar abono" starts the payment flow for that sale and asks the amount (`payment_flow.start_log`); "Cancelar venta" starts the cancel path and asks the reason
  (`change_flow.start_cancel`), then the usual confirmation; "Entendido" closes the notice (`done`). A tap on someone else's notice, a closed one or one that is not a payment notice says "ese aviso ya no está vigente".
  Starting a payment or a cancellation does not close the notice (the person may not finish).
- **Declared departures, for Edgar to decide:**
  1. **AVI-08 says that after three days without payment the bot "asks whether to cancel".** Built: the three overdue notices all carry the "Cancelar venta" button (as the template table already says: Registrar pago, Cancelar venta, Entendido), so
     the person can cancel from any of them; there is no separate fourth message. Reason: a fourth message needs a fourth template (document 29 has six) and the button already gives the same path.
  2. The clock ticks every minute (reminders need that), not every 5 minutes as the first draft said.
  3. The route of the log-payment button changed from `payments` to `notices` (the router's evaluation set a06/a07 were updated, a07b added): the tap needs the notice row, not a model reading.
- **Not verified:** a real template send (the templates are still at Meta), and the real conversation of each button with the real model: the taps use no model, the questions they open were already measured in the payments and cancel flows.

## Built 2026-10-02 (slice 6, part B, third piece: the upcoming-trip notice; `notify.py`, `notice_flow.py`)

`generate_trip_notices` runs in every tick next to the payment generator: for each ACTIVE SALE whose departure date is exactly 3 days from the franchise's today (AVI-02; `TRIP_DAYS`, a number proposed in
document 02), it makes one row for 9:00 local (AVI-07), for the sale's owner only (AVI-03: the franchise owner is not copied, document 17 decision 9). The template is `viaje_proximo_v1` (`{{1}}` client, `{{2}}`
destination, `{{3}}` departure date, `{{4}}` the notice's id), its only button is "Entendido".

- **Same discipline as the payment notices:** only today's day (AVI-09), a key with the departure date (a moved departure gets its own notice), a quote never gets one (a quote is not a trip), and the notice is
  checked again when sent: a sale cancelled since, with no departure date, or whose departure is already past, is dismissed and nothing goes out. The date in the message is the sale's date AT SENDING.
- **Each notice type has the buttons its template carries** (`notice_flow.BUTTONS`): a tap of any other button on it is "ya no está vigente". Before this, any button worked on any payment notice (a coming-payment
  notice accepted `cancel_sale`, which its template does not have); declared change, found while adding the trip notice (whose only button is "Entendido").
- **Declared, for Edgar to decide:** the design says "3 days before" but not what a missing departure date means; a sale with none gets no notice (a sale requires one, document 02, so it should not happen).
  The check "documents complete" in the template's text is a reminder to the person, the bot does NOT check the documents (document 02 does not say it should); if you want it to say WHAT is missing, that is a
  later piece (it needs the document list per sale).
- **Not verified:** a real template send (the template is still at Meta).

## Built 2026-10-02 (slice 6, part B, fourth piece: the quote follow-up; `notify.py`, `notice_flow.py`)

`generate_followups` runs in every tick: every ACTIVE QUOTE with a quote date and an owner gets a notice `dias_seguimiento_cotizacion` days (the franchise's setting, 3 by default, `tenants`) after its quote date,
for 9:00 local, to its owner only (CNV-04, AVI-03). Template `seguimiento_cotizacion_v1` (`{{1}}` client, `{{2}}` destination, `{{3}}` days since the quote, `{{4}}` the notice's id), three buttons.

- **Taps, no model** (`notice_flow`): "Sigue interesado" writes a dated line to the history (entity `operation`, action `followup`, CNV-05), closes the notice and says when it will ask again; "Aceptó" starts converting that
  quote (`register_flow.start_conversion`: asks only what a sale lacks, then the usual confirmation, CNV-01 to CNV-03); "Se cayó" starts the cancel path for the quote, which asks the reason and, confirmed, closes the
  quote as `lost` (CNV-06, CAN-01). Each answer is a history line; none changes the quote by itself.
- **When the next one comes** (declared; the design says "at most three" and "still interested (postponed)" and nothing more): one interval after the LAST notice or after the person's last reply, whichever is later; never
  more than three in all (a notice dismissed because the quote closed still counts). The reply "still interested" does not reset the count.
- **Catch-up** (declared, AVI-09's spirit): a notice that fell due while the clock was off is made only if it is less than one interval late. Without it, the day the clock is turned on every old forgotten quote
  would get a notice at once. Consequence: a quote older than one interval at that moment is never followed up automatically (the person can still ask the bot about it).
- **Still valid when sent**: converted, lost or cancelled since: the row is dismissed and nothing goes out. CAN-06 (cancelling turns the follow-ups off) was already built.
- **"Then it asks whether to close it" (CNV-04)** was first left out (it needs a seventh template) and built right after (see below).
- **Days in the text** are the days since the quote date, not since the last answer (a quote with a second notice says 6 days, not 3).
- **Not verified:** a real template send (the template is still at Meta).

## Built 2026-10-02 (slice 6, part B, fifth piece: the question "do I close it?" after the third follow-up; `notify.py`, `notice_flow.py`)

CNV-04: "at most three notices; then it asks whether to close it". After the third follow-up of a quote, one interval later, a FOURTH message goes out: the same notice type (`quote_followup`) with stage 4 and its own template,
`cierre_cotizacion_v1` ("la cotización de X a Y lleva N días sin respuesta y ya te avisé tres veces. ¿La cierro como perdida?", buttons "Sí, cerrarla" and "Dejarla abierta"). Nothing follows it: a quote has at most four
messages. Same variables as the follow-up (client, destination, days since the quote, the notice's id), same schedule rule (an interval after the last notice or reply), same night window, same re-check when sent.

- **Buttons, no model:** `close_quote` writes the answer to the dated history and starts the cancel path (the reason is asked, the quote is closed as lost on the confirmation, as "Se cayó"); `keep_open` writes the answer,
  closes the notice and says nothing more will be asked about that quote. The buttons of each stage are only its own (`notice_flow.buttons_of`): the first three notices have "Sigue interesado / Aceptó / Se cayó", the fourth
  has its two, and a tap of the other stage's button is "ya no está vigente".
- **"Sigue interesado" on the third notice** now says "En N días te pregunto si la cierro" (before this piece it said it was the last notice).
- **Template:** submitted to Meta through Twilio on 2026-10-02 as `cierre_cotizacion_v1` (Content sid `HXc5fa7cdb4dddec42bd03e191bb76d696`), category requested UTILITY; document 29 lists it. The three follow-up-like templates
  were classified MARKETING by Meta in the first round: the same can happen to this one (about 3.6 times the price per message, document 17 "Cost"); it is checked when Meta answers.
- **Not verified:** a real send (the template is pending).

## Built 2026-10-02 (slice 6, part B, sixth piece: drafts with no reply; `notify.py`, `notice_flow.py`, `register_flow.py`)

PED-07: "drafts with no reply: reminder at 1 and 3 days; at 7, a notice that it's being discarded". `generate_draft_notices` makes, for every OPEN, unexpired draft that nobody has changed for 1, 3 and 6 calendar days
(franchise zone, counted from the draft's last change), a notice for 9:00 for the draft's owner. Days 1 and 3 use `borrador_pendiente_v2` ("tienes sin terminar la cotización de Julián Rivas y le falta salida, regreso, precio",
Retomar / Descartar; "confirmarla" when only the confirmation is left; "la venta de ..." for a sale draft); day 6 uses `borrador_por_descartar_v1` ("... se descartará en un día si no la retomas"). A change to the draft
(an answer, a correction) starts the count again (the key carries the last change); a draft that was confirmed, discarded or expired, or touched since the notice was made, is dismissed when sent.

- **Buttons, no model** (`notice_flow._draft_button`): "Retomar" closes the notice and asks about the draft again from where it was (`register_flow.resume`, the same as "sigue lo de Julián"); "Descartar" closes the
  notice and discards the draft, its open question and its waiting summary, registering nothing (`register_flow.discard_draft`).
- **Declared, for Edgar to decide:**
  1. **The warning goes on day 6, not day 7.** The draft lives 7 days from its last change (`DRAFT_LIFETIME_DAYS`); a notice at 9:00 of day 7 would arrive after the draft ended for any draft touched before 9:00 of
     its last day, and the person could no longer "Retomar". The text says "en un día", not "mañana", because the exact hour of the end varies by up to a day.
  2. **Two NEW templates instead of the drafted `borrador_sin_respuesta_v1`**, whose text says "la cotización" and would be wrong for a sale draft (and has no way to say what is lacking beyond one field). The old one
     stays `pending` at Meta, unused; delete it when convenient. The two new ones were submitted 2026-10-02 (document 29).
  3. **"Descartar" discards on the tap, with no second confirmation:** the button is the explicit request, nothing registered is lost (the draft is data the person had not confirmed). Reversible only by sending the data again.
  4. Conversion drafts ("Aceptó" started one) are notified too, as "la venta de X".
- **Not verified:** a real template send (both templates are pending at Meta).

### Revision of decision 6 (2026-10-04): a normal message inside the person's window, for the templates Meta charges there (AVI-10)

**What decision 6 said:** always a Meta template, without distinguishing the 24-hour window, because «a template costs no more inside the window». **What is true:** that holds for UTILITY templates (free inside an open window) and is FALSE for MARKETING ones, which Meta charges always (Meta, [pricing](https://developers.facebook.com/docs/whatsapp/pricing): «Utility template messages sent within an open customer service window are free», «All marketing template messages are charged»). Three of the six came back as MARKETING (`recordatorio_v1`, `seguimiento_cotizacion_v1`, `borrador_sin_respuesta_v1`) and the rates in this document (Mexico, 2026-07-01, lowest tier: utility MX$0.1565, marketing MX$0.5614, 3.6 times) make that matter.
**What was built (`notify.py`, `FREE_TEXT_IN_WINDOW`):** the notices whose template is of the marketing family (`recordatorio_v1`, `seguimiento_cotizacion_v1`, `cierre_cotizacion_v1`, `borrador_pendiente_v2`, `borrador_por_descartar_v1`) go out as a NORMAL message with the same body and the same buttons (`notice:<id>:<action>`, routed as before by `shortcuts`) while the person wrote to the bot less than 23 hours ago (`window_is_open`, from `inbox`), and as the template otherwise. The utility notices (payments, trip) are unchanged. The outbox row keeps `template` and `variables` in both cases. The text of each body is a copy of document 29's, filled with the same variables; a test compares each one.
**The 23 hours:** WhatsApp's window is 24 hours from the person's last message; the hour of margin exists because Twilio accepts a normal message outside the window and only tells later, through a status callback this service does not read, that WhatsApp refused it. Without the margin, a message that waited in the outbox could be lost without a trace.
**Honest estimate of the saving** (Mexico rates above, Twilio's $0.005 per message unchanged, a franchise of 40 sales a month with 120 utility and 80 marketing notices, 70% of them inside a window; the volumes are my assumption, there is no real data yet): about MX$70 a month before, about MX$38 after: MX$30 a month per franchise, close to 3% of a MX$999 subscription. Small and real; it grows with the franchises and with the share of marketing notices. An earlier estimate in the conversation (USD 5.5 to 1) used unverified rates and was wrong.
**Declared deviation:** decision 6 ("a single code path") now has two paths for five templates. Reversible: emptying `FREE_TEXT_IN_WINDOW` restores «always a template».
**Not verified:** a notice sent as a normal message with buttons in a real chat (it is the same path the bot uses for every question with buttons, but not checked for a notice until the clock is turned on); the category Meta gives `cierre_cotizacion_v1`, `borrador_pendiente_v2` and `borrador_por_descartar_v1` (they are in the list because inside the window a normal message never costs more than a template).
**Open:** a message that waits in the outbox more than an hour (an outage of the sender) can still be refused by WhatsApp without the service knowing; reading the status callback would close it.

## A trip is followed once, not once per option (2026-10-19, Gisela's chat)

**What failed.** `generate_followups` made a notice for EVERY active quote. Since 2026-10-12 a trip can hold several options (`alternative_of`, document 06 «Alternatives of one trip»), so a client with two options got two identical notices at 9:00 («Diego Vaca Cuesta a Campeche lleva 3 días sin respuesta», 2026-10-18; «Elia Duarte Chavez a Puerto Escondido», 2026-10-19): she answered both, and on the 19th five messages arrived at once. **Cause.** Item 4 of that design says the trip counts once, the latest open option; the reports applied it (`HIDDEN_ALTERNATIVE`) and the clock did not. **Fix.** The generator leaves out the quotes `HIDDEN_ALTERNATIVE` hides, and the send-time re-check dismisses a pending notice whose quote got a newer option meanwhile (the same «still valid when sent» rule of this document). A trip alone, two trips of one client and an option that was closed all behave as before. **Consequence to know:** a new option starts its own follow-up clock from its quote date; the older option's notices stop. With `QUOTE_ALTERNATIVES` off no row has `alternative_of`, so nothing changes. **Tests:** `test_notify.py` (several options → one notice on the latest; two trips and a lone quote → each; a closed option hands it back; a waiting notice is dismissed when a newer option arrives).

## «Se cayó» closes the trip, not one option (2026-10-21, Gisela's and Edgar's chats)

**What happened (read in production, read-only).** Of the five quotes closed between the 19th and the 21st, all three trips with two options (Elia, Diego, Valerie) had to be closed option by option: Gisela closed Diego's referencia 8 and, in the same minute, got the notice for referencia 7; Edgar closed Valerie's referencia 6 and the notice for referencia 4 (Gisela's) reached her at once; Elia's two were closed an hour apart. Every closing was registered, no notice was sent after its quote was closed, and every notice's days and dates were right for its rule: the failure was not in the data but in the shape of the closing. **Cause.** The follow-up asks about the TRIP (the 19th: «a trip is followed once, on its latest option») but the answer closed ONE quote, and the 19th's «a closed option hands it back» made the previous option's notice appear the moment the latest one was closed (its 9:00 was already past), so one answer became N questions. Document 06 had the residual error on record («a person who is not the owner of the other options leaves them open»).

**What it does.** The taps of «Se cayó» and «Sí, cerrarla» (the fourth message) start the closing with `trip=True`; the question of why carries it (`subject["trip"]`); and after the reason `change_flow._propose_cancel_trip` builds ONE proposal for the quote and its other open options that this person may close (their own, or any for the franchise owner), up to five, with the summary «cerrar las N opciones de este viaje» (every referencia listed) and the same all-or-none write as the multi-closing of step 11. The options' own pending notices are dismissed like in any closing. A lone quote, an option nobody else's, a sale, and the typed path (the agent closes what the person names; several in one call since step 11) behave as before.

**Declared deviations (Edgar decides).** (1) It replaces, for this tap, the 19th's «a closed option hands it back»: it still does when the person cannot close the others (they belong to somebody else and this person is not the franchise owner): that owner is asked on their own. (2) *Corregir* on a group closing sets it aside and says so, like the multi-closing of step 11. (3) The expansion is not offered as a question («¿y las otras opciones?»): the summary shows them and *Descartar* writes nothing; a person who wants only one option closed has to type it.

**Measured.** Free: `test_notice_flow.py` (6 new: both options closed with one confirmation and the older one's pending notice dismissed; the fourth message does the same; an option of somebody else stays open for a seller and is closed by the franchise owner; Corregir and a lone quote); 569 passed in the related suites. **No real model:** the tap, the proposal and the write have none, and the one reading (the reason) is the same one as before.

**Known and not done.** The three duplicate drafts of 16 October (a quote started twice leaves an orphan draft, and the 16th's fix only silenced the notice of a draft whose quote was registered) notified on the 17th and the 19th until Gisela discarded them; nothing has opened a draft since the 17th, so whether the agent that is now the front door still leaves orphans is not measured. And a quote whose departure date has passed still gets the follow-up (Diego's departure was 19 October; nothing is open in that state today, one case).

### Addendum 2026-10-21: the orphan drafts of 16 October, cause found and measured

**Cause (read in production).** Not concurrency: the messages were processed one after the other (each claimed the instant the previous one was processed). The sequence was a name first and the quote's link in the next message (95 characters, the same length every time); the OLD path (`classify_request` then `read_material`) made a NEW draft for the link instead of completing the name-only draft that was already open, so the name-only draft stayed behind (drafts 21, 23 and 24 next to 22 and 25) and the clock sent its «sin terminar» notices on the 17th and the 19th. The 16th's fix only silenced the notice when the quote of a draft was registered, which these were not.

**Measured with the agent as the front door (Haiku 5.5).** The same sequences, judged on the database (`check_one_quote` fails when a draft stays open next to the registered quote): name then link 8/8 (`elia_nombre_y_enlace`, `holdout_nombre_primero`), link then name 4/4, name then the data in text 4/4 (`borrador_*` in `agent_pilot2.py`): 16/16, none taken by the router, no draft left open. **Widened the same day (Edgar: «seguro que ya no se generan huérfanos?»):** nine situations, five runs each, 45/45: a datum per message (four messages), a question in the middle, the same link twice, a correction of the name half-way, link then name then the total apart, and the four above; none left a draft open, none taken by the router, $0.11. A real model with a simulated person, written by us: it measures the sequences we thought of. In production there are no open drafts and none has been created since the 17th. **Not covered:** two messages processed at the same instant (the harness is sequential; the worker claims one person's burst at a time, and the per-person lock of PR #521 is for several workers); real chats after the agent took over (none has started a quote yet).

**Decision.** The origin is closed by the agent door, not by a rule on the notice: a «no notice for an empty draft» rule was considered and left out, because a draft that holds only a name is a real unfinished quote and the notice is true.

## Addendum 2026-10-21 (audit, first fixes): old buttons, outbound failures, the inbox status

**A delivered notice's buttons on a quote that is no longer open.** Found by a cross-table coherence check of production (24 rules, 22 held; the two that did not are this) and reproduced: closing an operation turns off the notices that are `pending`, `claimed` or `postponed`, but a notice already DELIVERED is `sent` and its buttons stay alive (`notice_flow.ALIVE`), and the «still valid» rule of this document was only checked when SENDING. On a lost quote, «Sigue interesado» answered «Anotado: sigue interesado. Te vuelvo a avisar en 3 días.» (false: nothing will ask again) and all three buttons wrote a follow-up reply on the closed quote. **Fix:** a tap on a quote follow-up first checks that the operation is still an open QUOTE (a converted quote is a sale with `status = active`, so the type is checked too); if not, nothing is written, the notice is dismissed and the person is told why («esa cotización ya está perdida…» / «ya es una venta…»); a second tap says the notice is no longer valid. Checked once at the tap, not in each of the closing paths (chat, panel, a sibling's closing, conversion), so a path added later is covered too. The two draft notices' buttons already behaved (they say «ya no está vigente»). Tests: `test_notice_flow.py` (4 new).

**An outbound failure is heard, and retried for minutes.** `outbound.MAX_ATTEMPTS` was 3 with a 2 s and 4 s backoff: a provider blip of ten seconds turned a reply or a notice into `failed` for good, with no alert (document 27 promised «manual review», nobody was told). Now 8 tries (2, 4, 8 ... 128 s, about four minutes, `BACKOFF_CAP_SECONDS` 300) and, when the last try fails, the alert `outbound_failed` (one per half hour per reason). A notice whose outbox row ended `failed` is still marked `sent`: reopening it is not done (the audit's Patch B had it; it needs the link between a notice and its outbox row, which does not exist). Tests: `test_outbound.py`, `test_alerts.py`.

**`inbox.status` tells the truth.** It said `pending` for every message ever handled (nothing read it). `mark_processed` now writes `processed`, a dead-lettered message `failed`, and the schema migration backfills the old rows once (idempotent). Test: `test_inbound.py`.

**Not done from the audit's first step:** the Meta template for the quote-validity notice (it needs Edgar's text and approval; the wait is days).

## Addendum 2026-10-25: «¿Te redacto el mensaje para el cliente?» (Edgar; `client_message.py`, rules MSG-01 to MSG-06)

**What.** The notices that speak about a CLIENT get a second step: after the person answers the notice, the assistant offers to write the message they would send to that client. The first one is the quote follow-up, after «Sigue interesado»; the check-in before a flight, the coming payment and the overdue payment are the next ones (not built).

**Why after the tap and not as a button of the notice.** A notice is a template Meta approved with its own buttons: a new button is a new template and a new approval (days), and Meta reclassified three of the six as MARKETING, which costs more (read 2026-10-25 from Twilio's approval status: `recordatorio_v1`, `seguimiento_cotizacion_v1`, `borrador_sin_respuesta_v1`; the other three are UTILITY). The person's tap opens WhatsApp's 24-hour window, so the question travels as a normal message with its own two buttons. The cost is one more tap; the benefit is no new template for the follow-up.

**The flow.** `notice:<id>:still_interested` closes the notice and records the answer as before (CNV-04, CNV-05) and its text now ends with «¿Te redacto un mensaje para <primer nombre>?» and the buttons «Sí, redáctalo» / «No, gracias» (`draft:quote_followup:<operation>:yes|no`). Yes: ONE text with the message, alone (adjacent texts are merged by `respond`, so an introduction would be copied with it). No: «Va.». Nothing is sent to the client: the person copies, edits and sends it.

**What the model sees and does not see** (sheet 14 of document 20): first name, destination, dates, travelers, the person's first name, the franchise's name, days without an answer. Never price, commission, phone, other clients. The text is checked by code (`acceptable`): no link, no amount, nothing about commission, cost or discount, no bold or list, at most 700 characters, no number that is not one of the facts. If it fails, or the model cannot fill the answer, the person is told it could not be written.

**Declared choices.** (1) The model is the front-door agent's (Haiku 5.5): not measured against another; the check of the real scenario is below. (2) The address is «tú» (the prompt says so); some agencies write «usted» to older clients: the person edits. (3) The price is left out of the message on purpose: the client already has the quote, and a wrong amount under the salesperson's name is the worse mistake. (4) The number check is a heuristic: a wrong word that is not a number gets through; the person reads it before sending. (5) No feature flag (Edgar's rule); reverting is one revert of the PR.

**Measured with the real model** (2026-10-25, `conversations_real.py`: `avi_followup_offers_the_message_and_the_message_passes_the_checks` and `avi_followup_no_to_the_message_says_va_and_writes_nothing`): 2 of 2, under a cent. The message written for a quote to Los Cabos: «Hola Norma, ¿qué tal? ¿Pudiste revisar la cotización a Los Cabos del 20 al 27 de diciembre? Si tienes dudas o quieres ajustar algo, con gusto lo vemos.» followed by the person's first name and the franchise.

**What comes next (not built).** The same question for the coming and the overdue payment, after a tap, like this one.

### The check-in notice (built 2026-10-25, rules CHK-01 to CHK-06; `notify.generate_checkin_notices`, `client_message` kind `checkin`)

**What.** One day before each leg of a sale's trip (its departure and its return) the owner of the sale gets a notice at 9:00: «mañana <cliente> viaja a <destino>» (or «regresa de»), «si viaja en avión, hoy puede hacer su check-in en línea», and the question «¿Te redacto el mensaje para avisarle?» with «Sí, redáctalo» / «No, gracias». Yes writes the message for the traveler (same model, same checks and same single text as the follow-up); no says «Va.». Both close the notice.

**Declared choices.** (1) **Dates, not flights:** the bot keeps no flights (the `flights` table is never written) and a sale has only its departure and return dates, so it cannot tell a flight from a bus or a stay; the notice goes for every active sale and the person decides with «Si viaja en avión» (a «no» costs a tap; the trip notice of AVI-02 already works the same way). The day it goes is the day before the DATE, not before a flight time. (2) **A late notice is dropped,** not sent: an outage that keeps it past the day would say «mañana» about a day that already came (re-checked at send, CHK-03). (3) **Its template is the one that carries the question inside its own buttons** (nothing opened the window before it), so it needs Meta's approval: `checkin_vuelo_v1`, document 29. (4) **Gated by configuration, not by a flag:** until its SID is in `TWILIO_TEMPLATE_SIDS` the clock neither creates nor sends it (CHK-02), so the code is deployed first and nothing happens until Meta answers. (5) **The prompt says what the message may not say:** an airline, a flight number, a time, or how many hours before the check-in opens, because the airlines differ and the bot has none of that; and not that they ARE flying.

**Measured with the real model** (2026-10-25, `conversations_real.py`, `avi_checkin_*`): 2 of 2 (departure and return), under a cent. The departure message: «Hola Norma, mañana 20 de diciembre sales rumbo a Los Cabos. Si vas en avión, hoy puedes hacer tu check-in en línea desde la página o la app de tu aerolínea. Lleva tu identificación oficial y sal con tiempo...»

**Not built.** Merging a check-in notice with the day's other notices (AVI-06 is still not built for any kind); a check-in only when the sale really has flights (it needs the flights to be captured first).
