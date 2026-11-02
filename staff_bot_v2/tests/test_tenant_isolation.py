# -*- coding: utf-8 -*-
"""Isolation between franchises (2026-10-08): one bot, one database, many franchises, so a franchise must never read or change another's rows.

Three kinds of check, from the practice in `docs/staff-bot/42-tenant-isolation.md`:

1. STATIC: every SQL statement of the code that touches a table with a `tenant_id` names it, except those listed in `EXCEPTIONS` with the reason. A new statement without the
   filter fails here, before it reaches a franchise. (The reader role's row security is a second wall only for the query tools; everything else depends on this first one.)
2. ROLE: the reader role cannot bypass row security, and the tenant it works for is local to the transaction (a pooled connection cannot inherit it).
3. BEHAVIOUR: two franchises are seeded; every tool that takes a resource id is called as franchise A with the ids of franchise B. B's rows must not change, nothing of B may come back,
   and no row of A may end up pointing at a row of B.

This is a floor, not a proof: it catches the missing filter and the forgotten ownership check, not a logic error that leaks through a path nobody listed.
"""
import ast
import os
import pathlib
import re
from datetime import date, datetime, timedelta
from decimal import Decimal

import pytest

from staff_bot_v2 import alternatives, confirm, notice_flow, panel_create
from staff_bot_v2.nodes import ask_for_data as afd
from staff_bot_v2.nodes import (change_tools, choose_document, commission_tools, convert_operation, find_operation, payment_tools, read_document, record_delivery, reminder_tools, save_document, supplier_tools)
from staff_bot_v2.nodes.change_tools import Change
from staff_bot_v2.nodes.supplier_tools import NewContact
from staff_bot_v2.storage import LocalDiskStorage
from staff_bot_v2.tests._factories import make_document, make_salesperson, make_tenant
from staff_bot_v2.tests.test_convert_quote import quote

DSN = os.environ.get("STAFF_BOT_DEV_DATABASE_URL")
PACKAGE = pathlib.Path(__file__).resolve().parents[1]
SECRET = "SECRETO-B"          # appears in every value of franchise B that a leak would show

# ---------------------------------------------------------------- 1. static: every statement names the franchise

# (file, start of the statement) -> why it may go without `tenant_id`. The start is compared after collapsing the whitespace.
EXCEPTIONS = {
    ("inbound.py", "UPDATE inbox SET processed_at"): "by the ids of the burst this process just claimed (the claim is by franchise and person)",
    ("inbound.py", "UPDATE inbox SET attempts"): "by the id of a message of the burst this process is handling",
    ("inbound.py", "SELECT LEAST(%s, GREATEST(0, EXTRACT(EPOCH FROM (MIN(expires_at)"): "how long to wait for the next burst: a number, across franchises on purpose",
    ("maintenance.py", "UPDATE drafts SET status = 'expired'"): "the maintenance job expires old drafts of every franchise",
    ("nodes/query_tools.py", "SELECT {}, count(*) OVER () FROM operations"): "the WHERE is built in the function and always starts with `o.tenant_id` (also inside the reader role's row security)",
    ("nodes/query_tools.py", "EXISTS (SELECT 1 FROM supplier_contacts k"): "a fragment of the suppliers query, whose WHERE has `s.tenant_id`",
    ("nodes/query_tools.py", "SELECT s.id, s.name, count(*) OVER () FROM suppliers"): "the WHERE is built in the function and always starts with `s.tenant_id`",
    ("portal_quotes.py", "SELECT request, token_hash, status, expires_at, created_at FROM portal_quote_jobs WHERE id"): "a short link (`/q/<job>.<token>`) is opened by whoever holds the single-use token, whose hash is checked next to the job: no franchise is known yet",
    ("outbound.py", "UPDATE outbox SET status = 'sent'"): "by the id of a message this process claimed to send",
    ("outbound.py", "UPDATE outbox SET attempts"): "by the id of a message this process claimed to send",
    ("outbound.py", "UPDATE outbox SET status = 'pending' WHERE id = ANY"): "gives back the messages this process claimed",
    ("outbound.py", "SELECT LEAST(%s, GREATEST(0, EXTRACT(EPOCH FROM (MIN(COALESCE(available_at"): "how long to wait for the next message: a number, across franchises on purpose",
    ("voice.py", "UPDATE inbox SET text = %s WHERE id = %s"): "the transcript goes to the message this process claimed",
}
SQL = re.compile(r"\b(?:FROM|JOIN|UPDATE|INTO|DELETE\s+FROM)\s+(\w+)", re.I)


