# -*- coding: utf-8 -*-
"""Solo para bases de pruebas locales desechables. NUNCA contra produccion:
para eso esta `scripts/reiniciar_base_v2.py`, con respaldo y confirmacion.

`preparar_base_de_pruebas(conn)` simula el reinicio que documenta el documento 19:
borra las tablas del bot viejo que colisionan o quedaron superadas por el esquema
nuevo, y despues crea el esquema nuevo completo. Se usa para levantar una base de
pruebas de un solo golpe, sin pasar por `db.init_db()` mas el reinicio manual cada
vez.
"""
import db
from staff_bot_v2 import esquema

# Misma lista que documento 19, "Que cuesta cambiar": las tablas del bot que se
# borran en el reinicio real. No se tocan tenants ni vendedores.
TABLAS_DEL_BOT_VIEJO = (
    "ventas", "clientes", "pagos", "documentos", "extracciones",
    "cambios_venta", "mensajes_entrantes", "cache_extraccion",
)


def preparar_base_de_pruebas(dsn: str):
    db_ya_iniciada = db._pool is not None
    if not db_ya_iniciada:
        import os
        os.environ.setdefault("DATABASE_URL", dsn)
        db.init_db()
    conn = db._pool.getconn()
    with conn.cursor() as cur:
        for tabla in TABLAS_DEL_BOT_VIEJO:
            cur.execute(f"DROP TABLE IF EXISTS {tabla} CASCADE")
    conn.commit()
    esquema.migrar(conn)
    conn.commit()
    return conn
