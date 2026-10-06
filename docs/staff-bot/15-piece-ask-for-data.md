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

## A question asked again becomes the newest question (2026-10-05, found in a real chat)

**What happened.** The question about the date of Javier's sale («¿Cuál es la nueva fecha de la venta?») was asked at 14:07 and left open. A registration's question about the price of a quote was asked at 17:31. At 17:33 the sale's question was asked again, and the reply «13 de enero» at 17:34 was applied to the registration, which answered «¿El 13 de enero es para la fecha de salida o la de regreso?». **Cause (not the router: the router, run on that situation, read the reply as the answer to the question just asked, 9 of 9, three phrasings x three runs, cases `tq01` to `tq03`):** `save_pending_question` is idempotent by content (constitution 4: a turn that runs again after the process died must not leave two open questions), and it handed back the OLD id of 14:07 for the repeated question; the person's «latest question» is the open one with the highest id, so the newest was the registration's. The idempotency was right for a retry and wrong for a question asked again hours later. **Fix, one rule and no time window:** the same open question is still THE question only while it is the NEWEST open question of the person, which is exactly what a retry finds (nothing was asked after it); if something was asked after it, the repetition is a new question: the old copy is closed (`discarded`) and a fresh one is the newest (the registration's question is untouched and its answer still works). It never touches another person's questions. Tests: 3 (a retry is the same question, the repeated one becomes the newest and the old copy is closed, another person's are untouched) and the 65 of the question piece still pass. **Residual, on record:** a question repeated with nothing asked in between keeps its old row (still the newest, so nothing is misrouted; only its 24-hour capture window counts from the first time it was asked); the buttons of the OLD message of a closed copy answer «esa pregunta ya no está vigente».
