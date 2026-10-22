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
  cobrada?: number;   // lo que el mayorista ya pagó de esa comisión (documento 52); un servidor sin el cambio no lo manda y las columnas de cobro no se muestran
}

const col = createColumnHelper<Comision>();

export function columnasComisiones({ hayEquipo, conCobros = false }: { hayEquipo: boolean; conCobros?: boolean }) {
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

  if (conCobros) {
    cols.push(
      col.display({
        id: "cobrada",
        header: "Cobrada",
        meta: { className: "text-right", displayName: "Cobrada" },
        cell: ({ row }) => <span className="tabular-nums">{dinero(row.original.cobrada ?? 0, row.original.moneda_comision)}</span>,
      }) as ColumnDef<Comision>,
      col.display({
        id: "por_cobrar",
        header: "Por cobrar",
        meta: { className: "text-right", displayName: "Por cobrar" },
        cell: ({ row }) => {
          const falta = Math.max(row.original.comision - (row.original.cobrada ?? 0), 0);
          return <span className={`font-medium tabular-nums ${falta > 0 ? "text-amber-700" : "text-emerald-700"}`}>{falta > 0 ? dinero(falta, row.original.moneda_comision) : "Cobrada completa"}</span>;
        },
      }) as ColumnDef<Comision>
    );
  }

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
export function TarjetaComision({ f, hayEquipo, conCobros = false }: { f: Comision; hayEquipo: boolean; conCobros?: boolean }) {
  const falta = Math.max(f.comision - (f.cobrada ?? 0), 0);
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
        {conCobros ? <p className={`mt-0.5 text-xs ${falta > 0 ? "text-amber-700" : "text-emerald-700"}`}>{falta > 0 ? `Por cobrar ${dinero(falta, f.moneda_comision ?? f.moneda)}` : "Cobrada completa"}</p> : null}
      </div>
      <p className="shrink-0 text-base font-semibold tabular-nums text-slate-950">{dinero(f.comision, f.moneda_comision ?? f.moneda)}</p>
    </div>
  );
}
