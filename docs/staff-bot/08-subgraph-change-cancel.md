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

## «Perdida» for a quote, «cancelada» for a sale (2026-10-06, Edgar; supersedes the single word of CAN-09)

**Decision.** The single word «cancelada» for both (2026-10-03) is replaced by the word of each closure: a SALE that falls through is **cancelada**, a QUOTE that was not sold is **perdida**. **Checked** (pages opened 2026-10-06): [Method CRM](https://intercom.help/MethodCRM/en/articles/2463580-close-a-sales-opportunity) closes an opportunity as won or lost; an [Odoo module](https://apps.odoo.com/apps/modules/17.0/fal_sale_crm_lost) asks a reason when a sale order is CANCELLED (the opportunity is the one that is lost). **Not found:** a travel CRM that spells out this pair (Tern's help does not, and the Amadeus page did not open): the support is the general CRM/ERP usage, not a rule written for travel.
**What changed.** The bot: `wording.status_word` / `status_tag` / `closed_word` (by status or by type), the lists (a «Perdidas» title next to «Canceladas»), the which-one options of the change, payment, reminder and query flows, the messages of an already-closed operation («esa operación ya está perdida…») and the instruction of the composer. The action stays «cancelar» («cancela la cotización de X»): what the person SAYS is unchanged, what the bot says the result IS now differs by type (it already did: «Cancelé la venta…» / «Marqué como perdida la cotización…»). The panel: a fourth status `perdida` (a lost quote) next to `cancelada` (a cancelled sale) in the trips list, its filter, the badge, the reports (a «Perdidas» card and column) and the conversion, whose closed ones are now sold + lost + cancelled (the monthly conversion of the table too: it was still dividing by the open ones).
**Measured, real model (the router, Sonnet 5.5, ONE run, $0.052):** five of six phrases go to the cancel path: «Marca como perdida la cotización de Valerie», «Cierra la cotización de Valerie, no se vendió», «Dala por perdida la de Valerie», «Ya no se vendió la cotización de Valerie, la compró directo» and «Cancela la venta de Javier Duarte, el cliente se arrepintió» (cases cl01 to cl04 and cl06). **«Perdí la cotización de Valerie Bala» went to documents**: in Spanish «perdí» also means «I lost (misplaced) it», so the phrase is ambiguous and it was read as the document; it is left out of the set on purpose, and the person should say «dala por perdida», «no se vendió» or «cancela». **Also measured, real model, ONE run each:** the composer's answer with the new instruction, in production's path (the query agent is off) and in the agent's: `query_a_cancelled_quote_is_always_said_cancelled…` (a lost quote next to its active twin, asked as a list and in the model's own words; it now requires «perdida» and never «cancelada») ok both ($0.034 and $0.059), and the scenario of a file saved in a lost quote ok ($0.009). One phrasing each: the model may still say «cancelada» in some other answer about a lost quote; that is the thing to watch in real use.


## From the panel: an owner edits an open operation and reactivates a closed one (2026-10-06, Edgar)

**In the design, and not built until now.** This document said «only the owner reactivates it, from the panel» (rules, and adjustment 3 of 2026-09-26); on 2026-10-01 Edgar added WhatsApp as a second way. The panel never had the button, and the bot's «esa operación ya está perdida… reactivarla lo hace el dueño (desde el panel o por aquí)» promised it: fidelity, not design. Edgar then asked that owners also **edit the data of open operations** from the panel.

**What was built** (`panel_edit.py`, routes in `panel_api.py`, the form in `frontend/src/components/tabla/editar-viaje.tsx` inside the trip's drawer): `GET /api/crm/ventas/<id>/edicion` (the form's fields and values and the version), `PATCH /api/crm/ventas/<id>` (the changes) and `POST /api/crm/ventas/<id>/reactivar`. **Owners only**; staff and an administrator in «Ver como» get 403; a franchise's own door and a legacy session count as owner, as everywhere in the panel.

