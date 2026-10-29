# AI provider and WhatsApp channel (draft, 2026-09-26)

Two decisions the plan took as settled and that Edgar asked to review: whether Anthropic is the most suitable model provider for this bot, and whether the WhatsApp channel stays on Twilio.
The decisions marked as a proposal were resolved by Claude on Edgar's delegation; they can be reverted. What couldn't be verified carries `[NEEDS CLARIFICATION]`.

**Bias notice:** whoever writes this is an Anthropic model. That's why the conclusion of part A doesn't rest on my opinion but on a comparison with the project's own data.

## A. Model provider

### What this bot demands of a model
1. Mexican Spanish, with very short messages that are only understood with context ("2", "Marisol", "Sin respuesta"): more than half of the real messages.
2. Structured output that meets a schema (contracts, document 20), without inventing data.
3. Reading PDFs and images of wholesalers' itineraries and quotes.
4. Low latency on the short things (routing in about 2 seconds) and low cost.
5. Handling of clients' personal data (names, phone numbers, itineraries).
6. Audio: today it's solved with a speech-recognition step before the model (document 06), so it **doesn't depend on the model provider**. Verified 2026-09-26:
   - **Anthropic doesn't accept audio** (its models API only declares image and PDF as input).
   - **OpenAI does:** the `gpt-audio` model accepts audio and returns text or structured output (per its models page, via a search summary), and there are separate transcription models (`gpt-transcribe`, `whisper-1`; official documentation, with a language hint `es`).
     **But the official list of transcription formats is mp3, mp4, mpeg, mpga, m4a, wav and webm, with no ogg or opus**, and the limit is 25 MB. A WhatsApp voice message usually arrives as ogg with the opus codec (my own knowledge, not verified with a real audio), so it would have to be converted first.
   - **Google Gemini does, and with ogg and opus in its official list** of formats; it counts 32 tokens per second of audio (1,920 per minute), that is, on the order of a thousandth of a dollar per minute at Gemini 3.1 Flash-Lite's audio price (0.50 dollars per million audio tokens; my own calculation).
   - **Reading the audio directly with the model** (without transcribing first) is possible with OpenAI and with Google, but it would lose the text the bot shows ("this is what I understood") and the transcription confidence that decides when to ask. The separate step is kept and slice 8 compares both paths with real audios.

### Prices (dollars per million input and output tokens)
| Model | Price | Source |
|---|---|---|
| Claude Haiku 4.5 | 1 / 5 | Anthropic official |
| Claude Sonnet 5 | 2 / 10 | Anthropic official |
| Claude Opus 5.5 | 4 / 20 | Anthropic official |
| Gemini 3.5 Flash-Lite | 0.30 / 2.50 | Google official |
| Gemini 3.1 Flash-Lite | 0.25 / 1.50 (audio input 0.50) | Google official |
| Gemini 3.8 Flash | 0.75 / 3.75 until 2026-12-31; afterwards 1.50 / 7.50 | Google official |
| OpenAI GPT-5 mini | 0.25 / 2.00 | Third party (price aggregators); OpenAI's official page returned 403 |
| OpenAI gpt-5.6-luna, terra and sol | 0.20 / 1.20; 2 / 12; 5 / 30 | Third party |
Google's and OpenAI's small models cost 3 to 5 times less per token than Haiku 4.5. **Even so, the model's cost doesn't decide:** according to CLAUDE.md a franchise spends about 2 dollars a month on the model, and as seen
in part B, messaging weighs several times more.

### Data privacy
- **Anthropic (official, `platform.claude.com/docs/en/manage-claude/api-and-data-retention`):** retained data is never used for training without express permission; message content isn't retained by default, except on the "covered models"
  (Fable 5, Fable 5.1, Mythos 5 and Mythos 5.1), which require 30 days of retention. The models we propose (Haiku 4.5, Sonnet 5, Opus 5.5) aren't among them.
