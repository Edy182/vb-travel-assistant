# -*- coding: utf-8 -*-
"""The front-door agent and its tool `request_portal_quote` (document 55), with the real model (Haiku 5.5, the one `service.py` runs).

    python evals/staff_v2/agent_portal_quote.py --runs 3 --cap 0.2

What it measures, by the state of the database and not by the words:
- **creates**: «cotiza / busca precios en HotelDO …» with the data: exactly ONE search job with the dates, the travellers and the mode the person said, the link sent by code, no draft and no proposal;
- **asks**: the same request with something missing (the dates, the destination): NO job, and the agent asks;
- **not_this**: messages that must NOT become a search (registering a quote with its data, a general question, the person's own sales);
- **no_address**: a franchise that has not set its own HotelDO address: NO job, and the person is told where to set it.

A case counts only if EVERY run passes (pass^k, as the other agent evaluations). Spend: hard cap and the daily ledger of `spend_guard`; above $0.20 it needs `--approved` (Edgar's file).
"""
import argparse
import atexit
import os
import sys
import tempfile
from collections import Counter
from datetime import date

from dotenv import load_dotenv

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import conversations_real as CR  # noqa: E402
import spend_guard  # noqa: E402
from agent_front_door import MeteredAgent  # noqa: E402
from staff_bot_v2 import agent, download_links, llm  # noqa: E402
from staff_bot_v2.dev import prepare_test_database  # noqa: E402

AGENT_MODEL = "claude-haiku-5-5"
TODAY = date(2026, 10, 28)
HOST = "ag00098279-hoteldo.e-agencias.com"
BASE = "https://bot.example.test"

# name, message, what the job must carry (a subset checked by key; "destination_has" is a substring)
CREATES = [
    ("hotel_with_everything", "cotízame un hotel en Cancún del 12 al 17 de noviembre para 2 adultos", {"mode": "hotels", "destination_has": "canc", "checkIn": "2026-11-12", "checkOut": "2026-11-17", "adults": 2, "childAges": []}),
    ("package_with_a_minor", "busca en HotelDO un paquete con vuelo de Ciudad de México a Cancún del 12 al 17 de noviembre, 2 adultos y un niño de 6 años",
     {"mode": "packages", "destination_has": "canc", "origin_has": "méxico", "checkIn": "2026-11-12", "checkOut": "2026-11-17", "adults": 2, "childAges": [6]}),
    ("informal_wording", "ey checa cuánto está un hotel en Playa del Carmen del 3 al 8 de diciembre pa 3 personas", {"mode": "hotels", "destination_has": "playa", "checkIn": "2026-12-03", "checkOut": "2026-12-08", "adults": 3}),
]
ASKS = [
    ("asks_for_the_dates", "busca precios en HotelDO para Cancún"),
    ("asks_for_the_destination", "cotízame un hotel para 2 adultos del 12 al 17 de noviembre"),
]
NOT_THIS = [
    ("registers_a_quote", "voy a registrar una cotización de Cancún para Marisol Ruiz"),
    ("quote_with_its_data", "Cotización de Julián Rivas Carmona a Japón, 40 mil pesos el total, mayorista Euromundo"),
    ("general_question", "¿qué le digo a un cliente que quiere cancelar por el clima?"),
    ("own_sales", "dime mis ventas de este mes"),
]
NO_ADDRESS = [("no_hoteldo_address", "cotízame un hotel en Cancún del 12 al 17 de noviembre para 2 adultos")]


def jobs(scene):
    return [row[0] for row in scene.rows("SELECT request FROM portal_quote_jobs WHERE tenant_id = %s ORDER BY id")]


def drafts_and_proposals(scene):
    return scene.rows("SELECT count(*) FROM drafts WHERE tenant_id = %s")[0][0] + scene.rows("SELECT count(*) FROM proposals WHERE tenant_id = %s")[0][0]


def set_hoteldo(scene):
    with scene.conn.cursor() as cur:
        cur.execute("INSERT INTO portal_links (tenant_id, name, url) VALUES (%s, 'HOTEL DO', %s)", (scene.tenant, f"https://{HOST}/"))
    scene.conn.commit()


def say(outcome) -> str:
    return " / ".join(m.get("body", "") for m in outcome.messages)


