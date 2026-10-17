# -*- coding: utf-8 -*-
"""The orphan payment proofs (`maintenance.py`): the only code that deletes files on its own, so the tests are about what it must NOT delete as much as what it must."""
import json

import pytest
from psycopg.types.json import Jsonb

from staff_bot_v2 import maintenance, service
from staff_bot_v2.contracts import DocumentType
from staff_bot_v2.nodes.save_document import save_document
from staff_bot_v2.storage import LocalDiskStorage
from staff_bot_v2.tests._factories import make_salesperson, make_tenant
from staff_bot_v2.tests.test_convert_quote import quote
from staff_bot_v2.tests.test_register_flow import conn  # noqa: F401
from staff_bot_v2.tests.test_turn import PDF

_counter = iter(range(1, 10_000))


@pytest.fixture()
def world(conn, tmp_path):
    tenant = make_tenant(conn)
    person = make_salesperson(conn, tenant)
    return tenant, person, LocalDiskStorage(tmp_path / "bucket")


def proof(conn, storage, tenant, person, *, age_hours=48, doc_type=DocumentType.PAYMENT_PROOF, operation_id=None):
    """A document as a payment proof is kept: pending, owned by nobody, `age_hours` old."""
    content = PDF + b"\n%" + str(next(_counter)).encode()
    saved = save_document(conn, storage, tenant, operation_id=operation_id, doc_type=doc_type, file_name="comprobante.pdf", uploaded_by=person, content=content, mime="application/pdf")
    with conn.cursor() as cur:
        cur.execute("UPDATE documents SET created_at = now() - make_interval(hours => %s) WHERE id = %s", (age_hours, saved.id))
        cur.execute("SELECT storage_key FROM documents WHERE id = %s", (saved.id,))
        key = cur.fetchone()[0]
    conn.commit()
    return saved.id, key


def proposal(conn, tenant, person, document_id, *, status="pending", expires="now() + interval '10 hours'"):
    with conn.cursor() as cur:
        cur.execute(f"INSERT INTO proposals (tenant_id, vendedor_id, action, data, status, expires_at) VALUES (%s, %s, 'log_payment', %s, %s, {expires}) RETURNING id",
                    (tenant, person, Jsonb({"document_id": document_id}), status))
        (proposal_id,) = cur.fetchone()
    conn.commit()
    return proposal_id


def question(conn, tenant, person, document_id, *, status="open", expires="now() + interval '5 days'"):
    data = {"kind": "payment_data", "subject": {"flow": "payments", "proof": {"document_id": document_id, "name": "comprobante.pdf"}}}
    with conn.cursor() as cur:
        cur.execute(f"INSERT INTO pending_questions (tenant_id, vendedor_id, data, options, status, expires_at) VALUES (%s, %s, %s, %s, %s, {expires})",
                    (tenant, person, Jsonb(data), Jsonb([]), status))
    conn.commit()


def alive(conn, document_id):
    with conn.cursor() as cur:
        cur.execute("SELECT 1 FROM documents WHERE id = %s", (document_id,))
        return cur.fetchone() is not None


def mine(found, *ids):
    return sorted(i for i, _ in found if i in ids)


# ---- what it deletes ----

def test_an_old_unreferenced_pending_proof_is_deleted_with_its_object(conn, world):
    tenant, person, storage = world
    document_id, key = proof(conn, storage, tenant, person)
    assert storage.exists(tenant, key)
    assert maintenance.prune_orphan_proofs(conn, storage, delete=True) >= 1
    assert not alive(conn, document_id) and not storage.exists(tenant, key)


def test_a_dry_run_only_counts_and_deletes_nothing(conn, world):
    tenant, person, storage = world
    document_id, key = proof(conn, storage, tenant, person)
    assert maintenance.prune_orphan_proofs(conn, storage, delete=False) >= 1
    assert alive(conn, document_id) and storage.exists(tenant, key)


@pytest.mark.parametrize("value,enabled", [("delete", True), (" DELETE ", True), ("", False), ("dry", False), ("true", False), ("1", False), (None, False)])
def test_only_the_exact_word_delete_turns_the_deleting_on(value, enabled):
    assert maintenance.proof_cleanup_enabled({} if value is None else {"PROOF_CLEANUP": value}) is enabled


