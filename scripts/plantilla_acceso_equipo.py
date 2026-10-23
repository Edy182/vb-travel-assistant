"""Crea en Twilio la plantilla `acceso_equipo_v1` y la manda a aprobación de Meta; o consulta su estado.

    python scripts/plantilla_acceso_equipo.py                    # solo MUESTRA lo que mandaría (no manda nada)
    python scripts/plantilla_acceso_equipo.py --enviar           # la crea y la manda a Meta (categoría UTILITY)
    python scripts/plantilla_acceso_equipo.py --estado HXxxxx    # estado de esa plantilla: received, pending, approved o rejected (y la categoría)

Es lo que Voyage le escribiría PRIMERO a una persona a la que el dueño acaba de dar acceso en «Equipo», si ella aún no le ha escrito al bot (fuera de la ventana de 24 horas, WhatsApp solo deja iniciar con una plantilla aprobada).
Hasta hoy el bot no le escribe primero: la persona escribe «hola» y con eso queda abierta la ventana. Mandarla a Meta no se puede retirar fácilmente (un nombre borrado queda bloqueado 30 días).
Corre dentro del worker, que tiene las credenciales de Twilio: `railway ssh --service staff-bot-worker -- "echo $(base64 -w0 scripts/plantilla_acceso_equipo.py) | base64 -d | python - --enviar"`.
Cuando Meta la apruebe, el sid se agrega a `TWILIO_TEMPLATE_SIDS` del worker como `"acceso_equipo_v1": "HX..."`; el código que la use todavía no existe.
"""
import argparse
import json
import os
import sys

import requests

NAME = "acceso_equipo_v1"
BODY = "Aviso de Voyage: {{1}} te dio acceso al equipo de {{2}}. Escríbeme por aquí para empezar."
SAMPLE = {"1": "Carmen", "2": "Agencia Demo"}
CATEGORY = "UTILITY"
LANGUAGE = "es_MX"
CONTENT_URL = "https://content.twilio.com/v1/Content"

parser = argparse.ArgumentParser()
parser.add_argument("--enviar", action="store_true")
parser.add_argument("--estado")
args = parser.parse_args()
sid_, token = os.environ.get("TWILIO_ACCOUNT_SID"), os.environ.get("TWILIO_AUTH_TOKEN")
if not sid_ or not token:
    sys.exit("faltan TWILIO_ACCOUNT_SID / TWILIO_AUTH_TOKEN (corre esto dentro del worker)")
auth = (sid_, token)

if args.estado:
    r = requests.get(f"{CONTENT_URL}/{args.estado}/ApprovalRequests", auth=auth, timeout=30)
    r.raise_for_status()
    print(json.dumps(r.json().get("whatsapp", r.json()), ensure_ascii=False, indent=1))
    sys.exit(0)

template = {"friendly_name": NAME, "language": LANGUAGE, "variables": SAMPLE, "types": {"twilio/text": {"body": BODY}}}
approval = {"name": NAME, "category": CATEGORY}
print("plantilla:", json.dumps(template, ensure_ascii=False, indent=1))
print("aprobación:", json.dumps(approval, ensure_ascii=False))
if not args.enviar:
    print("(no mandé nada: agrega --enviar)")
    sys.exit(0)
existing = {}
url = CONTENT_URL + "?PageSize=100"
while url:
    page = requests.get(url, auth=auth, timeout=30)
    page.raise_for_status()
    for content in page.json().get("contents", []):
        existing.setdefault(content["friendly_name"], content["sid"])
    url = (page.json().get("meta") or {}).get("next_page_url")
if NAME in existing:
    print("ya existe en Twilio:", existing[NAME], "(no la creo otra vez; usa --estado para ver cómo va)")
    sys.exit(0)
created = requests.post(CONTENT_URL, json=template, auth=auth, timeout=30)
created.raise_for_status()
content_sid = created.json()["sid"]
sent = requests.post(f"{CONTENT_URL}/{content_sid}/ApprovalRequests/whatsapp", json=approval, auth=auth, timeout=30)
sent.raise_for_status()
print("creada:", content_sid)
print("mandada a Meta:", json.dumps(sent.json(), ensure_ascii=False))
