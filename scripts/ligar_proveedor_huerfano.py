"""Liga a su entrada del directorio las operaciones cuyo texto de proveedor es una variación de una entrada que ya existe (hoy: «HotelDO» -> «Hotel Do»).

    python scripts/ligar_proveedor_huerfano.py            # solo MUESTRA lo que cambiaría
    python scripts/ligar_proveedor_huerfano.py --aplicar  # lo escribe, en UNA transacción, con su renglón en `history`

Regla: la operación no tiene `supplier_id`, su texto de proveedor tiene la misma llave compacta (el nombre normalizado sin espacios)
que UNA sola entrada activa de su franquicia, y no es ya el nombre de esa entrada. Con dos entradas posibles no toca nada.
Reversible: el renglón de `history` guarda el texto anterior (campo `supplier_name`).
"""
import os
import re
import sys
import unicodedata

import psycopg


def normalizar(nombre):
    plano = unicodedata.normalize("NFKD", nombre or "").encode("ascii", "ignore").decode("ascii").lower()
    return " ".join(re.sub(r"[^a-z0-9]+", " ", plano).split())


aplicar = "--aplicar" in sys.argv
url = os.environ.get("DATABASE_URL") or os.environ.get("DATABASE_PUBLIC_URL")
if not url:
    sys.exit("falta DATABASE_URL")
with psycopg.connect(url) as conn, conn.cursor() as cur:
    cur.execute("SELECT id, tenant_id, vendedor_id, supplier_name, version FROM operations WHERE supplier_id IS NULL AND COALESCE(supplier_name, '') <> ''")
    cambios = []
    for op_id, tenant, vendedor, texto, version in cur.fetchall():
        llave = normalizar(texto).replace(" ", "")
        cur.execute("SELECT id, name FROM suppliers WHERE tenant_id = %s AND deleted_at IS NULL AND replace(normalized_name, ' ', '') = %s", (tenant, llave))
        entradas = cur.fetchall()
        if len(entradas) == 1 and entradas[0][1] != texto:
            cambios.append((op_id, tenant, vendedor, texto, entradas[0]))
    print(f"{len(cambios)} operación(es) a ligar:")
    for op_id, tenant, vendedor, texto, (entry_id, entry_name) in cambios:
        print(f"  operación {op_id} (franquicia {tenant}): «{texto}» -> entrada {entry_id} «{entry_name}»")
    if aplicar and cambios:
        for op_id, tenant, vendedor, texto, (entry_id, entry_name) in cambios:
            cur.execute("UPDATE operations SET supplier_id = %s, supplier_name = %s, version = version + 1, updated_at = now() WHERE id = %s AND tenant_id = %s AND supplier_id IS NULL", (entry_id, entry_name, op_id, tenant))
            cur.execute("INSERT INTO history (tenant_id, vendedor_id, entity, entity_id, action, field, before, after, status) VALUES (%s, %s, 'operation', %s, 'supplier_relinked', 'supplier_name', %s, %s, 'ok')",
                        (tenant, vendedor, op_id, texto, entry_name))
        conn.commit()
        print("aplicado.")
    elif not aplicar:
        print("(no se escribió nada: falta --aplicar)")