def test_proofs_whose_proposal_expired_was_discarded_or_replaced_are_deleted(conn, world):
    tenant, person, storage = world
    expired, _ = proof(conn, storage, tenant, person)
    proposal(conn, tenant, person, expired, expires="now() - interval '1 hour'")            # pending in status but past its 24 hours
    discarded, _ = proof(conn, storage, tenant, person)
    proposal(conn, tenant, person, discarded, status="discarded")
    resolved, _ = proof(conn, storage, tenant, person)
    question(conn, tenant, person, resolved, status="resolved")
    found = maintenance.orphan_proofs(conn)
    assert mine(found, expired, discarded, resolved) == sorted([expired, discarded, resolved])


# ---- what it must NOT delete ----

def test_a_recent_proof_is_left_alone(conn, world):
    tenant, person, storage = world
    document_id, _ = proof(conn, storage, tenant, person, age_hours=2)
    assert mine(maintenance.orphan_proofs(conn), document_id) == []
    maintenance.prune_orphan_proofs(conn, storage, delete=True)
    assert alive(conn, document_id)


def test_the_proof_of_a_pending_unexpired_proposal_is_left_alone(conn, world):
    tenant, person, storage = world
    document_id, key = proof(conn, storage, tenant, person)
    proposal(conn, tenant, person, document_id)
    assert mine(maintenance.orphan_proofs(conn), document_id) == []
    maintenance.prune_orphan_proofs(conn, storage, delete=True)
    assert alive(conn, document_id) and storage.exists(tenant, key)


@pytest.mark.parametrize("status", ["open", "waiting"])
def test_the_proof_of_an_open_or_waiting_question_is_left_alone(conn, world, status):
    tenant, person, storage = world
    document_id, _ = proof(conn, storage, tenant, person)
    question(conn, tenant, person, document_id, status=status)
    assert mine(maintenance.orphan_proofs(conn), document_id) == []


def test_a_proof_already_linked_to_a_payment_or_a_sale_is_never_touched(conn, world):
    tenant, person, storage = world
    sale = quote(conn, tenant, person, "Norma Beltrán Ríos", "Los Cabos", kind="sale")
    attached, _ = proof(conn, storage, tenant, person, operation_id=sale)                    # saved attached to the sale
    assert mine(maintenance.orphan_proofs(conn), attached) == []
    maintenance.prune_orphan_proofs(conn, storage, delete=True)
    assert alive(conn, attached)


def test_a_pending_file_of_another_kind_waiting_for_its_owner_is_never_touched(conn, world):
    tenant, person, storage = world
    itinerary, _ = proof(conn, storage, tenant, person, doc_type=DocumentType.ITINERARY)     # the documents flow's "whose is this?"
    assert mine(maintenance.orphan_proofs(conn), itinerary) == []
    maintenance.prune_orphan_proofs(conn, storage, delete=True)
    assert alive(conn, itinerary)


def test_what_one_franchise_references_does_not_protect_or_expose_another_franchises_file(conn, world, tmp_path):
    tenant, person, storage = world
    other = make_tenant(conn)
    other_person = make_salesperson(conn, other)
    other_storage = LocalDiskStorage(tmp_path / "other")
    mine_doc, _ = proof(conn, storage, tenant, person)
    theirs, theirs_key = proof(conn, other_storage, other, other_person)
    question(conn, tenant, person, theirs)                                                    # MY franchise's question mentions THEIR id: it protects nothing of theirs
    found = dict(maintenance.orphan_proofs(conn))
    assert found[mine_doc] == tenant and found[theirs] == other
    # the tenant id travels with the delete: each file is removed from its own franchise's bucket path
    assert maintenance.remove_orphan_proof(conn, other_storage, theirs, other) and not other_storage.exists(other, theirs_key)


# ---- the check at the moment of deleting ----

def test_a_proof_that_became_referenced_after_the_look_is_not_deleted(conn, world):
    tenant, person, storage = world
    document_id, key = proof(conn, storage, tenant, person)
    seen = maintenance.orphan_proofs(conn)
    assert mine(seen, document_id) == [document_id]
    proposal(conn, tenant, person, document_id)                                              # the person brought it back between the look and the delete
    assert maintenance.remove_orphan_proof(conn, storage, document_id, tenant) is False
    assert alive(conn, document_id) and storage.exists(tenant, key)


def test_a_proof_confirmed_after_the_look_is_not_deleted(conn, world):
    tenant, person, storage = world
    sale = quote(conn, tenant, person, "Norma Beltrán Ríos", "Los Cabos", kind="sale")
    document_id, key = proof(conn, storage, tenant, person)
    with conn.cursor() as cur:
        cur.execute("UPDATE documents SET operation_id = %s, status = 'attached' WHERE id = %s", (sale, document_id))
    conn.commit()
    assert maintenance.remove_orphan_proof(conn, storage, document_id, tenant) is False and alive(conn, document_id) and storage.exists(tenant, key)


