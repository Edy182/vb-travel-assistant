"""Cuenta la vida de UN recordatorio (solo lectura): su historial (puesto, pospuesto, hecho...) y cada vez que el bot se lo mandó a la persona, con la respuesta que dio.

    python scripts/historia_recordatorio.py 633

Imprime el historial de la notificación y los mensajes de salida de esa persona que traen el texto del recordatorio (con su estado y error), más lo que ella escribió en los 10 minutos siguientes
a cada envío (los toques de botones llegan como mensajes sin texto). Corre dentro del worker, la base del bot no tiene acceso público.
"""
import os
import sys
from datetime import timedelta

import psycopg

if len(sys.argv) != 2 or not sys.argv[1].isdigit():
    sys.exit("uso: historia_recordatorio.py <id>")
nid = int(sys.argv[1])
url = os.environ.get("DATABASE_URL") or os.environ.get("DATABASE_PUBLIC_URL")
if not url:
    sys.exit("falta DATABASE_URL")
CDMX = "America/Mexico_City"
with psycopg.connect(url, autocommit=True) as conn, conn.cursor() as cur:
    cur.execute("SELECT tenant_id, vendedor_id, text, created_at FROM notifications WHERE id = %s", (nid,))
    tenant, person, text, created = cur.fetchone()
    print(f"recordatorio {nid}: persona {person}, texto: {text}")
    cur.execute(f"SELECT to_char(created_at AT TIME ZONE '{CDMX}', 'MM-DD HH24:MI:SS'), vendedor_id, action, field, before, after, status FROM history WHERE tenant_id = %s AND entity = 'notification' AND entity_id = %s ORDER BY id", (tenant, nid))
    print("-- historial")
    for row in cur.fetchall():
        print("  ", *row)
    needle = (text or "")[:30]
    cur.execute(f"SELECT id, created_at, to_char(created_at AT TIME ZONE '{CDMX}', 'MM-DD HH24:MI:SS'), type, status, COALESCE(error, ''), COALESCE(body->>'body', '') FROM outbox WHERE tenant_id = %s AND vendedor_id = %s AND created_at >= %s "
                "AND (body::text ILIKE %s OR variables::text ILIKE %s) ORDER BY created_at", (tenant, person, created, f"%{needle}%", f"%{needle}%"))
    print("-- mensajes que le mandó el bot con ese texto")
    for oid, at, shown, kind, status, error, body in cur.fetchall():
        print(f"  {shown} {kind:8} {status} {error[:80]}  {body[:200].replace(chr(10), ' / ')}")
        cur.execute(f"SELECT to_char(created_at AT TIME ZONE '{CDMX}', 'MM-DD HH24:MI:SS'), source, COALESCE(text, ''), COALESCE(attachment->'button'->>'label', '') FROM inbox WHERE tenant_id = %s AND vendedor_id = %s AND created_at BETWEEN %s AND %s ORDER BY created_at",
                    (tenant, person, at, at + timedelta(minutes=10)))
        for when, source, said, button in cur.fetchall():
            print(f"      ella {when} {source} texto={said[:80]!r} botón={button!r}")
