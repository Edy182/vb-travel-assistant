# Staff bot v2 evaluations

Everything in this folder runs **for free** (it doesn't call the model) unless stated otherwise.

| File | What it is |
|---|---|
| `router_cases.json` | 89 router (`understand`) cases: 45 real ones from the traces of 2026-09-23 to 26, with names changed, and 44 written from the specification. Plus 7 shortcut (button) cases for code tests |
| `validate_cases.py` | Checks the shape of each case and shows coverage per request and per group |
| `rules.json` | Rule-to-case table: each confirmed rule from `docs/staff-bot/` with the cases that exercise it |
| `validate_rules.py` | Checks that every cited case exists and lists the rules with NO CASE, the partial ones and the conflicts |

```
python evals/staff_v2/validate_cases.py
python evals/staff_v2/validate_rules.py
```

## Rules of the set
- **Real cases are anonymized** before they go in: client names, phone numbers, links and file names. The original data
  lives only in `respaldo_*/`, which git ignores (it contains real client data; it is not pushed or pasted into chats).
- **A new case cites its rule** in `rules.json`. A new or changed rule without a case shows up as NO CASE.
- **The labels of the written cases are Claude's proposal;** so are the real ones'. Edgar and Gisela review them.
- `decision` in a case records a specification decision made on seeing it; `partial` in a rule says what it lacks.
- Message texts and the bot's own past messages inside the cases stay in Spanish: they are test data (what
  salespeople write and what the bot says to them).
- Rule ids (`REG-01`, `PAG-09`...) are opaque labels kept from the original numbering; the prefix isn't a word.
- `test:<file>::<function>` references point to a pytest test in the repo (used for rules that need no conversation, like idempotency); `validate_rules.py` checks that the function exists. A rule with `blocked_by` says which slice it waits for.
- `conv:` cases are from `evals/crm/casos_conversacion.json` (the previous bot) and get ported to the new bot. The
  `sint_insiste_sin_dinero` one contradicts the new specification and has to be changed or withdrawn.
