# -*- coding: utf-8 -*-
"""Coherence under any sequence of changes (audit of 2026-10-21, Edgar: «que todo tenga sentido respecto a cambios en cualquier lugar»).

Random but reproducible sequences (the seed is the test id) of the REAL write paths (register a quote or a sale, another option of a trip, convert, change a field, close, reopen, move to another client, log and
correct a payment, the follow-up clock, a tap on a follow-up notice) over a franchise with an owner and two sellers; after EVERY step the rules that must hold between tables are checked. A step that the code
refuses with its own error (a conflict, not ready, not allowed) is fine: the rules are about what it DID write. On failure the message carries the seed and the steps so far.

The rules are the ones the production check of 2026-10-21 ran (24, 22 held) plus those a sequence can break and a snapshot cannot (a version never goes down, a moved option keeps its trip's client)."""
from __future__ import annotations

import random
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

import pytest

from staff_bot_v2 import confirm, notice_flow, notify
from staff_bot_v2.contracts import ClosureReason
from staff_bot_v2.nodes import payment_tools
from staff_bot_v2.nodes.payment_tools import PaymentConflict
from staff_bot_v2.nodes.change_tools import Change, ChangeConflict, apply_changes, cancel_operation, load_operation, move_operation_to_client, reactivate_operation
from staff_bot_v2.nodes.convert_operation import ConversionConflict, load_quote
from staff_bot_v2.nodes.write_operation import NotReadyError, write_operation
from staff_bot_v2.operation_data import Kind, OperationData
from staff_bot_v2.registration import propose_conversion, registration_executor
from staff_bot_v2.tests._factories import make_salesperson, make_tenant
from staff_bot_v2.tests.test_register_flow import conn  # noqa: F401

START = date(2026, 10, 12)
CLIENTS = ["Elia Duarte Chavez", "Diego Vaca Cuesta", "Valerie Bala Duarte", "Norma Beltrán Ríos"]
PLACES = ["Cancún", "Los Cabos", "Puerto Escondido"]
REFUSALS = (ChangeConflict, ConversionConflict, NotReadyError, PaymentConflict, PermissionError, ValueError, LookupError)   # the code's own «no»