**No new rule, no second write path.** The write is the chat's own (`change_tools.apply_changes`, `reactivate_operation`): the closed list `FIELDS`, `parse_value` and `refusal` (required fields, a return before the departure, a commission not below the price, the pesos-only mode...) again inside the transaction, the row locked, the version compared (CMB-09) and the history of every field with who changed it (CMB-04). What the panel adds is only what a form needs:
- **The version the owner was looking at** goes back with the change; if the operation moved meanwhile (another owner, the chat) nothing is written and the form says so.
- **Money and deadlines ask for confirmation** (CMB-01): the form shows the before and the after and asks; the server does not trust the form: a risky change without `confirmado: true` is refused (409). A change that changes nothing asks nothing and records nothing.
- **A client's name shared by other sales asks its scope** (CMB-07): all of the client's sales or only this one.
- **The intent is recorded before the write**, as in the chat (decision 3).
- **A closed operation is not edited** (CMB-06): its form has no fields; only «Reactivar», with confirmation, which clears the closure reason and does NOT turn back on what cancelling turned off (reminders, followups), as in the chat.

**Declared deviations (Edgar decides).** (1) Only owners, while in the chat each person changes their own operations (CMB-05): Edgar's request. (2) The history does not say that a change came from the panel (the table has no source column). (3) The closure reason is still corrected only over WhatsApp. (4) In pesos-only mode the form does not offer the currency.

**Checked.** `test_panel_edit.py` (29 tests: who may, the version, the confirmation, the scope, each invalid value, closed operations, reactivation) and `scripts/check_panel_edit.py`, which runs the real thing in a headless browser against a throwaway local database (the owner sees Editar / Reactivar and staff does not, the form opens with the real values, a price change shows «Precio: 48000 → 52000» and writes nothing if refused, a shared client asks its scope, a stale form writes nothing, the history keeps who and what, reactivating works, and the server refuses a staff member who calls the route anyway). Not measured with the real model: nothing here calls a model.

**Completing what a past sale was saved without (2026-10-06, Edgar).** A past sale saved as already settled may have «sin dato» in the commission and the supplier (doc 06). The commission is in the commission totals of the panel and of the bot, so a sale without it left them short with no sign; the supplier is in no figure of the panel (only in the trip's drawer). The panel now says so, read only: each active sale without a commission or a supplier carries `falta_comision` / `falta_proveedor` (Viajes marks it «Falta comisión» / «Falta proveedor», and its drawer says what is missing), and Comisiones says how many active sales of its window have no commission («su monto vendido sí cuenta, pero su comisión no está en estos totales»). The owner completes them with the same **Editar** form (the supplier is a real directory entry, created like the bot does; the commission asks for confirmation as money). A closed sale is not marked. Tests: `test_panel_api.py` and `test_panel_edit.py`; `scripts/check_panel_edit.py` runs it in a browser. **Still to do (the bot's side, with the date work):** the bot's own answer to «cuánta comisión tengo» does not yet say how many sales are missing theirs.

**Closing an open operation from the panel, and the date of the operation (2026-10-06, Edgar).** The owner closes an OPEN operation from its drawer: **«Marcar como perdida»** (a quote) or **«Cancelar venta»** (a sale), with a reason from the same closed list of nine the bot asks and an optional detail, always confirmed (`POST /api/crm/ventas/<id>/cerrar`, `panel_edit.close`, the write of `change_tools.cancel_operation` with its intent recorded first and the version the owner was looking at). Owners only; staff and «Ver como» are refused. Reactivating (CAN-05) is the way back, and the reason of a closed one is still corrected over WhatsApp. **Not built: converting a quote into a sale from the panel**: it needs its own form (commission, supplier, due date or «already paid», the day the client said yes, currency) with the rules of `convert_quote`, so it is asked of the bot. The drawer now shows the date of the operation with its name («Fecha de venta» / «Fecha de la cotización», with the year, and «solo el mes» when only the month is known) and the edit form calls the field the same (it said «Fecha de la operación»). Viajes dates a QUOTE by its quote date: it used the sale date only and a quote fell to the day it was typed. Tests: `test_panel_edit.py`; `scripts/check_panel_edit.py` in a browser.

