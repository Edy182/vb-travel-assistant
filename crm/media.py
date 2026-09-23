"""Sacar el texto de un archivo que el vendedor reenvía por WhatsApp.

Cuando alguien exporta una conversación de WhatsApp le salen dos opciones:
sin multimedia, que produce un `.txt`, y con multimedia, que produce un
`.zip` con ese mismo `.txt` adentro más las fotos. La gente usa las dos sin
fijarse, así que hay que aceptar ambas.

Twilio no manda el archivo en el webhook: manda una URL que hay que
descargar autenticándose con las credenciales de la cuenta. Por eso estas
funciones reciben el tenant — cada franquicia tiene las suyas.
"""

import io
import time
import zipfile

import requests

# Un export de un chat largo puede pesar bastante. Más allá de esto no vale
# la pena ni descargarlo: son megas de fotos, no de conversación.
MAX_DESCARGA = 20 * 1024 * 1024

# Y del texto en sí, lo que se manda al modelo tiene tope. Un export de dos
# años de conversación no cabe ni aporta: la venta está en lo reciente.
MAX_CARACTERES = 150_000

TIPOS_TEXTO = ("text/plain", "text/csv", "application/octet-stream")
TIPOS_ZIP = ("application/zip", "application/x-zip-compressed", "multipart/x-zip")
TIPOS_AUDIO = ("audio/ogg", "audio/mpeg", "audio/mp4", "audio/amr", "audio/aac", "audio/wav")

# El PDF es el único tipo de documento que sobrevive el viaje por WhatsApp:
# Twilio y Meta lo aceptan, a diferencia del .zip y del .txt. Y no hace falta
# convertirlo — el modelo lo lee tal cual, conservando la maquetación, que en
# una cotización de mayorista es justo donde está la información.
TIPOS_PDF = ("application/pdf",)

# El modelo también ve imágenes, y una captura de pantalla de la cotización
# es de lo más probable que mande una vendedora. WhatsApp las entrega sin
# problema, así que es la pieza multimodal más barata de habilitar.
TIPOS_IMAGEN = ("image/jpeg", "image/jpg", "image/png", "image/webp", "image/gif")
FIRMA_JPEG = bytes([0xFF, 0xD8, 0xFF])
FIRMA_PNG = bytes([0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A])


class MediaNoSoportado(Exception):
    """El archivo llegó bien pero no es algo de lo que se pueda sacar texto."""


def es_audio(content_type):
    return (content_type or "").split(";")[0].strip().lower() in TIPOS_AUDIO


def es_imagen(content_type="", datos=b""):
    """Una captura de pantalla de la cotización es de lo más probable que
    mande una vendedora. Se detecta por el tipo declarado o, cuando Twilio
    lo declara mal, por la firma de los primeros bytes."""
    tipo = (content_type or "").split(";")[0].strip().lower()
    if tipo in TIPOS_IMAGEN:
        return True
    return datos.startswith(FIRMA_JPEG) or datos.startswith(FIRMA_PNG)


def tipo_de_imagen(content_type="", datos=b""):
    tipo = (content_type or "").split(";")[0].strip().lower()
    if tipo in TIPOS_IMAGEN:
        return "image/jpeg" if tipo == "image/jpg" else tipo
    return "image/png" if datos.startswith(FIRMA_PNG) else "image/jpeg"


def es_pdf(content_type="", datos=b""):
    """Por tipo declarado o por los bytes: Twilio a veces manda
    application/octet-stream y hay que mirar el archivo."""
    tipo = (content_type or "").split(";")[0].strip().lower()
    return tipo in TIPOS_PDF or datos[:5] == b"%PDF-"


