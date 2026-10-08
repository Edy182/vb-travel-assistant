# 44 — What each person may see (2026-10-08)

**Why.** Until now a person was an OWNER (sees and does everything in the franchise) or plain STAFF. For staff the bot showed every sale of the franchise (CST-05, «everyone sees all the franchise's sales») while the panel showed only their own trips: two different answers to the same question. With the first franchise of a third party on 2026-10-12, a vendor must not read another vendor's clients unless the franchise owner decided so. Decided by Edgar (2026-10-08): three switches per person, and the bot limits what it shows exactly as the panel does.

## The three switches

Per staff member, all OFF unless the franchise owner turns them on (`vendedores.can_see_all`, `can_see_commissions`, `can_see_sensitive_documents`; code in `staff_bot_v2/permissions.py`). An owner has all three always; the switches of an owner mean nothing.

| Switch | What it opens |
|---|---|
| **See all** (`see_all`) | The franchise's trips and clients, not only the ones the person registered. In the bot: finding, listing, offering, figures. In the panel: the whole Viajes list, Clientes, Reportes, and the Summary (what is due, what leaves). |
| **See commissions** (`see_commissions`) | The franchise's commissions, not only the person's own. In the bot: franchise totals and the commission of every operation they may see. In the panel: the Comisiones screen and the commission and cost of the others' trips. |
| **See sensitive documents** (`see_sensitive_documents`) | The ID documents and passports of ANY operation they may see (DOC-14); without it only those of the operations they registered. |

Editing does not change: each person changes and cancels their own, the owner anyone's (CMB-05, CAN-04). The switches decide what is SEEN.

## Where it is enforced

- **The bot (every read of operations):** the finders take `only_person` (`find_operations`, `recent_sales`, `recent_operations`, `list_candidate_operations`, `named_operations`, `find_convertible_quotes`), the query tools apply it to `search_operations` and to every figure of `aggregate_summary`, what the router is shown (`read_context`) is limited the same way, and `check_permission` accepts the switch for sensitive documents. The call sites pass `permissions.only_person(user)`.
  A guard test scans the code: a new search of operations that cannot be limited to a person fails until it can, or is listed with its reason (`test_every_search_of_operations_in_the_bot_names_the_persons_filter_or_is_listed_with_its_reason`).
- **The panel:** `panel_api.access()` reads the switches from the database on EVERY request (never kept in the session, so taking one away is immediate). `/api/crm/ventas`, `/clientes`, `/reportes`, `/proximos` and the documents follow `see_all`; the commission, the cost and the exchange rate of the commission of somebody else's trip are REMOVED from the answer (not just hidden by the screen) unless `see_commissions`; `/comisiones` needs `see_commissions`, but the Summary reads its sales and trips from the same rows, so a person with `see_all` gets them with the commission amounts zeroed. `/api/auth/check` returns `permisos` so the menu shows only what the person may open.
- **The team screen** (Equipo, owners and the platform administrator): three checkboxes per staff member, saved on tap (`PATCH /api/crm/equipo/<id>` with `permisos`). Only the owner of THAT franchise or the administrator; never an owner's own; invalid values are refused; another franchise's person is not found.

## What changes for people who already use the bot

- **Existing staff start with all three OFF.** A staff member who used to see everyone's sales in the bot now sees only their own until the owner turns «see all» on. Franchise owners and the platform administrator are unaffected.
- **Document 02 and rule CST-05 changed** (it said «everyone sees all the franchise's sales»); DOC-14 now includes the switch; four new rules PRM-01 to PRM-04 (`evals/staff_v2/rules.json`).
- **A consequence to confirm with Edgar:** the decision of 2026-09-30 «any salesperson of the franchise logs a payment on a colleague's sale» now needs «see all»: without it the colleague's sale is not found («No encontré esa venta»). The test that documents it was adapted (with the switch the payment is logged; without it nothing is written).
- **Accepted, on record:** (1) the duplicate check of a registration (`find_repeat`) still looks at the whole franchise, otherwise the same trip is registered twice; (2) the voice vocabulary offered to the transcriber is franchise-wide (nothing of it is shown to the person); (3) a person with `see_commissions` but not `see_all` gets the franchise's monthly commission figures by person, but not the operations behind them.

## Rollout and rollback

The schema change is three additive columns (`ALTER TABLE vendedores ADD COLUMN IF NOT EXISTS ... BOOLEAN NOT NULL DEFAULT FALSE`), applied when the services boot. To give back the old behavior for everyone at once: `UPDATE vendedores SET can_see_all = TRUE WHERE NOT es_dueno` (the bot and the panel then show what the franchise's staff saw before in the bot; the panel will show the whole franchise to them as well).

## Tests

`tests/test_permissions.py` (20): the rule, the finders, the router context, the query tools and every figure, the commissions, the sensitive documents, the panel (each endpoint, masking, immediacy, the auth check) and the team screen (who may set what, other franchise, owners, invalid values), plus the guard scan. Ten older tests that assumed a person sees a colleague's operation were adapted to grant «see all» and keep what they verify.
