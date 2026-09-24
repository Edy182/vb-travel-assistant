# -*- coding: utf-8 -*-
"""Cuánto está costando el bot, de verdad y por renglón.

Lee lo que la API cobró en cada llamada —no una estimación por el tamaño del
material— y lo parte por día, por operación y por franquicia. Es lo que hace
falta para ponerle precio a la suscripción con una cifra defendible en vez de
una cuenta de servilleta.

    railway ssh python scripts/gasto_crm.py
    railway ssh python scripts/gasto_crm.py --dias 7
    railway ssh python scripts/gasto_crm.py --tenant 1
"""
import argparse
import os
import sys
from collections import defaultdict

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from dotenv import load_dotenv

load_dotenv()

import db  # noqa: E402


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--dias", type=int, default=30)
    ap.add_argument("--tenant", type=int, default=None,
                    help="solo esta franquicia; sin esto, todas juntas")
    args = ap.parse_args()

    db.init_db()
    filas = db.resumen_gasto(tenant_id=args.tenant, dias=args.dias)
    if not filas:
        print("No hay gasto registrado en ese periodo.")
        return

    total = sum(float(f["costo"]) for f in filas)
    llamadas = sum(f["llamadas"] for f in filas)

    por_dia = defaultdict(float)
    por_op = defaultdict(lambda: [0, 0.0])
    for f in filas:
        por_dia[f["dia"]] += float(f["costo"])
        por_op[f["operacion"]][0] += f["llamadas"]
        por_op[f["operacion"]][1] += float(f["costo"])

    print(f"Últimos {args.dias} días"
          + (f" · franquicia {args.tenant}" if args.tenant else " · todas"))
    print("=" * 58)

    print("\nPor operación")
    for op, (n, c) in sorted(por_op.items(), key=lambda x: -x[1][1]):
        parte = 100 * c / total if total else 0
        print(f"  {op:14s} {n:>5,d} llamadas  ${c:>8.4f}  {parte:>4.0f}%")

    print("\nPor día")
    for dia in sorted(por_dia, reverse=True)[:14]:
        print(f"  {dia}  ${por_dia[dia]:.4f}")

    dias_con_gasto = len(por_dia) or 1
    print("\n" + "=" * 58)
    print(f"  total          ${total:.4f} en {llamadas:,d} llamadas")
    print(f"  promedio/día   ${total / dias_con_gasto:.4f}")
    print(f"  a 30 días      ${total / dias_con_gasto * 30:.2f}")

    # El número que importa para la suscripción. Se calcula con las ventas
    # registradas en el mismo periodo, no con las llamadas: lo que se cobra
    # es por venta registrada, no por mensaje.
    conn = db._pool.getconn()
    try:
        with conn.cursor() as cur:
            cur.execute("""
                SELECT count(*) FROM ventas
                WHERE created_at > now() - make_interval(days => %s)
                  AND (%s::int IS NULL OR tenant_id = %s)
            """, (args.dias, args.tenant, args.tenant))
            ventas = cur.fetchone()[0]
    finally:
        db._pool.putconn(conn)

    if ventas:
        print(f"  por venta      ${total / ventas:.4f}  ({ventas} ventas)")
    else:
        print("  por venta      (sin ventas registradas en el periodo)")

    # Qué versión de los prompts produjo este gasto. Si aparece una venta
    # mal leída dentro de tres semanas, ese hash dice con qué instrucciones
    # se leyó — se busca en el historial de git y se ve exactamente.
    versiones = sorted({(f["operacion"], f.get("prompt_hash"))
                        for f in filas if f.get("prompt_hash")})
    if versiones:
        print("\nPrompts que produjeron este gasto")
        for op, h in versiones:
            print(f"  {op:14s} {h}")

    rejas = db.resumen_rejas(tenant_id=args.tenant, dias=args.dias)
    if rejas:
        print("\nRejas")
        cuenta = {}
        for r in rejas:
            cuenta.setdefault(r["reja"], {})[r["resultado"]] = r["veces"]
        for reja, res in cuenta.items():
            pregunto = res.get("pregunta", 0) + res.get("avisa", 0)
            insistio = res.get("insiste", 0)
            if pregunto:
                pct = 100 * insistio / pregunto
                print(f"  {reja:12s} preguntó {pregunto} veces, el vendedor "
                      f"siguió igual {insistio} ({pct:.0f}%)")
                if pct >= 70:
                    print("               ← casi siempre insiste: esta reja "
                          "está estorbando, no cuidando")


if __name__ == "__main__":
    main()
