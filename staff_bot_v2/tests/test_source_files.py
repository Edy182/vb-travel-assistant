# -*- coding: utf-8 -*-
"""The source file of a registration goes into the client's file WITH the operation (document 34, D10): kept pending while the summary waits, attached when the person confirms, deleted when the draft is discarded
or expires. An exported chat, a file that could not be read and an identity document are never kept."""
import pathlib
from datetime import date

import pytest

from staff_bot_v2 import drafts, maintenance
from staff_bot_v2.contracts import DocumentType
from staff_bot_v2.nodes.save_document import save_document
from staff_bot_v2.operation_data import Kind, OperationData
from staff_bot_v2.tests._factories import make_tenant
from staff_bot_v2.tests.test_convert_quote import quote
from staff_bot_v2.tests.test_register_flow import FULL, MESSAGE, PNG, conn, got, proposal_button, reading, route, seen, supplier  # noqa: F401
from staff_bot_v2.tests.test_turn import PDF, scene  # noqa: F401

REAL_PDF = (pathlib.Path(__file__).resolve().parents[2] / "evals" / "crm" / "casos" / "cotizacion_megatravel.pdf").read_bytes()
FROM_THE_PDF = dict(client_name=got("Lorena Gutierrez Mena"), destination=got("Riviera Maya"), departure_date=got("2027-02-12", "12 de febrero de 2027"),
                    return_date=got("2027-02-18", "18 de febrero de 2027"), price=got("74350", "$ 74,350.00 MXN"), price_basis="total", supplier=got("Mayoreo Sol", "Mayoreo Sol"),
                    commission=got("3000", "mi comisión es de $3,000 MXN"), operation_date=got("2026-09-10", "la cotización fue el 10 de septiembre de 2026"))   # REG-21: the day is asked when not said


def documents(scene):
    return scene.rows("SELECT id, status, operation_id, type, storage_key FROM documents WHERE tenant_id = %s ORDER BY id")


def material_of(scene, draft_id):
    return scene.rows("SELECT material FROM drafts WHERE tenant_id = %s AND id = " + str(int(draft_id)))[0][0]


def register_the_pdf(scene):
    supplier(scene, "Mayoreo Sol")
    scene.model.will(route(1), reading(**FROM_THE_PDF))
    return scene.say("registra esta cotización, la cotización fue el 10 de septiembre de 2026, y el mayorista es Mayoreo Sol, mi comisión es de $3,000 MXN", files=[("cotizacion.pdf", "application/pdf", REAL_PDF)])


def test_the_pdf_is_kept_pending_while_the_summary_waits_and_the_person_is_told(scene):
    sent = register_the_pdf(scene)
    [(doc_id, status, operation_id, doc_type, key)] = documents(scene)
    assert (status, operation_id, doc_type) == ("pending", None, "quote") and scene.storage.get(scene.tenant, key) == REAL_PDF
    assert bodies_of(sent)[0] == "Guardaré el archivo en su expediente cuando confirmes."
    [(draft_id,)] = scene.rows("SELECT id FROM drafts WHERE tenant_id = %s")
    assert material_of(scene, draft_id)["files"] == [doc_id]


def bodies_of(sent):
    return [body.get("body", "") for _, body in sent]


def test_confirming_attaches_the_file_to_the_new_operation_in_the_same_transaction_and_says_so(scene):
    sent = register_the_pdf(scene)
    [(doc_id, *_)] = documents(scene)
    [(draft_id,)] = scene.rows("SELECT id FROM drafts WHERE tenant_id = %s")
    done = scene.say(button=proposal_button(sent, "ok"))
    [(operation_id,)] = scene.rows("SELECT id FROM operations WHERE tenant_id = %s AND type = 'quote' AND destination LIKE 'Riviera%%'")
    assert documents(scene)[0][:3] == (doc_id, "attached", operation_id)
    assert "Guardé el archivo en su expediente." in bodies_of(done)[-1]
    assert scene.rows("SELECT action, field, after FROM history WHERE tenant_id = %s AND entity = 'document' AND action = 'attached' AND entity_id = " + str(doc_id)) == [("attached", "operation_id", str(operation_id))]
    assert material_of(scene, draft_id) == {}                                                  # and the draft's original text is gone with it (document 34 D10)


def test_discarding_the_summary_deletes_the_file_and_its_object(scene):
    sent = register_the_pdf(scene)
    [(_, _, _, _, key)] = documents(scene)
    scene.say(button=proposal_button(sent, "no"))
    assert documents(scene) == [] and not scene.storage.exists(scene.tenant, key)


