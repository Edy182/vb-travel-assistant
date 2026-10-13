# Staff bot v2 data model (from-scratch draft, 2026-09-26)

This document replaces an earlier draft that started from the current tables and asked for "additive changes only." That
starting point biased the design: every decision got justified by what `db.py` already had. Here it's done the other way
around. First the requirements from documents 02 to 18 (the redesign spec) come out, then an ideal schema from those, and
only at the end is `db.py` looked at as raw material: what to reuse and what not to. Decisions marked as proposed were
resolved by Claude on Edgar's delegation; they can be reverted. What couldn't be resolved by reading carries
`[NEEDS CLARIFICATION]`.

## Scope
In scope: the information bot v2 creates, reads or changes: operations (quotes and sales), their details, payments,
documents, suppliers and contacts, notifications, drafts and the message queues. **Out of scope**: franchise identity and
billing (`tenants`, `vendedores` access), and the old scraping code (`conversations`, `price_history`, `error_log`), which
the 2026-09-22 pivot left in the backlog. `tenants` and `vendedores` only get columns added to them.

## Governing requirements
1. An operation is **a quote or a sale** and they're the same record: converting one changes the type and keeps the
   quoted price (doc 02).
2. **Required fields depend on the type:** a quote needs a primary passenger with a last name, destination, dates and
   price; a sale additionally needs commission, a supplier and a payment due date (docs 02 and 06).
3. **Several drafts can exist at once and last for days**, with data still missing (docs 05, 06, 15).
4. **Nothing is written half-done and everything can be repeated without duplicating** (idempotency): one transaction per
   write, a unique key per message (doc 05).
5. **Payments are never edited or deleted**, only corrected; the balance is computed (doc 10).
6. **Changes with version control**, a before/after history, and a history of the intent before executing (docs 08, 14).
7. **Files that wait for an owner**, no duplicates, with sensitive documents that are neither transcribed nor read
   (doc 09).
8. **Suppliers and contacts with soft delete;** operations keep the supplier's and the contact's name from when they were
   registered (doc 12).
9. **Notifications**: requested and automatic reminders, with a time and a zone, claimed atomically, without duplicating
   (docs 11, 17).
10. **One franchise never sees another's data** (docs 07, 13); a sale's four dates (booking, departure, payment due) and
    reports by booking are business requirements, not implementation details.
11. **Inbox and outbox** with atomic claiming, retries and a dead-letter queue (docs 05, 16).
12. **Model spend is measured per tenant and per call** so caps can be set (doc 18).

## Proposed schema
Every table carries `id`, `tenant_id INTEGER NOT NULL REFERENCES tenants(id)`, `created_at` and, if it changes,
`updated_at`.

### Core
**`clients`**: `name`, `phone_e164`, `email`; unique `(tenant_id, phone_e164)` when there's a phone.

**`operations`** (quotes and sales)
| Column | Detail |
|---|---|
| `folio_number` | Sequential per tenant; unique `(tenant_id, folio_number)` |
| `type` | `'quote'` or `'sale'` |
| `status` | `'active'`, `'cancelled'` or `'lost'`; `lost` only for quotes and `cancelled` only for sales (constraint) |
| `client_id`, `vendedor_id` | Primary passenger and owner of the operation (salesperson) |
| `destination`, `departure_city`, `hotel`, `hotel_category` | Text |
| `quote_date`, `sale_date`, `departure_date`, `return_date`, `payment_due_date` | `DATE`; `sale_date` is the booking date and drives the reports |
| `adults`, `children`, `children_ages` | Counts; the detail goes in `passengers` |
| `quoted_price`, `sale_price`, `cost`, `commission`, `currency` | `NUMERIC(12,2)` and the operation's currency |
| `supplier_id`, `contact_id` | References into the directory, plus `supplier_name` and `contact_name` as a copy taken at registration time |
| `booking_number`, `notes` | Text |
| `closure_reason`, `closure_detail` | Why it fell through or got cancelled, from a fixed list; "data entry error" doesn't count in reports |
| `version` | `INTEGER NOT NULL DEFAULT 1`; increases on every change |
Integrity constraints, possible because only confirmed records land here: `CHECK (type = 'quote' OR settled_on_registration OR (commission IS NOT NULL AND supplier_id IS NOT NULL AND payment_due_date IS NOT NULL))` (2026-10-05: `settled_on_registration` marks a sale of a past trip registered as already paid, which may lack the three; document 06)
and `CHECK (return_date IS NULL OR return_date >= departure_date)`. Reports by `sale_date`, never by `created_at` alone.

