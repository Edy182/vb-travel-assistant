# -*- coding: utf-8 -*-
"""The data layer of the reminders (document 11, request 10): the `notifications` rows of type `requested_reminder`. No model, no graph.

- **Stored twice, on purpose** (document 19, "Local future time"): `expires_at` in UTC, which the clock claims, and `expires_local` (the wall-clock time without a zone) with the zone's NAME, because a
  future UTC instant would shift if the zone's rules changed.
- **A reminder is the person's own** (REC-05): every read and write is scoped by the tenant AND the person; someone else's reminder does not exist for them.
- **Every write is one transaction** with its history row and the row locked (`FOR UPDATE`); `commit=False` is for the shared confirmation, which commits together with marking the proposal executed.
- **A reminder that was already sent can still be marked done or postponed** (the buttons of the notice come after the sending): the statuses that count as "its own and alive" are
  `pending`, `claimed` and `sent`; a postponed one goes back to `pending`.
- Sending is NOT here: the clock is request 14 (`notify`).

Nothing in this file imports `langgraph` or `langchain`.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, time, timezone
from zoneinfo import ZoneInfo

from staff_bot_v2.nodes.find_operation import MATCH_THRESHOLD
from staff_bot_v2.tenancy import require_own_operation

ALIVE = ("pending", "claimed", "sent")
MAX_AUTO_RESENDS = 3          # a reminder nobody answers is sent again once a day at RESEND_AT, up to this many times, and then it stops (Edgar, 2026-10-22; document 11)
RESEND_AT = time(9, 0)        # in the person's zone, the day after it was last sent
RESET_ACTIONS = "('reminder_created', 'reminder_postponed', 'reminder_changed')"   # a new moment or a new text starts the count again
MAX_LISTED = 5
MAX_TEXT = 200


class ReminderConflict(Exception):
    """What was asked can no longer be written (it is gone, or it already ran its course). The message is the reason in the person's words; nothing was written."""


@dataclass(frozen=True)
class ReminderRow:
    id: int
    text: str
    when: datetime                  # wall-clock in `timezone`, no tzinfo
    timezone: str
    status: str
    operation_id: int | None = None
    client: str | None = None
    destination: str | None = None


@dataclass(frozen=True)
class TeamMember:
    id: int
    name: str
    whatsapp: str


def team_matches(conn, tenant_id: int, words: str, *, limit: int = 5) -> list[TeamMember]:
    """The ACTIVE people of THIS franchise whose name has a word like EVERY word of `words` (the same similarity as clients and quotes, accents and case ignored), best first. Only the owner's own team: another franchise's
    people do not exist here. No model."""
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT v.id, v.nombre, COALESCE(v.whatsapp, '')
            FROM vendedores v
            CROSS JOIN LATERAL (
                SELECT COALESCE(min(best), 0) AS score
                FROM (
                    SELECT COALESCE((SELECT max(word_similarity(r, w))
                                     FROM unnest(regexp_split_to_array(unaccent(lower(v.nombre)), '\\s+')) AS w
                                     WHERE length(w) >= 3), 0) AS best
                    FROM unnest(regexp_split_to_array(unaccent(lower(%(words)s)), '\\s+')) AS r
                    WHERE length(r) >= 3
                ) per_word
            ) m
            WHERE v.tenant_id = %(tenant)s AND v.activo AND m.score >= %(threshold)s
            ORDER BY m.score DESC, v.nombre LIMIT %(limit)s
            """, {"words": words, "tenant": tenant_id, "threshold": MATCH_THRESHOLD, "limit": limit})
        rows = cur.fetchall()
    conn.commit()
    return [TeamMember(*row) for row in rows]


def creator_of(conn, tenant_id: int, reminder_id: int) -> tuple[int, str] | None:
    """(who set this reminder for someone else, their WhatsApp number), or None when it is the person's own. For telling them what happened to it."""
    with conn.cursor() as cur:
        cur.execute("SELECT n.created_by, COALESCE(v.whatsapp, '') FROM notifications n JOIN vendedores v ON v.id = n.created_by AND v.tenant_id = n.tenant_id "
                    "WHERE n.id = %s AND n.tenant_id = %s AND n.created_by IS NOT NULL AND n.created_by <> n.vendedor_id", (reminder_id, tenant_id))
        row = cur.fetchone()
    conn.commit()
    return (row[0], row[1]) if row else None


