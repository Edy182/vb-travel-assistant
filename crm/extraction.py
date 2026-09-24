"""Extracción de una venta a partir de texto libre.

El contrato de este módulo es `VentaExtraida`: la forma exacta que la IA
está obligada a devolver. No es una sugerencia dentro del prompt — se
manda como esquema a la API y el modelo no puede responder otra cosa.
Ese es el punto: el resultado nunca es texto libre que alguien tenga que
interpretar, sino un objeto que o valida o truena.

La entrada es texto venga de donde venga:

  - un export de conversación de WhatsApp (el vendedor reenvía el .txt),
  - la transcripción de una nota de voz (vendió por teléfono y dicta los
    datos al bot),
  - algo capturado a mano en el panel.

Por eso la función no sabe nada de WhatsApp ni de audio: recibe texto. El
origen se guarda aparte, en `extracciones.origen`, porque a la hora de
medir calidad importa distinguir si falla con audios o con exports — son
problemas distintos y se arreglan distinto.

Nada de lo que sale de aquí se guarda como venta sin que un humano lo
confirme. Ver docs/crm/schema_v0.sql, tabla `extracciones`.
"""

import base64
import json
import hashlib
import os
from datetime import date
from typing import List

import anthropic
from pydantic import BaseModel, Field

# Opus 5 mientras no exista el eval. La tentación es arrancar con un modelo
# barato, pero sin forma de medir no sabrías qué estás perdiendo. Primero se
# acumulan correcciones reales de vendedores, y con esos datos se prueba si
# un modelo más barato aguanta.
# Sonnet 5 en vez de Opus: $2/$10 por millón contra $5/$25. La entrada es el
# 94% del recibo de una extracción —56 mil tokens de una conversación larga—
# así que esto corta el 60% de la línea que de verdad pesa, algo que ninguna
# configuración de esfuerzo podía tocar.
#
# En la regresión da 3/4 contra 4/4 de Opus, y su único fallo de fondo es
# cosmético: escribe "Los Cabos, BCS" donde el caso dice "Los Cabos". No se
# equivoca de destino, lo escribe con el estado. Decisión de Edgar con ese
# dato sobre la mesa.
MODELO = os.getenv("CRM_EXTRACTION_MODEL", "claude-sonnet-5")

# La zona de la agencia, no la de la máquina. `date.today()` en Railway da
# UTC, así que a las 6 de la tarde en México el servidor ya cree que es
# mañana — y eso es justo la hora pico de una agencia de viajes. Con eso,
# "el viernes que viene" se resuelve un día corrido, y de paso el caché de
# extracción cambia de llave a media tarde: calentarlo desde una laptop en
# México nunca pegaba con lo que calcula el servidor.
ZONA = os.getenv("CRM_TZ", "America/Mexico_City")


def hoy():
    """La fecha de hoy donde está la agencia.

    Si la zona no se puede resolver —Windows no trae la base de datos de
    zonas y el contenedor podría no tenerla— cae a UTC-6, que es la Ciudad de
    México todo el año desde que México dejó el horario de verano en 2022.
    Un respaldo fijo es preferible a tronar por una tabla que falta.
    """
    from datetime import datetime, timedelta, timezone
    try:
        from zoneinfo import ZoneInfo
        return datetime.now(ZoneInfo(ZONA)).date()
    except Exception:
        return datetime.now(timezone(timedelta(hours=-6))).date()

# Opus 5 trae el razonamiento adaptativo encendido por defecto y al esfuerzo
# más alto. Esos tokens se cobran a precio de salida —cinco veces la entrada—
# y aquí no compran nada: extraer una venta es copiar datos que ya están
# escritos, no resolver un problema. La regla del contrato es literalmente
# "el dinero no se calcula, se copia".
#
# Con `low` el modelo sigue leyendo igual de bien y deja de pagar por pensar.
# Si alguna vez hace falta subirlo, se mide con evals/crm/run.py antes.
ESFUERZO = {"effort": "low"}

ORIGENES = ("export", "audio", "manual", "pdf", "link", "imagen")


