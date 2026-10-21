# 52 — The commission a wholesaler paid, per sale (2026-10-21)

**Why.** The audit of 2026-10-21 (document 51, gap P1): the panel sums the commission the agency is EXPECTED to earn, but nobody records whether the wholesaler already paid it, so the agency cannot see what it is still owed. The commissions page says so itself («no registra si la comisión ya se cobró del mayorista»). Tern ([commission reconciliation](https://help.tern.travel/en/articles/9415229-tern-agency-commission-reconciliation)) and Travefy ([tracking commissions](https://travefy.com/blog-post/travel-agent-commission)) show expected, received and outstanding together; their pages are vendor documentation, not independently verified.

**Decision (Edgar, 2026-10-21): per sale, not per supplier statement.** Each sale has the commission it is expected to bring (`operations.commission`) and the receipts the wholesaler has paid for it. Reconciling a wholesaler's whole statement against many sales (what Tern does) is a larger product and is not built; this model is its first step and does not block it (a statement would write several receipts).

## The model

- **`commission_receipts`** (one row per payment received: amount, the sale's commission currency, the day received, a note, who recorded it, an optional idempotency key, `active` or `voided`) and the view **`active_commission_receipts`**. Append-only like the payments of a sale (document 10): a mistaken receipt is VOIDED, never edited, and everything that sums reads the view.
- **What is still to collect is not stored**: the commission minus the active receipts (document 19, decision 6: the balance of a sale is computed too).
- **Partial receipts are allowed** (a wholesaler may pay in two parts or less than expected); the received total can **never exceed the commission** (if a wholesaler paid more, the commission recorded was wrong: it is corrected first, and the message says so).
- **Rules (`nodes/commission_tools.py`)**: only an ACTIVE SALE with a commission has something to collect (a quote is not a commission yet, a cancelled sale stopped being one, a sale saved «sin dato» has no commission to compare); each person records the sales THEY registered and the franchise owner any (`can_change`); the day is not in the future; the sale is locked and the version the person saw is compared when it travels; the history says who recorded or voided what; a retry with the same key is the same receipt. Voiding is allowed whatever the sale's state is now (a sale cancelled after the wholesaler paid still needs its mistaken receipt corrected).

## The panel (`panel_commission.py`, routes in `panel_api.py`)

`GET` and `POST /api/crm/ventas/<id>/comisiones-cobradas` (list, record) and `DELETE /api/crm/comisiones-cobradas/<id>` (void). The form is the confirmation. A person sees the receipts of the sales they registered, and of all of them when the owner let them see the franchise's commissions (the same switch as the commission amounts, document 44); anything else is a 404. The sales list carries `comision_cobrada` and the monthly commissions carry `cobrada`, both removed for a person who may not see that commission (`mask_commissions`).

## Declared

- Per sale: no statement reconciliation, no «unclaimed commission», no split between agents.
- The commission is expected in the sale's own commission currency; there is no conversion of receipts.
- **Not built in this change:** the panel's screens (a «Cobrada / Por cobrar» column on the commissions page and a «Cobré la comisión» button in the sale's drawer) and the WhatsApp tool («Hotel Do ya me pagó la comisión de Norma»). They need this server side deployed first.
- No reminders to chase a wholesaler: the panel shows what is owed; whether and when to chase is the agency's.

## Measured

Free: `test_commission_receipts.py` (12: recorded, summed and in the history; never over the commission; wrong amount or future day writes nothing; quote, cancelled and no-commission sales refused; own sales and the owner; retry with the same key and a moved version; void and re-record; void after the sale was cancelled; another franchise unreachable; the panel records, lists, voids and the totals carry it; the panel's words and the stranger; the hidden totals) and the panel and isolation suites (76 passed). No model is involved. Full suite not run.
