# -*- coding: utf-8 -*-
"""Tests for confirm.py and registration.py against a real Postgres (rules TRA-04, TRA-05 and REG-07). The point of the piece is
what does NOT happen: a second write, a write after expiry, a write for someone else, a write of stale data."""
import os
import threading
from datetime import date
from decimal import Decimal

import psycopg
import pytest

from staff_bot_v2 import confirm, registration
from staff_bot_v2.confirm import ConflictError, Outcome, Reply, read_reply
from staff_bot_v2.operation_data import Kind, OperationData
from staff_bot_v2.tests._factories import make_salesperson, make_tenant

DSN = os.environ.get("STAFF_BOT_DEV_DATABASE_URL")
TODAY = date(2026, 9, 29)
DEP, RET = date(2026, 12, 20), date(2026, 12, 27)


@pytest.fixture(scope="module")
def conn():
    if not DSN:
        pytest.skip("STAFF_BOT_DEV_DATABASE_URL not configured")
    from staff_bot_v2.dev import prepare_test_database
    return prepare_test_database(DSN)


class Scene:
    def __init__(self, conn):
        self.conn = conn
        self.tenant = make_tenant(conn)
        self.person = make_salesperson(conn, self.tenant)
        with conn.cursor() as cur:
            cur.execute("INSERT INTO suppliers (tenant_id, name, normalized_name) VALUES (%s, 'Mayoreo Sol', 'mayoreo sol') RETURNING id",
                        (self.tenant,))
            self.supplier = cur.fetchone()[0]
        conn.commit()

    def data(self, **kw):
        base = dict(kind=Kind.QUOTE, primary_passenger="Julián Rivas", destination="Japón", departure_date=DEP, return_date=RET,
                    price=Decimal("48000"), supplier_id=self.supplier, supplier_name="Mayoreo Sol",
                    commission=Decimal("3000"))   # 2026-10-18: a quote needs its commission too
        return OperationData(**{**base, **kw})

    def propose(self, **kw):
        return registration.propose_registration(self.conn, self.tenant, self.person, self.data(**kw), today=TODAY)

    def executor(self):
        return registration.registration_executor(self.tenant, self.person, today=TODAY)

    def confirm(self, proposal_id, conn=None):
        return confirm.confirm(conn or self.conn, self.tenant, self.person, proposal_id, self.executor())

    def count(self, table="operations"):
        with self.conn.cursor() as cur:
            cur.execute(f"SELECT count(*) FROM {table} WHERE tenant_id = %s", (self.tenant,))
            return cur.fetchone()[0]

    def status(self, proposal_id):
        with self.conn.cursor() as cur:
            cur.execute("SELECT status FROM proposals WHERE id = %s", (proposal_id,))
            return cur.fetchone()[0]

    def age(self, proposal_id, hours=25):
        with self.conn.cursor() as cur:
            cur.execute("UPDATE proposals SET expires_at = now() - make_interval(hours => %s) WHERE id = %s", (hours - 24, proposal_id))
        self.conn.commit()


@pytest.fixture()
def scene(conn):
    return Scene(conn)


# --- reading a typed reply ---

@pytest.mark.parametrize("text", ["sí", "Si", "SÍ.", "dale", "Dale!", "confirmo", "sí, regístrala", "regístrala", "1", " 1 ", "de acuerdo", "adelante"])
def test_a_clear_yes_is_a_yes(text):
    assert read_reply(text) is Reply.YES


@pytest.mark.parametrize("text", ["corregir", "2", "quiero corregir"])
def test_a_wish_to_fix_is_a_fix(text):
    assert read_reply(text) is Reply.FIX


@pytest.mark.parametrize("text", ["descartar", "descártala", "3", "ya no", "cancelar"])
def test_a_wish_to_discard_is_a_discard(text):
    assert read_reply(text) is Reply.DISCARD


@pytest.mark.parametrize("text", [
    "ok", "no", "no, está mal", "sí pero el precio es 50 mil", "sí, y agrégale el hotel", "tal vez", "", "hola", "confirmo el precio de 48 mil",
    "4", "1 mil", "dale un descuento", "sí o no", "no sé"])
def test_anything_else_is_not_a_confirmation(text):
    """A yes hidden in a longer message, an ambiguous 'ok' or 'no', and numbers that are amounts never confirm."""
    assert read_reply(text) is Reply.OTHER


# --- creating a proposal ---