def test_a_screenshot_that_was_read_is_kept_and_attached_too(scene):
    supplier(scene, "Mayoreo Sol")
    scene.model.will(route(1), seen(MESSAGE), reading(**FULL))
    sent = scene.say("registra esta cotización", files=[("captura.png", "image/png", PNG)])
    [(doc_id, status, _, doc_type, _)] = documents(scene)
    assert (status, doc_type) == ("pending", "quote")
    scene.say(button=proposal_button(sent, "ok"))
    assert documents(scene)[0][1] == "attached"


def test_the_same_file_sent_twice_in_one_message_is_one_pending_document_and_is_attached_once(scene):
    supplier(scene, "Mayoreo Sol")
    scene.model.will(route(1), reading(**FROM_THE_PDF))
    sent = scene.say("registra esta cotización, la cotización fue el 10 de septiembre de 2026, y el mayorista es Mayoreo Sol, mi comisión es de $3,000 MXN", files=[("cotizacion.pdf", "application/pdf", REAL_PDF), ("copia.pdf", "application/pdf", REAL_PDF)])
    assert [d[1] for d in documents(scene)] == ["pending"]
    done = scene.say(button=proposal_button(sent, "ok"))
    assert [d[1] for d in documents(scene)] == ["attached"] and "Guardé el archivo en su expediente." in bodies_of(done)[-1]


@pytest.mark.parametrize("name, mime, content", [("chat.txt", "text/plain", MESSAGE.encode()), ("chat.zip", "application/zip", b"PK\x03\x04")])
def test_an_exported_chat_and_a_zip_are_never_kept(scene, name, mime, content):
    supplier(scene, "Mayoreo Sol")
    scene.model.will(route(1), reading(**FULL))
    scene.say("registra esta cotización", files=[(name, mime, content)])
    assert documents(scene) == []


def test_a_file_that_could_not_be_read_is_not_kept(scene):
    supplier(scene, "Mayoreo Sol")
    scene.model.will(route(1), seen("", readable=False), reading())
    scene.say("registra esta cotización", files=[("borrosa.png", "image/png", PNG)])
    scene.model.will(route(1), seen("Pasaporte G1234", sensitive=True), reading())
    scene.say("registra esta cotización", files=[("IMG_1.png", "image/png", PNG + b"1")])
    scene.model.will(route(1), reading())
    scene.say("registra esta cotización", files=[("pasaporte.png", "image/png", PNG + b"2")])
    assert documents(scene) == []


def test_of_two_pictures_only_the_one_that_was_read_is_kept_and_a_picture_whose_bytes_are_not_one_is_not_kept(scene):
    from staff_bot_v2.nodes.transcribe_document import FileTranscription, TranscriptionOutput
    supplier(scene, "Mayoreo Sol")
    answer = TranscriptionOutput(files=[FileTranscription(number=1, text=MESSAGE, readable=True, sensitive=False), FileTranscription(number=2, text="", readable=False, sensitive=False),
                                        FileTranscription(number=3, text="texto de una captura rara", readable=True, sensitive=False)])
    scene.model.will(route(1), answer, reading(**FULL))
    scene.say("registra esta cotización", files=[("buena.png", "image/png", PNG), ("borrosa.png", "image/png", PNG + b"x"), ("rara.png", "image/png", b"esto no es un png")])
    assert [d[3] for d in documents(scene)] == ["quote"] and len(documents(scene)) == 1          # the readable one only: the blurry one was not read, the odd one fails the file check


def test_without_a_bucket_nothing_is_kept_and_the_registration_goes_on(conn, scene):
    from staff_bot_v2 import register_flow
    supplier(scene, "Mayoreo Sol")
    scene.model.will(reading(**FROM_THE_PDF))
    picture = scene._file("cotizacion.pdf", "application/pdf", REAL_PDF)
    out = register_flow.register_step(conn, scene.model, scene.person_state(), "registra esta cotización, la cotización fue el 10 de septiembre de 2026, y el mayorista es Mayoreo Sol, mi comisión es de $3,000 MXN", [picture], Kind.QUOTE, today=date(2026, 9, 29), storage=None)
    assert documents(scene) == [] and out["output"] and "Guardaré" not in " ".join(bodies_of_output(out))


def bodies_of_output(update):
    return [m.get("body", "") for m in update["output"]]


def test_the_same_turn_run_twice_keeps_the_file_once(conn, scene):
    from staff_bot_v2 import register_flow
    supplier(scene, "Mayoreo Sol")
    scene.model.will(reading(**FROM_THE_PDF))
    picture = scene._file("cotizacion.pdf", "application/pdf", REAL_PDF)
    args = (conn, scene.model, scene.person_state(), "registra esta cotización, la cotización fue el 10 de septiembre de 2026, y el mayorista es Mayoreo Sol, mi comisión es de $3,000 MXN", [picture], Kind.QUOTE)
    register_flow.register_step(*args, today=date(2026, 9, 29), turn_key="turn-that-dies", storage=scene.storage)
    register_flow.register_step(*args, today=date(2026, 9, 29), turn_key="turn-that-dies", storage=scene.storage)
    assert len(documents(scene)) == 1 and scene.model.calls == 1


