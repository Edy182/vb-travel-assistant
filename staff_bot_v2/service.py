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
    TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN, TWILIO_WHATSAPP_NUMBER
    PUBLIC_BASE_URL              the https address Twilio calls and links are built on
    DOWNLOAD_LINK_SECRET         16+ characters, signs the download links
    BUCKET, ENDPOINT, ACCESS_KEY_ID, SECRET_ACCESS_KEY, REGION   the Railway Bucket (`storage.from_env`)
    ANTHROPIC_API_KEY
    LANGGRAPH_STRICT_MSGPACK=true

NOT started here on purpose: nothing points Twilio's number at the web process. That is the "webhook switch" of
document 18, behind its own gate (parity with the old bot and five days of real use).
"""
from __future__ import annotations

import logging
import os
import signal
import sys
import threading

import psycopg

from staff_bot_v2 import inbound, llm, outbound, storage as storage_module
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


class Connection:
    """A long-lived connection that opens itself again when it has dropped (Railway closes idle ones). One per
    process: the worker runs one turn at a time. `__call__` is the `get_conn` the nodes receive."""

    def __init__(self, dsn: str):
        self._dsn, self._conn = dsn, None

    def __call__(self):
        if self._conn is None or self._conn.closed or self._conn.broken:
            self._conn = psycopg.connect(self._dsn)
        return self._conn


def make_graph(get_conn, adapter: llm.ProviderAdapter, router_adapter: llm.ProviderAdapter, store, checkpointer,
               base_url: str, register_adapter: llm.ProviderAdapter | None = None):
    from staff_bot_v2.turn import make_turn_graph
    return make_turn_graph(get_conn, adapter, store, base_url=base_url, router_adapter=router_adapter,
                           register_adapter=register_adapter).compile(checkpointer=checkpointer)


def make_web_app():
    """The gunicorn factory: `gunicorn "staff_bot_v2.service:make_web_app()"`."""
    from staff_bot_v2.webhook import create_app
    env = require_env("TWILIO_AUTH_TOKEN", "PUBLIC_BASE_URL")
    dsn = database_url()
    return create_app(get_conn=lambda: psycopg.connect(dsn), storage=storage_module.from_env(),
                      auth_token=env["TWILIO_AUTH_TOKEN"], public_base_url=env["PUBLIC_BASE_URL"],
                      close_connections=True, debug_token=os.environ.get("DEBUG_TOKEN", ""))


def run_worker(stop: threading.Event | None = None) -> None:
    from langgraph.checkpoint.postgres import PostgresSaver
    require_strict_msgpack()
    env = require_env("TWILIO_ACCOUNT_SID", "TWILIO_AUTH_TOKEN", "TWILIO_WHATSAPP_NUMBER", "PUBLIC_BASE_URL",
                      "ANTHROPIC_API_KEY")
    dsn = database_url()
    stop = stop or threading.Event()
    store = storage_module.from_env()
    get_conn = Connection(dsn)
    adapter = llm.AnthropicAdapter(env["ANTHROPIC_API_KEY"])
    router_adapter = llm.AnthropicAdapter(env["ANTHROPIC_API_KEY"], model=ROUTER_MODEL)
    register_adapter = llm.AnthropicAdapter(env["ANTHROPIC_API_KEY"], model=READ_MATERIAL_MODEL)
    fetch = TwilioMediaFetcher(env["TWILIO_ACCOUNT_SID"], env["TWILIO_AUTH_TOKEN"])
    provider = outbound.TwilioSendProvider(env["TWILIO_ACCOUNT_SID"], env["TWILIO_AUTH_TOKEN"],
                                           env["TWILIO_WHATSAPP_NUMBER"])

    def send_forever():
        try:
            outbound.listen_and_send(dsn, provider, stop=stop)
        except BaseException:
            log.exception("the sender died; exiting so the platform restarts the service")
            os._exit(1)

    with PostgresSaver.from_conn_string(dsn) as checkpointer:
        checkpointer.setup()
        graph = make_graph(get_conn, adapter, router_adapter, store, checkpointer, env["PUBLIC_BASE_URL"], register_adapter)
        threading.Thread(target=send_forever, name="sender", daemon=True).start()
        log.info("worker started")
        inbound.listen_and_claim(dsn, make_process_batch(get_conn, graph, fetch=fetch), stop=stop)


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
    copy = commands.add_parser("copy-franchises", help="copy franchises and salespeople from the OLD database (read only) "
                                                       "into this freshly initialized one")
    copy.add_argument("--from-env", required=True,
                      help="NAME of the environment variable holding the old database's URL (a URL on the command line "
                           "would end up in the shell history)")
    copy.add_argument("--owner-whatsapp", action="append", default=[],
                      help="a salesperson to mark as owner of their franchise (repeat for each one)")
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
