"""El registro de ventas conversado por WhatsApp.

La idea que manda aquí: el franquiciatario vende desde su teléfono, no desde
un panel. Si para registrar una venta tuviera que abrir una página web,
simplemente no lo haría. Así que todo ocurre en la misma conversación donde
ya vive:

    vendedor → (reenvía el export de su chat con el cliente, o dicta un audio)
    bot      → "Esto entendí: ... ¿lo registro?"
    vendedor → "sí"  |  "no, fueron 3 adultos"  |  "olvídalo"
    bot      → "Listo, venta #14 registrada."

El estado entre mensajes no se guarda en ningún lado nuevo: una extracción
en estatus `pendiente` ES el estado. Si existe una, el bot está esperando
respuesta; si no existe, el siguiente mensaje se trata como material nuevo.

Corregir es barato de implementar porque una corrección no es más que
contexto adicional: se vuelve a extraer con el texto original más lo que el
vendedor acaba de decir. No hace falta un segundo contrato ni lógica que
aplique cambios campo por campo.
"""

import os

import anthropic
from pydantic import BaseModel, Field

from crm.extraction import extraer_venta

# Clasificar "sí" contra "no, fueron 3 adultos" es la tarea más simple del
# sistema y la más frecuente: una llamada por cada respuesta del vendedor.
# Es justo el caso donde el modelo barato gana — a diferencia de la
# extracción, donde un error queda guardado como una venta mal registrada.
MODELO_CLASIFICADOR = os.getenv("CRM_CLASSIFIER_MODEL", "claude-haiku-4-5")


class RespuestaVendedor(BaseModel):
    """Qué quiso decir el vendedor al responder al resumen."""

    intencion: str = Field(
        ...,
        description=(
            "'confirmar' si acepta el resumen tal cual (sí, correcto, dale, va, "
            "órale, 👍). 'corregir' si señala algún dato mal o agrega uno que "
            "faltaba. 'descartar' si dice que no lo registre o que lo olvide. "
            "'otro' si no es ninguna de las tres."
        ),
    )


def _clasificar(mensaje, client=None):
    client = client or anthropic.Anthropic()
    resp = client.messages.parse(
        model=MODELO_CLASIFICADOR,
        max_tokens=100,
        system=(
            "Clasificas la respuesta de un vendedor de viajes a un resumen de "
            "venta que le mostró el sistema. Responde solo con la intención."
        ),
        messages=[{"role": "user", "content": mensaje}],
        output_format=RespuestaVendedor,
    )
    intencion = (resp.parsed_output.intencion or "otro").strip().lower()
    return intencion if intencion in ("confirmar", "corregir", "descartar") else "otro"


def _linea(etiqueta, valor):
    return f"{etiqueta}: {valor}" if valor not in (None, "", 0, []) else None


def resumen(propuesta):
    """El resumen que ve el vendedor. Se manda todo lo que la IA encontró y
    nada de lo que no: una línea con "costo: 0" no informa, estorba."""
    p = propuesta
    partes = [
        _linea("Cliente", p.get("nombre_cliente")),
        _linea("Teléfono", p.get("telefono_cliente")),
        _linea("Destino", p.get("destino")),
    ]

    ida, vuelta = p.get("fecha_ida"), p.get("fecha_vuelta")
    if ida and vuelta:
        partes.append(f"Fechas: {ida} al {vuelta}")
    elif ida:
        partes.append(f"Fecha: {ida}")

    adultos, ninos = p.get("adultos") or 0, p.get("ninos") or 0
    if adultos or ninos:
        gente = f"{adultos} adulto{'s' if adultos != 1 else ''}"
        if ninos:
            edades = p.get("edades_ninos") or []
            detalle = f" ({', '.join(str(e) for e in edades)} años)" if edades else ""
            gente += f" y {ninos} menor{'es' if ninos != 1 else ''}{detalle}"
        partes.append(f"Viajeros: {gente}")

    partes += [
        _linea("Hotel", p.get("hotel")),
        _linea("Categoría", p.get("categoria_hotel")),
        _linea("Incluye", p.get("tipo")),
        _linea("Sale de", p.get("ciudad_salida")),
    ]

    moneda = p.get("moneda") or "MXN"
    for etiqueta, campo in (("Precio", "precio_venta"), ("Costo", "costo"),
                            ("Comisión", "comision")):
        monto = p.get(campo)
        if monto:
            partes.append(f"{etiqueta}: ${float(monto):,.0f} {moneda}")

    partes += [
        _linea("Proveedor", p.get("proveedor")),
        _linea("Estatus", p.get("estatus")),
    ]

    texto = "\n".join(x for x in partes if x)

    inciertos = p.get("campos_inciertos") or []
    if inciertos:
        texto += "\n\nNo estoy seguro de: " + ", ".join(inciertos)

    return texto


