# -*- coding: utf-8 -*-
"""The upload of an exported chat (document 34, section B): the reader of the file (a `.txt` or a bounded `.zip`), the one-hour link, the web page, the shortcuts, and the whole way through the parent graph."""
import io
import time
import zipfile
from datetime import date

import pytest

from staff_bot_v2 import chat_upload, download_links, maintenance, spend
from staff_bot_v2.chat_upload import ChatUploadError, read_chat_file
from staff_bot_v2.nodes.read_material import MAX_MATERIAL_CHARS
from staff_bot_v2.nodes.shortcuts import Shortcut, looks_like_an_exported_chat_name, resolve_shortcut
from staff_bot_v2.tests._factories import make_salesperson, make_tenant
from staff_bot_v2.tests.test_register_flow import FULL, MESSAGE, conn, proposal_button, reading, route, supplier  # noqa: F401
from staff_bot_v2.tests.test_turn import scene  # noqa: F401
from staff_bot_v2.tests.test_webhook import Site, link_secret, site  # noqa: F401

CHAT = "12/09/2026, 10:00 - Ana: hola\n12/09/2026, 10:01 - Julián: " + MESSAGE


def zipped(entries: dict[str, bytes], *, compression=zipfile.ZIP_DEFLATED) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression) as archive:
        for name, content in entries.items():
            archive.writestr(name, content)
    return buffer.getvalue()


# ---- the reader of the file ----

def test_a_plain_text_chat_is_read_with_its_bom_and_edges_trimmed():
    assert read_chat_file("﻿  Julián: hola  \n".encode("utf-8")) == "Julián: hola"


def test_a_zip_is_opened_for_its_largest_text_and_everything_else_in_it_is_ignored():
    raw = zipped({"IMG-0001.jpg": b"\xff\xd8\xff" * 500, "notas.txt": b"corto", "_chat.txt": CHAT.encode(), "carpeta/": b""})
    assert read_chat_file(raw) == CHAT


def test_the_type_is_decided_by_the_bytes_not_by_the_name_a_zip_with_no_text_is_refused():
    with pytest.raises(ChatUploadError, match="No encontré el texto"):
        read_chat_file(zipped({"foto.jpg": b"\xff\xd8\xff"}))


@pytest.mark.parametrize("raw, message", [(b"", "vacío"), (b"PK\x03\x04esto no es un zip", "No pude abrir"), (b"hola\x00mundo", "no parece un chat de texto"), (b"   \n  ", "venía vacío")])
def test_empty_corrupted_binary_and_blank_files_are_refused_with_a_sentence_for_the_person(raw, message):
    with pytest.raises(ChatUploadError, match=message):
        read_chat_file(raw)


def test_a_zip_with_too_many_entries_an_encrypted_text_and_a_compression_bomb_are_refused(monkeypatch):
    monkeypatch.setattr(chat_upload, "MAX_ZIP_ENTRIES", 5)
    with pytest.raises(ChatUploadError, match="demasiados archivos"):
        read_chat_file(zipped({f"{i}.jpg": b"x" for i in range(6)} | {"_chat.txt": b"hola"}))
    monkeypatch.undo()
    raw = bytearray(zipped({"_chat.txt": b"texto de un chat " * 100}))
    raw[raw.index(b"PK\x01\x02") + 8] |= 0x01                                              # the central directory says: encrypted
    with pytest.raises(ChatUploadError, match="contraseña"):
        read_chat_file(bytes(raw))
    with pytest.raises(ChatUploadError, match="no parece un chat"):
        read_chat_file(zipped({"_chat.txt": b"0" * 2_000_000}))                            # 2 MB of zeros into a few KB: far above the ratio of a chat


def test_the_bound_is_on_what_is_read_not_on_what_the_header_claims(monkeypatch):
    monkeypatch.setattr(chat_upload, "MAX_TEXT_BYTES", 1000)
    monkeypatch.setattr(chat_upload, "MAX_RATIO", 10_000)
    with pytest.raises(ChatUploadError, match="demasiado grande"):
        read_chat_file(zipped({"_chat.txt": b"un chat bastante largo " * 200}))


