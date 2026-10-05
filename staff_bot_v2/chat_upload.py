# -*- coding: utf-8 -*-
"""Uploading an exported WhatsApp chat (document 34, section B). Twilio does not deliver `.zip` or `.txt` over WhatsApp, so an exported chat can only arrive through a web page: the bot answers the file name
with a link, the person opens it from the same chat, picks the file with their phone's selector and the rest (the question, the summary, the confirmation) happens in WhatsApp again.

**The link is a capability URL** ([W3C TAG, "Good practices for capability URLs"](https://www.w3.org/TR/capability-urls/)): `https`, an unguessable signed token, it EXPIRES (one hour, decided in document 34 D8; the old
bot used 30 days), a `GET` has no side effect (it only shows the form), the page carries no third-party resource, sends `Referrer-Policy: no-referrer` and `X-Robots-Tag: noindex`, and answers `410 Gone` when expired. It can
do ONE thing: stage a chat for that person, who still has to say whether it is a quote or a sale and to confirm the summary in WhatsApp; it can never write an operation. Revoking every link at once is changing
`DOWNLOAD_LINK_SECRET` (the same secret as the document downloads, a different salt, so a token of one is not valid for the other).

**The file is read as OWASP's file-upload guidance says** ([cheat sheet](https://cheatsheetseries.owasp.org/cheatsheets/File_Upload_Cheat_Sheet.html): "ZIP files are not recommended since they can contain all types of files";
the size limit is applied AFTER decompression, safely): the type is decided by the file's real signature, never by its name or declared type; the name is never used; nothing is written to the web server's disk; a `.txt` is
accepted as it is (the page tells people to export WITHOUT media: smaller and safer) and a `.zip` is opened only like this: at most `MAX_ZIP_ENTRIES` entries, an encrypted one refused, only the LARGEST `.txt` entry is read, in memory, by a
reader that stops at `MAX_TEXT_BYTES` of text, and a compression ratio above `MAX_RATIO` refused. Everything else in the zip (the photos) is ignored, never extracted. The most recent part is what matters (the deal is at the end):
`read_material` keeps the last `MAX_MATERIAL_CHARS`, so that is what is staged.

**Staging, not keeping.** The text is stored as a pending document of the person under a reserved name (`UPLOAD_PREFIX`), the question asks "¿cotización o venta?", and the staged file is deleted as soon as the chat has been read
(document 34 D10: an exported chat is never kept). At most `MAX_OPEN_UPLOADS` are waiting per person; one nobody answers is deleted by the daily job (`maintenance.prune_chat_uploads`).

Nothing in this file imports `langgraph` or `langchain`.
"""
from __future__ import annotations

import io
import time
import uuid
import zipfile

from itsdangerous import BadSignature, URLSafeSerializer

from staff_bot_v2 import download_links, inbound
from staff_bot_v2.contracts import DocumentType
from staff_bot_v2.nodes.read_material import MAX_MATERIAL_CHARS
from staff_bot_v2.nodes.save_document import save_document

SALT = "staff-bot-v2-chat-upload"
VALID_SECONDS = 3600                 # document 34 D8
MAX_UPLOAD_BYTES = 25 * 1024 * 1024  # the size of the request body of the upload route, and of what the page accepts
MAX_ZIP_ENTRIES = 10_000
MAX_TEXT_BYTES = 20 * 1024 * 1024    # what is read out of the one `.txt` of a zip
MAX_RATIO = 100                      # uncompressed / compressed of that entry: a chat compresses about 5 to 10 times
MAX_OPEN_UPLOADS = 3
UPLOAD_PREFIX = "__chat_upload__"
STAGED_DAYS = 8                      # a question lives 7 days (`QUESTION_LIFETIME_DAYS`); the staged text one day more
PAGE_EXPIRED = "Este enlace expiró. Mándale al bot el nombre del archivo otra vez y te da uno nuevo."


class ChatUploadError(ValueError):
    """The file cannot be used. `str(error)` is a sentence for the person."""


# ---- the link ----

def create_token(tenant_id: int, salesperson_id: int, *, now: float | None = None, secret: str | None = None) -> str:
    issued = time.time() if now is None else now
    payload = {"t": int(tenant_id), "v": int(salesperson_id), "x": int(issued + VALID_SECONDS)}
    return URLSafeSerializer(secret or download_links.get_secret(), salt=SALT).dumps(payload)


