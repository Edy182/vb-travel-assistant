# -*- coding: utf-8 -*-
"""Solo para bases de pruebas locales desechables. NUNCA contra produccion:
para eso esta `scripts/reiniciar_base_v2.py`, con respaldo y confirmacion.

`preparar_base_de_pruebas(dsn)` deja una base VACIA de verdad, siempre, cada vez
que se llama: borra el esquema `public` entero (asi que es segura de llamar dos
veces seguidas) y reconstruye desde cero.

staff_bot_v2 no comparte pool ni driver con el bot viejo (28-sep-2026: "no me
importa el bot viejo, haz de cuenta que no existe" -- de aqui en adelante su
codigo no se justifica por seguir compatible con `db.py`). La UNICA llamada
que queda a `db.py` es `init_db()`, y no es una excepcion a esa regla: crea
`tenants`/`vendedores`, que no es logica del bot viejo, es la identidad y
facturacion de la franquicia (documento 19, alcance) -- una tabla que el bot
nuevo tambien necesita y que ya existe. Se usa una vez, con su propio pool
psycopg2, que se cierra de inmediato: staff_bot_v2 no lo conserva. Todo lo
demas (borrar tablas viejas, `esquema.migrar()`, y la conexion que se
devuelve para usar) es una conexion PROPIA en `psycopg` v3.
"""
import os

import psycopg

import db
from staff_bot_v2 import esquema

# Misma lista que documento 19, "Que cuesta cambiar": las tablas del bot viejo
# que colisionan con el esquema nuevo o quedaron superadas (`clientes` cambio de
# columnas, `documentos`/`pagos`/`extracciones`/etc. cambiaron de forma). Se
# borran despues de que `db.init_db()` las crea, y antes de `esquema.migrar()`.
TABLAS_DEL_BOT_VIEJO = (
    "ventas", "clientes", "pagos", "documentos", "extracciones",
    "cambios_venta", "mensajes_entrantes", "cache_extraccion",
)


def preparar_base_de_pruebas(dsn: str) -> psycopg.Connection:
    os.environ["DATABASE_URL"] = dsn

    conn_temporal = psycopg.connect(dsn, autocommit=True)
    conn_temporal.execute("DROP SCHEMA public CASCADE")
    conn_temporal.execute("CREATE SCHEMA public")
    conn_temporal.close()

    # Unica llamada a `db.py` (ver docstring). Se cierra su pool apenas
    # termina: staff_bot_v2 no lo reutiliza para nada mas.
    if db._pool is not None:
        db._pool.closeall()
        db._pool = None
    db.init_db()
    db._pool.closeall()
    db._pool = None

    conn = psycopg.connect(dsn)
    with conn.cursor() as cur:
        for tabla in TABLAS_DEL_BOT_VIEJO:
            cur.execute(f"DROP TABLE IF EXISTS {tabla} CASCADE")
    conn.commit()
    esquema.migrar(conn)
    conn.commit()
    return conn