class VentaExtraida(BaseModel):
    """Lo que la IA saca de una conversación. Espejo de la tabla `ventas`.

    Casi todo puede venir vacío a propósito: una conversación real rara vez
    trae todos los datos, y es mejor devolver ocho campos ciertos y cuatro
    vacíos que doce donde cuatro son inventados. El vendedor completa lo que
    falte en la pantalla de confirmación.

    Todos los campos son obligatorios y ninguno es `Optional`. No es
    descuido, son dos límites de la API que se descubrieron probando: rechaza
    esquemas con más de 16 campos de tipo unión —un `Optional` es una unión—
    y también rechaza por "demasiado complejo" cuando los campos traen valor
    por omisión, porque eso los vuelve opcionales en el esquema.

    Así que el modelo siempre devuelve los veinte campos, y el "no se
    mencionó" se codifica con el valor vacío de cada tipo: cadena vacía en
    texto y fechas, cero en números, lista vacía en edades.

    Se puede porque en este dominio el cero no es un valor legítimo: no hay
    ventas de cero adultos ni de cero pesos. El día que exista un campo donde
    cero signifique algo, ese campo necesita otra representación.
    """

    # ── Cliente ──
    nombre_cliente: str = Field(
        ..., description="Nombre de la persona que compra el viaje."
    )
    telefono_cliente: str = Field(
        ..., description="Teléfono del cliente si aparece en la conversación."
    )

    # ── Viaje ──
    destino: str = Field(
        ...,
        description=(
            "Ciudad o región, como la nombraría una persona: 'Cancún', "
            "'Riviera Maya', 'Los Cabos' — sin el estado ni el país. NUNCA un "
            "nombre de hotel ni de cadena hotelera — eso va en `hotel`."
        ),
    )
    fecha_ida: str = Field(
        ..., description="Fecha de salida, formato YYYY-MM-DD.")
    fecha_vuelta: str = Field(
        ..., description="Fecha de regreso, formato YYYY-MM-DD.")
    adultos: int = Field(
        ..., description="Número de adultos. 0 si no se menciona.")
    ninos: int = Field(
        ..., description="Número de menores. 0 si no se menciona.")
    edades_ninos: List[int] = Field(
        ..., description="Edades de los menores. Lista vacía si no se mencionan."
    )
    categoria_hotel: str = Field(
        ..., description="Categoría: '3 estrellas', '4 estrellas', '5 estrellas', 'lujo'."
    )
    hotel: str = Field(
        ..., description="Nombre del hotel, si se menciona uno concreto."
    )
    tipo: str = Field(
        ...,
        description=(
            "Qué incluye: 'todo incluido + vuelo', 'hotel + vuelo', 'solo hotel'. "
            "En esta industria 'paquete' siempre incluye vuelo."
        ),
    )
    ciudad_salida: str = Field(
        ...,
        description=(
            "Ciudad de donde sale el vuelo, con su nombre completo: "
            "'Ciudad de México', 'Guadalajara', 'Monterrey'. Si el material "
            "trae el código o la sigla del aeropuerto —MEX, AICM, GDL, MTY—, "
            "escribe la ciudad, no el código: quien lee esto es una persona."
        ),
    )

    # ── Dinero ──
    precio_venta: float = Field(
        ...,
        description=(
            "Lo que pagó o va a pagar el cliente, en total. Tiene que ser "
            "una cifra que alguien escribió: NO la calcules sumando "
            "conceptos sueltos. La única cuenta permitida es el precio por "
            "persona: si dice '5,287 por persona' y son 9 pasajeros, son "
            "47583 — ahí los dos factores están escritos y es la cuenta que "
            "haría el vendedor en la calculadora. 0 si no se menciona."
        ),
    )
    costo: float = Field(
        ..., description="Lo que costó el viaje con el proveedor. 0 si no se menciona."
    )
    comision: float = Field(
        ...,
        description=(
            "Lo que se queda la agencia. Solo si se menciona explícitamente: "
            "NO la calcules restando el costo al precio."
        ),
    )
    moneda: str = Field(
        ..., description="MXN o USD.")
    proveedor: str = Field(
        ...,
        description=(
            "Quien le EMITIÓ el documento a la agencia: el portal o la "
            "empresa con la que tiene cuenta. Si la cotización o el voucher "
            "salen de un portal, es ese portal, aunque el vuelo sea de otra "
            "aerolínea — la aerolínea va en el viaje, no aquí. Solo cuando "
            "se compró directo con la aerolínea, es ella. Y nunca la "
            "agencia misma, aunque su nombre aparezca en el documento: ella "
            "vende, no provee."
        ),
    )

    tipo_documento: str = Field(
        ...,
        description=(
            "Qué es el material que estás leyendo, en una palabra: 'voucher' "
            "si es un comprobante de una reserva ya hecha, 'cotizacion' si es "
            "una propuesta de precio, 'itinerario' si es el detalle del viaje, "
            "'conversacion' si es un chat con el cliente, u 'otro'. Tú lo "
            "estás leyendo: no hay que adivinarlo por el nombre del archivo."
        ),
    )

    numero_reserva: str = Field(
        ...,
        description=(
            "El número de reserva o confirmación del proveedor, si el material "
            "lo trae. Es el dato que el cliente pide por teléfono, así que no "
            "debe quedarse enterrado en las notas."
        ),
    )

    # ── Estado ──
    estatus: str = Field(
        ...,
        description=(
            "'cotizada' si solo se pasó precio; 'vendida' si ya apartó o pagó; "
            "'cancelada' si se cayó. Si no queda claro, déjalo vacío."
        ),
    )

    notas: str = Field(
        ..., description="Algo relevante que no cabe en los demás campos."
    )

    # ── Autoevaluación ──
    campos_inciertos: List[str] = Field(
        ...,
        description=(
            "Nombres de los campos que dedujiste sin estar seguro, para que la "
            "pantalla de confirmación los resalte. Es preferible admitir la duda "
            "a acertar de suerte."
        ),
    )


