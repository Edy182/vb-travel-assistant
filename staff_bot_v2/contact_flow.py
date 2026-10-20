# -*- coding: utf-8 -*-
"""A contact card shared on WhatsApp becomes the client's phone (plan of 2026-10-19, step 2; the panel's «Agregar teléfono» is step 1). NO MODEL: the card says a name and a number, and the code
decides what to do with them.

    shared card -> read (`nodes/shared_contact`) -> which client?  -> ONE open quote or sale of that client -> write (or ask first) -> say it
                                                       |
                                                       +-- the name matches no client / several -> the person picks the operation (a question, `purpose = contact_phone`)

**Which client.** The card's name is compared with the names of the clients the person may see (`permissions.only_person`) that have something OPEN, word by word and without accents: it matches when every
word of one is in the other («Valerie» and «Valerie Gómez», «Prima Valerie» and «Valerie»). A name that matches ONE client goes straight to that client's latest open operation; none or several are asked
about, never guessed (document 20's rule for a reference: the person picks among the options WE stored). A heuristic with a name: the word rule has no measured error rate, and a nickname («Vale») matches
nothing, which is the safe side of it: it asks.

**How it writes.** The same write as the chat's «el teléfono es …» and the panel's field (`change_tools.apply_changes`: E.164, the history with its intent first, the version lock, the franchise's unique
phone, CMB-05: each person changes their own, an owner anyone's). A phone is not risky (CMB-01), so it is written and said. **When the client already has ANOTHER phone it is not overwritten silently:** the
usual confirmation is asked (a proposal with Confirmar / Corregir / Descartar), because a card shared by mistake would otherwise replace a good number.

**Declared deviations / limits** (each in documents 06 and 13): (1) one card per message: with several the person is told to send them one at a time; (2) a card with several numbers is not guessed, the
person is asked to write the one they mean; (3) only saved operations: a registration still in progress (a draft) does not take the card, the person is told; (4) the person is told, in every case, what was
written or why nothing was.

Nothing in this file imports `langgraph` or `langchain`.
"""
from __future__ import annotations

import logging

from staff_bot_v2 import change_flow, permissions
from staff_bot_v2.contracts import ResultType, User
from staff_bot_v2.focus import with_focus
from staff_bot_v2.nodes import ask_for_data as afd
from staff_bot_v2.nodes.ask_for_data import AnswerOutcome, Option, QuestionKind
from staff_bot_v2.nodes.change_tools import Change, load_operation
from staff_bot_v2.nodes.find_operation import significant_words
from staff_bot_v2.nodes.payment_tools import MAX_OPTIONS, recent_operations
from staff_bot_v2.nodes.shared_contact import SharedContact, parse_vcards

log = logging.getLogger(__name__)

FLOW = "contact"
PURPOSE = "contact_phone"


def _say(text: str, operation_id: int | None = None) -> dict:
    return with_focus({"result": {"type": ResultType.GENERAL_ANSWER.value, "data": {"text": text}}}, operation_id)


def read_files(files: list[dict]) -> list[SharedContact]:
    """The cards of the message's files (read from the staged copies the runner downloaded)."""
    cards: list[SharedContact] = []
    for file in files:
        path = file.get("path")
        if not path or (file.get("size_bytes") or 0) <= 0:
            continue
        try:
            with open(path, "rb") as handle:
                raw = handle.read(2 * 1024 * 1024)
        except OSError:
            log.warning("a contact card could not be read", exc_info=True)
            continue
        cards.extend(parse_vcards(raw))
    return cards


def _name_matches(card_name: str, client_name: str) -> bool:
    one, other = set(significant_words(card_name).split()), set(significant_words(client_name).split())
    return bool(one) and bool(other) and (one <= other or other <= one)


def _open_clients(conn, tenant_id: int, only_person: int | None) -> list[tuple[int, str, int, str, str]]:
    """(client id, name, its latest open operation, that operation's destination and kind), one row per client with something open, the ones the person may see."""
    with conn.cursor() as cur:
        cur.execute(
            "SELECT DISTINCT ON (c.id) c.id, c.name, o.id, o.destination, o.type FROM operations o JOIN clients c ON c.id = o.client_id "
            "WHERE o.tenant_id = %s AND o.status = 'active' AND (%s::int IS NULL OR o.vendedor_id = %s) ORDER BY c.id, o.updated_at DESC, o.id DESC",
            (tenant_id, only_person, only_person))
        rows = cur.fetchall()
    conn.commit()
    return rows


def _option(client: str, destination: str, kind: str, operation_id: int) -> Option:
    return Option(str(operation_id), client, f"{destination}{' · cotización' if kind == 'quote' else ''}")