def test_only_the_most_recent_part_of_a_very_long_chat_is_kept():
    text = read_chat_file(("viejo " * 40_000 + "LO ULTIMO").encode())
    assert len(text) == MAX_MATERIAL_CHARS and text.endswith("LO ULTIMO") and len(("viejo " * 40_000 + "LO ULTIMO")) > MAX_MATERIAL_CHARS


def test_a_file_over_the_size_of_the_page_is_refused_before_it_is_opened():
    with pytest.raises(ChatUploadError, match="demasiado grande"):
        read_chat_file(b"x" * (chat_upload.MAX_UPLOAD_BYTES + 1))


# ---- the link ----

def test_the_link_names_the_person_and_lasts_one_hour(monkeypatch):
    monkeypatch.setenv(download_links.SECRET_ENV, "s" * 32)
    token = chat_upload.create_token(7, 9, now=1000)
    assert chat_upload.read_token(token, now=1000 + 3599) == (7, 9)
    with pytest.raises(download_links.LinkError) as expired:
        chat_upload.read_token(token, now=1000 + 3601)
    assert expired.value.expired and "expiró" in str(expired.value)


def test_a_forged_a_cut_and_a_download_token_are_not_upload_links(monkeypatch):
    monkeypatch.setenv(download_links.SECRET_ENV, "s" * 32)
    token = chat_upload.create_token(7, 9)
    for bad in (token[:-3] + "xxx", "nada", "", download_links.create_token(1, 7, 3600)):
        with pytest.raises(download_links.LinkError) as error:
            chat_upload.read_token(bad)
        assert not error.value.expired
    with pytest.raises(download_links.LinkError):                                          # another secret: the same payload is not valid
        chat_upload.read_token(token, secret="otro-secreto-completamente-distinto")


@pytest.mark.parametrize("text, expected", [("Chat de WhatsApp con Julián Rivas.zip", True), ("WhatsApp Chat - Ana.zip", True), ("_chat.txt", True), ("CHAT.TXT", True),
                                             ("registra esta cotización", False), ("manda el itinerario.zip por favor", False), ("", False), ("a\nb.zip", False), ("x" * 160 + ".zip", False),
                                             ("el archivo.zip.exe", False)])
def test_a_message_that_is_only_the_name_of_an_exported_chat_gets_the_link(text, expected):
    assert looks_like_an_exported_chat_name(text) is expected


def test_the_shortcut_is_the_link_but_not_when_a_file_came_with_it_and_a_tap_of_the_page_opens_the_question():
    assert resolve_shortcut(text="Chat de WhatsApp con Ana.zip", button_id=None, pending=None, queue=[], has_files=False) == Shortcut("upload_link")
    assert resolve_shortcut(text="Chat de WhatsApp con Ana.zip", button_id=None, pending=None, queue=[], has_files=True) is None
    assert resolve_shortcut(text="", button_id="upload:42", pending=None, queue=[], has_files=False) == Shortcut("chat_uploaded", {"document_id": 42})
    assert resolve_shortcut(text="", button_id="upload:abc", pending=None, queue=[], has_files=False).route == "stale_button"


# ---- the page ----

def token_of(site):
    return chat_upload.create_token(site.tenant, site.person)


def upload(site, token, content, name="chat.txt"):
    return site.client.post(f"/subir/{token}", data={"archivo": (io.BytesIO(content), name)}, content_type="multipart/form-data")


def staged(site):
    with site.conn.cursor() as cur:
        cur.execute("SELECT id, status, uploaded_by, file_name, storage_key FROM documents WHERE tenant_id = %s AND starts_with(file_name, %s) ORDER BY id", (site.tenant, chat_upload.UPLOAD_PREFIX))
        return cur.fetchall()


def test_the_form_is_a_page_with_no_side_effect_and_the_headers_of_a_capability_url(site):
    response = site.client.get(f"/subir/{token_of(site)}")
    assert response.status_code == 200 and b"Subir conversaci" in response.data and staged(site) == []
    assert response.headers["Referrer-Policy"] == "no-referrer" and "noindex" in response.headers["X-Robots-Tag"] and response.headers["Cache-Control"] == "no-store"
    assert "default-src 'none'" in response.headers["Content-Security-Policy"] and b"http://" not in response.data and b"https://" not in response.data


