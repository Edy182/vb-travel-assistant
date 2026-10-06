"use client";

/** Las columnas de la tabla de clientes, para la `DataTable` del template. */

import { ColumnDef, createColumnHelper } from "@tanstack/react-table";
import { dinero, fecha, montosDe } from "@/components/panel";

export interface Cliente {
  id: number;
  nombre: string;
  telefono: string;
  email: string;
  viajes: number;
  vendidos: number;
  vendido_por_moneda: Record<string, number>;
  vendido_mxn_estimado: number | null;
  ultimo: string | null;
}

const col = createColumnHelper<Cliente>();

export const columnasClientes = [
  col.accessor("nombre", {
    header: "Cliente",
    enableSorting: true,
    meta: { className: "text-left", displayName: "Cliente" },
    cell: ({ row }) => (
      <div>
        <span className="font-medium text-gray-900 dark:text-gray-50">
          {row.original.nombre}
        </span>
        {row.original.email ? (
          <span className="block text-xs text-gray-400">{row.original.email}</span>
        ) : null}
      </div>
    ),
  }),
  col.accessor("vendidos", {
    header: "Viajes",
    enableSorting: true,
    meta: { className: "text-right", displayName: "Viajes" },
    cell: ({ row }) => (
      <span className="tabular-nums">
        {row.original.vendidos}
        {row.original.viajes > row.original.vendidos ? (
          <span className="text-gray-400"> de {row.original.viajes}</span>
        ) : null}
      </span>
    ),
  }),
  col.accessor((c) => montosDe(c.vendido_por_moneda).reduce((s, m) => s + m.total, 0), {
    id: "vendido",
    header: "Comprado",
    enableSorting: true,
    meta: { className: "text-right", displayName: "Comprado" },
    cell: ({ row }) => (
      <span className="tabular-nums text-gray-900 dark:text-gray-50">
        {montosDe(row.original.vendido_por_moneda)
          .map((m) => dinero(m.total, m.moneda, true))
          .join(" · ")}
        {row.original.vendido_mxn_estimado !== null &&
        Object.keys(row.original.vendido_por_moneda).some((m) => m !== "MXN") ? (
          <span className="block text-xs text-gray-400">
            {dinero(row.original.vendido_mxn_estimado, "MXN", true)} est.
          </span>
        ) : null}
      </span>
    ),
  }),
  col.accessor("ultimo", {
    header: "Última operación",
    enableSorting: true,
    meta: { className: "text-left", displayName: "Última operación" },
    cell: ({ getValue }) => fecha(getValue() as string) || "—",
  }),
] as ColumnDef<Cliente>[];
