# -*- coding: utf-8 -*-
"""«Recordatorios que puse»: what an owner set for someone of their team, and how it is going (Edgar, 2026-10-19, from Gisela's chat: a reminder he set on the 12th was postponed four times in five days and he only
could have known by asking her; WhatsApp lets the bot tell him only inside the 24 hours after he wrote to it, document 17, so the panel is where he can always look).

Read only. No new rule and nothing stored for this screen: it reads the reminders the bot already keeps (`notifications`, type `requested_reminder`, `created_by` = who set it for someone else; document 11) and counts
how many times each was postponed from the history the bot already writes (`reminder_postponed`, `reminder_changed`). A reminder a person sets for THEMSELVES is not here (`created_by` is empty): it is theirs.

Whose: an owner who is a person (the one logged in) sees what THEY set; the franchise's own door (no person) sees every reminder an owner of the franchise set. Always within the franchise.

Nothing in this file imports `langgraph` or `langchain`.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from staff_bot_v2.nodes.reminder_tools import MAX_AUTO_RESENDS, RESEND_AT, requeue_for_resend, resends_sql
from staff_bot_v2.panel_edit import EditProblem

MAX_ROWS = 100

# What the panel says for each state the bot keeps (`notifications.status`). A reminder that was sent and has no answer is the one worth looking at.
STATE_WORDS = {"pending": "Programado", "claimed": "Enviándose", "sent": "Enviado, sin respuesta", "done": "Hecho", "dismissed": "Quitado", "postponed": "Pospuesto"}


def reminders_of(conn, tenant_id: int, person_id: int | None) -> list[dict]:
    """What a person sees (2026-10-22, Edgar): the reminders FOR them (the ones they set for themselves and the ones somebody assigned them) and the ones they set for OTHERS; never somebody else's own agenda (document 44). With no person (the
    franchise's own door) it is what any owner set for others, as before. Each row says its `relacion`: `puse` (set for someone else), `asignado` (set for this person by someone else) or `propio`. Open ones first, then the most recent. Each: who it is for, its text, when it is due (the franchise's own clock, no zone),
    its state, how many times it was postponed and when it was last, when it was sent."""
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT n.id, n.vendedor_id, r.nombre, n.created_by, COALESCE(c.nombre, ''), COALESCE(n.text, ''), n.expires_local, n.status, n.created_at, n.sent_at,
                   (SELECT count(*) FROM history h WHERE h.tenant_id = n.tenant_id AND h.entity = 'notification' AND h.entity_id = n.id AND h.action = 'reminder_postponed'),
                   (SELECT max(h.created_at) FROM history h WHERE h.tenant_id = n.tenant_id AND h.entity = 'notification' AND h.entity_id = n.id AND h.action = 'reminder_postponed'),
                   %(auto)s, %(manual)s, n.timezone
            FROM notifications n
            JOIN vendedores r ON r.id = n.vendedor_id AND r.tenant_id = n.tenant_id
            LEFT JOIN vendedores c ON c.id = n.created_by AND c.tenant_id = n.tenant_id
            WHERE n.tenant_id = %(t)s AND n.type = 'requested_reminder' AND (
                  (%(p)s::int IS NULL AND n.created_by IS NOT NULL AND n.created_by <> n.vendedor_id)
               OR (%(p)s::int IS NOT NULL AND (n.vendedor_id = %(p)s OR (n.created_by = %(p)s AND n.vendedor_id <> %(p)s))))
            ORDER BY (n.status IN ('pending', 'claimed', 'sent')) DESC, n.expires_at DESC, n.id DESC
            LIMIT %(limit)s
            """.replace("%(auto)s", resends_sql("reminder_resent_auto")).replace("%(manual)s", resends_sql("reminder_resent")), {"t": tenant_id, "p": person_id, "limit": MAX_ROWS})
        rows = cur.fetchall()
    conn.commit()
    out = []
    from staff_bot_v2.notify import ZONE
    for id_, para_id, para, created_by_id, by, text, due, status, created, sent, postponed, last, automatic, manual, tz_name in rows:
        notices = 1 + automatic + manual   # the first one and every time it went out again since it last got a new moment
        state = STATE_WORDS.get(status, status)
        if status == "sent" and automatic >= MAX_AUTO_RESENDS:
            state = f"Sin respuesta tras {notices} avisos"   # the clock stopped: it is the owner's turn
        elif status == "sent" and notices > 1:
            state = f"Enviado, sin respuesta ({notices} avisos)"
        next_notice = None   # when the clock will send it again (the franchise's own clock, like `vence`); empty once it gave up or when the day it is due already passed
        if status == "sent" and sent and automatic < MAX_AUTO_RESENDS:
            zone = ZoneInfo(tz_name or ZONE)
            at = datetime.combine(sent.astimezone(zone).date() + timedelta(days=1), RESEND_AT)
            next_notice = at.isoformat(timespec="minutes") if at > datetime.now(zone).replace(tzinfo=None) else None
        relation = "puse" if person_id is None or (created_by_id == person_id and para_id != person_id) else "asignado" if created_by_id not in (None, person_id) else "propio"
        out.append({"id": id_, "para_id": para_id, "para": para, "puesto_por": by, "texto": text, "vence": due.isoformat(timespec="minutes") if due else None, "estado": status, "estado_texto": state,
                    "pedido": created.isoformat(), "enviado": sent.isoformat() if sent else None, "veces_pospuesto": postponed, "ultimo_pospuesto": last.isoformat() if last else None,
                    "avisos": notices, "reenvios_automaticos": automatic, "puede_reenviar": status == "sent", "proximo_aviso": next_notice, "relacion": relation})
    return out


