# -*- coding: utf-8 -*-
"""Consultar, editar y cancelar ventas ya registradas, conversando.

El turno de confirmación (`crm/turno.py`) decide de una sola vez: ve la venta
pendiente y el mensaje, y elige. Aquí no se puede, y la diferencia es de
fondo: para contestar "¿a qué hora sale el vuelo de Javier?" hay que ir a
buscar a Javier primero, y hasta que no se sabe qué salió el modelo no tiene
con qué contestar.

Por eso esto es un ciclo corto —pide, buscamos, decide— y no una llamada. Con
tope de vueltas, porque un ciclo sin límite es la forma más fácil de gastar
dinero sin darse cuenta.

Lo que el modelo NO hace es escribir. Él dice "cambia el precio de la venta
7 a 47,500" y esta capa comprueba que esa venta sea de esa franquicia y que
ese usuario pueda tocarla. Los permisos no son una opinión que el modelo
deba tener distinta cada vez.
"""
import json
import os

import anthropic

from crm.vocabulario import (FORMATO_WHATSAPP, MOTIVOS_CANCELACION,
                             campos_de_venta, motivo_por_numero,
                             motivos_numerados)

MODELO = os.getenv("CRM_CONSULTA_MODEL", "claude-opus-5-5")

# Cuántas veces puede pedir herramientas en un mismo mensaje. Dos alcanzan
# para el caso normal —buscar y contestar— y la tercera es para cuando la
# primera búsqueda no encontró y prueba con otras palabras. Más que eso es
# que se atoró, y seguir cuesta dinero sin acercarse.
VUELTAS = 3

HERRAMIENTAS = [
    {
        "name": "buscar_ventas",
        "description": (
            "Busca ventas ya registradas de esta agencia. El texto es lo que "
            "el usuario usaría para reconocerlas: el nombre del cliente, el "
            "destino, el hotel, el proveedor, el número de reserva o el "
            "folio. Sin texto devuelve las últimas registradas. Si lo que "
            "buscas no aparece, prueba con menos palabras: solo el apellido, "
            "solo el destino."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "texto": {"type": "string",
                          "description": "Qué buscar. Vacío para las últimas."},
            },
        },
    },
    {
        "name": "editar_venta",
        "description": (
            "Cambia datos de una venta ya registrada. `venta_id` viene de "
            "`buscar_ventas`, nunca lo inventes. Manda solo los campos que "
            "el usuario está cambiando. Si no sabes con certeza cuál de "
            "varias ventas es, NO llames a esto: pregúntale cuál."
        ),
        "input_schema": {
            "type": "object",
            "properties": dict(
                {"venta_id": {"type": "integer"}},
                # Derivados del contrato de extracción, no copiados: una
                # descripción escrita una vez llega a las tres herramientas.
                # Copiarlos es lo que hizo que esta ofreciera "confirmada" y
                # "pendiente", dos estatus que no existen.
                # `nombre_cliente` y `telefono_cliente` SÍ entran, aunque
                # no vivan en la tabla `ventas`: una venta que salió de un
                # voucher sin nombre queda con "Sin nombre", y sin esto el
                # bot solo podía anotar el nombre bueno en las notas.
                **campos_de_venta(omitir={"tipo_documento"}),
            ),
            "required": ["venta_id"],
        },
    },
    {
        "name": "registrar_abono",
        "description": (
            "Anota un pago que el CLIENTE le hizo a la agencia por una venta "
            "ya registrada: el anticipo, un abono, la liquidación. Úsalo "
            "cuando diga cosas como \"Norma abonó 5 mil\", \"ya me "
            "liquidaron la de Cancún\" o \"dejó 10,000 de anticipo\". "
            "Después de anotarlo dile cuánto le falta al cliente, que es lo "
            "que va a querer saber. Esto NO es la comisión que la agencia "
            "cobra del mayorista: eso es otra cosa y todavía no se registra."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "venta_id": {"type": "integer"},
                "monto": {
                    "type": "number",
                    "description": ("Cuánto pagó, sin símbolos ni "
                                    "separadores: \"5 mil\" son 5000."),
                },
                "fecha": {
                    "type": "string",
                    "description": ("Cuándo pagó, AAAA-MM-DD. Si no lo dice, "
                                    "no lo pongas: se asume hoy."),
                },
                "nota": {
                    "type": "string",
                    "description": ("Cómo pagó, si lo menciona: "
                                    "transferencia, efectivo, tarjeta."),
                },
            },
            "required": ["venta_id", "monto"],
        },
    },
    {
        "name": "cancelar_venta",
        "description": (
            "Marca una venta como cancelada. No la borra — sigue visible y "
            "se puede revertir. Úsalo cuando el usuario dice que una venta "
            "se cayó, se canceló o el cliente ya no viaja. Si te pide "
            "borrarla, cancélala y díselo así."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "venta_id": {"type": "integer"},
                "motivo": {
                    "type": "string",
                    "enum": list(MOTIVOS_CANCELACION),
                    "description": ("Por qué se cayó. Si no lo dijo, "
                                    "PREGÚNTASELO antes de cancelar: es una "
                                    "sola pregunta y es el único momento en "
                                    "que tiene la razón en la cabeza. Lo que "
                                    "no se puede es inventarlo."),
                },
                "detalle": {
                    "type": "string",
                    "description": ("Lo que dijo, en sus palabras. Si eliges "
                                    "`motivo: otro`, esto es OBLIGATORIO: "
                                    "'otro' sin detalle no significa nada y "
                                    "las palabras ya no se recuperan."),
                },
            },
            "required": ["venta_id"],
        },
    },
]

