# -*- coding: utf-8 -*-
"""Tests for nodes/check_duplicate.py and nodes/save_document.py (rules DOC-04,
DOC-06, DOC-07, DOC-08) against a real Postgres and a real (disk) store. A
`SpyStorage` wraps the store to count what was put and deleted, because "no
file left behind" is exactly what these tests must prove."""
import os

import pytest

from staff_bot_v2 import storage as storage_module
from staff_bot_v2.contracts import DocumentType
from staff_bot_v2.documents import compute_fingerprint
from staff_bot_v2.nodes import save_document as sd
from staff_bot_v2.nodes.check_duplicate import check_duplicate
from staff_bot_v2.nodes.save_document import (
    MAX_TEXT_CHARS, SavedDocument, attach_pending_document, normalize_link, save_document,
)
from staff_bot_v2.storage import LocalDiskStorage
from staff_bot_v2.tests._factories import make_operation, make_salesperson, make_tenant

DSN = os.environ.get("STAFF_BOT_DEV_DATABASE_URL")
PDF = b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n1 0 obj\n<< /Type /Catalog >>\nendobj\n%%EOF\n"
OTHER_PDF = PDF + b"more"
IT, VO, ID = DocumentType.ITINERARY, DocumentType.VOUCHER, DocumentType.ID_DOCUMENT


class SpyStorage:
    def __init__(self, inner):
        self.inner, self.puts, self.deletes = inner, [], []

    def put(self, tenant_id, key, data, *, content_type):
        self.puts.append(key)
        self.inner.put(tenant_id, key, data, content_type=content_type)

    def get(self, tenant_id, key):
        return self.inner.get(tenant_id, key)

    def exists(self, tenant_id, key):
        return self.inner.exists(tenant_id, key)

    def delete(self, tenant_id, key):
        self.deletes.append(key)
        self.inner.delete(tenant_id, key)

    def alive(self, tenant_id):
        return [k for k in self.puts if k not in self.deletes and self.inner.exists(tenant_id, k)]


@pytest.fixture(scope="module")
def conn():
    if not DSN:
        pytest.skip("STAFF_BOT_DEV_DATABASE_URL not configured")
    from staff_bot_v2.dev import prepare_test_database
    return prepare_test_database(DSN)


@pytest.fixture()
def scene(conn, tmp_path):
    tenant = make_tenant(conn)
    person = make_salesperson(conn, tenant)
    op = make_operation(conn, tenant, "Julián Rivas", "Japón", salesperson_id=person)
    return conn, SpyStorage(LocalDiskStorage(tmp_path)), tenant, person, op


def _save(scene, content=PDF, *, op="op", doc_type=IT, name="itin.pdf", mime="application/pdf", **kw):
    conn, store, tenant, person, operation = scene
    return save_document(conn, store, tenant, operation_id=operation if op == "op" else op, doc_type=doc_type,
                         file_name=name, uploaded_by=person, content=content, mime=mime, **kw)


def _rows(conn, tenant, where="TRUE"):
    with conn.cursor() as cur:
        cur.execute(f"SELECT count(*) FROM documents WHERE tenant_id=%s AND {where}", (tenant,))
        return cur.fetchone()[0]


# --- saving a file ---

def test_a_pdf_is_stored_and_recorded_with_its_fingerprint_size_and_history(scene):
    conn, store, tenant, person, op = scene
    saved = _save(scene, text="Itinerario Japón")
    assert saved == SavedDocument(saved.id, False, "attached")
    with conn.cursor() as cur:
        cur.execute("SELECT operation_id, status, type, storage_key, url, mime, size_bytes, fingerprint, text, "
                    "uploaded_by FROM documents WHERE id=%s", (saved.id,))
        row = cur.fetchone()
        assert row[:3] == (op, "attached", "itinerary") and row[4] is None
        assert (row[5], row[6], row[7], row[8], row[9]) == (
            "application/pdf", len(PDF), compute_fingerprint(PDF), "Itinerario Japón", person)
        assert store.get(tenant, row[3]) == PDF  # the exact bytes are in the store
        cur.execute("SELECT action, vendedor_id FROM history WHERE entity='document' AND entity_id=%s", (saved.id,))
        assert cur.fetchall() == [("saved", person)]


def test_the_same_file_twice_in_one_operation_says_already_had_it_and_stores_nothing_new(scene):
    conn, store, tenant, person, op = scene
    first = _save(scene)
    second = _save(scene, name="renamed-copy.pdf")  # same bytes, different name: still the same file
    assert (second.id, second.already_had_it) == (first.id, True)
    assert _rows(conn, tenant, f"operation_id={op}") == 1
    assert len(store.puts) == 1 and len(store.alive(tenant)) == 1


def test_the_same_file_in_two_different_operations_is_kept_in_both(scene):
    conn, store, tenant, person, op = scene
    other_op = make_operation(conn, tenant, "Marisol Ruiz", "Cancún", salesperson_id=person)
    a, b = _save(scene), _save(scene, op=other_op)
    assert a.id != b.id and not b.already_had_it


