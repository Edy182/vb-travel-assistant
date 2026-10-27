# -*- coding: utf-8 -*-
"""Tests for documents.py. Pure functions: no database, no model, so unlike
most of this suite they never skip. The PNG and the zip are real (built with
`zlib` and `zipfile`); the PDF, JPEG and WebP are minimal byte strings that
carry the real signature, which is all `validate_file` looks at."""
import io
import struct
import zipfile
import zlib

import pytest

from staff_bot_v2 import documents
from staff_bot_v2.documents import FileRejection, compute_fingerprint, validate_file


def _png() -> bytes:
    def chunk(kind: bytes, data: bytes) -> bytes:
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body))

    header = struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0)
    pixels = zlib.compress(b"\x00\xff\x00\x00")
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", pixels) + chunk(b"IEND", b"")


def _zip() -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as z:
        z.writestr("_chat.txt", "12/09/2026, 10:00 - Ana: hola")
    return buffer.getvalue()


PDF = b"%PDF-1.4\n1 0 obj\n<< /Type /Catalog >>\nendobj\ntrailer\n<< /Root 1 0 R >>\n%%EOF\n"
JPEG = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00\xff\xd9"
WEBP = b"RIFF" + struct.pack("<I", 12) + b"WEBPVP8 " + struct.pack("<I", 0)
TEXT = "12/09/2026, 10:00 - Ana: Cancún del 9 al 11".encode("utf-8")


@pytest.mark.parametrize("mime, content", [
    ("application/pdf", PDF),
    ("image/jpeg", JPEG),
    ("image/png", _png()),
    ("image/webp", WEBP),
    ("application/zip", _zip()),
    ("text/plain", TEXT),
])
def test_each_allowed_type_passes_with_its_real_signature(mime, content):
    check = validate_file(mime, content)
    assert check.ok is True and check.mime == mime and check.rejection is None


def test_the_declared_type_is_normalized():
    assert validate_file("Application/PDF; charset=binary", PDF).mime == "application/pdf"
    assert validate_file("image/jpg", JPEG).mime == "image/jpeg"  # WhatsApp/Twilio alias


def test_a_file_that_declares_pdf_but_is_an_executable_is_rejected():
    check = validate_file("application/pdf", b"MZ\x90\x00\x03\x00\x00\x00" + b"\x00" * 100)
    assert check.ok is False and check.rejection == FileRejection.SIGNATURE_MISMATCH


def test_content_that_is_a_different_allowed_type_than_declared_is_rejected():
    # Neither the label nor the content is trusted on its own.
    assert validate_file("application/pdf", JPEG).rejection == FileRejection.SIGNATURE_MISMATCH
    assert validate_file("image/png", PDF).rejection == FileRejection.SIGNATURE_MISMATCH


def test_a_webp_needs_the_webp_marker_not_just_riff():
    wav_like = b"RIFF" + struct.pack("<I", 12) + b"WAVEfmt " + struct.pack("<I", 0)  # RIFF, but audio
    assert validate_file("image/webp", wav_like).rejection == FileRejection.SIGNATURE_MISMATCH


def test_an_empty_zip_is_not_accepted():
    empty_zip = b"PK\x05\x06" + b"\x00" * 18  # a valid but empty archive has a different signature
    assert validate_file("application/zip", empty_zip).rejection == FileRejection.SIGNATURE_MISMATCH


@pytest.mark.parametrize("mime", [
    "application/vnd.ms-word.document.macroEnabled.12",  # docm: macros
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",  # xlsx: not yet (document 09)
    "application/msword",
    "application/x-msdownload",
    "video/mp4",
    "",
])
def test_types_outside_the_allowlist_are_rejected_even_with_a_valid_zip_inside(mime):
    assert validate_file(mime, _zip()).rejection == FileRejection.TYPE_NOT_ALLOWED


def test_an_empty_file_is_rejected():
    assert validate_file("application/pdf", b"").rejection == FileRejection.EMPTY


def test_the_size_limit_is_inclusive():
    at_limit = PDF + b"\x00" * (documents.MAX_FILE_BYTES - len(PDF))
    assert len(at_limit) == documents.MAX_FILE_BYTES
    assert validate_file("application/pdf", at_limit).ok is True
    assert validate_file("application/pdf", at_limit + b"\x00").rejection == FileRejection.TOO_LARGE


def test_size_is_checked_before_anything_else_about_the_content():
    too_big = b"MZ" + b"\x00" * documents.MAX_FILE_BYTES  # also the wrong type
    assert validate_file("application/pdf", too_big).rejection == FileRejection.TOO_LARGE


def test_text_must_be_utf8_without_nul_bytes():
    assert validate_file("text/plain", b"\xef\xbb\xbf" + TEXT).ok is True  # BOM is fine
    assert validate_file("text/plain", TEXT + b"\x00").rejection == FileRejection.NOT_TEXT
    assert validate_file("text/plain", "Cancún".encode("latin-1")).rejection == FileRejection.NOT_TEXT
    assert validate_file("text/plain", PDF + b"\x00\xff").rejection == FileRejection.NOT_TEXT


def test_the_signature_table_and_the_allowlist_cover_the_same_types():
    # `_matches_signature` raises for a type it doesn't know: if someone adds
    # a MIME to ALLOWED_MIMES and forgets its signature, this fails loudly
    # instead of letting unchecked files through.
    for mime in documents.ALLOWED_MIMES - {"text/plain"}:
        documents._matches_signature(mime, b"")


def test_fingerprint_is_sha256_hex():
    # Known SHA-256 test vector for "abc" (FIPS 180-2 appendix B).
    assert compute_fingerprint(b"abc") == "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"


def test_the_same_bytes_have_the_same_fingerprint_and_one_byte_changes_it():
    assert compute_fingerprint(PDF) == compute_fingerprint(bytes(PDF))
    assert compute_fingerprint(PDF) != compute_fingerprint(PDF + b" ")
