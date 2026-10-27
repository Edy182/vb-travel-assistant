"""Prueba contra Meta DE VERDAD el envío de `staff_bot_v2/meta_whatsapp.py`, con el número de prueba de Meta (gratis; solo escribe a los destinatarios que agregaste en el Quickstart).

    python scripts/meta_probar_envio.py --a 525518542255 --solo-mostrar              # muestra el JSON que mandaría; NO manda nada ni pide token
    python scripts/meta_probar_envio.py --a 525518542255 --tipo plantilla            # manda la plantilla checkin_vuelo_v1 (con sus dos botones)
    python scripts/meta_probar_envio.py --a 525518542255 --tipo plantilla --plantilla viaje_proximo_v1
    python scripts/meta_probar_envio.py --a 525518542255 --tipo botones              # botones de respuesta dentro de una sesión (la persona tiene que haber escrito al número en las últimas 24 h)
    python scripts/meta_probar_envio.py --a 525518542255 --tipo texto

Qué contesta esta prueba: si Meta ACEPTA el JSON de una plantilla con botones de respuesta (lo único que la documentación no muestra completo) y si el número mexicano `52` + 10 dígitos llega. Lo que NO contesta: que el
toque de un botón llegue con su payload (eso necesita el webhook desplegado, paso 5 del doc 22).

Variables de entorno (las pones TÚ en tu terminal; nunca las pegues en el chat ni las escribas en un archivo):
    META_ACCESS_TOKEN       el «Temporary access token» del Quickstart (dura unas 24 horas)
    META_PHONE_NUMBER_ID    el «Phone number ID» del número de prueba (aparece en la URL del ejemplo curl del Quickstart)

La plantilla tiene que existir y estar APROBADA en la cuenta de WhatsApp del número de prueba (WhatsApp Manager → Plantillas de mensajes), con el mismo nombre, idioma `es_MX`, el cuerpo del doc 29
y los botones de respuesta rápida con los títulos de ese doc. El script imprime el JSON enviado (sin el token) y la respuesta de Meta.
"""
import argparse
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from staff_bot_v2 import meta_whatsapp as meta  # noqa: E402

MUESTRAS = {
    "checkin_vuelo_v1": {"1": "Julián Rivas viaja a Cancún", "2": "123"},
    "viaje_proximo_v1": {"1": "Julián Rivas", "2": "Cancún", "3": "20 dic 2026", "4": "123"},
    "recordatorio_v1": {"1": "llamar a Norma", "2": "Norma a Cancún", "3": "123"},
    "pago_por_vencer_v1": {"1": "Julián Rivas", "2": "Cancún", "3": "$15,000 MXN", "4": "20 dic 2026", "5": "123"},
    "pago_vencido_v1": {"1": "Julián Rivas", "2": "Cancún", "3": "2", "4": "123"},
    "seguimiento_cotizacion_v1": {"1": "Julián Rivas", "2": "Cancún", "3": "3", "4": "123"},
    "cierre_cotizacion_v1": {"1": "Julián Rivas", "2": "Cancún", "3": "6", "4": "123"},
    "borrador_pendiente_v2": {"1": "la cotización de Julián Rivas", "2": "la fecha de regreso", "3": "123"},
    "borrador_por_descartar_v1": {"1": "la cotización de Julián Rivas", "2": "123"},
    "aviso_equipo_v1": {"1": "Gisela", "2": "lo marcó como hecho", "3": "llamar a Norma"},
    "acceso_equipo_v1": {"1": "Edgar", "2": "Polaris"},
}

parser = argparse.ArgumentParser()
parser.add_argument("--a", required=True, help="el destinatario: tu WhatsApp con lada de país, p. ej. 525518542255 (el que agregaste en el Quickstart)")
parser.add_argument("--tipo", choices=["plantilla", "botones", "texto"], default="plantilla")
parser.add_argument("--plantilla", default="checkin_vuelo_v1", choices=sorted(meta.TEMPLATES))
parser.add_argument("--solo-mostrar", action="store_true", help="solo imprime el JSON; no manda nada")
args = parser.parse_args()


class Eco:
    """Imprime lo que se manda (sin el encabezado con el token) y, salvo en --solo-mostrar, lo manda de verdad."""

    def __init__(self, enviar: bool):
        self.enviar = enviar

    def post(self, url, json=None, headers=None, timeout=None):
        print("POST", url)
        print(__import__("json").dumps(json, ensure_ascii=False, indent=2))
        if not self.enviar:
            return _Falsa()
        import requests
        return requests.post(url, json=json, headers=headers, timeout=timeout)


class _Falsa:
    status_code = 200

    def json(self):
        return {"messages": [{"id": "wamid.SOLO_MOSTRAR"}]}


token = os.environ.get("META_ACCESS_TOKEN", "") if not args.solo_mostrar else "no-se-usa"
phone_id = os.environ.get("META_PHONE_NUMBER_ID", "") if not args.solo_mostrar else "no-se-usa"
if not token or not phone_id:
    sys.exit("Faltan META_ACCESS_TOKEN y META_PHONE_NUMBER_ID en tu terminal (ver el encabezado de este archivo).")

mensaje = {"destination": args.a}
if args.tipo == "plantilla":
    mensaje.update({"type": "template", "template": args.plantilla, "variables": MUESTRAS[args.plantilla], "body": {"template": args.plantilla}})
elif args.tipo == "botones":
    mensaje.update({"type": "buttons", "body": {"body": "Prueba de botones de Voyage: ¿te llegó con sus dos botones?", "buttons": [{"id": "prueba:si", "label": "Sí, me llegó"}, {"id": "prueba:no", "label": "No"}]}})
else:
    mensaje.update({"type": "text", "body": {"body": "Prueba de texto de Voyage."}})

proveedor = meta.MetaSendProvider(token, phone_id, approved={args.plantilla}, http=Eco(not args.solo_mostrar))
try:
    sid = proveedor.send(mensaje)
except meta.MetaSendError as error:
    print(f"\nMeta RECHAZÓ el mensaje: estado {error.status}, código {error.code}.\n{error}")
    sys.exit(1)
print(f"\nMeta lo aceptó: {sid}" if not args.solo_mostrar else "\n(solo mostrar: no se mandó nada)")
