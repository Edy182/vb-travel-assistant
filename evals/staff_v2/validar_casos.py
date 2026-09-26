"""Valida el conjunto de evaluación del enrutador. No llama al modelo: es gratis y corre siempre.

    python evals/staff_v2/validar_casos.py

Comprueba la forma de cada caso, que los identificadores no se repitan, que las etiquetas existan,
que `solicitudes` coincida con `grupos`, y muestra cuántos casos hay por grupo y por solicitud para
ver qué falta cubrir. Termina con código distinto de cero si hay errores.
"""
import json
import os
import sys
from collections import Counter

RUTA = os.path.join(os.path.dirname(__file__), "casos_enrutador.json")

# Solicitud (1 a 12) -> grupo que la atiende (documento 05, sección 10, y documento 13).
GRUPO_DE = {
    1: "registrar_convertir", 2: "registrar_convertir", 3: "registrar_convertir",
    4: "consultar", 12: "consultar",
    5: "cambiar_cancelar", 6: "cambiar_cancelar",
    7: "documentos", 8: "documentos",
    9: "pagos", 10: "recordatorios", 11: "proveedores",
}
PENDIENTE = {"si", "no", "dudoso", "no_aplica"}


def main() -> int:
    datos = json.load(open(RUTA, encoding="utf-8"))
    grupos_validos = set(datos["grupos"])
    errores = []
    ids = Counter(c["id"] for c in datos["casos"])
    errores += [f"id repetido: {i}" for i, n in ids.items() if n > 1]

    por_grupo, por_solicitud, por_origen, por_pendiente = Counter(), Counter(), Counter(), Counter()
    dificil, decididos = 0, []
    for c in datos["casos"]:
        cid = c.get("id", "?")
        for campo in ("origen", "mensaje", "contexto", "esperado"):
            if campo not in c:
                errores.append(f"{cid}: falta '{campo}'")
        if not c.get("mensaje", {}).get("texto", "").strip():
            errores.append(f"{cid}: mensaje sin texto")
        if c.get("origen") not in ("real", "escrito"):
            errores.append(f"{cid}: origen inválido")
        e = c.get("esperado", {})
        if e.get("responde_a_pendiente") not in PENDIENTE:
            errores.append(f"{cid}: responde_a_pendiente inválido")
        gs, ss = e.get("grupos", []), e.get("solicitudes", [])
        for g in gs:
            if g not in grupos_validos:
                errores.append(f"{cid}: grupo desconocido '{g}'")
        # Las solicitudes deben caer en los grupos dichos (no_claro y fuera_de_alcance no llevan solicitud).
        esperados = [GRUPO_DE[s] for s in ss if s in GRUPO_DE]
        if any(s not in GRUPO_DE for s in ss):
            errores.append(f"{cid}: solicitud fuera de 1 a 12")
        reales = [g for g in gs if g not in ("no_claro", "fuera_de_alcance")]
        if esperados != reales:
            errores.append(f"{cid}: solicitudes {ss} no coinciden con grupos {gs}")
        if e.get("responde_a_pendiente") == "si" and (gs or ss):
            errores.append(f"{cid}: si responde a la pendiente, grupos y solicitudes van vacíos")
        if e.get("responde_a_pendiente") in ("si", "dudoso") and not c.get("contexto", {}).get("pregunta_pendiente") \
                and not c.get("contexto", {}).get("ultimo_bot"):
            errores.append(f"{cid}: responde a una pendiente pero no hay contexto")
        for g in gs or ["(ninguno: responde a la pendiente)"]:
            por_grupo[g] += 1
        for s in ss:
            por_solicitud[s] += 1
        por_origen[c.get("origen")] += 1
        por_pendiente[e.get("responde_a_pendiente")] += 1
        dificil += c.get("dificultad") == "alta"
        if c.get("decision") or c.get("brecha"):
            decididos.append(cid)

    print(f"{len(datos['casos'])} casos | por origen: {dict(por_origen)} | dificultad alta: {dificil}")
    print("por grupo:", dict(por_grupo))
    print("por solicitud:", {s: por_solicitud.get(s, 0) for s in range(1, 13)})
    print("responde_a_pendiente:", dict(por_pendiente))
    sin_cobertura = [s for s in range(1, 13) if por_solicitud.get(s, 0) < 2]
    if sin_cobertura:
        print(f"AVISO: solicitudes con menos de 2 casos: {sin_cobertura}")
    print(f"Casos con decisión de especificación registrada: {decididos}")
    print(f"{len(datos['atajos'])} casos de atajos (botones) para pruebas de código, no del modelo")

    for err in errores:
        print("ERROR:", err)
    return 1 if errores else 0


if __name__ == "__main__":
    sys.exit(main())