**`drafts`** (what the bot builds before confirming)
`vendedor_id`, `goal` (quote, sale or conversion), `operation_id` (if it's a conversion), `payload JSONB` (what's been understood so far), `doubts JSONB`
(each doubtful field with its evidence snippet, doc 06), `material JSONB` (files, original text, source; **emptied when the draft closes or expires, 2026-10-02, document 34 D10; while the draft is open its `files` key lists the pending documents that hold the source files**), `status` (open, confirmed, discarded,
expired), `resulting_operation_id`, `confirmed_payload JSONB` (what the person left after correcting), `model`, `prompt_hash`, `expires_at`, `confirmed_at`.

**`payments`**
`operation_id`, `amount` and `currency` (the operation's), `original_amount` and `original_currency` (if it came in another one), `date DATE`, `status` (active or corrected),
`corrects_payment_id` (the payment it replaces), `note`, `recorded_by`, `idempotency_key` (unique `(tenant_id, idempotency_key)`). View `active_payments`. **The balance is not stored.**

**`documents`**
`operation_id` (null while it waits for an owner), `draft_id`, `payment_id` (proof of a payment), `status` (pending or attached), `type` (itinerary, quote, voucher,
payment_proof, id_document, passport, other), `file_name`, `url` (a web link to another site), `storage_key` (the file's key in the bucket; exactly one of the two is set, enforced by a CHECK), `mime`, `size_bytes`, `fingerprint` (SHA-256), `text`, `sensitive` (generated column:
id document or passport), `uploaded_by`. `CHECK (operation_id IS NOT NULL OR status = 'pending')` and unique `(operation_id, fingerprint)` when there's a fingerprint.

**`passengers`** (`operation_id`, `name`, `type`, `age`, `is_primary`; no ID numbers), **`flights`** (`operation_id`, `leg`, `airline`, `number`,
`origin`, `destination`, `departs_at`, `arrives_at`), **`services`** (`operation_id`, `type`, `name`, `from_date`, `to_date`, `supplier_id`, `notes`).

### Directory
**`suppliers`**: `name`, `normalized_name`, `deleted_at`, `version`; partial unique `(tenant_id, normalized_name) WHERE deleted_at IS NULL`; trigram index for finding similar ones.
**`supplier_contacts`**: `supplier_id`, `name`, `phone_e164`, `email`, `deleted_at`; `CHECK (phone_e164 IS NOT NULL OR email IS NOT NULL)`; partial unique on `(supplier_id, phone_e164)`.

### Conversation and control
**`pending_bursts`** (added 2026-09-28 while building message intake, document 21 slice 0; not in the original version of this document):
one row per `(tenant_id, vendedor_id)` with a single `expires_at`, which every new message pushes forward (`ON CONFLICT ... DO UPDATE`). Replaces the
fixed window `db.py::encolar_mensaje` used (sleeping a fixed time from the first message) with a trailing debounce window: the clock resets on every
message, so a long burst isn't split into two deliveries. Claimed with `DELETE ... WHERE expires_at <= now() ... FOR UPDATE SKIP LOCKED`, the same
atomic-claim pattern `notifications` and `outbox` already use. Index `(expires_at)`. See `staff_bot_v2/inbound.py` and document 25 (where the
pattern and sources come from).
**`notifications`**: `vendedor_id`, `type` (requested_reminder, payment_due_soon, payment_overdue, upcoming_trip, quote_followup, draft_no_response), `text`, `operation_id`,
`draft_id`, `expires_at` (UTC), `expires_local` (wall-clock time, see below), `timezone`, `stage`, `status` (pending, claimed, sent, done, dismissed, postponed), `claimed_at`,
`sent_at`, `attempts`, `idempotency_key` (unique per tenant). Index `(expires_at) WHERE status = 'pending'`.
**`proposals`** (the confirm piece): `vendedor_id`, `action`, `data`, `before`, `version_read`, `fingerprint`, `status` (pending, executed, discarded, expired), `expires_at`, `result`, `executed_at`.
**`pending_questions`**: `vendedor_id`, `draft_id` or `operation_id`, `data`, `options`, `attempts`, `expires_at`, `status` (open, waiting, resolved, discarded).
**`inbox`**: `vendedor_id`, `sid` (unique per tenant), `source` (text or audio), `text`, `stt_confidence`, `attachment`, `status`, `attempts`, `error`, `processed_at`, `failed_at`.
**`outbox`**: `vendedor_id`, `destination`, `type` (text, buttons, list, attachment, template), `body`, `template`, `variables`, `sort_order`, `idempotency_key` (unique: source entry plus sort order), `operation_id` (nullable, no foreign key: the operation the message was about, stamped by `respond`; the focus of a follow-up is read from the newest message's stamp, document 20 section 1), `status`
(pending, sending, sent, failed), `attempts`, `claimed_at`, `sent_at`, `provider_sid`, `error`.
**`history`**: `vendedor_id`, `entity` (operation, payment, supplier, contact, notification, ...), `entity_id`, `action` (includes `followup` for replies to quote-followup notifications),
`field`, `before`, `after`, `proposal_id`, `status` (intent, ok, failure).
**`llm_spend`** and **`trace`** as they are, plus on `tenants`: `zona_horaria` (timezone), `presupuesto_diario_usd` (daily budget), `presupuesto_mensual_usd` (monthly budget) and `dias_seguimiento_cotizacion` (quote followup days, default 3).

## Decisions revisited on their merits
1. **Drafts in their own table, not as operations in a draft stage.** A draft has missing data; a real operation doesn't. If drafts lived in `operations`, almost every column would have to
   allow null and the database could no longer require each type's mandatory fields, which is exactly what the constraints above do. It also means counts and reports never see drafts without
   having to filter them out of every query. The cost is that confirming copies the draft into `operations` in one transaction. Corrects document 05, section 1.
2. **A quote and a sale are one record with `type` and `status` kept separate.** Today one column, `estatus`, mixes both things (quoted, sold, cancelled) and can't express "quote lost," which
   the design requires. With two columns and a constraint, impossible states can't be stored.
2b. **Options of one trip (2026-10-12).** Quotes that are options of the same trip hang from the first one through `operations.alternative_of` (the root has none). Choosing one closes the others with the system-only reason «Eligió otra opción», which the reports leave out. Document 06.
2c. **Who set a reminder (2026-10-12).** `notifications.created_by` (nullable): the owner who set a reminder for someone else; `vendedor_id` stays the person who RECEIVES it. Document 11.
3. **Quoted price and sale price kept separate**, so converting doesn't lose what was quoted (an open question from document 03).
4. **A single history** for every entity, with intent and result states. Replaces the single-table field history and the notes that got overwritten.
5. **Separate inbox and outbox** with the same shape: each is a queue with atomic claiming, retries and failures. They're two queues with different owners; merging them would mix states that
   don't resemble each other.
6. **Payments with a correction row and a computed balance**, instead of editing the amount.
7. **"Additive only" is not imposed.** There are no real customers yet, so the cost of renaming and reordering now is low and only touches test data, the panel and the evaluation recordings. A
   crooked schema gets paid for in every later slice.

## What gets reused from the old system and what doesn't
| Reused as material | Discarded |
|---|---|
| `tenant_id` everywhere and the per-tenant folio | Free-text `estatus` mixing type and status |
| `gasto_llm` and `traza` (they already measure what the plan asks for) | The name and purpose of `extracciones`: becomes `drafts` |
| Storing what the model said next to what the person left after correcting (this is the evaluation set) | `documentos.venta_id` required |
| The four dates and reports by booking (business rule) | Supplier as free text |
| The computed, not stored, balance | The per-field history for sales only, and `vendedores.ultima_conversacion` (read from the outbox instead) |
| Linking a file to a draft before the sale exists | Notes as the place for the cancellation reason |

## What it costs to change and how it's done
Python and TypeScript files that today name each table (counted 2026-09-26, without `venv`, `node_modules`, `.next` or the spike): `ventas` 17, `documentos` 10,
`extracciones` 7, `pagos` 5, `vendedores` 4, `cambios_venta` 1 and `mensajes_entrantes` 1. That's a small number: **changing the code and the panel at the same time costs little.** It's a file
count, not a line count, and it doesn't distinguish reads from writes; refined in the first data slice.
`estatus` values the code uses today: `cotizada`, `vendida` and `cancelada` for sales and
`pendiente`, `confirmada` and `descartada` for extractions (read from `db.py`, `crm/extraction.py` and `crm/vocabulario.py`).
**Edgar's decision (2026-09-26): the current data and the bot's tables can be dropped and recreated.** That removes the test-data conversion script and the compatibility views.
What's left is a **reset script**: drops the bot's tables and creates the new schema. Rules I propose to do it without surprises (my own judgment):
1. **Development happens against a different database, not production.** A disposable local database (Postgres in Docker, the same one the LangGraph test asks for) for testing, and a second
   Postgres on Railway if needed to test against the real service. The current bot and the panel keep using the production tables until the webhook switch, so dropping them beforehand breaks them.
2. **The production reset happens at the webhook switch**, with the schema already tested, in one step: backup, drop, create and verify.
3. **Only the bot's tables get dropped:** `ventas`, `clientes`, `pagos`, `documentos`, `extracciones`, `cambios_venta`, `mensajes_entrantes`, `cache_extraccion` and the old bot's leftovers. **`tenants` and `vendedores` are not touched:** they hold
   the franchises' accounts, their panel passwords, their subscription and their Twilio credentials, which are not part of the bot and re-onboarding them is separate work. `gasto_llm` and `traza` can be kept as history.
4. **A backup before dropping, even if it's test data.** It costs little and there's no going back without one. `pg_dump` isn't installed today; how to do it gets decided at that moment (Railway's own, or a download).
5. **Stored files** (the `uploads/` folder and `documentos`'s links) are not dropped with the tables; what happens to them is decided separately.
6. **Edgar does it, or a script Edgar runs**, because this environment doesn't let me touch production. I can work on the disposable local database myself.
Anything that sums `payments` must switch to `active_payments` in the new code. Third-party migration practices (*expand, migrate, contract*: PlanetScale, Prisma) apply when there's data and
customers to protect; not here, by Edgar's decision, revisited the day there are real customers.

## Verified on the web (2026-09-26)
1. **LangGraph** (source code and the `langgraph-checkpoint-postgres` page): `.setup()` creates four fixed-name tables (`checkpoint_migrations`, `checkpoints`, `checkpoint_blobs`, `checkpoint_writes`); there's no
   configurable schema or prefix, nor pruning of checkpoints. A nightly job of our own is needed to drop ones older than 30 days (safe, because drafts, notifications, proposals and the inboxes/outboxes live in our own
   tables). Manual connections require `autocommit=True` and `row_factory=dict_row`; and `LANGGRAPH_STRICT_MSGPACK=true` is recommended so reading a checkpoint doesn't execute code if the database is compromised.
   Isolating them in their own schema with `search_path` is my own judgment call, to be checked in the Postgres test, same as the pruning method.
2. **Money and time:** the PostgreSQL wiki ("Don't Do This") recommends `NUMERIC` instead of `money` and `timestamptz` instead of `timestamp` for instants.
3. **Local future time:** a PostgreSQL mailing-list thread linked from that wiki warns that a future UTC instant shifts if timezone rules change. `notifications` stores `expires_local`
   (wall-clock time, deliberately without a zone) alongside `timezone`, and the clock recomputes the instant as the time approaches. This changes what document 11 said. I did not read the whole thread.
4. **Row-level security (RLS):** official PostgreSQL docs and an AWS guide: the policy compares `tenant_id` against a variable the application sets on every transaction. Proposal: only for the query subgraph's
   read-only role, as a second gate on top of the code-level filter; with the connection pool it's set with `SET LOCAL`.
5. **Extensions on Railway (`pg_trgm`, `unaccent`): confirmed against the production database on 2026-09-26.** Edgar ran `pg_available_extensions` and it returned `['pg_trgm', 'unaccent']`: both are available
   on his Postgres. "Available" isn't "installed": `CREATE EXTENSION IF NOT EXISTS` is still needed in the migration, and I didn't verify the database user has permission to create them (the `CREATE` wasn't tested); checked
   when the migration runs against a copy.

## Pending
Whether the database user can create the extensions; the method and column for pruning LangGraph's checkpoints; whether `.setup()` works with its own `search_path`; splitting reads from writes in the
file count of what touches the current tables.

## Status update (2026-09-29, audit against the schema)
The schema in `staff_bot_v2/schema.py` had four things this document didn't say:
- **`folio_counters`** (`tenant_id`, `last_number`): one row per franchise; the folio is taken with `UPDATE ... RETURNING`, FIRST in a registration, so its row lock serialises the franchise's registrations (it replaced an advisory lock and `max+1`).
- **`proposals.draft_id`** (references `drafts`): the draft a proposal came from; part of its fingerprint, so the same data from two drafts is two proposals.
- **`inbox.claimed_at`**: the lease of the message queue (visibility-timeout pattern, document 25): a claimed batch not marked processed within `LEASE_SECONDS` (derived from the model call bounds) is requeued.
- **`llm_traces`**: one row per model call (document 21, slice 0, task 6), separate from `llm_spend`.
`operations.supplier_name` is also the ONLY record of a supplier on a quote registered with a name that is not in the directory (`supplier_id` NULL; a sale always gets an entry): see the DEVIATION in document 06.

## Correction (2026-09-30): pruning LangGraph's checkpoints
The line above ("there's no ... pruning of checkpoints. A nightly job of our own is needed") was right and was later doubted by mistake: `PostgresSaver.prune` exists in the class but raises `NotImplementedError` (langgraph-checkpoint-postgres 3.1.2). The job of our own is built (`service.prune_checkpoints`,
daily, between turns; document 26). Its rule is "the latest checkpoint of each thread, nothing else", not "older than 30 days": nothing reads history. Also new: `drafts.source_turn` (the turn that created a draft; unique per franchise and person), for idempotent re-runs (document 26).