def test_a_proposal_holds_exactly_the_data_and_lives_24_hours(conn, scene):
    proposal, messages = scene.propose()
    assert proposal.action == "register_operation" and proposal.data == scene.data().to_dict()
    with conn.cursor() as cur:
        cur.execute("SELECT status, expires_at > now() + interval '23 hours', expires_at < now() + interval '25 hours' FROM proposals WHERE id = %s",
                    (proposal.id,))
        assert cur.fetchone() == ("pending", True, True)
    [message] = messages
    assert [(b.id, b.label) for b in message.buttons] == [(f"c:{proposal.id}:ok", "Confirmar"), (f"c:{proposal.id}:fix", "Corregir"),
                                                          (f"c:{proposal.id}:no", "Descartar")]
    assert "¿La registro así?" in message.body


def test_proposing_incomplete_data_is_refused(conn, scene):
    with pytest.raises(ValueError, match="complete"):
        scene.propose(primary_passenger="Julián")
    assert scene.count("proposals") == 0


def test_asking_for_the_same_thing_again_returns_the_same_proposal(scene):
    first, _ = scene.propose()
    again, _ = scene.propose()
    assert again.id == first.id and scene.count("proposals") == 1


def test_a_new_proposal_closes_the_older_pending_one_so_an_old_button_cannot_write_stale_data(scene):
    old, _ = scene.propose()
    new, _ = scene.propose(price=Decimal("50000"))
    assert new.id != old.id and scene.status(old.id) == "discarded" and scene.status(new.id) == "pending"
    result = scene.confirm(old.id)
    assert result.outcome is Outcome.DISCARDED and scene.count() == 0


def test_the_open_proposal_is_the_latest_pending_unexpired_one_of_that_person(conn, scene):
    assert confirm.open_proposal(conn, scene.tenant, scene.person) is None
    proposal, _ = scene.propose()
    assert confirm.open_proposal(conn, scene.tenant, scene.person).id == proposal.id
    other = make_salesperson(conn, scene.tenant)
    assert confirm.open_proposal(conn, scene.tenant, other) is None
    scene.age(proposal.id)
    assert confirm.open_proposal(conn, scene.tenant, scene.person) is None


# --- TRA-05: confirming once ---

def test_confirming_writes_the_operation_and_marks_the_proposal_executed(scene):
    proposal, _ = scene.propose()
    result = scene.confirm(proposal.id)
    assert result.outcome is Outcome.EXECUTED and result.result["folio_number"] == 1 and result.result["kind"] == "quote"
    assert scene.count() == 1 and scene.status(proposal.id) == "executed"
    with scene.conn.cursor() as cur:
        cur.execute("SELECT proposal_id FROM history WHERE tenant_id = %s AND entity = 'operation'", (scene.tenant,))
        assert cur.fetchall() == [(proposal.id,)]


def test_tapping_confirm_twice_writes_once_and_the_second_tap_gets_the_first_result(scene):
    proposal, _ = scene.propose()
    first, second = scene.confirm(proposal.id), scene.confirm(proposal.id)
    assert (first.outcome, second.outcome) == (Outcome.EXECUTED, Outcome.ALREADY_EXECUTED)
    assert second.result == first.result and scene.count() == 1 and scene.count("clients") == 1


def test_two_taps_at_the_same_instant_write_once(scene):
    proposal, _ = scene.propose()
    barrier, outcomes = threading.Barrier(2), []

    def tap():
        c = psycopg.connect(DSN)
        try:
            barrier.wait(timeout=5)
            outcomes.append(scene.confirm(proposal.id, conn=c).outcome)
        finally:
            c.close()

    threads = [threading.Thread(target=tap) for _ in range(2)]
    [t.start() for t in threads]
    [t.join(timeout=20) for t in threads]
    assert sorted(outcomes, key=str) == [Outcome.ALREADY_EXECUTED, Outcome.EXECUTED] and scene.count() == 1


def test_a_crash_while_writing_leaves_nothing_written_and_the_proposal_can_be_confirmed_again(scene):
    proposal, _ = scene.propose()

    def crash(conn, p):
        registration.registration_executor(scene.tenant, scene.person, today=TODAY)(conn, p)  # writes...
        raise RuntimeError("the process died")                                                  # ...and dies before the commit

    with pytest.raises(RuntimeError):
        confirm.confirm(scene.conn, scene.tenant, scene.person, proposal.id, crash)
    assert scene.count() == 0 and scene.count("clients") == 0 and scene.status(proposal.id) == "pending"
    assert scene.confirm(proposal.id).outcome is Outcome.EXECUTED and scene.count() == 1