def team_members(conn, tenant_id: int, *, exclude: int | None = None, limit: int = 6) -> list[TeamMember]:
    """The active people of the franchise WITH a WhatsApp number (the ones a reminder can be set for), by name, except `exclude` (the owner who asks). For offering the team when a name was not found."""
    with conn.cursor() as cur:
        cur.execute("SELECT id, nombre, COALESCE(whatsapp, '') FROM vendedores WHERE tenant_id = %s AND activo AND COALESCE(whatsapp, '') <> '' AND id IS DISTINCT FROM %s ORDER BY nombre LIMIT %s",
                    (tenant_id, exclude, limit))
        rows = cur.fetchall()
    conn.commit()
    return [TeamMember(*row) for row in rows]


def team_member(conn, tenant_id: int, person_id: int) -> TeamMember | None:
    """One ACTIVE person of THIS franchise by id (a tap's value comes from the options we stored, and is still checked here)."""
    with conn.cursor() as cur:
        cur.execute("SELECT id, nombre, COALESCE(whatsapp, '') FROM vendedores WHERE id = %s AND tenant_id = %s AND activo", (person_id, tenant_id))
        row = cur.fetchone()
    conn.commit()
    return TeamMember(*row) if row else None


def to_utc(when: datetime, tz_name: str) -> datetime:
    return when.replace(tzinfo=ZoneInfo(tz_name)).astimezone(timezone.utc)


def resends_sql(action: str) -> str:
    """A SQL expression (for a query whose reminder is `n`) that counts the re-sends of one kind since the reminder last got a new moment or text."""
    return (f"(SELECT count(*) FROM history h WHERE h.tenant_id = n.tenant_id AND h.entity = 'notification' AND h.entity_id = n.id AND h.action = '{action}' AND h.created_at > "
            f"COALESCE((SELECT max(x.created_at) FROM history x WHERE x.tenant_id = n.tenant_id AND x.entity = 'notification' AND x.entity_id = n.id AND x.action IN {RESET_ACTIONS}), '-infinity'::timestamptz))")


def resend_counts(cur, tenant_id: int, reminder_id: int) -> tuple[int, int]:
    """(the automatic re-sends, the ones the owner asked for) since the reminder last got a new moment or text."""
    cur.execute(f"SELECT {resends_sql('reminder_resent_auto')}, {resends_sql('reminder_resent')} FROM notifications n WHERE n.id = %s AND n.tenant_id = %s", (reminder_id, tenant_id))
    row = cur.fetchone()
    return (row[0], row[1]) if row else (0, 0)


def requeue_for_resend(cur, tenant_id: int, reminder_id: int, when: datetime, tz_name: str, *, by: int | None, automatic: bool) -> bool:
    """Puts a reminder that was SENT and got no answer back in the queue for `when` (the franchise's clock): the clock sends it the way it sends any reminder (night window, template or free text, a new idempotency
    key because the moment is new). Only a `sent` one: a done, removed or postponed one is not sent again. The history says who and how. Returns whether it was queued."""
    cur.execute("UPDATE notifications SET expires_at = %s, expires_local = %s, status = 'pending', claimed_at = NULL, attempts = 0 WHERE id = %s AND tenant_id = %s AND type = 'requested_reminder' AND status = 'sent'",
                (to_utc(when, tz_name), when, reminder_id, tenant_id))
    if not cur.rowcount:
        return False
    _history(cur, tenant_id, by, reminder_id, "reminder_resent_auto" if automatic else "reminder_resent", after=when.isoformat(timespec="minutes"))
    return True


def _history(cur, tenant_id: int, salesperson_id: int, entity_id: int, action: str, *, before: str | None = None, after: str | None = None, proposal_id: int | None = None) -> None:
    cur.execute("INSERT INTO history (tenant_id, vendedor_id, entity, entity_id, action, field, before, after, proposal_id, status) VALUES (%s, %s, 'notification', %s, %s, 'when', %s, %s, %s, 'ok')",
                (tenant_id, salesperson_id, entity_id, action, before, after, proposal_id))


SELECT = ("SELECT n.id, n.text, n.expires_local, n.timezone, n.status, n.operation_id, c.name, o.destination FROM notifications n "
          "LEFT JOIN operations o ON o.id = n.operation_id AND o.tenant_id = n.tenant_id LEFT JOIN clients c ON c.id = o.client_id AND c.tenant_id = o.tenant_id ")


