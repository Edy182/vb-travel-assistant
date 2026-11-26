# -*- coding: utf-8 -*-
"""What the bot SAYS, in one place (document 20, section 5).

Text in Mexican Spanish: it is the product's real content, in the language its
actual users speak, so it stays Spanish regardless of the codebase's language.
Everything the salesperson reads that comes from a RESULT lives here, apart from
the logic in `respond.py`, so Edgar and Gisela can review the wording in one
file. (The questions of `ask_for_data` still live in its own module; moving them
here is a later tidy-up.)

`[NEEDS CLARIFICATION]` every phrase is a first draft for Edgar and Gisela to correct.

Amounts and dates are formatted by code, never by a model. WhatsApp bold is a
single asterisk (`*so*`).

The data each result carries (its "contract"; whoever returns the result must
fill exactly this):
- registered         {kind: "quote"|"sale", folio_number, client, destination, departure_date=None, return_date=None (ISO), already=False}
- converted          {folio_number, client, destination, already=False, paid=None, closed_options=[], kept_options=[]}   (the folios of the other options of the trip that were closed / left open)
- payment_logged     {client, destination, amount, currency, balance (negative = credit), already=False, proof_saved=False}
- changed            {kind, client, destination, changes: [{label, before, after}] (shown values), already=False}
- cancelled          {kind, client, destination, reason, payments_count, payments_total, currency, already=False}
- payment_corrected  {client, destination, amount, before_amount, currency, balance, already=False}
- document_saved     {document_type, client, destination, already_had_it=False}
- document_pending   {file_name}
- document_delivered {document_type, client, destination, file_name, has_more=False,
                      delivery: {mode: "attachment"|"download_link"|"web_link", url,
                                 valid_seconds=None}}
- documents_listed   {client, destination, requested_type=None,
                      available: [{type, count}]}
- not_found          {}
- no_permission      {who="el dueño de la franquicia"}
- not_available      {}
- not_done           {reason}   (already written in Spanish by whoever returns it)
- query, general_answer {text}  (already checked by whoever produced it)
- greeting, out_of_scope, unclear {}

A result type with no template yet raises `NotImplementedError` on purpose: each
one is added together with the subgraph that produces it, never guessed.

Nothing in this file imports `langgraph` or `langchain`.
"""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from staff_bot_v2.contracts import (
    AttachmentMessage, ButtonsMessage, DocumentType, MessageButton, OutputMessage, Result, ResultType, TextMessage,
)
from staff_bot_v2.summaries import format_date, format_money, format_moment

TYPE_LABEL = {
    DocumentType.ITINERARY: "itinerario", DocumentType.QUOTE: "cotización", DocumentType.VOUCHER: "voucher",
    DocumentType.PAYMENT_PROOF: "comprobante de pago", DocumentType.ID_DOCUMENT: "identificación",
    DocumentType.PASSPORT: "pasaporte", DocumentType.OTHER: "documento",
}
TYPE_LABEL_PLURAL = {
    DocumentType.ITINERARY: "itinerarios", DocumentType.QUOTE: "cotizaciones", DocumentType.VOUCHER: "vouchers",
    DocumentType.PAYMENT_PROOF: "comprobantes de pago", DocumentType.ID_DOCUMENT: "identificaciones",
    DocumentType.PASSPORT: "pasaportes", DocumentType.OTHER: "documentos",
}


FEMININE = {DocumentType.QUOTE, DocumentType.ID_DOCUMENT}  # "la cotización", "la identificación"


def type_label(value) -> str:
    return TYPE_LABEL[DocumentType(value)]


def the(value) -> str:
    """"el itinerario" / "la cotización": the article agrees with the noun."""
    kind = DocumentType(value)
    return f"{'la' if kind in FEMININE else 'el'} {TYPE_LABEL[kind]}"


def that(value) -> str:
    """"ese itinerario" / "esa cotización"."""
    kind = DocumentType(value)
    return f"{'esa' if kind in FEMININE else 'ese'} {TYPE_LABEL[kind]}"


def count_phrase(doc_type, count: int) -> str:
    kind = DocumentType(doc_type)
    return f"{count} {TYPE_LABEL[kind] if count == 1 else TYPE_LABEL_PLURAL[kind]}"


CANCELLED_STATUSES = ("cancelled", "lost")   # the two ways an operation is closed without being active: a SALE is cancelled, a QUOTE that was not sold is lost
STATUS_WORD = {"cancelled": "cancelada", "lost": "perdida"}   # 2026-10-06: each has its own word, as in a CRM (a quote is «perdida», a sale «cancelada»); this REPLACES the one word of 2026-10-03 (CAN-09)


