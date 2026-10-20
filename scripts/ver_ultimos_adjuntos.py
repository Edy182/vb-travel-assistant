"""Muestra el TIPO de los últimos mensajes con adjunto que llegaron al bot (solo lectura): sirve para ver cómo llega de verdad un contacto compartido de WhatsApp, un tipo que Twilio no documenta.

    python scripts/ver_ultimos_adjuntos.py            # los últimos 15 con adjunto
    python scripts/ver_ultimos_adjuntos.py --n 30

Imprime, por mensaje: id, fecha, persona, tipo (`mime`), nombre del archivo, cuántos caracteres trae el texto, estado y error. NO imprime la dirección del archivo ni el contenido del texto.
Corre dentro del worker (`railway ssh --service staff-bot-worker -- python scripts/ver_ultimos_adjuntos.py`): la base del bot no tiene acceso público.
"""
import argparse
import os
import sys

import psycopg

parser = argparse.ArgumentParser()
parser.add_argument("--n", type=int, default=15)
args = parser.parse_args()
url = os.environ.get("DATABASE_URL") or os.environ.get("DATABASE_PUBLIC_URL")
if not url:
    sys.exit("falta DATABASE_URL")
with psycopg.connect(url, autocommit=True) as conn, conn.cursor() as cur:
    cur.execute("""SELECT id, to_char(created_at AT TIME ZONE 'America/Mexico_City', 'YYYY-MM-DD HH24:MI'), vendedor_id, source, attachment->>'mime', attachment->>'name', length(COALESCE(text, '')), status, COALESCE(error, '')
                   FROM inbox WHERE attachment IS NOT NULL ORDER BY id DESC LIMIT %s""", (args.n,))
    filas = cur.fetchall()
print(f"{'id':>6}  {'fecha (CDMX)':16}  {'persona':>7}  {'origen':6}  {'tipo (mime)':32}  {'nombre':28}  {'texto':>5}  {'estado':10}  error")
for fila in filas:
    id_, fecha, persona, origen, mime, nombre, largo, estado, error = fila
    print(f"{id_:>6}  {fecha:16}  {str(persona):>7}  {origen:6}  {str(mime)[:32]:32}  {str(nombre)[:28]:28}  {largo:>5}  {estado:10}  {error[:60]}")
if not filas:
    print("(no hay mensajes con adjunto)")
