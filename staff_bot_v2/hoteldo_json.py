# -*- coding: utf-8 -*-
"""HotelDO's results as its OWN service gives them (explored live from the worker on 2026-11-04, read-only; Edgar's Cancún package search).

The results page asks `/s-accommodations/api/accommodations/trip/<id>` (JSON): `availability` (the hotels of the page), `paging` (`page`, `limit`, `total`) and, for each hotel, `prices`, `agency` (the agency's own earnings) and the portal's own notice of the
charges the hotel makes on arrival. Three things the extension's read of the page's cards did not give, found that day:
  1. `paging` said `{"page": 1, "limit": 21, "total": 31}`: the page shows the 21 CHEAPEST of 31 hotels and the extension read those 21; the 10 dearest never reached the bot (and they are the ones that usually leave the most commission).
  2. `agency.commission` is the commission of the whole trip («Tu ganancia», 3,371 for 3 people in the first hotel, 11 % less the portal's administrative costs: `revenue_info` says so); the card's read gave 0 for every package hotel, so «La que más te deja» never chose HotelDO.
  3. 20 of 21 hotels carry «Cargos adicionales»: what the hotel charges on check-in (1,156 MXN in the first hotels: 427 eco-environmental fee + 729 service fee), the classic surprise at the client's price.
Declared, not measured: for the hotels the extension did not read, the meal plan is «Todo incluido» only when the search asked for all-inclusive (the page's own call carries `meal_plans`, so the list is that plan by construction), otherwise empty; the free cancellation is the tag
`flexible_cancellation_policy`, seen in the first hotel's tags but whose meaning was not checked on a hotel without it. Pure functions: no browser, no network. `portal_runner.Runner` does the fetching."""
from __future__ import annotations

import html
import re
import unicodedata
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

ACCOMMODATIONS = "/s-accommodations/api/accommodations/trip/"
MAX_PAGES = 5   # 5 pages of the page's own limit (21): more than the 31 of the search seen, and a bound against a loop


def money(value) -> float | None:
    """«3,371» or 3371 as 3371.0; None for anything else."""
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    found = re.fullmatch(r"\s*\$?\s*([\d,]+(?:\.\d+)?)\s*", str(value or ""))
    return float(found.group(1).replace(",", "")) if found else None


def clean_name(name) -> str:
    """The hotel's name without HTML entities: the page gives «The Royal Sands Resort &amp; Spa» and WhatsApp would show it as it is."""
    return html.unescape(str(name or "")).strip()


def key(name) -> str:
    plain = unicodedata.normalize("NFKD", clean_name(name).lower()).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]", "", plain.replace("&", "y"))[:60]


def page_url(url: str, number: int) -> str:
    """The same call with another `page` (the query keeps its repeated parameters: `from` appears twice)."""
    parts = urlsplit(url)
    query = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if k != "page"] + [("page", str(number))]
    return urlunsplit(parts._replace(query=urlencode(query)))


