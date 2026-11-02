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


def _said(conn, who):
    tenant, person, _ = who
    return " ".join(m for m in outbox(conn, tenant, person) if isinstance(m, str))


def test_a_failed_server_run_tells_the_person_to_ask_again_and_closes_the_job_with_no_link(conn, who, monkeypatch):
    _save_session(conn, who, monkeypatch)

    class Broken(FakeRunner):
        def search(self, request):
            raise RuntimeError("steel went away")

    tenant, person, job_id = _run(conn, who, Broken(None, None))
    said = _said(conn, who)
    assert portal_server_run.NOT_NOW in said and "/q/" not in said                              # no search link, no session link: the session is not the cause
    with conn.cursor() as cur:
        cur.execute("SELECT status FROM portal_quote_jobs WHERE id = %s", (job_id,))
        assert cur.fetchone()[0] == "failed"                                                     # it must not stay open


def test_a_session_the_portal_no_longer_accepts_is_forgotten_and_the_person_gets_the_link_that_saves_it_again(conn, who, monkeypatch):
    _save_session(conn, who, monkeypatch)
    tenant, person, _ = who
    tenant, person, job_id = _run(conn, who, FakeRunner(None, None, search={"ok": False, "reason": "no_results"}, login=True))
    with conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM portal_sessions WHERE tenant_id = %s AND vendedor_id = %s", (tenant, person))
        assert cur.fetchone()[0] == 0
        cur.execute("SELECT request FROM portal_quote_jobs WHERE tenant_id = %s AND vendedor_id = %s AND request->>'mode' = 'session'", (tenant, person))
        waiting = cur.fetchone()[0]
    said = _said(conn, who)
    assert portal_server_run.ASK_FOR_SESSION in said and "/q/" in said
    assert waiting["pending"]["destination"] == request_for()["destination"] and "portal_host" not in waiting["pending"]   # the search the person asked for waits inside the job


def test_the_tool_searches_by_itself_with_a_saved_session_and_otherwise_sends_the_one_link_that_saves_it(conn, who, monkeypatch):
    tenant, person, _ = who
    set_link(conn, tenant, "HOTEL DO", f"https://{HOST}/")
    started = []
    monkeypatch.setattr(portal_server_run, "start", lambda *a, **k: started.append(a))
    monkeypatch.delenv("STEEL_API_KEY", raising=False)
    tools = tools_for(conn, who)
    out = tools.request_portal_quote("hotels", "Cancún", "2026-12-12", "2026-12-17", 2)
    assert "error" in out and "not available" in out["error"] and started == []                  # no browser key: nothing can search, and no link of any kind
    monkeypatch.setenv("STEEL_API_KEY", "x")
    tools = tools_for(conn, who)
    assert tools.request_portal_quote("hotels", "Cancún", "2026-12-12", "2026-12-17", 2)["sent_to_the_person"]
    assert portal_server_run.ASK_FOR_SESSION in tools.verbatim[0]["body"] and "/q/" in tools.verbatim[0]["body"] and started == []   # no session: the link that saves it
    _save_session(conn, who, monkeypatch)
    tools = tools_for(conn, who)
    out = tools.request_portal_quote("hotels", "Cancún", "2026-12-12", "2026-12-18", 2)
    assert out["sent_to_the_person"] and "/q/" not in tools.verbatim[0]["body"] and "Voy a buscar" in tools.verbatim[0]["body"] and "sesión" not in tools.verbatim[0]["body"] and len(started) == 1
    assert started[0][3:5] == (tenant, person)                                                    # the background run gets the person's own ids


