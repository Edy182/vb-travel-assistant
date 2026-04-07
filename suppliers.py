"""
Supplier integration module.
Searches hotel availability from TravelgateX (Hotel-X GraphQL API).
Falls back to mock data when credentials are not configured.
"""
import os
import requests
import json
from datetime import datetime


import anthropic

TRAVELGATE_URL = "https://api.travelgate.com"
TRAVELGATE_API_KEY = os.getenv("TRAVELGATE_API_KEY", "")
TRAVELGATE_CLIENT = os.getenv("TRAVELGATE_CLIENT", "")
TRAVELGATE_ACCESS_CODES = [
    a.strip() for a in os.getenv("TRAVELGATE_ACCESS_CODES", "").split(",") if a.strip()
]


def _should_include_flights(tipo, ciudad_salida):
    """Use AI to determine if the customer wants flights included."""
    if ciudad_salida:
        return True
    if not tipo:
        return True  # Default to including flights
    try:
        client = anthropic.Anthropic()
        resp = client.messages.create(
            model="claude-haiku-4-5-20251001",
            max_tokens=1,
            messages=[{"role": "user", "content": f'The customer requested this trip type: "{tipo}". Does this include flights? Answer only "y" or "n".'}],
        )
        answer = resp.content[0].text.strip().lower()
        return answer.startswith("y")
    except Exception as e:
        print(f"Flight detection error: {e}")
        return True  # Default to including flights


TRAVELINN_USER = os.getenv("TRAVELINN_USER", "")
TRAVELINN_PASS = os.getenv("TRAVELINN_PASS", "")


def search_hotels(quote_request):
    """
    Search hotel availability based on a quote_request dict.
    Priority: TravelgateX API > Travel Inn browser > Mock data
    """
    if TRAVELGATE_API_KEY and TRAVELGATE_CLIENT and TRAVELGATE_ACCESS_CODES:
        return _search_travelgate(quote_request)
    elif TRAVELINN_USER and TRAVELINN_PASS:
        try:
            from browser_agent import search_travelinn
            return search_travelinn(quote_request)
        except Exception as e:
            print(f"TravelInn browser search failed: {e}, falling back to mock")
            return _search_mock(quote_request)
    else:
        return _search_mock(quote_request)


def _build_occupancies(quote_request):
    """Build TravelgateX occupancies from quote_request."""
    adultos = quote_request.get("adultos", 2)
    ninos = quote_request.get("ninos", 0)
    edades_ninos = quote_request.get("edades_ninos", [])

    paxes = [{"age": 30} for _ in range(adultos)]
    for i in range(ninos):
        age = edades_ninos[i] if i < len(edades_ninos) else 8
        paxes.append({"age": age})

    return [{"paxes": paxes}]


def _search_travelgate(quote_request):
    """Search TravelgateX Hotel-X API."""
    occupancies = _build_occupancies(quote_request)
    access_includes = json.dumps(TRAVELGATE_ACCESS_CODES)

    query = """
    query {{
      hotelX {{
        search(
          criteria: {{
            checkIn: "{check_in}"
            checkOut: "{check_out}"
            occupancies: {occupancies}
            language: "es"
            currency: "MXN"
            nationality: "MX"
          }}
          settings: {{
            client: "{client}"
            timeout: 24000
          }}
          filter: {{
            access: {{ includes: {access_codes} }}
          }}
        ) {{
          options {{
            id
            accessCode
            hotelCode
            hotelName
            boardCode
            status
            price {{ gross net currency }}
            rooms {{ code description }}
            cancelPolicy {{ refundable }}
          }}
          errors {{ code type description }}
        }}
      }}
    }}
    """.format(
        check_in=quote_request.get("fecha_ida", ""),
        check_out=quote_request.get("fecha_vuelta", ""),
        occupancies=json.dumps(occupancies),
        client=TRAVELGATE_CLIENT,
        access_codes=access_includes,
    )

    headers = {
        "Authorization": f"Apikey {TRAVELGATE_API_KEY}",
        "Content-Type": "application/json",
        "Accept-Encoding": "gzip",
    }

    try:
        resp = requests.post(
            TRAVELGATE_URL,
            json={"query": query},
            headers=headers,
            timeout=30,
        )
        data = resp.json()

        search_data = data.get("data", {}).get("hotelX", {}).get("search", {})
        errors = search_data.get("errors") or []
        options = search_data.get("options") or []

        if errors and not options:
            print(f"TravelgateX errors: {errors}")
            return {"results": [], "errors": [e.get("description", "") for e in errors], "source": "travelgatex"}

        results = []
        for opt in options:
            price = opt.get("price", {})
            results.append({
                "hotel_name": opt.get("hotelName", ""),
                "hotel_code": opt.get("hotelCode", ""),
                "board": opt.get("boardCode", ""),
                "price_total": float(price.get("net") or price.get("gross") or 0),
                "price_currency": price.get("currency", "MXN"),
                "refundable": (opt.get("cancelPolicy") or {}).get("refundable", False),
                "rooms": [r.get("description", "") for r in (opt.get("rooms") or [])],
                "supplier": opt.get("accessCode", ""),
                "option_id": opt.get("id", ""),
            })

        # Sort by price
        results.sort(key=lambda x: x["price_total"])

        return {"results": results, "errors": [], "source": "travelgatex"}

    except Exception as e:
        print(f"TravelgateX search error: {e}")
        return {"results": [], "errors": [str(e)], "source": "travelgatex"}