def test_a_file_with_no_owner_waits_as_pending_and_the_same_file_is_not_piled_up(scene):
    conn, store, tenant, person, op = scene
    first = _save(scene, op=None)
    assert first.status == "pending"
    with conn.cursor() as cur:
        cur.execute("SELECT operation_id FROM documents WHERE id=%s", (first.id,))
        assert cur.fetchone()[0] is None
    again = _save(scene, op=None)
    assert (again.id, again.already_had_it, again.status) == (first.id, True, "pending")
    assert len(store.alive(tenant)) == 1


def test_losing_a_race_against_an_identical_message_deletes_the_uploaded_object(scene, monkeypatch):
    # Both saves pass the "already have it?" check, as two simultaneous messages would;
    # the unique index makes the second one lose, and it must clean up after itself.
    conn, store, tenant, person, op = scene
    first = _save(scene)
    monkeypatch.setattr(sd, "check_duplicate", lambda *a, **k: None)
    real = check_duplicate
    calls = {"n": 0}

    def once_blind(*a, **k):
        calls["n"] += 1
        return None if calls["n"] == 1 else real(*a, **k)
    monkeypatch.setattr(sd, "check_duplicate", once_blind)
    second = _save(scene)
    assert (second.id, second.already_had_it) == (first.id, True)
    assert len(store.puts) == 2 and len(store.deletes) == 1  # uploaded, then removed
    assert len(store.alive(tenant)) == 1 and _rows(conn, tenant, f"operation_id={op}") == 1


def test_a_database_failure_after_the_upload_removes_the_object(scene):
    conn, store, tenant, person, op = scene
    with pytest.raises(Exception):
        _save(scene, name=None)  # file_name is NOT NULL: the insert fails after the file was put
    assert len(store.puts) == 1 and store.alive(tenant) == []


def test_a_failing_upload_leaves_no_row(scene):
    conn, store, tenant, person, op = scene

    class Broken(SpyStorage):
        def put(self, *a, **k):
            raise storage_module.StorageError("bucket down")
    broken = Broken(store.inner)
    with pytest.raises(storage_module.StorageError):
        save_document(conn, broken, tenant, operation_id=op, doc_type=IT, file_name="a.pdf",
                      uploaded_by=person, content=PDF, mime="application/pdf")
    assert _rows(conn, tenant) == 0


# --- what must be refused ---

def test_the_file_is_validated_again_here(scene):
    conn, store, tenant, person, op = scene
    with pytest.raises(ValueError, match="signature_mismatch"):
        _save(scene, content=b"MZ\x90\x00" + b"\x00" * 50)  # an executable that says it is a PDF
    assert store.puts == [] and _rows(conn, tenant) == 0


def test_the_text_of_an_id_document_is_refused_but_the_document_itself_is_saved(scene):
    conn, store, tenant, person, op = scene
    with pytest.raises(ValueError, match="never stored"):
        _save(scene, doc_type=ID, text="CURP ...")
    assert store.puts == []
    saved = _save(scene, doc_type=ID)
    with conn.cursor() as cur:
        cur.execute("SELECT sensitive, text FROM documents WHERE id=%s", (saved.id,))
        assert cur.fetchone() == (True, None)


def test_exactly_one_of_file_or_link(scene):
    with pytest.raises(ValueError, match="exactly one"):
        _save(scene, content=None)
    with pytest.raises(ValueError, match="exactly one"):
        _save(scene, web_link="https://example.test/x")


def test_another_tenants_operation_is_refused_and_nothing_is_stored(scene, conn):
    _, store, tenant, person, op = scene
    stranger = make_tenant(conn)
    with pytest.raises(ValueError, match="does not belong"):
        save_document(conn, store, stranger, operation_id=op, doc_type=IT, file_name="a.pdf",
                      uploaded_by=None, content=PDF, mime="application/pdf")
    assert store.puts == []


def test_long_text_is_cut_to_the_cap(scene):
    conn, *_ = scene
    saved = _save(scene, text="x" * (MAX_TEXT_CHARS + 500))
    with conn.cursor() as cur:
        cur.execute("SELECT length(text) FROM documents WHERE id=%s", (saved.id,))
        assert cur.fetchone()[0] == MAX_TEXT_CHARS


# --- web links (rule DOC-07) ---

def test_a_link_is_saved_as_a_link_with_its_page_text_and_no_file(scene):
    conn, store, tenant, person, op = scene
    saved = _save(scene, content=None, mime=None, web_link="https://mayorista.example/itinerario/123",
                  text="Día 1: llegada a Tokio")
    with conn.cursor() as cur:
        cur.execute("SELECT url, storage_key, mime, size_bytes, text FROM documents WHERE id=%s", (saved.id,))
        assert cur.fetchone() == ("https://mayorista.example/itinerario/123", None, None, None, "Día 1: llegada a Tokio")
    assert store.puts == []


def test_the_same_link_written_differently_is_the_same_link(scene):
    first = _save(scene, content=None, mime=None, web_link="https://Mayorista.example/x?a=1")
    again = _save(scene, content=None, mime=None, web_link="  https://mayorista.EXAMPLE/x?a=1#top ")
    assert (again.id, again.already_had_it) == (first.id, True)


