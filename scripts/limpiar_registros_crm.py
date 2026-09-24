# -*- coding: utf-8 -*-
"""Vacía los registros de ventas del CRM. Irreversible y sin respaldo.

Borra `documentos`, `extracciones`, `ventas` y `clientes` de todos los
tenants, y los PDFs que esas filas apuntaban en el volumen.

NO toca:
  - `tenants` ni `vendedores` — volver a dar de alta a cada vendedor es
    fricción sin ganancia, y los folios cuentan por tenant, no por vendedor.
  - `cache_extraccion` — es un caché, no un registro. Borrarlo solo hace que
    la siguiente prueba con el mismo material vuelva a costar.

Los archivos viven en el volumen de Railway (`STORAGE_DIR`), que desde una
laptop no se alcanza. Para que borre también los PDFs hay que correrlo donde
está montado el volumen:

    railway run python scripts/limpiar_registros_crm.py

Corriéndolo en local borra las filas y avisa de los archivos que no pudo
tocar, para que no se pierdan de vista.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from dotenv import load_dotenv

load_dotenv()

import db  # noqa: E402
from crm import almacen  # noqa: E402

TABLAS = ("ventas", "clientes", "documentos", "extracciones",
          "cache_extraccion", "vendedores", "tenants")
# El orden importa: las llaves foráneas apuntan hacia abajo.
A_BORRAR = ("documentos", "extracciones", "ventas", "clientes")


def _contar(cur):
    salida = {}
    for t in TABLAS:
        cur.execute(f"SELECT count(*) FROM {t}")
        salida[t] = cur.fetchone()[0]
    return salida


def main():
    # Se leen los argumentos ANTES de tocar la base. Con esto abajo, un
    # `--help` llegaba a borrar antes de tronar al no encontrar `args`:
    # la ayuda de un script destructivo no puede destruir nada.
    import argparse
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--bienvenidas", action="store_true",
                    help="además, hacer que el bot vuelva a presentarse con "
                         "cada vendedor en su próximo mensaje")
    args = ap.parse_args()

    db.init_db()
    conn = db._pool.getconn()
    try:
        with conn.cursor() as cur:
            antes = _contar(cur)
            print("ANTES")
            for t, n in antes.items():
                print(f"  {t:20s} {n:>4d}")

            # Las rutas se leen antes de borrar las filas: después ya no hay
            # de dónde sacarlas y los archivos quedarían huérfanos para
            # siempre.
            #
            # Están en dos lados, y olvidar el segundo deja basura: en
            # `documentos.url` —que guarda la ruta relativa, no una URL, pese
            # al nombre— y en `extracciones.archivos`, donde vive el PDF de
            # una venta que nadie llegó a confirmar y que por eso nunca tuvo
            # fila en `documentos`.
            rutas = set()
            cur.execute("SELECT url FROM documentos WHERE url IS NOT NULL AND url <> ''")
            rutas.update(f[0] for f in cur.fetchall())

            cur.execute("SELECT archivos FROM extracciones")
            for (archivos,) in cur.fetchall():
                for arch in (archivos or []):
                    if isinstance(arch, dict) and arch.get("path"):
                        rutas.add(arch["path"])
            rutas = sorted(rutas)

            for t in A_BORRAR:
                cur.execute(f"DELETE FROM {t}")
            conn.commit()

            borrados, faltaron = 0, []
            for ruta in rutas:
                try:
                    if almacen.borrar(ruta):
                        borrados += 1
                    else:
                        faltaron.append(ruta)
                except Exception as e:
                    faltaron.append(f"{ruta} ({e})")

            print("\nDESPUES")
            for t, n in _contar(cur).items():
                print(f"  {t:20s} {n:>4d}")

            # La bienvenida se manda una sola vez por vendedor en toda su
            # vida, así que borrar las ventas no la trae de vuelta. Para
            # probar desde cero hace falta esto, y por eso va detrás de una
            # bandera: en producción nadie quiere que el bot se vuelva a
            # presentar solo porque se limpió la base.
            if args.bienvenidas:
                cur.execute("UPDATE vendedores SET bienvenida_at = NULL "
                            "RETURNING nombre")
                nombres = ", ".join(f[0] for f in cur.fetchall())
                conn.commit()
                print(f"\nbienvenidas reiniciadas: {nombres}")

            print(f"\narchivos borrados: {borrados} de {len(rutas)}")
            if faltaron:
                print("no se pudieron borrar (¿el volumen no está montado aquí?):")
                for r in faltaron:
                    print(f"  {r}")
    finally:
        db._pool.putconn(conn)


if __name__ == "__main__":
    main()
