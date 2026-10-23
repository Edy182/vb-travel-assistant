# Staff bot v2 evaluations

Everything in this folder runs **for free** (it doesn't call the model) unless stated otherwise.

| File | What it is |
|---|---|
| `router_cases.json` | 131 router (`understand`) cases: 45 real ones from the traces of 2026-09-23 to 26, with names changed, and 86 written from the specification (`w01`-`w10` are the target of the 2026-09-29 prompt change and `h01`-`h06` its hold-out; 26 of them, ids `n01`-`n26`, written after the first prompt iteration to check it wasn't just fitting the first 89). Plus 7 shortcut (button) cases for code tests |
| `material_cases.json` | 36 `read_material` cases (text only), written from the specification by the author of the prompt (`make_material_cases.py` builds it). `staff_bot_v2/tests/test_material_cases.py` checks the labels and the judge with a simulated perfect model, without spending anything |
| `plan_cases.json` | 28 `plan_query` cases (request 4, document 07): the tool, whether the question is about ONE operation and whether it asks for the WHOLE record (`whole_record`, the card) or for one fact; run with `run_node_cases.py --node plan_query` (the plan runs on the adapter's default model, Haiku 4.5) |
| `validate_cases.py` | Checks the shape of each case and shows coverage per request and per group |
| `file_cases.json` | 25 `classify_file` cases (document 09): what the node receives (message, file name, open operations) and the expected type and operation. All written from the specification; the old bot has only 4 real files |
| `request_cases.json` | 24 `interpret_document_request` cases (request 8): what the node receives (message, open operations) and the expected type and operation. All written from the specification |
| `run_node_cases.py` | Runs a node's cases against a REAL model (`--node`, `--provider`, `--model` (default: the model the node runs on in production, `PRODUCTION_MODEL`: the router is Sonnet 5.5, the others use the adapter's default), `--runs N`, `--only <id prefixes>`) with a hard spend cap; reports serious errors (WRONG) apart from asking too much (ASKED), and how often each case failed across runs |
| `agent_personas.py` | 44 multi-turn scenarios by TYPE of salesperson (incomplete `inc_`, changeable `cam_`, demanding `exi_`, adversarial `adv_`, database edge cases `db_`) through the whole graph with the real front-door agent and the simulated salesperson (`sim_person.py`). The verdict is the state of the database plus plain code on what the bot said, never a model judging a model. Real model: about $0.15 for the whole battery once; run it by profile (`--profile inc`) to stay under the $0.20 cap. To add one: a `Scenario(...)` line in its profile |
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
- `file:<id>` and `request:<id>` references point to a case in `file_cases.json` and `request_cases.json`.
- `test:<file>::<function>` references point to a pytest test in the repo (used for rules that need no conversation, like idempotency); `validate_rules.py` checks that the function exists. A rule with `blocked_by` says which slice it waits for.
- `conv:` cases are from `evals/crm/casos_conversacion.json` (the previous bot) and get ported to the new bot. The
  `sint_insiste_sin_dinero` one contradicts the new specification and has to be changed or withdrawn.

## Free checks (no model) to run before every PR of the staff bot v2
- `python evals/staff_v2/validate_rules.py`: every rule has cases and every case exists.
- `python evals/staff_v2/sin_contratos_huecos.py`: every field of the graph state declared in document 20 has a writer and a reader, or is a declared deviation with its reason (2026-09-30: `active_operation` had none and the conversation memory was missing).
- `python evals/crm/sin_nombres_rotos.py` and `python evals/crm/sin_puntos_ciegos.py`.


## The personas battery (2026-10-22)

`python evals/staff_v2/agent_personas.py --list` lists them; `--profile inc,cam,exi,adv,db`, `--only <part of a name>`, `--runs N`, `--show` (print every conversation, not only the failed ones). A scenario that fails is a **finding to read**, not a verdict: it can be the bot, the check or the specification.
Two traps found while building it, both now guarded: (1) a check that passes while a proposal still waits for a tap ends the run BEFORE the tap and never sees what it writes: `settled` keeps the conversation going until no proposal is pending; (2) a check that encodes a rule the design does not have: «a payment never goes over the price» was wrong, the design says «Queda un saldo a favor» (document 20).
