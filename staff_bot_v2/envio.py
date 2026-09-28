# -*- coding: utf-8 -*-
"""Bandeja de salida y envio: documento 21 corte 0 tarea 5, documento 16 (pieza
"responder"). Simetrico a recepcion.py pero en la direccion contraria: un
mensaje armado por el grafo (o por "avisar", documento 17) se guarda en
`bandeja_salida` y lo manda un proceso aparte, para que un reintento del grafo
nunca lo mande dos veces por accidente ni lo pierda (documento 16). A
diferencia de la recepcion no hay ventana de cola: un mensaje pendiente se
manda apenas se reclama, no espera a que se junten mas.

Nada de este archivo importa `langgraph` ni `langchain`, y todo usa `psycopg`
v3 (staff_bot_v2 ya no comparte pool/driver con el bot viejo, 28-sep-2026).
"""
import threading
import time
from typing import Callable, Optional, Protocol

import psycopg
from psycopg.types.json import Jsonb

CANAL_NOTIFY = "salida_lista"
POLL_FALLBACK_SEG = 5
MAX_INTENTOS = 3
TOPE_RETROCESO_SEG = 60  # tope del retroceso entre reintentos de envio


class ProveedorEnvio(Protocol):
    """El contrato que cualquier proveedor de WhatsApp cumple (documento 16:
    "el proveedor queda aislado en enviar, asi que la migracion toca un solo
    nodo"). Twilio hoy; Meta Cloud API directo manana, sin tocar el resto de
    este archivo -- documento 22, decision de Edgar de quedarse en Twilio."""

    def enviar(self, mensaje: dict) -> str:
        """Manda un mensaje y devuelve el sid del proveedor. Deja que la
        excepcion se propague si falla -- este archivo decide que hacer con
        eso (reintentar, marcar fallido), no el proveedor."""
        ...