def _ask_which(conn, user: User, card_name: str, phone: str, options: list[Option], lead: str) -> dict:
    subject = {"flow": FLOW, "purpose": PURPOSE, "phone": phone, "contact": card_name, "ask": lead}
    _, messages = afd.open_question(conn, user["tenant_id"], user["salesperson_id"], QuestionKind.WHICH_OPERATION, subject, options)
    return {"output": [m.model_dump() if hasattr(m, "model_dump") else m for m in messages]}


def share_contact(conn, user: User, files: list[dict]) -> dict:
    """The whole path for a message that is only contact cards: a state update (`result` or `output`)."""
    cards = read_files(files)
    if not cards:
        return _say("No pude leer ese contacto. Mándamelo otra vez o dime el teléfono, por ejemplo «el teléfono de Valerie es 55 1234 5678».")
    if len(cards) > 1:
        return _say("Me llegaron varios contactos. Mándamelos de uno en uno para saber a quién va cada teléfono.")
    card = cards[0]
    who = card.name or "ese contacto"
    if not card.phones:
        extra = f" (lo que trae, «{card.unreadable[0]}», no es un número válido)" if card.unreadable else ""
        return _say(f"{who[:1].upper() + who[1:]} no trae un teléfono que pueda usar{extra}. Dime el número, por ejemplo «el teléfono de {card.name or 'Valerie'} es 55 1234 5678».")
    if len(card.phones) > 1:
        return _say(f"{who} trae {len(card.phones)} números ({', '.join(card.phones)}). No quiero adivinar: dime cuál es, por ejemplo «el teléfono de {card.name or 'Valerie'} es {card.phones[0]}».")
    phone = card.phones[0]
    tenant_id = user["tenant_id"]
    clients = _open_clients(conn, tenant_id, permissions.only_person(user))
    matching = [row for row in clients if card.name and _name_matches(card.name, row[1])]
    if len(matching) == 1:
        return _write(conn, user, matching[0][2], phone, card.name)
    if matching:
        options = [_option(name, destination, kind, operation_id) for _, name, operation_id, destination, kind in matching[:MAX_OPTIONS]]
        return _ask_which(conn, user, card.name, phone, options, f"Me compartiste a {who} ({phone}) y hay varios clientes que podrían ser. ¿De cuál es ese teléfono?")
    latest = recent_operations(conn, tenant_id, only_person=permissions.only_person(user))
    if not latest:
        return _say(f"Recibí a {who} ({phone}), pero no tienes cotizaciones ni ventas abiertas para guardárselo. Primero registra la cotización y luego me lo compartes.")
    options = [Option(str(m.id), m.client, f"{m.destination}{' · cotización' if m.type == 'quote' else ''}") for m in latest]
    return _ask_which(conn, user, card.name, phone, options, f"Recibí a {who} ({phone}), pero no hay un cliente con ese nombre entre tus cotizaciones y ventas abiertas. ¿De cuál es ese teléfono?")


def _write(conn, user: User, operation_id: int, phone: str, card_name: str) -> dict:
    """The phone of one operation's client: written and said, or asked first when it would replace another number."""
    tenant_id, person = user["tenant_id"], user["salesperson_id"]
    operation = load_operation(conn, tenant_id, operation_id)
    if operation is None:
        return {"result": {"type": ResultType.NOT_FOUND.value, "data": {}}}
    here = f"{'la venta' if operation.type == 'sale' else 'la cotización'} de {operation.client} a {operation.destination}"
    if not operation.open:
        return _say(f"Ese cliente ya no tiene nada abierto ({here}), así que no le guardo el teléfono.", operation.id)
    current = operation.values.get("client_phone")
    if current == phone:
        return _say(f"{operation.client} ya tenía ese teléfono ({phone}). No cambié nada.", operation.id)
    return change_flow.write_changes(conn, user, operation, [Change("client_phone", phone)], text=f"contacto compartido: {card_name}", confirm_first=bool(current))


def answer(conn, user: User, outcome: AnswerOutcome) -> dict:
    """The person chose the operation: the phone the question carried goes to ITS client (the id comes from the options we stored, never from their words)."""
    subject = outcome.subject
    return _write(conn, user, int(outcome.answer["value"]), subject["phone"], subject.get("contact") or "")


def make_shared_contact(get_conn):
    """The graph node for the route `shared_contact`."""
    def node(state) -> dict:
        user = state["user"]
        return share_contact(get_conn(), user, state["input"].get("files") or [])
    return node


__all__ = ["FLOW", "PURPOSE", "answer", "make_shared_contact", "share_contact"]