INSTRUCCIONES = """Eres el asistente de una agencia de viajes mexicana. Extraes los \
datos de una venta a partir de una conversación o de un dictado del vendedor. El \
nombre de la agencia sale impreso en los documentos que ella emite —"gestiona tu \
reservación con X", el correo del vendedor— y eso NO la convierte en el proveedor \
del viaje.

Fecha de hoy: {hoy}. Úsala para resolver fechas relativas: si alguien dice "10 al 15 de \
diciembre" sin año y nada indica lo contrario, usa el próximo diciembre.

Las fechas pasadas son legítimas y se respetan tal cual. Esto es un registro de ventas, \
no una cotización: un viaje pudo haber salido la semana pasada o haber terminado el año \
pasado. Nunca muevas una fecha al futuro para "arreglarla".

Reglas que importan:

1. No inventes. Si un dato no está en el texto, déjalo vacío. Un campo vacío le cuesta \
al vendedor diez segundos de captura; un campo inventado le cuesta una venta mal \
registrada que nadie va a notar.

2. `destino` es ciudad o región, nunca un hotel. "Queremos el Xcaret en Riviera Maya" \
significa destino "Riviera Maya" y hotel "Hotel Xcaret".

3. Los montos van sin símbolos ni separadores: "45 mil pesos" son 45000. Si dicen \
"cuarenta y cinco mil", son 45000 también.

4. El dinero no se calcula, se copia. `precio_venta` es una cifra que alguien escribió en el material, no la suma de los conceptos que encuentres; si el viaje creció con extras y nadie escribió el total nuevo, toma la última cifra que sí esté escrita y marca `precio_venta` como incierto. Lo mismo con `comision`: solo si la mencionan, nunca restando el costo al precio.

   Esto es una regla, no una preferencia. De una conversación de cuatro meses con un paquete de 13,188 más extras, sumar da 17,892 — un número que nadie tecleó nunca y que el vendedor no puede reconocer ni corregir porque no sabe de dónde salió.

   La única cuenta permitida es el precio por persona: si dice "5,287 por persona" y son 9 pasajeros, `precio_venta` es 47583. Ahí los dos factores están escritos y la multiplicación es la que haría el vendedor en la calculadora; distinto es elegir qué conceptos sumar, que es una decisión suya. Deja en `notas` el precio unitario.

5. `campos_inciertos` es para la duda real, no para cubrirte. Un campo va ahí solo \
cuando las fuentes se contradicen, cuando el dato es ambiguo de verdad, o cuando lo \
dedujiste a partir de algo débil. Si está escrito en el material, o se desprende de \
algo evidente, NO es incierto — aunque hayas tenido que interpretarlo.

Lo que NO se marca, como ejemplo: la fecha de regreso cuando viene escrita en la \
cotización; el proveedor cuando el documento o el enlace son claramente de esa empresa; \
qué incluye el viaje cuando el material lo dice o se ve solo —una cotización que únicamente \
muestra vuelos es "solo vuelo", eso no es una duda—. Marcar eso hace que el vendedor \
desconfíe de datos correctos, y acabe ignorando la advertencia justo cuando sí importa.

6. La fecha de vuelta es el día en que el vuelo SALE del destino, no el día en que \
aterriza en la ciudad del cliente. Un vuelo que sale el 26 a las 23:55 y llega el 27 a \
la 1:20 es un regreso del 26. Los vuelos de noche que aterrizan de madrugada son de lo \
más común: no uses la fecha de llegada ni marques eso como incierto.

El texto viene de {origen}."""

