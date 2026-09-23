"""La liga para subir una conversación desde el teléfono.

Por qué existe. WhatsApp exporta las conversaciones en `.zip`, y ni Twilio ni
Meta aceptan ese tipo de archivo, así que un export reenviado al bot llega
sin adjunto — el webhook recibe el puro nombre. Comprobado con la
documentación de los dos y con los registros reales de un intento.

El navegador, en cambio, no tiene lista de tipos permitidos. Así que el bot
le manda al vendedor una liga, él la abre desde la misma conversación de
WhatsApp, elige el archivo con el selector de su teléfono y se sube directo.
El resumen, la corrección y la confirmación siguen ocurriendo por WhatsApp:
lo único que viaja por otro lado es el archivo.

La liga no pide contraseña a propósito. Pedirle al franquiciatario que
inicie sesión para subir un archivo es exactamente la fricción que hace que
la gente deje de usar una herramienta. A cambio, el enlace lleva firma, dura
una hora y lo único que permite es crear una extracción pendiente para ese
vendedor — que de todos modos no se convierte en venta sin que alguien la
confirme por WhatsApp.
"""

import os

from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer

# La liga se manda en el mensaje de bienvenida y se queda en el historial de
# WhatsApp del vendedor, así que tiene que durar más que un rato: una hora
# serviría para el momento pero no para la semana que viene, que es cuando
# la va a necesitar.
#
# Treinta días es el balance. Lo que esa liga permite es acotado —dejar una
# venta pendiente— y esa venta no se registra sin que alguien la confirme
# desde el WhatsApp del vendedor. Si un día hace falta revocarla, basta
# cambiar UPLOAD_LINK_SECRET y todas las que circulan dejan de valer.
VIGENCIA_SEGUNDOS = int(os.getenv("UPLOAD_LINK_DIAS", "30")) * 24 * 3600

SAL = "crm-subida-conversacion"


def _serializador():
    secreto = (
        os.getenv("UPLOAD_LINK_SECRET")
        or os.getenv("FLASK_SECRET_KEY")
        or os.getenv("SECRET_KEY")
        or "voyage-dev-only"
    )
    return URLSafeTimedSerializer(secreto, salt=SAL)


def crear_token(tenant_id, vendedor_id):
    return _serializador().dumps({"t": tenant_id, "v": vendedor_id})


def leer_token(token):
    """Devuelve (tenant_id, vendedor_id) o levanta ValueError con un motivo
    que se le puede enseñar a una persona."""
    try:
        datos = _serializador().loads(token, max_age=VIGENCIA_SEGUNDOS)
    except SignatureExpired:
        raise ValueError("Este enlace expiró. Pídele uno nuevo al bot por WhatsApp.")
    except BadSignature:
        raise ValueError("Este enlace no es válido.")
    return datos["t"], datos["v"]


def liga_de_subida(tenant_id, vendedor_id, base_url=None):
    base = (base_url or os.getenv("PUBLIC_BASE_URL") or "").rstrip("/")
    return f"{base}/subir/{crear_token(tenant_id, vendedor_id)}"


PAGINA = """<!doctype html>
<html lang="es">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Subir conversación</title>
<style>
  :root { color-scheme: light dark; }
  * { box-sizing: border-box; }
  body {
    margin: 0; min-height: 100vh; display: flex; align-items: center;
    justify-content: center; padding: 24px;
    font: 16px/1.5 -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
    background: #faf8f7; color: #1c1917;
  }
  @media (prefers-color-scheme: dark) {
    body { background: #12100f; color: #f5f5f4; }
    .tarjeta { background: #1c1917; border-color: #292524; }
    input[type=file] { background: #12100f; border-color: #292524; color: #f5f5f4; }
  }
  .tarjeta {
    width: 100%; max-width: 420px; background: #fff; border: 1px solid #e7e5e4;
    border-radius: 18px; padding: 28px;
  }
  h1 { font-size: 20px; margin: 0 0 6px; }
  p { margin: 0 0 20px; color: #78716c; font-size: 14px; }
  input[type=file] {
    width: 100%; padding: 14px; border: 1px dashed #d6d3d1; border-radius: 12px;
    background: #faf8f7; margin-bottom: 16px;
  }
  button {
    width: 100%; padding: 14px; border: 0; border-radius: 12px; cursor: pointer;
    background: #6d5efc; color: #fff; font-size: 16px; font-weight: 600;
  }
  button:disabled { opacity: .6; cursor: default; }
  .aviso { margin-top: 18px; font-size: 13px; color: #78716c; }
  .error { color: #dc2626; }
  .ok { color: #16a34a; }
</style>
</head>
<body>
  <form class="tarjeta" method="post" enctype="multipart/form-data" onsubmit="this.querySelector('button').disabled=true;this.querySelector('button').textContent='Procesando la conversación…'">
    <h1>Subir conversación</h1>
    <p>Selecciona el archivo del chat exportado desde WhatsApp. Puede ser el
       .zip tal cual, no es necesario abrirlo.</p>
    <input type="file" name="archivo" required>
    <button type="submit">Subir archivo</button>
    <div class="aviso">{mensaje}</div>
  </form>
</body>
</html>"""


def pagina(mensaje="", clase=""):
    marca = f'<span class="{clase}">{mensaje}</span>' if mensaje else ""
    return PAGINA.replace("{mensaje}", marca)