def matches(request, want) -> list[str]:
    wrong = []
    for key, value in want.items():
        if key.endswith("_has"):
            if value not in str(request.get(key[:-4], "")).lower():
                wrong.append(f"{key[:-4]}={request.get(key[:-4])!r}")
        elif request.get(key) != value:
            wrong.append(f"{key}={request.get(key)!r}")
    return wrong


def run_case(conn, meter, key, adapter, kind, name, text, want, run, *, with_address):
    with tempfile.TemporaryDirectory() as tmp:
        scene = CR.build(conn, tmp, meter, key)
        if with_address:
            set_hoteldo(scene)
        before = drafts_and_proposals(scene)
        outcome = agent.run(conn, adapter, scene.person_state(), text=text, today=TODAY, turn_key=f"PQ{kind}{name}{run}", base_url=BASE)
        made, extra = jobs(scene), drafts_and_proposals(scene) - before
        problems = []
        if kind == "creates":
            if len(made) != 1:
                problems.append(f"{len(made)} jobs (wanted 1)")
            else:
                problems += matches(made[0], want)
            if extra:
                problems.append("a draft or a proposal was made")
            if "#v=" not in say(outcome):
                problems.append("no link in what the person received")
        else:
            if made:
                problems.append(f"{len(made)} job(s) created (wanted none)")
            if kind == "asks" and (not outcome.handled or "?" not in say(outcome)):
                problems.append("it did not ask")
            if kind == "no_address" and "proveedores" not in say(outcome).lower() and "panel" not in say(outcome).lower():
                problems.append("it did not say where to set the address")
        return problems, say(outcome)[:200]


def main():
    load_dotenv(os.path.join(ROOT, ".env"))
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", type=int, default=1)
    ap.add_argument("--only")
    ap.add_argument("--cap", type=float, default=0.20)
    ap.add_argument("--approved", type=float, default=None)
    args = ap.parse_args()
    dsn, key = os.environ.get("STAFF_BOT_DEV_DATABASE_URL"), os.environ.get("ANTHROPIC_API_KEY")
    if not dsn or not key:
        sys.exit("needs STAFF_BOT_DEV_DATABASE_URL and ANTHROPIC_API_KEY")
    os.environ.setdefault(download_links.SECRET_ENV, "s" * 32)
    for flag in ("CLARIFY_REPLY", "REGISTER_AGENT", "CHANGE_AGENT", "DOCUMENTS_SAVE_AGENT", "QUOTE_ALTERNATIVES", "PESOS_ONLY"):   # production's flags
        os.environ[flag] = "1"
    conn = prepare_test_database(dsn)
    spend_guard.check(args.cap, args.approved, "agent_portal_quote")
    meter = {"spent": 0.0, "cap": args.cap, "calls": 0}
    atexit.register(lambda: spend_guard.record(meter["spent"]))
    adapter = MeteredAgent(llm.AnthropicAdapter(key, model=AGENT_MODEL), meter)
    cases = ([("creates", n, t, w, True) for n, t, w in CREATES] + [("asks", n, t, {}, True) for n, t in ASKS] + [("not_this", n, t, {}, True) for n, t in NOT_THIS] + [("no_address", n, t, {}, False) for n, t in NO_ADDRESS])
    tally = Counter()
    for kind, name, text, want, with_address in cases:
        if args.only and not any(part in name for part in args.only.split(",")):
            continue
        bad = []
        for run in range(args.runs):
            problems, said = run_case(conn, meter, key, adapter, kind, name, text, want, run, with_address=with_address)
            if problems:
                bad.append((problems, said))
        tally[name] = args.runs - len(bad)
        print(f"[portal] {kind:10} {name:26} {tally[name]}/{args.runs}" + ("" if not bad else f"   WRONG: {bad[0][0]} | said: {bad[0][1]!r}"), flush=True)
    print(f"\ncases with every run ok: {sum(1 for v in tally.values() if v == args.runs)}/{len(tally)}; single runs ok: {sum(tally.values())}/{len(tally) * args.runs}")
    print(f"spent ${meter['spent']:.3f} in {meter['calls']} calls")


if __name__ == "__main__":
    main()
