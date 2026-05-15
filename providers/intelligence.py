"""
AI intelligence layer for multi-provider search results.

Takes raw results from the orchestrator and produces:
1. Cross-provider deduplication (same hotel → cheapest wins, alternatives noted)
2. AI-powered ranking matched to customer preferences
3. Structured output for agent portal + WhatsApp bot

Zero-LLM path for dedup/grouping, Claude API only for final ranking.
"""

import json
import os
import re
import unicodedata
from datetime import datetime
from pathlib import Path

# Load .env for API key when running standalone
try:
    from dotenv import load_dotenv
    load_dotenv(Path(__file__).resolve().parent.parent / ".env", override=True)
except ImportError:
    pass

import anthropic


def _normalize_hotel_name(name):
    """Normalize hotel name for fuzzy dedup matching."""
    s = name.strip()
    s = unicodedata.normalize("NFD", s)
    s = "".join(c for c in s if unicodedata.category(c) != "Mn")
    s = s.upper()
    s = re.sub(r"[^A-Z0-9 ]", "", s)
    s = re.sub(r"\s+", " ", s).strip()
    # Strip common prefixes/suffixes
    for prefix in ("HOTEL ", "HOTELES ", "THE "):
        if s.startswith(prefix):
            s = s[len(prefix):]
    for suffix in (" HOTEL", " ALL INCLUSIVE", " RESORT", " SPA", " CANCUN", " RESORT & SPA"):
        if s.endswith(suffix):
            s = s[: -len(suffix)]
    return s.strip()


def _hhmm_to_minutes(value):
    """Parse 'HH:MM' to minutes since midnight. None on failure."""
    if not value:
        return None
    try:
        parts = str(value).split(":")
        return int(parts[0]) * 60 + int(parts[1])
    except Exception:
        return None


def _flight_time_match(flight_details):
    """Gisela's preference: IDA arrival ≤14:00 AND VUELTA departure 13:00-16:00.

    False on missing or malformed times — never crash the rank.
    """
    if not flight_details:
        return False

    ida_arrival = None
    vuelta_departure = None
    for leg in flight_details:
        direction = (leg.get("direction") or "").lower()
        if "ida" in direction and ida_arrival is None:
            ida_arrival = _hhmm_to_minutes(leg.get("arrival_time"))
        elif ("vuelta" in direction or "regreso" in direction) and vuelta_departure is None:
            vuelta_departure = _hhmm_to_minutes(leg.get("departure_time"))

    if ida_arrival is None or vuelta_departure is None:
        return False

    return ida_arrival <= 14 * 60 and 13 * 60 <= vuelta_departure <= 16 * 60


def _similarity(a, b):
    """Simple word-overlap similarity between two normalized names."""
    wa = set(a.split())
    wb = set(b.split())
    if not wa or not wb:
        return 0.0
    overlap = len(wa & wb)
    return overlap / max(len(wa), len(wb))


def deduplicate_results(results):
    """Group results by hotel, keeping cheapest per hotel with alternatives.

    Returns list of dicts, each with:
      - All fields from the cheapest result
      - "alternatives": list of {supplier, price_total, price_currency}
      - "provider_count": how many providers have this hotel
    """
    groups = {}
    for r in results:
        name = r.get("hotel_name", "")
        if not name:
            # Flight-only results don't have hotel names — pass through
            key = r.get("option_id", id(r))
            groups[key] = {"results": [r], "key": key}
            continue

        norm = _normalize_hotel_name(name)
        if not norm:
            continue

        # Try to match with existing groups. Threshold 0.75 — empirically
        # tuned so true cross-supplier matches of the same hotel (Riu
        # Palace Costa Mujeres on HotelDO vs TravelInn, ≥0.9 typically)
        # still collapse, but distinct properties in the same chain
        # don't: "Grand Oasis Palm" vs "The Grand Oasis Cancún" share
        # the {GRAND, OASIS} tokens and used to dedup at the old 0.60
        # threshold (similarity 0.67), silently dropping a real hotel
        # from the agent's options.
        matched = False
        for key, group in groups.items():
            if isinstance(key, str) and _similarity(norm, key) >= 0.75:
                group["results"].append(r)
                matched = True
                break

        if not matched:
            groups[norm] = {"results": [r], "key": norm}

    # For each group, pick cheapest and note alternatives
    deduped = []
    for group in groups.values():
        sorted_results = sorted(
            group["results"],
            key=lambda x: x.get("price_total") or x.get("price_per_person") or 999999,
        )
        best = sorted_results[0].copy()

        alternatives = []
        seen_suppliers = {best.get("supplier", "")}
        for alt in sorted_results[1:]:
            sup = alt.get("supplier", "")
            if sup and sup not in seen_suppliers:
                alternatives.append({
                    "supplier": sup,
                    "price_total": alt.get("price_total", 0),
                    "price_currency": alt.get("price_currency", "MXN"),
                    "board": alt.get("board", ""),
                })
                seen_suppliers.add(sup)

        best["alternatives"] = alternatives
        best["provider_count"] = len(seen_suppliers)
        deduped.append(best)

    deduped.sort(key=lambda x: x.get("price_total") or x.get("price_per_person") or 999999)
    return deduped


