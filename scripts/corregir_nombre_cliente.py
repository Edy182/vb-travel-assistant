"""Corrige cómo está escrito el nombre de UN cliente ya guardado (y el de sus pasajeros): «Abril osiris Vázquez Bustos» -> «Abril Osiris Vázquez Bustos».

    python scripts/corregir_nombre_cliente.py --de "Abril osiris Vázquez Bustos"               # solo MUESTRA lo que cambiaría
    python scripts/corregir_nombre_cliente.py --de "Abril osiris Vázquez Bustos" --aplicar    # lo escribe, en UNA transacción, con su renglón en `history`

Sin `--a`, el nuevo nombre sale de la misma regla que el bot usa ahora (`operation_data.proper_name`: cada palabra que empieza en minúscula recibe su inicial, salvo «de», «del», «la», «y»…).
Reglas de seguridad: el nombre actual tiene que coincidir EXACTO con uno o más clientes; si no coincide ninguno, o el nombre nuevo ya es de otro cliente de la misma franquicia, no toca nada.
Reversible: el renglón de `history` guarda el nombre anterior (campo `name`).
"""
import argparse
import os
import sys

import psycopg

parser = argparse.ArgumentParser()
parser.add_argument("--de", required=True, help="el nombre como está guardado hoy, exacto")
parser.add_argument("--a", help="el nombre nuevo (si falta, se calcula con la regla del bot)")
parser.add_argument("--aplicar", action="store_true")
args = parser.parse_args()

if not args.a:
    sys.path.insert(0, os.getcwd())   # corre desde la raíz del repositorio (en el worker, /app)
    from staff_bot_v2.operation_data import proper_name
nuevo = args.a or proper_name(args.de)
if not nuevo or nuevo == args.de:
    sys.exit("el nombre nuevo sería igual al actual: no hay nada que cambiar")
url = os.environ.get("DATABASE_URL") or os.environ.get("DATABASE_PUBLIC_URL")
if not url:
    sys.exit("falta DATABASE_URL")
with psycopg.connect(url) as conn, conn.cursor() as cur:
    cur.execute("SELECT id, tenant_id FROM clients WHERE name = %s", (args.de,))
    clientes = cur.fetchall()
    print(f"{len(clientes)} cliente(s) llamado(s) «{args.de}» -> «{nuevo}»")
    cambios = []
    for cliente_id, tenant in clientes:
        cur.execute("SELECT id FROM clients WHERE tenant_id = %s AND id <> %s AND unaccent(lower(name)) = unaccent(lower(%s))", (tenant, cliente_id, nuevo))
        choque = cur.fetchall()
        cur.execute("SELECT count(*) FROM passengers WHERE tenant_id = %s AND name = %s", (tenant, args.de))
        (pasajeros,) = cur.fetchone()
        print(f"  cliente {cliente_id} (franquicia {tenant}): {pasajeros} pasajero(s) con ese nombre" + (f"; YA EXISTE otro cliente con el nombre nuevo ({choque[0][0]}): no se toca" if choque else ""))
        if not choque:
            cambios.append((cliente_id, tenant))
    if args.aplicar and cambios:
        for cliente_id, tenant in cambios:
            cur.execute("UPDATE clients SET name = %s, updated_at = now() WHERE id = %s AND tenant_id = %s", (nuevo, cliente_id, tenant))
            cur.execute("UPDATE passengers SET name = %s WHERE tenant_id = %s AND name = %s", (nuevo, tenant, args.de))
            cur.execute("INSERT INTO history (tenant_id, entity, entity_id, action, field, before, after, status) VALUES (%s, 'client', %s, 'name_corrected', 'name', %s, %s, 'ok')", (tenant, cliente_id, args.de, nuevo))
        conn.commit()
        print("aplicado.")
    elif not args.aplicar:
        print("(no se escribió nada: falta --aplicar)")
