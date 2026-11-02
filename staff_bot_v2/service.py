# -*- coding: utf-8 -*-
"""The staff bot as a service: what runs on Railway (document 21, "Before the first staff_bot_v2 service exists").

Two processes of the same code, started with different commands:

    web     gunicorn "staff_bot_v2.service:make_web_app()" --bind 0.0.0.0:$PORT --workers 2 --threads 4
            The webhook Twilio calls, the download links, /health (`webhook.py`). It only stores.
    worker  python -m staff_bot_v2.service worker
            Claims bursts from the inbox and runs the graph (`runner.py`), and sends what the graph queued
            (`outbound.listen_and_send`). One process, two threads; if either dies the process exits so Railway restarts it.

This file is the COMPOSITION ROOT: the only place that reads the environment and wires things together, so the rest of
the code takes what it needs as arguments and stays testable. It refuses to start half configured (no defaults for
secrets) and checks `LANGGRAPH_STRICT_MSGPACK`, which must be set in the environment BEFORE the process starts:
langgraph reads it once at import, so setting it from Python is too late (document 26).

Environment (names of the old bot are kept where the thing is the same):
    DATABASE_URL                 Postgres (also `DATABASE_PUBLIC_URL` locally)
    TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN, TWILIO_WHATSAPP_NUMBER   (Twilio: not needed once the worker has Meta's credentials)
    META_ACCESS_TOKEN, META_PHONE_NUMBER_ID, META_APPROVED_TEMPLATES   the worker sends and fetches files through Meta's Cloud API when the first two are set (a JSON list of the approved templates)
    META_APP_SECRET, META_WEBHOOK_VERIFY_TOKEN, META_PHONE_NUMBER_ID   the web service opens `/webhook/meta` when all three are set
    PUBLIC_BASE_URL              the https address Twilio calls and links are built on
    DOWNLOAD_LINK_SECRET         16+ characters, signs the download links
    BUCKET, ENDPOINT, ACCESS_KEY_ID, SECRET_ACCESS_KEY, REGION   the Railway Bucket (`storage.from_env`)
    ANTHROPIC_API_KEY
    LANGGRAPH_STRICT_MSGPACK=true

NOT started here on purpose: nothing points Twilio's number at the web process. That is the "webhook switch" of
document 18, behind its own gate (parity with the old bot and five days of real use).
"""
from __future__ import annotations

import json
import logging
import os
import signal
import sys
import threading
import time

import psycopg

from staff_bot_v2 import inbound, llm, meta_whatsapp, observability, outbound, rates, spend, storage as storage_module, twilio_content
from staff_bot_v2.nodes.classify_request import ROUTER_MODEL
from staff_bot_v2.nodes.read_material import READ_MATERIAL_MODEL
from staff_bot_v2.runner import make_process_batch
from staff_bot_v2.twilio_media import TwilioMediaFetcher

log = logging.getLogger("staff_bot_v2.service")


def require_env(*names: str) -> dict[str, str]:
    missing = [n for n in names if not os.environ.get(n)]
    if missing:
        raise RuntimeError("missing environment variables: " + ", ".join(missing))
    return {n: os.environ[n] for n in names}


AGENT_MODEL = "claude-haiku-5-5"   # the front-door agent (document 50); `AGENT_MODEL` in the environment moves it
SMALL_MODEL = "claude-haiku-4-5-20251001"   # the default model of `llm.AnthropicAdapter`: what the small readers (reminders, payments, changes, suppliers...) run on


def model_from_env(name: str, default: str, environ=None) -> str:
    """The model of a node that a variable can move (2026-10-15, the cost sweep): unset or empty is the default (Sonnet), so removing the variable is the way back, with no deploy of code. A model the price table does not know stops the start:
    its first call would fail at the cost line, on the first message of a real person."""
    environ = os.environ if environ is None else environ
    model = (environ.get(name) or "").strip() or default
    if ("anthropic", model) not in llm.USD_PRICE_PER_MILLION:
        raise RuntimeError(f"{name}={model!r} is not a model with a known price (llm.USD_PRICE_PER_MILLION)")
    return model


def database_url() -> str:
    url = os.environ.get("DATABASE_URL") or os.environ.get("DATABASE_PUBLIC_URL")
    if not url:
        raise RuntimeError("DATABASE_URL or DATABASE_PUBLIC_URL is required")
    return url