def read_token(token: str, *, now: float | None = None, secret: str | None = None) -> tuple[int, int]:
    """(tenant, salesperson) the link was made for, or `download_links.LinkError` (`expired` set for one that WAS valid)."""
    try:
        payload = URLSafeSerializer(secret or download_links.get_secret(), salt=SALT).loads(token)
        tenant_id, salesperson_id, expires = int(payload["t"]), int(payload["v"]), int(payload["x"])
    except (BadSignature, KeyError, TypeError, ValueError):
        raise download_links.LinkError("Este enlace no es válido.") from None
    if (time.time() if now is None else now) > expires:
        raise download_links.LinkError(PAGE_EXPIRED, expired=True)
    return tenant_id, salesperson_id


def upload_url(token: str, base_url: str) -> str:
    return f"{base_url.rstrip('/')}/subir/{token}"


def link_reply(token: str, base_url: str) -> str:
    return ("Súbelo desde aquí, el enlace dura 1 hora:\n"
            f"{upload_url(token, base_url)}\n\n"
            "Al exportar el chat elige «Sin multimedia»: pesa mucho menos. Cuando lo subas sigo por aquí.")


# ---- reading the file ----

def _decode(raw: bytes) -> str:
    if b"\x00" in raw[:4096]:
        raise ChatUploadError("Ese archivo no parece un chat de texto.")
    return raw.decode("utf-8-sig", errors="replace")


def _largest_txt_of_a_zip(raw: bytes) -> bytes:
    try:
        archive = zipfile.ZipFile(io.BytesIO(raw))
    except zipfile.BadZipFile:
        raise ChatUploadError("No pude abrir ese .zip. Intenta exportar el chat otra vez, sin multimedia.") from None
    with archive:
        infos = archive.infolist()
        if len(infos) > MAX_ZIP_ENTRIES:
            raise ChatUploadError("Ese .zip trae demasiados archivos. Exporta el chat sin multimedia.")
        texts = [i for i in infos if not i.is_dir() and i.filename.lower().endswith(".txt")]
        if not texts:
            raise ChatUploadError("No encontré el texto del chat dentro del .zip. Exporta el chat otra vez.")
        chosen = max(texts, key=lambda i: i.file_size)
        if chosen.flag_bits & 0x1:
            raise ChatUploadError("Ese .zip está protegido con contraseña y no lo puedo abrir.")
        if chosen.compress_size and chosen.file_size / chosen.compress_size > MAX_RATIO:
            raise ChatUploadError("Ese .zip no parece un chat. Exporta el chat otra vez.")
        try:
            with archive.open(chosen) as handle:
                data = handle.read(MAX_TEXT_BYTES + 1)           # the bound is on what is READ, not on what the header says
        except (zipfile.BadZipFile, RuntimeError, NotImplementedError):
            raise ChatUploadError("No pude leer el chat dentro del .zip. Exporta el chat otra vez.") from None
        if len(data) > MAX_TEXT_BYTES:
            raise ChatUploadError("Ese chat es demasiado grande. Exporta solo una parte, sin multimedia.")
        return data


def read_chat_file(raw: bytes) -> str:
    """The text of an exported chat, from a `.txt` or a `.zip` decided BY ITS BYTES, cut to the most recent `MAX_MATERIAL_CHARS` characters. Raises `ChatUploadError`."""
    if not raw:
        raise ChatUploadError("El archivo venía vacío.")
    if len(raw) > MAX_UPLOAD_BYTES:
        raise ChatUploadError("Ese archivo es demasiado grande. Exporta el chat sin multimedia.")
    text = _decode(_largest_txt_of_a_zip(raw) if raw[:4] == b"PK\x03\x04" else raw).strip()
    if not text:
        raise ChatUploadError("El chat venía vacío.")
    return text[-MAX_MATERIAL_CHARS:]


# ---- staging ----

def open_uploads(conn, tenant_id: int, salesperson_id: int) -> int:
    with conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM documents WHERE tenant_id = %s AND uploaded_by = %s AND status = 'pending' AND starts_with(file_name, %s)", (tenant_id, salesperson_id, UPLOAD_PREFIX))
        (count,) = cur.fetchone()
    conn.commit()
    return count


def stage_chat(conn, storage, tenant_id: int, salesperson_id: int, text: str) -> int:
    """The chat becomes a pending document of the person (nobody's operation) and a tap-like message is put in their inbox, so the turn pipeline (one at a time per person, one writer to the outbox) asks the
    question. Returns the document id. Raises `ChatUploadError` when too many are already waiting."""
    if open_uploads(conn, tenant_id, salesperson_id) >= MAX_OPEN_UPLOADS:
        raise ChatUploadError(f"Ya tienes {MAX_OPEN_UPLOADS} conversaciones esperando respuesta en WhatsApp. Contéstalas primero.")
    saved = save_document(conn, storage, tenant_id, operation_id=None, doc_type=DocumentType.OTHER, file_name=f"{UPLOAD_PREFIX}-{uuid.uuid4().hex[:12]}.txt", uploaded_by=salesperson_id,
                          content=text.encode("utf-8"), mime="text/plain")
    if saved.status != "pending":
        raise ChatUploadError("No pude guardar ese chat. Inténtalo otra vez.")
    inbound.receive_message(conn, tenant_id, salesperson_id, f"upload-{saved.id}", "", attachment={"button": {"id": f"upload:{saved.id}", "label": "chat subido"}}, window_seconds=1)
    return saved.id