# --- TRA-04: what is never executed ---

def test_an_expired_proposal_is_not_executed_and_is_closed(scene):
    proposal, _ = scene.propose()
    scene.age(proposal.id)
    assert scene.confirm(proposal.id).outcome is Outcome.EXPIRED
    assert scene.count() == 0 and scene.status(proposal.id) == "expired"
    assert scene.confirm(proposal.id).outcome is Outcome.EXPIRED  # and stays that way


def test_a_discarded_proposal_is_not_executed(scene):
    proposal, _ = scene.propose()
    assert confirm.discard(scene.conn, scene.tenant, scene.person, proposal.id).outcome is Outcome.DISCARDED
    assert scene.confirm(proposal.id).outcome is Outcome.DISCARDED and scene.count() == 0


def test_an_executed_proposal_cannot_be_discarded(scene):
    proposal, _ = scene.propose()
    scene.confirm(proposal.id)
    assert confirm.discard(scene.conn, scene.tenant, scene.person, proposal.id).outcome is Outcome.ALREADY_EXECUTED
    assert scene.status(proposal.id) == "executed" and scene.count() == 1


def test_discarding_an_expired_proposal_says_it_expired(scene):
    proposal, _ = scene.propose()
    scene.age(proposal.id)
    assert confirm.discard(scene.conn, scene.tenant, scene.person, proposal.id).outcome is Outcome.EXPIRED


def test_someone_elses_proposal_does_not_exist_for_you(conn, scene):
    proposal, _ = scene.propose()
    colleague = make_salesperson(conn, scene.tenant)
    stranger_tenant = make_tenant(conn)
    for tenant, person in ((scene.tenant, colleague), (stranger_tenant, scene.person)):
        assert confirm.confirm(conn, tenant, person, proposal.id, scene.executor()).outcome is Outcome.NOT_FOUND
        assert confirm.discard(conn, tenant, person, proposal.id).outcome is Outcome.NOT_FOUND
    assert scene.count() == 0 and scene.status(proposal.id) == "pending"
    assert confirm.confirm(conn, scene.tenant, scene.person, 999999, scene.executor()).outcome is Outcome.NOT_FOUND


def test_if_the_supplier_disappeared_meanwhile_it_is_a_conflict_nothing_is_written_and_the_proposal_is_closed(conn, scene):
    proposal, _ = scene.propose()
    with conn.cursor() as cur:
        cur.execute("UPDATE suppliers SET deleted_at = now() WHERE id = %s", (scene.supplier,))
    conn.commit()
    result = scene.confirm(proposal.id)
    assert result.outcome is Outcome.CONFLICT and "not an active supplier" in result.reason
    assert scene.count() == 0 and scene.count("clients") == 0 and scene.status(proposal.id) == "discarded"
    assert scene.confirm(proposal.id).outcome is Outcome.DISCARDED  # closed for good: prepare it again instead


def test_a_writer_can_refuse_with_its_own_conflict(scene):
    proposal, _ = scene.propose()

    def refuse(conn, p):
        raise ConflictError("the operation changed")

    result = confirm.confirm(scene.conn, scene.tenant, scene.person, proposal.id, refuse)
    assert (result.outcome, result.reason) == (Outcome.CONFLICT, "the operation changed") and scene.status(proposal.id) == "discarded"


# --- REG-07: the repeat is said once, and does not block ---

def test_a_repeat_is_shown_in_the_summary_once_and_confirming_still_registers(scene):
    first, _ = scene.propose()
    scene.confirm(first.id)
    second, messages = scene.propose(price=Decimal("51000"))
    assert "Ojo: ya hay una cotización de Julián Rivas a Japón con esa salida (referencia 1)." in messages[0].body
    assert scene.confirm(second.id).outcome is Outcome.EXECUTED and scene.count() == 2


def test_no_repeat_notice_when_nothing_repeats(scene):
    _, messages = scene.propose()
    assert "Ojo" not in messages[0].body


# --- a sale goes through the same piece ---

def test_a_sale_is_confirmed_like_a_quote_and_keeps_its_own_fields(scene):
    proposal, messages = scene.propose(kind=Kind.SALE, currency="USD", commission=Decimal("4800"), commission_currency="USD", payment_due_date=date(2026, 11, 30))
    assert messages[0].body.startswith("Esto entendí de la venta:")
    assert scene.confirm(proposal.id).result["kind"] == "sale"
    with scene.conn.cursor() as cur:
        cur.execute("SELECT type, sale_price, quoted_price, currency, commission FROM operations WHERE tenant_id = %s", (scene.tenant,))
        assert cur.fetchall() == [("sale", Decimal("48000.00"), None, "USD", Decimal("4800.00"))]


