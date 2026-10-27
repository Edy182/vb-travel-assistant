# -*- coding: utf-8 -*-
"""Real WhatsApp buttons on Twilio: `twilio/quick-reply` templates of the Content API (documents 28 and 33).

Verified against twilio.com/docs on 2026-09-30:
- A quick-reply template has a body and 1 to 3 buttons (inside a 24-hour session, which every reply of ours is, no WhatsApp approval is needed and at most 3 buttons are
  allowed). Button title: 20 characters; button id: 200. The body, the button titles (in-session) and the ids accept variables (`{{1}}` ...).
- It is created with `POST https://content.twilio.com/v1/Content` and sent with `ContentSid` and `ContentVariables` (a JSON object) on the Messages API.
- A tap reaches the incoming webhook as `ButtonPayload` (the id we gave) and `ButtonText` (the title). `webhook.py` already reads `ButtonPayload`.
NOT verified: the list-picker's tap (the field that carries the chosen row is not in the documentation read), so lists keep going out as text and only buttons are real.

One template per NUMBER of buttons (1, 2, 3): the texts are variables, so the same three templates carry every question and every summary of the bot. Creating them is a one-time
step (`python -m staff_bot_v2.service create-content`) whose result goes into the worker's `TWILIO_CONTENT_SIDS`. Without it, or if Twilio rejects one, the message goes out as the
numbered text it always did: nothing is lost (`outbound.TwilioSendProvider`).

Nothing in this file imports `langgraph` or `langchain`.
"""
from __future__ import annotations

import json
import re

CONTENT_URL = "https://content.twilio.com/v1/Content"
MAX_BUTTONS = 3
LANGUAGE = "es"
NAME_PREFIX = "voyage_buttons_"
SID_PATTERN = re.compile(r"^HX[0-9a-fA-F]{32}$")
MAX_PAGES = 10


def shape_key(buttons: int) -> str:
    return f"quick_reply_{buttons}"


def variables_for(body: str, buttons: list[tuple[str, str]]) -> dict[str, str]:
    """The `ContentVariables` of one message: 1 is the body, then a title and an id per button (2 and 3, 4 and 5, 6 and 7)."""
    variables = {"1": body}
    for i, (title, button_id) in enumerate(buttons):
        variables[str(2 + 2 * i)] = title
        variables[str(3 + 2 * i)] = button_id
    return variables


def template_for(buttons: int) -> dict:
    """The JSON that creates the template for `buttons` buttons."""
    if not 1 <= buttons <= MAX_BUTTONS:
        raise ValueError(f"a quick-reply has 1 to {MAX_BUTTONS} buttons in a session, not {buttons}")
    actions = [{"title": "{{%d}}" % (2 + 2 * i), "id": "{{%d}}" % (3 + 2 * i)} for i in range(buttons)]
    sample = variables_for("Mensaje de ejemplo", [(f"Opción {i + 1}", f"id:{i}") for i in range(buttons)])
    return {"friendly_name": f"{NAME_PREFIX}{buttons}", "language": LANGUAGE, "variables": sample,
            "types": {"twilio/quick-reply": {"body": "{{1}}", "actions": actions}}}


TEMPLATE_NAMES = ("recordatorio_v1", "pago_por_vencer_v1", "pago_vencido_v1", "viaje_proximo_v1", "seguimiento_cotizacion_v1", "cierre_cotizacion_v1", "borrador_sin_respuesta_v1", "borrador_pendiente_v2", "borrador_por_descartar_v1", "aviso_equipo_v1")


