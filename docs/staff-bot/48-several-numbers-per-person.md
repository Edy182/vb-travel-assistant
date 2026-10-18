# Several WhatsApp numbers for one person (design and build, 2026-10-17)

**Status: BUILT on `feature/varios-numeros-por-persona`; not deployed.** Edgar: Adriana needs another number and it must be the SAME Adriana (her operations, permissions and conversation), and the platform administrator should add and remove numbers, and people, of every franchise from the panel.

## What the designs say
Document 33: «who writes comes from the phone number, matched to a salesperson; no match, or the same number in two franchises: ignored, never guessed». Document 37: one number is one person across all franchises. Both stay: **a number belongs to ONE active person in the whole system**, now counting every number of every person. Nothing in them forbids a person having several.

## Decisions (each reversible)
- **N1. The first number stays where it was** (`vendedores.whatsapp`, the PRIMARY). The extra ones live in `vendedor_numeros` (franchise, person, number, `deleted_at`). Every place that reads `vendedores.whatsapp` (reminders, who may be offered, the monitor) keeps working untouched; dropping the table brings the old system back.
- **N2. Inbound: any active number of a person is that person** (`webhook.find_salesperson`). Same whole-number identity as before (`canonical_number`: country included); two people matched by one number is still «ignored, never guessed».
- **N3. Uniqueness across the system** (`person_numbers.owner_of`): adding a number that any other active person holds, as primary or extra, is refused; a unique index on the last ten digits of the active extras backs it in the database.
- **N4. The reply goes to the number that wrote** (`reply_numbers`, one row per person, written by the webhook when it finds the sender; `respond.lookup_destination` reads it and checks that it is still one of the person's numbers, else the primary). A reminder, or anything sent with no message from the person, goes to the primary, as before (the 24-hour window of that number is what Twilio decides, as before).
- **N5. The administrator manages them from Administración** (platform administrator only, as adding people already is): list a franchise's people with their numbers, add a number, remove a number, deactivate or reactivate a person. Removing the PRIMARY promotes the oldest extra; the last number of a person cannot be removed (deactivate the person instead). An owner of a franchise still adds nothing (a number costs messages: doc 37).

## NOT done, declared
- A person's second number does not get its own conversation: it is the same person, the same drafts and the same history (that is what was asked).
- The 24-hour window and templates are per number: a reminder to the primary of someone who only writes from the second may need a template. Measure it with the first real case before changing it.
- Changing the primary directly (without removing it) is not offered: add the new one and remove the old one.
