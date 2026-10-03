# -*- coding: utf-8 -*-
"""Daily maintenance of what the bot leaves behind (run between turns by `service.Pruner`, with the checkpoint pruning). No model.

**Orphan payment proofs.** A proof sent with a payment is kept as a PENDING document while the summary waits (`payment_flow._keep`, document 10 decision 5) and linked to the payment
only when the person confirms. Confirming, discarding by the buttons and Corregir are all handled where they happen; what is left are the ways a proposal ends without anyone touching
it: it expires (24 hours), or a newer one replaces it (`confirm.create_proposal` discards the previous pending one silently). Their files stay as unowned pending documents. This job
deletes them.

The practice (pages opened 2026-09-30): [WarpStream, "Taking out the trash"](https://www.warpstream.com/blog/taking-out-the-trash-garbage-collection-of-object-storage-at-massive-scale)
deletes a file only once the metadata no longer tracks it, waits a delay before the physical removal, and re-checks the metadata right before deleting; Microsoft's guidance for BLOBs
kept outside the database ([EBS provider, archived](https://learn.microsoft.com/en-us/previous-versions/office/developer/sharepoint-services/bb862262(v=office.12))): they pile up
(also when storing fails midway) and are removed by a scheduled lazy collection, in sequence, to avoid races. Ours:
- **Unreferenced**: not the document of a pending, unexpired proposal, nor the proof of an open or waiting question (the questions that carry a proof live up to 7 days).
- **Grace period** (`GRACE_HOURS`): older than a day, so nothing about to be confirmed is touched.
- **Checked again at the moment of deleting**, in the same statement (`DELETE ... WHERE <the same conditions>`), not trusted from the earlier look.
- **The row and the object go in ONE transaction**: the row is deleted, then the object, then commit. If the object cannot be deleted the transaction is rolled back and the row stays for
  tomorrow's run. (WarpStream deletes the metadata first and reconciles the bucket against it; the `Storage` protocol cannot list objects yet, so an object left by a crash between the
  object delete and the commit is a row pointing at nothing, which the next run deletes: nothing leaks without a row.)
- **Dry run by default**: it only counts and logs what it WOULD delete until `PROOF_CLEANUP=delete` is set. Deleting a file cannot be undone.

**Expired drafts.** A draft lives 7 days from its last change (`drafts.DRAFT_LIFETIME_DAYS`); after that every read already treats it as gone (`load_draft` checks `expires_at`), but nothing changed its
status, so it stayed `open` with the original text of the message (`material`: up to 20,000 characters, possibly a pasted chat) for ever. `expire_drafts` closes them as `expired` and empties the text
(document 34, D10). It is the same thing `close_draft` does, for the drafts nobody closed; the statement carries the same condition the reads use, so a draft that is being worked on at that moment (its
`expires_at` just moved) is not touched. Not a dry run: no code reads that text again and the draft is already dead for every reader.

Nothing in this file imports `langgraph` or `langchain`.
"""
from __future__ import annotations

import logging

GRACE_HOURS = 24
BATCH = 100
log = logging.getLogger(__name__)

_REFERENCED = """(
    EXISTS (SELECT 1 FROM proposals p WHERE p.tenant_id = d.tenant_id AND p.status = 'pending' AND p.expires_at > now() AND p.data ->> 'document_id' = d.id::text)
 OR EXISTS (SELECT 1 FROM pending_questions q WHERE q.tenant_id = d.tenant_id AND q.status IN ('open', 'waiting') AND (q.expires_at IS NULL OR q.expires_at > now())
            AND q.data -> 'subject' -> 'proof' ->> 'document_id' = d.id::text))"""
_ORPHAN = ("d.status = 'pending' AND d.type = 'payment_proof' AND d.operation_id IS NULL AND d.payment_id IS NULL "
           "AND d.created_at < now() - make_interval(hours => %(grace)s) AND NOT " + _REFERENCED)


def proof_cleanup_enabled(environ) -> bool:
    """Only the exact word `delete` turns the deleting on; anything else (unset, "dry", "true", a typo) keeps it counting only."""
    return (environ.get("PROOF_CLEANUP") or "").strip().lower() == "delete"


