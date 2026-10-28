# The six WhatsApp templates (approved by Edgar and SUBMITTED to Meta through Twilio, 2026-10-02)

Edgar approved the text and the names on 2026-10-02 and the six were created and submitted the same day (status below). Slice 6 (reminders and notifications, document 17) needs six templates approved by Meta, requested through Twilio. This document is the text of each one, the rules
they have to follow (read on Twilio's pages, not from memory), and what is still open. Edgar approves the text and the categories; only then are they created and submitted.

## How it works (read on twilio.com/docs, 2026-10-02)

- **Meta approves, Twilio is the way in.** A template is created in Twilio (Console: Messaging > Content Template Builder, or the Content API) and submitted with `POST https://content.twilio.com/v1/Content/{ContentSid}/ApprovalRequests/whatsapp` with a `name` and a `category` ([Content API quickstart](https://www.twilio.com/docs/content/create-and-send-your-first-content-api-template)); the status is read from the same path: received, pending, approved, rejected (with `rejection_reason`).
- **Prerequisites** ([key concepts](https://www.twilio.com/docs/whatsapp/key-concepts)): a WhatsApp sender registered in Twilio (it exists: the bot answers the agency's number) and Meta's Business Verification of the business. **The verification status is not visible from here: Edgar checks it in Twilio.** Outside the 24-hour window only an approved template can be sent.
- **Rules of the text** ([Content Template Builder](https://www.twilio.com/docs/content/create-templates-with-the-content-template-builder), [templates tutorial](https://www.twilio.com/docs/whatsapp/tutorial/send-whatsapp-notification-messages-templates)): variables `{{1}}`, `{{2}}`... numbered with no gaps; not adjacent to each other; not at the start or the end of the body; at least `2x + 1` words that are not variables for every `x` variables; sample values are required for approval; no several line breaks in a row; the name has only lowercase letters, digits and underscores; **a deleted template's name cannot be reused for 30 days**, so each name has to be right the first time.
- **Timing:** Twilio's pages say Meta usually answers within an hour and at most one business day; document 17 says up to 24 hours.
- **Category:** all six are written as UTILITY (information for the salesperson about their own sales). Meta may reclassify one as MARKETING, which costs 3.6 times more per message (document 17). The riskiest is `seguimiento_cotizacion`.

## The drafts

Language `es_MX`, category UTILITY, quick-reply buttons (titles up to 20 characters, document 28). Sample values for approval: client "Julián Rivas", destination "Cancún", amount "$15,000 MXN", date "20 dic 2026", days "3".

| Name | Body | Variables | Buttons |
|---|---|---|---|
| `recordatorio_v1` | Recordatorio de Voyage: {{1}}. Venta relacionada: {{2}}. ¿Ya lo hiciste o lo pospones? | 1 the reminder's text, 2 the sale or "ninguna" | Hecho, Posponer |
| `pago_por_vencer_v1` | Aviso de Voyage: la venta de {{1}} a {{2}} tiene un pago pendiente de {{3}} que vence el {{4}}. Puedes apuntar el abono por aquí cuando lo recibas. | 1 client, 2 destination, 3 amount due, 4 due date | Apuntar abono, Entendido |
| `pago_vencido_v1` | Aviso de Voyage: el pago de la venta de {{1}} a {{2}} lleva {{3}} días vencido y no hay un abono registrado. ¿Qué quieres hacer? | 1 client, 2 destination, 3 days overdue | Apuntar abono, Cancelar venta, Entendido |
| `viaje_proximo_v1` | Aviso de Voyage: {{1}} viaja a {{2}} el {{3}}. Revisa que su venta y sus documentos estén completos antes de la salida. | 1 client, 2 destination, 3 departure date | Entendido |
| `seguimiento_cotizacion_v1` | Aviso de Voyage: la cotización de {{1}} a {{2}} lleva {{3}} días sin respuesta. Dime cómo va para actualizar su estado. | 1 client, 2 destination, 3 days since the quote | Sigue interesado, Aceptó, Se cayó |
| `borrador_sin_respuesta_v1` | Aviso de Voyage: tienes sin terminar la cotización de {{1}} y le falta {{2}}. ¿Quieres retomarla o descartarla? | 1 client, 2 what is missing | Retomar, Descartar |

## Declared differences from document 20 (section 5) and open points

- **The `_v1` suffix** is new (document 20 names them without it): because of the 30-day lock on a deleted name, a correction goes out as `_v2` instead of waiting a month.
- **"Optional" variable of `recordatorio`** (document 20): a template variable cannot be optional, so a reminder with no sale sends "ninguna".
- **The button ids carry the notice** (`notice:<id>:done`...). Whether Twilio accepts a variable inside a quick-reply id for an approved template is NOT verified (document 28 verified it for session buttons). If it does not, the notice is found from the button's title and the person's last notice.
- **Merging several notices into one message** (rule 6 of document 17) needs a seventh, summary template and the line-break rules of a variable, which are not verified: not drafted here.
- **Not verified:** that Meta keeps these as utility, above all `seguimiento_cotizacion`; if it is reclassified, its text is softened or it is sent only inside the 24-hour window.

## Submitted 2026-10-02 (by the Content API, category UTILITY, language `es_MX`)

Twilio accepted all six at creation and at the approval request (`received`, then `pending` at Meta). It also accepted a variable inside every button id (`notice:{{n}}:<action>`, with the notice id as the
last variable), which was the open point above: that part is settled for creation; whether Meta keeps the category as UTILITY is still open until the answer arrives.

| Name | Content SID |
|---|---|
| `recordatorio_v1` | `HX94482ea8b890aa3b1ca36bf1720df729` |
| `pago_por_vencer_v1` | `HX03e2ea0ad18f8837b73da992e91de697` |
| `pago_vencido_v1` | `HX88b3d445aa6858ffeda005e368dbbfd5` |
| `viaje_proximo_v1` | `HX4550787ff69365a07789d50c1dd11919` |
| `seguimiento_cotizacion_v1` | `HX40d63650eecf1853d5e696a7e2cf21d8` |
| `borrador_sin_respuesta_v1` | `HX1043cd12731f2ffe121356b5ac785904` |

The status is read with `GET https://content.twilio.com/v1/Content/{sid}/ApprovalRequests` (the `whatsapp` object: `status`, `category`, `rejection_reason`). **Not drafted yet:** the seventh template that merges several notices (document 17, rule 6).

## Status check, 2026-10-02 13:16 (about 15 hours after submitting)

Five are `pending` as UTILITY. **`borrador_sin_respuesta_v1` is `pending` as MARKETING**: Meta (or Twilio's pre-check) changed the category, which costs 3.6 times more per message (document 17). It is not final until the review ends. Options when it does: accept it (a draft left unanswered is a rare, low-volume notice), or send a softer text as `_v2` (the "¿Quieres retomarla o descartarla?" and the two buttons read as a push to act). Not decided: Edgar's call.

## The seventh template, drafted (NOT submitted)

Document 17 (rule 6, AVI-06) merges several notices of the same day into one message with a single summary template, which makes seven, not six; the six were drafted first because the summary depends on a rule that
Meta's own page does not state: third-party sources say a template parameter cannot hold a line break, a tab or more than four spaces (Meta's error 132018), and the official error-codes page I opened does not
say it. So the summary is written to need none of that: ONE line with separators, at most three notices per summary (the rest go in a second message), and the text of each notice short.

| Name | Body | Variables | Button |
|---|---|---|---|
| `resumen_avisos_v1` | Aviso de Voyage: tienes {{1}} avisos para hoy. {{2}} Respóndeme por aquí si quieres apuntar un abono o ver alguno. | 1 how many, 2 the summary on one line: "Pago por vencer: Julián Rivas a Cancún, $15,000 MXN el 20 dic; viaje próximo: Ana Duarte a Oaxaca el 5 ene" | Entendido |

Sample values for approval: 1 "3", 2 a line like the one above, and the button id's variable "123". It has no per-notice buttons because a tap could not say which notice it answers: the person answers in text.

## Decision of 2026-10-02: the seventh template is NOT submitted yet (a declared deviation from AVI-06)

Edgar left it to my judgment. Merging notices only saves messages when one person has several notices the same day, which will be rare with the first franchises; the summary loses the buttons of each
notice (a tap could not say which one it answers); and it is one more template that Meta may reclassify as marketing. So until the first franchises show how often it happens, **each notice goes out on its own**
(AVI-06 is deferred, not dropped). The draft above stays as it is, ready to be created and submitted when the data says it is worth it.


## Another template, submitted 2026-10-02 (the question that closes a quote's follow-up, CNV-04)

Built with the fourth message of the quote follow-up (document 17): after three follow-ups and an interval, "¿La cierro como perdida?". It is a SEVENTH template submitted (the merge summary `resumen_avisos_v1` above stays drafted, not submitted).
Submitted by the Content API, category UTILITY, language `es_MX`, the same way as the six.

| Name | Body | Variables | Buttons |
|---|---|---|---|
| `cierre_cotizacion_v1` | Aviso de Voyage: la cotización de {{1}} a {{2}} lleva {{3}} días sin respuesta y ya te avisé tres veces. ¿La cierro como perdida? | 1 client, 2 destination, 3 days since the quote (4 the notice's id, in the buttons) | Sí, cerrarla (`notice:<id>:close_quote`), Dejarla abierta (`notice:<id>:keep_open`) |

Content SID: `HXc5fa7cdb4dddec42bd03e191bb76d696`. Status when submitted: `received`. The follow-up templates may be reclassified as MARKETING by Meta (as three of the six were); it is checked when Meta answers.

## Two more templates, submitted 2026-10-02 (drafts with no reply, PED-07)

Written with the notice of drafts with no reply (document 17). They replace the drafted `borrador_sin_respuesta_v1` (still `pending` at Meta, now unused): its text says "la cotización" and would be wrong for a sale draft.
Submitted by the Content API, category UTILITY, language `es_MX`.

| Name | Body | Variables | Buttons |
|---|---|---|---|
| `borrador_pendiente_v2` | Aviso de Voyage: tienes sin terminar {{1}} y le falta {{2}}. ¿Quieres retomarla o descartarla? | 1 what it is ("la cotización de Julián Rivas" or "la venta de ..."), 2 what it lacks ("salida, regreso, precio" or "confirmarla") | Retomar (`notice:<id>:resume`), Descartar (`notice:<id>:discard`) |
| `borrador_por_descartar_v1` | Aviso de Voyage: {{1}} lleva varios días sin terminar y se descartará en un día si no la retomas. ¿Quieres retomarla o descartarla ya? | 1 what it is | Retomar, Descartar |

Content SIDs: `borrador_pendiente_v2` `HXed1d2889ccefde1216f0d8fe8d14fb9b`, `borrador_por_descartar_v1` `HX766dd672d510bc10df92acd2c3670209`. Status when submitted: `received`.
Status check 2026-10-02 (first six): `pago_por_vencer_v1`, `pago_vencido_v1` and `viaje_proximo_v1` pending as UTILITY; `recordatorio_v1`, `seguimiento_cotizacion_v1` and `borrador_sin_respuesta_v1` pending as MARKETING.

## Another template, 2026-10-19: telling the owner what the person did with a reminder (`aviso_equipo_v1`)

Edgar (2026-10-19, after Gisela postponed a reminder he set four times in five days): «necesito enterarme de todo lo que hizo». The bot already told the owner, but only inside the 24 hours after the owner wrote to it (document 11); outside it WhatsApp refuses free text. One template covers every action, because only a phrase of it changes.

| Name | Body | Variables | Buttons |
|---|---|---|---|
| `aviso_equipo_v1` | Aviso de Voyage: {{1}} hizo esto con un recordatorio tuyo: {{2}}. Recordatorio: «{{3}}». | 1 the person's first name, 2 what they did («lo marcó como hecho», «lo pospuso para el dom 18 oct 2026, 10:12», «lo cambió para el …», «lo quitó»), 3 the reminder's text | none |

**The wording differs from the first draft shown to Edgar** («{{1}} {{2}} el recordatorio «{{3}}»»): Meta refuses a template whose variables sit next to each other, so a fixed phrase goes between the name and the action. Same content. Submitted by the Content API (`scripts/plantilla_aviso_equipo.py`), `twilio/text`, category requested UTILITY, language `es_MX`. **The code is inert until the template is approved and its sid is in `TWILIO_TEMPLATE_SIDS`** (`twilio_content.template_configured`): without it nothing is queued outside the window, as before. Inside the window the owner still gets the normal message, free. **Cost:** a UTILITY template outside the window is MX$0.1565 (Meta, Mexico, 2026-07-01 lowest tier); MX$0.5614 if Meta reclassifies it as MARKETING, as it did with three of the first six. **Status:** to be filled in when submitted.

## Another template, 2026-10-23: telling a person they were given access (`acceso_equipo_v1`)

Edgar (2026-10-23) asked for it after it came up that, when the owner adds someone in «Equipo», the bot does not write to them first: the person has to write «hola» and that opens the 24-hour window. This template would let Voyage write first. **Nothing in the code uses it yet**; it only exists so that, if Meta approves it, the option is there without another wait. Recommendation given to Edgar: do not build the send yet (if Meta reclassifies it as MARKETING it costs about 3.6 times more) and keep «write hola first» in the activation script.

| Name | Body | Variables | Buttons |
|---|---|---|---|
| `acceso_equipo_v1` | Aviso de Voyage: {{1}} te dio acceso al equipo de {{2}}. Escríbeme por aquí para empezar. | 1 the owner's first name, 2 the agency name | none |

Content SID: `HX0ddbf20c49bb9c0cf8270c33e67d6e5c`. Submitted as UTILITY with `scripts/plantilla_acceso_equipo.py --enviar`. Status when submitted: `received`. Note: `aviso_equipo_v1` (2026-10-19) was still `received` on 2026-10-23, four days later. Twilio documents `received` as «not yet in review by WhatsApp» and says it generally submits immediately, so a stay that long looks stuck on Twilio's side; a Twilio Support ticket is the next step if `acceso_equipo_v1` behaves the same.

## Another template, 2026-10-25: the check-in notice (`checkin_vuelo_v1`)

The notice the owner of a sale gets one day before each leg of its trip (document 17, addendum of 2026-10-25), asking whether to write the message for the traveler. It is the only notice that carries the question inside its own buttons: nothing opened the 24-hour window before it. **Submitted 2026-10-25, after Edgar approved the text:** Content SID `HXa6736670c9a6b3a56951a99d713398b4`, status `received` when sent (`scripts/plantilla_checkin.py --enviar`; its status: `--estado HXa6736670c9a6b3a56951a99d713398b4`).

| Name | Body | Variables | Buttons |
|---|---|---|---|
| `checkin_vuelo_v1` | Aviso de Voyage: mañana {{1}}. Si viaja en avión, hoy puede hacer su check-in en línea. ¿Te redacto el mensaje para avisarle? | 1 what happens tomorrow with the client («Julián Rivas viaja a Cancún» or «Julián Rivas regresa de Cancún»), 2 the notice's id | Sí, redáctalo (`notice:{{2}}:write_message`), No, gracias (`notice:{{2}}:skip_message`) |

- **One variable for the whole phrase, not two side by side:** Meta does not accept variables next to each other, and the leg changes the verb («viaja a» / «regresa de»).
- **«Si viaja en avión»:** the bot keeps no flights, so it cannot tell a flight from a bus or a stay with no transport; the person decides.
  **The message the person asks for does not repeat it (Edgar, 2026-10-26):** answering «Sí, redáctalo» is the person saying the client flies, so the drafted text says «hoy puedes hacer tu check-in en línea» plainly. Only the notice keeps the conditional; the template is unchanged.
- **Category UTILITY** (information about a booking that exists). Risk: Meta may reclassify it as MARKETING, as it did with three of the first six (`recordatorio_v1`, `seguimiento_cotizacion_v1`, `borrador_sin_respuesta_v1`); the text avoids anything that sells.
- **After approval:** its SID goes into `TWILIO_TEMPLATE_SIDS` of the worker as `"checkin_vuelo_v1": "HX..."`. Until then the clock neither creates nor sends the notice (`notify.tick`, parameter `templates`), so the code is safe to deploy first.


## On Meta directly (2026-10-27): what changes for these templates

The templates above live in Twilio's Content API; sending through Meta's Cloud API (`meta_whatsapp.py`, document 22) needs them in Meta's own account, by NAME. Create each one in WhatsApp Manager with the same name, the same body (`{{1}}`, `{{2}}`... without the notice-id variable) and language `es_MX`;
the quick-reply buttons carry only their TITLES (the table above). The bot sends the button ids at send time as `notice:<notice id>:<action>`, so the variable that Twilio put inside each button id disappears from the template: `TEMPLATES` in `meta_whatsapp.py` says, for each name, how many variables its body takes and which actions its buttons have
(a test compares that table with what `notify.py` builds). `aviso_equipo_v1` and `acceso_equipo_v1` have no buttons. Meta's classification applies as it did through Twilio; the three that were MARKETING there are the ones that go out as a normal message inside the 24-hour window (`notify.FREE_TEXT_IN_WINDOW`).