def create_reminder(conn, tenant_id: int, salesperson_id: int, text: str, when: datetime, tz_name: str, *, operation_id: int | None = None, idempotency_key: str | None = None,
                    proposal_id: int | None = None, commit: bool = True, created_by: int | None = None) -> tuple[ReminderRow, bool]:
    """(the reminder, whether it already existed). The same `idempotency_key` twice (a second tap on Confirmar) finds the first one. `salesperson_id` is who RECEIVES it; `created_by` is the owner who set it for them
    (None = their own). A recipient of another franchise or one who is no longer active is refused here, whatever the caller checked."""
    try:
        with conn.cursor() as cur:
            if idempotency_key:
                cur.execute(SELECT + "WHERE n.tenant_id = %s AND n.idempotency_key = %s", (tenant_id, idempotency_key))
                same = cur.fetchone()
                if same:
                    conn.commit()
                    return ReminderRow(*same), True
            require_own_operation(cur, tenant_id, operation_id)
            if created_by is not None and created_by != salesperson_id:
                cur.execute("SELECT 1 FROM vendedores WHERE id = %s AND tenant_id = %s AND activo", (salesperson_id, tenant_id))
                if cur.fetchone() is None:
                    raise ReminderConflict("esa persona ya no está en tu equipo")
            cur.execute("INSERT INTO notifications (tenant_id, vendedor_id, type, text, operation_id, expires_at, expires_local, timezone, idempotency_key, created_by) "
                        "VALUES (%s, %s, 'requested_reminder', %s, %s, %s, %s, %s, %s, %s) RETURNING id",
                        (tenant_id, salesperson_id, text[:MAX_TEXT], operation_id, to_utc(when, tz_name), when, tz_name, idempotency_key, created_by if created_by != salesperson_id else None))
            reminder_id = cur.fetchone()[0]
            _history(cur, tenant_id, created_by or salesperson_id, reminder_id, "reminder_created", after=when.isoformat(timespec="minutes"), proposal_id=proposal_id)
            cur.execute(SELECT + "WHERE n.id = %s AND n.tenant_id = %s", (reminder_id, tenant_id))
            row = ReminderRow(*cur.fetchone())
        if commit:
            conn.commit()
    except Exception:
        conn.rollback()
        raise
    return row, False


def list_reminders(conn, tenant_id: int, salesperson_id: int, limit: int = MAX_LISTED, *, alive: bool = False) -> tuple[list[ReminderRow], int]:
    """(the person's next reminders, soonest first, how many there are in all). `alive` also counts the ones already sent (to find the one a notice was about)."""
    statuses = list(ALIVE) if alive else ["pending"]
    with conn.cursor() as cur:
        cur.execute(SELECT + "WHERE n.tenant_id = %s AND n.vendedor_id = %s AND n.type = 'requested_reminder' AND n.status = ANY(%s) ORDER BY n.expires_at, n.id LIMIT %s",
                    (tenant_id, salesperson_id, statuses, limit))
        rows = [ReminderRow(*r) for r in cur.fetchall()]
        cur.execute("SELECT count(*) FROM notifications WHERE tenant_id = %s AND vendedor_id = %s AND type = 'requested_reminder' AND status = ANY(%s)", (tenant_id, salesperson_id, statuses))
        total = cur.fetchone()[0]
    conn.commit()
    return rows, total


def list_assigned(conn, tenant_id: int, limit: int = MAX_LISTED) -> tuple[list[tuple[ReminderRow, str, str]], int]:
    """(the reminders of THIS franchise that someone set for somebody else and are NOT closed yet, each with who gets it and who set it, soonest first, how many there are in all). «Not closed» is pending, claimed or SENT:
    one that already went out stays here until the person marks it done, moves it or removes it, because the owner who set it wants to know it is still open (Edgar, 2026-10-13: it vanished from the list at the hour it fired).
    Whoever asks is checked by the caller (an owner): what each person sets for themselves is their own agenda and is not here (document 44)."""
    where = "WHERE n.tenant_id = %s AND n.created_by IS NOT NULL AND n.vendedor_id <> n.created_by AND n.type = 'requested_reminder' AND n.status = ANY(%s) "
    joins = ", v.nombre, cb.nombre FROM notifications n JOIN vendedores v ON v.id = n.vendedor_id AND v.tenant_id = n.tenant_id JOIN vendedores cb ON cb.id = n.created_by AND cb.tenant_id = n.tenant_id "
    with conn.cursor() as cur:
        cur.execute(SELECT.replace("FROM notifications n ", joins, 1) + where + "ORDER BY n.expires_at, n.id LIMIT %s", (tenant_id, list(ALIVE), limit))
        rows = [(ReminderRow(*r[:-2]), r[-2], r[-1]) for r in cur.fetchall()]
        cur.execute("SELECT count(*) FROM notifications n WHERE n.tenant_id = %s AND n.created_by IS NOT NULL AND n.vendedor_id <> n.created_by AND n.type = 'requested_reminder' AND n.status = ANY(%s)", (tenant_id, list(ALIVE)))
        total = cur.fetchone()[0]
    conn.commit()
    return rows, total