def _ago(delta: timedelta) -> str:
    minutes = round(delta.total_seconds() / 60)
    if minutes < 1:
        return "hace un momento"
    if minutes < 60:
        return f"hace {minutes} minuto{'s' if minutes != 1 else ''}"
    hours = minutes // 60
    return f"hace {hours} hora{'s' if hours != 1 else ''}"


CONFIRM_WITHIN = timedelta(hours=24)   # a reminder that went out less than this ago is not pushed again without the owner saying yes: the person would get two almost together (2026-10-22)


def resend_now(conn, tenant_id: int, person_id: int | None, reminder_id: int, *, confirmed: bool = False) -> dict:
    """«Reenviar ahora»: the owner who set the reminder (or the franchise's own door, for any owner's) sends again one that went out and got no answer. It goes back to the queue for this very minute and the clock sends it within a
    minute, the usual way; at night it waits for the morning (the same rule as every notice). Only a `sent` one: a done, removed or postponed reminder is not waiting for an answer. Counts apart from the automatic ones."""
    from staff_bot_v2.notify import NIGHT_FROM, ZONE, may_send
    with conn.cursor() as cur:
        cur.execute("SELECT n.timezone, n.created_by, n.vendedor_id, n.status, n.sent_at FROM notifications n WHERE n.id = %s AND n.tenant_id = %s AND n.type = 'requested_reminder' FOR UPDATE", (reminder_id, tenant_id))
        row = cur.fetchone()
        if row is None or row[1] is None or row[1] == row[2] or (person_id is not None and row[1] != person_id):
            conn.rollback()
            raise EditProblem("No encontrado.", 404)   # the same answer for «does not exist» and «is not yours to see»
        tz_name, _, _, status, sent_at = row
        if status != "sent":
            conn.rollback()
            raise EditProblem("Ese recordatorio ya no está esperando respuesta: no hace falta reenviarlo.", 409)
        if not confirmed and sent_at is not None and datetime.now(timezone.utc) - sent_at < CONFIRM_WITHIN:
            conn.rollback()
            raise EditProblem(f"Se le mandó {_ago(datetime.now(timezone.utc) - sent_at)}. ¿Lo mandas otra vez?", 409, necesita_confirmacion=True)
        now_local = datetime.now(ZoneInfo(tz_name or ZONE)).replace(tzinfo=None, second=0, microsecond=0)
        requeue_for_resend(cur, tenant_id, reminder_id, now_local, tz_name or ZONE, by=person_id, automatic=False)
    conn.commit()
    now_ok = may_send(now_local, now_local)
    return {"ok": True, "ahora": now_ok, "mensaje": "Se manda en un minuto." if now_ok else "Es de noche: se manda en cuanto sea de día (a las 8:00)."}
