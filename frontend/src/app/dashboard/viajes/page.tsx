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

import { Fragment, useEffect, useMemo, useState } from "react";
import { RiDownloadLine } from "@remixicon/react";
import { getVentas } from "@/lib/api";
import { useSesion } from "@/hooks/useSesion";
import { useDatos } from "@/hooks/useDatos";
import { conEstimado, cuando, dinero, Equivalente, fecha, mes, sumarEstimado, sumarPorMoneda } from "@/components/panel";
import { PageTransition } from "@/components/page-transition";
import { Encabezado, EsqueletoTabla, Fondo, Tarjeta, Vacio } from "@/components/tremor/shell";
import { Avatar, PaisDestino, PastillaEstatus } from "@/components/identidad";
import { RiHandCoinLine, RiMoneyDollarCircleLine, RiPlaneLine, RiWhatsappLine } from "@remixicon/react";
import { FilaDeCifras } from "@/components/fila-de-cifras";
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
import { ChevronRight } from "lucide-react";
import { EtiquetaOpcion, IconoOpcion, numeroDeOpcion } from "@/components/opciones-viaje";
import { exportarViajes } from "@/lib/exportar-viajes";
import { seSigueElPago, type Viaje } from "@/components/tabla/columnas-viajes";
import { cx } from "@/lib/tremor";

const TODOS = "__todos__";
const ESTATUS_PEDIBLES = ["vendida", "cotizada", "perdida", "cancelada"];   // los que acepta `?estatus=` en la dirección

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

// Los círculos de quien vendió: una escala sobria de azules y grises, no un arcoíris (2026-10-17).
const COLORES = [
  "bg-slate-600",
  "bg-blue-600",
  "bg-indigo-600",
  "bg-teal-600",
  "bg-sky-600",
  "bg-slate-500",
];

function colorDe(ini: string) {
  const suma = ini.split("").reduce((a, c) => a + c.charCodeAt(0), 0);
  return COLORES[suma % COLORES.length];
}

