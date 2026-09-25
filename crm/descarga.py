# -*- coding: utf-8 -*-
"""Ligas firmadas para bajar un documento de una venta.

Existen porque WhatsApp manda archivos por URL: para devolverle a alguien su
itinerario, el archivo tiene que estar en una dirección que Twilio pueda
abrir sin sesión. Una ruta con `@require_auth` no sirve — Twilio no tiene
cuenta en el panel.

La liga lleva firmado qué documento es y de qué franquicia, así que no se
puede cambiar el número por otro para ver el de al lado. Y caduca: un
itinerario que circula por WhatsApp para siempre es un itinerario que
cualquiera reenvía dentro de dos años.
"""
import os

from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer

# Siete días. Lo que se manda por WhatsApp se abre en minutos; lo demás es
# superficie de ataque. Si hay que revocarlas todas, se cambia el secreto.
VIGENCIA_SEGUNDOS = int(os.getenv("DOC_LINK_DIAS", "7")) * 24 * 3600

SAL = "crm-descarga-documento"


def _serializador():
    secreto = (
        os.getenv("UPLOAD_LINK_SECRET")
        or os.getenv("FLASK_SECRET_KEY")
        or os.getenv("SECRET_KEY")
        or "voyage-dev-only"
    )
    return URLSafeTimedSerializer(secreto, salt=SAL)


def crear_token(documento_id, tenant_id):
    return _serializador().dumps({"d": documento_id, "t": tenant_id})


def leer_token(token):
    """Devuelve (documento_id, tenant_id) o levanta ValueError."""
    try:
        datos = _serializador().loads(token, max_age=VIGENCIA_SEGUNDOS)
    except SignatureExpired:
        raise ValueError("Este enlace expiró. Pídeselo otra vez al bot.")
    except BadSignature:
        raise ValueError("Este enlace no es válido.")
    return datos["d"], datos["t"]


def liga_de_descarga(documento_id, tenant_id, base_url=None):
    base = (base_url or os.getenv("PUBLIC_BASE_URL") or "").rstrip("/")
    return f"{base}/d/{crear_token(documento_id, tenant_id)}"
