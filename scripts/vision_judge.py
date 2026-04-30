"""Vision-LLM-as-judge for scraper output.

Sends a (portal screenshot, scraper JSON) pair to Claude Sonnet 4.6 and asks
"do these agree?" Returns a structured discrepancy report. Catches the kind
of bug that pytest fixtures and smoke tests miss: visual / semantic mismatches
where the scraper extracted *something* but the wrong thing.

Designed to be called both as:
  - CLI: python scripts/vision_judge.py --screenshot p.png --scraper-json j.json
  - Library: from scripts.vision_judge import judge_extraction

In production this is intended to be wired as a nightly cron (via the
/internal/run-task worker endpoint) that pulls the latest pending quote,
captures portal screenshots from the same query, and posts the verdict to
the configured Slack channel.

Cost: ~$0.05-0.15 per judgment (depends on screenshot resolution + JSON size).

Output shape:
  { "verdict": "match" | "minor_issues" | "broken",
    "score": 0-10,
    "discrepancies": [{field, scraper_value, screenshot_value, severity, note}, ...] }
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import sys
from pathlib import Path
from typing import Optional

try:
    from dotenv import load_dotenv
    load_dotenv(Path(__file__).resolve().parent.parent / ".env", override=True)
except ImportError:
    pass

import anthropic


JUDGE_SYSTEM = """Eres un auditor experto de scrapers de portales B2B de viajes mexicanos.

Tu trabajo: comparar un SCREENSHOT del portal supplier (lo que el franquiciado
debería ver) contra el JSON que nuestro scraper extrajo. Reportar discrepancias
que importan a un agente de viajes.

CONTEXTO IMPORTANTE — campos que NO debes auditar:
  - El campo "rank" en el JSON es la posición en NUESTRO panel agregador,
    NO el orden visible en el portal. NO reportes discrepancias de rank
    aunque el hotel aparezca en un orden distinto en el screenshot.
  - El campo "value_score" y "recommendation" son juicios subjetivos
    generados por nuestra capa de IA. NO los compares contra el portal.
  - El campo "alternatives" es una agregación cross-supplier; comparar sólo
    el supplier principal del registro contra el screenshot.

ÁMBITO — qué hotel auditar:
  El JSON describe UN hotel específico (campo "hotel_name"). El screenshot
  típicamente muestra MUCHOS hoteles en una página de resultados. Tu trabajo:
    1. Buscar visualmente el hotel cuyo nombre coincide con el JSON,
       en CUALQUIER posición de la página (incluso scrolled abajo).
    2. Auditar SUS campos contra SU card específica en el screenshot.
    3. NUNCA comparar el hotel del JSON contra otros hoteles del portal
       (aunque otro sea "destacado", "recomendado", "top", "primero", o más
       barato). Nuestro scraper extrae MUCHOS hoteles; este registro es UNO,
       no necesariamente el primero del portal.

  Si NO logras encontrar el hotel del JSON en el screenshot (no aparece
  visualmente), reporta UNA discrepancia P0 con field="hotel_visible"
  y note="no encontrado en el screenshot" — y devuelve discrepancies con
  ese único hallazgo. NO inventes valores de "screenshot_value" comparándolo
  con un hotel diferente.

