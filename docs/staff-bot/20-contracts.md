# Staff bot v2 contracts (draft, 2026-09-26)

What each piece receives and returns, written before the code. This is the "contracts" part of the anchored spec (document 18, phase 0):
the state schema, the shape of messages, each model node's spec sheet, the read-only tools, the message templates and the errors.
Decisions marked as proposed were resolved by Claude on Edgar's delegation; they can be reverted. What couldn't be resolved carries `[NEEDS CLARIFICATION]`.

**Rule for this document: one single source for each vocabulary.** The old code declared the same fields three times (extraction, turn and query) and each copy drifted out of sync
(`crm/vocabulario.py` tells the story: the bot offered statuses that didn't exist). Here each closed list is defined once, in section 0, and everything else cites it. Once coded, that
section becomes a single module (`staff_bot_v2/contracts.py`), and the model tools' schemas are derived from it.

## 0. Shared vocabulary
| Name | Values |
|---|---|
| `Request` | Integers 1 to 12 (document 02). 13 and 14 aren't sent by the user: they're the question and the notification |
| `RouteGroup` | `register_convert`, `query`, `change_cancel`, `documents`, `payments`, `reminders`, `suppliers`, plus `unclear` and `out_of_scope` |
| `OperationType` / `OperationStatus` | `quote` or `sale` / `active`, `cancelled` or `lost` (`lost` only for quotes and `cancelled` only for sales) |
| `DocumentType` | `itinerary`, `quote`, `voucher`, `payment_proof`, `id_document`, `passport`, `other` |
| `ClosureReason` | `Desistió`, `Sin respuesta`, `Sin disponibilidad`, `Falta de pago`, `Mejor precio afuera`, `Pospuesto`, `Error de captura`, `Otro` (the list and its wording come from `crm/vocabulario.py`, kept in Spanish on purpose: real stored data, not a naming choice) |
| `AnswersPending` | `yes`, `no`, `unsure`, `not_applicable` |
| `ChannelSource` | `text` or `audio` |
| `Role` | `owner` or `salesperson` |
| `Currency` | Three-letter code; defaults to `MXN`; `USD` accepted. `[NEEDS CLARIFICATION]` what other currencies an operation accepts |
| Money | Decimal with two digits, stored as `NUMERIC(12,2)`; travels through the contracts as decimal text (`"2500.00"`), never as a float |
| Date / instant | Date `YYYY-MM-DD`; instant in UTC (ISO 8601). The local wall-clock time travels separately with its zone (document 19) |
| Phone | International E.164 format, with Mexico as the default region |
| Button identifiers | `c:<proposal_id>:ok|fix|no`, `notice:<notice_id>:done|postpone|log_payment|cancel_sale|understood|resume|discard|still_interested|accepted|fell_through`, `p:<question_id>:<index>` (a question's option), `l:<question_id>:<index>` (a list row). Maximum 256 characters |

## 1. Graph state
One state per conversation (`thread_id = tenant_id:vendedor_id`). Drafts, questions, notifications, proposals and the queues live in tables (document 19), not here. Official rule from LangGraph's
docs: the state stores raw data, not already-formatted text.

| Field | Content | Written by | Kept between turns? |
|---|---|---|---|
| `input` | `sid`, `text`, `button` (`id`, `label`) or null, `files` (list of `name`, `mime`, `size_bytes`, `document_id`), `channel_source`, `stt_confidence`, `received_at` | Intake, outside the graph | No |
| `user` | `tenant_id`, `salesperson_id`, `name`, `role`, `timezone` | `read_context`, from the session | Yes |
| `pending_question` | `id`, `type`, `draft_id`, `operation_id`, `missing_fields`, `options` | `ask_for_data` | Yes |
| `active_operation` | the `operation_id` or `draft_id` being discussed. A CANDIDATE only: it counts as the focus only while the bot's newest message (within 30 minutes) carries the same `operation_id` (`focus.in_focus`) | Subgraphs, through `focus.with_focus` | Yes |
| `turn_operation` | the operation THIS turn's messages are about; `respond` stamps it on every message of the turn (`outbox.operation_id`) and clears it | Subgraphs, through `focus.with_focus` | No |
| `requests` | List of up to two `Request`; `unclear` or `out_of_scope` go alone | `classify_request` | No |
| `request_queue` | Requests waiting their turn, with their text | `queue_request` | Yes |
| `operation_reference` | Text the person used to name the operation, exactly as they said it | `classify_request` | No |
| `answers_pending` | `AnswersPending` | `classify_request` | No |
| `work` | `draft_id`, `proposal_id`, `version_read`, `iterations` (query) | Subgraphs | No |
| `result` | An object with `type` and raw data (section 2.3) | Subgraphs | No |
| `output` | List of outbound messages (section 2.2) | `build_message` | No |
| `control` | `trace_id`, `errors` (list), `retries` | Everyone | No |
The bot's last few lines are not stored in the state: `read_context` reads them from `outbox` (document 19).

## 2. Messages
### 2.1 Input
It already arrives with the burst joined and audio transcribed (documents 05 and 06). A button arrives with its identifier and never goes through the model (document 13, shortcuts).

### 2.2 Output (Meta's official limits, verified in documents 15 and 16)
| Type | Fields | Limits |
|---|---|---|
| `text` | `body` | 4096 characters |
| `buttons` | `body`, `buttons` of `id` and `label` | Up to 3 buttons; label 20 characters; body 1024; `id` 256 |
| `list` | `body`, `button`, `rows` of `id`, `label`, `description` | Up to 10 rows; row label 24; description 72; `id` 200 |
| `attachment` | `document_id` or `url`, `name` | 16 MB per file (Twilio); one per message |
| `template` | `name`, `variables` | Only for messages the bot starts outside the 24-hour window |
Button and list limits on Twilio, where the bot actually runs, hadn't been verified at the time this document was written -- done later in document 28.

### 2.3 Result (what a subgraph hands to `respond`)
Tagged union with `type`: `registered`, `converted`, `changed`, `cancelled`, `payment_logged`, `payment_corrected`, `document_saved`, `document_pending`, `document_delivered`, `documents_listed` (added 2026-09-28 for rule DOC-11: none of that type, or no type named), `greeting`, `out_of_scope` and `unclear` (in the section-5 templates but missing from this list; added to the enum 2026-09-29),
`query` (text already verified), `general_answer` (text), `reminder_created`, `reminder_changed`, `reminders_listed`, `supplier_saved`, `supplier_deleted`,
`not_found`, `no_permission`, `not_available` (quota or failure) and `not_done` (with `reason`). Each carries its own raw data; `respond` turns it into text (section 5).

## 3. Model nodes (spec sheets)
Fourteen sheets (the last, `draft_client_message`, added 2026-10-25): the model nodes from documents 06 to 13, with `transcribe_document` listed once (it appears in documents 06 and 09) and speech recognition left off the list, since it isn't a Claude model.
**Common shape:** every node calls the API with a tool whose schema is its output and a forced `tool_choice`, with `strict: true` (Anthropic's official docs, "Structured outputs" and "Strict tool use");
closed-list fields are declared as `enum`. The code validates the output afterward. If validation fails, one retry with the error as context; if it fails again, the subgraph asks
the user or returns `not_done`. **No node decides permissions, tenant or identity**: that comes from `user`. The starting model and provider are a proposal, decided with evaluation (documents 18 and 22; Anthropic is the starting provider and gets compared against two others):
Haiku 4.5 ($1/$5 per million tokens) for short, closed tasks, Sonnet 5 ($2/$10) for reading documents and for the query agent.

| # | Node | Starting model | Sees | Never sees | Output |
|---|---|---|---|---|---|
| 1 | `classify_request` (understand, doc 13) | Sonnet 5.5 (decided 2026-09-28 from the evaluation in doc 13; it was Haiku 4.5) | Text, file names and types (not their content), `channel_source`, the pending question, the last four lines (**read as: the bot's last message plus the person's last two messages of the conversation, 2026-10-01, document 06**), a summary of open drafts (client, destination, what's missing, up to 5) and the last 5 operations (client, destination) | File content, other tenants' data, money | `requests` (up to 2, from `Request`, or `unclear` or `out_of_scope`), `operation_reference` (text or null), `answers_pending` |
| 2 | `read_material` (register, doc 06) | Sonnet 5 | Text, PDF, image, chat, transcript; today's date; supplier directory names | Nothing from other operations | `OperationData`: each field as `{value, doubt, evidence}`; fields: primary passenger, phone, destination, departure city, departure and return dates, adults, children and ages, hotel, category, price and its unit (total or per person), currency, cost, commission, supplier, booking number, document date, `suggested_type`; optional lists of passengers, flights and services |
| 3 | `complete_draft` (doc 06) | Haiku 4.5 | The pending question (missing fields and options), the answer, the current draft only in the fields asked about | Other drafts | `updates` (field and value, only for what was asked or explicitly corrected), `did_not_understand` |
| 4 | `transcribe_document` (docs 06 and 09) | Sonnet 5 | The images and scanned PDFs of ONE message, each introduced by "Archivo N" and placed before the instruction (**built 2026-10-02, document 34 D3: called by the register flow before `read_material`, in one call for all of them**) | Nothing else | One entry per file: `number`, `text`, `readable`, `sensitive` (the code checks the entries cover the files exactly once and empties the text of a sensitive or unreadable one) |
| 5 | `classify_file` (doc 09) | Haiku 4.5 | Message, file name, open operations (client and destination, up to 10) | The file's content | `document_type` or null, `operation_ref` or null, `belongs_to_existing_operation`, `type_doubt` |
| 6 | `interpret_document_request` (doc 09) | Haiku 4.5 | Message, operations (up to 10); **added 2026-10-03: what was just said (`Conversation`: the bot's last messages, the person's previous ones and the operation in focus, first in the list), document 06, 'the readers see the conversation'** | Document content | `operation_ref`, `document_type` or null |
| 7 | `query_agent` (doc 07) | Sonnet 5 | The question, the context and the four tools (section 4) | Tables and columns outside the tools | Tool calls or the answer's text |
| 8 | `answer_general` (doc 07) | Sonnet 5 | The question; **added 2026-10-03: what was just said (`Conversation`: the bot's last messages, the person's previous ones), document 06, 'the readers see the conversation'** | Tenant data; has no tools | `text` (up to 600 characters) |
| 9 | `interpret_change` (doc 08) | Haiku 4.5 | Message, the editable fields (fixed list) and the operation's current values | Other operations | `changes` (field from the fixed list, `new_value`, `scope`: operation or client) or `ambiguous` with its reason; **added 2026-10-01 (document 06): the literal words of each value and of the scope (a scope counts only with its words), a `relative` flag, `clear`** |
| 10 | `interpret_reason` (doc 08) | Haiku 4.5 | The answer (number or text) and the `ClosureReason` list | Everything else | `reason` (from the list) or null, `detail` (up to 200 characters); **added 2026-10-01: `intent` (cancel, delete, reactivate, other) on the first message** |
| 11 | `interpret_payment` (doc 10) | Haiku 4.5 | Message, the operation's currency and balance, today's date | Other operations | `amount`, `currency`, `date`, `equivalent_in_operation_currency`; each can be null; **added 2026-09-30 (document 06): `action` (log, correct, delete), `settles_balance`, `refers_to_date`, and the literal words of each amount** |
| 12 | `interpret_reminder` (doc 11) | Haiku 4.5 | Message, today's date and day of week, the zone, operations (up to 10); **added 2026-10-03: what was just said (`Conversation`: the bot's last messages, the person's previous ones and the operation in focus), document 06, 'the readers see the conversation'** | Nothing else | `action` (create, view, change, postpone, remove), `text`, `literal_when`, `proposed_when`, `operation_ref` |
| 13 | `interpret_supplier` (doc 12) | Haiku 4.5 | Message; **added 2026-10-03: what was just said (`Conversation`: the bot's last messages, the person's previous ones), document 06, 'the readers see the conversation'** | Other suppliers | `action` (add, change, delete), `supplier_name`, `contacts` (name, phone, email), `change` (field and value) |
| 14 | `draft_client_message` (doc 17, built 2026-10-25, `client_message.py`; kinds `quote_followup` and `checkin`) | Haiku 5.5 (the front-door agent's model, `message_adapter`) | The client's FIRST name, the destination, the dates, the number of travelers, the first name of the person and the franchise's name, and (quote follow-up) the days without an answer | Prices, commission, cost, phones, other clients, the history, the conversation | `text`: the message the person copies, edits and sends THEMSELVES |

### Code-level validations, per node
1. **`classify_request`:** at most two requests; `unclear` and `out_of_scope` go alone; if `answers_pending` is `yes`, requests are ignored.
2. **`read_material`:** every `evidence` must appear literally in the material; if not, the field is voided (my own proposal to stop invented data: the previous bot invented a figure that wasn't in the conversation). Coherent dates and commission smaller than the price. A per-person price is flagged as such and not copied as a total.
3. **`complete_draft`:** only schema fields; a number with no unit when two amounts are pending gets asked about ("2 thousand" doesn't say if it's the price or the commission).
4. **`interpret_reason`:** `Error de captura` (data entry error) only if the person says it in those words.
5. **`interpret_payment`:** amount greater than zero; currency from the list; date not in the future; an amount in another currency requires the equivalent.
6. **`interpret_reminder`:** the date is also computed with a library in Mexico's zone and compared against `proposed_when` (document 11).
7. **`interpret_supplier`:** phone normalized to E.164 and a validly shaped email; never invented.
8. **`query_agent`:** a 5-round cap counted by the code; every amount and date in the answer must be in the tools' results (`verify_figures`, document 07's proposal).
9. **`draft_client_message`:** the text has no link, no amount, nothing about commission, cost or discount, no bold or list, at most 700 characters, and no number that is not one of the facts' (`client_message.acceptable`); a text that fails or a model that cannot fill the schema gives the fixed «No pude redactarlo ahora». The check-in's question is the notice's own buttons, `notice:<id>:write_message|skip_message`. The button ids of the quote follow-up's question are `draft:<kind>:<operation>:yes|no`, an id family of its own beside `c:`, `notice:`, `p:`, `l:`, `q:` (the notice that asked it is already closed, so the id carries the case and the answer checks it again).

**Residual privacy risk `[NEEDS CLARIFICATION]`:** `transcribe_document` sends the whole file to the model. Since the type gets decided without seeing the content (sheet 5), an ID document misclassified as `other` would be sent to the API before it's known to be sensitive. Proposed mitigations: an instruction to answer only `sensitive` without transcribing, and never transcribing a file whose name or accompanying message suggests an ID document. Sending it isn't fully avoided; Anthropic's data-handling terms and the privacy notice need review before launch.

## 4. Query agent tools (read-only)
Read-only database role; each one takes `tenant_id` and `vendedor_id` from the session, never from the model; up to 5 rows per answer.
| Tool | Input | Output |
|---|---|---|
| `search_operations` | `client`, `destination`, `type`, `status`, `from`, `to`, `folio_number`, `booking_number` (all optional) | Rows of `folio_number`, `type`, `status`, `client`, `destination`, dates, `sale_price`, `currency`, `balance`; `commission` only for the person themselves or the owner |
| `aggregate_summary` | `metric` (commissions, payments_due, upcoming_trips, conversion, sales_by_period), `from`, `to` | Figures with their period; conversion counts an accepted quote as converted |
| `read_document` | `document_id` | The stored `text`; never for `id_document` or `passport` |
| `look_up_supplier` | `supplier` or `person` | Supplier and contacts, excluding the ones marked deleted |

## 5. Bot message templates
**Text in Mexican Spanish** -- this is the product's real content, in the language its actual users speak; it stays Spanish regardless of the codebase's language. WhatsApp formatting uses a single asterisk to bold (`crm/vocabulario.py`). Amounts formatted as pesos (`$2,500.00`) and dates with day and month, built by the code.
| Result | Starting text |
|---|---|
| `registered` | Listo, registré la {tipo} de {cliente} a {destino} ({fechas}), folio {folio}. |
| `converted` | Listo, la cotización de {cliente} a {destino} ya es una venta, folio {folio}. |
| `changed` | Hecho: en la venta de {cliente} a {destino}, {campo} pasó de {antes} a {despues}. |
| `cancelled` | Cancelé la venta de {cliente} a {destino}. Motivo: {motivo}. {abonos}. |
| `payment_logged` | Apunté el abono de {monto} a la venta de {cliente}. Faltan {saldo}. / Queda un saldo a favor de {saldo}. |
| `document_saved` | Guardé el {tipo} en la venta de {cliente} a {destino}. |
| `document_pending` | Guardé {nombre_archivo} sin dueño. ¿De quién es? |
| `not_found` | No encontré esa venta. Mándame otra vez lo que necesitas, con el nombre del cliente o el destino. (Changed 2026-10-01: the first draft, "Dime el nombre... y la busco otra vez", invited a bare name as the reply, and nothing is left open to receive it; see document 06, "Converting it".) |
| `no_permission` | Eso solo lo puede hacer {quien}. (Changed 2026-10-02: the first draft added "¿Quieres que le avise?", an offer nothing can honor until the notifications exist, slice 6; it comes back with them.) |
| `cannot_delete` | No borro operaciones para que quede el historial. Sí puedo cancelarla con un motivo. |
| `cannot_reactivate` | Reactivar una venta cancelada lo hace el dueño desde el panel. ¿Le aviso? |
| `greeting` | Hola, soy Voyage. Puedo registrar una venta, consultar una operación o apuntar un abono. ¿Qué necesitas? |
| `out_of_scope` | Con eso no te puedo ayudar; me encargo de tus ventas y cotizaciones. |
| `unclear` | No estoy seguro de lo que necesitas. ¿Es alguna de estas? |
| `not_available` | Algo falló de mi lado. Intenta de nuevo en un momento. |
Questions (`ask_for_data`) and confirmation summaries come from their own templates per data type and per action (documents 14 and 15).

### Meta templates (bot-initiated messages, utility category)
Six, one per notification type (document 17). Meta reviews them within up to 24 hours and can reclassify them as marketing, which makes them more expensive (document 17). They must read as information for the salesperson, not as promotion. Names and variables are Spanish, the product's real language; text content follows the same pattern as section 5 above.
| Name | Variables | Buttons |
|---|---|---|
| `recordatorio` (reminder) | `{{1}}` text, `{{2}}` operation (optional) | Done, Postpone |
| `pago_por_vencer` (payment due soon) | client, destination, amount due, due date | Log payment, Understood |
| `pago_vencido` (payment overdue) | client, destination, days overdue | Log payment, Cancel sale, Understood |
| `viaje_proximo` (upcoming trip) | client, destination, departure date | Understood |
| `seguimiento_cotizacion` (quote followup) | client, destination, days since the quote | Still interested, Accepted, Fell through |
| `borrador_sin_respuesta` (draft with no response) | client, what's missing | Resume, Discard |
`[NEEDS CLARIFICATION]` Meta's rules on line breaks and length inside a variable (document 17); if not allowed, a summary of several notifications goes on one line with separators.

## 6. Errors
| Type | How it's recognized | What happens |
|---|---|---|
| Transient (network, model, database) | Connection or timeout exception | Retry with growing delay, up to 3, only where retrying is safe |
| Invalid model output | Section 3's validation fails | One retry with the error; after that, ask or return `not_done` |
| Anthropic spend cap | 429 with code `enforced_spend_limit_reached` (no `retry-after`) or 400 "specified API usage limits" | Not retried; `not_available`; alert to the owner (document 18) |
| Rate limit | 429 with `retry-after` | Wait that long and retry once |
| Changed version, expired or already-executed proposal | `revalidate` (document 14) | Specific message; proposed again |
| Unexpected | Any other exception | Trace, dead-letter queue and a short message; alert the owner if it happens while writing |

## 7. Where it comes from and what's missing
Official: structured output and a forced tool with `strict` (Anthropic), button/list/text limits (Meta), state and pauses (LangGraph). From the code: closure reasons and the single-source lesson (`crm/vocabulario.py`).
My own judgment: each node's starting model, the literal verification of evidence, the context limits (5 drafts, 5 operations, 10 in files), the template text and the button identifiers.
**Not verified:** how Haiku 4.5 performs on sheets 1, 5, 6 and 9 through 13 (measured with the evaluation set); the limits on Twilio; Meta's template-variable rules; Anthropic's data terms.
Once coded, this document becomes `staff_bot_v2/contracts.py` (Pydantic models) and its tests read these tables; the document and the module don't contradict each other because the module is derived from here.

## Status update (2026-09-29, audit against this document)
Two departures from the sheets, declared in document 06 ("Audit against the master designs"): sheet 3 `complete_draft` is served by `read_material` over the reply (one place for the reading checks), and sheet 2 `read_material` is not shown the supplier directory's names
(matched in code afterwards). The `registered` template now carries the dates as section 5 says. Button ids are capped at 200 characters, not 256 (Twilio, document 28); the code's `MessageButton` says 200.

## Status update (2026-09-30): errors, retries
Section 6's "retry with growing delay, up to 3, only where retrying is safe" is applied with LangGraph's `RetryPolicy` on `respond`, `proposal` and `ask_which` for a dropped database connection only; the nodes with a model call are not retried (a re-run would repeat the call and could pass the
inbox lease) and a model error is retried once by the SDK. A spent budget is never retried. See document 26.

**Reminder results (added 2026-10-02, document 11):** `reminder_created` "Listo, te recuerdo {texto} el {momento}." (an owner's reminder for someone of the team, `for_person`: "Listo, le aviso a {persona}: {texto}, el {momento}.", 2026-10-12) (with the sale and, if it moved from the night, "Como no aviso de noche, lo moví a la mañana."); `reminder_changed` one sentence per
kind (quité, marqué como hecho, pospuse, cambié); `reminders_listed` "Tienes N recordatorios pendientes:" and one line each, at most 5.

### Sheet 4b: read_page_brand (added 2026-10-03, document 35; a DEVIATION declared there)

**Sees:** ONE picture, the top of a quote page opened from a link the salesperson wrote, and a fixed instruction. **Never sees:** the message, the page text, the draft, any other tenant data. **Returns:** `brand` (a short string). The code keeps one line of at most 60 characters with no address; anything else is dropped and the supplier is asked as usual.
Writes to the state: nothing (its result is a line of the material). Cost: one image and ~20 output tokens per link.