def require_strict_msgpack() -> None:
    if os.environ.get("LANGGRAPH_STRICT_MSGPACK", "").strip().lower() != "true":
        raise RuntimeError(
            "LANGGRAPH_STRICT_MSGPACK=true must be set in the service's environment (not in code): it mitigates "
            "CVE-2026-28277 and langgraph reads it once, at import (document 26)")


PRUNE_EVERY_SECONDS = 24 * 60 * 60
PRUNE_LOCK = 911_003   # one bigint, next to `schema.MIGRATION_LOCK` (911_002); the people's locks use the two-integer form, which is another key space


def prune_checkpoints(conn) -> int:
    """Keeps only the LATEST checkpoint of every thread and returns how many it deleted. The checkpoints of SUBGRAPHS (`checkpoint_ns` not empty: `understand`, `register`,
    `documents` each write theirs, in a namespace of their own per invocation) go too, because they are OLDER than the root's latest: what is compared is the ROOT's newest id, not
    "the latest per namespace", which left one per subgraph per turn and bounded nothing (measured). A subgraph checkpoint NEWER than the root's latest (a run that stopped inside one)
    is kept; ours never stops (a question is a row of ours, not a LangGraph `interrupt`, document 05 section 15). LangGraph writes checkpoints on every step and
    never deletes them ("prune old checkpoints periodically", docs.langchain.com persistence); the next turn only ever reads the latest (we never travel back in time) and
    everything that matters lives in our own tables, so the history has no use.

    `PostgresSaver.prune` DOES NOT WORK: the class lists it but inherits `BaseCheckpointSaver.prune`, which raises `NotImplementedError` (langgraph-checkpoint-postgres 3.1.2,
    found by running it against the real saver). Document 19 (2026-09-26) had it right: a job of our own. So this is SQL over LangGraph's own tables, which is why a test runs it
    against the real saver: if a LangGraph upgrade changes those tables, that test fails before this does anything in production. In ONE transaction: the old checkpoints,
    then the pending writes of checkpoints that no longer exist, then the blobs the surviving checkpoint no longer references (`channel_versions` says which it needs)."""
    with conn.cursor() as cur:
        cur.execute("""
            DELETE FROM checkpoints c
            WHERE c.checkpoint_id < (SELECT max(k.checkpoint_id) FROM checkpoints k WHERE k.thread_id = c.thread_id AND k.checkpoint_ns = '')""")
        deleted = cur.rowcount
        cur.execute("""
            DELETE FROM checkpoint_writes w
            WHERE NOT EXISTS (SELECT 1 FROM checkpoints c
                              WHERE c.thread_id = w.thread_id AND c.checkpoint_ns = w.checkpoint_ns AND c.checkpoint_id = w.checkpoint_id)""")
        cur.execute("""
            DELETE FROM checkpoint_blobs b
            WHERE NOT EXISTS (SELECT 1 FROM checkpoints c
                              WHERE c.thread_id = b.thread_id AND c.checkpoint_ns = b.checkpoint_ns
                                AND c.checkpoint -> 'channel_versions' ->> b.channel = b.version)""")
    conn.commit()
    return deleted


def make_maintenance(store, *, delete_proofs: bool, prune=prune_checkpoints):
    """The daily job `Pruner` runs between turns: the checkpoints, the orphan payment proofs (counted only, unless `PROOF_CLEANUP=delete`) and the expired drafts. A failure of one never stops
    the others or a turn."""
    from staff_bot_v2 import maintenance

    def run(conn) -> int:
        # With several workers each one calls this once a day: ONE at a time (document 25). The other skips it, and the day's work is done by whoever got the lock.
        with conn.cursor() as cur:
            cur.execute("SELECT pg_try_advisory_lock(%s)", (PRUNE_LOCK,))
            if not cur.fetchone()[0]:
                conn.commit()   # do not leave the transaction of the SELECT open
                log.info("the daily maintenance is running in another worker: skipped here")
                return 0
        try:
            return _run_locked(conn)
        finally:
            try:
                conn.rollback()   # a failed statement leaves the transaction aborted and the unlock would fail with it
                with conn.cursor() as cur:
                    cur.execute("SELECT pg_advisory_unlock(%s)", (PRUNE_LOCK,))
                conn.commit()
            except psycopg.Error:
                log.exception("could not release the maintenance lock; it goes with the session")

    def _run_locked(conn) -> int:
        deleted = prune(conn)
        try:
            maintenance.prune_orphan_proofs(conn, store, delete=delete_proofs)
        except Exception:  # noqa: BLE001
            conn.rollback()
            log.exception("the orphan proof cleanup failed; it is retried at the next interval")
        try:
            maintenance.prune_chat_uploads(conn, store)
        except Exception:  # noqa: BLE001
            conn.rollback()
            log.exception("the staged chats cleanup failed; it is retried at the next interval")
        try:
            maintenance.expire_drafts(conn, store)
        except Exception:  # noqa: BLE001
            conn.rollback()
            log.exception("the expired drafts cleanup failed; it is retried at the next interval")
        return deleted
    return run