def rank_results(results, quote_request, max_results=10):
    """Use Claude to rank and annotate results for the customer.

    Returns the results list reordered by relevance with added fields:
      - "rank": 1-based position
      - "recommendation": short note explaining why this option is good
      - "value_score": 1-5 rating of value-for-money
    """
    if not results:
        return []

    # Stamp Gisela's flight-time preference on each result so it survives
    # to the UI and feeds the re-sort below.
    for r in results:
        r["flight_time_match"] = _flight_time_match(r.get("flight_details"))

    destino = quote_request.get("destino", "")
    tipo = quote_request.get("tipo", "")
    adultos = quote_request.get("adultos", 2)
    ninos = quote_request.get("ninos", 0)
    categoria = quote_request.get("categoria_hotel", "")
    preferencias = quote_request.get("preferencias", "")
    ciudad_salida = quote_request.get("ciudad_salida", "")
    budget = quote_request.get("presupuesto", "")

    # Build a compact summary of results for the prompt
    options_text = []
    for i, r in enumerate(results[:30]):
        parts = [f"#{i+1}"]
        if r.get("hotel_name"):
            parts.append(r["hotel_name"])
        parts.append(f"{r.get('stars', 0)}*")
        if r.get("board"):
            parts.append(r["board"])
        parts.append(f"${r.get('price_total', 0):,.0f} {r.get('price_currency', 'MXN')}")
        parts.append(f"via {r.get('supplier', '?')}")
        if r.get("nights"):
            parts.append(f"{r['nights']}n")
        if r.get("alternatives"):
            alt_text = ", ".join(
                f"{a['supplier']} ${a['price_total']:,.0f}"
                for a in r["alternatives"]
            )
            parts.append(f"[also: {alt_text}]")
        if r.get("flight_only"):
            airline = ""
            if r.get("flight_details"):
                airline = r["flight_details"][0].get("airline", "")
            parts = [f"#{i+1}", f"FLIGHT: {airline}", f"${r.get('price_total', 0):,.0f}"]
            if r.get("badge"):
                parts.append(f"baggage: {r['badge']}")
        if r.get("origin_mismatch") or r.get("return_mismatch"):
            parts.append("⚠️ regresa a aeropuerto distinto")
        if r.get("flight_time_match"):
            parts.append("🕐 horario cómodo")
        options_text.append(" | ".join(parts))

    options_block = "\n".join(options_text)

    customer_context = f"Destino: {destino}"
    if tipo:
        customer_context += f", Tipo: {tipo}"
    if categoria:
        customer_context += f", Categoría: {categoria}"
    if preferencias:
        customer_context += f", Preferencias: {preferencias}"
    if budget:
        customer_context += f", Presupuesto: {budget}"
    if ciudad_salida:
        customer_context += f", Salida: {ciudad_salida}"
    customer_context += f", {adultos} adultos"
    if ninos:
        customer_context += f", {ninos} niños"

    # When there are at most as many options as we can show, the model's
    # job is to ORDER + ANNOTATE — not to filter. If we let it filter
    # here it sometimes drops valid options as "redundant" (e.g. a
    # mid-priced Riu when a cheaper and a pricier Riu are both present),
    # which hides real inventory from the agent. The recovery in the
    # post-loop catches dropped entries but assigns them value_score=0
    # and demotes them to the bottom tier — keeping the model honest by
    # asking it to score everything when it has the headroom.
    if len(results) <= max_results:
        first_instruction = (
            f"- Ordena las {len(results)} opciones de mejor a peor para el cliente. "
            f"NO descartes ninguna — devuelve EXACTAMENTE {len(results)} elementos en el JSON. "
            f"Considera: relación calidad-precio, que coincida con lo que pide el cliente "
            f"(estrellas, régimen alimenticio, presupuesto), y variedad."
        )
    else:
        first_instruction = (
            f"- Selecciona las {max_results} mejores opciones considerando: relación calidad-precio, "
            f"que coincida con lo que pide el cliente (estrellas, régimen alimenticio, presupuesto), "
            f"y variedad (no todo lo más barato ni todo lo más caro)."
        )

    prompt = f"""Eres un experto agente de viajes. Analiza estas opciones de hotel/vuelo para el cliente.

CLIENTE: {customer_context}

OPCIONES DISPONIBLES:
{options_block}

INSTRUCCIONES:
{first_instruction}
- Si hay opciones del mismo hotel en múltiples proveedores, destaca cuál es más barato.
- Para cada opción seleccionada incluye una nota breve (1 línea) explicando por qué la recomiendas.
- Asigna un puntaje de valor 1-5 (5=excelente relación calidad-precio).
- IMPORTANTE: Las opciones marcadas con "⚠️ regresa a aeropuerto distinto" NO regresan al aeropuerto de salida del cliente. Deben quedar SIEMPRE al final del ranking, por debajo de todas las opciones sin esa marca, sin importar el precio.
- PREFERENCIA: Las opciones marcadas con "🕐 horario cómodo" tienen vuelo de ida que llega antes de las 14:00 y vuelo de regreso que sale entre 13:00 y 16:00 — son las preferidas para familias. Sin ser regla absoluta, súbelas si el precio y calidad son similares.

Responde SOLO con un JSON array. Cada elemento:
{{"index": <número original #N>, "value_score": <1-5>, "recommendation": "<nota breve en español>"}}

Ejemplo: [{{"index": 3, "value_score": 5, "recommendation": "Mejor precio para 5 estrellas todo incluido, confirmado por 2 proveedores"}}]"""

    try:
        client = anthropic.Anthropic()
        resp = client.messages.create(
            model="claude-haiku-4-5-20251001",
            max_tokens=1500,
            messages=[{"role": "user", "content": prompt}],
        )
        text = resp.content[0].text.strip()
        start = text.index("[")
        end = text.rindex("]") + 1
        rankings = json.loads(text[start:end])

        # Apply rankings to results
        ranked = []
        ranked_idx = set()
        for rank_pos, entry in enumerate(rankings[:max_results], 1):
            idx = entry.get("index", 1) - 1
            if 0 <= idx < len(results) and idx not in ranked_idx:
                r = results[idx].copy()
                r["rank"] = rank_pos
                r["value_score"] = entry.get("value_score", 3)
                r["recommendation"] = entry.get("recommendation", "")
                ranked.append(r)
                ranked_idx.add(idx)

        # Recover any option Haiku silently dropped. The prompt says
        # "selecciona las N mejores", which lets the model emit fewer
        # entries than the input when it considers some redundant
        # (e.g., it dropped Riu Ventura in a Cancún search because
        # Dunamar + Palace already covered "Riu options"). We never
        # want to lose a hotel that survived dedup; tack the missing
        # ones onto the end at value_score=0 so the agent can still
        # see and price them. The final ranked.sort() below keeps
        # mismatches at the bottom and flight-time-match in the
        # middle, so recovered entries still land in the right tier.
        if len(ranked) < min(len(results), max_results):
            for i, r in enumerate(results):
                if i in ranked_idx:
                    continue
                extra = r.copy()
                extra["rank"] = len(ranked) + 1
                extra["value_score"] = 0
                extra["recommendation"] = ""
                ranked.append(extra)
                ranked_idx.add(i)
                if len(ranked) >= max_results:
                    break
            print(
                f"[Intelligence] Recovered {len(ranked_idx) - len(rankings[:max_results])} "
                f"option(s) Haiku skipped (ranked={len(ranked)}, input={len(results)})",
                flush=True,
            )

        # Stable re-sort. Tiers:
        #   1. origin_mismatch OR return_mismatch → bottom (hard rule).
        #   2. NOT flight_time_match → middle (Gisela's preference, soft).
        #   3. everything else → top, in Haiku's order.
        # Within each tier the relative order from Haiku is preserved.
        ranked.sort(key=lambda x: (
            1 if (x.get("origin_mismatch") or x.get("return_mismatch")) else 0,
            0 if x.get("flight_time_match") else 1,
        ))
        for i, r in enumerate(ranked, 1):
            r["rank"] = i

        print(f"[Intelligence] AI ranked {len(ranked)} options", flush=True)
        return ranked

    except Exception as e:
        print(f"[Intelligence] AI ranking failed: {e} — returning price-sorted", flush=True)
        for i, r in enumerate(results[:max_results], 1):
            r["rank"] = i
            r["value_score"] = 0
            r["recommendation"] = ""
        return results[:max_results]


