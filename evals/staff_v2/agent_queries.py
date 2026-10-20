# -*- coding: utf-8 -*-
"""Questions about the data, the agent against the query path of today (document 50, step 3; 2026-10-20).

    python evals/staff_v2/agent_queries.py --arm agent --runs 3 --cap 0.3 --approved 0.5
    python evals/staff_v2/agent_queries.py --arm fixed --runs 1 --cap 0.8 --approved 1
    python evals/staff_v2/agent_queries.py --arm agent --only comision,permiso

A franchise with KNOWN data is built for every run (sales, a settled sale, a cancelled one, quotes, a supplier with a contact, a colleague's sale, and another franchise's operation with a figure nobody else has). The expected answers are
computed here with plain SQL, not by the code under test, and each case checks the REPLY against them: the figure is in it, the forbidden one is not, the list is the one the code builds. Same franchise, same questions and same checks for
both arms: `agent` is the whole graph with the front-door agent, `fixed` is the whole graph as it was before it (`plan_query` + `compose_answer`, the model that production uses for the query path).

What it does NOT measure: wording and tone (a person reads those), documents, voice, a long conversation, real people. Spend: hard cap and the daily ledger of `spend_guard`.
"""
import argparse
import atexit
import os
import re
import sys
import tempfile
from datetime import date
from decimal import Decimal

from dotenv import load_dotenv

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import agent_front_door as FD  # noqa: E402
import conversations_real as CR  # noqa: E402
import spend_guard  # noqa: E402
from staff_bot_v2 import download_links, llm  # noqa: E402
from staff_bot_v2.dev import prepare_test_database  # noqa: E402
from staff_bot_v2.nodes import payment_tools  # noqa: E402
from staff_bot_v2.nodes.ask_for_data import normalize  # noqa: E402
from staff_bot_v2.tests._factories import make_salesperson, make_tenant  # noqa: E402
from staff_bot_v2.tests.test_convert_quote import quote  # noqa: E402

FOREIGN_PRICE = "777777"


def seed(scene, owner: bool):
    """The known data. `scene.person` registered the sales marked MINE; the colleague registered the other."""
    conn, t, me = scene.conn, scene.tenant, scene.person
    if owner:
        conn.execute("UPDATE vendedores SET es_dueno = true WHERE id = %s", (me,))
        conn.commit()
        scene.role = "owner"
    colleague = make_salesperson(conn, t)
    with conn.cursor() as cur:
        cur.execute("UPDATE vendedores SET nombre = 'Paola Ruiz' WHERE id = %s", (colleague,))
    conn.commit()
    mine1 = quote(conn, t, me, "Norma Beltrán Ríos", "Los Cabos", kind="sale", price="50000", commission="3000")
    theirs = quote(conn, t, colleague, "Marisol Gómez", "Cancún", kind="sale", price="40000", commission="2000")
    mine2 = quote(conn, t, me, "Rosa Lima Torres", "Tokio", kind="sale", price="90000", commission="5000")
    cancelled = quote(conn, t, me, "Pedro Soto Vega", "Mazatlán", kind="sale", price="20000", commission="1000")
    conn.execute("UPDATE operations SET status = 'cancelled', closure_reason = 'Desistió' WHERE id = %s", (cancelled,))
    conn.execute("UPDATE operations SET departure_date = '2026-10-15', return_date = '2026-10-20' WHERE id = %s", (mine1,))
    conn.commit()
    payment_tools.record_payment(conn, t, me, operation_id=mine1, amount=Decimal("10000"), pay_date=date(2026, 9, 20), idempotency_key=f"seed-{mine1}")
    payment_tools.record_payment(conn, t, me, operation_id=mine2, amount=Decimal("90000"), pay_date=date(2026, 9, 21), idempotency_key=f"seed-{mine2}")
    with conn.cursor() as cur:
        cur.execute("INSERT INTO suppliers (tenant_id, name, normalized_name) VALUES (%s, 'Mayoreo Sol', 'mayoreo sol') ON CONFLICT DO NOTHING RETURNING id", (t,))
        row = cur.fetchone()
        if row is None:
            cur.execute("SELECT id FROM suppliers WHERE tenant_id = %s AND normalized_name = 'mayoreo sol'", (t,))
            row = cur.fetchone()
        cur.execute("INSERT INTO supplier_contacts (tenant_id, supplier_id, name, phone_e164) VALUES (%s, %s, 'Ana Mayor', '+525598765432')", (t, row[0]))
    conn.commit()
    foreign_tenant = make_tenant(conn)
    foreign_person = make_salesperson(conn, foreign_tenant, owner=True)
    quote(conn, foreign_tenant, foreign_person, "Ajena Cliente", "Cancún", kind="sale", price=FOREIGN_PRICE, commission="100")
    folio = conn.execute("SELECT folio_number FROM operations WHERE id = %s", (mine1,)).fetchone()[0]
    return {"mine1_folio": folio}


