"use client";

/**
 * Los clientes de la franquicia.
 *
 * Ordenados por su última operación: la fecha de reserva más reciente de sus
 * ventas y cotizaciones, no el día en que se capturó (una venta pasada que se
 * carga hoy no hace al cliente «reciente»). A quien acaba de comprar o de
 * cotizar es a quien se le da seguimiento. La tabla es la `DataTable` del template, la misma de Viajes,
 * así que ordena y pagina igual — antes cada pantalla tenía su propia tabla
 * y no empataban entre pestañas.
 *
 * El teléfono no se muestra: casi ninguno lo tiene lleno y era una columna
 * de guiones. Sigue siendo la llave con la que un cliente no se duplica.
 */

import { useEffect, useMemo, useState } from "react";
import { getClientes } from "@/lib/api";
import { useDatos } from "@/hooks/useDatos";
import { useSesion } from "@/hooks/useSesion";
import { PageTransition } from "@/components/page-transition";
import { Encabezado, EsqueletoTabla, Fondo, SinPermiso } from "@/components/tremor/shell";
import { DataTable } from "@/components/tabla/DataTable";
import {
  columnasClientes,
  TarjetaCliente,
  ETAPAS,
  type Cliente,
  type Etapa,
} from "@/components/tabla/columnas-clientes";

const ORDEN_ETAPAS = Object.keys(ETAPAS) as Etapa[];

export default function ClientesPage() {
  const { permisos } = useSesion();
  const { datos: clientes, cargando } = useDatos<Cliente[]>(getClientes, []);
  const repetidos = clientes.filter((c) => c.vendidos > 1).length;
  const [etapa, setEtapa] = useState<Etapa | null>(null);
  // El Resumen manda a una etapa con `?etapa=recurrente`: se lee una vez al abrir (sin `useSearchParams`, que pide un Suspense).
  useEffect(() => {
    const pedida = new URLSearchParams(window.location.search).get("etapa");
    if (!pedida || !ORDEN_ETAPAS.includes(pedida as Etapa)) return;
    const id = setTimeout(() => setEtapa(pedida as Etapa), 0);   // fuera del efecto mismo: React avisa si se cambia el estado dentro de él
    return () => clearTimeout(id);
  }, []);
  const cuantos = useMemo(() => {
    const n: Record<string, number> = {};
    for (const c of clientes) n[c.etapa] = (n[c.etapa] ?? 0) + 1;
    return n;
  }, [clientes]);
  const mostrados = useMemo(
    () => (etapa ? clientes.filter((c) => c.etapa === etapa) : clientes),
    [clientes, etapa]
  );

  if (!permisos.ver_todo) return <SinPermiso titulo="Clientes" />;

  return (
    <PageTransition>
      <Fondo>
        <Encabezado
          eyebrow="Espacio de trabajo"
          titulo="Clientes"
          detalle={
            cargando
              ? "Cargando…"
              : `${clientes.length} cliente${clientes.length !== 1 ? "s" : ""}` +
                (repetidos ? ` · ${repetidos} repiten` : "")
          }
        />
        <div className="-mx-4 flex gap-2 overflow-x-auto px-4 pb-1 md:mx-0 md:flex-wrap md:overflow-visible md:px-0 md:pb-0">
          {[null, ...ORDEN_ETAPAS].map((e) => {
            const activo = etapa === e;
            const total = e ? cuantos[e] ?? 0 : clientes.length;
            return (
              <button
                key={e ?? "todos"}
                type="button"
                onClick={() => setEtapa(e)}
                title={e ? ETAPAS[e].regla : undefined}
                className={`shrink-0 rounded-full border px-3 py-1 text-sm font-medium max-md:min-h-11 max-md:px-4 max-md:active:scale-95 ${
                  activo
                    ? "border-slate-950 bg-slate-950 text-white dark:border-gray-50 dark:bg-gray-50 dark:text-gray-900"
                    : "border-gray-300 text-gray-600 hover:bg-gray-100 dark:border-gray-700 dark:text-gray-300 dark:hover:bg-gray-800"
                }`}
              >
                {e ? ETAPAS[e].etiqueta : "Todos"}{" "}
                <span className="tabular-nums opacity-70">{total}</span>
              </button>
            );
          })}
        </div>
        <div className="mt-4">
          {cargando && clientes.length === 0 ? <EsqueletoTabla /> : <DataTable data={mostrados} columns={columnasClientes} tarjeta={(c) => <TarjetaCliente c={c} />} />}
        </div>
      </Fondo>
    </PageTransition>
  );
}
