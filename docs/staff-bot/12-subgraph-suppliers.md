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

## Built 2026-10-02 (slice 7, request 11): what the code does and where it departs from the above

Code: `staff_bot_v2/supplier_flow.py` (the graph and the steps), `nodes/interpret_supplier.py` (the model node), `nodes/supplier_tools.py` (data), `nodes/resolve_supplier.py` (the similarity,
already there). Everything above holds. Declared:

- **`interpret_supplier` also returns** `target` (supplier or contact), `contact_name`, `field` and `new_value` (sheet 13 said "`change` (field and value)"), and every name, phone and email must
  literally appear in the message (the rule of `read_material`).
- **A similar supplier is never taken silently for a change or a delete** (it would rename or delete the wrong one): the person chooses among the candidates or says none. For an add, a similar name
  asks "is it the same or a new one" (rule 1), as designed.
- **The refusal for someone who is not the owner does not offer to notify the owner**: nothing can do it yet (slice 6). Since 2026-10-02 this holds for every subgraph: the `no_permission` template no longer carries the offer (document 20, section 5).
- **`Corregir` on a delete sets it aside** and writes nothing: nothing in a delete can be corrected.
- **Phones:** `phonenumbers` (new dependency in both requirements files), Mexico as the default region. One habit is handled by us: the old mobile prefix (`+52 1 55...`) is dropped when what
  remains is a valid number, because the library calls the number with the prefix invalid. A number that is not valid is asked about, never stored.
- **Changing a supplier's name or a contact's data is applied and reported without confirming** (decision 8); only deleting confirms.
- **Not built here:** the initial load (rule 7, done once outside the chat: Edgar's data has not been delivered) and offering to add the supplier from a sale (rule 8, `REG-13`: still the
  deviation of 2026-09-29, a sale adds it when written). The 0.4 threshold of `resolve_supplier` is still our own starting point, not tuned with real names.

## Experiment: suppliers read by an agent (2026-10-05, `supplier_agent.py`, off unless `SUPPLIER_AGENT=1`)

**What it is.** The suppliers path (request 11) read by an agent instead of `interpret_supplier`: ONE decision per turn with two terminal tools, `propose(reading)` and `reply(text)` (its own words instead of the fixed «no entendí qué hacer con el directorio»); model: Sonnet (the register model). **Declared deviation from the other agents: no `ask`.** The answers of this flow are filled by code (`parse_contact_answer`, `complete_contact`) for the questions the code asks, so there is no way to continue a free answer to a question the agent wrote; whatever the agent would ask, the person's NEXT message answers: the first message of a request is read with the bot's last messages (`conversation`, the referent rule of `interpret_supplier`). **What stays in code, unchanged:** every name, phone and email must literally be in the message (a test proves it with the agent), a phone is stored only if valid, a contact needs a name and a phone or an email (asked by code), only the owner changes or deletes, a delete is confirmed saying how many operations mention it, the write.
**Measured, real model (Sonnet), three existing scenarios (a supplier with a contact is added and the same phone again is not duplicated, a similar name asks whether it is the same, a delete with no name asks which): 3 of 3, $0.065.** Parity, not value: no supplier failure in the real chats. Free: 7 new tests; supplier, turn and answer suites pass. **State:** merged code is OFF; not recommended to enable until a real chat shows a supplier message the fixed path does not understand.

**Update 2026-10-17 (Edgar): a supplier is the directory entry it IS, and names are written as names.** A variation of HotelDO («HotelDO», «hoteldo», «hotel-do», «Hotel D.O.») was not matched to the «Hotel Do» already in the directory, and the operation kept the typed text (production, tenant 1: one quote under «HotelDO», unlinked). Cause, not symptom: each flow looked a supplier up with its own rule (exact normalized name here, similarity there, raw text kept in the operation). Now one key, `compact_key` (the normalized name without its spaces), through `directory_entry`, is used by the resolver (exact, no «con duda»), `find_or_create_supplier`, the write of an operation (quotes too: linked when the entry exists), the change of a supplier, and the directory's own create and rename (a variation is refused as a duplicate). **The operation keeps the directory's name**, not what was typed, so the panel groups them (before, a sale kept the raw text even when the entry had another spelling). A name with no capital letter at all is written with its initials by code (`operation_data.proper_name`: clients, passengers, suppliers, contacts; «McDonald» or «JULIAN» are respected; accents are not restored), at the reading, the typed answer, the change and, as the last wall, the database writers. Deviation from decision 7 (a rename does not touch registered operations) is NOT made: old operations keep their text until corrected by hand (a data fix, with Edgar's OK). `scripts/nombres_y_proveedores.py` (read-only) shows how names are written in production.
