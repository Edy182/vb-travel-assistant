# -*- coding: utf-8 -*-
"""`verify_figures` (document 07, decision 4; rule CST-06): every amount, count and date the answer says has to be in the tools' results, or the answer is not sent as written.

The check is fail-closed and mechanical, on purpose: the practice for numeric answers from a model is to check each number against a structured source and treat what cannot be
matched as unverified (the "claim-bound numbers" line of work, e.g. Proof-Carrying Numbers, arXiv 2509.06902: verification belongs to the renderer, not to the model). Ours:

1. Dates the text says ("20 de diciembre", "20 dic 2026") must match a date of the results by day and month (and by year if the text gives one).
2. Every other number in the text must be a number that appears in the results, compared by value ("$52,500" and "52500.00" are the same), so a counted, summed or converted figure
   the tools did not hand over is refused: the tools compute totals, balances and rates for exactly that reason.

**Known limit (document 07/24), kept on record:** this protects against the model INVENTING a figure, not against a source carrying a false one. A number that happens to equal some
other number of the results passes (a wrong pairing): the answer's figures are all real, which bounds the harm, and the evaluation set measures the pairings.

Nothing in this file imports `langgraph` or `langchain`.
"""
from __future__ import annotations

import json
import re
from decimal import Decimal, InvalidOperation

MONTHS = {"enero": 1, "ene": 1, "febrero": 2, "feb": 2, "marzo": 3, "mar": 3, "abril": 4, "abr": 4, "mayo": 5, "may": 5, "junio": 6, "jun": 6, "julio": 7, "jul": 7,
          "agosto": 8, "ago": 8, "septiembre": 9, "sept": 9, "sep": 9, "octubre": 10, "oct": 10, "noviembre": 11, "nov": 11, "diciembre": 12, "dic": 12}
_MONTH_ALTERNATIVES = "|".join(sorted(MONTHS, key=len, reverse=True))
_TEXT_DATE = re.compile(rf"\b(\d{{1,2}})\s+(?:de\s+)?({_MONTH_ALTERNATIVES})\b(?:\s+(?:de\s+)?(\d{{4}}))?", re.IGNORECASE)
_ISO_DATE = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")
_NUMBER = re.compile(r"\d+(?:[.,]\d+)*")
_PHONE = re.compile(r"\+?\d[\d\s().-]{7,}\d")   # a run of digits written as a phone: «55 1234 5678», «+52 55 1234 5678», «+525512345678», «(55) 1234-5678»


def _canonical(token: str) -> str | None:
    """"52,500" and "52500.00" and "52500" are the same number; "1,5" is one and a half."""
    if re.fullmatch(r"\d{1,3}(,\d{3})+(\.\d+)?", token):
        token = token.replace(",", "")
    elif re.fullmatch(r"\d+,\d{1,2}", token):
        token = token.replace(",", ".")
    try:
        return format(Decimal(token).normalize(), "f")
    except InvalidOperation:
        return None


def _numbers(text: str) -> set[str]:
    return {c for token in _NUMBER.findall(text) if (c := _canonical(token)) is not None}


def _dates_of_results(results_text: str) -> set[tuple[int, int, int]]:
    return {(int(y), int(m), int(d)) for y, m, d in _ISO_DATE.findall(results_text)}


def _phones(text: str) -> set[str]:
    """The phone numbers a text writes, each as its last ten digits (the same number is «+52 55 1234 5678», «55 1234 5678» and «+525512345678»)."""
    found = set()
    for span in _PHONE.findall(text):
        digits = re.sub(r"\D", "", span)
        if len(digits) >= 10:
            found.add(digits[-10:])
    return found


def _without_known_phones(answer: str, results_text: str) -> str:
    """The answer with the phone numbers that ALSO appear in the results taken out, whatever the format: a number written with spaces is several numbers to the check below, and none of them is in the results.
    A phone that is not in the results stays in the text, so it is refused like any invented figure (fail-closed, as everywhere in this file)."""
    known = _phones(results_text)
    if not known:
        return answer
    return _PHONE.sub(lambda m: " " if len(re.sub(r"\D", "", m.group(0))) >= 10 and re.sub(r"\D", "", m.group(0))[-10:] in known else m.group(0), answer)


def unverified_figures(answer: str, results: dict) -> list[str]:
    """The figures of `answer` that the `results` do not contain (empty: the answer is faithful to them)."""
    results_text = json.dumps(results, ensure_ascii=False, default=str)
    answer = _without_known_phones(answer, results_text)   # a phone the person or a tool gave is repeated, whatever its format
    allowed, known_dates = _numbers(results_text), _dates_of_results(results_text)
    wrong: list[str] = []
    for match in _TEXT_DATE.finditer(answer):
        day, month, year = int(match.group(1)), MONTHS[match.group(2).lower()], match.group(3)
        if not any(d == day and m == month and (year is None or y == int(year)) for y, m, d in known_dates):
            wrong.append(match.group(0))
    without_dates = _TEXT_DATE.sub(" ", answer)
    for token in _NUMBER.findall(without_dates):
        canonical = _canonical(token)
        if canonical is None or canonical not in allowed:
            wrong.append(token)
    return wrong


_NUMERIC_DATE = re.compile(r"\b(\d{1,2})[/.-](\d{1,2})(?:[/.-](\d{2,4}))?\b")


def _dates_of_text(text: str) -> set[tuple[int, int]]:
    """The (day, month) pairs a document's text writes, in any of the forms people use: «20 de diciembre», «20 dic 2026», «20/12/2026», «2026-12-20»."""
    found = {(int(d), MONTHS[m.lower()]) for d, m, _ in _TEXT_DATE.findall(text)}
    found |= {(int(d), int(m)) for _, m, d in _ISO_DATE.findall(text)}
    found |= {(int(d), int(m)) for d, m, _ in _NUMERIC_DATE.findall(text)}
    return found


def unverified_in_document(answer: str, document_text: str) -> list[str]:
    """`unverified_figures` for an answer about the TEXT of a document (document 07, `read_document`): every date the answer writes has to be a day and month the document writes, and every other number
    has to be a number of the document, compared by value. The document is the source here, so the dates are not ISO and the check is by day and month. Same known limit as above: it stops an
    invented figure, not a wrong pairing of real ones."""
    allowed, known = _numbers(document_text), _dates_of_text(document_text)
    wrong: list[str] = []
    for match in _TEXT_DATE.finditer(answer):
        if (int(match.group(1)), MONTHS[match.group(2).lower()]) not in known:
            wrong.append(match.group(0))
    for token in _NUMBER.findall(_TEXT_DATE.sub(" ", answer)):
        canonical = _canonical(token)
        if canonical is None or canonical not in allowed:
            wrong.append(token)
    return wrong


__all__ = ["unverified_figures", "unverified_in_document"]