- **OpenAI and Google (third-party summaries):** neither trains on API data by default; Google stores inputs and outputs for 24 hours by default and it has to be turned off per project. I didn't read their official policies.
- **Pending for any of the three `[NEEDS CLARIFICATION]`:** clients' data goes out to servers in the United States. What Mexican law on personal-data protection held by private parties requires (transfers and privacy notice) has to be reviewed,
  along with each provider's data-processing contract. I didn't verify it and I'm not a lawyer.

### What I know and what I don't
- **Not verified:** which model best understands your salespeople's short Spanish, which reads your PDFs best, which meets the schema best. I found no reliable source that answers this for this case, and public indexes don't measure your task.
- All three families offer structured output and tools. Since the contracts (document 20) are JSON schemas, they're portable: they don't tie us to a provider.
- The bot already has Anthropic integrated and recorded (recorder, cache, strict tools), so switching has a real cost.

### Proposal
1. **Anthropic stays as the starting provider.** There's no evidence to change it and there is a switching cost.
2. **Compare with data, not opinion.** A new slice 0 task: a three-provider comparison (Anthropic, a small Google model and an OpenAI one) on the short, closed tasks: the router (89 cases), the file classifier, the cancellation reason
   and the payment, plus the extraction of `evals/crm/run.py` for PDFs. It measures accuracy, latency and cost per run. Estimated cost: 1 to 3 dollars per provider with the figures above (my own estimate). (Adapters for the three providers built and verified with real calls, document 29; the full comparison is blocked until the slice 1 nodes exist.)
3. **Switch a node only if it wins with data:** equal or better accuracy and lower cost or latency. Each node can have its own provider because each one already has its contract.
4. **A minimal interface for calling the model** (node input, schema, validated output) with one adapter per provider, abstracting no more than that: each one's own features (cache, strict tools, PDF reading) are used inside its adapter.
5. **Risk of depending on just one:** if the provider goes down, the bot goes down. A second backup provider isn't a priority now; it's noted for when there are real customers.
The speech-recognition provider decision is separate (slice 8): test 5 to 10 real audios with at least two providers.

## B. WhatsApp channel: Twilio or Meta direct

### What Edgar said and what I find
Edgar prefers to stay on Twilio. I don't find a prior decision in this project to "stay on Twilio": what there is, is that the design isolates the provider in an adapter ("Twilio today, Meta direct later", documents 16 and 17), and that the plan
called for starting the migration to Meta in phase 0. I put that last part in, and it came from the CLAUDE.md that predates the redesign ("migrate from Twilio to Meta"). With Edgar's preference, the decision changes, and the design allows it without redoing anything.

### The cost that has to be seen
Twilio official source (`twilio.com/en-us/whatsapp/pricing`): Twilio charges **0.005 dollars per WhatsApp message, inbound or outbound, on top of Meta's rates, and it also charges it inside the 24-hour window**, where Meta doesn't charge for messages or utility templates.
With Meta direct there's no per-message charge.