def test_a_writer_that_wrote_and_then_finds_a_conflict_leaves_nothing_behind(scene):
    """The dangerous case: the conflict is found AFTER part of the write. Closing the proposal must not commit that part."""
    proposal, _ = scene.propose()

    def write_then_conflict(conn, p):
        registration.registration_executor(scene.tenant, scene.person, today=TODAY)(conn, p)  # the operation IS inserted...
        raise ConflictError("changed at the last moment")                                       # ...and then we refuse

    result = confirm.confirm(scene.conn, scene.tenant, scene.person, proposal.id, write_then_conflict)
    assert result.outcome is Outcome.CONFLICT
    assert scene.count() == 0 and scene.count("clients") == 0 and scene.count("passengers") == 0 and scene.count("history") == 0
    assert scene.status(proposal.id) == "discarded"


def test_if_two_are_somehow_pending_the_open_one_is_the_latest(conn, scene):
    """One pending per person is kept by `create_proposal`, but the reader must not depend on it."""
    with conn.cursor() as cur:
        for n in (1, 2):
            cur.execute("INSERT INTO proposals (tenant_id, vendedor_id, action, data, fingerprint, expires_at) "
                        "VALUES (%s, %s, 'register_operation', '{}', %s, now() + interval '1 hour') RETURNING id",
                        (scene.tenant, scene.person, f"manual-{n}"))
            last = cur.fetchone()[0]
    conn.commit()
    assert confirm.open_proposal(conn, scene.tenant, scene.person).id == last


# --- the draft a proposal came from ---

def _draft(scene):
    from staff_bot_v2 import drafts
    return drafts.create_draft(scene.conn, scene.tenant, scene.person, scene.data()).id


def test_the_same_data_from_two_drafts_is_two_proposals_and_from_one_draft_it_is_one(scene):
    first, second = _draft(scene), _draft(scene)
    data = scene.data().to_dict()
    a = confirm.create_proposal(scene.conn, scene.tenant, scene.person, registration.ACTION, data, draft_id=first)
    again = confirm.create_proposal(scene.conn, scene.tenant, scene.person, registration.ACTION, data, draft_id=first)
    other = confirm.create_proposal(scene.conn, scene.tenant, scene.person, registration.ACTION, data, draft_id=second)
    assert again.id == a.id and again.draft_id == first        # asking again for the same draft's proposal returns it
    assert other.id != a.id and other.draft_id == second       # another draft is not handed the first one's link
    assert scene.status(a.id) == "discarded"                    # one open proposal per person


def test_confirming_closes_the_draft_it_came_from_in_the_same_transaction_and_a_conflict_leaves_it_open(scene):
    from staff_bot_v2 import drafts
    draft_id = _draft(scene)
    proposal, _ = registration.propose_registration(scene.conn, scene.tenant, scene.person, scene.data(), today=TODAY, draft_id=draft_id)
    with scene.conn.cursor() as cur:
        cur.execute("UPDATE suppliers SET deleted_at = now() WHERE id = %s", (scene.supplier,))
    scene.conn.commit()
    assert scene.confirm(proposal.id).outcome == Outcome.CONFLICT
    assert drafts.load_draft(scene.conn, scene.tenant, scene.person, draft_id) is not None  # still open: nothing was written
    with scene.conn.cursor() as cur:
        cur.execute("UPDATE suppliers SET deleted_at = NULL WHERE id = %s", (scene.supplier,))
    scene.conn.commit()
    proposal, _ = registration.propose_registration(scene.conn, scene.tenant, scene.person, scene.data(), today=TODAY, draft_id=draft_id)
    done = scene.confirm(proposal.id)
    assert done.outcome == Outcome.EXECUTED and done.result["client"] == "Julián Rivas" and done.result["destination"] == "Japón"
    assert drafts.load_draft(scene.conn, scene.tenant, scene.person, draft_id) is None
    with scene.conn.cursor() as cur:
        cur.execute("SELECT status, resulting_operation_id FROM drafts WHERE id = %s", (draft_id,))
        assert cur.fetchone() == ("confirmed", done.result["operation_id"])