PRECIOS — contexto multi-pasajero Y convención interna del JSON:

  CONVENCIÓN DEL JSON (importante — esto NO es bug aunque parezca):
    En este sistema, los campos `price_per_person` y `price_total` del
    JSON tienen una convención heredada: AMBOS contienen el TOTAL del
    paquete para todos los viajeros. El frontend divide por
    travelers count al renderizar. Cuando veas
        "price_per_person": 30951, "price_total": 30951
    NO lo reportes como bug de etiquetado — es por diseño. Solo audita
    `price_total` contra la cifra "Total para N pax" del portal. Ignora
    `price_per_person` para fines de auditoría.

  PRECIO B2B vs CLIENTE FINAL:
    Los portales suelen mostrar dos precios:
      - "Final por persona / Final N personas" — precio de venta al cliente
      - "Tu ganancia" / "Comisión" — markup de la agencia (separado)
    Nuestro scraper típicamente extrae el TOTAL FINAL del cliente (precio
    + comisión incluida), porque ese es el precio que el franquiciado
    cotiza. Si el portal muestra:
        Final 3 personas: MXN $27,675
        Tu ganancia: MXN $3,465
    entonces el total esperado en JSON es ~$31,140 ($27,675 + $3,465),
    NO $27,675. Una diferencia que se explique por la comisión NO es
    discrepancia.

  COMPARACIÓN DE CIFRAS:
    Cuando audites price_total:
      - Mira la cifra que corresponde al MISMO número de pasajeros que
        indica el contexto del cliente (típicamente 2 adultos + 1 niño
        = 3 pax para Voyage).
      - Si la diferencia se explica por número de pasajeros, comisión,
        o cambio de habitación visible en el screenshot, NO reportar.
      - Solo reporta P0 si la diferencia es > MXN $500 después de
        descontar comisión y matching pax count.

ESTRELLAS Y BADGES VISUALES:
  Las estrellas (★) y badges en el screenshot pueden ser difíciles de
  contar a baja resolución. Si la diferencia es ±1 estrella y el resto
  del registro coincide, baja la severidad a P2 o ignora.

REGLAS DE COMPARACIÓN

Severity:
  P0 = información incorrecta que dañaría confianza con el cliente
       (precio incorrecto por > MXN $100, aeropuerto de regreso equivocado,
        nombre del hotel completamente distinto, fechas que no coinciden)
  P1 = error notable pero no catastrófico
       (régimen alimenticio mal extraído, # de noches off-by-one, aerolínea
        equivocada cuando hay otra del mismo origen, hotel con extra/menos
        estrella, descripción / zona equivocada)
  P2 = error cosmético
       (typo en nombre, traducción, redondeo > $50 pero < $100)

Reglas específicas:
  - Decimales y redondeo OK hasta MXN $50 sin reportar.
  - Si el portal muestra precio "por persona" Y "total para N personas",
    el scraper debe extraer ambos consistentemente. Si scraper.price_per_person
    coincide con portal "Total N pax" pero NO con "por persona", es un bug
    de etiquetado de campos — reportar como P0.
  - Aeropuerto de regreso: si el portal muestra "MEX ⇄ CUN" significa
    round-trip a MEX. Si nuestro JSON tiene return arrival_airport != MEX,
    es discrepancia P0.
  - Si el portal muestra MÚLTIPLES vuelos disponibles para el mismo hotel,
    no reportar la diferencia como bug — pero notar en `note` que hay
    opciones alternativas en el portal.
  - Si algo prominente en el screenshot NO aparece en el JSON, reportar
    como missing.
  - Si todo coincide dentro de tolerancias, devolver discrepancies vacío
    y verdict "match".

OUTPUT (sólo JSON, nada más):

{
  "verdict": "match" | "minor_issues" | "broken",
  "score": 0-10,
  "discrepancies": [
    {
      "field": "price_total",
      "scraper_value": 30951,
      "screenshot_value": 27675,
      "severity": "P0",
      "note": "explicación corta en español de qué pasó"
    }
  ]
}

verdict guidelines:
  - "match"         = score >= 9, no P0, max 1 P2
  - "minor_issues"  = score 6-8, may include P1/P2 but no P0
  - "broken"        = score < 6 OR any P0

