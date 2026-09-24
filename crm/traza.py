# -*- coding: utf-8 -*-
"""Qué pasó en un turno, paso por paso.

Cada vez que algo falló hubo que reconstruirlo a mano: abrir el historial de
Twilio, buscar la hora, cruzarla con filas de `extracciones`, adivinar qué
rama del código se había tomado. Media hora por bug, y encima adivinando —
así se diagnosticó mal dos veces.

Con veinte franquicias eso no se sostiene. La literatura de observabilidad lo
dice sin rodeos: hay que poder trazar cada petición desde el primer prompt
hasta la respuesta final, con los pasos anidados, o no se sabe dónde empiezan
los fallos.

Esto es la versión mínima que contesta la pregunta que importa: *¿qué hizo el
bot con este mensaje y por qué?* Un identificador por turno, y cada paso
—mensaje que entra, llamada al modelo, herramienta que se ejecuta, respuesta
que sale— colgado de él. Se lee con:

    railway ssh python scripts/traza_crm.py --ultima

**Es también el contexto de la petición.** Antes el tenant y el vendedor
vivían en `crm/gasto.py` por su cuenta; ahora hay uno solo. Tener dos
contextos paralelos para la misma petición es justo el error que acabamos de
arreglar en la conversación, y no tiene sentido repetirlo aquí.
"""
import contextvars
import os
import uuid
from contextlib import contextmanager

ACTIVO = os.getenv("CRM_TRAZAR", "1") != "0"

# (traza_id, tenant_id, vendedor_id). Uno solo para toda la petición, y
# `ContextVar` porque gunicorn atiende varios mensajes a la vez y cada uno
# tiene que ver el suyo.
_ctx = contextvars.ContextVar("traza_ctx", default=(None, None, None))


def actual():
    """(traza_id, tenant_id, vendedor_id) de la petición en curso."""
    return _ctx.get()


@contextmanager
def abrir(tenant_id, vendedor_id=None, mensaje=""):
    """Empieza un turno. Todo lo de adentro queda colgado de él."""
    ficha = _ctx.set((uuid.uuid4().hex[:12], tenant_id, vendedor_id))
    try:
        paso("mensaje", texto=mensaje)
        yield _ctx.get()[0]
    finally:
        _ctx.reset(ficha)


def paso(tipo, **detalle):
    """Anota un paso. Nunca rompe lo que está haciendo.

    Perder una línea de traza no puede costarle a un vendedor su venta, así
    que cualquier fallo aquí se imprime y se sigue.
    """
    if not ACTIVO:
        return
    traza_id, tenant_id, vendedor_id = _ctx.get()
    if not traza_id:
        return
    try:
        import db
        db.registrar_paso(traza_id, tenant_id, vendedor_id, tipo, detalle)
    except Exception as e:
        print(f"CRM traza: {e}", flush=True)