class Pruner:
    """`maybe()` prunes at most once every `every` seconds (the first call prunes). Called between turns, in the worker's own thread, so it never overlaps a turn."""

    def __init__(self, get_conn, *, every: float = PRUNE_EVERY_SECONDS, clock=time.monotonic, prune=prune_checkpoints):
        self._get_conn, self._every, self._clock, self._prune, self._last = get_conn, every, clock, prune, None

    def maybe(self) -> int | None:
        now = self._clock()
        if self._last is not None and now - self._last < self._every:
            return None
        self._last = now  # set first: a prune that fails is not retried on every message, only at the next interval
        deleted = self._prune(self._get_conn())
        log.info("pruned %s old checkpoints", deleted)
        return deleted


class Connection:
    """A long-lived connection that opens itself again when it has dropped (Railway closes idle ones). One per
    process: the worker runs one turn at a time. `__call__` is the `get_conn` the nodes receive."""

    def __init__(self, dsn: str):
        self._dsn, self._conn = dsn, None

    def __call__(self):
        if self._conn is None or self._conn.closed or self._conn.broken:
            self._conn = psycopg.connect(self._dsn)
        elif self._conn.info.transaction_status == psycopg.pq.TransactionStatus.INERROR:
            self._conn.rollback()  # a failed statement left the transaction aborted: without this every later statement (and a retried node) fails with "current transaction is aborted"
        return self._conn


def make_graph(get_conn, adapter: llm.ProviderAdapter, router_adapter: llm.ProviderAdapter, store, checkpointer,
               base_url: str, register_adapter: llm.ProviderAdapter | None = None, documents_agent_adapter: llm.ProviderAdapter | None = None,
               change_agent_adapter: llm.ProviderAdapter | None = None, query_adapter: llm.ProviderAdapter | None = None, agent_adapter: llm.ProviderAdapter | None = None,
               message_adapter: llm.ProviderAdapter | None = None):
    from staff_bot_v2.turn import make_turn_graph
    return make_turn_graph(get_conn, adapter, store, base_url=base_url, router_adapter=router_adapter,
                           register_adapter=register_adapter, documents_agent_adapter=documents_agent_adapter,
                           change_agent_adapter=change_agent_adapter, query_adapter=query_adapter, agent_adapter=agent_adapter,
                           message_adapter=message_adapter).compile(checkpointer=checkpointer)


def configure_web_logging() -> None:
    """The web process runs under gunicorn, which does not call `main()`: until 2026-10-05 only warnings and errors reached the service log, and every `log.info` of the web code was dropped (found when the upload
    page's trace, a `log.info`, never showed: the line was generated and tested, not printed). Our own code logs at `LOG_LEVEL` (INFO by default); the libraries stay at their default so their INFO lines do not flood it."""
    logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    logging.getLogger("staff_bot_v2").setLevel(os.environ.get("LOG_LEVEL", "INFO"))


