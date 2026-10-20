# -*- coding: utf-8 -*-
"""The turn runner: from a claimed burst of messages to the graph and the outbox
(documents 05 "error strategy", 25 and 27).

    listen_and_claim (inbound.py)  ->  process_batch  ->  run_turn
        joins the burst, gets the user from the database, puts the files on disk,
        runs the graph, and, if anything unexpected breaks, leaves a trace, a
        dead-letter entry per message and a brief message to the person (TRA-03)

This is PLUMBING around the graph, like `inbound.py`: it decides nothing about what a message
means. The graph (`turn.py`) does.

- **One turn per burst.** The messages of a burst become ONE input: texts joined in order, the
  files as a list, the last button tapped. The turn's key is the `sid` of the FIRST message, so
  running the same burst twice writes the same outbox keys and nothing is sent twice (document 27).
- **The user comes from the database, never from the message** (constitution, principle 6): the
  salesperson and the franchise are the ones the burst was claimed for.
- **Files are put on disk here** (the graph's `InputFile.path`; the state never holds bytes) by a
  `fetch` function given by the caller, so the runner doesn't know how Twilio serves media. The
  staged files are deleted when the turn ends, whatever happens.
- **Failure (TRA-03):** an unexpected exception is logged with its trace, every message of the burst
  gets one more attempt in the dead-letter queue (`inbound.mark_failed`, which sets `failed_at` for
  manual review after three), and the person gets one short message instead of silence. It never
  retries on its own (document 05). `KeyboardInterrupt` and the like are not caught.
- **The graph needs a checkpointer** (in production Postgres, `LANGGRAPH_STRICT_MSGPACK=true`,
  document 26): what waits between turns (`request_queue`) lives in the thread `tenant:salesperson`.

A process that DIES (a kill, not an exception) between the claim and the answer loses nothing:
`inbound.claim_batch` takes a lease, `listen_and_claim` marks the burst processed only after this
runner returned, and `requeue_stale_claims` gives a burst back after `LEASE_SECONDS`, counting an attempt
(three and it goes to manual review). What can still happen: the turn ran twice (the model was called
twice; the outbox keys stop a double send).

Not built here: the webhook that calls `inbound.receive_message`, the Twilio media download, and the
alert to the owner when a failure happens while writing (there is no write path yet).

Nothing in this file imports `langgraph` or `langchain`.
"""
from __future__ import annotations

import logging
import os
import shutil
import tempfile
import traceback
from typing import Callable

from staff_bot_v2 import alerts, inbound, observability, permissions, voice, wording
from staff_bot_v2.contracts import Result, ResultType, Role
from staff_bot_v2.respond import lookup_destination, write_outbox
from staff_bot_v2.storage import safe_name

log = logging.getLogger(__name__)

# `fetch(attachment)` returns the file's bytes; `attachment` is the dict stored in `inbox.attachment`.
Fetch = Callable[[dict], bytes]


def load_user(conn, tenant_id: int, salesperson_id: int) -> dict:
    """Who is writing, from the database. A salesperson who doesn't belong to that franchise is an error."""
    with conn.cursor() as cur:
        cur.execute(
            "SELECT v.nombre, v.es_dueno, t.zona_horaria FROM vendedores v JOIN tenants t ON t.id = v.tenant_id "
            "WHERE v.id = %s AND v.tenant_id = %s", (salesperson_id, tenant_id))
        row = cur.fetchone()
    if row is None:
        raise ValueError(f"salesperson {salesperson_id} does not belong to tenant {tenant_id}")
    name, is_owner, timezone = row
    with conn.cursor() as cur:
        granted = permissions.load(cur, tenant_id, salesperson_id)
    return {"tenant_id": tenant_id, "salesperson_id": salesperson_id, "name": name,
            "role": (Role.OWNER if is_owner else Role.SALESPERSON).value, "timezone": timezone, "permissions": granted}


def turn_key(batch: list[dict]) -> str:
    """The same burst always has the same key: the `sid` of its first message."""
    first = batch[0]
    return first["sid"] or f"inbox-{first['id']}"


def build_input(batch: list[dict], fetch: Fetch, staging_dir: str) -> dict:
    """One graph input from a burst. `attachment` is either a tapped button (`{"button": {"id", "label"}}`)
    or a file (`{"url", "mime", "name"}`); the webhook decides which when it stores the message."""
    texts, files, button = [], [], None
    for message in batch:
        if (message.get("text") or "").strip():
            texts.append(message["text"].strip())
        attachment = message.get("attachment")
        if not attachment:
            continue
        if "button" in attachment:
            button = attachment["button"]  # the last tap wins
            continue
        content = fetch(attachment)
        name = safe_name(attachment.get("name"))
        path = os.path.join(staging_dir, f"{message['id']}-{name}")
        with open(path, "wb") as f:
            f.write(content)
        files.append({"name": attachment.get("name") or name, "mime": attachment.get("mime") or "",
                      "size_bytes": len(content), "path": path})
    confidences = [m["stt_confidence"] for m in batch if m.get("stt_confidence") is not None]
    built = {"sid": turn_key(batch), "text": "\n".join(texts),
             "channel_source": "audio" if any(m.get("source") == "audio" for m in batch) else "text",
             "received_at": max(m["created_at"] for m in batch).isoformat()}
    if button:
        built["button"] = button
    if files:
        built["files"] = files
    if confidences:
        built["stt_confidence"] = min(confidences)
    return built


