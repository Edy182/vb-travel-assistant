# -*- coding: utf-8 -*-
"""What the front-door agent answers when it is asked what it can do (2026-10-22, Edgar), with the real model and the real prompt (`agent.run`, Haiku 5.5, one agent call per message).

    python evals/staff_v2/agent_capabilities.py --runs 1 --cap 0.2

Checks are deterministic, never a model judging a model: the answer is the agent's own (not a hand-off), it names EVERY way of giving material of `wording.WAYS_IN`, it names what the bot does (at least `MIN_CAPABILITIES` of the eight lines), it writes no Markdown the way WhatsApp
would show it, and in the CONTROL cases (advice for a client, a question about the data, a greeting) it does NOT recite the list. Spend: the guard of `spend_guard`; above $0.20 it needs `--approved`.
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
from staff_bot_v2 import agent, download_links, llm, wording  # noqa: E402
from staff_bot_v2.dev import prepare_test_database  # noqa: E402

TODAY = date(2026, 9, 29)
MIN_CAPABILITIES = 6
# one marker per way of `wording.WAYS_IN`, as a lower-case fragment of its own line
WAY_MARKERS = ("captura", "pdf", "enlace", "texto", "voz", "chat")

DESCRIBE = [   # (name, message): every wording of «what can you do» Edgar named, plus the ones a person says
    ("sabes_hacer", "qué sabes hacer"),
    ("puedo_hacer", "qué puedo hacer contigo"),
    ("como_ayudas", "cómo me puedes ayudar"),
    ("para_que_sirves", "para qué sirves"),
    ("como_funciona", "explícame cómo funciona esto, soy nueva"),
    ("que_mas_haces", "oye y qué más haces"),
    ("audios", "entiendes audios?"),
    ("como_te_las_paso", "me ayudas con las cotizaciones? cómo te las paso?"),
]
CONTROLS = [   # the list must NOT be recited
    ("consejo", "cómo le contesto a un cliente que dice que otra agencia le sale más barata"),
    ("dato", "cuánto debe Marisol Ruiz"),
    ("saludo", "hola buenas"),
]


def says_ways(text: str) -> list[str]:
    low = text.lower()
    return [m for m in WAY_MARKERS if m not in low]


def capability_lines(text: str) -> int:
    low = text.lower()
    keys = ("cotizaciones", "convertir", "cancelar", "abonos", "consultar", "documentos", "recordatorios", "proveedores")
    return sum(k in low for k in keys)


def judge(kind: str, outcome) -> tuple[str, str]:
    text = " / ".join(m.get("body", "") for m in outcome.messages)
    if kind == "describe":
        if not outcome.handled:
            return "WRONG", f"handled={outcome.handled} handed_off={outcome.handed_off} error={outcome.error}"
        missing = says_ways(text)
        if missing:
            return "WRONG", f"ways missing {missing}: {text[:240]}"
        if capability_lines(text) < MIN_CAPABILITIES:
            return "WRONG", f"only {capability_lines(text)} capabilities: {text[:240]}"
        if "**" in text or "#" in text or "folio" in text.lower():
            return "WRONG", f"markdown or banned word: {text[:240]}"
        return "ok", ""
    recited = not says_ways(text) and capability_lines(text) >= MIN_CAPABILITIES
    return ("WRONG", f"recited the list: {text[:240]}") if recited else ("ok", "")


def main():
    load_dotenv(os.path.join(ROOT, ".env"))
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", type=int, default=1)
    ap.add_argument("--only")
    ap.add_argument("--show", action="store_true", help="print what the agent said in every case")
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
    spend_guard.check(args.cap, args.approved, "agent_capabilities")
    meter = {"spent": 0.0, "cap": args.cap, "calls": 0}
    atexit.register(lambda: spend_guard.record(meter["spent"]))
    adapter = MeteredAgent(llm.AnthropicAdapter(key, model="claude-haiku-5-5"), meter)
    cases = [(n, m, "describe") for n, m in DESCRIBE] + [(n, m, "control") for n, m in CONTROLS]
    cases = [c for c in cases if not args.only or any(part in c[0] for part in args.only.split(","))]
    tally = Counter()
    for name, text, kind in cases:
        for run in range(args.runs):
            with tempfile.TemporaryDirectory() as tmp:
                scene = CR.build(conn, tmp, meter, key)
                outcome = agent.run(conn, adapter, scene.person_state(), text=text, today=TODAY, turn_key=f"CAP{run}")
            verdict, why = judge(kind, outcome)
            tally[kind, verdict] += 1
            print(f"[{kind:8}] {name:16} run {run + 1}: {verdict:5} {why}", flush=True)
            if args.show:
                print("      " + " / ".join(m.get("body", "") for m in outcome.messages).replace(chr(10), " | "), flush=True)
    print(f"describe ok {tally['describe', 'ok']}/{tally['describe', 'ok'] + tally['describe', 'WRONG']}; controls ok {tally['control', 'ok']}/{tally['control', 'ok'] + tally['control', 'WRONG']}")
    print(f"spent ${meter['spent']:.3f} in {meter['calls']} calls")


if __name__ == "__main__":
    main()