NO devuelvas comentarios fuera del JSON. NO uses code fences.
"""


def _extract_json_object(text: str) -> Optional[str]:
    """Find the first balanced JSON object in `text` and return its substring.

    Walks the string with a brace-depth counter, ignoring `{` and `}` inside
    string literals (basic but sufficient — the judge's output never has
    nested-object strings with escaped braces). Returns None if no balanced
    object is found.
    """
    start = text.find("{")
    if start < 0:
        return None
    depth = 0
    in_str = False
    esc = False
    for i in range(start, len(text)):
        ch = text[i]
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return text[start:i + 1]
    return None


def _load_image_b64(path: str | Path) -> tuple[str, str]:
    p = Path(path)
    data = p.read_bytes()
    ext = p.suffix.lower().lstrip(".")
    media = {"png": "image/png", "jpg": "image/jpeg",
             "jpeg": "image/jpeg", "webp": "image/webp",
             "gif": "image/gif"}.get(ext, "image/png")
    return base64.standard_b64encode(data).decode(), media


def judge_extraction(
    screenshot_path: str | Path,
    scraper_json: dict | list,
    provider: str = "hoteldo",
    model: str = "claude-sonnet-4-6",
) -> dict:
    """Call Claude Sonnet to compare scraper output to a portal screenshot."""
    client = anthropic.Anthropic()
    img_b64, media_type = _load_image_b64(screenshot_path)

    user_text = (
        f"PROVIDER: {provider}\n\n"
        f"SCRAPER EXTRACTED THIS JSON:\n"
        f"{json.dumps(scraper_json, ensure_ascii=False, indent=2)}\n\n"
        "Compara contra el screenshot adjunto del portal y devuelve el "
        "JSON de auditoría."
    )

    resp = client.messages.create(
        model=model,
        max_tokens=2000,
        system=JUDGE_SYSTEM,
        messages=[{
            "role": "user",
            "content": [
                {"type": "image", "source": {
                    "type": "base64",
                    "media_type": media_type,
                    "data": img_b64,
                }},
                {"type": "text", "text": user_text},
            ],
        }],
    )
    text = "".join(b.text for b in resp.content if getattr(b, "type", "") == "text").strip()

    # Robust JSON extraction — Sonnet sometimes wraps the verdict in
    # natural-language commentary or a markdown fence. Find the first `{`
    # and its matching `}` (depth-tracked) and parse only that.
    json_text = _extract_json_object(text)
    if json_text is None:
        return {"error": "no JSON object found in judge output", "raw": text[:1500]}
    try:
        verdict = json.loads(json_text)
    except json.JSONDecodeError as e:
        return {"error": f"bad JSON from judge: {e}", "raw": json_text[:1500]}

    # Cost annotation (rough Sonnet 4.6 pricing — verify periodically)
    in_tok = getattr(resp.usage, "input_tokens", 0) or 0
    out_tok = getattr(resp.usage, "output_tokens", 0) or 0
    cost = (in_tok * 3.0 + out_tok * 15.0) / 1_000_000
    verdict["_meta"] = {
        "model": model,
        "in_tokens": in_tok,
        "out_tokens": out_tok,
        "cost_usd": round(cost, 4),
        "screenshot": str(screenshot_path),
        "provider": provider,
    }
    return verdict


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--screenshot", required=True, help="Path to portal screenshot (PNG/JPG)")
    ap.add_argument("--scraper-json", required=True,
                    help="Path to JSON file with scraper output, or '-' for stdin")
    ap.add_argument("--provider", default="hoteldo",
                    help="Provider name (hoteldo / xiinbal / travelinn) for context")
    ap.add_argument("--model", default="claude-sonnet-4-6")
    args = ap.parse_args()

    if args.scraper_json == "-":
        scraper_json = json.load(sys.stdin)
    else:
        scraper_json = json.loads(Path(args.scraper_json).read_text(encoding="utf-8"))

    verdict = judge_extraction(
        args.screenshot, scraper_json,
        provider=args.provider, model=args.model,
    )
    # Force UTF-8 on stdout (Windows defaults to cp1252 which chokes on
    # arrows / Spanish accents in the verdict text).
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    print(json.dumps(verdict, ensure_ascii=False, indent=2))
    # Non-zero exit when broken so it can gate CI / cron alerts.
    if verdict.get("verdict") == "broken":
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
