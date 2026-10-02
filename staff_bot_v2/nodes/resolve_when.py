# -*- coding: utf-8 -*-
"""`resolve_when`: from what the model proposed and what Duckling read, the moment a reminder is set for (document 11, decision 1; rules REC-02, REC-03, REC-07, REC-09). No model, no I/O.

The date is computed TWICE and compared: the model proposes `proposed` (what it understood of the words), `readings` is Duckling's own reading of the same words, and the code decides.
- **Both agree** (the same minute, or the same day when Duckling read only a day): that is the moment.
- **A date with no time said gets 9:00** (REC-02): Duckling's grain tells it ("el viernes" is a day, "el viernes a las 10" is an hour).
- **They disagree**, and both are still ahead: the person chooses between the two (REC-09). A reading that is already past is dropped: "el viernes" said on a Friday afternoon is Duckling's today
  and the model's next Friday, and only the second is a reminder.
- **Nothing in the future** (the day or the hour already passed, REC-03), **an interval or a week or a month with no day** ("esta tarde", "la próxima semana") or **no date at all**: the person is asked.
- **Never at night** (REC-07): a time between 22:00 and 07:00 is moved to 8:00, and the summary says so before the yes.
- **Duckling unavailable** (`readings` is None): the model's date stands, the check is skipped and the confirmation (REC-01) is the person's check.

Nothing in this file imports `langgraph` or `langchain`.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, time, timedelta
from enum import StrEnum

from staff_bot_v2.nodes.duckling import Reading

DEFAULT_TIME = time(9, 0)             # REC-02
NIGHT_FROM, NIGHT_TO = time(22, 0), time(7, 0)   # REC-07
MORNING = time(8, 0)
DAY_GRAINS = ("day",)
TIME_GRAINS = ("second", "minute", "hour")


class Outcome(StrEnum):
    OK = "ok"
    CHOOSE = "choose"          # two readings that disagree, both in the future: the person picks
    ASK = "ask"                # nothing usable in the future: the person says when


@dataclass(frozen=True)
class Resolution:
    outcome: Outcome
    when: datetime | None = None                 # OK
    options: tuple[datetime, ...] = ()           # CHOOSE: Duckling's reading first
    why: str | None = None                       # ASK: "past", "vague" or "none"
    moved_from_night: datetime | None = None     # OK: what was asked, if it fell at night and was moved to the morning


def parse_iso(value: str | None) -> datetime | None:
    """The model's proposal, `YYYY-MM-DDTHH:MM` (or just a date), as a wall-clock time; None if it is not one."""
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.strip())
    except ValueError:
        return None
    return parsed.replace(tzinfo=None) if parsed.tzinfo else parsed


def _from_reading(reading: Reading) -> tuple[datetime | None, bool]:
    """(the moment Duckling read, whether the person gave a time). None when it is not an instant (an interval, a week, a month)."""
    if reading.grain in TIME_GRAINS:
        return reading.when.replace(second=0, microsecond=0), True
    if reading.grain in DAY_GRAINS:
        return datetime.combine(reading.when.date(), DEFAULT_TIME), False
    return None, False


def _at_night(moment: datetime) -> bool:
    return moment.time() >= NIGHT_FROM or moment.time() < NIGHT_TO


def _morning_after(moment: datetime) -> datetime:
    day = moment.date() if moment.time() < NIGHT_TO else moment.date() + timedelta(days=1)
    return datetime.combine(day, MORNING)


def settle(moment: datetime, now: datetime) -> Resolution:
    """A moment the person chose or that was agreed: moved off the night (REC-07); past is asked again."""
    if _at_night(moment):
        moved = _morning_after(moment)
        return Resolution(Outcome.OK, moved, moved_from_night=moment) if moved > now else Resolution(Outcome.ASK, why="past")
    return Resolution(Outcome.OK, moment)


def resolve(proposed: datetime | None, readings: list[Reading] | None, now: datetime, *, time_only: bool = False) -> Resolution:
    """The moment, or what to ask. `now` is wall-clock in the person's zone. `time_only`: the person gave a time and no day ("a las 10" correcting a reminder): `proposed` is that time on the day the
    reminder already had, Duckling read the words alone (its own day is the next such time, not the reminder's), so only the TIME of day is compared and the day is the reminder's."""
    model = proposed.replace(second=0, microsecond=0) if proposed else None
    if readings is None:   # no second opinion: the model's date, which the person confirms
        return Resolution(Outcome.ASK, why="none") if model is None else (settle(model, now) if model > now else Resolution(Outcome.ASK, why="past"))
    code, gave_time = (None, False)
    for reading in readings:
        code, gave_time = _from_reading(reading)
        if code is not None:
            break
    if code is None and model is None:
        return Resolution(Outcome.ASK, why="vague" if readings else "none")
    if time_only and code is not None and model is not None and gave_time:
        if code.time() == model.time():
            return settle(model, now) if model > now else Resolution(Outcome.ASK, why="past")
        on_that_day = datetime.combine(model.date(), code.time())
        ahead = [moment for moment in (on_that_day, model) if moment > now]
        return Resolution(Outcome.CHOOSE, options=tuple(ahead)) if len(ahead) == 2 else (settle(ahead[0], now) if ahead else Resolution(Outcome.ASK, why="past"))
    if code is not None and model is not None:
        agree = code == model if gave_time else code.date() == model.date()
        if agree:
            return settle(code, now) if code > now else Resolution(Outcome.ASK, why="past")
        ahead = [moment for moment in (code, model) if moment > now]
        if len(ahead) == 2:
            return Resolution(Outcome.CHOOSE, options=(code, model))
        if len(ahead) == 1:
            return settle(ahead[0], now)
        return Resolution(Outcome.ASK, why="past")
    moment = code if code is not None else model
    return settle(moment, now) if moment > now else Resolution(Outcome.ASK, why="past")


__all__ = ["DEFAULT_TIME", "MORNING", "Outcome", "Resolution", "parse_iso", "resolve", "settle"]
