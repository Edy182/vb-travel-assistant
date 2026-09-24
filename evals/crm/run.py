"""Conjunto de regresión de la extracción de ventas.

Por qué existe. Durante dos días se corrigió el prompt a partir de una sola
observación cada vez: "marcó mal el proveedor", se ajusta; "puso la fecha de
llegada", se ajusta. Eso funciona para el caso que tienes delante y no dice
nada del resto — se arregla A y se rompe B sin que nadie se entere.

Este runner contesta la única pregunta que importa antes de aceptar un
cambio de prompt o de modelo: ¿mejoró o empeoró, en todo lo que ya sabíamos?

Dos fuentes de casos:

  - casos.json, con material guardado en casos/ y la respuesta correcta
    anotada a mano. Son los que se pueden correr siempre, incluso sin base
    de datos.
  - con --reales, las extracciones que los vendedores ya confirmaron en
    producción. Ahí la verdad no la escribió nadie a propósito: es lo que el
    vendedor dejó después de corregir. Ese conjunto crece solo con el uso, y
    es el que de verdad representa el trabajo real.

Cómo se mide. No es aprobado o reprobado: es tasa de error por campo,
separando los campos de FONDO —dinero, fechas, viajeros, cliente, destino,
donde equivocarse cambia lo que dice la venta— de los de FORMA, donde el
mismo dato está escrito distinto. Un 60% de "error" en la ciudad de salida
porque escribe "Ciudad de México" en vez de "AICM" no es un problema de
calidad; un 10% en el precio sí.

    venv/Scripts/python.exe evals/crm/run.py
    venv/Scripts/python.exe evals/crm/run.py --reales
    venv/Scripts/python.exe evals/crm/run.py --caso pdf_cotizacion_mayorista
"""

import argparse
import json
import os
import sys
import time
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RAIZ))

from dotenv import load_dotenv
load_dotenv(RAIZ / ".env")

# Lo que gasta la prueba no es gasto de producción. Sin esto, las
# llamadas de una corrida aparecen en el reporte de la franquicia y
# el costo por venta sale varias veces más alto de lo real.
os.environ["CRM_REGISTRAR_GASTO"] = "0"

from crm.extraction import extraer_venta  # noqa: E402
from crm.media import es_pdf, es_imagen, tipo_de_imagen  # noqa: E402

CAMPOS_FONDO = (
    "nombre_cliente", "telefono_cliente", "destino", "fecha_ida", "fecha_vuelta",
    "adultos", "ninos", "edades_ninos", "precio_venta", "costo", "comision",
    "moneda", "estatus", "hotel",
)
CAMPOS_FORMA = ("categoria_hotel", "tipo", "ciudad_salida", "proveedor", "notas")


# En estos campos el mismo dato admite varias escrituras legítimas:
# "Guadalajara" y "GDL" son la misma ciudad, "5 estrellas" y "5*" la misma
# categoría. Se acepta que uno contenga al otro, porque exigir literalidad
# ahí genera ruido que tapa los errores de verdad.
CAMPOS_TOLERANTES = ("ciudad_salida", "categoria_hotel", "tipo", "proveedor")


def iguales(esperado, obtenido, campo=""):
    """Compara tolerando lo que no es un error: mayúsculas, acentos de más,
    un teléfono con espacios, un número entero contra decimal."""
    vacios = (None, "", 0, 0.0, [])
    if esperado in vacios and obtenido in vacios:
        return True
    if isinstance(esperado, list) or isinstance(obtenido, list):
        return list(esperado or []) == list(obtenido or [])
    if isinstance(esperado, (int, float)) and not isinstance(esperado, bool):
        try:
            return abs(float(esperado or 0) - float(obtenido or 0)) < 0.01
        except (TypeError, ValueError):
            return False
    a = "".join(c for c in str(esperado or "").lower() if c.isalnum())
    b = "".join(c for c in str(obtenido or "").lower() if c.isalnum())
    if campo in CAMPOS_TOLERANTES and a and b:
        return a in b or b in a
    return a == b


def correr_caso(caso, carpeta):
    """Devuelve (propuesta, segundos) o levanta la excepción que haya."""
    t0 = time.time()
    origen = caso.get("origen", "export")

    if caso.get("url"):
        # Por la cascada completa, no por extraer_venta directo: en
        # producción una liga que no suelta datos se reintenta con un
        # navegador, y medir sin eso es medir otro producto. La primera
        # corrida de este runner falló justo por saltarse este paso.
        from crm.whatsapp_flow import _extraer_de_liga
        propuesta, _modelo, _con_navegador = _extraer_de_liga(
            f"Cotización: {caso['url']}", usar_cache=False)
        return propuesta, time.time() - t0

    datos = (carpeta / caso["archivo"]).read_bytes()
    if es_pdf("", datos):
        venta, _ = extraer_venta(origen="pdf", pdf=datos, usar_cache=False)
    elif es_imagen("", datos):
        venta, _ = extraer_venta(origen="imagen", usar_cache=False,
                                 imagenes=[(datos, tipo_de_imagen("", datos))])
    else:
        venta, _ = extraer_venta(datos.decode("utf-8", errors="replace"), usar_cache=False,
                                 origen=origen)
    return venta.model_dump(mode="json"), time.time() - t0