def _franchise_tables() -> set[str]:
    schema = (PACKAGE / "schema.py").read_text(encoding="utf-8")
    return {m.group(1) for m in re.finditer(r"CREATE TABLE IF NOT EXISTS (\w+)\s*\((.*?)\n\s*\)", schema, re.S) if "tenant_id" in m.group(2)}


def _statements_without_the_franchise() -> list[tuple[str, int, str]]:
    tables, found = _franchise_tables(), []
    for path in sorted(PACKAGE.rglob("*.py")):
        if "tests" in path.parts or path.name == "schema.py":
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        parts = {id(v) for n in ast.walk(tree) if isinstance(n, ast.JoinedStr) for v in n.values}      # the pieces of an f-string are judged with the whole string
        for node in ast.walk(tree):
            if isinstance(node, ast.JoinedStr):
                text = "".join(v.value if isinstance(v, ast.Constant) else "{}" for v in node.values)
            elif isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in parts:
                text = node.value
            else:
                continue
            text = " ".join(text.split())
            if len(text) >= 25 and {t for t in SQL.findall(text) if t in tables} and "tenant_id" not in text:
                found.append((path.relative_to(PACKAGE).as_posix(), node.lineno, text))
    return found


def test_every_statement_on_a_franchise_table_names_the_franchise_or_is_listed_with_its_reason():
    found = _statements_without_the_franchise()
    allowed = lambda file, text: any(file == f and text.startswith(start) for (f, start) in EXCEPTIONS)          # noqa: E731
    loose = [f"{file}:{line}  {text[:140]}" for file, line, text in found if not allowed(file, text)]
    assert not loose, "statements on a franchise table without `tenant_id` (add the filter, or list it in EXCEPTIONS with the reason):\n" + "\n".join(loose)
    stale = [key for key in EXCEPTIONS if not any(file == key[0] and text.startswith(key[1]) for file, _, text in found)]
    assert not stale, f"exceptions that no longer match any statement (delete them): {stale}"


# ---------------------------------------------------------------- 2. the reader role

@pytest.fixture(scope="module")
def conn():
    if not DSN:
        pytest.skip("STAFF_BOT_DEV_DATABASE_URL not configured")
    from staff_bot_v2.dev import prepare_test_database
    return prepare_test_database(DSN)


def test_the_reader_role_cannot_bypass_row_security_and_its_tenant_does_not_outlive_the_transaction(conn):
    from staff_bot_v2.nodes.query_tools import as_reader
    from staff_bot_v2.schema import READER_ROLE
    a, b = make_tenant(conn), make_tenant(conn)
    quote(conn, a, make_salesperson(conn, a), "Cliente A", "Cancún")
    quote(conn, b, make_salesperson(conn, b), f"Cliente {SECRET}", "Mérida")
    with conn.cursor() as cur:
        cur.execute("SELECT rolsuper, rolbypassrls FROM pg_roles WHERE rolname = %s", (READER_ROLE,))
        row = cur.fetchone()
    if row is None:
        pytest.skip("the database does not allow creating the reader role")
    assert row == (False, False)
    with as_reader(conn, a) as reader, reader.cursor() as cur:
        cur.execute("SELECT DISTINCT tenant_id FROM operations")      # no WHERE on purpose: the row security alone is what limits it
        assert cur.fetchall() == [(a,)]
        cur.execute("SELECT count(*) FROM clients WHERE name LIKE %s", (f"%{SECRET}%",))
        assert cur.fetchone()[0] == 0
    with conn.cursor() as cur:
        cur.execute("SELECT current_setting('app.tenant_id', true)")
        assert cur.fetchone()[0] in (None, "")                            # the setting was local to that transaction
    conn.rollback()


# ---------------------------------------------------------------- 3. behaviour with two franchises

ZONE = "America/Mexico_City"
DAY = date(2026, 9, 20)


