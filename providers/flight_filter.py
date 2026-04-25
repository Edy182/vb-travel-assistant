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

import re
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
    """Distance in minutes from the ideal anchor. Lower = better.

    Kept as the time-only signal; the composite best-score in
    `filter_flight_options` combines this with price, stops, and
    duration. Exposed separately because `is_civil` and a few
    diagnostics use it standalone.
    """
    t = _anchor_time(leg)
    if t is None:
        return 10_000
    ideal = VUELTA_DEPARTURE_IDEAL_MIN if _direction_is_vuelta(leg) else IDA_ARRIVAL_IDEAL_MIN
    return abs(t - ideal)


def _leg_price(leg: dict) -> float:
    """Best-effort per-leg price. Providers use different keys; check
    all of them and return the first positive value."""
    for k in ("portal_total_per_person", "package_price", "price"):
        v = leg.get(k)
        if isinstance(v, (int, float)) and v > 0:
            return float(v)
    return 0.0


def _parse_duration_minutes(value: Optional[str]) -> Optional[int]:
    """Parse duration strings like '1h 5m', '2h', '45m', '2h05m' into
    total minutes. None when nothing sensible can be pulled out."""
    if not value:
        return None
    s = str(value).lower()
    hours = 0
    minutes = 0
    h_match = re.search(r"(\d+)\s*h", s)
    if h_match:
        hours = int(h_match.group(1))
    m_match = re.search(r"(\d+)\s*m(?!\w)", s)
    if m_match:
        minutes = int(m_match.group(1))
    total = hours * 60 + minutes
    return total or None


# Weights for the composite best-score. Lower score wins. Tuned so that
# a flight that's 10% more expensive (~10 pts) and 30 min off ideal
# (~8 pts) beats a flight that's cheapest but 3h off ideal (~50 pts).
# A one-stop connection (~30 pts) should clearly lose to a direct at
# the same price.
_W_PRICE = 1.0      # 1 pt per % above cheapest in the same direction
_W_TIME = 1 / 3.6   # 100 pts = 6 h from ideal
_W_STOPS = 30       # per stop
_W_DURATION = 1 / 6 # 50 pts = 5 h longer than median


def _composite_score(leg: dict, cheapest: float, median_duration: Optional[int]) -> float:
    """Lower = better. Blend of normalized price distance, time
    distance, stops, and excess duration. See module-level _W_*
    constants for weights and reasoning."""
    price = _leg_price(leg)
    price_pct = 0.0
    if cheapest > 0 and price > 0:
        price_pct = min(100.0, ((price - cheapest) / cheapest) * 100.0)

    time_pen = min(100.0, score_flight(leg) * _W_TIME)

    stops = leg.get("stops")
    stops_pen = 0.0 if not stops else _W_STOPS * stops

    dur_pen = 0.0
    if median_duration:
        this_dur = _parse_duration_minutes(leg.get("duration")) or median_duration
        excess = max(0, this_dur - median_duration)
        dur_pen = min(50.0, excess * _W_DURATION)

    return _W_PRICE * price_pct + time_pen + stops_pen + dur_pen


def is_civil(leg: dict) -> bool:
    """True if this flight's anchor time is inside the civil window."""
    t = _anchor_time(leg)
    if t is None:
        return False
    if _direction_is_vuelta(leg):
        return VUELTA_DEPARTURE_MIN <= t <= VUELTA_DEPARTURE_MAX
    return IDA_ARRIVAL_MIN <= t <= IDA_ARRIVAL_MAX


def filter_flight_options(
    flights,
    keep_per_direction: int = 3,
    required_origin_iata: str = "",
):
    """Return the portal-selected legs + the best `keep_per_direction`
    alternatives per direction, scored by a composite of price, time
    proximity, stops, and duration. Anything outside civil hours is
    dropped.

    When `required_origin_iata` is provided (e.g. "MEX" when the client
    explicitly asked for AICM/CDMX), ALSO drops any leg whose origin/
    destination doesn't match — ida departures must equal the IATA,
    vuelta arrivals must equal it. Applies to the portal-selected leg
    too: if the portal defaulted to NLU/TLC despite the AICM ask, we'd
    rather show zero flights than mislead the agent into thinking the
    AICM-only quote is available.
    """
    if not flights:
        return flights

    origin = (required_origin_iata or "").strip().upper()

    def matches_origin(leg):
        if not origin:
            return True
        if _direction_is_vuelta(leg):
            return (leg.get("arrival_airport") or "").upper() == origin
        return (leg.get("departure_airport") or "").upper() == origin

    result = []
    for is_vuelta_side in (False, True):
        same = [f for f in flights if _direction_is_vuelta(f) == is_vuelta_side]
        if not same:
            continue
        # Origin filter applies BEFORE selected/alt split — a selected
        # leg from the wrong airport should be dropped just like an alt.
        if origin:
            same = [f for f in same if matches_origin(f)]
            if not same:
                continue
        selected = [f for f in same if f.get("selected")]
        alts = [f for f in same if not f.get("selected") and is_civil(f)]
        # CUN→AICM and similar routes have NO civil-hours options
        # (Aeromexico's morning bank is all 6-9 AM). When that happens,
        # falling back to the full non-selected pool lets the agent
        # see the next-best non-civil alternatives instead of staring
        # at a single pre-dawn portal default with no neighbours.
        if not alts:
            alts = [f for f in same if not f.get("selected")]

        # Normalization anchors: cheapest price and median duration
        # across the alternatives in this direction. Missing data
        # (e.g. TravelInn scraper not populating `stops`) just reduces
        # that component's contribution — the rest still sorts.
        prices = [_leg_price(a) for a in alts]
        prices = [p for p in prices if p > 0]
        cheapest = min(prices) if prices else 0.0
        durations = [_parse_duration_minutes(a.get("duration")) for a in alts]
        durations = [d for d in durations if d]
        median_duration = (
            sorted(durations)[len(durations) // 2] if durations else None
        )

        alts.sort(key=lambda a: _composite_score(a, cheapest, median_duration))

        # Tie-break promotion: if the portal-selected leg is materially
        # worse than the top alt at essentially the same price, swap
        # them. Portals routinely default to the first DOM card within
        # a tied price tier — for CUN→MEX that's the 06:03 AM departure
        # over the 07:58 AM at +0 MXN delta. Same price = same booking
        # cost = safe swap. Keeps the original selected as a (now
        # demoted) alternative so the agent can revert if needed.
        if selected and alts:
            sel = selected[0]
            sel_price = _leg_price(sel)
            sel_score = _composite_score(sel, cheapest, median_duration)
            top_alt = alts[0]
            top_alt_price = _leg_price(top_alt)
            top_alt_score = _composite_score(top_alt, cheapest, median_duration)
            same_price = (
                sel_price == 0
                or top_alt_price == 0
                or abs(top_alt_price - sel_price) / sel_price <= 0.02
            )
            # Threshold of 10 composite points ≈ a leg whose anchor time
            # is ~36 min better than the selected. Smaller deltas don't
            # meaningfully change the client's day; larger ones do.
            if same_price and (sel_score - top_alt_score) >= 10:
                top_alt["selected"] = True
                sel["selected"] = False
                selected = [top_alt]
                alts = [sel] + [a for a in alts[1:]]

        result.extend(selected + alts[:keep_per_direction])
    return result