def test_a_search_that_waited_for_the_session_starts_by_itself_once_when_it_arrives(conn, who, monkeypatch):
    _save_session(conn, who, monkeypatch)
    monkeypatch.setenv("STEEL_API_KEY", "x")
    tenant, person, _ = who
    pending = {k: v for k, v in {**request_for(), "portal_host": HOST}.items() if k != "portal_host"}
    link = portal_server_run.ask_for_session(conn, tenant, person, HOST, ORIGIN, pending)
    job_id, token = int(link.rsplit("/q/", 1)[1].split(".")[0]), link.rsplit(".", 1)[1]
    started = []
    starter = lambda *a: started.append(a)   # noqa: E731
    assert portal_server_run.launch_pending(conn, ORIGIN, starter=starter) == 0                  # the session job has not been answered yet: nothing starts
    portal_quotes.receive_result(conn, job_id, token, {"ok": True, "cookies": [{"name": "sid", "value": "v", "domain": HOST, "path": "/", "secure": True, "httpOnly": True}]})
    assert "Listo, buscando las mejores opciones..." in _said(conn, who) and "sesión" not in _said(conn, who)
    assert portal_server_run.launch_pending(conn, ORIGIN, starter=starter) == 1 and len(started) == 1
    assert started[0][2]["destination"] == pending["destination"] and started[0][2]["portal_host"] == HOST and started[0][3:5] == (tenant, person)
    assert portal_server_run.launch_pending(conn, ORIGIN, starter=starter) == 0                  # a second tick never runs it twice
    with conn.cursor() as cur:
        cur.execute("UPDATE portal_quote_jobs SET request = request - 'launched', received_at = now() - interval '2 hours' WHERE id = %s", (job_id,))
    conn.commit()
    assert portal_server_run.launch_pending(conn, ORIGIN, starter=starter) == 0                  # asked too long ago: the person asks again


def test_the_session_link_tells_the_page_when_a_search_is_waiting_for_it(conn, who):
    import base64, json
    tenant, person, _ = who
    link = portal_server_run.ask_for_session(conn, tenant, person, HOST, ORIGIN, {**request_for()})
    code = link.rsplit("/q/", 1)[1]
    (host, fragment), why = portal_quotes.open_payload(conn, code, ORIGIN)
    assert why is None and json.loads(base64.urlsafe_b64decode(fragment + "=" * (-len(fragment) % 4)))["search"] is True       # the page says «Listo, buscando las mejores opciones...»
    plain, token = portal_quotes.create_job(conn, tenant, person, {"mode": "session", "portal_host": HOST})
    (host, fragment), why = portal_quotes.open_payload(conn, f"{plain}.{token}", ORIGIN)
    assert "search" not in json.loads(base64.urlsafe_b64decode(fragment + "=" * (-len(fragment) % 4)))                        # a plain hand-over just says «Listo.»


def test_the_server_run_adds_the_other_platforms_to_a_hotel_search_and_goes_on_without_one_that_failed(conn, who, monkeypatch):
    from staff_bot_v2 import portal_platforms
    _save_session(conn, who, monkeypatch)
    monkeypatch.setenv("XIINBAL_USER", "u")
    monkeypatch.setenv("XIINBAL_PASS", "p")
    monkeypatch.setenv("TRAVELINN_USER", "u")
    monkeypatch.setenv("TRAVELINN_PASS", "p")
    asked = []

    def fake(name, request, *, scraper=None, seconds=None, context=None):
        asked.append(name)
        if name == "Travel Inn":
            return None                                                                          # this one failed or was late
        hotel = {**card("Solo Xiinbal", stars=4, price=7000.0), "commission_amount": 1050.0}
        return portal_quotes.clean_result({"ok": True, "hotels": [hotel], "flight": []}, "hotels")

    monkeypatch.setattr(portal_platforms, "search", fake)
    tenant, person, job_id = _run(conn, who, FakeRunner(None, None, search=_hotels("Barato", "Medio", "Caro")))
    assert sorted(asked) == ["Travel Inn"] * portal_platforms.ROUNDS + ["Xiinbal"]                  # the one that failed was tried again, the one that answered once
    with conn.cursor() as cur:
        cur.execute("SELECT result FROM portal_quote_jobs WHERE id = %s", (job_id,))
        result = cur.fetchone()[0]
    assert list(result["others"]) == ["Xiinbal"]                                                  # the answer went out with the platform that answered
    text = " ".join(m for m in outbox(conn, tenant, person) if isinstance(m, str))
    assert "📍 Xiinbal" in text and "📍 HotelDO" in text and "Solo Xiinbal" in text
    assert result["missing"] == ["Travel Inn"] and "⚠️ No pude leer Travel Inn" in text                      # the answer says which platform it does not include
