"""Los borradores de una persona y lo que falló al procesar sus mensajes, en una ventana de tiempo (solo lectura): sirve para ver por qué un registro dejó borradores sueltos o contestó «algo falló de mi lado».

    python scripts/ver_borradores_y_fallos.py --persona 5 --desde "2026-10-15 19:00" --hasta "2026-10-19 12:00"

Las horas son de la Ciudad de México. Imprime (1) cada borrador: id, estado, meta, cuándo se creó y se tocó por última vez, y los datos que tiene, y (2) cada mensaje de la persona cuyo procesamiento falló o se reintentó:
id, hora, estado, intentos y el error (clase y mensaje, nunca el texto del mensaje). Corre dentro del worker, la base del bot no tiene acceso público.
"""
import argparse
import os
import sys

import psycopg

parser = argparse.ArgumentParser()
parser.add_argument("--persona", type=int, required=True)
parser.add_argument("--desde", required=True)
parser.add_argument("--hasta", required=True)
args = parser.parse_args()
url = os.environ.get("DATABASE_URL") or os.environ.get("DATABASE_PUBLIC_URL")
if not url:
    sys.exit("falta DATABASE_URL")
CDMX = "America/Mexico_City"
KEEP = ("primary_passenger", "destination", "departure_date", "return_date", "price", "quoted_price", "sale_price", "supplier", "supplier_name", "hotel", "kind")
with psycopg.connect(url, autocommit=True) as conn, conn.cursor() as cur:
    cur.execute(f"""SELECT id, status, goal, to_char(created_at AT TIME ZONE '{CDMX}', 'MM-DD HH24:MI:SS'), to_char(updated_at AT TIME ZONE '{CDMX}', 'MM-DD HH24:MI:SS'), resulting_operation_id, payload
                    FROM drafts WHERE vendedor_id = %s AND created_at BETWEEN (%s::timestamp AT TIME ZONE '{CDMX}') AND (%s::timestamp AT TIME ZONE '{CDMX}') ORDER BY id""", (args.persona, args.desde, args.hasta))
    print("-- borradores")
    for id_, status, goal, creado, tocado, resultado, payload in cur.fetchall():
        datos = {k: v for k, v in (payload or {}).items() if k in KEEP and v not in (None, "", [])}
        print(f"  borrador {id_:>4} {status:9} {goal:6} creado {creado} tocado {tocado} operación={resultado} {datos}")
    cur.execute(f"""SELECT id, to_char(created_at AT TIME ZONE '{CDMX}', 'MM-DD HH24:MI:SS'), status, attempts, COALESCE(error, ''), length(COALESCE(text, '')), COALESCE(attachment->>'mime', ''), (failed_at IS NOT NULL), (processed_at IS NULL)
                    FROM inbox WHERE vendedor_id = %s AND created_at BETWEEN (%s::timestamp AT TIME ZONE '{CDMX}') AND (%s::timestamp AT TIME ZONE '{CDMX}') AND (error IS NOT NULL OR attempts > 1 OR failed_at IS NOT NULL OR processed_at IS NULL) ORDER BY id""",
                (args.persona, args.desde, args.hasta))
    print("-- mensajes con fallo, reintento o sin procesar")
    for id_, hora, status, intentos, error, largo, mime, fallo, sin_procesar in cur.fetchall():
        print(f"  mensaje {id_:>5} {hora} fallo={fallo} sin_procesar={sin_procesar} intentos={intentos} texto={largo} car. adjunto={mime or '-'} error={error[:300]}")
