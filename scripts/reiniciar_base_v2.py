"""Reinicia la base para el staff bot v2: borra todas las tablas menos las que se conservan.

Se conservan `tenants` y `vendedores` (cuentas de las franquicias, contraseñas del panel,
suscripciones y credenciales de Twilio) y cualquier tabla `checkpoint*` de LangGraph.
Todo lo demás del esquema `public` se borra.

Por defecto NO borra nada: solo muestra qué haría. Opciones:

    python scripts/reiniciar_base_v2.py                  # revisión, no borra
    python scripts/reiniciar_base_v2.py --solo-respaldo  # guarda la copia y no borra
    python scripts/reiniciar_base_v2.py --ejecutar       # respalda y borra

La copia se guarda en `respaldo_<fecha>/` (una línea JSON por fila y por tabla con filas).
Contiene nombres, teléfonos y mensajes reales: queda en tu computadora, no se sube a git
(`respaldo_*/` está en .gitignore) y no se pega en ningún chat.

Con --ejecutar pide escribir BORRAR, respalda y borra todo en una sola transacción:
si algo falla, no se borra nada.

Nota: la app actual vuelve a crear sus tablas vacías al arrancar (`db.py`). Después del reinicio
el bot actual y el panel dejan de tener datos hasta que se despliegue el esquema nuevo.

Conexión: usa DATABASE_PUBLIC_URL si existe (para correr desde tu computadora con
`railway run python scripts/reiniciar_base_v2.py`) y si no, DATABASE_URL.
"""
import argparse
import datetime as dt
import json
import os
import sys

import psycopg2

CONSERVAR = {"tenants", "vendedores"}
PREFIJOS_CONSERVADOS = ("checkpoint",)


def conservar(tabla: str) -> bool:
    return tabla in CONSERVAR or tabla.startswith(PREFIJOS_CONSERVADOS)


def respaldar(cur, borrar) -> str:
    """Guarda cada tabla con filas en <carpeta>/<tabla>.jsonl y devuelve la carpeta."""
    carpeta = f"respaldo_{dt.datetime.now():%Y%m%d_%H%M%S}"
    os.makedirs(carpeta, exist_ok=True)
    for t, n in borrar:
        if n == 0:
            continue
        cur.execute(f'SELECT row_to_json(x) FROM "{t}" x')
        with open(os.path.join(carpeta, f"{t}.jsonl"), "w", encoding="utf-8") as f:
            for (fila,) in cur.fetchall():
                f.write(json.dumps(fila, ensure_ascii=False, default=str) + "\n")
    return carpeta


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ejecutar", action="store_true", help="respalda y borra de verdad")
    ap.add_argument("--solo-respaldo", action="store_true",
                    help="guarda la copia de las tablas que se borrarían y no borra nada")
    args = ap.parse_args()

    url = os.environ.get("DATABASE_PUBLIC_URL") or os.environ.get("DATABASE_URL")
    if not url:
        print("No hay DATABASE_PUBLIC_URL ni DATABASE_URL en el entorno.")
        return 1

    conn = psycopg2.connect(url)
    cur = conn.cursor()
    cur.execute(
        "SELECT table_name FROM information_schema.tables "
        "WHERE table_schema = 'public' AND table_type = 'BASE TABLE' ORDER BY table_name"
    )
    tablas = [r[0] for r in cur.fetchall()]

    faltan = CONSERVAR - set(tablas)
    if faltan:
        print(f"ALTO: no existen las tablas que deben conservarse: {sorted(faltan)}. "
              "¿Es la base correcta? No se hace nada.")
        return 1

    borrar, guardar = [], []
    for t in tablas:
        cur.execute(f'SELECT count(*) FROM "{t}"')
        filas = cur.fetchone()[0]
        (guardar if conservar(t) else borrar).append((t, filas))

    print("SE CONSERVAN:")
    for t, n in guardar:
        print(f"  {t:28} {n:>8} filas")
    print("SE BORRARÍAN:")
    for t, n in borrar:
        print(f"  {t:28} {n:>8} filas")

    # Una tabla conservada no debe apuntar a una que se borra.
    cur.execute("""
        SELECT tc.table_name, ccu.table_name
        FROM information_schema.table_constraints tc
        JOIN information_schema.constraint_column_usage ccu
          ON tc.constraint_name = ccu.constraint_name AND tc.table_schema = ccu.table_schema
        WHERE tc.constraint_type = 'FOREIGN KEY' AND tc.table_schema = 'public'
    """)
    nombres_borrar = {t for t, _ in borrar}
    conflictos = [(a, b) for a, b in cur.fetchall()
                  if conservar(a) and b in nombres_borrar]
    if conflictos:
        print(f"ALTO: tablas conservadas dependen de tablas que se borrarían: {conflictos}")
        return 1

    if args.solo_respaldo:
        carpeta = respaldar(cur, borrar)
        print(f"\nRespaldo guardado en {carpeta}/ . No se borró nada.")
        return 0

    if not args.ejecutar:
        print("\nSolo revisión: no se borró nada. Opciones: --solo-respaldo o --ejecutar.")
        return 0

    if not borrar:
        print("No hay nada que borrar.")
        return 0

    if input("\nEscribe BORRAR para continuar: ").strip() != "BORRAR":
        print("Cancelado. No se borró nada.")
        return 1

    carpeta = respaldar(cur, borrar)
    print(f"Respaldo guardado en {carpeta}/")

    try:
        lista = ", ".join(f'"{t}"' for t, _ in borrar)
        cur.execute(f"DROP TABLE {lista}")
        conn.commit()
    except Exception as e:  # noqa: BLE001 - se revierte todo y se avisa
        conn.rollback()
        print(f"Falló y no se borró nada: {e}")
        return 1

    print(f"Borradas {len(borrar)} tablas. Conservadas: {[t for t, _ in guardar]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
