# -*- coding: utf-8 -*-
"""Cuánto cuesta cada cosa que hace el bot, anotado en la base.

Hasta ahora el costo se estimaba: se miraba el tamaño del material, se
multiplicaba por el precio del modelo y salía "unos dos dólares al mes por
franquicia". Sirve para una conversación y no sirve para nada más — no
aguanta una decisión de precio, ni contestar "¿cuál franquicia me está
costando de más?", ni notar que un cambio de prompt duplicó el gasto.

Aquí se anota lo que la API cobró de verdad: los tokens que devuelve cada
respuesta, el modelo, la operación y el momento. De ahí salen el costo por
venta, por usuario, por franquicia y por día, que son las preguntas que
importan cuando hay que ponerle precio a la suscripción.

**Por qué no se pasa el tenant por parámetro.** Las llamadas al modelo viven
repartidas en cinco archivos y nueve funciones, y ninguna necesita saber de
quién es la venta para hacer su trabajo. Meterles un argumento solo para
contabilidad ensucia nueve firmas y se olvida en la décima. En vez de eso el
tenant se pone una vez al empezar a atender el mensaje y se lee al anotar;
`ContextVar` lo mantiene separado entre hilos, que importa porque gunicorn
atiende varios mensajes a la vez.

    with gasto.de(tenant_id, vendedor_id):
        ...todo lo que llame al modelo...
"""
import os

# Dólares por millón de tokens, entrada y salida. Si un modelo no está aquí
# el gasto se anota con costo 0 y el modelo queda escrito: es preferible
# perder el importe de una llamada a perder el registro de que ocurrió.
PRECIOS = {
    "claude-opus-5-5": (4.0, 20.0),
    "claude-opus-5": (5.0, 25.0),
    "claude-sonnet-5": (2.0, 10.0),
    "claude-haiku-4-5": (1.0, 5.0),
}

ACTIVO = os.getenv("CRM_REGISTRAR_GASTO", "1") != "0"

# Lo que lleva gastado ESTE proceso, contando todas las llamadas al modelo y
# no solo las que se anotan en la base. Existe para que una corrida de
# pruebas pueda frenarse sola.
#
# El runner sumaba únicamente el modelo del turno; el enrutador, el
# clasificador, la extracción y las consultas no aparecían. Un tope que
# cuenta una de cinco llamadas no topa nada, y aquí pasan las cinco.
ACUMULADO = {"usd": 0.0, "llamadas": 0}

# Dólares a partir de los cuales se corta. `None` es lo normal: en
# producción nadie quiere que el bot deje de contestar por un presupuesto.
TOPE_USD = None


class TopeExcedido(RuntimeError):
    """Se llegó al límite de gasto que pidió quien lanzó la corrida."""


def poner_tope(usd):
    """Corta la corrida al pasar de ese gasto. Solo para pruebas."""
    global TOPE_USD
    TOPE_USD = usd
    ACUMULADO["usd"] = 0.0
    ACUMULADO["llamadas"] = 0


def costo(modelo, entrada, salida, cache_lectura=0):
    """Dólares de una llamada. Lo leído de caché va a una décima parte."""
    ent, sal = PRECIOS.get(modelo, (0.0, 0.0))
    return (entrada * ent + salida * sal + cache_lectura * ent * 0.1) / 1e6


def huella(prompt):
    """Ocho caracteres que identifican una versión de prompt.

    No guarda el prompt —serían miles de tokens por llamada— sino su huella.
    Para saber qué decía basta buscar ese hash en el historial de git.
    """
    import hashlib
    return hashlib.sha256((prompt or "").encode("utf-8")).hexdigest()[:8]


def anotar(operacion, modelo, uso, referencia=None, prompt=None):
    """Guarda lo que costó una llamada. Nunca rompe lo que está haciendo.

    `uso` es el `response.usage` que devuelve el SDK. Si algo falla al
    anotar se imprime y se sigue: perder una línea de contabilidad no puede
    costarle a un usuario su venta.
    """
    if uso is None:
        return

    # La cuenta va PRIMERO y fuera del try: si se anota en la base o no es
    # otra decisión, pero el gasto ocurrió de todas formas y el tope tiene
    # que enterarse. Antes esto vivía después del `if not ACTIVO`, que es
    # justo como lo corren las pruebas — o sea que no contaba nada.
    entrada = getattr(uso, "input_tokens", 0) or 0
    salida = getattr(uso, "output_tokens", 0) or 0
    cache = getattr(uso, "cache_read_input_tokens", 0) or 0
    ACUMULADO["usd"] += costo(modelo, entrada, salida, cache)
    ACUMULADO["llamadas"] += 1
    if TOPE_USD is not None and ACUMULADO["usd"] >= TOPE_USD:
        raise TopeExcedido(
            f"${ACUMULADO['usd']:.2f} en {ACUMULADO['llamadas']} llamadas; "
            f"el tope era ${TOPE_USD:.2f}")

    if not ACTIVO:
        return
    try:
        import db

        from crm import traza
        traza_id, tenant_id, vendedor_id = traza.actual()
        db.registrar_gasto(
            tenant_id=tenant_id, vendedor_id=vendedor_id,
            operacion=operacion, modelo=modelo,
            entrada=entrada, salida=salida, cache_lectura=cache,
            costo_usd=costo(modelo, entrada, salida, cache),
            referencia=referencia, traza_id=traza_id,
            prompt_hash=huella(prompt) if prompt else None,
        )
    except Exception as e:
        print(f"CRM gasto: {e}", flush=True)