def status_word(status: str | None) -> str | None:
    """«cancelada» for a cancelled sale, «perdida» for a lost quote, None for anything else."""
    return STATUS_WORD.get(status or "")


def status_tag(status: str | None) -> str:
    """" (cancelada)" or " (perdida)", "" for anything else. THE word the person reads for it: every message that names an operation takes it from here."""
    word = status_word(status)
    return f" ({word})" if word else ""


def closed_word(kind: str | None) -> str:
    """The word for an operation already known to be closed, from its TYPE: a quote is «perdida», a sale «cancelada»."""
    return STATUS_WORD["lost"] if kind == "quote" else STATUS_WORD["cancelled"]


def operation_word(kind: str | None) -> str:
    """"la cotización" or "la venta" (a sale when the type is not known: what every message said before it carried the type)."""
    return "la cotización" if kind == "quote" else "la venta"


def describe_operation(client: str, destination: str, status: str | None = None) -> str:
    """"Julián Rivas a Japón", or just the client if the operation has no destination, and " (cancelada)" or " (perdida)" when it is closed (CAN-09): a closed operation never reads as an active one, whatever the message is about."""
    return (f"{client} a {destination}" if destination else client) + status_tag(status)


def humanize_seconds(seconds: int) -> str:
    """600 -> "10 minutos", 3600 -> "1 hora", 86400 -> "24 horas"."""
    if seconds < 3600:
        minutes = max(1, round(seconds / 60))
        return f"{minutes} minuto" + ("" if minutes == 1 else "s")
    hours = round(seconds / 3600)
    return f"{hours} hora" + ("" if hours == 1 else "s")


MAX_TEXT_CHARS = 4096  # Meta's limit for a text message (document 16, decision 5)


def split_text(body: str, limit: int = MAX_TEXT_CHARS) -> list[str]:
    """Pieces of at most `limit` characters, cut at paragraph breaks where possible,
    then at line breaks, then at a space, and only as a last resort in the middle of a word."""
    if len(body) <= limit:
        return [body]
    pieces: list[str] = []
    current = ""
    for block in body.split("\n\n"):
        candidate = f"{current}\n\n{block}" if current else block
        if len(candidate) <= limit:
            current = candidate
            continue
        if current:
            pieces.append(current)
            current = ""
        while len(block) > limit:
            cut = max(block.rfind("\n", 0, limit), block.rfind(" ", 0, limit))
            cut = cut if cut > 0 else limit
            pieces.append(block[:cut].rstrip())
            block = block[cut:].lstrip()
        current = block
    if current:
        pieces.append(current)
    return pieces


def text_messages(body: str) -> list[OutputMessage]:
    """A text as one message, or several if it is longer than WhatsApp allows."""
    return [TextMessage(body=piece) for piece in split_text(body)]


_text = text_messages


def _delivered(data: dict) -> list[OutputMessage]:
    kind = the(data["document_type"])
    where = describe_operation(data["client"], data.get("destination", ""), data.get("status"))
    delivery = data["delivery"]
    more = " Tengo más de ese tipo; te mandé el más reciente." if data.get("has_more") else ""
    mode = delivery["mode"]
    if mode == "attachment":
        # One attachment per message, apart from the text (document 16, decision 6).
        return [TextMessage(body=f"Aquí está {kind} de {where}.{more}"),
                AttachmentMessage(url=delivery["url"], name=data["file_name"])]
    if mode == "download_link":
        valid = humanize_seconds(delivery["valid_seconds"])
        return _text(f"Aquí tienes el {kind} de {where}:\n{delivery['url']}\n"
                     f"La liga funciona {valid} y luego caduca; si la necesitas otra vez, pídemela.{more}")
    if mode == "web_link":
        return _text(f"El {kind} de {where} está en esta liga:\n{delivery['url']}{more}")
    raise ValueError(f"unknown delivery mode: {mode}")


def _listed(data: dict) -> list[OutputMessage]:
    where = describe_operation(data["client"], data.get("destination", ""), data.get("status"))
    available = data.get("available") or []
    if not available:
        said = f"{operation_word(data.get('type')).capitalize()} de {where} no tiene documentos guardados."
        return _text(f"{said} Esto es lo que tengo registrado:\n\n{data['card']}" if data.get("card") else said)
    inventory = ", ".join(count_phrase(item["type"], item["count"]) for item in available)
    requested = data.get("requested_type")
    if requested:
        return _text(f"No tengo {TYPE_LABEL_PLURAL[DocumentType(requested)]} de {where}. "
                     f"Sí tengo: {inventory}. ¿Te mando alguno?")
    return _text(f"De {where} tengo: {inventory}. ¿Cuál te mando?")