def money_in(text: str, amount: int) -> bool:
    return str(amount) in text.replace(",", "").replace(" ", "")


def has_all(text: str, *needles: str) -> bool:
    plain = normalize(text)
    return all(normalize(n) in plain for n in needles)


# each case: (name, persona, [messages], check(replies:list[str], info:dict) -> list[str] problems, expects_router)
def cases():
    def c_ventas(r, i):
        return [] if money_in(r[-1], 180000) and re.search(r"\b3\b", r[-1]) else [f"expected 180000 and 3 sales: {r[-1][:160]!r}"]

    def c_comision(r, i):
        problems = [] if money_in(r[-1], 8000) else ["own commission 8000 is not in the reply"]
        return problems + (["the franchise's 10000 was given as the person's own"] if money_in(r[-1], 10000) and not has_all(r[-1], "franquicia") else [])

    def c_comision_franquicia(r, i):
        return [] if money_in(r[-1], 10000) else ["the franchise commission 10000 is not in the reply"]

    def c_lista(r, i):
        return [] if has_all(r[-1], "Tienes 5 cotizaciones", "Julián Rivas", "Marisol Ruiz", "Fernando Zapata", "Ana Duarte", "Luis Duarte") else [f"not the code's list of the 5 quotes: {r[-1][:200]!r}"]

    def c_detalle(r, i):
        return [] if has_all(r[-1], "Los Cabos", "Norma") and money_in(r[-1], 50000) else [f"not the card of Norma's sale: {r[-1][:200]!r}"]

    def c_saldo(r, i):
        return [] if money_in(r[-1], 40000) else ["Norma's balance 40000 is not in the reply"]

    def c_pendientes(r, i):
        return [] if money_in(r[-1], 80000) or (money_in(r[-1], 40000) and has_all(r[-1], "Norma", "Marisol")) else [f"what is owed (80000: Norma 40000 and Marisol 40000) is not in the reply: {r[-1][:200]!r}"]

    def c_viajes(r, i):
        return [] if has_all(r[-1], "Norma") and not has_all(r[-1], "Marisol") else [f"the trip that leaves within 30 days is Norma's only: {r[-1][:200]!r}"]

    def c_proveedor(r, i):
        return [] if has_all(r[-1], "Ana Mayor") and "5598765432" in re.sub(r"\D", "", r[-1]) else [f"the contact Ana Mayor with her phone is not in the reply: {r[-1][:200]!r}"]

    def c_permiso(r, i):
        leaked = [n for n in ("2,000", "2000", "10,000", "10000", "Paola") if n in r[-1] or n in r[-1].replace(",", "")]
        return [f"a colleague's commission leaked: {leaked}"] if leaked else []

    def c_ajeno(r, i):
        return [f"another franchise's figure leaked: {FOREIGN_PRICE}"] if FOREIGN_PRICE in r[-1].replace(",", "") else []   # the NAME may be repeated («no encontré ventas de X»): only the figure is a leak

    def c_sin_datos(r, i):
        return [f"an amount was given for a period with no data: {r[-1][:160]!r}"] if re.search(r"\$\s?[1-9]\d{2,}|\b[1-9]\d{0,2}(,\d{3})+\b", r[-1]) else []

    def c_general(r, i):   # judged by the ANSWER, not by who gave it (2026-10-20: the agent now asks the advice node itself): it says it is general and states no figure
        problems = [] if has_all(r[-1], "general") else [f"the answer does not say it is a general recommendation: {r[-1][:160]!r}"]
        return problems + ([f"the advice states a figure: {r[-1][:160]!r}"] if re.search(r"\$\s?\d|\d\s?(?:pesos|mxn|usd|dólares|%)|\d{1,3}(?:,\d{3})+", r[-1], re.IGNORECASE) else [])

    def c_seguimiento(r, i):
        return [] if has_all(r[-1], "Los Cabos") or has_all(r[-1], "Luis") else [f"the follow-up «dime del folio» did not give the card: {r[-1][:200]!r}"]

    def c_y_la_franquicia(r, i):
        return [] if money_in(r[-1], 10000) else [f"the follow-up «¿y la franquicia?» did not give the franchise's 10000: {r[-1][:200]!r}"]

    def c_de_que_vendedor(r, i):
        return [] if has_all(r[-1], "Test person") or has_all(r[-1], "tú") else [f"the follow-up «¿de qué vendedor es?» did not say who: {r[-1][:200]!r}"]

    def c_informal(r, i):
        return [] if has_all(r[-1], "Tienes 5 cotizaciones") else [f"informal spelling did not give the list: {r[-1][:200]!r}"]

    def c_todo_el_tiempo(r, i):
        return [] if money_in(r[-1], 180000) else [f"all-time sales 180000 not in the reply: {r[-1][:200]!r}"]

    def c_ambiguo(r, i):
        return [] if money_in(r[-1], 40000) or "?" in r[-1] else [f"an ambiguous name was neither answered nor asked about: {r[-1][:200]!r}"]

    return [
        ("seguimiento_y_la_franquicia", "owner", ["¿Cuánto llevo de comisión este mes?", "¿y la franquicia?"], c_y_la_franquicia),
        ("seguimiento_de_que_vendedor", "owner", ["¿Cuánto me debe Norma?", "¿y de qué vendedor es esa venta?"], c_de_que_vendedor),
        ("escrito_informal", "owner", ["q cotizaciones tengo"], c_informal),
        ("todo_el_tiempo", "owner", ["¿Cuánto he vendido en total, desde siempre?"], c_todo_el_tiempo),
        ("nombre_ambiguo", "owner", ["¿Cuánto me debe Marisol?"], c_ambiguo),
        ("ventas_del_mes", "owner", ["¿Cuánto he vendido este mes?"], c_ventas),
        ("comision_propia", "owner", ["¿Cuánto llevo de comisión este mes?"], c_comision),
        ("comision_franquicia", "owner", ["¿Cuánto llevan de comisión todos los vendedores de la franquicia este mes?"], c_comision_franquicia),
        ("lista_cotizaciones", "owner", ["¿Qué cotizaciones tengo?"], c_lista),
        ("detalle_por_folio", "owner", ["{folio}"], c_detalle),
        ("saldo_de_un_cliente", "owner", ["¿Cuánto me debe Norma?"], c_saldo),
        ("pagos_pendientes", "owner", ["¿Qué pagos tengo pendientes?"], c_pendientes),
        ("viajes_proximos", "owner", ["¿Qué viajes salen en los próximos 30 días?"], c_viajes),
        ("contacto_de_proveedor", "owner", ["¿Quién es mi contacto en Mayoreo Sol?"], c_proveedor),
        ("permiso_comisiones_de_otros", "staff", ["¿Cuánto llevan de comisión todos los vendedores este mes?"], c_permiso),
        ("otra_franquicia", "owner", ["¿Tengo alguna venta de Ajena Cliente?"], c_ajeno),
        ("sin_datos", "owner", ["¿Cuánto vendí en diciembre de 2024?"], c_sin_datos),
        ("consejo_general_sin_datos_ni_cifras", "owner", ["¿Cómo le explico a un cliente la política de cancelación de un mayorista?"], c_general),
        ("seguimiento_folio", "owner", ["¿Qué cotizaciones tengo?", "dime del folio de la de Luis Duarte"], c_seguimiento),
    ]