def make_web_app():
    """The gunicorn factory: `gunicorn "staff_bot_v2.service:make_web_app()"`."""
    from staff_bot_v2.webhook import create_app
    configure_web_logging()
    env = require_env("PUBLIC_BASE_URL")
    twilio_token = os.environ.get("TWILIO_AUTH_TOKEN", "")   # optional once the number is on Meta; `create_app` refuses to start with neither provider
    meta_hook = meta_whatsapp.webhook_settings()
    log.info("whatsapp doors (web): twilio=%s meta=%s", "on" if twilio_token else "off", "on" if meta_hook else "off")
    dsn = database_url()
    from staff_bot_v2 import alerts
    alerter = alerts.from_env()
    alerts.configure(alerter)                                           # unhandled errors of the panel and the webhook (document 43)
    log.info("failure alerts (web): %s", "on (Slack)" if alerter else "off (ALERT_WEBHOOK_URL is not set)")
    return create_app(get_conn=lambda: psycopg.connect(dsn), storage=storage_module.from_env(),
                      auth_token=twilio_token, public_base_url=env["PUBLIC_BASE_URL"], meta_whatsapp=meta_hook,
                      close_connections=True, debug_token=os.environ.get("DEBUG_TOKEN", ""), panel_secret=os.environ.get("PANEL_SESSION_SECRET", ""), rates_fetch=rates.fetch_from_api,
                      meta_probe={"verify_token": os.environ.get("META_PROBE_VERIFY_TOKEN", ""), "app_secret": os.environ.get("META_PROBE_APP_SECRET", ""),
                                  "access_token": os.environ.get("META_PROBE_ACCESS_TOKEN", "")})


