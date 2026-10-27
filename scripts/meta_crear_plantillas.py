"""Crea en Meta (directo, sin Twilio) las 11 plantillas de `staff_bot_v2/meta_whatsapp.py` (documento 29), o consulta su estado.

    python scripts/meta_crear_plantillas.py                  # solo MUESTRA lo que mandaría (no manda nada ni pide token)
    python scripts/meta_crear_plantillas.py --enviar         # las crea en tu cuenta de WhatsApp (categoría UTILITY, español de México); las que ya existan con ese nombre se saltan
    python scripts/meta_crear_plantillas.py --solo checkin_vuelo_v1 --enviar    # solo esa
    python scripts/meta_crear_plantillas.py --estado         # nombre, estado y categoría de cada una (APPROVED, PENDING, REJECTED...)

Meta APRUEBA cada plantilla (normalmente en horas; hasta un día). El resultado de `--estado` con las aprobadas es lo que va, como lista JSON, en `META_APPROVED_TEMPLATES` del worker.
CUIDADO: una plantilla que borras en Meta deja su nombre bloqueado un tiempo (el doc 29 lo anota para los 30 días de Twilio; el plazo de Meta no lo verifiqué), así que primero corre sin `--enviar`, lee el texto y apruébalo.

Variables de entorno (las pones TÚ en tu terminal; nunca las pegues en el chat ni las escribas en un archivo):
    META_ACCESS_TOKEN   un token con el permiso `whatsapp_business_management` (el temporal del Quickstart sirve para probar; para producción, el del usuario del sistema)
    META_WABA_ID        el «ID de la cuenta de WhatsApp Business» (WhatsApp Manager, o el Quickstart): es la cuenta donde vivirá el número, NO el ID del número

Las plantillas pertenecen a UNA cuenta de WhatsApp: las que crees en la del número de prueba no se pasan solas a la cuenta del número real.
Los botones llevan solo su TÍTULO; los ids (`notice:<id>:<acción>`) los manda el bot al enviar. El cuerpo no lleva la variable del id del aviso.
"""
import argparse
import json
import os
import re
import sys

GRAPH = "https://graph.facebook.com/v25.0"
LANGUAGE = "es_MX"
CATEGORY = "UTILITY"

# nombre -> (cuerpo, ejemplos de las variables, títulos de los botones). Los cuerpos y los botones son los del doc 29; `tests/test_meta_whatsapp.py` los compara con lo que arma `notify.py`.
PLANTILLAS = {
    "recordatorio_v1": ("Recordatorio de Voyage: {{1}}. Venta relacionada: {{2}}. ¿Ya lo hiciste o lo pospones?", ["llamar a Norma", "Norma a Cancún"], ["Hecho", "Posponer"]),
    "pago_por_vencer_v1": ("Aviso de Voyage: la venta de {{1}} a {{2}} tiene un pago pendiente de {{3}} que vence el {{4}}. Puedes apuntar el abono por aquí cuando lo recibas.",
                           ["Julián Rivas", "Cancún", "$15,000 MXN", "20 dic 2026"], ["Apuntar abono", "Entendido"]),
    "pago_vencido_v1": ("Aviso de Voyage: el pago de la venta de {{1}} a {{2}} lleva {{3}} días vencido y no hay un abono registrado. ¿Qué quieres hacer?",
                        ["Julián Rivas", "Cancún", "2"], ["Apuntar abono", "Cancelar venta", "Entendido"]),
    "viaje_proximo_v1": ("Aviso de Voyage: {{1}} viaja a {{2}} el {{3}}. Revisa que su venta y sus documentos estén completos antes de la salida.", ["Julián Rivas", "Cancún", "20 dic 2026"], ["Entendido"]),
    "seguimiento_cotizacion_v1": ("Aviso de Voyage: la cotización de {{1}} a {{2}} lleva {{3}} días sin respuesta. Dime cómo va para actualizar su estado.", ["Julián Rivas", "Cancún", "3"],
                                  ["Sigue interesado", "Aceptó", "Se cayó"]),
    "cierre_cotizacion_v1": ("Aviso de Voyage: la cotización de {{1}} a {{2}} lleva {{3}} días sin respuesta y ya te avisé tres veces. ¿La cierro como perdida?", ["Julián Rivas", "Cancún", "6"],
                             ["Sí, cerrarla", "Dejarla abierta"]),
    "borrador_pendiente_v2": ("Aviso de Voyage: tienes sin terminar {{1}} y le falta {{2}}. ¿Quieres retomarla o descartarla?", ["la cotización de Julián Rivas", "la fecha de regreso"], ["Retomar", "Descartar"]),
    "borrador_por_descartar_v1": ("Aviso de Voyage: {{1}} lleva varios días sin terminar y se descartará en un día si no la retomas. ¿Quieres retomarla o descartarla ya?", ["la cotización de Julián Rivas"],
                                  ["Retomar", "Descartar"]),
    "checkin_vuelo_v1": ("Aviso de Voyage: mañana {{1}}. Si viaja en avión, hoy puede hacer su check-in en línea. ¿Te redacto el mensaje para avisarle?", ["Julián Rivas viaja a Cancún"], ["Sí, redáctalo", "No, gracias"]),
    "aviso_equipo_v1": ("Aviso de Voyage: {{1}} hizo esto con un recordatorio tuyo: {{2}}. Recordatorio: «{{3}}».", ["Gisela", "lo marcó como hecho", "llamar a Norma"], []),
    "acceso_equipo_v1": ("Aviso de Voyage: {{1}} te dio acceso al equipo de {{2}}. Escríbeme por aquí para empezar.", ["Edgar", "Polaris"], []),
}


