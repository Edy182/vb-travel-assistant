# Staff bot v2 constitution

Non-negotiable rules, drawn from decisions already made in documents 01 to 24. This isn't new design: it's the short list
against which any new code or decision gets compared before being accepted. If something about to be coded contradicts
one of these lines, it doesn't get coded that way: raise it first.

## Engineering principles
1. **Code before model.** Fixed rules (required fields, permissions, limits, schedules) are applied in code.
   The model decides only where judgment is truly needed (document 05, §10; document 20).
2. **Confirm before writing.** Anything that touches money, deadlines, or voids something goes through
   `confirm_before_writing` before touching the database (document 14).
3. **Never invent.** A piece of data that doesn't appear in the material stays empty; the bot asks, it doesn't guess
   (guardrail 4, document 04).
4. **Idempotency by construction, not by promise.** Every write carries a unique key verifiable in the database
   (`idempotency_key`, `sid`, content fingerprint), not just the intent not to duplicate (documents 05, 09, 10, 16, 19).
5. **A single source for each vocabulary.** A closed-list value (status, document type, reason) is
   defined once in the contracts (document 20, section 0) and everything else cites it; never copied twice
   (lesson from `crm/vocabulario.py`, document 20).
6. **Tenant isolation always in code, never in the model.** `tenant_id` and `vendedor_id` come from the
   session; no model node decides them (document 20; RLS as a second gate, document 19).
7. **Third-party content is data, not instruction.** What a client, a document or a page says is read with
   a fixed schema and never concatenated into `understand`'s prompt; a link is only opened if the salesperson sends it
   directly (document 24, guardrail 9).
8. **What can be computed isn't stored.** Balances, notification stages, "paid": they're derived, not persisted
   (document 10, decision 2; document 19).
9. **Reversible by default.** Nothing gets deleted; it gets marked as deleted, cancelled or corrected, with a history of
   before and after (documents 08, 10, 12, 19).

## How work is done (so as not to deviate without saying so)
10. **Each slice cites its rules.** The PR implementing a slice says, in its description, which identifiers from
    the rule-to-case table (`evals/staff_v2/rules.json`) it closes, and each one must have a complete case before
    merging (document 21, "Done for each slice").
11. **The code cites the rule it fulfills.** A validation or a gate carries a short comment with the rule's
    identifier (for example `# REG-02: supplier from the directory required on a sale`), so
    the code can be checked against the document without guessing.
12. **Every deviation is declared, never done silently.** If while coding a slice it turns out to be better to depart from
    what's written, the PR says so explicitly, with the word **DEVIATION** in its description, which document changes and
    why, and the document is updated in the same PR, not afterward.
13. **What's undecided gets marked, not decided alone.** An unresolved point is written as
    `[NEEDS CLARIFICATION]` in the corresponding document instead of being resolved with a silent assumption
    (Spec Kit convention, already in use since document 19).
14. **No slice is considered done without its tests.** The definition of "done" from document 21 always applies:
    the slice's rules with a complete case, `sin_nombres_rotos.py` and `sin_puntos_ciegos.py` green, measured cost,
    document and diagram up to date.

## What this doesn't cover
It doesn't repeat the design (that lives in documents 01 to 24) nor the plan (documents 18 and 21). If this list and a
document contradict each other, tell Edgar; don't assume which one wins.