def test_an_expired_link_is_gone_and_a_forged_one_is_not_found(site):
    old = chat_upload.create_token(site.tenant, site.person, now=time.time() - 7200)
    assert site.client.get(f"/subir/{old}").status_code == 410 and site.client.post(f"/subir/{old}", data={}).status_code == 410
    assert site.client.get("/subir/nada").status_code == 404 and site.client.post("/subir/nada", data={}).status_code == 404


def test_a_text_chat_is_staged_for_the_person_and_a_tap_is_put_in_their_inbox(site):
    response = upload(site, token_of(site), CHAT.encode())
    assert response.status_code == 200 and b"Conversaci\xc3\xb3n recibida" in response.data and b"Puedes cerrar esta p\xc3\xa1gina" in response.data and b"Regresa" not in response.data
    [(document_id, status, person, name, key)] = staged(site)
    assert (status, person) == ("pending", site.person) and name.startswith(chat_upload.UPLOAD_PREFIX) and site.storage.get(site.tenant, key).decode() == CHAT
    with site.conn.cursor() as cur:
        cur.execute("SELECT sid, text, attachment FROM inbox WHERE tenant_id = %s AND vendedor_id = %s", (site.tenant, site.person))
        assert cur.fetchall() == [(f"upload-{document_id}", "", {"button": {"id": f"upload:{document_id}", "label": "chat subido"}})]


def test_a_zip_is_staged_with_only_its_text(site):
    upload(site, token_of(site), zipped({"foto.jpg": b"\xff\xd8\xff" * 100, "_chat.txt": CHAT.encode()}), "Chat de WhatsApp con Ana.zip")
    [(_, _, _, _, key)] = staged(site)
    assert site.storage.get(site.tenant, key).decode() == CHAT


@pytest.mark.parametrize("content, status, message", [(b"", 400, "vacío"), (b"PK\x03\x04roto", 400, "No pude abrir"), (zipped({"a.jpg": b"x"}), 400, "No encontré")])
def test_a_file_that_cannot_be_used_is_refused_with_a_sentence_and_nothing_is_staged(site, content, status, message):
    response = upload(site, token_of(site), content)
    assert response.status_code == status and message in response.get_data(as_text=True) and staged(site) == []


def test_no_file_chosen_is_a_400(site):
    assert site.client.post(f"/subir/{token_of(site)}", data={}, content_type="multipart/form-data").status_code == 400


def test_only_a_few_chats_may_wait_for_an_answer_and_a_repeated_chat_is_one(site):
    token = token_of(site)
    for i in range(chat_upload.MAX_OPEN_UPLOADS):
        assert upload(site, token, f"{CHAT} {i}".encode()).status_code == 200
    refused = upload(site, token, f"{CHAT} otra".encode())
    assert refused.status_code == 400 and "esperando respuesta" in refused.get_data(as_text=True) and len(staged(site)) == chat_upload.MAX_OPEN_UPLOADS


def test_a_token_whose_person_is_not_in_that_franchise_is_not_found(site):
    other = make_tenant(site.conn)
    assert site.client.post(f"/subir/{chat_upload.create_token(other, site.person)}", data={"archivo": (io.BytesIO(b"hola"), "a.txt")}, content_type="multipart/form-data").status_code == 404


def test_the_bigger_body_is_for_the_upload_page_only_the_webhook_keeps_its_one_megabyte(site):
    big = b"x" * (3 * 1024 * 1024)
    assert upload(site, token_of(site), big, "grande.txt").status_code in (200, 400)       # read by the page (a 400 for its own reasons is fine), not cut off at 1 MB
    assert site.client.post("/webhook/whatsapp", data=big, content_type="application/x-www-form-urlencoded").status_code == 413
    too_big = b"x" * (chat_upload.MAX_UPLOAD_BYTES + 2 * 1024 * 1024)
    refused = upload(site, token_of(site), too_big, "enorme.txt")
    assert refused.status_code == 413 and b"demasiado grande" in refused.data


# ---- the way through the parent graph ----