def failure_note(error: Exception) -> str:
    """What a dead-letter entry says about a failure: the class, the place (file, line and function of the last frame of OUR code) and the error's own message. The place is what was missing on 2026-10-16: an `IndexError: list index out of
    range` was stored with no line, the logs of that deployment were gone three days later, and the bug could not be found. The message is the exception's own, as before, and the whole is cut at 500."""
    frames = traceback.extract_tb(error.__traceback__)
    ours = [frame for frame in frames if "staff_bot_v2" in frame.filename.replace("\\", "/")] or frames
    where = f" @ {os.path.basename(ours[-1].filename)}:{ours[-1].lineno} {ours[-1].name}" if ours else ""
    return f"{type(error).__name__}{where}: {error}"[:500]


def _fail(conn, user: dict, batch: list[dict], error: Exception) -> None:
    """TRA-03: a trace, a dead-letter entry per message, and one brief message. Never silence."""
    log.exception("turn failed for salesperson %s of tenant %s (first message %s)",
                  user["salesperson_id"], user["tenant_id"], turn_key(batch))
    conn.rollback()  # a database error inside the turn leaves the connection in a failed transaction
    in_manual_review = False
    for message in batch:
        in_manual_review |= inbound.mark_failed(conn, message["id"], failure_note(error))
    alerts.notify("unexpected_failure", conn, user["tenant_id"], error=error)     # the class and the place, never the message (document 43)
    if in_manual_review:
        alerts.notify("dead_letter", conn, user["tenant_id"])
    brief = wording.result_messages(Result(type=ResultType.NOT_AVAILABLE))
    destination = lookup_destination(conn, user["tenant_id"], user["salesperson_id"])
    write_outbox(conn, user["tenant_id"], user["salesperson_id"], destination, brief, f"{turn_key(batch)}:error")


def run_turn(conn, graph, tenant_id: int, salesperson_id: int, batch: list[dict], *, fetch: Fetch,
             staging_root: str | None = None, transcriber=None) -> str:
    """Runs one turn for one claimed burst. Returns "ok" or "failed"; only a bug in the failure path
    itself propagates."""
    user = load_user(conn, tenant_id, salesperson_id)
    staging_dir = tempfile.mkdtemp(prefix="turn-", dir=staging_root)
    try:
        if any(voice.is_voice(message) for message in batch):   # document 41: the voice notes become text BEFORE the graph, and the person is told what was understood (or why not)
            key = turn_key(batch)
            batch, said = voice.prepare(conn, user, batch, fetch, transcriber)
            if said:
                destination = lookup_destination(conn, tenant_id, salesperson_id)
                write_outbox(conn, tenant_id, salesperson_id, destination, [m for line in said for m in wording.text_messages(line)], f"{key}:voice")
            if not batch:
                return "ok"
        state = {"user": user, "input": build_input(batch, fetch, staging_dir),
                 "control": {"trace_id": turn_key(batch), "errors": [], "retries": 0}}
        with observability.turn(tenant_id, salesperson_id, trace_id=state["control"]["trace_id"], text=state["input"].get("text", ""), messages=len(batch)):   # Langfuse: a trace per turn, a session per person; off unless its keys are set
            callbacks = observability.graph_callbacks(tenant_id)   # node spans for Langfuse's graph view: only for the tenants whose text goes (observability.py)
            graph.invoke(state, config={"configurable": {"thread_id": f"{tenant_id}:{salesperson_id}"}, **({"callbacks": callbacks} if callbacks else {})})
        return "ok"
    except Exception as error:
        _fail(conn, user, batch, error)
        return "failed"
    finally:
        shutil.rmtree(staging_dir, ignore_errors=True)


def make_process_batch(get_conn, graph, *, fetch: Fetch, staging_root: str | None = None, between_turns=None, transcriber=None):
    """The `process_batch` that `inbound.listen_and_claim` calls for every claimed burst. `between_turns`, if given, runs BEFORE each turn in the same thread (so
    never while a turn writes): housekeeping such as pruning checkpoints. It must not break a turn, so a failure in it is logged and the turn goes on."""

    def process_batch(tenant_id: int, salesperson_id: int, batch: list[dict]) -> None:
        if between_turns is not None:
            try:
                between_turns()
            except Exception:
                log.exception("housekeeping between turns failed; the turn goes on")
        run_turn(get_conn(), graph, tenant_id, salesperson_id, batch, fetch=fetch, staging_root=staging_root, transcriber=transcriber)

    return process_batch