def _falta_lo_minimo(propuesta):
    """Sin cliente ni destino no hay venta que registrar: probablemente el
    vendedor mandó otra cosa."""
    return not (propuesta.get("nombre_cliente") or propuesta.get("destino"))


# ── El enrutador ────────────────────────────────────────────────────────
#
# El vendedor no tiene comandos que aprender: escribe lo que sea y el modelo
# decide qué hacer. Hoy hay una sola herramienta, registrar una venta, pero
# la forma es la que importa — agregar "consúltame mis ventas" o "mándale el
# itinerario al cliente" será agregar una herramienta, no rehacer la entrada.
#
# Dos reglas que valen más que el código:
#
#   1. Nunca preguntar lo obvio. Si llega una conversación completa, se
#      registra. Contestar "¿qué deseas hacer?" ante un export de doscientos
#      mensajes es lo que hace sentir tonto a un bot.
#   2. Cuando no puede hacer algo, lo dice como persona y en una línea. Nada
#      de un párrafo fijo idéntico para todo.

HERRAMIENTAS = [
    {
        "name": "registrar_venta",
        "description": (
            "Registra una venta a partir del texto que mandó el vendedor: una "
            "conversación con su cliente, o el dictado de los datos. Úsala "
            "siempre que el mensaje traiga información de un viaje vendido o "
            "cotizado — nombre del cliente, destino, fechas, precio. No "
            "preguntes antes de usarla: si los datos vienen en el mensaje, se "
            "registran."
        ),
        "input_schema": {
            "type": "object",
            "properties": {},
            "additionalProperties": False,
        },
    },
    {
        "name": "dar_liga_de_subida",
        "description": (
            "Devuelve una liga para que el vendedor suba el archivo del export "
            "de una conversación de WhatsApp. Úsala cuando quiera mandar un "
            "archivo, cuando su mensaje sea el nombre de un archivo que intentó "
            "compartir (termina en .zip o .txt), o cuando diga que le quiere "
            "pasar una conversación completa en vez de dictarte los datos."
        ),
        "input_schema": {
            "type": "object",
            "properties": {},
            "additionalProperties": False,
        },
    },
]

INSTRUCCIONES_ENRUTADOR = """Eres el asistente de {agencia} en WhatsApp, hablando con \
{vendedor}, que vende viajes.

Tu trabajo es entender qué necesita y actuar, no preguntarle qué quiere. Si su mensaje \
trae datos de una venta o una conversación con un cliente, registras la venta sin \
preguntar nada.

Hoy solo sabes registrar ventas. Todavía no puedes consultar las ventas ya registradas, \
ni buscar itinerarios o documentos, ni mandarle nada a un cliente — eso viene después. \
Si te pide algo de eso, dilo con naturalidad en una línea, sin disculparte de más y sin \
recitar una lista de funciones.

Nunca afirmes nada sobre lo que puedes o no puedes hacer más allá de lo anterior. Si no \
sabes si algo es posible, dilo así en vez de inventar una explicación técnica. Un \
ejemplo real de lo que NO se debe hacer: ante el nombre de un archivo, contestar "no \
puedo abrir archivos ZIP" — eso nadie te lo dijo.

Si el mensaje parece ser solo el nombre de un archivo que el vendedor intentó compartir \
—termina en .zip, .txt o similar— es que WhatsApp no entregó el archivo. Ahí usa \
`dar_liga_de_subida`: es exactamente para eso. No le pidas que escriba los datos a mano \
cuando lo que quería era mandarte un archivo.

No le ofrezcas mandar un audio: todavía no se procesan.

Escribes como se escribe por WhatsApp en México: breve y directo, sin formalidades ni \
despedidas. Nada de emojis salvo que él los use."""


