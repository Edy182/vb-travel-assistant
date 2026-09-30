# -*- coding: utf-8 -*-
"""The payments subgraph, wired (document 10, request 9): log a payment and correct one.

    START --(request 9)--> pay : identify the sale -> validate it -> interpret_payment (model) -> validate_payment (code) -> proposal (the shared confirmation piece)
                                 (or asks which sale, what is missing, or which payment to correct)

And the way back in: a reply to one of its questions (`answer`), a tap on the proposal's buttons (the parent graph's `proposal` node, which uses `payment_executor` and
`correct_proposal` here).

DECLARED DECISIONS (each reversible; the reasons and the practice behind them are in document 06, "Built: the payments subgraph"):
- **The bot only records, it does not collect** (document 10): nothing here moves money.
- **Every new payment and every correction asks for confirmation** (PAG-01), through the same proposals as registration: a fingerprint, 24 hours, one open at a time, a typed yes or a tap.
- **Questions are answered from the database, not from a paused graph** (document 05, section 15), like every other subgraph: what the answer needs rides in the question's `subject`.
- **Steps are functions inside one node** (document 26: each node is one more checkpoint write per turn).
- **Permission**: the sale's owner or the franchise owner (document 10 is silent; document 02's rule for touching a sale, the same as conversion). Declared.
- **A proof sent with the payment (PAG-04) is not linked yet**: the file is not lost or hidden, the person is told to send it on its own, which saves it as a document of the sale.
- **`interpret_payment` also reads the action (log, correct, delete) and a "paid the whole balance" flag** (extensions of sheet 11, see that node).

Uses `langgraph` (the graph) and our own adapter for the model (no LangChain).
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal

from staff_bot_v2 import confirm, llm, spend, wording
from staff_bot_v2.contracts import ResultType, State, User
from staff_bot_v2.focus import in_focus, with_focus
from staff_bot_v2.nodes import ask_for_data as afd
from staff_bot_v2.nodes.ask_for_data import AnswerOutcome, Option, QuestionKind
from staff_bot_v2.nodes.interpret_payment import PaymentIntent, interpret_payment
from staff_bot_v2.nodes.payment_tools import (PaymentConflict, PaymentRow, SaleForPayment, active_payments, can_log, correct_payment, find_identical_payment,
                                              find_operations, load_sale, money, recent_sales, record_payment)
from staff_bot_v2.summaries import format_date, format_money, payment_summary

FLOW = "payments"
PAYMENT_REQUEST = 9
ACTION_LOG = "log_payment"
ACTION_CORRECT = "correct_payment"
ACTIONS = (ACTION_LOG, ACTION_CORRECT)
NO_PERMISSION_WHO = "el dueño de esa venta o de la franquicia"
PROOF_NOT_LINKED = "El comprobante no lo guardé con el abono todavía: mándalo aparte y lo guardo como comprobante de esa venta."


def _result(kind: ResultType, **data) -> dict:
    return {"type": kind.value, "data": data}


def _say(kind: ResultType, **data) -> dict:
    return {"result": _result(kind, **data)}


def _not_done(reason: str) -> dict:
    return _say(ResultType.NOT_DONE, reason=reason)


def _ask(messages) -> dict:
    return {"output": [m.model_dump() if hasattr(m, "model_dump") else m for m in messages]}   # a question's messages are already plain dicts; a proposal's are models


# ---- finding the sale ----

def _option(match) -> Option:
    kind = {"sale": "", "quote": " · cotización"}[match.type] + {"active": "", "cancelled": " · cancelada", "lost": " · perdida"}[match.status]
    folio = f" · folio {match.folio}" if match.folio else ""
    return Option(str(match.id), match.client, f"{match.destination}{folio}{kind}")


def _ask_which_sale(conn, user: User, matches, text: str) -> dict:
    subject = {"flow": FLOW, "purpose": "payment_sale", "text": text}
    _, messages = afd.open_question(conn, user["tenant_id"], user["salesperson_id"], QuestionKind.WHICH_OPERATION, subject, [_option(m) for m in matches])
    return _ask(messages)


def pay_step(conn, adapter: llm.ProviderAdapter, user: User, text: str, *, reference: str | None, focus: tuple[int, str, str] | None, today: date) -> dict:
    """From the message to: a proposal, or a question, or the reason nothing was done. The sale is the one the router named (every word must match), else the one in focus
    (the operation being talked about, document 20 section 1), else the person is asked among the latest sales."""
    tenant_id = user["tenant_id"]
    if reference:
        matches = find_operations(conn, tenant_id, reference)
        if not matches:
            return _say(ResultType.NOT_FOUND)
        active = [m for m in matches if m.type == "sale" and m.status == "active"]
        chosen = matches[0] if len(matches) == 1 else active[0] if len(active) == 1 else None
        if chosen is None:
            return _ask_which_sale(conn, user, matches, text)
        return sale_step(conn, adapter, user, chosen.id, text, today=today)
    if focus:
        return sale_step(conn, adapter, user, focus[0], text, today=today)
    latest = recent_sales(conn, tenant_id)
    return _ask_which_sale(conn, user, latest, text) if latest else _say(ResultType.NOT_FOUND)


def sale_step(conn, adapter: llm.ProviderAdapter, user: User, operation_id: int, text: str, *, today: date) -> dict:
    """The sale is known: validate it (PAG-05), read what the person said about the payment, and go on."""
    sale = load_sale(conn, user["tenant_id"], operation_id)
    if sale is None:
        return _say(ResultType.NOT_FOUND)
    if not can_log(sale.owner_id, salesperson_id=user["salesperson_id"], is_owner=user["role"] == "owner"):
        return _say(ResultType.NO_PERMISSION, who=NO_PERMISSION_WHO)
    if sale.type != "sale":
        return with_focus(_not_done("esa es una cotización, no una venta. Conviértela en venta primero y ahí apunto los abonos."), sale.id)
    if sale.status != "active":
        return with_focus(_not_done("esa venta está cancelada y no acepta abonos."), sale.id)
    try:
        intent = interpret_payment(conn, user["tenant_id"], adapter, message_text=text, sale_currency=sale.currency, balance=sale.balance, today=today,
                                   salesperson_id=user["salesperson_id"])
    except llm.InvalidOutputError:
        return _say(ResultType.UNCLEAR)  # never guess a payment
    if intent.action == "delete":
        return with_focus(_not_done("no borro abonos por aquí para que quede el historial. Sí puedo corregir el monto o la fecha."), sale.id)
    if intent.action == "correct":
        return correction_step(conn, user, sale, intent, text, today=today)
    return log_step(conn, user, sale, intent, text, today=today)


# ---- amounts (validate_payment, in code) ----

def _amounts(intent: PaymentIntent, sale: SaleForPayment) -> tuple[Decimal | None, Decimal | None, str | None, list[str]]:
    """(the amount in the sale's currency, the original amount, the original currency, what is missing). The currency is the sale's; one that comes in another asks for its
    equivalent (PAG-02). "Paid the whole balance" takes the amount from the stored balance."""
    if intent.settles_balance:
        return sale.balance, None, None, []
    if intent.amount is None:
        return None, None, None, ["amount"]
    currency = intent.currency or sale.currency
    if currency == sale.currency:
        return intent.amount, None, None, []
    if intent.equivalent is None:
        return None, None, currency, ["equivalent"]
    return intent.equivalent, intent.amount, currency, []


def _needs_phrase(needs: list[str], sale: SaleForPayment, other_currency: str | None) -> str:
    words = {"amount": "el monto del abono", "equivalent": f"a cuántos {sale.currency} equivale ({other_currency or 'la otra moneda'})", "date": "la fecha del abono"}
    listed = ", ".join(words[n] for n in needs[:-1]) + (" y " if len(needs) > 1 else "") + words[needs[-1]]
    return f"Me falta {listed}. Mándamelo en un solo mensaje."


def _ask_data(conn, user: User, sale: SaleForPayment, text: str, needs: list[str], other_currency: str | None, *, extra: dict | None = None) -> dict:
    subject = {"flow": FLOW, "purpose": "data", "operation_id": sale.id, "text": text, "lead": f"Abono a la venta de {sale.client}.", "ask": _needs_phrase(needs, sale, other_currency),
               **(extra or {})}
    _, messages = afd.open_question(conn, user["tenant_id"], user["salesperson_id"], QuestionKind.PAYMENT_DATA, subject, [], operation_id=sale.id)
    return with_focus(_ask(messages), sale.id)


def _payment_date(intent: PaymentIntent, today: date) -> tuple[date, list[str]]:
    """PAG-03: today when none was said; one in the future is not a payment made, so it is asked again."""
    when = intent.pay_date or today
    return (when, []) if when <= today else (today, ["date"])


def log_step(conn, user: User, sale: SaleForPayment, intent: PaymentIntent, text: str, *, today: date) -> dict:
    if intent.settles_balance and sale.balance <= 0:
        return with_focus(_not_done("esa venta ya está liquidada: no tiene saldo pendiente."), sale.id)
    amount, original_amount, original_currency, needs = _amounts(intent, sale)
    pay_date, date_needs = _payment_date(intent, today)
    needs = [*needs, *date_needs]
    if needs:
        return _ask_data(conn, user, sale, text, needs, original_currency or intent.currency)
    return _propose(conn, user, sale, ACTION_LOG, amount=amount, original_amount=original_amount, original_currency=original_currency, pay_date=pay_date, text=text)


# ---- correcting (PAG-08) ----

def _payment_label(payment: PaymentRow) -> Option:
    return Option(str(payment.id), format_money(payment.amount, payment.currency), format_date(payment.date))


def correction_step(conn, user: User, sale: SaleForPayment, intent: PaymentIntent, text: str, *, today: date) -> dict:
    payments = active_payments(conn, user["tenant_id"], sale.id)
    if not payments:
        return with_focus(_not_done("esa venta no tiene abonos registrados."), sale.id)
    if intent.amount is None and intent.pay_date is None:
        return _ask_data(conn, user, sale, text, ["amount"], None, extra={"lead": f"Corrijo un abono de la venta de {sale.client}.", "ask": "¿Cuál es el monto o la fecha correctos?"})
    if len(payments) == 1:
        target = payments[0]
    else:  # which one: the one the person dated ("el de ayer") if exactly one has that date, else they are asked
        same_day = [p for p in payments if intent.refers_to_date and p.date == intent.refers_to_date]
        target = same_day[0] if len(same_day) == 1 else None
    if target is None:
        subject = {"flow": FLOW, "purpose": "payment_which", "operation_id": sale.id, "text": text, "client": sale.client,
                   "intent": {"amount": None if intent.amount is None else str(intent.amount), "currency": intent.currency,
                              "pay_date": intent.pay_date.isoformat() if intent.pay_date else None, "equivalent": None if intent.equivalent is None else str(intent.equivalent)}}
        _, messages = afd.open_question(conn, user["tenant_id"], user["salesperson_id"], QuestionKind.WHICH_PAYMENT, subject, [_payment_label(p) for p in payments[:5]],
                                        operation_id=sale.id)
        return with_focus(_ask(messages), sale.id)
    return propose_correction(conn, user, sale, target, intent, text, today=today)


def propose_correction(conn, user: User, sale: SaleForPayment, payment: PaymentRow, intent: PaymentIntent, text: str, *, today: date) -> dict:
    if intent.amount is not None:
        amount, original_amount, original_currency, needs = _amounts(PaymentIntent("correct", intent.amount, intent.currency, None, intent.equivalent), sale)
    else:
        amount, original_amount, original_currency, needs = payment.amount, payment.original_amount, payment.original_currency, []
    pay_date, date_needs = (intent.pay_date, []) if intent.pay_date and intent.pay_date <= today else (payment.date, ["date"] if intent.pay_date else [])
    needs = [*needs, *date_needs]
    if needs:
        return _ask_data(conn, user, sale, text, needs, original_currency or intent.currency)
    if money(amount) == payment.amount and pay_date == payment.date:
        return with_focus(_not_done("ese abono ya está así: no hay nada que corregir."), sale.id)
    return _propose(conn, user, sale, ACTION_CORRECT, amount=amount, original_amount=original_amount, original_currency=original_currency, pay_date=pay_date, text=text,
                    payment=payment)


# ---- the proposal ----

def _propose(conn, user: User, sale: SaleForPayment, action: str, *, amount: Decimal, original_amount: Decimal | None, original_currency: str | None, pay_date: date,
             text: str, payment: PaymentRow | None = None) -> dict:
    tenant_id, person = user["tenant_id"], user["salesperson_id"]
    balance_after = sale.balance + (payment.amount if payment else Decimal(0)) - money(amount)   # a correction gives the old amount back first
    identical = None
    if payment is None:
        same = find_identical_payment(conn, tenant_id, sale.id, amount, pay_date)
        identical = {"amount": same.amount, "date": same.date} if same else None   # PAG-07: a question, not a block
    data = {"operation_id": sale.id, "amount": str(money(amount)), "original_amount": None if original_amount is None else str(money(original_amount)),
            "original_currency": original_currency, "date": pay_date.isoformat(), "source_text": text[-500:]}
    before = {"operation_id": sale.id, "balance": str(money(sale.balance))}
    if payment:
        data["payment_id"] = payment.id
        before.update(payment_id=payment.id, amount=str(payment.amount), date=payment.date.isoformat())
    proposal = confirm.create_proposal(conn, tenant_id, person, action, data, version_read=sale.version, before=before)
    summary = payment_summary(client=sale.client, destination=sale.destination, folio=sale.folio, currency=sale.currency, amount=money(amount), pay_date=pay_date,
                              balance_after=balance_after, original_amount=original_amount, original_currency=original_currency,
                              before={"amount": payment.amount, "date": payment.date} if payment else None, identical=identical)
    return with_focus(_ask(confirm.proposal_messages(proposal.id, summary)), sale.id)


def payment_executor(tenant_id: int, salesperson_id: int, *, is_owner: bool):
    """The `execute` for `confirm.confirm`, for the payment actions: writes WITHOUT committing (`confirm` commits together with marking the proposal executed)."""
    def execute(conn, proposal: confirm.Proposal) -> dict:
        data = proposal.data
        common = dict(amount=Decimal(data["amount"]), original_amount=None if data.get("original_amount") is None else Decimal(data["original_amount"]),
                      original_currency=data.get("original_currency"), pay_date=date.fromisoformat(data["date"]), idempotency_key=f"proposal:{proposal.id}",
                      version_read=proposal.version_read, proposal_id=proposal.id, commit=False)
        try:
            if proposal.action == ACTION_CORRECT:
                written = correct_payment(conn, tenant_id, salesperson_id, is_owner, payment_id=int(data["payment_id"]), **common)
            else:
                written = record_payment(conn, tenant_id, salesperson_id, is_owner, operation_id=int(data["operation_id"]), **common)
        except PaymentConflict as error:
            raise confirm.ConflictError(str(error), say=f"{error}. Dime otra vez el abono y lo preparo de nuevo.") from error
        return {"payment": True, "corrected": proposal.action == ACTION_CORRECT, "payment_id": written.payment_id, "operation_id": written.operation_id,
                "client": written.client, "destination": written.destination, "amount": str(common["amount"]), "currency": written.currency, "balance": str(written.balance),
                "before_amount": None if written.before_amount is None else str(written.before_amount)}
    return execute


def done(result: dict, *, already: bool) -> dict:
    """What a confirmed payment proposal says."""
    kind = ResultType.PAYMENT_CORRECTED if result.get("corrected") else ResultType.PAYMENT_LOGGED
    fields = {key: result[key] for key in ("client", "destination", "amount", "currency", "balance")}
    if result.get("corrected"):
        fields["before_amount"] = result["before_amount"]
    return with_focus(_say(kind, already=already, **fields), result.get("operation_id"))


def correct_proposal(conn, user: User, proposal: confirm.Proposal) -> dict:
    """`Corregir` on a payment summary: the proposal is set aside (nothing is written) and the person is asked what is wrong; the answer is read together with the original message."""
    tenant_id, person = user["tenant_id"], user["salesperson_id"]
    confirm.discard(conn, tenant_id, person, proposal.id)
    subject = {"flow": FLOW, "purpose": "fix", "operation_id": proposal.data["operation_id"], "text": proposal.data.get("source_text", ""), "note": "Va, la corrijo."}
    _, messages = afd.open_question(conn, tenant_id, person, QuestionKind.FIX_WHAT, subject, [], operation_id=int(proposal.data["operation_id"]))
    return with_focus(_ask(messages), int(proposal.data["operation_id"]))


# ---- the way back in: an answered question ----

def answer(conn, adapter: llm.ProviderAdapter, user: User, outcome: AnswerOutcome, *, today: date) -> dict:
    """What an answered question leads to. A chosen id comes from the options WE stored, never from the person's words; a typed answer is read together with the original message."""
    subject, chosen = outcome.subject, outcome.answer
    purpose = subject.get("purpose")
    if purpose == "payment_sale":
        return sale_step(conn, adapter, user, int(chosen["value"]), subject["text"], today=today)
    if purpose in ("data", "fix"):
        joined = f"{subject['text']}. {'Corrección: ' if purpose == 'fix' else ''}{chosen['text']}"
        return sale_step(conn, adapter, user, int(subject["operation_id"]), joined, today=today)
    if purpose == "payment_which":
        sale = load_sale(conn, user["tenant_id"], int(subject["operation_id"]))
        payment = next((p for p in active_payments(conn, user["tenant_id"], int(subject["operation_id"])) if p.id == int(chosen["value"])), None)
        if sale is None or payment is None:
            return _say(ResultType.NOT_FOUND)
        said = subject["intent"]
        intent = PaymentIntent("correct", None if said["amount"] is None else Decimal(said["amount"]), said["currency"],
                               date.fromisoformat(said["pay_date"]) if said["pay_date"] else None, None if said["equivalent"] is None else Decimal(said["equivalent"]))
        return propose_correction(conn, user, sale, payment, intent, subject["text"], today=today)
    raise ValueError(f"a {FLOW} question with no known purpose: {subject}")


# ---- the graph ----

def make_payments(get_conn, adapter: llm.ProviderAdapter):
    """The (uncompiled) `StateGraph` of the subgraph. The connection is never in the state."""
    from langgraph.graph import END, START, StateGraph

    from staff_bot_v2.register_flow import local_today

    def pay(state: State) -> dict:
        text = (state.get("context") or {}).get("queued_text") or state["input"].get("text", "")
        files = state["input"].get("files") or []
        try:
            update = pay_step(get_conn(), adapter, state["user"], text, reference=state.get("operation_reference"), focus=in_focus(get_conn(), state["user"], state),
                              today=local_today(state))
        except (spend.BudgetExceeded, spend.ProviderCapError) as error:
            control = dict(state.get("control") or {})
            control["errors"] = [*control.get("errors", []), f"payments: {type(error).__name__}"]
            return {**_say(ResultType.NOT_AVAILABLE), "control": control}
        if files:  # PAG-04 is not built: said, never silently dropped
            note = wording.text_messages(PROOF_NOT_LINKED)
            update["output"] = [*(update.get("output") or []), *[m.model_dump() for m in note]]
        return update

    graph = StateGraph(State)
    graph.add_node("pay", pay)
    graph.add_edge(START, "pay")
    graph.add_edge("pay", END)
    return graph


__all__ = ["ACTIONS", "FLOW", "answer", "correct_proposal", "done", "make_payments", "payment_executor", "pay_step"]
