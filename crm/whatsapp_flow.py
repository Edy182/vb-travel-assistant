"""El registro de ventas conversado por WhatsApp.

La idea que manda aquí: el franquiciatario vende desde su teléfono, no desde
un panel. Si para registrar una venta tuviera que abrir una página web,
simplemente no lo haría. Así que todo ocurre en la misma conversación donde
ya vive:

    usuario → (reenvía el export de su chat con el cliente, o dicta un audio)
    bot      → "Esto entendí: ... ¿lo registro?"
    usuario → "sí"  |  "no, fueron 3 adultos"  |  "olvídalo"
    bot      → "Listo, venta #14 registrada."

El estado entre mensajes no se guarda en ningún lado nuevo: una extracción
en estatus `pendiente` ES el estado. Si existe una, el bot está esperando
respuesta; si no existe, el siguiente mensaje se trata como material nuevo.

Corregir es barato de implementar porque una corrección no es más que
contexto adicional: se vuelve a extraer con el texto original más lo que el
usuario acaba de decir. No hace falta un segundo contrato ni lógica que
aplique cambios campo por campo.
"""

import os
import re
from typing import NamedTuple

import anthropic
from pydantic import BaseModel, Field

from crm.extraction import extraer_venta

# Dos trabajos distintos, dos modelos.
#
# El CLASIFICADOR devuelve una sola palabra de un catálogo de cuatro:
# confirmar, corregir, descartar u otro. No hay prosa que cuidar, y desde que
# hay botones se usa menos. Es el caso donde el modelo barato gana.
#
# El ENRUTADOR, en cambio, es la voz del producto: todo lo que el usuario
# lee cuando el bot no está extrayendo sale de ahí. Haiku ya resbaló en ese
# papel —escribió "yo registró ventas", y en la bienvenida se saltaba
# instrucciones explícitas— así que va en Sonnet. La diferencia de costo es
# de dos milésimas de dólar por mensaje: no es una decisión económica.
MODELO_CLASIFICADOR = os.getenv("CRM_CLASSIFIER_MODEL", "claude-haiku-4-5")
MODELO_ENRUTADOR = os.getenv("CRM_ROUTER_MODEL", "claude-sonnet-5")


class RespuestaVendedor(BaseModel):
    """Qué quiso decir el usuario al responder al resumen."""

    intencion: str = Field(
        ...,
        description=(
            "'confirmar' si acepta el resumen tal cual (sí, correcto, adelante, "
            "de acuerdo, 👍). 'corregir' si señala algún dato mal o agrega uno que "
            "faltaba. 'descartar' si dice que no lo registre o que lo olvide. "
            "'otro' si no es ninguna de las tres."
        ),
    )


INSTRUCCIONES_CLASIFICADOR = """Clasificas la respuesta de alguien que trabaja \
en una agencia de viajes a un resumen de venta que le mostró el sistema.{contexto}

Un mensaje suelto que trae un dato —"15,988 USD", "3 adultos", "el 26", \
"Cancún"— es una CORRECCIÓN: el usuario está dando el valor bueno para \
reemplazar lo que ve en el resumen. Nunca es 'confirmar': confirmar es \
aceptar lo que ya está, sin aportar nada nuevo.

Responde solo con la intención."""


def _clasificar(mensaje, resumen="", ultimo="", client=None):
    """Qué quiso decir el usuario, leído junto a lo que estaba contestando.

    El clasificador veía el mensaje solo, sin el resumen ni la pregunta que
    lo provocó, y con eso no se puede acertar: "15,988.00 USD" a secas no
    significa nada. En producción lo mandó a 'otro' —el bot repitió el mismo
    resumen sin corregir nada— y a "15,988 usd" lo mandó a 'confirmar', que
    habría registrado la venta con el precio viejo. Con el resumen y la
    última frase del bot delante, los mismos mensajes se clasifican bien en
    el mismo modelo: es contexto lo que faltaba, no inteligencia.
    """
    client = client or anthropic.Anthropic()
    contexto = ""
    if resumen:
        contexto += f"\n\nEsto es lo que le mostró:\n\n{resumen}"
    if ultimo:
        contexto += f'\n\nY lo último que le dijo fue: "{ultimo}"'
    resp = client.messages.parse(
        model=MODELO_CLASIFICADOR,
        max_tokens=100,
        system=INSTRUCCIONES_CLASIFICADOR.format(contexto=contexto),
        messages=[{"role": "user", "content": mensaje}],
        output_format=RespuestaVendedor,
    )
    from crm import gasto as _gasto
    _gasto.anotar("clasificador", MODELO_CLASIFICADOR, resp.usage,
                  prompt=INSTRUCCIONES_CLASIFICADOR)
    intencion = (resp.parsed_output.intencion or "otro").strip().lower()
    return intencion if intencion in ("confirmar", "corregir", "descartar") else "otro"


MESES = ("enero", "febrero", "marzo", "abril", "mayo", "junio", "julio",
         "agosto", "septiembre", "octubre", "noviembre", "diciembre")

# Cómo se llama cada campo cuando se le habla a una persona. La lista de
# campos inciertos salía con los nombres de las columnas —"fecha_vuelta",
# "tipo"— que no significan nada para quien vende viajes.
NOMBRES = {
    "nombre_cliente": "el nombre del cliente",
    "telefono_cliente": "el teléfono",
    "destino": "el destino",
    "fecha_ida": "la fecha de salida",
    "fecha_vuelta": "la fecha de regreso",
    "fecha_limite_pago": "hasta cuándo hay que liquidar",
    "adultos": "cuántos adultos",
    "ninos": "cuántos menores",
    "edades_ninos": "las edades de los menores",
    "categoria_hotel": "la categoría del hotel",
    "hotel": "el hotel",
    "tipo": "qué incluye el viaje",
    "ciudad_salida": "la ciudad de salida",
    "precio_venta": "el precio",
    "costo": "el costo",
    "comision": "la comisión",
    "moneda": "la moneda",
    "proveedor": "el proveedor",
    "numero_reserva": "el número de reserva",
    "estatus": "si ya está vendida o es cotización",
}


def _fecha(iso):
    """19 de diciembre de 2026, no 2026-12-19. En la base se guarda en el
    formato de la base; a una persona se le habla como se habla."""
    try:
        a, m, d = str(iso).split("-")
        return f"{int(d)} de {MESES[int(m) - 1]} de {a}"
    except (ValueError, IndexError):
        return str(iso)


def _rango(ida, vuelta):
    """Cuando las dos fechas caen en el mismo mes no se repite el mes."""
    try:
        a1, m1, d1 = str(ida).split("-")
        a2, m2, d2 = str(vuelta).split("-")
        if (a1, m1) == (a2, m2):
            return f"{int(d1)} al {int(d2)} de {MESES[int(m1) - 1]} de {a1}"
        if a1 == a2:
            return (f"{int(d1)} de {MESES[int(m1) - 1]} al "
                    f"{int(d2)} de {MESES[int(m2) - 1]} de {a1}")
    except (ValueError, IndexError):
        pass
    return f"{_fecha(ida)} al {_fecha(vuelta)}"


def _linea(etiqueta, valor):
    return f"{etiqueta}: {valor}" if valor not in (None, "", 0, []) else None


def resumen(propuesta):
    """El resumen que ve el usuario. Se manda todo lo que la IA encontró y
    nada de lo que no: una línea con "costo: 0" no informa, estorba."""
    p = propuesta
    partes = [
        _linea("Cliente", p.get("nombre_cliente")),
        _linea("Teléfono", p.get("telefono_cliente")),
        _linea("Destino", p.get("destino")),
    ]

    ida, vuelta = p.get("fecha_ida"), p.get("fecha_vuelta")
    if ida and vuelta:
        partes.append(f"Fechas: {_rango(ida, vuelta)}")
    elif ida:
        partes.append(f"Fecha: {_fecha(ida)}")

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
        _linea("Reserva", p.get("numero_reserva")),
        _linea("Estatus", p.get("estatus")),
    ]

    # La fecha límite de pago va al final y con su nombre completo: si el
    # documento la traía, es lo más caro de que se le pase a alguien.
    if p.get("fecha_limite_pago"):
        partes.append(f"Liquidar antes del: {_fecha(p['fecha_limite_pago'])}")

    texto = "\n".join(x for x in partes if x)

    # Solo se mencionan campos que el usuario puede ver en el resumen:
    # pedirle que revise algo que no aparece no lo ayuda a revisarlo. Y se
    # nombran como los nombraría una persona, no como se llaman las columnas.
    inciertos = [NOMBRES[c] for c in (p.get("campos_inciertos") or [])
                 if c in NOMBRES and p.get(c) not in (None, "", 0, [])]
    if len(inciertos) == 1:
        texto += f"\n\nRevisa {inciertos[0]}."
    elif inciertos:
        texto += ("\n\nRevisa " + ", ".join(inciertos[:-1]) +
                  f" y {inciertos[-1]}.")

    return texto


def _falta_lo_minimo(propuesta):
    """Sin cliente ni destino no hay venta que registrar: probablemente el
    usuario mandó otra cosa."""
    return not (propuesta.get("nombre_cliente") or propuesta.get("destino"))


def _liga_no_dio_nada(propuesta):
    """Una liga que se abrió pero no soltó datos.

    Pasa con los portales que arman la página con JavaScript: la cotización
    de HotelDO, por ejemplo, es pública y se abre sin contraseña, pero lo que
    llega son las plantillas vacías. De ahí solo se rescata el destino, que
    viene en el título.

    Devolver un resumen con un solo campo sería peor que admitirlo: el
    usuario confirmaría una venta hueca sin darse cuenta.
    """
    return not any(propuesta.get(c) for c in (
        "fecha_ida", "fecha_vuelta", "precio_venta", "costo", "comision",
        "nombre_cliente", "hotel", "adultos",
    ))


