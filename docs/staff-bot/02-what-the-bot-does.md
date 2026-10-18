# Staff bot: what it does

Step 2 of the redesign. A plain-language list of what the salesperson asks the bot for and what
the bot does on its own. Agreed with Edgar; the details of each point are being filled in.

## What the salesperson asks the bot for

1. **Register a quote.** Sends a PDF, a screenshot, a link or a chat about something not sold yet.
   It demands almost no data (client, destination, maybe price); what matters is the follow-up.
2. **Register a sale.** The same but already sold. Requires price, commission and payment due
   date, because there's money and a wholesaler deadline.
3. **Convert a quote into a sale.** "Javier accepted."
4. **Query.** "What time does Javier leave?", "how much commission do I have so far?", "which payments are due?"
   Includes aggregate queries (commissions, payments due, upcoming trips), also over WhatsApp.
5. **Change a field** of a sale or quote. "Set the departure on the 20th."
6. **Cancel a sale**, with a reason.
7. **Save a file to a sale.** Itinerary, voucher, link.
8. **Ask for a file back.** "Send me Javier's itinerary."
9. **Log a payment.** "Javier paid 5 thousand."
10. **Set a reminder**, with or without a sale. "Remind me on Friday to collect from Javier" (with a sale)
    or "remind me to call the wholesaler tomorrow" (standalone).
11. **Supplier directory.** Add, query, change and delete a supplier.
    Each supplier has a name and several contact people; each person has a name and, depending on the case,
    phone, email or both (not always both). Notes come later.
    The initial load is delivered by Edgar and done once.
12. **General industry questions and sales tips.** The model answers them from its general
    knowledge, with no knowledge base of its own for now. Limit: legal, tax and supplier-specific matters
    aren't answered from memory (it says it doesn't know or that it needs to be checked).

## What the bot does on its own

13. **Ask** when something's missing and understand the short reply ("Duarte", "yes").
14. **Notify** about payments coming due, wholesaler deadlines and upcoming trips.

## Decisions made

- Registering a quote and registering a sale are different requests.
- Deleting documents does **not** go through WhatsApp (only the panel): it's irreversible and the bot has already
  misinterpreted loose phrases several times.
- Deleting a supplier **does** go through WhatsApp. Sales that already mention it keep the supplier's name
  and its contact person's, even though the supplier is no longer in the directory.
- Automatic notifications and reminders enter the scope; both force the bot to write
  without having been sent anything.

- Converting a quote into a sale is **the same record** changing type. It keeps its
  documents and creates no duplicates.
