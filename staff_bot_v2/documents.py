# -*- coding: utf-8 -*-
"""Pure helpers of the documents subgraph (document 09, slice 1): `validate_file`
and `compute_fingerprint`. No database, no model, no network.

`validate_file` implements rule DOC-09: type validation by REAL signature, an
allowlist and a maximum size. The declared MIME type and the file name come
from the sender (Twilio passes on what WhatsApp says), so neither is trusted:
the first bytes of the content have to match the declared type. A file that
says "PDF" and starts like an executable is rejected, and so is one whose
content is a different allowed type than the one it declares.

Signatures (offset 0 unless noted), from the Wikipedia "List of file
signatures", checked 2026-09-28:
  PDF   25 50 44 46 2D                      ("%PDF-")
  JPEG  FF D8 FF                            (JFIF, Exif and raw variants all share it)
  PNG   89 50 4E 47 0D 0A 1A 0A
  WebP  "RIFF" + 4 size bytes + "WEBP"      (marker at offset 8)
  ZIP   50 4B 03 04                         (an empty or spanned zip is not accepted)
Plain text has no signature: it is checked as UTF-8 with no NUL bytes.

Decisions that are ours, not a source's (reversible, document 09):
- The allowlist is only what the bot can use today: PDF, JPEG, PNG, WebP, an
  exported chat (.txt or .zip) and, since 2026-10-26 (Edgar), a Word `.docx`.
  The other Office files (the old binary .doc, xlsx, pptx, and the
  macro-enabled .docm) are outside it even though WhatsApp allows them. A docx
  is a zip, so it is accepted only by its CONTENT (document 09, "Word, Excel
  and PowerPoint"): the archive must hold `[Content_Types].xml` and
  `word/document.xml`, must not hold a macro project (`vbaProject.bin`), and
  has at most `MAX_DOCX_ENTRIES` entries. Only the archive's index is read here
  (`zipfile` does not decompress to list it); whoever reads the text bounds
  how much it decompresses (`prepare_material`).
- The zip's CONTENTS are not inspected here. Whoever reads an exported chat
  has to bound how much it decompresses; no number is set because no source
  backs one.
- The maximum is 16 MB (document 09). `[NEEDS CLARIFICATION]` Twilio's media
  guidance (twilio.com/docs/whatsapp/guidance-whatsapp-media-messages) now
  says 20 MB in general and 5 MB for images; it doesn't say which applies to
  inbound files. 16 MB is the lower, safe figure until that is measured.

`compute_fingerprint` is the SHA-256 the `documents.fingerprint` column holds
(document 19), for "already had it" (rule DOC-08). The duplicate CHECK itself
is `check_duplicate`, a later node.

Nothing in this file imports `langgraph` or `langchain`.
"""
from __future__ import annotations

import hashlib
import io
import zipfile
from dataclasses import dataclass
from enum import StrEnum

MAX_FILE_BYTES = 16 * 1024 * 1024  # document 09
DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
MAX_DOCX_ENTRIES = 1000  # ours, adjustable: a real quote with a few pictures has tens of entries


class FileRejection(StrEnum):
    """Why a file was refused. The user-facing wording belongs to `respond`'s
    templates; this only says which rule tripped."""
    EMPTY = "empty"
    TOO_LARGE = "too_large"
    TYPE_NOT_ALLOWED = "type_not_allowed"
    SIGNATURE_MISMATCH = "signature_mismatch"
    NOT_TEXT = "not_text"


@dataclass(frozen=True)
class FileCheck:
    ok: bool
    mime: str | None = None  # the accepted, normalized type (only when ok)
    rejection: FileRejection | None = None


# Declared MIME types that mean the same thing as an allowed one.
_MIME_ALIASES = {"image/jpg": "image/jpeg", "image/pjpeg": "image/jpeg"}

ALLOWED_MIMES = frozenset({
    "application/pdf", "image/jpeg", "image/png", "image/webp",
    "application/zip", "text/plain", DOCX_MIME,
})


def _normalize_mime(declared_mime: str) -> str:
    """`Application/PDF; charset=binary` -> `application/pdf`."""
    mime = (declared_mime or "").split(";", 1)[0].strip().lower()
    return _MIME_ALIASES.get(mime, mime)


def _matches_signature(mime: str, content: bytes) -> bool:
    if mime == "application/pdf":
        return content.startswith(b"%PDF-")
    if mime == "image/jpeg":
        return content.startswith(b"\xff\xd8\xff")
    if mime == "image/png":
        return content.startswith(b"\x89PNG\r\n\x1a\n")
    if mime == "image/webp":
        return content[:4] == b"RIFF" and content[8:12] == b"WEBP"
    if mime == "application/zip":
        return content.startswith(b"PK\x03\x04")
    if mime == DOCX_MIME:
        return content.startswith(b"PK\x03\x04") and _is_word_archive(content)
    raise ValueError(f"no signature rule for {mime}")  # ALLOWED_MIMES and this drifted apart


def _is_word_archive(content: bytes) -> bool:
    """A docx is a zip with `[Content_Types].xml` and the `word/` folder's main part, and no macro project (document 09). Reads the archive's index only."""
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            entries = archive.infolist()
    except (zipfile.BadZipFile, zipfile.LargeZipFile, ValueError, OSError):
        return False
    if len(entries) > MAX_DOCX_ENTRIES:
        return False
    names = {entry.filename for entry in entries}
    if "[Content_Types].xml" not in names or "word/document.xml" not in names:
        return False
    return not any(name.lower().endswith("vbaproject.bin") for name in names)


def _is_utf8_text(content: bytes) -> bool:
    if b"\x00" in content:
        return False
    try:
        content.decode("utf-8-sig")  # WhatsApp chat exports may start with a BOM
    except UnicodeDecodeError:
        return False
    return True


def validate_file(declared_mime: str, content: bytes) -> FileCheck:
    """Rule DOC-09. The file name is deliberately not a parameter: it is not
    used to decide anything."""
    if len(content) == 0:
        return FileCheck(False, rejection=FileRejection.EMPTY)
    if len(content) > MAX_FILE_BYTES:
        return FileCheck(False, rejection=FileRejection.TOO_LARGE)

    mime = _normalize_mime(declared_mime)
    if mime not in ALLOWED_MIMES:
        return FileCheck(False, rejection=FileRejection.TYPE_NOT_ALLOWED)

    if mime == "text/plain":
        if not _is_utf8_text(content):
            return FileCheck(False, rejection=FileRejection.NOT_TEXT)
        return FileCheck(True, mime=mime)

    if not _matches_signature(mime, content):
        return FileCheck(False, rejection=FileRejection.SIGNATURE_MISMATCH)
    return FileCheck(True, mime=mime)


def compute_fingerprint(content: bytes) -> str:
    """SHA-256 of the content, lowercase hex (64 characters). Depends only on
    the bytes: the name, the type and who sent it don't change it (rule DOC-08)."""
    return hashlib.sha256(content).hexdigest()
