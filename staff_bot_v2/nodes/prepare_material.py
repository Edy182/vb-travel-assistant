# -*- coding: utf-8 -*-
"""`prepare_material`, the code step before `read_material` (document 06, "Retrieval"; document 34, section A): the attachments of a registration become TEXT, so what is read, checked and asked
afterwards (REG-08, REG-10, the drafts, the doubts) does not change.

It reads two kinds of attachment with no model:

- **`text/plain`**: an exported chat or any text file (as before). It cannot arrive through Twilio (document 34, "what turned out false"); it is kept for the day it can (the upload page).
- **A PDF that has a text layer**: its text is extracted locally with `pypdf` (document 34, D1). The text of a PDF made by a wholesaler's system is exact, so `read_material`'s rule that every value must appear
  literally in the material keeps its meaning, which it would not over a picture of the page. A PDF with little or no text is a SCANNED one: it is not read here (a model has to look at it: document 34, D3,
  not built) and the person is told, so nothing is silently lost.

**Images and scanned PDFs are only SELECTED here** (`Prepared.for_model`): the model call is `transcribe_document`'s, made by the caller after the idempotency check of the turn, so a re-run of a dead turn does not pay twice
(document 34 D3). Selection is where the identity-document rule starts (D4): a file whose name suggests an ID, or an image or scan sent with a message that says so, is NOT selected, and a cap on how many are (`MAX_MODEL_FILES`).

Everything else (a zip, a corrupted file, one over the caps) is said, never guessed: the registration goes on with the text of the message, or stops and says what was not read.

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
from staff_bot_v2.nodes.transcribe_document import suspected_identity

log = logging.getLogger(__name__)

MAX_FILES = 5                       # per message (document 34, D2)
MAX_PDF_PAGES = 10
MAX_PDF_BYTES = 5 * 1024 * 1024
MIN_CHARS_PER_PAGE = 80             # below this on average a PDF is taken as scanned (a guess; see the docstring)
# A PAGE whose text layer is not text sends the whole PDF to the model like a scan (Anthropic reads every page as an image plus its text anyway). Three signals, the ones pdf-inspector and OCRmyPDF's «force» mode are built on: glyph codes
# (little letters), the replacement character U+FFFD (a font that could not be decoded) and `(cid:N)` marks. ALL THREE THRESHOLDS ARE GUESSES; the only real sample is Gisela's Punta Cana PDF (2026-10-05): 28,000 characters and
# 3% letters («/0/1/2/3…», fonts with no unicode map), while a wholesaler's text page is above 60%. A page with fewer than `MIN_CHARS_TO_JUDGE` characters is not judged (a cover, a photo with a caption). Replace them with more samples.
MIN_LETTER_SHARE = 0.25
MIN_CHARS_TO_JUDGE = 150
MAX_REPLACEMENT_SHARE = 0.05
MAX_CID_MARKS = 3
MAX_STREAM_BYTES = 20_000_000       # what pypdf may decompress from one stream (its own default is 75 MB)
MAX_TEXT_FILE_CHARS = wording.MAX_TEXT_CHARS * 40
MAX_MODEL_FILES = 3                 # images and scans a model reads for one message (one call; cost and the lease of a turn)
MAX_IMAGE_BYTES = 5 * 1024 * 1024   # Twilio's own limit for an image
IMAGE_TYPES = frozenset({"image/jpeg", "image/png", "image/webp"})
ID_NOTE = "parece una identificación y no las leo; si quieres guardarla dime «guarda el pasaporte de Julián»"


@dataclass(frozen=True)
class ModelFile:
    name: str
    kind: str                       # "image" or "pdf"
    media_type: str
    path: str


@dataclass(frozen=True)
class Prepared:
    text: str                       # everything that could be read, joined; "" when nothing
    notes: tuple[str, ...]          # one line per attachment that was NOT read, with the reason
    unread: bool                    # at least one attachment was not read
    for_model: tuple[ModelFile, ...] = ()   # images and scanned PDFs that `transcribe_document` has to read
    read_locally: tuple[ModelFile, ...] = ()   # PDFs whose text layer was read here: with the ones a model read, the source files a registration keeps (document 34 D10)


def _safe_name(name: str) -> str:
    cleaned = re.sub(r"[^\w .()\-]", "", name or "", flags=re.UNICODE).strip()
    return (cleaned[:50] or "archivo")


SCANNED = "scanned"


def _pdf_text(raw: bytes) -> tuple[str | None, str | None]:
    """(the text, None), (None, why not) or (None, `SCANNED`): a PDF with almost no text goes to the model. `why` is a phrase that finishes "No leí «x.pdf»: ..." """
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
        page_texts = [(page.extract_text() or "") for page in reader.pages]
        text = "\n".join(page_texts).strip()
    except Exception:  # noqa: BLE001 - a corrupted or hostile PDF is a reason to say so, never to fail the turn
        log.warning("a PDF could not be opened", exc_info=True)
        return None, "no pude abrirlo"
    if len(text) < MIN_CHARS_PER_PAGE * max(pages, 1):
        return None, SCANNED
    if any(_text_layer_is_garbled(page_text) for page_text in page_texts):   # plenty of «text» that is not text, on ANY page: the model reads the pages as images
        return None, SCANNED
    return text, None


def _text_layer_is_garbled(page_text: str) -> bool:
    """One page's text is not text: glyph codes (few letters), replacement characters or `(cid:N)` marks. A page with very little text is not judged."""
    visible = [char for char in page_text if not char.isspace()]
    if len(visible) < MIN_CHARS_TO_JUDGE:
        return False
    return (sum(char.isalpha() for char in visible) < MIN_LETTER_SHARE * len(visible)
            or visible.count("�") > MAX_REPLACEMENT_SHARE * len(visible)
            or page_text.count("(cid:") >= MAX_CID_MARKS)


