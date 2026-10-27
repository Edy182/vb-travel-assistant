# -*- coding: utf-8 -*-
"""Word (.docx): accepted by its CONTENT (document 09, "Word, Excel and PowerPoint") and read locally by `prepare_material` (document 34, section A). Real Word archives are built here with `zipfile`; the hostile ones
(a DTD with entities, a UTF-16 part, a macro project, a part that decompresses past the cap) are built the same way. No database, no model."""
import io
import pathlib
import zipfile

import pytest

from staff_bot_v2 import documents
from staff_bot_v2.documents import DOCX_MIME, FileRejection, validate_file
from staff_bot_v2.nodes import prepare_material as pm
from staff_bot_v2.nodes.prepare_material import prepare_material

W_NS = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006"'
PROLOG = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
CANNOT_OPEN = "No leí «cotizacion.docx»: no pude abrirlo."
TOO_LONG = "No leí «cotizacion.docx»: es demasiado largo; mándame las partes que importan."


def archive(parts: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in parts.items():
            z.writestr(name, data)
    return buffer.getvalue()


def word(body: str = "", *, prolog: str = PROLOG, extra: dict[str, bytes] | None = None) -> bytes:
    document = f"{prolog}<w:document {W_NS}><w:body>{body}</w:body></w:document>"
    return archive({"[Content_Types].xml": b"<Types/>", "word/document.xml": document.encode("utf-8"), **(extra or {})})


def para(*runs: str) -> str:
    return "<w:p>" + "".join(f'<w:r><w:t xml:space="preserve">{run}</w:t></w:r>' for run in runs) + "</w:p>"


def attach(tmp_path: pathlib.Path, content: bytes, name: str = "cotizacion.docx", mime: str = DOCX_MIME) -> dict:
    path = tmp_path / f"f{abs(hash((name, len(content))))}"
    path.write_bytes(content)
    return {"name": name, "mime": mime, "size_bytes": len(content), "path": str(path)}


def read(tmp_path: pathlib.Path, content: bytes, *, name: str = "cotizacion.docx", text: str = ""):
    return prepare_material(text, [attach(tmp_path, content, name)])


# --- validate_file: by content, not by label -----------------------------------------------------------------------------------

def test_a_real_word_structure_is_accepted():
    check = validate_file(DOCX_MIME, word(para("hola")))
    assert check.ok is True and check.mime == DOCX_MIME


@pytest.mark.parametrize("content", [
    archive({"word/document.xml": b"<x/>"}),                          # no [Content_Types].xml
    archive({"[Content_Types].xml": b"<Types/>"}),                    # no main part: a plain zip or an xlsx under a Word label
    archive({"_chat.txt": b"12/09/2026, 10:00 - Ana: hola"}),         # an exported chat's zip under a Word label
    b"%PDF-1.7 not a zip",
    b"\xff\xd8\xff\xe0 not a zip",
    b"PK\x03\x04 but not an archive",
])
def test_something_that_is_not_a_word_structure_is_a_mismatch(content):
    assert validate_file(DOCX_MIME, content).rejection == FileRejection.SIGNATURE_MISMATCH


@pytest.mark.parametrize("name", ["word/vbaProject.bin", "WORD/VBAPROJECT.BIN"])
def test_a_word_with_a_macro_project_is_rejected_whatever_the_case_of_the_name(name):
    assert validate_file(DOCX_MIME, word(extra={name: b"\xd0\xcf\x11\xe0"})).rejection == FileRejection.SIGNATURE_MISMATCH


def test_a_word_with_more_entries_than_the_cap_is_rejected():
    many = {f"word/media/i{n}.png": b"x" for n in range(documents.MAX_DOCX_ENTRIES)}
    assert validate_file(DOCX_MIME, word(extra=many)).rejection == FileRejection.SIGNATURE_MISMATCH


def test_a_word_under_a_pdf_label_is_a_mismatch():
    assert validate_file("application/pdf", word()).rejection == FileRejection.SIGNATURE_MISMATCH


@pytest.mark.parametrize("mime", [
    "application/vnd.ms-word.document.macroEnabled.12",                    # docm
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",   # xlsx: not yet (document 09)
    "application/msword",                                                  # the old binary .doc
])
def test_the_other_office_types_stay_outside_the_allowlist(mime):
    assert validate_file(mime, word()).rejection == FileRejection.TYPE_NOT_ALLOWED


# --- prepare_material: the text of word/document.xml ----------------------------------------------------------------------------

def test_a_word_quote_is_read_with_its_paragraphs_and_its_table(tmp_path):
    table = ("<w:tbl><w:tr><w:tc>" + para("Hotel") + "</w:tc><w:tc>" + para("Bahía Príncipe Grand Cobá") + "</w:tc></w:tr>"
             "<w:tr><w:tc>" + para("Total") + "</w:tc><w:tc>" + para("$74,350.00") + "</w:tc></w:tr></w:tbl>")
    prepared = read(tmp_path, word(para("Cotización para ", "Lorena Gutiérrez") + table + para("2 adultos y 2 menores")), text="registra esto")
    assert prepared.notes == () and not prepared.unread
    assert prepared.text == "registra esto\n\nCotización para Lorena Gutiérrez\nHotel\tBahía Príncipe Grand Cobá\nTotal\t$74,350.00\n2 adultos y 2 menores"
    assert [(f.name, f.kind, f.media_type) for f in prepared.read_locally] == [("cotizacion.docx", "docx", DOCX_MIME)] and prepared.for_model == ()


def test_tabs_and_line_breaks_are_text_but_a_tab_stop_of_the_formatting_is_not(tmp_path):
    body = ('<w:p><w:pPr><w:tabs><w:tab w:val="left" w:pos="720"/></w:tabs></w:pPr>'
            "<w:r><w:t>Salida</w:t><w:tab/><w:t>20 dic</w:t><w:br/><w:t>Regreso 25 dic</w:t></w:r></w:p>")
    assert read(tmp_path, word(body)).text == "Salida\t20 dic\nRegreso 25 dic"


def test_deleted_text_is_not_read_and_inserted_text_is(tmp_path):
    body = "<w:p><w:r><w:t>Precio </w:t></w:r><w:del><w:r><w:delText>$50,000</w:delText></w:r></w:del><w:ins><w:r><w:t>$45,000</w:t></w:r></w:ins></w:p>"
    assert read(tmp_path, word(body)).text == "Precio $45,000"


def test_a_text_box_is_read_once_not_twice(tmp_path):
    box = ("<w:p><w:r><mc:AlternateContent><mc:Choice Requires=\"wps\"><w:txbxContent>" + para("Oferta hasta el 30") + "</w:txbxContent></mc:Choice>"
           "<mc:Fallback><w:txbxContent>" + para("Oferta hasta el 30") + "</w:txbxContent></mc:Fallback></mc:AlternateContent></w:r></w:p>")
    assert read(tmp_path, word(box)).text.count("Oferta hasta el 30") == 1


def test_a_word_with_only_pictures_says_there_is_no_text(tmp_path):
    prepared = read(tmp_path, word("<w:p><w:r><w:drawing/></w:r></w:p>"), name="foto.docx")
    assert prepared.text == "" and prepared.unread and prepared.notes[0].startswith("No leí «foto.docx»: no encontré texto")


def test_several_blank_paragraphs_do_not_pile_up(tmp_path):
    assert read(tmp_path, word(para("uno") + "<w:p/>" * 6 + para("dos"))).text == "uno\n\ndos"


# --- hostile input ---------------------------------------------------------------------------------------------------------------

def test_a_word_that_declares_a_dtd_with_entities_is_refused_before_it_is_parsed(tmp_path):
    bomb = '<!DOCTYPE lolz [<!ENTITY lol "lol"><!ENTITY lol2 "&lol;&lol;&lol;&lol;&lol;&lol;&lol;&lol;&lol;&lol;">]>'
    prepared = read(tmp_path, word(para("&lol2;"), prolog='<?xml version="1.0"?>' + bomb))
    assert prepared.text == "" and prepared.notes == (CANNOT_OPEN,)


def test_a_part_in_utf16_cannot_hide_a_dtd(tmp_path):
    document = ('<?xml version="1.0" encoding="UTF-16"?><!DOCTYPE x [<!ENTITY a "b">]><w:document ' + W_NS + "><w:body>" + para("x") + "</w:body></w:document>").encode("utf-16")
    assert read(tmp_path, archive({"[Content_Types].xml": b"<Types/>", "word/document.xml": document})).notes == (CANNOT_OPEN,)


def test_a_part_that_decompresses_past_the_cap_is_refused(tmp_path, monkeypatch):
    monkeypatch.setattr(pm, "MAX_DOCX_XML_BYTES", 2_000)
    assert read(tmp_path, word(para("x" * 5_000))).notes == (TOO_LONG,)


def test_a_word_with_more_text_than_the_cap_is_refused(tmp_path, monkeypatch):
    monkeypatch.setattr(pm, "MAX_DOCX_CHARS", 100)
    assert read(tmp_path, word(para("palabra " * 50))).notes == (TOO_LONG,)


def test_a_file_over_the_size_cap_is_refused_before_it_is_opened(tmp_path, monkeypatch):
    monkeypatch.setattr(pm, "MAX_DOCX_BYTES", 10)
    assert read(tmp_path, word(para("hola"))).notes == ("No leí «cotizacion.docx»: pesa más de 0 MB; mándame las partes que importan.",)


def test_a_word_with_a_macro_project_is_not_opened(tmp_path):
    prepared = read(tmp_path, word(para("hola"), extra={"word/vbaProject.bin": b"\xd0\xcf\x11\xe0"}))
    assert prepared.text == "" and prepared.notes == (CANNOT_OPEN,)


def test_a_password_protected_word_and_broken_ones_are_said_not_failed(tmp_path):
    protected = read(tmp_path, b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 64)
    assert protected.notes == ("No leí «cotizacion.docx»: está protegido con contraseña.",)
    assert read(tmp_path, b"PK\x03\x04 broken").notes == (CANNOT_OPEN,)
    assert read(tmp_path, word("<w:p><w:r><w:t>sin cerrar")).notes == (CANNOT_OPEN,)   # the body is never closed: not well-formed XML after the wrapper's own tags


def test_a_word_named_like_an_identity_document_is_not_read(tmp_path):
    prepared = read(tmp_path, word(para("CURP XXXX")), name="pasaporte.docx")
    assert prepared.text == "" and "identificación" in prepared.notes[0]


def test_a_word_next_to_a_pdf_and_a_text_file_keeps_each_one_labelled(tmp_path):
    prepared = prepare_material("estos", [attach(tmp_path, word(para("uno")), "a.docx"), attach(tmp_path, b"dos", "b.txt", "text/plain")])
    assert prepared.text.index("[Archivo: a.docx]") < prepared.text.index("[Archivo: b.txt]") and prepared.notes == ()
