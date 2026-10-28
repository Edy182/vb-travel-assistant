"""Cómo le va al agente de entrada con mensajes reales (solo lectura, documento 50).

    python scripts/ver_agente.py                 # las últimas 24 horas
    python scripts/ver_agente.py --horas 72

Imprime, por día y por franquicia: cuántas llamadas hizo el agente, cuántos mensajes llegaron al router (los que el agente NO atendió: se los entregó, falló, o ni lo consultó), el costo y la rapidez de las llamadas del agente,
y los mensajes que fallaron del todo (`inbox.error`; solo la clase del error y el lugar, nunca el texto del mensaje). No hay forma de saber desde aquí, mensaje por mensaje, si el agente decidió bien: eso se ve leyendo
el chat con `scripts/ver_recordatorios.py`-style o `/debug/conversation`. Corre dentro del worker: `railway ssh --service staff-bot-worker -- python scripts/ver_agente.py`.
"""
import argparse
import os
import sys

import psycopg

parser = argparse.ArgumentParser()
parser.add_argument("--horas", type=int, default=24)
args = parser.parse_args()
url = os.environ.get("DATABASE_URL") or os.environ.get("DATABASE_PUBLIC_URL")
if not url:
    sys.exit("falta DATABASE_URL")
CDMX = "America/Mexico_City"
with psycopg.connect(url, autocommit=True) as conn, conn.cursor() as cur:
    cur.execute(f"""SELECT to_char(created_at AT TIME ZONE '{CDMX}', 'MM-DD') AS dia, tenant_id,
                           count(*) FILTER (WHERE node = 'agent') AS llamadas_agente,
                           count(*) FILTER (WHERE node = 'classify_request') AS mensajes_al_router,
                           round(sum(cost_usd) FILTER (WHERE node = 'agent')::numeric, 4) AS costo_agente,
                           round(sum(cost_usd) FILTER (WHERE node <> 'agent')::numeric, 4) AS costo_resto,
                           round((avg(latency_seconds) FILTER (WHERE node = 'agent'))::numeric, 2) AS seg_por_llamada
                    FROM llm_traces WHERE created_at > now() - make_interval(hours => %s) GROUP BY 1, 2 ORDER BY 1, 2""", (args.horas,))
    rows = cur.fetchall()
    print(f"{'día':6} {'franq.':>6} {'llam.agente':>11} {'al router':>9} {'$ agente':>9} {'$ resto':>9} {'seg/llam.':>9}")
    for dia, tenant, calls, routed, cost_agent, cost_rest, secs in rows:
        print(f"{dia:6} {tenant:>6} {calls:>11} {routed:>9} {str(cost_agent or 0):>9} {str(cost_rest or 0):>9} {str(secs or '-'):>9}")
    if not rows:
        print("(no hay llamadas en esa ventana)")
    cur.execute(f"""SELECT to_char(created_at AT TIME ZONE '{CDMX}', 'MM-DD HH24:MI'), tenant_id, vendedor_id, attempts, left(COALESCE(error, ''), 140)
                    FROM inbox WHERE created_at > now() - make_interval(hours => %s) AND (error IS NOT NULL OR failed_at IS NOT NULL) ORDER BY id DESC LIMIT 15""", (args.horas,))
    failed = cur.fetchall()
    print(f"\nmensajes con error ({len(failed)}):")
    for when, tenant, person, attempts, error in failed:
        print(f"  {when} franq.{tenant} persona {person} intentos={attempts} {error}")
