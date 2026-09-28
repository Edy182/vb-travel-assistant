# -*- coding: utf-8 -*-
"""Solo para bases de pruebas locales desechables. NUNCA contra produccion:
para eso esta `scripts/reiniciar_base_v2.py`, con respaldo y confirmacion.

`preparar_base_de_pruebas(dsn)` deja una base VACIA de verdad, siempre, cada vez
que se llama: borra el esquema `public` entero (asi que es segura de llamar dos
veces seguidas, algo que la primera version de este archivo no era -- `db.init_db()`
tronaba la segunda vez porque sus ALTER TABLE esperan las formas viejas de las
tablas, que ya no existen despues de que `esquema.migrar()` puso las nuevas), y
reconstruye desde cero: `db.init_db()` (tenants/vendedores) y despues
`esquema.migrar()` (el esquema nuevo). Se usa para levantar una base de pruebas
de un solo golpe, sin pasos manuales antes.
"""
import os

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


def preparar_base_de_pruebas(dsn: str):
    os.environ["DATABASE_URL"] = dsn

    # Conexion aparte, solo para borrar y recrear el esquema; no pasa por el
    # pool de `db` porque ese pool, si ya existia de una llamada anterior en
    # el mismo proceso, sigue apuntando a conexiones que hay que cerrar antes.
    import psycopg2
    conn_temporal = psycopg2.connect(dsn)
    conn_temporal.autocommit = True
    with conn_temporal.cursor() as cur:
        cur.execute("DROP SCHEMA public CASCADE")
        cur.execute("CREATE SCHEMA public")
    conn_temporal.close()

    if db._pool is not None:
        db._pool.closeall()
        db._pool = None
    db.init_db()
    conn = db._pool.getconn()
    with conn.cursor() as cur:
        for tabla in TABLAS_DEL_BOT_VIEJO:
            cur.execute(f"DROP TABLE IF EXISTS {tabla} CASCADE")
    conn.commit()
    esquema.migrar(conn)
    conn.commit()
    return conn