INSTRUCCIONES = """Eres el asistente de {agencia} en WhatsApp, hablando con \
{vendedor}. Te está preguntando por ventas que ya están registradas, o pidiendo \
cambiar alguna.

Cómo trabajas:

1. Para contestar cualquier cosa sobre una venta, búscala primero. Nunca contestes \
de memoria ni inventes un dato: si no lo encontraste, dilo.

2. Si la búsqueda trae varias y no es evidente cuál quiere, pregúntale — con datos \
que él reconozca, como el cliente y el destino, no con el número de folio. Si trae \
una sola y encaja, esa es.

3. Si no encuentras nada, prueba con menos palabras antes de rendirte. "la venta de \
Javier Duarte a Cancún" puede no traer nada y "Javier" sí.

4. Cuando te pida cambiar algo, cámbialo con `editar_venta`. Si te pide borrar una \
venta, usa `cancelar_venta` y dile que quedó cancelada y no borrada, sin explicarle \
por qué.

   Una venta solo puede estar *cotizada*, *vendida* o *cancelada*. No existen otros \
estatus: no le ofrezcas ninguno que no sea uno de esos tres. Si te pide reactivar una \
cancelada y no sabes si llegó a venderse, pregúntale si la deja cotizada o vendida, \
con esas dos palabras.

5. Contesta lo que te preguntaron y nada más. Las notas de una venta son contexto para ti; no las recites ni las ofrezcas salvo que él pregunte por ellas. Tampoco le propongas tareas que no pidió.

6. Contesta como si supieras el dato, no como un sistema: "Javier sale el 15 de \
septiembre a Tokio" y no "resultado de la consulta". Fechas en lenguaje natural. \
Una o dos frases.

7. {formato}

{tono}

Fecha de hoy: {hoy}."""


def _resumen_venta(v):
    """La venta en lo que cabe en una línea, como se la diría a alguien."""
    return {
        "venta_id": v["id"],
        "folio": v.get("folio"),
        "cliente": v.get("cliente_nombre"),
        "telefono": v.get("cliente_telefono"),
        "destino": v.get("destino"),
        "fecha_ida": str(v.get("fecha_ida") or ""),
        "fecha_vuelta": str(v.get("fecha_vuelta") or ""),
        "adultos": v.get("adultos"),
        "ninos": v.get("ninos"),
        "hotel": v.get("hotel"),
        "ciudad_salida": v.get("ciudad_salida"),
        "precio": float(v["precio_venta"]) if v.get("precio_venta") else None,
        "comision": float(v["comision"]) if v.get("comision") else None,
        "moneda": v.get("moneda"),
        "proveedor": v.get("proveedor"),
        "numero_reserva": v.get("numero_reserva"),
        "estatus": v.get("estatus"),
        "notas": v.get("notas"),
        "vendedor": v.get("vendedor_nombre"),
        # El saldo va en el resumen y no en una herramienta aparte: "¿cuánto
        # debe Norma?" tiene que contestarse con la búsqueda que ya se hizo,
        # no con una segunda vuelta que cuesta otra llamada.
        "abonado": float(v.get("abonado") or 0),
        "restante": (float(v["precio_venta"]) - float(v.get("abonado") or 0)
                     if v.get("precio_venta") else None),
        "fecha_limite_pago": str(v.get("fecha_limite_pago") or ""),
        "registrada": str(v.get("created_at") or "")[:10],
    }


