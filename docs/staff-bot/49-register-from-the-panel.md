# Registering a quote or a sale from the panel (design and build, 2026-10-18)

**Status: BUILT on `feature/nueva-operacion-desde-el-panel`; not deployed.** Edgar (2026-10-18): the «Nueva cotización» button should really work, and the user should be able to add new items from the interface, not only from WhatsApp; and any level of user.

## What the designs say
Documents 02 and 06 define what a quote and a sale are, what each needs (REG-01, REG-02), the confirmation before writing (REG-03), the repeat notice (REG-07) and who registers (document 44: **everyone registers**, what they see afterwards depends on their switches). Document 08 («From the panel») set the pattern for the panel's edit: no model, no rule of its own, the bot's own write. This follows it.

## Decisions (each reversible)
- **P1. The form builds the same `OperationData`, asks the same `missing` / `problems` and writes with the same `write_operation`** (`panel_create.py`), so the panel and the chat cannot disagree about what a valid registration is. The client is found or created by the bot's own rule, the supplier is linked by its compact key (document 12, 2026-10-17), the folio comes from the franchise's counter, the history row is written.
- **P2. Any person of the franchise, owner or staff, registers, under THEIR OWN name** (`vendedor_id` from the session, never from the request) **and in their franchise**. The old franchise door (a session with no person) cannot: an operation always belongs to someone (403). An administrator in «Ver como» another franchise cannot either (read only, as everywhere).
- **P3. Every value goes through `change_tools.parse_value`**, the parser of the panel's edit and of the bot's changes, and what is missing or wrong comes back **field by field** (`errores`, keyed by the names the panel already uses: `client_name`, `commission`…), so the form marks each input.
- **P4. The form IS the confirmation** (REG-03): a registration that is not a repeat is written at once. A repeat (same client, destination and departure, REG-07) is a 409 with what was found; the person can overrule it with `confirmado: true`.
- **P5. A sale said to be already paid** (`pagada`) records its payment of the whole price in the same transaction, with a key of its own (`panel-create:<operation>`), as the chat does.
- **P6. The existing client is picked, not duplicated:** while the name is typed the form asks `GET /api/crm/clientes/similares` (the bot's `similar_clients`, limited to the person's own clients when they may see only their own operations) and offers the matches; the choice travels as `cliente_id`, which the write checks belongs to the franchise.
- **P7. The commission is required in a quote too** (document 02, 2026-10-18), so the form asks it in both.

## Deviations from the chat, declared (Edgar decides)
1. **No «¿otra opción del mismo viaje?» question:** a quote for the same client and destination is a trip of its own in v1 (the open quotes of the home may count both). The chat keeps asking.
2. **No files and no extra passengers** (they stay on WhatsApp).
3. **The operation date starts as today and is a visible field**, not a question: the person sees it and can change it; nothing is assumed silently (REG-21 asks it always).
4. **One currency for price and commission.** With `PESOS_ONLY=1` anything but MXN is refused, as in the chat.
5. **No model, so no «read this PDF»:** the form takes typed data only.

## Not done
- The «sin dato» escape of a closed-history sale (the chat accepts «no me acuerdo» for the commission or the supplier of a sale already paid whose trip already happened): the form asks them.
- Adding a payment, a reminder or a document from the panel.

## Measured
`test_panel_create.py` (21): who may and who may not, the quote with all its fields under the person's name, the staff member, the missing commission field by field, everything missing at once, wrong values by their own field, the sale and its due date or its payment, the repeat and overruling it, the client picked and another franchise's refused, the supplier's variation linked, pesos only, a name written as a name, the similar clients. Seen in headless Chrome against a mock of the API: the drawer as quote and as sale. **Not seen:** the form against the real server, the phone width, the error and repeat states in the browser.

## «Agregar teléfono» in the follow-ups (2026-10-19, Edgar)

**Why.** A quote of the Resumen's «Cotizaciones por seguir» shows its WhatsApp button (the message already written, opened with `wa.me`, sent by the person) only when the client has a phone; without one it said «Sin teléfono» and was a dead end: the bot takes the phone only if the forwarded material carries it and never asks for it. **What.** The owner now gets «Agregar teléfono» (a link to `/dashboard/viajes?abrir=<id>&editar=client_phone`): the Viajes page opens that trip's drawer already in edit mode with the cursor on the client's phone. **No new server route:** the write is the existing edit (`PATCH /api/crm/ventas/<id>`, `client_phone` is one of `change_tools.FIELDS`: E.164 with `normalize_phone`, version lock, history, and a phone another client of the franchise already has is refused). Staff keep the label «Sin teléfono» (owners edit, document 08). **Tests added** (`test_panel_edit.py`): a valid phone is stored in E.164 and the list shows it; a phone of another client is refused and nothing is written; a staff member cannot. **Not done on purpose:** the bot asking for the phone, and the bot taking a shared contact card (the next steps of the plan).