def encolar_mensaje(
    conn,
    tenant_id: int,
    vendedor_id: int,
    destino: str,
    tipo: str,
    cuerpo: dict,
    *,
    orden: int = 0,
    clave: Optional[str] = None,
    plantilla: Optional[str] = None,
    variables: Optional[dict] = None,
) -> dict:
    """Guarda un mensaje en la bandeja de salida. Idempotente por `clave`
    (constitucion, principio 4): un reintento con la misma clave no duplica
    ni reordena -- `clave` normalmente es <id de la entrada que lo origino>:<orden>.

    Devuelve {"id": int|None, "ya_encolado": bool}.
    """
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO bandeja_salida
                (tenant_id, vendedor_id, destino, tipo, cuerpo, plantilla, variables, orden, clave)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (tenant_id, clave) WHERE clave IS NOT NULL DO NOTHING
            RETURNING id
            """,
            (
                tenant_id, vendedor_id, destino, tipo, Jsonb(cuerpo), plantilla,
                Jsonb(variables) if variables else None, orden, clave,
            ),
        )
        fila = cur.fetchone()
        if fila is None:
            conn.commit()
            return {"id": None, "ya_encolado": True}
        mensaje_id = fila[0]
        # Aviso instantaneo, con el mismo respaldo de sondeo que recepcion.py
        # (NOTIFY se pierde si nadie escucha en ese instante -- documentacion
        # oficial de PostgreSQL).
        cur.execute("SELECT pg_notify(%s, %s)", (CANAL_NOTIFY, str(vendedor_id)))
    conn.commit()
    return {"id": mensaje_id, "ya_encolado": False}


def destinos_con_pendientes(conn) -> list[tuple[int, int]]:
    """(tenant_id, vendedor_id) con al menos un mensaje listo para mandarse
    (pendiente y sin retroceso vigente). Es solo descubrimiento, no reclama
    nada -- el reclamo real y atomico pasa en `reclamar_lote_salida`."""
    with conn.cursor() as cur:
        cur.execute("""
            SELECT DISTINCT tenant_id, vendedor_id FROM bandeja_salida
            WHERE estado = 'pendiente' AND (disponible_en IS NULL OR disponible_en <= now())
        """)
        return cur.fetchall()


def reclamar_lote_salida(conn, tenant_id: int, vendedor_id: int) -> list[dict]:
    """Se lleva, de forma atomica, todos los mensajes listos de ese destino,
    en orden. Dos procesos no pueden reclamar el mismo (`FOR UPDATE SKIP
    LOCKED`, mismo patron que `recepcion.py::reclamar_lote`): si uno ya bloqueo
    estas filas, el otro las salta en vez de mandarlas fuera de orden."""
    with conn.cursor() as cur:
        cur.execute("""
            UPDATE bandeja_salida
            SET estado = 'enviando', reclamado_at = now()
            WHERE id IN (
                SELECT id FROM bandeja_salida
                WHERE tenant_id = %s AND vendedor_id = %s AND estado = 'pendiente'
                    AND (disponible_en IS NULL OR disponible_en <= now())
                ORDER BY orden, created_at
                FOR UPDATE SKIP LOCKED
            )
            RETURNING id, destino, tipo, cuerpo, plantilla, variables, orden, clave, intentos
        """, (tenant_id, vendedor_id))
        columnas = [d[0] for d in cur.description]
        filas = [dict(zip(columnas, fila)) for fila in cur.fetchall()]
    conn.commit()
    return sorted(filas, key=lambda f: (f["orden"], f["id"]))


def marcar_enviado(conn, mensaje_id: int, sid_proveedor: str) -> None:
    with conn.cursor() as cur:
        cur.execute("""
            UPDATE bandeja_salida
            SET estado = 'enviado', enviado_at = now(), sid_proveedor = %s
            WHERE id = %s
        """, (sid_proveedor, mensaje_id))
    conn.commit()


def marcar_fallido_envio(
    conn, mensaje_id: int, error: str,
    max_intentos: int = MAX_INTENTOS, tope_retroceso_seg: int = TOPE_RETROCESO_SEG,
) -> None:
    """Cola de fallidos, con retroceso (documento 16: "reintenta con espera
    creciente, maximo tres veces"). Antes del tope: vuelve a 'pendiente' con
    `disponible_en` en el futuro (2s, 4s...). Al llegar al tope: 'fallido' para
    siempre (no desaparece; revision manual, igual que recepcion.py)."""
    with conn.cursor() as cur:
        cur.execute("""
            UPDATE bandeja_salida
            SET intentos = intentos + 1,
                error = %s,
                estado = CASE WHEN intentos + 1 >= %s THEN 'fallido' ELSE 'pendiente' END,
                disponible_en = CASE WHEN intentos + 1 >= %s THEN disponible_en
                    ELSE now() + (LEAST(%s, power(2, intentos + 1)) || ' seconds')::interval END
            WHERE id = %s
        """, (error, max_intentos, max_intentos, tope_retroceso_seg, mensaje_id))
    conn.commit()


def _devolver_a_pendiente(conn, ids: list[int]) -> None:
    """Los mensajes de un lote que quedaron DESPUES de uno que fallo (documento
    16: orden por conversacion) vuelven a 'pendiente' de inmediato -- no se
    mandan fuera de orden, pero tampoco se quedan atorados en 'enviando' para
    siempre. Se reclaman de nuevo junto con el que fallo en la vuelta
    siguiente (o solos, si ese ya llego a 'fallido' y dejo de estorbar)."""
    if not ids:
        return
    with conn.cursor() as cur:
        cur.execute("UPDATE bandeja_salida SET estado = 'pendiente' WHERE id = ANY(%s)", (ids,))
    conn.commit()


def procesar_lote_salida(tenant_id: int, vendedor_id: int, lote: list[dict],
                          proveedor: ProveedorEnvio, conn) -> None:
    """Manda cada mensaje del lote EN ORDEN. Si uno falla, no manda los que
    siguen de esa misma conversacion -- se marca el que fallo y el resto
    vuelve a 'pendiente' (documento 16: orden por conversacion, no se manda
    "confirmado" antes que el resumen si el resumen no llego)."""
    for indice, mensaje in enumerate(lote):
        try:
            sid = proveedor.enviar(mensaje)
        except Exception as e:
            marcar_fallido_envio(conn, mensaje["id"], str(e))
            _devolver_a_pendiente(conn, [m["id"] for m in lote[indice + 1:]])
            return
        else:
            marcar_enviado(conn, mensaje["id"], sid)


def _segundos_hasta_el_proximo_disponible(conn, tope_seg: int) -> float:
    """Mismo proposito que `recepcion.py::_segundos_hasta_la_proxima_vencida`:
    cuanto falta para el proximo mensaje listo, sin pasar de `tope_seg`. Un
    mensaje con `disponible_en` NULL (listo ya) cuenta como 0 -- se trata como
    si su hora fuera ahora mismo."""
    with conn.cursor() as cur:
        cur.execute(
            "SELECT LEAST(%s, GREATEST(0, EXTRACT(EPOCH FROM (MIN(COALESCE(disponible_en, now())) - now())))) "
            "FROM bandeja_salida WHERE estado = 'pendiente'",
            (tope_seg,),
        )
        (espera,) = cur.fetchone()
    return float(espera) if espera is not None else float(tope_seg)


def escuchar_y_enviar(
    dsn: str,
    proveedor: ProveedorEnvio,
    poll_fallback_seg: int = POLL_FALLBACK_SEG,
    una_vez: bool = False,
    senal_listo: Optional[threading.Event] = None,
    detener: Optional[threading.Event] = None,
) -> None:
    """El proceso de fondo que manda lo que hay en `bandeja_salida`. Mismo
    patron, palabra por palabra, que `recepcion.py::escuchar_y_reclamar`:
    conexiones dedicadas (no del pool compartido), respaldo de sondeo porque
    NOTIFY puede perderse, reconexion con espera creciente hasta 15s, y
    `detener`/`senal_listo` para que las pruebas puedan pararlo limpio."""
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
                espera_reconexion = 1.0

                while True:
                    espera = _segundos_hasta_el_proximo_disponible(conn_trabajo, poll_fallback_seg)
                    if detener is not None:
                        espera = min(espera, 0.5)

                    next(conn_escucha.notifies(timeout=espera), None)

                    if detener is not None and detener.is_set():
                        return

                    for tenant_id, vendedor_id in destinos_con_pendientes(conn_trabajo):
                        lote = reclamar_lote_salida(conn_trabajo, tenant_id, vendedor_id)
                        if lote:
                            procesar_lote_salida(tenant_id, vendedor_id, lote, proveedor, conn_trabajo)

                    if una_vez:
                        return
        except psycopg.OperationalError:
            if una_vez:
                raise
            time.sleep(espera_reconexion)
            espera_reconexion = min(espera_reconexion * 2, TOPE_RECONEXION_SEG)


class TwilioProveedorEnvio:
    """Adaptador de Twilio (documento 16: aislado en un solo nodo, para que
    migrar a Meta Cloud API directo despues toque solo este archivo).

    Solo implementa 'texto' y 'adjunto' -- el patron exacto y ya probado en
    produccion de `app.py::send_whatsapp_message` (`client.messages.create`
    con `media_url`). 'botones', 'lista' y 'plantilla' usan la Content API de
    Twilio, que TODAVIA NO SE VERIFICA (documento 21, tarea 9, pendiente:
    "verificar en la documentacion de Twilio los limites de botones y listas...
    antes de empezar el corte 1"). Nada las produce todavia -- ningun subgrafo
    de corte 1+ existe aun -- asi que se deja el error explicito en vez de
    adivinar la forma de esa API.
    """

    def __init__(self, account_sid: str, auth_token: str, numero_desde: str):
        from twilio.rest import Client as ClienteTwilio
        self._cliente = ClienteTwilio(account_sid, auth_token)
        self._desde = self._normalizar(numero_desde)

    @staticmethod
    def _normalizar(numero: str) -> str:
        numero = numero.strip()
        if not numero.startswith("whatsapp:"):
            numero = "whatsapp:" + numero.lstrip("+")
        if not numero.startswith("whatsapp:+"):
            numero = "whatsapp:+" + numero[len("whatsapp:"):]
        return numero

    def enviar(self, mensaje: dict) -> str:
        tipo = mensaje["tipo"]
        destino = self._normalizar(mensaje["destino"])
        cuerpo = mensaje["cuerpo"] or {}
        if tipo == "texto":
            resultado = self._cliente.messages.create(
                body=cuerpo.get("texto", ""), from_=self._desde, to=destino,
            )
        elif tipo == "adjunto":
            resultado = self._cliente.messages.create(
                body=cuerpo.get("texto", ""), from_=self._desde, to=destino,
                media_url=[cuerpo["url"]],
            )
        else:
            raise NotImplementedError(
                f"tipo={tipo!r}: pendiente de la tarea 9 del corte 0 "
                "(verificar limites y forma de botones/lista/plantilla en Twilio)"
            )
        return resultado.sid
