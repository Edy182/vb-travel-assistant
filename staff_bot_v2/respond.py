# -*- coding: utf-8 -*-
"""`respond`, the exit of every turn (document 16, rules PED-10 and the channel
limits). No model. It gathers what has to be said, fits it to WhatsApp's
limits, and WRITES it to the outbox; a separate process sends it
(`outbound.listen_and_send`, document 27). The graph never sends: on resuming
or retrying a node re-runs, and neither Twilio nor Meta offers an idempotency key
for sending, so the outbox is where duplicates are prevented.

The steps of the document's diagram (`build_message`, `apply_limits`,
`resume_queue`, `save_context`, `write_outbox`) are pure functions here, chained
inside ONE graph node. DEVIATION, declared: the document draws five nodes, but
none of them pauses or has a reason to be checkpointed on its own, and each
extra node is one more checkpoint write per turn (document 26). Reversible.

- What is said: the messages already built by a piece (a question from
  `ask_for_data`, in `output`) plus the ones a result turns into (`wording.py`).
  An EMPTY turn is never left in silence: it says "algo falló" and records the error.
- Limits (document 16, decisions 5 and 6): adjacent short texts are merged, and more than 3
  messages in one turn is a bug in whoever built them (it raises, it doesn't drop). A text longer
  than 4096 characters can't even be built (`TextMessage` refuses it), so it is split where it is
  created, in `wording.text_messages`. Buttons
  and list bodies are already bounded by their own models.
- The queue: if the message held a second request that is still waiting, the
  last thing said is a question with "Sí, sigue" / "Ya no". It never runs on its own
  (an action nobody asked for must not run).
- `save_context`: the "last four lines" the bot remembers are read from the
  outbox itself (document 17), so there is nothing extra to save.
- Idempotent: each message is written with the key `<sid of the turn>:<order>`, so
  repeating this node (a resume after a crash) doesn't duplicate anything.
- It clears what must not live between turns (`result`, `output`, `requests`,
  `operation_reference`, `answers_pending`, `work`): LangGraph erases nothing on its own
  (contracts.py, header of the State section).

Nothing in this file imports `langgraph` or `langchain` at module level.
"""
from __future__ import annotations

from staff_bot_v2 import outbound, person_numbers, wording
from staff_bot_v2.contracts import (
    AnswersPending, ButtonsMessage, MessageButton, OutputMessage, Result, ResultType, TextMessage,
    output_message_adapter,
)

MAX_MESSAGES_PER_TURN = 3
MAX_TEXT_CHARS = wording.MAX_TEXT_CHARS  # Meta's limit for a text message (document 16, decision 5)
split_text = wording.split_text


def apply_limits(messages: list[OutputMessage]) -> list[OutputMessage]:
    """Fits the messages to what one turn may send. A text can't be longer than the limit here:
    `TextMessage` itself refuses it, so long text is split where it is BUILT (`wording.text_messages`)."""
    merged: list[OutputMessage] = []
    for message in messages:
        if (merged and isinstance(message, TextMessage) and isinstance(merged[-1], TextMessage)
                and len(merged[-1].body) + 2 + len(message.body) <= MAX_TEXT_CHARS):
            merged[-1] = TextMessage(body=f"{merged[-1].body}\n\n{message.body}")
        else:
            merged.append(message)
    if len(merged) > MAX_MESSAGES_PER_TURN:
        raise ValueError(f"{len(merged)} messages in one turn; the limit is {MAX_MESSAGES_PER_TURN}")
    return merged


def queue_prompt(queue: list[dict], turn_key: str) -> ButtonsMessage | None:
    """"Sí, sigue" / "Ya no" for the request that was waiting. Only the first: a
    message holds at most two requests (document 13), so the queue has at most one."""
    if not queue:
        return None
    return ButtonsMessage(
        body=wording.queue_prompt_text(queue[0].get("text", "")),
        buttons=[MessageButton(id=f"q:{turn_key}:go", label="Sí, sigue"),
                 MessageButton(id=f"q:{turn_key}:drop", label="Ya no")])


def lookup_destination(conn, tenant_id: int, salesperson_id: int) -> str:
    """The number to answer to, only within the person's own franchise: the one they last wrote from if it is still theirs (document 48), else their primary."""
    with conn.cursor() as cur:
        wrote_from = person_numbers.reply_number(cur, tenant_id, salesperson_id)
        if wrote_from:
            return wrote_from
        cur.execute("SELECT whatsapp FROM vendedores WHERE id = %s AND tenant_id = %s", (salesperson_id, tenant_id))
        row = cur.fetchone()
    if row is None or not row[0]:
        raise ValueError(f"salesperson {salesperson_id} has no WhatsApp number in tenant {tenant_id}")
    return row[0]


def write_outbox(conn, tenant_id: int, salesperson_id: int, destination: str,
                 messages: list[OutputMessage], turn_key: str, operation_id: int | None = None) -> list[int | None]:
    """One outbox row per message, in order, all stamped with the operation the turn was about (None = about none).
    `None` in the result means that message was already queued by an earlier run of this same turn."""
    ids = []
    for order, message in enumerate(messages):
        queued = outbound.enqueue_message(
            conn, tenant_id, salesperson_id, destination, message.type, message.model_dump(),
            sort_order=order, idempotency_key=f"{turn_key}:{order}", operation_id=operation_id)
        ids.append(queued["id"])
    return ids


def make_respond(get_conn):
    """The graph node. `get_conn` gives a database connection when needed (it never
    travels in the state)."""

    def respond(state: dict) -> dict:
        user, sid = state["user"], state["input"]["sid"]
        control = dict(state.get("control") or {})
        errors = list(control.get("errors") or [])

        messages = [output_message_adapter.validate_python(m) for m in (state.get("output") or [])]
        if state.get("result"):
            messages += wording.result_messages(Result.model_validate(state["result"]))
        if not messages:  # never leave a person in silence
            messages = wording.result_messages(Result(type=ResultType.NOT_AVAILABLE))
            errors.append("respond: the turn ended with nothing to say")
        prompt = queue_prompt(state.get("request_queue") or [], sid)
        if prompt is not None:
            messages.append(prompt)

        messages = apply_limits(messages)
        conn = get_conn()
        destination = lookup_destination(conn, user["tenant_id"], user["salesperson_id"])
        write_outbox(conn, user["tenant_id"], user["salesperson_id"], destination, messages, sid, state.get("turn_operation"))

        return {
            "output": [], "result": None, "requests": [], "operation_reference": None, "turn_operation": None,
            "answers_pending": AnswersPending.NOT_APPLICABLE.value, "work": {},
            "route": "", "context": {}, "classification": {},  # what `understand` left for this turn only
            "control": {**control, "errors": errors},
        }

    return respond