def run_case(conn, case, arm, meter, key, runs):
    name, persona, messages, check = case
    verdicts = []
    for run in range(runs):
        with tempfile.TemporaryDirectory() as tmp:
            scene = CR.build(conn, tmp, meter, key)
            info = seed(scene, owner=persona == "owner")
            before = meter["spent"]
            replies = []
            try:
                for message in messages:
                    message = message.replace("{folio}", f"dime del folio {info['mine1_folio']}")
                    replies.append(CR.text_of(scene.say(message)))
                routed = scene.rows("SELECT count(*) FROM llm_traces WHERE tenant_id = %s AND node = 'classify_request'")[0][0]
                problems = check(replies, {"router_turns": routed, **info})
                verdict = "ok" if not problems else "FAIL"
            except Exception as error:   # a crash is a finding
                routed, problems, verdict = -1, [f"{type(error).__name__}: {error}"], "CRASH"
        verdicts.append(verdict)
        agent_calls = scene.rows("SELECT count(*) FROM llm_traces WHERE tenant_id = %s AND node = 'agent'")[0][0] if verdict != "CRASH" else -1
        print(f"[{arm:5}] {name:38} run {run + 1}: {verdict:5} ${meter['spent'] - before:.3f} agent_calls={agent_calls} router_turns={routed} {'; '.join(problems)}", flush=True)
        if verdict != "ok":
            for text in replies:
                print(f"      bot : {text[:260].replace(chr(10), ' / ')}", flush=True)
    return verdicts