def _reminders_listed(data: dict) -> str:
    items = data.get("items") or []
    if data.get("assigned"):   # only the ones set for people of the team
        return _assigned_listed(items, data["total"]) if items else "No hay recordatorios puestos a otras personas del equipo sin cerrar."
    if data.get("others"):   # the person's own list, and below it what was set for others
        return _own_listed(items, data["total"]) + chr(10) + chr(10) + _assigned_listed(data["others"], data["others_total"])
    return _own_listed(items, data["total"])


def _assigned_listed(items: list[dict], total: int) -> str:
    lines = [f"{n}. {item['by']} → {item['person']}: {item['text']}, {format_moment(datetime.fromisoformat(item['when']))}" + (" (ya se le avisó, falta que lo marque)" if item.get("sent") else "") for n, item in enumerate(items, start=1)]
    head = f"Hay {total} recordatorio{'s' if total != 1 else ''} puesto{'s' if total != 1 else ''} a otras personas del equipo sin cerrar"
    if total > len(items):
        head += f"; te muestro los primeros {len(items)}"
    return head + ":" + chr(10) + chr(10).join(lines)


def _own_listed(items: list[dict], total: int) -> str:
    if not items:
        return "No tienes recordatorios pendientes."
    lines = [f"{n}. {item['text']}: {format_moment(datetime.fromisoformat(item['when']))}" + (f" ({item['operation']})" if item.get("operation") else "")
             + (" (ya te avisé, falta que lo marques)" if item.get("sent") else "") for n, item in enumerate(items, start=1)]
    head = f"Tienes {total} recordatorio{'s' if total != 1 else ''} pendiente{'s' if total != 1 else ''}"
    if total > len(items):
        head += f"; te muestro los primeros {len(items)}"
    return head + ":\n" + "\n".join(lines)


def _reminder_changed(data: dict) -> str:
    kind, text = data["kind"], data["text"]
    if kind == "removed":
        return f"Quité el recordatorio de {text}."
    if kind == "done":
        return f"Listo, marqué como hecho: {text}."
    moment = format_moment(datetime.fromisoformat(data["when"]))
    moved = " Como no aviso de noche, lo moví a la mañana." if data.get("moved_from") else ""
    if kind == "postponed":
        return f"Pospuse el recordatorio de {text} para el {moment}.{moved}"
    return f"Cambié el recordatorio: {text}, el {moment}.{moved}"


def _names(names: list[str]) -> str:
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " y " + names[-1]


def _supplier_saved(data: dict) -> str:
    """The sentence of a supplier added, extended with contacts, renamed or changed in one of its people (document 12)."""
    kind, supplier = data["kind"], data["supplier"]
    added, skipped = data.get("added") or [], data.get("skipped") or []
    if kind == "renamed":
        return f"Hecho: el proveedor {data['before']} ahora se llama {data['after']}."
    if kind == "contact_changed":
        return f"Hecho: en {supplier}, {data['label']} de {data['contact']} pasó de {data['before'] or 'sin dato'} a {data['after']}."
    if kind == "created":
        text = f"Listo, agregué a {supplier} al directorio" + (f" con {_names(added)}." if added else ".")
    elif added:
        text = f"{supplier} ya estaba en el directorio. Le agregué a {_names(added)}."
    else:
        text = f"{supplier} ya estaba en el directorio y {_names(skipped)} ya estaba con ese teléfono. No dupliqué nada."
        skipped = []
    if skipped:
        text += f" {_names(skipped)} ya estaba con ese teléfono."
    for dropped in data.get("dropped") or []:
        text += f" No guardé {dropped}: no parecía válido."
    return text


# What the bot does, as the list the person asked for (Edgar, 2026-10-03: "es nuestra carta de presentación"): ONE list, used by the greeting AND by "no entendí", so that every time the bot says what it can do it looks the same.
CAPABILITIES = ("• Registrar cotizaciones y ventas\n"
                "• Convertir una cotización en venta\n"
                "• Cambiar o cancelar una operación\n"
                "• Apuntar y corregir abonos\n"
                "• Consultar tus ventas y tus números\n"
                "• Guardar y mandarte documentos\n"
                "• Poner recordatorios\n"
                "• Llevar tu directorio de proveedores")