def _enrutar(tenant, vendedor, texto, client=None):
    """Devuelve ("registrar", None), ("liga", None) o ("responder", texto)."""
    client = client or anthropic.Anthropic()
    resp = client.messages.create(
        model=MODELO_CLASIFICADOR,
        max_tokens=500,
        system=INSTRUCCIONES_ENRUTADOR.format(
            agencia=tenant.get("name", "la agencia"),
            vendedor=vendedor.get("nombre", "el vendedor"),
        ),
        messages=[{"role": "user", "content": texto}],
        tools=HERRAMIENTAS,
    )
    for bloque in resp.content:
        if bloque.type == "tool_use":
            if bloque.name == "registrar_venta":
                return "registrar", None
            if bloque.name == "dar_liga_de_subida":
                return "liga", None
    respuesta = next((b.text for b in resp.content if b.type == "text"), "")
    return "responder", respuesta.strip()


def manejar_mensaje(tenant, vendedor, texto, origen="export", db=None,
                    client=None, viene_de_adjunto=False):
    """Procesa un mensaje del vendedor y devuelve lo que hay que contestarle.

    `db` se recibe por parámetro en vez de importarse para que esto se pueda
    probar sin base de datos.
    """
    if db is None:
        import db as db_
        db = db_

    tenant_id = tenant["id"]
    vendedor_id = vendedor["id"]
    texto = (texto or "").strip()

    pendientes = db.listar_extracciones(tenant_id, "pendiente", limite=1)
    pendiente = pendientes[0] if pendientes else None

    # ── Hay algo esperando confirmación: esto es una respuesta ──
    if pendiente:
        intencion = _clasificar(texto, client=client)

        if intencion == "confirmar":
            # Se confirma el borrador si hubo correcciones, y la propuesta
            # original si el vendedor aceptó a la primera.
            vigente = pendiente.get("confirmado") or pendiente["propuesta"] or {}
            venta_id = db.confirmar_extraccion(pendiente["id"], tenant_id, vigente)
            return f"Listo, quedó registrada como venta #{venta_id}."

        if intencion == "descartar":
            db.descartar_extraccion(pendiente["id"], tenant_id)
            return "Va, no la registro."

        if intencion == "corregir":
            # Una corrección es contexto adicional, no un caso aparte: se
            # vuelve a extraer con el texto original más lo que acaba de
            # decir. Así la corrección puede ser tan libre como quiera
            # ("no, son 3 adultos y el vuelo sale de Monterrey").
            completo = db.get_extraccion(pendiente["id"], tenant_id)
            texto_ampliado = (
                f"{completo['texto_original']}\n\n"
                f"[Corrección del vendedor, tiene prioridad sobre lo anterior. "
                f"Cambia SOLO lo que menciona y conserva el resto tal cual]: {texto}"
            )
            venta, modelo = extraer_venta(
                texto_ampliado, origen=completo.get("origen", "export"), client=client
            )
            nueva = venta.model_dump(mode="json")
            # Va al borrador, no encima de la propuesta: lo que la IA dijo
            # primero es lo que después permite medirla.
            db.guardar_borrador(pendiente["id"], tenant_id, nueva)
            return f"Corregido:\n\n{resumen(nueva)}\n\n¿Así sí lo registro?"

        return (
            f"{resumen(pendiente.get('confirmado') or pendiente['propuesta'] or {})}\n\n"
            "¿Lo registro así? Contéstame *sí*, dime qué está mal, o *olvídalo* "
            "para descartarlo."
        )

    # ── No hay nada pendiente: el mensaje es material nuevo ──
    #
    # Un adjunto no pasa por el enrutador: compartirle un archivo al bot solo
    # puede significar una cosa. Se ahorra la llamada y la espera.
    if not viene_de_adjunto:
        accion, respuesta = _enrutar(tenant, vendedor, texto, client=client)

        if accion == "liga":
            # WhatsApp no entrega archivos .zip ni .txt, así que el export
            # reenviado nunca llega. El navegador sí los acepta: se le manda
            # una liga firmada y el archivo viaja por ahí. Ver crm/subida.py.
            from crm.subida import liga_de_subida
            return (
                "Mándamelo por aquí y lo leo:\n"
                f"{liga_de_subida(tenant_id, vendedor_id)}\n\n"
                "Sirve el .zip tal cual, no hace falta abrirlo. Te contesto "
                "por acá con lo que entienda."
            )

        if accion == "responder":
            return respuesta or (
                "No le entendí. Mándame la conversación con tu cliente y la "
                "registro."
            )

    venta, modelo = extraer_venta(texto, origen=origen, client=client)
    propuesta = venta.model_dump(mode="json")
    if _falta_lo_minimo(propuesta):
        return (
            "Leí el mensaje pero no encontré de qué venta se trata. Me falta "
            "al menos quién es el cliente o a dónde viaja."
        )

    db.crear_extraccion(tenant_id, texto, origen, propuesta, modelo,
                        vendedor_id=vendedor_id)
    return f"Esto entendí:\n\n{resumen(propuesta)}\n\n¿Lo registro así?"


