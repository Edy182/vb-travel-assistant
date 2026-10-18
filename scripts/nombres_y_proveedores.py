"""Cómo están escritos los proveedores y los nombres de clientes en producción: lo medido, antes de arreglar nada.

    railway ssh --service staff-bot-worker -- "echo $(base64 -w0 scripts/nombres_y_proveedores.py) | base64 -d | python -"

Solo LEE (conexión de solo lectura). Imprime nombres de PROVEEDORES (son negocios, no personas) y, de los clientes, solo
conteos por forma de escritura: ningún nombre de persona.

  1. el directorio de proveedores por franquicia: nombre guardado, nombre normalizado y cuántas operaciones tiene;
  2. los textos de proveedor que hay en las operaciones y que no son el nombre de su entrada del directorio (las «variaciones»);
  3. cuántos nombres de cliente y de pasajero están todo en minúsculas, todo en mayúsculas o bien escritos.
"""
import os
import sys

import psycopg


def conectar():
    url = os.environ.get("DATABASE_URL") or os.environ.get("DATABASE_PUBLIC_URL")
    if not url:
        sys.exit("falta DATABASE_URL")
    conn = psycopg.connect(url)
    conn.read_only = True
    return conn


def mostrar(titulo, filas, columnas):
    print(f"\n=== {titulo}")
    if not filas:
        print("(sin datos)")
        return
    for fila in filas:
        print("  " + " | ".join(str(c) for c in fila))
    print("  columnas: " + " | ".join(columnas))


with conectar() as conn, conn.cursor() as cur:
    cur.execute(
        """SELECT s.tenant_id, s.id, s.name, s.normalized_name, count(o.id)
           FROM suppliers s LEFT JOIN operations o ON o.supplier_id = s.id AND o.tenant_id = s.tenant_id
           WHERE s.deleted_at IS NULL GROUP BY s.tenant_id, s.id, s.name, s.normalized_name ORDER BY s.tenant_id, s.normalized_name""")
    mostrar("Directorio de proveedores", cur.fetchall(), ["franquicia", "id", "nombre", "normalizado", "operaciones"])

    cur.execute(
        """SELECT o.tenant_id, o.supplier_name, s.name, count(*)
           FROM operations o LEFT JOIN suppliers s ON s.id = o.supplier_id
           WHERE o.supplier_name IS NOT NULL AND o.supplier_name <> '' AND (s.id IS NULL OR s.name <> o.supplier_name)
           GROUP BY o.tenant_id, o.supplier_name, s.name ORDER BY o.tenant_id, o.supplier_name""")
    mostrar("Textos de proveedor en operaciones que no son el nombre de su entrada (entrada vacía = no ligado al directorio)", cur.fetchall(),
            ["franquicia", "texto en la operación", "entrada del directorio", "operaciones"])

    for tabla, columna in (("clients", "name"), ("operations", "primary_passenger")):
        try:
            cur.execute(
                f"""SELECT tenant_id,
                           count(*) FILTER (WHERE {columna} = lower({columna}) AND {columna} ~ '[a-záéíóúñ]'),
                           count(*) FILTER (WHERE {columna} = upper({columna}) AND {columna} ~ '[A-ZÁÉÍÓÚÑ]'),
                           count(*) FILTER (WHERE {columna} <> lower({columna}) AND {columna} <> upper({columna})),
                           count(*)
                    FROM {tabla} WHERE {columna} IS NOT NULL GROUP BY tenant_id ORDER BY tenant_id""")
            mostrar(f"{tabla}.{columna}: forma de escritura", cur.fetchall(), ["franquicia", "todo minúsculas", "TODO MAYÚSCULAS", "mixto", "total"])
        except psycopg.errors.UndefinedColumn:
            conn.rollback()
            print(f"\n(la columna {tabla}.{columna} no existe: se omite)")