def casos_reales(limite):
    """Las extracciones que ya se confirmaron en producción.

    La verdad de referencia es `confirmado`: lo que el vendedor dejó después
    de revisar. Nadie tuvo que sentarse a etiquetar — salió de usar el
    producto.
    """
    import db
    db.init_db()
    conn = db._pool.getconn()
    try:
        with conn.cursor() as cur:
            cur.execute("""
                SELECT id, origen, texto_original, confirmado, propuesta
                FROM extracciones
                WHERE estatus = 'confirmada' AND confirmado IS NOT NULL
                ORDER BY id DESC LIMIT %s
            """, (limite,))
            filas = cur.fetchall()
    finally:
        db._pool.putconn(conn)

    salida = []
    for id_, origen, texto, confirmado, _propuesta in filas:
        if not texto or texto.startswith("[PDF]"):
            # Los casos que nacieron de un archivo necesitan el archivo, y
            # eso se resuelve cuando haga falta; por ahora van los de texto.
            continue
        salida.append({
            "id": f"real_{id_}",
            "descripcion": f"Extracción real #{id_} confirmada por el vendedor",
            "texto": texto,
            "origen": origen,
            "esperado": {k: v for k, v in (confirmado or {}).items()
                         if k != "campos_inciertos"},
        })
    return salida


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--reales", action="store_true",
                    help="incluye las extracciones ya confirmadas en producción")
    ap.add_argument("--limite-reales", type=int, default=20)
    ap.add_argument("--caso", help="corre solo el caso con ese id")
    args = ap.parse_args()

    carpeta = Path(__file__).parent / "casos"
    config = json.loads((Path(__file__).parent / "casos.json").read_text("utf-8"))
    casos = config["casos"]
    if args.reales:
        casos = casos + casos_reales(args.limite_reales)
    if args.caso:
        casos = [c for c in casos if c["id"] == args.caso]
    if not casos:
        print("No hay casos que correr.")
        return 1

    print("=" * 78)
    print(f"Regresión de extracción — {len(casos)} casos")
    print("=" * 78)

    por_campo = {}
    limpios_fondo = 0
    fallos = []
    t0 = time.time()

    for i, caso in enumerate(casos, 1):
        print(f"\n[{i}/{len(casos)}] {caso['id']}", end=" ", flush=True)
        try:
            if caso.get("texto"):
                venta, _ = extraer_venta(caso["texto"], origen=caso.get("origen", "export"),
                                         usar_cache=False)
                obtenido, segundos = venta.model_dump(mode="json"), 0
            else:
                obtenido, segundos = correr_caso(caso, carpeta)
        except Exception as e:
            print(f"ERROR: {e}")
            fallos.append((caso["id"], "la extracción falló", str(e)[:120]))
            continue

        errores_fondo = []
        for campo, esperado in (caso.get("esperado") or {}).items():
            if campo not in CAMPOS_FONDO + CAMPOS_FORMA:
                continue
            reg = por_campo.setdefault(campo, {"revisado": 0, "mal": 0})
            reg["revisado"] += 1
            if not iguales(esperado, obtenido.get(campo), campo):
                reg["mal"] += 1
                fallos.append((caso["id"], campo,
                               f"esperado {esperado!r}, obtuvo {obtenido.get(campo)!r}"))
                if campo in CAMPOS_FONDO:
                    errores_fondo.append(campo)

        advertencias = obtenido.get("campos_inciertos") or []
        if caso.get("sin_advertencias") and advertencias:
            fallos.append((caso["id"], "advertencias",
                           f"no debía marcar nada y marcó {advertencias}"))

        if not errores_fondo:
            limpios_fondo += 1
        marca = "OK" if not errores_fondo else f"FALLA en {', '.join(errores_fondo)}"
        print(f"({segundos:.0f}s) {marca}")

    total = len(casos)
    print("\n" + "=" * 78)
    print(f"  {limpios_fondo}/{total} casos sin ningún error de fondo"
          f"   ({limpios_fondo / total:.0%})")
    print(f"  tiempo total: {time.time() - t0:.0f}s")

    con_error = [(c, d) for c, d in por_campo.items() if d["mal"]]
    if con_error:
        print(f"\n  {'CAMPO':20s} {'CLASE':7s} {'REVISADO':>9s} {'MAL':>5s}  TASA")
        for campo, d in sorted(con_error, key=lambda x: -x[1]["mal"] / x[1]["revisado"]):
            clase = "fondo" if campo in CAMPOS_FONDO else "forma"
            print(f"  {campo:20s} {clase:7s} {d['revisado']:>9d} {d['mal']:>5d}"
                  f"  {d['mal'] / d['revisado']:.0%}")

    if fallos:
        print("\n" + "-" * 78)
        print("DETALLE")
        for caso_id, campo, detalle in fallos:
            print(f"  {caso_id} · {campo}: {detalle}")

    return 0 if limpios_fondo == total else 1


if __name__ == "__main__":
    sys.exit(main())
