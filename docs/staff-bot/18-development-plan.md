# Staff bot v2 development plan (draft, 2026-09-26)

The decisions marked as a proposal were resolved by Claude on Edgar's delegation; they can be reverted. It carries no
dates or hours: there's no basis to estimate them without making them up. Each phase ends in a measurable **gate**; the
real hours of the first slice will give the yardstick for the following ones.

## Principles and where they come from
1. **Evals first.** Anthropic ("Demystifying evals for AI agents") recommends starting with 20 to 50 tasks
   drawn from real failures, and warns that evaluations cost more to build the longer they're put off.
   It matches the CLAUDE.md rule of having a labeled set before iterating.
2. **The simplest thing that works.** Anthropic ("Building effective agents") recommends the simplest solution and
   adding complexity only when it improves measurable results. The design is already almost entirely a fixed flow with a model in
   14 nodes; the only agent loop is query (document 07). If query works with a single call with
   tools, the bounded loop isn't built until an evaluation asks for it.
3. **Vertical slices, not layers.** Third-party sources on the *strangler fig* pattern: a full rewrite
   is only reasonable when the system is small enough to be specified whole, and its typical failure is
   spending months with nothing to test. Here there are no real customers, so **the old bot isn't needed in
   parallel, nor per-franchise switches**; it's kept only until parity, as a comparison point in the
   evaluations, not as a system in service.
4. **No LangSmith for now, with the door open.** LangChain offers pytest integration and trajectory evaluation in
   LangSmith (official documentation). We decided not to use it today; the equivalent is our
   recordings (`evals/crm/`) plus the path each message follows written into the trace. It's reviewed with a numeric
   threshold (document 23) and prepared from slice 0 so it can be turned on without redoing code.

## Phase 0: before coding
- **Data model** for the new objects, in a document (passenger, flight, service, history, reminder,
  supplier, contact, proposal, pending question, outbox, notice). Forward-only changes,
  because the Next.js panel reads those tables. Current test data is kept unless Edgar says otherwise.
- **Initial evaluation set:** 40 to 50 real messages from the traces with their correct request, including
  the ones that failed (loose last name, file with no owner, ambiguous short reply, itinerary read as a new sale).
- **Postgres test** (Docker Desktop): a pause inside a subgraph, a message arriving with the pause open
  and resuming after restarting the process. It settles the open contradiction of document 05.
- **Spending cap** in Anthropic's console and a budget of about 100 USD for development (the conversation's cost
  document: 40 to 70 estimated, with margin).