class World:
    def __init__(self, conn, seed: int):
        self.conn, self.rng, self.log = conn, random.Random(seed), []
        self.seed, self.day = seed, 0
        self.tenant = make_tenant(conn)
        self.owner = make_salesperson(conn, self.tenant, owner=True)
        self.sellers = [make_salesperson(conn, self.tenant), make_salesperson(conn, self.tenant)]
        self.versions: dict[int, int] = {}

    # ---- helpers
    @property
    def today(self) -> date:
        return START + timedelta(days=self.day)

    def who(self):
        person = self.rng.choice([self.owner, *self.sellers])
        return person, person == self.owner

    def rows(self, sql, *args):
        return self.conn.execute(sql, (self.tenant, *args)).fetchall()

    def pick(self, sql, *args):
        found = self.rows(sql, *args)
        return self.rng.choice(found)[0] if found else None

    def data(self, kind: Kind, client: str, **extra) -> OperationData:
        return OperationData(kind=kind, primary_passenger=client, destination=extra.pop("destination", self.rng.choice(PLACES)), departure_date=self.today + timedelta(days=60), return_date=self.today + timedelta(days=67),
                             price=Decimal(self.rng.choice([20000, 30000, 45000])), currency="MXN", commission=Decimal("2000"), commission_currency="MXN", supplier_name="Mayoreo Sol", adults=2, operation_date=self.today,
                             payment_due_date=self.today + timedelta(days=30) if kind == Kind.SALE else None, **extra)

    # ---- the steps
    def create(self):
        kind = self.rng.choice([Kind.QUOTE, Kind.QUOTE, Kind.QUOTE, Kind.SALE])
        person, _ = self.who()
        client = self.rng.choice(CLIENTS)
        extra = {}
        root = self.pick("SELECT o.id FROM operations o JOIN clients c ON c.id = o.client_id WHERE o.tenant_id = %s AND o.type = 'quote' AND o.status = 'active' AND o.alternative_of IS NULL AND c.name = %s", client) if kind == Kind.QUOTE else None
        if root and self.rng.random() < 0.6:
            extra = {"alternative_of": root, "alternative_answer": "alternative"}
        written = write_operation(self.conn, self.tenant, person, self.data(kind, client, **extra), today=self.today)
        return f"create {kind.value} {client} -> {written.operation_id}{' option of ' + str(root) if extra else ''}"

    def convert(self):
        op = self.pick("SELECT id FROM operations WHERE tenant_id = %s AND type = 'quote' AND status = 'active'")
        if op is None:
            return "convert: nothing open"
        person, is_owner = self.who()
        loaded = load_quote(self.conn, self.tenant, op)
        data = loaded.data.with_(currency="MXN", commission=Decimal("3000"), commission_currency="MXN", payment_due_date=self.today + timedelta(days=30), operation_date=self.today, supplier_name="Mayoreo Sol")
        proposal, _ = propose_conversion(self.conn, self.tenant, person, data, quote=loaded, today=self.today, is_owner=is_owner)
        confirm.confirm(self.conn, self.tenant, person, proposal.id, registration_executor(self.tenant, person, today=self.today, is_owner=is_owner))
        return f"convert {op}"

    def change(self):
        op = self.pick("SELECT id FROM operations WHERE tenant_id = %s AND status = 'active'")
        if op is None:
            return "change: nothing open"
        person, is_owner = self.who()
        current = load_operation(self.conn, self.tenant, op)
        field, value = self.rng.choice([("destination", self.rng.choice(PLACES)), ("price", Decimal(self.rng.choice([18000, 52000]))), ("departure_date", self.today + timedelta(days=90)), ("commission", Decimal("1500"))])
        apply_changes(self.conn, self.tenant, person, is_owner, operation_id=op, changes=[Change(field, value)], version_read=current.version)
        return f"change {op} {field}={value}"

    def close(self):
        op = self.pick("SELECT id FROM operations WHERE tenant_id = %s AND status = 'active'")
        if op is None:
            return "close: nothing open"
        person, is_owner = self.who()
        current = load_operation(self.conn, self.tenant, op)
        cancel_operation(self.conn, self.tenant, person, is_owner, operation_id=op, reason=self.rng.choice([ClosureReason.GAVE_UP.value, ClosureReason.NO_RESPONSE.value]), version_read=current.version)
        return f"close {op}"

    def reopen(self):
        op = self.pick("SELECT id FROM operations WHERE tenant_id = %s AND status <> 'active'")
        if op is None:
            return "reopen: nothing closed"
        current = load_operation(self.conn, self.tenant, op)
        reactivate_operation(self.conn, self.tenant, self.owner, True, operation_id=op, version_read=current.version)
        return f"reopen {op}"

    def move(self):
        op = self.pick("SELECT id FROM operations WHERE tenant_id = %s AND status = 'active'")
        client = self.pick("SELECT id FROM clients WHERE tenant_id = %s")
        if op is None or client is None:
            return "move: nothing"
        current = load_operation(self.conn, self.tenant, op)
        move_operation_to_client(self.conn, self.tenant, self.owner, True, operation_id=op, client_id=client, version_read=current.version)
        return f"move {op} to client {client}"

    def pay(self):
        op = self.pick("SELECT id FROM operations WHERE tenant_id = %s AND type = 'sale' AND status = 'active'")
        if op is None:
            return "pay: no sale"
        sale = payment_tools.load_sale(self.conn, self.tenant, op)
        payment_tools.record_payment(self.conn, self.tenant, sale.owner_id or self.owner, operation_id=op, amount=Decimal(self.rng.choice([5000, 10000, 60000])), pay_date=self.today, idempotency_key=f"rnd-{self.seed}-{self.day}-{self.rng.random()}")
        return f"pay {op}"

    def correct(self):
        payment = self.rows("SELECT id, operation_id FROM payments WHERE tenant_id = %s AND status = 'active'")
        if not payment:
            return "correct: no payment"
        payment_id, op = self.rng.choice(payment)
        sale = payment_tools.load_sale(self.conn, self.tenant, op)
        payment_tools.correct_payment(self.conn, self.tenant, sale.owner_id or self.owner, payment_id=payment_id, amount=Decimal("7000"), pay_date=self.today, idempotency_key=f"rnd-c-{self.seed}-{self.day}-{self.rng.random()}")
        return f"correct payment {payment_id}"

    def tick(self):
        self.day += 1
        now = datetime.combine(self.today, datetime.min.time(), tzinfo=timezone.utc) + timedelta(hours=16)
        made = notify.generate_followups(self.conn, now_utc=now)
        self.conn.execute("UPDATE notifications SET status = 'sent' WHERE tenant_id = %s AND status = 'pending'", (self.tenant,))   # delivered
        self.conn.commit()
        return f"clock day {self.day}: {made} follow-up notice(s)"

    def tap(self):
        notice = self.rows("SELECT id, vendedor_id, stage FROM notifications WHERE tenant_id = %s AND type = 'quote_followup' AND status = 'sent' AND stage < %s", notify.ASK_STAGE)
        if not notice:
            return "tap: no notice"
        notice_id, person, _ = self.rng.choice(notice)
        user = {"tenant_id": self.tenant, "salesperson_id": person, "role": "owner" if person == self.owner else "seller"}
        notice_flow.button_step(self.conn, None, user, notice_id, "still_interested", today=self.today)
        return f"tap still_interested on notice {notice_id}"

    STEPS = ["create", "create", "create", "convert", "change", "change", "close", "close", "reopen", "move", "pay", "pay", "correct", "tick", "tick", "tap"]

    def step(self):
        name = self.rng.choice(self.STEPS)
        try:
            what = getattr(self, name)()
        except REFUSALS as refusal:
            self.conn.rollback()
            what = f"{name}: refused ({type(refusal).__name__})"
        self.log.append(what)

    def dump(self) -> str:
        rows = self.rows("SELECT id, type, status, alternative_of, client_id, closure_reason, vendedor_id FROM operations WHERE tenant_id = %s ORDER BY id")
        return "operations (id, type, status, option_of, client, reason, owner):" + "\n" + "\n".join(f"  {r}" for r in rows) + "\n" + f"owner {self.owner}, sellers {self.sellers}"

    # ---- the rules
    def violations(self) -> list[str]:
        found = []

        def check(name: str, sql: str):
            n = self.conn.execute(sql, (self.tenant,)).fetchone()[0]
            if n:
                found.append(f"{name}: {n}")
        check("closed without a reason", "SELECT count(*) FROM operations WHERE tenant_id = %s AND status IN ('lost', 'cancelled') AND closure_reason IS NULL")
        check("active with a closure reason", "SELECT count(*) FROM operations WHERE tenant_id = %s AND status = 'active' AND closure_reason IS NOT NULL")
        check("a quote cancelled or a sale lost", "SELECT count(*) FROM operations WHERE tenant_id = %s AND ((type = 'quote' AND status = 'cancelled') OR (type = 'sale' AND status = 'lost'))")
        check("a sale without a price", "SELECT count(*) FROM operations WHERE tenant_id = %s AND type = 'sale' AND sale_price IS NULL")
        check("return before departure", "SELECT count(*) FROM operations WHERE tenant_id = %s AND return_date < departure_date")
        check("repeated folio", "SELECT count(*) FROM (SELECT folio_number FROM operations WHERE tenant_id = %s GROUP BY 1 HAVING count(*) > 1) d")
        check("a payment on a quote", "SELECT count(*) FROM payments p JOIN operations o ON o.id = p.operation_id WHERE p.tenant_id = %s AND o.type = 'quote'")
        check("a non-positive payment", "SELECT count(*) FROM payments WHERE tenant_id = %s AND amount <= 0")
        check("an option whose root is missing or is itself an option (always the root, never a chain)", "SELECT count(*) FROM operations o LEFT JOIN operations r ON r.id = o.alternative_of WHERE o.tenant_id = %s AND o.alternative_of IS NOT NULL AND (r.id IS NULL OR r.alternative_of IS NOT NULL)")
        check("an OPEN option whose root was sold (the conversion closes the others, document 06: only what the person may close stays)", "SELECT count(*) FROM operations o JOIN operations r ON r.id = o.alternative_of WHERE o.tenant_id = %s AND o.status = 'active' AND o.type = 'quote' AND r.type = 'sale' AND o.vendedor_id = r.vendedor_id")
        check("the options of one trip belong to different clients", "SELECT count(*) FROM operations o JOIN operations r ON r.id = o.alternative_of WHERE o.tenant_id = %s AND o.client_id <> r.client_id")
        check("a live notice (pending, claimed, postponed) of a closed operation", "SELECT count(*) FROM notifications n JOIN operations o ON o.id = n.operation_id WHERE n.tenant_id = %s AND n.status IN ('pending', 'claimed', 'postponed') AND o.status <> 'active'")
        check("a status change without a history row", "SELECT count(*) FROM operations o WHERE o.tenant_id = %s AND o.status IN ('lost', 'cancelled') AND NOT EXISTS (SELECT 1 FROM history h WHERE h.tenant_id = o.tenant_id AND h.entity = 'operation' AND h.entity_id = o.id AND h.action IN ('cancelled', 'closed_option'))")
        for op_id, version in self.rows("SELECT id, version FROM operations WHERE tenant_id = %s"):
            if version < self.versions.get(op_id, 0):
                found.append(f"the version of operation {op_id} went down: {self.versions[op_id]} -> {version}")
            self.versions[op_id] = version
        return found


@pytest.mark.parametrize("seed", range(60))
def test_the_rules_between_tables_hold_after_every_step_of_a_random_sequence(conn, seed, monkeypatch):
    monkeypatch.setenv("QUOTE_ALTERNATIVES", "1")                                                      # production runs with the options of a trip on
    world = World(conn, seed)
    for number in range(30):
        world.step()
        broken = world.violations()
        assert not broken, f"seed {seed}, after step {number + 1} ({world.log[-1]}): {broken}\nsteps so far:\n" + "\n".join(f"  {i + 1}. {line}" for i, line in enumerate(world.log)) + chr(10) + world.dump()
