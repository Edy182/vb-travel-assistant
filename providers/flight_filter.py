"""
Shared civil-hours filter for flight options.

All scrapers (TravelInn, HotelDO, Xiinbal, Azabache) funnel their
`all_flight_options` through this helper so the agent only ever sees
flights whose times line up with typical Mexican resort check-in
(15:00) and check-out (12:00) windows. Redeyes and late-night returns
are dropped; remaining alternatives are ranked by proximity to the
ideal anchors and capped so the UI stays focused.

The cap + bounds are intentionally a bit wider than "ideal" so we still
surface a handful of alternatives per direction, but strict enough that
4 AM arrivals and midnight departures never reach the agent.
"""

from typing import Optional


# Hotel check-in 15:00, check-out 12:00 — anchor each direction there.
# Ida arrival ideal 15:00 = walk straight into check-in.
# Vuelta departure ideal 13:00 = checkout 12:00 + 1 h travel/airport.
IDA_ARRIVAL_IDEAL_MIN = 15 * 60
VUELTA_DEPARTURE_IDEAL_MIN = 13 * 60

# Civil window: flights outside these hours are dropped (except the
# one the portal pre-selected, which we always keep so the agent sees
# the default combo even when its timing is awkward).
IDA_ARRIVAL_MIN = 11 * 60   # 11:00 — earlier means waiting in lobby till 15:00
IDA_ARRIVAL_MAX = 21 * 60   # 21:00 — later wastes the travel day
VUELTA_DEPARTURE_MIN = 11 * 60   # 11:00 — earliest that still clears 12:00 checkout
VUELTA_DEPARTURE_MAX = 22 * 60   # 22:00 — late-night is OK on the way home


def parse_hhmm(value: Optional[str]) -> Optional[int]:
    """Parse 'HH:MM' → minutes since midnight. None on failure."""
    if not value:
        return None
    try:
        parts = str(value).split(":")
        if len(parts) < 2:
            return None
        return int(parts[0]) * 60 + int(parts[1])
    except Exception:
        return None


def _direction_is_vuelta(leg: dict) -> bool:
    d = (leg.get("direction") or "").lower()
    return "vuelta" in d or "regreso" in d


def _anchor_time(leg: dict) -> Optional[int]:
    """Minutes-since-midnight for the direction's decisive time:
    arrival for ida (when the client walks into the hotel),
    departure for vuelta (when the client leaves the hotel)."""
    key = "departure_time" if _direction_is_vuelta(leg) else "arrival_time"
    return parse_hhmm(leg.get(key))


def score_flight(leg: dict) -> int:
    """Distance in minutes from the ideal anchor. Lower = better."""
    t = _anchor_time(leg)
    if t is None:
        return 10_000
    ideal = VUELTA_DEPARTURE_IDEAL_MIN if _direction_is_vuelta(leg) else IDA_ARRIVAL_IDEAL_MIN
    return abs(t - ideal)


def is_civil(leg: dict) -> bool:
    """True if this flight's anchor time is inside the civil window."""
    t = _anchor_time(leg)
    if t is None:
        return False
    if _direction_is_vuelta(leg):
        return VUELTA_DEPARTURE_MIN <= t <= VUELTA_DEPARTURE_MAX
    return IDA_ARRIVAL_MIN <= t <= IDA_ARRIVAL_MAX


def filter_flight_options(flights, keep_per_direction: int = 3):
    """Return the portal-selected legs + the top `keep_per_direction`
    alternatives per direction whose hours are closest to check-in/out,
    dropping anything outside the civil window. The selected leg is
    always kept so the agent sees the default combo even if its timing
    is awkward. Preserves input ordering among kept alternatives (by
    score), not DOM order."""
    if not flights:
        return flights

    result = []
    for is_vuelta_side in (False, True):
        same = [f for f in flights if _direction_is_vuelta(f) == is_vuelta_side]
        if not same:
            continue
        selected = [f for f in same if f.get("selected")]
        alts = [f for f in same if not f.get("selected")]
        alts = [a for a in alts if is_civil(a)]
        alts.sort(key=score_flight)
        result.extend(selected + alts[:keep_per_direction])
    return result
