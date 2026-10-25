# -*- coding: utf-8 -*-
"""The franchise's portal links (2026-10-25, Edgar): the web portals of the wholesalers and suppliers the team opens every day (HotelDO, Travel Inn, Xiinbal, Euromundo, Expedia TAAP...), as buttons in
the panel. Each franchise keeps its own list because the addresses are the agency's own (HotelDO's carries the agency code), so it lives in a table of its own (`portal_links`), not in the code.

Everyone in the franchise sees the buttons; only an owner adds, changes or removes them (the routes are in `panel_api`). No model, no WhatsApp: the bot does not read or write this table, and the
read-only role of the query subgraph has no grant on it.

**An address typed by a person ends up as a link other people click**, so what is stored is checked here, not trusted from the form:
- only `http` and `https` (a `javascript:` or `data:` address would run in the page of whoever clicks it);
- a host with at least one dot (a bare word such as «Compranet» is not a page);
- no spaces or control characters, and no user or password inside the address (a password in a link would be shown to the whole team);
- a missing scheme is added (`www.salonnefertaritravel.com/#/login` becomes `https://...`), which is how people copy addresses from a spreadsheet.
The panel also opens them with `rel="noopener noreferrer"` in a new tab.

Nothing in this file imports `langgraph` or `langchain`.
"""
from __future__ import annotations

import re
from urllib.parse import urlsplit

import psycopg

MAX_LINKS = 60       # a franchise has a couple of dozen; more is a mistake (or abuse), not a use
MAX_NAME = 60
MAX_URL = 500


# The links every franchise is born with (Edgar, 2026-10-25: «esos links van a venir por default en cada franquicia»), from the spreadsheet of Polaris's team. Each franchise can change them: HotelDO's
# address, for one, carries the agency's own code in the real portal. Four of the spreadsheet's rows are not here by his word (HotelDO + Despegar, Compranet, SAF VENTAS and, later the same day, Magnicharters).
DEFAULT_LINKS = [
    ("TRAVEL INN", "https://www.priceagencies.com.mx/"),
    ("HOTEL DO", "https://es-hoteldo.e-agencias.com/"),
    ("Xpedia", "https://www.expediataap.mx/taap/signin"),
    ("EUROMUNDO", "https://www.euromundo.com.mx/"),   # Edgar, 2026-10-25: the public page, not the login with its return address
    ("Europamundo", "https://europamundo.euromundo.com.mx/es/security?r=%2Fes%2Fmy-books"),
    ("Ruta Maya", "https://www.rutamayatravel.com/sur4/"),
    ("RIU PRO", "https://www.riu.com/riupro"),
    ("AOL Xcaret", "https://www.aolxcaret.com/"),
    ("Azabache", "https://portal.azabache.travel/login"),
    ("Imacop", "https://agencias.imacoponline.com/"),
    ("Sierra Madre", "https://clickyreserva.travel/"),
    ("Lomas travel", "https://www.lomasagentportal.com/"),
    ("Xiinbal", "https://xiinbal.paquetedinamico.com"),
    ("Barcelo Pro", "https://www.barcelopro.com/es-es/"),
    ("ASSIST CARD", "https://agencias.assistcard.com/mx"),
    ("Café Mega Travel", "https://cafe.megatravel.com.mx/"),
    ("Nefertari", "https://www.salonnefertaritravel.com/#/login"),
]


class LinkProblem(Exception):
    """What the panel is told: a message in the person's words and the HTTP status."""

    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


def clean_name(raw) -> str:
    name = re.sub(r"\s+", " ", str(raw or "")).strip()
    if not name:
        raise LinkProblem("Falta el nombre del portal.")
    if len(name) > MAX_NAME:
        raise LinkProblem(f"El nombre es muy largo (máximo {MAX_NAME} letras).")
    return name


