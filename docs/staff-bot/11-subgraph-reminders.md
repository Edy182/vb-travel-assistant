# Subgraph: reminders (draft, 2026-09-26)

Request 10 (set, view, change, postpone and remove reminders, with or without a sale). Diagram and tables:
artifact "Reminders subgraph". The decisions marked as a proposal were resolved by Claude on
Edgar's delegation; they can be reverted.

## Structure
- **Create or change:** `interpret_reminder` (model), `resolve_when` (code), `find_sale`,
  `confirm_before_writing` (shared piece), `save_reminder`.
- **View, remove, postpone, done:** `list_reminders`, `identify_reminder`, `apply_change`,
  `remove_reminder`, `mark_done` and a pause with one-tap options to postpone.
- A single model node. **Sending isn't here:** the clock does it (request 14, node `notify`).

## Dependence on WhatsApp templates
This subgraph only stores rows and doesn't depend on templates. **Sending** does: when more than 24 hours pass
since the person's last message, WhatsApp only allows sending with a template approved by Meta. A
reminder template is needed (the text as a variable, "Done" and "Postpone" buttons). It's decided when
designing `notify`.

**WhatsApp cost (2026-09-26). Official, according to Meta's pricing page
(developers.facebook.com/documentation/business-messaging/whatsapp/pricing):** non-template messages
and utility templates inside an open service window are free; a template
outside the window is charged. The current rate is the one from 2026-07-01, and it only comes in
downloadable files (one per currency), which I didn't open. The same page says Meta would announce the rates for
2026-10-01 by 2026-09-01 at the latest, and the part I could read doesn't say Mexico changes.
**Third-party, unofficial:** blogs (FormBeep, go4whatsup, EngageLab) give 0.0080 USD per utility template in
Mexico and, some of them, that from 2026-10-01 replies inside the window stop being
free. That last claim contradicts the official page as I could read it and **remains unresolved**: I didn't find
the official "pricing changes" page, which returned only the site's menu. Before fixing costs, the
MXN rates file and that page have to be opened. Order of magnitude, with the third-party figure: a thousand templates
a month would be about 8 USD.

## Decisions (proposal)
1. **The date is computed twice and compared.** The model returns the "when" as it was said and a proposed
   date; the code computes it separately with a date library (`dateparser`, with the
   America/Mexico_City zone). If they don't match, it already passed or it's ambiguous ("the 20th"), it asks. It's our own judgment,
   backed by the principle of rules in code before the model; the library and its time zone handling
   are in its official documentation. It has to be validated with a set of real expressions in
   Spanish before relying on it.
2. **Stored in UTC plus Mexico's time zone by name**, not a fixed offset. Support: third-party
   guides on schedulers and daylight saving time. That Mexico no longer changes its clocks is my own knowledge,
   not verified here.
3. **At-least-once sending, with a unique key:** the clock claims the row with `FOR UPDATE SKIP LOCKED`, sends,
   and marks it sent with a unique constraint; a rescuer releases claimed rows that were left
   hanging. It's the queue with atomic claiming that already exists (document 05). Support: third-party guides on queues
   in Postgres.
4. **An overdue reminder is still sent.** The guides say a scheduler that was down must not replay sixty
   missed runs of a periodic job; a reminder requested by a person is one-time and
   isn't lost. On recovery, it's sent in the next allowed hour and says it's late.