def cuerpo_de_creacion(nombre: str) -> dict:
    """El JSON de `POST /{WABA_ID}/message_templates` de una plantilla (documentación de Meta, «Components»; formato posicional, el de por omisión)."""
    texto, ejemplos, botones = PLANTILLAS[nombre]
    componentes = [{"type": "BODY", "text": texto, "example": {"body_text": [ejemplos]}}]
    if botones:
        componentes.append({"type": "BUTTONS", "buttons": [{"type": "QUICK_REPLY", "text": titulo} for titulo in botones]})
    return {"name": nombre, "language": LANGUAGE, "category": CATEGORY, "components": componentes}


def principal(argv=None, *, http=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--enviar", action="store_true", help="crea las plantillas de verdad (sin esto solo muestra)")
    parser.add_argument("--estado", action="store_true", help="lista las plantillas de la cuenta con su estado")
    parser.add_argument("--solo", action="append", choices=sorted(PLANTILLAS), help="solo esta (se puede repetir)")
    args = parser.parse_args(argv)
    nombres = args.solo or sorted(PLANTILLAS)
    if not args.enviar and not args.estado:
        for nombre in nombres:
            print(json.dumps(cuerpo_de_creacion(nombre), ensure_ascii=False, indent=2))
        print(f"\n(solo mostrar: {len(nombres)} plantilla(s); no se mandó nada. Con --enviar se crean.)")
        return 0
    token, waba = os.environ.get("META_ACCESS_TOKEN", ""), os.environ.get("META_WABA_ID", "")
    if not token or not re.fullmatch(r"\d{5,30}", waba):
        print("Faltan META_ACCESS_TOKEN y META_WABA_ID (solo dígitos) en tu terminal; ver el encabezado de este archivo.")
        return 2
    if http is None:
        import requests as http
    cabeza = {"Authorization": f"Bearer {token}"}
    url = f"{GRAPH}/{waba}/message_templates"
    existentes = {}
    pagina = http.get(url, params={"fields": "name,status,category,language", "limit": 100}, headers=cabeza, timeout=30)
    if pagina.status_code != 200:
        print(f"Meta contestó {pagina.status_code} al leer las plantillas: {_error(pagina)}")
        return 1
    for fila in pagina.json().get("data", []):
        existentes.setdefault(fila["name"], fila)
    if args.estado:
        for nombre in sorted(set(nombres) | set(existentes)):
            fila = existentes.get(nombre)
            print(f"{nombre:28} {fila['status'] if fila else 'no existe':10} {fila.get('category', '') if fila else ''}")
        aprobadas = sorted(n for n in PLANTILLAS if existentes.get(n, {}).get("status") == "APPROVED")
        print("\nMETA_APPROVED_TEMPLATES =", json.dumps(aprobadas))
        return 0
    fallos = 0
    for nombre in nombres:
        if nombre in existentes:
            print(f"{nombre}: ya existe ({existentes[nombre]['status']}), no la creo otra vez")
            continue
        respuesta = http.post(url, json=cuerpo_de_creacion(nombre), headers=cabeza, timeout=30)
        if respuesta.status_code in (200, 201):
            dato = respuesta.json()
            print(f"{nombre}: creada, estado {dato.get('status')}, categoría {dato.get('category')}")
        else:
            fallos += 1
            print(f"{nombre}: Meta la RECHAZÓ ({respuesta.status_code}): {_error(respuesta)}")
    return 1 if fallos else 0


def _error(respuesta) -> str:
    try:
        error = respuesta.json().get("error") or {}
    except ValueError:
        return "sin detalle"
    return f"código {error.get('code')}: {error.get('error_user_msg') or error.get('message') or 'sin detalle'}"


if __name__ == "__main__":
    sys.exit(principal())
