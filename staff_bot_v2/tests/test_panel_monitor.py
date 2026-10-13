# -*- coding: utf-8 -*-
"""The Staff Bot monitor of the panel (`panel_api.team_conversations`, `team_transcript` and their two routes): what the franchises' people write to the bot, for the administrator only. Through Flask's test client
against a real Postgres, with the same session the old app makes. The keys are the ones the screens read (`frontend/src/app/dashboard/monitor/page.tsx` and `monitor/staff/...`)."""
import json

import pytest

from staff_bot_v2.tests._factories import make_salesperson, make_tenant
from staff_bot_v2.tests.test_panel_api import Panel, SECRET  # noqa: F401
from staff_bot_v2.tests.test_webhook import conn, link_secret  # noqa: F401

CHAT_KEYS = {"tenant_id", "franquicia", "vendedor_id", "nombre", "whatsapp_fin", "mensajes", "mensajes_persona", "fallos", "fallos_antes", "ultimo", "vista_previa"}


@pytest.fixture()
def panel(conn, tmp_path):
    return Panel(conn, tmp_path)


@pytest.fixture(autouse=True)
def empty_trail(conn):
    """The audit trail is shared by the module's database: each test starts with none, so it only counts its own accesses."""
    with conn.cursor() as cur:
        cur.execute("DELETE FROM monitor_access_log")
    conn.commit()


def login(panel, *, admin):
    with panel.client.session_transaction() as s:
        s["authenticated"], s["tenant_id"], s["is_admin"] = True, panel.tenant, admin
    return panel


def said(conn, tenant, person, text=None, *, button=None, at="2026-10-05 12:00:00+00"):
    attachment = json.dumps({"button": {"id": "c:1:ok", "label": button}}) if button else None
    with conn.cursor() as cur:
        cur.execute("INSERT INTO inbox (tenant_id, vendedor_id, text, attachment, created_at) VALUES (%s, %s, %s, %s, %s)", (tenant, person, text or "", attachment, at))
    conn.commit()


def answered(conn, tenant, person, text, *, buttons=None, at="2026-10-05 12:00:30+00"):
    body = {"body": text, **({"buttons": [{"id": f"b{i}", "label": label} for i, label in enumerate(buttons)]} if buttons else {})}
    with conn.cursor() as cur:
        cur.execute("INSERT INTO outbox (tenant_id, vendedor_id, destination, type, body, created_at) VALUES (%s, %s, '+5215500000000', %s, %s, %s)",
                    (tenant, person, "buttons" if buttons else "text", json.dumps(body), at))
    conn.commit()


def sent_as_template(conn, tenant, person, template, variables, *, at="2026-10-05 13:00:00+00"):
    """What the clock writes to the outbox: no body of its own, only the template's name and its variables."""
    with conn.cursor() as cur:
        cur.execute("INSERT INTO outbox (tenant_id, vendedor_id, destination, type, body, template, variables, created_at) VALUES (%s, %s, '+5215500000000', 'template', %s, %s, %s, %s)",
                    (tenant, person, json.dumps({"template": template}), template, json.dumps(variables), at))
    conn.commit()


# ---- who may ask ----

@pytest.mark.parametrize("path", ["/api/crm/monitor", "/api/crm/monitor/1/1"])
def test_without_a_session_it_is_401_and_a_session_that_is_not_the_administrators_is_403(panel, path):
    assert panel.get(path).status_code == 401
    assert login(panel, admin=False).get(path).status_code == 403
    assert login(panel, admin=True).get(path).status_code in (200, 404)


# ---- the list ----

def test_the_list_counts_messages_and_the_bots_fallbacks_and_shows_the_last_two_lines(panel, conn):
    said(conn, panel.tenant, panel.person, "Voy a subir un chat", at="2026-10-05 12:00:00+00")
    answered(conn, panel.tenant, panel.person, "No estoy seguro de lo que necesitas. Esto es lo que puedo hacer:", at="2026-10-05 12:00:10+00")
    said(conn, panel.tenant, panel.person, "Chat", at="2026-10-05 12:01:00+00")
    answered(conn, panel.tenant, panel.person, "Súbelo desde aquí, el enlace dura 1 hora:", at="2026-10-05 12:01:05+00")
    said(conn, panel.tenant, panel.person, button="Confirmar", at="2026-10-05 12:02:00+00")
    answered(conn, panel.tenant, panel.person, "No lo hice: no vi datos de un viaje en tu mensaje.", at="2026-10-05 12:02:05+00")
    [chat] = login(panel, admin=True).get("/api/crm/monitor").get_json()["conversaciones"]
    assert set(chat) == CHAT_KEYS
    assert (chat["mensajes"], chat["mensajes_persona"], chat["fallos"]) == (6, 3, 2)                                         # «No estoy seguro» and «No lo hice»; «Súbelo…» is not a fallback
    assert [m["content"] for m in chat["vista_previa"]] == ["[botón] Confirmar", "No lo hice: no vi datos de un viaje en tu mensaje."] and chat["vista_previa"][0]["role"] == "user"
    assert chat["nombre"] == "Test person" and len(chat["whatsapp_fin"]) == 4 and chat["ultimo"].startswith("2026-10-05T12:02:05")