class World:
    """Franchise A (the one that attacks) and franchise B (the victim, whose values all carry SECRET)."""

    def __init__(self, conn, tmp_path):
        self.conn, self.storage = conn, LocalDiskStorage(tmp_path / "bucket")
        self.a, self.b = make_tenant(conn, "Franquicia A"), make_tenant(conn, f"Franquicia {SECRET}")
        self.pa, self.pb = make_salesperson(conn, self.a, owner=True), make_salesperson(conn, self.b, owner=True)
        self.a_op = quote(conn, self.a, self.pa, "Cliente de A", "Cancún", kind="sale", supplier_name="Proveedor de A")
        self.sale = quote(conn, self.b, self.pb, f"Cliente {SECRET}", f"Destino {SECRET}", kind="sale", supplier_name=f"Proveedor {SECRET}", price="10000", commission="500")
        self.quote = quote(conn, self.b, self.pb, f"Cotizacion {SECRET}", "Oaxaca")
        self.doc = make_document(conn, self.b, self.sale, "voucher", file_name=f"Doc-{SECRET}.pdf")
        self.pending_doc = make_document(conn, self.b, None, "other", file_name=f"Pendiente-{SECRET}.pdf", status="pending")
        with conn.cursor() as cur:
            cur.execute("SELECT supplier_id FROM operations WHERE id = %s", (self.sale,))
            self.supplier = cur.fetchone()[0]
            cur.execute("INSERT INTO supplier_contacts (tenant_id, supplier_id, name, phone_e164) VALUES (%s, %s, %s, '+525512345678') RETURNING id", (self.b, self.supplier, f"Contacto {SECRET}"))
            self.contact = cur.fetchone()[0]
            cur.execute("INSERT INTO payments (tenant_id, operation_id, amount, currency, date, recorded_by) VALUES (%s, %s, 500, 'MXN', %s, %s) RETURNING id", (self.b, self.sale, DAY, self.pb))
            self.payment = cur.fetchone()[0]
            cur.execute("INSERT INTO commission_receipts (tenant_id, operation_id, amount, currency, received_on, recorded_by) VALUES (%s, %s, 100, 'MXN', %s, %s) RETURNING id", (self.b, self.sale, DAY, self.pb))
            self.receipt = cur.fetchone()[0]
            cur.execute("INSERT INTO notifications (tenant_id, vendedor_id, type, operation_id, expires_at, expires_local, stage, status) VALUES (%s, %s, 'quote_followup', %s, now(), now()::timestamp, 1, 'sent') RETURNING id", (self.b, self.pb, self.quote))
            self.notice = cur.fetchone()[0]
            cur.execute("SELECT client_id FROM operations WHERE id = %s", (self.sale,))
            self.b_client = cur.fetchone()[0]
            cur.execute("SELECT client_id FROM operations WHERE id = %s", (self.a_op,))
            self.a_client = cur.fetchone()[0]
        conn.commit()
        self.reminder = reminder_tools.create_reminder(conn, self.b, self.pb, f"Recordatorio {SECRET}", datetime(2027, 1, 15, 10, 0), ZONE, operation_id=self.sale)[0].id
        self.question = afd.open_question(conn, self.b, self.pb, afd.QuestionKind.WHICH_CURRENCY, {"text": f"Pregunta {SECRET}"}, [afd.Option("MXN", "MXN", "")])[0]
        self.proposal = confirm.create_proposal(conn, self.b, self.pb, "change", {"text": f"Propuesta {SECRET}"}, version_read=1).id
        self.b_ids = {"operations": [self.sale, self.quote]}

    def attacks(self):
        c, a, pa, b = self.conn, self.a, self.pa, self
        loaded = convert_operation.load_quote(c, b.b, b.quote)           # what B itself would read: the attack hands it to A's tool
        return {
            "find_operation": lambda: find_operation.find_operation(c, a, b.sale),
            "load_operation": lambda: change_tools.load_operation(c, a, b.sale),
            "payments_of": lambda: change_tools.payments_of(c, a, b.sale),
            "record_intent": lambda: change_tools.record_intent(c, a, pa, b.sale, [Change("destination", "Hackeado")]),
            "apply_changes": lambda: change_tools.apply_changes(c, a, pa, True, operation_id=b.sale, changes=[Change("destination", "Hackeado")], version_read=1),
            "cancel_operation": lambda: change_tools.cancel_operation(c, a, pa, True, operation_id=b.sale, reason="Desistió", version_read=1),
            "reactivate_operation": lambda: change_tools.reactivate_operation(c, a, pa, True, operation_id=b.sale, version_read=1),
            "load_quote": lambda: convert_operation.load_quote(c, a, b.quote),
            "convert_quote": lambda: convert_operation.convert_quote(c, a, pa, True, loaded.data.with_(currency="MXN", commission=Decimal("1"), payment_due_date=date(2026, 12, 1)),
                                                                      operation_id=b.quote, version_read=loaded.version, today=DAY),
            "load_sale": lambda: payment_tools.load_sale(c, a, b.sale),
            "active_payments": lambda: payment_tools.active_payments(c, a, b.sale),
            "find_identical_payment": lambda: payment_tools.find_identical_payment(c, a, b.sale, Decimal("500"), DAY),
            "record_payment": lambda: payment_tools.record_payment(c, a, pa, operation_id=b.sale, amount=Decimal("100"), pay_date=DAY, idempotency_key="iso-1"),
            "correct_payment": lambda: payment_tools.correct_payment(c, a, pa, payment_id=b.payment, amount=Decimal("1"), pay_date=DAY, idempotency_key="iso-2"),
            "create_reminder": lambda: reminder_tools.create_reminder(c, a, pa, "x", datetime(2027, 2, 1, 9, 0), ZONE, operation_id=b.sale),
            "get_reminder": lambda: reminder_tools.get_reminder(c, a, pa, b.reminder),
            "reschedule": lambda: reminder_tools.reschedule(c, a, pa, b.reminder, datetime(2027, 3, 1, 9, 0)),
            "change_text": lambda: reminder_tools.change_text(c, a, pa, b.reminder, "Hackeado"),
            "close_reminder": lambda: reminder_tools.close_reminder(c, a, pa, b.reminder, "done"),
            "load_supplier": lambda: supplier_tools.load_supplier(c, a, b.supplier),
            "usage_count": lambda: supplier_tools.usage_count(c, a, supplier_id=b.supplier),
            "add_contacts": lambda: supplier_tools.add_contacts(c, a, pa, b.supplier, [NewContact(name="Hackeado", phone="+525599999999")]),
            "rename_supplier": lambda: supplier_tools.rename_supplier(c, a, pa, b.supplier, "Hackeado"),
            "change_contact": lambda: supplier_tools.change_contact(c, a, pa, b.contact, "name", "Hackeado"),
            "delete_supplier": lambda: supplier_tools.delete_supplier(c, a, pa, True, supplier_id=b.supplier),
            "choose_document": lambda: choose_document.choose_document(c, a, b.sale, "voucher", include_sensitive=True),
            "attach_pending_document": lambda: save_document.attach_pending_document(c, b.storage, a, b.pending_doc, b.sale, attached_by=pa),
            "set_pending_document_type": lambda: save_document.set_pending_document_type(c, a, b.pending_doc, "voucher", changed_by=pa),
            "save_document": lambda: save_document.save_document(c, b.storage, a, operation_id=b.sale, doc_type="voucher", file_name="x.pdf", uploaded_by=pa, content=b"%PDF-1.4 x", mime="application/pdf"),
            "store_text": lambda: read_document.store_text(c, a, b.doc, "Hackeado", False),
            "record_delivery": lambda: record_delivery.record_delivery(c, a, pa, b.doc),
            "resolve_question": lambda: afd.resolve_question(c, a, b.question),
            "put_question_on_hold": lambda: afd.put_question_on_hold(c, a, b.question),
            "record_attempt": lambda: afd.record_attempt(c, a, b.question),
            "open_question": lambda: afd.open_question(c, a, pa, afd.QuestionKind.WHICH_CURRENCY, {"text": "x"}, [afd.Option("MXN", "MXN", "")], operation_id=b.sale),
            "record_commission_receipt": lambda: commission_tools.record_receipt(c, a, pa, True, operation_id=b.sale, amount=Decimal("100"), received_on=DAY, today=DAY),
            "void_commission_receipt": lambda: commission_tools.void_receipt(c, a, pa, True, receipt_id=b.receipt),
            "commission_receipts_of": lambda: commission_tools.receipts_of(c, a, b.sale),
            "move_a_B_operation_to_an_A_client": lambda: change_tools.move_operation_to_client(c, a, pa, True, operation_id=b.sale, client_id=b.a_client),
            "move_an_A_operation_to_a_B_client": lambda: change_tools.move_operation_to_client(c, a, pa, True, operation_id=b.a_op, client_id=b.b_client),
            "trip_mates": lambda: change_tools.trip_mates(c, a, b.quote),
            "open_options": lambda: alternatives.open_options(c, a, b.quote),
            "choose_option": lambda: panel_create.choose_option(c, a, pa, True, b.quote, {"commission": "1", "supplier": "Proveedor X", "payment_due_date": "2026-12-01", "currency": "MXN"}),
            "add_an_option_to_a_B_trip": lambda: panel_create.create_operation(c, a, pa, {"tipo": "cotizacion", "opcion_de": b.quote, "price": "1", "commission": "1", "supplier": "Proveedor X"}),
            "tap_a_B_follow_up_notice": lambda: notice_flow.button_step(c, None, {"tenant_id": a, "salesperson_id": pa, "role": "owner"}, b.notice, "still_interested", today=DAY),
            "confirm": lambda: confirm.confirm(c, a, pa, b.proposal, lambda *_: {}),
            "discard": lambda: confirm.discard(c, a, pa, b.proposal),
        }