_ORIGEN_DESC = {
    "export": "un export de conversación de WhatsApp entre el vendedor y su cliente",
    "audio": "la transcripción de una nota de voz donde el vendedor dicta la venta",
    "manual": "notas capturadas por el vendedor",
    "pdf": "un PDF que el vendedor reenvió: la cotización de un mayorista, un "
           "voucher o un itinerario",
    "link": "una liga que el vendedor reenvió, normalmente la cotización que el "
            "mayorista genera para compartir con el cliente",
    "imagen": "una captura de pantalla que mandó el vendedor: la cotización del "
              "portal, el comprobante de pago o la conversación con su cliente",
}


def extraer_venta(texto="", origen="export", client=None, pdf=None,
                  leer_urls=False, imagenes=None, usar_cache=True):
    """Devuelve (VentaExtraida, modelo_usado) a partir de texto libre, de uno
    o varios PDFs, o de una mezcla de ambos.

    El PDF no se convierte a texto de nuestro lado: se le manda al modelo tal
    cual y él lo lee. Eso conserva la maquetación —una cotización de mayorista
    es una tabla con precios, no un párrafo— y ahí es donde se pierde la
    información al extraer el texto plano.

    No decide nada: solo propone. Guardar la propuesta y confirmarla es
    trabajo de quien llama. Lo único que toca de la base es el caché de
    material ya extraído, y eso se apaga con `usar_cache=False` — que es lo
    que hace la regresión, porque un eval que lee del caché mide el caché y
    no el modelo.
    """
    if not (texto or "").strip() and not pdf and not imagenes:
        raise ValueError("hace falta texto, un PDF o una imagen")
    if origen not in ORIGENES:
        raise ValueError(f"origen debe ser uno de {ORIGENES}, no {origen!r}")

    client = client or anthropic.Anthropic()
    sistema = INSTRUCCIONES.format(
        hoy=hoy().isoformat(),
        origen=_ORIGEN_DESC[origen],
    )

    # `pdf` puede ser uno o varios: una venta puede venir de la conversación
    # con el cliente MÁS la cotización del mayorista, y juntas dicen más que
    # cualquiera por separado — la charla trae el acuerdo y las fechas, el
    # documento trae los montos exactos.
    pdfs = [pdf] if isinstance(pdf, (bytes, bytearray)) else list(pdf or [])

    # Las imágenes llegan como (bytes, tipo). Una captura de pantalla de la
    # cotización del portal es de lo más probable que mande una vendedora, y
    # el modelo las lee igual de bien que un PDF: no hace falta OCR ni
    # convertir nada.
    imgs = list(imagenes or [])

    contenido = []
    for uno in pdfs:
        # El bloque del documento va ANTES del texto: el modelo rinde mejor
        # cuando lee primero el material y después la instrucción.
        contenido.append({
            "type": "document",
            "source": {
                "type": "base64",
                "media_type": "application/pdf",
                "data": base64.standard_b64encode(uno).decode("ascii"),
            },
        })
    for datos_img, tipo_img in imgs:
        contenido.append({
            "type": "image",
            "source": {
                "type": "base64",
                "media_type": tipo_img or "image/jpeg",
                "data": base64.standard_b64encode(datos_img).decode("ascii"),
            },
        })

    contenido.append({
        "type": "text",
        "text": (texto or "").strip() or "Extrae los datos de la venta de este documento.",
    })

    # Con `leer_urls`, el modelo abre él mismo las ligas que vengan en el
    # mensaje. Se hace así, y no descargando la página desde nuestro
    # servidor, por dos razones: nos ahorra el riesgo de que alguien mande
    # una liga interna para husmear la red del servidor, y nos ahorra
    # mantener el código de descarga. La herramienta solo abre ligas que ya
    # estaban en la conversación, así que no puede irse a ningún lado que el
    # vendedor no haya escrito.
    #
    # El límite conocido: si la cotización vive detrás del login del
    # mayorista, lo que se lee es la pantalla de acceso. Por eso esto sirve
    # para las ligas públicas que el mayorista genera para compartir con el
    # cliente, que son las que el vendedor reenvía.
    extra = {}
    if leer_urls:
        extra["tools"] = [
            {"type": "web_fetch_20260209", "name": "web_fetch", "max_uses": 3}
        ]

    # Con `leer_urls` el material no viaja en la petición: el modelo abre la
    # página él mismo. Guardar eso sería cachear la web, y la página de
    # mañana puede no ser la de hoy. Se cachea solo lo que va completo en la
    # llamada — cuando el navegador ya trajo el contenido, ese sí.
    if leer_urls:
        usar_cache = False

    clave = _clave_cache(sistema, texto, pdfs, imgs) if usar_cache else None
    if clave:
        guardado = _cache_leer(clave)
        if guardado:
            return guardado

    resp = client.messages.parse(
        model=MODELO,
        max_tokens=4000,
        output_config=ESFUERZO,
        system=sistema,
        messages=[{"role": "user", "content": contenido}],
        output_format=VentaExtraida,
        **extra,
    )
    from crm import gasto as _gasto
    _gasto.anotar("extraccion", MODELO, resp.usage)
    if clave:
        _cache_guardar(clave, resp.parsed_output)
    return resp.parsed_output, MODELO


