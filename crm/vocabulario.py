# -*- coding: utf-8 -*-
"""Lo que significa cada cosa en este negocio, escrito una sola vez.

Los mismos dieciocho campos estaban declarados tres veces —el contrato de
extracción, las herramientas del turno y las de consulta— y cada copia se
desincronizaba por su cuenta. El síntoma: el bot le ofreció a Edgar dejar una
venta como "confirmada" o "pendiente", dos estatus que no existen. Los buenos
estaban escritos, pero en el contrato de extracción, y nadie se los había
dicho a la herramienta de edición.

Eso no se arregla usando el mismo modelo en todos lados: los modelos no
comparten nada entre llamadas aunque sean el mismo, cada pieza manda su
propio prompt y arranca en blanco. Se arregla teniendo una sola fuente.

Aquí vive esa fuente. `VentaExtraida` sigue siendo el contrato —es lo que la
API obliga al modelo a devolver— y de su esquema se derivan las herramientas,
así que una descripción de campo escrita una vez llega a las tres.
"""

# Los tres estados que puede tener una venta. Como tupla y no como texto
# suelto para que el esquema de las herramientas los pueda declarar como
# `enum`: una instrucción se puede ignorar, un enum no.
ESTATUS = ("cotizada", "vendida", "cancelada")

ESTATUS_DESC = ("'cotizada' si solo se pasó precio; 'vendida' si ya apartó o "
                "pagó; 'cancelada' si se cayó.")

# Por qué se cayó una venta. Con opciones y no texto libre porque "¿por qué
# se me caen las ventas?" es una pregunta que un dueño de agencia hace, y sin
# valores contables no se puede contestar: en prosa cada quien la escribe
# distinta y no hay nada que agrupar.
#
# El texto libre sigue existiendo al lado, para el matiz que ninguna opción
# recoge.
MOTIVOS_CANCELACION = (
    "el cliente se arrepintió",
    # La más común en una agencia que vende por WhatsApp, y faltaba: la
    # primera cancelación real cayó en "otro" porque el cliente dejó de
    # contestar y eso no es ninguna de las otras. No es arrepentirse —nunca
    # dijo que no— ni es no pagar, porque nunca llegó a apartar.
    "el cliente ya no respondió",
    "no hubo disponibilidad",
    "el cliente no pagó",
    "se encontró mejor precio en otro lado",
    # Distinto de todos los anteriores: ese cliente no se perdió, se movió.
    # Contarlo junto con los que se arrepintieron haría ver la conversión
    # peor de lo que es y escondería una venta que probablemente vuelve.
    "el viaje se pospuso",
    "error de captura",
    "otro",
)

# Cómo se escribe para WhatsApp. Va en todos los prompts que redactan para el
# usuario, porque el doble asterisco de Markdown sale literal y se ve mal.
FORMATO_WHATSAPP = (
    "Esto se lee en WhatsApp, no en una página web. Para resaltar algo se usa "
    "UN asterisco: *866803340000*. Dos asteriscos salen literales. Nada de "
    "encabezados, viñetas ni tablas."
)


def campos_de_venta(solo=None, omitir=None):
    """Las propiedades JSON-Schema de los campos de una venta.

    Se sacan de `VentaExtraida`, que es donde las definiciones están escritas
    de verdad: qué significa `proveedor`, que el precio se copia y no se
    calcula, que el destino es una ciudad y no un hotel. Derivarlas en vez de
    copiarlas es lo que impide que una herramienta se quede con la versión de
    hace tres semanas.

    `solo` limita a esos campos; `omitir` los quita.
    """
    from crm.extraction import VentaExtraida

    esquema = VentaExtraida.model_json_schema()
    props = {}
    for nombre, definicion in (esquema.get("properties") or {}).items():
        if nombre == "campos_inciertos":
            continue
        if solo is not None and nombre not in solo:
            continue
        if omitir and nombre in omitir:
            continue
        limpio = {k: v for k, v in definicion.items()
                  if k in ("type", "description", "items")}
        # Pydantic escribe los opcionales como anyOf; la herramienta quiere
        # un tipo simple, y cuál es se deduce del esquema sin adivinar.
        if "type" not in limpio:
            for rama in definicion.get("anyOf", []):
                if rama.get("type") and rama["type"] != "null":
                    limpio["type"] = rama["type"]
                    break
        if nombre == "estatus":
            limpio["enum"] = list(ESTATUS)
            limpio["description"] = ESTATUS_DESC
        props[nombre] = limpio or {"type": "string"}
    return props