def staged_text(conn, storage, tenant_id: int, salesperson_id: int, document_id: int) -> str | None:
    """The staged chat of THIS person, or None (gone, someone else's, or not a staged chat)."""
    with conn.cursor() as cur:
        cur.execute("SELECT storage_key FROM documents WHERE id = %s AND tenant_id = %s AND uploaded_by = %s AND status = 'pending' AND starts_with(file_name, %s)",
                    (document_id, tenant_id, salesperson_id, UPLOAD_PREFIX))
        row = cur.fetchone()
    conn.commit()
    if row is None or not row[0]:
        return None
    try:
        return storage.get(tenant_id, row[0]).decode("utf-8", errors="replace")
    except Exception:  # noqa: BLE001 - an object that is not there is the same answer as no row
        return None


# ---- the page ----

HEAD = """<!doctype html>
<html lang="es">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex, nofollow">
<meta name="referrer" content="no-referrer">
<title>Subir conversación</title>
<style>
  :root { color-scheme: light dark; }
  * { box-sizing: border-box; }
  body { margin: 0; min-height: 100vh; display: flex; align-items: center; justify-content: center; padding: 24px;
         font: 16px/1.5 -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; background: #faf8f7; color: #1c1917; }
  @media (prefers-color-scheme: dark) { body { background: #12100f; color: #f5f5f4; } .card { background: #1c1917; border-color: #292524; } }
  .card { width: 100%; max-width: 420px; background: #fff; border: 1px solid #e7e5e4; border-radius: 18px; padding: 28px; }
  h1 { font-size: 20px; margin: 0 0 6px; }
  p { margin: 0 0 20px; color: #78716c; font-size: 14px; }
  /* ONE tap target: the label is the button and the file input lies transparent over all of it, so a finger lands on the real input (the way that works on every phone). */
  .pick { display: block; position: relative; overflow: hidden; text-align: center; padding: 22px 14px; border-radius: 12px; background: #6d5efc; color: #fff; font-size: 17px; font-weight: 600; }
  .pick input { position: absolute; top: 0; left: 0; width: 100%; height: 100%; opacity: 0; cursor: pointer; font-size: 100px; }
  button { width: 100%; padding: 14px; border: 0; border-radius: 12px; cursor: pointer; background: #6d5efc; color: #fff; font-size: 16px; font-weight: 600; }
  .note { margin-top: 18px; font-size: 13px; }
  .error { color: #dc2626; } .ok { color: #16a34a; }
</style>
</head>"""

FORM = """
<body>
  <form id="f" class="card" method="post" enctype="multipart/form-data">
    <h1>Subir conversación</h1>
    <p>Toca el botón y elige el archivo del chat que exportaste desde WhatsApp (el .zip tal cual o el .txt). Se sube solo al elegirlo. Mejor exportarlo <b>sin multimedia</b>.</p>
    <label class="pick"><span id="t">Elegir el archivo del chat</span><input type="file" name="archivo" id="a"></label>
    <noscript><button type="submit">Subir archivo</button></noscript>
    <div class="note">{note}</div>
  </form>
  <script>
    var a = document.getElementById('a'), t = document.getElementById('t');
    a.addEventListener('change', function () {
      if (a.files && a.files.length) { t.textContent = 'Subiendo…'; a.disabled = false; document.getElementById('f').submit(); }
    });
  </script>
</body>
</html>"""

DONE = """
<body>
  <div class="card">
    <h1>Conversación recibida</h1>
    <p>Puedes cerrar esta página y continuar en WhatsApp.</p>
  </div>
</body>
</html>"""


def page(note: str = "", css_class: str = "") -> str:
    from html import escape
    return HEAD + FORM.replace("{note}", f'<span class="{css_class}">{escape(note)}</span>' if note else "")


def done_page() -> str:
    return HEAD + DONE


__all__ = ["ChatUploadError", "MAX_MATERIAL_CHARS", "MAX_OPEN_UPLOADS", "MAX_UPLOAD_BYTES", "UPLOAD_PREFIX", "create_token", "done_page", "link_reply", "open_uploads",
           "page", "read_chat_file", "read_token", "stage_chat", "staged_text", "upload_url"]