def _clave_cache(sistema, texto, pdfs, imgs):
    """Huella del material y de cómo se va a leer.

    Entra todo lo que puede cambiar el resultado: el modelo, las
    instrucciones completas —que llevan la fecha de hoy y de qué tipo de
    material se trata— y los bytes exactos de cada pieza. Así, tocar el
    contrato o cambiar de modelo vacía el caché solo, sin versiones que
    alguien tenga que acordarse de subir.
    """
    h = hashlib.sha256()
    h.update(MODELO.encode("utf-8"))
    h.update(sistema.encode("utf-8"))
    # El esquema va en la llave junto con el prompt, y no es un detalle: la
    # mitad del contrato vive en las descripciones de los campos, no en las
    # instrucciones. Cuando se afinó `ciudad_salida` para que escribiera
    # "Guadalajara" y no "GDL", el prompt no cambió ni un byte y el caché
    # siguió sirviendo la lectura vieja — la corrección no existía para quien
    # ya había subido ese material.
    h.update(json.dumps(VentaExtraida.model_json_schema(),
                        sort_keys=True, ensure_ascii=False).encode("utf-8"))
    h.update((texto or "").encode("utf-8"))
    for uno in pdfs:
        h.update(b"pdf")
        h.update(bytes(uno))
    for datos, tipo in imgs:
        h.update((tipo or "").encode("utf-8"))
        h.update(bytes(datos))
    return h.hexdigest()


def _cache_leer(clave):
    """La propuesta guardada, o None. Nunca rompe la extracción."""
    try:
        import db
        guardado = db.cache_extraccion_get(clave)
        if guardado:
            propuesta, modelo = guardado
            return VentaExtraida(**propuesta), modelo
    except Exception as e:
        print(f"CRM cache lectura: {e}", flush=True)
    return None


def _cache_guardar(clave, venta):
    try:
        import db
        db.cache_extraccion_put(clave, venta.model_dump(mode="json"), MODELO)
    except Exception as e:
        print(f"CRM cache escritura: {e}", flush=True)


INSTRUCCIONES_CORRECCION = """El vendedor está revisando una venta que ya extrajiste y \
te dice qué está mal. Tu trabajo es devolver la MISMA venta con su corrección aplicada.

Esto es lo que tienes registrado ahora:

{actual}

Reglas:

1. Cambia SOLO lo que el vendedor menciona. Todo lo demás se devuelve idéntico, campo \
por campo, aunque creas que podría mejorarse. Él está revisando, no pidiéndote otra \
lectura.

2. Si menciona un campo pero no dice cuál es el valor correcto —escribe "precio" o "las \
fechas están mal" sin decir cuáles—, devuelve todo exactamente igual sin cambiar nada. \
Quien pregunta es el sistema, no tú.

3. Interpreta lo que dice en el contexto de la venta. "Son 45 mil" sobre una venta con \
precio es el precio; "3 adultos" es el número de viajeros. Si de verdad no se puede \
saber a qué campo se refiere, no cambies nada.{ultimo}

4. `campos_inciertos` va vacío salvo que la corrección misma sea ambigua. Lo que el \
vendedor acaba de corregir a mano es lo más confiable que tienes: no lo marques.

Fecha de hoy: {hoy}."""


