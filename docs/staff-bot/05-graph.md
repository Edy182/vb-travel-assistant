# Staff bot: graph design (draft)

Step 4 of the redesign. Built on `04-taxonomy.md`. Edgar corrects.

## 1. Decision: what a thread is (decided)

- One **thread per salesperson**: `thread_id = tenant:salesperson`, the equivalent of their WhatsApp chat.
- **Drafts live in the database**, as operations with the `draft` stage. They aren't inside the
  graph's state. (Later corrected in document 19, decision 1: drafts got their own table, `drafts`, instead of
  being operations in a draft stage.)
- The **graph state** only stores what's about the conversation: the current message, who's writing, the
  pending question and the last few lines.
- Why: drafts last for days and must not depend on how long a checkpoint is kept; the
  state stays small; it fits with the draft being a stage of the operation.
- Cost: the rule for "which draft is this reply for?" is written by us inside the
  graph, reading the pending question.
- This is a common and defensible pattern, not a universal rule. Verified against LangGraph's docs
  on 2026-09-26 (see section 4).

## 2. Graph state (draft)

What travels from step to step inside the thread:

| Group | Fields | What for |
|---|---|---|
| **Input** | Text, tapped button, files (name, type, path), moment | What arrived in this burst |
| **User** | Person (id, name, role: salesperson or owner), tenant | Permissions and who each thing belongs to |
| **Conversation** | Pending question (about which operation, which field or decision, which options were given); last few lines; active operation (pointer) | Understanding short replies |
| **Decision** | Which request the understand step detected (one of the 14) and about which operation | What the next step needs to act |
| **Output** | Text to send, buttons, attachments | What the user gets as a reply |
| **Control** | Trace identifier, errors, retry count; query's round counter; the operation version read (change and cancel); pointer to the pending document | Observability, failures and what subgraphs 06 to 09 ask for |

**Not in the state** (lives in the database and is queried with tools): operations,
drafts, clients, documents, payments, suppliers, reminders, history.