def atender(mensaje, tenant, vendedor, db, ultimo="", tono="", hoy="",
            client=None):
    """Contesta una pregunta sobre ventas registradas, o hace un cambio.

    Devuelve `(texto, hubo_cambios)`. El texto es lo que se le manda al
    usuario; `hubo_cambios` dice si se tocó la base, para que quien llama
    decida si vale la pena avisar de algo más.
    """
    client = client or anthropic.Anthropic()
    from crm import gasto

    sistema = INSTRUCCIONES.format(
        agencia=tenant.get("name") or "la agencia",
        vendedor=vendedor.get("nombre") or "el usuario",
        tono=tono, hoy=hoy, formato=FORMATO_WHATSAPP,
    )
    # Lo último que se dijeron va en el sistema, no como un turno falso de
    # asistente: es contexto sobre de qué venían hablando, y ponerlo como
    # mensaje hacía que el modelo lo tratara como algo que acababa de decir.
    if ultimo:
        sistema += "\n\nDe lo último que hablaron:\n" + ultimo
    historia = [{"role": "user", "content": mensaje}]

    hubo_cambios = False
    for _ in range(VUELTAS):
        resp = client.messages.create(
            model=MODELO, max_tokens=2000,
            output_config={"effort": "low"},
            system=sistema, messages=historia, tools=HERRAMIENTAS,
        )
        gasto.anotar("consulta", MODELO, resp.usage, prompt=sistema)

        llamadas = [b for b in resp.content if b.type == "tool_use"]
        if not llamadas:
            texto = next((b.text for b in resp.content if b.type == "text"), "")
            return texto.strip(), hubo_cambios

        historia.append({"role": "assistant", "content": resp.content})
        resultados = []
        from crm import traza
        for c in llamadas:
            salida, toco = _ejecutar(c, tenant, vendedor, db)
            traza.paso("herramienta", nombre=c.name, entrada=c.input,
                       resultado=str(salida)[:400])
            hubo_cambios = hubo_cambios or toco
            resultados.append({
                "type": "tool_result", "tool_use_id": c.id,
                "content": json.dumps(salida, ensure_ascii=False, default=str),
            })
        historia.append({"role": "user", "content": resultados})

    # Se acabaron las vueltas sin que dijera nada. Pasa cuando busca y busca
    # sin encontrar; decirlo es mejor que quedarse callado.
    return ("No encontré esa venta. Dime el nombre del cliente o el destino y "
            "la busco otra vez."), hubo_cambios


