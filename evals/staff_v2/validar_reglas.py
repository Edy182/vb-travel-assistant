"""Tabla regla-caso: comprueba que cada caso citado exista y muestra qué reglas no tienen caso.

    python evals/staff_v2/validar_reglas.py

No llama al modelo: es gratis y corre siempre. Termina con código distinto de cero solo si una
regla cita un caso que no existe (referencia rota) o si un identificador de regla se repite.
Las reglas SIN CASO no hacen fallar: son la lista de trabajo pendiente.
"""
import json
import os
import sys
from collections import Counter

AQUI = os.path.dirname(__file__)
RAIZ = os.path.abspath(os.path.join(AQUI, "..", ".."))


def cargar(ruta):
    with open(ruta, encoding="utf-8") as f:
        return json.load(f)


def main() -> int:
    reglas = cargar(os.path.join(AQUI, "reglas.json"))
    rut = cargar(os.path.join(AQUI, "casos_enrutador.json"))
    conv = cargar(os.path.join(RAIZ, "evals", "crm", "casos_conversacion.json"))

    ids_rut = {c["id"] for c in rut["casos"]} | {a["id"] for a in rut.get("atajos", [])}
    lista_conv = conv if isinstance(conv, list) else conv.get("casos", [])
    ids_conv = {c["id"] for c in lista_conv}

    errores = []
    repetidos = [i for i, n in Counter(r["id"] for r in reglas["reglas"]).items() if n > 1]
    errores += [f"regla repetida: {i}" for i in repetidos]

    sin_caso, parciales, con_caso = [], [], []
    usados_rut, usados_conv = set(), set()
    for r in reglas["reglas"]:
        for ref in r["casos"]:
            tipo, _, cid = ref.partition(":")
            if tipo == "rut":
                usados_rut.add(cid)
                if cid not in ids_rut:
                    errores.append(f"{r['id']}: caso inexistente {ref}")
            elif tipo == "conv":
                usados_conv.add(cid)
                if cid not in ids_conv:
                    errores.append(f"{r['id']}: caso inexistente {ref}")
            else:
                errores.append(f"{r['id']}: referencia mal formada {ref}")
        if not r["casos"]:
            sin_caso.append(r)
        elif r.get("parcial"):
            parciales.append(r)
        else:
            con_caso.append(r)

    total = len(reglas["reglas"])
    print(f"{total} reglas | con caso completo: {len(con_caso)} | parcial: {len(parciales)} | SIN CASO: {len(sin_caso)}")

    por_pref = {}
    for r in reglas["reglas"]:
        p = r["id"].split("-")[0]
        por_pref.setdefault(p, [0, 0, 0])
        por_pref[p][0 if not r["casos"] else (1 if r.get("parcial") else 2)] += 1
    print("por área (sin caso / parcial / completo):")
    for p, (s, pa, c) in por_pref.items():
        print(f"  {p}: {s} / {pa} / {c}")

    print("\nSIN CASO:")
    for r in sin_caso:
        print(f"  {r['id']}: {r['texto']}")

    if reglas.get("conflictos"):
        print("\nCONFLICTOS con la especificación nueva:")
        for c in reglas["conflictos"]:
            print(f"  {c['caso']} contra {c['regla']}: {c['texto']}")

    huerfanos_conv = sorted(ids_conv - usados_conv)
    print(f"\nCasos de conversación del bot anterior que ninguna regla cita: {len(huerfanos_conv)}")
    for c in huerfanos_conv:
        print(f"  {c}")
    huerfanos_rut = sorted(i for i in ids_rut - usados_rut if not i.startswith("a"))
    print(f"Casos del enrutador que ninguna regla cita: {len(huerfanos_rut)} (son de enrutado; no todos deben citarse)")

    for e in errores:
        print("ERROR:", e)
    return 1 if errores else 0


if __name__ == "__main__":
    sys.exit(main())