## 3. Open points
1. **Files waiting for an owner** (a file arrived and it's not known which operation it belongs to): where
   do they live? Proposal: in the database, as documents with no operation and marked pending; the
   state only stores the pointer.
2. **Bursts:** several consecutive messages get joined into a single input. Are they joined before entering the
   graph (as today) or inside it?

## 4. Verified against LangGraph's documentation (2026-09-26)

**Confirmed:**
- A thread is identified with `thread_id`. The checkpointer stores state snapshots per thread and is that
  thread's short-term memory. Use durable storage (Postgres) in production, not the in-memory
  one.
- Interrupts need a durable checkpointer and the same `thread_id`; they resume with
  `Command(resume=...)`.
- For cross-thread and long-term data, LangGraph has the **Store**, which is different from our
  business data. Our Postgres tables accessed with tools don't contradict it, but they
  aren't the Store.
- The documentation recommends retention policies so checkpoints don't grow without limit.
  That supports not keeping multi-day drafts inside the checkpoint.
- Correction: the documentation does NOT literally say "keep the state small"; that was my inference.

**Changes the design:**
- On resuming, the node re-runs **from the start**. Everything before the
  `interrupt` repeats. Whatever it writes to the database, calls the model for or sends as a message before the
  pause must be idempotent or go in another node. That's why the node that asks must be separate and have no
  effects before asking.
- Don't wrap `interrupt()` in a `try/except` carelessly: it catches the pause.

**Correction to what I said before:** I said LangGraph doesn't come with a clock. It does have cron jobs, but in the
LangGraph Platform (LangChain's service), not in the bare library. With the library alone,
triggering notifications is up to us.

**New and relevant for bursts:** the Platform offers strategies for several messages on the same
thread: enqueue (wait for the first to finish), interrupt, reject and roll back. "Enqueue" fits
our burst. Still, Platform only; with the library alone we solve it ourselves.

**Not verified:** the Platform's price and hosting, and how it integrates with Postgres and Twilio.

Sources: docs.langchain.com/oss/python/langgraph/persistence, .../interrupts,
docs.langchain.com/langgraph-platform/enqueue-concurrent, docs.langchain.com/langsmith/cron-jobs.

## 5. LangGraph Platform cost (LangSmith Deployment), verified 2026-09-26

Official source: langchain.com/pricing. Third-party blog numbers are left out: there was a
price change in July 2026 and they don't match each other.
- **Developer:** $0 per seat per month, up to 5 thousand traces.
- **Plus:** $39 per seat per month, up to 10 thousand traces, and **one** small deployment included. Others
  are charged by resources consumed (compute and memory of the server and its database).
- **Self-hosting the Platform server:** only on the Enterprise plan (custom pricing).
- The **LangGraph library** is open source and runs on any server with no license cost.
  That isn't the same as the Platform.

Considerations for Voyage:
- $39 per seat per month plus compute weighs heavily against a projected total cost of about $225 a month with
  20 tenants.
- The cloud Platform hosts conversation state on LangChain's infrastructure: the data-processing
  contract would have to be reviewed, given there's clients' personal data.

**Recommendation:** start with the library alone on Railway. The notification clock and bursts get solved
by us (there's already a queue with atomic claiming). Reevaluate the Platform if maintaining that
becomes a burden.

## 6. Deployment options according to the official documentation (2026-09-26)

Source: docs.langchain.com/langsmith/deployment and /langsmith/self-hosted. There are four ways to
deploy LangSmith's **agent server**:
1. **Cloud:** LangChain manages it on AWS and GCP. Requires the Plus plan or above.
2. **Hybrid:** LangChain manages the control plane; you host the server and the data.
3. **Self-hosted with a control plane:** everything on your Kubernetes. Requires the Enterprise plan.
4. **Standalone server:** Docker, Compose or Kubernetes. You provide PostgreSQL, Redis and a LangSmith
   license; no control plane needed.

The documentation maps each one to a need (managed: cloud; data on your network: hybrid;
full residency or no internet: self-hosted; just the agent server: standalone).

**What the documentation does NOT say:** what plan the standalone server's license requires; costs;
which to choose for a small team; what the server brings that the library doesn't (cron, bursts,
authentication).

**Note:** running the library inside our own service isn't one of those four options: they're
ways of deploying LangSmith's server. The bare library falls outside this list.

**Consequence:** the documentation doesn't answer which suits Voyage. The decision is left to our own judgment
(see section 5). To settle the standalone server's license question, LangChain would have to
be asked.

## 7. What the server brings and the library doesn't (official documentation, 2026-09-26)

- **The** LangGraph **library** is **MIT**-licensed. The README doesn't say whether it should or shouldn't be run in
  production without LangSmith, but it doesn't restrict it either: it presents LangSmith Deployment as an
  optional complement.
- **The agent server** (part of LangSmith Deployment) adds: PostgreSQL persistence with the
  checkpointer injected, a Redis task queue for background runs, cron jobs,
  event streaming, and the long-term memory Store.
- **Cron jobs:** confirmed to be a LangSmith Deployment feature, not of the bare library. They are
  defined in UTC.
- **They don't say:** what has to be built by hand if only the library is used, what plan or license the
  standalone server requires, nor whether the bare library is advisable in production. Double messaging and
  authentication aren't covered on those pages either.

**Consequence:** with the library alone, the notification clock, the background queue and bursts are
built by us. The documentation doesn't say the bare library is inadequate for production,
but it doesn't recommend it either: that stays as a risk to test.

## 8. Framework decisions (2026-09-26)

- It's built with **LangGraph** (the library, on our own server) and **LangChain** as optional
  pieces. Deep Agents isn't used (designed for autonomous agents on open-ended tasks, the opposite of
  a flow with fixed rules). The Platform and LangSmith aren't used for now, with a review threshold and a design to
  turn them on without redoing code (document 23).
- What the documentation says: LangGraph for fine control, durable execution, human intervention and
  persistence; LangChain for customizing an agent; whoever is just starting out with agents usually begins with
  LangChain's abstractions. They're independent: "you don't need LangChain to use LangGraph."
- Claude's judgment: build the graph with LangGraph and add LangChain pieces only where they save
  work.
- Proof of concept: branch `spike/langgraph-solicitud-7`. 9 of 9 checks for request 7 passed
  with SQLite, including a resume in another process. Not covered: Postgres, several drafts at once,
  simultaneous messages, PDFs, notifications.

## 9. Open points resolved (2026-09-26, confirmed by Edgar)

1. **Files waiting for an owner:** the file lives in the store and in the database as a document
   with no operation, marked pending. The graph state stores only its identifier. Support: several
   third-party sources agree on not putting files in the state, because the state is written to the
   checkpoint after every node (not an official rule).
2. **Bursts:** they're joined **before** entering the graph, with the queue that already exists. LangGraph's
   documentation only enqueues messages and processes them one by one (it doesn't join them); whoever needs to group them
   does it externally.

## 10. Graph steps (confirmed by Edgar)

Input: the message with the burst already joined, or the clock. Diagram: artifact "Staff bot v2 graph".

- **Understand:** a model with structured output classifies the request (the *routing* pattern from the
  official docs). It has an "unclear" output that asks instead of guessing.
- **One step per group of requests**, each with its own tools (none sees more than five):
  register and convert (1, 2, 3); query and general questions (4, 12); change and cancel (5, 6);
  documents (7, 8); payments (9); reminders (10); suppliers (11).
- **Confirm before writing:** a single reusable piece (gates in code, pause to confirm,
  write) connected to every step that writes. Whatever only reads goes straight to respond. Documents get
  saved with no pause.
- **Respond:** builds the message, buttons and attachments and stores the immediate context.
- **Notify:** the clock's entry point (notifications, reminders, followup), with WhatsApp templates.
- In the steps that write, parallel tool calls are disabled.
- Support: the official documentation backs the routing pattern and the human pause before actions; the
  per-domain subgraphs and confirming only what writes come from third-party guides. How many tools
  per step is my own judgment.

## 11. Next
Design each step in detail. Done: register and convert (06), query (07), change and cancel (08) and
documents (09). Payments (10), reminders (11) and suppliers (12) are also done. The shared pieces (`understand`,
`ask_for_data`, `confirm_before_writing`, `respond`, `notify`) remain.

## 12. Preliminary design (2026-09-26, confirmed by Edgar)

Process followed: "Thinking in LangGraph" (docs.langchain.com/oss/python/langgraph/thinking-in-langgraph).
Diagram, state schema, errors and an end-to-end case in the artifact "Staff bot preliminary design".

**Node types:** understand = model; ask_for_data and confirm_before_writing = user input;
respond and unexpected_failure = action; notify = retrieval and action; the seven groups are subgraphs that
mix types and are detailed on the inside (a node does a single thing).

**Errors:**
1. Transient: retry with growing delay and randomness (`RetryPolicy`), at most 3, only in steps
   safe to repeat. Programming errors aren't retried.
2. The model gets an argument wrong: store the error in the state and retry once; if it
   persists, ask the user.
3. The user has to fix something: pause and ask.
4. Unexpected: trace, dead-letter queue and a short message; alert the owner if it happens while writing or if 3 happen in
   10 minutes (thresholds proposed by Claude).
5. Never half-done data: one transaction per write and an idempotency key per message (Twilio's
   identifier).
6. Messages that fail after retries: dead-letter queue for manual review.

**Additions from current practices:** respond quickly to the webhook and process after storing the
message (check Twilio's time limits first; today the webhook waits 12 s for bursts);
watch retries, tool failures, latency, cost per message and empty replies.

**State:** raw data, not formatted text; files by reference; output with its own schema.

## 13. Points to verify or decide
1. ~~What LangGraph does if a new message arrives while a pause is open~~ **Resolved by the test in
   section 15 (2026-09-27).**
2. Twilio webhook time limits and the design for responding quickly and processing afterward.
3. Compatibility of paused conversations when the graph changes (the documentation doesn't cover it).
4. Inner detail of the shared pieces: `understand`, `ask_for_data`, `confirm_before_writing`, `respond`
   and `notify`. The seven subgraphs are already designed (documents 06 to 12).
5. Data model for the new objects; notification clock and templates; test plan and transition.

## 14. Adjustments after designing subgraphs 06 to 09 (2026-09-26)
Going down to the detail changed things in sections 10 and 12; this corrects them.
1. **Audio:** it's transcribed to text **before** entering the graph, along with storing the message and joining the
   burst (document 06's decision). The graph never sees audio. **Updated 2026-09-28:** joining the
   burst is no longer "the queue that already exists" from the old bot (fixed window from the first message); it was built
   with a trailing window that resets with each new message (document 25).
2. **Tools versus nodes:** the list of 19 tools and the criterion "no step sees more than five"
   no longer describe the design. Almost everything turned out to be a code node with fixed rules; only in query
   does the model choose among tools (4, read-only, with a 5-round cap). The nodes where the model decides
   are listed per step in the "Staff bot v2 graph" diagram. The list of 19 in `04-taxonomy.md`
   stays as an inventory of operations, not as what the model sees; I haven't rewritten it.
3. **Confirmation:** the piece is shared but not everything that writes goes through it: documents get
   saved with no pause and a change that doesn't touch money or deadlines is applied and reported (document 08).
4. **State:** the query round counter, the version of the operation read and the pointer
   to the pending document are added (section 2).
5. **Unexpected failure** is also drawn in the v2 graph.
6. ~~Open contradiction~~ **Resolved by the test in section 15:** a reply to a pending question
   **must** go through `understand` and resume with `Command(resume=...)`. A normal `invoke()` on a paused thread
   doesn't resume it: it starts a new turn from `START` and **abandons the previous pause without any error**. The
   Javier and Norma sequence diagram (section 12) stays correct as it is; what needed correcting
   was document 06's assumption, already aligned with 13.
7. **Querying the supplier directory (request 11) is routed to query (step 4, 12), not to suppliers:**
   the `look_up_supplier` tool is read-only and already lives there. The suppliers step only adds,
   changes and deletes. `understand` must classify it that way (document 12).
8. **`understand` is a subgraph, not a single model** (document 13): `read_context`, shortcuts and gate in code, and
   a single model node, `classify_request`. Corrects section 10, which described it as one model.
9. **`confirm_before_writing` is a seven-node piece with no model** (document 14). The first two
   pauses of this contradiction list get resolved there: the pause goes in its own node, after the one that saves
   the proposal, and the expired button is rejected on the server.
10. **`notify` leaves the graph** (document 17): it's a separate process that writes to `respond`'s outbox and
    doesn't touch the salesperson's thread. Corrects sections 10 and 12, where `notify` was a graph node
    with the "clock" input. Reason: it needs no model nor pauses, and this way a notification and a salesperson's message never run at
    the same time on the same thread (with the library alone, serializing that would be our work; the
    enqueue strategies belong to the Platform, section 4). Consequence: `read_context` (document 13) also reads the bot's last
    lines from the outbox, so that "they already paid" answering a notification gets understood.
11. **Anthropic spend-cap errors aren't retried** (document 18): the 429 `enforced_spend_limit_reached` carries no
    `retry-after` and the 400 "specified API usage limits" is an own-limit; they're detected by their code, the owner is alerted and the bot
    replies with a service-unavailable message. They add to the error strategy in section 12.

## 15. Postgres test (2026-09-27, Edgar started Docker)

Done with the real library (`langgraph` 1.2.12, `langgraph-checkpoint-postgres` 3.1.2) against a disposable Postgres 16 in Docker,
with a minimal graph with no model (a main graph with `understand`, a subgraph with a real pause). Code and results aren't
kept in the repo; they're summarized here. Five results:

1. **A pause inside a subgraph does bubble up to the main graph**, just as the documentation says: it can be read and resumed
   from outside with no special handling. **But while the pause is open, the main graph's state doesn't include what
   the subgraph already computed** (in the test, a field that a node before the pause had written inside the subgraph didn't
   show up when querying the top-level state; it only shows up by asking for the nested state, `get_state(config, subgraphs=True)`).
   **Confirms** the decision that drafts, proposals and pending questions live in Postgres tables (document 19)
   and not in the graph state: if we depended on the top-level state to build a summary while there's a pause inside
   a subgraph, that data wouldn't be there.
2. **Resuming after a process restart works**, even with an entirely new connection and instance (tested in
   two separate Python processes). And it's safer than we assumed: **only the exact node holding the
   pause re-runs**, not the earlier nodes that had already finished and been saved. That makes it unnecessary, not just safe,
   for `save_proposal` and `save_pending_question` (documents 14 and 15) to be idempotent against a retry: since they
   are separate nodes, before the pause, they don't even run again.
3. **A new message with the pause open: real behavior found, and it's a risk if not handled well.** A normal
   `invoke()` (not `Command(resume=...)`) on a paused thread **raises no error**: it starts a new turn
   from `START` with the new message's data, and the previous pause **is lost without warning** (no error message, nor
   a flag in the state; it's only visible by comparing the pause's identifier before and after). On resuming afterward, the
   most recent turn is resolved, never the abandoned one. **Mandatory consequence for the design:** the intake code
   can never call `invoke()` blindly; it must first query `get_state()` and decide with `understand` whether what arrived
   is the reply to the pause (and then use `Command(resume=...)`) or whether it really is a new topic (and then do open
   a new turn, knowing the old pause gets abandoned). This was already document 13's design; the test shows it
   isn't a style preference, but the only way not to lose conversations silently.
4. **Latency per durability mode**, 3-step turn with no model, 20 runs, against local Postgres:
   `sync` p50 418 ms / p95 445 ms; `async` p50 402 ms / p95 429 ms (similar to `sync` because the test's nodes
   take no time; `async`'s advantage shows when the next step takes long, as when calling a model, because the save
   overlaps with that wait); `exit` p50 48 ms / p95 52 ms, 8 to 9 times faster, because it writes a single
   checkpoint at the end of the turn instead of one per step. **It was verified that a pause does survive with `durability="exit"`**
   (an interruption counts as "the graph returned control," same as reaching `END`). **Cost of `exit`:** if the
   process dies midway through a turn, between two nodes that aren't the pause, that progress is lost and the turn is retried
   in full from the start; it requires every node in a turn to tolerate repeating, not just the node with the pause.
   **Proposal:** start with `durability="exit"` as the default, because our nodes are already designed to be repeatable
   (documents 14 and 15), and measure again with real model nodes before confirming it.
   **Superseded 2026-09-28 (document 26):** measured again with 80ms of simulated model work per node, `exit` (211ms) < `async` (324ms) < `sync` (487ms);
   the default decided was `async`, with `exit` reserved for read-only nodes.
5. **Technical details from document 19, confirmed:** a dedicated schema for LangGraph's tables does work,
   opening the connection with `search_path=langgraph,public` before calling `.setup()` (it's a PostgreSQL solution, the
   library has no schema parameter). `LANGGRAPH_STRICT_MSGPACK` exists and is implemented in the installed code,
   as its documentation says. **Still untested:** the method and column for pruning old checkpoints; there's
   none of its own in the library, so the retention job (document 19) has to be written by us. (Later, document 26: `delete_thread` exists, per whole thread.)

**Not covered by this test:** real model nodes (done without calling Claude, on purpose, to avoid spending), the
behavior with several nested subgraphs at once, and the real volume of checkpoints under production use.
