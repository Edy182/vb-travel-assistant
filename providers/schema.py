"""
Common result schema for all providers.

Every provider (TravelInn, HotelDO, Expedia, Xiinbal, Azabache)
must return results normalized to this shape so the frontend can
display them uniformly regardless of source.
"""

from dataclasses import dataclass, field


@dataclass
class ProviderRoom:
    room_type: str = ""
    board: str = ""            # "Todo Incluido", "Desayuno", "Solo Hospedaje"
    price_total: float = 0.0   # Package total for ALL travelers
    cancellation: str = ""     # "Cancelación GRATIS" or ""
    badge: str = ""            # "Gold", "Elite", etc.


@dataclass
class ProviderFlight:
    direction: str = "ida"     # "ida" or "vuelta"
    airline: str = ""
    departure_time: str = ""   # "06:00"
    arrival_time: str = ""     # "10:30"
    departure_airport: str = ""  # "MEX"
    arrival_airport: str = ""    # "CUN"
    route: str = ""            # "MEX-CUN"
    stops: int = 0
    duration: str = ""         # "2h 30m"
    flight_number: str = ""
    package_price: float = 0.0  # Per-person package price with this flight


@dataclass
class ProviderResult:
    """One hotel option from one provider."""
    hotel_name: str = ""
    supplier: str = ""         # "TravelInn", "HotelDO", "Expedia", etc.
    stars: int = 0
    zone: str = ""
    board: str = ""            # Default meal plan
    nights: int = 0
    price_per_person: float = 0.0
    price_per_night: float = 0.0
    price_total: float = 0.0
    price_currency: str = "MXN"
    badge: str = ""
    highlights: str = ""
    airline: str = ""
    flight_included: bool = False
    rooms: list = field(default_factory=list)           # list[ProviderRoom]
    recommended_room: dict = field(default_factory=dict)
    flight_details: list = field(default_factory=list)   # list[ProviderFlight]
    all_flight_options: list = field(default_factory=list)
    cheapest_combo: dict = field(default_factory=dict)
    travelinn_url: str = ""
    option_id: str = ""

    def to_dict(self) -> dict:
        """Convert to the dict format the frontend expects."""
        d = {}
        for k, v in self.__dict__.items():
            if isinstance(v, list):
                d[k] = [item.__dict__ if hasattr(item, "__dict__") and not isinstance(item, dict) else item for item in v]
            elif hasattr(v, "__dict__") and not isinstance(v, dict):
                d[k] = v.__dict__
            else:
                d[k] = v
        return d


@dataclass
class ProviderSearchResult:
    """Result from one provider's search."""
    source: str = ""           # "travelinn", "hoteldo", "expedia", etc.
    results: list = field(default_factory=list)  # list[ProviderResult]
    errors: list = field(default_factory=list)   # list[str]
    search_time_seconds: float = 0.0