def orphan_proofs(conn, *, grace_hours: int = GRACE_HOURS, batch: int = BATCH) -> list[tuple[int, int]]:
    """(document id, tenant id) of the payment proofs nobody references and that are past the grace period, oldest first."""
    with conn.cursor() as cur:
        cur.execute(f"SELECT d.id, d.tenant_id FROM documents d WHERE {_ORPHAN} ORDER BY d.id LIMIT %(batch)s", {"grace": grace_hours, "batch": batch})
        found = cur.fetchall()
    conn.commit()
    return found


def remove_orphan_proof(conn, storage, document_id: int, tenant_id: int, *, grace_hours: int = GRACE_HOURS) -> bool:
    """Deletes one, if it is STILL an orphan: the conditions are the statement's own, so a proof that was confirmed or referenced since the look is not deleted. The object goes
    inside the transaction: if it cannot be deleted nothing is committed."""
    try:
        with conn.cursor() as cur:
            cur.execute(f"DELETE FROM documents AS d WHERE d.id = %(id)s AND d.tenant_id = %(tenant)s AND {_ORPHAN} RETURNING d.storage_key",
                        {"id": document_id, "tenant": tenant_id, "grace": grace_hours})
            row = cur.fetchone()
            if row is not None and row[0]:
                storage.delete(tenant_id, row[0])
        conn.commit()
        return row is not None
    except Exception:  # noqa: BLE001 - one file must not stop the rest; its row is still there for the next run
        conn.rollback()
        log.exception("could not delete orphan payment proof %s", document_id)
        return False


def expire_drafts(conn, storage=None) -> int:
    """Closes as `expired`, and empties the stored text of, every open draft whose life has run out; the source files it kept (document 34 D10) are deleted first. Returns how many."""
    from staff_bot_v2 import drafts
    with conn.cursor() as cur:
        cur.execute("SELECT tenant_id, material FROM drafts WHERE status = 'open' AND expires_at IS NOT NULL AND expires_at <= now()")
        dying = cur.fetchall()
    conn.commit()
    for tenant_id, material in dying:
        drafts.drop_pending(conn, storage, tenant_id, drafts._file_ids(material))
    with conn.cursor() as cur:
        cur.execute("UPDATE drafts SET status = 'expired', material = '{}'::jsonb, updated_at = now() WHERE status = 'open' AND expires_at IS NOT NULL AND expires_at <= now()")
        closed = cur.rowcount
    conn.commit()
    if closed:
        log.info("drafts: %s expired and their original text emptied", closed)
    return closed


def prune_chat_uploads(conn, storage=None) -> int:
    """Deletes the exported chats that were staged by the upload page and never read: the question that asked "¿cotización o venta?" lives 7 days, so a staged text older than `STAGED_DAYS` is nobody's
    (document 34 D10: an exported chat is never kept). Returns how many."""
    from staff_bot_v2 import chat_upload, drafts
    with conn.cursor() as cur:
        cur.execute("SELECT id, tenant_id FROM documents WHERE status = 'pending' AND operation_id IS NULL AND starts_with(file_name, %s) AND created_at < now() - make_interval(days => %s)",
                    (chat_upload.UPLOAD_PREFIX, chat_upload.STAGED_DAYS))
        old = cur.fetchall()
    conn.commit()
    removed = sum(drafts.drop_pending(conn, storage, tenant_id, [document_id]) for document_id, tenant_id in old)
    if removed:
        log.info("chat uploads: %s staged chats deleted", removed)
    return removed


def prune_orphan_proofs(conn, storage, *, delete: bool = False, grace_hours: int = GRACE_HOURS) -> int:
    """How many orphan proofs were deleted (or, in a dry run, WOULD be)."""
    found = orphan_proofs(conn, grace_hours=grace_hours)
    if not delete:
        log.info("orphan payment proofs: %s would be deleted (dry run: set PROOF_CLEANUP=delete to delete them)", len(found))
        return len(found)
    removed = sum(remove_orphan_proof(conn, storage, document_id, tenant_id, grace_hours=grace_hours) for document_id, tenant_id in found)
    log.info("orphan payment proofs: %s deleted", removed)
    return removed