5. **Night hours:** if someone asks for "at 11 pm", the bot says so in the confirmation ("I'll notify you at 8:00
   am, I don't notify at night") so it's not a surprise (rule 7).
6. **Change, postpone and remove are applied and reported**, with no confirmation pause (they're the person's own and reversible);
   creating always confirms (rule 1). When cancelling a sale its reminders are turned off (document 08).

## Clock: what LangGraph says
Official documentation (docs.langchain.com/langsmith/cron-jobs): LangGraph's cron jobs are a feature of the
LangSmith Deployment service, with two modes (a new thread per firing, or an existing thread). There is no
official reminders pattern for the library alone. With the library alone, the clock is ours: reminder rows
in Postgres and a process that claims them (decision 3). This matches document 05, sections
5 and 7.

## Rules of request 10 that it applies
1 confirms how it understood the when; 2 default time 9:00 am Mexico time; 3 if the date already passed or is ambiguous,
it asks; 4 with a sale, the notice includes it; 5 only for whoever asks for it; 6 view, change and remove over WhatsApp;
7 never notifies between 10 pm and 7 am, it waits until 8 am; 8 "Done" and "Postpone" buttons.

## Where each decision comes from
Official documentation: the `dateparser` library (relative dates, time zone); pauses inside subgraphs and
confirmation already verified in documents 05 and 10. Meta's official documentation: message pricing. Third-party guides: time zones and schedulers,
queues in Postgres, WhatsApp templates. Our own judgment: the double computation of the date, sending
overdue ones, and what gets confirmed and what doesn't.

**Not verified:** the rate in pesos (I only have the USD one, from third parties) and whether 2026-10-01 changes the charge inside the window; that the double computation of the date gets it right
on a real set of Spanish expressions.

## Built 2026-10-02 (slice 6, part A: request 10; the clock of request 14 is part B)

Code: `staff_bot_v2/reminder_flow.py` (graph and steps), `nodes/interpret_reminder.py` (model), `nodes/resolve_when.py` (the moment, in code), `nodes/duckling.py` (the second computation), `nodes/reminder_tools.py`
(the `notifications` rows of type `requested_reminder`). Everything above holds, with these declared departures:

- **Duckling instead of `dateparser`** (decision 1 named the library and asked to validate it on real Spanish expressions: done, 2026-10-02, 30 expressions: `dateparser` understood about 9, several WRONG
  without saying so; Duckling 29). Duckling is a Haskell server (BSD-3) that we run as a service of our own; it also says the grain of what it read, which is what REC-02 needs. It is only the CHECK: down, the model's date
  stands and the confirmation (REC-01) is the person's check. The wall clock goes to it as if it were UTC, because the public image's time-zone database predates Mexico's end of daylight saving time.
- **A date read with a different day or time by the two is asked** (REC-09: the person picks between them, Duckling's first); **a past or a vague one is asked** (REC-03); **a day with no time gets 9:00** (REC-02);
  **a time at night moves to 8:00 and the summary says so before the yes** (REC-07). The day and the time are two slots: the model gives each (empty when not said), the code puts a
  time said with no day on the day the reminder already had, and only the TIME is compared with Duckling's (found in the first real run: "a las 10" moved a Friday reminder to today).
- **The sale** (REC-04): one match is linked, several are ASKED with a "Ninguna venta" option (as in the rest of the bot); none leaves it unlinked and the summary says so. (The first version left several
  unlinked: a shortcut, corrected 2026-10-02 after Edgar's first real use.)
- **Postponing is three taps** (an hour later, the next day at 9:00, three days later at 9:00): our choice, the design says "one-tap options". They count from the reminder's own moment if it has not run and
  from now if it did, and each shows its exact moment.
- **Result texts** (`reminder_created`, `reminder_changed`, `reminders_listed`) were not in section 5 of document 20: written here and added there.
- **Part B, not built:** the clock that sends them and the notices, with the six templates (document 29) and the buttons "Hecho" and "Posponer" being OFFERED (REC-08 is half done: their handling is built).

## Experiment: reminders read by an agent (2026-10-05, `reminder_agent.py`, off unless `REMINDER_AGENT=1`)

**What it is.** The reminders path (request 10) read by an agent instead of `interpret_reminder`, built like the change and payment agents (documents 06 and 10): ONE decision per turn with three terminal tools, `propose(reading)`, `ask(reading, question)` (the agent WRITES the question; the code stores it with what was already read, `reminder_flow._ask_data`, and its answer is read alone with it in front) and `reply(text)` (its own words instead of the fixed «no entendí qué hacer con tus recordatorios»); model: Sonnet. **What stays in code, unchanged:** the words of the «when», the sale and «which» must be in the message; the date is NOT trusted (`resolve_when` computes it again with Duckling and compares, REC-09); a past or vague moment, the choice of a sale and of a reminder are asked by code; the confirmation; the write on the tap.
**Measured, real model (Sonnet), one run of 5 scenarios, $0.162: 5 of 5** (a day alone gets nine, a missing «when» is asked and the answer completes it, view/postpone/remove, Corregir changes the day, and a new scenario: «a mediados de mes» is asked and «el 15» gives the 15th). **Honest reading of that result: it shows parity, not value.** In the new scenario the question was the code's own («¿Para cuándo lo quieres?»): the code already asks for a vague day, so the fixed path passes it too. There is no failure of reminders in the real chats to fix, and the only thing the agent adds is its own words where the fixed note says «no entendí», which no scenario reached. Free: 6 new tests; reminder, turn, answer and notice suites 468 passed.
**State:** merged code is OFF; **not recommended to enable** until a real chat shows a reminder message the fixed path does not understand. One run is not enough to adopt anything (the same lesson as queries).


## A reminder an OWNER sets for someone of the team (2026-10-12, Edgar: «la habilidad de un dueño de ponerle algún recordatorio a uno de sus vendedores o a otro dueño»)

**Why, and what it changes.** Rule 5 of request 10 said «only for whoever asks for it». An owner who coordinates a team wants to set one for another person («recuérdale a Gisela el viernes a las 10 que llame a Valerie»). This is a declared departure from rule 5, decided by Edgar.

**Practice (pages opened; vendor guides and a community thread, not official specifications).** A task has ONE assignee; only an active user can be assigned; whoever assigns needs permission over the record; the assignee is notified through their own channel ([HubSpot, how a task is sent to another user](https://insidea.com/blog/hubspot/kb/how-to-send-tasks-to-other-users-in-hubspot); [Pipedrive, reassigning an activity](https://www.guideflow.com/tutorial/how-to-reassign-an-activity-to-another-user-in-pipedrive)). Telling the CREATOR when the assignee completes it is a known gap even in HubSpot: an open request for years in its community (a search result; the page itself returned 403 and was not read). So v1 does not notify the creator either.

**What it does.** (1) **The reading** (`interpret_reminder`) says only WHO the words name: `for_person` («Gisela»), copied from the message (a name that is not in it is thrown away) and only for a NEW reminder; the name is not part of `text`. (2) **The code decides** (`reminder_flow._who_is_it_for`): only an OWNER (anyone else is told it is for owners, nothing is written); the person is found among the ACTIVE people of THIS franchise by the words said (`team_matches`: the same similarity as clients and quotes); one match is taken, several are ASKED (buttons, `purpose = "person"`), none is said («no encontré a «Gisela» en tu equipo»); a person with no WhatsApp number cannot be told; the owner's own name is just their own reminder. «Recuérdame llamarle a Gisela» stays the writer's own reminder: Gisela is who to call (`rf03`). (3) **The confirmation** says it is for that person («Esto entendí del recordatorio para Gisela Alvarado:») and nothing is written before the tap. (4) **The write** (`create_reminder`): the reminder is the RECIPIENT's (`vendedor_id`, REC-05 holds: every read and write of it is scoped by tenant and person) and `created_by` is the owner (new nullable column `notifications.created_by`); the executor re-checks that the person is an owner and that the recipient is an active person of the franchise. (5) **The notice** goes out as always (the clock, the same template `recordatorio_v1`, the «Hecho» and «Posponer» buttons act on the recipient's own notice) and says who set it INSIDE the same template variable: «llamar a Valerie, pedido por Edgar» (no new template to approve; it was «De Edgar: llamar a Valerie» until 2026-10-13, which read with two colons in a row after the template's own «Recordatorio de Voyage:»). (6) **The owner** is told «Listo, le aviso a Gisela Alvarado: …».

**Declared deviations and residual errors (Edgar decides).** (1) Rule 5 changes, above. (2) A reminder for someone else is NOT linked to a sale: the recipient might not be allowed to see it (document 44); the owner can name the client in the text. (3) **The creator IS told** (Edgar, 2026-10-12: «debería avisarme»): when the person marks it done, moves it or removes it, the owner who set it gets «Gisela marcó como hecho el recordatorio: llamar a Valerie» (or «pospuso el recordatorio para el …», «quitó el recordatorio: …») as a NORMAL message, only inside the owner's 24-hour window (`notify.window_is_open`: WhatsApp refuses free text outside it and a template would need Meta's approval, which this does not have): outside it nothing is sent, and a failure to tell never undoes what the person did (`_tell_the_creator`, best effort). The recipient's «qué recordatorios tengo» lists it without saying who set it. (4) **Outside the 24-hour window** the recipient must have opted in to WhatsApp messages from the number like any other notice: a person who never wrote to the bot may not receive it. (5) The router's definition of request 10 and the reading's prompt changed (they need measuring with the real model: below).

**Measured.** Free: `staff_bot_v2/tests/test_reminders_for_others.py` (11: the reading's checks, an owner sets one for a person and it is the recipient's with `created_by`, a non-owner refused, a name that is not in the team, another franchise's people do not exist, two matches asked, the owner's own name, no WhatsApp number, the executor refusing a non-owner and an inactive recipient, the team search, the notice's text) and the reminder, notify, schema, ask, summary, wording and permissions suites (326 passed). **Real model (spend approved by Edgar, $0.20 in total):** the reminder reading on Haiku, 30 cases (the 27 old ones and the 3 new): **29 of 30**; the new `rf01` («recuérdale a Gisela el viernes a las 10…»), `rf02` («ponle un recordatorio a Adriana…») and `rf03` («recuérdame mañana llamarle a Gisela»: for_person stays null) are right; the one miss, `r12` («pospónlo una hora»), fails the same way with the code before this change (a relative span read by Haiku: not a regression). The router, group of reminders with the two new cases (`dp01`, `dp02`): **11 of 11**. The three chat scenarios with production flags (`--only rem_for_`: an owner sets one for a person, a non-owner is refused, a name that is who to call stays the writer's own): **3 of 3**. **Creator notice, free tests:** done inside the window, outside the window (nothing sent, the action stands), a broken outbox (the action stands), a person's own reminder (tells nobody). **Not measured with the real model:** it uses no model. **Rule case:** REC-10.

**A name that fits nobody (2026-10-13, Edgar's own test: «Gisela Alba» was not found, then «Gisela Alva» got «no entendí»).** Two failures with one cause: the answer to «no encontré a…» was a dead end, and the typed correction went to the router as a new message. The fix keeps the question open: (1) when the words fit nobody, the team (active, with a WhatsApp number, never the owner) is OFFERED as buttons, «Toca un nombre o escríbelo» (`reminder_flow._offer_team`, `free_text_ok`); a tap is checked again against the database (`team_member`: same franchise, active, with WhatsApp). (2) Typed words are looked for again by spelling first, with no model (`team_matches`); when that finds nobody, an AGENT reads the words among the team (`reminder_agent.decide_person`: the code lists the people from the database, the model returns a POSITION, one of `use`, `me`, `none` or `ask`; the code validates the position, the owner role and the WhatsApp number, and never accepts a name from the model). `none` says «no encontré a…» and writes nothing; `ask` asks again with the team in front. **Declared:** this is one more call to the model (`reminder_person`, ~$0.001), and only when the owner typed a name that matches nobody by spelling; it is the same pattern as the register agent's choice of client (document 06), and a language gap goes to the agent, not to a word list (Edgar, 2026-10-04). Not behind a flag: it only runs where there used to be a dead end. The prompt examples of request 10 and of the reading used phrases that are in the evaluation sets (`test_prompt_standard` failed on master since PR #490); they now use other names. **Measured with the real model (spend approved within the cap, ~$0.17 in all):** 3 new chat scenarios (the team offered and a tap, typed words read by the agent among the team, typed words that name nobody write nothing) and the 3 earlier ones, 6 of 6; the reminder reading on the 7 cases that touch for_person and the plain ones, 7 of 7; the router group of reminders after rewording its example, 11 of 11. The 30-case reading was not rerun (only an example's names changed).


**What was assigned (2026-10-13, Edgar: «que recordatorios he asignado», then «¿no los dueños deberían poder ver todos los asignados por cualquier persona?»).** Before, «view» listed only the person's own reminders, and the reading answered «unclear» to this question (a dead end: «no entendí qué hacer con tus recordatorios»). Now the reading has one more flag, `assigned` (only for a view): the person asks for what was given to OTHERS. The code decides the rest: only an OWNER (anyone else is told it is for owners and gets nothing); the list is every PENDING reminder of THIS franchise with `created_by` set and a recipient who is not its creator, from ANY owner (the owners coordinate the team together, Edgar's decision), each line saying who set it and who gets it («Edgar → Gisela: llamar a Valerie, viernes 10:00»); `reminder_tools.list_assigned`, `wording._reminders_listed`. **Not included, on purpose:** what each person sets for themselves is their own agenda (document 44); showing it to the owners is another decision. Only one new field of the reading: the model does not decide who may see what. **Prompt change, by the standard of document 40:** the field is defined by its condition and its reason (the same verb asks for two lists), one example with its rationale, no phrase of the case files (the new case `rf04` has Edgar's own words and the prompt quotes another sentence). **Measured with the real model, same 31 cases, Haiku 4.5, before and after:** reading 28 of 31 before (r12 and r21 miss, and rf04 fails because the flag did not exist) and 29 of 31 after (r12 and r21 still miss: they miss the same way on the old prompt, so they are not caused by this change; r21 passed in the earlier pass, so it is an intermittent miss of the date of a weekday); two chat scenarios, 2 of 2 on the fixed reading and 2 of 2 on the reminder agent. The router was not changed and was not measured again (the question already reached the reminders in production).

**The list asked for is read by the model (2026-10-13, Edgar: «si que también los muestre, de hecho es lenguaje natural, debería entenderlo»).** The boolean `assigned` becomes `scope` (`mine`, `assigned`, `all`; only for a view, default `all`): WHICH list a person asks for is language, so the reading says it («qué recordatorios tengo» and «qué tengo pendiente» are both lists, «qué le encargué a mi equipo» is what was given to others, «solo los míos, sin los del equipo» is only theirs). What stays in code: who may see the assigned ones (only an owner; `all` from someone who is not an owner is just their own list, with no refusal; `assigned` alone from them is told it is for owners), the query (`list_assigned`, this franchise only) and the format (own list first, below it «Hay N recordatorios pendientes puestos a otras personas del equipo», no section when there is none). **Prompt change, by the standard of document 40:** the definition of `scope` by condition and reason, three examples with their rationale, no phrase of the case files (the guard passes); new cases `rf05` to `rf08` (different wordings, and Edgar's own «Qué recordatorios tengo»). **Measured with the real model, Haiku 4.5:** the old prompt on the 34 cases that existed: 31 (r12, and rf06 «solo los míos» and rf07 «mío y del equipo», which it could not express); the new prompt on 35: 34 (r12 only). `r21` (a weekday's date) flips on both prompts: 1 of 3 right with each, so it is not caused by this change. **Declared:** the first wording of the new definition read «qué recordatorios tengo» as «mine» (a chat scenario failed); the definition was corrected as a rule (the others are excluded only when the words exclude them) and Edgar's sentence became case `rf08`, so that case no longer judges the prompt, `rf05` to `rf07` (written before the correction) do. `rf08` was not run on the old prompt. One pass, not three, except `r21`. Chat scenarios (3, fixed reading 3 of 3, reminder agent 3 of 3).

**A reminder that already went out stays in the list (2026-10-13, Edgar: the one he set for Gisela for 1 pm vanished from «qué recordatorios tengo» at that hour, and the bot said he had none).** `list_assigned` only took `pending`; a reminder is `sent` from the moment it fires and stays so until the person marks it done, moves it or removes it. Now the list takes every status that is not closed (`ALIVE`: pending, claimed, sent) and says, for the ones that already went out, «(ya se le avisó, falta que lo marque)»; once the person closes it, it leaves the list. This was my error: I answered that nothing was assigned without looking at the data. **Not changed, on record:** the person's OWN list (`list_reminders`) still shows only `pending`, as before (a notice that went out carries its own Done and Postpone buttons); if it should also show the ones that went out and are not closed, that is a decision for Edgar. The owner is told when the person marks it done, moves it or removes it (inside the owner's 24-hour window): until then nothing is sent, which is the case of reminder 633 (still `sent`, never tapped). No prompt or model change.

**The person's own list keeps what already went out (2026-10-13, Edgar: «sí», to the question whether it should).** Same cause as the assigned list: `view_step` took only `pending`, and a reminder is `sent` from the moment it fires until the person marks it done, moves it or removes it. Now «qué recordatorios tengo» lists every reminder that is not closed (`alive=True`) and marks the ones that already went out: «(ya te avisé, falta que lo marques)»; once it is closed it leaves the list. The count in the header counts the same statuses. No prompt or model change; the notice wording above is the only other change.





### Update 2026-10-16: «cambia el recordatorio» right after a reminder was set was read as unclear (REC-12)

**Found with the real model while reviewing the scenarios that failed.** `rem_change_names_the_field_and_then_its_value` (the chat of 2026-10-02) failed 2 times of 3: right after «Listo, te recuerdo cobrarle a Javier…», the message «cambia el recordatorio» reached `route` as `unclear` and the person got «no entendí qué hacer con tus recordatorios». The reader (`interpret_reminder`, Haiku 4.5) read it as `change` when it saw the message alone and as `unclear` about a third of the time when the prompt also carried the conversation (the lines the bot just said): a flake, not a rule.

**Measured (7 new cases with the conversation, `rf09` to `rf15`, and the 35 old ones; the same cases before and after, `--runs` as written):** Haiku 4.5, old prompt: the 7 cases 19 of 21 readings, the 42 cases 39 of 42 (`r12`, `rf09`, `rf14` missed). Haiku 4.5, prompt reinforced («a request to modify, shift or erase a reminder is that action even when it adds no new content and when a reminder was just set»): the 7 cases 21 of 21 once, but repeated four times `rf09` missed 2 of 4 and `r21` 2 of 4: **the prompt alone did not fix it** (a prompt is still the part that tells the model what a bare request is, and it stays). **Haiku 5.5 with the same prompt: the 7 cases 28 of 28 and the 42 cases 42 of 42 twice** (including `r12`, which Haiku 4.5 never read). Cost: Haiku 5.5 is about a tenth of Haiku 4.5.

**Built.** `INTERPRET_REMINDER_MODEL` (a variable of the worker, unset = Haiku 4.5, as before) moves ONLY this reader to another model through `spend.NODE_ADAPTERS` (declared deviation from passing the adapter down: the small readers share one adapter in `turn`, and moving one would have moved them all, unmeasured). The way back is deleting the variable. The other readers (payments, changes, suppliers...) were not measured on Haiku 5.5 and stay where they are.

**Not measured yet:** the whole scenario in the flow with the variable set, and whether the other small readers also read better on Haiku 5.5 (they would be the next candidates, one at a time, with their own cases).

## Update 2026-10-19: the questions about a reminder show its whole text

«¿Hasta cuándo pospongo «…»?» and «Cambio en «…». ¿Qué cambio?» cut the reminder's text at 60 characters, in the middle of a word («…las cortesías pa»; Gisela's chat, 2026-10-15). Nothing needed cutting: a reminder is at most `MAX_TEXT` = 200 characters and a question has room for 1024. They show it whole now. Not changed, on purpose: the notice's wording «Venta relacionada: ninguna» is the approved Meta template's fixed text (changing it means a new approval), and the free-text copy of a template stays an exact copy (document 17).

## «Recordatorios que puse»: a screen for the owner (2026-10-19, Edgar)

**Why.** A reminder an owner set for Gisela on 2026-10-12 was postponed four times in five days; the owner could only have known by asking her. The bot tells the owner when the person marks it done, moves it or removes it (`reminder_flow._tell_the_creator`), but only inside the 24 hours after the owner last wrote to the bot: outside it WhatsApp refuses free text and a template needs Meta's approval (document 17). **What.** A panel page, owners only and read only (`/dashboard/recordatorios`, `GET /api/crm/recordatorios`, `panel_reminders.py`): each reminder the owner set for someone of the team, for whom, its text, when it is due, its state (Programado, Enviado sin respuesta, Hecho, Quitado) and how many times it was postponed (from the history the bot already writes). **Whose.** The owner who is a person sees what THEY set; the franchise's own door sees every owner's; always within the franchise. A reminder a person sets for themselves is not here. **No new rule, nothing stored for the screen.** **Tests:** `test_panel_reminders.py` (no session and staff refused, the list with state and due time, each postponement counted, done ones after the open ones, own reminders left out, owners and franchises kept apart, the franchise door). **Next, with Edgar's OK on the wording:** a Meta template so the owner is also told outside the window.
