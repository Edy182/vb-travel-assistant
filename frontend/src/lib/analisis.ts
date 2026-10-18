/**
 * Lo que arman las gráficas de Reportes (ventas por mes, embudo, comisión por proveedor), con lo que ya trae la
 * pantalla: las filas por mes de Comisiones y la lista de viajes. Ningún endpoint nuevo.
 *
 * En pesos: lo que está en pesos, tal cual, y lo demás con su estimado; sin estimado cuenta cero.
 */

import { mes } from "@/components/panel";

export interface FilaComision {
  mes: string;
  moneda: string;
  moneda_comision?: string;
  viajes: number;
  vendido: number;
  comision: number;
  vendido_mxn_estimado: number | null;
  comision_mxn_estimado: number | null;
}

export interface ViajeConProveedor {
  estatus: string;
  proveedor?: string;
  comision?: number | null;
  moneda: string;
  moneda_comision?: string;
  fecha_cierre?: string | null;
}

/** «2026-10» de una fecha. */
export function mesDe(fecha: Date) {
  return `${fecha.getFullYear()}-${String(fecha.getMonth() + 1).padStart(2, "0")}`;
}

/** Los últimos `meses` meses del calendario, del más viejo al más nuevo, con lo vendido y la comisión de cada uno. */
export function serieMensual(comisiones: FilaComision[], meses: number, hoy: Date = new Date()) {
  return Array.from({ length: meses }, (_, i) => mesDe(new Date(hoy.getFullYear(), hoy.getMonth() - (meses - 1) + i, 1))).map((m) => {
    const filas = comisiones.filter((c) => c.mes === m);
    return {
      mes: mes(m).split(" ")[0].slice(0, 3),
      vendido: filas.reduce((s, c) => s + (c.moneda === "MXN" ? c.vendido : c.vendido_mxn_estimado ?? 0), 0),
      comision: filas.reduce((s, c) => s + ((c.moneda_comision ?? c.moneda) === "MXN" ? c.comision : c.comision_mxn_estimado ?? 0), 0),
      viajes: filas.reduce((s, c) => s + (c.viajes || 0), 0),
    };
  });
}

/** La comisión en pesos de lo vendido por proveedor, los `cuantos` mayores. `desde` («AAAA-MM-DD») deja fuera lo cerrado antes; null es todo el historial. */
export function comisionPorProveedor(viajes: ViajeConProveedor[], desde: string | null, cuantos = 5) {
  const acumulado = viajes
    .filter((v) => v.estatus === "vendida" && (!desde || (v.fecha_cierre ?? "").slice(0, 10) >= desde))
    .reduce<Record<string, number>>((acc, v) => {
      const nombre = (v.proveedor || "").trim();
      if (!nombre || /^sin dato$/i.test(nombre) || !v.comision || (v.moneda_comision ?? v.moneda) !== "MXN") return acc;
      acc[nombre] = (acc[nombre] ?? 0) + v.comision;
      return acc;
    }, {});
  return Object.entries(acumulado)
    .map(([nombre, valor]) => ({ nombre, valor }))
    .sort((a, b) => b.valor - a.valor)
    .slice(0, cuantos);
}

/** El embudo: todo lo que se cotizó, lo que ya se cerró (de un modo o de otro) y lo que se vendió. */
export function embudoDe(porEstatus: Record<string, number>) {
  const vendidas = porEstatus.vendida ?? 0;
  const cerradas = vendidas + (porEstatus.perdida ?? 0) + (porEstatus.cancelada ?? 0);
  return [
    { etiqueta: "Cotizaciones", valor: Object.values(porEstatus).reduce((s, n) => s + n, 0) },
    { etiqueta: "Ya cerradas", valor: cerradas },
    { etiqueta: "Vendidas", valor: vendidas },
  ];
}
