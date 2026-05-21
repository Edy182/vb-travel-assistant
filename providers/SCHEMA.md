# Voyage provider output schema

Single source of truth for what every scraper in `providers/` must emit.
Adding a new provider? Conform to this shape, do not invent extra
top-level fields. Provider-specific quirks belong in `_source` markers
or behind flags, not in the headline schema.

The frontend (`frontend/src/components/quote-card.tsx`) reads this
shape and renders the agent card. Anything not in the schema is
either ignored or treated as a quirk for debugging.

## Per-result shape

A search returns a list of these objects, one per hotel option:

```json
{
  "supplier": "HotelDO|TravelInn|Xiinbal|...",
  "hotel_name": "All Ritmo Cancún Resort & Waterpark",
  "stars": 4,
  "zone": "Cancún",
  "rating": "8.4 Muy bueno",
  "board": "Todo Incluido",
  "refundable": true,
  "nights": 7,

  "price_total": 25717.0,
  "price_per_person": 25717.0,
  "price_currency": "MXN",

  "recommended_room": {
    "room_type": "Standard Ocean View",
    "board": "Todo Incluido",
    "price_total": 25717.0,
    "cancellation": "Cancelable hasta 7 días antes"
  },
  "rooms": [
    {"room_type": "Standard", "board": "Todo Incluido",
     "price_total": 25717.0, "cancellation": ""}
  ],

  "flight_details": [
    {"direction": "ida", "airline": "Aeromexico",
     "departure_airport": "MEX", "arrival_airport": "CUN",
     "departure_time": "10:50", "arrival_time": "14:30",
     "stops": 0, "package_price": 12858.0, "selected": true},
    {"direction": "vuelta", "airline": "Aeromexico",
     "departure_airport": "CUN", "arrival_airport": "MEX",
     "departure_time": "08:09", "arrival_time": "09:35",
     "stops": 0, "package_price": 12858.0, "selected": true}
  ],
  "all_flight_options": [
    {"direction": "ida|vuelta|regreso",
     "airline": "...", "departure_airport": "...",
     "arrival_airport": "...",
     "departure_time": "HH:MM", "arrival_time": "HH:MM",
     "stops": 0, "package_price": 12858.0,
     "selected": false,
     "cluster_idx": 3, "cluster_price_delta": -500}
  ],
  "cheapest_combo": {
    "price_per_person": 12858, "airline": "Aeromexico",
    "room_type": "Standard", "meal_plan": "Todo Incluido",
    "ida_text": "MEX - CUN Sin escalas 10:50 - 14:30",
    "vuelta_text": "CUN - MEX Sin escalas 08:09 - 09:35"
  },

  "origin_mismatch": false,
  "return_mismatch": false,
  "price_approximate": false,
  "no_package_available": false,
  "flight_only": false,

  "option_id": "ti_all_ritmo_cancun",
  "hotel_code": "TI_ALLRITM",
  "travelinn_url": "https://...",
  "supplier_url": "https://..."
}
```

## Field rules

- **`price_per_person`** is misleadingly named — by historical
  convention (TravelInn-driven) it carries the PARTY PACKAGE TOTAL.
  The frontend divides by `totalTravelers` itself. Always pass the
  total here; never pre-divide.
- **`flight_details`** is the headline ida/vuelta pair the dashboard
  renders. Aim for exactly two legs, ida then vuelta. One leg is
  acceptable (one-way / single-leg portal) and the frontend will
  render "by confirmar" for the missing direction.
- **`all_flight_options`** is the full alternative pool. Each leg
  carries `direction` (ida/vuelta), a `selected` boolean to indicate
  which one was chosen, and a `package_price` (absolute) — or
  `cluster_price_delta` (HotelDO cluster pricing only).
- **`recommended_room`** is the room the agent should default to
  quoting. Empty `{}` is allowed but the frontend will fall back to
  `board` from root.
- **`rooms`** is the alternatives the agent can swap to. Cap at 3-5
  most-relevant per hotel; the frontend offers a "ver más" expansion
  if needed. Don't ship 30 rooms — the agent won't read them.
- **`origin_mismatch` / `return_mismatch`** are critical UX flags
  set when the client explicitly asked for AICM/CDMX but the portal
  defaulted to a different airport (AIFA/Toluca/etc.). The frontend
  renders an amber warning pill.

## Per-direction recommendations (counts)

- **Idas alt**: 3 (civilized hours, sorted by price proximity to
  selected ida).
- **Vueltas alt**: 3 (same).
- **Rooms alt**: up to 3 plus the recommended one.

These limits are deliberate. More alternatives = more cognitive load
on the agent, lower throughput. The portal URL on each result lets
the agent drill into the full catalog if a customer asks for an
edge case.

## Provider-specific notes

These are quirks each scraper handles internally. They MUST be
projected onto the schema above before the result leaves the
scraper.

- **HotelDO**: cluster-priced. Use `cluster_idx` and
  `cluster_price_delta` on legs so the banner can compute exact
  swap deltas. `recommended_room` comes from the cluster card's
  inline room marker (PR #76).
- **TravelInn**: combo-priced. Each flight card on
  `/paquetes/vuelos` is a full ida+vuelta combo. Vueltas come from
  iterating combos and reading `cheapest_combo.vuelta_text` (PR #72/#75).
  `package_price` on each leg = the combo's per-person total.
- **Xiinbal**: package-priced. One flight pair binds N hotels;
  per-hotel price = base + delta. Currency MUST be MXN — the
  scraper forces it via `window.changeCurrency('MXN')` at login (PR
  #75). The accommodation page uses `data-hotel-totalprice` as the
  delta source (PR #73).

## What to drop, not add

When adding a new provider, resist the urge to expose its native
data model. The agent doesn't care about `cluster_idx` semantics or
combo IDs — they want price, room, ida, vuelta, and a URL to verify.
Project onto the schema. Quirks go in `_source` markers used only
for diagnostics or in flags consumed by the frontend's existing
warning UI.
