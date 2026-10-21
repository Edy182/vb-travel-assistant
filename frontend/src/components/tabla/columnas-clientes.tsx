"use client";

/** Las columnas de la tabla de clientes, para la `DataTable` del template. */

import { ColumnDef, createColumnHelper } from "@tanstack/react-table";
import { dinero, fecha, montosDe } from "@/components/panel";
import { MessageCircle } from "lucide-react";
import { Avatar } from "@/components/identidad";

/** La etapa del cliente, de sus ventas activas: el ciclo de vida de las guías de CRM de agencias de viajes. */
export type Etapa = "prospecto" | "prospecto_perdido" | "primera_compra" | "recurrente" | "inactivo";

export const ETAPAS: Record<Etapa, { etiqueta: string; color: string; punto: string; relleno: string; regla: string }> = {
  prospecto: { etiqueta: "Prospecto", color: "bg-amber-400/15 text-amber-700", punto: "bg-amber-400", relleno: "bg-amber-300", regla: "Ninguna venta y alguna cotización abierta" },
  prospecto_perdido: { etiqueta: "Prospecto perdido", color: "bg-red-500/10 text-red-700", punto: "bg-red-400", relleno: "bg-red-300", regla: "Ninguna venta y todo lo que tenía está perdido; si le abres una cotización vuelve a prospecto" },
  primera_compra: { etiqueta: "Primera compra", color: "bg-sky-500/10 text-sky-700", punto: "bg-sky-500", relleno: "bg-sky-300", regla: "Tiene una venta" },
  recurrente: { etiqueta: "Recurrente", color: "bg-emerald-500/10 text-emerald-700", punto: "bg-emerald-500", relleno: "bg-emerald-300", regla: "Tiene dos o más ventas" },
  inactivo: { etiqueta: "Inactivo", color: "bg-gray-400/15 text-gray-600", punto: "bg-gray-400", relleno: "bg-slate-300", regla: "Su última compra fue hace más de un año" },
};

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
  ultima_compra: string | null;
  etapa: Etapa;
  comision_por_moneda: Record<string, number>;
  comision_mxn_estimado: number | null;
  ventas_sin_comision: number;
  cotizaciones_abiertas: number;
  comision_abierta_mxn_estimada: number | null;   // estimada con la comisión promedio de la franquicia; null con pocas ventas
  tasa_comision: number | null;
  ventas_para_tasa: number;
}

const col = createColumnHelper<Cliente>();

export const columnasClientes = [
  col.accessor("nombre", {
    header: "Cliente",
    enableSorting: true,
    meta: { className: "text-left", displayName: "Cliente" },
    cell: ({ row }) => (
      <div className="flex items-center gap-2.5">
        <Avatar nombre={row.original.nombre} />
        <div>
          <span className="font-medium text-gray-900 dark:text-gray-50">
            {row.original.nombre}
          </span>
          {row.original.email ? (
            <span className="block text-xs text-gray-400">{row.original.email}</span>
          ) : null}
        </div>
      </div>
    ),
  }),
  col.accessor("etapa", {
    header: "Etapa",
    enableSorting: true,
    meta: { className: "text-left", displayName: "Etapa" },
    cell: ({ row }) => {
      const e = ETAPAS[row.original.etapa];
      return (
        <span
          title={e.regla}
          className="inline-flex items-center gap-1.5 rounded-full border border-slate-200/80 bg-white px-2 py-0.5 text-[10px] font-medium text-slate-700"
        >
          <span aria-hidden className={`size-1.5 rounded-full ${e.punto}`} />
          {e.etiqueta}
        </span>
      );
    },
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


/** El cliente como tarjeta, para el celular: quién es, en qué etapa va, cuánto ha comprado y un toque para escribirle por WhatsApp. */
export function TarjetaCliente({ c }: { c: Cliente }) {
  const e = ETAPAS[c.etapa];
  const comprado = montosDe(c.vendido_por_moneda).map((m) => dinero(m.total, m.moneda, true)).join(" · ");
  const numero = c.telefono.replace(/\D/g, "");
  return (
    <div className="flex items-center gap-3">
      <Avatar nombre={c.nombre} />
      <div className="min-w-0 flex-1">
        <p className="truncate text-sm font-medium text-slate-950">{c.nombre}</p>
        <p className="mt-0.5 flex flex-wrap items-center gap-x-2 gap-y-0.5 text-xs text-slate-500">
          <span className="inline-flex items-center gap-1.5">
            <span aria-hidden className={`size-1.5 rounded-full ${e.punto}`} />
            {e.etiqueta}
          </span>
          <span className="tabular-nums">
            {c.vendidos} {c.vendidos === 1 ? "venta" : "ventas"}
            {comprado ? ` · ${comprado}` : ""}
          </span>
        </p>
      </div>
      {numero ? (
        <a
          href={`https://wa.me/${numero}`}
          target="_blank"
          rel="noopener noreferrer"
          aria-label={`Escribirle a ${c.nombre} por WhatsApp`}
          className="flex size-11 shrink-0 items-center justify-center rounded-full bg-cyan-50 text-cyan-700 transition active:scale-95"
        >
          <MessageCircle className="size-5" aria-hidden />
        </a>
      ) : null}
    </div>
  );
}
