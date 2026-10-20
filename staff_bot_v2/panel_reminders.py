# -*- coding: utf-8 -*-
"""«Recordatorios que puse»: what an owner set for someone of their team, and how it is going (Edgar, 2026-10-19, from Gisela's chat: a reminder he set on the 12th was postponed four times in five days and he only
could have known by asking her; WhatsApp lets the bot tell him only inside the 24 hours after he wrote to it, document 17, so the panel is where he can always look).

Read only. No new rule and nothing stored for this screen: it reads the reminders the bot already keeps (`notifications`, type `requested_reminder`, `created_by` = who set it for someone else; document 11) and counts
how many times each was postponed from the history the bot already writes (`reminder_postponed`, `reminder_changed`). A reminder a person sets for THEMSELVES is not here (`created_by` is empty): it is theirs.

Whose: an owner who is a person (the one logged in) sees what THEY set; the franchise's own door (no person) sees every reminder an owner of the franchise set. Always within the franchise.

Nothing in this file imports `langgraph` or `langchain`.
"""
from __future__ import annotations

MAX_ROWS = 100

# What the panel says for each state the bot keeps (`notifications.status`). A reminder that was sent and has no answer is the one worth looking at.
STATE_WORDS = {"pending": "Programado", "claimed": "Enviándose", "sent": "Enviado, sin respuesta", "done": "Hecho", "dismissed": "Quitado", "postponed": "Pospuesto"}


def reminders_set_by(conn, tenant_id: int, person_id: int | None) -> list[dict]:
    """The reminders `person_id` (or, with None, any owner of the franchise) set for others: open ones first, then the most recent. Each: who it is for, its text, when it is due (the franchise's own clock, no zone),
    its state, how many times it was postponed and when it was last, when it was sent."""
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT n.id, n.vendedor_id, r.nombre, n.created_by, COALESCE(c.nombre, ''), COALESCE(n.text, ''), n.expires_local, n.status, n.created_at, n.sent_at,
                   (SELECT count(*) FROM history h WHERE h.tenant_id = n.tenant_id AND h.entity = 'notification' AND h.entity_id = n.id AND h.action = 'reminder_postponed'),
                   (SELECT max(h.created_at) FROM history h WHERE h.tenant_id = n.tenant_id AND h.entity = 'notification' AND h.entity_id = n.id AND h.action = 'reminder_postponed')
            FROM notifications n
            JOIN vendedores r ON r.id = n.vendedor_id AND r.tenant_id = n.tenant_id
            JOIN vendedores c ON c.id = n.created_by AND c.tenant_id = n.tenant_id
            WHERE n.tenant_id = %(t)s AND n.type = 'requested_reminder' AND n.created_by IS NOT NULL AND n.created_by <> n.vendedor_id
              AND (%(p)s::int IS NULL OR n.created_by = %(p)s)
            ORDER BY (n.status IN ('pending', 'claimed', 'sent')) DESC, n.expires_at DESC, n.id DESC
            LIMIT %(limit)s
            """, {"t": tenant_id, "p": person_id, "limit": MAX_ROWS})
        rows = cur.fetchall()
    conn.commit()
    return [{"id": id_, "para_id": para_id, "para": para, "puesto_por": by, "texto": text, "vence": due.isoformat(timespec="minutes") if due else None, "estado": status, "estado_texto": STATE_WORDS.get(status, status),
             "pedido": created.isoformat(), "enviado": sent.isoformat() if sent else None, "veces_pospuesto": postponed, "ultimo_pospuesto": last.isoformat() if last else None}
            for id_, para_id, para, _, by, text, due, status, created, sent, postponed, last in rows]