def stage(scene, text=CHAT, person=None):
    return chat_upload.stage_chat(scene.conn, scene.storage, scene.tenant, person or scene.person, text)


def test_the_name_of_an_exported_chat_is_answered_with_a_working_link_and_no_model(scene, monkeypatch):
    monkeypatch.setenv(download_links.SECRET_ENV, "s" * 32)
    [(kind, body)] = scene.say("Chat de WhatsApp con Julián Rivas.zip")
    assert "/subir/" in body["body"] and "1 hora" in body["body"] and "Sin multimedia" in body["body"] and scene.model.calls == 0
    token = body["body"].split("/subir/", 1)[1].split()[0]
    assert chat_upload.read_token(token) == (scene.tenant, scene.person)


def test_the_tap_of_the_page_asks_quote_or_sale_with_two_buttons_and_the_answer_reads_the_staged_chat(scene):
    supplier(scene, "Mayoreo Sol")
    document_id = stage(scene)
    asked = scene.say(button=f"upload:{document_id}")
    [(kind, body)] = asked
    assert kind == "buttons" and "¿Es una cotización o una venta?" in body["body"] and [b["label"] for b in body["buttons"]] == ["Cotización", "Venta"] and scene.model.calls == 0
    scene.model.will(reading(**FULL))
    sent = scene.say(button=body["buttons"][0]["id"])
    assert MESSAGE in scene.model.shown[-1] and any(b.get("buttons") for _, b in sent) and "Julián Rivas Carmona" in sent[-1][1]["body"]
    assert chat_upload.staged_text(scene.conn, scene.storage, scene.tenant, scene.person, document_id) is None          # read: not kept
    scene.say(button=proposal_button(sent, "ok"))
    assert scene.rows("SELECT type FROM operations WHERE tenant_id = %s AND destination = 'Cancún'")[0][0] == "quote"
    assert scene.rows("SELECT count(*) FROM documents WHERE tenant_id = %s AND operation_id IS NOT NULL")[0][0] == 0   # and no file of the chat went into the client's file


def test_a_sale_is_read_as_a_sale_and_a_typed_word_answers_the_question(scene):
    supplier(scene, "Mayoreo Sol")
    scene.say(button=f"upload:{stage(scene)}")
    scene.model.will(reading(**FULL))
    sent = scene.say("venta")
    assert scene.model.calls == 1 and "Ya tengo la venta de Julián Rivas Carmona" in sent[-1][1]["body"] and "¿En qué moneda es?" in sent[-1][1]["body"]          # a sale lacks what a quote does not


def test_a_staged_chat_that_is_not_theirs_or_is_gone_is_said_not_asked(scene):
    other = make_salesperson(scene.conn, scene.tenant)
    theirs = stage(scene, person=other)
    assert "ya no está disponible" in scene.say(button=f"upload:{theirs}")[0][1]["body"]
    assert "ya no está disponible" in scene.say(button="upload:999999")[0][1]["body"] and scene.question_id() is None


def test_a_spent_budget_while_reading_the_chat_asks_the_same_question_again_and_keeps_the_chat(scene):
    supplier(scene, "Mayoreo Sol")
    document_id = stage(scene)
    scene.say(button=f"upload:{document_id}")
    scene.model.will(spend.BudgetExceeded("daily cap"))
    sent = scene.say("cotización")
    assert "¿Es una cotización o una venta?" in sent[0][1]["body"] and chat_upload.staged_text(scene.conn, scene.storage, scene.tenant, scene.person, document_id) == CHAT


def test_the_same_staged_chat_read_twice_by_a_turn_that_ran_before_makes_one_draft_and_one_reading(scene):
    from staff_bot_v2 import register_flow
    from staff_bot_v2.operation_data import Kind
    supplier(scene, "Mayoreo Sol")
    document_id = stage(scene)
    scene.model.will(reading(**FULL))
    args = (scene.conn, scene.model, scene.person_state(), CHAT, [], Kind.QUOTE)
    register_flow.register_step(*args, today=date(2026, 9, 29), turn_key=f"chat-{document_id}", storage=scene.storage)
    register_flow.register_step(*args, today=date(2026, 9, 29), turn_key=f"chat-{document_id}", storage=scene.storage)
    assert scene.model.calls == 1 and scene.rows("SELECT count(*) FROM drafts WHERE tenant_id = %s AND source_turn = 'chat-" + str(document_id) + "'")[0][0] == 1