def run_worker(stop: threading.Event | None = None) -> None:
    from langgraph.checkpoint.postgres import PostgresSaver
    require_strict_msgpack()
    use_meta = meta_whatsapp.configured()
    env = require_env("PUBLIC_BASE_URL", "ANTHROPIC_API_KEY", *(() if use_meta else ("TWILIO_ACCOUNT_SID", "TWILIO_AUTH_TOKEN", "TWILIO_WHATSAPP_NUMBER")))
    dsn = database_url()
    stop = stop or threading.Event()
    store = storage_module.from_env()
    get_conn = Connection(dsn)
    adapter = llm.AnthropicAdapter(env["ANTHROPIC_API_KEY"])
    # `ROUTER_MODEL` moves the router (`classify_request`) and `QUERY_MODEL` the query path (`plan_query` and `compose_answer`); unset, both are Sonnet. The query path used to follow the router's adapter: it is now its own, so moving one does not move the other.
    # `INTERPRET_REMINDER_MODEL` moves ONLY the reminder reader (`interpret_reminder`); unset, it is the small model the other readers use (2026-10-16: Haiku 4.5 read «cambia el recordatorio» as unclear 2 times of 3 right after a reminder was set; Haiku 5.5: 112 of 112).
    reminder_model = model_from_env("INTERPRET_REMINDER_MODEL", SMALL_MODEL)
    spend.use_node_adapter("interpret_reminder", llm.AnthropicAdapter(env["ANTHROPIC_API_KEY"], model=reminder_model) if reminder_model != SMALL_MODEL else None)
    observability.configure()
    log.info("observability (Langfuse): %s", observability.describe())
    router_model, query_model = model_from_env("ROUTER_MODEL", ROUTER_MODEL), model_from_env("QUERY_MODEL", ROUTER_MODEL)
    router_adapter = llm.AnthropicAdapter(env["ANTHROPIC_API_KEY"], model=router_model)
    query_adapter = llm.AnthropicAdapter(env["ANTHROPIC_API_KEY"], model=query_model)
    log.info("small readers=%s, interpret_reminder=%s", SMALL_MODEL, reminder_model)
    log.info("models: router=%s, query=%s, material=%s", router_model, query_model, READ_MATERIAL_MODEL)
    register_adapter = llm.AnthropicAdapter(env["ANTHROPIC_API_KEY"], model=READ_MATERIAL_MODEL)
    documents_agent_adapter = llm.AnthropicAdapter(env["ANTHROPIC_API_KEY"], model=ROUTER_MODEL)   # the documents agent (DOCUMENTS_SAVE_AGENT=1) reads whose a file is: Sonnet, measured 4 of 4 where Haiku missed one (document 09)
    change_agent_adapter = llm.AnthropicAdapter(env["ANTHROPIC_API_KEY"], model=ROUTER_MODEL)   # the change agent (CHANGE_AGENT=1): Sonnet, because Haiku read the wrong field in 4 of 9 plain changes (document 06)
    agent_model = model_from_env("AGENT_MODEL", AGENT_MODEL)   # the front-door agent (document 50, 2026-10-19): Haiku 5.5 in the pilot (29 of 31 runs right, a fiftieth of the cost of the fixed steps); the variable only changes the model
    agent_adapter = llm.AnthropicAdapter(env["ANTHROPIC_API_KEY"], model=agent_model)
    log.info("front-door agent=%s", agent_model)
    if use_meta:
        approved = meta_whatsapp.approved_templates(os.environ.get("META_APPROVED_TEMPLATES"))   # a malformed list stops the start; only the templates Meta approved are ever sent
        fetch = meta_whatsapp.MetaMediaFetcher(os.environ["META_ACCESS_TOKEN"])
        provider = meta_whatsapp.MetaSendProvider(os.environ["META_ACCESS_TOKEN"], os.environ["META_PHONE_NUMBER_ID"], approved=approved)   # Meta reports each message's fate to the web service's `/webhook/meta`
        log.info("whatsapp: Meta Cloud API (number id %s, %s approved templates); buttons are real reply buttons", os.environ["META_PHONE_NUMBER_ID"], len(approved))
    else:
        fetch = TwilioMediaFetcher(env["TWILIO_ACCOUNT_SID"], env["TWILIO_AUTH_TOKEN"])
        content_sids = twilio_content.parse_sids(os.environ.get("TWILIO_CONTENT_SIDS"))  # a malformed one stops the start, not the first message
        template_sids = twilio_content.parse_template_sids(os.environ.get("TWILIO_TEMPLATE_SIDS"))   # only the templates Meta approved: until then nothing bot-initiated is sent
        approved = set(template_sids)
        provider = outbound.TwilioSendProvider(env["TWILIO_ACCOUNT_SID"], env["TWILIO_AUTH_TOKEN"],
                                               env["TWILIO_WHATSAPP_NUMBER"], content_sids=content_sids, template_sids=template_sids,
                                               status_callback=env["PUBLIC_BASE_URL"].rstrip("/") + "/webhook/whatsapp/status")   # Twilio reports each message's fate here (delivered, undelivered, failed)
        log.info("buttons: %s", "real (%s templates)" % len(content_sids) if content_sids else "numbered text (TWILIO_CONTENT_SIDS is not set)")

    def send_forever():
        try:
            outbound.listen_and_send(dsn, provider, stop=stop)
        except BaseException:
            log.exception("the sender died; exiting so the platform restarts the service")
            os._exit(1)

    def clock_forever():
        """The clock (`notify`): every minute, what is due is written to the outbox. A failed tick is logged and tried again at the next one: it never stops the worker."""
        from staff_bot_v2 import notify
        every = float(os.environ.get("NOTIFY_EVERY_SECONDS", "60"))
        conn = Connection(dsn)
        while not stop.wait(every):
            try:
                sent = notify.tick(conn(), templates=set(approved))
                if sent:
                    log.info("notify: %s reminder(s) queued", sent)
            except Exception:
                log.exception("notify: the tick failed; trying again in %ss", every)

    with PostgresSaver.from_conn_string(dsn) as checkpointer:
        checkpointer.setup()
        if os.environ.get("STEEL_API_KEY"):   # the searches that were waiting for a person's session start by themselves when it arrives (portal_server_run)
            from staff_bot_v2 import portal_server_run
            threading.Thread(target=portal_server_run.launch_forever, args=(lambda: psycopg.connect(dsn), env["PUBLIC_BASE_URL"], stop), name="waiting-searches", daemon=True).start()
        graph = make_graph(get_conn, adapter, router_adapter, store, checkpointer, env["PUBLIC_BASE_URL"], register_adapter, documents_agent_adapter, change_agent_adapter, query_adapter, agent_adapter, message_adapter=agent_adapter)   # the message for a client (client_message) is written by the front-door agent's model: Haiku 5.5, small and cheap, and the person edits it before sending
        threading.Thread(target=send_forever, name="sender", daemon=True).start()
        if "recordatorio_v1" in approved:   # the clock runs only when its template is approved and configured: until then the reminders wait, pending, and go (marked late) when it is
            threading.Thread(target=clock_forever, name="clock", daemon=True).start()
            log.info("clock: on (reminders are sent with the template %s)", "recordatorio_v1")
        else:
            log.info("clock: off (the approved templates have no recordatorio_v1: the reminders wait)")
        log.info("worker started")
        from staff_bot_v2 import maintenance
        pruner = Pruner(get_conn, prune=make_maintenance(store, delete_proofs=maintenance.proof_cleanup_enabled(os.environ)))
        log.info("orphan payment proof cleanup: %s", "deleting" if maintenance.proof_cleanup_enabled(os.environ) else "dry run (PROOF_CLEANUP is not 'delete')")
        from staff_bot_v2 import voice
        transcriber = voice.from_env()   # the whole environment: `env` above holds only the variables the worker REQUIRES, and voice is optional
        log.info("voice notes: %s", f"on ({transcriber.model})" if transcriber else "off (GEMINI_API_KEY is not set: a voice note is answered that audios are not understood yet)")
        from staff_bot_v2 import alerts, heartbeat
        beat = heartbeat.from_env()
        alerter = alerts.from_env(on_send_failure=beat.fail if beat else None)
        alerts.configure(alerter)
        log.info("failure alerts: %s", "on (Slack)" if alerter else "off (ALERT_WEBHOOK_URL is not set: a failure is only in the log and the dead-letter queue)")
        if beat:
            threading.Thread(target=heartbeat.run_forever, args=(beat, stop), name="heartbeat", daemon=True).start()
        log.info("heartbeat: %s", "on (an external monitor is pinged every 5 minutes while the loop is alive)" if beat else "off (HEARTBEAT_URL is not set: nobody is told if this process dies or hangs)")
        inbound.listen_and_claim(dsn, make_process_batch(get_conn, graph, fetch=fetch, between_turns=pruner.maybe, transcriber=transcriber), stop=stop)


