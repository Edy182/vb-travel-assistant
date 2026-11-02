# -*- coding: utf-8 -*-
"""The hours a flight may have to be offered at all (Edgar, 2026-11-02: «horarios decentes y humanos»).

A search that sorts by price brings the cheapest flights, and the cheapest ones leave and return in the middle of the night (CDMX - Cancún, 2026-11-02: 8 of the 10 options returned at 01:25). So the hours are a
RULE, not a penalty: a package whose flight leaves or returns outside these windows is not offered, unless the portal has nothing else (then the message says so, as with the airports rule).

HEURISTIC (named): the windows were proposed by the author and accepted by Edgar in chat; they are about the DEPARTURE of each direction because that is what the portal's «Horarios» sliders filter. Gisela's own rule
(arrive by 14:00 going, leave between 13:00 and 16:00 coming back) stays a preference inside the «best» label (`portal_packages`), not a filter. What would replace these: the franchises' own feedback."""
from __future__ import annotations

OUTBOUND = ("06:00", "20:00")   # the flight to the destination leaves between these hours
INBOUND = ("08:00", "21:00")    # the flight back leaves between these hours


def humane(legs: list[dict]) -> bool:
    """True when a round trip leaves and returns inside the windows. Anything that is not a plain round trip (one leg, more than two) is not judged."""
    if len(legs) != 2:
        return True
    going, coming = legs
    return OUTBOUND[0] <= going["depart"] <= OUTBOUND[1] and INBOUND[0] <= coming["depart"] <= INBOUND[1]
