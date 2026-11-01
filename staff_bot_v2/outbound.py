# -*- coding: utf-8 -*-
"""Outbox and sending: document 21 slice 0 task 5, document 16 ("respond"
piece). Symmetric to inbound.py but in the opposite direction: a message the
graph builds (or that "notify", document 17, builds) is stored in `outbox`
and a separate process sends it, so a graph retry never sends it twice by
accident nor loses it (document 16). Unlike inbound handling there is no
debounce window: a pending message is sent as soon as it's claimed, it does
not wait for more to pile up.

Nothing in this file imports `langgraph` or `langchain`, and everything uses
`psycopg` v3 (staff_bot_v2 no longer shares a pool/driver with the old bot,
2026-09-28).
"""
import json
import logging
import re
import threading
import time
from typing import Callable, Optional, Protocol

import psycopg
from psycopg.types.json import Jsonb

from staff_bot_v2 import alerts, twilio_content

log = logging.getLogger("staff_bot_v2.outbound")

NOTIFY_CHANNEL = "outbound_ready"
POLL_FALLBACK_SECONDS = 5
MAX_ATTEMPTS = 8          # 2, 4, 8 ... 128 seconds between tries: about four minutes before a message is given up (it was three tries in six seconds, which a provider blip of ten seconds exhausted; audit of 2026-10-21)
BACKOFF_CAP_SECONDS = 300  # cap on the backoff between send retries


class SendProvider(Protocol):
    """The contract any WhatsApp provider fulfills (document 16: "the
    provider stays isolated in send, so migrating touches a single node").
    Twilio today; Meta Cloud API direct tomorrow, without touching the rest
    of this file -- document 22, Edgar's decision to stay on Twilio."""

    def send(self, message: dict) -> str:
        """Sends a message and returns the provider's sid. Lets the exception
        propagate if it fails -- this file decides what to do about that
        (retry, mark failed), not the provider."""
        ...


