# Subgraph: payments (draft, 2026-09-26)

Request 9 (log a payment and correct it). Diagram and tables: artifact "Payments subgraph". The decisions
marked as a proposal were resolved by Claude on Edgar's delegation; they can be reverted.

## Structure
- **New payment:** `identify_sale`, `validate_sale`, `interpret_payment` (model), `validate_payment`,
  `link_proof`, `confirm_before_writing` (shared piece), `record_payment`, `compute_balance`.
- **Correct:** `identify_payment`, `interpret_payment` (the new value), confirmation with before and after,
  `correct_payment`, `compute_balance`.
- A single model node. The bot only records; it doesn't collect.

## Decisions (proposal)
1. **A new payment always asks for confirmation** (rule 1), showing amount, sale, date and the balance that
   would remain. A payment larger than the balance isn't blocked: the confirmation warns about it.
2. **The balance is computed, not stored:** the sum of current payments against the sale's price. That way it
   doesn't drift if a payment is corrected. Support: several third-party guides on accounting ledgers (Formance, Blnk, AxonOps) recommend deriving the balance from the movements instead of storing it; not an official source, and PostgreSQL sums it without trouble at this volume.
3. **Correcting doesn't edit the payment:** the original is marked as corrected and a new one is added, with
   a before-and-after history. Support: third-party guides on accounting ledgers (correct with a new
   entry instead of overwriting), not an official source. Deleting a payment doesn't go through WhatsApp.
