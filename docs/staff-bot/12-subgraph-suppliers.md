# Subgraph: suppliers (draft, 2026-09-26)

Request 11 (add, change and delete suppliers and their contact people). Diagram and tables: artifact
"Suppliers subgraph". The decisions marked as a proposal were resolved by Claude on Edgar's delegation;
they can be reverted.

## Structure
- **Add:** `interpret_supplier` (model), `validate_contacts`, `find_similar`, `save_supplier` or
  `save_contact`.
- **Change:** `check_permission`, `identify_supplier`, `interpret_supplier`, `validate_contacts`,
  `apply_change`.
- **Delete:** `check_permission`, `identify_supplier`, `check_usage`, `confirm_before_writing`, `delete`.
- A single model node. The initial load (rule 7) is done once, outside the chat and the graph.

## Decisions (proposal)
1. **Querying the directory isn't here:** it's routed to the query subgraph, which already has the read-only
   tool `look_up_supplier`. `understand` must classify it that way; noted in section 14 of document 05.
   When a sale (document 06) doesn't find the supplier, it offers to add it and enters through the add path.
2. **Duplicates by similarity, with PostgreSQL's `pg_trgm` extension** (official source: the similarity
   operator and its thresholds, 0.3 by default). The normalized name is compared (no capitals or accents)
   within the franchise. The threshold is tuned with real names from the initial directory; the default 0.3
   isn't tested with our data. An identical one → "already exists", offers to add the contact; a similar one →
   asks whether it's the same (rule 1).
3. **Unique key on normalized name and franchise** in the database: two identical messages don't create two suppliers.
4. **Phone numbers in international format (E.164), with Mexico as the default region**, normalized with the
   `phonenumbers` library (the Python port of Google's). Support: third-party guides; the library is
   in common use but I didn't verify its official documentation. Email is only checked for form; it isn't
   confirmed to exist.
5. **Deleting means marking as deleted, not removing from the database**, and sales store the supplier's name and its
   contact's name at the moment of registering (rule 5). A deleted mark takes it out of the directory and of searches.
   Support: third-party guides on soft delete, which also warn that it requires filtering in every query and
   accumulates data; at this volume it's acceptable. Nothing is purged for now.
6. **Permission before asking:** change and delete are checked first. Whoever isn't the franchise owner
   gets a short notice and the offer to notify the owner; they aren't asked any questions (rule 6).
7. **Renaming doesn't rewrite already-registered sales** (those sales' supplier keeps its name from that
   moment, same as when deleting). Open question whether a typo in the name should also be corrected in
   the sales; proposal: it's corrected only from the panel, not over WhatsApp.
8. **Confirm only when deleting**, with buttons and saying how many sales mention it. Adding doesn't confirm, except for the
   similarity warning.

## Rules of request 11 that it applies
1 unique name, with a warning if an identical or similar one exists; 2 each contact carries a name and a phone or email;
3 a supplier can be left with no contacts; 4 queried by supplier or by person and with several it asks
which; 5 deleting asks for confirmation with buttons and sales keep the names; 6 everyone queries and adds,
only the owner changes and deletes; 7 the initial load is done once, outside the chat; 8 when registering a sale the
supplier comes from the directory and, if it doesn't exist, the bot offers to add it.

## Where each decision comes from
Official documentation: PostgreSQL's `pg_trgm`. Third-party guides: E.164 format and soft delete. Our
own judgment: routing the query to query, not rewriting sales on rename, and what gets confirmed.

**Not verified:** that `pg_trgm`'s 0.3 threshold works with real supplier names (it has to be tested with
the initial load); `phonenumbers`' official documentation.