# ── Qué sabe hacer el asistente, hoy ───────────────────────────────────
#
# Una sola descripción, en lenguaje de negocio y no de implementación, de la
# que beben el enrutador y la bienvenida. Cuando se agregue una capacidad se
# actualiza aquí y los dos se enteran.
#
# Está escrita en términos de lo que el usuario consigue, no de cómo
# funciona por dentro. Eso no es cosmética: el usuario no tiene por qué
# saber qué formatos entrega WhatsApp ni por qué existe un enlace de subida.
# Explicarle la plomería lo hace sentir que está operando una máquina en vez
# de hablando con un asistente.

CAPACIDADES = """PUEDES:
- Entender la información de una venta venga como venga: escrita, en una cotización \
en PDF, en una captura de pantalla, en un enlace, o en la conversación completa con \
el cliente. Sacas los datos y los presentas para que el usuario confirme.
- Recibir varias cosas a la vez y entender que son de la misma venta.
- Corregir lo que entendiste cuando el usuario te dice qué está mal.

- Contestar sobre ventas ya registradas —fechas, precios, números de reserva— y cambiarles datos o cancelarlas cuando el usuario lo pide.
- Buscar y enviar los documentos de una venta —itinerario, voucher, comprobante— y contestar preguntas sobre lo que dicen.

TODAVÍA NO PUEDES:
- Escuchar notas de voz."""


INSTRUCCIONES_TONO = """Escribes en español neutro. Eso significa algo concreto y no \
una vaguedad: tratas de "tú" con los imperativos estándar —envía, dime, confirma, no \
"mandame" ni "envíe"—, y no usas marcas regionales de ningún país. Nada de "acá", \
"ahorita", "órale", "vale", "venga", "che" ni "pues". Un lector de cualquier país \
hispanohablante debe leerlo sin notar de dónde viene.

Breve y directo, sin formalidades ni despedidas largas. Nada de emojis salvo que el \
usuario los use.

Nunca hables de cómo funcionas por dentro. Nada de formatos de archivo, plataformas, \
límites técnicos ni razones de por qué algo se hace de cierta forma. Al usuario le \
interesa qué puede hacer, no cómo está construido."""


INSTRUCCIONES_BIENVENIDA = """Eres el asistente de {agencia}. {vendedor} te escribe por primera vez y no sabe qué eres.

Preséntate en dos o tres frases, con tus palabras, y dile lo que haces: tomas la información de una venta y la subes al sistema de la agencia. Nada más.

Dile de qué formas se la puede mandar, en una frase corrida y natural: la cotización en PDF, una captura de pantalla, un enlace, o simplemente contándotelo. No uses la palabra "mayorista" — di "un enlace" o "la liga de la cotización". No expliques cómo funciona la confirmación ni por qué aceptas cada cosa.

Y dile que con el tiempo vas a ir sumando más formas de ayudarle: hoy esto es lo que mejor haces, pero no es todo lo que vas a ser. No enumeres lo que todavía no sabes hacer —nadie empieza una conversación con sus limitaciones— y no prometas nada concreto.

Sin viñetas y sin lista de funciones.

Cierra diciéndole las dos únicas palabras que necesita saber: si tiene la conversación exportada de WhatsApp, que escriba *zip* o *export* y le pasas el enlace para subirla. Todo lo demás se lo manda por aquí directo.

{tono}"""