def _select_for_model(chosen: list[ModelFile], candidate: ModelFile, message: str) -> str | None:
    """Adds the file to those a model reads; None when it was added, else why it was not: the message that came with a PICTURE or a scan says it is an identity document (document 34 D4), or the cap."""
    if suspected_identity("", message or ""):
        return ID_NOTE
    if len(chosen) >= MAX_MODEL_FILES:
        return f"leo hasta {MAX_MODEL_FILES} imágenes por mensaje"
    chosen.append(candidate)
    return None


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
    for_model: list[ModelFile] = []
    read_locally: list[ModelFile] = []
    for name, file in readable:
        mime, path = file.get("mime"), file.get("path")
        body = reason = None
        if not path:
            reason = "no me llegó el archivo"
        elif suspected_identity(name, ""):
            reason = ID_NOTE
        elif mime in IMAGE_TYPES:
            if (file.get("size_bytes") or 0) > MAX_IMAGE_BYTES:
                reason = f"pesa más de {MAX_IMAGE_BYTES // (1024 * 1024)} MB; mándame una captura más ligera"
            else:
                reason = _select_for_model(for_model, ModelFile(name, "image", mime, path), text)
        elif mime == "text/plain":
            with open(path, "rb") as handle:
                body = handle.read(MAX_TEXT_FILE_CHARS).decode("utf-8", errors="replace")
        elif mime == "application/pdf":
            with open(path, "rb") as handle:
                raw = handle.read(MAX_PDF_BYTES + 1)
            body, reason = _pdf_text(raw)
            if body is not None:
                read_locally.append(ModelFile(name, "pdf", "application/pdf", path))
            if reason == SCANNED:
                body, reason = None, _select_for_model(for_model, ModelFile(name, "pdf", "application/pdf", path), text)
        else:
            reason = "no leo este tipo de archivo; mándame una captura, un PDF o el texto"
        if body is None and reason is None:
            continue                  # selected for the model: its text comes later
        if body is None:
            notes.append(f"No leí «{name}»: {reason}.")
        else:
            parts.append(f"[Archivo: {name}]\n{body}" if labelled else body)
    return Prepared("\n\n".join(parts), tuple(notes), bool(notes), tuple(for_model), tuple(read_locally))


__all__ = ["ID_NOTE", "MAX_FILES", "MAX_MODEL_FILES", "MAX_PDF_BYTES", "MAX_PDF_PAGES", "MIN_CHARS_PER_PAGE", "ModelFile", "Prepared", "prepare_material"]