Order of magnitude with the traces' data (which are test data from two people, so they only serve as a reference): 178 inbound messages in about 4 days and, according to the traces, about 71 bot replies in 88 turns; assuming between 1 and 1.5 outbound messages per turn, that's between 65 and 75 messages a day for 2 people, about 1,000 a month per person.
| Assumption | People per franchise | Messages per month per franchise | Twilio charge per franchise (dollars) | With 20 franchises |
|---|---|---|---|---|
| Usage as in the tests | 3 | 3,000 | 15 | 300 |
| Half the usage | 3 | 1,500 | 7.50 | 150 |
| Usage as in the tests | 5 | 5,000 | 25 | 500 |
Against a price of 999 pesos (about 50 dollars a month, at the exchange rate implied by Meta's rates), Twilio's charge would be between 15% and 50% of the revenue per franchise, and with 20 franchises it alone exceeds the total budget of about 225 dollars a month in CLAUDE.md
(which counted Meta direct). **The real volume is what's missing:** it's measured with the first franchises.

### What stays the same with Twilio
1. **Business verification and approval of the six templates are still necessary**: templates are approved by Meta even if they're sent through Twilio (Twilio manages them and shows their status: approved, pending, rejected, paused).
   What changes is that "migrate to Meta Cloud API" comes off the critical path and is replaced by registering the WhatsApp sender in Twilio. `[NEEDS CLARIFICATION]` Twilio's exact requirements for the sender and verification.
2. **Buttons and lists:** the limits I verified are from Meta's API (3 buttons of 20 characters, lists of 10 rows). The Twilio documentation I read neither gives them nor says how the tapped button reaches the webhook (it only confirms the `ButtonText` parameter).
   `[NEEDS CLARIFICATION]` verify on Twilio before slice 1, because the design of `ask_for_data` and `confirm_before_writing` depends on it. (Done, document 28.)

### Proposal
1. **Twilio for development and the first franchises**, as Edgar prefers; the design doesn't change.
2. **Measure the real volume** from day one (the outbox and the inbox already count it) and record Twilio's charge per franchise together with `llm_spend` (built, document 32).
3. **Switch rule, proposed:** move to Meta direct when Twilio's charge per franchise exceeds 10% of the subscription price, or on reaching 5 franchises, whichever comes first. The switch touches only the `send` adapter and the reading of the inbound message.
4. **Update the project's CLAUDE.md**, which says "don't recommend Twilio for new features; we're moving away from it". It contradicts Edgar's decision and would confuse the next sessions. It's only changed with his approval. (Done: CLAUDE.md now says Twilio is the channel for now.)
5. Update the cost table in `memory/project_v1_costs.md` when there's measured volume: today it counts WhatsApp as cheap.

## Changes to other documents because of these decisions
- Document 18 (phase 0) and 21 (slice 0 and slice 6): "Meta Cloud API in parallel" becomes "register the sender in Twilio and the templates"; the provider comparison is added to slice 0.
- Document 20: each starting-model sheet reads as "starting provider Anthropic, to be compared".

## C. LangGraph, LangChain and the Anthropic SDK (2026-09-26)
**What each thing uses today.** The current bot calls Anthropic's SDK directly (`import anthropic` in `crm/consulta.py`, `crm/turno.py`, `crm/whatsapp_flow.py` and `crm/extraction.py`). The redesign's spike
(`spike/langgraph-solicitud-7`) used LangGraph for the graph and Anthropic's SDK for the model; it didn't use LangChain.

**What's decided.** LangGraph, the library, for the graph: state, nodes, edges, pauses and checkpoints (document 05, section 8). LangChain stayed as "optional pieces where they save work". The two can be combined: LangGraph doesn't require LangChain.

**What has to be decided: how the model is called inside each node.**
| Option | For | Against |
|---|---|---|
| Anthropic's SDK direct, behind the minimal interface of point A.4 | Full access to the provider's own features; the `evals/crm/` recorder already wraps the SDK's client, and that's where the test savings come from | An own adapter for each provider that gets compared |
| LangChain's models (`ChatAnthropic` and equivalents) | One same format for several providers; ready-made fake models for tests | Another layer between us and the API; the recorder would have to be rewritten |
According to `ChatAnthropic`'s official page (docs.langchain.com), it supports strict output with tools, forced `tool_choice`, `cache_control`, PDFs and images as blocks, and token counting with cache reads.
**The same page doesn't say whether an own client can be passed in**, and whether the test recorder keeps working depends on that; it doesn't document `init_chat_model` either. It's a point to verify, not an obstacle.

**Proposal (my own judgment, reversible):** Anthropic's SDK direct inside the nodes, with the minimal interface of point A.4, and LangChain only if the slice 0 provider comparison shows its adapters really save work
(for OpenAI and Google). It's reevaluated with data and not out of habit. If Edgar wants LangChain in the models layer for another reason (for example LangSmith later on), it's a change confined to that interface.

**Best practices consulted (2026-09-26):**
- **Anthropic, official ("Building effective agents"):** frameworks "often create extra layers of abstraction that can obscure the underlying prompts and responses, making them harder to debug"; it recommends starting by calling the API directly,
  because many patterns fit in a few lines, and, if a framework is used, understanding the code underneath. It supports the direct SDK inside the nodes.
- **LangChain, official (LangGraph overview):** "you don't need LangChain to use LangGraph". LangGraph is the orchestration runtime (durable execution, pauses, persistence) and LangChain is the agent framework
  with abstractions and integrations for models, tools and loops. They're independent layers; what LangChain adds in models is portability across providers, not something LangGraph needs.
- **LangSmith, official:** it also works with Anthropic's SDK directly (`wrap_anthropic` wrapper and the `@traceable` decorator). If LangSmith is ever used, it doesn't force LangChain's models. We don't use it today (document 18).
Conclusion: the proposal above matches what both parties recommend; there's no official incentive to put LangChain in the models layer. Only the slice 0 provider comparison remains to be verified.

## Update 2026-10-27: the Meta Cloud API adapter (Edgar: «terminemos lo de Meta», the number moves from Twilio)

**Decision (Edgar, 2026-10-27):** move the CURRENT number from Twilio to Meta's Cloud API, and build the adapter now. This reverses the switch rule above (5 franchises or 10 % of the subscription); the cost of doing it early is the work and the risk of the cutover, not money.

**What is built** (`staff_bot_v2/meta_whatsapp.py`, `webhook.py`, `service.py`; documentation read on 2026-10-27, pages linked in the module):
- **Receiving:** `GET/POST /webhook/meta`. The signature is `X-Hub-Signature-256` over the raw body with the app secret; the handshake answers `hub.challenge` when the verify token matches. A notice of another number of the same account (the test number) is skipped. A tap on a TEMPLATE button
  arrives as `type: "button"` (`button.payload`) and a tap on a session button as `interactive.button_reply`; a shared contact (`type: "contacts"`) is rewritten as the vCard `shared_contact` already reads. Once the signature passes the answer is 200 for what was stored, matched or dropped on purpose; a FAILURE to store is a 500 and an alert, so Meta retries the notice for days (storing is idempotent by `wamid`).
- **Sending:** `MetaSendProvider` fulfils the `SendProvider` of `outbound.py` (document 16: the provider stays in one node). `messages[0].id` (a `wamid`) is the id the delivery reports use, so `record_delivery` and the failure alert work unchanged.
  Text, a file by link (image or document), up to three reply buttons (title 20, id 256, body 1,024: anything that does not fit goes out as the numbered text, as with Twilio) and the approved templates by NAME.
- **Files:** `MetaMediaFetcher` (media id → short-lived URL → download with the bearer token, host allowlist, size cap).
- **Wiring:** the worker sends through Meta when `META_ACCESS_TOKEN` and `META_PHONE_NUMBER_ID` are set and through Twilio otherwise; the web service opens `/webhook/meta` when `META_APP_SECRET`, `META_WEBHOOK_VERIFY_TOKEN` and `META_PHONE_NUMBER_ID` are all set, and the Twilio doors only exist while `TWILIO_AUTH_TOKEN` is.
  Both can be on at once while the number moves. The approved templates are `META_APPROVED_TEMPLATES` (a JSON list); a template outside it is never queued or sent.

**Declared deviations (reversible, Edgar decides):** (1) lists are still numbered text (the tap of a list row is a different inbound shape nobody measured); (2) the provider is chosen by configuration, not by a flag (Edgar: no more flags; going back is removing the worker's two variables);
(3) a template's buttons carry `notice:<id>:<action>` as their payload at SEND time (in Twilio the id was a variable inside the template); (4) a Mexican mobile is sent as `52` + ten digits (Meta's console writes it so); (5) `message_cost.py` still adds Twilio's $0.005 per message: after the cutover that line is wrong (Meta's own pricing is not modelled; it changed on 2026-10-01 according to my notes and I did not verify it).

