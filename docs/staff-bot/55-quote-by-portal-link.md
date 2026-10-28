# 55. Quote search by one-tap link (design, 2026-10-28)

**Status: BUILT, in a PR, not deployed (2026-10-28).** Both sides: the server (`portal_quotes.py`, table `portal_quote_jobs`, route `POST /api/portal-quotes/<job>/results`, agent tool `request_portal_quote`) and the browser extension (`browser_assistant/`: Chrome and Firefox, in the agent's own logged-in HotelDO tab it searches, reads the cards, shows them and, for a link from Voyage, posts them back). The extension was tested on 2026-10-28 in Chrome (laptop) and in Firefox for Android (Edgar's phone) for hotel-only and package; the posting back and the server are covered by tests and were NOT run against production. Edgar's decisions of 2026-10-28: the price quoted is the portal's «Final cliente» (no margin of the person's own), and every salesperson may ask. The points below were the plan; the section «As built» says where the code differs.

## What the person sees

1. The salesperson writes to the bot: «cotiza Cancún del 12 al 17 de noviembre, 2 adultos» (hotel) or «…con vuelo desde México» (package).
2. The bot answers in one line and a link: «Toca para buscar en HotelDO: <link>».
3. The person taps it. It opens in Firefox (or Chrome on a computer) in the portal they are already signed in to; the extension searches and reads. If the session expired, the page shows the portal's login; the person signs in and the search continues by itself.
4. A moment later the bot writes the options on WhatsApp: up to five, cheapest first, per-person or whole-stay as the portal quotes them, the flight block for a package, and the line «Precios sujetos a disponibilidad».

The person's tap is the human act that starts every search; nothing is clicked for them and no protection of the portal is bypassed. Without a signed-in portal there are no results (the bot says so).

## Parts

**A. Table `portal_quote_jobs`** (`tenant_id`, `salesperson_id`, `portal`, `request` JSONB, `token_hash`, `status` pending | link_sent | received | failed | expired, `created_at`, `expires_at`, `received_at`, `result` JSONB, `outbox_key`). Created by `schema.py` like the others (idempotent: deploy the worker first). Row-level security like every tenant table (document 42); the reader role of the query subgraph gets no grant on it.

**B. The token.** 32 random bytes, URL-safe, stored only as a hash. Single use, 30 minutes, valid only to post the result of THAT job. It is not a login and gives access to nothing else. Rate limit per person (at most 5 open jobs).

**C. The link.** `https://<the franchise's portal host>/#v=<base64url JSON>`; the fragment is never sent to the portal. The JSON carries the search (mode, destination, origin for packages, dates, adults, child ages) plus `job` and `token`. The host comes from the franchise's own `portal_links` row named HotelDO (document 54: the real address carries the agency code; the default is the generic page, so a franchise that has not set it cannot use this and the bot says why). The link is BUILT BY CODE, never typed by the model.

**D. The extension posts the result.** `POST /api/portal-quotes/<job>/results` with the token as bearer. The call is made from the extension's background (host permission for the Voyage domain), not from the portal page. The server validates the payload field by field (at most 50 hotels; names 120 characters; amounts positive numbers; currency MXN or USD; flags booleans; flight legs at most 4) and refuses the rest. The extension's declaration of collected data changes from «none» to what it sends (the portal's prices and the search); the privacy notice changes with it (open, with the lawyer).

**E. The agent's tool `request_portal_quote`** (document 50: tools are the bot's own functions; the agent never writes an operation). It validates the same fields as the extension, creates the job and returns the link. The agent says at most one short line; the link and the later results are written by code. It refuses when the franchise has no HotelDO address, when the person has too many open jobs or when the person may not (document 44). **DECISION:** who may request (every salesperson, or only owners at first).

**F. The result message** is rendered by CODE from the stored result (the same rule as lists and cards, document 50: the model does not rewrite figures), written to the outbox with the job as its idempotency key (document 27), so a retry never sends it twice. The model never sees the portal's text in this version, so a hostile hotel name cannot become an instruction; the renderer strips control characters and markup. **DECISION:** the price quoted. Default = the portal's own «Final cliente» (base + the franchise's commission); the alternative «base + the person's own margin» needs a margin setting per franchise or per person, which does not exist yet.

**G. Failures, said once.** The extension posts `failed` with a reason when the portal shows no results or a verification (the bot tells the person at once, in words). If nothing arrives in 10 minutes the bot writes one line: «No recibí los resultados de HotelDO. ¿Abriste el enlace?». The job expires at 30 minutes. A late result for an expired job is refused.

## What it depends on

- The person must have written to the bot first (WhatsApp's 24-hour window); the reply and the later results are free text inside it. No template is needed for this flow.
- Twilio or Meta: the same outbox sends either. A link of about 300 characters is fine in both.
- The portal session is the person's. The first tap of the day may land on the login page; that is the expected path, not an error.
- Firefox must be the phone's default browser, or WhatsApp opens the link in Chrome, where the extension does not exist (seen on 2026-10-28). On a computer, any browser with the extension.

## Evals and tests (before any PR)

Scenarios with the real model, each by exact name (about $0.015): the request with all data; the request missing a date (it asks, then creates the job); a request while the franchise has no HotelDO address; a second request while one is open; the result arriving (rendered message, once); the result arriving twice; a result for an expired or another person's job (refused); a `failed` result. Tests without a model: token single use and expiry, payload validation, tenant isolation, the renderer against hostile names, the outbox key.

## Declared deviations and risks

New agent tool and a new route outside the Twilio/Meta webhooks; a table and an endpoint the bot did not have. No feature flag (Edgar's rule): the way back is reverting the PR and redeploying `staff-bot-worker` then `staff-bot-web`. Not verified: that HotelDO keeps its card layout (the extension's reader was written from two weeks of pages, last checked 2026-10-28), that its protection tolerates many people tapping many links (tested with a handful of searches on one account), and that Android keeps the page alive for the seconds the read takes if the person leaves Firefox at once. Terms of use of each portal and the franchise contract: the lawyer.

## Out of scope here

Travel Inn and Xiinbal (server-side providers that must be revived and checked; their results would join the same message), the PDF with photos, margins per franchise, and an API from HotelDO (the better end state: nothing of this would be needed).

## As built (2026-10-28)

**Where.** `staff_bot_v2/portal_quotes.py` (request, link, job, token, result, message), `schema.py` (table `portal_quote_jobs`, listed in `TENANT_REFERENCES`), `webhook.py` (the route), `agent_tools.py` (`request_portal_quote`) and `agent.py` (one definition, rule 16 and a clause of the general-advice definition), `wording.py` (a ninth line of `CAPABILITIES`: the greeting and «no entendí» say it; two tests that counted the lines now count 15 and 8). Extension: `browser_assistant/` (`README.md` there). Tests: `tests/test_portal_quotes.py` (38, real Postgres), the extension's 24 node tests and 21 Chromium tests (the Chrome build loaded for real against a faked portal and a faked Voyage), and the contract between both sides: what the extension really sent passes `clean_result`.

**Measured with the real model (Haiku 5.5, `evals/staff_v2/agent_portal_quote.py`, 2 runs per case, $0.012):** 10 cases, every run ok: three requests with their data create exactly one job with the right mode, dates and travellers, no draft and no proposal, the link in the message; two requests with something missing ask and create nothing; four messages that are NOT a search (registering a quote, a quote with its data, a general question, the person's own sales) create nothing; a franchise without its own HotelDO address creates nothing and is told where to set it. Counts are small and the cases are ours, not from real chats.

**Where it differs from the plan above.**
- **G: the 10-minute reminder is NOT built.** A browser that reports a failure (verification, no results, wrong page) tells the person at once; if the browser never reports, the person hears nothing and the job expires at 30 minutes. A clock tick for it is the next step.
- **Price:** only «Final cliente» (Edgar's answer); the extension's own-margin option was removed.
- **Who may ask:** every salesperson (Edgar), so no permission check beyond the franchise and the person the turn already carries.
- **The list of hosts the extension may post to** is a constant in `lib.js` (`CALLBACK_ORIGINS`) and in the manifests' host permissions: the Railway address of `staff-bot-web`. Moving to a custom domain needs a new version of the extension.
- **The message is rendered twice**, in Python (`portal_quotes.render_result`, what the bot sends) and in JavaScript (`lib.js` / `overlay.js`, what the panel on the portal shows). They are kept alike by hand; a change in one needs the other.
- **`data_collection_permissions`** of the Firefox build is now `searchTerms` and `websiteContent` (the extension sends the search and the portal's prices to Voyage). The privacy notice must say it (open, with the lawyer).
- Two tests already failed on a clean `master` and are not touched: `test_postgres_durability::test_dedicated_schema_via_search_path_in_the_dsn` (no `public.checkpoints`) and `test_prompt_standard` for `classify_request` (a phrase of the evaluation sets).

**To put it to work (in this order).** (1) Deploy `staff-bot-worker` (it creates the table on boot), then `staff-bot-web`. (2) Each franchise needs its OWN HotelDO address in the panel (Proveedores, the «HOTEL DO» link with `ag…-hoteldo.e-agencias.com`): while it keeps the generic default the bot says so and sends nothing. (3) Each person installs the extension (not published yet: a signed `.xpi` for Firefox, «load unpacked» for Chrome) and sets Firefox as the phone's default browser, or WhatsApp opens the link in Chrome. (4) The person must have written to the bot first (24-hour window). **Rollback:** revert the PR and redeploy both services; the table is harmless and stays.

## Filters (2026-10-28, second PR)

**What.** The person can ask for the options to be narrowed: `min_stars` (5 = only five-star), `all_inclusive`, `beachfront`, `max_total` (the budget for the WHOLE party, in pesos), `min_rating` and `free_cancellation`. Two ways in, both through the agent: `request_portal_quote(..., filters)` when the person asks with the search, and a new tool `refine_portal_quote(filters)` when the options already arrived and the person narrows them («solo 5 estrellas»): the stored result is filtered again by code, with no new search, and sent as it is. The filters of a refinement REPLACE the earlier ones (the agent passes every filter that should apply now).

**Where.** `portal_quotes.py`: `clean_filters`, `apply_filters`, `describe_filters`, `refine_latest`; the result now keeps each card's `rating` and `zone`. Filters stay with the job and are applied when the result arrives; they are never sent to the browser (the link does not carry them). The message says them («Filtros: 5 estrellas, todo incluido. De 20 opciones, 4 cumplen.») and, when none meets them, says so and offers to drop one. A result older than 6 hours is not re-filtered (the prices moved).

**What is NOT a filter, on purpose.** The airport of departure, the airline and the stops. In a package they belong to the flight of each combination, which the list cards do not show; they are on the flight page («Cambiar vuelo»), where the portal filters on ITS side (seen 2026-10-28: the page answers in pages of 10 with `hasRefineParameters`, and the AICM filter left 684 itineraries). The tools tell the agent which key was not applied and the agent says so in one line; the link message names the filters that will be applied.

**Named heuristics.** `beachfront` reads the card's one line of free text: «frente al mar / a la playa», «junto al mar / a la playa» and «a pie de playa» count; «cercano a la playa» and «cerca de Playa Delfines» do not. What would replace it: a beachfront flag in the portal's own data. `all_inclusive` is the exact plan «Todo Incluido»; «Todo Incluido (opcional)» is an upgrade and does not count. The budget: a hotel-only price already is for the party; a package price is per person and is multiplied by the adults; with minors (priced differently by the portal) that one filter is skipped and the message says so.

**A fault found with the real model and fixed in code.** With filters the agent sometimes called `request_portal_quote` twice in one message and the person got two equal links (2 jobs). Now a second call in the same message is refused (`portal_link_sent`), not discouraged in the prompt.

**Measured (Haiku 5.5, `evals/staff_v2/agent_portal_quote.py`, 3 runs per case, $0.025):** 15 cases, every run ok: the creation cases of the first PR; stars + all inclusive and beach + budget land in the job's filters with the right values; a request «que salga del AICM» creates the job with NO airport filter and tells the person; «solo 5 estrellas» and «que sean todo incluido» over a seeded result show exactly the right hotels and create no new job. 914 tests of the touched areas pass (69 here, real Postgres); the two that already fail on `master` are untouched. Counts are small and the cases are ours.

**Next.** The flight options of a package (the flight page: airport, airline, stops, price per flight) are a separate step: reading the portal's own answer (it carries every itinerary's segments, airports, stops, baggage and price) is richer and steadier than reading the drawn cards, but the filters and the next pages are requested by the page itself, so the extension would have to tick the portal's checkboxes. To be tested on the sub-account before anything is built.
