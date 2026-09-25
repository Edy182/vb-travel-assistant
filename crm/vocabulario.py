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
# Etiquetas y no frases. "El cliente no respondió" invita justo la pregunta
# que una categoría no debe abrir —¿a quién, por dónde, cuándo?— y para el
# número que importa da igual: si te dejaron en visto por WhatsApp o no
# contestaron el teléfono, el cliente se enfrió igual. El canal, si algún
# día hace falta, es otro campo.
#
# El texto libre sigue existiendo al lado, para el matiz que ninguna
# etiqueta recoge.
MOTIVOS_CANCELACION = (
    "Desistió",
    # La más común en una agencia que vende por WhatsApp, y faltaba: la
    # primera cancelación real cayó en "Otro" porque el cliente dejó de
    # contestar. No es desistir —nunca dijo que no— ni es falta de pago,
    # porque nunca llegó a apartar.
    "Sin respuesta",
    "Sin disponibilidad",
    "Falta de pago",
    "Mejor precio afuera",
    # Distinto de todos los anteriores: ese cliente no se perdió, se movió.
    # Contarlo junto con los que desistieron hace ver la conversión peor de
    # lo que es y esconde una venta que probablemente vuelve.
    "Pospuesto",
    "Error de captura",
    "Otro",
)

# La cancelación que no es una venta perdida: el renglón nunca debió existir
# —un duplicado, un dedazo, algo que el bot leyó mal—. Queda escrita aquí
# porque los reportes la tienen que excluir de sus cuentas y compararla con
# el texto suelto sería esperar a que alguien cambie una tilde.
MOTIVO_ERROR_CAPTURA = "Error de captura"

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


def motivos_numerados():
    """Las opciones de cancelación como se las enseñamos al usuario.

    Numeradas porque contestar "2" no deja margen de error, y porque a la
    tercera vez que alguien ve la lista empieza a decir "sin respuesta"
    solo: la lista enseña el vocabulario sin capacitación.

    En una línea y con puntos medios porque esto se lee en WhatsApp, donde
    ocho renglones son una pared. Botones no se puede — la plataforma
    permite tres y aquí son ocho.

    Se arma de `MOTIVOS_CANCELACION`, así que agregar una novena la hace
    aparecer sola.
    """
    return " · ".join(f"{i} {m}" for i, m in enumerate(MOTIVOS_CANCELACION, 1))


def motivo_por_numero(texto):
    """El motivo que eligió, si contestó con un número.

    Devuelve None si contestó otra cosa — ahí le toca al modelo entender sus
    palabras, que para eso el `enum` de la herramienta lo obliga a caer en
    una de las ocho.
    """
    limpio = (texto or "").strip().strip(".)-")
    if not limpio.isdigit():
        return None
    i = int(limpio)
    return MOTIVOS_CANCELACION[i - 1] if 1 <= i <= len(MOTIVOS_CANCELACION) else None
