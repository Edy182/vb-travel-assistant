# -*- coding: utf-8 -*-
"""`gate`, the last step of `understand` (document 13, decision 5): the model
proposed, this decides where the turn goes. Pure code. The rules are those of
request 13 (asking and understanding the short reply):

- The message answers the pending question   -> `resume_pending`, with the text as the reply.
- It could answer it, or another (unsure)    -> `ask_which_pending`: ask which, never guess (rule PED-03).
- Unclear                                    -> a reply that says what the bot can do (`unclear`).
- Out of scope                               -> a short polite refusal (`out_of_scope`).
- One request                                -> the subgraph that attends it.
- Two requests                               -> the first now; the second WAITS in the queue with its
  text, and `respond` asks "¿Sigo con eso?" afterwards (PED-10). It never runs on its own.
- A new request while a question is pending  -> the request is handled and the question stays open
  (PED-06): nothing here closes it.

An inconsistency is not papered over: if the model says the message answers a pending
question and none is open (it read the bot's last message as a question), there is nothing
to resume, so the bot asks what the person means instead of pretending.

Routes are plain strings: a subgraph name (`documents`, `register_convert`, `query`,
`change_cancel`, `payments`, `reminders`, `suppliers`), `resume_pending`, `ask_which_pending`,
or `respond` (the answer is already in `result`).

Nothing in this file imports `langgraph` or `langchain`.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from staff_bot_v2.contracts import AnswersPending, ResultType
from staff_bot_v2.nodes.classify_request import GROUP_OF, Classification
from staff_bot_v2.nodes.read_context import PendingQuestionInfo


@dataclass(frozen=True)
class Decision:
    route: str
    requests: tuple[int, ...] = ()          # the request being attended now
    queue: tuple[dict, ...] = ()            # what waits: {"request", "group", "text"}
    result: dict | None = None              # for `respond`: {"type", "data"}
    reply: dict | None = None               # for `resume_pending`: {"text", "button_id"}
    notes: tuple[str, ...] = field(default=())


def _result(kind: ResultType, **data) -> dict:
    return {"type": kind.value, "data": data}


def decide(classification: Classification, *, text: str, pending: PendingQuestionInfo | None) -> Decision:
    notes = list(classification.notes)

    if classification.answers_pending == AnswersPending.YES:
        if pending is None:
            notes.append("the message was taken for an answer but no question is open")
            return Decision("respond", result=_result(ResultType.UNCLEAR), notes=tuple(notes))
        return Decision("resume_pending", reply={"text": text, "button_id": None}, notes=tuple(notes))

    if classification.answers_pending == AnswersPending.UNSURE:
        if pending is None:
            notes.append("unsure whether it answers something, and nothing is open")
            return Decision("respond", result=_result(ResultType.UNCLEAR), notes=tuple(notes))
        return Decision("ask_which_pending", notes=tuple(notes))

    if classification.special == "out_of_scope":
        return Decision("respond", result=_result(ResultType.OUT_OF_SCOPE), notes=tuple(notes))
    if classification.special == "unclear" or not classification.requests:
        return Decision("respond", result=_result(ResultType.UNCLEAR), notes=tuple(notes))

    first, *waiting = classification.requests
    queue = tuple({"request": r, "group": GROUP_OF[r].value, "text": text} for r in waiting)
    return Decision(GROUP_OF[first].value, requests=(first,), queue=queue, notes=tuple(notes))
