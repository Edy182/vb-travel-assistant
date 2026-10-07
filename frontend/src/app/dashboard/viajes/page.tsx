"use client";

/**
 * Los viajes de la franquicia, con la estructura de `template-planner`.
 *
 * Planner está hecho para cotizaciones y se nota: barra de filtros arriba
 * —buscador, filtro por persona y exportar—, y la tabla agrupada con un
 * encabezado gris por grupo y su conteo. Ahí agrupa por región; aquí por
 * mes de reserva, que es como un dueño de agencia mira su año.
 *
 * Lo que NO es de Planner y se conserva: el renglón se puede tocar y abre el
 * cajón lateral con la venta completa. Planner no lo tiene; venía de
 * `template-insights` y es demasiado útil para quitarlo — la tabla enseña
 * siete columnas y una venta tiene dieciocho campos.
 */

import { Fragment, useMemo, useState } from "react";
import { RiDownloadLine } from "@remixicon/react";
import { getVentas } from "@/lib/api";
import { useSesion } from "@/hooks/useSesion";
import { useDatos } from "@/hooks/useDatos";
import { conEstimado, cuando, dinero, Equivalente, fecha, mes, sumarEstimado, sumarPorMoneda } from "@/components/panel";
import { PageTransition } from "@/components/page-transition";
import { Encabezado, Fondo, Tarjeta } from "@/components/tremor/shell";
import { Badge } from "@/components/tremor/Badge";
import { Button } from "@/components/tremor/Button";
import { Input } from "@/components/tremor/Input";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/tremor/Select";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeaderCell,
  TableRoot,
  TableRow,
} from "@/components/tremor/Table";
import { CajonViaje } from "@/components/tabla/cajon-viaje";
import { seSigueElPago, type Viaje } from "@/components/tabla/columnas-viajes";
import { cx } from "@/lib/tremor";

const TODOS = "__todos__";

/** El punto de color del estatus, como lo hace Planner. */
const PUNTO: Record<string, string> = {
  vendida: "bg-emerald-600 dark:bg-emerald-400",
  cotizada: "bg-amber-500 dark:bg-amber-400",
  perdida: "bg-red-500 dark:bg-red-400",
  cancelada: "bg-red-500 dark:bg-red-400",
};

const VARIANTE: Record<string, "success" | "warning" | "error" | "neutral"> = {
  vendida: "success",
  cotizada: "warning",
  perdida: "error",
  cancelada: "error",
};

/** El mes al que pertenece una venta: el de su reserva. */
function mesDe(v: Viaje) {
  return (v.fecha_cierre || v.created_at || "").slice(0, 7);
}

/** Las iniciales de quien la vendió, para el círculo de color. */
function iniciales(nombre: string) {
  return (nombre || "?")
    .split(/\s+/)
    .slice(0, 2)
    .map((p) => p[0])
    .join("")
    .toUpperCase();
}

const COLORES = [
  "bg-rose-500",
  "bg-indigo-500",
  "bg-emerald-500",
  "bg-amber-500",
  "bg-cyan-500",
  "bg-purple-500",
];

function colorDe(ini: string) {
  const suma = ini.split("").reduce((a, c) => a + c.charCodeAt(0), 0);
  return COLORES[suma % COLORES.length];
}

/**
 * Lo que se ve en pantalla, a un archivo que se abre en Excel.
 *
 * Separado por punto y coma y no por coma: Excel en español usa la coma como
 * decimal, y con comas parte las columnas donde no debe. El BOM al principio
 * es para que los acentos no salgan rotos.
 */
function exportar(viajes: Viaje[]) {
  const enc = [
    "folio",
    "cliente",
    "destino",
    "hotel",
    "salida",
    "regreso",
    "precio",
    "comision",
    "moneda",
    "abonado",
    "limite_pago",
    "staff",
    "estatus",
  ];
  const filas = viajes.map((v) => [
    v.folio ?? "",
    v.cliente_nombre,
    v.destino,
    v.hotel,
    v.fecha_ida,
    v.fecha_vuelta,
    v.precio_venta ?? "",
    v.comision ?? "",
    v.moneda,
    v.abonado ?? 0,
    v.fecha_limite_pago ?? "",
    v.vendedor_nombre,
    v.estatus,
  ]);
  const escapa = (c: unknown) => '"' + String(c ?? "").split('"').join('""') + '"';
  const csv = [enc, ...filas].map((f) => f.map(escapa).join(";")).join("\n");
  const url = URL.createObjectURL(
    new Blob(["﻿" + csv], { type: "text/csv;charset=utf-8" })
  );
  const a = document.createElement("a");
  a.href = url;
  a.download = "viajes-" + new Date().toISOString().slice(0, 10) + ".csv";
  a.click();
  URL.revokeObjectURL(url);
}