- **~~Meta Cloud API in parallel~~ (changed 2026-09-26, see document 22):** Edgar prefers to stay on Twilio, so the migration to Meta comes off
  the critical path. Registering the WhatsApp sender in Twilio and getting the six templates approved is still calendar time
  (Meta approves them even if they're sent through Twilio). Twilio charges 0.005 dollars per message on top of Meta, even inside the 24-hour window; the real volume is measured and the switch is decided with a rule (document 22).
- **Spec-anchored specification, see the SDD section:** (1) rule-case table: each rule in documents 02 to 17
  with at least one evaluation case and the list of those with none; (2) written contracts: state schema, input
  and output schema of each model node, message templates and the data model; (3) plan and tasks per slice, derived
  from the specification; (4) update document and diagram on every change, already included in "done". Unresolved points of
  the specification are marked with `[NEEDS CLARIFICATION]`, as in Spec Kit.
- **Anthropic accounts (done by Edgar in the console, see the API section):** a development workspace with its key and
  cap, before the first new testing spend.
- **Gate:** data model approved, 40 labeled cases, rule-case table and written contracts, the Postgres test passes all
  three checks and the development workspace has its cap.

> Phases 1 to 3 are detailed with tasks, rules and gates per slice in `21-slice-plan.md`; that document governs if they differ.

## Phase 1: walking skeleton and first slice (documents, requests 7 and 8)
Folder `staff_bot_v2/`, short branches to master, one PR per piece.
- Minimal shared pieces: intake and burst (already exists), `understand`, `ask_for_data`, `respond` with the outbox
  and `send` (Twilio behind an adapter).
- Documents subgraph, because that's where there were already real bugs and it needs no confirmation.
- **Gate:** the documents cases of `evals/crm/conversacion.py` pass on replay (free), the router
  beats the current classifier on the evaluation set, and `sin_nombres_rotos` and `sin_puntos_ciegos` pass.

## Phase 2: the parity slices
In this order: **register and convert** (brings `confirm_before_writing`), **query**, **change and cancel**,
**payments**. Each slice is a PR with its subgraph, its evaluation cases, its unit tests for the code nodes and
its diagram and document updated.
- **Webhook switch gate** (proposal, thresholds to be confirmed with the measured baseline): parity with the current bot
  on requests 1 to 8; in a real run (`--real`) it passes equal or better than the current bot on the same
  set; five consecutive days of real use by Edgar and Gisela with no data loss. Once met, the webhook is switched and
  the old code is deleted.

## Phase 3: new capabilities, one by one
Reminders and `notify` (depend on Meta's templates and the outbox), suppliers, quote
followup, audio (after testing 5 to 10 real audios in Mexican Spanish with the speech-to-text provider).
Each one enters only when it's tested, and can be trimmed without blocking the others.

## How it's tested (pyramid)
1. **Unit tests of the code nodes:** they're most of the nodes, pure and free.
2. **Evaluation per model node** with recordings: the 14 model nodes, each with its small set; it's
   re-recorded only when the prompt, the model or the tool changes (CLAUDE.md rule).
3. **Full conversation scenarios** (`conversacion.py`), replayed for free.
4. **`--real` once a day** or before showing something to someone.
5. **Fixed gates:** `sin_nombres_rotos.py` and `sin_puntos_ciegos.py` always; never two runs in parallel.
In addition, the path each message followed (the nodes traversed) is written to the trace and reviewed in the scenarios;
it's the equivalent of evaluating trajectories.

## How often to run what (2026-09-28)
The suite in `staff_bot_v2/tests/` costs 0 USD (no test calls a real model), so the only cost is time. Sources:
pytest practice is to mark slow tests and deselect them locally while CI or the pre-merge step runs everything
([BuildPulse](https://buildpulse.io/blog/how-to-speed-up-pytest), [awesome-pytest-speedup](https://github.com/zupo/awesome-pytest-speedup));
Google runs small tests while developing and before submitting, and the larger ones less often
([Software Engineering at Google, ch. 14](https://abseil.io/resources/swe-book/html/ch14.html)); evals that reach
near 100% become regression guardrails rather than something to repeat on every change (secondary summaries of
Anthropic's "Demystifying evals for AI agents": [ai-eval.org](https://ai-eval.org/deep-dive/anthropic-demystifying-evals-for-ai-agents)).

| When | What | Time |
|---|---|---|
| While coding | Only the tests of the file being touched | seconds |
| Before opening a PR | `pytest staff_bot_v2/tests/` (fast tests, once) plus `sin_nombres_rotos.py` and `validate_rules.py`; repeat only if something fails | ~14 s |
| Before merging, or when touching intake, outbox, durability or the model adapters | `pytest staff_bot_v2/tests/ -m ""` (everything, including the 7 tests marked `slow`) | ~50 s |
| Only if a node's prompt, schema or model changed | `evals/staff_v2/run_node_cases.py` (real model, costs money): one run to iterate, three only to choose between models | cents |

The 7 `slow` tests wait on real time (burst windows, reconnections) or heavy imports; the marker is registered in
`staff_bot_v2/pytest.ini`, which skips them by default. The two document-node evals already sit at 24/24 and 25/25,
so they are regression guardrails: they run when their node changes, not on every change. Running the whole suite
twice was a habit for spotting timing flakes, not a practice: one run, and a second only after a failure.

## How to spend as little as possible on tests (2026-09-26)
Ordered from most to least savings. The underlying rule is already the one in CLAUDE.md: replay for free, re-record only what changed.

1. **Most of the system doesn't touch the model.** Of about 120 nodes, only 14 call the model; the rest is tested with
   free unit tests. Our own judgment, backed by the design.
2. **The graph's mechanics are tested with a fake model**, a fixed script of answers: pauses, resuming, the
   outbox, idempotency, the failed-message queue. It costs $0 and doesn't depend on the model answering the same way. Our own judgment.
3. **Replay with recordings** on every code change and every PR; **never `--real` in CI.** Third-party sources
   (promptcheck, the VCR pattern for LLMs) describe the same thing: record once, replay for free, and return an error if the
   prompt isn't recorded.
4. **Record per call, not per case.** Today a recording is a whole case and, if a prompt changes, the whole
   case is re-recorded. If each recording's key is the hash of that model call, a change in a
   single node's prompt re-records only the calls to that node and the rest replays for free. The same third-party
   articles call it automatic mode. It requires changing `evals/crm/grabadora.py`; it's the improvement with the biggest savings. **It's
   my own proposal and I didn't measure how much it saves.**
5. **Start with small sets** (20 to 50 cases, according to Anthropic) and grow only when a real failure asks for it, instead of
   expanding for its own sake.
6. **Test the mechanics with the cheap model** (Haiku) and **measure with the production model only at the gate**; a
   node whose production model is Sonnet is evaluated on Sonnet before fixing it. Our own judgment.
7. **Hard spending cap in the test runner:** it adds up token usage and aborts if a run exceeds a limit,
   with bounded `max_tokens` and temperature 0 in tests, and shows each run's cost. It's the defense against the
   September 24 slip. It adds to a monthly cap in Anthropic's console. Our own judgment.
8. **Check against the database, not with a judge model**, as is already done. In most projects the judge is
   half the spend (CLAUDE.md).
9. **Order from lowest to highest cost and fail fast:** unit, recordings, per-node evaluation, `--real`.
10. **Prompt caching in the `--real` runs.** Official Anthropic source: a cache read costs 10% of the
    input (5% on Opus 5.5) and the savings stack with other discounts; it serves the router's long, fixed prompt. The cache
    lasts 5 minutes by default and I didn't verify the minimum number of tokens for a prompt to be cacheable.

11. **What LangGraph says, official documentation** (docs.langchain.com/oss/python/langgraph/test and the `langchain-core`
    reference): each node of the compiled graph can be invoked on its own, with `graph.nodes["name"].invoke(...)`, and
    that skips saving state; to test model nodes without calling the API there's `GenericFakeChatModel`,
    a fake model with fixed answers. It supports points 1 and 2. Since we call Anthropic's SDK directly and not
    LangChain's models, that fake model isn't used as is: an own double with the same script is needed.
12. **LangGraph's node cache (`CachePolicy`)**, official: it skips a node if its inputs didn't change, with a key
    function and a lifetime. I wouldn't use it for tests: it's a graph feature that would also run in production, and
    our per-call recording is finer-grained and doesn't depend on the framework. Our own judgment.
13. **LangSmith** brings a model-call cache for its pytest tests; a LangChain forum post
    says model cost in tests "was getting painful" and that this solved it. It confirms that the record-and-replay
    pattern is the standard one, but it belongs to the service we decided not to use.

**What I wouldn't do for now: the Batch API.** It's official that it gives a 50% discount and that it's recommended for evaluations
with no rush, but with this conversation's figures (a router run is worth about $0.30) it would save pennies and adds an
asynchronous runner to maintain. Multi-turn dialogues don't fit in a batch either, because each answer depends on the previous one.
Reevaluate if the evaluation set grows to thousands of cases.

**Effect on the budget:** the $40 to $70 estimate assumed re-recording whole cases. With per-call recording, my
unmeasured estimate is about $25 to $45. It's an estimate, not a measurement; it's measured in the first slice.

## Latency (2026-09-26)
Code nodes take milliseconds; what dominates is each model call and the network. A typical turn crosses one routing
call (Haiku) and, depending on the subgraph, one more; the current bot already does a classifier and a turn with a
bigger model, so it shouldn't get worse, but **I haven't measured it**. What LangGraph's official documentation says (reference for the `Durability` type, verified 2026-09-26): there are three modes, `sync` (changes are saved before the next step starts), `async` (saved while the next one runs) and `exit` (only when the graph exits). The phrase that each step "trades latency for durability" I saw in a search summary and not on that page. As for the rest: each step
of the graph writes a checkpoint and "trades latency for durability", with three modes (`sync`, `async`, `exit`); `exit`
skips the intermediate ones and sacrifices durability if the server restarts mid-run. The documentation gives no
per-node overhead figures. Proposed measures, all my own judgment:
1. In phase 0's Postgres test, measure the latency of a full turn with each durability mode and decide with data
   (and check that a pause saves its checkpoint also in `exit`: the official page I read doesn't say how pauses interact with the mode, so it remains unverified; done 2026-09-27, document 05 section 15). The persistence page mentions that checkpoints grow without limit if they aren't pruned, which confirms the need for a retention policy.
2. After writing to the outbox, wake the sending process immediately and leave polling only as a backup,
   so the periodic claim doesn't add seconds (done, document 27).
3. A latency budget per type of path, measured in the trace (proposal: route in 2 s or less at the 95th percentile; extracting a
   PDF will be slower and will come with a received message). The numbers are yet to be measured.

## Is it spec-driven development (SDD)?
Today it's **spec-first**: there's a written specification before the code. Third-party sources (Thoughtworks, Microsoft, IBM,
GitHub Spec Kit, Allegro) agree that the specification is the source of truth, is kept alive and updated on every
change, and includes inputs and outputs, data schemas, edge cases and verifiable success criteria. Four things are missing
to make it **spec-anchored** (the specification is anchored to tests and maintained):
1. **Verifiable acceptance criteria per rule.** The rules in document 02 are in prose; each one must have at least one
   evaluation case, with a rule-case table showing those that have none.
2. **Contracts:** state schema, input and output schemas of each model node, message templates and data model.
3. **Plan and tasks per slice**, derived from the specification (document 18 has phases, not tasks per slice).
4. **Process:** review of the specification before the slice and updating diagram and document as part of "done" (already
   in the definition of done). A short engineering principle (determinism first, evals first) lives in
   CLAUDE.md.
**Verified in GitHub Spec Kit's official README (2026-09-26):** its flow is five stages (principles or "constitution", specification,
plan, tasks, implementation); the specification carries stories with acceptance criteria, non-functional requirements, `[NEEDS CLARIFICATION]`
marks for what's ambiguous and verifiable success criteria; acceptance criteria and tests are the same artifact;
tasks are derived from the plan; and what's learned in production flows back into the specification. That supports points 1, 3 and 4. I didn't verify in
that text that the plan includes contracts and data model (point 2): it's common practice, but I didn't cite it from there. What we adopt
from Spec Kit: the clarification mark, tasks derived from the plan and a short principles file. What we don't: generating the code
entirely from the specification, because Spec Kit describes code as regenerable output and we maintain it anchored, not as a single source.
Warning from the same sources: there are criticisms that SDD can turn into big design up front (BDUF); it's mitigated with a
lightweight, per-slice specification. We already have 18 documents with no code, and more upfront specification yields little: what's missing
is the data model and from there, building.

## Anthropic API for the franchises (verified in the official documentation, 2026-09-26)
Sources: platform.claude.com/docs/en/manage-claude/workspaces and /api/rate-limits.
- **Rate and spend limits** are organization-wide and depend on the usage tier: Start (monthly spend cap of 500 USD),
  Build (1,000 USD) and Scale (200,000 USD). A new organization may start on an evaluation tier with lower limits. On Start,
  Haiku 4.5 admits 1,000 requests per minute and 2 million input tokens per minute; for 20 or 100 franchises that's plenty, but
  the real tier has to be confirmed in the console. Tokens read from the cache don't count toward the input limit for most models.
- **On reaching the tier's cap, all of the organization's usage stops until the 1st of the next month.** The response is a 429 with no
  `retry-after` header, with the code `enforced_spend_limit_reached`, and retrying fails. If the cap was set by oneself, the response is
  a 400 with "You have reached your specified API usage limits" or, if it's a workspace's, "...workspace API usage limits". **Consequence
  for the design:** those errors aren't retried; they're detected by their code, the owner is alerted and the bot replies with a
  service-unavailable message. It adds to document 05's error handling. There are also acceleration limits: ramp traffic up gradually.
- **Workspaces:** each organization has a Default Workspace that **doesn't admit limits**; the others do, and only an organization
  administrator creates them. Each has its key, its rate-limits tab and its monthly spend-limits tab with alerts,
  and they can't exceed the organization's. Maximum 100 per organization. The documentation gives as a common use separating development,
  staging and production. Usage and costs are queried per workspace with the usage and cost API, and prompt caches are
  isolated per workspace.

Decisions (proposal, my own judgment backed by the above):
1. **A single Voyage production key, not one per franchise.** One workspace per franchise would hit the maximum of 100 workspaces
   with our goal of more than 100 franchises, and there's no advantage. There's also no per-customer attribution in the usage API: it arrives
   per workspace and key, so **spend per franchise is measured and limited in our code**, with a log of tokens and cost per
   call, daily and monthly budget per franchise, orderly degradation and an alert to the owner (something similar exists in `worker/safety.py`). (Built, document 30.)
2. **Two workspaces: development and production.** The documentation also mentions staging; with no real customers it isn't needed for now.
   Each with its key and spend cap. Development's with a cap equal to the development budget (about 100 USD, alert at half).
3. **An organization spend cap lower than the tier's** on the billing page, as a last defense while usage is low.
4. **A per-franchise rate limit in our code as well:** Anthropic's is organization-wide and a noisy franchise
   could leave the others without service.
5. The key the bot uses today probably belongs to the Default Workspace, which admits no limits; I didn't verify it. The workspace has to be created and
   the key changed.

## Done for each slice (definition of done)
Unit tests, cases in the evaluation set with their recording, the names and blind-spots checks (`sin_nombres_rotos`,
`sin_puntos_ciegos`) green, cost per turn measured, diagram and document updated and the PR reviewed.

## Risks
1. Pauses inside subgraphs with Postgres: unverified (phase 0's test; done 2026-09-27, document 05 section 15).
2. Schema and retention of LangGraph's checkpoints in Postgres: the documentation asks for retention policies
   (document 05, section 4).
3. Button and text limits on Twilio, different from Meta's: unverified; isolated in the `send` adapter (later verified, document 28).
4. Capacity: the project's memory says 1 to 2 hours a day around the main job (April figure, to be
   confirmed). With that, scope governs: that's why the new capabilities are phase 3 and can be trimmed.
5. Cost of Meta's templates: low with the official rates (document 17); volume still has to be measured.

## What changes in the design because of this plan
Nothing in the flow. Only that **query can start as a single call with tools** and the bounded loop is added if an
evaluation demands it, and that the old bot stops being a system in service and becomes reference code.
