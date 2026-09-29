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