# The price search at the portals («Buscar precios en HotelDO: te mando un enlace y te llegan las opciones») was the ninth line of this list. Removed 2026-11-26 (Edgar): the feature is still in development, so the bot must not
# offer it by itself when someone asks what it can do. The tool and the agent's handling of an explicit price request are unchanged; to bring the line back, add it here and the greeting, «no entendí» and the agent say it again.
# HOW to give it the material is the core of the product (Edgar, 2026-10-18: registering from what the agent already has, without typing fields); it is said wherever the bot says what it does, from this ONE list.
WAYS_IN = ("• captura de pantalla\n"
           "• PDF o documento\n"
           "• enlace de la cotización\n"
           "• texto copiado\n"
           "• nota de voz\n"
           "• chat exportado de WhatsApp (escribe *chat* o *export* y te envío el enlace para subirlo)")
SEND_MATERIAL = "Para registrar cotizaciones y ventas, envíame el material tal como lo tengas y yo extraigo los datos:"
GREETING_TEXT = ("Hola, soy Voyage, el asistente de tu agencia.\n\n"
                 f"{SEND_MATERIAL}\n{WAYS_IN}\n\n"
                 f"También puedo:\n{CAPABILITIES}\n\n"
                 "¿Qué necesitas?")
MAX_PENDING_SHOWN = 700


def _options(folios: list) -> str:
    return "referencia " + str(folios[0]) if len(folios) == 1 else "referencias " + ", ".join(str(f) for f in folios[:-1]) + " y " + str(folios[-1])


def _settled_line(data: dict) -> str:
    """A sale said to be already paid is registered WITH its payment of the whole price (Edgar, 2026-10-05): the confirmation says so, there is no second question."""
    paid = data.get("paid")
    return f" Registré también su pago de {format_money(Decimal(paid['amount']), paid['currency'])}: queda liquidada." if paid else ""