def test_the_administrator_sees_every_franchise_ordered_by_the_last_message_and_a_chat_with_no_person_is_left_out(panel, conn):
    other_tenant = make_tenant(conn, "Viajes Norte")
    other = make_salesperson(conn, other_tenant)
    said(conn, panel.tenant, panel.person, "hola uno", at="2026-10-05 10:00:00+00")
    said(conn, other_tenant, other, "hola dos", at="2026-10-05 11:00:00+00")
    with conn.cursor() as cur:
        cur.execute("INSERT INTO inbox (tenant_id, vendedor_id, text) VALUES (%s, NULL, 'de nadie')", (panel.tenant,))
    conn.commit()
    everything = login(panel, admin=True).get("/api/crm/monitor").get_json()["conversaciones"]
    chats = [c for c in everything if c["tenant_id"] in (panel.tenant, other_tenant)]                  # the database is shared with other tests: only these two franchises
    assert [c["franquicia"] for c in chats] == ["Viajes Norte", "Other franchise"] and [c["mensajes"] for c in chats] == [1, 1]


# ---- one chat ----

def test_a_chat_is_returned_oldest_first_with_the_buttons_and_the_fallbacks_marked(panel, conn):
    said(conn, panel.tenant, panel.person, "registra una cotización", at="2026-10-05 12:00:00+00")
    answered(conn, panel.tenant, panel.person, "Esto entendí de la cotización: …", buttons=["Confirmar", "Corregir", "Descartar"], at="2026-10-05 12:00:05+00")
    said(conn, panel.tenant, panel.person, button="Confirmar", at="2026-10-05 12:00:30+00")
    answered(conn, panel.tenant, panel.person, "No pude entender qué cambiar.", at="2026-10-05 12:00:35+00")
    chat = login(panel, admin=True).get(f"/api/crm/monitor/{panel.tenant}/{panel.person}").get_json()
    assert chat["nombre"] == "Test person" and chat["franquicia"] == "Other franchise"
    assert [(m["role"], m["content"]) for m in chat["mensajes"]] == [("user", "registra una cotización"), ("bot", "Esto entendí de la cotización: …"), ("user", "[botón] Confirmar"),
                                                                       ("bot", "No pude entender qué cambiar.")]
    assert chat["mensajes"][1]["botones"] == ["Confirmar", "Corregir", "Descartar"] and [m["fallo"] for m in chat["mensajes"]] == [False, False, False, True]


def test_a_person_of_another_franchise_is_not_found_with_the_wrong_franchise_and_nothing_can_be_changed(panel, conn):
    other_tenant = make_tenant(conn, "Viajes Norte")
    other = make_salesperson(conn, other_tenant)
    admin = login(panel, admin=True)
    assert admin.get(f"/api/crm/monitor/{panel.tenant}/{other}").status_code == 404                  # the person exists, not in that franchise
    assert admin.get("/api/crm/monitor/999999/999999").status_code == 404
    assert admin.client.delete(f"/api/crm/monitor/{panel.tenant}/{panel.person}").status_code == 405  # read only: no archive, no delete
    assert admin.client.post("/api/crm/monitor").status_code == 405


def test_counting_since_a_moment_keeps_the_history_and_counts_only_the_fallbacks_from_then_on(panel, conn):
    said(conn, panel.tenant, panel.person, "Voy a subir un chat", at="2026-10-05 12:00:00+00")
    answered(conn, panel.tenant, panel.person, "No estoy seguro de lo que necesitas.", at="2026-10-05 12:00:10+00")
    answered(conn, panel.tenant, panel.person, "No lo hice: no vi datos de un viaje.", at="2026-10-05 12:00:20+00")
    said(conn, panel.tenant, panel.person, "Resgista una cotización", at="2026-10-05 20:00:00+00")
    answered(conn, panel.tenant, panel.person, "No pude entender qué cambiar.", at="2026-10-05 20:00:10+00")
    admin = login(panel, admin=True)

    def mine(path):
        return next(c for c in admin.get(path).get_json()["conversaciones"] if c["tenant_id"] == panel.tenant)
    everything = mine("/api/crm/monitor")
    assert (everything["fallos"], everything["fallos_antes"], everything["mensajes"]) == (3, 0, 5)                                   # no cut: all of them count
    cut = mine("/api/crm/monitor?desde=2026-10-05T18:00:00Z")
    assert (cut["fallos"], cut["fallos_antes"], cut["mensajes"]) == (1, 2, 5)                                                       # the two before the cut are kept, apart; the history is whole
    assert mine("/api/crm/monitor?desde=esto-no-es-una-fecha")["fallos"] == 3                                                       # a date that is not one counts everything
    assert [m["fallo"] for m in admin.get(f"/api/crm/monitor/{panel.tenant}/{panel.person}").get_json()["mensajes"]] == [False, True, True, False, True]   # the chat still marks all of them