def enqueue_message(
    conn,
    tenant_id: int,
    salesperson_id: int,
    destination: str,
    message_type: str,
    body: dict,
    *,
    sort_order: int = 0,
    idempotency_key: Optional[str] = None,
    template: Optional[str] = None,
    variables: Optional[dict] = None,
    operation_id: Optional[int] = None,
    commit: bool = True,
) -> dict:
    """Stores a message in the outbox. Idempotent by `idempotency_key`
    (constitution, principle 4): a retry with the same key neither duplicates
    nor reorders -- the key is normally <id of the entry that caused it>:<sort_order>.

    Returns {"id": int|None, "already_queued": bool}.
    """
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO outbox
                (tenant_id, vendedor_id, destination, type, body, template, variables, sort_order, idempotency_key, operation_id)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (tenant_id, idempotency_key) WHERE idempotency_key IS NOT NULL DO NOTHING
            RETURNING id
            """,
            (
                tenant_id, salesperson_id, destination, message_type, Jsonb(body), template,
                Jsonb(variables) if variables else None, sort_order, idempotency_key, operation_id,
            ),
        )
        row = cur.fetchone()
        if row is None:
            if commit:
                conn.commit()
            return {"id": None, "already_queued": True}
        message_id = row[0]
        # Instant notification, with the same polling backup as inbound.py
        # (NOTIFY is lost if nobody is listening at that instant -- official
        # PostgreSQL docs).
        cur.execute("SELECT pg_notify(%s, %s)", (NOTIFY_CHANNEL, str(salesperson_id)))   # delivered when the transaction commits
    if commit:   # `commit=False`: the caller writes this together with something else in ONE transaction (the clock: the notice is marked sent in the same commit)
        conn.commit()
    return {"id": message_id, "already_queued": False}


def destinations_with_pending(conn) -> list[tuple[int, int]]:
    """(tenant_id, salesperson_id) with at least one message ready to send
    (pending and with no active backoff). This is discovery only, it claims
    nothing -- the real, atomic claim happens in `claim_outbound_batch`."""
    with conn.cursor() as cur:
        cur.execute("""
            SELECT DISTINCT tenant_id, vendedor_id FROM outbox
            WHERE status = 'pending' AND (available_at IS NULL OR available_at <= now())
        """)
        return cur.fetchall()


def claim_outbound_batch(conn, tenant_id: int, salesperson_id: int) -> list[dict]:
    """Atomically takes every ready message for that destination, in order.
    Two processes cannot claim the same one (`FOR UPDATE SKIP LOCKED`, same
    pattern as `inbound.py::claim_batch`): if one already locked these rows,
    the other skips them instead of sending them out of order."""
    with conn.cursor() as cur:
        cur.execute("""
            UPDATE outbox
            SET status = 'sending', claimed_at = now()
            WHERE id IN (
                SELECT id FROM outbox
                WHERE tenant_id = %s AND vendedor_id = %s AND status = 'pending'
                    AND (available_at IS NULL OR available_at <= now())
                ORDER BY sort_order, created_at
                FOR UPDATE SKIP LOCKED
            )
            RETURNING id, destination, type, body, template, variables, sort_order, idempotency_key, attempts
        """, (tenant_id, salesperson_id))
        columns = [d[0] for d in cur.description]
        rows = [dict(zip(columns, row)) for row in cur.fetchall()]
    conn.commit()
    return sorted(rows, key=lambda r: (r["sort_order"], r["id"]))


def mark_sent(conn, message_id: int, provider_sid: str) -> None:
    with conn.cursor() as cur:
        cur.execute("""
            UPDATE outbox
            SET status = 'sent', sent_at = now(), provider_sid = %s
            WHERE id = %s
        """, (provider_sid, message_id))
    conn.commit()


def mark_send_failed(
    conn, message_id: int, error: str,
    max_attempts: int = MAX_ATTEMPTS, backoff_cap_seconds: int = BACKOFF_CAP_SECONDS, tenant_id: int | None = None,
) -> None:
    """Dead-letter queue, with backoff (document 16: "retries with a growing
    delay, up to three times"). Before the cap: goes back to 'pending' with
    `available_at` in the future (2s, 4s...). At the cap: 'failed' for good
    (doesn't disappear; manual review, same as inbound.py)."""
    with conn.cursor() as cur:
        cur.execute("""
            UPDATE outbox
            SET attempts = attempts + 1,
                error = %s,
                status = CASE WHEN attempts + 1 >= %s THEN 'failed' ELSE 'pending' END,
                available_at = CASE WHEN attempts + 1 >= %s THEN available_at
                    ELSE now() + (LEAST(%s, power(2, attempts + 1)) || ' seconds')::interval END
            WHERE id = %s
            RETURNING status
        """, (error, max_attempts, max_attempts, backoff_cap_seconds, message_id))
        row = cur.fetchone()
    conn.commit()
    if row is not None and row[0] == "failed":   # given up for good: somebody has to know, the person got no answer (document 43)
        alerts.notify("outbound_failed", conn, tenant_id, scope=(error or "")[:80])


DELIVERY_RANK = {"queued": 1, "accepted": 1, "sending": 1, "sent": 2, "delivered": 3, "read": 4, "undelivered": 5, "failed": 5}   # Twilio's reports can arrive out of order: a later report never replaces a more advanced one


def record_delivery(conn, provider_sid: str, status: str, error_code: int | None = None) -> int | None:
    """Writes what Twilio reported about a message it accepted, and returns the franchise when this report says it did NOT arrive (`undelivered`, `failed`) for the first time, else None. The key is Twilio's
    message id, which only the outbox knows; an unknown id (a message sent by something else) is ignored."""
    rank = DELIVERY_RANK.get(status)
    if rank is None:
        return None
    with conn.cursor() as cur:
        cur.execute("SELECT id, tenant_id, delivery_status FROM outbox WHERE provider_sid = %s FOR UPDATE", (provider_sid,))   # Twilio's message id is global and unique and is the key of its report: the franchise is read from the row, and the UPDATE below names it
        row = cur.fetchone()
        if row is None or (row[2] is not None and DELIVERY_RANK.get(row[2], 0) >= rank):   # unknown message, or an older report arriving after a more advanced one
            conn.commit()
            return None
        cur.execute("UPDATE outbox SET delivery_status = %s, delivery_error = %s, delivery_at = now() WHERE id = %s AND tenant_id = %s", (status, error_code, row[0], row[1]))
    conn.commit()
    return row[1] if rank == 5 else None


def _return_to_pending(conn, ids: list[int]) -> None:
    """Messages in a batch that came AFTER one that failed (document 16:
    order within a conversation) go back to 'pending' right away -- they
    don't get sent out of order, but they also don't stay stuck in 'sending'
    forever. They get claimed again together with the failed one on the next
    round (or alone, if that one already reached 'failed' and stopped
    blocking)."""
    if not ids:
        return
    with conn.cursor() as cur:
        cur.execute("UPDATE outbox SET status = 'pending' WHERE id = ANY(%s)", (ids,))
    conn.commit()


PICTURE_GAP_SECONDS = 2.0   # only for a provider that cannot say when a picture has left (Twilio's `wait_until_sent` does): seen on a real phone (2026-10-31), the texts of an answer arrived before its photos,
                            # and measured: a picture takes 1 to 2 s to leave while a text goes at once.


def process_outbound_batch(tenant_id: int, salesperson_id: int, batch: list[dict],
                            provider: SendProvider, conn) -> None:
    """Sends every message in the batch IN ORDER. If one fails, the rest of
    that same conversation are not sent -- the failed one is marked and the
    rest go back to 'pending' (document 16: order within a conversation,
    "confirmed" is never sent before the summary if the summary didn't
    arrive)."""
    with_pictures = any(m.get("type") == "attachment" for m in batch)   # in such a batch order matters more and everything is slower: every message waits for the one before it to leave
    for index, message in enumerate(batch):
        try:
            sid = provider.send(message)
        except Exception as e:
            mark_send_failed(conn, message["id"], str(e), tenant_id=tenant_id)
            _return_to_pending(conn, [m["id"] for m in batch[index + 1:]])
            return
        else:
            mark_sent(conn, message["id"], sid)
            if with_pictures and index + 1 < len(batch):   # the next message waits until this one has left (Twilio's own status), or a fixed time
                waiter = getattr(provider, "wait_until_sent", None)
                if waiter is not None:
                    waiter(sid)
                else:
                    time.sleep(PICTURE_GAP_SECONDS)


def _seconds_until_next_available(conn, cap_seconds: int) -> float:
    """Same purpose as `inbound.py::_seconds_until_next_expiry`: how long
    until the next ready message, capped at `cap_seconds`. A message with
    `available_at` NULL (ready now) counts as 0 -- treated as if its time
    were right now."""
    with conn.cursor() as cur:
        cur.execute(
            "SELECT LEAST(%s, GREATEST(0, EXTRACT(EPOCH FROM (MIN(COALESCE(available_at, now())) - now())))) "
            "FROM outbox WHERE status = 'pending'",
            (cap_seconds,),
        )
        (wait,) = cur.fetchone()
    return float(wait) if wait is not None else float(cap_seconds)


def listen_and_send(
    dsn: str,
    provider: SendProvider,
    poll_fallback_seconds: int = POLL_FALLBACK_SECONDS,
    once: bool = False,
    ready_signal: Optional[threading.Event] = None,
    stop: Optional[threading.Event] = None,
) -> None:
    """The background process that sends whatever is in `outbox`. Same
    pattern, word for word, as `inbound.py::listen_and_claim`: dedicated
    connections (not from the shared pool), polling backup because NOTIFY can
    be lost, growing-backoff reconnection up to 15s, and `stop`/`ready_signal`
    so tests can stop it cleanly."""
    reconnect_delay = 1.0
    RECONNECT_CAP_SECONDS = 15.0

    while True:
        if stop is not None and stop.is_set():
            return
        try:
            with psycopg.connect(dsn, autocommit=True) as listen_conn, \
                 psycopg.connect(dsn, autocommit=True) as work_conn:
                listen_conn.execute(f"LISTEN {NOTIFY_CHANNEL}")
                if ready_signal is not None:
                    ready_signal.set()
                reconnect_delay = 1.0

                while True:
                    wait = _seconds_until_next_available(work_conn, poll_fallback_seconds)
                    if stop is not None:
                        wait = min(wait, 0.5)

                    next(listen_conn.notifies(timeout=wait), None)

                    if stop is not None and stop.is_set():
                        return

                    for tenant_id, salesperson_id in destinations_with_pending(work_conn):
                        batch = claim_outbound_batch(work_conn, tenant_id, salesperson_id)
                        if batch:
                            process_outbound_batch(tenant_id, salesperson_id, batch, provider, work_conn)

                    if once:
                        return
        except psycopg.OperationalError:
            if once:
                raise
            time.sleep(reconnect_delay)
            reconnect_delay = min(reconnect_delay * 2, RECONNECT_CAP_SECONDS)


def text_for_channel(message_type: str, body: dict) -> str:
    """A buttons or list message as plain text, for a channel where interactive messages aren't verified.

    DEVIATION, declared (reversible): on Twilio, buttons and lists need its Content API (a template per
    message shape, sent by `ContentSid`), and the fields that carry a tapped row back to the webhook aren't in the
    documentation read on 2026-09-29. Until that is tried on a real Twilio number, questions go out as text and
    the person types the number or the name, which the option matcher already understands ("2", "el de Cancún").
    A body that already numbers its options (`ask_for_data` does, for buttons) isn't numbered twice."""
    text = body.get("body", "")
    if message_type == "buttons":
        if re.search(r"^\s*1\.", text, re.MULTILINE):
            return text
        options = "  ".join(f"{i}) {b['label']}" for i, b in enumerate(body.get("buttons", []), start=1))
        return f"{text}\n\nResponde: {options}"
    if message_type == "list":
        rows = "\n".join(
            f"{i}. {r['label']}" + (f" — {r['description']}" if r.get("description") else "")
            for i, r in enumerate(body.get("rows", []), start=1))
        return f"{text}\n\n{rows}\n\nEscribe el número o el nombre."
    raise ValueError(f"not an interactive message: {message_type!r}")


# Twilio refuses a WhatsApp body of more than 1,600 characters (error 21617, «the concatenated message body exceeds the 1600 character limit»), far below Meta's 4,096 that the rest of the bot is
# written for: a package with its alternative flights (about 1,900 characters) was refused and never arrived (2026-10-28). The adapter cuts a longer text into pieces at paragraph breaks.
# With Meta's Cloud API as the channel this stays out of the way (its adapter does not use it).
TWILIO_TEXT_CHARS = 1500


class TwilioSendProvider:
    """Twilio adapter (document 16: isolated in a single node, so migrating
    to Meta Cloud API direct later touches only this file).

    'text' and 'attachment': the pattern proven in production by `app.py::send_whatsapp_message`. 'buttons': REAL quick-reply buttons through Twilio's Content API when
    the worker was given the template sids (`twilio_content`, `TWILIO_CONTENT_SIDS`); otherwise, or if Twilio rejects the template, the same message as numbered text, so
    nothing is lost. 'list': numbered text (the tap of a list row is not documented, `twilio_content`). 'template' (bot-initiated, outside the 24-hour window): the approved templates of document 29, by `TWILIO_TEMPLATE_SIDS`.
    """

    def __init__(self, account_sid: str, auth_token: str, from_number: str, client=None, content_sids: dict | None = None, template_sids: dict | None = None, status_callback: str | None = None):
        if client is None:
            from twilio.rest import Client as TwilioClient
            client = TwilioClient(account_sid, auth_token)
        self._client = client
        self._from = self._normalize(from_number)
        self._content_sids = dict(content_sids or {})
        self._template_sids = dict(template_sids or {})   # the notice templates approved by Meta (document 29): name -> Content sid
        self._extra = {"status_callback": status_callback} if status_callback else {}   # Twilio reports queued/sent/delivered/undelivered/failed to this address, per message (no console setting)

    def wait_until_sent(self, sid: str, timeout: float = 10.0) -> bool:
        """Waits until Twilio has handed the message to WhatsApp (its status leaves queued/accepted/sending), at most `timeout` seconds. MEASURED on 2026-10-31 (the 14 messages of one package answer): the worker sent them
        0.24 s apart, but Twilio handed each picture to WhatsApp 1 to 2 s after creating it and a text at once, so a text sent after a picture overtook it. Never raises: if the status cannot be read, the answer goes on."""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                status = self._client.messages(sid).fetch().status
            except Exception:   # noqa: BLE001  the wait is a help, never a stop
                return False
            if status not in ("queued", "accepted", "sending", "scheduled"):
                return True
            time.sleep(0.4)
        return False

    def _send_buttons(self, body: dict, destination: str) -> str | None:
        """Real buttons, or None when this message can't go that way or Twilio refused it (the caller then sends the text version)."""
        request = twilio_content.message_request("buttons", body, self._content_sids)
        if request is None:
            return None
        from twilio.base.exceptions import TwilioRestException
        content_sid, variables = request
        try:
            return self._client.messages.create(
                content_sid=content_sid, content_variables=json.dumps(variables, ensure_ascii=False), from_=self._from, to=destination, **self._extra).sid
        except TwilioRestException as error:
            if error.status >= 500:  # Twilio's own trouble: the outbox retries it, as for any send
                raise
            log.warning("twilio refused the buttons template %s (%s %s): sending the numbered text instead", content_sid, error.status, error.code)
            return None

    def _send_text(self, text: str, destination: str):
        """The text as one Twilio message, or, if it is longer than Twilio accepts, as consecutive ones cut at paragraph breaks. The result is the LAST message's: the status Twilio reports for it is the row's."""
        from staff_bot_v2 import wording
        result = None
        for piece in wording.split_text(text, TWILIO_TEXT_CHARS):
            result = self._client.messages.create(body=piece, from_=self._from, to=destination, **self._extra)
        return result

    @staticmethod
    def _normalize(number: str) -> str:
        number = number.strip()
        if not number.startswith("whatsapp:"):
            number = "whatsapp:" + number.lstrip("+")
        if not number.startswith("whatsapp:+"):
            number = "whatsapp:+" + number[len("whatsapp:"):]
        return number

    def send(self, message: dict) -> str:
        message_type = message["type"]
        destination = self._normalize(message["destination"])
        body = message["body"] or {}
        # What `respond` writes is the contract's message (`contracts.TextMessage`: {"type", "body"}). The slice 0
        # tests wrote {"text": ...}; found 2026-09-29 that this adapter read only that, so every real message would
        # have gone out EMPTY. Both are read; the contract's key wins.
        text = body.get("body") if "body" in body else body.get("text", "")
        if message_type == "text":
            result = self._send_text(text, destination)
        elif message_type == "attachment":
            result = self._client.messages.create(
                body=str(body.get("caption") or "")[:1024], from_=self._from, to=destination,   # a picture's caption (the options' photos); a document has none
                media_url=[body["url"]], **self._extra,
            )
        elif message_type in ("buttons", "list"):
            if message_type == "buttons":
                real = self._send_buttons(body, destination)
                if real is not None:
                    return real
            result = self._send_text(text_for_channel(message_type, body), destination)
        elif message_type == "template":
            # Bot-initiated, outside the 24-hour window: an approved template with its variables (the buttons' ids carry the notice). A template the worker was not given is a configuration
            # error, never a silent text: the outbox keeps the message and retries it.
            name = message.get("template") or body.get("template")
            if name not in self._template_sids:
                raise RuntimeError(f"the template {name!r} is not in TWILIO_TEMPLATE_SIDS: not sent")
            result = self._client.messages.create(
                content_sid=self._template_sids[name], content_variables=json.dumps(message.get("variables") or {}, ensure_ascii=False), from_=self._from, to=destination, **self._extra)
        else:
            raise NotImplementedError(f"type={message_type!r}: not a message the sender knows")
        return result.sid

