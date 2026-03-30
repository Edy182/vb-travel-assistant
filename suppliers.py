"""
Supplier integration module.
Searches hotel availability from TravelgateX (Hotel-X GraphQL API).
Falls back to mock data when credentials are not configured.
"""
import os
import requests
import json
from datetime import datetime


TRAVELGATE_URL = "https://api.travelgate.com"
TRAVELGATE_API_KEY = os.getenv("TRAVELGATE_API_KEY", "")
TRAVELGATE_CLIENT = os.getenv("TRAVELGATE_CLIENT", "")
TRAVELGATE_ACCESS_CODES = [
    a.strip() for a in os.getenv("TRAVELGATE_ACCESS_CODES", "").split(",") if a.strip()
]


def search_hotels(quote_request):
    """
    Search hotel availability based on a quote_request dict.
    Returns a list of hotel options with pricing.
    """
    if TRAVELGATE_API_KEY and TRAVELGATE_CLIENT and TRAVELGATE_ACCESS_CODES:
        return _search_travelgate(quote_request)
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
    destino = (quote_request.get("destino") or "").lower()
    adultos = quote_request.get("adultos", 2)
    ninos = quote_request.get("ninos", 0)
    total_pax = adultos + ninos
    categoria = (quote_request.get("categoria_hotel") or "").lower()

    # Mock hotel database by destination
    hotels = {
        "cancun": [
            {"hotel_name": "Grand Palladium Costa Mujeres", "board": "AI", "base_pp": 4200, "stars": 5},
            {"hotel_name": "Hotel Xcaret Arte", "board": "AI", "base_pp": 6800, "stars": 5},
            {"hotel_name": "Hyatt Zilara Cancun", "board": "AI", "base_pp": 5100, "stars": 5},
            {"hotel_name": "Barcelo Maya Grand Resort", "board": "AI", "base_pp": 3600, "stars": 4},
            {"hotel_name": "RIU Cancun", "board": "AI", "base_pp": 3200, "stars": 4},
            {"hotel_name": "Oasis Palm", "board": "AI", "base_pp": 2100, "stars": 3},
        ],
        "los cabos": [
            {"hotel_name": "Marquis Los Cabos", "board": "AI", "base_pp": 7500, "stars": 5},
            {"hotel_name": "Hyatt Ziva Los Cabos", "board": "AI", "base_pp": 5200, "stars": 5},
            {"hotel_name": "RIU Palace Baja California", "board": "AI", "base_pp": 3800, "stars": 4},
            {"hotel_name": "Sandos Finisterra", "board": "AI", "base_pp": 2900, "stars": 4},
        ],
        "riviera maya": [
            {"hotel_name": "Hotel Xcaret Mexico", "board": "AI", "base_pp": 6200, "stars": 5},
            {"hotel_name": "Grand Velas Riviera Maya", "board": "AI", "base_pp": 8500, "stars": 5},
            {"hotel_name": "Barcelo Maya Palace", "board": "AI", "base_pp": 3400, "stars": 4},
            {"hotel_name": "RIU Tequila", "board": "AI", "base_pp": 2800, "stars": 4},
            {"hotel_name": "Iberostar Paraiso Beach", "board": "AI", "base_pp": 3100, "stars": 4},
        ],
    }

    # Find best match for destination
    matched = []
    for key, hotel_list in hotels.items():
        if key in destino or destino in key:
            matched = hotel_list
            break

    # Fallback generic hotels
    if not matched:
        matched = [
            {"hotel_name": f"Hotel Premium {destino.title()}", "board": "BB", "base_pp": 3500, "stars": 5},
            {"hotel_name": f"Hotel Comfort {destino.title()}", "board": "BB", "base_pp": 2200, "stars": 4},
            {"hotel_name": f"Hotel Basico {destino.title()}", "board": "RO", "base_pp": 1400, "stars": 3},
        ]

    # Filter by category
    if "5" in categoria or "lujo" in categoria:
        matched = [h for h in matched if h["stars"] >= 5] or matched
    elif "4" in categoria:
        matched = [h for h in matched if h["stars"] >= 4] or matched
    elif "3" in categoria:
        matched = [h for h in matched if h["stars"] >= 3] or matched

    # Calculate nights
    try:
        check_in = datetime.strptime(quote_request.get("fecha_ida", ""), "%Y-%m-%d")
        check_out = datetime.strptime(quote_request.get("fecha_vuelta", ""), "%Y-%m-%d")
        nights = (check_out - check_in).days
    except (ValueError, TypeError):
        nights = 3

    nights = max(nights, 1)

    board_labels = {"AI": "Todo Incluido", "BB": "Desayuno", "RO": "Solo Habitacion", "HB": "Media Pension"}

    results = []
    for h in matched:
        price_pp = h["base_pp"] * nights
        results.append({
            "hotel_name": h["hotel_name"],
            "hotel_code": f"MOCK_{h['hotel_name'][:6].upper().replace(' ', '')}",
            "board": board_labels.get(h["board"], h["board"]),
            "price_total": price_pp * total_pax,
            "price_per_person": price_pp,
            "price_currency": "MXN",
            "refundable": True,
            "rooms": [f"Habitacion doble - {nights} noches"],
            "supplier": "demo",
            "stars": h["stars"],
            "option_id": f"mock_{h['hotel_name'][:10].lower().replace(' ', '_')}",
        })

    results.sort(key=lambda x: x["price_per_person"])

    return {"results": results, "errors": [], "source": "mock"}
