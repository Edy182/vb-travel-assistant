"use client";

/**
 * Comparar las opciones de un viaje lado a lado (Edgar, 2026-10-21; Travefy muestra hasta tres propuestas en columnas y Inntopia un comparador de itinerarios).
 *
 * Solo lee lo que el panel ya tiene de cada opción: proveedor, hotel, precio, comisión, estado y cuánto tiene de cotizada. La comisión de las operaciones de otra
 * persona llega vacía cuando quien mira no la puede ver (`mask_commissions`), y aquí se ve como «—». Para elegir una opción se abre su pestaña: desde ahí está
 * «Elegir esta opción», que pide lo que la venta todavía no tiene.
 */

import { DrawerBody, DrawerFooter } from "@/components/tremor/Drawer";
import { Button } from "@/components/tremor/Button";
import { dinero } from "@/components/panel";
import { IconoOpcion, esPrincipal, opcionesDe } from "@/components/opciones-viaje";
import { diasDeAntiguedad } from "@/components/tabla/elegir-opcion";
import type { Viaje } from "@/components/tabla/columnas-viajes";

const ESTADO: Record<string, string> = { cotizada: "Abierta", vendida: "Elegida", perdida: "Cerrada", cancelada: "Cerrada" };

function antiguedad(v: Viaje): string {
  const dias = diasDeAntiguedad(v.fecha_cierre);
  if (dias === null) return "—";
  return dias === 0 ? "Cotizada hoy" : `Cotizada hace ${dias} ${dias === 1 ? "día" : "días"}`;
}

export function CompararOpciones({ viaje, onVer, onVolver }: { viaje: Viaje; onVer: (v: Viaje) => void; onVolver: () => void }) {
  const opciones = opcionesDe(viaje);
  const filas: { titulo: string; valor: (v: Viaje) => React.ReactNode }[] = [
    { titulo: "Estado", valor: (v) => `${ESTADO[v.estatus] ?? v.estatus}${v.motivo_cancelacion ? ` · ${v.motivo_cancelacion}` : ""}` },
    { titulo: "Proveedor", valor: (v) => v.proveedor || "—" },
    { titulo: "Hotel", valor: (v) => v.hotel || "—" },
    { titulo: "Precio total", valor: (v) => <span className="font-semibold">{dinero(v.precio_venta, v.moneda)}</span> },
    { titulo: "Comisión", valor: (v) => (v.comision == null ? "—" : dinero(v.comision, v.moneda_comision ?? v.moneda)) },
    { titulo: "Antigüedad", valor: (v) => antiguedad(v) },
  ];
  return (
    <>
      <DrawerBody>
        <p className="text-sm text-gray-500">Las opciones del viaje de {viaje.cliente_nombre} a {viaje.destino}, lado a lado. Toca una para abrirla.</p>
        <div className="mt-4 overflow-x-auto">
          <table className="w-full min-w-max border-collapse text-sm">
            <thead>
              <tr>
                <th className="sticky left-0 bg-white py-2 pr-4 text-left font-normal text-gray-500 dark:bg-gray-950" />
                {opciones.map(({ viaje: o, numero }) => (
                  <th key={o.id} className={`border-l border-gray-200 px-3 py-2 text-left align-top dark:border-gray-800 ${esPrincipal(o) ? "bg-cyan-50/60" : ""}`}>
                    <button type="button" onClick={() => onVer(o)} className="inline-flex min-h-11 items-center gap-2 font-semibold text-cyan-700 hover:text-cyan-900">
                      <IconoOpcion estatus={o.estatus} />
                      Opción {numero}
                    </button>
                    {esPrincipal(o) ? <span className="block text-xs font-medium text-cyan-700">Principal</span> : null}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {filas.map((fila) => (
                <tr key={fila.titulo} className="border-t border-gray-100 dark:border-gray-900">
                  <th scope="row" className="sticky left-0 bg-white py-3 pr-4 text-left font-normal text-gray-500 dark:bg-gray-950">
                    {fila.titulo}
                  </th>
                  {opciones.map(({ viaje: o }) => (
                    <td key={o.id} className={`border-l border-gray-200 px-3 py-3 dark:border-gray-800 ${o.estatus === "perdida" || o.estatus === "cancelada" ? "text-gray-400" : "text-gray-900 dark:text-gray-50"} ${esPrincipal(o) ? "bg-cyan-50/60" : ""}`}>
                      {fila.valor(o)}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </DrawerBody>
      <DrawerFooter>
        <Button type="button" variant="secondary" onClick={onVolver} className="w-full">
          Volver
        </Button>
      </DrawerFooter>
    </>
  );
}
