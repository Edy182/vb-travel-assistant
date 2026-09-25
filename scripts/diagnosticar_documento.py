# -*- coding: utf-8 -*-
"""¿Los bytes de un documento guardado son un PDF de verdad?

El eval de documentos nunca lo prueba: siembra el `texto` directo en la
base, sin que exista ningún archivo en disco (ver `_sembrar_documento` en
`evals/crm/conversacion.py`). Así que un PDF real que llega por WhatsApp
—se descarga de Twilio, pasa por `es_pdf` y se guarda con
`almacen.guardar`— nunca se había probado byte por byte hasta que alguien
lo abre en el panel y Chrome dice "Failed to load PDF document."

    railway ssh -- python scripts/diagnosticar_documento.py --venta 460
    railway ssh -- python scripts/diagnosticar_documento.py --documento 123
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from dotenv import load_dotenv

load_dotenv()

import db  # noqa: E402
from crm import almacen  # noqa: E402


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--venta", type=int, help="revisa los documentos de esta venta")
    ap.add_argument("--documento", type=int, help="revisa un documento por su id")
    args = ap.parse_args()

    db.init_db()
    conn = db._pool.getconn()
    try:
        with conn.cursor() as cur:
            if args.documento:
                cur.execute("""
                    SELECT d.id, d.venta_id, d.nombre_archivo, d.url, d.tipo,
                           d.created_at, v.tenant_id
                    FROM documentos d JOIN ventas v ON v.id = d.venta_id
                    WHERE d.id = %s
                """, (args.documento,))
            elif args.venta:
                cur.execute("""
                    SELECT d.id, d.venta_id, d.nombre_archivo, d.url, d.tipo,
                           d.created_at, v.tenant_id
                    FROM documentos d JOIN ventas v ON v.id = d.venta_id
                    WHERE d.venta_id = %s
                    ORDER BY d.created_at DESC
                """, (args.venta,))
            else:
                print("Dame --venta o --documento")
                return
            filas = cur.fetchall()
    finally:
        db._pool.putconn(conn)

    if not filas:
        print("No encontré ningún documento con eso.")
        return

    for fid, venta_id, nombre, url, tipo, creado, tenant_id in filas:
        print("=" * 74)
        print(f"documento {fid} · venta {venta_id} · tenant {tenant_id} · "
              f"{creado}")
        print(f"nombre: {nombre}   tipo: {tipo}")
        print(f"url/ruta guardada: {url}")

        if (url or "").startswith(("http://", "https://")):
            print("Es una liga, no un archivo en disco. Nada que diagnosticar aquí.")
            continue

        try:
            datos = almacen.leer(url)
        except almacen.ArchivoNoEncontrado as e:
            print(f"NO SE PUDO LEER DEL DISCO: {e}")
            continue

        print(f"tamaño: {len(datos):,} bytes")
        print(f"primeros 16 bytes: {datos[:16]!r}")
        print(f"últimos 16 bytes:  {datos[-16:]!r}")
        empieza_bien = datos[:5] == b"%PDF-"
        # Un PDF bien formado termina con %%EOF cerca del final — puede
        # haber basura de metadata después, pero debe estar en la cola.
        termina_bien = b"%%EOF" in datos[-64:]
        print(f"empieza con %PDF-: {empieza_bien}")
        print(f"tiene %%EOF cerca del final: {termina_bien}")
        if empieza_bien and termina_bien:
            print("Pinta como un PDF completo y bien formado.")
        elif empieza_bien and not termina_bien:
            print(">>> SOSPECHA: tiene la firma de PDF pero el archivo "
                  "parece CORTADO — no encuentro el %%EOF de cierre. Esto "
                  "es lo que Chrome ve como 'Failed to load PDF document'.")
        else:
            print(">>> SOSPECHA: no tiene ni la firma de PDF al inicio. "
                  "Lo que se guardó no es el archivo que se mandó.")


if __name__ == "__main__":
    main()
