"""Cierra borradores abiertos que ya no sirven, con la misma ruta que el botón «Descartar» del bot (sus preguntas abiertas, su resumen en espera y sus archivos quedan cerrados; no se registra nada).

    python scripts/cerrar_borradores.py --persona 5 --ids 21 23 24                # solo MUESTRA lo que cerraría
    python scripts/cerrar_borradores.py --persona 5 --ids 21 23 24 --confirmar    # lo cierra

Solo toca borradores ABIERTOS de esa persona y de las cotizaciones o ventas (no conversiones). Imprime el borrador antes de cerrarlo. Corre dentro del worker (`railway ssh --service staff-bot-worker -- ...`):
la base y el almacén de archivos solo se alcanzan desde ahí.
"""
import argparse
import os
import sys

import psycopg

from staff_bot_v2 import drafts, register_flow, storage as storage_module

parser = argparse.ArgumentParser()
parser.add_argument("--persona", type=int, required=True)
parser.add_argument("--ids", type=int, nargs="+", required=True)
parser.add_argument("--confirmar", action="store_true")
args = parser.parse_args()
url = os.environ.get("DATABASE_URL") or os.environ.get("DATABASE_PUBLIC_URL")
if not url:
    sys.exit("falta DATABASE_URL")
store = storage_module.from_env() if args.confirmar else None
with psycopg.connect(url) as conn:
    for draft_id in args.ids:
        with conn.cursor() as cur:
            cur.execute("SELECT tenant_id, status, goal, operation_id FROM drafts WHERE id = %s AND vendedor_id = %s", (draft_id, args.persona))
            row = cur.fetchone()
        conn.commit()
        if row is None:
            print(f"borrador {draft_id}: no es de la persona {args.persona}, no lo toco")
            continue
        tenant_id, status, goal, operation_id = row
        if status != "open" or goal not in ("quote", "sale") or operation_id is not None:
            print(f"borrador {draft_id}: estado={status} tipo={goal} operación={operation_id}: no es un borrador abierto de cotización o venta, no lo toco")
            continue
        draft = drafts.load_draft(conn, tenant_id, args.persona, draft_id)
        what, lacks = register_flow.describe_draft(draft.data)
        print(f"borrador {draft_id}: {what}; le falta: {lacks}")
        if args.confirmar:
            user = {"tenant_id": tenant_id, "salesperson_id": args.persona}
            result = register_flow.discard_draft(conn, user, draft_id, store)
            print("   cerrado:", result["result"]["data"].get("text"))
if not args.confirmar:
    print("(no cerré nada: agrega --confirmar para cerrarlos)")