# ---- the pieces, directly ----

def test_a_file_the_operation_already_has_is_not_attached_twice_and_never_fails_the_registration(conn, scene):
    operation = quote(conn, scene.tenant, scene.person, "Julián Rivas Carmona", "Cancún")
    save_document(conn, scene.storage, scene.tenant, operation_id=operation, doc_type=DocumentType.QUOTE, file_name="a.pdf", uploaded_by=scene.person, content=PDF, mime="application/pdf")
    copy = save_document(conn, scene.storage, scene.tenant, operation_id=None, doc_type=DocumentType.QUOTE, file_name="a.pdf", uploaded_by=scene.person, content=PDF, mime="application/pdf")
    draft = drafts.create_draft(conn, scene.tenant, scene.person, OperationData(kind=Kind.QUOTE, primary_passenger="Julián Rivas Carmona"))
    drafts.keep_files(conn, scene.tenant, scene.person, draft.id, [copy.id])
    with conn.cursor() as cur:
        assert drafts.attach_files(cur, scene.tenant, scene.person, draft.id, operation) == 0
    conn.commit()
    assert [d[1] for d in documents(scene) if d[0] == copy.id] == ["pending"]


def test_only_pending_documents_that_belong_to_nobody_can_be_dropped(conn, scene):
    operation = quote(conn, scene.tenant, scene.person, "Julián Rivas Carmona", "Cancún")
    attached = save_document(conn, scene.storage, scene.tenant, operation_id=operation, doc_type=DocumentType.QUOTE, file_name="a.pdf", uploaded_by=scene.person, content=PDF, mime="application/pdf")
    assert drafts.drop_pending(conn, scene.storage, scene.tenant, [attached.id]) == 0 and attached.id in [d[0] for d in documents(scene)]
    other = make_tenant(conn)
    mine = save_document(conn, scene.storage, scene.tenant, operation_id=None, doc_type=DocumentType.QUOTE, file_name="b.pdf", uploaded_by=scene.person, content=PDF + b"\n%1", mime="application/pdf")
    assert drafts.drop_pending(conn, None, other, [mine.id]) == 0 and mine.id in [d[0] for d in documents(scene)]   # another franchise cannot delete it (no storage here: the SQL alone must refuse)


def test_the_daily_sweep_deletes_the_files_of_a_draft_that_expired(conn, scene):
    kept = save_document(conn, scene.storage, scene.tenant, operation_id=None, doc_type=DocumentType.QUOTE, file_name="a.pdf", uploaded_by=scene.person, content=PDF + b"\n%2", mime="application/pdf")
    live = save_document(conn, scene.storage, scene.tenant, operation_id=None, doc_type=DocumentType.QUOTE, file_name="b.pdf", uploaded_by=scene.person, content=PDF + b"\n%3", mime="application/pdf")
    dead_draft = drafts.create_draft(conn, scene.tenant, scene.person, OperationData(kind=Kind.QUOTE, primary_passenger="Ana Duarte"))
    live_draft = drafts.create_draft(conn, scene.tenant, scene.person, OperationData(kind=Kind.QUOTE, primary_passenger="Luis Duarte"))
    drafts.keep_files(conn, scene.tenant, scene.person, dead_draft.id, [kept.id])
    drafts.keep_files(conn, scene.tenant, scene.person, live_draft.id, [live.id])
    conn.execute("UPDATE drafts SET expires_at = now() - interval '1 hour' WHERE id = %s", (dead_draft.id,))
    conn.commit()
    maintenance.expire_drafts(conn, scene.storage)
    ids = [d[0] for d in documents(scene)]
    assert kept.id not in ids and live.id in ids


def test_the_notice_button_that_discards_a_draft_deletes_its_files_too(conn, scene):
    from staff_bot_v2.tests.test_notice_flow import a_draft_notice
    pending = save_document(conn, scene.storage, scene.tenant, operation_id=None, doc_type=DocumentType.QUOTE, file_name="a.pdf", uploaded_by=scene.person, content=PDF + b"\n%4", mime="application/pdf")
    draft = drafts.create_draft(conn, scene.tenant, scene.person, OperationData(kind=Kind.QUOTE, primary_passenger="Julián Rivas", destination="Cancún"))
    drafts.keep_files(conn, scene.tenant, scene.person, draft.id, [pending.id])
    scene.say(button=f"notice:{a_draft_notice(scene, draft.id)}:discard")
    assert pending.id not in [d[0] for d in documents(scene)]
