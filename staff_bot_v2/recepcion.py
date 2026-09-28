# -*- coding: utf-8 -*-
"""Recepcion de mensajes: idempotencia por `sid`, rafaga con ventana de cola
(sin Redis) y cola de fallidos. Corte 0, documento 21, tarea 4.

Esto es TUBERIA, no el grafo: pasa antes de que exista ningun `Estado` o nodo de
LangGraph (documento 05, seccion 14, punto 1 -- "el grafo nunca ve audio", se
junta la rafaga antes). Nada de este archivo importa `langgraph` ni `langchain`.

Rafaga, en una frase: cada mensaje nuevo de un vendedor empuja `vence_at` en
`rafagas_pendientes` hacia adelante; cuando pasa un tiempo sin mensajes nuevos,
se reclama TODO lo acumulado en `bandeja_entrada` de un golpe. Es una ventana de
cola (el reloj se reinicia con cada mensaje), no la ventana fija que usaba
`db.py::encolar_mensaje` (dormia un tiempo fijo desde el primer mensaje, lo que
puede partir una rafaga larga en dos entregas). Patron verificado el 28-sep-2026
contra un articulo de terceros sobre debounce con Postgres sin Redis.

Todo este archivo usa `psycopg` (v3), no `psycopg2` (28-sep-2026: staff_bot_v2
ya no se justifica por seguir compatible con las conexiones del bot viejo --
ver `staff_bot_v2/dev.py`). Las funciones que reciben `conn` de quien las llama
no abren conexion propia, pero SI asumen que esa conexion es psycopg3.
"""
import threading
import time
from typing import Callable, Optional

import psycopg
from psycopg.types.json import Jsonb

VENTANA_TEXTO_SEG = 4  # mismos valores que ya probo el bot actual (app.py)
VENTANA_ARCHIVO_SEG = 12
POLL_FALLBACK_SEG = 5  # respaldo si el aviso de Postgres se pierde
MAX_INTENTOS = 3
CANAL_NOTIFY = "rafaga_lista"