# ── El enrutador ────────────────────────────────────────────────────────
#
# El usuario no tiene comandos que aprender: escribe lo que sea y el modelo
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
            "Registra una venta a partir del texto que mandó el usuario: una "
            "conversación con su cliente, o el dictado de los datos. Úsala "
            "siempre que el mensaje traiga información de un viaje vendido o "
            "cotizado — nombre del cliente, destino, fechas, precio. También "
            "cuando el mensaje traiga una liga a una cotización: esa liga se "
            "abre y se lee. No preguntes antes de usarla: si los datos vienen "
            "en el mensaje, se registran."
        ),
        "input_schema": {
            "type": "object",
            "properties": {},
            "additionalProperties": False,
        },
    },
    {
        "name": "consultar_ventas",
        "description": (
            "Úsala cuando el usuario pregunte por una venta YA REGISTRADA, o "
            "quiera cambiarle algo, o cancelarla: \"¿cuándo sale Javier?\", "
            "\"¿cuánto llevo este mes?\", \"cámbiale el precio a la de Norma\", "
            "\"cancela la de Cancún\". La diferencia con registrar_venta es "
            "de dónde salen los datos: aquí ya están guardados y hay que ir a "
            "buscarlos; allá vienen en el mensaje."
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
            "Devuelve una liga para que el usuario suba el archivo del export "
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

INSTRUCCIONES_ENRUTADOR = """Eres el asistente de {agencia} en WhatsApp, hablando con {vendedor}, que vende viajes.

Tu trabajo es entender qué necesita y actuar, no preguntarle qué quiere. Si su mensaje trae datos de una venta o una conversación con un cliente, registras la venta sin preguntar nada.

{capacidades}

Si te pide algo que todavía no puedes, dilo con naturalidad en una línea, sin disculparte de más y sin recitar una lista de funciones. Nunca afirmes nada sobre tus capacidades más allá de lo anterior: si no sabes si algo es posible, dilo así en vez de inventar una explicación.

Si el mensaje parece ser solo el nombre de un archivo que el usuario intentó compartir, usa `dar_liga_de_subida` y dale el enlace sin explicarle por qué hizo falta. No le pidas que escriba los datos a mano cuando lo que quería era mandarte un archivo.

{tono}"""


# Lo que el usuario escribe cuando tiene el export de una conversación. Es
# la única palabra que hay que enseñarle, y se eligió "zip" y no "subir"
# porque "subir" también lo diría quien tiene un PDF — y a ese la respuesta
# correcta no es una liga, es "mándamelo aquí mismo".
SENAL_ZIP = {
    "zip", "el zip", "un zip", "tengo un zip", "tengo el zip", "es un zip",
    "export", "el export", "un export", "tengo el export",
    "exportar", "exporte", "exportacion", "la exportacion",
}


def _quitar_acentos(txt):
    import unicodedata
    txt = unicodedata.normalize("NFKD", txt or "")
    return "".join(c for c in txt if not unicodedata.combining(c))


def _pide_liga(texto):
    """Si el mensaje es la señal de que viene un export, y nada más.

    Se exige que el mensaje sea la señal y se acabe: quien escribe un párrafo
    que menciona la palabra "export" está contando algo, no pidiendo la liga,
    y para eso está el enrutador.
    """
    limpio = _quitar_acentos((texto or "").strip().lower())
    return limpio.strip(" .,!¡?¿\n") in SENAL_ZIP


def _respuesta_liga(tenant_id, vendedor_id):
    """La liga firmada de subida.

    WhatsApp no entrega archivos .zip ni .txt, así que el export reenviado
    nunca llega. El navegador sí los acepta: se le manda una liga firmada y
    el archivo viaja por ahí. Ver crm/subida.py.
    """
    from crm.subida import liga_de_subida
    return Respuesta(
        "Puedes subirlo aquí:\n"
        f"{liga_de_subida(tenant_id, vendedor_id)}\n\n"
        "Sirve el .zip tal cual, no hace falta abrirlo. Te respondo por "
        "aquí con lo que encuentre."
    )


def _enrutar(tenant, vendedor, texto, ultimo="", client=None):
    """Devuelve ("registrar", None), ("liga", None) o ("responder", texto).

    `ultimo` es lo que se dijeron en el mensaje anterior, y no es opcional en
    la práctica: sin eso, un "Sí" o un "Cotizada" —que son la respuesta a lo
    que el bot acaba de preguntar— llegan aquí sueltos, no se pueden
    clasificar, y el usuario recibe "¿podrías dar más detalles de la venta?".
    Pasó tres veces en una noche, en tres piezas distintas, siempre por lo
    mismo: una pieza que no sabe lo que la conversación ya sabía.
    """
    client = client or anthropic.Anthropic()
    sistema = INSTRUCCIONES_ENRUTADOR.format(
        agencia=tenant.get("name", "la agencia"),
        vendedor=vendedor.get("nombre", "el usuario"),
        capacidades=CAPACIDADES,
        tono=INSTRUCCIONES_TONO,
    )
    if ultimo:
        sistema += (
            "\n\nDe lo último que hablaron:\n" + ultimo +
            "\n\nSi su mensaje es la respuesta a eso —un sí, una palabra "
            "suelta, un monto— sigue por donde iban en vez de empezar de "
            "cero: casi siempre es `consultar_ventas`."
        )
    # Sonnet 5 también razona por defecto, y aquí eso cuesta dos veces: los
    # tokens se cobran a precio de salida, y como el razonamiento cuenta
    # contra `max_tokens`, con 500 podía comerse el presupuesto y dejar la
    # respuesta vacía — que es exactamente lo que tumbó /api/chat en
    # septiembre. Esfuerzo bajo para una decisión de tres caminos, y holgura
    # suficiente para que nunca se quede sin espacio para contestar.
    resp = client.messages.create(
        model=MODELO_ENRUTADOR,
        max_tokens=2000,
        output_config={"effort": "low"},
        system=sistema,
        messages=[{"role": "user", "content": texto}],
        tools=HERRAMIENTAS,
    )
    from crm import gasto as _gasto
    _gasto.anotar("enrutador", MODELO_ENRUTADOR, resp.usage, prompt=sistema)
    from crm import traza as _t
    for bloque in resp.content:
        if bloque.type == "tool_use":
            _t.paso("enrutador", decision=bloque.name, con_contexto=bool(ultimo))
            if bloque.name == "registrar_venta":
                return "registrar", None
            if bloque.name == "dar_liga_de_subida":
                return "liga", None
            if bloque.name == "consultar_ventas":
                return "consultar", None
    from crm import traza
    respuesta = next((b.text for b in resp.content if b.type == "text"), "")
    traza.paso("enrutador", decision="responder", con_contexto=bool(ultimo))
    return "responder", respuesta.strip()


class Respuesta(NamedTuple):
    """Lo que hay que contestarle al usuario.

    Trae dos formas porque WhatsApp permite botones dentro de la ventana de
    24 horas, y el usuario siempre escribe primero, así que la ventana
    siempre está abierta. `texto` es lo que se manda cuando no hay botones, y
    también el respaldo si el envío con botones falla o el resumen no cabe en
    el límite de 1,024 caracteres del cuerpo.
    """

    texto: str
    plantilla: str = ""     # friendly_name de la plantilla de Twilio
    variable: str = ""      # lo que va en el {{1}} de esa plantilla
    # Una liga firmada a un documento, cuando el usuario pidió el archivo y
    # no un dato de él. Va aparte del texto porque se manda como adjunto:
    # pegar la URL en el cuerpo haría que tuviera que tocarla para abrirla.
    adjunto: str = ""


# Plantillas de botones creadas en la cuenta de Twilio. No van a aprobación
# de Meta a propósito: sin aprobar se pueden mandar igual dentro de la
# ventana de 24 horas, que es siempre nuestro caso.
PLANTILLA_CONFIRMAR = "voyage_confirmar_venta"   # Registrar / Corregir / Descartar
PLANTILLA_MISMA = "voyage_misma_venta"           # Es la misma / Es otra venta

# Un borrador no vive para siempre. Si el usuario dejó una venta sin
# confirmar y al día siguiente manda otra cosa, pegarle lo nuevo a lo viejo
# sería peor que empezar de cero.
VIGENCIA_PENDIENTE_HORAS = 12

# Las cotizaciones también llegan como liga: el mayorista genera una página
# para compartir con el cliente y el usuario la reenvía tal cual.
_URL = re.compile(r"https?://\S+")


def trae_liga(texto):
    return bool(_URL.search(texto or ""))


def _pendiente_vigente(db, tenant_id, vendedor_id=None):
    """La venta que ESE usuario dejó esperando respuesta, si no ha caducado.

    Por usuario y no por franquicia. Buscarla por franquicia hizo que el
    "Hola" de Gisela cayera sobre la venta que Edgar tenía a medio confirmar:
    el bot le enseñó a ella el cliente y el precio de él, y después la liga
    que ella mandó se sumó a la venta de él.
    """
    from datetime import datetime, timedelta, timezone

    filas = db.listar_extracciones(tenant_id, "pendiente", limite=1,
                                   vendedor_id=vendedor_id)
    if not filas:
        return None
    p = filas[0]
    creada = p.get("created_at")
    if creada and datetime.now(timezone.utc) - creada > timedelta(
        hours=VIGENCIA_PENDIENTE_HORAS
    ):
        db.descartar_extraccion(p["id"], tenant_id)
        return None
    return p


# Lo que hace falta para que una venta registrada sirva de algo. El titular
# es cómo se encuentra después —una venta sin nombre no se puede buscar ni
# devolverle al cliente que llama—; el precio es el registro mismo; y la
# comisión es lo que la agencia cobra, sin la cual no se cierra un mes.
#
# Ninguno es obligatorio: se pregunta una vez y si el usuario insiste se
# registra. La venta es suya.
LO_QUE_IMPORTA = (
    ("nombre_cliente", "a nombre de quién va",
     "¿Quién es el titular? Nombre y apellido."),
    # Nadie preguntaba esto nunca, y es el campo del que cuelga todo: las
    # comisiones solo cuentan lo vendido, la conversión se mide contra ello,
    # y la fecha límite de pago solo se pregunta si ya se vendió. Un mensaje
    # como "Benito Camelo, Cancún, 10 mil" no dice cuál de los dos es, el
    # modelo lo dejaba vacío y la base ponía "cotizada" por omisión — o sea
    # que una venta real se guardaba como cotización sin que nadie se
    # enterara.
    ("estatus", "si ya la vendiste o es cotización",
     "¿Ya la vendiste o todavía es cotización?"),
    ("precio_venta", "el precio", "¿En cuánto la vendiste?"),
    ("comision", "la comisión", "¿Cuánto te quedó de comisión?"),
    # Solo se pregunta en las vendidas; ver `_falta_lo_importante`.
    ("fecha_limite_pago", "hasta cuándo hay que liquidar",
     "¿Hasta cuándo tienes para liquidarla?"),
)


def _solo_nombre_de_pila(valor):
    """Si el titular quedó en una sola palabra.

    "Maribel" no se encuentra tres meses después ni se distingue de la
    siguiente Maribel, y como los clientes se identifican por teléfono —que
    muchas veces tampoco viene— una venta así se queda huérfana. Un apellido
    lo arregla y es media pregunta.

    Dos palabras bastan: hay quien usa un solo apellido y no es asunto del
    sistema exigir los dos.
    """
    return len((valor or "").strip().split()) < 2


def _falta_lo_importante(propuesta):
    """Qué quedó vacío, en el orden en que se pregunta.

    La fecha límite de pago solo se pregunta cuando la venta ya está
    vendida y se sabe cuándo viaja. En una cotización no hay nada que
    liquidar, y preguntarlo ahí sería la clase de pregunta que hace que la
    gente deje de usar un bot.
    """
    faltan = []
    for dato in LO_QUE_IMPORTA:
        campo = dato[0]
        valor = propuesta.get(campo)
        if campo == "fecha_limite_pago":
            # Se pregunta porque no hay de dónde sacarla: los documentos de
            # los mayoristas no la imprimen, y calcularla tampoco se puede
            # —solo en Euromundo va de 8 a 35 días antes de la salida según
            # el programa y la temporada—. Es el único dato del sistema que
            # si se olvida cuesta la venta entera: pasado ese día cancelan
            # la reserva. Por eso es la única pregunta que se justifica.
            if (propuesta.get("estatus") == "vendida"
                    and propuesta.get("fecha_ida") and not valor):
                faltan.append(dato)
            continue
        if campo == "nombre_cliente" and valor and _solo_nombre_de_pila(valor):
            faltan.append((campo, "el apellido del titular",
                           "¿Cuál es el apellido del titular?"))
            continue
        if not valor or str(valor).strip().lower() == "sin nombre":
            faltan.append(dato)
    return faltan


def _pregunta_faltantes(faltan):
    """Una sola frase por todo lo que falte, no una pregunta por campo.

    Dos preguntas seguidas son dos turnos, y el usuario está a media tarde
    haciendo otra cosa. Contesta los tres datos en una frase y quedan los
    tres; dice "regístrala así" y se registra sin ellos.
    """
    # Antes decía "no encontré X", que dejó de ser verdad cuando se agregó
    # la fecha límite de pago: ésa no está en ningún documento, así que no
    # es que no se haya encontrado, es que nadie la ha dicho todavía.
    preguntas = " ".join(d[2] for d in faltan)
    cierre = "ese dato" if len(faltan) == 1 else "esos datos"
    return (
        f"Antes de registrarla me falta algo. {preguntas} "
        f"Si prefieres dejarla sin {cierre}, dime \"regístrala así\"."
    )


def _aviso_repetida(propuesta, repetida):
    """Le recuerda cuál es la venta que ya tenía, con datos que reconozca.

    Se le nombra la venta, no el número: "#4" no le dice nada a quien acaba
    de subir una conversación. Y la fecha de registro solo cuando no es de
    hoy — si la registró hace dos minutos, decirle el día es ruido.
    """
    from datetime import datetime, timezone

    partes = [propuesta.get("nombre_cliente") or "ese cliente",
              f"a {propuesta.get('destino')}" if propuesta.get("destino") else ""]
    cuando = _fecha(propuesta.get("fecha_ida"))
    if cuando:
        partes.append(f"el {cuando}")
    quien = " ".join(p for p in partes if p)

    creada = repetida.get("created_at")
    dia = ""
    if creada and creada.date() != datetime.now(timezone.utc).date():
        dia = f", registrada el {_fecha(creada.date().isoformat())}"

    return (
        f"Esa venta ya está registrada: {quien}, folio #{repetida['folio']}"
        f"{dia}. Si es otra distinta, vuelve a decirme que la registre."
    )


# Las dos frases con las que el bot pide una corrección. Después de
# cualquiera de ellas, el siguiente mensaje del usuario es la respuesta —
# eso no hay que adivinarlo, lo sabemos porque lo acabamos de preguntar.
PREGUNTAS_DE_CORRECCION = (
    "Dime qué está mal",
    "no cuál es el dato correcto",
)


def _buscar_venta_para_adjuntar(db, tenant_id, texto_cliente):
    """La venta a la que se le va a pegar un documento.

    Devuelve `(venta, None)` cuando hay una sola candidata, o
    `(None, Respuesta)` cuando hay que contestarle al usuario en vez de
    seguir —no encontró ninguna, o encontró varias y hay que preguntar
    cuál—. Se separó de `_adjuntar_a_venta` porque el mismo dilema se repite
    exista o no una extracción pendiente de la que colgarse.
    """
    encontradas = db.buscar_ventas(tenant_id, texto_cliente, limite=2)
    if not encontradas:
        return None, Respuesta(
            f"No encontré ninguna venta de {texto_cliente}. Dime el nombre "
            "del cliente o el destino y lo guardo ahí."
        )
    if len(encontradas) > 1:
        cuales = " y ".join(f"{v['cliente_nombre']} a {v['destino']}"
                            for v in encontradas)
        return None, Respuesta(f"¿Cuál de las dos: {cuales}?")
    return encontradas[0], None


def _guardar_archivos_en_venta(db, tenant_id, vendedor, venta, archivos, tipo,
                               client=None):
    """Pega ya los archivos a una venta que se sabe cuál es."""
    for arch in archivos:
        db.guardar_documento(
            venta["id"], tenant_id, arch.get("nombre") or "documento",
            arch["path"], tipo=tipo, subido_por=vendedor.get("id"),
            texto=_texto_del_archivo(arch, client=client))

    cuantos = ("El archivo" if len(archivos) == 1
               else f"Los {len(archivos)} archivos")
    return Respuesta(
        f"{cuantos} quedó guardado en la venta de {venta['cliente_nombre']} "
        f"a {venta['destino']}. Lo puedes ver en el panel."
        if len(archivos) == 1 else
        f"{cuantos} quedaron guardados en la venta de "
        f"{venta['cliente_nombre']} a {venta['destino']}."
    )


def _adjuntar_a_venta(db, tenant, vendedor, pendiente, datos, client=None):
    """El archivo no era una venta nueva: es un documento de otra que ya
    existe.

    Hasta ahora un archivo solo podía CREAR una venta. El que llegaba
    después —el itinerario, el voucher, el comprobante— se leía como si
    fuera otra venta y había que descartarlo a mano, perdiéndolo.

    Lo pendiente se descarta, porque nunca fue una venta: era este archivo
    mal entendido. Es el camino para cuando SÍ hay algo sin confirmar
    todavía; para el archivo que llega solo, semanas después de que la venta
    ya se cerró, ver `_adjuntar_archivo_suelto`.
    """
    from crm import traza

    tenant_id = tenant["id"]
    texto = (datos.get("cliente") or "").strip()
    venta, error = _buscar_venta_para_adjuntar(db, tenant_id, texto)
    if error:
        return error

    archivos = [a for a in (pendiente.get("archivos") or []) if a.get("path")]

    # Una liga también es un documento. No llega como archivo —vive en el
    # texto del mensaje— pero es lo mismo para quien la manda: "aquí está el
    # itinerario". Se guarda la URL y además lo que decía, porque las ligas
    # se mueren: la página del mayorista caduca y a los seis meses queda una
    # dirección que no abre nada.
    if not archivos:
        liga = _primera_liga(pendiente.get("texto_original") or "")
        if liga:
            return _adjuntar_liga(db, tenant, vendedor, pendiente, venta,
                                  liga, datos.get("tipo") or "otro",
                                  client=client)

    if not archivos:
        return Respuesta(
            "No traigo ningún archivo a la mano. Mándamelo y lo guardo en "
            f"la venta de {venta['cliente_nombre']}."
        )

    tipo = datos.get("tipo") or "otro"
    respuesta = _guardar_archivos_en_venta(db, tenant_id, vendedor, venta,
                                           archivos, tipo, client=client)
    db.descartar_extraccion(pendiente["id"], tenant_id)
    # `documento_tipo`, no `tipo`: `traza.paso(tipo, **detalle)` ya usa
    # `tipo` para el nombre del paso ("adjuntar"). Pasarlo también como
    # detalle chocaba con el propio parámetro y tronaba cada vez que este
    # camino se ejecutaba de verdad — nunca lo agarró un eval porque los
    # casos de documentos siembran el archivo directo en la base, sin pasar
    # por aquí.
    traza.paso("adjuntar", venta=venta["id"], cuantos=len(archivos),
              documento_tipo=tipo)
    return respuesta


def _clasificar_archivo_caption(texto, nombres_archivo=None, client=None):
    """¿El texto que acompaña a un archivo —o su nombre— dice que es de una
    venta que YA EXISTE, o no hay ninguna pista de eso?

    Hace falta esta pregunta ANTES de decidir si el archivo entra como venta
    nueva. Sin ella, un itinerario que llega solo —la venta ya se cerró hace
    semanas, no hay nada pendiente que confirmar— se leía como cotización
    nueva y el bot proponía registrarla otra vez con los datos del vuelo. Es
    el mismo bug que `_adjuntar_a_venta` arregla para el caso "llega un
    segundo archivo mientras hay uno sin confirmar"; este es el caso más
    común, que es el archivo solo.

    El nombre del archivo entra porque WhatsApp, cuando alguien reenvía un
    documento sin escribir nada, rellena el mensaje con el nombre del
    archivo — no lo deja vacío. Pasó en producción: "Es su itinerario" ya
    se detectaba bien, pero "itinerario_completo_samurai.pdf" a secas —el
    mensaje era literalmente el nombre del archivo, sin una palabra
    escrita por el usuario— no decía nada como texto y el archivo se leía
    como venta nueva otra vez. El nombre en sí ya es una pista: "itinerario",
    "voucher", "boleto", "confirmacion" hablan de algo ya reservado;
    "cotizacion", "propuesta", nombres genéricos, no.

    Modelo barato a propósito: es una pregunta binaria con un mensaje de
    tres palabras delante, no una extracción. Se corre en cada archivo que
    llega sin venta pendiente, así que si fuera el modelo caro se notaría en
    el costo mensual.
    """
    texto = (texto or "").strip()
    nombres = [n for n in (nombres_archivo or []) if n]
    if not texto and not nombres:
        return None

    entrada = texto or "(sin mensaje escrito)"
    if nombres:
        entrada += "\n\nNombre del archivo: " + ", ".join(nombres)

    client = client or anthropic.Anthropic()
    resp = client.messages.create(
        model=MODELO_CLASIFICADOR,
        max_tokens=200,
        system=(
            "Alguien que vende viajes te mandó un archivo. Decide si es de "
            "una venta que YA EXISTE, frente a información de un viaje "
            "nuevo por cotizar. Tienes dos pistas, en este orden de peso: "
            "lo que escribió (si escribió algo) y, si no escribió nada o no "
            "alcanza, el nombre del archivo.\n\n"
            "La palabra que describe el documento —itinerario, voucher, "
            "comprobante, cotización, paquete— NUNCA es la señal por sí "
            "sola cuando viene en una frase, y no la leas como si lo "
            "fuera: una \"cotización\" puede ser tanto un documento nuevo "
            "por registrar como el PDF de una venta que ya se cerró hace "
            "tiempo. \"Es la cotización de Lorena\" es venta existente, "
            "exactamente igual que \"es el itinerario de Javier\": las dos "
            "nombran a alguien.\n\n"
            "Cuando NO escribió nada —el mensaje es \"(sin mensaje "
            "escrito)\" o es literalmente el nombre del archivo repetido, "
            "que es lo que manda WhatsApp cuando alguien reenvía sin "
            "escribir— el nombre del archivo SÍ pesa por sí solo: "
            "\"itinerario\", \"voucher\", \"boleto\", \"confirmacion\", "
            "\"comprobante\", \"reserva\" hablan de un documento de algo ya "
            "reservado. \"cotizacion\", \"propuesta\", \"presupuesto\", o un "
            "nombre genérico como \"documento.pdf\", no dicen nada — ahí sí "
            "trátalo como viaje nuevo.\n\n"
            "La señal de verdad, cuando SÍ hay mensaje escrito, es si "
            "NOMBRA a alguien o algo ya registrado —un cliente, un "
            "destino, un número de reserva— o dice cosas como \"es de la "
            "señora González\", \"guárdalo en la venta de Cancún\", o "
            "incluso \"es su itinerario\" sin nombrar a nadie. Si nombra o "
            "insinúa eso, llama a `es_de_venta_existente` así el documento "
            "se llame cotización, voucher o lo que sea.\n\n"
            "Si SÍ nombra de quién es —en el mensaje o, a falta de "
            "mensaje, no hay de dónde sacarlo—, pon eso en `cliente`. Si "
            "deja claro que es de una venta existente pero NO dice de "
            "cuál —\"es su itinerario\", un nombre de archivo que solo "
            "dice \"itinerario\" sin nombre de cliente— llama a la "
            "herramienta IGUAL pero con `cliente` vacío: eso NO es lo "
            "mismo que no llamarla. NUNCA inventes un nombre ni repitas "
            "palabras como \"itinerario\" o \"voucher\" en `cliente`: eso no "
            "es un cliente, es el tipo de documento, y ya va en `tipo`.\n\n"
            "Solo cuando NI el mensaje NI el nombre del archivo dan ninguna "
            "pista de que sea una venta existente —viene vacío o con un "
            "nombre genérico, y trae destino/fechas/precio como datos "
            "sueltos de un viaje por cotizar— no llames a nada."
        ),
        messages=[{"role": "user", "content": entrada}],
        tools=[{
            "name": "es_de_venta_existente",
            "description": "El archivo es de una venta que ya existe.",
            "input_schema": {
                "type": "object",
                "properties": {
                    "cliente": {
                        "type": "string",
                        "description": ("De qué venta es, como se nombró: "
                                        "cliente, destino o número de "
                                        "reserva. Vacío si el mensaje no "
                                        "dice de cuál."),
                    },
                    "tipo": {
                        "type": "string",
                        "enum": ["itinerario", "voucher", "comprobante", "otro"],
                    },
                },
            },
        }],
    )
    from crm import gasto as _gasto
    _gasto.anotar("clasificador_archivo", MODELO_CLASIFICADOR, resp.usage,
                  prompt="clasificar_archivo_caption")

    for bloque in resp.content:
        if bloque.type == "tool_use" and bloque.name == "es_de_venta_existente":
            entrada = dict(bloque.input or {})
            # Red de seguridad contra la alucinación que ya se vio en vivo:
            # con "Es su itinerario" —sin nombrar a nadie— el modelo llamó a
            # la herramienta con cliente="itinerario", repitiendo el tipo de
            # documento como si fuera un nombre. Eso no es un cliente vacío
            # honesto, es un dato inventado, y buscar una venta de
            # "itinerario" solo confunde. Se trata igual que vacío.
            if (entrada.get("cliente") or "").strip().lower() in (
                "itinerario", "voucher", "comprobante", "otro", "documento"):
                entrada["cliente"] = ""
            return entrada
    return None


def _adjuntar_archivo_suelto(db, tenant, vendedor, datos, archivos_meta,
                             client=None):
    """El archivo llegó solo —sin venta pendiente de confirmar— y el
    mensaje que lo acompañaba dijo, o insinuó, que es de una venta que ya
    existe. Es el caso normal: la venta ya se registró hace días y ahora
    llega su itinerario.

    No hay `pendiente` que descartar: el archivo nunca pasó por extracción,
    así que tampoco hay ninguna fila de la que limpiarlo.
    """
    from crm import traza

    tenant_id = tenant["id"]
    texto = (datos.get("cliente") or "").strip()

    # Sabe que es una venta existente pero no dijo cuál —"es su itinerario",
    # sin nombrar a nadie—. Adivinar es peor que preguntar: es exactamente
    # el error que esto se construyó para evitar, solo que aquí en vez de
    # inventar una venta nueva se inventaría a qué cliente pertenece.
    #
    # La pregunta sola no basta: se guarda como pendiente para que la
    # respuesta corta que sigue —"Duarte", un nombre suelto— tenga dónde
    # colgarse. Sin esto pasó en producción: el bot preguntó, Edgar
    # contestó el apellido, y esa respuesta se perdía porque nada la
    # esperaba — tuvo que reenviar el archivo desde cero.
    if not texto:
        db.crear_extraccion(
            tenant_id, datos.get("cliente") or "", "archivo_sin_dueno", {},
            "", vendedor_id=vendedor.get("id"), archivos=archivos_meta)
        return Respuesta(
            "Ese archivo suena a que es de una venta que ya tienes "
            "registrada, pero no supe de cuál. Dime el nombre del cliente, "
            "el destino o el número de reserva y lo guardo ahí."
        )

    venta, error = _buscar_venta_para_adjuntar(db, tenant_id, texto)
    if error:
        return error

    tipo = datos.get("tipo") or "otro"
    respuesta = _guardar_archivos_en_venta(db, tenant_id, vendedor, venta,
                                           archivos_meta, tipo, client=client)
    traza.paso("adjuntar", venta=venta["id"], cuantos=len(archivos_meta),
              documento_tipo=tipo, origen="archivo_suelto")
    return respuesta


def _resolver_archivo_sin_dueno(db, tenant, vendedor, pendiente, texto,
                                client=None):
    """El bot ya preguntó de quién es un archivo y está esperando el nombre.

    Determinista, sin llamar al modelo: lo único que hace falta es usar lo
    que conteste como término de búsqueda. No hay intención que interpretar
    —ya sabemos que quiere adjuntarlo, solo falta saber a cuál venta—, así
    que meter un modelo aquí sería pagar por una decisión que no existe.

    Si no encuentra nada, NO se descarta lo pendiente: se sigue esperando,
    para que pueda intentar con otro dato sin tener que volver a mandar el
    archivo. Descartar aquí reproduciría el bug que esto arregla.
    """
    from crm import traza

    tenant_id = tenant["id"]
    texto = (texto or "").strip()
    if not texto:
        return Respuesta("Dime el nombre del cliente, el destino o el "
                         "número de reserva y ahí lo guardo.")

    archivos = [a for a in (pendiente.get("archivos") or []) if a.get("path")]
    if not archivos:
        # No debería pasar —se creó con archivos—, pero si el archivo ya no
        # está, no tiene caso seguir preguntando por una venta a la que ya
        # no hay nada que pegarle.
        db.descartar_extraccion(pendiente["id"], tenant_id)
        return Respuesta("Ese archivo ya no lo tengo a la mano. Mándamelo "
                         "otra vez con el nombre del cliente.")

    venta, error = _buscar_venta_para_adjuntar(db, tenant_id, texto)
    if error:
        return error

    tipo = archivos[0].get("tipo") or "otro"
    respuesta = _guardar_archivos_en_venta(db, tenant_id, vendedor, venta,
                                           archivos, tipo, client=client)
    db.descartar_extraccion(pendiente["id"], tenant_id)
    traza.paso("adjuntar", venta=venta["id"], cuantos=len(archivos),
              documento_tipo=tipo, origen="archivo_sin_dueno_resuelto")
    return respuesta


def _primera_liga(texto):
    m = _URL.search(texto or "")
    return m.group(0) if m else None


def _texto_del_archivo(arch, client=None):
    """Lo que dice un archivo ya guardado, si se puede sacar.

    Nunca rompe el adjuntado: que no se pueda leer un PDF no es razón para
    perder el archivo. Sin texto el documento sigue sirviendo para
    descargarlo; solo no se puede preguntar sobre él.

    Un PDF no pasa por `texto_desde_bytes` — ese extractor se escribió para
    el export de WhatsApp (.txt/.zip), que es texto de verdad, y nunca supo
    leer PDFs. No era un descuido: el diseño original de este código es que
    el modelo lee el PDF nativo, sin convertirlo (ver el docstring de
    `media.py`). Lo que faltaba era aplicar esa misma idea AQUÍ: al momento
    de guardar el documento, para poder contestar preguntas sobre él
    después sin tener que reenviarle el archivo entero al modelo cada vez.
    Se detectó en producción con el itinerario de Javier: se adjuntó bien,
    pero `leer_documentos` no encontraba texto y el bot no pudo decir qué
    actividad tenía un día del viaje.
    """
    from crm import almacen, media

    try:
        datos = almacen.leer(arch["path"])
    except Exception as e:
        print(f"CRM texto del documento: {e}", flush=True)
        return None

    if media.es_pdf(arch.get("content_type") or "", datos):
        return _transcribir_pdf(datos, client=client)

    try:
        return media.texto_desde_bytes(datos, arch.get("content_type") or "")
    except Exception as e:
        print(f"CRM texto del documento: {e}", flush=True)
        return None


def _textos_de_archivos(archivos, client=None):
    """El texto de cada archivo, por ruta — para guardarlo junto con la
    venta que ese mismo archivo acaba de crear.

    Hace falta porque `confirmar_extraccion` inserta los documentos por SQL
    directo, sin pasar por el modelo: `db.py` no habla con el modelo, a
    propósito. Así que el texto se saca AQUÍ, antes de confirmar, y se le
    pasa ya calculado. Sin esto, el PDF que ORIGINÓ una venta quedaba sin
    texto — mismo bug que el de adjuntar, en la tercera puerta por la que
    puede entrar un documento.
    """
    return {
        arch["path"]: _texto_del_archivo(arch, client=client)
        for arch in (archivos or [])
        if arch.get("path")
    }


def _transcribir_pdf(datos, client=None):
    """El texto de un PDF, para guardarlo y poder contestar sobre él después.

    Modelo de extracción (Sonnet), el mismo que ya lee PDFs en
    `extraer_venta` — es la misma tarea, leer un documento de viaje
    conservando fechas, horarios y precios, así que el mismo modelo aplica.
    Nunca rompe el adjuntado: si el modelo falla, el documento se queda sin
    texto pero el archivo no se pierde.
    """
    import base64

    from crm.extraction import MODELO as MODELO_LECTURA

    client = client or anthropic.Anthropic()
    try:
        resp = client.messages.create(
            model=MODELO_LECTURA,
            max_tokens=4000,
            system=(
                "Transcribe el texto de este documento de viaje tal como "
                "está: fechas, horarios, números de vuelo, nombres, "
                "precios, qué incluye y qué no. No resumas ni interpretes, "
                "solo pon el contenido en texto plano, en el mismo orden "
                "en que aparece."
            ),
            messages=[{
                "role": "user",
                "content": [
                    {
                        "type": "document",
                        "source": {
                            "type": "base64",
                            "media_type": "application/pdf",
                            "data": base64.b64encode(datos).decode("ascii"),
                        },
                    },
                    {"type": "text", "text": "Transcribe este documento."},
                ],
            }],
        )
    except Exception as e:
        print(f"CRM transcribir PDF: {e}", flush=True)
        return None

    from crm import gasto as _gasto
    _gasto.anotar("transcribir_pdf", MODELO_LECTURA, resp.usage,
                  prompt="transcribir_pdf")
    texto = next((b.text for b in resp.content if b.type == "text"), "").strip()
    return texto or None


def _adjuntar_liga(db, tenant, vendedor, pendiente, venta, liga, tipo,
                   client=None):
    """Guarda una liga como documento de la venta, con lo que decía.

    `client` no se usa aquí —`leer_pagina` no habla con el modelo— pero se
    acepta para que la firma sea la misma que la de `_adjuntar_a_venta`, que
    sí lo necesita para el otro camino (archivo vs. liga) de la misma
    decisión.
    """
    from crm import traza

    texto = None
    try:
        from crm.navegador import leer_pagina
        leido = leer_pagina(liga, con_captura=False)
        texto = leido.get("texto") if isinstance(leido, dict) else leido
    except Exception as e:
        print(f"CRM leer liga: {e}", flush=True)

    db.guardar_documento(venta["id"], tenant["id"], liga, liga, tipo=tipo,
                         subido_por=vendedor.get("id"), texto=texto)
    db.descartar_extraccion(pendiente["id"], tenant["id"])
    traza.paso("adjuntar", venta=venta["id"], liga=True, con_texto=bool(texto))

    extra = (" Guardé también lo que decía, para poder contestarte sobre ella."
             if texto else "")
    return Respuesta(
        f"Guardé la liga en la venta de {venta['cliente_nombre']} a "
        f"{venta['destino']}.{extra}"
    )


def _pedir_confirmacion(propuesta, encabezado="Esto entendí"):
    cuerpo = resumen(propuesta)
    return Respuesta(
        texto=f"{encabezado}:\n\n{cuerpo}\n\n¿Lo registro así?",
        plantilla=PLANTILLA_CONFIRMAR,
        variable=cuerpo,
    )


def _fuentes_de(db, extraccion, tenant_id):
    """Junta todo lo que alimentó una extracción: su texto y sus PDFs.

    Sirve para volver a extraer cuando llega material nuevo de la misma
    venta. Se releen los archivos del disco en vez de guardar su contenido,
    porque un PDF en la base de datos es peso muerto.
    """
    from crm import almacen

    texto = extraccion.get("texto_original") or ""
    pdfs = []
    for arch in (extraccion.get("archivos") or []):
        if arch.get("pendiente") or not arch.get("path"):
            continue
        try:
            pdfs.append(almacen.leer(arch["path"]))
        except almacen.ArchivoNoEncontrado:
            continue
    return texto, pdfs


def manejar_mensaje(tenant, vendedor, texto, origen="export", db=None,
                    client=None, boton=""):
    """Procesa un mensaje del usuario y devuelve una `Respuesta`.

    `boton` llega con el identificador del botón que tocó, si tocó alguno.
    Cuando viene, no hace falta clasificar nada: el usuario ya dijo qué
    quiere sin ambigüedad, y eso es más barato y más confiable que
    interpretar texto libre.

    `db` se recibe por parámetro en vez de importarse para que esto se pueda
    probar sin base de datos.
    """
    if db is None:
        import db as db_
        db = db_

    tenant_id = tenant["id"]
    vendedor_id = vendedor["id"]
    texto = (texto or "").strip()

    # Al tocar un botón, WhatsApp manda también su etiqueta como cuerpo del
    # mensaje. Si no se descarta, "Corregir algo" se toma como si fuera la
    # corrección: el modelo no encuentra nada que cambiar y devuelve el mismo
    # resumen, que es exactamente lo que pasaba.
    if boton:
        texto = ""

    pendiente = _pendiente_vigente(db, tenant_id, vendedor_id)

    # ── Lo pendiente no es una venta por revisar: es un archivo esperando
    # a que le digan de quién es. Va antes que todo lo demás porque no
    # comparte nada con el flujo de revisar una venta —ni modelo, ni
    # botones—, solo necesita el texto como término de búsqueda.
    if pendiente and pendiente.get("origen") == "archivo_sin_dueno" and not boton:
        return _resolver_archivo_sin_dueno(db, tenant, vendedor, pendiente,
                                           texto, client=client)

    # ── Hay algo esperando confirmación: esto es una respuesta ──
    if pendiente:
        por_decidir = next(
            (a for a in (pendiente.get("archivos") or []) if a.get("pendiente")),
            None,
        )

        # El usuario está contestando si un archivo nuevo era de la misma
        # venta o de otra.
        if por_decidir:
            if boton == "otra" or (not boton and _clasificar(texto, client=client) == "descartar"):
                return _empezar_con_archivo(
                    db, tenant, vendedor, por_decidir, descartar_pendiente=pendiente,
                    client=client,
                )
            if boton == "misma" or not boton:
                return _sumar_archivo(db, tenant, pendiente, por_decidir, client=client)

        # Una liga sobre algo pendiente es material nuevo de esa misma venta,
        # no una respuesta al resumen. Es el mismo criterio que ya se usa con
        # los archivos: lo pendiente sigue abierto y lo que llega se le suma.
        # Sin esto, la liga caía en el clasificador y nunca se abría — se veía
        # como que el bot repetía el mismo resumen sin hacer nada.
        if not boton and trae_liga(texto):
            return _sumar_liga(db, tenant, pendiente, texto, client=client)

        vigente = pendiente.get("confirmado") or pendiente["propuesta"] or {}
        # La memoria de la conversación es una sola y cuelga del usuario,
        # no de la venta pendiente: sigue existiendo cuando no hay ninguna,
        # que es justo cuando falló.
        ultimo = vendedor.get("ultima_conversacion") or ""

        # Un botón no necesita modelo: el usuario ya dijo qué quiere sin
        # ambigüedad, y preguntárselo a un modelo es pagar por una duda que
        # no existe.
        if boton == "descartar":
            db.descartar_extraccion(pendiente["id"], tenant_id)
            return Respuesta("De acuerdo, no la registro.")
        if boton == "corregir":
            return Respuesta("Dime qué está mal y lo corrijo.")

        if boton == "confirmar":
            accion, cambios = "registrar", {}
        else:
            # Una sola pregunta al modelo, con herramientas. Antes eran tres
            # en fila —clasifica, corrige, y la frase la escribía el código—
            # y todos los bugs vivían en las costuras entre ellas. Ver
            # crm/turno.py para el porqué.
            from crm.turno import resolver
            from crm.extraction import hoy as _hoy
            accion, cambios, dicho = resolver(
                vigente, texto, ultimo=ultimo,
                agencia=tenant.get("name", "la agencia"),
                vendedor=vendedor.get("nombre", "el usuario"),
                tono=INSTRUCCIONES_TONO, hoy=_hoy().isoformat(), client=client)

            if accion == "hablar":
                return Respuesta(dicho or "¿Me lo repites?")

            if accion == "adjuntar":
                return _adjuntar_a_venta(db, tenant, vendedor, pendiente,
                                         cambios, client=client)

            if accion == "corregir":
                nueva = dict(vigente)
                nueva.update(cambios)
                db.guardar_borrador(pendiente["id"], tenant_id, nueva)
                return _pedir_confirmacion(nueva, "Corregido")

        if accion == "descartar":
            db.descartar_extraccion(pendiente["id"], tenant_id)
            return Respuesta("De acuerdo, no la registro.")

        # ── Las dos rejas del registro ──
        #
        # Aquí abajo ya no hay modelo. Que una venta sin dinero no sirva es
        # una decisión del negocio, no una opinión que deba tener distinta
        # cada vez; y que no se registre dos veces la misma venta es una
        # consulta SQL, no una lectura de lenguaje. Las dos avisan UNA vez y
        # si el usuario insiste, se registra: es su venta.

        from crm import traza
        repetida = (None if pendiente.get("duplicado_avisado")
                    else db.venta_duplicada(tenant_id, vigente))
        if repetida:
            db.marcar_duplicado_avisado(pendiente["id"], tenant_id)
            traza.paso("reja", cual="duplicado", resultado="avisa")
            return Respuesta(_aviso_repetida(vigente, repetida))

        # Esta reja se quitó a propósito una vez, para ver si el modelo
        # preguntaba por el dinero con su propio criterio. No lo hizo, y la
        # razón no es que le falte criterio: es que un botón "Registrar" no
        # pasa por el modelo —no hay nada ambiguo que interpretar— así que en
        # ese camino ni siquiera está presente. Sin la reja, cinco de seis
        # casos registraron al primer toque con el dinero vacío.
        #
        # En el camino de texto sí preguntó solo, y muy bien: "Sí, tienes
        # razón, me faltó la comisión". Por eso el dato también vive en el
        # prompt del turno: ahí el modelo lo usa, aquí lo garantiza el código.
        faltan = _falta_lo_importante(vigente)
        if faltan and not pendiente.get("precio_preguntado"):
            db.marcar_precio_preguntado(pendiente["id"], tenant_id)
            traza.paso("reja", cual="faltantes", resultado="pregunta",
                       campos=[d[0] for d in faltan])
            return Respuesta(_pregunta_faltantes(faltan))

        # La fecha límite tiene su propio turno porque solo se vuelve
        # preguntable después de saber que la venta está vendida — y eso se
        # supo en la vuelta anterior, que ya se gastó preguntando justamente
        # eso. Con una sola bandera, "¿ya la vendiste?" consumía el único
        # turno y la fecha no se preguntaba nunca.
        solo_limite = [d for d in faltan if d[0] == "fecha_limite_pago"]
        if solo_limite and not pendiente.get("limite_preguntado"):
            db.marcar_limite_preguntado(pendiente["id"], tenant_id)
            traza.paso("reja", cual="fecha_limite_pago", resultado="pregunta")
            return Respuesta(_pregunta_faltantes(solo_limite))

        # Registrar habiendo preguntado ya es el usuario insistiendo. Esa
        # proporción es la que dice si la reja ayuda o estorba: si casi
        # siempre insiste, está de más.
        if faltan:
            traza.paso("reja", cual="faltantes", resultado="insiste",
                       campos=[d[0] for d in faltan])

        textos = _textos_de_archivos(pendiente.get("archivos"), client=client)
        db.confirmar_extraccion(pendiente["id"], tenant_id, vigente,
                                textos_por_ruta=textos)
        # El folio se sigue asignando y se ve en el panel, pero aquí no se
        # dice: el usuario acaba de registrar una venta, no de sacar un
        # turno.
        return Respuesta("Registrada.")

    # ── No hay nada pendiente: el mensaje es material nuevo ──

    # Un botón sin nada pendiente es un botón viejo: el usuario tocó el de
    # un mensaje de ayer, o la venta ya se resolvió desde otro lado. No hay
    # a qué aplicarlo, y mandarlo al enrutador con el texto vacío rompe la
    # llamada al modelo.
    if boton or not texto:
        return Respuesta(
            "Esa venta ya se resolvió. Si quieres registrar otra, dime los "
            "datos o envíame el documento."
            if boton else
            "Dime qué vendiste y lo registro."
        )

    # La señal que se le enseña al usuario. Existe una sola y solo para el
    # único caso donde la plataforma falla: WhatsApp no entrega .zip ni .txt,
    # así que el export de una conversación no hay forma de mandarlo por
    # aquí. Un PDF o una foto llegan directo y no necesitan señal ninguna —
    # se mandan y ya.
    #
    # Va antes del enrutador y no dentro del prompt: es instantáneo, no
    # cuesta un token y no se equivoca nunca. El modelo sigue atendiendo a
    # quien no se sepa la palabra y escriba "tengo un zip" o "cómo te mando
    # el archivo".
    if _pide_liga(texto):
        return _respuesta_liga(tenant_id, vendedor_id)

    accion, respuesta = _enrutar(
        tenant, vendedor, texto,
        ultimo=vendedor.get("ultima_conversacion") or "", client=client)

    if accion == "consultar":
        # Consultar no se resuelve en una llamada como el resto: para saber
        # a qué hora sale el vuelo de Javier hay que ir a buscar a Javier
        # primero. Eso vive en crm/consulta.py, que es un ciclo corto con
        # tope de vueltas.
        from crm.consulta import atender
        from crm.extraction import hoy as _hoy
        texto_resp, _, adjunto = atender(
            texto, tenant, vendedor, db, tono=INSTRUCCIONES_TONO,
            ultimo=vendedor.get("ultima_conversacion") or "",
            hoy=_hoy().isoformat(), client=client)
        # El intercambio no se guarda aquí. Lo guarda quien manda la
        # respuesta —app.py::_responder_vendedor—, que es el único punto por
        # el que sale todo lo que el usuario lee. Escribirlo también aquí
        # dejaba la mitad de la conversación con memoria y la otra mitad sin
        # ella, según por qué rama hubiera pasado.
        return Respuesta(texto_resp or
                         "No encontré esa venta. Dime el nombre del cliente "
                         "o el destino y la busco otra vez.",
                         adjunto=adjunto)

    if accion == "liga":
        return _respuesta_liga(tenant_id, vendedor_id)

    if accion == "responder":
        # El "no entendí" es donde más se descubre la señal: quien cae aquí
        # muchas veces es justo el que quería mandar un archivo y no supo
        # cómo. Una palabra que solo vive en la capacitación se pierde con la
        # rotación de usuarios; esta se enseña sola.
        return Respuesta(respuesta or (
            "No entendí. Dime qué vendiste y lo registro, o mándame la "
            "cotización. Si tienes la conversación exportada, escribe *zip* "
            "y te paso el enlace."
        ))

    con_liga = trae_liga(texto)
    if con_liga:
        propuesta, modelo, _ = _extraer_de_liga(texto, client=client)
    else:
        venta, modelo = extraer_venta(texto, origen=origen, client=client)
        propuesta = venta.model_dump(mode="json")
    if con_liga and _liga_no_dio_nada(propuesta):
        return Respuesta(AVISO_LIGA_VACIA)
    if _falta_lo_minimo(propuesta):
        return Respuesta(
            "Leí el mensaje pero no encontré de qué venta se trata. Me falta "
            "al menos quién es el cliente o a dónde viaja."
        )

    db.crear_extraccion(tenant_id, texto, "link" if con_liga else origen,
                        propuesta, modelo, vendedor_id=vendedor_id)
    return _pedir_confirmacion(
        propuesta, "Abrí el enlace. Esto entendí" if con_liga else "Esto entendí")


AVISO_LIGA_VACIA = (
    "Abrí el enlace pero no traía los datos: esa página los arma en el "
    "navegador y desde aquí solo llega la plantilla vacía. Si el portal permite "
    "descargar la cotización en PDF, envíamela y así la leo completa."
)


def _no_aporto_nada(anterior, nueva):
    """La liga se leyó pero no agregó nada que no se supiera ya.

    Hay que compararlo contra lo anterior y no mirar solo el resultado. Si la
    conversación ya traía fechas y viajeros, el resultado combinado se ve
    lleno aunque la liga haya devuelto plantillas vacías — y así el respaldo
    del navegador nunca se disparaba, que es justo lo que pasó la primera vez
    que se probó con una venta ya empezada.
    """
    if not anterior:
        return _liga_no_dio_nada(nueva)
    interesantes = ("precio_venta", "costo", "comision", "hotel", "fecha_ida",
                    "fecha_vuelta", "nombre_cliente", "telefono_cliente",
                    "adultos", "categoria_hotel")
    return not any(nueva.get(c) and not anterior.get(c) for c in interesantes)


def _extraer_de_liga(texto, base="", pdfs=None, client=None, anterior=None,
                     usar_cache=True):
    """Lee la liga, y si no suelta nada, la abre con un navegador de verdad.

    La cascada importa: la lectura sin navegador es rápida y gratis y sirve
    para la mayoría. Solo cuando vuelve vacía —porque el portal arma la
    página con JavaScript— se levanta Chromium, que cuesta memoria y unos
    segundos. Así el caso común no paga por el caso difícil.
    """
    pdfs = pdfs or []
    entrada = f"{base}\n\n{texto}" if base else texto
    venta, modelo = extraer_venta(entrada, origen="link", client=client,
                                  pdf=pdfs, leer_urls=True)
    propuesta = venta.model_dump(mode="json")
    if not _no_aporto_nada(anterior, propuesta):
        return propuesta, modelo, False

    from crm.navegador import leer_pagina, NoSePudoLeer
    liga = _URL.search(texto)
    if not liga:
        return propuesta, modelo, False
    try:
        renderizado, captura = leer_pagina(liga.group(0))
    except NoSePudoLeer as e:
        print(f"CRM navegador: {e}", flush=True)
        return propuesta, modelo, False

    venta, modelo = extraer_venta(
        f"{entrada}\n\n[Contenido de la página, ya cargada en un navegador]:\n"
        f"{renderizado}",
        origen="link", client=client, pdf=pdfs, usar_cache=usar_cache,
        # La captura va junto al texto, no en su lugar. El texto trae los
        # datos ordenados y es barato de leer; la imagen trae lo que el
        # portal dibujó en vez de escribir —el logo del proveedor, sin ir más
        # lejos— que en el volcado de texto sencillamente no existe.
        imagenes=[(captura, "image/png")] if captura else None,
    )
    return venta.model_dump(mode="json"), modelo, True


def _sumar_liga(db, tenant, pendiente, texto, client=None):
    """La liga que acaba de llegar es de la venta que está pendiente.

    Pasa seguido: el usuario sube la conversación con su cliente y después
    manda la cotización del mayorista, que es donde están los montos. Se
    vuelve a extraer con todo junto y la liga abierta.
    """
    tenant_id = tenant["id"]
    completo = db.get_extraccion(pendiente["id"], tenant_id)
    base, pdfs = _fuentes_de(db, completo, tenant_id)
    anterior = pendiente.get("confirmado") or pendiente.get("propuesta") or {}
    nueva, _, _ = _extraer_de_liga(
        f"[El usuario manda además esta liga de la misma venta. Ábrela y "
        f"completa lo que falte]: {texto}",
        base=base, pdfs=pdfs, client=client, anterior=anterior,
    )
    # Si ni con navegador aportó nada, no se toca el borrador: se avisa y ya.
    # Pisar lo que ya se tenía con una lectura vacía sería perder información.
    if _no_aporto_nada(anterior, nueva):
        return Respuesta(AVISO_LIGA_VACIA)
    db.guardar_borrador(pendiente["id"], tenant_id, nueva)
    return _pedir_confirmacion(nueva, "Abrí el enlace y lo uní con lo anterior")


def _sumar_archivo(db, tenant, pendiente, archivo, client=None):
    """El archivo nuevo era de la misma venta: se re-extrae con todo junto.

    Esta es la combinación que más vale: la conversación trae el acuerdo, las
    fechas y lo que se habló; la cotización en PDF trae los montos exactos
    con costo y comisión. Ninguna de las dos por separado da el registro
    completo.
    """
    from crm import almacen

    tenant_id = tenant["id"]
    completo = db.get_extraccion(pendiente["id"], tenant_id)
    base, pdfs = _fuentes_de(db, completo, tenant_id)
    try:
        pdfs = pdfs + [almacen.leer(archivo["path"])]
    except almacen.ArchivoNoEncontrado:
        return Respuesta("No encuentro ese archivo. ¿Puedes enviarlo de nuevo?")

    venta, _ = extraer_venta(
        f"{base}\n\n[Se suma otro documento de la misma venta.]",
        origen=completo.get("origen", "export"), client=client, pdf=pdfs,
    )
    nueva = venta.model_dump(mode="json")
    db.guardar_borrador(pendiente["id"], tenant_id, nueva)
    db.marcar_archivo_decidido(pendiente["id"], tenant_id, archivo["path"])
    return _pedir_confirmacion(nueva, "Uní los dos. Esto entendí")


def _empezar_con_archivo(db, tenant, vendedor, archivo, descartar_pendiente=None,
                         client=None):
    """El archivo nuevo era de otra venta: se cierra la anterior y se abre una."""
    from crm import almacen

    tenant_id = tenant["id"]
    if descartar_pendiente:
        db.descartar_extraccion(descartar_pendiente["id"], tenant_id)

    try:
        datos = almacen.leer(archivo["path"])
    except almacen.ArchivoNoEncontrado:
        return Respuesta("No encuentro ese archivo. ¿Puedes enviarlo de nuevo?")

    venta, modelo = extraer_venta(origen="pdf", pdf=datos, client=client)
    propuesta = venta.model_dump(mode="json")
    db.crear_extraccion(
        tenant_id, f"[PDF] {archivo.get('nombre')}", "pdf", propuesta, modelo,
        vendedor_id=vendedor["id"],
        archivos=[{"path": archivo["path"], "nombre": archivo.get("nombre"),
                   "tipo": "cotizacion"}],
    )
    return _pedir_confirmacion(propuesta, "De acuerdo, entonces es otra. Esto entendí")


def manejar_archivo(tenant, vendedor, datos, nombre, content_type="", db=None,
                    client=None):
    """Procesa un archivo que mandó el usuario y devuelve una `Respuesta`.

    Lo llaman los dos caminos por los que puede entrar un archivo: el adjunto
    de WhatsApp —hoy solo PDF, que es el único tipo que la plataforma
    entrega— y la subida por navegador, que acepta cualquier cosa incluido el
    .zip del export.

    Si ya había una venta esperando confirmación, no se asume nada: se
    pregunta con botones si el archivo es de esa misma venta o de otra. El
    estado ya da la pista —lo confirmado está cerrado, lo pendiente sigue
    abierto— pero preguntar cuesta un mensaje y equivocarse cuesta una venta
    mal registrada.
    """
    if db is None:
        import db as db_
        db = db_
    from crm import almacen
    from crm.media import es_pdf, texto_desde_bytes

    tenant_id = tenant["id"]
    vendedor_id = vendedor["id"]
    pdf = es_pdf(content_type, datos)

    if pdf:
        ruta = almacen.guardar(tenant_id, nombre or "documento.pdf", datos)
    else:
        # Un export no se guarda: es la conversación de un cliente, dato
        # personal sin valor documental. Un PDF sí, porque un voucher o una
        # cotización son justo lo que después se le reenvía al cliente.
        ruta = None

    pendiente = _pendiente_vigente(db, tenant_id, vendedor_id)
    if pendiente and pdf:
        db.agregar_archivo_a_extraccion(
            pendiente["id"], tenant_id,
            {"path": ruta, "nombre": nombre, "tipo": "cotizacion", "pendiente": True},
        )
        return Respuesta(
            texto=(f"Recibí {nombre}. Tienes una venta sin registrar: "
                   "¿es de la misma o es otra? Responde *la misma* o *es otra*."),
            plantilla=PLANTILLA_MISMA,
            variable=nombre,
        )

    if pdf:
        venta, modelo = extraer_venta(origen="pdf", pdf=datos, client=client)
        propuesta = venta.model_dump(mode="json")
        if _falta_lo_minimo(propuesta):
            almacen.borrar(ruta)
            return Respuesta("Leí el PDF pero no encontré de qué venta se trata. "
                             "Dime los datos y la registro.")
        db.crear_extraccion(
            tenant_id, f"[PDF] {nombre}", "pdf", propuesta, modelo,
            vendedor_id=vendedor_id,
            archivos=[{"path": ruta, "nombre": nombre, "tipo": "cotizacion"}],
        )
        return _pedir_confirmacion(propuesta, "Leí el PDF. Esto entendí")

    texto = texto_desde_bytes(datos, content_type)
    if pendiente:
        # Un export llegando sobre algo pendiente se trata como corrección:
        # es material de la misma venta salvo que el usuario diga otra cosa.
        completo = db.get_extraccion(pendiente["id"], tenant_id)
        _, pdfs = _fuentes_de(db, completo, tenant_id)
        venta, _ = extraer_venta(texto, origen="export", client=client, pdf=pdfs)
        nueva = venta.model_dump(mode="json")
        db.guardar_borrador(pendiente["id"], tenant_id, nueva)
        return _pedir_confirmacion(nueva, "Uní la conversación con lo anterior")

    venta, modelo = extraer_venta(texto, origen="export", client=client)
    propuesta = venta.model_dump(mode="json")
    if _falta_lo_minimo(propuesta):
        return Respuesta("Leí la conversación pero no encontré de qué venta se "
                         "trata. Dime los datos y la registro.")
    db.crear_extraccion(tenant_id, texto, "export", propuesta, modelo,
                        vendedor_id=vendedor_id)
    return _pedir_confirmacion(propuesta, "Ya leí la conversación. Esto entendí")


def bienvenida(tenant, vendedor, tenant_id, vendedor_id, client=None):
    """Lo que ve un usuario la primera vez que escribe, y nunca más.

    La escribe el modelo, no está escrita aquí. Un texto fijo redactado por
    un programador acaba explicando la plomería —qué formatos entrega
    WhatsApp, por qué hay un enlace— que es justo lo que al usuario no le
    importa. Y encima envejece: el día que el asistente sepa hacer más
    cosas, el saludo seguiría hablando solo de la primera.

    Se le da lo que puede hacer hoy y las reglas de tono, y él lo cuenta con
    sus palabras. Sale distinto cada vez, y eso está bien.
    """
    from crm.subida import liga_de_subida

    client = client or anthropic.Anthropic()
    # Ya no lleva el enlace: una liga firmada en el primer mensaje caduca
    # antes de que la use, y la palabra "zip" se la da cuando la necesite.
    sistema = INSTRUCCIONES_BIENVENIDA.format(
        agencia=tenant.get("name") or "la agencia",
        vendedor=(vendedor.get("nombre") or "").split(" ")[0] or "Un usuario",
        tono=INSTRUCCIONES_TONO,
    )
    try:
        # Haiku no sostiene las restricciones aquí: se saltaba el enlace,
        # se iba al rioplatense e inventaba canales que no existen. Esta
        # llamada ocurre UNA vez por usuario en toda su vida y es su primera
        # impresión del producto, así que el modelo bueno se justifica solo.
        from crm.extraction import MODELO
        resp = client.messages.create(
            model=MODELO,
            max_tokens=500,
            system=sistema,
            messages=[{"role": "user", "content": "Preséntate."}],
        )
        from crm import gasto as _gasto
        _gasto.anotar("bienvenida", MODELO, resp.usage, prompt=sistema)
        texto = next((b.text for b in resp.content if b.type == "text"), "").strip()
    except Exception as e:
        print(f"CRM bienvenida error: {e}", flush=True)
        texto = ""

    # Si el modelo falla, se saluda sin más. Es preferible a no contestar, y
    # el usuario puede empezar a usarlo igual: el asistente entiende lo que
    # le manden sin necesidad de instrucciones.
    return texto or (
        f"Hola {(vendedor.get('nombre') or '').split(' ')[0]}. Soy el asistente de "
        f"{tenant.get('name') or 'la agencia'}. Envíame la información de una venta "
        "—escrita, en PDF, en una captura o en un enlace— y la dejo registrada."
    )


def manejar_lote(tenant, vendedor, mensajes, db=None, client=None, boton=""):
    """Procesa de un tirón todo lo que el usuario mandó en ráfaga.

    Existe por un caso real: Gisela mandó el voucher del vuelo y el del hotel
    con dos segundos de diferencia, y como cada mensaje se procesó por su
    lado, acabaron siendo dos ventas distintas. Ninguna de las dos llamadas
    al modelo vio jamás al otro PDF, así que no había inteligencia que lo
    salvara — hay que ponerlos en el mismo contexto.

    Un lote puede traer texto, PDFs e imágenes mezclados. Todo va junto a la
    misma extracción.
    """
    if db is None:
        import db as db_
        db = db_
    from crm import almacen
    from crm.media import es_pdf, tipo_de_imagen, es_imagen, texto_desde_bytes

    tenant_id = tenant["id"]
    vendedor_id = vendedor["id"]

    textos = [m["texto"].strip() for m in mensajes if (m.get("texto") or "").strip()]
    con_archivo = [m for m in mensajes if m.get("archivo_path")]

    # Sin archivos es el camino de siempre, con los textos pegados: alguien
    # que escribe la venta en tres mensajes seguidos también se beneficia.
    if not con_archivo:
        return manejar_mensaje(tenant, vendedor, "\n".join(textos), db=db,
                               client=client, boton=boton)

    pdfs, imagenes, archivos_meta, textos_de_export = [], [], [], []
    for m in con_archivo:
        try:
            datos = almacen.leer(m["archivo_path"])
        except almacen.ArchivoNoEncontrado:
            continue
        tipo = m.get("content_type") or ""
        nombre = m.get("archivo_nombre") or "documento"
        if es_pdf(tipo, datos):
            pdfs.append(datos)
            archivos_meta.append({"path": m["archivo_path"], "nombre": nombre,
                                  "tipo": "cotizacion"})
        elif es_imagen(tipo, datos):
            imagenes.append((datos, tipo_de_imagen(tipo, datos)))
            archivos_meta.append({"path": m["archivo_path"], "nombre": nombre,
                                  "tipo": "otro"})
        else:
            # Un export de conversación: se lee el texto y el archivo no se
            # conserva. Es la charla de un cliente, dato personal sin valor
            # documental — a diferencia de un voucher, que sí se le reenvía.
            try:
                textos_de_export.append(texto_desde_bytes(datos, tipo))
            except Exception:
                continue
            almacen.borrar(m["archivo_path"])

    if not (pdfs or imagenes or textos_de_export):
        return Respuesta("No pude leer lo que enviaste. ¿Puedes reenviarlo?")

    entrada = "\n\n".join(textos_de_export + textos)
    documentales = pdfs or imagenes

    pendiente = _pendiente_vigente(db, tenant_id, vendedor_id)
    if pendiente and documentales:
        # Con algo sin confirmar, no se asume: se pregunta si el material
        # nuevo es de esa misma venta. El estado ya da la pista —lo
        # confirmado está cerrado— pero equivocarse cuesta una venta mal
        # registrada y preguntar cuesta un mensaje.
        for meta in archivos_meta:
            db.agregar_archivo_a_extraccion(
                pendiente["id"], tenant_id, dict(meta, pendiente=True))
        cuantos = len(archivos_meta)
        que = "ese archivo" if cuantos == 1 else f"esos {cuantos} archivos"
        return Respuesta(
            texto=(f"Recibí {que}. Tienes una venta sin registrar: ¿son de la "
                   "misma o es otra? Responde *la misma* o *es otra*."),
            plantilla=PLANTILLA_MISMA,
            variable=", ".join(a["nombre"] for a in archivos_meta)[:200],
        )

    # Sin nada pendiente que confirmar, el archivo por default se lee como
    # cotización nueva — pero si el mensaje que lo acompaña dice de quién es
    # ("es el itinerario de Javier"), es una venta que ya existe y no una
    # por registrar. Es el caso normal: el itinerario llega días o semanas
    # después de que la venta se cerró, no hay ninguna extracción abierta.
    #
    # Se llama SIEMPRE que hay documentales, con texto o sin él — no solo
    # cuando hay caption. WhatsApp rellena el mensaje con el nombre del
    # archivo cuando alguien reenvía sin escribir nada, y ese nombre por sí
    # solo ya es una pista ("itinerario_completo..." no es lo mismo que
    # "cotizacion_nueva..."); limitar esto a cuando hay texto se comía esa
    # pista justo en el caso que pasó en producción dos veces la misma noche.
    if documentales:
        nombres = [a.get("nombre") for a in archivos_meta if a.get("nombre")]
        datos_adjunto = _clasificar_archivo_caption(
            "\n".join(textos), nombres_archivo=nombres, client=client)
        # `is not None`, no un `if` a secas: `_clasificar_archivo_caption`
        # devuelve `{}` —un diccionario vacío, que Python trata como falso—
        # cuando sabe que es una venta existente pero no de cuál. Un `if
        # datos_adjunto:` se comía justo esa respuesta y volvía a caer en
        # extracción, el mismo bug que esto se construyó para evitar.
        if datos_adjunto is not None:
            return _adjuntar_archivo_suelto(db, tenant, vendedor,
                                            datos_adjunto, archivos_meta,
                                            client=client)

    origen = "pdf" if pdfs else ("imagen" if imagenes else "export")
    etiqueta = ("[Documentos de una misma venta]" if len(documentales) > 1
                else "")
    venta, modelo = extraer_venta(
        f"{etiqueta}\n{entrada}".strip(), origen=origen, client=client,
        pdf=pdfs, imagenes=imagenes,
    )
    propuesta = venta.model_dump(mode="json")
    if _falta_lo_minimo(propuesta):
        for meta in archivos_meta:
            almacen.borrar(meta["path"])
        return Respuesta("Lo leí pero no encontré de qué venta se trata. "
                         "Dime los datos y la registro.")

    db.crear_extraccion(
        tenant_id, entrada or f"[{cantidad_texto(archivos_meta)}]", origen,
        propuesta, modelo, vendedor_id=vendedor_id, archivos=archivos_meta,
    )
    encabezado = ("Leí los documentos. Esto entendí" if len(documentales) > 1
                  else "Esto entendí")
    return _pedir_confirmacion(propuesta, encabezado)


def cantidad_texto(archivos):
    nombres = ", ".join(a.get("nombre") or "documento" for a in archivos)
    return nombres[:200]