**NOT verified against Meta (confirm with the test number BEFORE the cutover):** the exact JSON of a template WITH a quick-reply button (the pages opened give only its field names), that a Mexican `521...` is accepted as written, the hosts media URLs point to, and that a button tap on a template really arrives with the payload we send. The tests assert the shape the documentation lists; they cannot say Meta accepts it.

**Tests:** `tests/test_meta_whatsapp.py` (54: signature, every inbound kind, the sender, the files, and a check that the template table matches what `notify.py` and `notice_flow.py` really build), `tests/test_webhook_meta.py` (27, against Postgres) and two in `test_service.py`. No model was called and no prompt changed, so no recording is stale.

### The cutover, in order (nothing changes until step 6; Edgar does 1, 2, 3 and 4, in Meta's console)
1. **A payment method in Meta** (WhatsApp Manager → Payment settings). Without it Meta does not let a real number send.
2. **Register the number.** Moving it means removing it from the sender Twilio manages and registering it on our own account; while that happens the number does not send (the guides I read promise no zero downtime) and the history stays in Twilio.
   Do it at a quiet hour, with the pilot told. The display name («Voyage») goes to Meta's review.
3. **Recreate the templates** in Meta with `scripts/meta_crear_plantillas.py` (it shows first and only creates with `--enviar`; `--estado` prints the approved ones as the JSON list of `META_APPROVED_TEMPLATES`). Names and texts of document 29, language `es_MX`, category UTILITY, quick-reply buttons with the titles of that document: the ids are NOT in the template, the bot sends them. The token (permission `whatsapp_business_management`) and `META_WABA_ID` are put in the terminal by Edgar. Templates belong to ONE WhatsApp account: the ones created on the test number's account do not move to the real number's.
   **Before this step, prove the shape with ONE template on the test number** (`scripts/meta_probar_envio.py`): the pages of Meta's documentation give only the field names of a template with reply buttons.