def get_reminder(conn, tenant_id: int, salesperson_id: int, reminder_id: int) -> ReminderRow | None:
    """The person's own reminder if it is still alive (pending, claimed or sent); None for someone else's, a removed one or one that is done."""
    with conn.cursor() as cur:
        cur.execute(SELECT + "WHERE n.id = %s AND n.tenant_id = %s AND n.vendedor_id = %s AND n.type = 'requested_reminder' AND n.status = ANY(%s)",
                    (reminder_id, tenant_id, salesperson_id, list(ALIVE)))
        row = cur.fetchone()
    conn.commit()
    return ReminderRow(*row) if row else None


def _locked(cur, tenant_id: int, salesperson_id: int, reminder_id: int):
    cur.execute("SELECT text, expires_local, timezone FROM notifications WHERE id = %s AND tenant_id = %s AND vendedor_id = %s AND type = 'requested_reminder' AND status = ANY(%s) FOR UPDATE",
                (reminder_id, tenant_id, salesperson_id, list(ALIVE)))
    row = cur.fetchone()
    if row is None:
        raise ReminderConflict("ese recordatorio ya no existe")
    return row


def reschedule(conn, tenant_id: int, salesperson_id: int, reminder_id: int, when: datetime, *, text: str | None = None, commit: bool = True) -> tuple[datetime, datetime]:
    """Postpones (or changes the text and the time of) a reminder: it goes back to `pending` for its new moment and can be sent again. Returns (what it was, what it is)."""
    try:
        with conn.cursor() as cur:
            old_text, old_when, tz_name = _locked(cur, tenant_id, salesperson_id, reminder_id)
            cur.execute("UPDATE notifications SET expires_at = %s, expires_local = %s, text = %s, status = 'pending', claimed_at = NULL, sent_at = NULL, attempts = 0 WHERE id = %s AND tenant_id = %s",
                        (to_utc(when, tz_name), when, (text or old_text)[:MAX_TEXT], reminder_id, tenant_id))
            _history(cur, tenant_id, salesperson_id, reminder_id, "reminder_postponed" if text is None else "reminder_changed", before=old_when.isoformat(timespec="minutes"),
                     after=when.isoformat(timespec="minutes"))
        if commit:
            conn.commit()
    except Exception:
        conn.rollback()
        raise
    return old_when, when


def change_text(conn, tenant_id: int, salesperson_id: int, reminder_id: int, text: str, *, commit: bool = True) -> str:
    """Changes only what the reminder says (it keeps its moment). Returns what it said before."""
    try:
        with conn.cursor() as cur:
            old_text, _, _ = _locked(cur, tenant_id, salesperson_id, reminder_id)
            cur.execute("UPDATE notifications SET text = %s WHERE id = %s AND tenant_id = %s", (text[:MAX_TEXT], reminder_id, tenant_id))
            _history(cur, tenant_id, salesperson_id, reminder_id, "reminder_text_changed", before=old_text, after=text[:MAX_TEXT])
        if commit:
            conn.commit()
    except Exception:
        conn.rollback()
        raise
    return old_text


def close_reminder(conn, tenant_id: int, salesperson_id: int, reminder_id: int, status: str, *, commit: bool = True) -> str:
    """`done` (the person did it) or `dismissed` (the person removed it). Returns its text."""
    if status not in ("done", "dismissed"):
        raise ValueError(status)
    try:
        with conn.cursor() as cur:
            text, when, _ = _locked(cur, tenant_id, salesperson_id, reminder_id)
            cur.execute("UPDATE notifications SET status = %s WHERE id = %s AND tenant_id = %s", (status, reminder_id, tenant_id))
            _history(cur, tenant_id, salesperson_id, reminder_id, "reminder_done" if status == "done" else "reminder_removed", before=when.isoformat(timespec="minutes"))
        if commit:
            conn.commit()
    except Exception:
        conn.rollback()
        raise
    return text


__all__ = ["ALIVE", "MAX_AUTO_RESENDS", "MAX_LISTED", "RESEND_AT", "requeue_for_resend", "resend_counts", "resends_sql", "ReminderConflict", "ReminderRow", "change_text", "close_reminder", "create_reminder", "get_reminder", "list_reminders", "reschedule", "to_utc"]
