# -*- coding: utf-8 -*-
"""Conteo de mensajes y costo de Twilio por franquicia (documento 21, corte 0,
tarea 10). Junto con `gasto.py` (tarea 6): las dos responden "cuánto cuesta
correr esta franquicia" -- una para el modelo, esta para el canal.

Twilio cobra $0.005 USD por mensaje de WhatsApp, ENTRANTE O SALIENTE, además
de las tarifas de Meta, incluso dentro de la ventana de 24h -- fuente oficial
(`twilio.com/en-us/whatsapp/pricing`), ya verificada y citada en el documento
22. No se agrega ninguna columna de costo por fila: a diferencia de
`gasto_llm` (el costo de un modelo varía por tokens), el cargo de Twilio es
la MISMA cifra fija por mensaje -- basta con contar filas y multiplicar al
leer, no hay nada que perder por no guardarlo.

`bandeja_entrada` se cuenta completa: la idempotencia por `sid` ya garantiza
que no hay filas de más. `bandeja_salida` solo cuenta lo que de verdad se
mandó (`estado = 'enviado'`, fecha de `enviado_at`) -- un mensaje que se
quedó en 'pendiente' o 'fallido' nunca le costó nada a nadie en Twilio.

Nada de este archivo importa `langgraph` ni `langchain`.
"""
from __future__ import annotations

from staff_bot_v2 import gasto

PRECIO_TWILIO_USD_POR_MENSAJE = 0.005  # verificado 28-sep-2026, documento 22


def mensajes_hoy(conn, tenant_id: int) -> tuple[int, int]:
    """(entrantes, salientes) del día de calendario DE LA FRANQUICIA -- mismo
    criterio de zona horaria que `gasto.py` (documento 30)."""
    with conn.cursor() as cur:
        cur.execute("""
            SELECT
                (SELECT count(*) FROM bandeja_entrada be JOIN tenants te ON te.id = be.tenant_id
                 WHERE be.tenant_id = %s
                   AND (be.created_at AT TIME ZONE te.zona_horaria)::date
                     = (now() AT TIME ZONE te.zona_horaria)::date),
                (SELECT count(*) FROM bandeja_salida bs JOIN tenants te ON te.id = bs.tenant_id
                 WHERE bs.tenant_id = %s AND bs.estado = 'enviado'
                   AND (bs.enviado_at AT TIME ZONE te.zona_horaria)::date
                     = (now() AT TIME ZONE te.zona_horaria)::date)
        """, (tenant_id, tenant_id))
        return cur.fetchone()


def mensajes_mes(conn, tenant_id: int) -> tuple[int, int]:
    with conn.cursor() as cur:
        cur.execute("""
            SELECT
                (SELECT count(*) FROM bandeja_entrada be JOIN tenants te ON te.id = be.tenant_id
                 WHERE be.tenant_id = %s
                   AND date_trunc('month', be.created_at AT TIME ZONE te.zona_horaria)
                     = date_trunc('month', now() AT TIME ZONE te.zona_horaria)),
                (SELECT count(*) FROM bandeja_salida bs JOIN tenants te ON te.id = bs.tenant_id
                 WHERE bs.tenant_id = %s AND bs.estado = 'enviado'
                   AND date_trunc('month', bs.enviado_at AT TIME ZONE te.zona_horaria)
                     = date_trunc('month', now() AT TIME ZONE te.zona_horaria))
        """, (tenant_id, tenant_id))
        return cur.fetchone()


def costo_twilio_hoy(conn, tenant_id: int) -> float:
    entrantes, salientes = mensajes_hoy(conn, tenant_id)
    return (entrantes + salientes) * PRECIO_TWILIO_USD_POR_MENSAJE


def costo_twilio_mes(conn, tenant_id: int) -> float:
    entrantes, salientes = mensajes_mes(conn, tenant_id)
    return (entrantes + salientes) * PRECIO_TWILIO_USD_POR_MENSAJE


def resumen_gasto_hoy(conn, tenant_id: int) -> dict:
    """Junta el gasto de modelo (documento 30) y el de Twilio en un solo
    lugar -- "contar mensajes... junto con gasto_llm" (documento 21, tarea
    10). No es una tabla nueva: se calcula al leer, de las mismas fuentes."""
    entrantes, salientes = mensajes_hoy(conn, tenant_id)
    costo_twilio = (entrantes + salientes) * PRECIO_TWILIO_USD_POR_MENSAJE
    costo_llm = gasto.gasto_hoy(conn, tenant_id)
    return {
        "mensajes_entrantes": entrantes,
        "mensajes_salientes": salientes,
        "costo_twilio_usd": costo_twilio,
        "costo_llm_usd": costo_llm,
        "costo_total_usd": costo_twilio + costo_llm,
    }


def resumen_gasto_mes(conn, tenant_id: int) -> dict:
    entrantes, salientes = mensajes_mes(conn, tenant_id)
    costo_twilio = (entrantes + salientes) * PRECIO_TWILIO_USD_POR_MENSAJE
    costo_llm = gasto.gasto_mes(conn, tenant_id)
    return {
        "mensajes_entrantes": entrantes,
        "mensajes_salientes": salientes,
        "costo_twilio_usd": costo_twilio,
        "costo_llm_usd": costo_llm,
        "costo_total_usd": costo_twilio + costo_llm,
    }
