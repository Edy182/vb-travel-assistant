"""Muestra los recordatorios que un dueño puso a alguien de su equipo y lo que se dijo alrededor (solo lectura): cuándo se pidieron, a quién, cuándo vencían, si salieron, y los mensajes de las dos personas.

    python scripts/ver_recordatorios.py                       # los últimos 5 recordatorios puestos a otra persona
    python scripts/ver_recordatorios.py --para gisela         # solo los que son para alguien cuyo nombre trae «gisela»
    python scripts/ver_recordatorios.py --n 3 --antes 20 --despues 24

Por cada recordatorio imprime su fila y, de quien lo pidió, los mensajes desde `--antes` minutos antes de pedirlo hasta 15 minutos después; y de quien lo recibe, los mensajes desde 1 hora antes de que
venciera hasta `--despues` horas después. Imprime el TEXTO de esos mensajes (son del equipo, no de clientes finales): úsalo con cuidado. Corre dentro del worker, la base del bot no tiene acceso público.
"""
import argparse
import os
import sys
from datetime import timedelta

import psycopg

parser = argparse.ArgumentParser()
parser.add_argument("--n", type=int, default=5)
parser.add_argument("--para", default="")
parser.add_argument("--antes", type=int, default=20, help="minutos antes de pedirlo (mensajes de quien lo pidió)")
parser.add_argument("--despues", type=int, default=12, help="horas después de que vencía (mensajes de quien lo recibe)")
args = parser.parse_args()
url = os.environ.get("DATABASE_URL") or os.environ.get("DATABASE_PUBLIC_URL")
if not url:
    sys.exit("falta DATABASE_URL")

CDMX = "America/Mexico_City"


def mostrar(body):
    if not isinstance(body, dict):
        return str(body)[:400]
    parts = [str(body.get("body") or body.get("text") or "")]
    for key in ("buttons", "options", "items"):
        if body.get(key):
            parts.append(f"[{key}: " + " | ".join(str(x.get('title') or x.get('label') or x.get('text') or x) if isinstance(x, dict) else str(x) for x in body[key]) + "]")
    return " ".join(p for p in parts if p).replace("\n", " ⏎ ")[:600]


def chat(cur, tenant, person, desde, hasta):
    cur.execute(
        f"""SELECT to_char(at AT TIME ZONE '{CDMX}', 'MM-DD HH24:MI:SS'), dir, kind, txt, status FROM (
                SELECT created_at AS at, 'in ' AS dir, source AS kind, jsonb_build_object('body', text, 'attachment', attachment) AS txt, status FROM inbox WHERE tenant_id = %(t)s AND vendedor_id = %(p)s
              UNION ALL
                SELECT created_at, 'out', type, body, status || COALESCE(' ' || NULLIF(error, ''), '') FROM outbox WHERE tenant_id = %(t)s AND vendedor_id = %(p)s
            ) m WHERE at BETWEEN %(d)s AND %(h)s ORDER BY at""", {"t": tenant, "p": person, "d": desde, "h": hasta})
    return cur.fetchall()


with psycopg.connect(url, autocommit=True) as conn, conn.cursor() as cur:
    cur.execute(
        f"""SELECT n.id, n.tenant_id, n.vendedor_id, r.nombre, n.created_by, c.nombre, n.created_at, n.expires_at, n.status, n.stage, n.attempts, n.sent_at, COALESCE(n.text, ''), n.operation_id,
                   to_char(n.created_at AT TIME ZONE '{CDMX}', 'YYYY-MM-DD HH24:MI'), to_char(n.expires_at AT TIME ZONE '{CDMX}', 'YYYY-MM-DD HH24:MI'), to_char(n.sent_at AT TIME ZONE '{CDMX}', 'YYYY-MM-DD HH24:MI')
            FROM notifications n JOIN vendedores r ON r.id = n.vendedor_id JOIN vendedores c ON c.id = n.created_by
            WHERE n.type = 'requested_reminder' AND n.created_by <> n.vendedor_id AND (%s = '' OR lower(r.nombre) LIKE '%%' || lower(%s) || '%%')
            ORDER BY n.id DESC LIMIT %s""", (args.para, args.para, args.n))
    reminders = cur.fetchall()
    if not reminders:
        print("(no hay recordatorios puestos a otra persona con ese filtro)")
    for (nid, tenant, para_id, para, por_id, por, creado, vence, estado, etapa, intentos, enviado, texto, op, creado_s, vence_s, enviado_s) in reminders:
        print("=" * 100)
        print(f"recordatorio {nid}  para: {para} (id {para_id})  pedido por: {por} (id {por_id})  operación: {op}")
        print(f"  pedido {creado_s}  vence {vence_s}  enviado {enviado_s}  estado={estado} etapa={etapa} intentos={intentos}")
        print(f"  texto: {texto}")
        ventanas = ((f"-- chat de {por} alrededor de cuando lo pidió", por_id, creado - timedelta(minutes=args.antes), creado + timedelta(minutes=15)),
                    (f"-- chat de {para} desde 1 h antes de que venciera", para_id, vence - timedelta(hours=1), vence + timedelta(hours=args.despues)))
        for titulo, persona, desde, hasta in ventanas:
            print(titulo)
            for fecha, direccion, tipo, cuerpo, estado_msg in chat(cur, tenant, persona, desde, hasta):
                print(f"  {fecha} {direccion} {tipo:8} {mostrar(cuerpo)}" + (f"  ({estado_msg})" if direccion == "out" and estado_msg else ""))