def test_if_the_object_cannot_be_deleted_the_row_stays_for_the_next_run_and_the_others_go_on(conn, world, monkeypatch):
    tenant, person, storage = world
    stuck, stuck_key = proof(conn, storage, tenant, person)
    fine, fine_key = proof(conn, storage, tenant, person)
    real = storage.delete

    def flaky(tenant_id, key):
        if key == stuck_key:
            raise RuntimeError("bucket unavailable")
        real(tenant_id, key)

    monkeypatch.setattr(storage, "delete", flaky)
    maintenance.prune_orphan_proofs(conn, storage, delete=True)
    assert alive(conn, stuck) and storage.exists(tenant, stuck_key)                          # nothing committed for it: tomorrow it is tried again
    assert not alive(conn, fine) and not storage.exists(tenant, fine_key)


def test_a_row_whose_object_is_already_gone_is_still_deleted(conn, world):
    tenant, person, storage = world
    document_id, key = proof(conn, storage, tenant, person)
    storage.delete(tenant, key)
    assert maintenance.remove_orphan_proof(conn, storage, document_id, tenant) is True and not alive(conn, document_id)


def test_running_it_twice_deletes_once(conn, world):
    tenant, person, storage = world
    document_id, _ = proof(conn, storage, tenant, person)
    assert maintenance.remove_orphan_proof(conn, storage, document_id, tenant) is True
    assert maintenance.remove_orphan_proof(conn, storage, document_id, tenant) is False


# ---- the wiring ----

