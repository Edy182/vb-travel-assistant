# -*- coding: utf-8 -*-
"""The code a portal e-mails (Travel Inn) is asked from the person on WhatsApp and taken from their answer by code, before any model (`portal_verification`)."""
import contextlib
import threading

import pytest

from staff_bot_v2 import portal_verification
from staff_bot_v2.tests.test_portal_quote_filters import conn, outbox, who   # noqa: F401


def _number_of(conn, person):
    with conn.cursor() as cur:
        cur.execute("SELECT whatsapp FROM vendedores WHERE id = %s", (person,))
        return cur.fetchone()[0]


def _wait_rows(conn, tenant, person, status="waiting", seconds=5.0):
    import time
    end = time.time() + seconds
    while time.time() < end:
        with conn.cursor() as cur:
            cur.execute("SELECT count(*) FROM portal_verifications WHERE tenant_id = %s AND vendedor_id = %s AND status = %s", (tenant, person, status))
            found = cur.fetchone()[0]
        conn.commit()
        if found:
            return True
        time.sleep(0.05)
    return False


def test_only_a_message_of_digits_from_a_person_a_portal_waits_on_is_the_code(conn, who):
    tenant, person, _ = who
    number = _number_of(conn, person)
    assert portal_verification.receive(conn, tenant, person, "482913") is False                 # nobody is waiting: it is an ordinary message
    with conn.cursor() as cur:
        cur.execute("INSERT INTO portal_verifications (tenant_id, vendedor_id, portal, expires_at) VALUES (%s, %s, 'Travel Inn', now() + interval '2 minutes')", (tenant, person))
    conn.commit()
    for text in ("hola", "mi código es 482913", "12", "123456789", "", None, "48 29 13"):
        assert portal_verification.receive(conn, tenant, person, text) is False                 # only a message that is just the digits
    assert portal_verification.receive(conn, tenant, person + 1000, "482913") is False          # another person's message is not the code
    assert portal_verification.receive(conn, tenant, person, " 482913 ") is True
    assert portal_verification.receive(conn, tenant, person, "482913") is False                 # one code answers one wait


def test_the_scraper_thread_asks_on_whatsapp_waits_and_gets_the_code(conn, who):
    tenant, person, _ = who
    number = _number_of(conn, person)
    got = {}

    def thread():
        got["code"] = portal_verification.ask(lambda: contextlib.nullcontext(conn), tenant, person, "Travel Inn", number=number, seconds=20, poll=0.05)

    # a second connection plays the inbound handler (the other thread owns `conn` while it waits)
    import psycopg, os
    other = psycopg.connect(os.environ["STAFF_BOT_DEV_DATABASE_URL"])
    try:
        t = threading.Thread(target=thread)
        t.start()
        assert _wait_rows(other, tenant, person)                                               # the wait is open
        assert portal_verification.receive(other, tenant, person, "731904") is True
        t.join(10)
    finally:
        other.close()
    assert got["code"] == "731904"
    assert any("Travel Inn te mandó un código por correo" in m for m in outbox(conn, tenant, person) if isinstance(m, str))   # ONE message asked for it
    with conn.cursor() as cur:
        cur.execute("SELECT code FROM portal_verifications WHERE tenant_id = %s AND vendedor_id = %s", (tenant, person))
        assert cur.fetchone()[0] is None                                                       # the code is not kept


def test_nobody_answering_leaves_the_search_going_without_that_platform_and_there_is_nobody_to_ask_without_a_number(conn, who):
    tenant, person, _ = who
    number = _number_of(conn, person)
    clock = iter([0.0, 1.0, 2.0, 3.0, 4.0, 5.0, 6.0])
    assert portal_verification.ask(lambda: contextlib.nullcontext(conn), tenant, person, "Travel Inn", number=number, seconds=3, poll=0, sleep=lambda s: None, clock=lambda: next(clock)) is None
    with conn.cursor() as cur:
        cur.execute("SELECT status FROM portal_verifications WHERE tenant_id = %s AND vendedor_id = %s", (tenant, person))
        assert cur.fetchone()[0] == "expired"
    assert portal_verification.ask(lambda: contextlib.nullcontext(conn), tenant, person, "Travel Inn", number=None) is None
