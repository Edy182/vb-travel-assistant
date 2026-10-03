# -*- coding: utf-8 -*-
"""`prepare_material`, the code step before `read_material` (document 06, "Retrieval"; document 34, section A): the attachments of a registration become TEXT, so what is read, checked and asked
afterwards (REG-08, REG-10, the drafts, the doubts) does not change.

Today it reads two kinds of attachment, both with no model:

- **`text/plain`**: an exported chat or any text file (as before). It cannot arrive through Twilio (document 34, "what turned out false"); it is kept for the day it can (the upload page).
- **A PDF that has a text layer**: its text is extracted locally with `pypdf` (document 34, D1). The text of a PDF made by a wholesaler's system is exact, so `read_material`'s rule that every value must appear
  literally in the material keeps its meaning, which it would not over a picture of the page. A PDF with little or no text is a SCANNED one: it is not read here (a model has to look at it: document 34, D3,
  not built) and the person is told, so nothing is silently lost.

Everything else (images, zips, a corrupted file, one over the caps) is said, never guessed: the registration goes on with the text of the message, or stops and says what was not read.

**Bounds (document 34, D2), checked BEFORE the file is opened or read whole:** at most `MAX_FILES` files per message, a PDF of at most `MAX_PDF_BYTES` and `MAX_PDF_PAGES` pages. `pypdf` itself refuses a stream that
decompresses past `ZLIB_MAX_OUTPUT_LENGTH` (75 MB by default; lowered here, our PDFs are small) and its documentation warns that a huge content stream can need gigabytes of memory, which is why the size and page caps
come first ([pypdf, extract text](https://pypdf.readthedocs.io/en/stable/user/extract-text.html)). An encrypted PDF is refused, not decrypted.

**A heuristic with a name:** `MIN_CHARS_PER_PAGE` = 80 decides "scanned". It is a guess; the two real PDFs of the old bot's evaluation (`evals/crm/casos`) and the tests bracket it, and a real scanned sample will replace it.

The names of the files are written by other people: they are shortened and stripped to harmless characters before they go into a message to the person.

Nothing in this file imports `langgraph` or `langchain`.
"""
from __future__ import annotations

import io
import logging
import re
from dataclasses import dataclass

from staff_bot_v2 import wording

log = logging.getLogger(__name__)

MAX_FILES = 5                       # per message (document 34, D2)
MAX_PDF_PAGES = 10
MAX_PDF_BYTES = 5 * 1024 * 1024
MIN_CHARS_PER_PAGE = 80             # below this on average a PDF is taken as scanned (a guess; see the docstring)
MAX_STREAM_BYTES = 20_000_000       # what pypdf may decompress from one stream (its own default is 75 MB)
MAX_TEXT_FILE_CHARS = wording.MAX_TEXT_CHARS * 40


@dataclass(frozen=True)
class Prepared:
    text: str                       # everything that could be read, joined; "" when nothing
    notes: tuple[str, ...]          # one line per attachment that was NOT read, with the reason
    unread: bool                    # at least one attachment was not read


def _safe_name(name: str) -> str:
    cleaned = re.sub(r"[^\w .()\-]", "", name or "", flags=re.UNICODE).strip()
    return (cleaned[:50] or "archivo")


def _pdf_text(raw: bytes) -> tuple[str | None, str | None]:
    """(the text, None) or (None, why not). `why` is a phrase that finishes "No leí «x.pdf»: ..." """
    if len(raw) > MAX_PDF_BYTES:
        return None, f"pesa más de {MAX_PDF_BYTES // (1024 * 1024)} MB; mándame las páginas que importan"
    from pypdf import PdfReader
    from pypdf import filters as pypdf_filters
    pypdf_filters.ZLIB_MAX_OUTPUT_LENGTH = min(pypdf_filters.ZLIB_MAX_OUTPUT_LENGTH, MAX_STREAM_BYTES)
    try:
        reader = PdfReader(io.BytesIO(raw))
        if reader.is_encrypted:
            return None, "está protegido con contraseña"
        pages = len(reader.pages)
        if pages > MAX_PDF_PAGES:
            return None, f"tiene {pages} páginas y leo hasta {MAX_PDF_PAGES}; mándame las páginas que importan"
        text = "\n".join((page.extract_text() or "") for page in reader.pages).strip()
    except Exception:  # noqa: BLE001 - a corrupted or hostile PDF is a reason to say so, never to fail the turn
        log.warning("a PDF could not be opened", exc_info=True)
        return None, "no pude abrirlo"
    if len(text) < MIN_CHARS_PER_PAGE * max(pages, 1):
        return None, "parece escaneado (no trae texto) y todavía no leo escaneos ni imágenes"
    return text, None


def prepare_material(text: str, files: list[dict]) -> Prepared:
    """The message's own text first, then each attachment that can be read, in order; what could not be read is listed with its reason."""
    parts, notes = ([text.strip()] if text and text.strip() else []), []
    readable = []
    for position, file in enumerate(files or []):
        name = _safe_name(file.get("name") or "")
        if position >= MAX_FILES:
            notes.append(f"No leí «{name}»: leo hasta {MAX_FILES} archivos por mensaje.")
        else:
            readable.append((name, file))
    labelled = len(readable) > 1
    for name, file in readable:
        mime, path = file.get("mime"), file.get("path")
        body = reason = None
        if not path:
            reason = "no me llegó el archivo"
        elif mime == "text/plain":
            with open(path, "rb") as handle:
                body = handle.read(MAX_TEXT_FILE_CHARS).decode("utf-8", errors="replace")
        elif mime == "application/pdf":
            with open(path, "rb") as handle:
                raw = handle.read(MAX_PDF_BYTES + 1)
            body, reason = _pdf_text(raw)
        else:
            reason = "todavía no leo imágenes ni este tipo de archivo"
        if body is None:
            notes.append(f"No leí «{name}»: {reason}.")
        else:
            parts.append(f"[Archivo: {name}]\n{body}" if labelled else body)
    return Prepared("\n\n".join(parts), tuple(notes), bool(notes))


__all__ = ["MAX_FILES", "MAX_PDF_BYTES", "MAX_PDF_PAGES", "MIN_CHARS_PER_PAGE", "Prepared", "prepare_material"]