def format_for_whatsapp(ranked_results, quote_request):
    """Format top results as a WhatsApp-friendly message."""
    destino = quote_request.get("destino", "")
    fecha_ida = quote_request.get("fecha_ida", "")
    fecha_vuelta = quote_request.get("fecha_vuelta", "")
    adultos = quote_request.get("adultos", 2)
    ninos = quote_request.get("ninos", 0)

    lines = [f"*Opciones para {destino}* ({fecha_ida} al {fecha_vuelta}, {adultos} adultos{f', {ninos} niños' if ninos else ''}):\n"]

    for r in ranked_results[:5]:
        stars = "⭐" * r.get("stars", 0) if r.get("stars") else ""
        name = r.get("hotel_name", "Vuelo")
        price = r.get("price_total", 0)
        currency = r.get("price_currency", "MXN")
        board = r.get("board", "")
        supplier = r.get("supplier", "")
        rec = r.get("recommendation", "")
        value = "💎" * min(r.get("value_score", 0), 5)
        nights = r.get("nights", 0)

        line = f"*{r.get('rank', '')}. {name}* {stars}\n"
        if board:
            line += f"   {board}"
        if nights:
            line += f" · {nights} noches"
        line += f"\n   *${price:,.0f} {currency}*"
        if supplier:
            line += f" (vía {supplier})"
        if r.get("alternatives"):
            alt = r["alternatives"][0]
            line += f"\n   También en {alt['supplier']}: ${alt['price_total']:,.0f}"
        if rec:
            line += f"\n   _{rec}_ {value}"
        lines.append(line)

    lines.append("\n¿Te interesa alguna opción? Puedo darte más detalles o buscar algo diferente.")
    return "\n\n".join(lines)


