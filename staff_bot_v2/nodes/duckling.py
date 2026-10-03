# -*- coding: utf-8 -*-
"""Duckling, the second computation of a reminder's date (document 11, decision 1; rule REC-09): Facebook's rule-based parser of time expressions, run as a service of our own.

Why it and not `dateparser` (document 11 named that one): the validation the document itself asked for was done on 2026-10-02 with 30 real Spanish expressions and `dateparser` understood about 9 of
them, some of them WRONG without saying so ("a las 9" as next Friday at midnight; "el viernes a las 10" as Saturday 00:00), while Duckling understood 29 of 30 and says the GRAIN of what it
read (day, hour...), which is what REC-02 needs (a date with no time said gets 9:00). Duckling is BSD-3 (free for commercial use), about 34 MB of memory in the test, and a plain HTTP
server: `POST /parse` with `locale`, `text`, `dims`, `tz` and `reftime` (github.com/facebook/duckling). Its Spanish rules live in `Duckling/Time/ES`.

**Wall-clock time, not zones** (found in the first end-to-end run, 2026-10-02): the public image is four years old and its time-zone database still gives Mexico City daylight saving time (it answers
`-05:00` in September, not `-06:00`), so every date came out a day or an hour off. The client therefore never asks Duckling to do zone arithmetic: it sends the person's WALL-CLOCK time as if it were
UTC (`tz=UTC`, `reftime` that instant), and reads the digits of the answer back as wall-clock time. Zones are handled here, with the tz database of this machine.

The model proposes the date; this is only the CHECK, so it never blocks: if the service is not configured (`DUCKLING_URL` unset), is down or answers nonsense, `parse_times` returns None and the
reminder goes on with the model's date, which the person always sees in the confirmation (REC-01).

Nothing in this file imports `langgraph` or `langchain`.
"""
from __future__ import annotations

import json
import logging
import os
from dataclasses import dataclass
from datetime import datetime, timezone

import requests

log = logging.getLogger(__name__)
URL_ENV = "DUCKLING_URL"
LOCALE = "es_MX"
TIMEOUT_SECONDS = 3.0


@dataclass(frozen=True)
class Reading:
    when: datetime       # wall-clock time in the person's zone, no tzinfo
    grain: str           # second, minute, hour, day, week, month, quarter, year: or "interval" for "esta tarde"


def _wall_clock(value: str) -> datetime:
    """The digits of Duckling's answer as a wall-clock time: it was asked in UTC, so the offset says nothing."""
    return datetime.fromisoformat(value).replace(tzinfo=None)


def readings_from(answer: list[dict]) -> list[Reading]:
    """What Duckling understood, best first. An interval ("esta tarde", "el fin de semana") is kept as one reading with the grain "interval": it is not an instant."""
    found: list[Reading] = []
    for entity in answer:
        if entity.get("dim") != "time":
            continue
        value = entity.get("value") or {}
        first = (value.get("values") or [value])[0]
        if "value" in first:
            found.append(Reading(_wall_clock(first["value"]), first.get("grain") or value.get("grain") or "day"))
        elif "from" in first:
            found.append(Reading(_wall_clock(first["from"]["value"]), "interval"))
    return found


def parse_times(text: str, now_local: datetime, tz_name: str, *, url: str | None = None, post=requests.post) -> list[Reading] | None:
    """The readings of `text` as of `now_local` (the person's wall-clock time; `tz_name` is only for the log), or None when the service cannot say (not configured, down, a malformed answer). An
    empty list means it read no time."""
    base = url or os.environ.get(URL_ENV)
    if not base or not text.strip():
        return None
    try:
        response = post(f"{base.rstrip('/')}/parse", data={"locale": LOCALE, "text": text, "dims": json.dumps(["time"]), "tz": "UTC",
                                                          "reftime": int(now_local.replace(tzinfo=timezone.utc).timestamp() * 1000)}, timeout=TIMEOUT_SECONDS)
        response.raise_for_status()
        return readings_from(response.json())
    except Exception as error:   # the check never blocks a reminder
        log.warning("duckling could not answer for %s (%s: %s): the date is not double-checked", tz_name, type(error).__name__, error)
        return None


__all__ = ["Reading", "parse_times", "readings_from"]