@pytest.fixture()
def world(conn, tmp_path, monkeypatch):
    monkeypatch.setenv("QUOTE_ALTERNATIVES", "1")   # production runs with the options of a trip on
    return World(conn, tmp_path)


def _franchise_snapshot(conn, tenant_id: int) -> dict[str, str]:
    """A fingerprint of every row of the franchise in every table that has `tenant_id`."""
    out = {}
    with conn.cursor() as cur:
        for table in sorted(_franchise_tables()):
            cur.execute(f"SELECT md5(COALESCE(string_agg(t::text, '|' ORDER BY t::text), '')) FROM {table} t WHERE tenant_id = %s", (tenant_id,))
            out[table] = cur.fetchone()[0]
    conn.rollback()
    return out


def _rows_of_a_pointing_at_b(conn, world) -> dict[str, int]:
    """How many rows of franchise A (in any table with `operation_id` or `document_id`) point at an operation or a document of franchise B."""
    bad = {}
    with conn.cursor() as cur:
        cur.execute("SELECT id FROM operations WHERE tenant_id = %s", (world.b,))
        b_operations = [r[0] for r in cur.fetchall()]
        cur.execute("SELECT id FROM documents WHERE tenant_id = %s", (world.b,))
        b_documents = [r[0] for r in cur.fetchall()]
        for table in sorted(_franchise_tables()):
            cur.execute("SELECT column_name FROM information_schema.columns WHERE table_name = %s AND column_name IN ('operation_id', 'document_id')", (table,))
            for (column,) in cur.fetchall():
                ids = b_operations if column == "operation_id" else b_documents
                cur.execute(f"SELECT count(*) FROM {table} WHERE tenant_id = %s AND {column} = ANY(%s)", (world.a, ids))
                bad[f"{table}.{column}"] = cur.fetchone()[0]
    conn.rollback()
    return bad


