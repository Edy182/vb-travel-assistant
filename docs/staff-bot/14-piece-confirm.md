# Shared piece: confirm before writing (draft, 2026-09-26)

Diagram and tables: artifact "Confirm before writing piece". The decisions marked as a proposal were
resolved by Claude on Edgar's delegation; they can be reverted. It's used by register and convert (06), cancel and
changes to money or deadlines (08), payments (10), new reminders (11) and deleting suppliers (12). It isn't used by
documents (09), adding suppliers (12) or risk-free changes.

## Structure
`check_gates` → `save_proposal` → `show_and_wait` (the pause) → `interpret_reply` →
`revalidate` → `write`. Exits: `discard`, `expired`, `already_executed`, `conflict`, or going back to the subgraph that
asked. **No model:** the summary is built by code from raw data and a template per action.

## Decisions (proposal)
1. **A single pause per node, in its own node, with what comes before it repeatable.** Official LangGraph source
   (docs.langchain.com/oss/python/langgraph/interrupts): the node re-runs from the start on
   resuming; effects before the pause must be idempotent; the order of several pauses matters; the pause isn't
   wrapped in `try/except`; and you don't make a loop with the pause inside, but a conditional edge that
   goes back to the node. That's why `save_proposal` goes before and apart, and re-asking is done through edges.
2. **Approve or reject as the resume value:** official pattern (`Command(resume=...)` deciding the
   path), extended to three outputs: confirm, correct, discard.
3. **WhatsApp buttons: at most three, title up to 20 characters, body up to 1024 and id up to 256**
   (official Meta source, developers.facebook.com, "Interactive reply buttons"). "Confirm", "Correct"
   and "Discard" fit. The id carries the proposal and the decision, for example `c:<id>:ok`, and on tapping it arrives in the
   `button_reply` object. This is from Meta's direct API; today the bot goes through Twilio and I didn't verify that its
   limits are the same. (Later verified for Twilio, document 28: id up to 200 characters.)
4. **Expiry on the server, not on the button.** A WhatsApp button stays tappable forever;
   the proposal stores its expiry and, on confirming, `revalidate` rejects what's expired with a message and offers to
   prepare it again. An expired proposal isn't reopened. Third-party support (Agno's documentation and
   agent repositories): fail toward the safe side (don't execute) on expiry, and an expired one can't be
   acted on. **The period (proposal: 24 hours) is my own judgment.** Drafts last days (document 05); what
   expires is the summary shown, not the draft.
5. **Revalidate before writing:** expiry, already executed, the operation's version and permission. It's the same
   version check as in documents 08 and 10, done in a single piece. Our own judgment.
6. **Idempotency by proposal id:** tapping Confirm twice, or retrying after a failure, returns the
   first-time result and doesn't write another.
7. **Only a button or a clear yes confirms.** Text that isn't a clear yes doesn't confirm: it goes through `understand`
   with the confirmation pending (document 13). The list of "clear yeses" is short and in code; it has to be
   written with real eval cases ("dale", "sí, regístrala", "confirmo").
8. **Numbers and names are set by the code.** The summary is built with templates and money and
   date formatting in code; the model doesn't take part. Our own judgment, consistent with `verify_figures` in document 07.

## Rules it applies
Money and deadlines always ask for confirmation; registering and cancelling too; confirming requires a clear yes or the button
(request 13, rule 5); changes show the before and after (document 08); never half-done data
(document 05).

## Where each decision comes from
Official: pauses and resuming (LangGraph), buttons (Meta). Third parties: expiry and failing closed. Our own
judgment: the 24-hour period, revalidating in a single piece, the list of "clear yeses" and the template-based summary.

**Not verified:** button limits on Twilio (later verified, document 28); the right expiry period in real use; how a
button tapped after the graph changed version behaves (point 13.3 of document 05).

## Built (2026-09-29): `confirm.py`, `summaries.py`, `registration.py`
The piece as code, without a model and NOT yet wired into the graph (that comes with the register subgraph). A proposal lives in `proposals`, not in the graph (a paused
graph is abandoned when a message arrives; the row isn't: same reason as the questions, document 33).
- **`create_proposal`**: exactly what would be written, expiring after 24 hours (the SERVER's clock: a button stays tappable forever). One open proposal per person: a new one
  closes the older pending ones, so an old button can't write stale data; asking for the same thing again returns the same proposal (a node that re-runs doesn't pile them up).
- **`confirm`** (TRA-05): locks the row (`FOR UPDATE`) and, inside the lock, runs the writer and marks the proposal executed in ONE transaction. A second tap gets the first result back;
  two taps at the same instant serialise on the lock (tested with threads); a crash before the commit leaves nothing written and the proposal still pending. **`discard`**, and
  the exits of TRA-04: expired, discarded and unknown proposals are never executed; another person's or another franchise's proposal is NOT_FOUND; if the world changed (a supplier
  deleted meanwhile) it is a CONFLICT: nothing is written, the proposal is closed, and the person is offered to prepare it again.
- **`read_reply`**: only a button or a clear yes confirms, whole message only. **"ok" and "no" are deliberately NOT in the lists** ("no, está mal" wants a correction, not a discard); a yes
  inside a longer message ("sí pero el precio es 50 mil") is NOT a yes; the typed digits 1, 2, 3 are the buttons' text version (Twilio sends them as text for now, document 33).
  The list is short and is code: it must still be extended with real cases (document 14, decision 7).
- **`summaries.operation_summary`**: made by code, in Spanish: money and dates formatted here, every free-text value cut to a size, so the whole summary always fits WhatsApp's 1024
  characters (a test with absurd inputs; too long is a loud error, never a silently cut message that could hide the price). A line break inside a note can't forge a line of the summary.
- **`registration.py`** is the only file that knows about quotes: `propose_registration` looks for a repeat and says it ONCE in the summary (REG-07); confirming still registers. The writer
  refuses data that isn't ready or a supplier that isn't the franchise's, and that becomes a CONFLICT.
- **Found by mutation testing:** closing a proposal after a conflict without rolling back the writer's own inserts would have COMMITTED the half write. The first tests only had writers that
  refused before writing; a test that writes and THEN conflicts was missing and is there now.
- 17 tests of the summary (pure), 55 of the proposal against Postgres; 45 mutations, all caught after the added tests.
- **Not yet:** wiring (`understand` must know an open proposal exists, so "sí" routes here); the "Corregir" path (it goes back through the model with the correction); doubts (`read_material`, REG-10).

## Status update (2026-09-29, audit against this document)
The "Not yet" list above is done: the piece is wired (`register_flow.handle_proposal`; `understand` knows an open proposal exists through `read_context`), the "Corregir" path asks what to change on the same draft and reads the new value with `read_material` (it OVERWRITES,
unlike an answer), and the doubts (REG-10) are marked in the summary. `proposals.draft_id` ties a proposal to its draft: confirming closes the draft in the same transaction as the write. Document 14's own judgement stands: 24 hours, and the short list of clear yeses.
