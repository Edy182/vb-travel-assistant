# 42 — Isolation between franchises (2026-10-08)

**Why this document exists.** One bot, one WhatsApp number and one database serve every franchise. Edgar asked (2026-10-08) whether the security is enough that one franchise's information does not reach another. This is the answer written down: how isolation works today, how it compares with published practice, what an audit found and fixed, and what is still open. It is a floor, not a proof: it catches a missing filter or a forgotten ownership check; it does not rule out a logic error on a path nobody listed.

## 1. How isolation works today

1. **Who writes.** Twilio signs every request and a request without a valid signature is refused with 403 before anything is read (`webhook.py`, tests in `test_webhook.py`). The franchise comes from the sender's WHOLE phone number matched to a person: a Mexican number written any way (`+52 1`, `52`, ten digits) matches on its ten digits, any other country's only on all its digits; no match, or the same number in two franchises, means ignored and logged, never guessed (document 33). Until 2026-10-08 only the last ten digits were compared, so a foreign number with the same last ten digits (a US area code that is also a Mexican lada) would have been taken for that salesperson.
2. **The franchise never comes from the model.** `tenant_id` and `salesperson_id` come from the session; the model cannot name them (documents 20 and 24).
3. **A first wall in the code:** every SQL statement on a franchise table names `tenant_id`. Until now nothing enforced it; `test_tenant_isolation.py` now fails when a new statement lacks it.
4. **A second wall in the database, for the query tools only:** the reads of the query subgraph run as a `NOLOGIN NOBYPASSRLS` role with row-level security on `app.tenant_id`, set per transaction (`schema._create_reader_role`, `query_tools.as_reader`). Everything else (writes, the panel, the webhook, notices) relies on the first wall alone, because the application's role owns the tables and bypasses row security (document 19, adjustment 4).
5. **Panel:** the franchise comes from the signed session; documents are served by signed, expiring links; an administrator looking at another franchise can only look.
6. **Spend:** each franchise has its own daily and monthly AI budget (document 30), so one cannot exhaust another's.

## 2. Comparison with published practice