def pages_missing(data: dict) -> list[int]:
    """The page numbers still to ask for so that every hotel of `paging.total` is in: `[2, 3]`..., empty when the page already has them all or `paging` is not what it was."""
    paging = data.get("paging") if isinstance(data, dict) else None
    if not isinstance(paging, dict) or not all(isinstance(paging.get(k), int) and paging[k] > 0 for k in ("page", "limit", "total")):
        return []
    last = -(-paging["total"] // paging["limit"])
    return list(range(paging["page"] + 1, min(last, MAX_PAGES) + 1))


def commission_total(item: dict) -> float:
    """The agency's earnings of the whole stay for this hotel (`agency.commission`), 0 when it is not there."""
    value = money((item.get("agency") or {}).get("commission")) if isinstance(item.get("agency"), dict) else None
    return value if value and value > 0 else 0.0


def per_person(item: dict) -> bool:
    """The portal itself says the price of the card is per person (`prices.main_text`: «Precio final por persona»). Read live on 2026-11-05 on Edgar's Acapulco search: the card's `.first-message`, where the extension looks for those words, came up EMPTY (nights 0,
    people 0), every hotel was read as «stay_total», and `portal_packages.curate` left the whole platform out because it only ranks per-person prices (HotelDO's cheaper Ritz, 11,107 per person, never reached the person). The JSON carries the label in its own field."""
    prices = item.get("prices") if isinstance(item.get("prices"), dict) else {}
    return "por persona" in str(prices.get("main_text") or "").lower()


def notice_text(item: dict) -> str:
    """The charges the hotel makes on arrival, in the portal's own words: its first sentence and its list («Al hacer el check-in, el hospedaje te cobrará 1,156 MXN adicionales por la estadía (427 MXN Tasa eco-ambiental, 729 MXN Tasa de
    servicio).»); empty when the hotel has none. The portal's closing remark («puede variar...») stays out: the amount is the portal's, and saying it is approximate is the footer's job."""
    block = (item.get("prices") or {}).get("charges_at_destination_categorized_notice") if isinstance(item.get("prices"), dict) else None
    notices = block.get("notices") if isinstance(block, dict) else None
    if not isinstance(notices, list):
        return ""
    for notice in notices:
        messages = [m for m in (notice.get("messages") if isinstance(notice, dict) else None) or [] if isinstance(m, dict) and isinstance(m.get("text"), str)]
        lead = next((m["text"] for m in messages if not m.get("is_list_item")), "")
        items = [m["text"] for m in messages if m.get("is_list_item")]
        if "check-in" in lead.lower() or items:
            sentence = lead.split(". ")[0].strip().rstrip(".")
            return (sentence + (f" ({', '.join(items)})" if items else "") + ".") if sentence else ""
    return ""


def enrich(hotels: list[dict], availability: list[dict], *, party: int, package: bool) -> int:
    """Puts, in the hotels the extension read, what the service says of the same hotel: the commission when the card gave none (per person in a package, the whole stay in a hotel search: the unit `portal_quotes` reads) and the notice of charges
    on arrival. The name is cleaned of HTML entities. Returns how many got a commission."""
    by_key = {key((a.get("accommodation") or {}).get("name")): a for a in availability if isinstance(a, dict)}
    filled = 0
    for hotel in hotels:
        hotel["hotel_name"] = clean_name(hotel.get("hotel_name"))
        item = by_key.get(key(hotel["hotel_name"]))
        if item is None:
            continue
        total = commission_total(item)
        if total and not hotel.get("commission_amount"):
            hotel["commission_amount"] = round(total / max(1, party), 2) if package else round(total, 2)
            filled += 1
        notice = notice_text(item)
        if notice:
            hotel["notice"] = notice
        if package and per_person(item) and money((item.get("prices") or {}).get("main")) == money(hotel.get("price_client")):   # only when the figure is the very one the card gave: the label is about that price
            hotel["price_basis"] = "per_person"
    return filled


def extra_rows(hotels: list[dict], availability: list[dict], *, party: int, all_inclusive: bool) -> list[dict]:
    """The hotels of the service the extension did not read (a package search: `price_client` is the portal's «Precio final por persona»), shaped like the extension's own rows. They copy the first row's fixed fields (`nights`, `people`, `product`...)."""
    if not hotels:
        return []
    known = {key(h.get("hotel_name")) for h in hotels}
    template = hotels[0]
    rows = []
    for item in availability:
        accommodation = item.get("accommodation") if isinstance(item, dict) else None
        if not isinstance(accommodation, dict) or key(accommodation.get("name")) in known:
            continue
        prices = item.get("prices") if isinstance(item.get("prices"), dict) else {}
        price = money(prices.get("main"))
        stars = accommodation.get("stars")
        if not price or price <= 0 or not isinstance(stars, (int, float)):
            continue
        reviews = accommodation.get("reviews") if isinstance(accommodation.get("reviews"), dict) else {}
        pictures = [p for p in accommodation.get("pictures") or [] if isinstance(p, str)][:5]
        rows.append({**template, "hotel_name": clean_name(accommodation.get("name")), "photos": pictures, "stars": int(stars), "rating": str(reviews["rating"]) if isinstance(reviews.get("rating"), (int, float)) else None,
                     "board": "Todo Incluido" if all_inclusive else "", "price_client": price, "price_base": 0, "commission_amount": round(commission_total(item) / max(1, party), 2),
                     "free_cancellation": "flexible_cancellation_policy" in (item.get("accommodation_tags") or []), "notice": notice_text(item), "price_basis": "per_person" if per_person(item) else template.get("price_basis")})
        known.add(key(accommodation.get("name")))
    return rows