4. **Idempotency** with a unique constraint in the database per message (Twilio's identifier): two simultaneous
   retries don't record two payments, and the second returns the first.
5. **The proof is saved with the payment, not before:** if the payment isn't confirmed, the file doesn't stay
   linked. It's saved as a document of the payment proof type.
6. **Version check when correcting:** same as in document 08.
7. **Different currency (proposal, backed by third-party accounting guides: Zoho, QuickBooks, Sage):** the payment
   stores the original amount with its currency, the equivalent in the sale's currency given by the person and, from those,
   the implied exchange rate. Exchange gains and losses aren't computed: the bot only records.
8. **Payment larger than the balance (proposal, backed by third-party accounts-receivable guides: NetSuite, Sage Intacct):**
   the excess is left as a credit balance for the client; the bot shows it as "in favor" and doesn't compute refunds.
   That's what rule 6 already says (it warns and asks for confirmation).
9. **Two pauses never in the same node:** the official documentation resumes a node's pauses in order, so
   each question (`ask_for_data`) is its own node.

## Rules of request 9 that it applies
Rule 1 always confirms; 2 the sale's currency and, if the payment comes in another, it asks for the equivalent;
3 proposes today's date and it's corrected in the summary; 4 proof linked to the payment; 5 only for sales (for a
quote it replies that it should be converted first; a cancelled one gets no payments); 6 a payment larger than the balance warns
and asks for confirmation; 7 an identical payment (amount, date and sale) asks whether it's another one; 8 correct with confirmation and
history, delete doesn't.

## Resolved questions (Edgar delegated the answer to Claude, 2026-09-26)
1. **Zero balance: the bot only says so, it doesn't change the stage or mark the sale as paid.** Same principle
   as the derived balance (decision 2): a state that's deduced from payments isn't stored separately, because it
   drifts if a payment is corrected. If the panel wants to show "paid", it computes it from the balance. Support: the
   third-party guides on deriving the balance; the reasoning of extending it to the state is our own judgment.
2. **The original amount, its currency and the equivalent are stored** (decision 7).
3. **The same proof fingerprint already linked to another payment of that sale is added to the repeat warning.** It's still
   a question ("is it another payment?", with that reason up front) and not a block: a warning that stops
   work ends up being avoided, and duplicate-payment guides warn about exactly that (third-party sources).

## Where each decision comes from (searches of 2026-09-26)
**LangChain's official documentation** (docs.langchain.com/oss/python/langchain/human-in-the-loop): the pause before
a sensitive write, with approve, edit or reject decisions, and the durable checkpointer. It supports a new
payment asking for confirmation. On resuming, the node repeats from the start, which is why `record_payment`
goes apart from the node that asks and with an idempotency key (already verified in document 05, section 4).

**Third-party guides, not official:**
- Amounts and rules are validated in code and not with the model, and on a validation error it fails
  toward the safe side (CircleCI, Dotzlaw). Supports `validate_payment` in code and the model only reading the amount.
- Accounting ledgers: don't edit or delete, correct with a new movement, and avoid duplicates with a
  unique constraint (several blogs and example repos). Supports the correction and the idempotency.

**Our own judgment, no source:** a single model node; a payment larger than the balance warning and not blocking (it's your
rule 6); leaving the stage unchanged when the balance reaches zero.

**LangGraph's official documentation** (docs.langchain.com/oss/python/langgraph/use-subgraphs): pauses inside
a subgraph bubble up to the main graph, and the subgraph inherits the checkpointer. When the subgraph's
state differs from the main one, it's invoked inside a node function. Supports subgraphs 06 to 10
asking from inside.

**Not verified:** that resuming a pause inside a subgraph works well in our case (several
subgraphs, Postgres); it goes with the test of point 13.1 of document 05 (later done, section 15 of document 05).

## Built (2026-09-30)
See document 06, "Built: the payments subgraph", for what was built, the declared extensions of sheet 11 (`action`, `settles_balance`), the permission rule, the proof of payment still unlinked, the practice consulted and the measurements.

## Addition 2026-10-01 (Edgar): "that the total be 24 thousand" (rule PAG-10)

The total paid is not stored (decision 2): it is the sum of the current payments, so it cannot be "set". When the message gives an amount to correct on a sale with several payments, the
reading says whether it is the `total`, `payment` (one) or nothing (`scope`). Nothing: the bot asks "¿$24,000 es el total pagado o el monto de un abono?". One payment: the usual path
(which one, then the correction). Total: the code computes the difference to the sum and asks which payment takes it, with the result in each option ("$23,000 → $14,000"), the most recent
first; if the total goes up, "Nuevo +$7,000" (a new payment for the difference) is also offered. The choice goes to the ordinary correction (or new payment) with its summary, before and
after, and confirmation. Never a negative adjustment (the payments stay greater than zero) and never a payment chosen by the bot. Options that would leave a payment at zero or less are not
offered; if none fits, it says so; if the payments changed since the question, nothing is proposed. Support: the design of an append-only ledger with reversals that reverses and posts again
with the same type (github.com/federicodecillia/wegrocery, PR 186), and the way Stripe handles it: payments are never edited, the adjustment is a separate act with an amount the person gives
and the refund goes to a payment that fits or fails, it does not split (docs.stripe.com/invoicing/partial-payments). A deviation from this document: the ninth path (correct the total).

### Built: the pesos really paid keep the dollars the payment covered (2026-10-04, PAG-11; `payment_flow.propose_correction`, `panel_api.py`)

**Asked by Edgar.** His sale is in dollars and he does not remember the pesos he paid, so the panel shows an ESTIMATED equivalent (document 33). When he does have the figure, telling the bot should turn «est.» into a real number, WITHOUT repeating the dollars: the payment already says them.
**Built:** correcting a payment with an amount in another currency and no equivalent now takes the equivalent from the payment itself (`payment.amount`): the dollars stay and the pesos are recorded as `original_amount` / `original_currency`, which is what a payment in another currency already stored. The summary shows both with Confirmar / Corregir (if the dollars were not the same, Corregir fixes them), and giving the same pesos again says «ese abono ya está así». The panel (`_real_pesos`, `_price_mxn`) counts the pesos of those payments as EXACT for the part they covered and estimates only the rest of the price; a sale fully paid in pesos needs no rate at all, and its figure ends in «pagados» instead of «est.».
**Measured with the real model:** «corrige el abono de Javier Duarte: pagué 280,000 pesos» works (the dollars stay, the pesos are kept: 1 of 1). **What does NOT work, and is declared:** without the word «corrige», «el abono de Javier Duarte fue de 280,000 pesos» is read as a NEW payment (it asks the equivalent), «los 15,988 de Javier Duarte fueron 280,000 pesos» gets «No estoy seguro», and «lo de Javier Duarte fue en pesos, 280,000» was read by the router as a CHANGE of the sale (currency pesos, price 280,000 USD): it asked before writing, but it is the wrong request. The cause is the one of the other failures: the router does not see that the sale already has a payment. The agent for registration and payments (document 06, plan B) is where it belongs; until then the phrase must say «corrige el abono».

## Experiment: payments read by an agent (2026-10-05, `payment_agent.py`, off unless `PAYMENT_AGENT=1`)

**What it is.** The payments path (request 9) read by an agent instead of `interpret_payment`, built like the change agent (document 06): ONE decision per turn with three terminal tools, `propose(reading)`, `ask(reading, question)` (the agent WRITES the question; the code stores it with what was already read, `payment_flow._ask_data`, and its answer is read alone with it in front) and `reply(text)`; model: Sonnet (the register model). **What stays in code, unchanged:** the amount's words must be in the message, «liquidó» needs its stems, a payment in another currency asks for the equivalent, a future date is asked, the confirmation shows the balance after, the version is compared at the write, deleting a payment stays refused (PAG-08). **Why:** with the fixed reading «Norma abonó 10 mil en septiembre» drops the month (a date with no day) and proposes the payment for TODAY without asking (PAG-03); the agent asks the day.
**A first version was a fallback, and it was dropped.** It ran only when an answer to a payment question gave the fixed reading nothing to use. With the real model it almost never ran: the router (`classify_request`) sent those replies elsewhere (a new payment, or «No estoy seguro») before they reached payments, so the fallback was unreachable. The reading is what every payment message passes through, hence the agent takes the reading.
**Measured, real model (Sonnet), one run of 7 scenarios, $0.166:** the new scenario (a month with no day is asked, the amount is kept, «el 15» is read alone with the question in front, only the tap writes) **1 of 1**; six existing scenarios (a plain payment, a bare «abonó» does not take the balance, yesterday's payment is corrected, a reply completes the payment, a relative ask, the pesos kept with the dollars) **5 of 6**. The miss, `pay_a_relative_ask_is_answered_once…`, was the ROUTER answering «Tengo varias cosas pendientes contigo» (unsure whether «Quitale 2 mil» answers the open question), not the agent; repeated: **agent 1 of 1 (the second run was cut by the spend cap), fixed path 2 of 2**. Free: 8 new tests; payment, turn and answer suites 503 passed.
**Not decided (on record):** whether the router's «unsure» on that scenario is variance (the router is known to change between identical runs) or whether the question the agent leaves open reads differently to it; one more run of that scenario, three times with the agent, would say (about $0.2). Cost per payment message with the agent is higher (that scenario: $0.071 against $0.045). **State: merged code is OFF; not enabled.**
**Follow-up measurement, same day ($0.217): `pay_a_relative_ask_is_answered_once…` three more times with the agent: 3 of 3.** Over all the runs of that scenario the agent is 4 of 5 (fixed path 2 of 2); the one miss was the router's «unsure», which this router is known to give on identical runs, so it is not attributed to the agent. The agent costs more per payment message ($0.072 against $0.045 in that scenario). **Decision:** merged OFF (PR #368); enabling it is Edgar's, with the facts above: the new scenario and the existing ones pass, there is no failure of payments in real chats to fix yet, and the case it closes (a month with no day proposed for TODAY without asking) is real but not seen in use.
