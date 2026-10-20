# Shared piece: ask for data (draft, 2026-09-26)

Diagram and tables: artifact "Ask for data piece". The decisions marked as a proposal were resolved by Claude on
Edgar's delegation; they can be reverted. It's used by every subgraph when a piece of data is missing or something has to be chosen.

## Structure
`build_question` → `save_pending_question` → `ask` (the pause) → `read_reply`. If it isn't understood:
`re_ask` (at most two) and then `put_on_hold`. **No model:** free text is interpreted by the
model node of the subgraph that asked (for example `complete_draft` in document 06), which already has the context.

## Decisions (proposal)
1. **One question per turn, which names the operation and combines what's missing**, up to three pieces of data; if there are more,
   the three most important are asked for. These are rules 2 and 4 of request 13. Dialogue design guides
   (Microsoft Copilot Studio and Google Dialogflow CX, official documentation of those products, not LangGraph's)
   agree on asking one thing at a time. The cap of three pieces of data is my own judgment.
2. **Closed options as buttons or a list.** Official Meta source: up to 3 buttons with a 20-character
   title; a list admits up to 10 rows with a 24-character title and a 72-character description; the webhook
   returns the button's id (`button_reply`) or the row's (`list_reply`). With more than 10 options, free text and a
   question to narrow down. I didn't verify the limits on Twilio (later verified, document 28).
3. **A single pause per node; re-asking through edges, not through a loop with the pause inside.** Official
   LangGraph source (docs.langchain.com/oss/python/langgraph/interrupts): a loop with the pause repeats all the
   iterations on resuming; the re-ask is stored in the state and control goes back to the node with a conditional edge.
4. **Re-ask with different wording and with options, at most twice.** The pattern (a re-ask different from the
   first) is from Dialogflow CX's official documentation; the number two and not repeating the summary (rule 8) are
   my own judgment and the user's rule.
5. **When re-asks run out, the question is put on hold, not discarded.** The clock (`notify`) reminds about it at
   1 and 3 days and warns of the discard at 7, with the numbers of rule 7 of request 13, proposed by
   Claude and to be confirmed in use. The question stores its expiry so the clock can find it.
6. **Several pending questions:** each is stored linked to its operation in the database; the graph state only
   remembers the last one. The short reply is read against the last one; if it could belong to another, `understand`
   asks which (document 13).
7. **No model in this piece:** questions come from templates per type of data, with amounts and dates
   formatted by the code. Our own judgment, consistent with documents 07 and 14.

## Rules of request 13 that it applies
1 each question linked to its draft or task; 2 with several drafts it says which one it's about; 4 a single question per
turn; 7 reminder at 1 and 3 days and discard at 7; 8 when it doesn't understand, it says so and offers options instead of
repeating the summary. Rules 3, 5 and 6 are applied by `understand` (document 13) and `confirm_before_writing`
(document 14).

## Where each decision comes from
Official: LangGraph pauses, Meta buttons and lists, Dialogflow CX reprompt and Copilot Studio practices.
Our own judgment: cap of three pieces of data, at most two re-asks, templates with no model.

**Not verified:** button and list limits on Twilio (later verified, document 28); that two re-asks is the right number with
real users; the 1, 3 and 7 day periods.

## Built (2026-09-28, `staff_bot_v2/nodes/ask_for_data.py`): the first LangGraph piece
The subgraph is `save_question` -> `ask` (the pause) -> `read_reply`, with `re_ask` back to `ask` and `put_on_hold`
at the end. It is built with `langgraph`; the model is not involved.
- **The pause is `interrupt()`, alone in its node.** The value handed to `interrupt` is the messages to send (the
  runner writes them to the outbox); the answer comes back through `Command(resume={"text", "button_id"})`. If the
  graph ends instead (on hold), its last `messages` are what to send.
- **Effects never sit in the pause node.** On resuming, LangGraph runs that node again from its first line, so saving
  the question is its own node BEFORE it. Proved by mutation: put the save inside `ask` and a test that counts rows
  fails (one row per resume and per re-ask). This property was first missed by my own tests.
- **Re-asking is an edge back to `ask`**, not a loop inside it (decision 3). At most 2 re-asks (rule PED-11), each
  with different wording and without repeating the summary (PED-08); then `put_on_hold` (status `waiting`, not
  discarded). Attempts are stored in `pending_questions.attempts`. The question lives 7 days (`expires_at`).
- **Options:** up to 3 buttons (`p:<question>:<n>`), 4 to 10 a list (`l:<question>:<n>`), more than 10 a question that
  asks to narrow down. The answer can be a tap, the number, the label, or a part of exactly one label
  (accents and case ignored). A tap whose id belongs to another question is never accepted, so a stale button from
  yesterday can't answer today's question. A part shared by two options is ambiguous: not guessed, re-asked.
- **Free-text questions** (no options) come back as the raw text; interpreting it is the asking subgraph's model node.
- **The state holds only plain values** (dicts, lists, strings, numbers). Proved with the strict serializer on
  (`LANGGRAPH_STRICT_MSGPACK=true`) across two separate Python processes (one pauses, another resumes).
- **Two LangGraph traps found:** (1) with `from __future__ import annotations`, LangGraph resolves the state's annotations
  by name in the module, so the state type and its imports must be at module level, not inside a function;
  (2) the database connection can't ride in the state, so nodes get it from a `get_conn` given to
  `make_ask_for_data`, which returns the uncompiled graph (the caller compiles it with a checkpointer or adds it to a
  parent graph as a node).
- A wrong id fails loudly (`ValueError`), never as a silent no-op.
- Questions built so far: whose is this file (`which_operation`), what kind of document (`document_type`), which
  document to send (`which_document`). The Spanish wording is a first draft for Edgar and Gisela to correct.
- Not built: the questions of the other subgraphs (missing fields of a draft, payments...), combining up to three
  missing fields in one question (PED-04), and the runner that sends the payload and resumes the graph.

### Full names (2026-09-28, asked by Edgar)
A button label holds 20 characters and a list row 24 (Twilio, document 28), so "Fernando Zapata Burgos" showed as
"Fernando Zapata Bur…". The message body now lists the options in full, numbered, each with its destination
("3. Fernando Zapata Burgos — Punta Cana"), and the buttons stay as a shortcut; typing the number works and is now
visible. In a list, a row whose label is cut carries the whole name in its description. A list doesn't show numbers, so
a re-ask over a list says "escribe el nombre" instead of "escribe su número". Each line is capped at 150 characters
and the body at 1024 (WhatsApp's limit), however long the names.

## Built: the same piece with no pause, `answer_question` (2026-09-29)
`ask_for_data.answer_question(conn, tenant, salesperson, question_id, reply)` applies a reply using only the
`pending_questions` row: same matching (tap, number, label, part of one), same limit of two re-asks, then on hold.
It answers `ANSWERED`, `NOT_UNDERSTOOD` (with the question rebuilt in new words), `ON_HOLD` or `GONE` (closed,
expired, not the person's, another franchise's: never answered). Why: a live `interrupt` is abandoned when a new
message arrives on its thread (document 05, section 15), and the row is not. The documents subgraph uses this
one; the LangGraph piece above stays for a flow that needs a real pause. `open_question` saves the row and returns
the messages, and a question whose `subject` says `purpose: "send"` asks "¿De cuál operación quieres el itinerario?"
instead of "¿De quién es este archivo?".

## Status update (2026-09-29, audit against this document)
- **Combining up to three missing fields in one question (PED-04) is built** for registering (`register_flow._group`): the currency ends a group and two amounts are never asked together (document 20, validation 3). Decision 1's cap of three stays its own judgement.
- **Questions built now**: whose is this file, what type, which document (documents); which field(s) of a draft (`complete_draft`, free text), which currency, what to fix (register); **which pending question** (`which_pending`).
- **`ask_which_pending` (PED-03) is built** (`nodes/which_pending.py`): when the router is unsure whether a reply answers a question, or which of several, the person is asked WHICH (the newest four as options, plus "Otra cosa"). The message that caused the doubt is kept in the
  question's subject and applied to the chosen one, so it is never said twice. **DECISION, declared: this question lives 30 minutes, not the 7 days of the others.** Otherwise, ignored, it would stay the "latest question" and the router would read every later reply
  against its text. "Otra cosa" drops the message ("Va. Dime qué necesitas."): re-running it through `understand` would need re-entering the graph.
- PED-02: a question of a draft always says which operation it is about.

## Status update (2026-09-30): the same open question is reused
`save_pending_question` returns the id of an identical question that is still open (same person, draft, operation, kind, subject and options) instead of inserting another: a turn that runs again (the worker died, the lease requeued it) would otherwise leave two, and the buttons of the message
that already went out would point at the older one. A question that was answered or expired is asked again as a new one. See document 26.

## Status update (2026-09-30): how long a question captures replies
A question of a registration captures the person's typed replies for **24 hours** (`CAPTURE_WINDOW_HOURS`); the row lives 7 days (PED-07). After the window it is dormant and the draft is brought back with "sigue lo de Julián" (`WHICH_DRAFT` asks which when several match). The documents' questions keep 7 days until they have a way back. Sources and reasoning: document 06.

**Updated 2026-10-03 (found in a real chat):** the questions of a REMINDER or a SUPPLIER capture for **3 hours** (`SHORT_CAPTURE_HOURS`), not for the 7 days of their row: they are cheap to ask again and have no draft to bring back, and one the person walked away from (a reminder question left at 15:13) made the "Hola" of 23:05 answer "No estoy seguro de lo que necesitas". The remaining questions of payments and changes (`AMOUNT_SCOPE`, `WHICH_PAYMENT`, `WHICH_FOR_TOTAL`, `WHICH_SCOPE`) join the 24-hour list of their siblings. The questions of documents and of an uploaded chat keep their 7 days (a file waits for its owner). A dormant question stays `open` until its 7 days end; it just no longer captures a reply or blocks a greeting. Three hours is our heuristic, generous next to Lex (5 min), Dialogflow CX (30 min) and Rasa (60 min).

## A question asked again, and how long a question captures (2026-10-05, found in a real chat)

**What happened.** The question about the date of Javier's sale («¿Cuál es la nueva fecha de la venta?») was asked at 14:07 and left open. A registration's question about the price of a quote was asked at 17:31. At 17:33 the sale's question was asked again, and the reply «13 de enero» at 17:34 was applied to the registration, which answered «¿El 13 de enero es para la fecha de salida o la de regreso?». **Cause (not the router: on that situation it read the reply as the answer to the question just asked, 9 of 9, cases `tq01` to `tq03`):** `save_pending_question` deduplicated by CONTENT and handed back the OLD id of 14:07 for the repeated question; «the latest question» of a person is the open one with the highest id, so the newest was the registration's.

**Fix 1: idempotent by the key of the message, not by content.** The practice (sources opened 2026-10-05): the idempotent consumer pattern records the id of the processed message under a unique key per (consumer, message) ([microservices.io](https://microservices.io/patterns/communication-style/idempotent-consumer.html)); Stripe's idempotency is a key made by the CLIENT, unique per operation, never a comparison of content, and a reused key with other parameters is an error ([Stripe](https://docs.stripe.com/api/idempotent_requests)); the Postgres design of the same (unique per (user, key), a lock for the retry that arrives while the first runs, keys cleaned after about 72 hours) is Brandur's [Implementing Stripe-like Idempotency Keys in Postgres](https://brandur.org/idempotency-keys). **Here:** the key is the message being answered (`ask_for_data.turn_key`: the newest inbox row of the person that is claimed and not processed; a burst is one turn; a requeued turn finds the same rows), stored in the question's data. A turn that runs again finds its question by key and gets the same one; the same question asked in ANOTHER message closes the old open copy and the fresh one is the newest (its capture window starts again). Better than the first fix of this section («the same only while it is the newest», which would have duplicated the first question of a turn that opened two): a test covers that case. **Limits, on record:** the lookup is a SELECT and then an INSERT, safe because the worker is ONE process on purpose; with several, a unique index on (person, key, content) would be needed (the sources use one) and asks a migration of production. No cleanup job is needed: the key lives inside the question, which already expires. Outside a turn there is no key and the same question is replaced, never duplicated.

**Fix 2: the questions that clarify ONE action capture for 60 minutes, not 24 hours.** `ONE_SHOT_CAPTURE_KINDS` (a data of a change, a payment, the amount scope, which payment, which one takes the difference, the scope of a name, the reason of a cancellation) move from the 24-hour list to `ONE_SHOT_CAPTURE_MINUTES = 60`. The question of a registration keeps its 24 hours (a draft is work in progress that waits and has a way back), the reminders' and suppliers' keep 3 hours, the documents' keep their seven days. **Why, with the sources:** replies come fast with a long tail (a published study of WhatsApp: about 69% of the messages answered in 5 minutes, 0.22% not in a week, [arXiv](https://arxiv.org/html/2605.03687v1); chats of young people, personal, selected as their most important: it is not our case); pending approvals should expire and fail closed ([Cloudflare](https://developers.cloudflare.com/agents/concepts/agentic-patterns/human-in-the-loop/)); the references end the session at 30 to 60 minutes and at most 24 hours (Dialogflow CX [session](https://docs.cloud.google.com/dialogflow/cx/docs/concept/session), Rasa [60 minutes](https://legacy-docs-oss.rasa.com/docs/rasa/domain), Infobip [24 hours at most](https://www.infobip.com/docs/answers/chatbot-settings)). **No source gives a number for a staff assistant over WhatsApp, and nobody recommends different timeouts by type of action (Cloudflare says nothing of it): 60 minutes and the split by type are OUR heuristics.** What replaces them: the time between a question of the bot and its answer in real use (the sources' own warning: a WhatsApp reply has a long tail; and it is asynchronous: Dialogflow's 20 minutes cannot be copied). **Cost, on record:** a person who answers after an hour is read as a new message («No estoy seguro» or the router's choice) and has to say it again; the question stays open until its seven days end, it only stops capturing. **Not adopted, no source:** closing the old questions when the topic changes (the references bookmark the original task and come back to it, which is what a draft that waits does) and pairing the answer with WhatsApp's «Responder» context (Twilio sends `OriginalRepliedMessageSid` for 7 days, but no source recommends it and the agents rarely use «Responder»).

Tests: 6 for the key (a retry is the same question, a retried turn that opened two, asked again in another message, with nothing in between, another person's untouched, outside a turn), 3 for the windows (one action: 60 minutes; a registration: 24 hours; no kind in two windows) and the whole free suite passes.

**Updated 2026-10-10 (document 06, «The register agent chooses among the franchise's own lists»):** a question with options can say `free_text_ok` in its subject. Then a typed reply that matches no option (not a tap, not a number, not a label) comes back as `{"text": ...}` instead of «no entendí», so a model can read it against the options that were offered. Only the question «¿es la misma persona?» (register, similar client) sets it; every other question keeps the rule above (a tap, a number, the label or a part of exactly one label, else re-ask). A tap on a button is still the shortcut and never calls a model.

## A typed reply that no option matches is read by the model (2026-10-18, `nodes/choose_option.py`, always on)
**Why.** Edgar, after reading the real chats: «si es inteligente por definición en ese momento entiende la oración». Decision 7 above («no model in this piece») left every question with options answered by the code alone: a tap, a number, the exact label or a part of ONE label. «La de Cancún», «el de Marisol» or «es lo que cobra por todo el viaje» got «No te entendí. Toca una opción» and, after two re-asks, the question was put on hold. `documents_agent.interpret_owner_reply` had already made this exception for ONE question («¿de quién es este archivo?», `DOCUMENTS_SAVE_AGENT`); this is the same idea for all of them.
**DEVIATION from decision 7 (Edgar accepted it; always on, no variable: undoing it is a revert).** After the router says the message answers the open question (`resume_pending`), and only when the plain matching finds no option, the model reads the reply against the numbered options the code stored and returns the NUMBER of the one it means with the words that decided it. The code rejects a number that is not in the list and words that are not in the reply; anything else (no pick, two options fit, another request, thanks, «no sé», a name not in the list) leaves the old behaviour: the question is asked again. A tap is never second-guessed and the plain matching always goes first. The model sees the question, the options (label and description), the reply and the last lines of the conversation, never ids or other data of the agency; it writes nothing the person reads. The answer then goes on as if that option had been tapped, so everything after it (confirmations, checks) is unchanged.
**Measured (`option_cases.json`, 16 cases written for this node, not taken from real chats: positions, a client, a destination, a date, «total / por persona», the closing reasons; and the cases that must NOT pick: two options that fit, a name that is not in the list, «no sé», another request, thanks).** Haiku 4.5 (the adapter's default), 3 runs: 16/16, 16/16, 16/16; $0.0012 a call. **Not measured:** the whole flow with the real router (`conversations_real.py`), other phrasings, and how often this happens in real chats (it was never counted).
**Tests:** `test_choose_option.py` (11): the pick goes on as the tap of that option, the plain matching goes first without a model call, six kinds of choice the code cannot verify are ignored, a spent budget leaves the old behaviour, a tap is not second-guessed, what `checked` requires. Mutation: without the wiring in `resume_pending` the key test fails.

### Update 2026-10-19: the option reader leaves a reply that carries its own value to the reader of that answer

**What was wrong.** `choose_option` has been always on since 2026-10-18. On «Leí $28,450. ¿Es el total del viaje, o es por persona?», a typed reply with a figure of its own («son 29,518 en total para los dos») was read as the option «Es el total», and the answer went on as that tap: the amount the bot had read replaced the one the person typed. The question says `free_text_ok` (its typed answers are «read like any answer about the price»), so the design already had a reader for that reply; the generic one ran first and took it. Found when a test written for the old flag-off behaviour started to fail. **Measured first** (real model, Haiku 4.5, 2 runs): the new cases `c17`, `c18` and `c20` (a reply with an amount of its own) picked option 1 every time. **Fix.** One rule and one example in the prompt (rule 5): a reply that gives its own value instead of choosing is not a choice: null, and the old path reads it. No code rule: the model decides. **Measured after:** the 16 old cases and the 4 new ones, 20/20 in two full runs (a third was cut by the spend cap). The test that failed (`test_words_instead_of_a_tap_are_the_answer_about_the_price…`) now scripts the reader's decline.