| Practice | Source | Ours | Status |
|---|---|---|---|
| Tenant context bound to a server-verified identity, never to a client-supplied id | [OWASP Multi-Tenant Security](https://cheatsheetseries.owasp.org/cheatsheets/Multi_Tenant_Security_Cheat_Sheet.html) | Twilio signature, then phone, then person, then franchise; panel session | Met |
| The agent's application layer adds the tenant to every call; the LLM does not supply it | [AWS, agentic AI multi-tenant](https://docs.aws.amazon.com/prescriptive-guidance/latest/agentic-ai-multitenant/enforcing-tenant-isolation.html), [OWASP LLM06](https://genai.owasp.org/llmrisk/llm062025-excessive-agency/) | Rule in document 20; tools take it from the session | Met |
| Least privilege for what the model's tools can do (SELECT-only, no open-ended tools); human approval for high-impact actions | OWASP LLM06 | Reader role with SELECT on nine tables; every write goes through a proposal the person confirms | Met |
| Row-level security on tenant tables, with a transaction-local tenant (`set_config(..., true)`) | OWASP Multi-Tenant; [PostgreSQL row security](https://www.postgresql.org/docs/current/ddl-rowsecurity.html) | Done for the reader role and nine tables; transaction-local | **Partial**: the application's own role bypasses it (section 4, gap 1) |
| Never serve tenant requests through a role that bypasses RLS | OWASP Multi-Tenant | The application role owns the tables | **Gap** |
| Test the authorization matrix: cross-tenant operations denied, same-tenant allowed | OWASP Multi-Tenant | 49 tests that mention another franchise, plus the matrix of section 3 | Met since today |
| Assert the request role has no `rolsuper` or `rolbypassrls`; check that the tenant setting does not survive on a pooled connection | OWASP Multi-Tenant | `test_the_reader_role_cannot_bypass_row_security_and_its_tenant_does_not_outlive_the_transaction` | Met since today |
| Compare the schema with `pg_policies` to find tables without a policy | OWASP Multi-Tenant | Not asserted | **Gap**, small |
| Background work keeps the tenant with the message; idempotency keys and dead letters scoped by tenant | OWASP Multi-Tenant | `inbox`/`outbox` carry `tenant_id`; idempotency keys are unique per `(tenant_id, key)` | Met |
| Cache keys include the tenant; files partitioned by tenant | OWASP Multi-Tenant | No data cache; every storage call refuses a key that does not start with the caller's franchise (`storage._check_key`); prompt caching covers only the static system block, matched by exact prefix | Met |
| Opaque, random identifiers to hinder enumeration (never a substitute for authorization) | OWASP Multi-Tenant | Sequential integers in URLs and tables | **Gap**, acceptable while every access is checked, which is what the tests now guard |
| Tenant context in audit events; alert on isolation control failures | OWASP Multi-Tenant | `history` and `llm_traces` carry `tenant_id`; no alert yet | Partial (the failure alerts are the next piece) |
| Per-tenant throttling against a noisy neighbour | AWS | Per-franchise AI budget; no request rate limit per franchise | Partial |

## 3. What the audit found and fixed (2026-10-08)

**Method.** (a) A scan of every SQL string of the code against the list of tables that have `tenant_id`; (b) a two-franchise test that calls forty tools as franchise A with the ids of franchise B and checks three things: B's rows are unchanged, nothing of B comes back, and no row of A ends up pointing at a row of B.

**Defects, both fixed in the tool itself (not only in its callers):**
1. `create_reminder` given an operation of another franchise stored the reminder and returned that operation's **client name and destination** through its join. The join now also matches the franchise, and the tool refuses an operation that is not the franchise's.
2. `open_question` stored a question pointing at another franchise's operation. It now refuses it. Both use `tenancy.require_own_operation`.

**Statements tightened** (they relied on an id validated earlier, now they also name the franchise): the six `UPDATE proposals` of `confirm.py`, the client-name read after a change (`change_tools`), `_status_of` (`save_document`) and the duplicate-phone check of a supplier's contacts.

**Statements left without the franchise on purpose** (13, each with its reason in `EXCEPTIONS` of the test): the inbox and outbox processing by ids this process just claimed, the "how long to wait" queries, the maintenance job that expires drafts, and the dynamic filters of the query tools (which build `tenant_id` into their WHERE and also run under row security).

**Tests added** (`staff_bot_v2/tests/test_tenant_isolation.py`): the static scan (a new statement without the franchise fails, and so does an exception that no longer applies), the reader-role check, and the two-franchise matrix. The whole fast suite passed (2939).

## 3b. Second round (2026-10-08, before the first franchise of a third party on Monday 2026-10-12)

1. **Composite foreign keys, done.** Every reference between franchise tables (`payments.operation_id` -> `operations.id` and 35 more, plus `outbox.operation_id`, which had no key at all) now also carries the franchise: `FOREIGN KEY (tenant_id, column) REFERENCES parent (tenant_id, id)`. The database itself refuses a row that points at another franchise, whatever the code does (the two defects of section 3 would have been impossible). Design choices:
   - Added `NOT VALID` first (it protects every new row without scanning the old ones) and then validated; **if an old row already crosses, the validation fails, it is logged, and the service still boots** (the key keeps protecting new rows). A migration that can stop a boot is not acceptable for a service that must answer on Monday.
   - `service check-references` is read-only and lists the rows that cross and the keys not yet validated.
   - `tests/test_tenant_references.py` compares the list with the database's own foreign keys (a new reference fails there until it is listed), checks that the database refuses the crossings, and that a boot over old crossing rows does not stop.
   - Rollback: `ALTER TABLE <child> DROP CONSTRAINT fk_tenant_<child>_<column>` for each key (the unique indexes `ux_<table>_tenant_id` are harmless and can stay). The plain foreign keys were never touched.
2. **Identity by the whole number**, section 1.
3. **`DEBUG_TOKEN` is still set on `staff-bot-web`.** `/debug/conversation` shows messages across franchises to whoever holds the token. It was meant to be removed after testing. With a third party's clients' messages in the database it should go (the panel's Monitor, behind a login, does the same for administrators). Decision for Edgar: remove it before Monday.

## 3c. Attack pass by the author (2026-10-08)

What was tried or reviewed, by what a third party's staff or an outsider could do. It is the author attacking his own work: it does not replace a person who is not the author (section 4).

**Held (reviewed or covered by a test):** a request without Twilio's valid signature (403 before anything is stored); a signed request replayed (idempotent by the message id); the number of one franchise's person written by another franchise (ignored); a foreign number with a Mexican person's last ten digits (section 3b); the matrix of section 3 (ids of another franchise through forty tools); the panel without a session (401 on every route), a session signed with another secret, a staff member calling owner routes, an owner calling platform-administrator routes; a forged or expired download link (404/410 that does not say whether the document exists); links the bot is asked to open (an allowlist of hosts, document 35, never "any URL"); login (a lock after repeated failures, scrypt hashes, the same work when the email is unknown, at least 8 characters); request sizes (1 MB for the webhook, 25 MB for a chat export); a form-encoded or text request against a JSON route (the routes read JSON only, so a cross-site form cannot change anything).

**Found and fixed:**
1. **The session cookie never had `SameSite`.** The code used `setdefault`, but Flask already has the key (as `None`), so the line did nothing; found by the test written to prove it. Assigned now. `Secure` is added when `PANEL_COOKIE_SECURE=1` (production), off by default so development over http and the tests keep working.
2. **A franchise was born with no AI spend cap** (`NULL` means no cap): a third party's staff, or a loop, could spend without limit and, with Anthropic's own cap reached, stop the bot for everyone. `create_franchise` now sets a daily and a monthly budget (`provision.DEFAULT_DAILY_BUDGET_USD` = 3, `DEFAULT_MONTHLY_BUDGET_USD` = 40, proposed by Claude against a measured $13-20 a month: about 5x a normal day), changeable per franchise in `tenants.presupuesto_*_usd`. Franchises that already exist keep what they have. Reaching the budget answers «no disponible» to that franchise only and alerts the administrator (document 43).

**Not testable without spending, and why it matters less than it looks:** whether a model can be talked into something by the text of a file, a link or a voice note. A model manipulated that way still cannot reach another franchise (the franchise is not its to name, section 1), cannot write without the person tapping Confirmar, and its spend is capped per franchise (above).

## 3d. Two references added without their key (found 2026-10-13, fixed the same day)

`test_tenant_references` was failing on master: `notifications.created_by` (the owner who sets a reminder for someone, 2026-10-12) and `operations.alternative_of` (the root quote of an alternative, 2026-10-09) were added as plain foreign keys, so the database would accept a reminder «set by» a person of another franchise or a quote that is an alternative of another franchise's quote. Both are now in `TENANT_REFERENCES` (composite key `(tenant_id, id)`, added NOT VALID at boot and validated), and the cross-franchise attempts of the test cover them. The code only offers people and quotes of the same franchise, so none should cross; this closes it at the database, and if an old row did cross, the boot logs it and `service check-references` lists it (it was not checked in production before this change). The cause was mine: both PRs were merged without running that test, which only the free suite of the area would have caught.

## 4. What is still open (decisions for Edgar)

1. **The application's role bypasses row security.** Practice says tenant requests should not use such a role. Moving every write and read to a role under row security means setting `app.tenant_id` on every transaction of every code path: a large change with its own risk. Proposal: not now, because the first wall is explicit, complete as far as the scan can tell, and guarded by tests; do it before franchises of other people with real data are onboarded in numbers (trigger proposed: 5 franchises that are not Edgar's and Gisela's). Cost: several days and a regression run of the whole suite.
2. ~~Composite foreign keys~~ Done, section 3b; it applies at the next boot of the services, which is a production schema change and needs Edgar's explicit OK.
3. **No external review.** A person who is not the author should attack the bot (a prompt that tries to name another franchise, forged button payloads, a number registered in two franchises) before the first franchise of another owner. Not done.
4. **Third-party processing.** Messages and client data reach Twilio, Anthropic and Google (voice). That is a legal item (privacy notice, processing terms), already on the backlog, not a code one.
5. **One WhatsApp number for all franchises** is a single point of failure for availability, not for isolation (document 22).

## 5. Sources (opened on 2026-10-08)

- OWASP, [Multi-Tenant Security Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/Multi_Tenant_Security_Cheat_Sheet.html)
- PostgreSQL, [Row Security Policies](https://www.postgresql.org/docs/current/ddl-rowsecurity.html): superusers and `BYPASSRLS` roles always bypass; the table owner does unless `FORCE ROW LEVEL SECURITY`; referential-integrity checks bypass row security.
- OWASP GenAI, [LLM06:2025 Excessive Agency](https://genai.owasp.org/llmrisk/llm062025-excessive-agency/)
- AWS Prescriptive Guidance, [Enforcing tenant isolation (agentic AI multi-tenant)](https://docs.aws.amazon.com/prescriptive-guidance/latest/agentic-ai-multitenant/enforcing-tenant-isolation.html)

## 6. Addendum 2026-10-21: the new tools in the matrix, and why row security for every path waits

**The matrix covers what was built today.** Ten attacks were added to the two-franchise test (`test_tenant_isolation.py`), each called as franchise A with the ids of franchise B: recording and voiding a commission receipt and reading the receipts of B's sale (`commission_tools`), moving B's operation to A's client and A's operation to B's client (`move_operation_to_client`, which now moves a whole trip), the trip's other options (`trip_mates`, `alternatives.open_options`), choosing an option and adding an option to B's trip (`panel_create`), and tapping B's quote follow-up notice (`notice_flow`). All are refused, and each for the right reason (checked one by one: «esa venta ya no existe», «ese cobro ya no existe», «ese cliente ya no existe», «esa cotización no existe», «ese aviso ya no está vigente»; the three reads come back empty), with B's rows unchanged and nothing of B returned. Not covered: the status webhook of delivery receipts (`outbound.record_delivery` is keyed by Twilio's global message id and is reached only through the signed route).

**Row security for every code path (section 4, gap 1) stays deferred, with its trigger unchanged (five franchises that are not Edgar's and Gisela's).** Reasons, from the code as it is today: the first wall is the scan that fails a statement without `tenant_id`, plus the composite foreign keys (the database refuses a row that crosses) and the matrix above; row security would add a third wall for READS that filter by id alone, which the scan already forbids. Doing it means a role under row security for every per-turn and per-request path, and a role that bypasses it for the paths that are cross-franchise by nature (the inbox claim, the outbox sender, the notice clock, the maintenance job, the webhook's phone lookup, the administrator's monitor), with the tenant set on a connection that commits many times per turn. That is days of work and a regression risk on every path, and it cannot be exercised in production while deployments are paused (21 Oct). **What would change the decision:** a franchise of a third party in numbers, or a leak found by the matrix or in use.

**Still open from section 4:** the review by a person who is not the author, and whether `DEBUG_TOKEN` (section 3b, item 3) was removed from `staff-bot-web` (not checked today: reading the variables prints secrets; it is a one-line question for Edgar).
