# Subgraph: change and cancel (draft, 2026-09-26)

Requests 5 (change a field of a sale or quote) and 6 (cancel). Diagram and tables: artifact
"Change and cancel subgraph". Confirmed by Edgar.

## Structure
Both paths start with `identify_operation` (with several matches it asks which; if there are none,
it says so) and then split.
- **Change (5):** `interpret_change` (model: which field and which new value, from a closed list of
  editable fields), `validate_change` (permission, editable field, sale not cancelled, coherence, ambiguous value),
  `classify_risk` (money or deadlines ask for confirmation; the rest is applied and reported),
  `confirm_before_writing` (shared piece) and `apply_change`.
- **Cancel (6):** `check_cancellable`, `ask_for_reason`, `interpret_reason` (model), `review_payments`,
  mandatory confirmation, `cancel` and `turn_off_reminders`.
- Two model nodes: `interpret_change` and `interpret_reason`. The rest is code, reads or pauses.

## Decisions
1. **Version check on write** (optimistic locking): `apply_change` and `cancel` compare the operation's
   version with the one that was read; if someone else changed it while waiting for confirmation, nothing
   is written, it's re-read, the person is told what changed and asked again. Support: general references on
   concurrency control, not a bot-specific source.
2. **The confirmation shows before and after** ("from 15,988 to 16,500").
3. **History before and after executing:** the intent (with its arguments) is recorded before and the
   result after. A recommended practice for agent actions.
4. **Cancellation reason as free text:** `interpret_reason` maps a number or free text to a
   reason from the fixed list, with an output that only admits those values. If it doesn't understand, it shows the
   list again. "Data entry error" is only chosen if the person says it in those words, and the confirmation
   shows the chosen reason.
5. Risk levels (support: third-party guides): reading is approved automatically; writing is approved and logged;
   destructive actions are stopped. Cancelling always stops; changing depends on the field.

## Rules from the requests that it applies
- Money and deadlines (price, commission, currency, departure date, due date) ask for confirmation.
- Required fields can't be left empty. Folio and stage don't change; the sale date does.
- Each person changes and cancels their own; the franchise owner anyone's.
- A cancelled operation isn't edited; only the owner reactivates it, from the panel.
- When changing client data, the bot asks whether it applies to all their sales or just this one.
- On cancelling, reminders and followups get turned off and documents are kept. A quote
  that falls through is left as "lost", with a reason. "Data entry error" doesn't count in reports.

## Adjustments of 2026-09-26 after the real cases (proposal; reversible)
They come from reading 4 days of real messages while building the evaluation set (`evals/staff_v2/`).
1. **The cancellation reason can be corrected** even though the operation is cancelled; it's the only exception to "a cancelled
   operation isn't edited". It stays in the history. `validate_change` allows that field on cancelled operations. Changing it to or from
   "data entry error" goes through `confirm_before_writing`, because it changes what counts in reports.
2. **Asking to "delete" or "erase" an operation** enters through `identify_operation` as cancel. The node `explain_no_deletion` is added
   (code, no writes): it says it isn't deleted so the history stays and moves on to `ask_for_reason`.
3. **Asking to reactivate** has no request of its own: it enters through cancel and `check_cancellable` detects it. The rule that only
   the owner reactivates from the panel is kept; over WhatsApp `explain_reactivation` is added (code, no writes), which says so and offers to notify the owner.
   There were three such requests in 4 days: to be reviewed after use.
This subgraph's diagram (`docs/staff-bot/diagramas/subgrafo-cambiar-cancelar.html`) gets updated with these nodes before merging.

## Built (2026-10-01)
See document 06, "Built: the change and cancel subgraph", for what was built, the declared extensions of sheets 9 and 10 (`scope`, `relative`, the intent on the first message), the reactivation message without the offer to notify, the practice consulted and the measurements.


## Experiment: cancel read by an agent (2026-10-05, `cancel_agent.py`, off unless `CANCEL_AGENT=1`)

**What it is.** The cancel path (request 6) read by an agent instead of `interpret_reason`, built like the change, payment and reminder agents (documents 06, 10 and 11): ONE decision per turn with three terminal tools, `propose(reading)`, `ask(reading, question)` (its question goes in front of the SAME numbered list of reasons, `change_flow._ask_reason`, a stored question: the answer is read alone with the list in front) and `reply(text)` (its own words; in the middle of the question of why they go in front of the list). It runs on the same adapter as the change agent (Sonnet in production). **What stays in code, unchanged:** the reason comes from the closed list; «Error de captura» counts only if the person said it (CAN-07; a test proves it with the agent); EVERY cancellation asks for confirmation (CAN-02, nothing is cancelled before the tap); deleting is explained and not done (CAN-08); reactivating is the owner's (CAN-05); the version is compared at the write.
**Measured, real model, three existing scenarios (a cancellation with its reason, without a reason and a number answers it, data entry error not chosen for the person): 3 of 3 with the agent on Haiku ($0.037) and 3 of 3 on Sonnet ($0.048).** Parity, not value: there is no cancel failure in the real chats and no scenario reaches the agent's own words. Free: 7 new tests; cancel, change, turn and answer suites pass. **State:** merged code is OFF; not recommended to enable until a real chat shows a cancel message the fixed path does not understand.

## A new closure reason and the conversion of the CLOSED ones (2026-10-06, Edgar)

**How a quote that falls through is closed.** With the bot («cancela la cotización de X»): the quote is marked LOST (never deleted) with a reason from a fixed list, which is the practice ([TechAdv](https://www.techadv.com/blog/best-practices-tracking-lost-sales-your-crm): always record why it was lost, from a pick-list). **New reason: «Compró por su cuenta»** (the client bypassed the agency and bought directly, for example from the official site): it is not the same as «Mejor precio afuera», and the difference is a figure the agency wants. It goes number 8 and «Otro» becomes 9 (the numbers 1 to 7 do not move, so «7 Error de captura» still works); the table's list is replaced by `migrate` once (tested). `interpret_reason` knows it; the evaluation has three new cases (r25 to r27). **Measured, real model (Haiku 4.5, the production one), ONE run each:** the whole set of 27 cases ($0.032): 26 right and one that was out of date BY DESIGN (r21 said «8» for «Otro»; now «8» is the new reason, the case says «9» and passes), the three new ones right, and «7» still means «Error de captura». One run and phrasings of ours: it says the path works, not how it behaves with every way of saying it, and a message between «mejor precio» and «compró por su cuenta» was not tried.
**Conversion.** A lost quote COUNTS AGAINST the conversion (it was a real opportunity); only «Error de captura» is left out. What changes: the OPEN quotes no longer count until they close. The formula is the usual win rate: sold ÷ (sold + lost) ([Salesmotion](https://salesmotion.io/blog/how-to-calculate-win-rate): open deals are excluded «to avoid skewing your data»). Before, the panel divided by sold + lost + open, so a month's number was low while quotes stayed open and rose by itself as they closed. Changed in the panel (Resumen, Reportes) and in the bot's answer («Conversión de las cerradas»); the open ones keep their own figure («Abiertas» / «Siguen abiertas»). The bot's count is by the quote's date, the panel's is over everything: they can differ for a period.