def process_results(raw_results, quote_request, max_results=10):
    """Full pipeline: dedup → rank → format.

    Args:
        raw_results: dict from multi_provider_search (has "results" key)
        quote_request: the customer's search parameters
        max_results: how many final options to return

    Returns:
        {
            "ranked": [...],           # AI-ranked, deduplicated results
            "whatsapp_message": "...",  # Formatted for WhatsApp
            "stats": {...},            # Search metadata
        }
    """
    results_list = raw_results.get("results", [])
    providers = raw_results.get("providers_searched", [])
    search_time = raw_results.get("search_time_seconds", 0)
    errors = raw_results.get("errors", [])

    print(f"[Intelligence] Processing {len(results_list)} results from {len(providers)} providers", flush=True)

    # Step 1: Dedup
    deduped = deduplicate_results(results_list)
    print(f"[Intelligence] After dedup: {len(deduped)} unique options (from {len(results_list)} raw)", flush=True)

    # Step 2: AI Rank
    ranked = rank_results(deduped, quote_request, max_results=max_results)

    # Step 3: Format
    whatsapp_msg = format_for_whatsapp(ranked, quote_request)

    # Annotate each raw result with WHY it was discarded (if it was).
    # Lets the UI's debug panel show "descartado — duplicado de Xiinbal
    # $28,011" instead of just a generic "descartado" label, so the
    # agent can trust the ranker's decisions.
    def _row_key(r):
        return (
            (r.get("supplier") or "").lower(),
            (r.get("hotel_name") or "").strip().lower(),
            r.get("price_total") or 0,
        )
    dedup_keys = {_row_key(r) for r in deduped}
    ranked_keys = {_row_key(r) for r in ranked}
    # For rows dropped by dedup, find the winner in their group so we
    # can show the agent what beat them.
    dedup_winner_for = {}
    for winner in deduped:
        wname = (winner.get("hotel_name") or "").strip().lower()
        wsup = (winner.get("supplier") or "")
        wprice = winner.get("price_total") or 0
        for r in results_list:
            if (r.get("hotel_name") or "").strip().lower() != wname:
                continue
            if _row_key(r) == _row_key(winner):
                continue
            # Use name-based matching instead of exact similarity check
            # so duplicates from the deduplicate_results() similarity
            # pass also get labeled.
            dedup_winner_for[_row_key(r)] = (wsup, wprice)
    for r in results_list:
        k = _row_key(r)
        if k in ranked_keys:
            continue  # Made it into the final ranking
        if k in dedup_keys:
            r["discarded_reason"] = f"Fuera del top {max_results} (ranking IA)"
        elif k in dedup_winner_for:
            w_sup, w_price = dedup_winner_for[k]
            r["discarded_reason"] = (
                f"Duplicado — ganó {w_sup} a ${int(w_price):,}"
                if w_price else f"Duplicado — ganó {w_sup}"
            )
        else:
            r["discarded_reason"] = "Descartado por el pipeline"

    # Record prices for future "desde" estimates
    try:
        from db import record_prices
        record_prices(
            quote_request.get("destino", ""),
            results_list,
            quote_request,
        )
        print(f"[Intelligence] Recorded prices for '{quote_request.get('destino', '')}'", flush=True)
    except Exception as e:
        print(f"[Intelligence] Price recording failed: {e}", flush=True)

    return {
        "ranked": ranked,
        "whatsapp_message": whatsapp_msg,
        "stats": {
            "providers_searched": providers,
            "total_raw": len(results_list),
            "total_deduped": len(deduped),
            "total_ranked": len(ranked),
            "search_time_seconds": search_time,
            "errors": errors,
            # Per-provider raw card count from the DOM BEFORE each
            # scraper's own star/meal filter trimmed things down.
            # Lets the UI tell apart "HotelDO only has 4 hotels" from
            # "HotelDO had 40 but 36 got filtered to non-5★ / non-AI".
            "provider_raw_counts": raw_results.get("provider_raw_counts") or {},
        },
    }


