"use client";

/** Las columnas de comisiones, para la `DataTable` del template. */

import { ColumnDef, createColumnHelper } from "@tanstack/react-table";
import { dinero, Equivalente, mes } from "@/components/panel";

export interface Comision {
  mes: string;
  staff: string;
  moneda: string;
  moneda_comision: string;
  viajes: number;
  vendido: number;
  comision: number;
  vendido_mxn_estimado: number | null;
  vendido_mxn_exacto: number | null;
  comision_mxn_estimado: number | null;
}

const col = createColumnHelper<Comision>();

export function columnasComisiones({ hayEquipo }: { hayEquipo: boolean }) {
  const cols = [
    col.accessor("mes", {
      header: "Mes",
      enableSorting: true,
      meta: { className: "text-left", displayName: "Mes" },
      cell: ({ getValue }) => mes(getValue() as string),
    }),
    col.accessor("viajes", {
      header: "Viajes",
      enableSorting: true,
      meta: { className: "text-right", displayName: "Viajes" },
    }),
    col.accessor("vendido", {
      header: "Vendido",
      enableSorting: true,
      meta: { className: "text-right", displayName: "Vendido" },
      cell: ({ row, getValue }) => (
        <>
          <span className="tabular-nums">
            {dinero(getValue() as number, row.original.moneda)}
          </span>
          {row.original.moneda !== "MXN" && row.original.vendido_mxn_estimado !== null ? (
            <span className="block text-xs text-gray-400">
              {dinero(row.original.vendido_mxn_estimado, "MXN", true)}
              {row.original.vendido_mxn_exacto !== null &&
              row.original.vendido_mxn_estimado - row.original.vendido_mxn_exacto < 1
                ? " pagados"
                : " est."}
            </span>
          ) : null}
        </>
      ),
    }),
    col.accessor("comision", {
      header: "Comisión",
      enableSorting: true,
      meta: { className: "text-right", displayName: "Comisión" },
      cell: ({ row, getValue }) => (
        <>
          <span className="font-medium tabular-nums text-gray-900 dark:text-gray-50">
            {dinero(getValue() as number, row.original.moneda_comision)}
          </span>
          {row.original.moneda_comision !== "MXN" && row.original.comision_mxn_estimado !== null ? (
            <span className="block text-xs text-gray-400">
              {dinero(row.original.comision_mxn_estimado, "MXN", true)} est.
            </span>
          ) : null}
        </>
      ),
    }),
  ] as ColumnDef<Comision>[];

  if (hayEquipo) {
    cols.splice(1, 0, col.accessor("staff", {
      header: "Staff",
      enableSorting: true,
      meta: { className: "text-left", displayName: "Staff" },
    }) as ColumnDef<Comision>);
  }
  return cols;
}


/** La fila de comisiones como tarjeta, para el celular: el mes (y quién, si hay equipo), la comisión grande, y abajo viajes y vendido. */
export function TarjetaComision({ f, hayEquipo }: { f: Comision; hayEquipo: boolean }) {
  return (
    <div className="flex items-center justify-between gap-3">
      <div className="min-w-0">
        <p className="truncate text-sm font-medium text-slate-950">
          {mes(f.mes)}
          {hayEquipo && f.staff ? <span className="font-normal text-slate-500"> · {f.staff}</span> : null}
        </p>
        <p className="mt-0.5 text-xs text-slate-500">
          {f.viajes} {f.viajes === 1 ? "viaje" : "viajes"} · vendido {dinero(f.vendido, f.moneda)}
        </p>
      </div>
      <p className="shrink-0 text-base font-semibold tabular-nums text-slate-950">{dinero(f.comision, f.moneda_comision ?? f.moneda)}</p>
    </div>
  );
}
