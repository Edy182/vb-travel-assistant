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
from datetime import date

import anthropic
from pydantic import BaseModel, Field

from crm.extraction import extraer_venta

# Clasificar "sí" contra "no, fueron 3 adultos" es la tarea más simple del
# sistema y la más frecuente: una llamada por cada respuesta del vendedor.
# Es justo el caso donde el modelo barato gana — a diferencia de la
# extracción, donde un error queda guardado como una venta mal registrada.
MODELO_CLASIFICADOR = os.getenv("CRM_CLASSIFIER_MODEL", "claude-haiku-4-5")

# Debajo de esto no vale la pena gastar una extracción: son saludos, gracias
# y demás. Un dictado de venta más corto que esto no alcanza a traer ni
# cliente ni destino.
MINIMO_UTIL = 25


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


AYUDA = (
    "Para registrar una venta, mándame el export de tu conversación con el "
    "cliente, o un audio contándome los datos: quién es, a dónde va, fechas, "
    "cuántos viajan y en cuánto quedó."
)


def manejar_mensaje(tenant, vendedor, texto, origen="export", db=None, client=None):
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
    if len(texto) < MINIMO_UTIL:
        return AYUDA

    venta, modelo = extraer_venta(texto, origen=origen, client=client)
    propuesta = venta.model_dump(mode="json")
    if _falta_lo_minimo(propuesta):
        return AYUDA

    db.crear_extraccion(tenant_id, texto, origen, propuesta, modelo,
                        vendedor_id=vendedor_id)
    return f"Esto entendí:\n\n{resumen(propuesta)}\n\n¿Lo registro así?"