def _descargar(url, tenant, intentos=4):
    """Baja el archivo de Twilio, reintentando si todavía no está publicado.

    Twilio avisa del mensaje antes de que el archivo esté disponible en su
    liga, así que pedirlo de inmediato puede devolver 404 aunque exista. Le
    pasó a un vendedor mandando dos vouchers: el primero se perdió con un
    "no pude abrir ese archivo" que no era cierto.
    """
    auth = (tenant.get("twilio_account_sid", ""), tenant.get("twilio_auth_token", ""))
    for intento in range(intentos):
        resp = requests.get(url, auth=auth, timeout=60, stream=True)
        if resp.status_code == 404 and intento < intentos - 1:
            time.sleep(1.5 * (intento + 1))
            continue
        break
    resp.raise_for_status()
    datos = b""
    for trozo in resp.iter_content(chunk_size=64 * 1024):
        datos += trozo
        if len(datos) > MAX_DESCARGA:
            raise MediaNoSoportado("el archivo pesa demasiado")
    return datos


def _texto_de_zip(datos):
    """Busca el .txt de la conversación dentro del zip.

    Un export con multimedia trae decenas de imágenes y un solo archivo de
    texto, así que se toma el .txt más grande: en un export real es el de la
    conversación."""
    with zipfile.ZipFile(io.BytesIO(datos)) as z:
        txts = [i for i in z.infolist()
                if i.filename.lower().endswith(".txt") and not i.is_dir()]
        if not txts:
            raise MediaNoSoportado("el zip no trae ningún .txt adentro")
        elegido = max(txts, key=lambda i: i.file_size)
        with z.open(elegido) as f:
            return f.read()


def _decodificar(crudo):
    """WhatsApp exporta en UTF-8, a veces con BOM. Si algo raro llega, se
    prefiere perder un acento antes que rechazar la conversación entera."""
    for codec in ("utf-8-sig", "utf-8", "latin-1"):
        try:
            return crudo.decode(codec)
        except UnicodeDecodeError:
            continue
    return crudo.decode("utf-8", errors="replace")


def texto_desde_bytes(datos, content_type=""):
    """Saca el texto de un archivo ya descargado.

    Vive aparte de `texto_desde_media` porque el archivo puede llegar por dos
    caminos muy distintos: un adjunto de WhatsApp (que hay que bajar de
    Twilio) o una subida desde el navegador. La lectura es la misma; lo que
    cambia es cómo llegaron los bytes.
    """
    tipo = (content_type or "").split(";")[0].strip().lower()

    if es_audio(tipo):
        raise MediaNoSoportado(
            "Todavía no proceso audios. Por ahora mándame el export de la "
            "conversación o escríbeme los datos."
        )

    if tipo in TIPOS_ZIP or datos[:2] == b"PK":
        crudo = _texto_de_zip(datos)
    elif tipo in TIPOS_TEXTO:
        crudo = datos
    else:
        raise MediaNoSoportado(
            "No sé leer ese tipo de archivo. Mándame el export de la "
            "conversación (.txt o .zip) o escríbeme los datos."
        )

    texto = _decodificar(crudo).strip()
    if not texto:
        raise MediaNoSoportado("el archivo venía vacío")
    # Se recorta por el final: en un export la venta está en lo más reciente.
    return texto[-MAX_CARACTERES:]


def texto_desde_media(url, content_type, tenant):
    """El mismo trabajo, pero para un adjunto que Twilio guarda tras una liga.

    Nota de realidad: hoy esto casi nunca se usa. WhatsApp exporta las
    conversaciones en .zip y la lista de tipos que Twilio acepta para
    WhatsApp no incluye ni .zip ni .txt, así que el archivo se queda en el
    camino y el webhook recibe el puro nombre. Se deja porque el día que se
    migre a Meta directo, .txt sí pasa. Para hoy, la vía que funciona es la
    subida por navegador.
    """
    tipo = (content_type or "").split(";")[0].strip().lower()
    if es_audio(tipo):
        raise MediaNoSoportado(
            "Todavía no proceso audios. Por ahora mándame el export de la "
            "conversación o escríbeme los datos."
        )
    return texto_desde_bytes(_descargar(url, tenant), content_type)