def clean_url(raw) -> str:
    text = str(raw or "").strip()
    if not text:
        raise LinkProblem("Falta el enlace.")
    if len(text) > MAX_URL:
        raise LinkProblem("El enlace es muy largo.")
    if any(ch.isspace() or ord(ch) < 32 for ch in text):
        raise LinkProblem("El enlace no puede llevar espacios.")
    if "://" not in text:
        text = "https://" + text
    try:
        parts = urlsplit(text)
        host = parts.hostname or ""
        parts.port   # raises for «https://javascript:alert(1)», which is not an address
    except ValueError:
        raise LinkProblem("Ese enlace no parece una página web.") from None
    if parts.scheme not in ("http", "https"):
        raise LinkProblem("El enlace debe empezar con http:// o https://.")
    if parts.username or parts.password:
        raise LinkProblem("No pongas usuario ni contraseña dentro del enlace: lo vería todo el equipo.")
    if "." not in host or host.startswith(".") or host.endswith("."):
        raise LinkProblem("Ese enlace no parece una página web.")
    return text


def seed_default_links(cur, tenant_id: int) -> None:
    """The default links of a NEW franchise, inside the transaction that creates it (`provision.create_franchise`): the franchise and its links exist together or not at all. Each one goes through the
    same address check as a typed one, so a mistake in the list above fails here, in the tests, and not in front of a franchise."""
    for position, (name, url) in enumerate(DEFAULT_LINKS, start=1):
        cur.execute("INSERT INTO portal_links (tenant_id, name, url, position) VALUES (%s, %s, %s, %s)", (tenant_id, clean_name(name), clean_url(url), position))


def list_links(conn, tenant_id: int) -> list[dict]:
    with conn.cursor() as cur:
        cur.execute("SELECT id, name, url FROM portal_links WHERE tenant_id = %s ORDER BY position, id", (tenant_id,))
        return [{"id": row[0], "nombre": row[1], "url": row[2]} for row in cur.fetchall()]


def _taken() -> LinkProblem:
    return LinkProblem("Ya tienes un portal con ese nombre.", 409)


def add_link(conn, tenant_id: int, body: dict) -> dict:
    name, url = clean_name(body.get("nombre")), clean_url(body.get("url"))
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT count(*) FROM portal_links WHERE tenant_id = %s", (tenant_id,))
            if cur.fetchone()[0] >= MAX_LINKS:
                raise LinkProblem(f"Ya tienes {MAX_LINKS} portales: quita alguno antes de agregar otro.", 409)
            cur.execute("INSERT INTO portal_links (tenant_id, name, url, position) "
                        "VALUES (%s, %s, %s, (SELECT coalesce(max(position), 0) + 1 FROM portal_links WHERE tenant_id = %s)) RETURNING id",
                        (tenant_id, name, url, tenant_id))
            link_id = cur.fetchone()[0]
        conn.commit()
    except psycopg.errors.UniqueViolation:
        conn.rollback()
        raise _taken() from None
    except LinkProblem:
        conn.rollback()
        raise
    return {"id": link_id, "nombre": name, "url": url}


def update_link(conn, tenant_id: int, link_id: int, body: dict) -> dict:
    """Only the fields that come are changed."""
    sets, args = [], []
    if "nombre" in body:
        sets.append("name = %s")
        args.append(clean_name(body["nombre"]))
    if "url" in body:
        sets.append("url = %s")
        args.append(clean_url(body["url"]))
    if not sets:
        raise LinkProblem("No hay nada que cambiar.")
    try:
        with conn.cursor() as cur:
            cur.execute(f"UPDATE portal_links SET {', '.join(sets)}, updated_at = now() WHERE id = %s AND tenant_id = %s RETURNING id, name, url", (*args, link_id, tenant_id))
            row = cur.fetchone()
        conn.commit()
    except psycopg.errors.UniqueViolation:
        conn.rollback()
        raise _taken() from None
    if row is None:
        raise LinkProblem("No se encontró ese portal.", 404)
    return {"id": row[0], "nombre": row[1], "url": row[2]}


def delete_link(conn, tenant_id: int, link_id: int) -> None:
    with conn.cursor() as cur:
        cur.execute("DELETE FROM portal_links WHERE id = %s AND tenant_id = %s", (link_id, tenant_id))
        found = cur.rowcount
    conn.commit()
    if not found:
        raise LinkProblem("No se encontró ese portal.", 404)