# ---- the daily clean-up ----

def test_a_staged_chat_nobody_answered_is_deleted_after_its_question_died_and_nothing_else_is(scene):
    old, recent = stage(scene, CHAT + " viejo"), stage(scene, CHAT + " reciente")
    from staff_bot_v2.contracts import DocumentType
    from staff_bot_v2.nodes.save_document import save_document
    from staff_bot_v2.tests.test_turn import PDF
    pending_pdf = save_document(scene.conn, scene.storage, scene.tenant, operation_id=None, doc_type=DocumentType.OTHER, file_name="otro.pdf", uploaded_by=scene.person, content=PDF + b"\n%9", mime="application/pdf")
    scene.conn.execute("UPDATE documents SET created_at = now() - interval '9 days' WHERE id IN (%s, %s)", (old, pending_pdf.id))
    scene.conn.commit()
    maintenance.prune_chat_uploads(scene.conn, scene.storage)
    ids = [r[0] for r in scene.rows("SELECT id FROM documents WHERE tenant_id = %s")]
    assert old not in ids and recent in ids and pending_pdf.id in ids


# ---- the person can find out (document 34 C) ----

@pytest.mark.parametrize("text", ["zip", "/zip", "/chat", "/CHAT", "ZIP", "el zip", "Tengo un zip", "export", "Exportar", "exportación", "chat", "subir un chat", "Subir conversación", "tengo una conversación exportada", "¡zip!", " zip. "])
def test_the_words_that_ask_for_the_link_are_recognised_with_accents_case_and_punctuation_ignored(text):
    from staff_bot_v2.nodes.shortcuts import asks_for_the_upload_link
    assert asks_for_the_upload_link(text) is True
    assert resolve_shortcut(text=text, button_id=None, pending=None, queue=[], has_files=False) == Shortcut("upload_link")


@pytest.mark.parametrize("text", ["subir", "tengo un pdf", "el export de Julián tiene el precio de 48 mil", "registra el chat de Julián", "zip de Julián", "hola", "mándame el itinerario", "chateamos mañana"])
def test_a_longer_message_or_another_request_that_mentions_the_word_is_not_a_request_for_the_link(text):
    from staff_bot_v2.nodes.shortcuts import asks_for_the_upload_link
    assert asks_for_the_upload_link(text) is False
    assert resolve_shortcut(text=text, button_id=None, pending=None, queue=[], has_files=False) != Shortcut("upload_link")


def test_the_greeting_says_what_it_reads_and_offers_the_link_as_a_button_and_as_a_word(scene, monkeypatch):
    monkeypatch.setenv(download_links.SECRET_ENV, "s" * 32)
    [(kind, body)] = scene.say("Hola")
    assert kind == "buttons" and [(b["label"], b["id"]) for b in body["buttons"]] == [("Subir un chat", "help:upload")] and scene.model.calls == 0
    for fact in ("PDF", "captura", "chat exportado de WhatsApp", "escribe *chat* o *export*", "te envío el enlace", "nota de voz", "texto copiado"):
        assert fact in body["body"]
    assert body["body"].count("\n• ") == 14 and len(body["body"]) <= 1024 and "/chat" not in body["body"]          # a list of what it does, inside the 1024 characters of a button message
    [(kind, link)] = scene.say(button="help:upload")                                       # the tap gives the same link as the word, with no model
    assert kind == "text" and "/subir/" in link["body"] and scene.model.calls == 0


def test_the_word_gives_the_link_while_a_question_waits_and_leaves_the_question_open(scene, monkeypatch):
    monkeypatch.setenv(download_links.SECRET_ENV, "s" * 32)
    supplier(scene, "Mayoreo Sol")
    scene.say(button=f"upload:{stage(scene)}")                                              # a question is open: quote or sale
    question = scene.question_id()
    [(kind, link)] = scene.say("zip")
    assert "/subir/" in link["body"] and scene.question_id() == question