BUGS = (TypeError, NameError, AttributeError, UnboundLocalError, ImportError)      # a wrong call in THIS test, not a refusal of the tool


def test_a_franchise_cannot_read_change_or_point_at_the_rows_of_another_through_any_tool(world):
    conn, failures = world.conn, []
    names = list(world.attacks())
    for name in names:
        before = _franchise_snapshot(conn, world.b)
        pointing_before = _rows_of_a_pointing_at_b(conn, world)
        try:
            result = world.attacks()[name]()
        except BUGS as error:
            pytest.fail(f"{name}: the attack is badly written ({type(error).__name__}: {error})")
        except Exception:      # noqa: BLE001 - a refusal (not found, conflict, integrity) is the right answer
            conn.rollback()
            result = None
        conn.rollback()
        if SECRET in repr(result):
            failures.append(f"{name}: B's data came back")
        changed = [t for t, h in _franchise_snapshot(conn, world.b).items() if h != before[t]]
        if changed:
            failures.append(f"{name}: B's rows changed in {changed}")
        pointing = {k: n for k, n in _rows_of_a_pointing_at_b(conn, world).items() if n > pointing_before.get(k, 0)}
        if pointing:
            failures.append(f"{name}: a row of A points at a row of B in {sorted(pointing)}")
    assert not failures, chr(10) + chr(10).join(failures)
