# The service: webhook, downloads, worker (2026-09-29)

What runs on Railway for `staff_bot_v2`, and the decisions taken to build it. Code: `staff_bot_v2/webhook.py`,
`twilio_media.py`, `runner.py`, `service.py`. **Nothing points Twilio's number at it yet**: that is the "webhook switch"
of document 18, behind its own gate.

## Two processes, one codebase
| Process | Command | Does |
|---|---|---|
| web | `gunicorn "staff_bot_v2.service:make_web_app()" --bind 0.0.0.0:$PORT --workers 2 --threads 4` | Receives Twilio's POST, serves `/d/<token>` and `/health`. Only stores. |
| worker | `python -m staff_bot_v2.service worker` | Claims bursts, runs the graph (`runner.py`), sends the outbox. Two threads; if the sender dies the process exits so Railway restarts it. |

`service.py` is the composition root: the only file that reads the environment. It refuses to start half configured.

## Environment
`DATABASE_URL`, `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`, `TWILIO_WHATSAPP_NUMBER` (names of the old bot kept),
`PUBLIC_BASE_URL` (https, exactly what is configured in Twilio's console: the signature covers the URL),
`DOWNLOAD_LINK_SECRET` (16+ characters), the bucket (`BUCKET`, `ENDPOINT`, `ACCESS_KEY_ID`, `SECRET_ACCESS_KEY`, `REGION`),
`ANTHROPIC_API_KEY`, and **`LANGGRAPH_STRICT_MSGPACK=true`** (set in the service's environment, not in code: langgraph reads it
once at import; the worker refuses to start without it).

## Webhook decisions
- **The signature is checked first and cannot be turned off** (`RequestValidator`, 403 otherwise; the app refuses to be
  built without the token). The old bot's `/whatsapp` doesn't check it: anyone who knows the URL can write as anyone.
- **Who writes comes from the phone number**, matched to a salesperson by the last ten digits (a Mexican mobile is written
  with or without the 1). No match, or the same number in two franchises: ignored and logged, never guessed.
- **Answers Twilio in milliseconds**: the message is stored (idempotent by `MessageSid`, so Twilio's retries are no-ops) and
  the file is NOT downloaded there; the worker downloads it (`twilio_media.py`).
- **Stored shape** (the convention of `runner.py`): a tap is `{"button": {"id","label"}}` with no text; a file is
  `{"url","mime","name"}`. WhatsApp puts a document's name in `Body`; a body that looks like a file name is the name, otherwise
  it is made from the type (same as the old bot). Several files: several inbox rows (`sid`, `sid:1`...).
- **Voice notes** get one honest sentence back ("Todavía no entiendo audios...") instead of silence; transcription is slice 8.
- **Media download guards**: https only, Twilio's hosts only (and the CDN they redirect to), the account credentials go only to
  Twilio's own hosts (never to a redirect target), at most 16 MB + 1 byte read, timeouts. `[NEEDS CLARIFICATION]` which CDN
  hosts Twilio redirects to isn't documented: `.amazonaws.com` is an assumption a first real download settles.

## Downloads (`/d/<token>`)
The token (document 09) carries document, franchise and its own expiry, signed. The file is read from that franchise's folder of
the bucket and served with its stored type, `nosniff`, `no-store`; PDF and images inline, everything else as an attachment.
Expired is 410, anything else that fails is 404, and neither reveals whether the document exists. Web links and pending
documents have no file to serve.

## DEVIATION, reversible: questions go out as text on Twilio
The Twilio adapter only knew text and attachments (`NotImplementedError` for the rest), yet the bot's questions are buttons and
lists. Twilio sends those through its Content API (a template per message shape, sent by `ContentSid`), and the fields that bring a
tapped row back to the webhook are documented for quick-reply buttons (`ButtonText`, and the button `id`) but **not for
list-picker rows** in what was read on 2026-09-29. So `outbound.text_for_channel` sends them as text ("1. Marisol Ruiz — Cancún ...
Escribe el número o el nombre.") and the option matcher, which already understands numbers, names and "el de Cancún",
takes the answer. The waiting-request question ("Sí, sigue / Ya no") is answered by typing "1", "sí" or "2", "no"
(whole-message matches only: "no, cancela la de Julián" is a new request). **To switch to real buttons:** implement them in
`TwilioSendProvider.send`, try them on a real number, confirm what a tapped list row sends. Nothing else changes.

## Bugs found while wiring (each with a test)
- **Every real message would have gone out EMPTY.** `respond` writes the contract's `{"type","body"}`; the Twilio adapter read only
  `{"text"}`, the shape the slice 0 tests used. Found by sending `respond`'s own messages through the adapter with a fake client.
- **A database error inside a turn broke the failure path too.** The connection was left in a failed transaction, so recording the
  failure raised on the same connection and the person got silence. `run_turn` now rolls back first.
- `LinkError` now says whether the link `expired` (410) or never worked (404).

## Proved
`tests/test_service.py`: a message POSTed to the webhook, signed the way Twilio signs, is claimed by the real worker, goes through the
real graph on a Postgres checkpointer, and is delivered by the real sender to a fake Twilio. In a fresh process with
`LANGGRAPH_STRICT_MSGPACK=true`, two turns on Postgres restore the state with no "Blocked deserialization" in the log (strict mode
does not crash on a non-plain value: it logs and degrades it, so the log is the check; verified with a dataclass in the state).
`tests/test_webhook.py`: 50 tests, 22 mutations of the webhook and the downloader, all caught except two redundant layers
(tenant filter behind the bucket's own tenant check; the body-size cap behind Werkzeug's default).

## Deploying it (2026-09-29): its own database, one image, two services
**The first service must NOT use the production Postgres.** The old bot and the panel keep using the production tables until the
webhook switch (document 19), and the new schema collides with some of them. So a NEW Postgres service, empty, and:
- `python -m staff_bot_v2.service init-db` builds the schema. It **refuses any database that already has a table** (proved
  against a real one: it raises and leaves everything as it was), so pointing it at production by mistake does nothing.
- `python -m staff_bot_v2.service seed-franchise --franchise "..." --salesperson "..." --whatsapp "+52..."` inserts one franchise and
  its owner (insert only; a repeat fails on the unique keys); `--sample-operations` also adds three invented quotes (Julián/Japón, Marisol/Cancún, Fernando/Punta Cana), because registering does not exist yet and there would be nothing to attach a document to. The webhook only answers numbers of an ACTIVE salesperson.

**One image**, `Dockerfile.staff_bot_v2` (not the old bot's Playwright image), built and smoke-tested locally: no role or missing
variables stop it with a clear message, the web role answers `/health` and refuses an unsigned webhook (403). Two Railway services from
the same repo, each with `RAILWAY_DOCKERFILE_PATH=Dockerfile.staff_bot_v2` and `SERVICE_ROLE=web` or `SERVICE_ROLE=worker`. The web
service gets a public domain (that is `PUBLIC_BASE_URL`); the worker needs none and must run as exactly one replica.

Then, in this order (what the person doing it has to decide is in the last two):
1. New Postgres, and a bucket, in the project. `LANGGRAPH_STRICT_MSGPACK=true` on both services **first**.
2. Variables (above). `DOWNLOAD_LINK_SECRET`: `python -c "import secrets; print(secrets.token_urlsafe(32))"`, never the old bot's.
3. `init-db`, then `seed-franchise` with the phone of whoever will test (a shell on the worker, e.g. `railway run`).
4. Twilio: a **sandbox or a separate test number, never the production one**, with its incoming-message webhook set to
   `PUBLIC_BASE_URL/webhook/whatsapp` (HTTP POST). `PUBLIC_BASE_URL` must equal it exactly: the signature covers the URL.
5. Write to it from the real phone. This settles what nothing local can: the media CDN host, what a phone shows for the text questions,
   how long a turn takes (the lease is 300 s, derived from the model call bounds, see document 06), and that a signed link opens on a phone. Check the bucket's encryption at rest.
6. The production reset and the webhook switch stay behind document 18's gate.

## Still open
- Twilio Content API buttons and lists (above). Real audio transcription (slice 8).
- The alert to the owner when a failure happens while writing (there is no write path yet).
- A burst that reaches manual review after crashes tells the person nothing (only the failed queue and the log).
- No rate limit on the webhook or the downloads (the signature and the token are the controls today).

## Cutover to production, reversible (2026-09-29, decided with Edgar: the old bot no longer matters)
Document 18's gate (parity, five days of real use) was Edgar's own, and he lifted it. What is NOT thrown away is the way back:
**the new service gets its OWN database and the old one is never touched**, so the switch is a single setting in Twilio and undoing it
is the same setting. The plan in document 19 (reset the production database in place) is replaced by this one; it costs one small
extra Postgres and buys a rollback that takes a minute.
1. New Postgres, new bucket, two services (above), the production Twilio credentials copied from the old service's variables.
2. `init-db` on the new database, then `copy-franchises --from-env OLD_DATABASE_URL --owner-whatsapp +52... --owner-whatsapp +52...`.
   It copies the franchises and their salespeople with their ids from the old database through a READ-ONLY connection (nothing
   there changes), replaces the seeded `admin` tenant, marks the named numbers as owners (the old database has no such column; a number
   that matches nobody stops everything), and leaves out the scraper credentials and the per-tenant Twilio account credentials.
   Refuses a target that already has franchises. 8 tests.
3. In Twilio, the production WhatsApp sender's incoming-message webhook goes to `PUBLIC_BASE_URL/webhook/whatsapp`. **Write down the old
   URL first: that is the rollback.**
4. Write from a real phone. If anything is wrong: put the old URL back. The old bot, its database and the panel are as they were.
5. What stops working while the new URL is set: the old bot's conversations and the panel's live data (the new service doesn't write
   the old tables). Registering, querying, changing, payments, reminders and suppliers don't exist in the new bot yet and answer "eso todavía
   no lo sé hacer": **the salespeople lose those functions until their slices are built.** That is the real cost of switching now.

## `/debug/conversation` (2026-09-29): watching a test without copying and pasting
`GET /debug/conversation?number=<phone>&limit=20` returns the last messages in and out of one salesperson (inbox and outbox, oldest first, with
the delivery status of what went out). **It exists only when `DEBUG_TOKEN` is set** on the web service; the token goes in the `X-Debug-Token` header
(never the URL, which is logged) and anything else, including a wrong token and an unset variable, answers 404 like a route that isn't there.
Scoped to the one salesperson (not their colleagues, not another franchise), capped at 100. It shows clients' messages: turn it on to test, delete the
variable afterwards. 9 tests; the guard and both scope filters were mutation-checked (one survived until the colleague test was added).

## Status update (2026-09-30)
The worker prunes LangGraph's checkpoints at most once a day, before a turn (`service.Pruner`): it logs "pruned N old checkpoints" (N is how many it deleted; the first message after a start prunes). If it fails the turn goes on and the failure is logged. `service.Connection` also rolls back a connection left in an aborted
transaction before handing it out. No new environment variable.

## Status update (2026-09-30): real WhatsApp buttons (environment and commands)
New optional worker variable **`TWILIO_CONTENT_SIDS`**: a JSON object of shape -> Twilio Content sid, made by `python -m staff_bot_v2.service create-content` (needs `TWILIO_ACCOUNT_SID` and `TWILIO_AUTH_TOKEN`; it reuses templates named `voyage_buttons_1..3` if they exist, so a second run creates no copies).
Templates created on 2026-09-30: `{"quick_reply_1": "HX162e800503ebfd2f067f355fc44686fc", "quick_reply_2": "HX53502ddca809ac457cb2561d60dc856f", "quick_reply_3": "HX3655416cd5971e747220ce522a5b5f78"}` (not secrets). A malformed value stops the worker at start; absent means numbered text. The worker logs
"buttons: real (3 templates)" or "buttons: numbered text". To turn them off: delete the variable. To go back to text after a bad day: same. **Rollback is one variable.**

### The panel's CRM screens read from the staff bot (2026-10-04)

**Why:** the panel (`frontend/`, Next.js) shows trips, clients, commissions, reports, what is due and documents. It stores nothing: each tab asks a server. That server was the OLD Flask app, which reads the old CRM tables (`ventas`, `clientes`...). The staff bot writes to its own database (`operations`, `clients`...), so what Gisela and Edgar register by WhatsApp was invisible there.
**What (staff_bot_v2/panel_api.py):** the seven calls the screens make (`/api/crm/ventas`, `clientes`, `comisiones`, `reportes`, `proximos`, the documents of a sale, and one document: download inline and delete), answered from the new tables with the SAME shape of data, so the screens do not change. The keys are checked in the tests against what the screens read. Vocabulary: `vendida` is an active sale, `cotizada` an active quote, `cancelada` a sale cancelled or a quote lost; the reports leave out «Error de captura», as before.
**Two servers behind one panel (the Strangler Fig pattern, [Azure Architecture Center](https://learn.microsoft.com/en-us/azure/architecture/patterns/strangler-fig), [Fowler](https://martinfowler.com/bliki/StranglerFigApplication.html)):** the panel's own proxy (`frontend/src/app/api/[...path]/route.ts`) sends ONLY those seven paths to `STAFF_BOT_URL` and everything else, login included, to the old server (`FLASK_URL`). Without `STAFF_BOT_URL` nothing changes. The old screens (monitor, history, transcripts, errors, pending, admin, the supplier searches) belong to the old product and the client-facing bot: untouched.
**Login:** it stays in the old app, which already knows the franchise door and each person's door. The staff bot only READS that session: the cookie is signed with the old app's `SECRET_KEY`, given to this service as `PANEL_SESSION_SECRET` (a Railway reference to the old service's variable, `${{web.SECRET_KEY}}`: its value is never read or copied by hand). The tenant ids and the salesperson ids are the same in both databases (`provision.copy_franchises` copies them with their ids), so a session of the old app means the same franchise here. Without `PANEL_SESSION_SECRET` the routes are not even registered. A session signed with another secret is not believed (test).
**Declared deviations / limits:** (1) the session is the franchise's, not a person's: the bot's rule «a commission is seen only by who registered it or by the franchise owner» is NOT applied here (the old panel did not either), and sensitive documents (passports, IDs) are listed to anyone with a session. (2) Totals add amounts of different currencies together, as the old panel did. (3) This service now depends on the old one for login; if the old one is off, nobody can open the panel. (4) The old CRM extraction endpoints (`/api/crm/extraer`, `extracciones`) are NOT served here: the staff bot replaced that flow.
**Verified:** 21 tests against a real Postgres (shape, isolation between franchises, cookie of another app with the same secret read, forged cookie refused, corrected payments not counted twice, documents served as bytes with the right type); and by hand in a real browser: the panel (Next.js) against a stand-in for the old login and this service with sample data: Resumen, Viajes with the drawer, Clientes, Comisiones and Reportes answered 200 and showed the figures of the data (sold $100,500, owed balance $32,500, conversion 40%). NOT verified: the deploy itself (Railway variable reference, Vercel variable) and the panel against the real old server.

### The panel never adds two currencies (2026-10-04, `panel_api.py`, `frontend/src/components/panel.tsx`)

**Found in the real chat after the first real sale.** The summary said «Vendido $15,988» with no currency (the sale was in USD): `dinero()` defaulted to pesos, and the totals (the cards of Resumen, Viajes, Comisiones and Reportes, and what a client bought) added every sale as if they shared a currency. The commission was shown in the sale's currency in two places (the table and the drawer), so a commission of 20,500 pesos would have read `$20,500 USD`.
**Built:** (1) the API gives each total per currency: `vendido_por_moneda` per client (was `vendido`), `monto_por_moneda` per status in the report (was `monto`), and every commission row carries `moneda` and `moneda_comision`; (2) the cards show one line per currency, pesos first (`sumarPorMoneda`, `lineasDeDinero`, `montosDe`); (3) every amount names a currency that is not pesos, and the commission is always shown in `moneda_comision`.
**Not built, asked for by Edgar:** an ESTIMATED peso equivalent next to each amount in dollars, marked «est.», from a daily rate of the sale's date (the rate of the day of Megatravel is not known and nobody remembers it); the source and the schema are still to be chosen.

### The panel shows an ESTIMATED equivalent in pesos (2026-10-04, `rates.py`, `panel_api.py`, table `exchange_rates`)

**Asked for by Edgar** («el equivalente estimado en pesos junto a cada monto en dólares»). The rate of a sale in dollars is the wholesaler's rate of the day it was paid (Megatravel's for Edgar), and nobody records it or remembers it, so the panel does NOT pretend to know it.
**Decided:** the source is the European Central Bank's daily reference rate through [Frankfurter](https://frankfurter.dev) (free, no key, one rate per business day; a weekend takes the previous business day). Banxico's FIX is the legal rate for obligations in foreign currency payable in Mexico, but its API needs a token; it can replace the source later by changing `rates.fetch_from_api`. Checked on 2026-10-04 with real calls for a weekday, a weekend and the latest day.
**Built:** `rates.Rates` answers from the table `exchange_rates` (one rate per currency and day, kept forever: the rate of a past day never changes) and asks the API only for a day it does not have, at most 8 times per request, with a 4-second timeout; any failure is «no estimate» and nothing is stored. The day used is the booking day of the sale (`sale_date`, else the date it was registered); a day that has not come uses the latest rate. The rows of `ventas` and `proximos` carry `tipo_cambio` (and `tipo_cambio_comision`); the totals (`comisiones`, `clientes`, `reportes`) carry `*_mxn_estimado`, summed per operation, and a total in pesos is `null` unless EVERY amount in it has a rate. The panel shows «$… MXN est.» under a dollar amount in the tables and in the drawer; a total card shows the original currency and offers «MXN» on hover (always visible on touch screens): a click shows the estimated total in pesos, with «Original» to go back, and the monto says on hover what it is («Tipo de cambio de referencia del BCE del día de cada venta»). Never for pesos. **What the rate is NOT:** it is not Banxico's, not today's and it is not recalculated each day: each sale uses the rate of its own booking day, stored once.
**Declared:** (1) it is an estimate and says so: the real figure is what the payment's own amounts say; (2) the tests never call the API (`rates_fetch` is injected; without it nothing is estimated); (3) the panel was type-checked (`tsc`) but its new lines were not looked at in a browser.

**The pesos really paid count as exact (2026-10-04, PAG-11).** `ventas` rows carry `pesos_pagados` and `cubierto_en_pesos`; the commission rows carry `vendido_mxn_exacto`; the total of a sale in dollars in pesos is the pesos really paid plus the rest of the price estimated at the rate of the booking day, and it ends in «pagados» when nothing is left to estimate. The card's hover text gives the exact part and the estimated part. The «MXN» view of the cards is a preference saved in the browser and shared by every card and screen.

**What is still to be paid uses TODAY's rate (2026-10-04, decided with Edgar).** The sale itself, its commission and what was sold are worth the rate of the booking day; the balance (the saldo of «Por liquidar», the tables and the drawer) would be paid now, so `ventas` and `proximos` rows carry `tipo_cambio_hoy` and the balance's estimate uses it. The hover text says so («Con la tasa de referencia de hoy (así se pagaría ahora)»).

## The Staff Bot monitor in the panel (2026-10-05, Edgar: «en administración, monitor, agrega ahí el monitor para este bot»)

**What it is.** The panel's Monitor screen (`/dashboard/monitor`, where the administrator already sees the conversations of the old clients' bot) gets a second tab, **Staff Bot**: one entry per person of a franchise who talks to this bot over WhatsApp (their name, the franchise, the last four digits of the number, how many messages, when was the last one, the last two lines) and, on tap, the whole conversation as a chat (`/dashboard/monitor/staff/<franchise>/<person>`), with the bot's buttons shown as labels and the person's taps as «[botón] Confirmar». **The number that matters: «fallos»**, the bot's answers that begin with «No estoy seguro», «No lo hice», «No pude» or «No encontr» (`panel_api.FALLBACK`): until now it was counted by hand with a script (the baseline of 2026-10-05: 12 of 30 typed messages), and now it is in front of the administrator, per person and in the chat (a fallback is drawn in amber).
**Server.** Two read-only routes in `panel_api.py`, registered only when the panel session secret is set, like the others: `GET /api/crm/monitor` (the list, across franchises) and `GET /api/crm/monitor/<franchise>/<person>` (a chat, the last 300 messages, oldest first; 404 if the person is not in that franchise). **Who may ask: only the administrator**, the `is_admin` flag the old app puts in the session and that already guards its monitor (401 without a session, 403 with a session that is not the administrator's): the screen shows names of clients, phones and sometimes passport data. **Nothing can be changed from here:** there is no archive and no delete, and the tests prove that a DELETE and a POST answer 405. The panel's proxy sends these two routes to the Staff Bot's server (`STAFF_BOT_URL`), like the CRM tabs.
**Declared limits.** It reads `inbox` and `outbox` as they are: a message whose person was not identified (`vendedor_id` null) is not listed; a voice note or a file shows as «[audio]» or «[text]», not its content; the list is the 100 most recent people. Tests: 6 (`test_panel_monitor.py`) and the 32 of the panel API still pass; the screens were type-checked and linted, **not viewed in a browser**.
**«Contar desde ahora» (2026-10-05, Edgar: his chat said 12 fallos, many already fixed; deleting the conversation was the other option and was NOT done: it is irreversible and it erases the baseline the fixes are measured against).** The Staff Bot tab has a button that puts the counter at zero from this moment without deleting anything: the cut-off moment is kept in the administrator's browser (`lib/staff-monitor.ts`, `useSyncExternalStore` like the peso toggle of the cards: a way of LOOKING, not data of the bot), the list asks `GET /api/crm/monitor?desde=<ISO>` and the server counts `fallos` from that moment and `fallos_antes` before it (a `desde` that is not a date counts everything), the list shows «N fallos desde hace 2 h (12 antes del conteo)» and the chat draws the fallbacks before the cut-off dimmed, with «fallo antes del conteo». «Contar todo» undoes it. Test: `test_counting_since_a_moment_keeps_the_history…`; the panel API's tests still pass; tsc and eslint clean; not viewed in a browser.