def _search_mock(quote_request):
    """
    Return mock hotel results that match the TravelgateX response structure.
    Used for development and testing.
    """
    # Normalize: lowercase + strip accents so "Cancún" matches "cancun".
    import unicodedata
    _raw_destino = (quote_request.get("destino") or "").lower()
    destino = "".join(
        c for c in unicodedata.normalize("NFD", _raw_destino)
        if unicodedata.category(c) != "Mn"
    )
    adultos = quote_request.get("adultos", 2)
    ninos = quote_request.get("ninos", 0)
    total_pax = adultos + ninos
    tipo = (quote_request.get("tipo") or "").lower()
    ciudad_salida = (quote_request.get("ciudad_salida") or "").strip()
    include_flights = _should_include_flights(tipo, ciudad_salida)

    # Determine board type from tipo
    if "todo incluido" in tipo or "all inclusive" in tipo:
        default_board = "AI"
    elif "desayuno" in tipo:
        default_board = "BB"
    else:
        default_board = "AI"  # Default to all-inclusive for Mexican destinations

    # Mock hotel database by destination — multiple providers per hotel
    hotels_db = {
        "cancun": [
            {"hotel_name": "Grand Palladium Costa Mujeres", "base_pp": 4200, "stars": 5, "zone": "Costa Mujeres", "provider": "Hotel DO"},
            {"hotel_name": "Hotel Xcaret Arte", "base_pp": 6800, "stars": 5, "zone": "Playa del Carmen", "provider": "Expedia TAAP"},
            {"hotel_name": "Hyatt Zilara Cancun", "base_pp": 5100, "stars": 5, "zone": "Zona Hotelera", "provider": "Hotel DO"},
            {"hotel_name": "Secrets The Vine Cancun", "base_pp": 5600, "stars": 5, "zone": "Zona Hotelera", "provider": "Travel Inn"},
            {"hotel_name": "Barcelo Maya Grand Resort", "base_pp": 3600, "stars": 4, "zone": "Riviera Maya", "provider": "Barcelo Pro"},
            {"hotel_name": "RIU Cancun", "base_pp": 3200, "stars": 4, "zone": "Zona Hotelera", "provider": "RIU PRO"},
            {"hotel_name": "Dreams Sands Cancun", "base_pp": 3800, "stars": 4, "zone": "Zona Hotelera", "provider": "Hotel DO"},
            {"hotel_name": "Oasis Palm", "base_pp": 2100, "stars": 3, "zone": "Zona Hotelera", "provider": "Travel Inn"},
            {"hotel_name": "GR Solaris Cancun", "base_pp": 2500, "stars": 4, "zone": "Zona Hotelera", "provider": "Euromundo"},
        ],
        "los cabos": [
            {"hotel_name": "Marquis Los Cabos", "base_pp": 7500, "stars": 5, "zone": "San Jose del Cabo", "provider": "Hotel DO"},
            {"hotel_name": "Hyatt Ziva Los Cabos", "base_pp": 5200, "stars": 5, "zone": "San Jose del Cabo", "provider": "Travel Inn"},
            {"hotel_name": "Grand Velas Los Cabos", "base_pp": 9200, "stars": 5, "zone": "San Jose del Cabo", "provider": "Expedia TAAP"},
            {"hotel_name": "RIU Palace Baja California", "base_pp": 3800, "stars": 4, "zone": "Cabo San Lucas", "provider": "RIU PRO"},
            {"hotel_name": "Sandos Finisterra", "base_pp": 2900, "stars": 4, "zone": "Cabo San Lucas", "provider": "Hotel DO"},
            {"hotel_name": "Pueblo Bonito Rose", "base_pp": 3400, "stars": 4, "zone": "Cabo San Lucas", "provider": "Travel Inn"},
        ],
        "riviera maya": [
            {"hotel_name": "Hotel Xcaret Mexico", "base_pp": 6200, "stars": 5, "zone": "Playa del Carmen", "provider": "Expedia TAAP"},
            {"hotel_name": "Grand Velas Riviera Maya", "base_pp": 8500, "stars": 5, "zone": "Playa del Carmen", "provider": "Hotel DO"},
            {"hotel_name": "Secrets Akumal", "base_pp": 5400, "stars": 5, "zone": "Akumal", "provider": "Travel Inn"},
            {"hotel_name": "Barcelo Maya Palace", "base_pp": 3400, "stars": 4, "zone": "Puerto Aventuras", "provider": "Barcelo Pro"},
            {"hotel_name": "RIU Tequila", "base_pp": 2800, "stars": 4, "zone": "Playacar", "provider": "RIU PRO"},
            {"hotel_name": "Iberostar Paraiso Beach", "base_pp": 3100, "stars": 4, "zone": "Playacar", "provider": "Hotel DO"},
            {"hotel_name": "Dreams Riviera Cancun", "base_pp": 4100, "stars": 5, "zone": "Puerto Morelos", "provider": "Euromundo"},
        ],
        "playa del carmen": [
            {"hotel_name": "Hotel Xcaret Mexico", "base_pp": 6200, "stars": 5, "zone": "Playa del Carmen", "provider": "Expedia TAAP"},
            {"hotel_name": "Grand Hyatt Playa del Carmen", "base_pp": 4800, "stars": 5, "zone": "Playa del Carmen", "provider": "Hotel DO"},
            {"hotel_name": "The Fives Beach Hotel", "base_pp": 3900, "stars": 5, "zone": "Playa del Carmen", "provider": "Travel Inn"},
            {"hotel_name": "Sandos Playacar", "base_pp": 2700, "stars": 4, "zone": "Playacar", "provider": "Hotel DO"},
            {"hotel_name": "Allegro Playacar", "base_pp": 2200, "stars": 4, "zone": "Playacar", "provider": "Euromundo"},
        ],
        "huatulco": [
            {"hotel_name": "Secrets Huatulco", "base_pp": 4800, "stars": 5, "zone": "Bahia de Tangolunda", "provider": "Hotel DO"},
            {"hotel_name": "Las Brisas Huatulco", "base_pp": 3500, "stars": 5, "zone": "Bahia de Tangolunda", "provider": "Travel Inn"},
            {"hotel_name": "Barcelo Huatulco", "base_pp": 2600, "stars": 4, "zone": "Bahia de Tangolunda", "provider": "Barcelo Pro"},
            {"hotel_name": "Dreams Huatulco", "base_pp": 3200, "stars": 4, "zone": "Bahia de Tangolunda", "provider": "Euromundo"},
        ],
        "puerto vallarta": [
            {"hotel_name": "Grand Velas Riviera Nayarit", "base_pp": 7800, "stars": 5, "zone": "Nuevo Vallarta", "provider": "Hotel DO"},
            {"hotel_name": "Secrets Vallarta Bay", "base_pp": 4600, "stars": 5, "zone": "Zona Hotelera", "provider": "Travel Inn"},
            {"hotel_name": "Hard Rock Hotel Vallarta", "base_pp": 4200, "stars": 5, "zone": "Nuevo Vallarta", "provider": "Expedia TAAP"},
            {"hotel_name": "RIU Vallarta", "base_pp": 2800, "stars": 4, "zone": "Nuevo Vallarta", "provider": "RIU PRO"},
            {"hotel_name": "Barcelo Puerto Vallarta", "base_pp": 2400, "stars": 4, "zone": "Zona Hotelera", "provider": "Barcelo Pro"},
            {"hotel_name": "Sunscape Puerto Vallarta", "base_pp": 2100, "stars": 3, "zone": "Zona Hotelera", "provider": "Hotel DO"},
        ],
    }

    # Mock flight prices by departure city
    flight_prices = {
        "cdmx": {"cancun": 2800, "los cabos": 3200, "riviera maya": 2800, "playa del carmen": 2800, "huatulco": 2400, "puerto vallarta": 2200},
        "mexico": {"cancun": 2800, "los cabos": 3200, "riviera maya": 2800, "playa del carmen": 2800, "huatulco": 2400, "puerto vallarta": 2200},
        "guadalajara": {"cancun": 3400, "los cabos": 2600, "riviera maya": 3400, "playa del carmen": 3400, "huatulco": 3000, "puerto vallarta": 1200},
        "monterrey": {"cancun": 3000, "los cabos": 3600, "riviera maya": 3000, "playa del carmen": 3000, "huatulco": 3800, "puerto vallarta": 2800},
    }
    default_flight = 3000  # Default roundtrip per person

    # Find best match for destination
    matched = []
    for key, hotel_list in hotels_db.items():
        if key in destino or destino in key:
            matched = hotel_list
            break

    # Fallback generic hotels
    if not matched:
        matched = [
            {"hotel_name": f"Hotel Premium {destino.title()}", "base_pp": 4500, "stars": 5, "zone": destino.title(), "provider": "Hotel DO"},
            {"hotel_name": f"Hotel Superior {destino.title()}", "base_pp": 3200, "stars": 4, "zone": destino.title(), "provider": "Travel Inn"},
            {"hotel_name": f"Hotel Comfort {destino.title()}", "base_pp": 2200, "stars": 4, "zone": destino.title(), "provider": "Expedia TAAP"},
            {"hotel_name": f"Hotel Economico {destino.title()}", "base_pp": 1400, "stars": 3, "zone": destino.title(), "provider": "Euromundo"},
        ]

    # Calculate nights
    try:
        check_in = datetime.strptime(quote_request.get("fecha_ida", ""), "%Y-%m-%d")
        check_out = datetime.strptime(quote_request.get("fecha_vuelta", ""), "%Y-%m-%d")
        nights = (check_out - check_in).days
    except (ValueError, TypeError):
        nights = 3

    nights = max(nights, 1)

    # Calculate flight price and assign airline
    flight_pp = 0
    flight_airline = ""
    mock_airlines = ["Aeromexico", "Volaris", "VivaAerobus", "Magnicharters"]
    if include_flights:
        ciudad = (quote_request.get("ciudad_salida") or "cdmx").lower()
        for city_key, routes in flight_prices.items():
            if city_key in ciudad or ciudad in city_key:
                for dest_key, price in routes.items():
                    if dest_key in destino or destino in dest_key:
                        flight_pp = price
                        break
                break
        if not flight_pp:
            flight_pp = default_flight
        import hashlib
        flight_airline = mock_airlines[int(hashlib.md5(destino.encode()).hexdigest(), 16) % len(mock_airlines)]

    board_labels = {"AI": "Todo Incluido", "BB": "Desayuno", "RO": "Solo Habitacion", "HB": "Media Pension"}

    results = []
    for h in matched:
        hotel_pp = h["base_pp"] * nights
        total_pp = hotel_pp + flight_pp
        results.append({
            "hotel_name": h["hotel_name"],
            "hotel_code": f"MOCK_{h['hotel_name'][:6].upper().replace(' ', '')}",
            "board": board_labels.get(default_board, default_board),
            "price_hotel_pp": hotel_pp,
            "price_flight_pp": flight_pp,
            "price_per_person": total_pp,
            "price_total": total_pp * total_pax,
            "price_currency": "MXN",
            "refundable": h["stars"] >= 4,
            "rooms": [f"Habitacion doble — {nights} noches"],
            "supplier": h.get("provider", "demo"),
            "stars": h["stars"],
            "zone": h.get("zone", ""),
            "nights": nights,
            "flight_included": include_flights,
            "airline": flight_airline if include_flights else "",
            "option_id": f"mock_{h['hotel_name'][:10].lower().replace(' ', '_')}",
        })

    results.sort(key=lambda x: x["price_per_person"])

    return {"results": results, "errors": [], "source": "mock"}
