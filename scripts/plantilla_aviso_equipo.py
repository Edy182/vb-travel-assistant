"""Crea en Twilio la plantilla `aviso_equipo_v1` y la manda a aprobación de Meta; o consulta su estado.

    python scripts/plantilla_aviso_equipo.py                    # solo MUESTRA lo que mandaría (no manda nada)
    python scripts/plantilla_aviso_equipo.py --enviar           # la crea y la manda a Meta (categoría UTILITY)
    python scripts/plantilla_aviso_equipo.py --estado HXxxxx    # estado de esa plantilla: received, pending, approved o rejected (y la categoría)

Es lo que se le avisa al dueño FUERA de las 24 horas (documento 29): «Aviso de Voyage: Gisela hizo esto con un recordatorio tuyo: lo pospuso para el dom 18 oct, 10:12. Recordatorio: «…».»
Mandarla a Meta no se puede retirar fácilmente (un nombre borrado queda bloqueado 30 días). Corre dentro del worker, que tiene las credenciales de Twilio: `railway ssh --service staff-bot-worker -- ...`.
Cuando Meta la apruebe, el sid se agrega a `TWILIO_TEMPLATE_SIDS` del worker como `"aviso_equipo_v1": "HX..."`; sin eso el bot no manda nada por esta vía.
"""
import argparse
import json
import os
import sys

import requests

NAME = "aviso_equipo_v1"
BODY = "Aviso de Voyage: {{1}} hizo esto con un recordatorio tuyo: {{2}}. Recordatorio: «{{3}}»."
SAMPLE = {"1": "Gisela", "2": "lo pospuso para el dom 18 oct 2026, 10:12", "3": "llamar a Javier por el saldo de Cancún"}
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