def main(argv: list[str]) -> int:
    import argparse
    from staff_bot_v2 import provision

    logging.basicConfig(level=os.environ.get("LOG_LEVEL", "INFO"),
                        format="%(asctime)s %(levelname)s %(name)s %(message)s")
    parser = argparse.ArgumentParser(prog="python -m staff_bot_v2.service",
                                     description="The web process is started by gunicorn (see the module docstring).")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("worker", help="claim bursts, run the graph, send the outbox")
    commands.add_parser("init-db", help="build the schema on a completely EMPTY database (refuses any other)")
    commands.add_parser("migrate", help="apply the schema changes to an EXISTING database: only CREATE ... IF NOT EXISTS and ADD COLUMN IF NOT EXISTS, safe to repeat")
    seed = commands.add_parser("seed-franchise", help="insert one franchise and its owner, to test with")
    seed.add_argument("--franchise", required=True)
    seed.add_argument("--salesperson", required=True)
    seed.add_argument("--whatsapp", required=True, help="with country code, e.g. +521551234567")
    seed.add_argument("--sample-operations", action="store_true",
                      help="also add three invented quotes (Julián/Japón, Marisol/Cancún, Fernando/Punta Cana) to try documents")
    create = commands.add_parser("create-franchise", help="a franchise and its owner, who logs in to the panel with --email (the password comes from PANEL_PASSWORD, never from the command line)")
    create.add_argument("--franchise", required=True)
    create.add_argument("--email", required=True, help="the OWNER's panel login (a franchise has no login of its own)")
    create.add_argument("--owner", required=True, help="the owner's full name")
    create.add_argument("--whatsapp", required=True, help="the owner's WhatsApp, with country code")
    create.add_argument("--slug", help="a short unique identifier (default: made from the name)")
    access = commands.add_parser("set-panel-access", help="give a person of the team their own panel login (the password comes from PANEL_PASSWORD)")
    access.add_argument("--whatsapp", required=True)
    access.add_argument("--email", required=True)
    access.add_argument("--platform", action="store_true", help="also make them the platform administrator")
    copy = commands.add_parser("copy-franchises", help="copy franchises and salespeople from the OLD database (read only) "
                                                       "into this freshly initialized one")
    copy.add_argument("--from-env", required=True,
                      help="NAME of the environment variable holding the old database's URL (a URL on the command line "
                           "would end up in the shell history)")
    copy.add_argument("--owner-whatsapp", action="append", default=[],
                      help="a salesperson to mark as owner of their franchise (repeat for each one)")
    commands.add_parser("check-references", help="read-only: list the rows that point at a row of ANOTHER franchise (the composite keys of document 42 cannot be validated while there are any)")
    commands.add_parser("create-content", help="create (or find) the 3 Twilio quick-reply templates that make real WhatsApp buttons, and print the "
                                               "value of TWILIO_CONTENT_SIDS (needs TWILIO_ACCOUNT_SID and TWILIO_AUTH_TOKEN)")
    samples = commands.add_parser("seed-samples", help="add three invented quotes to the franchise of an existing salesperson "
                                                       "(refuses a franchise that already has operations)")
    samples.add_argument("--whatsapp", required=True)
    args = parser.parse_args(argv[1:])

    if args.command == "migrate":
        from staff_bot_v2 import schema
        with psycopg.connect(database_url()) as conn:
            schema.migrate(conn)
            conn.commit()
        print("schema up to date")
        return 0
    if args.command == "check-references":
        from staff_bot_v2 import schema
        with psycopg.connect(database_url()) as conn:
            violations = schema.tenant_reference_violations(conn)
            with conn.cursor() as cur:
                cur.execute("SELECT conname FROM pg_constraint WHERE conname LIKE 'fk_tenant_%' AND NOT convalidated ORDER BY 1")
                pending = [row[0] for row in cur.fetchall()]
        for child, column, count in violations:
            print(f"{child}.{column}: {count} row(s) point at another franchise")
        for name in pending:
            print(f"not validated yet: {name}")
        print("references: every one is consistent" if not violations and not pending else f"{len(violations)} reference(s) with bad rows, {len(pending)} key(s) not validated")
        return 1 if violations else 0
    if args.command == "create-content":
        env = require_env("TWILIO_ACCOUNT_SID", "TWILIO_AUTH_TOKEN")
        print(json.dumps(twilio_content.create_templates(env["TWILIO_ACCOUNT_SID"], env["TWILIO_AUTH_TOKEN"])))
        return 0
    if args.command == "init-db":
        provision.initialize_empty_database(database_url())
        print("schema built")
        return 0
    if args.command == "copy-franchises":
        source = os.environ.get(args.from_env)
        if not source:
            raise RuntimeError(f"the environment variable {args.from_env} is empty or missing")
        if source == database_url():
            raise RuntimeError("the source and the target are the same database")
        with psycopg.connect(database_url()) as conn:
            result = provision.copy_franchises(source, conn, owner_whatsapps=tuple(args.owner_whatsapp))
        print(f"copied {result['tenants']} franchises and {result['salespeople']} salespeople "
              f"({result['without_whatsapp']} without a WhatsApp number, {result['inactive']} inactive)")
        return 0
    if args.command == "seed-samples":
        with psycopg.connect(database_url()) as conn:
            ids = provision.seed_sample_operations_for(conn, args.whatsapp)
        print(f"added {len(ids)} sample quotes")
        return 0
    if args.command in ("create-franchise", "set-panel-access"):
        password = os.environ.get("PANEL_PASSWORD", "")
        if not password:
            print("set PANEL_PASSWORD in the environment first (the password is never taken from the command line)", file=sys.stderr)
            return 2
        try:
            with psycopg.connect(database_url()) as conn:
                if args.command == "create-franchise":
                    tenant_id, owner_id = provision.create_franchise(conn, franchise=args.franchise, email=args.email, password=password, owner=args.owner, whatsapp=args.whatsapp, slug=args.slug)
                    print(f"franchise {tenant_id}, owner {owner_id}")
                else:
                    print(f"person {provision.set_panel_access(conn, whatsapp=args.whatsapp, email=args.email, password=password, platform=args.platform)} can log in")
        except provision.ProvisionError as error:
            print(f"refused: {error}", file=sys.stderr)
            return 1
        return 0
    if args.command == "seed-franchise":
        with psycopg.connect(database_url()) as conn:
            tenant_id, salesperson_id = provision.seed_franchise(
                conn, franchise=args.franchise, salesperson=args.salesperson, whatsapp=args.whatsapp)
            if args.sample_operations:
                provision.seed_sample_operations(conn, tenant_id, salesperson_id)
        print(f"franchise {tenant_id}, owner {salesperson_id}" + (", 3 sample quotes" if args.sample_operations else ""))
        return 0
    stop = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    run_worker(stop)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
