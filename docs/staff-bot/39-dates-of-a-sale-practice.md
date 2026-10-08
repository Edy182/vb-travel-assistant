# 39. The dates of a sale and a quote: what the practice says and where the bot stands (2026-10-06)

**Why.** Edgar asked what happens when the day a sale was made is not said (is it today, is it asked, only when the trip already happened, only the month when it did) and asked for the best practice «para resolver todo ese revoltijo». This document is the research and a proposal. **Nothing is changed by it:** the choice at the end is Edgar's (it touches what the bot asks and, for one option, the database).

## What the bot does today (read in the code, 2026-10-06; not measured with a model today)

| Case | The date | Asked? |
|---|---|---|
| A QUOTE | `quote_date` = the day said, else today | Never |
| A SALE of a trip still to come | `sale_date` = the day said, else today (`write_operation`: `data.operation_date or today`) | No |
| A SALE of a trip that already happened, day not said | asked: «¿Qué día se vendió?», with «El viaje ya ocurrió, así que la venta no fue de hoy.» (`register_flow.advance`, REG-20) | Yes |
| Converting a quote into a sale | today («today's by nature») | No |

When asked, the answer may be a full day, **only the month** (kept as the first of the month with `sale_date_precision = 'month'`, shown «mes aproximado»; it must not be in the future nor more than three years back) or «no me acuerdo» (`settle_sale_date`: the month of the trip, stored as `'month'`). The summary always shows the date. An owner can now correct it from the panel (`operation_date` is an editable field). The reports and the panel's «Última operación» use the booking day: sale date, else quote date, else the day of registration.

Around a past sale there are five more special cases (doc 06): the due date is optional when it is paid, the commission and the supplier may be «sin dato», the payment is written with the sale and dated that day or the first of its month, `settled_on_registration` marks the exceptions, and the question «¿la venta ya está liquidada?».

## Sources (pages opened 2026-10-06)

- Martin Fowler, [Bitemporal History](https://martinfowler.com/articles/bitemporal-history.html).
- Library of Congress, [Extended Date/Time Format (EDTF)](https://www.loc.gov/standards/datetime/).
- Tern (a travel CRM), [Import historical trips to contacts](https://help.tern.travel/en/articles/9966991-import-historical-trips-to-contacts).
- ERPNext, [Accounting migration overview](https://docs.frappe.io/erpnext/accounting-migration-overview).
- Nielsen Norman Group, [The EAS framework for simplifying forms](https://www.nngroup.com/articles/eas-framework-simplify-forms/) (on defaults).
- Google Cloud, [slot-filling pattern](https://cdn.jsdelivr.net/gh/GoogleCloudPlatform/cxas-scrapi@main/docs/patterns/slot-filling.md): thin on defaults; it says a value awaiting confirmation (readback) is kept apart from a filled one.
- A bookkeeping guide for travel advisors ([beancount.io](https://beancount.io/blog/2026/06/03/independent-travel-advisor-host-agency-bookkeeping-asc-606-commission-recognition-iata-clia-section-274-fam-trip-seller-of-travel-bond-multi-state-nexus-asta-revenue-per-booking-kpi-guide)): a third-party blog, not a standard.
- Opened and **not used** because they do not apply: Salesforce's article on the Close Date (it is the EXPECTED close of a pipeline deal, not the date a sale was made) and the Specify forum on partial dates (it concerns a month and day with no year).

## What the practice says

1. **Two clocks.** Fowler: «actual time» (what really happened) and «record time» (when we learned it) are different, and a backdated entry is exactly where they part. His advice is to avoid the complexity where possible: record facts when they happen, correct before anything depends on them, and keep an event history when retroactive corrections are unavoidable. *The bot keeps `created_at` apart from the sale date and has `history`: it matches.*
2. **A date with its precision, never an invented day.** EDTF gives reduced precision (`1985-04` is April 1985) and a separate mark for approximate (`2004-06~`). *The bot stores the first of the month plus `'month'`: it matches the first idea. It does NOT keep the second: a month the person SAID and a month the bot GUESSED from the trip («no me acuerdo») are both `'month'` and cannot be told apart later.*
3. **Defaults.** NN/g: a default helps when it is what most people want; «users rarely change defaults» and a poorly chosen one «leads to errors». The slot-filling pattern keeps a value awaiting confirmation apart from a filled one. *Today as the sale date is the right default for a sale made now, and it is shown in the summary; it is wrong for a sale made weeks ago of a trip still ahead, and people tend to accept what is shown.*
4. **History is not a transaction.** Tern separates a full booking (a booking date, feeds the sales and commission reports) from a «historical trip», «a "shell" record» that is «only used as a reference point» and does not feed the reports; for a trip still to come it says to build it out fully, and for revenue it points to importing historical BOOKINGS instead. ERPNext: «not a project to recreate every screen and transaction»; leave closed history in the old system and bring what is still open, asking «will someone need this record to complete work after cutover?». *The bot did the opposite: it forces old sales through the same strict model and adds an exception for each missing fact.*
5. **Which date a report uses is a decision, not a fact.** The bookkeeping guide: under accrual the commission is earned at departure, on a cash basis at receipt, and the booking is only a memo. **The guide does NOT say what to use for «what was sold this month»; it names the departure as the trigger for revenue and sales tracking.** Which date answers which question is therefore ours to decide: «what was sold» is by the sale date (the sales CRMs: Pipedrive places a won deal by its won time; Tern requires a booking date for what counts in its reports), «what commission will arrive» is by the trip or the receipt (accounting, and a reservation system's help that calculates an agent's commission by the departure date). *Edgar's decision (2026-09-24) is the booking date for the franchise's reports; this does not reopen it, but the panel's «Comisiones» is then «commission of what was sold in the month», not «commission earned».*

## Where the bot falls short (each one verified)

- **G1.** A sale made long ago of a trip still ahead is dated TODAY without asking (declared in doc 06 as REG-06's remaining case). It lands in the wrong month of the reports until someone corrects it.
- **G2.** A guessed month and a said month are stored the same.
- **G3.** What the bot does depends on four conditions (type, trip past or future, conversion, whether the day was said): hard to predict, which is what was asked.
- **G4.** Five exceptions around past sales, several declared as limits in doc 06 («a sale marked settled with no commission is invisible to commission totals», «the payment date is never a real day of payment»).

## The decision, and what I recommend

**One question decides the rest: do the OLD sales have to count in the sales and commission reports, or are they only the client's history?**

- **They must count.** Keep the model (it is the practice's own: a date and its precision). Then: (1) say the rule in one sentence in the bot's help and in the summary line («Fecha de venta: hoy», «…: 10 sep, la que dijiste», «sep, aproximado»); (2) store «approximate» apart from «said» (a new value in `sale_date_precision`, a migration); (3) accept G1 as a known, cheap error (an owner corrects the day in the panel and the reports are computed live, so the correction is immediate), or close it by asking the day whenever a sale is also said to be already paid. Small.
- **Only history.** Add a «historical trip» like Tern's: client, destination, dates, optionally the price; no sale date, no commission, no supplier, outside the reports. It removes most of G4 and the month/«no me acuerdo» machinery for old sales. Larger: a new kind of record, its screens and filters, and the database.

**My pick:** the first, unless Edgar says the old sales are only for reference. It is the smaller change, it keeps what Gisela already registered countable, and the second option throws away numbers she may want. The honest cost of the first: G1 stays possible and the exceptions of G4 stay in the code.

## Limits of this research

Tern and ERPNext are products with their own models, not standards; the bookkeeping guide is a third-party blog; the NN/g and slot-filling pages say little about dates in particular. Nothing here measured how often G1 happens in the real chats: that is a query on the production data (Edgar runs those), counting sales whose `sale_date` equals the day of registration and that have a payment dated earlier.

## Addendum: what the companies in this business do with a client's history (pages opened 2026-10-06, later the same day)

**The question (Edgar):** do they let a client upload history that COUNTS in the metrics, or do they say the metrics start the day the client joined?

**It is not one or the other: there are three patterns, and the closest vendor uses two of them.**

1. **Tern (a travel back office, the closest to this product) has two doors.** (a) «Historical trips»: «a "shell" record», «only used as a reference point», they «will not automatically feed into Tern sales and commission reporting» ([import historical trips](https://help.tern.travel/en/articles/9966991-import-historical-trips-to-contacts)); a trip still to come is built out fully. (b) «Import historical bookings», a separate feature: only an agency owner or administrator, a **one-time** import («specifically meant for importing historical data, not an ongoing import», «capped … to 3 per agency»), and the imported bookings «power Tern reports just like any other booking» (historical sales numbers, received and expected commission) ([import agency bookings](https://help.tern.travel/en/articles/9921402-import-agency-bookings-into-tern)). **A booking date is required** («the date the booking was marked "booked"»). So history counts, but through a controlled bulk load with a real date, never one record at a time through the daily flow, and what has no real booking date is a reference only.
2. **Accounting and ERP software start from a cut-over date.** Intuit: «Most businesses choose to start tracking accounts from the beginning of the year»; «you don't need to enter anything that cleared the account before that date», and adding it anyway «you'll count your money twice» ([opening balances](https://quickbooks.intuit.com/learn-support/en-us/help-article/bank-deposits/enter-opening-balance-account-quickbooks-online/L7NcxTbuu_US_en_US)). ERPNext: the migration «is not a project to recreate every … transaction»; bring what is still open and ask «will someone need this record to complete work … after cutover?» (opened earlier in this document).
3. **Sales CRMs place a deal by its real won date.** Pipedrive: won deals «are shown by the won time», open ones by the expected close date ([revenue forecast](https://support.pipedrive.com/en/article/insights-reports-revenue-forecast)), so an imported deal with a real won date lands in the right period. CRM migration advice is to be selective: «do history records over five years old need to be in the new system?» ([CRM Switch](https://crmswitch.com/data-migration/8-crm-data-migration-best-practices/)). HubSpot's revenue page was opened and does not say how a past close date is treated: not used.

**Not found.** No travel vendor that says in its public help «your metrics start the day you join» (a targeted search returned nothing). The «start from a date» rule is the accounting software's, not the travel vendors'. Travefy's commission and bookings pages and a second Tern page returned 404 or only marketing text: not used. Tern's pages are one vendor's design, not a standard.

**What it changes.** The common thread is **a real date is what lets a record count**, and the **daily flow is not the tool for history**: Tern requires the booking date for what counts and keeps the rest as reference; none of these products invents a date. Our «no me acuerdo» does invent one (the month of the trip, stored as `'month'`) and it flows into the reports. The two options of this document are then not exclusive:

- **A+ (my updated pick).** Keep counting the old sales that have a date (a day, or the month the person says). A past sale whose date nobody remembers is **not counted**: it is saved as a reference record (no sale date in the reports) instead of being given the trip's month. That removes the invented month, answers G2 without a new «approximate» value and removes the proxy rule of `settle_sale_date`. Cost: a way to mark a sale as reference and excluding it from the reports and the conversion; a migration (the database), so it needs Edgar's OK.
- **B** stays as the larger alternative (a historical record kind for everything old).
- **A** as it is stays valid if G2 (an invented month) is accepted as a known limit.

**Correction and decision (2026-10-06, Edgar).** The sentence about the bookkeeping guide in point 5 attributed to it that the booking date is the production of the month; it does not say so (fixed above). Edgar then stated the question the reports must answer: **how much was sold each month**. That is the sale date, which the panel already uses for the sold amounts, the conversion and the commissions of what was sold (the «Comisiones» screen answers «what commission did my sales of the month generate», not «what arrives this month»). What follows is that a sale's date matters for the metric that matters most, so an invented date (the month of the trip, which is always the same or later than the real month of the sale) is not neutral: it moves sold amounts to a later month.

## Decision taken (2026-10-06, Edgar) and where it was built

After the research above Edgar chose: the day is **asked always** (quote, sale and conversion) and **at least the month is required**; «no me acuerdo» is not accepted; a month alone is stored as a month. It is neither option A nor B of this document: it keeps what counts in the reports (A) and removes the made-up month (the point of A+) without a «sin fecha» state or a migration, because a sale can no longer lack a date. Built and measured as REG-21 in document 06 (section «The day is always asked, and at least the month is required»), with what was not measured. The asks of this document that remain open: the bot's own «cuánta comisión tengo» does not warn about the sales without commission (the panel does, document 08); a «Hoy» button; and a deterministic date parser.

## A date of sale or quote is never in the future (2026-10-08)

Real chat (2026-10-07): «cambia la fecha de venta de Javier Duarte al 6 de enero», said in October, became **6 ene 2027**; reports count a sale by its booking day, so «Este año» left it out ($310,820 of sales and $20,500 of commission missing from the panel). Cause: the change path accepted a date after today (registering already refuses it, REG-21), and the reader resolves a day with no year to the NEXT one, which is right for a departure and wrong for something that already happened. Fixed in two places, both deterministic: `change_tools.refusal`, the one check chat, change agent and panel go through, refuses a sale or quote date after today in the franchise's time zone (`OperationForChange.today`, from the database); and `settle_year`, in the chat path, moves a day and month said with no year to the latest such day that is not in the future (only one year back, and only when the person said no year). A date said with its year, or farther in the future, is refused with its reason. Tests: the refusal, the settled year (fails without `settle_year`) and the refused 2099; one real-model scenario, 4 of 4 with the change agent on Sonnet as in production (the Haiku fixed path, which production does not use, passes 3 of 5: the reader sometimes returns no value for a date, the old flakiness of the change reader). **Data to fix by hand:** the sale of Javier Duarte keeps 6 ene 2027 until someone corrects it.