- An accepted quote **counts as converted** in reports and stops counting as an open
  quote (that's what a conversion rate measures). Consequence for the data design: the record
  must store when it was a quote and when it became a sale, to compute conversion per period.

- When a required field is missing, the bot **does not register**: the sale or quote stays as a
  draft and the bot asks for what's missing. There are no registered "incomplete" sales.
  Design consequence: several drafts at once per salesperson, valid for days (today there's just one
  and it expires in hours), and being able to resume one with "continue Javier's."
- A quote requires a primary passenger with last name, destination, departure and return dates, and price. **DEVIATION (Edgar, 2026-10-18): a quote also requires its commission (the amount, in the price's currency).** Why: when the quote becomes a sale the agent would have to go and find the commission later, from wherever the quote came; when quoting it is at hand. A sale that was a quote does not ask for it again. There is no «no me acuerdo» for a quote (that escape stays only for a closed-history sale). A quote registered before this date, with no commission, keeps working and is asked for it when it becomes a sale, as before; editing it does not force a commission, but clearing one that it has is refused.
- A sale requires a primary passenger with last name, destination, departure date, price, currency (asked if not
  stated: Edgar, 2026-09-30), commission, supplier and payment due date (**DEVIATION (Edgar, 2026-10-05): a sale said to be already paid has no due date: it is not asked and the sale is saved without one; if its trip already happened the commission and the supplier may also be «sin dato» when the person does not remember them (document 06)**). The rest is optional. **DEVIATION (Edgar, 2026-09-29): the supplier may be just the name typed; a sale adds it to the directory when it is written (document 06).**
- When converting a quote into a sale, the bot only asks for the fields missing to meet the
  sale's rules, and the record stays a draft until it has them.
- ~~A client who only asks for a price, with no exact dates, is **left out**~~ **Superseded (Edgar, 2026-09-30):** such a message stays a draft and the bot keeps asking for the dates.

- Quote followup: automatic. On registering it, the bot sets a followup date
  (proposed: 3 days, adjustable per tenant) and that day writes to the salesperson with three outcomes:
  still interested (postponed), accepted (converted to a sale) or fell through (closed as lost, with a
  reason). At most three notices; then it asks whether to close it.
- Each reply to the notice is saved as a dated line in a **followup history**, not in the current
  notes field (a single text that gets overwritten).
- A quote that falls through is closed as lost, with a reason, and counts as such in conversion.

- Query (request 4), four kinds: about a sale or quote, search or list, about a
  document's content, and aggregate. Rules: with more than one match the bot asks which one by
  showing two or three data points; if the data doesn't exist it says "I don't have that data" and offers to ask for it, never
  inventing it; lists show at most 5 and offer to see more; a person sees the operations they registered
  and only edits their own, and each person's commissions are only seen by them and the owner sees them all.
  **Changed 2026-10-08 (Edgar, document 44):** this used to say «everyone sees all the tenant's sales». Now a staff member sees only their own
  operations unless the franchise owner turns on «see all», and sees the franchise's commissions only if the owner turns on «see commissions».

- Sale date (and quote date): it's the day it was made, not the day it was entered. The bot
  proposes it (the document's if it has one; otherwise, today) and shows it inside the confirmation summary
  so it can be corrected right there. It's editable later. Today it sets today's date without showing it.

- Changing a field (request 5), seven rules: (1) money or deadline fields ask for confirmation
  and the rest are applied and reported; (2) required fields can't be left empty, only changed;
  (3) only the folio and the stage are fixed, the sale date can be changed; (4) every change is recorded in a
  history with who, when and the previous value; (5) each person changes their own and the tenant's
  owner changes anyone's; (6) a cancelled sale isn't edited, **except the cancellation reason**, which can be corrected and
  goes into the history; changing it to or from "data entry error" asks for confirmation because it changes the reports
  (decision of 26-Sep after seeing three reason corrections in 4 days of real use); (7) when changing the client's
  data the bot asks whether it applies to all their sales or just this one.

- Cancelling (request 6): (1) the reason is mandatory and chosen from a numbered list; (2) the bot
  asks for confirmation with buttons before cancelling; (3) if there are payments, it mentions them and only records, it doesn't
  compute refunds; (4) each person cancels their own and the tenant's owner anyone's;
  (5) **reactivating is only done by the franchise owner, from the panel or over WhatsApp with confirmation (decided by Edgar, 2026-10-01; this line used to say "from the panel, not over WhatsApp")**; anyone else who asks gets told it is the owner's; the older text follows: if someone asks for it over WhatsApp the bot
  explains it and offers to notify the owner (there were three such requests in 4 days; review after use whether it's worth letting
  the owner do it over WhatsApp with confirmation); asking to "delete" or "erase" an operation is treated as
  cancelling: the bot explains it isn't deleted so the history stays, and continues with the reason; (6) on cancelling,
  reminders and followups get turned off and the documents are kept. "Data entry error" stays as it is today: it doesn't
  count in reports and the sale stays visible in the list.

- Saving a file (request 7): the **document type is mandatory** because the file is asked for
  back by its type. The bot deduces it (from the document, the file name and the message) and if it isn't
  sure it asks. List of types: itinerary, quote, voucher (confirms a booked
  service), payment proof (proof of a payment), ID document, passport and other. Voucher and payment proof are kept
  separate.
  ID document and passport are saved and can be asked for back, but they're **not transcribed** nor
  used to answer questions (personal data). The other types are transcribed.
  If a type with several files is asked for: vouchers are shown to choose from; for itineraries the most
  recent is sent and it's noted that there are more.

- Saving a file, six rules: (1) if the message or the file name says whose it is, it's
  saved directly and the bot confirms; (2) if it doesn't know which one, it asks and keeps the file waiting,
  a short reply resolves it; (3) with two candidates, it asks which; (4) the PDF is read and its text is saved
  (except ID document and passport), and if it can't be read it's saved anyway and the person is told;
  (5) a link is saved as a link and with its page's text; (6) the same file twice says
  "already had it" and isn't duplicated.

- Asking for a file back (request 8), six rules: (1) it's delivered as a WhatsApp attachment, and if
  it's a link the link is sent; (2) if there's none of that type, the bot says so and offers to say which documents
  it does have; (3) with several: vouchers to choose from, itineraries the most recent with a note; (4) if it's too
  heavy for WhatsApp (about 16 MB, to be confirmed) a download link is sent; (5) anyone in the
  tenant asks for documents from any sale, except ID documents and passports, which only the
  sale's owner or the tenant's owner can ask for; (6) each document delivered leaves a record of
  who asked and when.

- Logging a payment (request 9), ten rules (the ninth and tenth are below); the bot only records, it doesn't collect: (1) it always confirms
  amount and sale before saving; (2) the currency is the sale's and, if the payment comes in another, it asks
  for its equivalent; (3) it proposes the payment date (today) and it's corrected in the summary; (4) a proof
  sent along with the payment is saved as a payment-proof document tied to that payment;
  (5) only for sales: for a quote it replies that it should be converted first, and a cancelled sale doesn't
  accept payments; (6) a payment larger than the balance warns and asks for confirmation, it isn't blocked; (7) an identical payment
  (amount, date and sale) asks whether it's another one; (8) correcting a payment is allowed with confirmation and
  history, and deleting it isn't done over WhatsApp; (9) the balance is computed from the current payments; (10) **added 2026-10-01 (Edgar):** when someone gives an amount to
  correct on a sale with several payments and does not say whether it is the total paid or one payment, the bot asks; if it is the total, the code computes the difference and the person
  chooses which payment takes it (or a new payment, if the total goes up); it is always an ordinary correction or a new payment with confirmation, never an adjustment entry.

- Setting a reminder (request 10), eight rules: (1) it always confirms how it understood the when;
  (2) default time 9:00 am Mexico time; (3) if the date already passed or is ambiguous, it asks;
  (4) with a sale, the notice includes it; (5) it's only for whoever asks for it; (6) viewing, changing and removing
  reminders also over WhatsApp; (7) it never notifies between 10 pm and 7 am, it waits until
  8 am; (8) when notifying it offers the "Done" and "Postpone" buttons.

- Supplier directory (request 11), eight rules: (1) the supplier's name is unique and if one
  identical or similar already exists the bot warns and asks whether it's the same; (2) each contact carries a name and
  at least a phone or an email; (3) a supplier can be left with no contacts; (4) it's queried by
  supplier or by person and, with several matches, it asks which; (5) deleting a supplier or a
  contact asks for confirmation with buttons and sales keep the names; (6) everyone queries and
  adds, and only the tenant's owner changes and deletes; (7) the initial load is done once,
  outside the chat, with duplicate checking and a report of what went in; (8) when registering a sale
  the supplier is chosen from the directory and, if it doesn't exist, the bot offers to add it.

- General questions and sales tips (request 12), six rules: (1) short answers;
  (2) legal, tax and supplier-specific matters aren't answered from memory, it says it isn't
  known for certain and offers the supplier's contact; (3) it notes when it's a general recommendation;
  (4) a question about a specific sale is treated as a query; (5) it never invents prices, rates,
  dates or schedules; (6) topics unrelated to the work are politely turned down.

- Asking and understanding the short reply (request 13), eight rules: (1) each question stays tied
  to its draft or task and the short reply is read against the last question; (2) with several
  drafts, the question says which one it's about; (3) if the reply could belong to another draft, the bot
  asks which instead of guessing; (4) one question per turn, combining what's missing; (5) a
  "no" or a "wait" never confirms, confirming requires a clear yes or the button; (6) if the user changes
  the subject, the new thing is handled and the draft is left waiting; (7) drafts with no reply: reminder
  at 1 day and at 3 days, and at 7 days a notice that it's being discarded (numbers proposed by Claude, to be
  confirmed in use); (8) when it doesn't understand, it says so and offers options instead of repeating the summary (updated 2026-10-03: the options are THE SAME list of what the bot does as the greeting's, one item per line: `wording.CAPABILITIES`; Edgar: "es nuestra carta de presentación", every time the bot says what it can do it looks the same; it first existed only in the greeting and the "no entendí" kept a prose version, found in a real chat); (9) a greeting (updated 2026-10-02, document 34 C: it also says what it reads and offers the exported-chat upload as a button and as the word «zip») isn't a
  request: it gets a short introduction with three examples of what it can do (decision of 26-Sep).

- The bot's own notifications (request 14), eight rules: (1) it notifies about payments coming due, upcoming
  departure and quote followup; (2) payment due date: 7 days, 3 days and 1 day before; trip:
  3 days before departure (numbers proposed by Claude); (3) to the sale's owner and, if the payment
  is overdue without being recorded, also to the tenant's owner; (4) if it's already paid or cancelled, it doesn't
  notify; (5) "Log payment" and "Understood" buttons; (6) several notices on the same day are merged into a
  single message; (7) never at night, sending happens at 9 am Mexico time; (8) if the due date passed
  with no payment, it notifies every day for three days and then asks whether to cancel the sale.

## Technical constraints for the graph-design stage

- **Bot-initiated messages** (notifications, reminders, followup): WhatsApp only lets the bot
  write first, outside the 24 hours since the salesperson's last message, with **templates
  approved by Meta**; free text can't be sent. Each notification type needs its own template.
  Affects requests 10 and 14 and quote followup. To be decided when designing the nodes.

## Pending

- The 14 requests have their required data, their risks and their rules agreed. Next
  step: derive from there the taxonomy of objects, tools, actions and memory.
- Who can do what: today only the owner edits others' sales.
- Whatever gets discovered with use.

**Update 2026-10-03 (Edgar, after a real chat; rule CAN-09):** an operation that is cancelled is ALWAYS listed as cancelled ("cancelada"), and that includes a quote that was lost: the person does not see two words for one thing. The status stays `lost` underneath (conversion counts it as lost); only what the person reads changes, in the lists built by code, in the "which one?" options and in the model's own answers (a prompt rule). The sentences of the act itself ("Marqué como perdida la cotización", "estaba perdida por") are unchanged: a decision of Edgar if he wants those too. An operation with no folio (recorded before the folio counter of 2026-09-29) is listed "sin folio", never "folio None".

**Update 2026-10-03 (Edgar: "cada vez que la mencione por cualquier motivo"; CAN-09 extended):** every message that NAMES an operation says it is cancelled when it is, not only the lists. One function names an operation for the person (`wording.describe_operation(client, destination, status)`, with `status_tag`): documents saved, handed over and listed, the options of "¿de quién es este archivo?" and "¿cuál?" of documents, reminders and queries. **Not touched, on purpose:** the flows that already refuse a cancelled operation with their own reason (a payment, a change, a conversion: PAG-05, CMB, CNV), the notices (only active operations get them), and what the MODEL is shown (the candidate list of documents carries no status: changing it would need a new measurement and new recordings). **Also fixed here:** the messages of documents said "la venta" for every operation, a quote included ("Guardé el itinerario en la venta de Julián Rivas Carmona a Japón", a quote); they now say the type of the operation. The sentences of the act of cancelling ("Marqué como perdida la cotización") are unchanged: Edgar said "perdida o cancelada, lo que sea".
