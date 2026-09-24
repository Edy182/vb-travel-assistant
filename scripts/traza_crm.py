# -*- coding: utf-8 -*-
"""Qué hizo el bot con un mensaje, paso por paso.

Antes de esto, diagnosticar un fallo era abrir el historial de Twilio, buscar
la hora, cruzarla con filas de varias tablas y adivinar qué rama del código
se había tomado. Media hora por bug, y adivinando — así se diagnosticó mal
dos veces en una noche.

    railway ssh python scripts/traza_crm.py --ultima
    railway ssh python scripts/traza_crm.py --tenant 1
    railway ssh python scripts/traza_crm.py a1b2c3d4e5f6
"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from dotenv import load_dotenv

load_dotenv()

import db  # noqa: E402

# Cómo se ve cada tipo de paso. El mensaje y la respuesta son las dos puntas
# del turno; lo de en medio es el trabajo.
ICONO = {
    "mensaje": "→", "respuesta": "←", "enrutador": "·",
    "turno": "·", "herramienta": "⚙", "adjuntos": "📎",
}


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("traza_id", nargs="?", help="el id; sin esto, el último turno")
    ap.add_argument("--ultima", action="store_true", help="el último turno")
    ap.add_argument("--tenant", type=int, help="el último de esa franquicia")
    args = ap.parse_args()

    db.init_db()
    datos = db.leer_traza(args.traza_id, tenant_id=args.tenant)
    if not datos or not datos.get("pasos"):
        print("No hay trazas registradas todavía.")
        return

    print("=" * 74)
    print(f"Turno {datos['traza_id']}")
    print("=" * 74)

    for p in datos["pasos"]:
        det = p["detalle"] or {}
        hora = str(p["created_at"])[11:19]
        icono = ICONO.get(p["tipo"], "·")
        quien = p.get("nombre") or ""

        if p["tipo"] == "mensaje":
            print(f"\n[{hora}] {icono} {quien}: {det.get('texto', '')[:200]}")
        elif p["tipo"] == "respuesta":
            botones = " (con botones)" if det.get("con_botones") else ""
            print(f"[{hora}] {icono} bot{botones}: {det.get('texto', '')[:200]}")
        elif p["tipo"] == "herramienta":
            print(f"[{hora}] {icono} {det.get('nombre')}"
                  f"({json.dumps(det.get('entrada') or {}, ensure_ascii=False)[:90]})")
            print(f"            → {det.get('resultado', '')[:140]}")
        else:
            extra = ", ".join(f"{k}={v}" for k, v in det.items())
            print(f"[{hora}] {icono} {p['tipo']}: {extra[:160]}")

    gasto = datos.get("gasto") or []
    if gasto:
        total = sum(float(g["costo_usd"]) for g in gasto)
        print("\n" + "-" * 74)
        for g in gasto:
            print(f"  {g['operacion']:12s} {g['modelo']:16s} "
                  f"{g['entrada']:>7,d} entrada  {g['salida']:>5,d} salida  "
                  f"${float(g['costo_usd']):.4f}")
        print(f"  {'TOTAL':12s} {'':16s} {'':>7s}          {'':>5s}          "
              f"${total:.4f}")


if __name__ == "__main__":
    main()