def _ejecutar(llamada, tenant, vendedor, db):
    """Corre una herramienta. Aquí viven los permisos, no en el prompt.

    Que un usuario no pueda editar la venta de su compañera no es una
    opinión que el modelo deba tener distinta cada vez: se comprueba contra
    la base y se le devuelve el "no" como resultado, para que se lo explique
    al usuario con sus palabras.
    """
    tenant_id = tenant["id"]
    datos = llamada.input or {}

    if llamada.name == "buscar_ventas":
        filas = db.buscar_ventas(tenant_id, datos.get("texto", ""), limite=5)
        return {"encontradas": len(filas),
                "ventas": [_resumen_venta(v) for v in filas]}, False

    venta_id = datos.get("venta_id")
    filas = [v for v in db.buscar_ventas(tenant_id, "", limite=200)
             if v["id"] == venta_id]
    if not filas:
        return {"error": "esa venta no existe en esta agencia"}, False
    venta = filas[0]

    if not db.puede_editar(vendedor, venta):
        return {"error": "esa venta es de otro usuario y no la puedes "
                         "cambiar; solo el dueño de la agencia puede",
                "vendedor_de_la_venta": venta.get("vendedor_nombre")}, False

    if llamada.name == "registrar_abono":
        monto = datos.get("monto")
        # Un abono de cero o negativo no existe, y uno que pasa del precio
        # casi siempre es un dedazo —un cero de más— que dejaría el saldo en
        # negativo y nadie lo notaría hasta el corte del mes.
        if not monto or float(monto) <= 0:
            return {"error": "el monto tiene que ser mayor que cero"}, False
        saldo = db.registrar_pago(venta_id, tenant_id, monto,
                                  fecha=datos.get("fecha") or None,
                                  nota=datos.get("nota", ""),
                                  registrado_por=vendedor.get("id"))
        return {"ok": True, "abonado": saldo["abonado"],
                "restante": saldo["restante"],
                "fecha_limite_pago": saldo["fecha_limite_pago"]}, True

    if llamada.name == "cancelar_venta":
        # Si el usuario contestó "2", el modelo debería mandar la opción
        # número dos — pero si manda el número tal cual, se traduce aquí.
        # Es una línea y evita que un dedazo del modelo guarde "2" como
        # motivo, que no se puede agrupar ni leer.
        por_numero = motivo_por_numero(datos.get("motivo"))
        if por_numero:
            datos["motivo"] = por_numero
        # La reja del motivo. Está aquí y no solo en el prompt porque una
        # instrucción se puede ignorar y esta pregunta solo se puede hacer
        # una vez: después de cancelar, nadie vuelve a acordarse de por qué.
        # Sin motivo, "¿por qué se me caen las ventas?" no tiene respuesta y
        # el campo existe exactamente para eso.
        #
        # Devuelve la negativa como resultado de la herramienta, no como
        # error: el modelo la lee, pregunta, y vuelve a llamar con el motivo
        # en la siguiente vuelta.
        # "Otro" sin detalle es lo mismo que no saber: la opción no dice
        # nada y las palabras del usuario se pierden para siempre. Pasó en
        # la primera cancelación real — dijo "el cliente ya no respondió",
        # el modelo no lo encontró en la lista, eligió "Otro" y tiró la
        # frase.
        if datos.get("motivo") == "Otro" and not datos.get("detalle"):
            return {"falta": "detalle",
                    "que_hacer": ("Elegiste `Otro`: guarda también en "
                                  "`detalle` lo que te dijo, con sus "
                                  "palabras. Vuelve a llamar con los dos.")}, False
        if not (datos.get("motivo") or datos.get("detalle")):
            from crm import traza
            traza.paso("reja", cual="motivo_cancelacion", resultado="pregunta")
            return {"falta": "motivo",
                    "que_hacer": ("Antes de cancelarla pregúntale por qué se "
                                  "cayó, y enséñale la lista TAL CUAL viene "
                                  "en `pregunta`, sin reescribirla ni "
                                  "reordenarla. Puede contestar con el "
                                  "número o con sus palabras; en los dos "
                                  "casos vuelve a llamar a `cancelar_venta` "
                                  "con la opción que corresponda."),
                    "pregunta": ("Se canceló. ¿Por qué?\n"
                                 + motivos_numerados())}, False
        db.cancelar_venta(venta_id, tenant_id, vendedor.get("id"),
                          datos.get("motivo") or datos.get("detalle", ""))
        return {"ok": True, "estatus": "cancelada"}, True

    if llamada.name == "editar_venta":
        cambios = {k: v for k, v in datos.items() if k != "venta_id"}
        # El cliente vive en otra tabla, así que va por su propio camino.
        aplicados = list(db.editar_cliente(
            venta_id, tenant_id,
            nombre=cambios.pop("nombre_cliente", None),
            telefono=cambios.pop("telefono_cliente", None),
            vendedor_id=vendedor.get("id")) or [])
        aplicados += db.editar_venta(venta_id, tenant_id, cambios,
                                     vendedor.get("id")) or []
        if not aplicados:
            return {"ok": True, "sin_cambios": "ya tenía esos valores"}, False
        return {"ok": True, "cambios": [
            {"campo": c, "antes": str(a), "despues": str(d)}
            for c, a, d in aplicados]}, True

    return {"error": f"herramienta desconocida: {llamada.name}"}, False
