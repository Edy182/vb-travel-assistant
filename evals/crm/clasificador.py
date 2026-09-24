# -*- coding: utf-8 -*-
"""Regresión del clasificador de intención.

Una extracción perfecta no sirve de nada si al contestar "15,988 USD" el bot
entiende "confirmar" y registra la venta con el precio viejo. Ese camino no
lo tocaba ningún caso de `run.py`, que solo mide lo que el modelo saca del
material.

Corre en Haiku y son menos de veinte llamadas de cien tokens: cuesta
centésimas de dólar y tarda medio minuto. Córrelo junto con `run.py` antes
de tocar el enrutado de `crm/whatsapp_flow.py`.

    venv/Scripts/python.exe evals/crm/clasificador.py
    venv/Scripts/python.exe evals/crm/clasificador.py --veces 3
"""
import argparse
import json
import os
import sys
from collections import Counter

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))))

from dotenv import load_dotenv

load_dotenv()

# Lo que gasta la prueba no es gasto de producción. Sin esto, las
# llamadas de una corrida aparecen en el reporte de la franquicia y
# el costo por venta sale varias veces más alto de lo real.
os.environ["CRM_REGISTRAR_GASTO"] = "0"

from crm.whatsapp_flow import _clasificar, resumen  # noqa: E402

AQUI = os.path.dirname(os.path.abspath(__file__))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--veces", type=int, default=1,
                    help="repeticiones por caso; el modelo no es determinista")
    args = ap.parse_args()

    with open(os.path.join(AQUI, "casos_clasificador.json"), encoding="utf-8") as f:
        cfg = json.load(f)

    texto_resumen = resumen(cfg["resumen"])
    preguntas = {
        k: v.replace("{resumen}", texto_resumen)
        for k, v in cfg["preguntas"].items()
    }

    fallos, total = [], 0
    for caso in cfg["casos"]:
        salidas = Counter()
        for _ in range(args.veces):
            total += 1
            salidas[_clasificar(
                caso["mensaje"],
                resumen=texto_resumen,
                ultimo=preguntas[caso["tras"]],
            )] += 1
        esperado = caso["esperado"]
        mal = sum(n for k, n in salidas.items() if k != esperado)
        marca = "ok " if not mal else "MAL"
        detalle = ", ".join(f"{k}x{n}" for k, n in salidas.most_common())
        print(f"  {marca} {caso['mensaje']!r:34s} tras {caso['tras']:8s} "
              f"-> {detalle}   (esperado {esperado})")
        if mal:
            fallos.append((caso, salidas))

    errados = sum(n for _, s in fallos for k, n in s.items())
    print(f"\n{total - errados}/{total} correctas "
          f"({args.veces} corrida(s) por caso)")

    if fallos:
        print("\nLo que se equivocó:")
        for caso, salidas in fallos:
            print(f"  {caso['mensaje']!r} tras la pregunta de {caso['tras']}: "
                  f"esperaba {caso['esperado']}, dio "
                  f"{', '.join(k for k in salidas if k != caso['esperado'])}")
        sys.exit(1)


if __name__ == "__main__":
    main()