def parse_template_sids(raw: str | None) -> dict[str, str]:
    """`TWILIO_TEMPLATE_SIDS` (a JSON object of the notice templates' names -> Content sid, document 29). Empty or missing is fine: nothing bot-initiated is sent (the notices wait); a malformed one is
    refused at start. Only set it for the templates Meta has APPROVED."""
    if not raw or not raw.strip():
        return {}
    try:
        found = json.loads(raw)
    except json.JSONDecodeError as error:
        raise RuntimeError(f"TWILIO_TEMPLATE_SIDS is not valid JSON: {error}") from error
    if not isinstance(found, dict) or not set(found) <= set(TEMPLATE_NAMES):
        raise RuntimeError(f"TWILIO_TEMPLATE_SIDS must be a JSON object whose keys are among {list(TEMPLATE_NAMES)}")
    bad = [k for k, v in found.items() if not isinstance(v, str) or not SID_PATTERN.match(v)]
    if bad:
        raise RuntimeError(f"TWILIO_TEMPLATE_SIDS has a value that is not a Content sid (HX + 32 hex): {bad}")
    return found


def template_configured(name: str, raw: str | None = None) -> bool:
    """Whether the worker was given the Content sid of this approved template (`TWILIO_TEMPLATE_SIDS`). A template that is not there is never queued: the outbox would hold a message nobody can send."""
    import os
    if raw is None:
        from staff_bot_v2 import meta_whatsapp
        if meta_whatsapp.configured():   # the worker sends through Meta: its own list of approved templates decides
            return meta_whatsapp.template_configured(name)
    try:
        return name in parse_template_sids(os.environ.get("TWILIO_TEMPLATE_SIDS") if raw is None else raw)
    except RuntimeError:
        return False


def parse_sids(raw: str | None) -> dict[str, str]:
    """`TWILIO_CONTENT_SIDS` (a JSON object of shape -> sid). Empty or missing is fine (text only); a malformed one is refused at start, not at the first message."""
    if not raw or not raw.strip():
        return {}
    try:
        found = json.loads(raw)
    except json.JSONDecodeError as error:
        raise RuntimeError(f"TWILIO_CONTENT_SIDS is not valid JSON: {error}") from error
    allowed = {shape_key(n) for n in range(1, MAX_BUTTONS + 1)}
    if not isinstance(found, dict) or not set(found) <= allowed:
        raise RuntimeError(f"TWILIO_CONTENT_SIDS must be a JSON object whose keys are among {sorted(allowed)}")
    bad = [k for k, v in found.items() if not isinstance(v, str) or not SID_PATTERN.match(v)]
    if bad:
        raise RuntimeError(f"TWILIO_CONTENT_SIDS has a value that is not a Content sid (HX + 32 hex): {bad}")
    return found


def message_request(message_type: str, body: dict, sids: dict[str, str]) -> tuple[str, dict[str, str]] | None:
    """(ContentSid, ContentVariables) for a message that can go out as real buttons, or None (then it goes as text)."""
    if message_type != "buttons":
        return None
    buttons = body.get("buttons") or []
    sid = sids.get(shape_key(len(buttons)))
    if not sid or not body.get("body"):
        return None
    return sid, variables_for(body["body"], [(b["label"], b["id"]) for b in buttons])


def existing_templates(account_sid: str, auth_token: str, http) -> dict[str, str]:
    """friendly_name -> sid of the templates already in the account (so a second run reuses them instead of creating copies)."""
    found, url = {}, CONTENT_URL + "?PageSize=100"
    for _ in range(MAX_PAGES):
        response = http.get(url, auth=(account_sid, auth_token), timeout=30)
        response.raise_for_status()
        payload = response.json()
        for content in payload.get("contents", []):
            found.setdefault(content["friendly_name"], content["sid"])
        url = (payload.get("meta") or {}).get("next_page_url")
        if not url:
            break
    return found


def create_templates(account_sid: str, auth_token: str, http=None) -> dict[str, str]:
    """Creates (or finds) the three templates and returns {shape: sid}: what `TWILIO_CONTENT_SIDS` holds."""
    if http is None:
        import requests as http
    have = existing_templates(account_sid, auth_token, http)
    sids = {}
    for buttons in range(1, MAX_BUTTONS + 1):
        template = template_for(buttons)
        name = template["friendly_name"]
        if name in have:
            sids[shape_key(buttons)] = have[name]
            continue
        response = http.post(CONTENT_URL, json=template, auth=(account_sid, auth_token), timeout=30)
        response.raise_for_status()
        sids[shape_key(buttons)] = response.json()["sid"]
    return sids
