"""
AI vision fallback for scraper extraction.

When a provider's DOM extraction returns 0 hotels, the scraper can call
`extract_hotels_from_screenshot()` with a full-page screenshot. Uses
Claude Haiku 4.5 vision (~$0.005/image) to extract structured hotel data.

Strategy: DOM first (fast, free, accurate). Vision as safety net when
DOM breaks due to portal changes.
"""

import base64
import json
import os
from pathlib import Path

try:
    from dotenv import load_dotenv
    load_dotenv(Path(__file__).resolve().parent.parent / ".env", override=True)
except ImportError:
    pass


def extract_hotels_from_screenshot(screenshot_path, provider_name, max_results=10):
    """Use Claude vision to extract hotel data from a screenshot.

    Returns a list of hotel dicts matching the standard schema, or [] on failure.
    """
    if not os.path.exists(screenshot_path):
        print(f"[AI Vision] Screenshot not found: {screenshot_path}", flush=True)
        return []

    try:
        import anthropic
    except ImportError:
        print("[AI Vision] anthropic SDK not installed", flush=True)
        return []

    with open(screenshot_path, "rb") as f:
        img_bytes = f.read()

    if len(img_bytes) > 5_000_000:
        print(f"[AI Vision] Screenshot too large: {len(img_bytes)} bytes — skipping", flush=True)
        return []

    img_data = base64.standard_b64encode(img_bytes).decode("utf-8")

    prompt = f"""Extract hotel listings from this travel agency search results page ({provider_name}).

For EACH hotel visible, extract:
- hotel_name: the hotel's full name
- stars: number of stars (1-5, 0 if not visible)
- board: meal plan — one of "Todo Incluido", "Desayuno", "Solo Hospedaje", "Media Pension", or "" if unclear
- price_total: total price for the whole stay (number only, no currency)
- price_currency: "MXN" or "USD"
- nights: number of nights if visible (else 0)
- zone: zone/location text if visible (else "")

IMPORTANT:
- Read prices CAREFULLY — distinguish between per-night, per-person, and total
- If you see "Precio total" or "Precio final", use that
- Max {max_results} hotels
- Return ONLY a JSON array, no other text, no markdown fences
- If the page shows no hotels or an error, return []

Example output:
[{{"hotel_name":"Hotel X","stars":5,"board":"Todo Incluido","price_total":48000,"price_currency":"MXN","nights":5,"zone":"Zona Hotelera"}}]"""

    try:
        client = anthropic.Anthropic()
        resp = client.messages.create(
            model="claude-haiku-4-5-20251001",
            max_tokens=2500,
            messages=[{
                "role": "user",
                "content": [
                    {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": img_data}},
                    {"type": "text", "text": prompt},
                ],
            }],
        )
        text = resp.content[0].text.strip()
        # Strip markdown fences if present
        if text.startswith("```"):
            text = text.split("```")[1]
            if text.startswith("json"):
                text = text[4:]
        text = text.strip()
        start = text.index("[")
        end = text.rindex("]") + 1
        hotels = json.loads(text[start:end])
        print(f"[AI Vision] {provider_name}: extracted {len(hotels)} hotels from screenshot", flush=True)
        return hotels[:max_results]
    except Exception as e:
        print(f"[AI Vision] {provider_name} failed: {str(e)[:150]}", flush=True)
        return []


def normalize_vision_results(raw, supplier_name, nights=0, quote_request=None):
    """Convert AI-vision-extracted hotels to the standard provider output schema."""
    tipo = (quote_request or {}).get("tipo", "") if quote_request else ""
    flight_included = "vuelo" in tipo.lower() or "paquete" in tipo.lower()

    normalized = []
    for i, h in enumerate(raw):
        price_total = float(h.get("price_total", 0) or 0)
        n = int(h.get("nights", 0) or nights or 0)
        price_per_night = round(price_total / n, 2) if n > 0 and price_total > 0 else 0
        normalized.append({
            "hotel_name": h.get("hotel_name", ""),
            "supplier": supplier_name,
            "stars": int(h.get("stars", 0) or 0),
            "zone": h.get("zone", ""),
            "board": h.get("board", ""),
            "nights": n,
            "price_per_person": price_total,
            "price_per_night": price_per_night,
            "price_total": price_total,
            "price_currency": h.get("price_currency", "MXN"),
            "badge": "AI-extracted (fallback)",
            "highlights": "",
            "rooms": [],
            "recommended_room": {},
            "flight_details": [],
            "all_flight_options": [],
            "cheapest_combo": {},
            "flight_included": flight_included,
            "option_id": f"{supplier_name.lower()}_ai_{i}",
        })
    return normalized
