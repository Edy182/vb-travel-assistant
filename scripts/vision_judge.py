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

    # Strip optional code fences
    if text.startswith("```"):
        lines = text.split("\n")
        text = "\n".join(lines[1:-1] if lines[-1].startswith("```") else lines[1:])

    try:
        verdict = json.loads(text)
    except json.JSONDecodeError as e:
        return {"error": f"bad JSON from judge: {e}", "raw": text[:1500]}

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