def result_messages(result: Result) -> list[OutputMessage]:
    """The messages for one result."""
    kind, data = result.type, result.data
    if kind == ResultType.CONVERTED:
        where = describe_operation(data.get("client") or "", data.get("destination") or "")
        if data.get("already"):
            return _text(f"Esa cotización de {where} ya era venta (referencia {data['folio_number']}). No la convertí otra vez.")
        options = ""
        if data.get("closed_options"):
            options += f" Cerré como no elegidas las otras opciones del viaje ({_options(data['closed_options'])})."
        if data.get("kept_options"):
            options += f" Dejé abiertas {_options(data['kept_options'])}: son de otra persona."
        return _text(f"Listo, la cotización de {where} ya es una venta.{_settled_line(data)}{options}")
    if kind == ResultType.REGISTERED:
        what = "la venta" if data["kind"] == "sale" else "la cotización"
        where = describe_operation(data.get("client") or "", data.get("destination") or "")
        if data.get("already"):
            return _text(f"Ya estaba registrada {what} de {where} (referencia {data['folio_number']}). No la dupliqué.")
        dates = ""  # document 20, section 5: "({fechas})"; a result stored before the dates were carried has none
        if data.get("departure_date") and data.get("return_date"):
            dates = f" ({format_date(date.fromisoformat(data['departure_date']))} al {format_date(date.fromisoformat(data['return_date']))})"
        kept = int(data.get("files") or 0)
        saved = "" if not kept else " Guardé el archivo en su expediente." if kept == 1 else f" Guardé los {kept} archivos en su expediente."
        return _text(f"Listo, registré {what} de {where}{dates}.{_settled_line(data)}{saved}")
    if kind == ResultType.CHANGED:
        where = describe_operation(data.get("client") or "", data.get("destination") or "")
        what = "la venta" if data.get("kind") == "sale" else "la cotización"
        changes = data["changes"]
        if len(changes) == 1:
            only = changes[0]
            also = f" También {'pasó la otra opción' if len(data['also_moved']) == 1 else 'pasaron las otras opciones'} del viaje (referencia{'' if len(data['also_moved']) == 1 else 's'} {' y '.join(str(f) for f in data['also_moved'])})." if data.get("also_moved") else ""
            return _text(f"Hecho: en {what} de {where}, {only['label']} pasó de {only['before']} a {only['after']}.{also}")
        listed = "\n".join(f"• {c['label'][0].upper() + c['label'][1:]}: de {c['before']} a {c['after']}" for c in changes)
        return _text(f"Hecho: en {what} de {where}:\n{listed}")
    if kind == ResultType.CANCELLED and data.get("items"):   # several operations closed with one confirmation (document 50, step 11)
        items = data["items"]
        kinds = {item["kind"] for item in items}
        opening = (f"Marqué como perdidas las {len(items)} cotizaciones:" if kinds == {"quote"} else f"Cancelé las {len(items)} ventas:" if kinds == {"sale"} else f"Cerré {len(items)} operaciones:")
        lines = []
        for item in items:
            count = item.get("payments_count") or 0
            paid = (f" Tenía {count} abono{'s' if count != 1 else ''} por {format_money(Decimal(item['payments_total']), item['currency'])}: quedan registrados, no calculo reembolsos." if count else "")
            lines.append(f"• {describe_operation(item.get('client') or '', item.get('destination') or '')}" + (f" (referencia {item['folio']})" if item.get("folio") else "") + paid)
        mistake = " Como es un error de captura, no cuentan en los reportes." if data.get("reason") == "Error de captura" else ""
        return _text(opening + "\n" + "\n".join(lines) + f"\nMotivo: {data['reason']}.{mistake}")
    if kind == ResultType.CANCELLED:
        where = describe_operation(data.get("client") or "", data.get("destination") or "")
        opening = f"Cancelé la venta de {where}." if data.get("kind") == "sale" else f"Marqué como perdida la cotización de {where}."
        count, total = data.get("payments_count") or 0, data.get("payments_total")
        paid = (f" Tenía {count} abono{'s' if count != 1 else ''} por {format_money(Decimal(total), data['currency'])}: quedan registrados, no calculo reembolsos." if count else "")
        mistake = " Como es un error de captura, no cuenta en los reportes." if data.get("reason") == "Error de captura" else ""
        return _text(f"{opening} Motivo: {data['reason']}.{paid}{mistake}")
    if kind in (ResultType.PAYMENT_LOGGED, ResultType.PAYMENT_CORRECTED):
        where = describe_operation(data.get("client") or "", data.get("destination") or "")
        paid = format_money(Decimal(data["amount"]), data["currency"])
        balance = Decimal(data["balance"])
        if data.get("already"):
            lead = f"Ese abono de {paid} de {where} ya estaba apuntado. No lo dupliqué."
        elif kind == ResultType.PAYMENT_CORRECTED:
            lead = f"Corregí el abono de {where}: ahora es de {paid} (era de {format_money(Decimal(data['before_amount']), data['currency'])})."
        else:
            lead = f"Apunté el abono de {paid} a la venta de {where}."
        if balance < 0:
            tail = f"Queda un saldo a favor de {format_money(-balance, data['currency'])}."
        elif balance == 0:
            tail = "Con eso queda liquidada."
        else:
            tail = f"Faltan {format_money(balance, data['currency'])}."
        proof = " Guardé el comprobante con el abono." if data.get("proof_saved") else ""
        return _text(f"{lead} {tail}{proof}")
    if kind == ResultType.REMINDER_CREATED:
        if data.get("already"):
            return _text("Ese recordatorio ya estaba programado. No lo dupliqué.")
        sale = f" (venta de {data['operation']})" if data.get("operation") else ""
        moved = " Como no aviso de noche, lo moví a la mañana." if data.get("moved_from") else ""
        if data.get("for_person"):   # a reminder an owner set for someone of the team: the owner is told who will be notified
            return _text(f"Listo, le aviso a {data['for_person']}: {data['text']}, el {format_moment(datetime.fromisoformat(data['when']))}.{moved}")
        return _text(f"Listo, te recuerdo {data['text']} el {format_moment(datetime.fromisoformat(data['when']))}{sale}.{moved}")
    if kind == ResultType.REMINDER_CHANGED:
        return _text(_reminder_changed(data))
    if kind == ResultType.REMINDERS_LISTED:
        return _text(_reminders_listed(data))
    if kind == ResultType.SUPPLIER_SAVED:
        return _text(_supplier_saved(data))
    if kind == ResultType.SUPPLIER_DELETED:
        mention = (f" {data['operations']} operación{'es' if data['operations'] != 1 else ''} lo mencionan y conservan su nombre." if data.get("operations") else "")
        if data.get("already"):
            return _text("Eso ya estaba borrado del directorio.")
        lead = f"Quité a {data['contact']} de {data['supplier']}." if data.get("contact") else f"Borré a {data['supplier']} del directorio."
        return _text(f"{lead}{mention}")
    if kind == ResultType.DOCUMENT_SAVED:
        where = describe_operation(data["client"], data.get("destination", ""), data.get("status"))
        if data.get("already_had_it"):
            return _text(f"Ya tenía {that(data['document_type'])} en {operation_word(data.get('type'))} de {where}; no lo dupliqué.")
        return _text(f"Guardé {the(data['document_type'])} en {operation_word(data.get('type'))} de {where}.")
    if kind == ResultType.DOCUMENT_PENDING:
        return _text(f"Guardé {data['file_name']} sin dueño. ¿De quién es?")
    if kind == ResultType.DOCUMENT_KEPT:
        what = "la cotización" if data.get("goal") == "quote" else "la venta"
        whose = f" de {data['client']}" if data.get("client") else ""
        return _text(f"Guardé {the(data['document_type'])} con {what}{whose} que estás registrando. Se adjunta cuando la confirmes.")
    if kind == ResultType.DOCUMENT_DELIVERED:
        return _delivered(data)
    if kind == ResultType.DOCUMENTS_LISTED:
        return _listed(data)
    if kind == ResultType.NOT_FOUND and data.get("folio") is not None:
        return _text(f"No encontré la referencia {data['folio']} en tu franquicia. Revisa el número, o dime el nombre del cliente o el destino.")
    if kind == ResultType.NOT_FOUND:
        return _text("No encontré esa venta. Mándame otra vez lo que necesitas, con el nombre del cliente o el destino.")  # not "dime el nombre": nothing is left open to receive a bare name
    if kind == ResultType.NO_PERMISSION:
        who = data.get("who", "el dueño de la franquicia")
        return _text(f"Eso solo lo puede hacer {who}.")   # no offer to notify them: nothing can do it yet (slice 6, Meta templates)
    if kind == ResultType.NOT_AVAILABLE:
        return _text("Algo falló de mi lado. Intenta de nuevo en un momento.")
    if kind == ResultType.NOT_DONE:
        return _text(f"No lo hice: {data['reason']}")
    if kind in (ResultType.QUERY, ResultType.GENERAL_ANSWER):
        return _text(data["text"])  # already checked by whoever produced it
    if kind == ResultType.GREETING and data.get("pending_text"):
        # A hello while a question is open (PED-12): hello, the question again, and the way out. NOT the list of what the bot does: one idea per message, and the person has something half done.
        return _text(f"Hola. Dejamos algo pendiente:\n\n{data['pending_text'][:MAX_PENDING_SHOWN]}\n\nSi necesitas otra cosa, dime.")
    if kind == ResultType.GREETING:
        # Capability transparency (document 34 C): what it does, what it reads, and the ONE thing a person cannot discover by trying (a chat exported from WhatsApp cannot be sent: it takes a link), as a button and
        # as a word, so it works whether the buttons are real or the message went out as text.
        return [ButtonsMessage(body=GREETING_TEXT, buttons=[MessageButton(id="help:upload", label="Subir un chat")])]
    if kind == ResultType.OUT_OF_SCOPE:
        return _text("Con eso no te puedo ayudar; me encargo de tus ventas y cotizaciones.")
    if kind == ResultType.UNCLEAR:
        return _text(f"No estoy seguro de lo que necesitas.\n\n{SEND_MATERIAL}\n{WAYS_IN}\n\nTambién puedo:\n{CAPABILITIES}\n\n¿Cuál de esas?")
    raise NotImplementedError(f"no message template yet for the result type '{kind}'")


REJECTION_REASON = {
    "empty": "el archivo llegó vacío. Mándalo otra vez.",
    "too_large": "el archivo pesa más de 16 MB. Mándalo más ligero.",
    "type_not_allowed": "solo guardo PDF, Word (.docx), imágenes (JPG, PNG, WebP) y chats exportados (txt o zip).",
    "signature_mismatch": "el archivo no es lo que dice ser. Revísalo y mándalo otra vez.",
    "not_text": "no pude leer el archivo de texto. Mándalo otra vez.",
}


def rejection_reason(rejection) -> str:
    """Why a file was refused, for a `not_done` result (`FileRejection` value)."""
    return REJECTION_REASON[str(rejection)]


def queue_prompt_text(waiting_text: str) -> str:
    """Said after finishing one request when another was waiting in the same message."""
    quoted = " ".join((waiting_text or "").split())
    quoted = quoted if len(quoted) <= 120 else quoted[:119].rstrip() + "…"
    return f"Listo con eso. Me quedó pendiente lo otro que me pediste: «{quoted}». ¿Sigo con eso?"