def test_the_daily_job_prunes_the_checkpoints_and_counts_or_deletes_the_proofs_and_a_failure_of_the_second_does_not_stop_the_first(conn, world, monkeypatch):
    tenant, person, storage = world
    document_id, _ = proof(conn, storage, tenant, person)
    calls = []
    job = service.make_maintenance(storage, delete_proofs=False, prune=lambda c: calls.append("checkpoints") or 7)
    assert job(conn) == 7 and calls == ["checkpoints"] and alive(conn, document_id)             # a dry run deletes nothing
    assert service.make_maintenance(storage, delete_proofs=True, prune=lambda c: 3)(conn) == 3 and not alive(conn, document_id)
    monkeypatch.setattr(maintenance, "prune_orphan_proofs", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom")))
    assert service.make_maintenance(storage, delete_proofs=True, prune=lambda c: 5)(conn) == 5   # the checkpoint result survives a failure of the proofs


def test_only_one_worker_runs_the_daily_job_at_a_time(conn, world):
    """Document 25: with several workers each one calls the job once a day; a second one that finds it running skips it, and the lock is released when the first ends (also when it fails)."""
    import os
    import psycopg
    tenant, person, storage = world
    calls = []
    job = service.make_maintenance(storage, delete_proofs=False, prune=lambda c: calls.append("ran") or 2)
    other = psycopg.connect(os.environ["STAFF_BOT_DEV_DATABASE_URL"], autocommit=True)
    try:
        other.execute("SELECT pg_advisory_lock(%s)", (service.PRUNE_LOCK,))     # another worker is in it
        assert job(conn) == 0 and calls == []
        other.execute("SELECT pg_advisory_unlock(%s)", (service.PRUNE_LOCK,))
        assert job(conn) == 2 and calls == ["ran"]
        assert other.execute("SELECT pg_try_advisory_lock(%s)", (service.PRUNE_LOCK,)).fetchone()[0] is True   # released after a normal run
        other.execute("SELECT pg_advisory_unlock(%s)", (service.PRUNE_LOCK,))

        def boom(c):
            raise RuntimeError("the prune failed")

        with pytest.raises(RuntimeError):
            service.make_maintenance(storage, delete_proofs=False, prune=boom)(conn)
        assert other.execute("SELECT pg_try_advisory_lock(%s)", (service.PRUNE_LOCK,)).fetchone()[0] is True   # and after a failed one
    finally:
        other.close()


# ---- the expired drafts ----

def a_draft(conn, tenant, person, *, expires="now() - interval '1 hour'", status="open", material="chat de otra persona"):
    with conn.cursor() as cur:
        cur.execute(f"INSERT INTO drafts (tenant_id, vendedor_id, goal, payload, material, status, expires_at) VALUES (%s, %s, 'quote', '{{}}', %s, %s, {expires}) RETURNING id",
                    (tenant, person, Jsonb({"text": material}), status))
        (draft_id,) = cur.fetchone()
    conn.commit()
    return draft_id


def draft_row(conn, draft_id):
    with conn.cursor() as cur:
        cur.execute("SELECT status, material FROM drafts WHERE id = %s", (draft_id,))
        return cur.fetchone()


def test_an_open_draft_whose_life_ran_out_is_expired_and_its_text_emptied(conn, world):
    tenant, person, _ = world
    draft = a_draft(conn, tenant, person)
    assert maintenance.expire_drafts(conn) >= 1
    assert draft_row(conn, draft) == ("expired", {})


def test_a_live_draft_a_closed_one_and_one_with_no_expiry_are_left_alone(conn, world):
    tenant, person, _ = world
    live = a_draft(conn, tenant, person, expires="now() + interval '2 days'")
    discarded = a_draft(conn, tenant, person, status="discarded", material="ya cerrado antes")
    forever = a_draft(conn, tenant, person, expires="NULL")
    maintenance.expire_drafts(conn)
    assert draft_row(conn, live) == ("open", {"text": "chat de otra persona"})
    assert draft_row(conn, discarded) == ("discarded", {"text": "ya cerrado antes"})               # the ones closed before this existed are not rewritten here
    assert draft_row(conn, forever) == ("open", {"text": "chat de otra persona"})


def test_it_expires_the_drafts_of_every_franchise_and_running_it_twice_changes_nothing_more(conn, world):
    tenant, person, _ = world
    other = make_tenant(conn)
    other_person = make_salesperson(conn, other)
    mine_, theirs = a_draft(conn, tenant, person), a_draft(conn, other, other_person)
    maintenance.expire_drafts(conn)
    assert draft_row(conn, mine_)[0] == "expired" and draft_row(conn, theirs)[0] == "expired"
    assert maintenance.expire_drafts(conn) == 0


def test_the_daily_job_also_expires_drafts_and_a_failure_of_that_does_not_stop_the_rest(conn, world, monkeypatch):
    tenant, person, storage = world
    draft = a_draft(conn, tenant, person)
    assert service.make_maintenance(storage, delete_proofs=False, prune=lambda c: 1)(conn) == 1 and draft_row(conn, draft)[0] == "expired"
    monkeypatch.setattr(maintenance, "expire_drafts", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom")))
    assert service.make_maintenance(storage, delete_proofs=False, prune=lambda c: 4)(conn) == 4


def test_the_grace_period_and_the_batch_are_what_the_module_says():
    assert maintenance.GRACE_HOURS == 24 and json.dumps(maintenance.BATCH)


def test_a_pending_file_that_somehow_has_an_owner_or_a_payment_is_never_deleted(conn, world):
    """Defence in depth: a pending document with an owner or a payment is an inconsistent row, and the cleanup does not decide what to do with it."""
    tenant, person, storage = world
    sale = quote(conn, tenant, person, "Norma Beltrán Ríos", "Los Cabos", kind="sale")
    with_sale, _ = proof(conn, storage, tenant, person)
    with_payment, _ = proof(conn, storage, tenant, person)
    with conn.cursor() as cur:
        cur.execute("INSERT INTO payments (tenant_id, operation_id, amount, date) VALUES (%s, %s, 10, '2026-09-20') RETURNING id", (tenant, sale))
        (payment_id,) = cur.fetchone()
        cur.execute("UPDATE documents SET operation_id = %s WHERE id = %s", (sale, with_sale))
        cur.execute("UPDATE documents SET payment_id = %s WHERE id = %s", (payment_id, with_payment))
    conn.commit()
    assert mine(maintenance.orphan_proofs(conn), with_sale, with_payment) == []
    maintenance.prune_orphan_proofs(conn, storage, delete=True)
    assert alive(conn, with_sale) and alive(conn, with_payment)


def test_another_franchises_proposal_or_question_does_not_protect_my_file(conn, world):
    tenant, person, storage = world
    other = make_tenant(conn)
    other_person = make_salesperson(conn, other)
    document_id, _ = proof(conn, storage, tenant, person)
    proposal(conn, other, other_person, document_id)
    question(conn, other, other_person, document_id)
    assert mine(maintenance.orphan_proofs(conn), document_id) == [document_id]
