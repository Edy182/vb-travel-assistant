# -*- coding: utf-8 -*-
"""`shortcuts`, the second step of `understand` (document 13, decision 1): what
never needs the model. Pure code: no database, no network. Each one saves a call
that costs ~0.0056 USD (Sonnet 5.5) and removes a way for the model to be wrong.

1. A TAPPED BUTTON. Its id says everything (document 20):
   `c:<proposal>:ok|fix|no`         confirm, correct or discard a proposal
   `notice:<id>:done|postpone`      a reminder's buttons (request 10)
   `notice:<id>:log_payment|cancel_sale|understood|still_interested|accepted|fell_through|close_quote|keep_open|resume|discard|write_message|skip_message`   an automatic notice's buttons (request 14, `notice_flow`)
   `draft:<kind>:<operation>:yes|no`  «¿Te redacto el mensaje para el cliente?» after an answered notice (`client_message`)
   `p:<question>:<n>` / `l:<question>:<n>`  an option of a pending question
   `q:<turn>:go|drop`               the waiting request's "Sí, sigue" / "Ya no"
   A tap whose id doesn't belong to something still open (an old question, an empty
   queue, an id we don't know) is STALE: the person is told it no longer applies. A
   stale button never answers today's question.
2. A TYPED ANSWER TO A QUESTION WITH OPTIONS ("2", "rivas") that matches one of them.
   DECLARED ADDITION, not in document 13: if a question with options is open and the
   text is just one of its options, the model has nothing to add. (`match_option`
   only accepts a text that is wholly one option, so "Julián aceptó" is not "Julián".)
3. A TYPED YES / CORRECT / DISCARD to an open proposal (`confirm.read_reply`: a short list, whole message only). The text channel sends the buttons as
   "Responde: 1) Confirmar 2) Corregir 3) Descartar", so the typed digit IS the confirmation. It applies when the summary is the NEWEST thing the bot said (no
   question opened after it: `read_context` decides) and nothing waits in the queue, because then "1" answers that other prompt. A question OLDER than the summary
   does not block it (first real use, 2026-09-30: one left unanswered from the test before sent a "1" to the router, which asked "a cual te refieres?"). Anything that is not
   a clear yes / fix / discard goes on as before: the model reads it, and a write is never done on an ambiguous word.
4. A RESUME of a draft ("sigue lo de Julián", "retoma la de Cancún"): a short phrase starting with a resume verb about a draft that exists; REG-04.
5. THE WORDS THAT ASK FOR THE UPLOAD LINK ("zip", "export", "subir un chat"...) as the whole message, and the "Subir un chat" button of the greeting (`help:upload`): the person who knows they have an exported chat does not have
   to try to send it first and fail (document 34 C). The same answer as the next one.
   THE NAME OF AN EXPORTED CHAT (`.zip` or `.txt`) as the whole message, with no attachment: Twilio does not deliver those files over WhatsApp, so what arrives is only the name (document 34 B.1) and the answer is
   the upload link; and the tap that the upload page puts in the inbox once the chat is staged (`upload:<document>`), which opens the question "¿cotización o venta?".
6. A SHARED CONTACT CARD (a vCard, nothing else in the message): the client's phone (`contact_flow`, plan of 2026-10-19). No file reading here: the card is read by the node it routes to.
7. A GREETING with nothing pending: rule PED-09, a hello is not a request. Not with a
   file, and not with a question open (there it might be an answer, so the model decides).

Anything else returns None and goes to the model.

Nothing in this file imports `langgraph` or `langchain`.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from staff_bot_v2.confirm import Reply as ProposalReply
from staff_bot_v2.confirm import read_reply
from staff_bot_v2.nodes.ask_for_data import Reply, match_option, normalize
from staff_bot_v2.nodes.read_context import PendingQuestionInfo

GREETING_WORDS = frozenset({"hola", "holi", "hey", "buenas", "buenos", "buen", "dias", "dia", "tardes", "noches",
                            "que", "tal", "saludos"})
MAX_GREETING_WORDS = 5

# `client_message.KINDS` lists the same kinds (a test keeps them equal): the shortcuts stay pure code and import nothing that touches the model.
DRAFT_ID = re.compile(r"draft:(quote_followup):(\d+):(yes|no)")

_CONFIRM = {"ok": "confirm_proposal", "fix": "correct_proposal", "no": "discard_proposal"}

# The answer to "¿Sigo con eso? Sí, sigue / Ya no" typed instead of tapped. The text version of the prompt
# (`outbound.text_for_channel`, while buttons aren't verified on Twilio) says "1) Sí, sigue  2) Ya no". Whole-message
# matches only: "no, cancela la de Julián" is a new request, not a "no".
QUEUE_GO_WORDS = frozenset({"1", "si", "sigue", "si sigue", "dale", "va", "adelante", "claro", "ok", "okay"})
QUEUE_DROP_WORDS = frozenset({"2", "no", "ya no", "no gracias", "olvidalo", "dejalo", "no ya no"})


@dataclass(frozen=True)
class Shortcut:
    route: str
    data: dict = field(default_factory=dict)


def looks_like_an_exported_chat_name(text: str) -> bool:
    """What WhatsApp leaves as the message when someone sends an exported chat: only its file name."""
    stripped = (text or "").strip()
    return 0 < len(stripped) <= 150 and "\n" not in stripped and stripped.lower().endswith((".zip", ".txt"))


# What a person writes when they have the exported chat of a conversation: the ONE thing they need to know (the greeting and the "no entendí" teach it; document 34 C). Whole message only: someone who writes a
# paragraph that mentions "export" is telling something, not asking for the link. "subir" alone is NOT here: it is also what someone with a PDF would say, and for a PDF the answer is "send it here".
UPLOAD_WORDS = frozenset({
    "zip", "el zip", "un zip", "tengo un zip", "tengo el zip", "es un zip", "export", "el export", "un export", "tengo el export", "exportar", "exporte", "exportacion", "la exportacion",
    "chat", "el chat", "un chat", "chat exportado", "el chat exportado", "conversacion exportada", "subir chat", "subir un chat", "subir el chat", "subir conversacion", "subir una conversacion",
    "subir la conversacion", "tengo un chat", "tengo un chat exportado", "tengo una conversacion exportada"})


def asks_for_the_upload_link(text: str) -> bool:
    return normalize(text).strip(" .,!¡?¿\n") in UPLOAD_WORDS


def is_greeting(text: str) -> bool:
    words = normalize(text).split()
    return 0 < len(words) <= MAX_GREETING_WORDS and all(w in GREETING_WORDS for w in words)


def _button(button_id: str, pending: PendingQuestionInfo | None, queue: list[dict]) -> Shortcut:
    match = re.fullmatch(r"c:(\d+):(ok|fix|no)", button_id)
    if match:
        return Shortcut(_CONFIRM[match.group(2)], {"proposal_id": int(match.group(1))})

    match = re.fullmatch(r"notice:(\d+):(done|postpone|log_payment|cancel_sale|understood|still_interested|accepted|fell_through|close_quote|keep_open|resume|discard|write_message|skip_message)", button_id)
    if match:
        notice_id, action = int(match.group(1)), match.group(2)
        route = "reminders" if action in ("done", "postpone") else "notices"   # a reminder's buttons, or a payment notice's (`notice_flow`)
        return Shortcut(route, {"notice_id": notice_id, "action": action})

    match = DRAFT_ID.fullmatch(button_id)
    if match:   # «¿Te redacto el mensaje para el cliente?» after an answered notice (`client_message`, document 17): the id carries the case, not a notice
        return Shortcut("notices", {"notice_id": None, "action": f"draft_{match.group(3)}", "kind": match.group(1), "operation_id": int(match.group(2))})

    if button_id == "help:upload":
        return Shortcut("upload_link")

    match = re.fullmatch(r"hq:(hotel|package|flight):([1-3])", button_id)   # «Cotización N» under the options of a search (document 55): answered by code, no model
    if match:
        return Shortcut("quote_link", {"kind": match.group(1), "number": int(match.group(2))})

    match = re.fullmatch(r"ph:(\d+)", button_id)   # «📷 Ver fotos» under the options of a search (document 55): the collages of its options, by code, no model
    if match:
        return Shortcut("photos", {"job": int(match.group(1))})

    match = re.fullmatch(r"upload:(\d+)", button_id)
    if match:
        return Shortcut("chat_uploaded", {"document_id": int(match.group(1))})

    match = re.fullmatch(r"[pl]:(\d+):(\d+)", button_id)
    if match:
        if pending and pending.id == int(match.group(1)) and int(match.group(2)) < len(pending.options):
            return Shortcut("resume_pending", {"reply": {"text": "", "button_id": button_id}})
        return Shortcut("stale_button")

    match = re.fullmatch(r"q:[^:]+:(go|drop)", button_id)
    if match and queue:
        return Shortcut("queue_go" if match.group(1) == "go" else "queue_drop")
    return Shortcut("stale_button")  # a queue button with nothing waiting, or an id we don't know


# "sigue lo de Julián" (REG-04, PED-06): bring a draft back. Code, no model: a short phrase that STARTS with a resume verb, about a draft that exists. Every word that is not filler
# must be in the draft's client or destination, so "sigue con el itinerario de Julián" (a document), "sigue con el pago de Ana" or any other request goes to the router untouched.
RESUME_VERBS = frozenset({"sigue", "sigamos", "seguimos", "sigo", "continua", "continuo", "continuemos", "continuar", "retoma", "retomemos", "retomar", "retomo"})
RESUME_FILLER = frozenset({"con", "lo", "la", "el", "los", "las", "de", "del", "eso", "esa", "ese", "esos", "esas", "mi", "mis", "que", "venta", "ventas", "cotizacion",
                           "cotizaciones", "borrador", "borradores", "pendiente", "pendientes", "por", "favor", "porfa", "ya", "ahora", "otra", "vez", "y", "a", "en", "un",
                           "una", "al", "todo", "nada", "mas", "para"})
MAX_RESUME_WORDS = 8


def _draft_words(draft: dict) -> set[str]:
    return set(normalize(f"{draft.get('client') or ''} {draft.get('destination') or ''}").split())


_SEPARATOR = re.compile(r"[,:;.]|\s-\s")
_LO_DE = re.compile(r"^(lo|la|el|los|las)\s+de(l)?\s")
# Words that make the DATA a request about something else ("sigue con Ana, mándame el itinerario"): such a message is not a resume, it goes to the router. "pago" is NOT here: it is
# also the payment deadline of a sale ("pago límite el 30 de noviembre"), which is data for the draft, and "pagó" normalizes to the same word.
NOT_A_RESUME = frozenset({"itinerario", "voucher", "pasaporte", "ine", "archivo", "archivos", "documento", "documentos", "comprobante", "pdf", "foto", "imagen", "liga",
                          "link", "abono", "abonos", "recordatorio", "recordatorios", "recuerdame", "manda", "mandame", "mandale", "enviame", "pasame"})


def _about_something_else(data: str) -> bool:
    return bool(set(normalize(data).split()) & NOT_A_RESUME)


def _resume_with_separator(text: str, drafts: list[dict]) -> Shortcut | None:
    cut = _SEPARATOR.search(text)
    reference, data = (text[:cut.start()], text[cut.end():].strip()) if cut else (text, "")
    plain = normalize(reference)
    words = plain.split()
    if not 1 <= len(words) <= MAX_RESUME_WORDS:
        return None
    verb = words[0] in RESUME_VERBS
    if not verb and not (data and _LO_DE.match(plain + " ")):
        return None
    named = [w for w in (words[1:] if verb else words) if w not in RESUME_FILLER]
    if not verb and not named:
        return None
    chosen = [d["id"] for d in drafts if not named or set(named) <= _draft_words(d)]
    return Shortcut("resume_draft", {"draft_ids": chosen, "text": data}) if chosen else None


def _resume_without_separator(text: str, drafts: list[dict]) -> Shortcut | None:
    """"sigue lo de Ana regresan el 5 de enero": on WhatsApp nobody types the comma. The reference is the LONGEST prefix made of a resume verb, filler words and words of a draft's
    client or destination; the rest is the data. It needs at least one word that names a draft, or "sigue con la cotización de Marisol" (nobody has that draft) would hand "Marisol"
    to every draft as data."""
    known = set().union(*(_draft_words(d) for d in drafts))
    tokens = text.split()
    named: list[str] = []
    used = 0
    for index, token in enumerate(tokens):
        parts = normalize(token).split()
        if len(parts) != 1:
            break
        word = parts[0]
        if index == 0:
            if word not in RESUME_VERBS:
                return None
        elif word in RESUME_FILLER:
            pass
        elif word in known:
            named.append(word)
        else:
            break
        used = index + 1
    data = " ".join(tokens[used:]).strip()
    if not data or not named:
        return None
    chosen = [d["id"] for d in drafts if set(named) <= _draft_words(d)]
    return Shortcut("resume_draft", {"draft_ids": chosen, "text": data}) if chosen else None


def resume_shortcut(text: str, drafts: list[dict]) -> Shortcut | None:
    """A REFERENCE to an open draft, then maybe DATA for it: "sigue lo de Julián" (nothing more), "sigue lo de Ana, regresan el 5 de enero", "lo de Ana: salen el 20 de diciembre",
    "sigue lo de Ana regresan el 5 de enero" (no separator at all). With a separator (a comma, colon, semicolon, period or " - ") the reference is what comes before it and the data
    what follows; without one, see `_resume_without_separator`. A reference names the drafts whose client or destination has EVERY non-filler word in it; "sigue" alone means every
    open draft; one that matches no draft, and data that asks for something else (a document, a payment, a reminder), are left to the router. The practice this follows (document 06):
    a user who refers to an earlier task is resolved against the state that exists and that state is updated, never a second one made (dialogue state tracking's coreference and slot
    carry-over)."""
    if not drafts:
        return None
    found = _resume_with_separator(text, drafts)
    if found is None and not _SEPARATOR.search(text):
        found = _resume_without_separator(text, drafts)
    if found is None or _about_something_else(found.data["text"]):
        return None
    return found


_PROPOSAL_ROUTE = {ProposalReply.YES: "confirm_proposal", ProposalReply.FIX: "correct_proposal", ProposalReply.DISCARD: "discard_proposal"}


def resolve_shortcut(*, text: str, button_id: str | None, pending: PendingQuestionInfo | None,
                     queue: list[dict], has_files: bool, open_proposal: int | None = None, drafts: list[dict] | None = None, contact_cards: bool = False, agent_takes_over: bool = False) -> Shortcut | None:
    """A shortcut, or None: then the model decides. `contact_cards`: every file of the message is a contact card (`shared_contact.only_contact_cards`) and the message has no words of its own. `agent_takes_over` (document 50, step 10): the front-door agent
    decides a greeting and a contact card itself (it sees the conversation), so those two are not shortcuts; the buttons, a typed yes and an exact option still are. If the agent hands them off or fails, `understand.fallback_for`
    gives them back their deterministic answer."""
    if button_id:
        return _button(button_id, pending, queue)
    if contact_cards and not text.strip() and not agent_takes_over:
        return Shortcut("shared_contact")
    if not has_files and (looks_like_an_exported_chat_name(text) or asks_for_the_upload_link(text)):
        return Shortcut("upload_link")
    # `open_proposal` is only given when the summary is the NEWEST thing the bot said (`read_context` drops it when a question came after): a question left
    # unanswered from last week must not steal the "1" that confirms today's summary. It goes FIRST for the same reason; an answer that is not a yes / fix / discard
    # falls through to the pending question's options below.
    if open_proposal is not None and not queue and not has_files:
        route = _PROPOSAL_ROUTE.get(read_reply(text))
        if route:
            return Shortcut(route, {"proposal_id": open_proposal})
    if pending and pending.options and text.strip() and not has_files:
        if match_option(Reply(text=text), list(pending.options), pending.id):
            return Shortcut("resume_pending", {"reply": {"text": text, "button_id": None}})
    if pending is None and queue and not has_files:
        typed = normalize(text)
        if typed in QUEUE_GO_WORDS:
            return Shortcut("queue_go")
        if typed in QUEUE_DROP_WORDS:
            return Shortcut("queue_drop")
    if not has_files:
        resume = resume_shortcut(text, drafts or [])
        if resume:
            return resume
    if not has_files and is_greeting(text) and not agent_takes_over:
        # With a question open the greeting is not an answer to it (a hello never is): it says hello and shows the question again, with no model (document 13, declared addition PED-12). Before this
        # it went to the router, which said "no estoy seguro de lo que necesitas" to a hello (found in a real chat, 2026-10-03).
        return Shortcut("greeting" if pending is None else "greeting_pending")
    return None
