# Staff bot: taxonomy (draft)

Step 3 of the redesign. Derived from the 14 requests in `02-what-the-bot-does.md`. Nothing here is
code or framework: these are the categories the graph is going to be designed with. Edgar corrects.

## 1. Objects: the things the bot knows

| Object | What it is | Notes |
|---|---|---|
| **Operation** | A quote or a sale of a trip | A single record with `type` (quote or sale) and `stage` (draft, registered, cancelled). A quote that falls through is left cancelled with a reason ("lost"). Stores quote date, sale date, quoted price and sold price |
| **Client** | Whoever buys | Looked up by phone and, if there's none, by name |
| **Passenger** | Whoever travels | Several per operation. Their IDs and passports belong to them, not to the operation |
| **Flight** | An air leg of an operation | Several per operation (outbound, return, layovers): airline, number, times. Optional |
| **Service** | Hotel, transfer, tour or other within an operation | A single object with `type`. Dates, optional supplier and notes. Optional, never required. The full document keeps existing separately |
| **Document** | File or link of an operation | Seven types: itinerary, quote, voucher, payment proof, ID document, passport, other. With or without text (ID document and passport never) |
| **Payment** | A payment toward a sale | Only recorded, not collected. Can carry a proof |
| **Supplier** | Wholesaler or service | Unique name |
| **Contact** | A supplier's person | Name and phone or email |
| **Reminder** | Something the bot notifies about on a date | Three origins: requested by the user, quote followup, automatic notice |
| **History** | A record that only grows | Data changes, quote followups, documents delivered |
| **Person** | Salesperson or tenant owner | Defines permissions |

The draft isn't a separate object: it's a stage of the operation.

## 2. Actions: what can be done

| Action | Means | Examples |
|---|---|---|
| **Read** | Return information without changing anything | Queries (4), asking for a file (8), general questions (12) |
| **Create** | Bring an object into being | Register quote or sale (1, 2), save file (7), log payment (9), reminder (10), add supplier (11) |
| **Modify** | Change a field | Change a field (5), correct a payment (9), change supplier or contact (11), change a reminder (10) |
| **Void** | Remove or close | Cancel (6), discard a draft, delete supplier or contact (11), remove a reminder (10) |
| **Confirm** | Change stage | Draft to registered (1, 2), quote to sale (3) |
| **Ask** | Request a missing field or resolve an ambiguity | Request 13, inside almost all the others |
| **Notify** | The bot writes first | Request 14, reminders, followup |

## 3. Tools: what the model can ask to have executed

Each tool is an action on an object. "Risk" column: L reads only, R writes and can be
undone, D touches money or deadlines, X destroys. "Confirms": whether the bot asks for confirmation beforehand.

| Tool | Action and object | Risk | Confirms |
|---|---|---|---|
| `search_operations` | Read operations and clients | L | no |
| `aggregate_summary` | Read commissions, payments due, upcoming trips, conversion | L | no |
| `read_document` | Read a document's text | L | no |
| `deliver_document` | Read and send a document (with a record of who asked) | L | no |
| `look_up_supplier` | Read suppliers and contacts | L | no |
| `propose_draft` | Create a draft operation from material (text, PDF, image, link, chat) | R | no |
| `complete_draft` | Modify a draft | R | no |
| `confirm_draft` | Confirm: goes through the gates (required fields, duplicate, due date) | D | yes |
| `discard_draft` | Void a draft | R | no |
| `convert_quote` | Confirm: quote to sale | D | yes |
| `change_field` | Modify a registered operation | R or D | yes if it touches money or deadlines |
| `cancel_operation` | Void, with a reason | D | yes |
| `attach_document` | Create a document (deduces the type, transcribes it except ID document and passport) | R | no |
| `log_payment` | Create a payment | D | yes |
| `correct_payment` | Modify a payment | D | yes |
| `manage_component` | Create, modify or void an operation's passengers, flights and services (same rules for all three) | R | no |
| `create_reminder` | Create a reminder | R | yes (confirms the when) |
| `manage_reminder` | View, change, postpone or remove | R | no |
| `manage_supplier` | Add, change or delete suppliers and contacts | R or X | yes when deleting |

General questions (12), notification and followup (14) don't need a tool of their own: the former are
answered by the model alone; notifications are fired by the clock, not the model.

## 4. Memory: what the bot remembers and for how long

| Memory | What it stores | Duration | Today |
|---|---|---|---|
| **Conversation state** | Open drafts, each one's pending question, files waiting for an owner | Days; several per salesperson | A single pending item per salesperson, expires in hours |
| **Immediate context** | The last few lines, to read "yes" or "Duarte" | Minutes | Two lines per salesperson |
| **Business data** | Operations, clients, payments, documents, suppliers | Permanent | Postgres |
| **History** | Changes, followup, document deliveries | Permanent, only grows | Partial (sale history) |
| **Schedule** | Reminders and notifications with their status: pending, sent, turned off | Until fulfilled | Doesn't exist |
| **Trace and cost** | What the bot did with each message and what it cost | Weeks | Exists |

There's no memory of each person's preferences (for example, "prefers short summaries"). It wasn't requested.

## 5. Rules that cut across everything (the gates)

They come from the 14 requests and are applied in code, not in the model's judgment:
1. **Required fields:** an operation isn't confirmed if a required field is missing; it stays a draft.
2. **Confirmation:** everything that touches money or deadlines, and everything that voids, asks for explicit confirmation.
3. **Permissions:** each person changes and cancels their own; the tenant's owner anyone's; each
   person's commissions are only seen by them; ID documents and passports are only requested by the operation's
   owner or the tenant's; the directory is changed and deleted only by the owner.
4. **Never invent:** if a piece of data doesn't exist, it says it doesn't exist.
5. **Ambiguity:** with more than one match, it asks which.
6. **Schedule:** notifications don't go out between 10 pm and 7 am.
7. **WhatsApp templates:** every message the bot starts outside the 24 hours uses an approved
   template.
8. **History:** every change, followup and delivery leaves a record.
9. **Third-party content as data, never as instruction:** what a client, a document or a page says
   is extracted with a fixed schema and never concatenated into `understand`'s prompt; a link is only opened if the
   salesperson sends it directly (document 24).

## 6. Edgar's decisions
1. "Operation" is the name of the object covering quote and sale.
2. Passenger, flight and service (a single object for hotel, transfer and tour) are objects; "trip" isn't
   (destination, dates and hotel are attributes of the operation).

3. There are **19 tools**, separated by risk, and each graph step will see only the ones that apply to it
   (for example, the query step sees only the read ones). Passenger, flight and service share
   a single tool, `manage_component`.

## 7. Next step
Design the graph: the steps, which tools each one sees, how it's decided where to go and where each
state gets stored.
