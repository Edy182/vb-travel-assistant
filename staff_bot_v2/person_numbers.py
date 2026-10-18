# -*- coding: utf-8 -*-
"""The WhatsApp numbers of a person (document 48): the PRIMARY one stays in `vendedores.whatsapp`, the extra ones in `vendedor_numeros`. A number belongs to ONE active person in the whole system. No model.

Every function takes an open cursor and works inside the caller's transaction. Numbers come in already normalised (`panel_auth.normalize_whatsapp`): this module compares by the LAST TEN DIGITS only to find
a clash (the stricter whole-number identity of an inbound message, `webhook.canonical_number`, stays in the webhook).
"""
from __future__ import annotations

import re

TAIL = "right(regexp_replace({column}, '\\D', '', 'g'), 10)"


class NumberProblem(Exception):
    """What was asked cannot be done; the message is the reason in the person's words."""


def tail(number: str | None) -> str:
    return re.sub(r"\D", "", number or "")[-10:]


def owner_of(cur, number: str, *, but_person: int | None = None) -> tuple[int, int] | None:
    """`(tenant_id, person_id)` of the ACTIVE person who holds this number, as primary or as extra; None if nobody does. `but_person` leaves that person out (to move their own number)."""
    key = tail(number)
    cur.execute(f"SELECT tenant_id, id FROM vendedores WHERE {TAIL.format(column='whatsapp')} = %s AND activo AND id IS DISTINCT FROM %s", (key, but_person))
    found = cur.fetchone()
    if found:
        return found
    cur.execute(f"SELECT n.tenant_id, n.vendedor_id FROM vendedor_numeros n JOIN vendedores v ON v.id = n.vendedor_id AND v.tenant_id = n.tenant_id "
                f"WHERE {TAIL.format(column='n.whatsapp')} = %s AND n.deleted_at IS NULL AND v.activo AND v.id IS DISTINCT FROM %s", (key, but_person))
    return cur.fetchone()


def numbers_of(cur, tenant_id: int, person_id: int) -> list[dict]:
    """The person's numbers, the primary first: `{"id": None, "whatsapp", "principal": True}` then the extras `{"id", "whatsapp", "principal": False}` oldest first."""
    cur.execute("SELECT COALESCE(whatsapp, '') FROM vendedores WHERE id = %s AND tenant_id = %s", (person_id, tenant_id))
    row = cur.fetchone()
    out = [{"id": None, "whatsapp": row[0], "principal": True}] if row and row[0] else []
    cur.execute("SELECT id, whatsapp FROM vendedor_numeros WHERE tenant_id = %s AND vendedor_id = %s AND deleted_at IS NULL ORDER BY id", (tenant_id, person_id))
    return out + [{"id": i, "whatsapp": w, "principal": False} for i, w in cur.fetchall()]


def add_number(cur, tenant_id: int, person_id: int, number: str) -> int:
    """Another number for this person. Refused if any other active person already holds it, or the person already has it."""
    cur.execute("SELECT activo FROM vendedores WHERE id = %s AND tenant_id = %s FOR UPDATE", (person_id, tenant_id))
    if cur.fetchone() is None:
        raise NumberProblem("Esa persona no está en esa franquicia.")
    held = owner_of(cur, number)
    if held is not None:
        raise NumberProblem("Ese número ya es de esa persona." if held == (tenant_id, person_id) else "Ese número ya está registrado con otra persona.")
    cur.execute("INSERT INTO vendedor_numeros (tenant_id, vendedor_id, whatsapp) VALUES (%s, %s, %s) RETURNING id", (tenant_id, person_id, number))
    return cur.fetchone()[0]


def remove_number(cur, tenant_id: int, person_id: int, number_id: int | None) -> None:
    """Takes a number away: an extra by its id, or the PRIMARY (`number_id` None), which promotes the oldest extra. The last number of a person stays: deactivate the person instead."""
    cur.execute("SELECT 1 FROM vendedores WHERE id = %s AND tenant_id = %s FOR UPDATE", (person_id, tenant_id))
    if cur.fetchone() is None:
        raise NumberProblem("Esa persona no está en esa franquicia.")
    listed = numbers_of(cur, tenant_id, person_id)
    if len(listed) <= 1:
        raise NumberProblem("Es el único número de esa persona: para quitarle el acceso, desactívala.")
    extras = [n for n in listed if not n["principal"]]
    if number_id is None:   # the primary leaves: the oldest extra takes its place
        if not extras:
            raise NumberProblem("Es el único número de esa persona: para quitarle el acceso, desactívala.")
        promoted = extras[0]
        cur.execute("UPDATE vendedor_numeros SET deleted_at = now() WHERE id = %s AND tenant_id = %s", (promoted["id"], tenant_id))
        cur.execute("UPDATE vendedores SET whatsapp = %s WHERE id = %s AND tenant_id = %s", (promoted["whatsapp"], person_id, tenant_id))
    else:
        cur.execute("UPDATE vendedor_numeros SET deleted_at = now() WHERE id = %s AND tenant_id = %s AND vendedor_id = %s AND deleted_at IS NULL RETURNING id", (number_id, tenant_id, person_id))
        if cur.fetchone() is None:
            raise NumberProblem("Ese número ya no está.")
    cur.execute("DELETE FROM reply_numbers WHERE vendedor_id = %s AND tenant_id = %s", (person_id, tenant_id))   # the next answer goes to a number the person still has


def remember_reply_number(cur, tenant_id: int, person_id: int, number: str) -> None:
    """The number this person just wrote from: the next answer goes there (document 48, N4)."""
    cur.execute("INSERT INTO reply_numbers (vendedor_id, tenant_id, whatsapp) VALUES (%s, %s, %s) "
                "ON CONFLICT (vendedor_id) DO UPDATE SET whatsapp = EXCLUDED.whatsapp, updated_at = now() WHERE reply_numbers.tenant_id = EXCLUDED.tenant_id", (person_id, tenant_id, number))


def reply_number(cur, tenant_id: int, person_id: int) -> str | None:
    """The number to answer to: the one the person last wrote from, if it is still theirs; else None (the caller uses the primary)."""
    cur.execute("SELECT whatsapp FROM reply_numbers WHERE vendedor_id = %s AND tenant_id = %s", (person_id, tenant_id))
    row = cur.fetchone()
    if row is None:
        return None
    mine = {tail(n["whatsapp"]) for n in numbers_of(cur, tenant_id, person_id)}
    return row[0] if tail(row[0]) in mine else None
