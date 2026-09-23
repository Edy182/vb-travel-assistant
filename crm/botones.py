"""Botones de respuesta rápida en WhatsApp.

Hasta ahora el bot preguntaba "¿lo registro así?" y había que interpretar lo
que el vendedor contestara: un "sí", un "va", un "no, fueron 3 adultos". Eso
funciona pero cuesta una llamada al modelo por cada respuesta y se puede
equivocar. Con botones, el toque llega con un identificador exacto y no hay
nada que adivinar.

Se puede hacer hoy, sin esperar a Meta: Twilio permite mandar plantillas de
respuesta rápida SIN aprobación mientras el mensaje vaya dentro de la ventana
de 24 horas. Y esa ventana siempre está abierta en este flujo, porque el
vendedor es quien escribe primero — manda el archivo o dicta la venta. Fuera
de esa ventana haría falta aprobación, pero ahí tampoco podríamos mandar
texto libre.

Dos límites de la plataforma que condicionan el diseño: tres botones como
máximo en este modo, y 1,024 caracteres de cuerpo. Un resumen de venta con
todos los campos se puede acercar al segundo, así que cuando no cabe se
manda como texto plano — la conversación sigue funcionando igual, solo sin
botones.
"""

import os

import requests

MAX_CUERPO = 1024

# Los SIDs de las plantillas se buscan por nombre y se recuerdan. Se hace así
# en vez de con variables de entorno para que no haya que configurar nada al
# levantar el proyecto en otro lado: si la plantilla existe en la cuenta, se
# encuentra sola.
_cache = {}


def _credenciales(tenant):
    return (tenant.get("twilio_account_sid", ""), tenant.get("twilio_auth_token", ""))


def content_sid(nombre, tenant):
    """El SID de una plantilla por su nombre, o None si no está en la cuenta."""
    if nombre in _cache:
        return _cache[nombre]
    sid, token = _credenciales(tenant)
    if not (sid and token):
        return None
    try:
        r = requests.get("https://content.twilio.com/v1/Content?PageSize=50",
                         auth=(sid, token), timeout=20)
        r.raise_for_status()
    except Exception as e:
        print(f"CRM botones: no pude listar plantillas: {e}", flush=True)
        return None
    for c in r.json().get("contents", []):
        _cache[c.get("friendly_name")] = c.get("sid")
    return _cache.get(nombre)


def enviar(tenant, numero, respuesta):
    """Manda una `Respuesta` con botones si se puede, y si no, como texto.

    Devuelve True si se mandó con botones. Quien llama debe encargarse del
    texto plano cuando devuelva False: así el fallback queda a la vista y no
    escondido aquí dentro.
    """
    if not respuesta.plantilla or len(respuesta.variable or "") > MAX_CUERPO - 120:
        return False

    sid_plantilla = content_sid(respuesta.plantilla, tenant)
    if not sid_plantilla:
        return False

    sid, token = _credenciales(tenant)
    desde = tenant.get("twilio_phone", "")
    if not (sid and token and desde):
        return False

    try:
        r = requests.post(
            f"https://api.twilio.com/2010-04-01/Accounts/{sid}/Messages.json",
            auth=(sid, token),
            data={
                "From": desde,
                "To": numero,
                "ContentSid": sid_plantilla,
                "ContentVariables": '{"1": %s}' % _json_str(respuesta.variable),
            },
            timeout=30,
        )
        if r.status_code >= 300:
            print(f"CRM botones: Twilio devolvio {r.status_code} {r.text[:200]}",
                  flush=True)
            return False
        return True
    except Exception as e:
        print(f"CRM botones: fallo el envio: {e}", flush=True)
        return False


def _json_str(valor):
    import json
    return json.dumps(valor or "", ensure_ascii=False)
