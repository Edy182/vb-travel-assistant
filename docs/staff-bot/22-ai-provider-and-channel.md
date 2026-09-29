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