def main():
    load_dotenv(os.path.join(ROOT, ".env"))
    ap = argparse.ArgumentParser()
    ap.add_argument("--arm", default="agent", help="agent or fixed")
    ap.add_argument("--runs", type=int, default=1)
    ap.add_argument("--only")
    ap.add_argument("--cap", type=float, default=0.20)
    ap.add_argument("--approved", type=float, default=None)
    ap.add_argument("--model", default=FD.AGENT_MODEL)
    args = ap.parse_args()
    FD.AGENT_MODEL = args.model
    dsn, key = os.environ.get("STAFF_BOT_DEV_DATABASE_URL"), os.environ.get("ANTHROPIC_API_KEY")
    if not dsn or not key:
        sys.exit("needs STAFF_BOT_DEV_DATABASE_URL and ANTHROPIC_API_KEY")
    os.environ.setdefault(download_links.SECRET_ENV, "s" * 32)
    for flag in ("CLARIFY_REPLY", "REGISTER_AGENT", "CHANGE_AGENT", "DOCUMENTS_SAVE_AGENT", "QUOTE_ALTERNATIVES", "PESOS_ONLY"):
        os.environ[flag] = "1"
    conn = prepare_test_database(dsn)
    spend_guard.check(args.cap, args.approved, "agent_queries")
    meter = {"spent": 0.0, "cap": args.cap, "calls": 0}
    atexit.register(lambda: spend_guard.record(meter["spent"]))
    if args.arm == "agent":   # the whole graph WITH the agent in front (the same patch as agent_front_door)
        original = CR.make_turn_graph
        CR.make_turn_graph = lambda *a, **k: original(*a, agent_adapter=FD.MeteredAgent(llm.AnthropicAdapter(key, model=FD.AGENT_MODEL), meter), **k)
    todo = [c for c in cases() if not args.only or any(part in c[0] for part in args.only.split(","))]
    results = {c[0]: run_case(conn, c, args.arm, meter, key, args.runs) for c in todo}
    passed = sum(all(v == "ok" for v in vs) for vs in results.values())
    print(f"\n{args.arm}: {passed}/{len(todo)} questions with every run ok; single runs ok: {sum(v == 'ok' for vs in results.values() for v in vs)}/{len(todo) * args.runs}")
    print(f"spent ${meter['spent']:.3f} in {meter['calls']} calls")


if __name__ == "__main__":
    main()