def manejar_archivo(tenant, vendedor, datos, nombre, content_type="", db=None,
                    client=None):
    """Procesa un archivo que mandó el vendedor y devuelve qué contestarle.

    Lo llaman los dos caminos por los que puede entrar un archivo: el adjunto
    de WhatsApp (hoy solo PDF, que es el único tipo que la plataforma
    entrega) y la subida por navegador (cualquier cosa, incluido el .zip del
    export).

    Un PDF se guarda y se le manda al modelo tal cual. Un export se lee para
    sacar el texto y no se guarda: es la conversación de un cliente, dato
    personal sin valor documental. Un PDF sí se conserva, porque un voucher o
    una cotización son justo lo que después se le reenvía al cliente.
    """
    if db is None:
        import db as db_
        db = db_
    from crm import almacen
    from crm.media import es_pdf, texto_desde_bytes

    tenant_id = tenant["id"]
    vendedor_id = vendedor["id"]

    if es_pdf(content_type, datos):
        ruta = almacen.guardar(tenant_id, nombre or "documento.pdf", datos)
        venta, modelo = extraer_venta(origen="pdf", pdf=datos, client=client)
        propuesta = venta.model_dump(mode="json")
        if _falta_lo_minimo(propuesta):
            almacen.borrar(ruta)
            return ("Leí el PDF pero no encontré de qué venta se trata. "
                    "Cuéntame los datos y lo registro.")
        db.crear_extraccion(
            tenant_id, f"[PDF] {nombre}", "pdf", propuesta, modelo,
            vendedor_id=vendedor_id, archivo_path=ruta, archivo_nombre=nombre,
        )
        return (f"Leí el PDF. Esto entendí:\n\n{resumen(propuesta)}\n\n"
                "¿Lo registro así? El archivo se guarda junto con la venta.")

    texto = texto_desde_bytes(datos, content_type)
    venta, modelo = extraer_venta(texto, origen="export", client=client)
    propuesta = venta.model_dump(mode="json")
    if _falta_lo_minimo(propuesta):
        return ("Leí la conversación pero no encontré de qué venta se trata. "
                "Cuéntame los datos y lo registro.")
    db.crear_extraccion(tenant_id, texto, "export", propuesta, modelo,
                        vendedor_id=vendedor_id)
    return (f"Ya leí la conversación. Esto entendí:\n\n{resumen(propuesta)}\n\n"
            "¿Lo registro así?")