export default function ViajesPage() {
  const { datos: viajes, cargando, recargar } = useDatos<Viaje[]>(getVentas, []);
  const { hayEquipo } = useSesion();
  const [busqueda, setBusqueda] = useState("");
  const [staff, setStaff] = useState(TODOS);
  const [estatus, setEstatus] = useState(TODOS);
  const [mesElegido, setMesElegido] = useState(TODOS);
  const [elegido, setElegido] = useState<Viaje | null>(null);
  const [abierto, setAbierto] = useState(false);

  const gente = useMemo(
    () => [...new Set(viajes.map((v) => v.vendedor_nombre).filter(Boolean))],
    [viajes]
  );

  // Los meses que tienen algo, del más reciente al más viejo (el de la reserva).
  const meses = useMemo(
    () => [...new Set(viajes.map(mesDe).filter(Boolean))].sort().reverse(),
    [viajes]
  );

  const filtrados = useMemo(() => {
    const q = busqueda.trim().toLowerCase();
    return viajes.filter((v) => {
      if (staff !== TODOS && v.vendedor_nombre !== staff) return false;
      if (estatus !== TODOS && v.estatus !== estatus) return false;
      if (mesElegido !== TODOS && mesDe(v) !== mesElegido) return false;
      if (!q) return true;
      return [v.cliente_nombre, v.destino, v.hotel, v.numero_reserva, v.proveedor].some(
        (c) => (c || "").toLowerCase().includes(q)
      );
    });
  }, [viajes, busqueda, staff, estatus, mesElegido]);

  // Agrupados por mes de reserva, del más reciente al más viejo.
  const grupos = useMemo(() => {
    const m = new Map<string, Viaje[]>();
    for (const v of filtrados) {
      const k = mesDe(v);
      if (!m.has(k)) m.set(k, []);
      m.get(k)!.push(v);
    }
    return [...m.entries()].sort((a, b) => b[0].localeCompare(a[0]));
  }, [filtrados]);

  // Una venta en pesos vale lo que dice; en otra moneda, los pesos que de verdad
  // se pagaron más el resto (lo que falta por pagar) estimado con la tasa del día
  // de la venta. Sin tasa para ese resto no hay cifra (null).
  const pesosExactosDeLaVenta = (v: Viaje) =>
    v.moneda === "MXN" ? v.precio_venta ?? 0 : v.pesos_pagados ?? 0;
  const pesosDeLaVenta = (v: Viaje) => {
    if (v.moneda === "MXN") return v.precio_venta ?? 0;
    const resto = Math.max((v.precio_venta ?? 0) - (v.cubierto_en_pesos ?? 0), 0);
    if (resto > 0 && !v.tipo_cambio) return null;
    return (v.pesos_pagados ?? 0) + resto * (v.tipo_cambio ?? 0);
  };
  const vendidas = filtrados.filter((v) => v.estatus === "vendida");
  const totalVendido = sumarPorMoneda(vendidas, (v) => v.precio_venta, (v) => v.moneda);
  const totalComision = sumarPorMoneda(vendidas, (v) => v.comision, (v) => v.moneda_comision ?? v.moneda);
  const columnas = hayEquipo ? 8 : 7;

  return (
    <PageTransition>
      <Fondo>
        <Encabezado
          titulo="Viajes"
          detalle={
            cargando
              ? "Cargando…"
              : `${filtrados.length} registro${filtrados.length !== 1 ? "s" : ""} · toca uno para verlo completo`
          }
        />

        <div className="mt-6 space-y-6 lg:mt-10">
          {!cargando && vendidas.length > 0 && (
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:max-w-2xl">
              <Tarjeta etiqueta="Vendido" {...conEstimado(totalVendido, sumarEstimado(vendidas, pesosDeLaVenta), sumarEstimado(vendidas, pesosExactosDeLaVenta))} />
              <Tarjeta etiqueta="Comisión" {...conEstimado(totalComision, sumarEstimado(vendidas, (v) => ((v.moneda_comision ?? v.moneda) === "MXN" ? v.comision ?? 0 : v.tipo_cambio_comision ? (v.comision ?? 0) * v.tipo_cambio_comision : null)))} />
            </div>
          )}

          <section aria-label="Viajes">
            <div className="flex flex-col justify-between gap-2 py-4 sm:flex-row sm:items-center">
              <Input
                type="search"
                placeholder="Buscar por cliente, destino, hotel o reserva…"
                className="sm:w-80 [&>input]:py-1.5"
                value={busqueda}
                onChange={(e) => setBusqueda(e.target.value)}
              />
              <div className="flex flex-col items-center gap-2 sm:flex-row">
                <Select value={estatus} onValueChange={setEstatus}>
                  <SelectTrigger className="w-full py-1.5 sm:w-40">
                    <SelectValue placeholder="Estatus…" />
                  </SelectTrigger>
                  <SelectContent align="end">
                    <SelectItem value={TODOS}>Todos los estatus</SelectItem>
                    <SelectItem value="vendida">Vendidas</SelectItem>
                    <SelectItem value="cotizada">Cotizadas</SelectItem>
                    <SelectItem value="perdida">Perdidas</SelectItem>
                    <SelectItem value="cancelada">Canceladas</SelectItem>
                  </SelectContent>
                </Select>
                <Select value={mesElegido} onValueChange={setMesElegido}>
                  <SelectTrigger className="w-full py-1.5 sm:w-40">
                    <SelectValue placeholder="Mes…" />
                  </SelectTrigger>
                  <SelectContent align="end">
                    <SelectItem value={TODOS}>Todos los meses</SelectItem>
                    {meses.map((m) => (
                      <SelectItem key={m} value={m}>
                        {mes(m)}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
                {hayEquipo && (
                  <Select value={staff} onValueChange={setStaff}>
                    <SelectTrigger className="w-full py-1.5 sm:w-48">
                      <SelectValue placeholder="Quién la vendió…" />
                    </SelectTrigger>
                    <SelectContent align="end">
                      <SelectItem value={TODOS}>Todo el staff</SelectItem>
                      {gente.map((g) => (
                        <SelectItem key={g} value={g}>
                          {g}
                        </SelectItem>
                      ))}
                    </SelectContent>
                  </Select>
                )}
                <Button
                  variant="secondary"
                  className="w-full gap-2 py-1.5 sm:w-fit"
                  onClick={() => exportar(filtrados)}
                  disabled={!filtrados.length}
                >
                  <RiDownloadLine className="-ml-0.5 size-4 shrink-0 text-gray-400" />
                  Exportar
                </Button>
              </div>
            </div>

            <TableRoot className="border-t border-gray-200 dark:border-gray-800">
              <Table>
                <caption className="sr-only">
                  Viajes de la franquicia, agrupados por mes de reserva
                </caption>
                <TableHead>
                  <TableRow>
                    <TableHeaderCell>Cliente</TableHeaderCell>
                    <TableHeaderCell>Destino</TableHeaderCell>
                    <TableHeaderCell>Salida</TableHeaderCell>
                    <TableHeaderCell className="text-right">Precio</TableHeaderCell>
                    <TableHeaderCell className="text-right">Comisión</TableHeaderCell>
                    <TableHeaderCell className="text-right">Saldo</TableHeaderCell>
                    {hayEquipo && <TableHeaderCell>Staff</TableHeaderCell>}
                    <TableHeaderCell>Estatus</TableHeaderCell>
                  </TableRow>
                </TableHead>
                <TableBody>
                  {grupos.map(([clave, delMes]) => (
                    <Fragment key={clave}>
                      <TableRow>
                        <TableHeaderCell
                          scope="colgroup"
                          colSpan={columnas}
                          className="bg-gray-50 py-2 dark:bg-gray-900"
                        >
                          {mes(clave) || "Sin fecha"}
                          <span className="ml-2 font-medium text-gray-600 dark:text-gray-400">
                            {delMes.length}
                          </span>
                        </TableHeaderCell>
                      </TableRow>
                      {delMes.map((v) => {
                        const falta = (v.precio_venta || 0) - (v.abonado || 0);
                        const c = cuando(v.fecha_limite_pago);
                        return (
                          <TableRow
                            key={v.id}
                            onClick={() => {
                              setElegido(v);
                              setAbierto(true);
                            }}
                            className="cursor-pointer hover:bg-gray-50 dark:hover:bg-gray-900"
                          >
                            <TableCell className="font-medium text-gray-900 dark:text-gray-50">
                              {v.cliente_nombre}
                              {v.folio ? (
                                <span className="ml-1.5 text-xs font-normal text-gray-400">
                                  #{v.folio}
                                </span>
                              ) : null}
                              {v.falta_proveedor ? (
                                <span className="block text-xs font-normal text-amber-600">Falta proveedor</span>
                              ) : null}
                            </TableCell>
                            <TableCell>
                              {v.destino}
                              {v.hotel ? (
                                <span className="block text-xs text-gray-400">
                                  {v.hotel}
                                </span>
                              ) : null}
                            </TableCell>
                            <TableCell>{fecha(v.fecha_ida) || "—"}</TableCell>
                            <TableCell className="text-right tabular-nums text-gray-900 dark:text-gray-50">
                              {dinero(v.precio_venta, v.moneda)}
                            </TableCell>
                            <TableCell className="text-right tabular-nums">
                              {v.falta_comision ? (
                                <span className="text-xs font-normal text-amber-600">Falta comisión</span>
                              ) : (
                                dinero(v.comision, v.moneda_comision ?? v.moneda)
                              )}
                            </TableCell>
                            <TableCell className="text-right">
                              {!seSigueElPago(v) ? (
                                <span className="text-gray-300">—</span>
                              ) : falta <= 0 ? (
                                <span className="font-medium text-emerald-700">
                                  pagado
                                </span>
                              ) : (
                                <div>
                                  <p className="tabular-nums text-gray-900 dark:text-gray-50">
                                    {dinero(falta, v.moneda)}
                                  </p>
                                  <Equivalente monto={falta} moneda={v.moneda} tc={v.tipo_cambio_hoy} hoy />
                                  {c.texto ? (
                                    <p
                                      className={cx(
                                        "text-xs",
                                        c.vencido
                                          ? "text-red-600"
                                          : c.urgente
                                            ? "text-amber-600"
                                            : "text-gray-400"
                                      )}
                                    >
                                      {c.texto}
                                    </p>
                                  ) : null}
                                </div>
                              )}
                            </TableCell>
                            {hayEquipo && (
                              <TableCell>
                                <span
                                  className={cx(
                                    colorDe(iniciales(v.vendedor_nombre)),
                                    "inline-flex size-6 items-center justify-center rounded-full text-xs font-medium text-white ring-2 ring-white dark:ring-gray-950"
                                  )}
                                  title={v.vendedor_nombre}
                                >
                                  {iniciales(v.vendedor_nombre)}
                                </span>
                              </TableCell>
                            )}
                            <TableCell>
                              <Badge
                                variant={VARIANTE[v.estatus] || "neutral"}
                                className="rounded-full"
                              >
                                <span
                                  className={cx(
                                    "size-1.5 shrink-0 rounded-full",
                                    PUNTO[v.estatus] || "bg-gray-500"
                                  )}
                                  aria-hidden="true"
                                />
                                {v.estatus}
                              </Badge>
                            </TableCell>
                          </TableRow>
                        );
                      })}
                    </Fragment>
                  ))}
                </TableBody>
              </Table>
            </TableRoot>

            {!cargando && filtrados.length === 0 && (
              <p className="py-16 text-center text-sm text-gray-500">
                {viajes.length === 0
                  ? "Todavía no hay viajes registrados."
                  : "Sin resultados"}
              </p>
            )}
          </section>
        </div>

        <CajonViaje viaje={elegido} abierto={abierto} onCambio={setAbierto} onGuardado={recargar} />
      </Fondo>
    </PageTransition>
  );
}