def aplicar_correccion(propuesta, correccion, ultimo="", client=None):
    """Devuelve la propuesta con lo que el vendedor corrigió, y si cambió algo.

    No vuelve a leer el material original. Esa era la primera versión —pegar
    la corrección al final del texto y extraer de nuevo— y funcionaba con un
    dictado corto, pero con una conversación de 92 mil caracteres la frase
    del vendedor quedaba ahogada entre cientos de números y el modelo la
    ignoraba: devolvía el mismo precio, y al segundo intento se inventaba
    otro. Aplicar el cambio sobre lo ya entendido es una operación chica y
    explícita, sin nada que compita con ella.

    Devuelve (nueva_propuesta, cambio_algo).
    """
    client = client or anthropic.Anthropic()
    # Lo último que el bot dijo, porque sin eso la corrección es adivinanza.
    # A "¿cuánto te quedó de comisión?" el vendedor contesta "2 mil usd", y
    # eso suelto no dice si es el precio o la comisión: el modelo no cambiaba
    # nada y el bot le pedía que lo repitiera nombrando el campo. Probado con
    # Opus y con Sonnet: sin la pregunta delante los dos fallan, y con ella
    # los dos aciertan. No era falta de modelo.
    pie = ""
    if ultimo:
        pie = (
            "\n\n5. Lo último que el sistema le dijo fue: "
            f'"{ultimo}". Si su mensaje responde a eso, va al campo que se le '
            "preguntó, aunque no lo nombre."
        )
    actual = json.dumps(
        {k: v for k, v in propuesta.items() if k != "campos_inciertos"},
        ensure_ascii=False, indent=2,
    )
    resp = client.messages.parse(
        model=MODELO,
        max_tokens=4000,
        output_config=ESFUERZO,
        system=INSTRUCCIONES_CORRECCION.format(
            actual=actual, hoy=hoy().isoformat(), ultimo=pie),
        messages=[{"role": "user", "content": correccion}],
        output_format=VentaExtraida,
    )
    from crm import gasto as _gasto
    _gasto.anotar("correccion", MODELO, resp.usage)
    nueva = resp.parsed_output.model_dump(mode="json")

    comparables = [k for k in nueva if k != "campos_inciertos"]
    cambio = any(_distinto(nueva.get(k), propuesta.get(k)) for k in comparables)
    return nueva, cambio


PEDIR_EL_DATO = """El vendedor te dijo que algo está mal en una venta, pero no dijo cuál es el valor bueno. Pregúntaselo.

Esto es lo que tienes registrado:

{actual}

Una sola frase corta, nombrando el dato del que él habló con las palabras que usaría una persona. Si dijo "precio", pregunta por el precio. Si dijo "las fechas" y hay dos, pregunta cuál de las dos. Si no se entiende de qué habla, pídele que te diga el dato y su valor.

No repitas el resumen, no te disculpes, no expliques por qué preguntas. {tono}"""


def pedir_el_dato(propuesta, mensaje, client=None, tono=""):
    """Le pregunta al vendedor el valor que no dio.

    Lo escribe el modelo y no el código porque una frase enlatada obliga al
    vendedor a repetir la palabra que acaba de escribir. Antes era una tabla
    de campos con sus sinónimos, que se rompe con "el importe total" o "lo
    que me quedó"; el modelo ya leyó el mensaje y no necesita la tabla.

    Si algo falla, cae a la frase de siempre: quedarse callado es peor.
    """
    client = client or anthropic.Anthropic()
    actual = json.dumps(
        {k: v for k, v in propuesta.items()
         if k != "campos_inciertos" and v not in (None, "", 0, 0.0, [])},
        ensure_ascii=False, indent=2,
    )
    try:
        resp = client.messages.create(
            model=MODELO,
            max_tokens=300,
            output_config=ESFUERZO,
            system=PEDIR_EL_DATO.format(actual=actual, tono=tono),
            messages=[{"role": "user", "content": mensaje}],
        )
        from crm import gasto as _gasto
        _gasto.anotar("pedir_dato", MODELO, resp.usage)
        texto = next((b.text for b in resp.content if b.type == "text"), "").strip()
        if texto:
            return texto
    except Exception as e:
        print(f"CRM pedir_el_dato: {e}", flush=True)
    return ("Entendí que hay algo que corregir, pero no cuál es el dato "
            "correcto. Dímelo con el valor: por ejemplo \"el precio son "
            "45,000\" o \"son 3 adultos\".")


def _distinto(a, b):
    """Si dos valores del mismo campo son de verdad distintos.

    Comparar el texto de cada uno decía que 0 y 0.0 no son lo mismo, y con
    eso una corrección sin valor —"precio", a secas— parecía haber cambiado
    algo: el bot devolvía el resumen idéntico con "Corregido" encima en vez
    de preguntar cuál era el precio bueno.
    """
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return float(a) != float(b)
    return str(a) != str(b)