4. **A permanent token** (Business settings → System users → a system user with the app and the permissions `whatsapp_business_messaging` and `whatsapp_business_management`) and the app's secret (App settings → Basic). They go into Railway's variables by hand, never into the chat.
5. **The web service first:** set `META_APP_SECRET`, `META_WEBHOOK_VERIFY_TOKEN` (any long random string) and `META_PHONE_NUMBER_ID` on `staff-bot-web`, deploy it, then in Meta (the app's WhatsApp configuration) set the callback URL `https://<staff-bot-web address>/webhook/meta`, the same verify token, and subscribe to the `messages` field.
   With the TEST number's id the whole pipe can be tried before the real number moves (send it a message from the allowed phone and read `railway logs`).
6. **The worker last:** set `META_ACCESS_TOKEN`, `META_PHONE_NUMBER_ID` (the real number's) and `META_APPROVED_TEMPLATES` on `staff-bot-worker`, deploy it, and verify with `railway ssh` that the log says «whatsapp: Meta Cloud API». Then a message from your phone, a button tap, a PDF and a voice note.
**Rollback:** remove the two Meta variables of the worker (it sends through Twilio again) and put the number back in Twilio. The webhook can stay on: it only answers what Meta sends it.

## Twilio's 1,600-character limit (2026-10-28)

Twilio refuses a WhatsApp text body of more than **1,600 characters** (error 21617, «the concatenated message body exceeds the 1600 character limit»). The bot is written for Meta's 4,096 (`wording.MAX_TEXT_CHARS`, the contract's `TextMessage`), so any text between 1,601 and 4,096 characters was refused by Twilio and never arrived, with nothing but a 400 in the worker's log. It showed up with a package search whose message (hotels with commission, the reference flight and the alternative flights) was about 1,900 characters.

The fix is in the adapter, the single node that knows the channel: `outbound.TwilioSendProvider._send_text` cuts a text longer than `TWILIO_TEXT_CHARS` (1,500, a margin under 1,600) at paragraph breaks and sends the pieces one after the other; the result is the last message's SID, whose status is the row's. The rest of the bot is untouched (a turn still holds at most three messages; a long text is still built whole). When the channel moves to Meta's Cloud API this constant is not used.

Known limit: if Twilio fails in the middle of a text sent in pieces, the outbox retries the whole row and the first pieces arrive twice (rare; accepted).

Tested: a text of about 3,700 characters goes out in pieces of at most 1,500, in order, losing nothing, with the last SID returned; a short text is still one message. Not run: a real send through Twilio.
