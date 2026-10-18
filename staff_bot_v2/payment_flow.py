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
- **Permission**: anyone of the franchise may log or correct a payment (decided by Edgar, 2026-09-30; document 10 was silent).
- **A proof sent with the payment (PAG-04)** is kept as a PENDING document while the summary waits (so it survives the question that may come first) and is attached to the payment in
  the transaction that writes it, only when the person confirms (document 10, decision 5). Discarding deletes it. One that expires unconfirmed stays an unowned file: declared, not cleaned yet.
  The same file already in that sale is said and not saved twice.
- **`interpret_payment` also reads the action (log, correct, delete) and a "paid the whole balance" flag** (extensions of sheet 11, see that node).

Uses `langgraph` (the graph) and our own adapter for the model (no LangChain).
"""
from __future__ import annotations

import dataclasses
from datetime import date
from decimal import Decimal

from staff_bot_v2 import permissions
from staff_bot_v2 import confirm, llm, payment_agent, spend, wording
from staff_bot_v2.contracts import DocumentType, ResultType, State, User
from staff_bot_v2.documents import MAX_FILE_BYTES, compute_fingerprint, validate_file
from staff_bot_v2.focus import in_focus, with_focus
from staff_bot_v2.nodes.check_duplicate import check_duplicate
from staff_bot_v2.nodes.save_document import save_document
from staff_bot_v2.nodes import ask_for_data as afd
from staff_bot_v2.nodes.ask_for_data import AnswerOutcome, Option, QuestionKind
from staff_bot_v2.nodes.interpret_payment import PaymentIntent, interpret_payment
from staff_bot_v2.nodes.payment_tools import (PaymentConflict, PaymentRow, SaleForPayment, active_payments, attach_proof, correct_payment, find_identical_payment,
                                              find_operations, load_sale, money, recent_sales, record_payment)
from staff_bot_v2.nodes.find_operation import folio_in
from staff_bot_v2.summaries import format_date, format_money, payment_summary

FLOW = "payments"
PAYMENT_REQUEST = 9
ACTION_LOG = "log_payment"
ACTION_CORRECT = "correct_payment"
ACTIONS = (ACTION_LOG, ACTION_CORRECT)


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
    folio = f" · referencia {match.folio}" if match.folio else ""
    return Option(str(match.id), match.client, f"{match.destination}{folio}{kind}")


def _ask_which_sale(conn, user: User, matches, text: str, proof: dict | None = None, storage=None) -> dict:
    """The file, if any, must survive until the answer (it is on disk only during this turn): it is kept as a pending document and its id rides in the question. Which sale it
    belongs to is not known yet, so the same-file-in-the-sale check waits for the choice."""
    subject = {"flow": FLOW, "purpose": "payment_sale", "text": text, "proof": _keep(conn, storage, user, None, proof)}
    _, messages = afd.open_question(conn, user["tenant_id"], user["salesperson_id"], QuestionKind.WHICH_OPERATION, subject, [_option(m) for m in matches])
    return _ask(messages)


def pay_step(conn, adapter: llm.ProviderAdapter, user: User, text: str, *, reference: str | None, focus: tuple[int, str, str] | None, today: date, storage=None,
             proof: dict | None = None, agent_adapter: llm.ProviderAdapter | None = None) -> dict:
    """From the message to: a proposal, or a question, or the reason nothing was done. The sale is the one the router named (every word must match), else the one in focus
    (the operation being talked about, document 20 section 1), else the person is asked among the latest sales."""
    tenant_id = user["tenant_id"]
    folio = folio_in(reference) or folio_in(text)             # "folio 3" names one operation, even when the router gave no reference (document 36)
    if reference or folio:
        matches = find_operations(conn, tenant_id, reference or "", text=text, only_person=permissions.only_person(user))
        if not matches:
            return _say(ResultType.NOT_FOUND, folio=folio)
        active = [m for m in matches if m.type == "sale" and m.status == "active"]
        chosen = matches[0] if len(matches) == 1 else active[0] if len(active) == 1 else None
        if chosen is None:
            return _ask_which_sale(conn, user, matches, text, proof, storage)
        return sale_step(conn, adapter, user, chosen.id, text, today=today, storage=storage, proof=proof, agent_adapter=agent_adapter)
    if focus:
        return sale_step(conn, adapter, user, focus[0], text, today=today, storage=storage, proof=proof, agent_adapter=agent_adapter)
    latest = recent_sales(conn, tenant_id, only_person=permissions.only_person(user))
    return _ask_which_sale(conn, user, latest, text, proof, storage) if latest else _say(ResultType.NOT_FOUND)


def _merge(prior: PaymentIntent, got: PaymentIntent) -> PaymentIntent:
    """What the person said in ANSWER, over what was already read. The flow keeps its path (`prior.action`: a correction stays a correction, a new payment a new payment), and what the answer
    does not say stays as it was. Only a request to delete is taken from the answer: it is said, not applied."""
    if got.action == "delete":
        return got
    amount = got.amount if got.amount is not None else prior.amount
    return PaymentIntent(prior.action, amount, got.currency or prior.currency, got.pay_date or prior.pay_date, got.equivalent if got.equivalent is not None else prior.equivalent,
                         settles_balance=got.settles_balance or (prior.settles_balance and got.amount is None), refers_to_date=got.refers_to_date or prior.refers_to_date,
                         relative=got.relative or (prior.relative and got.amount is None), scope=got.scope or prior.scope)


def sale_step(conn, adapter: llm.ProviderAdapter, user: User, operation_id: int, text: str, *, today: date, storage=None, proof: dict | None = None,
              payment_id: int | None = None, prior: PaymentIntent | None = None, answer: str | None = None, asked: str | None = None,
              agent_adapter: llm.ProviderAdapter | None = None) -> dict:
    """The sale is known: validate it (PAG-05), read what the person said about the payment, and go on.

    A flow that CONTINUES fills slots, it does not read again: `prior` is what the question was opened with (the first reading, or the proposal being corrected), `answer` is what the person
    said in reply and `asked` the question; the answer is read ALONE and merged over `prior`, which keeps the path (log or correct). Reading the first message and the answer together, as
    this did before, failed four times in real chats (2026-10-01 and 02): "Julian abono 15 mil" + Corregir + "Fueron 25 mil" was read as a correction of a payment already recorded; the
    answer "35 mil" was read as relative again because "quítale 2 mil" was still in the text. `payment_id` is the payment a correction is about (a Corregir on its summary, or a question about
    its data): it is not asked again."""
    sale = load_sale(conn, user["tenant_id"], operation_id)
    if sale is None:
        return _say(ResultType.NOT_FOUND)
    if sale.type != "sale":
        return with_focus(_not_done("esa es una cotización, no una venta. Conviértela en venta primero y ahí apunto los abonos."), sale.id)
    if sale.status != "active":
        return with_focus(_not_done("esa venta está cancelada y no acepta abonos."), sale.id)
    agent_read = None
    try:
        if payment_agent.enabled():   # EXPERIMENT (PAYMENT_AGENT, document 10): the agent reads, and may ask or reply in its own words
            agent_read = payment_agent.agent_read(conn, user["tenant_id"], agent_adapter or adapter, message_text=text if answer is None else answer, sale_currency=sale.currency,
                                                  balance=sale.balance, today=today, salesperson_id=user["salesperson_id"], asked=asked)
            if agent_read.intent is None and not agent_read.ask and not agent_read.say:
                return _say(ResultType.UNCLEAR)   # it read nothing and said nothing: never guess a payment
            intent = agent_read.intent or PaymentIntent(prior.action if prior else "log")
        else:
            intent = interpret_payment(conn, user["tenant_id"], adapter, message_text=text if answer is None else answer, sale_currency=sale.currency, balance=sale.balance, today=today,
                                       salesperson_id=user["salesperson_id"], asked=asked)
    except llm.InvalidOutputError:
        return _say(ResultType.UNCLEAR)  # never guess a payment
    if agent_read is not None and agent_read.say:   # its own words: nothing is recorded; in the middle of a question the same question stays open after them
        if prior is None:
            return with_focus(_say(ResultType.GENERAL_ANSWER, text=agent_read.say), sale.id)
        return _ask_data(conn, user, sale, text, prior, ["amount"], None, extra={"ask": f"{agent_read.say} {asked}", "payment_id": payment_id}, storage=storage, proof=proof)
    if prior is not None:
        intent = _merge(prior, intent)
    if agent_read is not None and agent_read.ask:   # its question, stored like every payment question: the answer is read alone with it in front, over what was already read
        return _ask_data(conn, user, sale, text, intent, ["amount"], None, extra={"ask": agent_read.ask, "payment_id": payment_id}, storage=storage, proof=proof)
    if intent.action == "correct" and intent.relative:   # "quítale 2 mil": the new amount is not 2 mil; the final value is asked, never computed
        return _ask_data(conn, user, sale, text, intent, ["amount"], None,
                         extra={"lead": f"Corrijo un abono de la venta de {sale.client}.", "ask": "¿Cuál es el monto correcto del abono? Dime el valor final, no cuánto quitar o poner.", "payment_id": payment_id},
                         storage=storage, proof=proof)
    if intent.action == "delete":
        return with_focus(_not_done("no borro abonos por aquí para que quede el historial. Sí puedo corregir el monto o la fecha."), sale.id)
    if intent.action == "correct":
        known = next((p for p in active_payments(conn, user["tenant_id"], sale.id) if p.id == payment_id), None) if payment_id else None
        if known is not None and (intent.amount is not None or intent.pay_date is not None):
            return propose_correction(conn, user, sale, known, intent, text, today=today, storage=storage, proof=proof)
        return correction_step(conn, user, sale, intent, text, today=today, storage=storage, proof=proof, payment_id=payment_id)
    return log_step(conn, user, sale, intent, text, today=today, storage=storage, proof=proof)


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


def _ask_data(conn, user: User, sale: SaleForPayment, text: str, intent: PaymentIntent, needs: list[str], other_currency: str | None, *, extra: dict | None = None, storage=None,
              proof: dict | None = None) -> dict:
    """The question rides with the reading so far (`intent`): the answer is read alone and fills what is missing (`sale_step`, `prior`)."""
    subject = {"flow": FLOW, "purpose": "data", "operation_id": sale.id, "text": text, "lead": f"Abono a la venta de {sale.client}.", "ask": _needs_phrase(needs, sale, other_currency),
               "proof": _keep(conn, storage, user, sale.id, proof), "intent": _intent_to_row(intent), **(extra or {})}
    _, messages = afd.open_question(conn, user["tenant_id"], user["salesperson_id"], QuestionKind.PAYMENT_DATA, subject, [], operation_id=sale.id)
    return with_focus(_ask(messages), sale.id)


def _payment_date(intent: PaymentIntent, today: date) -> tuple[date, list[str]]:
    """PAG-03: today when none was said; one in the future is not a payment made, so it is asked again."""
    when = intent.pay_date or today
    return (when, []) if when <= today else (today, ["date"])


def log_step(conn, user: User, sale: SaleForPayment, intent: PaymentIntent, text: str, *, today: date, storage=None, proof: dict | None = None) -> dict:
    if intent.settles_balance and sale.balance <= 0:
        return with_focus(_not_done("esa venta ya está liquidada: no tiene saldo pendiente."), sale.id)
    if sale.balance <= 0 and not intent.settles_balance and intent.amount is not None and intent.currency not in (None, sale.currency) and intent.equivalent is None \
            and active_payments(conn, user["tenant_id"], sale.id):
        # A sale with nothing left to pay does not take a NEW payment: an amount in another currency is the pesos (or whatever) that a payment already recorded was REALLY paid in («lo de Javier
        # fue en pesos, 280,000»; Edgar, 2026-10-04). It is the correction of that payment, which keeps the dollars it covered; with several payments the person is asked which one.
        return correction_step(conn, user, sale, dataclasses.replace(intent, action=ACTION_CORRECT), text, today=today, storage=storage, proof=proof)
    amount, original_amount, original_currency, needs = _amounts(intent, sale)
    pay_date, date_needs = _payment_date(intent, today)
    needs = [*needs, *date_needs]
    if needs:
        return _ask_data(conn, user, sale, text, intent, needs, original_currency or intent.currency, storage=storage, proof=proof)
    return _propose(conn, user, sale, ACTION_LOG, amount=amount, original_amount=original_amount, original_currency=original_currency, pay_date=pay_date, text=text,
                    storage=storage, proof=proof)


def start_settling(conn, user: User, operation_id: int, *, today: date) -> dict:
    """The sale was registered saying it is already fully paid: the payment of the whole balance is PROPOSED, dated today, with Confirmar / Corregir / Descartar like any other (the person fixes the date with Corregir).
    Nothing is recorded without the tap: a payment is never deduced from a phrase."""
    sale = load_sale(conn, user["tenant_id"], operation_id)
    if sale is None or sale.type != "sale" or sale.status != "active":
        return _say(ResultType.NOT_FOUND)
    return log_step(conn, user, sale, PaymentIntent(ACTION_LOG, settles_balance=True), "", today=today)


def start_log(conn, user: User, operation_id: int, *, today: date) -> dict:
    """"Apuntar abono" on a payment notice (document 17): no model, the button already says what the person wants. The sale is validated like any other (PAG-05) and the amount is asked."""
    sale = load_sale(conn, user["tenant_id"], operation_id)
    if sale is None:
        return _say(ResultType.NOT_FOUND)
    if sale.type != "sale" or sale.status != "active":
        return with_focus(_not_done("esa venta ya no acepta abonos."), sale.id)
    return log_step(conn, user, sale, PaymentIntent(ACTION_LOG), "", today=today)


# ---- correcting (PAG-08) ----

def _payment_label(payment: PaymentRow) -> Option:
    return Option(str(payment.id), format_money(payment.amount, payment.currency), format_date(payment.date))


def _intent_to_row(intent: PaymentIntent) -> dict:
    return {"action": intent.action, "amount": None if intent.amount is None else str(intent.amount), "currency": intent.currency, "pay_date": intent.pay_date.isoformat() if intent.pay_date else None,
            "equivalent": None if intent.equivalent is None else str(intent.equivalent), "refers_to_date": intent.refers_to_date.isoformat() if intent.refers_to_date else None,
            "settles_balance": intent.settles_balance, "relative": intent.relative, "scope": intent.scope}


def _intent_from_row(row: dict, **override) -> PaymentIntent:
    """The reading a question was opened with, as it was (a question stored before a field existed reads it as empty)."""
    intent = PaymentIntent(row.get("action", "correct"), None if row["amount"] is None else Decimal(row["amount"]), row["currency"],
                           date.fromisoformat(row["pay_date"]) if row["pay_date"] else None, None if row["equivalent"] is None else Decimal(row["equivalent"]),
                           settles_balance=bool(row.get("settles_balance")), refers_to_date=date.fromisoformat(row["refers_to_date"]) if row.get("refers_to_date") else None,
                           relative=bool(row.get("relative")), scope=row.get("scope"))
    return dataclasses.replace(intent, **override)


def correction_step(conn, user: User, sale: SaleForPayment, intent: PaymentIntent, text: str, *, today: date, storage=None, proof: dict | None = None,
                    payment_id: int | None = None) -> dict:
    payments = active_payments(conn, user["tenant_id"], sale.id)
    if not payments:
        return with_focus(_not_done("esa venta no tiene abonos registrados."), sale.id)
    if intent.amount is None and intent.pay_date is None:
        return _ask_data(conn, user, sale, text, intent, ["amount"], None, extra={"lead": f"Corrijo un abono de la venta de {sale.client}.", "ask": "¿Cuál es el monto o la fecha correctos?", "payment_id": payment_id},
                         storage=storage, proof=proof)
    if len(payments) == 1:
        target = payments[0]
    else:  # which one: the one the person dated ("el de ayer") if exactly one has that date, else they are asked
        same_day = [p for p in payments if intent.refers_to_date and p.date == intent.refers_to_date]
        target = same_day[0] if len(same_day) == 1 else None
    if target is None and payment_id is None and intent.amount is not None and intent.pay_date is None:   # PAG-10: an amount that may be the total paid, not one payment's
        if intent.scope == "total":
            return total_step(conn, user, sale, payments, intent.amount, intent.currency, text, storage=storage, proof=proof)
        if intent.scope is None:
            subject = {"flow": FLOW, "purpose": "amount_scope", "operation_id": sale.id, "text": text, "client": sale.client, "amount": format_money(intent.amount, intent.currency or sale.currency),
                       "proof": _keep(conn, storage, user, sale.id, proof), "intent": _intent_to_row(intent)}
            _, messages = afd.open_question(conn, user["tenant_id"], user["salesperson_id"], QuestionKind.AMOUNT_SCOPE, subject,
                                            [Option("total", "El total pagado"), Option("payment", "Un abono")], operation_id=sale.id)
            return with_focus(_ask(messages), sale.id)
    if target is None:
        subject = {"flow": FLOW, "purpose": "payment_which", "operation_id": sale.id, "text": text, "client": sale.client, "proof": _keep(conn, storage, user, sale.id, proof),
                   "intent": {"amount": None if intent.amount is None else str(intent.amount), "currency": intent.currency,
                              "pay_date": intent.pay_date.isoformat() if intent.pay_date else None, "equivalent": None if intent.equivalent is None else str(intent.equivalent)}}
        _, messages = afd.open_question(conn, user["tenant_id"], user["salesperson_id"], QuestionKind.WHICH_PAYMENT, subject, [_payment_label(p) for p in payments[:5]],
                                        operation_id=sale.id)
        return with_focus(_ask(messages), sale.id)
    return propose_correction(conn, user, sale, target, intent, text, today=today, storage=storage, proof=proof)


def total_step(conn, user: User, sale: SaleForPayment, payments: list[PaymentRow], target: Decimal, currency: str | None, text: str, *, storage=None, proof: dict | None = None) -> dict:
    """PAG-10: "the total paid is X". The total is not stored, it is the sum of the payments, so it is reached by moving ONE payment (or adding one): the code computes the difference
    and the options show the result, the person chooses which one takes it, and what follows is the usual correction (or new payment) with its summary. Never a negative adjustment
    and never a payment chosen by the bot. The most recent payment comes first (the refunds of Stripe default to it)."""
    if currency and currency != sale.currency:
        return with_focus(_not_done(f"el total lo cuento en {sale.currency}. Dime el monto en esa moneda."), sale.id)
    current = sum((p.amount for p in payments), Decimal(0))
    target = money(target)
    change = target - current
    if change == 0:
        return with_focus(_not_done(f"los abonos de esa venta ya suman {format_money(current, sale.currency)}: no hay nada que cambiar."), sale.id)
    ordered = sorted(payments, key=lambda p: (p.date, p.id), reverse=True)
    short = lambda amount: format_money(amount, sale.currency).removesuffix(f" {sale.currency}")   # a button holds 20 characters: the currency is in the question
    options = [Option("new", f"Nuevo +{short(change)}", "abono nuevo por la diferencia")] if change > 0 else []
    options += [Option(str(p.id), f"{short(p.amount)} → {short(p.amount + change)}", format_date(p.date)) for p in ordered if p.amount + change > 0]
    if not options:
        return with_focus(_not_done(f"ningún abono alcanza para bajar el total hasta {format_money(target, sale.currency)}. Corrígelos uno por uno."), sale.id)
    subject = {"flow": FLOW, "purpose": "total_target", "operation_id": sale.id, "text": text, "client": sale.client, "current_amount": str(current), "change_amount": str(change),
               "current": format_money(current, sale.currency), "target": format_money(target, sale.currency), "change": format_money(abs(change), sale.currency),
               "raise": change > 0, "proof": _keep(conn, storage, user, sale.id, proof)}
    _, messages = afd.open_question(conn, user["tenant_id"], user["salesperson_id"], QuestionKind.WHICH_FOR_TOTAL, subject, options[:6], operation_id=sale.id)
    return with_focus(_ask(messages), sale.id)


def propose_correction(conn, user: User, sale: SaleForPayment, payment: PaymentRow, intent: PaymentIntent, text: str, *, today: date, storage=None,
                       proof: dict | None = None) -> dict:
    if intent.amount is not None:
        if intent.equivalent is None and intent.currency not in (None, sale.currency):
            # The payment being corrected already says how much of the sale it covered, so the pesos the person gives are what was REALLY paid and the dollars stay: asking «¿a cuántos USD equivale?» would
            # ask for what is already stored (Edgar, 2026-10-04). The summary shows the result and Corregir changes it if the dollars were not the same.
            intent = dataclasses.replace(intent, equivalent=payment.amount)
        amount, original_amount, original_currency, needs = _amounts(PaymentIntent("correct", intent.amount, intent.currency, None, intent.equivalent), sale)
    else:
        amount, original_amount, original_currency, needs = payment.amount, payment.original_amount, payment.original_currency, []
    pay_date, date_needs = (intent.pay_date, []) if intent.pay_date and intent.pay_date <= today else (payment.date, ["date"] if intent.pay_date else [])
    needs = [*needs, *date_needs]
    if needs:
        return _ask_data(conn, user, sale, text, intent, needs, original_currency or intent.currency, extra={"payment_id": payment.id}, storage=storage, proof=proof)
    if money(amount) == payment.amount and pay_date == payment.date and (None if original_amount is None else money(original_amount), original_currency) == (payment.original_amount, payment.original_currency):
        return with_focus(_not_done("ese abono ya está así: no hay nada que corregir."), sale.id)
    return _propose(conn, user, sale, ACTION_CORRECT, amount=amount, original_amount=original_amount, original_currency=original_currency, pay_date=pay_date, text=text,
                    payment=payment, storage=storage, proof=proof)


# ---- the proof of payment (PAG-04) ----

def _keep(conn, storage, user: User, sale_id: int | None, proof: dict | None) -> dict | None:
    """Turns the proof into something that survives this turn: a PENDING document (document 10, decision 5: linked to the payment only when confirmed) whose id rides in the
    proposal or the question, or a note that the sale already has that same file. A proof already kept is returned as it is. None if there is nothing to keep (or it cannot be kept)."""
    if not proof:
        return None
    if "document_id" in proof or "already" in proof:
        return proof
    file = proof["file"]
    with open(file["path"], "rb") as handle:
        content = handle.read(MAX_FILE_BYTES + 1)
    if storage is None or not validate_file(file["mime"], content).ok:
        return None
    if sale_id is not None and check_duplicate(conn, user["tenant_id"], sale_id, compute_fingerprint(content)) is not None:
        return {"already": True, "name": file["name"]}
    saved = save_document(conn, storage, user["tenant_id"], operation_id=None, doc_type=DocumentType.PAYMENT_PROOF, file_name=file["name"], uploaded_by=user["salesperson_id"],
                          content=content, mime=file["mime"])
    return {"document_id": saved.id, "name": file["name"]} if saved.status == "pending" else None


def drop_proof(conn, storage, tenant_id: int, proposal: confirm.Proposal) -> None:
    """A discarded proposal leaves no file behind: the pending copy is deleted with its object."""
    document_id = proposal.data.get("document_id")
    if not document_id:
        return
    with conn.cursor() as cur:
        cur.execute("DELETE FROM documents WHERE id = %s AND tenant_id = %s AND status = 'pending' AND type = 'payment_proof' RETURNING storage_key", (document_id, tenant_id))
        row = cur.fetchone()
    conn.commit()
    if row and row[0] and storage is not None:
        storage.delete(tenant_id, row[0])


# ---- the proposal ----

def _propose(conn, user: User, sale: SaleForPayment, action: str, *, amount: Decimal, original_amount: Decimal | None, original_currency: str | None, pay_date: date,
             text: str, payment: PaymentRow | None = None, storage=None, proof: dict | None = None) -> dict:
    tenant_id, person = user["tenant_id"], user["salesperson_id"]
    balance_after = sale.balance + (payment.amount if payment else Decimal(0)) - money(amount)   # a correction gives the old amount back first
    identical = None
    if payment is None:
        same = find_identical_payment(conn, tenant_id, sale.id, amount, pay_date)
        identical = {"amount": same.amount, "date": same.date} if same else None   # PAG-07: a question, not a block
    kept = _keep(conn, storage, user, sale.id, proof) or {}
    data = {"operation_id": sale.id, "amount": str(money(amount)), "original_amount": None if original_amount is None else str(money(original_amount)),
            "original_currency": original_currency, "date": pay_date.isoformat(), "source_text": text[-500:], "document_id": kept.get("document_id"), "proof_name": kept.get("name")}
    before = {"operation_id": sale.id, "balance": str(money(sale.balance))}
    if payment:
        data["payment_id"] = payment.id
        before.update(payment_id=payment.id, amount=str(payment.amount), date=payment.date.isoformat())
    proposal = confirm.create_proposal(conn, tenant_id, person, action, data, version_read=sale.version, before=before)
    summary = payment_summary(client=sale.client, destination=sale.destination, folio=sale.folio, currency=sale.currency, amount=money(amount), pay_date=pay_date,
                              balance_after=balance_after, original_amount=original_amount, original_currency=original_currency,
                              before={"amount": payment.amount, "date": payment.date} if payment else None, identical=identical,
                              proof=kept.get("name") if kept.get("document_id") else None, proof_already=bool(kept.get("already")))
    return with_focus(_ask(confirm.proposal_messages(proposal.id, summary)), sale.id)


def payment_executor(tenant_id: int, salesperson_id: int):
    """The `execute` for `confirm.confirm`, for the payment actions: writes WITHOUT committing (`confirm` commits together with marking the proposal executed)."""
    def execute(conn, proposal: confirm.Proposal) -> dict:
        data = proposal.data
        common = dict(amount=Decimal(data["amount"]), original_amount=None if data.get("original_amount") is None else Decimal(data["original_amount"]),
                      original_currency=data.get("original_currency"), pay_date=date.fromisoformat(data["date"]), idempotency_key=f"proposal:{proposal.id}",
                      version_read=proposal.version_read, proposal_id=proposal.id, commit=False)
        try:
            if proposal.action == ACTION_CORRECT:
                written = correct_payment(conn, tenant_id, salesperson_id, payment_id=int(data["payment_id"]), **common)
            else:
                written = record_payment(conn, tenant_id, salesperson_id, operation_id=int(data["operation_id"]), **common)
            proof = False
            if data.get("document_id") and not written.already:  # PAG-04: the proof is linked only now, in the same transaction
                with conn.cursor() as cur:
                    proof = attach_proof(cur, tenant_id, salesperson_id, int(data["document_id"]), written.operation_id, written.payment_id)
        except PaymentConflict as error:
            raise confirm.ConflictError(str(error), say=f"{error}. Dime otra vez el abono y lo preparo de nuevo.") from error
        return {"payment": True, "corrected": proposal.action == ACTION_CORRECT, "payment_id": written.payment_id, "operation_id": written.operation_id,
                "client": written.client, "destination": written.destination, "amount": str(common["amount"]), "currency": written.currency, "balance": str(written.balance),
                "before_amount": None if written.before_amount is None else str(written.before_amount), "proof_saved": proof}
    return execute


def done(result: dict, *, already: bool) -> dict:
    """What a confirmed payment proposal says."""
    kind = ResultType.PAYMENT_CORRECTED if result.get("corrected") else ResultType.PAYMENT_LOGGED
    fields = {key: result[key] for key in ("client", "destination", "amount", "currency", "balance")} | {"proof_saved": bool(result.get("proof_saved"))}
    if result.get("corrected"):
        fields["before_amount"] = result["before_amount"]
    return with_focus(_say(kind, already=already, **fields), result.get("operation_id"))


FIX_ASK = "¿Qué quieres corregir? Dime el dato correcto, por ejemplo: «fueron 4,500» o «fue el 3 de octubre»."


def _intent_of(proposal: confirm.Proposal) -> PaymentIntent:
    """The payment a summary shows, as a reading: what `Corregir` starts from. Correcting the SUMMARY of a new payment is still a new payment."""
    data = proposal.data
    action = "correct" if proposal.action == ACTION_CORRECT else "log"
    day = date.fromisoformat(data["date"])
    if proposal.action == ACTION_CORRECT and day.isoformat() == (proposal.before or {}).get("date"):
        day = None   # the date of the payment being corrected is not something the person said: it stays as it is
    if data.get("original_amount") and data.get("original_currency"):   # it came in another currency: the amount said, its currency and what it is worth
        return PaymentIntent(action, Decimal(data["original_amount"]), data["original_currency"], day, Decimal(data["amount"]))
    return PaymentIntent(action, Decimal(data["amount"]), None, day)


def correct_proposal(conn, user: User, proposal: confirm.Proposal) -> dict:
    """`Corregir` on a payment summary: the proposal is set aside (nothing is written) and the person is asked what is wrong; the answer is read together with the original message."""
    tenant_id, person = user["tenant_id"], user["salesperson_id"]
    confirm.discard(conn, tenant_id, person, proposal.id)
    proof = {"document_id": proposal.data["document_id"], "name": proposal.data.get("proof_name")} if proposal.data.get("document_id") else None   # the proof goes on to the new proposal
    subject = {"flow": FLOW, "purpose": "fix", "operation_id": proposal.data["operation_id"], "text": proposal.data.get("source_text", ""), "note": "Va, la corrijo.", "proof": proof,
               "intent": _intent_to_row(_intent_of(proposal)), "payment_id": proposal.data.get("payment_id")}   # correcting the SUMMARY of a new payment is still a new payment
    _, messages = afd.open_question(conn, tenant_id, person, QuestionKind.FIX_WHAT, subject, [], operation_id=int(proposal.data["operation_id"]))
    return with_focus(_ask(messages), int(proposal.data["operation_id"]))


# ---- the way back in: an answered question ----

def _apply_total(conn, user: User, subject: dict, chosen: dict, *, today: date, storage=None, proof: dict | None = None) -> dict:
    """The person chose what takes the difference to the total. The payments are read again: if they are not what the question showed, nothing is proposed (the figures in the options
    would be wrong)."""
    sale = load_sale(conn, user["tenant_id"], int(subject["operation_id"]))
    if sale is None:
        return _say(ResultType.NOT_FOUND)
    payments = active_payments(conn, user["tenant_id"], sale.id)
    if str(sum((p.amount for p in payments), Decimal(0))) != subject["current_amount"]:
        return with_focus(_not_done("los abonos de esa venta cambiaron desde que te pregunté. Dime otra vez cuánto debe sumar el total."), sale.id)
    change = Decimal(subject["change_amount"])
    if chosen["value"] == "new":
        return _propose(conn, user, sale, ACTION_LOG, amount=change, original_amount=None, original_currency=None, pay_date=today, text=subject["text"], storage=storage, proof=proof)
    payment = next((p for p in payments if p.id == int(chosen["value"])), None)
    if payment is None or payment.amount + change <= 0:
        return _say(ResultType.NOT_FOUND)
    return propose_correction(conn, user, sale, payment, PaymentIntent("correct", payment.amount + change), subject["text"], today=today, storage=storage, proof=proof)


def answer(conn, adapter: llm.ProviderAdapter, user: User, outcome: AnswerOutcome, *, today: date, storage=None, agent_adapter: llm.ProviderAdapter | None = None) -> dict:
    """What an answered question leads to. A chosen id comes from the options WE stored, never from the person's words; a typed answer is read together with the original message."""
    subject, chosen = outcome.subject, outcome.answer
    purpose, proof = subject.get("purpose"), subject.get("proof")
    if purpose == "payment_sale":
        return sale_step(conn, adapter, user, int(chosen["value"]), subject["text"], today=today, storage=storage, proof=proof, agent_adapter=agent_adapter)
    if purpose in ("data", "fix"):   # the answer is read alone and fills the slots of what was already read: nothing is joined and read again
        if "intent" not in subject:   # a question stored before this existed (it lives 7 days): it cannot be continued, it is asked again
            return with_focus(_not_done("esa pregunta ya no está vigente. Dime otra vez el abono."), int(subject["operation_id"]))
        asked = subject["ask"] if purpose == "data" else FIX_ASK
        return sale_step(conn, adapter, user, int(subject["operation_id"]), subject["text"], today=today, storage=storage, proof=proof, payment_id=subject.get("payment_id"),
                         prior=_intent_from_row(subject["intent"]), answer=chosen["text"], asked=asked, agent_adapter=agent_adapter)
    if purpose == "amount_scope":
        sale = load_sale(conn, user["tenant_id"], int(subject["operation_id"]))
        if sale is None:
            return _say(ResultType.NOT_FOUND)
        intent = _intent_from_row(subject["intent"], scope=chosen["value"])
        return correction_step(conn, user, sale, intent, subject["text"], today=today, storage=storage, proof=proof)
    if purpose == "total_target":
        return _apply_total(conn, user, subject, chosen, today=today, storage=storage, proof=proof)
    if purpose == "payment_which":
        sale = load_sale(conn, user["tenant_id"], int(subject["operation_id"]))
        payment = next((p for p in active_payments(conn, user["tenant_id"], int(subject["operation_id"])) if p.id == int(chosen["value"])), None)
        if sale is None or payment is None:
            return _say(ResultType.NOT_FOUND)
        said = subject["intent"]
        intent = PaymentIntent("correct", None if said["amount"] is None else Decimal(said["amount"]), said["currency"],
                               date.fromisoformat(said["pay_date"]) if said["pay_date"] else None, None if said["equivalent"] is None else Decimal(said["equivalent"]))
        return propose_correction(conn, user, sale, payment, intent, subject["text"], today=today, storage=storage, proof=proof)
    raise ValueError(f"a {FLOW} question with no known purpose: {subject}")


