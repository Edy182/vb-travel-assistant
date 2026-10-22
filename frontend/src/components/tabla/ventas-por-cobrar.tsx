"use client";

/**
 * Las ventas cuya comisión el mayorista todavía no ha pagado completa, en la pantalla de Comisiones (Edgar, 2026-10-22: «¿no debería poder marcar como cobradas desde Comisiones?»).
 *
 * No repite el formulario: cada fila abre el mismo bloque del cajón de la venta (`CobrosDeComision`: lo cobrado, la lista de cobros con «Anular» y «Cobré la comisión»), así que las reglas
 * son las de siempre y las revisa el servidor. Solo ventas abiertas con comisión conocida; sin el dato `comision_cobrada` (un servidor sin el seguimiento) no se muestra nada.
 */

import { useState } from "react";
import { ChevronRight } from "lucide-react";
import { dinero, fecha } from "@/components/panel";
import { CobrosDeComision } from "@/components/tabla/cobros-comision";
import type { Viaje } from "@/components/tabla/columnas-viajes";
import { cx } from "@/lib/tremor";

export function VentasPorCobrar({ ventas, puedeCambiar, onCambio }: { ventas: Viaje[]; puedeCambiar: (v: Viaje) => boolean; onCambio: () => void }) {
  const [abierta, setAbierta] = useState<number | null>(null);
  const pendientes = ventas
    .filter((v) => v.estatus === "vendida" && v.comision != null && v.comision_cobrada !== undefined && v.comision - v.comision_cobrada > 0 && !v.opcion_oculta)
    .sort((a, b) => (a.fecha_cierre ?? a.created_at).localeCompare(b.fecha_cierre ?? b.created_at));   // las más antiguas primero: son las que llevan más tiempo esperando
  if (pendientes.length === 0) return null;

  return (
    <section aria-labelledby="por-cobrar-titulo" className="space-y-2">
      <div>
        <h2 id="por-cobrar-titulo" className="text-sm font-medium text-gray-900 dark:text-gray-50">
          Comisiones por cobrar
        </h2>
        <p className="text-xs text-gray-500">Ventas cuya comisión el mayorista no ha pagado completa. Toca una para apuntar lo que ya cobraste.</p>
      </div>
      <ul className="divide-y divide-gray-200 rounded-xl border border-gray-200/70 bg-white shadow-sm dark:divide-gray-800 dark:border-gray-800 dark:bg-gray-950">
        {pendientes.map((v) => {
          const moneda = v.moneda_comision ?? v.moneda;
          const falta = (v.comision ?? 0) - (v.comision_cobrada ?? 0);
          const abierto = abierta === v.id;
          return (
            <li key={v.id}>
              <button
                type="button"
                aria-expanded={abierto}
                onClick={() => setAbierta(abierto ? null : v.id)}
                className="flex min-h-11 w-full items-center gap-3 px-3 py-2 text-left hover:bg-gray-50 dark:hover:bg-gray-900"
              >
                <ChevronRight className={cx("size-4 shrink-0 text-gray-400 transition-transform", abierto && "rotate-90")} aria-hidden />
                <span className="min-w-0 flex-1">
                  <span className="block truncate text-sm font-medium text-gray-900 dark:text-gray-50">{v.cliente_nombre}</span>
                  <span className="block truncate text-xs text-gray-500">
                    {v.destino} · vendida {fecha(v.fecha_cierre ?? v.created_at.slice(0, 10))}
                  </span>
                </span>
                <span className="shrink-0 text-right text-sm font-medium tabular-nums text-amber-700">
                  {dinero(falta, moneda)}
                  <span className="block text-xs font-normal text-gray-500">de {dinero(v.comision, moneda)}</span>
                </span>
              </button>
              {abierto ? (
                <div className="px-3 pb-3">
                  <CobrosDeComision viaje={v} puedeCambiar={puedeCambiar(v)} onCambio={onCambio} />
                </div>
              ) : null}
            </li>
          );
        })}
      </ul>
    </section>
  );
}
