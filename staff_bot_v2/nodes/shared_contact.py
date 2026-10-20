# -*- coding: utf-8 -*-
"""`shared_contact`: a contact card (vCard) that someone shares on WhatsApp, read as a NAME and PHONE NUMBERS. Pure code: no model, no database, no network.

What arrives (2026-10-19, read from a real message with `scripts/ver_ultimos_adjuntos.py`): one attachment with the type `text/vcard`, named `documento.vcard` (Twilio sends no file name: `webhook.attachment_name`),
and an empty message body. Twilio does not document the type; the other spellings of the same thing (`text/x-vcard`, `text/directory`, a `.vcf` file) are accepted too, because a different phone or a
different Twilio version may say another one (a guess, kept tolerant on purpose).

The file is read as vCard 3.0 / 4.0, the two WhatsApp writes: lines are unfolded (a line that starts with a space or a tab continues the one before), a property may carry a group (`item1.TEL`) and parameters
(`TEL;type=CELL;waid=5215562186196:+52 1 56 2186 1969`). The name is `FN`, else `N` (family;given;...). WhatsApp's `waid` parameter is the number of the contact's WhatsApp account, written as digits with
its country code: when it is there, it is the number (it is the one WhatsApp itself uses to open a chat), and the `TEL` text is not read.

**Bounds, checked before anything is read:** a card larger than `MAX_BYTES` is refused (the card of a person is under 2 KB; one with a photo can be 50 KB, and its text lines are still read), and at most `MAX_CONTACTS`
cards are read in one file. The text is decoded as UTF-8, a byte that is not text is replaced, and nothing in a card is ever executed or followed (a `URL` property is ignored).

Nothing in this file imports `langgraph` or `langchain`.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from staff_bot_v2.nodes.supplier_tools import normalize_phone

MAX_BYTES = 200 * 1024
MAX_CONTACTS = 5
VCARD_TYPES = frozenset({"text/vcard", "text/x-vcard", "text/directory", "text/x-vcalendar-contact"})
VCARD_EXTENSIONS = (".vcf", ".vcard")
_PROPERTY = re.compile(r"^(?:[A-Za-z0-9\-]+\.)?([A-Za-z0-9\-]+)((?:;[^:]*)?):(.*)$")


@dataclass(frozen=True)
class SharedContact:
    name: str
    phones: tuple[str, ...]      # E.164, the valid ones, with no repeats, in the order the card lists them
    unreadable: tuple[str, ...] = ()   # the phone texts that are not a valid number (said to the person, never guessed)


def is_vcard(file: dict) -> bool:
    """A file of a message that is a contact card, by its type or, when the type says nothing useful, by its name."""
    mime = (file.get("mime") or "").split(";")[0].strip().lower()
    name = (file.get("name") or "").strip().lower()
    return mime in VCARD_TYPES or name.endswith(VCARD_EXTENSIONS)


def only_contact_cards(files: list[dict] | None) -> bool:
    """True when there is at least one file and every file is a contact card."""
    return bool(files) and all(is_vcard(f) for f in files)


def _unfold(text: str) -> list[str]:
    lines: list[str] = []
    for raw in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if raw[:1] in (" ", "\t") and lines:
            lines[-1] += raw[1:]
        else:
            lines.append(raw)
    return lines


def _name(fn: str | None, n: str | None) -> str:
    if fn and fn.strip():
        return " ".join(fn.split())
    if n:
        family, given = (n.split(";") + ["", ""])[:2]
        return " ".join(f"{given} {family}".split())
    return ""


def parse_vcards(raw: bytes) -> list[SharedContact]:
    """The contacts of one file, at most `MAX_CONTACTS`; [] when it is too big or has no card."""
    if len(raw) > MAX_BYTES:
        return []
    text = raw.decode("utf-8", errors="replace").lstrip("\ufeff")
    contacts: list[SharedContact] = []
    fn = n = None
    phones: list[tuple[str, str]] = []   # (waid digits or "", the TEL text)
    inside = False
    for line in _unfold(text):
        stripped = line.strip()
        upper = stripped.upper()
        if upper == "BEGIN:VCARD":
            inside, fn, n, phones = True, None, None, []
            continue
        if upper == "END:VCARD":
            if inside:
                contacts.append(_contact(fn, n, phones))
            inside = False
            if len(contacts) >= MAX_CONTACTS:
                break
            continue
        if not inside:
            continue
        found = _PROPERTY.match(stripped)
        if not found:
            continue
        prop, params, value = found.group(1).upper(), found.group(2), found.group(3).strip()
        if prop == "FN":
            fn = value
        elif prop == "N":
            n = value
        elif prop == "TEL":
            waid = re.search(r"waid=(\d+)", params, flags=re.IGNORECASE)
            phones.append((waid.group(1) if waid else "", value))
    return contacts


def _contact(fn: str | None, n: str | None, phones: list[tuple[str, str]]) -> SharedContact:
    valid: list[str] = []
    unreadable: list[str] = []
    for waid, text in phones:
        e164 = normalize_phone(f"+{waid}" if waid else text)
        if e164 is None and waid:   # a waid that does not parse: the visible text may still be a good number
            e164 = normalize_phone(text)
        if e164 is None:
            if text and text not in unreadable:
                unreadable.append(text)
        elif e164 not in valid:
            valid.append(e164)
    return SharedContact(_name(fn, n), tuple(valid), tuple(unreadable))