def test_the_greeting_says_that_the_link_of_a_quote_is_read_too():
    from staff_bot_v2 import wording
    assert "enlace de la cotización" in wording.GREETING_TEXT           # document 35: said only once the reader was live and verified in production


def test_not_understanding_teaches_the_word_at_the_moment_a_person_is_lost(scene):
    from staff_bot_v2 import wording
    from staff_bot_v2.contracts import Result, ResultType
    [message] = wording.result_messages(Result(type=ResultType.UNCLEAR, data={}))
    assert "escribe *chat* o *export*" in message.body and wording.WAYS_IN in message.body



IPHONE = "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.0 Mobile/15E148 Safari/604.1"


def test_every_visit_and_upload_leaves_a_trace_with_the_device_and_never_the_token_the_name_or_the_content(site, caplog):
    import logging
    caplog.set_level(logging.INFO, logger="staff_bot_v2.webhook")
    token = token_of(site)
    site.client.get(f"/subir/{token}", headers={"User-Agent": IPHONE})
    upload(site, token, b"PK Valerie Bala quiere ir a Cancun but this is not a zip", name="WhatsApp Chat - Valerie Bala.zip")   # looks like a zip, is not one: refused, and the refusal is traced too
    site.client.post(f"/subir/{token}", data={}, content_type="multipart/form-data", headers={"User-Agent": "Mozilla/5.0 (Linux; Android 14) Chrome/120"})
    lines = [r.getMessage() for r in caplog.records if r.getMessage().startswith("upload page")]
    assert lines[0] == "upload page: GET -> 200 device=ios" and "POST -> 400" in lines[2] and "ext=zip" in lines[2] and "bytes=" in lines[2]
    assert "the file was refused: No pude abrir ese .zip" in lines[1] and "device=android" in lines[-1] and "ext=-" in lines[-1]
    everything = " ".join(r.getMessage() for r in caplog.records)
    assert token not in everything and "Valerie" not in everything and "Cancun" not in everything                                  # no credential, no client's name, no content


def test_the_web_process_prints_the_info_lines_of_our_own_code_and_not_those_of_the_libraries(monkeypatch, capfd):
    """Under gunicorn nothing configured the logging, so every `log.info` of the web code was dropped (the upload page's trace never showed)."""
    import logging
    from staff_bot_v2 import service
    root, ours = logging.getLogger(), logging.getLogger("staff_bot_v2")
    saved = (root.handlers[:], root.level, ours.level)
    root.handlers.clear()                                                                          # as under gunicorn: no handler, the default level
    root.setLevel(logging.WARNING)
    monkeypatch.delenv("LOG_LEVEL", raising=False)
    try:
        service.configure_web_logging()
        logging.getLogger("staff_bot_v2.webhook").info("upload page: GET -> 200 device=ios")
        logging.getLogger("httpx").info("a library's INFO line")
        printed = capfd.readouterr().err
        assert "upload page: GET -> 200 device=ios" in printed and "a library's INFO line" not in printed
    finally:
        root.handlers[:], root.level = saved[0], saved[1]
        ours.setLevel(saved[2])


def test_the_page_is_one_tap_target_that_uploads_by_itself_with_nothing_that_can_stay_silent(site):
    """Gisela's iPhone (iOS 18.7, plain Safari) loaded the page and never sent the form while an Android did (2026-10-05). The page had two buttons and a `required` field whose bubble a phone shows poorly, and
    an `accept` list that iOS pickers read their own way: now ONE label is the button with the file input lying over it, no `accept`, no `required`, the choice submits by itself, and a no-script fallback."""
    page = site.client.get(f"/subir/{token_of(site)}").get_data(as_text=True)
    assert page.count('type="file"') == 1 and 'name="archivo"' in page and "accept=" not in page and "required" not in page          # nothing that can silently refuse
    assert '<label class="pick">' in page and "addEventListener('change'" in page and ".submit()" in page                              # the choice is the upload
    assert "<noscript><button type=\"submit\">" in page and page.count("<button") == 1                                                # the only button is the no-script fallback
    assert "onsubmit" not in page                                                                                                     # the inline handler that disabled the button is gone