def recibir_mensaje(
    conn,
    tenant_id: int,
    vendedor_id: int,
    sid: Optional[str],
    texto: str = "",
    origen: str = "texto",
    archivo: Optional[dict] = None,
    stt_confianza: Optional[float] = None,
    ventana_segundos: Optional[int] = None,
) -> dict:
    """Guarda un mensaje y empuja la ventana de la rafaga. Idempotente por
    `sid` (constitucion, principio 4): un reintento con el mismo `sid` no
    duplica el mensaje ni reinicia la ventana otra vez.

    Devuelve {"id": int|None, "ya_recibido": bool}. `id` es None solo cuando
    `ya_recibido` es True Y el mensaje original ya no esta (caso raro: se
    reclamo y se borro de `rafagas_pendientes` en el instante intermedio);
    para el llamador esto significa lo mismo: no hacer nada mas.
    """
    if ventana_segundos is None:
        ventana_segundos = VENTANA_ARCHIVO_SEG if archivo else VENTANA_TEXTO_SEG

    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO bandeja_entrada
                (tenant_id, vendedor_id, sid, origen, texto, stt_confianza, archivo)
            VALUES (%s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (tenant_id, sid) WHERE sid IS NOT NULL DO NOTHING
            RETURNING id
            """,
            (tenant_id, vendedor_id, sid, origen, texto, stt_confianza,
             Jsonb(archivo) if archivo else None),
        )
        fila = cur.fetchone()
        if fila is None:
            # Ya existia: mismo sid, reintento del proveedor. No se toca la
            # ventana -- ya se empujo la primera vez que llego este mensaje.
            conn.commit()
            return {"id": None, "ya_recibido": True}
        mensaje_id = fila[0]

        # Empuja `vence_at`: la fila de este vendedor se crea la primera vez
        # y se actualiza en cada mensaje siguiente (el patron de
        # `debounce_key` + `scheduled_at` verificado el 28-sep).
        cur.execute(
            """
            INSERT INTO rafagas_pendientes (tenant_id, vendedor_id, vence_at)
            VALUES (%s, %s, now() + (%s || ' seconds')::interval)
            ON CONFLICT (tenant_id, vendedor_id)
            DO UPDATE SET vence_at = EXCLUDED.vence_at
            """,
            (tenant_id, vendedor_id, ventana_segundos),
        )
        # Aviso instantaneo, sin pretender que llegue siempre (documentacion
        # oficial: NOTIFY se pierde si nadie esta escuchando en ese momento;
        # el respaldo real es `reclamar_rafagas_vencidas` por sondeo).
        cur.execute("SELECT pg_notify(%s, %s)", (CANAL_NOTIFY, str(vendedor_id)))

    conn.commit()
    return {"id": mensaje_id, "ya_recibido": False}


def reclamar_rafagas_vencidas(conn) -> list[tuple[int, int]]:
    """Se lleva las ventanas ya vencidas, de forma atomica (dos procesos no
    pueden reclamar la misma). Devuelve [(tenant_id, vendedor_id), ...]."""
    with conn.cursor() as cur:
        cur.execute("""
            DELETE FROM rafagas_pendientes
            WHERE (tenant_id, vendedor_id) IN (
                SELECT tenant_id, vendedor_id FROM rafagas_pendientes
                WHERE vence_at <= now()
                FOR UPDATE SKIP LOCKED
            )
            RETURNING tenant_id, vendedor_id
        """)
        vencidas = cur.fetchall()
    conn.commit()
    return vencidas


def reclamar_lote(conn, tenant_id: int, vendedor_id: int) -> list[dict]:
    """Se lleva todos los mensajes sin procesar de ese vendedor, en orden.
    Mismo patron que `db.py::reclamar_lote`, sobre `bandeja_entrada`."""
    with conn.cursor() as cur:
        cur.execute("""
            UPDATE bandeja_entrada
            SET procesado_at = now()
            WHERE id IN (
                SELECT id FROM bandeja_entrada
                WHERE tenant_id = %s AND vendedor_id = %s AND procesado_at IS NULL
                ORDER BY created_at
                FOR UPDATE SKIP LOCKED
            )
            RETURNING id, sid, origen, texto, stt_confianza, archivo, created_at
        """, (tenant_id, vendedor_id))
        columnas = [d[0] for d in cur.description]
        filas = [dict(zip(columnas, fila)) for fila in cur.fetchall()]
    conn.commit()
    return sorted(filas, key=lambda f: f["created_at"])


def marcar_fallido(conn, mensaje_id: int, error: str, max_intentos: int = MAX_INTENTOS) -> None:
    """Cola de fallidos: suma un intento y, tras `max_intentos`, marca
    `fallido_at` para revision manual (no desaparece, documento 05)."""
    with conn.cursor() as cur:
        cur.execute("""
            UPDATE bandeja_entrada
            SET intentos = intentos + 1,
                error = %s,
                fallido_at = CASE WHEN intentos + 1 >= %s THEN now() ELSE fallido_at END
            WHERE id = %s
        """, (error, max_intentos, mensaje_id))
    conn.commit()


def _segundos_hasta_la_proxima_vencida(conn, tope_seg: int) -> float:
    """Cuanto falta para que venza la ventana pendiente mas cercana, sin pasar
    de `tope_seg`. Sin esto, tras un aviso de NOTIFY que llega justo cuando un
    mensaje entra (la ventana todavia no vence), el proceso volveria a dormir
    el respaldo COMPLETO en vez de despertar justo cuando esa ventana si vence."""
    with conn.cursor() as cur:
        cur.execute(
            "SELECT LEAST(%s, GREATEST(0, EXTRACT(EPOCH FROM (MIN(vence_at) - now())))) "
            "FROM rafagas_pendientes",
            (tope_seg,),
        )
        (espera,) = cur.fetchone()
    return float(espera) if espera is not None else float(tope_seg)


def escuchar_y_reclamar(
    dsn: str,
    procesar_lote: Callable[[int, int, list[dict]], None],
    poll_fallback_seg: int = POLL_FALLBACK_SEG,
    una_vez: bool = False,
    senal_listo: Optional[threading.Event] = None,
    detener: Optional[threading.Event] = None,
) -> None:
    """El proceso que reemplaza al `time.sleep()` por mensaje del bot viejo.

    Conexion DEDICADA para escuchar (no del pool compartido: PgBouncer en modo
    transaccion rompe LISTEN, documentacion de psycopg2). Cada vez que
    `select()` despierta -- por un aviso o por el respaldo de sondeo -- se
    reclaman TODAS las ventanas ya vencidas (puede haber mas de una) y, para
    cada una, se reclama su lote y se llama a `procesar_lote`.

    `una_vez=True` hace un solo ciclo y regresa, para pruebas: sin eso, esta
    funcion no termina nunca (es el proceso de fondo). `senal_listo`, si se
    pasa, se activa justo despues de armar el LISTEN -- conectar y armarlo
    tarda una cantidad de tiempo que varia (se midio: a veces mas de 1s en
    Windows contra Postgres en Docker), asi que una prueba no debe adivinar
    cuanto dormir antes de mandar un mensaje: debe esperar esta senal.
    `detener`, si se activa, hace que la funcion termine tras el ciclo en
    curso -- sin esto, un hilo de prueba con `una_vez=False` sigue vivo para
    siempre y compite por reclamar los mensajes de la prueba SIGUIENTE (paso
    en la primera version de este archivo: un mensaje de una prueba vieja
    aparecio mezclado en la prueba de despues).

    Se reconecta solo si la conexion se cae (`OperationalError`: se pierde
    la red, Postgres se reinicia), con espera creciente hasta 15s -- fuente:
    "el error mas comun de LISTEN/NOTIFY en produccion es no reconectar", y
    hay que volver a pedir LISTEN desde cero porque la suscripcion vive en
    esa sesion y se olvida sola. Un error que NO sea de conexion (un bug real
    en `procesar_lote`, por ejemplo) se deja propagar: reconectar para
    siempre esconderia el error real (constitucion, "sintoma vs causa").
    `una_vez=True` tampoco reconecta -- en una prueba, un error de conexion
    debe fallar la prueba, no reintentar en silencio.

    Abre dos conexiones PROPIAS (`conn_escucha`, `conn_trabajo`), dedicadas,
    no un pool compartido -- documentacion de psycopg2 (aplica igual en v3):
    PgBouncer en modo transaccion rompe LISTEN. Usa `Connection.notifies()`,
    el generador nativo de v3, en vez del `select()` manual que exige v2.
    Version fijada a `>=3.2.10`: la 3.2.4 corrigio que se perdieran avisos
    llegados entre el LISTEN y el primer `notifies()`, pero esa correccion
    trajo una fuga de memoria, arreglada hasta la 3.2.10.
    """
    espera_reconexion = 1.0
    TOPE_RECONEXION_SEG = 15.0

    while True:
        if detener is not None and detener.is_set():
            return
        try:
            with psycopg.connect(dsn, autocommit=True) as conn_escucha, \
                 psycopg.connect(dsn, autocommit=True) as conn_trabajo:
                conn_escucha.execute(f"LISTEN {CANAL_NOTIFY}")
                if senal_listo is not None:
                    senal_listo.set()
                espera_reconexion = 1.0  # la conexion sano: se reinicia el backoff

                while True:
                    espera = _segundos_hasta_la_proxima_vencida(conn_trabajo, poll_fallback_seg)
                    if detener is not None:
                        espera = min(espera, 0.5)  # revisar `detener` seguido, no hasta el respaldo

                    # Se toma como maximo UNA notificacion por vuelta -- no
                    # importa cuantas hayan llegado, cualquiera dispara el
                    # mismo barrido de `reclamar_rafagas_vencidas` de abajo.
                    next(conn_escucha.notifies(timeout=espera), None)

                    if detener is not None and detener.is_set():
                        return

                    for tenant_id, vendedor_id in reclamar_rafagas_vencidas(conn_trabajo):
                        lote = reclamar_lote(conn_trabajo, tenant_id, vendedor_id)
                        if lote:  # pudo vaciarse si otro proceso ya se lo llevo
                            procesar_lote(tenant_id, vendedor_id, lote)

                    if una_vez:
                        return
        except psycopg.OperationalError:
            if una_vez:
                raise
            time.sleep(espera_reconexion)
            espera_reconexion = min(espera_reconexion * 2, TOPE_RECONEXION_SEG)