# ---- the messages that went out as a WhatsApp template (2026-10-13) ----

def test_a_reminder_sent_as_a_template_is_shown_with_its_text_and_buttons_not_as_the_word_template(panel, conn):
    sent_as_template(conn, panel.tenant, panel.person, "recordatorio_v1", {"1": "llamar a Valerie, pedido por Edgar", "2": "ninguna", "3": "633"})
    chat = login(panel, admin=True).get(f"/api/crm/monitor/{panel.tenant}/{panel.person}").get_json()
    [message] = chat["mensajes"]
    assert message["role"] == "bot" and message["content"] == "[plantilla] Recordatorio de Voyage: llamar a Valerie, pedido por Edgar. Venta relacionada: ninguna. ¿Ya lo hiciste o lo pospones?"
    assert message["botones"] == ["Hecho", "Posponer"] and message["fallo"] is False
    listed = next(c for c in login(panel, admin=True).get("/api/crm/monitor").get_json()["conversaciones"] if c["vendedor_id"] == panel.person)
    assert listed["vista_previa"][-1]["content"].startswith("[plantilla] Recordatorio de Voyage: llamar a Valerie, pedido por Edgar")        # the preview of the list too


def test_a_template_we_have_no_text_for_is_shown_as_its_name_and_variables_never_an_empty_word(panel, conn):
    sent_as_template(conn, panel.tenant, panel.person, "viaje_proximo_v1", {"1": "Valerie Bala", "2": "Vancouver", "3": "20 oct"})
    [message] = login(panel, admin=True).get(f"/api/crm/monitor/{panel.tenant}/{panel.person}").get_json()["mensajes"]
    assert message["content"] == "[plantilla viaje_proximo_v1] Valerie Bala · Vancouver · 20 oct" and message["botones"] == []


# ---- who opened whose conversation (2026-10-13) ----

def as_administrator(panel, name="Edgar Duarte"):
    with panel.client.session_transaction() as s:
        s["authenticated"], s["tenant_id"], s["is_admin"] = True, panel.tenant, True
        s["vendedor_id"], s["vendedor_nombre"] = panel.person, name
    return panel


def accesses(conn):
    with conn.cursor() as cur:
        cur.execute("SELECT admin_id, admin_name, tenant_id, vendedor_id, person_name FROM monitor_access_log ORDER BY id")
        rows = cur.fetchall()
    conn.commit()
    return rows


def test_opening_a_conversation_leaves_a_line_with_who_whose_and_when_and_the_list_does_not(panel, conn):
    said(conn, panel.tenant, panel.person, "hola")
    as_administrator(panel).get("/api/crm/monitor")
    assert accesses(conn) == []                                                                         # the list alone is not an access to a conversation
    assert as_administrator(panel).get(f"/api/crm/monitor/{panel.tenant}/{panel.person}").status_code == 200
    assert accesses(conn) == [(panel.person, "Edgar Duarte", panel.tenant, panel.person, "Test person")]


def test_the_same_administrator_reopening_the_same_chat_within_ten_minutes_is_one_access(panel, conn):
    said(conn, panel.tenant, panel.person, "hola")
    for _ in range(3):
        as_administrator(panel).get(f"/api/crm/monitor/{panel.tenant}/{panel.person}")
    assert len(accesses(conn)) == 1
    with conn.cursor() as cur:
        cur.execute("UPDATE monitor_access_log SET opened_at = now() - interval '11 minutes'")
    conn.commit()
    as_administrator(panel).get(f"/api/crm/monitor/{panel.tenant}/{panel.person}")
    assert len(accesses(conn)) == 2                                                                     # after the window it is a new access


def test_a_chat_that_does_not_exist_leaves_no_line_and_the_trail_is_for_the_administrator_only(panel, conn):
    as_administrator(panel).get(f"/api/crm/monitor/{panel.tenant}/999999")
    assert accesses(conn) == []
    assert login(panel, admin=False).get("/api/crm/monitor/accesos").status_code == 403
    said(conn, panel.tenant, panel.person, "hola")
    as_administrator(panel).get(f"/api/crm/monitor/{panel.tenant}/{panel.person}")
    listed = as_administrator(panel).get("/api/crm/monitor/accesos").get_json()["accesos"]
    assert listed and listed[0]["administrador"] == "Edgar Duarte" and listed[0]["persona"] == "Test person" and listed[0]["at"]


def test_if_the_access_cannot_be_recorded_the_conversation_is_not_shown(panel, conn, monkeypatch):
    said(conn, panel.tenant, panel.person, "mensaje privado de un cliente")
    from staff_bot_v2 import panel_api

    def broken(*args, **kwargs):
        raise RuntimeError("the table is gone")
    monkeypatch.setattr(panel_api, "record_monitor_access", broken)
    answer = as_administrator(panel).get(f"/api/crm/monitor/{panel.tenant}/{panel.person}")
    assert answer.status_code == 500 and "mensaje privado" not in answer.get_data(as_text=True)
