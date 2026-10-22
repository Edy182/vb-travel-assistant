"use client";

/**
 * Las columnas de la tabla de viajes.
 *
 * Se definen aquí y no en la página porque la `DataTable` de la plantilla
 * las necesita como datos: de ahí saca el orden, el ancho, si se puede
 * ordenar por esa columna y cómo se dibuja cada celda.
 */

import { ColumnDef, createColumnHelper } from "@tanstack/react-table";
import { Badge } from "@/components/tremor/Badge";
import { DataTableColumnHeader } from "@/components/tabla/DataTableColumnHeader";
import { cuando, dinero, Equivalente, fecha } from "@/components/panel";
import { Avatar, PaisDestino } from "@/components/identidad";
import { cx } from "@/lib/tremor";

export interface Viaje {
  id: number;
  folio: number | null;
  cliente_nombre: string;
  cliente_telefono: string;
  vendedor_nombre: string;
  vendedor_id?: number | null;   // quien registró la operación: el panel lo compara con quien entró
  destino: string;
  hotel: string;
  fecha_ida: string;
  fecha_vuelta: string;
  precio_venta: number | null;
  costo: number | null;
  comision: number | null;
  moneda_comision?: string;
  tipo_cambio?: number | null;
  tipo_cambio_comision?: number | null;
  tipo_cambio_hoy?: number | null;   // la tasa de hoy: lo que falta por pagar se paga hoy
  // Los pesos que de verdad se pagaron de esta venta y lo que esos pagos
  // cubrieron en la moneda de la venta (0 si ningún abono llegó en pesos).
  pesos_pagados?: number;
  cubierto_en_pesos?: number;
  moneda: string;
  proveedor: string;
  numero_reserva: string;
  estatus: string;
  notas: string;
  created_at: string;
  fecha_cierre: string | null;
  abonado: number;
  fecha_limite_pago: string | null;
  motivo_cancelacion?: string;
  opcion_oculta?: boolean;   // otra opción del mismo viaje: los reportes cuentan el viaje una vez
  grupo_viaje?: number;      // el viaje al que pertenece: la primera cotización; las opciones de un mismo viaje lo comparten
  opciones?: number;         // cuántas cotizaciones tiene su viaje (solo si son más de una); lo arma la pantalla
  hermanas?: Viaje[];        // las otras cotizaciones de su viaje; lo arma la pantalla
  precision_fecha?: string;   // «month» si de la fecha de venta o de cotización solo se sabe el mes
  comision_cobrada?: number;   // lo que el mayorista ya pagó de la comisión de esta venta (documento 52); un servidor sin el seguimiento no lo manda
  falta_comision?: boolean;   // una venta activa guardada «sin dato» en la comisión
  falta_proveedor?: boolean;  // ídem en el proveedor
}

const VARIANTE: Record<string, "success" | "warning" | "error" | "neutral"> = {
  vendida: "success",
  cotizada: "warning",
  perdida: "error",
  cancelada: "error",
};

/** Si de esta venta se está llevando la cuenta del dinero. */
export function seSigueElPago(v: Viaje) {
  if (v.estatus !== "vendida" || !v.precio_venta) return false;
  return (v.abonado || 0) > 0 || Boolean(v.fecha_limite_pago);
}

const col = createColumnHelper<Viaje>();

export function columnasViajes({ hayEquipo }: { hayEquipo: boolean }) {
  const columnas = [
    col.accessor("cliente_nombre", {
      header: "Cliente",
      enableSorting: true,
      meta: { className: "text-left", displayName: "Cliente" },
      cell: ({ row }) => (
        <div className="flex items-center gap-2.5">
          <Avatar nombre={row.original.cliente_nombre} />
          <div>
            <span className="font-medium text-gray-900 dark:text-gray-50">
              {row.original.cliente_nombre}
            </span>
          </div>
        </div>
      ),
    }),
    col.accessor("destino", {
      header: "Destino",
      enableSorting: true,
      meta: { className: "text-left", displayName: "Destino" },
      cell: ({ row }) => (
        <div>
          <span className="inline-flex items-center gap-1.5">
            <PaisDestino destino={row.original.destino} />
            <span className="text-gray-900 dark:text-gray-50">{row.original.destino}</span>
          </span>
          {row.original.hotel ? (
            <span className="block text-xs text-gray-400">{row.original.hotel}</span>
          ) : null}
        </div>
      ),
    }),
    col.accessor("fecha_ida", {
      header: "Salida",
      enableSorting: true,
      meta: { className: "text-left", displayName: "Salida" },
      cell: ({ getValue }) => fecha(getValue() as string) || "—",
    }),
    col.accessor("precio_venta", {
      header: "Precio",
      enableSorting: true,
      meta: { className: "text-right", displayName: "Precio" },
      cell: ({ row }) => (
        <>
          <span className="tabular-nums text-gray-900 dark:text-gray-50">
            {dinero(row.original.precio_venta, row.original.moneda)}
          </span>
          <Equivalente
            monto={row.original.precio_venta}
            moneda={row.original.moneda}
            tc={row.original.tipo_cambio}
            pesosPagados={row.original.pesos_pagados ?? 0}
            cubierto={row.original.cubierto_en_pesos ?? 0}
          />
        </>
      ),
    }),
    col.accessor("comision", {
      header: "Comisión",
      enableSorting: true,
      meta: { className: "text-right", displayName: "Comisión" },
      cell: ({ row }) => (
        <>
          <span className="tabular-nums">
            {dinero(row.original.comision, row.original.moneda_comision ?? row.original.moneda)}
          </span>
          <Equivalente
            monto={row.original.comision}
            moneda={row.original.moneda_comision ?? row.original.moneda}
            tc={row.original.tipo_cambio_comision}
          />
        </>
      ),
    }),
    col.display({
      id: "saldo",
      header: "Saldo",
      meta: { className: "text-right", displayName: "Saldo" },
      cell: ({ row }) => {
        const v = row.original;
        if (!seSigueElPago(v)) return <span className="text-gray-300">—</span>;
        const falta = (v.precio_venta || 0) - (v.abonado || 0);
        if (falta <= 0) {
          return <span className="font-medium text-emerald-700">pagado</span>;
        }
        const c = cuando(v.fecha_limite_pago);
        return (
          <div>
            <p className="tabular-nums text-gray-900 dark:text-gray-50">
              {dinero(falta, v.moneda)}
            </p>
            <Equivalente monto={falta} moneda={v.moneda} tc={v.tipo_cambio_hoy} hoy />
            {c.texto ? (
              <p
                className={cx(
                  "text-xs",
                  c.vencido ? "text-red-600" : c.urgente ? "text-amber-600" : "text-gray-400"
                )}
              >
                {c.texto}
              </p>
            ) : null}
          </div>
        );
      },
    }),
    col.accessor("estatus", {
      header: "Estatus",
      enableSorting: true,
      meta: { className: "text-left", displayName: "Estatus" },
      cell: ({ getValue }) => {
        const e = getValue() as string;
        return <Badge dot variant={VARIANTE[e] || "neutral"}>{e}</Badge>;
      },
    }),
  ] as ColumnDef<Viaje>[];

  if (hayEquipo) {
    columnas.splice(6, 0, col.accessor("vendedor_nombre", {
      header: "Staff",
      enableSorting: true,
      meta: { className: "text-left", displayName: "Staff" },
      cell: ({ getValue }) => (getValue() as string) || "—",
    }) as ColumnDef<Viaje>);
  }

  return columnas;
}
