# -*- coding: utf-8 -*-
"""A search made by the server's browser when the person has a saved session (`portal_server_run`): with the real server code and the dev database, and a fake browser/runner (the runner itself is tested against a fake
portal in `test_portal_runner.py`, the real Steel run was measured by hand on 2026-11-01)."""
import contextlib

import pytest
from cryptography.fernet import Fernet

from staff_bot_v2 import outbound, portal_prefetch, portal_quotes, portal_server_run, portal_session
from staff_bot_v2.tests.test_portal_quote_filters import BASE, HOST, QUOTATION, card, conn, outbox, set_link, tools_for, who, request_for   # noqa: F401
from staff_bot_v2.tests.test_webhook import link_secret   # noqa: F401

ORIGIN = "https://staff-bot-web-production.up.railway.app"


class FakeRunner:
    """Gives the payloads the extension would post: a hotel search and the quotations."""
    def __init__(self, page, origin, *, search=None, quote=None, login=False):
        self._search, self._quote, self._login = search, quote, login
        self.quoted = []

    def search(self, request):
        return self._search

    def on_login_page(self):
        return self._login

    def quote(self, request):
        self.quoted.append(request["quote"]["hotel"])
        return self._quote(request) if callable(self._quote) else self._quote


def _hotels(*names):
    """Three hotels that win the three labels (cheapest, best, most commission), as the extension's flow tests do."""
    cards = [{**card("Barato", stars=3, price=8800.0, cancel=False), "commission_amount": 800.0}, {**card("Medio", stars=4, price=9000.0), "commission_amount": 1500.0}, {**card("Caro", stars=5, price=20000.0), "commission_amount": 3200.0}]
    return {"ok": True, "flight": [], "hotels": [c for c in cards if c["hotel_name"] in names]}


@contextlib.contextmanager
def _no_browser(cookies):
    yield None


def _job(conn, who):
    tenant, person, _ = who
    request = {**request_for(), "portal_host": HOST}
    job_id, token = portal_quotes.create_job(conn, tenant, person, request)
    return tenant, person, job_id, token, request


def _run(conn, who, runner, **extra):
    tenant, person, job_id, token, request = _job(conn, who)
    portal_server_run.run(job_id, token, request, tenant, person, HOST, ORIGIN, connect=lambda: contextlib.nullcontext(conn), pages=_no_browser, runner_factory=lambda page, origin: runner)
    return tenant, person, job_id


def _save_session(conn, who, monkeypatch):
    monkeypatch.setenv(portal_session.KEY_ENV, Fernet.generate_key().decode())
    tenant, person, _ = who
    with conn.cursor() as cur:
        portal_session.store(cur, tenant, person, HOST, [{"name": "sid", "value": "v", "domain": HOST, "path": "/", "secure": True, "httpOnly": True}])
    conn.commit()


def test_the_server_receives_the_search_as_the_extension_would_makes_the_quotations_ahead_and_sends_the_buttons(conn, who, monkeypatch):
    _save_session(conn, who, monkeypatch)
    tenant, person, _ = who
    runner = FakeRunner(None, None, search=_hotels("Barato", "Medio", "Caro"), quote=lambda r: {"ok": True, "quote_url": QUOTATION, "total": r["quote"]["total"]})
    tenant, person, job_id = _run(conn, who, runner)
    with conn.cursor() as cur:
        cur.execute("SELECT status, result->>'extension' FROM portal_quote_jobs WHERE id = %s", (job_id,))
        assert cur.fetchone() == ("received", "server")                                          # the server says who answered
        cur.execute("SELECT count(*) FROM portal_quote_jobs WHERE tenant_id = %s AND vendedor_id = %s AND request->>'mode' = 'quote' AND status = 'received'", (tenant, person))
        assert cur.fetchone()[0] == 3                                                            # the three quotations made ahead, by the same runner
    assert sorted(runner.quoted) == ["Barato", "Caro", "Medio"]
    texts = " ".join(m for m in outbox(conn, tenant, person) if isinstance(m, str))
    assert "Barato" in texts and "desactualizada" not in texts                                    # the answer arrived; no old-extension note for the server
    batch = outbound.claim_outbound_batch(conn, tenant, person)
    kinds = [m["type"] for m in batch]
    assert kinds[-1] == "buttons" and [b["id"] for b in batch[-1]["body"]["buttons"]] == ["hq:hotel:1", "hq:hotel:2", "hq:hotel:3"]   # the person taps one: the quotation is there
    assert QUOTATION in portal_prefetch.button_reply(conn, tenant, person, "hotel", 1, ORIGIN)[0]


def test_a_failed_server_run_gives_the_person_the_extensions_link_for_the_same_job(conn, who, monkeypatch):
    _save_session(conn, who, monkeypatch)

    class Broken(FakeRunner):
        def search(self, request):
            raise RuntimeError("steel went away")

    tenant, person, job_id = _run(conn, who, Broken(None, None))
    said = " ".join(m for m in outbox(conn, tenant, person) if isinstance(m, str))
    assert "Abre este enlace para buscar en HotelDO" in said and "/q/" in said and f"{job_id}." in said and "servidor" not in said
    with conn.cursor() as cur:
        cur.execute("SELECT status FROM portal_quote_jobs WHERE id = %s", (job_id,))
        assert cur.fetchone()[0] == "link_sent"                                                  # the job is still open for the extension


def test_a_session_the_portal_no_longer_accepts_is_forgotten_and_the_person_gets_the_link(conn, who, monkeypatch):
    _save_session(conn, who, monkeypatch)
    tenant, person, _ = who
    tenant, person, job_id = _run(conn, who, FakeRunner(None, None, search={"ok": False, "reason": "no_results"}, login=True))
    with conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM portal_sessions WHERE tenant_id = %s AND vendedor_id = %s", (tenant, person))
        assert cur.fetchone()[0] == 0
    assert "Abre este enlace para buscar en HotelDO" in " ".join(m for m in outbox(conn, tenant, person) if isinstance(m, str))   # the link, with no explanation of why


def test_the_tool_has_the_server_search_only_with_a_saved_session_and_the_browsers_key_and_otherwise_sends_the_link(conn, who, monkeypatch):
    tenant, person, _ = who
    set_link(conn, tenant, "HOTEL DO", f"https://{HOST}/")
    started = []
    monkeypatch.setattr(portal_server_run, "start", lambda *a, **k: started.append(a))
    ask = lambda: tools_for(conn, who).request_portal_quote("hotels", "Cancún", "2026-12-12", "2026-12-17", 2)   # noqa: E731
    monkeypatch.delenv("STEEL_API_KEY", raising=False)
    tools = tools_for(conn, who)
    assert tools.request_portal_quote("hotels", "Cancún", "2026-12-12", "2026-12-17", 2)["sent_to_the_person"] and "/q/" in tools.verbatim[0]["body"] and started == []    # no session: the link
    _save_session(conn, who, monkeypatch)
    assert portal_server_run.can_run(conn, tenant, person, HOST) is False                         # a session but no browser key: still the link
    monkeypatch.setenv("STEEL_API_KEY", "x")
    tools = tools_for(conn, who)
    out = tools.request_portal_quote("hotels", "Cancún", "2026-12-12", "2026-12-18", 2)
    assert out["sent_to_the_person"] and "/q/" not in tools.verbatim[0]["body"] and "Estoy buscando" in tools.verbatim[0]["body"] and len(started) == 1
    assert started[0][3:5] == (tenant, person)                                                    # the background run gets the person's own ids