# ---- the graph ----

def make_payments(get_conn, adapter: llm.ProviderAdapter, storage=None, agent_adapter: llm.ProviderAdapter | None = None):
    """The (uncompiled) `StateGraph` of the subgraph. The connection is never in the state."""
    from langgraph.graph import END, START, StateGraph

    from staff_bot_v2.register_flow import local_today

    def pay(state: State) -> dict:
        text = (state.get("context") or {}).get("queued_text") or state["input"].get("text", "")
        files = state["input"].get("files") or []
        proof, refused = {"file": files[0]} if files and files[0].get("path") else None, None   # one proof per payment; the others are said below
        if proof:  # a file that cannot be kept is said, never silently dropped
            with open(files[0]["path"], "rb") as handle:
                check = validate_file(files[0]["mime"], handle.read(MAX_FILE_BYTES + 1))
            if not check.ok:
                proof, refused = None, f"No guardé el comprobante: {wording.rejection_reason(check.rejection)}"
        try:
            update = pay_step(get_conn(), adapter, state["user"], text, reference=state.get("operation_reference"), focus=in_focus(get_conn(), state["user"], state),
                              today=local_today(state), storage=storage, proof=proof, agent_adapter=agent_adapter)
        except (spend.BudgetExceeded, spend.ProviderCapError) as error:
            control = dict(state.get("control") or {})
            control["errors"] = [*control.get("errors", []), f"payments: {type(error).__name__}"]
            return {**_say(ResultType.NOT_AVAILABLE), "control": control}
        notes = [refused] if refused else []
        if len(files) > 1:
            notes.append(f"Recibí {len(files)} archivos y solo tomé el primero como comprobante. Mándame los demás uno por uno.")
        for note in notes:
            update["output"] = [*(update.get("output") or []), *[m.model_dump() for m in wording.text_messages(note)]]
        return update

    graph = StateGraph(State)
    graph.add_node("pay", pay)
    graph.add_edge(START, "pay")
    graph.add_edge("pay", END)
    return graph


__all__ = ["ACTIONS", "FLOW", "answer", "correct_proposal", "done", "drop_proof", "make_payments", "payment_executor", "pay_step", "start_log"]