def get_instant_estimate(destination, quote_request):
    """Get a quick price estimate from historical data (no scraping).

    Returns a string like "desde $16,000 hasta $35,000 MXN" or None.
    Used by the bot to give an instant ballpark before the real search completes.
    """
    try:
        from db import get_price_range

        categoria = (quote_request.get("categoria_hotel") or "").lower()
        stars = 0
        if "5" in categoria or "lujo" in categoria:
            stars = 5
        elif "4" in categoria:
            stars = 4
        elif "3" in categoria:
            stars = 3

        tipo = (quote_request.get("tipo") or "").lower()
        board = ""
        if "todo incluido" in tipo:
            board = "Todo Incluido"
        elif "desayuno" in tipo:
            board = "Desayuno"

        travel_month = 0
        try:
            from datetime import datetime as dt
            d1 = dt.strptime(quote_request.get("fecha_ida", ""), "%Y-%m-%d")
            d2 = dt.strptime(quote_request.get("fecha_vuelta", ""), "%Y-%m-%d")
            nights = max((d2 - d1).days, 1)
            travel_month = d1.month
        except Exception:
            nights = 5

        adults = quote_request.get("adultos", 2)
        children = quote_request.get("ninos", 0)

        result = get_price_range(destination, stars=stars, board=board,
                                 nights=nights, adults=adults, children=children,
                                 travel_month=travel_month)
        if not result:
            return None

        mn = result["min"]
        mx = result["max"]
        cur = result["currency"]
        samples = result["samples"]
        seasonal = result.get("seasonal", False)

        # Require minimum sample count — don't quote estimates based on 1-2 searches.
        # Prices vary wildly; we need enough data to be reliable.
        MIN_SAMPLES = 10
        if samples < MIN_SAMPLES:
            print(f"[Intelligence] Only {samples} samples for '{destination}' — skipping estimate (need {MIN_SAMPLES})", flush=True)
            return None

        month_names = {
            1: "enero", 2: "febrero", 3: "marzo", 4: "abril",
            5: "mayo", 6: "junio", 7: "julio", 8: "agosto",
            9: "septiembre", 10: "octubre", 11: "noviembre", 12: "diciembre",
        }
        season_note = f" para {month_names.get(travel_month, '')}" if seasonal and travel_month else ""

        if mn == mx or mx - mn < mn * 0.1:
            return f"desde ${mn:,.0f} {cur}{season_note}"
        return f"desde ${mn:,.0f} hasta ${mx:,.0f} {cur}{season_note}"
    except Exception as e:
        print(f"[Intelligence] Estimate failed: {e}", flush=True)
        return None