@pytest.mark.parametrize("bad", ["javascript:alert(1)", "ftp://x.test/a", "file:///etc/passwd", "//x.test", "x.test", ""])
def test_only_http_and_https_links_are_accepted(scene, bad):
    with pytest.raises(ValueError):
        _save(scene, content=None, mime=None, web_link=bad or " ")


def test_normalize_link():
    assert normalize_link(" HTTP://Example.COM/Path?Q=1#frag ") == "http://example.com/Path?Q=1"


# --- check_duplicate on its own ---

def test_check_duplicate_is_scoped_to_the_operation_and_the_tenant(scene, conn):
    _, store, tenant, person, op = scene
    saved = _save(scene)
    fp = compute_fingerprint(PDF)
    assert check_duplicate(conn, tenant, op, fp) == saved.id
    assert check_duplicate(conn, tenant, op, compute_fingerprint(OTHER_PDF)) is None
    assert check_duplicate(conn, make_tenant(conn), op, fp) is None
    other_op = make_operation(conn, tenant, "Marisol Ruiz", "Cancún")
    assert check_duplicate(conn, tenant, other_op, fp) is None


# --- attaching a waiting file (rule DOC-04) ---

def test_a_waiting_file_gets_its_owner_and_the_change_is_recorded(scene):
    conn, store, tenant, person, op = scene
    waiting = _save(scene, op=None)
    result = attach_pending_document(conn, store, tenant, waiting.id, op, attached_by=person)
    assert (result.id, result.already_had_it, result.status) == (waiting.id, False, "attached")
    with conn.cursor() as cur:
        cur.execute("SELECT operation_id, status FROM documents WHERE id=%s", (waiting.id,))
        assert cur.fetchone() == (op, "attached")
        cur.execute("SELECT action, field, after FROM history WHERE entity='document' AND entity_id=%s "
                    "ORDER BY id DESC LIMIT 1", (waiting.id,))
        assert cur.fetchone() == ("attached", "operation_id", str(op))


def test_attaching_a_file_the_operation_already_has_discards_the_waiting_copy(scene):
    conn, store, tenant, person, op = scene
    have = _save(scene)
    waiting = _save(scene, op=None)
    result = attach_pending_document(conn, store, tenant, waiting.id, op, attached_by=person)
    assert (result.id, result.already_had_it) == (have.id, True)
    assert _rows(conn, tenant, f"id={waiting.id}") == 0        # the waiting row is gone
    assert len(store.alive(tenant)) == 1                       # and so is its object; the original stays


def test_only_a_pending_document_of_this_tenant_can_be_attached(scene, conn):
    _, store, tenant, person, op = scene
    attached = _save(scene)
    with pytest.raises(ValueError, match="not a pending"):
        attach_pending_document(conn, store, tenant, attached.id, op, attached_by=person)
    waiting = _save(scene, content=OTHER_PDF, op=None)
    # another franchise, with an operation of its own, can't grab this franchise's waiting file
    stranger = make_tenant(conn)
    stranger_op = make_operation(conn, stranger, "X Y", "Z")
    with pytest.raises(ValueError, match="not a pending"):
        attach_pending_document(conn, store, stranger, waiting.id, stranger_op, attached_by=None)
    # and this franchise can't attach its file to someone else's operation
    with pytest.raises(ValueError, match="does not belong"):
        attach_pending_document(conn, store, tenant, waiting.id, stranger_op, attached_by=person)


# --- set_pending_document_type ---

def test_a_pending_documents_type_can_be_set_and_leaves_a_record(scene):
    conn, storage, tenant, person, op = scene
    saved = save_document(conn, storage, tenant, operation_id=None, doc_type=DocumentType.OTHER, file_name="scan.pdf",
                          uploaded_by=person, content=PDF, mime="application/pdf")
    sd.set_pending_document_type(conn, tenant, saved.id, DocumentType.VOUCHER, changed_by=person)
    with conn.cursor() as cur:
        cur.execute("SELECT type FROM documents WHERE id = %s", (saved.id,))
        assert cur.fetchone()[0] == "voucher"
        cur.execute("SELECT before, after FROM history WHERE entity = 'document' AND entity_id = %s AND field = 'type'",
                    (saved.id,))
        assert cur.fetchone() == ("other", "voucher")


def test_only_a_pending_document_of_the_own_franchise_can_change_type(scene):
    conn, storage, tenant, person, op = scene
    attached = save_document(conn, storage, tenant, operation_id=op, doc_type=IT, file_name="a.pdf",
                             uploaded_by=person, content=PDF, mime="application/pdf")
    with pytest.raises(ValueError, match="not a pending document"):
        sd.set_pending_document_type(conn, tenant, attached.id, DocumentType.VOUCHER, changed_by=person)
    pending = save_document(conn, storage, tenant, operation_id=None, doc_type=IT, file_name="b.pdf",
                            uploaded_by=person, content=OTHER_PDF, mime="application/pdf")
    with pytest.raises(ValueError, match="not a pending document"):
        sd.set_pending_document_type(conn, make_tenant(conn), pending.id, DocumentType.VOUCHER, changed_by=person)
