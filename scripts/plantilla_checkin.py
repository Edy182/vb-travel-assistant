"""Crea en Twilio la plantilla `checkin_vuelo_v1` y la manda a aprobación de Meta; o consulta su estado.

    python scripts/plantilla_checkin.py                    # solo MUESTRA lo que mandaría (no manda nada)
    python scripts/plantilla_checkin.py --enviar           # la crea y la manda a Meta (categoría UTILITY)
    python scripts/plantilla_checkin.py --estado HXxxxx    # estado de esa plantilla: received, pending, approved o rejected (y la categoría)

Es el aviso a la agente un día antes de cada tramo del viaje de una venta («mañana Julián Rivas viaja a Cancún... ¿Te redacto el mensaje para avisarle?»), con los botones «Sí, redáctalo» y «No, gracias» (documento 17,
adenda del 2026-10-25). Mandarla a Meta no se puede retirar fácilmente (un nombre borrado queda bloqueado 30 días), así que el texto lo aprueba Edgar ANTES de correr `--enviar`.
Corre dentro del worker, que tiene las credenciales de Twilio: `railway ssh --service staff-bot-worker -- "echo $(base64 -w0 scripts/plantilla_checkin.py) | base64 -d | python - --enviar"`.
Cuando Meta la apruebe, el sid se agrega a `TWILIO_TEMPLATE_SIDS` del worker como `"checkin_vuelo_v1": "HX..."`: hasta entonces el reloj no crea ni manda este aviso (`notify.tick`, parámetro `templates`).
"""
import argparse
import json
import os
import sys

import requests

NAME = "checkin_vuelo_v1"
BODY = "Aviso de Voyage: mañana {{1}}. Si viaja en avión, hoy puede hacer su check-in en línea. ¿Te redacto el mensaje para avisarle?"
SAMPLE = {"1": "Julián Rivas viaja a Cancún", "2": "123"}   # 2: el id del aviso, que llevan los botones
BUTTONS = [("Sí, redáctalo", "write_message"), ("No, gracias", "skip_message")]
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

template = {"friendly_name": NAME, "language": LANGUAGE, "variables": SAMPLE,
            "types": {"twilio/quick-reply": {"body": BODY, "actions": [{"title": title, "id": "notice:{{2}}:" + action} for title, action in BUTTONS]}}}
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
sid = created.json()["sid"]
sent = requests.post(f"{CONTENT_URL}/{sid}/ApprovalRequests/whatsapp", json=approval, auth=auth, timeout=30)
sent.raise_for_status()
print("creada:", sid, "| aprobación:", sent.json().get("status"), "| categoría pedida:", CATEGORY)
print("Cuando Meta la apruebe: agrega", json.dumps({NAME: sid}), "a TWILIO_TEMPLATE_SIDS del worker.")