export default function ViajesPage() {
  const { datos: sueltos, cargando, recargar } = useDatos<Viaje[]>(getVentas, []);
  // Las cotizaciones de un mismo viaje (opciones) se marcan: cada fila sabe cuántas tiene su viaje y cuáles son las otras.
  const viajes = useMemo(() => {
    const porViaje = new Map<number, Viaje[]>();
    for (const v of sueltos) {
      if (v.grupo_viaje == null) continue;
      porViaje.set(v.grupo_viaje, [...(porViaje.get(v.grupo_viaje) ?? []), v]);
    }
    return sueltos.map((v) => {
      const grupo = v.grupo_viaje == null ? [] : porViaje.get(v.grupo_viaje) ?? [];
      return grupo.length > 1 ? { ...v, opciones: grupo.length, hermanas: grupo.filter((o) => o.id !== v.id) } : v;
    });
  }, [sueltos]);
  const { hayEquipo } = useSesion();
  const [busqueda, setBusqueda] = useState("");
  const [staff, setStaff] = useState(TODOS);
  const [estatus, setEstatus] = useState(TODOS);
  // El buscador de la barra superior manda a un cliente con `?q=nombre`, y el botón de «Cotizaciones abiertas» del Resumen a las cotizadas con `?estatus=cotizada`: se leen una vez al abrir
  // (sin `useSearchParams`, que pide un Suspense).
  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const q = params.get("q");
    const pedido = params.get("estatus");
    const estatusPedido = pedido && ESTATUS_PEDIBLES.includes(pedido) ? pedido : null;
    if (!q && !estatusPedido) return;
    const id = setTimeout(() => {   // fuera del efecto mismo: React avisa si se cambia el estado dentro de él
      if (q) setBusqueda(q);
      if (estatusPedido) setEstatus(estatusPedido);
    }, 0);
    return () => clearTimeout(id);
  }, []);
  const [mesElegido, setMesElegido] = useState(TODOS);
  const [elegido, setElegido] = useState<Viaje | null>(null);
  const [abierto, setAbierto] = useState(false);
  const [desplegados, setDesplegados] = useState<Set<number>>(new Set());   // los viajes con varias opciones que se abrieron en la lista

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

  // Un viaje con varias opciones es UNA fila (la que cuenta: la venta si ya hay, si no la cotización abierta más reciente) y las demás cuelgan de ella al abrirla.
  const { unidades, hijasDe, hijas } = useMemo(() => {
    const porViaje = new Map<number, Viaje[]>();
    for (const v of filtrados) {
      if (!v.opciones || v.grupo_viaje == null) continue;
      porViaje.set(v.grupo_viaje, [...(porViaje.get(v.grupo_viaje) ?? []), v]);
    }
    const cuenta = (grupo: Viaje[]) =>
      grupo.find((v) => v.estatus === "vendida") ??
      [...grupo].filter((v) => v.estatus === "cotizada").sort((a, b) => b.id - a.id)[0] ??
      [...grupo].sort((a, b) => b.id - a.id)[0];
    const representantes = new Map<number, Viaje>();
    for (const [clave, grupo] of porViaje) representantes.set(clave, cuenta(grupo));
    const hijasDe = new Map<number, Viaje[]>();
    const hijas = new Set<number>();
    for (const [clave, grupo] of porViaje) {
      const rep = representantes.get(clave)!;
      const otras = grupo.filter((v) => v.id !== rep.id).sort((a, b) => b.id - a.id);
      hijasDe.set(rep.id, otras);
      for (const v of otras) hijas.add(v.id);
    }
    return { unidades: filtrados.filter((v) => !hijas.has(v.id)), hijasDe, hijas };
  }, [filtrados]);

  // Agrupados por mes de reserva, del más reciente al más viejo.
  const grupos = useMemo(() => {
    const m = new Map<string, Viaje[]>();
    for (const v of unidades) {
      const k = mesDe(v);
      if (!m.has(k)) m.set(k, []);
      m.get(k)!.push(v);
    }
    return [...m.entries()].sort((a, b) => b[0].localeCompare(a[0]));
  }, [unidades]);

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
          eyebrow="Espacio de trabajo"
          titulo="Viajes"
          detalle={
            cargando
              ? "Cargando…"
              : `${unidades.length} registro${unidades.length !== 1 ? "s" : ""}`
          }
        />

        <div className="space-y-5">
          {!cargando && vendidas.length > 0 && (
            <FilaDeCifras className="md:grid-cols-2 min-[1100px]:grid-cols-3">
              <Tarjeta etiqueta="Comisión" {...conEstimado(totalComision, sumarEstimado(vendidas, (v) => ((v.moneda_comision ?? v.moneda) === "MXN" ? v.comision ?? 0 : v.tipo_cambio_comision ? (v.comision ?? 0) * v.tipo_cambio_comision : null)))} icono={RiHandCoinLine} maestro />
              <Tarjeta etiqueta="Vendido" {...conEstimado(totalVendido, sumarEstimado(vendidas, pesosDeLaVenta), sumarEstimado(vendidas, pesosExactosDeLaVenta))} icono={RiMoneyDollarCircleLine} />
              <Tarjeta etiqueta="Viajes vendidos" valor={String(vendidas.length)} icono={RiPlaneLine} />
            </FilaDeCifras>
          )}

          <section aria-label="Viajes">
            <div className="flex flex-col justify-between gap-2 pb-4 sm:flex-row sm:items-center">
              <Input
                type="search"
                placeholder="Buscar por cliente, destino, hotel o reserva…"
                className="sm:w-80 [&>input]:py-1.5 max-md:[&>input]:min-h-11"
                value={busqueda}
                onChange={(e) => setBusqueda(e.target.value)}
              />
              <div className="-mx-4 flex items-center gap-2 overflow-x-auto px-4 pb-1 sm:mx-0 sm:overflow-visible sm:px-0 sm:pb-0">
                <Select value={estatus} onValueChange={setEstatus}>
                  <SelectTrigger className="w-40 shrink-0 py-1.5 max-md:min-h-11 sm:w-48">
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
                  <SelectTrigger className="w-40 shrink-0 py-1.5 max-md:min-h-11 sm:w-40">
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
                    <SelectTrigger className="w-44 shrink-0 py-1.5 max-md:min-h-11 sm:w-48">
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
                  className="shrink-0 gap-2 py-1.5 max-md:min-h-11 sm:w-fit"
                  onClick={() => exportarViajes(filtrados)}
                  disabled={!filtrados.length}
                >
                  <RiDownloadLine className="-ml-0.5 size-4 shrink-0 text-gray-400" />
                  Exportar
                </Button>
              </div>
            </div>

            {/* En el celular: tarjetas, no tabla. Cliente, destino y fecha, el precio, el estatus y un toque para escribirle; todo lo demás está al abrir la tarjeta. */}
            <div className="space-y-4 md:hidden">
              {grupos.map(([clave, delMes]) => (
                <div key={clave}>
                  <p className="px-1 pb-2 font-mono text-xs uppercase tracking-[.14em] text-slate-500">
                    {mes(clave) || "Sin fecha"} <span className="ml-1 text-slate-400">{delMes.length}</span>
                  </p>
                  <div className="space-y-2.5">
                    {delMes.flatMap((v) => [v, ...(desplegados.has(v.id) ? hijasDe.get(v.id) ?? [] : [])]).map((v) => {
                      const hija = hijas.has(v.id);
                      const falta = (v.precio_venta || 0) - (v.abonado || 0);
                      const c = cuando(v.fecha_limite_pago);
                      const numero = (v.cliente_telefono || "").replace(/\D/g, "");
                      return (
                        <div key={v.id} className={cx("flex items-stretch gap-1 rounded-xl border border-gray-200/70 bg-white shadow-sm", hija && "ml-4 bg-gray-50/70")}>
                          <button
                            type="button"
                            onClick={() => {
                              setElegido(v);
                              setAbierto(true);
                            }}
                            className="min-w-0 flex-1 p-3.5 text-left transition active:scale-[.99]"
                          >
                            <span className="flex items-center gap-2.5">
                              {hija ? <IconoOpcion estatus={v.estatus} className="size-5 shrink-0" /> : <Avatar nombre={v.cliente_nombre} />}
                              <span className="min-w-0 flex-1">
                                <span className="block truncate text-sm font-medium text-slate-950">{hija ? `Opción ${numeroDeOpcion(v)}${v.proveedor ? ` · ${v.proveedor}` : ""}` : v.cliente_nombre}</span>
                                {hija ? <EtiquetaOpcion estatus={v.estatus} /> : v.opciones ? <span className="block text-xs text-gray-400">{v.opciones} opciones</span> : null}
                                <span className="mt-0.5 flex items-center gap-1.5 text-xs text-slate-500">
                                  <PaisDestino destino={v.destino} />
                                  <span className="truncate">
                                    {v.destino} · {fecha(v.fecha_ida) || "sin fecha"}
                                  </span>
                                </span>
                              </span>
                            </span>
                            <span className="mt-2.5 flex items-center justify-between gap-2">
                              <span className="text-sm font-semibold tabular-nums text-slate-950">{dinero(v.precio_venta, v.moneda)}</span>
                              <PastillaEstatus estatus={v.estatus} />
                            </span>
                            {v.falta_proveedor || v.falta_comision || (seSigueElPago(v) && falta > 0 && c.texto) || (seSigueElPago(v) && falta <= 0) ? (
                              <span className="mt-1.5 block text-xs">
                                {v.falta_proveedor ? <span className="text-amber-600">Falta proveedor. </span> : null}
                                {v.falta_comision ? <span className="text-amber-600">Falta comisión. </span> : null}
                                {seSigueElPago(v) && falta <= 0 ? <span className="font-medium text-emerald-700">Pagado</span> : null}
                                {seSigueElPago(v) && falta > 0 && c.texto ? (
                                  <span className={c.vencido ? "text-red-600" : c.urgente ? "text-amber-600" : "text-slate-500"}>
                                    Saldo {dinero(falta, v.moneda)} · {c.texto}
                                  </span>
                                ) : null}
                              </span>
                            ) : null}
                          </button>
                          <span className="flex shrink-0 flex-col items-center justify-center gap-1 pr-2">
                            {numero ? (
                              <a
                                href={`https://wa.me/${numero}`}
                                target="_blank"
                                rel="noopener noreferrer"
                                aria-label={`Escribirle a ${v.cliente_nombre} por WhatsApp`}
                                className="flex size-11 items-center justify-center rounded-full bg-cyan-50 text-cyan-700 transition active:scale-95"
                              >
                                <RiWhatsappLine className="size-5" aria-hidden />
                              </a>
                            ) : null}
                            {v.opciones && !hija ? (
                              <button
                                type="button"
                                aria-expanded={desplegados.has(v.id)}
                                onClick={() =>
                                  setDesplegados((antes) => {
                                    const ahora = new Set(antes);
                                    if (ahora.has(v.id)) ahora.delete(v.id);
                                    else ahora.add(v.id);
                                    return ahora;
                                  })
                                }
                                aria-label={desplegados.has(v.id) ? "Ocultar las opciones de este viaje" : "Mostrar las opciones de este viaje"}
                                className="flex min-h-11 min-w-11 items-center justify-center rounded-full text-gray-400 transition active:scale-95"
                              >
                                <ChevronRight className={cx("size-5 transition-transform", desplegados.has(v.id) && "rotate-90")} aria-hidden />
                              </button>
                            ) : null}
                          </span>
                        </div>
                      );
                    })}
                  </div>
                </div>
              ))}
            </div>

            <TableRoot className="border-t border-gray-200 max-md:hidden dark:border-gray-800">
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
                      {delMes.flatMap((v) => [v, ...(desplegados.has(v.id) ? hijasDe.get(v.id) ?? [] : [])]).map((v) => {
                        const hija = hijas.has(v.id);
                        const falta = (v.precio_venta || 0) - (v.abonado || 0);
                        const c = cuando(v.fecha_limite_pago);
                        return (
                          <TableRow
                            key={v.id}
                            onClick={() => {
                              setElegido(v);
                              setAbierto(true);
                            }}
                            className={cx("cursor-pointer hover:bg-gray-50 dark:hover:bg-gray-900", hija && "bg-gray-50/70 dark:bg-gray-900/40")}
                          >
                            <TableCell className="font-medium text-gray-900 dark:text-gray-50">
                              <div className={cx("flex items-center gap-2.5", hija && "ml-8 border-l-2 border-gray-200 pl-3 dark:border-gray-800")}>
                                {!hija && hijasDe.size > 0 ? (
                                  v.opciones ? (
                                    <button
                                      type="button"
                                      aria-expanded={desplegados.has(v.id)}
                                      aria-label={desplegados.has(v.id) ? "Ocultar las opciones de este viaje" : "Mostrar las opciones de este viaje"}
                                      onClick={(e) => {
                                        e.stopPropagation();
                                        setDesplegados((antes) => {
                                          const ahora = new Set(antes);
                                          if (ahora.has(v.id)) ahora.delete(v.id);
                                          else ahora.add(v.id);
                                          return ahora;
                                        });
                                      }}
                                      className="-ml-1 flex size-6 shrink-0 items-center justify-center rounded text-gray-400 hover:bg-gray-100 hover:text-gray-700 dark:hover:bg-gray-800"
                                    >
                                      <ChevronRight className={cx("size-4 transition-transform", desplegados.has(v.id) && "rotate-90")} aria-hidden />
                                    </button>
                                  ) : (
                                    <span className="-ml-1 size-6 shrink-0" aria-hidden />
                                  )
                                ) : null}
                                {hija ? <IconoOpcion estatus={v.estatus} className="size-5 shrink-0" /> : <Avatar nombre={v.cliente_nombre} />}
                                <div className={cx(hija && v.estatus !== "vendida" && (v.estatus === "perdida" || v.estatus === "cancelada") && "text-gray-500")}>
                                  {hija ? `Opción ${numeroDeOpcion(v)}${v.proveedor ? ` · ${v.proveedor}` : ""}` : v.cliente_nombre}
                                  {hija ? <EtiquetaOpcion estatus={v.estatus} /> : null}
                                  {v.opciones && !hija ? <span className="block text-xs font-normal text-gray-400">{v.opciones} opciones</span> : null}
                                  {v.falta_proveedor ? (
                                    <span className="block text-xs font-normal text-amber-600">Falta proveedor</span>
                                  ) : null}
                                </div>
                              </div>
                            </TableCell>
                            <TableCell>
                              <span className="inline-flex items-center gap-1.5">
                                <PaisDestino destino={v.destino} />
                                {v.destino}
                              </span>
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
                              <PastillaEstatus estatus={v.estatus} />
                            </TableCell>
                          </TableRow>
                        );
                      })}
                    </Fragment>
                  ))}
                </TableBody>
              </Table>
            </TableRoot>

            {cargando && sueltos.length === 0 && <EsqueletoTabla />}
            {!cargando && filtrados.length === 0 && (
              <Vacio
                texto={viajes.length === 0 ? "Todavía no hay viajes registrados." : "Sin resultados"}
                pie={viajes.length === 0 ? "Registra uno desde WhatsApp y aparece aquí." : "Prueba con otro filtro o con otra búsqueda."}
              />
            )}
          </section>
        </div>

        <CajonViaje viaje={elegido} abierto={abierto} onCambio={setAbierto} onGuardado={recargar} onElegirOtra={(otra) => setElegido(viajes.find((x) => x.id === otra.id) ?? otra)} />
      </Fondo>
    </PageTransition>
  );
}
